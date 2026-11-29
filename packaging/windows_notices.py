"""Copy installed dependency license files into the distribution."""
from importlib import metadata
from pathlib import Path
import shutil
import sys

destination = Path(sys.argv[1])
for name in ("PyInstaller", "PySide6-Essentials", "shiboken6", "psutil", "altgraph",
             "pyinstaller-hooks-contrib", "packaging", "pefile", "pywin32-ctypes", "setuptools"):
    dist = metadata.distribution(name)
    files = [item for item in (dist.files or ()) if item.name.upper().startswith(("LICENSE", "COPYING", "NOTICE"))
             and ".dist-info" in str(item).lower()]
    if not files:
        print(f"No installed license file found for {name} {dist.version}; review required.")
        continue
    folder = destination / f"{name}-{dist.version}"
    for item in files:
        target = folder / Path(str(item).split(".dist-info", 1)[1].lstrip("/\\"))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(dist.locate_file(item), target)
