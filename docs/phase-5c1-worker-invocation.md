# Phase 5C.1 · Diagnostic worker invocation

SpeedPup runs load generation and system DNS in separate Python processes.
Both use the Qt-free dispatcher in `speedpup.core.diagnostic_worker`. The
only worker requests are:

- `--speedpup-worker load download|upload 24|128|256`
- `--speedpup-worker system-dns HOST`

Here `HOST` is an ASCII hostname. The public diagnostic flow still uses its
existing test hostname. The mode and argument count and values are validated
before running a worker. The private flag is reserved. A malformed request
returns status 2 even if the flag appears in the wrong position, without
starting the application. These are internal process interfaces.

## Source and application entry points

A source parent starts the current interpreter with
`-m speedpup.core.diagnostic_worker` followed by the worker request. An
editable or installed package is importable from an unrelated working
directory. The console script and `python -m speedpup` still call
`speedpup.app.main`. That function dispatches the reserved request before
importing Qt, resolving a storage location, reading retention, creating a
window or claiming portable ownership. The worker neither opens the history
database nor publishes application history. Only the GUI parent persists
completed measurements.

The legacy `python -m speedpup.core.diagnostic_load` entry still uses the
same load CLI. The supervisors now use the shared dispatcher.

## Communication and cleanup

The load child emits the existing JSON-lines protocol. The parent supplies
the existing validated server document on stdin only when reusing a server
and closes the pipe after sending the document. The 16 KiB input limit is
checked at both ends. The parent sends through a separate thread so a child
that stalls before reading stdin still falls under cancellation and the
supervisor deadline. The parent bounds each output line and the total
retained output. A child exceeding those limits is reaped and cannot
qualify for a grade. Load, grading, tracing, endpoint validation, byte
accounting and successful-child qualification still use the existing engine
and supervisor logic.

The DNS child calls the system resolver with `getaddrinfo(...,
type=SOCK_STREAM)` as before. Its success output is a single finite,
nonnegative timing in milliseconds, taken around the resolver call. Resolver
failures emit no timing and use status 1. The parent still applies the
three-second DNS deadline, and closes the pipe and reaps the child on
cancellation or timeout. Both paths use explicit stdin, stdout and stderr
redirection, and UTF-8 pipes. Worker invocation failures avoid echoing
private arguments. Missing output streams fail cleanly, and a missing stdin
fails a load job that requires a reused server.

## Phase 5C.2 integration

1. Use a thin PyInstaller entry point that calls
   `speedpup.core.diagnostic_worker.dispatch_if_requested(sys.argv[1:])`
   before launcher-specific setup. If it returns an integer, exit with that
   status. Otherwise call `speedpup.app.main(launcher_context=...)`. Supply
   the trusted outer artifact context when available, using the Phase 5B
   contract. For a one-directory smoke build without a trusted outer
   distribution launcher, use standard or explicitly overridden storage.
2. On Linux and later macOS, `WorkerRuntime.current()` uses the frozen
   `sys.executable` and appends the reserved worker request directly. Keep
   the workers under the parent lifetime. Verify that the actual executable
   forwards these arguments and supplies the redirected handles. Statically
   collect the dispatcher, load engine, resolver dependencies, CPython,
   needed native libraries, and the normal GUI modules.
3. Keep the one-directory output relocatable. Place the TPK logo at an
   explicit bundle-relative runtime location and wire the asset resolver
   to it. Check PySide6, Shiboken, `psutil`, SQLite and SSL collection,
   including native Qt platform plugins and trust-store compatibility.
   Keep mockup images out of the runtime unless the GUI uses them.
4. Preserve the bundled runtime environment for bundled workers. Linux
   `ping` and route-tool subprocesses use a child-only environment with the
   original `LD_LIBRARY_PATH` restored from `LD_LIBRARY_PATH_ORIG` when
   frozen, or with the bundle path removed when there was no original
   value. Verify this with the pinned PyInstaller runtime and actual host
   commands. Treat AppImage-specific environment and extraction behavior
   as Phase 5C.3 work.
5. On Windows in Phase 5D, package a separate console-subsystem worker
   entry that calls `diagnostic_worker.main()`. Pass its trusted absolute
   path in `WorkerRuntime(..., frozen=True, windows_helper=...)` through
   `app.main(worker_runtime=...)`. The windowed GUI uses
   `CREATE_NO_WINDOW` and redirects worker pipes. An absent helper, a
   relative path, or an alias of the GUI executable fails without
   fallback. The actual helper and its DLL dependencies still require
   native testing. Phase 5C.1 does not change the Windows process-wide DLL
   search path. The macOS Finder PATH and runtime-hook library environment
   also require artifact testing.

See [PyInstaller's subprocess and windowed-runtime guidance](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html)
and the [Phase 5B storage contract](phase-5b-storage.md).

## Verification boundary

Linux source tests launch real children from an unrelated directory.
Offline fixture transports cover DNS success, failure, timeout and
cancellation, load startup, bounded stdin and stdout, and process reaping.
The source child fixtures fail if they import Qt or application storage.
Dedicated tests use synthetic frozen Linux, macOS and Windows contexts to
check command construction. The native Windows helper, macOS bundle,
PyInstaller bootloader, artifact dependencies and AppImage remain unverified.
