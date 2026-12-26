"""Produce a deterministic zipapp and a matching user-installable Linux archive."""

import gzip
import hashlib
import io
import json
import os
import platform
import runpy
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
METADATA = runpy.run_path(str(BASE / "winharbor/__init__.py"))
RELEASE = "WinHarbor-" + METADATA["VERSION"]
TARGET = f"linux-{platform.machine()}"
PACKAGE = f"{RELEASE}-{TARGET}.tar.gz"
DOCS = ("LICENSE", "README.md", "CONTRIBUTING.md", "SECURITY.md", "docs/QUICKSTART.en.md", "docs/GUIDE.md",
        "docs/ARCHITECTURE.md", "docs/COMPATIBILITY.md", "docs/TESTING.md", "docs/images/welcome.png",
        "docs/COMPATIBILITY.en.md", "website/assets/welcome-en.png", "docs/RELEASING.md",
        "docs/TESTING-HISTORY.md", "docs/ADAPTERS.md", "CHANGELOG.md", "CODE_OF_CONDUCT.md")
MODULES = (
    "__init__", "app_list", "apps", "archives", "associations", "browser", "chooser", "claude_links", "cli", "cli_commands", "cli_parser", "common", "components", "dependency_view", "desktop",
    "diagnostics", "dialogs", "diskmark", "discord", "discord_updates", "document_view", "documents", "downloads", "drives",
    "environments", "file_prompt", "file_set_view", "file_sets", "file_support", "folder_view", "fonts", "game_files", "game_scan", "games", "graphics",
    "heroic", "i18n", "icons", "installers", "inventory", "jobs", "launch", "line_setup", "locations", "log_storage", "media", "mimeapps", "packages",
    "pc", "pe_resources", "play", "portable", "portable_view", "portal", "preferences", "processes",
    "protocols", "redistributables", "registry", "report_view", "reports", "resolve", "start_menu", "steam_runtime", "store", "ui", "updates", "widgets",
    "wine", "wine_mono", "workers", "workspace", "xbox",
)
ASSETS = ("Play.cmd", "Xbox.cmd", "icon.svg", "program.svg", "style.css", "winharbor.desktop.in", "winharbor_badges.py")


def zipapp(output):
    # Fail closed rather than shipping a developer's local module by accident.
    sources = {path.stem for path in (BASE / "winharbor").glob("*.py")}
    mismatch = sources.symmetric_difference(MODULES)
    if mismatch or len(set(MODULES)) != len(MODULES):
        raise RuntimeError(f"Check the WinHarbor module manifest: {sorted(mismatch)}")
    files = ["__main__.py", *(f"winharbor/{name}.py" for name in MODULES),
             *(f"winharbor/assets/{name}" for name in ASSETS)]
    # Opening a Python script from Nautilus can start the user's text editor.
    # Keep one executable for both the desktop and command-line entry points.
    subprocess.run([
        os.environ.get("CC", "cc"), "-Os", "-s", "-Wall", "-Wextra", "-Werror",
        "-fPIE", "-pie", "-fstack-protector-strong", "-D_FORTIFY_SOURCE=2",
        "-Wl,-z,relro,-z,now", str(BASE / "tools/launcher.c"), str(BASE / "tools/windows.c"),
        str(BASE / "tools/presentation.c"), str(BASE / "tools/frames.c"), "-lX11", "-o", output,
    ], check=True)
    with output.open("rb") as program:
        if program.read(4) != b"\x7fELF":
            raise RuntimeError("The desktop launcher must be a Linux ELF executable")
    catalog = output.parent / "winharbor.mo"
    subprocess.run(["msgfmt", "--check", "-o", catalog, BASE / "po/en.po"], check=True)
    adapters = {"winharbor/locale/en/LC_MESSAGES/winharbor.mo": catalog}
    if platform.machine() == "x86_64":
        build_media = runpy.run_path(str(BASE / "tools/build_media.py"))["build"]
        adapters.update(build_media(output.parent))
        for name in ("diskmark", "resolve"):
            adapter = output.parent / f"{name}.so"
            subprocess.run([
                os.environ.get("CC", "cc"), "-O2", "-s", "-Wall", "-Wextra", "-Werror",
                "-fPIC", "-shared", "-fstack-protector-strong", "-D_FORTIFY_SOURCE=2",
                "-Wl,-z,relro,-z,now", str(BASE / f"tools/{name}.c"), "-o", adapter,
            ], check=True)
            adapters[f"winharbor/assets/{adapter.name}"] = adapter
    files.extend(adapters)
    with zipfile.ZipFile(output, "a") as archive:
        for name in sorted(files):
            content = adapters.get(name, BASE / name).read_bytes()
            if name.endswith(".py"):
                compile(content, name, "exec")
            archive.writestr(zipfile.ZipInfo(name), content, compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() or archive.namelist() != sorted(files):
            raise RuntimeError("zipapp integrity check failed")
    output.chmod(0o755)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sums(items):
    return "".join(f"{digest(data)}  {name}\n" for name, data in items.items()).encode()


def mode(name):
    return 0o755 if name == "dist/winharbor" else 0o644


def package(output, payload):
    # Ignore local ownership, wall clock and the temporary file's name.
    with (output.open("wb") as raw,
          gzip.GzipFile(fileobj=raw, filename="", mode="wb", mtime=0) as compressed,
          tarfile.open(fileobj=compressed, mode="w", format=tarfile.GNU_FORMAT) as archive):
        for name, content in sorted(payload.items()):
            entry = tarfile.TarInfo(f"{RELEASE}/{name}")
            entry.mode = mode(name)
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))


