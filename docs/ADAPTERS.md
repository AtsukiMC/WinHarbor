# Application compatibility hooks

The Wine worker validates the selected file and acquires a prefix lease before launching. Application-specific setup lives in separate modules. The worker never installs a host-wide preload or changes the system Wine configuration.

## Shared behavior

Check the following paths before adding a product match. An app can use them without an entry in a product catalogue.

| Feature | Evidence used | Boundary |
| --- | --- | --- |
| Discover installed apps | Local Start Menu targets, registry paths, conventional installation roots and the current profile’s `AppData/Local/<product>` layout (`start_menu.py`, `apps.py`) | The EXE must match the folder or its launcher in the root, `bin` or a versioned channel. Skip helpers and unsafe links. Offer candidates without choosing a release or running an updater. |
| Open documents | Explicit user choices, `SupportedTypes` and `OpenWithList` from Wine registry snapshots, including 32-bit views (`registry.py`, `file_support.py`) | Use known extensions, respect `NoOpenWith` in recommendations and never evaluate command strings. A missing declaration leaves the user free to choose. |
| Suggest downloads | Valid ordinary EXEs and installers, distribution folders and unambiguous portable ZIPs (`downloads.py`) | Scans are bounded. A name alone grants no file access, trust, automatic launch or new default. The user can explicitly select an unlisted app. |
| Launch a GUI program | The PE optional header’s subsystem (`common.py`, `launch.py`, `wine.py`) | Wine’s `start.exe /wait /d . /unix` avoids redirecting modal prompts to the job log. Console programs, Wine tools, installers, game redirects and native helpers retain their direct launch paths. |
| Prefer client controls | Per-registration `app_controls` in the GUI or CLI (`--app-controls`, `--no-app-controls`) | Applies to eligible X11 windows for that job only. Off restores automatic behavior. Changing the path or environment resets the choice. |
| Close and reopen | Verified process identity, the desktop’s managed window list, job phases and prefix locks (`processes.py`, `jobs.py`, `tools/windows.c`) | A missing or incomplete window list does not trigger a tray prompt. A visible save dialog takes precedence. Waiting for shutdown never authorizes killing a process. |
| Browser handoff | A literal registration pointing to the selected EXE on a mapped drive, or a verified Win32 MSIX with a direct UAP3 protocol declaration (`protocols.py`, `packages.py`, `browser.py`) | Only supported URL templates are accepted. User consent is required. Reimport older packages to add signed declarations. Changes to a bound package’s files block handoff. |

## Media Foundation encoders

`launch.py` checks for a 64-bit application EXE before calling `media.py`. Installers and Wine built-ins are excluded. This path is shared by apps that enumerate Windows Media Foundation transforms. An app that selects a fixed encoder may never use these classes.

- The tested runtime is WinHarbor’s x64 Wine 11.0 build (`wine-11-noble`). The H.264 transform uses a private Wine class, so the version alone is insufficient. The size and SHA-256 of the built-in `mfh264enc.dll` must match. At launch, `/usr/bin/gst-inspect-1.0` must find `nvcudah264enc` or `openh264enc`. If neither is available, WinHarbor removes this version’s registrations when the prefix is idle. Ubuntu packages these tools and plugins in `gstreamer1.0-tools` and `gstreamer1.0-plugins-bad`.
- Registration needs an idle prefix and an exclusive lease. WinHarbor places `wh-h264.dll` and `wh-aac.dll` under `C:\WinHarbor Media\<hash>` and registers each with a distinct class ID. The directory name is the SHA-256 of the combined payload. Existing Wine DLLs stay in place. Other 64-bit apps in this prefix can see both registrations. The GStreamer encoder ranking applies only to the launch environment.
- To unregister this version’s encoders, quit WinHarbor and every app in the target prefix. Start `WINHARBOR_DISABLE_ADAPTERS=1 winharbor` in a terminal and open an eligible 64-bit EXE in that prefix. This leaves the files on disk. Quit the apps and WinHarbor again. A normal launch of an eligible app registers the encoders again if the requirements are met.

## Native helpers on x86-64

