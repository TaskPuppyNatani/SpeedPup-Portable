# SpeedPup Portable

SpeedPup Portable is a standalone desktop application for real network speed measurements and evidence-based diagnostics. It is separate from the SpeedPup Cinnamon desklet and does not change system network settings.

## Current functionality

- Native PySide6 interface based on the approved mockup, including the original transparent TaskPuppyKreations logo.
- LibreSpeed server discovery, automatic lowest-latency selection, manual server selection and refresh.
- HTTP latency, download and upload measurements with live sampled throughput, cancellation and error reporting.
- Passive live monitoring of a selected interface, with a rolling traffic chart, session totals, and pause/resume controls.
- Quick, Standard, and Full diagnostics with latency, jitter, packet loss, DNS checks, and evidence-based recommendations. Full adds loaded latency and bufferbloat analysis.
- Local History with search, deletion, retention, and CSV, JSON, and text-report export. Analysis shows historical charts, statistics, and evidence-qualified observations.

Version 0.1.0 is in release preparation. Linux AppImage and Windows ZIP development builds passed native interactive acceptance. macOS Apple Silicon and Intel development builds passed hosted builds and automated artifact verification. Final release verification remains pending. Native macOS interactive acceptance and public signing and notarization remain pending separately from Linux and Windows.

## Development setup

