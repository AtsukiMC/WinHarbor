# Application compatibility hooks

The Wine worker validates the selected file and acquires a prefix lease before launching. Application-specific setup lives in separate modules. The worker never installs a host-wide preload or changes the system Wine configuration.

## Native helpers on x86-64

To compare with ordinary Wine handling, close WinHarbor and the relevant apps, then launch the installed program from a terminal with `WINHARBOR_DISABLE_ADAPTERS=1 winharbor`. This skips both helpers below for that invocation. It does not undo installed files. Stop the test instance and launch normally to re-enable them.

| Target | Activation and effect | Limits and recovery |
| --- | --- | --- |
| CrystalDiskMark 9.0.3 x64 | `diskmark.py` requires matching SHA-256 digests for DiskMark64 and DiskSpd64. The worker loads `tools/diskmark.c` via a private library for this launch. It requests direct I/O on matching benchmark files to reduce the effect of the Linux page cache. | An unknown build runs without this adjustment. A successful run alone does not establish hardware throughput. Check the log and the storage stack before comparing results. |
| Windows DaVinci Resolve, NVIDIA | `resolve.py` checks the executable path, architecture, NVIDIA driver and per-prefix opt-in. It verifies the CUDA bridge, NVAPI and CRT. The first Wine client needs an exclusive lease. If a display needs NVIDIA offload, WinHarbor probes GLX before setting the Resolve.exe X11 default `UseEGL=N`. PRIME variables apply only to that launch. Explicit GPU choices and Wine overrides take precedence. The wrapper can bind libraries read-only. The local path uses `tools/resolve.c` to redirect a specific wineserver read of the Wine CRT. | No guarantee for other drivers or Resolve builds. Setup adds nvapi64.dll in the selected prefix. Turning off the adapter leaves it there. Use a fresh separate environment for an unmodified comparison. Existing runtimes and incompatible DLLs are protected. |

## Other app-specific handling

- **Claude** — `packages.py` checks supported signed packages. `claude_links.py` and `browser.py` handle opt-in browser return links. Disable the rule in the app’s login settings. A test link does not establish a successful account login.
- **Discord** — `discord.py` and `discord_updates.py` prepare supported installer and updater versions. The first-run argument applies only to a registered Discord executable with the expected local state. Avoid the setup assistant for a plain Wine comparison.
- **Window frames** — On X11 and Xwayland, the same helper runs for all EXE launches, including those with no icon. It checks the job marker, PID and window class. It only adjusts an undecorated main window with a narrow margin around a single client or an intact Wine bevel. It samples a flat colour at the client edge in memory. It never stores the sample or changes the prefix palette, window geometry or input targets. Dialogs and ambiguous layouts are skipped.
- **Title bars** — Wine's per-app defaults for Resolve and Discord let them draw their own controls. The dedicated Discord environment also uses server-side drawing during resize. Explicit overrides are preserved. Do not force ordinary windows to drop their desktop controls. These defaults are independent of border colour matching.
- **LINE** — `line_setup.py` checks a specific installer. Verification errors remain blocking. No option bypasses publisher checks.
- **Xbox** — `xbox.py` handles the optional Windows PC workflow. Gaming Services requires Windows. It is not provided by a Wine prefix.

Use [the compatibility guide](COMPATIBILITY.en.md) for product versions and known limitations. The [historical tests](TESTING-HISTORY.md) record specific machines and test versions. Before updating a pin, review the vendor source, size and SHA-256, check signatures where applicable and run the relevant integration test. The central inventory is `tools/check_downloads.py`. Do not widen a match solely to make a new release run.
