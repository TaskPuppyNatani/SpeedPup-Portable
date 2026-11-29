#!/usr/bin/env bash
set -euo pipefail

# Native macOS application bundle builder (independent arm64 or x86_64 builds).
# Uses Bash 3.2-compatible syntax and native macOS tools (sips, iconutil, ditto, shasum).

TARGET_ARCH=""
PYTHON_BIN="${PYTHON_BIN:-python3}"
VENV_DIR=""
METADATA_OUT=""

usage() {
    cat <<'USAGE'
Usage: packaging/build-macos.sh [--arch arm64|x86_64] [--python PATH] [--venv PATH] [--metadata-out PATH]

Builds a native macOS SpeedPup Portable.app bundle and distributable ZIP for the
current host architecture. Cross-compiling from Linux or another macOS architecture
is intentionally rejected.
USAGE
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --arch)
            shift
            if [ "$#" -eq 0 ]; then
                echo "Missing value for --arch" >&2
                exit 2
            fi
            TARGET_ARCH="$1"
            ;;
        --python)
            shift
            if [ "$#" -eq 0 ]; then
                echo "Missing value for --python" >&2
                exit 2
            fi
            PYTHON_BIN="$1"
            ;;
        --venv)
            shift
            if [ "$#" -eq 0 ]; then
                echo "Missing value for --venv" >&2
                exit 2
            fi
            VENV_DIR="$1"
            ;;
        --metadata-out)
            shift
            if [ "$#" -eq 0 ]; then
                echo "Missing value for --metadata-out" >&2
                exit 2
            fi
            METADATA_OUT="$1"
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
    shift
done

HOST_OS=$(uname -s)
if [ "$HOST_OS" != "Darwin" ]; then
    echo "Unsupported host OS: $HOST_OS. packaging/build-macos.sh must run natively on macOS." >&2
    exit 1
fi

HOST_ARCH=$(uname -m)
case "$HOST_ARCH" in
    arm64|x86_64) ;;
    *)
        echo "Unsupported macOS host architecture: $HOST_ARCH (expected arm64 or x86_64)." >&2
        exit 1
        ;;
esac

if [ -z "$TARGET_ARCH" ]; then
    TARGET_ARCH="$HOST_ARCH"
fi

case "$TARGET_ARCH" in
    arm64|x86_64) ;;
    *)
        echo "Unsupported --arch value: $TARGET_ARCH (expected arm64 or x86_64; universal2 is not enabled)." >&2
        exit 2
        ;;
esac

if [ "$TARGET_ARCH" != "$HOST_ARCH" ]; then
    echo "Architecture mismatch: requested --arch $TARGET_ARCH on native $HOST_ARCH host. Cross-compilation is disabled." >&2
    exit 1
fi

for tool in sips iconutil ditto shasum lipo otool codesign sw_vers; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "Missing required native macOS build tool: $tool" >&2
        exit 1
    fi
done

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"

if [ -z "$VENV_DIR" ]; then
    VENV_DIR="$ROOT/.packaging-venv-macos-${TARGET_ARCH}"
fi

BUILD_ROOT="$ROOT/build/macos-${TARGET_ARCH}"
WORK_DIR="$BUILD_ROOT/pyinstaller"
DIST_SUBDIR="$ROOT/dist/macos-${TARGET_ARCH}"
mkdir -p "$BUILD_ROOT" "$DIST_SUBDIR"

if [ -z "$METADATA_OUT" ]; then
    METADATA_OUT="$BUILD_ROOT/build-metadata-${TARGET_ARCH}.txt"
fi

echo "Creating isolated macOS packaging virtual environment at $VENV_DIR..."
rm -rf "$VENV_DIR"
"$PYTHON_BIN" -I -B "$ROOT/packaging/provision-python.py" "$VENV_DIR/runtime"
"$VENV_DIR/runtime/python/bin/python3" -I -m venv "$VENV_DIR"
VENV_PYTHON="$VENV_DIR/bin/python"
VENV_PIP="$VENV_DIR/bin/pip"

report="$BUILD_ROOT/wheels.json"
"$VENV_PIP" install --disable-pip-version-check --no-input --require-hashes \
    --only-binary=:all: --force-reinstall --report "$report" -r "$ROOT/packaging/requirements-macos.txt"
"$VENV_PIP" check

VERSION=$("$VENV_PYTHON" -c 'import pathlib, tomllib; print(tomllib.loads(pathlib.Path("pyproject.toml").read_text(encoding="utf-8"))["project"]["version"])')
if [ -z "$VERSION" ]; then
    echo "Could not determine project version from pyproject.toml" >&2
    exit 1
fi

# Generate multi-resolution macOS .icns icon from the approved TPK logo without altering the artwork.
ICON_WORK="$BUILD_ROOT/icon-work"
ICONSET_DIR="$ICON_WORK/speedpup-portable.iconset"
MASTER_PNG="$ICON_WORK/logo-1024.png"
ICNS_PATH="$BUILD_ROOT/speedpup-portable.icns"
rm -rf "$ICON_WORK" "$ICNS_PATH"
mkdir -p "$ICONSET_DIR"

QT_QPA_PLATFORM=offscreen "$VENV_PYTHON" - "$ROOT/assets/TPK-Logo.png" "$MASTER_PNG" <<'PY'
import sys
from PySide6.QtCore import Qt
from PySide6.QtGui import QBitmap, QGuiApplication, QImage, QPainter, QRegion

