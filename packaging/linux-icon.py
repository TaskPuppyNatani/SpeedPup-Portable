"""Generate the aspect-preserving AppImage desktop icon."""

import sys
from PySide6.QtCore import Qt
from PySide6.QtGui import QBitmap, QGuiApplication, QImage, QPainter, QRegion

_app = QGuiApplication([])
src_path, dst_path = sys.argv[1], sys.argv[2]
source = QImage(src_path)
if source.isNull():
    raise SystemExit(f"Failed to load logo icon source: {src_path}")
source = source.convertToFormat(QImage.Format.Format_RGBA8888)
bounds = QRegion(QBitmap.fromImage(source.createAlphaMask())).boundingRect()
if not bounds.isEmpty():
    source = source.copy(bounds)

size = 256
padding = 8
scaled = source.scaled(
    size - 2 * padding,
    size - 2 * padding,
    Qt.AspectRatioMode.KeepAspectRatio,
    Qt.TransformationMode.SmoothTransformation,
)
canvas = QImage(size, size, QImage.Format.Format_RGBA8888)
canvas.fill(Qt.GlobalColor.transparent)
painter = QPainter(canvas)
x = (size - scaled.width()) // 2
y = (size - scaled.height()) // 2
painter.drawImage(x, y, scaled)
painter.end()
if not canvas.save(dst_path, "PNG"):
    raise SystemExit(f"Failed to save generated icon: {dst_path}")
