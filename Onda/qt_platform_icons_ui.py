"""Platform silhouettes tinted for the current desktop theme."""

from pathlib import Path
from functools import lru_cache
from PySide6.QtQuick import QQuickImageProvider
from PySide6.QtGui import QImage, QColor, QPainter


@lru_cache(maxsize=32)
def platform_image(provider):
    from platform_info import platforms

    if provider not in {row['key'] for row in platforms()}:
        return QImage()
    path = Path(__file__).resolve().parent / 'assets/platforms' / (provider + '.png')
    return QImage(str(path)).convertToFormat(QImage.Format_ARGB32_Premultiplied)


class PlatformIcons(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.Image)

    def requestImage(self, identity, size, requestedSize):
        provider, _, color = identity.partition('/')
        image = QImage(platform_image(provider))
        if not image.isNull():
            painter = QPainter(image)
            painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
            painter.fillRect(image.rect(), QColor('#' + color))
            painter.end()
        return image