_app = QGuiApplication([])
src_path, dst_path = sys.argv[1], sys.argv[2]
source = QImage(src_path)
if source.isNull():
    raise SystemExit(f"Failed to load logo source: {src_path}")
source = source.convertToFormat(QImage.Format.Format_RGBA8888)
bounds = QRegion(QBitmap.fromImage(source.createAlphaMask())).boundingRect()
if not bounds.isEmpty():
    source = source.copy(bounds)

size = 1024
padding = 32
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
    raise SystemExit(f"Failed to save master icon PNG: {dst_path}")
PY

for px in 16 32 128 256 512; do
    sips -z "$px" "$px" "$MASTER_PNG" --out "$ICONSET_DIR/icon_${px}x${px}.png" >/dev/null
    double_px=$((px * 2))
    sips -z "$double_px" "$double_px" "$MASTER_PNG" --out "$ICONSET_DIR/icon_${px}x${px}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET_DIR" -o "$ICNS_PATH"

echo "Building SpeedPup Portable.app for macOS ${TARGET_ARCH} (version ${VERSION})..."
rm -rf "$DIST_SUBDIR" "$WORK_DIR"
mkdir -p "$DIST_SUBDIR" "$WORK_DIR"

SPEEDPUP_MACOS_TARGET_ARCH="$TARGET_ARCH" \
SPEEDPUP_MACOS_ICON="$ICNS_PATH" \
SPEEDPUP_PIP_REPORT="$report" \
"$VENV_PYTHON" -I -B -m PyInstaller \
    --noconfirm \
    --clean \
    --distpath "$DIST_SUBDIR" \
    --workpath "$WORK_DIR" \
    "$ROOT/packaging/speedpup.spec"

APP_BUNDLE="$DIST_SUBDIR/SpeedPup Portable.app"
if [ ! -d "$APP_BUNDLE" ] || [ ! -x "$APP_BUNDLE/Contents/MacOS/SpeedPup" ]; then
    echo "Expected application bundle was not created at $APP_BUNDLE" >&2
    exit 1
fi
"$PYTHON_BIN" -I -B "$ROOT/packaging/verify-sqlite.py" "$APP_BUNDLE/Contents/MacOS/SpeedPup"

# Hygiene check: ensure no development/test/user/policy artifacts leaked into the bundle.
UNWANTED=$(find "$APP_BUNDLE" \( \
    -iname '*mockup*' \
    -o -iname '*POLICY*.MD' \
    -o -iname '*.sqlite3*' \
    -o -iname 'portable.flag' \
    -o -iname 'retention.json' \
    -o -iname '.speedpup-storage.lock' \
    -o -iname 'test_*.py' \
    -o -iname '*pytest*' \
    -o -iname '*.log' \
\) -print)
if [ -n "$UNWANTED" ]; then
    echo "Refusing to archive bundle containing unexpected files:" >&2
    printf '%s\n' "$UNWANTED" >&2
    exit 1
fi

ZIP_NAME="SpeedPup-Portable-${VERSION}-macos-${TARGET_ARCH}.zip"
ZIP_PATH="$ROOT/dist/${ZIP_NAME}"
SHA_PATH="${ZIP_PATH}.sha256"
rm -f "$ZIP_PATH" "$SHA_PATH"

echo "Creating distributable ZIP with ditto: $ZIP_PATH"
ditto -c -k --sequesterRsrc --keepParent "$APP_BUNDLE" "$ZIP_PATH"

(
    cd "$ROOT/dist"
    shasum -a 256 "$ZIP_NAME" > "${ZIP_NAME}.sha256"
)

# Record native build inputs and collected runtime details.
{
    echo "=== SpeedPup Portable macOS Build Metadata ==="
    echo "Project version: $VERSION"
    echo "Target architecture: $TARGET_ARCH"
    echo "Host uname: $(uname -a)"
    echo "sw_vers:"
    sw_vers
    echo "Build tools:"
    echo "  iconutil: $(command -v iconutil)"
    echo "  sips: $(command -v sips)"
    echo "  ditto: $(command -v ditto)"
    echo "  codesign: $(command -v codesign)"
    echo "  clang/xcode-select: $(xcode-select -p 2>/dev/null || echo unavailable)"
    echo "Python and package versions:"
    "$VENV_PYTHON" - <<'PY'
import importlib.metadata as md
import platform
import sqlite3
import sys

print(f"  Python: {sys.version.splitlines()[0]} ({platform.machine()})")
print(f"  SQLite runtime: {sqlite3.sqlite_version}")
for pkg in (
    "pyinstaller",
    "pyinstaller-hooks-contrib",
    "PySide6-Essentials",
    "shiboken6",
    "psutil",
    "macholib",
    "altgraph",
    "packaging",
    "setuptools",
):
    try:
        print(f"  {pkg}: {md.version(pkg)}")
    except md.PackageNotFoundError:
        print(f"  {pkg}: NOT INSTALLED")
PY
    echo "Executable architecture (lipo -info):"
    lipo -info "$APP_BUNDLE/Contents/MacOS/SpeedPup"
    echo "Executable linked libraries (otool -L):"
    otool -L "$APP_BUNDLE/Contents/MacOS/SpeedPup"
    echo "Code signing status (codesign -dvv):"
    codesign -dvv "$APP_BUNDLE" 2>&1 || true
    echo "ZIP artifact:"
    echo "  Path: $ZIP_PATH"
    echo "  Size (bytes): $(stat -f '%z' "$ZIP_PATH")"
    echo "  SHA-256: $(cat "$SHA_PATH")"
} > "$METADATA_OUT"

cat "$METADATA_OUT"
