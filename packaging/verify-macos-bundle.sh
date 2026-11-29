#!/usr/bin/env bash
set -euo pipefail

# Native macOS automated artifact verification script (Phase 5E.2).
# Exercises the built SpeedPup Portable.app and ZIP using disposable storage only.
# NOTE: Offscreen Qt startup checks do not substitute for interactive Finder/Cocoa/Gatekeeper acceptance.

APP_BUNDLE=""
ZIP_PATH=""
EXPECTED_ARCH=""
review_mode=""
LOG_DIR=""

usage() {
    cat <<'USAGE'
Usage: packaging/verify-macos-bundle.sh --app PATH --zip PATH --arch arm64|x86_64 [--log-dir DIR] [--development]
USAGE
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --development)
            review_mode="--development"
            ;;
        --app)
            shift
            APP_BUNDLE="${1:-}"
            ;;
        --zip)
            shift
            ZIP_PATH="${1:-}"
            ;;
        --arch)
            shift
            EXPECTED_ARCH="${1:-}"
            ;;
        --log-dir)
            shift
            LOG_DIR="${1:-}"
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

if [ -z "$APP_BUNDLE" ] || [ -z "$ZIP_PATH" ] || [ -z "$EXPECTED_ARCH" ]; then
    usage >&2
    exit 2
fi

if [ "$(uname -s)" != "Darwin" ]; then
    echo "verify-macos-bundle.sh must run natively on macOS." >&2
    exit 1
fi

HOST_ARCH=$(uname -m)
if [ "$HOST_ARCH" != "$EXPECTED_ARCH" ]; then
    echo "Runner architecture mismatch: host is $HOST_ARCH, expected $EXPECTED_ARCH." >&2
    exit 1
fi

TMP_ROOT=$(mktemp -d "${TMPDIR:-/tmp}/speedpup-macos-verify.XXXXXXXX")
trap 'rm -rf "$TMP_ROOT"' EXIT

if [ -n "$LOG_DIR" ]; then
    mkdir -p "$LOG_DIR"
fi

echo "=== 1. Bundle structure & Info.plist metadata ==="
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
python3 -I -B "$script_dir/distribution.py" zip "$ZIP_PATH" macos
EXE="$APP_BUNDLE/Contents/MacOS/SpeedPup"
PLIST="$APP_BUNDLE/Contents/Info.plist"
test -d "$APP_BUNDLE"
test -x "$EXE"
test -f "$PLIST"
test -d "$APP_BUNDLE/Contents/Frameworks"
test -f "$APP_BUNDLE/Contents/Resources/speedpup-portable.icns"

COCOA_PLUGIN=$(find "$APP_BUNDLE" -name 'libqcocoa.dylib' -print | head -n 1)
if [ -z "$COCOA_PLUGIN" ]; then
    echo "FAILED: Cocoa Qt platform plugin (libqcocoa.dylib) not found in bundle." >&2
    exit 1
fi
echo "Cocoa plugin: $COCOA_PLUGIN"

LOGO_ASSET=$(find "$APP_BUNDLE" -path '*/speedpup/assets/TPK-Logo.png' -print | head -n 1)
if [ -z "$LOGO_ASSET" ]; then
    echo "FAILED: TPK-Logo.png runtime asset not found in bundle." >&2
    exit 1
fi
echo "Logo asset: $LOGO_ASSET"

BUNDLE_NAME=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleName' "$PLIST")
BUNDLE_ID=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$PLIST")
BUNDLE_VER=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$PLIST")
BUNDLE_EXE=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$PLIST")
MIN_SYS=$(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$PLIST")
echo "Info.plist: Name='$BUNDLE_NAME' ID='$BUNDLE_ID' Version='$BUNDLE_VER' Exe='$BUNDLE_EXE' MinOS='$MIN_SYS'"
test "$BUNDLE_NAME" = "SpeedPup Portable"
test "$BUNDLE_ID" = "com.taskpuppykreations.speedpup-portable"
test "$BUNDLE_EXE" = "SpeedPup"

echo "=== 2. Architecture consistency & native dependencies ==="
EXE_ARCHS=$(lipo -archs "$EXE")
echo "Main executable archs: $EXE_ARCHS"
test "$EXE_ARCHS" = "$EXPECTED_ARCH"

COCOA_ARCHS=$(lipo -archs "$COCOA_PLUGIN")
echo "Cocoa plugin archs: $COCOA_ARCHS"
case " $COCOA_ARCHS " in
    *" $EXPECTED_ARCH "*) ;;
    *)
        echo "FAILED: Cocoa plugin lacks expected $EXPECTED_ARCH slice ($COCOA_ARCHS)" >&2
        exit 1
        ;;
