"""Generate Windows resources in the build directory from project metadata."""
from io import BytesIO
from pathlib import Path
import struct
import sys
import tomllib

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter

root = Path(__file__).resolve().parent.parent
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
parts = [int(part) for part in version.split(".")]
if not 1 <= len(parts) <= 4 or any(part > 65535 for part in parts):
    raise ValueError("Windows version must contain one to four numeric components")
numbers = tuple((parts + [0] * 4)[:4])
source = QImage(str(root / "assets" / "TPK-Logo.png"))
if source.isNull():
    raise RuntimeError("Could not load branding image")
images = []
for size in (16, 32, 48, 64, 128, 256):
    canvas = QImage(size, size, QImage.Format.Format_ARGB32)
    canvas.fill(Qt.GlobalColor.transparent)
    image = source.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(canvas)
    painter.drawImage((size - image.width()) // 2, (size - image.height()) // 2, image)
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not canvas.save(buffer, "PNG"):
        raise RuntimeError("Could not encode icon")
    images.append((size, bytes(data)))
offset = 6 + len(images) * 16
ico = BytesIO()
ico.write(struct.pack("<HHH", 0, 1, len(images)))
for size, data in images:
    ico.write(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
    offset += len(data)
for _, data in images:
    ico.write(data)
(out / "speedpup.ico").write_bytes(ico.getvalue())
(out / "version.txt").write_text(
    f"VSVersionInfo(ffi=FixedFileInfo(filevers={numbers!r}, prodvers={numbers!r}), "
    "kids=[StringFileInfo([StringTable('040904B0', ["
    f"StringStruct('FileDescription', 'SpeedPup Portable'), StringStruct('FileVersion', {version!r}), "
    f"StringStruct('ProductName', 'SpeedPup Portable'), StringStruct('ProductVersion', {version!r})"
    "])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])",
    encoding="utf-8",
)
