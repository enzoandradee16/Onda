"""Scan user-selected music folders without following directory links."""

import hashlib
import os
from pathlib import Path
import tempfile
import re
import secrets
import time

from audio_library import AUDIO_TYPES, cover_preview, read_audio

MAX_TRANSFER_BYTES = 512 * 1024 * 1024
SHARE_LIFETIME = 120


class LibrarySharing:
    """Transfer-only discovery sessions and consent, guarded by the remote server lock."""

    def __init__(self):
        self.peers = {}
        self.incoming = None
        self.connection = None
        self.target = ''
        self.outgoing_accepted = False
        self.outgoing_deadline = 0

    def active_peers(self):
        now = time.monotonic()
        self.peers = {key: peer for key, peer in self.peers.items() if now - peer['seen'] < 20}
        return self.peers

    def poll(self, token, address, name):
        if not re.fullmatch(r'[a-f0-9]{32}', token):
            raise PermissionError('Sessão de transferência inválida.')
        peers = self.active_peers()
        previous = peers.get(token)
        if previous and previous['address'] != address:
            raise PermissionError('Sessão de transferência inválida.')
        if previous is None and len(peers) >= 16:
            raise ValueError('Muitos dispositivos na rede.')
        peers[token] = {'name': name[:80] or 'Android', 'address': address, 'seen': time.monotonic()}

    def present(self, token, address):
        peer = self.active_peers().get(token)
        return peer is not None and peer['address'] == address

    def offer(self, token, name):
        if not name or len(name) > 180 or any(ord(char) < 32 for char in name):
            raise ValueError('Arquivo inválido para transferência.')
        pending = self.upload()
        if pending and pending['state'] in ('waiting', 'accepted', 'receiving'):
            raise ValueError('Já existe uma transferência pendente no PC.')
        self.incoming = dict(id=secrets.token_hex(16), token=token, name=name,
                             sender=self.peers[token]['name'], state='waiting',
                             until=time.monotonic() + SHARE_LIFETIME)

    def upload(self):
        if self.incoming and (self.incoming['until'] > time.monotonic() or self.incoming['state'] == 'receiving'):
            return self.incoming
        return None

    def outgoing(self, token):
        return bool(token and token == self.target and self.outgoing_deadline > time.monotonic())

    def request_connection(self, token):
        previous = self.remote_request()
        if previous and previous['state'] == 'waiting' and previous['token'] != token:
            raise ValueError('Já existe um pedido de conexão pendente.')
        self.connection = dict(id=secrets.token_hex(16), token=token,
                               sender=self.peers[token]['name'], state='waiting',
                               until=time.monotonic() + SHARE_LIFETIME)

    def remote_request(self):
        if self.connection and self.connection['until'] > time.monotonic():
            return self.connection
        return None


def scan_folders(folders, cancel):
    rows = {}
    for folder in folders:
        for root, dirs, names in os.walk(folder):
            if cancel.is_set():
                return []
            directory = Path(root)
            children = (directory / name for name in dirs)
            dirs[:] = [child.name for child in children if not (child.is_symlink() or child.is_junction())]
            for name in names:
                if cancel.is_set():
                    return []
                path = directory / name
                if path.suffix.lower() not in AUDIO_TYPES or path.is_symlink():
                    continue
                try:
                    key = str(path.resolve())
                    info = path.stat()
                except OSError:
                    continue
                if key in rows:
                    continue
                try:
                    record = read_audio(path)
                except (OSError, ValueError):
                    record = {}
                rows[key] = dict(
                    path=key,
                    title=record.get('title') or path.stem,
                    artist=', '.join(record.get('artists', [])),
                    album=record.get('album', ''),
                    genre=record.get('genre', ''),
                    format=path.suffix[1:].upper(),
                    duration=record.get('duration', 0),
                    added=getattr(info, 'st_birthtime', info.st_ctime if os.name == 'nt' else None),
                    modified=info.st_mtime,
                    cover=cover_preview(path, size=64),
                )
    return sorted(rows.values(), key=lambda row: row['title'].casefold())


def valid_audio_upload(name, size):
    return (
        0 < size <= MAX_TRANSFER_BYTES and 1 <= len(name) <= 180
        and not any(char in '/\\:<>|?*"' or ord(char) < 32 for char in name)
        and not os.path.isreserved(name)
        and Path(name).suffix.lower() in AUDIO_TYPES | {'.aac'}
    )


def copy_audio_upload(source, output, size, active):
    remaining = size
    while remaining:
        if not active():
            raise ValueError('Recebimento interrompido no PC.')
        block = source.read(min(remaining, 128 * 1024))
        if not block:
            raise ValueError('Transferência incompleta.')
        output.write(block)
        remaining -= len(block)


def receive_upload(owner, source, connection, name, size):
    if not valid_audio_upload(name, size):
        raise ValueError('Arquivo inválido para transferência.')
    with owner.lock:
        directory = owner.library_destination
    if directory is None:
        raise ValueError('Escolha a pasta de recebimento no ONDA PC.')
    connection.settimeout(15)
    with tempfile.NamedTemporaryFile(dir=directory, suffix='.part', delete=False) as output:
        temporary = Path(output.name)
        try:
            copy_audio_upload(
                source, output, size,
                lambda: not owner.revoked and owner.library_destination == directory,
            )
            output.close()
            with owner.lock:
                if owner.revoked or owner.library_destination != directory:
                    raise ValueError('Recebimento interrompido no PC.')
                original = directory / name
                for index in range(1, 1001):
                    target = original if index == 1 else directory / f'{original.stem} ({index}){original.suffix}'
                    try:
                        if os.name == 'nt':
                            temporary.rename(target)
                        else:
                            os.link(temporary, target)
                        break
                    except FileExistsError:
                        continue
                else:
                    raise ValueError('Não foi possível escolher um nome para a faixa.')
        finally:
            output.close()
            temporary.unlink(missing_ok=True)


def prepare_transfer(paths, cancel, *, maximum=MAX_TRANSFER_BYTES):
    result = {}
    for name in paths:
        path = Path(name)
        info = path.stat()
        if path.is_symlink() or not path.is_file() or info.st_size <= 0 or (maximum is not None and info.st_size > maximum):
            raise ValueError('Arquivo indisponível ou maior que 512 MiB.')
        digest = hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                if cancel.is_set():
                    return {}
                digest.update(block)
        current = path.stat()
        if (current.st_size, current.st_mtime_ns) != (info.st_size, info.st_mtime_ns):
            raise ValueError('Um arquivo mudou durante a preparação.')
        result[digest.hexdigest()] = (path, info.st_size, info.st_mtime_ns)
    return result
