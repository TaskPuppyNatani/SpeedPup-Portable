#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
exec .packaging-venv/bin/pyinstaller --noconfirm --clean --distpath "$root/dist" --workpath "$root/build/pyinstaller" packaging/speedpup.spec
