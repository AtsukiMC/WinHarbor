# WinHarbor changes

[Release downloads and earlier versions](https://github.com/AtsukiMC/WinHarbor/releases)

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
