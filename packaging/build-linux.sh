#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
if [ "$(uname -s):$(uname -m)" != Linux:x86_64 ]; then
    echo "A native Linux x86-64 host is required." >&2
    exit 1
fi
build_env=$(mktemp -d "${TMPDIR:-/tmp}/speedpup-linux-python.XXXXXXXX")
trap 'rm -rf "$build_env"' EXIT
bootstrap=${PYTHON_BIN:-python3}
"$bootstrap" -I -B packaging/provision-python.py "$build_env/runtime"
"$build_env/runtime/python/bin/python3" -I -m venv "$build_env/venv"
python="$build_env/venv/bin/python"
report="$build_env/wheels.json"
"$python" -I -m pip install --disable-pip-version-check --no-input --require-hashes \
    --only-binary=:all: --force-reinstall --report "$report" -r packaging/requirements-linux.txt
"$python" -I -m pip check
mkdir -p "$root/build"
QT_QPA_PLATFORM=offscreen "$python" -I -B packaging/linux-icon.py assets/TPK-Logo.png "$root/build/speedpup-portable.png"
SPEEDPUP_PIP_REPORT="$report" "$python" -I -B -m PyInstaller --noconfirm --clean \
    --distpath "$root/dist" --workpath "$root/build/pyinstaller" packaging/speedpup.spec
"$bootstrap" -I -B packaging/verify-sqlite.py "$root/dist/SpeedPup/SpeedPup"