To compare with ordinary Wine handling, close WinHarbor and the relevant apps, then launch the installed program from a terminal with `WINHARBOR_DISABLE_ADAPTERS=1 winharbor`. This skips both helpers below for that invocation and can unregister the [Media Foundation encoders](#media-foundation-encoders) in the selected prefix. Installed files stay in place. Stop the test instance and launch normally to re-enable them.

| Target | Activation and effect | Limits and recovery |
| --- | --- | --- |
| CrystalDiskMark 9.0.3 x64 | `diskmark.py` requires matching SHA-256 digests for DiskMark64 and DiskSpd64. The worker loads `tools/diskmark.c` via a private library for this launch. It requests direct I/O on matching benchmark files to reduce the effect of the Linux page cache. | An unknown build runs without this adjustment. A successful run alone does not establish hardware throughput. Check the log and the storage stack before comparing results. |
| Windows DaVinci Resolve, NVIDIA | `resolve.py` checks the executable path, architecture, NVIDIA driver and per-prefix opt-in. It verifies the CUDA bridge, NVAPI and CRT. The first Wine client needs an exclusive lease. If a display needs NVIDIA offload, WinHarbor probes GLX before setting the Resolve.exe X11 default `UseEGL=N`. PRIME variables apply only to that launch. Explicit GPU choices and Wine overrides take precedence. The wrapper can bind libraries read-only. The local path uses `tools/resolve.c` to redirect a specific wineserver read of the Wine CRT. | No guarantee for other drivers or Resolve builds. Setup adds nvapi64.dll in the selected prefix. Turning off the adapter leaves it there. Use a fresh separate environment for an unmodified comparison. Existing runtimes and incompatible DLLs are protected. |

## Remaining product and platform checks

These checks have distinct purposes. A detection hint must never be used to grant privileges or to decide which process to stop.

- **Portable app hints** — `file_support.py` retains display names and suggested file groups for Sakura Editor, Notepad++, Notepad2/3, Hidemaru, TeraPad, EmEditor, VS Code, Sublime Text, SumatraPDF, qView, IrfanView, VLC, 7-Zip and LibreOffice. It also recognises two installer naming conventions. `downloads.py` recognises familiar archive names without a platform marker. Explicit choices and registry declarations take precedence. Ambiguous archives require manual selection.
- **Process identity** — `processes.py` checks the shared `program/soffice.bin` layout for known suite launchers under Program Files, regardless of suite name. It only requests that document windows close. Wine’s built-in Notepad, file manager, task manager, control panel and uninstaller can map a runtime copy of the PE. Accept the alternate image only after a byte comparison. `fonts.py` uses Notepad’s own registry settings for its editor font.
- **Runtime workarounds** — Chromium’s `CrBrowserMain` thread name only orders an already identified set of processes during a confirmed stop. On X11 with Wine 11.0, `wine.py` limits synchronous clipboard handling to Wine Explorer. Neither rule extends process ownership.
- **Diagnostics** — `diagnostics.py` recognises vendor installer markers, LINE’s verification failure and current Resolve logs. A shutdown log can justify waiting for a lease, never declaring an app dead. Only a fingerprinted benchmark can receive the CrystalDiskMark caveat for exit codes 2 and 115. Other exit codes keep their original meaning.
- **Games and stores** — `game_scan.py` uses engine files (Unity, Godot, Unreal) as hints and excludes protected Windows Store content. Steam and Heroic libraries use their own metadata, identifiers and launchers. Store-specific setup and account requirements cannot be inferred from an arbitrary game EXE.

- **Claude** — `packages.py` checks supported signed packages. Only the pinned build gets the GPU launch flag. The reserved scheme and legacy settings require the expected package identity and payload. `claude_links.py` and `browser.py` handle opt-in browser return links. Disable the rule in the app’s login settings. A test link does not establish a successful account login.
- **Discord** — `discord.py` and `discord_updates.py` prepare supported installer and updater versions. The first-run argument requires the managed environment and a pending Squirrel installer database. Other clients may have different update and first-run contracts. Avoid the setup assistant for a plain Wine comparison.
- **Window frames** — On X11 and Xwayland, the same helper runs for all EXE launches, including those with no icon. It checks the job marker, PID and window class. It only adjusts an undecorated main window with a narrow margin around a single client or an intact Wine bevel. With the optional `libXdamage.so.1`, the helper watches for late repaints only on narrow frames around one visible child window. It ignores damage confined to the client area. It samples a flat colour at the client edge in memory. It never stores the sample or changes the prefix palette, window geometry or input targets. Dialogs and ambiguous layouts are skipped.
- **Title bars** — Wine's per-app defaults for Resolve and Discord let them draw their own controls. The dedicated Discord environment also uses server-side drawing during resize. Explicit overrides are preserved. Do not force ordinary windows to drop their desktop controls. These defaults are independent of border colour matching.
- **LINE** — `line_setup.py` checks a specific installer. Verification errors remain blocking. No option bypasses publisher checks.
- **Xbox** — `xbox.py` handles the optional Windows PC workflow. Gaming Services requires Windows. It is not provided by a Wine prefix.

Use [the compatibility guide](COMPATIBILITY.en.md) for product versions and known limitations. The [historical tests](TESTING-HISTORY.md) record specific machines and test versions. Before updating a pin, review the vendor source, size and SHA-256, check signatures where applicable and run the relevant integration test. The central inventory is `tools/check_downloads.py`. Do not widen a match solely to make a new release run.
