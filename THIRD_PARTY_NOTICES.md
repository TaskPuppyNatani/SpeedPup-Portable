# Third-party notices

## SpeedPup speed-test backend

The network measurement backend adapts the existing `speedtest.py` implementation in the SpeedPup Cinnamon project. That source identifies itself as `GPL-3.0-or-later`. The adapted backend retains compatible GPL-3.0-or-later licensing and carries its SPDX notice in the source. The original file contains no separate copyright line.

The new desktop application does not depend on Cinnamon or the Cinnamon desklet at runtime.

## Frozen distributions

The frozen runtime uses Astral Python Build Standalone CPython 3.12.16.
The bundled CPython license includes the PSF and historical Python terms.
SQLite 3.54.1 is public domain. The package records the exact runtime
archive and digest in its build provenance.

- [CPython license and embedded notices](https://docs.python.org/3.12/license.html)
- [Astral build recipes and patches, release 20261123](https://github.com/astral-sh/python-build-standalone/tree/20261123)
- [SQLite copyright and public-domain statement](https://sqlite.org/copyright.html)

SpeedPup uses Qt, PySide6 and Shiboken from the Qt for Python 6.12.0
distribution. The LGPL-covered libraries are dynamically loaded. Qt and
the bindings also include code subject to separate upstream terms.
The GPL and LGPL texts accompany the frozen package. The release review
lists the applicable notices and corresponding source for the actual
modules, plugins and their embedded dependencies. See the packaged
`QT-LIBRARY-REPLACEMENT.md` for library replacement.

- [Qt licensing](https://doc.qt.io/qt-6/licensing.html)
- [Third-party code in Qt](https://doc.qt.io/qt-6/licenses-used-in-qt.html)
- [Qt for Python licenses and attributions](https://doc.qt.io/qtforpython-6/licenses.html)
- [Qt LGPL obligations](https://www.qt.io/development/open-source-lgpl-obligations)

The psutil 7.2.2 copyright and BSD license and PyInstaller 6.22.0
COPYING text accompany the package. PyInstaller's license includes the
bootloader exception for frozen applications. The Linux AppImage includes
the AppImage Type 2 runtime from tag `20251108`; its upstream MIT license
accompanies the AppImage. The runtime's bundled dependencies retain
their own terms. AppImage assembly tooling is recorded as a build input.

- [psutil license](https://github.com/giampaolo/psutil/blob/release-7.2.2/LICENSE)
- [PyInstaller license and exception](https://pyinstaller.org/en/stable/license.html)
- [AppImage runtime license, tag 20251108](https://github.com/AppImage/type2-runtime/blob/20251108/LICENSE)

The release review and build inventory account for additional collected
libraries and corresponding-source archives. A development package's
inventory shows what was collected and can be used to prepare that review.