esac

echo "--- otool -L SpeedPup ---"
otool -L "$EXE"
echo "--- otool -L libqcocoa.dylib ---"
otool -L "$COCOA_PLUGIN"

echo "=== 3. Code signing verification (development / ad-hoc status) ==="
codesign --verify --deep --strict --verbose=2 "$APP_BUNDLE"
codesign -dvv "$APP_BUNDLE" 2>&1 || true

echo "=== 4. Bundle hygiene ==="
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
    echo "FAILED: unexpected files inside bundle:" >&2
    printf '%s\n' "$UNWANTED" >&2
    exit 1
fi
echo "Bundle hygiene: CLEAN"

echo "=== 5. Relocated bundle worker checks (unrelated CWD, portable.flag present) ==="
mkdir -p "$TMP_ROOT/cwd" "$TMP_ROOT/relocated" "$TMP_ROOT/home-worker"
ditto "$APP_BUNDLE" "$TMP_ROOT/relocated/SpeedPup Portable.app"
touch "$TMP_ROOT/relocated/portable.flag"
REL_APP="$TMP_ROOT/relocated/SpeedPup Portable.app"
REL_EXE="$REL_APP/Contents/MacOS/SpeedPup"

echo "--- 5a. Frozen DNS worker (localhost) ---"
DNS_OUT=$(cd "$TMP_ROOT/cwd" && env -u SPEEDPUP_DATA_DIR HOME="$TMP_ROOT/home-worker" "$REL_EXE" --speedpup-worker system-dns localhost 2>"$TMP_ROOT/dns.err")
echo "DNS stdout=$DNS_OUT stderr=$(cat "$TMP_ROOT/dns.err")"
python3 -c 'import sys; v = float(sys.argv[1].strip()); assert 0.0 <= v < 3000.0' "$DNS_OUT"
test ! -e "$TMP_ROOT/relocated/SpeedPup-data"
test ! -e "$TMP_ROOT/home-worker/Library/Application Support/SpeedPup Portable"

echo "--- 5b. Frozen Load worker (localhost server rejected by public-address validation) ---"
SERVER_JSON='{"id":"1","name":"Local","sponsorName":"Test","server":"http://127.0.0.1:1/","pingURL":"http://127.0.0.1:1/empty","dlURL":"http://127.0.0.1:1/garbage","ulURL":"http://127.0.0.1:1/empty"}'
LOAD_OUT=$(cd "$TMP_ROOT/cwd" && printf '%s' "$SERVER_JSON" | env -u SPEEDPUP_DATA_DIR HOME="$TMP_ROOT/home-worker" SPEEDPUP_DIAGNOSTIC_SERVER_STDIN=1 "$REL_EXE" --speedpup-worker load download 24 2>"$TMP_ROOT/load.err")
echo "Load stderr=$(cat "$TMP_ROOT/load.err")"
python3 -c '
import json, sys
lines = [json.loads(l) for l in sys.argv[1].splitlines() if l.strip()]
assert lines and lines[0].get("kind") == "server" and lines[0]["server"]["id"] == "1"
done = lines[-1]
assert done.get("kind") == "done" and done.get("bytes") == 0 and done.get("accepted") == 0
assert any("no public network address" in e.lower() for e in done.get("errors", [])), done
print("Verified load worker JSON protocol + public-address rejection:", done["errors"][0])
' "$LOAD_OUT"
test ! -e "$TMP_ROOT/relocated/SpeedPup-data"

