# Shared one-directory PyInstaller foundation.
from pathlib import Path

root = Path(SPECPATH).parent
a = Analysis(
    [str(root / "packaging" / "frozen_entry.py")],
    pathex=[str(root / "src")],
    datas=[(str(root / "assets" / "TPK-Logo.png"), "speedpup/assets")],
    hiddenimports=[],
    excludes=["pytest", "pip", "setuptools"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="SpeedPup",
          console=True, strip=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="SpeedPup")
