"""Artwork drafts for the desktop metadata batch editor."""

import base64
import io
from pathlib import Path

CLIPBOARD_MIME = 'application/vnd.onda.cover+json'


def load(source):
    from tag_transfer import snapshot

    path = Path(source)
    stat = path.stat()
    payload = snapshot(source)
    return {
        'family': payload['native']['family'],
        'pictures': payload['artwork'],
        'signature': [stat.st_size, stat.st_mtime_ns],
    }


def from_file(path):
    from review import local_cover

    data, mime = local_cover(path)
    return dict(data=base64.b64encode(data).decode('ascii'), mime=mime, type=3, description='')


def image_bytes(picture):
    return base64.b64decode(picture['data'], validate=True)


def image_url(picture):
    return 'data:' + picture['mime'] + ';base64,' + picture['data']


def preview(picture):
    from PIL import Image

    try:
        with Image.open(io.BytesIO(image_bytes(picture))) as image:
            image.thumbnail((360, 360))
            output = io.BytesIO()
            image.convert('RGBA').save(output, 'PNG')
    except (OSError, ValueError, Image.DecompressionBombError):
        return ''
    return 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')
