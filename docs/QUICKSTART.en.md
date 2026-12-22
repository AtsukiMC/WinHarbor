# WinHarbor on Linux

WinHarbor launches Windows desktop apps through Wine. The interface is currently in Japanese. The labels below match the buttons you'll see. Start with a Windows program you trust. Wine applications can access your Linux files with your account's permissions.

[Download WinHarbor](https://github.com/AtsukiMC/WinHarbor/releases/latest) · [日本語](../README.md)

## Install

On x86-64 Linux, choose the package for your distribution in [Releases](https://github.com/AtsukiMC/WinHarbor/releases/latest). Open the `.deb` on Ubuntu 24.04 or Debian 13, or the `.rpm` on Fedora. On Arch Linux, use `sudo pacman -U ./filename.pkg.tar.zst` with the downloaded filename. Then launch **WinHarbor** from the applications menu as a regular user.

The Linux archive requires glibc 2.34 or later.

For a user-only installation, extract the Linux tar.gz archive into a new directory, open the extracted folder and run `./dist/winharbor install --open-with --no-quick-open --choose-files`. This registers file-manager actions and keeps launch confirmation on. You'll need Python 3.11 or later, PyGObject, GTK 4.10+, libadwaita 1.4+, X11 or XWayland, desktop-file-utils and a Japanese font such as Noto Sans CJK.

## Open your first app

1. Click **アプリを選ぶ** (Choose app) or **アプリを追加** (Add app). Select an EXE, MSI or portable ZIP.
2. Review the file and any proposed downloads. On supported systems, WinHarbor can download Wine 11 for your account. On Ubuntu 24.04 with the 32-bit loader and dpkg-deb, the download comes from WineHQ. Other supported setups use the [Kron4ek WoW64 build](https://github.com/Kron4ek/Wine-Builds/releases/tag/11.0). Leave the environment set to 64-bit even for 32-bit Windows apps with this build.
3. Click **起動** (Run), **インストール** (Install) or **追加して開く** (Add and open). Let installers finish before selecting the installed program. Some installers add utilities alongside the main app.

For a portable EXE, keep its original folder. For a ZIP, WinHarbor extracts its own copy. Compatibility depends on the application, Wine version and hardware. Windows drivers, some anti-cheat systems and Microsoft Store services can prevent an app or game from working.

## Open a document with a Windows app

Use **文書や画像を開く** (Open documents or images). Select a document, then choose an installed app or use **この PC から選ぶ** to locate the app on disk. Saving in the Windows app can change the original Linux file.

To use the file manager, choose **メニューに追加** (Add to menu) and enable **ファイルを開く候補に追加** and **「Windows アプリで開く」を追加**. Click **追加**. Then right-click a file and choose **Open With → Open with a Windows app (WinHarbor)**. File managers can assign separate defaults to empty files and files containing text.

## Update, report a problem or uninstall

- **設定 → 更新を確認** checks for updates. Close Windows programs before applying one. In-app updates install a user copy that takes precedence over the system package. To update WinHarbor for everyone on this computer, install the latest package for your distribution.
- **設定 → 問題を報告** prepares a local ZIP. Review the text, logs and images for private information before sharing. Nothing is submitted automatically. Paste your description into the [public bug form](https://github.com/AtsukiMC/WinHarbor/issues/new?template=bug.yml). Attaching a file uploads it immediately. Submit the issue on GitHub to finish. [Report vulnerabilities privately](https://github.com/AtsukiMC/WinHarbor/security/advisories/new).
- **設定 → アンインストール** removes the user copy. Use your software manager to remove the system package as well if installed. Your apps, Windows environments and logs are retained.

See the [Japanese user guide](GUIDE.md), [compatibility notes](COMPATIBILITY.md) and [safety notes](../SECURITY.md).