Requirements: Python 3.11 or newer. The application does not require administrator privileges.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m speedpup
```

The installed command `speedpup-portable` is also available in the active environment. Assets are resolved from the project and installed data paths, so launching from another working directory works.

Run the test suite after installing the development dependencies:

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

On Windows PowerShell, use `.venv\Scripts\python.exe` and set `$env:QT_QPA_PLATFORM = "offscreen"` before running `-m pytest -q`.

## Measurement and privacy

The app contacts the LibreSpeed server-list endpoint when the user refreshes servers or starts a test. A test transfers data to the selected public volunteer server. HTTP latency is measured with requests to the server's empty response endpoint; it is not ICMP ping. Download Mbps uses received bytes and upload Mbps counts completed payloads accepted with a successful HTTP response, divided by elapsed transfer time using decimal megabits. No analytics, accounts, telemetry, background service, or automatic bandwidth test is used.

Diagnostics run only when requested. Quick and Standard use lightweight probes. Full normally takes about 1–3 minutes and requires confirmation before load traffic. Light, Standard, and Extended budgets allow up to 24, 128, and 256 MiB per direction, respectively. Standard is the default. Actual consumption can be lower, and discovery and network overhead are additional. Quick and Standard do not generate saturation traffic.

Full measures unloaded baseline latency, latency during download and upload, and recovery. A bufferbloat grade is estimated only with sufficient valid samples and sustained load in both directions. It describes the observed load, which does not establish that the connection was saturated. Insufficient coverage or load failures can leave the grade unavailable. [Measurement method and grading thresholds](docs/phase-3c2-bufferbloat.md)

## Live Monitor

Live Monitor reads local interface counters using `psutil`. Start it explicitly, choose Automatic or a specific interface, and select a sampling interval of 0.5, 1, 2, or 5 seconds. The monitor continues across pages, including during a speed test; it produces no probe traffic of its own. Refresh discovers interfaces without starting monitoring.

Rates use raw per-interface byte deltas divided by actual monotonic elapsed time, in decimal Mbps. The chart keeps a bounded five-minute history and leaves gaps where a rate is unavailable. Values show current traffic through one adapter, not internet capacity. Session totals count valid observed deltas while monitoring is active, in decimal bytes; traffic across counter resets, missing data or unusually delayed samples is omitted. Pausing excludes traffic during the pause, resuming establishes a fresh baseline, and Reset clears session totals and chart history. Choosing another interface starts a new session; OS counters are never changed.

The monitor compares elapsed wall time with monotonic time to detect suspend or clock discontinuities, and drops the affected interval when they differ by more than 0.05 seconds. It also drops samples more than 0.25 seconds later than the configured interval. Wall-clock adjustments or scheduling delays may conservatively produce a gap. On platforms where monotonic time advances during suspend, sleep that begins and ends between scheduled samples may not be detected; no platform-specific resume notification is currently used.

Automatic mode prefers the active default-route interface when it can be determined locally, including a VPN or virtual adapter. If routing information is unavailable or cannot be matched to an active adapter, it keeps the current eligible adapter or selects a deterministic active non-loopback fallback. A default route does not guarantee internet connectivity. Manual selection remains in effect if that adapter disappears. The interface operational state and reported link speed do not establish internet connectivity or measured capacity. Gateway, Wi-Fi SSID, signal strength, and reliable connection type are shown as unavailable when unsupported. Interface details and session history are not persisted.

Route discovery reads local Linux routing tables, queries the macOS route utility, or reads Windows NetTCPIP route and interface metrics. It prefers an IPv4 default when both IPv4 and IPv6 defaults exist; IPv6 is used when no IPv4 default is available. Periodic route refresh runs separately from sampling; initial discovery may take a few seconds. Platform route queries can be unavailable or ambiguous, so the fallback remains necessary.

## Using a distribution

These instructions describe the intended 0.1.0 packages. Final package verification remains pending. Keep the provided checksum file beside the package and verify it before opening the package.

### Linux x86-64 AppImage

From the directory containing the AppImage and its checksum:

```bash
sha256sum -c SpeedPup-Portable-0.1.0-linux-x86_64.AppImage.sha256 &&
chmod +x SpeedPup-Portable-0.1.0-linux-x86_64.AppImage &&
./SpeedPup-Portable-0.1.0-linux-x86_64.AppImage
```

If FUSE is unavailable, prefix the launch command with `APPIMAGE_EXTRACT_AND_RUN=1`. The oldest supported Linux distribution and library versions have not yet been established. [Linux packaging notes](docs/phase-5c3-appimage.md)

### Windows x86-64 portable ZIP

Before launching SpeedPup, install the supported x64 Microsoft Visual C++
v14 Redistributable if it is missing or outdated. Each Windows machine
that runs the portable ZIP needs this system prerequisite.
[Microsoft’s official runtime download](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist#latest-supported-redistributable-version)

In PowerShell, from the directory containing the ZIP and its checksum:

```powershell
$zip = 'SpeedPup-Portable-0.1.0-windows-x86_64.zip'
$expected = ((Get-Content "$zip.sha256" -Raw).Trim() -split '\s+')[0]
$actual = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actual -ne $expected.ToLowerInvariant()) { throw 'Checksum mismatch. Do not extract the ZIP.' }
Expand-Archive -LiteralPath $zip -DestinationPath './SpeedPup-Portable'
```

Open the extracted `SpeedPup` directory and run `SpeedPup.exe`. Keep `SpeedPupWorker.exe` and the `_internal` directory with it. The ZIP includes `portable.flag` and starts in portable storage mode. Supported Windows versions and final frozen host-command and worker checks remain to be established. The development build is unsigned. Windows may show publisher or SmartScreen warnings for an unsigned download. [Windows packaging notes](docs/phase-5d-windows-packaging.md)

### macOS Apple Silicon and Intel

Choose the `macos-arm64` ZIP for Apple Silicon or `macos-x86_64` for Intel. In Terminal, change to the directory containing the selected ZIP and checksum:

```bash
shasum -a 256 -c SpeedPup-Portable-0.1.0-macos-arm64.zip.sha256
```

For Intel, replace `arm64` with `x86_64` in the filename. Continue only if the checksum reports success. Extract the ZIP and open `SpeedPup Portable.app` in Finder. Move the app to a stable location before using portable storage. Development builds are ad-hoc signed and are not Developer ID signed or notarized. macOS Gatekeeper can prevent them from opening or run them from a translocated location. Native Finder acceptance and final public signing and notarization checks remain pending for both architectures. The bundle declares macOS 14.0 as a candidate minimum, but that minimum has not been verified. [macOS packaging notes](docs/phase-5e1-macos-packaging.md)

## Storage and privacy

Settings and History display the selected storage mode and location:

- **Standard** uses the current user's application-data directory. On Linux this is `$XDG_DATA_HOME/speedpup-portable` or `~/.local/share/speedpup-portable`. On Windows it is normally `%LOCALAPPDATA%/TaskPuppyKreations/SpeedPup Portable`. On macOS it is `~/Library/Application Support/SpeedPup Portable`.
- **Portable** uses `SpeedPup-data` beside the outer AppImage, `SpeedPup.exe`, or macOS `.app` when a regular `portable.flag` is beside that artifact. For an AppImage or macOS app, create the marker in the same directory. Restart after changing the marker.
- **Override** takes precedence when `SPEEDPUP_DATA_DIR` is set to a nonblank absolute directory path before launch. An invalid or inaccessible override is reported instead of silently selecting another location.

Switching modes does not move or merge existing history. Portable storage requires a writable local single-host filesystem with working locking, SQLite WAL and sidecars, and atomic settings replacement. Broad removable-media compatibility has not been established. Close SpeedPup before moving or ejecting its data, and keep database sidecars with the database. Creating a new export requires a destination that supports hard links. FAT32 and exFAT on Windows require another export destination. [Storage details and limitations](docs/phase-5b-storage.md)

Speed tests and diagnostics contact the selected servers and diagnostic targets. The server can observe your public network address and test traffic. Live Monitor is passive. SpeedPup stores completed measurements and settings locally without encryption. History can include sanitized server and interface context, an explicitly configured diagnostic target or resolver, and measurement results. Exported files also contain the selected results. Review reports and exports before sharing them. Live Monitor session history is not persisted. [History privacy details](docs/phase-4a-history-storage.md)

Release packaging pins a corrected SQLite runtime for the documented WAL-reset issue and checks the runtime loaded by the frozen application. Final distribution checks remain pending. [SQLite runtime and verification](docs/phase-5f2a-sqlite-runtime.md)

## License

The software is distributed under GNU GPL version 3 or later. See [LICENSE](LICENSE). TaskPuppyKreations branding and the supplied logo are separate from the software license. The test backend is based on the earlier GPL-3.0-or-later SpeedPup implementation; see [third-party notices](THIRD_PARTY_NOTICES.md).

Distribution packages include license materials and require a component and corresponding-source review before public release. The required corresponding source and build materials must be made available with the binary packages. Classification and publication are pending. Qt, PySide6, Shiboken, and other bundled components retain their applicable terms. [Distribution licensing and source requirements](docs/phase-5f2b-distribution.md) · [Qt library replacement](packaging/QT-LIBRARY-REPLACEMENT.md)
