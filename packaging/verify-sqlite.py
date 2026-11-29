"""Run the packaged GUI executable's early SQLite probe with a deadline."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory


def main(executable: Path) -> int:
    with TemporaryDirectory(prefix="speedpup-sqlite-") as directory:
        report_file = Path(directory) / "probe.json"
        environment = os.environ.copy()
        # Any accidental fall-through into normal startup must stay isolated.
        environment["SPEEDPUP_DATA_DIR"] = str(Path(directory) / "storage")
        try:
            process = subprocess.Popen(
                [str(executable.resolve()), "--speedpup-verify-sqlite", str(report_file)],
                cwd=directory, env=environment, start_new_session=os.name == "posix",
            )
            try:
                status = process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                # An extract-and-run AppImage starts the frozen executable as a child.
                if os.name == "posix":
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                else:
                    process.kill()
                process.wait(timeout=5)
                raise
            if report_file.stat().st_size > 8192:
                raise ValueError("Report exceeds size limit.")
            report = json.loads(report_file.read_text(encoding="utf-8"))
        except (OSError, ValueError, subprocess.TimeoutExpired):
            print("Frozen SQLite verification failed: no usable probe report.", file=sys.stderr)
            return 1
        print(json.dumps(report, indent=2))
        if status or not isinstance(report, dict) or report.get("verified") is not True:
            print(f"Frozen SQLite verification failed (probe exit {status}).", file=sys.stderr)
            return 1
        if Path(environment["SPEEDPUP_DATA_DIR"]).exists():
            print("Frozen SQLite probe unexpectedly initialized application storage.", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: verify-sqlite.py FROZEN_EXECUTABLE")
    raise SystemExit(main(Path(sys.argv[1])))
