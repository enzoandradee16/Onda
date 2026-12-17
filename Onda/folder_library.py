"""Scan user-selected music folders without following directory links."""

import hashlib
import os
from pathlib import Path

from audio_library import AUDIO_TYPES, read_audio

MAX_TRANSFER_BYTES = 512 * 1024 * 1024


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
                key = str(path.resolve())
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
                )
    return sorted(rows.values(), key=lambda row: row['title'].casefold())


def prepare_transfer(paths, cancel):
    result = {}
    for name in paths:
        path = Path(name)
        info = path.stat()
        if path.is_symlink() or not path.is_file() or not 0 < info.st_size <= MAX_TRANSFER_BYTES:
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
