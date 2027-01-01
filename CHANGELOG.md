# WinHarbor changes

[Release downloads and earlier versions](https://github.com/AtsukiMC/WinHarbor/releases)

## 3.6.11

- Use the selected language for app discovery warnings with JSON output. Thanks to [Imraanabdalla](https://github.com/AtsukiMC/WinHarbor/pull/147).
- Name an existing Wine runtime when another runtime is registered with the same name. Thanks to [IGI30](https://github.com/AtsukiMC/WinHarbor/pull/148).
- Keep the newest log visible when earlier reads finish late. Thanks to [Shubham-Mohite7](https://github.com/AtsukiMC/WinHarbor/pull/151).
- Distinguish restore points with the same name and timestamp. Thanks to [Shubham-Mohite7](https://github.com/AtsukiMC/WinHarbor/pull/152).
- Follow changes to the reduced-motion setting for guide videos while honoring manual pauses. Thanks to [peakaton](https://github.com/AtsukiMC/WinHarbor/pull/149).
- Open the selected guide from a copied feature-card link and keep the URL language on localized 404 pages. Thanks to Shubham-Mohite7 and malvikakamble13-bit ([guide links](https://github.com/AtsukiMC/WinHarbor/pull/154), [404 pages](https://github.com/AtsukiMC/WinHarbor/pull/155)).

## 3.6.10

- Show a localized path error when `package info` receives a home-relative path for an unknown user. Thanks to [alarape64](https://github.com/AtsukiMC/WinHarbor/pull/129).
- Name the saved Steam game when a store URL and numeric ID refer to the same game. Thanks to [alarape64](https://github.com/AtsukiMC/WinHarbor/pull/130).
- Show which app already uses the selected executable when editing another app. Thanks to [uniplanck](https://github.com/AtsukiMC/WinHarbor/pull/131).

## 3.6.9

- When reconnecting a document in a file set, you can select its current file again. Choosing a file from another row still warns you about the duplicate. Thanks to [SumitPandey-cloud](https://github.com/AtsukiMC/WinHarbor/pull/113).
- File sets now show the current name of a renamed app. If the app is missing or its path has changed, the original label stays visible. Thanks to [Shubham-Mohite7 and malvikakamble13-bit](https://github.com/AtsukiMC/WinHarbor/pull/114).
- The virtual PC command reports missing prerequisites in the selected language on stderr even with `--json`. JSON output is unchanged. Thanks to [Shubham-Mohite7 and malvikakamble13-bit](https://github.com/AtsukiMC/WinHarbor/pull/115).

## 3.6.8

- Fixed HTTP 403 errors when fetching components such as Japanese fonts from the Ubuntu archive. Downloads and release checks now identify WinHarbor and its version.
- The help for `winharbor deps catalog` shows how to list download URLs, file sizes and SHA-256 checksums. Thanks to [Shubham-Mohite7 and malvikakamble13-bit](https://github.com/AtsukiMC/WinHarbor/pull/111).
- The compatibility page restores your search, task filter and expanded results when you return from a result link. Thanks to [9jaDevo](https://github.com/AtsukiMC/WinHarbor/pull/109).
- The website remembers the selected guide when you reload the page or go back from a tutorial. Opening a guide from a feature card also moves keyboard focus to that guide. Thanks to [Shubham-Mohite7 and malvikakamble13-bit](https://github.com/AtsukiMC/WinHarbor/pull/110).

## 3.6.7

- Search for a saved Steam game using either its installed title or your nickname. Thanks to [polatoglucem](https://github.com/AtsukiMC/WinHarbor/pull/101).
- If an archived environment still uses the name you entered, WinHarbor explains how to find and restore it. If an active environment uses the name, WinHarbor asks you to choose another. Thanks to [Shubham-Mohite7 and malvikakamble13-bit](https://github.com/AtsukiMC/WinHarbor/pull/106).
- The main navigation links remain available on the mobile website when JavaScript is unavailable. Thanks to [Shubham-Mohite7 and malvikakamble13-bit](https://github.com/AtsukiMC/WinHarbor/pull/107).

## 3.6.6

- When you use an app name on the command line, an archived copy with the same name no longer gets in the way. If two active apps share a name, use the app ID. Thanks to [lw-liuwang](https://github.com/AtsukiMC/WinHarbor/pull/102).
- Document backups show the time down to the second and the short ID used in the restored filename. This helps distinguish copies saved in the same second. Thanks to [lw-liuwang](https://github.com/AtsukiMC/WinHarbor/pull/103).
- If a guide video fails to load on the website, you can retry it without refreshing the page. Thanks to [9jaDevo](https://github.com/AtsukiMC/WinHarbor/pull/104).

## 3.6.5

- **Open With** offers your chosen Windows editor for `.log` files when you register it for **Text and Markdown**. Selecting just `.txt` still only registers plain text. Thanks to [nihad-ibrahimov](https://github.com/AtsukiMC/WinHarbor/pull/99).
- Restoring a document backup keeps compound extensions such as `.tar.gz` together. Game detection now checks whether each engine marker is a file or a directory. Thanks to polatoglucem ([#91](https://github.com/AtsukiMC/WinHarbor/pull/91), [#90](https://github.com/AtsukiMC/WinHarbor/pull/90)).
- Register a file whose name starts with a dash using `winharbor app add -- -notes.exe`. An unknown username in a `runtime add` path now produces a localized error. Thanks to [diosmentiras](https://github.com/AtsukiMC/WinHarbor/pull/97) and [lw-liuwang](https://github.com/AtsukiMC/WinHarbor/pull/94).
- On short screens, the download dialog keeps its close button in view and the guide keeps keyboard focus visible. Thanks to [flaviomartil](https://github.com/AtsukiMC/WinHarbor/pull/92) and [9jaDevo](https://github.com/AtsukiMC/WinHarbor/pull/95).
- The home page announces the number of matches when you search for an app. Going back to a cached page restores your latest theme choice. Thanks to [Nsharma335](https://github.com/AtsukiMC/WinHarbor/pull/93) and [imanhaikal](https://github.com/AtsukiMC/WinHarbor/pull/98).

## 3.6.4

- When you reconnect a moved file, it keeps its place in the file set and the Windows app you chose for it. **Open all** sends the files to their apps in the saved order. Thanks to [Orange-Kirk](https://github.com/AtsukiMC/WinHarbor/pull/54).
- In the app chooser, search by folder or environment to find the right copy of an app. Thanks to [Rewaskc02-lang](https://github.com/AtsukiMC/WinHarbor/pull/63).
- Small document backups now show bytes or KiB, so a short note no longer looks empty. Thanks to [hichembenamara](https://github.com/AtsukiMC/WinHarbor/pull/65).
- CLI errors such as an unknown game ID use the selected language with `--json`. Successful JSON output stays compatible with existing scripts. Thanks to [Orange-Kirk](https://github.com/AtsukiMC/WinHarbor/pull/62).
- On the website, keyboard focus moves to **Features** when the focused mobile menu button disappears. Going back to a compatibility search restores results that match the controls. Thanks to [9jaDevo](https://github.com/AtsukiMC/WinHarbor/pull/61) and [shumaimai](https://github.com/AtsukiMC/WinHarbor/pull/64).

## 3.6.3

- In Document backups, **Show more** keeps your place when another backup arrives. Versions with the same date remain separate. Thanks to [Shubham-Mohite7](https://github.com/AtsukiMC/WinHarbor/pull/52).
- The [English quick start](docs/QUICKSTART.en.md#restore-an-earlier-copy-of-a-document) explains how to recover a document without overwriting your edits. Thanks to [Rewaskc02-lang](https://github.com/AtsukiMC/WinHarbor/pull/49) and [Raahym](https://github.com/AtsukiMC/WinHarbor/pull/50).
- The game commands now explain when to use a display name and where to find an ID. Thanks to [zhll6502-glitch](https://github.com/AtsukiMC/WinHarbor/pull/48).
- On the website, Tab reaches the links in the mobile menu. Keyboard focus stays in the navigation when the layout changes. Thanks to [shumaimai](https://github.com/AtsukiMC/WinHarbor/pull/51).

## 3.6.2

- Enter the full app name in App compatibility or the [online comparison](https://winharbor.hikariserver.com/en/compatibility) to open its record. Other matching records stay visible.
- Find separate Windows test results for SuperTux and OpenTTD from WinHarbor 2.4.0. The Heroic entry still covers launching OpenTTD through Heroic. Thanks to [zimiDev](https://github.com/zimiDev) for [the records and tests](https://github.com/AtsukiMC/WinHarbor/pull/40).

## 3.6.1

- Search for `.pdf` or `.xlsx` in App compatibility. The desktop app and website now find the same records with or without the leading dot. Thanks to [shi1720](https://github.com/shi1720) for [the fix](https://github.com/AtsukiMC/WinHarbor/pull/38).
- [Compare apps by task](https://winharbor.hikariserver.com/en/compatibility) on the website and share a link to a specific test result. This update does not change which apps or file types have been verified.

## 3.6.0

- Open a file set from a desktop shortcut. Review missing files or updated executables, choose which files to open, and retry just the failed entries.
- Opt in to recent documents and pre-edit backups, or save a stopped Windows environment and restore it as a separate copy. Per-app folder and network limits require bubblewrap. See [file protection](docs/PROTECTION.md).
- Distinguish launch requests from visible windows and report early failures. Keep games and their local save paths available when switching graphics settings.
- Check app test results offline or on the website. Inspect the PC’s graphics and H.264/AAC prerequisites in Settings. Actual support depends on the app, Wine build and installed drivers.
- Identify updates for the installed package format, flag incomplete file-manager integration, and preview or redact a local problem report before sharing. English translations now include validation and recovery messages.

## 3.5.1

- Export H.264 video with AAC audio from apps that enumerate Windows Media Foundation encoders. This requires WinHarbor’s 64-bit Wine 11.0 build and a supported GStreamer encoder. We verified a two-second 1080p export using H.264 Master in DaVinci Resolve 21.2.2. See [requirements and limits](docs/COMPATIBILITY.en.md#h264-export-fails).
- Fix bright edges that can reappear after Wine repaints a narrow window frame on X11 or Xwayland. This uses the X Damage extension when available and leaves the app’s own drawing area alone.

**Upgrading from 3.5.0** — Close apps using the same environment and reopen them after updating. WinHarbor registers new encoders in eligible environments without replacing Wine’s built-in DLLs.

## 3.5.0

- Find more Windows apps in per-user installation folders and Downloads. Use Windows file type registrations to suggest apps, including those missing from WinHarbor’s list of familiar names. If a ZIP contains several possible apps, choose which one to open.
- Launch desktop apps according to the EXE’s GUI subsystem so that save prompts can appear instead of being redirected to a log.
- If a window has two title bars, enable **Prefer the app’s own title bar (X11)** in its advanced settings. Reopen the app to apply the change. This also works on Xwayland.
- Check for open windows before offering to stop an app that may still be in the tray. Wait for a previous session to finish closing when it blocks a restart.
- Recognize more browser return links from Windows apps on mapped drives and from verified Win32 MSIX packages. Each link still requires your permission.

**Upgrading from 3.4.1** — Existing apps, file sets and preferences are preserved. The title bar setting defaults to automatic. To detect a protocol declared by a previously imported MSIX, add the original signed package again.

## 3.4.1

- Remove the **Convert to MP4** button and converter added for Resolve in 3.4.0. Existing videos and file associations stay intact.
- Use the same controls for apps in the same state. Configure browser handoff under **App settings → Sign-in settings** for supported apps. A running app with one active sign-in link also has a shortcut in its row.

**Upgrading from 3.4.0** — No migration is needed. Existing sign-in preferences and launch settings are preserved.

## 3.4.0

- Convert completed DaVinci Resolve MOV exports to H.264/AAC MP4 with the system FFmpeg. The original MOV and existing files are preserved. Direct H.264 Master export still failed in our Wine test.
- When the OpenGL preview and CUDA cannot share frames, Resolve may report a full GPU. Check for a working NVIDIA GLX context before switching the preview to the GPU on systems that need offload.
- Keep Resolve’s own controls visible when opening a project.
- Match identifiable Wine resize borders to the app’s edge colour across X11 and Xwayland windows. Preserve desktop controls, resize handles and Wine colour settings.
- Distinguish Resolve’s shutdown from a running editor. Queue one reopen after a clean exit, with a 75-second timeout.
- Reduce white flashes when resizing Discord in a dedicated Wine environment.

**Upgrading from 3.3.1** — No migration is needed. Quit the affected apps and reopen them after updating. FFmpeg is needed only for MP4 conversion. The automatic GPU check uses `glxinfo` when installed.

## 3.3.1

- Restore the Windows Discord title bar and window controls under Wine in WinHarbor’s dedicated Discord environment. Explicit window decoration settings are preserved.
- List installed Discord Phoenix builds separately when scanning for apps. This does not enable early access or change existing shortcuts. Phoenix itself has not been tested under Wine.

**Upgrading from 3.3.0** — No migration is needed. Quit Discord, including its tray process, and reopen it after updating WinHarbor.

## 3.3.0

- Save up to 12 Linux files as a named set, choose a Windows app for each and open them together. Editing or deleting the set leaves your files and default apps intact.
- Follow the website’s step-by-step demos for file sets, shared folders and running apps on a phone or desktop.

**Upgrading from 3.2.0** — Update your package or replace the executable. Keep your existing apps, environments and preferences.

## 3.2.0

- Choose English or Japanese in Settings. Some diagnostic details still use Japanese.
- Adding WinHarbor to Open With now keeps the confirmation step by default. Upgrades retain your previous choice.
- Check the size of completed logs and delete them manually or after 7, 30 or 90 days. Automatic deletion is off by default.
- System installations direct you to the distribution package and keep menu shortcuts pointing at its binary. The user installer updates only your account.
- Fixed two broken download paths for the Windows runtime used by the optional Resolve integration. Check all prerequisites before modifying a Wine prefix.
- Use a local ZIP and GitHub Issues to report bugs. The desktop no longer offers the experimental GitHub login or resolution notifications. The old report service remains separate and its inbox requires administrator access.
- The website includes English and Japanese pages, playback controls and direct download links. CI now exercises Wine, native packages, desktop dialogs and the website.

**Upgrading from 3.1.0** — Replace the executable or update your package. You can keep existing environments, applications and preferences. If you operate the old report service, upgrade its code before exposing it and check the access policy in [SECURITY.md](SECURITY.md).

## 3.1.0 and earlier

See [the original 3.1.0 release](https://github.com/AtsukiMC/WinHarbor/releases/tag/v3.1.0) for the contents of that tag. The desktop's optional reporting integration was inactive in the standard 3.1.0 distribution. The [final changes to PR #17](https://github.com/AtsukiMC/WinHarbor/pull/17/files) removed the desktop login and notifications. The older API remains available to legacy clients. These changes shipped in 3.2.0.