def main():
    dist = BASE / "dist"
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dist) as staging:
        stage = Path(staging)
        zipapp(stage / "winharbor")
        # Catch missing imports in the packaged CLI before replacing the last working build.
        version = subprocess.check_output([stage / "winharbor", "--version"], cwd=stage, text=True, timeout=15)
        if version.strip() != "WinHarbor " + METADATA["VERSION"]:
            raise RuntimeError("Packaged executable has the wrong version")
        files = {"winharbor": (stage / "winharbor").read_bytes()}
        payload = {"dist/winharbor": files["winharbor"], **{d: (BASE / d).read_bytes() for d in DOCS}}
        manifest = {
            "schema": 1, "name": "WinHarbor", "version": METADATA["VERSION"],
            "desktopId": METADATA["DESKTOP_ID"], "target": TARGET,
            "requires": {"python": "/usr/bin/python3 >= 3.11", "launcher": ["libX11.so.6"],
                         "windowsApps": ["wine", "wineserver"],
                         "desktop": ["PyGObject", "GTK >= 4.10", "libadwaita >= 1.4"]},
            "optional": {"claudeLinks": ["PyGObject", "GIO", "xdg-utils", "desktop-file-utils"],
                         "browserLinks": ["PyGObject", "GIO", "xdg-utils", "desktop-file-utils"],
                         "rememberedBrowserChoices": ["xdg-desktop-portal", "PermissionStore"],
                         "xboxPC": ["Windows 11", "Windows PowerShell", "Microsoft Store", "Gaming Services"],
                         "gameMode": ["Wine >= 11", "zstd", "Vulkan", "DXVK", "vkd3d-proton"],
                         "mediaEncoding": ["WineHQ 11.0 x64", "gst-inspect-1.0", "nvcudah264enc or openh264enc"],
                         "temporaryDllMounts": ["bubblewrap", "user namespaces"],
                         "documentShortcuts": ["desktop-file-utils"],
                         "documentBadges": ["Nautilus 4", "python3-nautilus >= 4.0"],
                         "privateUpdates": ["gh"],
                         "fileChooser": ["PyGObject", "GIO", "desktop-file-utils"],
                         "japanese": ["fontconfig", "Noto CJK or IPA fonts"],
                         "heroic": ["Heroic Games Launcher (native or Flatpak)"],
                         "steamFlatpak": ["flatpak", "xdg-desktop-portal", "com.valvesoftware.Steam"],
                         "msix": ["osslsigncode 2.16", "ca-certificates"],
                         "pc": ["KVM", "QEMU x86_64 (GTK)", "OVMF", "swtpm", "xorriso (file handoff)"]},
            "files": [{"path": name, "mode": f"{mode(name):04o}", "bytes": len(data), "sha256": digest(data)}
                      for name, data in sorted(payload.items())],
        }
        files["manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
        payload["dist/manifest.json"] = files["manifest.json"]
        # The archive cannot contain its own checksum. The external list also covers the tarball.
        payload["dist/SHA256SUMS"] = sums(files)
        package(stage / PACKAGE, payload)
        files[PACKAGE] = (stage / PACKAGE).read_bytes()
        (stage / "manifest.json").write_bytes(files["manifest.json"])
        (stage / "SHA256SUMS").write_bytes(sums(files))
        for name in (*files, "SHA256SUMS"):
            (stage / name).chmod(mode("dist/" + name))
            os.replace(stage / name, dist / name)
        print(sums(files).decode(), end="")


if __name__ == "__main__":
    main()
