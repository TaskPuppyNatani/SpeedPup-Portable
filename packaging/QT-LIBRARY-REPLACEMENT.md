# Qt library replacement

SpeedPup uses dynamically loaded Qt libraries, PySide6 bindings, and
Shiboken. For the LGPL-covered portions, you may modify or replace the
libraries and reverse engineer the application as needed to debug those
modifications. See the included LGPL and GPL texts, third-party notices,
and the release's review record for source and component details.

1. Close SpeedPup and work on a disposable application copy. Use a separate
   `SPEEDPUP_DATA_DIR` so the copy does not open your usual history.
2. Build a compatible version of the library from the corresponding source.
   Match the CPU architecture, Qt version and ABI, Python ABI for bindings,
   and dependencies of the packaged module. Replace related plugins or
   bindings together when their ABI requires it.
3. Preserve filenames, relative paths and symlinks. In the Windows ZIP,
   keep the executable and its `_internal` tree together and replace the
   relevant DLL, extension, or plugin in that tree. For Linux, extract the
   AppImage with `--appimage-extract` and run the extracted copy's `AppRun`.
   Replace the matching file under `usr/lib/speedpup/_internal`. For macOS,
   work on a copy of the `.app` and follow the symlinks from its
   `Contents/Frameworks` tree to the actual framework, dylib, or plugin.
4. On macOS, replacement changes the original bundle signature. A local
   copy may require local ad-hoc re-signing of the modified nested code and
   app. The release procedure must record and test the steps for its actual
   library-validation and signing settings on both architectures. The
   published artifact's signature and checksum identify the original build.

Release acceptance must demonstrate that a compatible replacement can
actually be loaded. On platforms where a release signature would inhibit
replacement, retain a documented working local replacement procedure
that requires no publisher key or system-wide security changes.
