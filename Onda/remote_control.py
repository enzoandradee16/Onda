"""Opt-in LAN remote control. HTTP workers never access the player or Qt."""

import copy
import hmac
import ipaddress
import json
import math
import queue
import re
import secrets
import socket
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

NETWORKS = tuple(
    ipaddress.ip_network(value)
    for value in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '127.0.0.0/8')
)


class LocalHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, *args):
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(*args)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def local_address(value):
    try:
        address = ipaddress.ip_address(value)
        return any(address in network for network in NETWORKS)
    except ValueError:
        return False


def lan_addresses():
    addresses = set()
    try:
        addresses.update(socket.gethostbyname_ex(socket.gethostname())[2])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('192.0.2.1', 9))
            addresses.add(probe.getsockname()[0])
    except OSError:
        pass
    return sorted(a for a in addresses if local_address(a) and not a.startswith('127.'))


class RemoteServer:
    features = 6

    def __init__(self, host='0.0.0.0', port=0, *, device_id='', trust=None, playback_imports=None):
        self.code = f'{secrets.randbelow(1000000):06d}'
        self.token = secrets.token_urlsafe(32)
        self.commands = queue.Queue(maxsize=32)
        self.lock = threading.Lock()
        self.snapshot = {'ready': False, 'playing': False, 'title': '', 'volume': 80}
        self.attempts = []
        self.paired = False
        self.last_seen = 0.0
        self.revoked = False
        self.name = socket.gethostname()[:80] or 'ONDA PC'
        self.device_id = device_id or secrets.token_hex(16)
        self.trust = trust
        self.discovery = None
        self.discoverable = host == '0.0.0.0'
        self.transfer_source = {}
        self.playback_imports = playback_imports
        self.playback_upload_slot = threading.Lock()
        self.pending_playback_file = None
        self.library_files = {}
        self.library_destination = None
        self.library_sent = set()
        self.library_send_status = ''
        self.library_receive_status = ''
        self.library_offer_id = ''
        from folder_library import LibrarySharing

        self.library_sharing = LibrarySharing()
        self.queue_rows = []
        self.queue_revision = 0
        self.lyrics = {}
        self.artwork = b''
        self.artwork_id = ''
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(3)

            def log_message(self, *args):
                pass  # Never log pairing codes or credentials.

            def reply(self, code, value):
                data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Connection', 'close')
                self.end_headers()
                self.wfile.write(data)
                self.close_connection = True

            def allowed(self):
                if owner.revoked:
                    self.reply(410, {'error': 'Controle remoto desativado no PC.'})
                    return False
                if not local_address(self.client_address[0]) or self.headers.get(
                    'Origin'
                ):
                    self.reply(
                        403,
                        {
                            'error': 'Acesso permitido apenas pelo aplicativo na rede local.'
                        },
                    )
                    return False
                return True

            def authorized(self):
                if not self.allowed():
                    return False
                value = self.headers.get('Authorization', '')
                if not owner.paired or not hmac.compare_digest(
                    value.encode(), ('Bearer ' + owner.token).encode()
                ):
                    self.reply(
                        401, {'error': 'Conecte novamente com o código exibido no PC.'}
                    )
                    return False
                with owner.lock:
                    owner.last_seen = time.monotonic()
                return True

            def library_token(self):
                return self.headers.get('Authorization', '').removeprefix('Bearer ')

            def share_control(self):
                if not self.allowed():
                    return
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                    if not 0 < length <= 2048:
                        raise ValueError('Pedido inválido.')
                    value = json.loads(self.rfile.read(length))
                    if not isinstance(value, dict):
                        raise ValueError('Pedido inválido.')
                    token = self.library_token()
                    operation = value.get('action')
                    if operation not in ('poll', 'offer', 'accept', 'decline', 'complete', 'connect', 'connection'):
                        raise ValueError('Pedido inválido.')
                    with owner.lock:
                        share = owner.library_sharing
                        share.poll(token, self.client_address[0], str(value.get('name', '')))
                        if operation == 'offer':
                            share.offer(token, str(value.get('filename', '')))
                        if operation == 'connect':
                            share.request_connection(token)
                            share.connection['remember'] = value.get('remember')
                        if operation in ('accept', 'decline', 'complete'):
                            if not share.outgoing(token) or value.get('id') != owner.library_offer_id:
                                raise ValueError('Transferência indisponível.')
                            if operation == 'accept':
                                share.outgoing_accepted = True
                                share.outgoing_deadline = time.monotonic() + 600
                            elif operation == 'complete':
                                if not share.outgoing_accepted:
                                    raise ValueError('Aceite a transferência primeiro.')
                                share.target = ''
                                owner.library_files = {}
                                owner.library_send_status = 'Enviado'
                            else:
                                share.target = ''
                                owner.library_files = {}
                                owner.library_send_status = 'Envio recusado'
                        incoming = share.upload()
                        result = {'features': 1}
                        if incoming and incoming['token'] == token:
                            result['upload'] = {'id': incoming['id'], 'state': incoming['state']}
                        if share.outgoing(token) and owner.library_files:
                            result['download'] = {'id': owner.library_offer_id, 'count': len(owner.library_files),
                                                  'names': [path.name for path, _, _ in owner.library_files.values()],
                                                  'seconds': max(1, math.ceil(share.outgoing_deadline - time.monotonic()))}
                        if operation in ('connect', 'connection'):
                            connection = share.remote_request()
                            if connection and connection['token'] == token:
                                result['connection'] = {'id': connection['id'], 'state': connection['state']}
                                if connection['state'] in ('accepted', 'completed'):
                                    result['connection']['state'] = 'accepted'
                                    result['connection']['token'] = owner.token
                                    result['connection']['name'] = owner.name
                                    result['connection']['device_id'] = owner.device_id
                                    if owner.trust and 'remember_key' not in connection:
                                        try:
                                            connection['remember_key'] = owner.trust.remember(connection.get('remember'))
                                        except (ValueError, OSError):
                                            connection['remember_key'] = ''
                                    if connection.get('remember_key'):
                                        result['connection']['remember_key'] = connection['remember_key']
                                    connection['state'] = 'completed'
                    self.reply(200, result)
                except PermissionError as error:
                    self.reply(403, {'error': str(error)})
                except (OSError, ValueError) as error:
                    self.reply(400, {'error': str(error)})

            def do_GET(self):
                url = urlsplit(self.path)
                query = parse_qs(url.query)
                if url.path in ('/v1/library', '/v1/library/file'):
                    if not self.allowed():
                        return
                    token = self.library_token()
                    with owner.lock:
                        share = owner.library_sharing
                        approved = share.present(token, self.client_address[0]) and share.outgoing(token) and share.outgoing_accepted
                        approved_batch = owner.library_files
                    if not approved:
                        self.reply(403, {'error': 'Aceite a transferência primeiro.'})
                        return
                elif not self.authorized():
                    return
                if url.path == '/v1/library':
                    with owner.lock:
                        files = [
                            dict(id=key, name=path.name, size=size)
                            for key, (path, size, _) in approved_batch.items()
                        ]
                    self.reply(200, {'files': files})
                    return
                if url.path == '/v1/library/file':
                    file_id = query.get('id', [''])[0]
                    with owner.lock:
                        batch = approved_batch
                        entry = batch.get(file_id)
                        if entry is not None:
                            owner.library_send_status = 'Enviando'
                    if entry is None:
                        self.reply(404, {'error': 'Arquivo indisponível.'})
                        return
                    import os

                    path, size, modified = entry
                    try:
                        stream = path.open('rb')
                    except OSError:
                        with owner.lock:
                            if owner.library_files is batch:
                                owner.library_send_status = 'Falha no envio'
                        self.reply(404, {'error': 'Arquivo indisponível.'})
                        return
                    with stream:
                        info = os.fstat(stream.fileno())
                        if path.is_symlink() or (info.st_size, info.st_mtime_ns) != (size, modified):
                            with owner.lock:
                                if owner.library_files is batch:
                                    owner.library_send_status = 'Falha no envio'
                            self.reply(409, {'error': 'Arquivo alterado no PC.'})
                            return
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/octet-stream')
                        self.send_header('Content-Length', str(size))
                        self.send_header('Cache-Control', 'no-store')
                        self.send_header('Connection', 'close')
                        self.end_headers()
                        remaining = size
                        while remaining and not owner.revoked:
                            with owner.lock:
                                if owner.library_files.get(query['id'][0]) is not entry:
                                    break
                            try:
                                chunk = stream.read(min(remaining, 128 * 1024))
                                if not chunk:
                                    break
                                self.wfile.write(chunk)
                            except OSError:
                                break
                            remaining -= len(chunk)
                        with owner.lock:
                            if owner.library_files is batch:
                                if remaining:
                                    owner.library_send_status = 'Falha no envio'
                                else:
                                    owner.library_sent.add(file_id)
                                    if owner.library_sent == batch.keys():
                                        owner.library_send_status = 'Enviado'
                    return
                if url.path == '/v1/lyrics':
                    with owner.lock:
                        document = copy.deepcopy(owner.lyrics)
                    self.reply(200, document)
                    return
                if url.path == '/v1/transfer':
                    with owner.lock:
                        source = copy.deepcopy(owner.transfer_source)
                    local_path = source.pop('_local_path', '')
                    if local_path:
                        from folder_library import prepare_transfer

                        try:
                            files = prepare_transfer([local_path], threading.Event(), maximum=None)
                            checksum, (path, size, _) = next(iter(files.items()))
                            source['local_file'] = dict(name=path.name, size=size, id=checksum)
                        except (ValueError, OSError, StopIteration):
                            self.reply(404, {'error': 'Arquivo indisponível no computador.'})
                            return
                    self.reply(200, source)
                    return
                if url.path == '/v1/queue':
                    try:
                        offset = int(query.get('offset', ['0'])[0])
                        if not 0 <= offset <= 5000:
                            raise ValueError()
                    except ValueError:
                        self.reply(400, {'error': 'Pedido inválido.'})
                        return
                    with owner.lock:
                        page = dict(
                            rows=copy.deepcopy(owner.queue_rows[offset : offset + 100]),
                            total=len(owner.queue_rows),
                            revision=owner.queue_revision,
                            offset=offset,
                        )
                    self.reply(200, page)
                    return
                if url.path == '/v1/artwork':
                    with owner.lock:
                        data = (
                            owner.artwork
                            if query.get('id', [''])[0] == owner.artwork_id
                            else b''
                        )
                    if not data:
                        self.reply(404, {'error': 'Recurso indisponível.'})
                        return
                    self.send_response(200)
                    self.send_header('Content-Type', 'image/jpeg')
                    self.send_header('Content-Length', str(len(data)))
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Connection', 'close')
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if url.path != '/v1/state':
                    self.reply(404, {'error': 'Recurso indisponível.'})
                    return
                with owner.lock:
                    state = copy.deepcopy(owner.snapshot)
                    state['device_id'] = owner.device_id
                self.reply(200, state)

            def upload_playback(self, query):
                if not self.authorized():
                    return
                from folder_library import copy_audio_upload, valid_audio_upload

                identity = query.get('id', [''])[0]
                name = query.get('name', [''])[0]
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                    if (
                        not re.fullmatch(r'[a-f0-9]{32}', identity)
                        or not valid_audio_upload(name, size)
                        or self.headers.get_content_type() != 'application/octet-stream'
                        or self.headers.get('Transfer-Encoding')
                    ):
                        raise ValueError('Arquivo inválido para transferência.')
                except ValueError:
                    self.reply(400, {'error': 'Arquivo inválido para transferência.'})
                    return
                if owner.playback_imports is None:
                    self.reply(404, {'error': 'Recebimento indisponível.'})
                    return
                if not owner.playback_upload_slot.acquire(blocking=False):
                    self.reply(409, {'error': 'Outra transferência está em andamento. Tente novamente.'})
                    return
                path = None
                try:
                    with owner.lock:
                        handoff = owner.snapshot.get('handoff', {})
                        busy = owner.pending_playback_file or handoff.get('status') in (
                            'preparing', 'ready', 'starting',
                        )
                        origin = owner.snapshot.get('track_id', '')
                    if busy:
                        self.reply(409, {'error': 'Outra transferência está em andamento. Tente novamente.'})
                        return
                    owner.playback_imports.mkdir(parents=True, exist_ok=True)
                    directory = Path(tempfile.mkdtemp(dir=owner.playback_imports))
                    path = directory / name
                    self.connection.settimeout(10)
                    deadline = time.monotonic() + 110
                    with path.open('xb') as output:
                        copy_audio_upload(
                            self.rfile, output, size,
                            lambda: not owner.revoked and time.monotonic() < deadline,
                        )
                    with owner.lock:
                        if owner.revoked:
                            raise ValueError('Recebimento interrompido no PC.')
                        owner.commands.put_nowait(('handoff_local', {'id': identity, 'origin': origin}))
                        owner.pending_playback_file = (identity, path)
                        path = None
                    self.reply(201, {'ok': True})
                except (OSError, ValueError, queue.Full):
                    self.reply(400, {'error': 'Não foi possível receber a música no PC.'})
                finally:
                    owner.playback_upload_slot.release()
                    if path is not None:
                        discard_playback_file(path)

            def do_POST(self):
                url = urlsplit(self.path)
                if url.path == '/v1/share':
                    self.share_control()
                    return
                if url.path == '/v1/handoff/upload':
                    self.upload_playback(parse_qs(url.query))
                    return
                if url.path == '/v1/library/upload':
                    if self.allowed():
                        from folder_library import receive_upload
                        name = parse_qs(url.query).get('name', [''])[0]
                        with owner.lock:
                            share = owner.library_sharing
                            request = share.upload()
                            token = self.library_token()
                            approved = (
                                request and request['state'] == 'accepted'
                                and request['token'] == token and request['name'] == name
                                and parse_qs(url.query).get('offer', [''])[0] == request['id']
                                and share.present(token, self.client_address[0])
                            )
                            destination = owner.library_destination
                            if approved and destination:
                                request['state'] = 'receiving'
                                owner.library_receive_status = 'Recebendo'
                        if not approved or not destination:
                            self.reply(403, {'error': 'Aceite a transferência primeiro.'})
                            return
                        try:
                            receive_upload(owner, self.rfile, self.connection,
                                           name, int(self.headers.get('Content-Length', '0')))
                        except (OSError, ValueError) as error:
                            with owner.lock:
                                request['state'] = 'failed'
                                if owner.library_destination == destination:
                                    owner.library_receive_status = 'Falha no recebimento'
                            self.reply(400, {'error': str(error)})
                        else:
                            with owner.lock:
                                request['state'] = 'received'
                                if owner.library_destination == destination:
                                    owner.library_receive_status = 'Recebido'
                            self.reply(201, {'ok': True})
                    return
                if self.path in ('/v1/pair', '/v1/reconnect'):
                    if not self.allowed():
                        return
                elif not self.authorized():
                    return
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                    limit = 4096 if self.path == '/v1/pair' else 32768
                    if not 0 < length <= limit:
                        raise ValueError()
                    if self.headers.get_content_type() != 'application/json':
                        raise ValueError()
                    value = json.loads(self.rfile.read(length))
                    if not isinstance(value, dict):
                        raise ValueError()
                except (ValueError, OSError):
                    self.reply(400, {'error': 'Pedido inválido.'})
                    return
                if self.path == '/v1/reconnect':
                    response = None
                    with owner.lock:
                        if owner.trust:
                            if value.get('stage') == 'challenge':
                                response = owner.trust.challenge(
                                    owner.device_id, value.get('device'), value.get('nonce'), self.client_address[0],
                                )
                            elif value.get('stage') == 'verify' and owner.trust.verify(
                                owner.device_id, value.get('device'), value.get('nonce'),
                                value.get('proof'), self.client_address[0],
                            ):
                                owner.paired = True
                                owner.last_seen = time.monotonic()
                                response = {'token': owner.token, 'name': owner.name, 'device_id': owner.device_id}
                    self.reply(200 if response else 401, response or {'error': 'Conecte novamente com o código exibido no PC.'})
                    return
                if self.path == '/v1/pair':
                    with owner.lock:
                        now = time.monotonic()
                        owner.attempts = [t for t in owner.attempts if now - t < 60]
                        if len(owner.attempts) >= 5:
                            self.reply(
                                429,
                                {
                                    'error': 'Aguarde um minuto antes de tentar novamente.'
                                },
                            )
                            return
                        owner.attempts.append(now)
                        supplied = value.get('code', '')
                        if not isinstance(supplied, str) or not hmac.compare_digest(
                            supplied.encode(), owner.code.encode()
                        ):
                            self.reply(401, {'error': 'Código incorreto.'})
                            return
                        owner.paired = True
                        owner.last_seen = now
                        remembered = ''
                        if owner.trust:
                            try:
                                remembered = owner.trust.remember(value.get('remember'))
                            except (ValueError, OSError):
                                pass
                    self.reply(
                        200,
                        {
                            'token': owner.token,
                            'name': owner.name,
                            'device_id': owner.device_id,
                            **({'remember_key': remembered} if remembered else {}),
                            'protocol': 1,
                            'features': owner.features,
                        },
                    )
                    return
                if self.path != '/v1/command':
                    self.reply(404, {'error': 'Recurso indisponível.'})
                    return
                command = value.get('command')
                if command not in (
                    'toggle',
                    'play',
                    'pause',
                    'next',
                    'previous',
                    'volume',
                    'seek',
                    'queue_play',
                    'queue_remove',
                    'queue_undo',
                    'queue_move',
                    'shuffle',
                    'repeat',
                    'effects',
                    'jukebox',
                    'search',
                    'search_cancel',
                    'search_add',
                    'queue_clear',
                    'queue_move_to',
                    'handoff_prepare',
                    'handoff_commit',
                    'handoff_cancel',
                    'handoff_release',
                    'handoff_complete',
                ):
                    self.reply(400, {'error': 'Comando indisponível.'})
                    return
                if command == 'volume':
                    volume = value.get('value')
                    if type(volume) is not int or not 0 <= volume <= 100:
                        self.reply(400, {'error': 'Volume inválido.'})
                        return
                payload = value.get('value')
                if command.startswith('handoff_'):
                    if not valid_handoff(command, payload):
                        self.reply(400, {'error': 'Transferência inválida.'})
                        return
                if command in ('effects', 'jukebox'):
                    fields = (
                        {
                            'enabled': bool,
                            'speed': (50, 150),
                            'reverb': (0, 100),
                            'keep_pitch': bool,
                        }
                        if command == 'effects'
                        else {'variation': (0, 100), 'smooth': (0, 100), 'normal': bool}
                    )
                    if not valid_adjustments(payload, fields):
                        self.reply(400, {'error': 'Pedido inválido.'})
                        return
                if command in ('search', 'search_add') and (
                    not isinstance(payload, str)
                    or not payload.strip()
                    or len(payload) > (500 if command == 'search' else 128)
                ):
                    self.reply(400, {'error': 'Pedido inválido.'})
                    return
                if (command == 'shuffle' and type(payload) is not bool) or (
                    command == 'repeat'
                    and payload not in ('Desativada', 'Todas', 'Uma')
                ):
                    self.reply(400, {'error': 'Pedido inválido.'})
                    return
                if command in (
                    'seek',
                    'queue_play',
                    'queue_remove',
                    'queue_move',
                    'queue_move_to',
                ):
                    identity = value.get('track_id')
                    if not isinstance(identity, str) or not 0 < len(identity) <= 128:
                        self.reply(400, {'error': 'Pedido inválido.'})
                        return
                    if command == 'seek' and (
                        type(payload) not in (int, float)
                        or not math.isfinite(payload)
                        or not 0 <= payload <= 86400
                    ):
                        self.reply(400, {'error': 'Pedido inválido.'})
                        return
                    if command == 'queue_move' and (
                        type(payload) is not int or payload not in (-1, 1)
                    ):
                        self.reply(400, {'error': 'Pedido inválido.'})
                        return
                    if command == 'queue_move_to' and (
                        not isinstance(payload, str) or not 0 < len(payload) <= 128
                    ):
                        self.reply(400, {'error': 'Pedido inválido.'})
                        return
                    payload = dict(track_id=identity, value=payload)
                try:
                    owner.commands.put_nowait((command, payload))
                except queue.Full:
                    self.reply(429, {'error': 'Aguarde o comando anterior.'})
                    return
                self.reply(202, {'accepted': True})

        self.http = LocalHTTPServer((host, port), Handler)
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)

    @property
    def connected(self):
        with self.lock:
            return (
                self.paired
                and not self.revoked
                and time.monotonic() - self.last_seen < 8
            )

    @property
    def port(self):
        return self.http.server_port

    def start(self):
        self.thread.start()
        if self.discoverable:
            from remote_discovery import DiscoveryResponder

            try:
                self.discovery = DiscoveryResponder(self.port, self.name, self.device_id)
            except OSError:
                pass  # Manual pairing remains available if discovery is blocked.

    def update(self, snapshot):
        with self.lock:
            self.snapshot = copy.deepcopy(snapshot)

    def update_lyrics(self, document):
        with self.lock:
            self.lyrics = copy.deepcopy(document)

    def update_transfer(self, source):
        with self.lock:
            self.transfer_source = copy.deepcopy(source)

    def update_queue(self, rows):
        with self.lock:
            self.queue_rows = copy.deepcopy(rows)
            self.queue_revision += 1

    def update_artwork(self, identity, data):
        with self.lock:
            self.artwork_id = identity
            self.artwork = data

    def take_playback_upload(self, identity):
        with self.lock:
            pending = self.pending_playback_file
            if pending and pending[0] == identity:
                self.pending_playback_file = None
                return pending[1]
        return None

    def revoke(self):
        with self.lock:
            self.revoked = True
            self.paired = False
            pending, self.pending_playback_file = self.pending_playback_file, None
        if pending:
            discard_playback_file(pending[1])

    def close(self):
        self.revoke()
        if self.discovery:
            self.discovery.close()
            self.discovery = None
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=2)


