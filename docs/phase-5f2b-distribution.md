# Phase 5F.2B — Distribution compliance and provenance

## What is recorded

The native builders keep the Phase 5F.2A CPython archive and SQLite checks.
The packaging venvs exclude system site packages. The three requirements
files pin the existing versions and SHA-256 hashes of the selected PyPI
wheels. Pip requires hashes and binary wheels and records the actual
selection. The package records wheel filenames, SHA-256 values, the
lock digest, the Git source commit and dirty state, the pinned CPython
input, and host-tool fingerprints. PyInstaller supplies the collected
native input paths and embedded Python module inventory. Native input
records retain the source filename and hash with a build origin category,
without including the builder's absolute path. The AppImage additionally
records the assembly tool and Type 2 runtime pins.

The mandatory `.sha256` sidecar must name the artifact being verified.
The AppImage verifier checks the pinned executable runtime prefix before
running extraction. It normalizes only the reserved MD5 field written by
appimagetool. ZIP and AppImage checks also reject development files,
history databases and sidecars, and escaping or broken filesystem links
in the inspected payload. The Windows portable marker is intentional.

## Licensing and corresponding source

The shared packaging stage includes the project GPL, upstream CPython,
psutil, PyInstaller and LGPL texts, the third-party notices, and Qt library
replacement instructions. The AppImage also includes the Type 2 runtime
license. These materials live under `_internal/distribution` in the
one-directory runtime and `Contents/Resources/distribution` on macOS.
PyInstaller includes them before bundle signing.

Review the exact per-target inventory printed by the development verifier.
The wheel license metadata and main project licenses do not cover every
transitively bundled file. Use the Qt and Qt for Python attribution
records for the precise Qt release and modules. Check the shipped Qt
plugins, ICU and other embedded or separately bundled components, the
CPython supplier's dependencies and patches, the Windows redistributable
DLL terms, the Linux host package notices and source packages for
collected libraries, and the Type 2 runtime build recipe for its embedded
libraries. Include each applicable copyright attribution and license
text. [Project third-party notices](../THIRD_PARTY_NOTICES.md)

Prepare exact corresponding source, including patches and build or
installation scripts, for the project and the redistributed components
whose licenses require it. For LGPL components, include the versions,
configuration and modifications needed to rebuild the shipped libraries.
Have the source archives available alongside the binary download without
an additional charge. Make the source URLs in the shipped review usable
when the binaries are offered and retain the source for the required
distribution period. The verifier hashes local copies of those archives.
It does not publish the files or attest that advertised URLs are live.

Use the packaged [Qt replacement instructions](../packaging/QT-LIBRARY-REPLACEMENT.md)
to test loading a compatible replacement on each final platform. This
includes a workable local path on macOS under the final signing settings.

### Review input format

Set `SPEEDPUP_DISTRIBUTION_REVIEW` to a directory with `review.json` and
the referenced `review-materials/*.txt` or `*.md` files before building
the reviewed artifact. Use a separate review for each actual target and
source commit. The manifest uses these fields:

| Field | Contents |
|---|---|
| `source_commit`, `target` | Exact values printed in the build inventory |
| `components` | Object keyed by component ID. Include `speedpup`, `cpython`, `sqlite`, `qt`, `pyside6`, `shiboken6`, `psutil`, `pyinstaller`, and `appimage-runtime` on Linux. Add IDs for other shipped components. |
| Each component's `license`, `upstream`, `licenses`, `notice` | Applicable license terms, authoritative HTTPS reference, array of shipped license paths, and a shipped attribution notice path. Paths are relative to the distribution directory. |
| Each component's `files` | Exact relative payload paths from the inventory. A path can be shared by multiple records, for example when SQLite is statically linked into CPython. Include `@appimage-runtime` for the AppImage runtime and its embedded components. |
| Each component's `native_inputs`, `python_modules` | Map of reviewed native-input names to their SHA-256 values, and array of reviewed top-level embedded module names. Use the values printed in the inventory. |
| Each component's `source_required`, `source` | Boolean based on the actual terms. When source is required, provide `source` with `archive` relative to the local source directory, `sha256`, and public HTTPS `url`. An archive can contain multiple subcomponents. |

The release verifier requires the review to cover every payload path,
collected native input and top-level embedded Python module. It rejects
missing notices, changed native inputs, a dirty release build, and missing
or mismatched source archives. The reviewer still determines which
terms apply and whether the source is complete. Never classify a library
solely by its filename or assume it inherits the application's license.

## Native verification

Use the native build commands and unique, external logs in
[Phase 5F.2A](phase-5f2a-sqlite-runtime.md). For inventory gathering on a
development build, add `--development` on macOS or `-Development` on
Windows. The Linux builder produces its development inventory as part of
AppImage assembly. Development mode still requires checksums and checks
packaged contents, but leaves the release review gate open.

For final verification, use a clean reviewed build and set
`SPEEDPUP_RELEASE_SOURCES` to the directory containing the corresponding
source archives. Run the native Windows and macOS verifiers without a
development switch. For Linux, verify the completed AppImage from the
repository root:

```bash
set -o pipefail
logs=$(mktemp -d /tmp/speedpup-distribution.XXXXXXXX)
SPEEDPUP_RELEASE_SOURCES=/absolute/path/to/release-sources \
    python3 -I -B packaging/distribution.py appimage \
    dist/SpeedPup-Portable-0.1.0-linux-x86_64.AppImage 2>&1 | tee "$logs/appimage-verify.log"
```

Retain the native inventory, source and binary checksums, and replacement
test results. Final review records, publication of source archives, and
native acceptance of the final Windows and macOS ZIPs are separate
release steps. These inputs improve traceability without asserting
bit-for-bit reproduction.
