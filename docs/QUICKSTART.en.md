# Get started with WinHarbor

Run a Windows desktop app on Linux, edit a local file with it, or launch a game. WinHarbor uses Wine for Windows programs. Choose an app or installer and WinHarbor will offer to set up Wine if you need it.

[Download WinHarbor](https://github.com/AtsukiMC/WinHarbor/releases/latest) · [Compatibility and troubleshooting](COMPATIBILITY.en.md) · [日本語の使い方ガイド](GUIDE.md) · [README](../README.md)

![WinHarbor on first launch, with buttons to choose an app or open documents and images](../website/assets/welcome-en.png)

## Install on Linux

Choose a file under **Assets** on the [latest release](https://github.com/AtsukiMC/WinHarbor/releases/latest). The downloads are for 64-bit Intel and AMD PCs (x86-64).

| Linux distribution | File ending | Installation |
| --- | --- | --- |
| Ubuntu 24.04 or Debian 13 | `_amd64.deb` | Open the package in your software manager and select **Install**. |
| Fedora | `.x86_64.rpm` | Open the package in your software manager and select **Install**. |
| Arch Linux | `-x86_64.pkg.tar.zst` | From the download folder, run `sudo pacman -U ./filename.pkg.tar.zst` with the actual filename. |
| Other compatible distributions or a single user | `-linux-x86_64.tar.gz` | Follow the [archive instructions](#use-the-linux-archive). |

Open **WinHarbor** from the Linux applications menu as a regular user. Only the system package installer needs administrator privileges. Never run WinHarbor or a Windows app with `sudo`.

To switch languages, go to **Settings → Display language** (**設定 → 表示言語**), choose **English** or **日本語**, then close and reopen WinHarbor. **System default** follows your locale. Messages from Wine and third-party apps may use a different language.

### Use the Linux archive

Look for the archive ending in `-linux-x86_64.tar.gz` under **Assets**. Extract it into a new folder. Open a terminal in the extracted folder containing `README.md` and run the following commands.

```sh
(cd dist && sha256sum -c SHA256SUMS)
./dist/winharbor gui
```

Stop if the checksum check fails. The included checksums can detect corruption. Get the archive itself from the official release page.

You can try the app from this folder. To keep a copy in your account and register it with your desktop, choose **Add to menu** in WinHarbor. The [file manager settings](#launch-from-your-file-manager) let you choose which file types to offer.

The archive needs glibc 2.34 or later, `/proc`, Python 3.11 or later at `/usr/bin/python3`, SQLite, zlib and X11 libraries. For the desktop interface, install PyGObject, GTK 4.10 or later, libadwaita 1.4 or later, GIO tools, `desktop-file-utils` and `shared-mime-info`. To display Windows apps, you need X11 or XWayland. Downloads require an internet connection and up-to-date CA certificates.

## Open your first app

1. Click **Choose app** on the welcome screen, or **Add app** if you already have apps. Select your download. You can also drop it onto the window.
2. Check the filename, location and any proposed downloads. Wine setup can take a few minutes the first time.
3. Follow the instructions for the type of download you selected.

| Download | What to do |
| --- | --- |
| Standalone EXE | Select **Launch**. Keep the executable and its companion files in their original folder. |
| EXE or MSI installer | Select **Install** and complete the setup wizard. When it finishes, select **Launch** or **Add to list** next to the main program. You can ignore extra utilities you don’t need. |
| Portable ZIP | Check the proposed executable and select **Add and open**. WinHarbor extracts its own copy. After it opens successfully, you can use the app without the ZIP. |

Next time, select the app in **Apps**. If an installer finished but the app is missing, choose **Find installed apps**. Select the installed program from the results.

> Windows apps can access your files and network with your Linux account’s permissions. Use software from publishers you trust. Separate Wine environments keep settings apart but do not protect your files from a malicious app.

If a registered app shows two title bars on X11 or XWayland, select the gear beside the app. In **App settings → Advanced settings**, enable **Prefer the app’s own title bar (X11)**, select **Save** and reopen the app. This applies to large, regular windows. If the close button disappears, press **Alt+F4**, turn the option off and reopen the app to restore automatic detection.

### Where Wine comes from

If you need Wine, WinHarbor offers to download Wine 11 for your account. Review the source and size before approving. WinHarbor checks the files against the hashes in its [component catalog](https://github.com/AtsukiMC/WinHarbor/blob/main/winharbor/components.py).

- On Ubuntu 24.04 with a 32-bit loader and `dpkg-deb`, WinHarbor selects WineHQ. Running 32-bit programs may also require 32-bit libraries.
- On other supported configurations it selects the [Kron4ek WoW64 build](https://github.com/Kron4ek/Wine-Builds/releases/tag/11.0). Keep the environment set to 64-bit even for 32-bit apps with this build.
- If you supply Wine yourself, use matching versions of `wine` and `wineserver` from a trusted source. Existing environments keep their own Wine selection.

## Launch from your file manager

Right-click an EXE or MSI and choose **Open With → WinHarbor**. You can do this while WinHarbor is closed. If it isn’t listed, open WinHarbor and use the option available on your system.

- **Add to menu** — enable **Add to Open With** and choose **Add**.
- **Settings → File manager → Settings** — enable **Open EXE and MSI files with WinHarbor** and choose **Add to Open With** or **Save**.

When you first set this up, WinHarbor asks you to confirm before an EXE or MSI starts. Turn on **Launch immediately** only if you want to skip that prompt for files opened this way. Check this switch after upgrading if you previously enabled quick launch. **Also handle ZIP files** adds a separate option for archives. You still review the contents before adding an app.

## Edit a Linux file with a Windows app

For a one-time edit, select **Open documents or images** in **Apps**. Pick a local file, choose the app and select **Open**. Saving in the Windows app updates the original file. Try a copy first if you’re unsure whether the app preserves the file format.

To make your editor available directly in the file manager, follow these steps.

1. Enable **Add “Open with a Windows app”** in the same menu settings as above.
2. Right-click a document, then choose **Open With → Open with a Windows app (WinHarbor)**.
3. Pick a registered app or choose **Browse this PC…** to select an EXE you downloaded.
4. Enable **Add to Open With** and select **Add and open**. For a one-time test, leave the switch off and select **Open**.

WinHarbor uses the file types an app registers with Windows to suggest matches. You can also select an EXE yourself, even if WinHarbor doesn’t recognize its name.

The editor now appears as an option for the selected file types. To make it the default, use your file manager’s file properties. If you haven’t set a default, Linux may choose a different app when the list of options changes.

Use **Folders** to find the corresponding Linux and Windows locations. Shared folders point to the same files. To locate a Windows path such as `C:\Program Files`, press **Ctrl+L** in **Folders**, enter the path and press **Enter**.

## Open a file set

**Available in WinHarbor 3.3.0 and later.**

For a photo shoot, you might open the plan in a PDF reader, a reference photo in an image viewer and your notes in a text editor. Save those choices as a set to open all three in one click. Your Linux file associations stay the same.

1. Register the Windows programs in **Apps**. Each needs to support its file format and accept a file at launch.
2. Choose **File sets → Create set** and enter a **Set name**.
3. Choose **Add files** and select 1–12 distinct local files. Executables and folders are excluded.
4. Choose a Windows app under **Open with** for each file, then choose **Save**.
5. Select **Open all** beside the set. Each app opens the original file, so saving in place updates that file.

If you move a file, choose **Edit**, select **Remove from set** for the old entry and add the file from its new location. You can also select a different app here. If the executable has changed, verify the replacement under **Apps** before saving the set again. If a launch fails, check which files are already open before retrying.

A set stores file locations and app choices. It makes no copies. **Delete** removes the set and leaves your files and apps intact.

## Play a game

- For a local Windows game, go to **Games → Windows games → Choose file**. Use **Search folder** if you’re unsure which EXE to start. Review any proposed graphics components before installing them.
- For games installed through Steam or Heroic on Linux, choose a title in **Games**. Its launcher handles sign-in, updates and compatibility settings.

Check [game and graphics requirements](COMPATIBILITY.en.md#games-and-graphics) for Vulkan, Proton, Xbox and anti-cheat restrictions.

## Close an app and check its logs

Save your work, then close the app normally. If it stays open, use **Show** in **Apps** to look for a save prompt or **Stop** to request that it quit. Check **Activity** for processes that are still running. Forcing an app to stop can discard unsaved work.

Use **View details** after a failed launch, or open **Settings → Logs** for earlier runs. In **Settings → Manage logs**, choose how long to keep logs.

- **Keep all logs** is the default. To remove older logs, select 7, 30 or 90 days under **Keep logs for**, click **Save** and confirm the deletion. WinHarbor checks again on subsequent launches, at most once a day.
- **Delete logs now** removes logs from completed runs after confirmation. Logs for running apps, launch history and app data stay in place.

### Report a problem

Open **Settings → Report a problem**, describe what happened and add any relevant logs or screenshots. **Save report ZIP** creates a local file. Nothing is posted automatically.

Check the contents and remove personal information, login links, codes and credentials before sharing. Paste the steps into the [public bug form](https://github.com/AtsukiMC/WinHarbor/issues/new?template=bug.yml). Attaching a file uploads it immediately, even before you submit the issue. [Report security vulnerabilities privately](https://github.com/AtsukiMC/WinHarbor/security/advisories/new).

## Update or uninstall

**In the portable or user installation**, open **Settings → Check for updates**. When an update is available, save your work, close Windows apps and select **Update**. Quit WinHarbor and reopen it from the Linux applications menu. This installs a user copy that takes precedence over any system package.

**In a system installation**, use the release page button. Install the new package for your distribution from [Releases](https://github.com/AtsukiMC/WinHarbor/releases/latest). WinHarbor will not install a separate copy when you check for updates from the system package.

When you add menu integration from a system package, shortcuts refer directly to `/usr/bin/winharbor`. Before removing the package, select **Settings → Unregister** if you enabled this integration. This removes your menu and browser integrations while keeping your app data.

To remove a user installation, close the Windows apps you started and select **Settings → Uninstall → Remove**. If a system package is also installed, it becomes available again. Remove it separately with your Linux software manager. Windows environments, app data and logs remain on disk.

[Compatibility and troubleshooting](COMPATIBILITY.en.md) · [Full guide in Japanese](GUIDE.md) · [Safety notes in Japanese](../SECURITY.md)