echo "--- 5c. Frozen Load worker (malformed stdin) ---"
set +e
BAD_LOAD_OUT=$(cd "$TMP_ROOT/cwd" && printf '%s' '{not-json' | env -u SPEEDPUP_DATA_DIR HOME="$TMP_ROOT/home-worker" SPEEDPUP_DIAGNOSTIC_SERVER_STDIN=1 "$REL_EXE" --speedpup-worker load download 24 2>"$TMP_ROOT/badload.err")
BAD_LOAD_RC=$?
set -e
echo "Bad stdin rc=$BAD_LOAD_RC stdout=$BAD_LOAD_OUT stderr=$(cat "$TMP_ROOT/badload.err")"
test "$BAD_LOAD_RC" -ne 0
python3 -c '
import json, sys
lines = [json.loads(l) for l in sys.argv[1].splitlines() if l.strip()]
assert lines and any(item.get("kind") == "error" for item in lines)
assert "{not-json" not in sys.argv[1]
' "$BAD_LOAD_OUT"
test ! -e "$TMP_ROOT/relocated/SpeedPup-data"

echo "--- 5d. Invalid worker mode and invalid arguments ---"
set +e
(cd "$TMP_ROOT/cwd" && env -u SPEEDPUP_DATA_DIR HOME="$TMP_ROOT/home-worker" "$REL_EXE" --speedpup-worker bogus foo >"$TMP_ROOT/inv1.out" 2>"$TMP_ROOT/inv1.err")
INV1_RC=$?
(cd "$TMP_ROOT/cwd" && env -u SPEEDPUP_DATA_DIR HOME="$TMP_ROOT/home-worker" "$REL_EXE" --speedpup-worker load download 999 >"$TMP_ROOT/inv2.out" 2>"$TMP_ROOT/inv2.err")
INV2_RC=$?
set -e
echo "Invalid mode rc=$INV1_RC stderr=$(cat "$TMP_ROOT/inv1.err")"
echo "Invalid size rc=$INV2_RC stderr=$(cat "$TMP_ROOT/inv2.err")"
test "$INV1_RC" -eq 2
test "$INV2_RC" -eq 2
test ! -e "$TMP_ROOT/relocated/SpeedPup-data"

echo "--- 5e. Worker termination & cleanup ---"
python3 - "$REL_EXE" "$TMP_ROOT/cwd" "$TMP_ROOT/home-worker" <<'PY'
import os, subprocess, sys, time
exe, cwd, home = sys.argv[1], sys.argv[2], sys.argv[3]
env = os.environ.copy()
env.pop("SPEEDPUP_DATA_DIR", None)
env["HOME"] = home
env["SPEEDPUP_DIAGNOSTIC_SERVER_STDIN"] = "1"
# Keep stdin open without EOF so load worker waits on stdin, then terminate & reap cleanly.
proc = subprocess.Popen(
    [exe, "--speedpup-worker", "load", "download", "24"],
    cwd=cwd,
    env=env,
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
)
time.sleep(0.5)
assert proc.poll() is None, f"Worker exited unexpectedly early with {proc.returncode}"
proc.terminate()
try:
    proc.wait(timeout=5)
except subprocess.TimeoutExpired:
    proc.kill()
    proc.wait(timeout=5)
if proc.stdin:
    proc.stdin.close()
if proc.stdout:
    proc.stdout.close()
if proc.stderr:
    proc.stderr.close()
print("Worker terminated and reaped cleanly with code:", proc.returncode)
PY

echo "=== 6. Offscreen Qt startup & storage placement (NOT native Finder/Cocoa acceptance) ==="
mkdir -p "$TMP_ROOT/std-home" "$TMP_ROOT/port-home" "$TMP_ROOT/ov-home" "$TMP_ROOT/override/SpeedPup-data"

