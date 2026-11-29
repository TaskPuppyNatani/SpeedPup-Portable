#!/usr/bin/env bash
set -euo pipefail

# Assemble a Type 2 Linux x86_64 AppImage around the Phase 5C.2 PyInstaller build.
# Pinned upstream tools are verified by SHA-256 and cached under .packaging-tools/.

APPIMAGETOOL_VERSION="1.9.1"
APPIMAGETOOL_URL="https://github.com/AppImage/appimagetool/releases/download/${APPIMAGETOOL_VERSION}/appimagetool-x86_64.AppImage"
APPIMAGETOOL_SHA256="ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0"

TYPE2_RUNTIME_TAG="20251108"
TYPE2_RUNTIME_URL="https://github.com/AppImage/type2-runtime/releases/download/${TYPE2_RUNTIME_TAG}/runtime-x86_64"
TYPE2_RUNTIME_SHA256="2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"

REBUILD_PYINSTALLER=0
for arg in "$@"; do
    case "$arg" in
        --rebuild)
            REBUILD_PYINSTALLER=1
            ;;
        -h|--help)
            cat <<'USAGE'
Usage: packaging/build-appimage.sh [--rebuild]

Options:
  --rebuild   Rebuild dist/SpeedPup via packaging/build-linux.sh before assembly.
USAGE
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 2
            ;;
    esac
done

ARCH_HOST=$(uname -m)
if [ "$ARCH_HOST" != "x86_64" ]; then
    echo "Unsupported host architecture for x86_64 AppImage build: $ARCH_HOST" >&2
    exit 1
fi

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"

PYTHON_BIN="$ROOT/.packaging-venv/bin/python"
if [ ! -x "$PYTHON_BIN" ]; then
    echo "Missing .packaging-venv/bin/python. See docs/phase-5c2-pyinstaller.md." >&2
    exit 1
fi

VERSION=$("$PYTHON_BIN" -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("pyproject.toml").read_text(encoding="utf-8"))["project"]["version"])')
if [ -z "$VERSION" ]; then
    echo "Could not determine project version from pyproject.toml" >&2
    exit 1
fi

if [ "$REBUILD_PYINSTALLER" -eq 1 ] || [ ! -x "$ROOT/dist/SpeedPup/SpeedPup" ] || [ ! -d "$ROOT/dist/SpeedPup/_internal" ]; then
    echo "Building PyInstaller one-directory distribution..."
    "$ROOT/packaging/build-linux.sh"
fi

TOOLS_DIR="$ROOT/.packaging-tools"
mkdir -p "$TOOLS_DIR"

fetch_verified_tool() {
    local dest="$1"
    local url="$2"
    local expected_sha="$3"
    local label="$4"

    if [ ! -f "$dest" ]; then
        echo "Downloading pinned ${label} from ${url}..."
        curl -fL --retry 2 --connect-timeout 15 -o "${dest}.tmp" "$url"
        mv -f "${dest}.tmp" "$dest"
    fi
    if ! printf '%s  %s\n' "$expected_sha" "$dest" | sha256sum -c -; then
        echo "SHA-256 verification failed for ${label}: ${dest}" >&2
        exit 1
    fi
}

APPIMAGETOOL="$TOOLS_DIR/appimagetool-${APPIMAGETOOL_VERSION}-x86_64.AppImage"
RUNTIME_FILE="$TOOLS_DIR/runtime-${TYPE2_RUNTIME_TAG}-x86_64"

fetch_verified_tool "$APPIMAGETOOL" "$APPIMAGETOOL_URL" "$APPIMAGETOOL_SHA256" "appimagetool ${APPIMAGETOOL_VERSION}"
fetch_verified_tool "$RUNTIME_FILE" "$TYPE2_RUNTIME_URL" "$TYPE2_RUNTIME_SHA256" "type2-runtime ${TYPE2_RUNTIME_TAG}"
chmod +x "$APPIMAGETOOL"

APPDIR="$ROOT/build/appimage/SpeedPup.AppDir"
rm -rf "$APPDIR"
mkdir -p \
    "$APPDIR/usr/bin" \
    "$APPDIR/usr/lib/speedpup" \
    "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/icons/hicolor/256x256/apps"

install -m 0755 "$ROOT/packaging/AppRun" "$APPDIR/AppRun"
install -m 0644 "$ROOT/packaging/speedpup-portable.desktop" "$APPDIR/speedpup-portable.desktop"
install -m 0644 "$ROOT/packaging/speedpup-portable.desktop" "$APPDIR/usr/share/applications/speedpup-portable.desktop"

if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$APPDIR/speedpup-portable.desktop"
fi

# Generate a 256x256 aspect-preserving desktop icon from the approved TPK logo.
QT_QPA_PLATFORM=offscreen "$PYTHON_BIN" - "$ROOT/assets/TPK-Logo.png" "$APPDIR/speedpup-portable.png" <<'PY'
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
PY

install -m 0644 "$APPDIR/speedpup-portable.png" "$APPDIR/usr/share/icons/hicolor/256x256/apps/speedpup-portable.png"
ln -s "speedpup-portable.png" "$APPDIR/.DirIcon"

cp -a "$ROOT/dist/SpeedPup/SpeedPup" "$APPDIR/usr/lib/speedpup/SpeedPup"
cp -a "$ROOT/dist/SpeedPup/_internal" "$APPDIR/usr/lib/speedpup/_internal"
ln -s "../lib/speedpup/SpeedPup" "$APPDIR/usr/bin/SpeedPup"

# Guard against bundling unrelated development or sensitive files.
UNWANTED=$(find "$APPDIR" \( \
    -iname '*mockup*' \
    -o -iname '*POLICY*.MD' \
    -o -iname '*.sqlite3*' \
    -o -iname 'portable.flag' \
    -o -iname 'retention.json' \
    -o -iname '.speedpup-storage.lock' \
    -o -iname 'test_*.py' \
\) -print)
if [ -n "$UNWANTED" ]; then
    echo "Refusing to package unexpected files in AppDir:" >&2
    printf '%s\n' "$UNWANTED" >&2
    exit 1
fi

OUTPUT="$ROOT/dist/SpeedPup-Portable-${VERSION}-linux-x86_64.AppImage"
rm -f "$OUTPUT"

# Use extract-and-run for appimagetool itself so assembly works cleanly with or without host FUSE.
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGETOOL" \
    --no-appstream \
    --runtime-file "$RUNTIME_FILE" \
    "$APPDIR" \
    "$OUTPUT"

chmod 0755 "$OUTPUT"

SIZE_BYTES=$(stat -c '%s' "$OUTPUT")
SHA256=$(sha256sum "$OUTPUT" | awk '{print $1}')
echo "Built AppImage: $OUTPUT"
echo "Size (bytes):   $SIZE_BYTES"
echo "SHA-256:        $SHA256"
