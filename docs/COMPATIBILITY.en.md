# Compatibility and troubleshooting

[Quick start](QUICKSTART.en.md) · [日本語の対応状況と対処方法](COMPATIBILITY.md) · [README](../README.md)

WinHarbor uses Wine to run Windows desktop programs on x86-64 Linux. An app can install successfully and still fail to sign in, play video, export a project or update itself. Check the specific task you depend on before moving your work.

- [Apps and installers](#apps-and-installers)
- [Examples from previous tests](#examples-from-previous-tests)
- [Games and graphics](#games-and-graphics)
- [Troubleshooting](#troubleshooting)
- [Reporting a problem](#reporting-a-problem)

## Apps and installers

| Type | What to expect |
| --- | --- |
| Windows EXE | 32-bit x86 and 64-bit x86-64 desktop apps can run if Wine supports the APIs they use. DLLs are libraries and cannot be launched as apps. |
| MSI | WinHarbor passes installers to `msiexec /i`. The installer checks its architecture and requirements. MSP patches and MST transforms are outside this workflow. |
| Portable ZIP | Choose a regular ZIP containing a runnable EXE. For an MSI inside a ZIP, extract the package first and follow the publisher’s instructions. See [archive limits](#a-zip-fails-to-open). |
| MSIX or AppX | WinHarbor can verify and extract some signed, single packages that declare a Win32 EXE. Programs requiring a Store license, package identity, UWP services or bundle installation need Windows. |
| .NET | Wine Mono can run some .NET Framework programs. For .NET 5 and later, check the desktop runtime version and architecture required by the app. |
| Visual C++ | Match the runtime to the app’s architecture. A 32-bit app may require the x86 runtime on a 64-bit PC. Older releases can require a specific runtime. |
| Windows drivers | Software requiring a Windows kernel driver cannot run through Wine. This includes some hardware utilities and anti-cheat systems. |

The Linux builds require glibc 2.34 or later. The current target excludes ARM64, musl-only systems, DOS and 16-bit Windows apps. Displaying Windows apps requires X11 or XWayland. See [installation requirements](QUICKSTART.en.md#use-the-linux-archive).

### Windows versions and environments

Choosing Windows 10 or 11 changes the version Wine reports to the app. It does not install Windows drivers, services or missing APIs. A 64-bit environment with WoW64 can run many 32-bit apps. A 32-bit-only environment cannot run 64-bit EXEs.

Keep an installer, its installed program and its helpers in the same environment so they share the same files and registry. Wine manages child processes there. An updater or background app may keep running after the original window closes. If you want to test another Wine build, preserve the existing environment and use a separate one.

## Examples from previous tests

These are results for particular releases and tasks recorded in the [Japanese compatibility notes](COMPATIBILITY.md) and [test records](TESTING.md). They do not establish support for every version or feature. The tests from Sakura Editor through VLC used Wine 11 and local test files.

| App | Observed result |
| --- | --- |
| Sakura Editor 2.4.3 | Opened and saved Linux text files in UTF-8, UTF-8 with BOM and CP932. Opened another Markdown file during editing. |
| Notepad++ 8.9.9.1 | Added 32-bit and 64-bit portable builds. Edited a Linux file and saved Japanese text entered using Mozc. Tested clipboard sharing on X11. |
| LibreOffice 26.8.3 | Installed the x64 MSI. Writer and Calc edited the original DOCX and XLSX files. Check formatting with copies of your own documents. |
| SumatraPDF 3.6.1 | Displayed a test image in a PDF. |
| qView 7.1 | Displayed a PNG. |
| VLC 3.0.24 | Played MP4 video. The test did not cover audio output. |
| Discord 1.0.9273 and 1.0.9274 x64 | Reached the sign-in screen, stopped and restarted. If Discord has installed Phoenix, scan for installed apps to add **Discord Phoenix** separately. [Discord controls early access](https://support.discord.com/hc/en-us/articles/45653406599575). Phoenix, voice, video, overlays, signed-in use and later updates remain unverified. |
| Claude 19.9903.1.0 x64 | Launched a verified Windows build under Wine 11 and delivered a test link to the running app. Real account sign-in, Cowork and automatic updates remain unverified. |
| LINE 26.7.0.4043 | The full installer reached the license screen. The installed app failed a signature check on `CRYPT32.dll` under Wine 11. The small installer exited with code 255. |
| DaVinci Resolve 21.2.2 | Quick Export produced MOV files with H.264 Master and ProRes 422 HQ on an NVIDIA RTX 5060 Ti. See [GPU setup](#resolve-shows-unsupported-gpu-processing-mode) and [export requirements](#h264-export-fails). |

## Games and graphics

**Local Windows games.** Use **Games → Windows games**. Optional DXVK and VKD3D-Proton components translate Direct3D 8–11 and 12 respectively to Vulkan. This path requires a 64-bit Wine 11 or later environment, a compatible Vulkan driver and GPU, and `zstd`. If graphics fail, compare with **DirectX for games** disabled in the game’s app settings. Old helper DLLs, codecs and DRM can still affect individual titles.

**Steam.** Start a Steam title through its library entry. The Linux Steam client handles ownership, updates and Proton selection. If Steam reports that user namespaces are unavailable, check the Linux client’s requirements and your distribution’s policy. WinHarbor cannot enable a system feature for you.

**Heroic.** WinHarbor can list and launch games already installed through Heroic on Linux, including the Flatpak version. Heroic manages store sign-in, Wine or Proton and save locations. A manually added Windows build of OpenTTD was tested. The test did not cover purchasing, downloading or authenticating with Epic Games, GOG or Amazon Games.

**Xbox and PC Game Pass.** A standalone Windows edition of a game may work through Wine. The Xbox PC app and titles requiring Microsoft Gaming Services or Store licensing require Windows. The optional QEMU/KVM virtual PC requires your own Windows installation media. It has no GPU passthrough or 3D acceleration. Game performance and Xbox functionality inside it have not been verified.

Graphics settings for local games do not override Steam or Heroic settings. WinHarbor does not bypass anti-cheat, DRM or signature checks.

## Troubleshooting

### An app is missing from Open With

Downloading an EXE does not register it as an editor. [Enable the file manager integration](QUICKSTART.en.md#launch-from-your-file-manager), then right-click a document and choose **Open with a Windows app (WinHarbor) → Browse this PC…**. Pick the editor’s EXE and enable **Add to Open With**.

Check the file type shown in the file’s properties. Linux may classify empty and nonempty text files differently. If the editor starts without loading your document, try a single file. The app must accept a file path as an argument. Apps that require special Windows shell extensions may open only from their own **File** menu.

### A ZIP fails to open

Make sure the download finished and contains a Windows EXE. WinHarbor accepts stored or Deflate-compressed ZIP files up to 2 GiB, with up to 4 GiB of extracted content, 20,000 entries including directories and 128 EXEs. Encrypted, split, ZIP64 and self-extracting archives or archives with links are unsupported by the ZIP importer.

If a previous copy has changed, open the installed app from **Apps**. Replacing its folder could lose settings or saves. A new ZIP may create a separate copy with its own data.

### The installer closed but the app is missing

Wait for any second installer or updater to finish. Use **Apps → Find installed apps** and look for the main EXE in the same environment used for setup. An installer can add several utilities before the main program is ready. If you moved a portable executable, select **Locate file**, choose its new location and confirm with **Change**. Review the app’s menu and sign-in settings again.

### An app closes immediately or reports a missing DLL

Choose **View details** or **View log** and look for the first error from the app itself. An exit code such as 255 alone cannot identify the cause. Confirm that Wine and its server match and that you installed the required Visual C++ or .NET runtime in the same environment. Use the publisher’s installer. If verification fails, stop and check the download source.

### A document is missing or text is unreadable

Start with a file stored locally. Open **Folders** to find the Linux path for the app’s environment. Shared folders refer to your original files, so keep backups of important documents. For missing Japanese glyphs, check fontconfig and a font such as Noto Sans CJK. If text is garbled, also check the document encoding. Japanese input with IBus and Mozc was tested on X11.

### The browser opens a different app after sign-in

Start the Windows app from WinHarbor and check **Sign-in settings** before beginning sign-in. If the app registers its link on first launch, close and reopen it once. WinHarbor must be able to identify a unique target for the link.

When you allow the integration, WinHarbor temporarily routes the relevant link type to the running Windows app and restores the previous settings when it exits. Avoid signing in to both Linux and Windows versions at the same time. Never include a login URL or code in a public bug report.

### A closed window still appears in Activity

Look for a save dialog, another document or a tray icon. Use **Show** to bring the app forward. Choose **Stop** to request a normal exit. An updater can keep running after the parent program exits. Stopping the entire environment can interrupt other apps that share it.

### Discord has a white border or flashes white during resize

Quit Discord from the tray and reopen it in WinHarbor. WinHarbor adjusts the frame and repaint behaviour in the dedicated Discord environment. It preserves explicit `Decorated` and `ClientSideGraphics` values.

### A white border persists around an app

On X11 and Xwayland, WinHarbor matches a detected Wine resize border to the surrounding app colour. When `libXdamage.so.1` is available, it also tracks later redraws of a narrow border around a single visible child window. Video content and Wine’s colour scheme stay unchanged. Unrecognised borders may remain visible.

### Resolve shows unsupported GPU processing mode

The tested Windows setup used Ubuntu 24.04 on x86-64 with NVIDIA drivers, Vulkan and 64-bit Wine 11 or later. Close other Windows apps in the same environment, open Resolve through WinHarbor and choose **Set up and launch**. The setup adds `nvapi64.dll` to that environment’s System32 directory if absent. Other apps there can see it. They cannot run in that environment while Resolve uses it.

The test did not cover AMD or Intel GPUs, Studio editions, third-party plug-ins or every media format.

**“Your GPU memory is full” during playback** — This can also happen when the OpenGL preview runs on the CPU and cannot share frames with CUDA. If `/usr/bin/glxinfo` is available (`mesa-utils` on Ubuntu), WinHarbor checks the display when launching Resolve with CUDA. It switches Resolve to GLX only when needed and after verifying that NVIDIA rendering works. If the GPU really is out of memory, close other GPU-intensive apps or lower the timeline resolution.

**Reopen after exit** — Resolve can take over a minute to finish closing its project after the window disappears. When the app list shows **Exiting**, choose **Reopen… → Reopen after exit**. WinHarbor waits up to 75 seconds for a clean exit. Canceling the wait leaves the closing process alone.

### H.264 export fails

1. Update WinHarbor and quit all Windows apps in the same environment, including apps in the system tray.
2. On Ubuntu, check that `gstreamer1.0-tools` and `gstreamer1.0-plugins-bad` are installed. Either `gst-inspect-1.0 nvcudah264enc` or `gst-inspect-1.0 openh264enc` should display encoder details.
3. Reopen the 64-bit app through WinHarbor. In Resolve, choose **Quick Export → H.264 Master**.

WinHarbor checks the SHA-256 of the built-in `mfh264enc.dll` against the tested 64-bit Wine 11.0 build (`wine-11-noble`). It registers H.264 and AAC encoders as separate Windows Media Foundation classes and leaves existing DLLs intact. Other 64-bit apps in the same environment can use these encoders if they support selecting them. See [registration and removal](ADAPTERS.md#media-foundation-encoders).

On an NVIDIA RTX 5060 Ti, Resolve 21.2.2 for Windows exported a two-second MOV at 1920 × 1080 and 24 fps. All 48 frames and the audio decoded successfully. The test did not cover longer exports, other formats or other drivers. **Quick Export → ProRes 422 HQ** also produced a MOV file. Check available disk space first, as ProRes files can be large.

### CrystalDiskMark reports unusually high speeds

A cached read can exceed a drive’s advertised speed. When you start CrystalDiskMark directly from the x86-64 release of WinHarbor, it checks for a known pair of CrystalDiskMark 9.0.3 x64 and DiskSpd executables. For that pair only, WinHarbor requests direct I/O for the benchmark files and records `DiskSpd: O_DIRECT` after a verified transfer. Check the log for warnings and discard results if verification failed or a transfer was short. RAM-backed filesystems measure memory. The documented test used local ext4. These scores do not measure drive health.

## Reporting a problem

Include your Linux distribution, desktop, WinHarbor and Wine versions, the app version and the shortest steps that reproduce the problem. [Create and review a local report](QUICKSTART.en.md#report-a-problem) before sharing anything. Use the [private security reporting channel](https://github.com/AtsukiMC/WinHarbor/security/advisories/new) for vulnerabilities.