def discard_playback_file(path, retries=12):
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        if retries and getattr(error, 'winerror', None) in (5, 32, 33):
            retry = threading.Timer(0.25, discard_playback_file, args=(path, retries - 1))
            retry.daemon = True
            retry.start()
        return
    try:
        path.parent.rmdir()
    except OSError:
        pass


def valid_adjustments(value, fields):
    if not isinstance(value, dict) or not value or not value.keys() <= fields.keys():
        return False
    for key, item in value.items():
        rule = fields[key]
        if rule is bool:
            if type(item) is not bool:
                return False
        elif (
            type(item) not in (int, float)
            or not math.isfinite(item)
            or not rule[0] <= item <= rule[1]
        ):
            return False
    return True


def transferable_record(record):
    """Only catalog metadata crosses devices; paths, caches and URLs stay local."""
    if not isinstance(record, dict) or record.get('_jukebox_direct'):
        return None
    title = record.get('title')
    artists = record.get('artists')
    if not isinstance(title, str) or not title.strip() or len(title) > 500:
        return None
    if (
        not isinstance(artists, list)
        or not 1 <= len(artists) <= 20
        or any(
            not isinstance(artist, str) or not artist.strip() or len(artist) > 200
            for artist in artists
        )
    ):
        return None
    result = dict(title=title, artists=artists)
    source = record.get('source_url')
    if source:
        if not catalog_handoff_url(source):
            return None
        result['source_url'] = source
    cover = record.get('cover_url')
    if isinstance(cover, str) and len(cover) <= 2048:
        try:
            parsed = urlsplit(cover)
            port = parsed.port
        except ValueError:
            parsed = urlsplit('')
            port = None
        host = parsed.hostname or ''
        if (
            parsed.scheme == 'https'
            and not parsed.username
            and not port
            and any(
                host == suffix or host.endswith('.' + suffix)
                for suffix in ('scdn.co', 'dzcdn.net', 'mzstatic.com')
            )
        ):
            result['cover_url'] = cover

    for key in ('album', 'isrc'):
        value = record.get(key)
        if isinstance(value, str) and len(value) <= 500:
            result[key] = value
    duration = record.get('duration_ms', 0)
    if (
        type(duration) in (int, float)
        and math.isfinite(duration)
        and 0 <= duration <= 86400000
    ):
        result['duration_ms'] = duration
    return result


def valid_handoff(command, payload):
    if not isinstance(payload, dict):
        return False
    identity = payload.get('id')
    if (
        not isinstance(identity, str)
        or not 1 <= len(identity) <= 64
        or not identity.isalnum()
    ):
        return False
    if command == 'handoff_prepare':
        record = payload.get('record')
        return transferable_record(record) == record and bool(record)
    if command == 'handoff_commit':
        seconds = payload.get('position')
        return (
            type(payload.get('playing')) is bool
            and type(seconds) in (int, float)
            and math.isfinite(seconds)
            and 0 <= seconds <= 86400
        )
    if command == 'handoff_release':
        track = payload.get('track_id')
        return (
            isinstance(track, str)
            and 1 <= len(track) <= 128
            and type(payload.get('ack_required', False)) is bool
        )
    return command in ('handoff_cancel', 'handoff_complete')


def catalog_handoff_url(value):
    if not isinstance(value, str) or len(value) > 2048:
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == 'https'
            and not parsed.username
            and not parsed.port
            and parsed.hostname
            in (
                'open.spotify.com',
                'deezer.com',
                'www.deezer.com',
                'music.apple.com',
                'itunes.apple.com',
            )
        )
    except ValueError:
        return False