run_offscreen_and_stop() {
    local label="$1"
    local wait_file="$2"
    shift 2
    echo "--- $label ---"
    (cd "$TMP_ROOT/cwd" && "$@" >"$TMP_ROOT/${label}.out" 2>"$TMP_ROOT/${label}.err") &
    local pid=$!
    local ok=0
    if [ -n "$wait_file" ]; then
        local i=0
        while [ "$i" -lt 80 ]; do
            if [ -f "$wait_file" ]; then
                ok=1
                break
            fi
            if ! kill -0 "$pid" 2>/dev/null; then
                break
            fi
            sleep 0.1
            i=$((i + 1))
        done
    else
        sleep 2
        if kill -0 "$pid" 2>/dev/null; then
            ok=1
        fi
    fi
    sleep 0.2
    kill -TERM "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    echo "stdout=$(cat "$TMP_ROOT/${label}.out")"
    echo "stderr=$(cat "$TMP_ROOT/${label}.err")"
    if [ "$ok" -ne 1 ]; then
        echo "FAILED: $label did not reach expected state ($wait_file)" >&2
        exit 1
    fi
}

# 6a. Standard storage (no portable.flag)
rm -f "$TMP_ROOT/relocated/portable.flag"
run_offscreen_and_stop "6a-standard" "" \
    env -u SPEEDPUP_DATA_DIR HOME="$TMP_ROOT/std-home" QT_QPA_PLATFORM=offscreen "$REL_EXE"
test ! -e "$TMP_ROOT/relocated/SpeedPup-data"
test ! -e "$TMP_ROOT/cwd/SpeedPup-data"
test ! -e "$REL_APP/Contents/MacOS/SpeedPup-data"
test ! -e "$REL_APP/Contents/Frameworks/SpeedPup-data"

# 6b. Portable storage beside outer SpeedPup Portable.app
touch "$TMP_ROOT/relocated/portable.flag"
run_offscreen_and_stop "6b-portable" "$TMP_ROOT/relocated/SpeedPup-data/history.sqlite3" \
    env -u SPEEDPUP_DATA_DIR HOME="$TMP_ROOT/port-home" QT_QPA_PLATFORM=offscreen "$REL_EXE"
test -f "$TMP_ROOT/relocated/SpeedPup-data/.speedpup-storage.lock"
test ! -e "$TMP_ROOT/port-home/Library/Application Support/SpeedPup Portable"
test ! -e "$REL_APP/Contents/MacOS/SpeedPup-data"
python3 -c '
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
conn.close()
print("Portable SQLite journal_mode:", mode)
assert mode.lower() == "wal"
' "$TMP_ROOT/relocated/SpeedPup-data/history.sqlite3"

# 6c. Explicit SPEEDPUP_DATA_DIR override takes precedence over portable.flag
rm -rf "$TMP_ROOT/relocated/SpeedPup-data"
run_offscreen_and_stop "6c-override" "$TMP_ROOT/override/SpeedPup-data/history.sqlite3" \
    env SPEEDPUP_DATA_DIR="$TMP_ROOT/override/SpeedPup-data" HOME="$TMP_ROOT/ov-home" QT_QPA_PLATFORM=offscreen "$REL_EXE"
test ! -e "$TMP_ROOT/relocated/SpeedPup-data"
test ! -e "$TMP_ROOT/ov-home/Library/Application Support/SpeedPup Portable"

echo "=== 7. Distributable ZIP checksum & extraction integrity ==="
mkdir -p "$TMP_ROOT/unzipped"
ditto -x -k "$ZIP_PATH" "$TMP_ROOT/unzipped"
test -d "$TMP_ROOT/unzipped/SpeedPup Portable.app"
test -x "$TMP_ROOT/unzipped/SpeedPup Portable.app/Contents/MacOS/SpeedPup"
codesign --verify --deep --strict --verbose=2 "$TMP_ROOT/unzipped/SpeedPup Portable.app"
python3 -I -B "$script_dir/distribution.py" tree "$TMP_ROOT/unzipped/SpeedPup Portable.app" macos ${review_mode:+"$review_mode"}
python3 -I -B "$script_dir/verify-sqlite.py" "$TMP_ROOT/unzipped/SpeedPup Portable.app/Contents/MacOS/SpeedPup"

if [ -n "$review_mode" ]; then
    echo "Automated macOS development checks passed ($EXPECTED_ARCH)."
else
    echo "Automated macOS release artifact checks passed ($EXPECTED_ARCH)."
fi
