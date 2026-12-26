"""Build Debian, Fedora and Arch Linux packages without root privileges or maintainer scripts."""

import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.build import DOCS
from winharbor import DESKTOP_ID, ICON_NAME, VERSION
from winharbor.desktop import render


def payload(stage, kind):
    def add(path, content, mode=0o644):
        target = stage / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        target.chmod(mode)
        return target

    dist = ROOT / "dist"
    program = add("usr/bin/winharbor", (dist / "winharbor").read_bytes(), 0o755)
    version = subprocess.check_output([program, "--version"], timeout=15, text=True).strip()
    if version != "WinHarbor " + VERSION:
        raise SystemExit("Rebuild dist/winharbor before packaging.")
    entry = add(f"usr/share/applications/{DESKTOP_ID}.desktop", render(Path("/usr/bin/winharbor")))
    subprocess.run(["desktop-file-validate", entry], check=True)
    for icon in (DESKTOP_ID, ICON_NAME):
        add(f"usr/share/icons/hicolor/scalable/apps/{icon}.svg", (ROOT / "winharbor/assets/icon.svg").read_bytes())
    # Preserve the relative links in both the English and Japanese guides.
    for document in DOCS:
        add("usr/share/doc/winharbor/" + document, (ROOT / document).read_bytes())
    # Use the notices shipped with this binary, even for an offline repack.
    with zipfile.ZipFile(program) as package:
        notice = package.read("winharbor/assets/vo-aacenc-NOTICE.txt")
    license_text = (ROOT / "LICENSE").read_bytes()
    if kind == "deb":
        add("usr/share/doc/winharbor/copyright",
            license_text + b"\n\nvo-aacenc (Apache-2.0)\n\n" + notice)
    else:
        add("usr/share/licenses/winharbor/LICENSE", license_text)
        add("usr/share/licenses/winharbor/vo-aacenc-NOTICE.txt", notice)


def deb(folder, stage):
    name = f"winharbor_{VERSION}_amd64.deb"
    control = stage / "DEBIAN/control"
    control.parent.mkdir()
    control.parent.chmod(0o755)
    control.write_text(f"""Package: winharbor
Version: {VERSION}
Section: utils
Priority: optional
Architecture: amd64
Maintainer: AtsukiMC <234357904+AtsukiMC@users.noreply.github.com>
Depends: python3 (>= 3.11), python3-gi, gir1.2-gtk-4.0 (>= 4.10), gir1.2-adw-1 (>= 1.4), libx11-6, libc6 (>= 2.34), desktop-file-utils, shared-mime-info, libfreetype6, fontconfig, ca-certificates, libxext6, libxrender1, libxrandr2, libxi6, libxcursor1, libxcomposite1
Recommends: zstd, vulkan-tools, libxdamage1, gstreamer1.0-tools, gstreamer1.0-plugins-bad, xdg-utils, python3-nautilus (>= 4.0), fonts-noto-cjk | fonts-ipafont-gothic
Suggests: gh
Description: Manage Windows applications and documents on Linux
 WinHarbor manages Wine environments, application shortcuts and file handling
 for the current user. Wine and Windows applications are not bundled.
""")
    control.chmod(0o644)
    output = folder / name
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", stage, output], check=True)
    return output


def rpm(folder, stage):
    # rpmbuild normally strips ELF binaries. Our executable also contains a ZIP.
    spec = folder / "winharbor.spec"
    spec.write_text(f"""%global __os_install_post %{{nil}}
%global _build_id_links none
Name: winharbor
Version: {VERSION}
Release: 1
Summary: Manage Windows applications and documents on Linux
License: MIT AND Apache-2.0
URL: https://github.com/AtsukiMC/WinHarbor
ExclusiveArch: x86_64
Requires: python3 >= 3.11, python3-gobject, gobject-introspection, gtk4 >= 4.10, libadwaita >= 1.4
Requires: libXext, libXrender, libXrandr, libXi, libXcursor, libXcomposite
Requires: desktop-file-utils, shared-mime-info, libX11, fontconfig, freetype, ca-certificates
Recommends: xdg-utils, google-noto-sans-cjk-vf-fonts, zstd, vulkan-tools

%description
WinHarbor launches Windows apps through Wine and integrates them with the Linux desktop.

%install
mkdir -p "%{{buildroot}}"
cp -a "%{{_sourcedir}}/usr" "%{{buildroot}}/"

%files
%defattr(-,root,root,-)
%attr(0755,root,root) /usr/bin/winharbor
/usr/share/applications/{DESKTOP_ID}.desktop
/usr/share/icons/hicolor/scalable/apps/*.svg
%license /usr/share/licenses/winharbor
%doc /usr/share/doc/winharbor
""")
    subprocess.run(["rpmbuild", "-bb", "--quiet", "--define", f"_topdir {folder}",
                    "--define", f"_sourcedir {stage}", "--define", "_buildhost localhost",
                    "--define", "use_source_date_epoch_as_buildtime 1",
                    "--define", "clamp_mtime_to_source_date_epoch 1", spec], check=True)
    output = folder / "RPMS/x86_64" / f"winharbor-{VERSION}-1.x86_64.rpm"
    header = subprocess.check_output(["rpm", "-qp", "--qf", "%{BUILDHOST} %{BUILDTIME}", output], text=True)
    if header != "localhost " + os.environ["SOURCE_DATE_EPOCH"]:
        raise SystemExit("RPM must use the normalized build host and timestamp.")
    with tempfile.TemporaryFile() as archive:
        subprocess.run(["rpm2cpio", output], stdout=archive, check=True)
        archive.seek(0)
        contents = subprocess.check_output(["cpio", "--quiet", "-i", "--to-stdout", "./usr/bin/winharbor"],
                                           stdin=archive)
    if contents != (stage / "usr/bin/winharbor").read_bytes():
        raise SystemExit("RPM packaging modified the launcher.")
    return output


def arch(folder, stage):
    template = (ROOT / "tools/PKGBUILD.in").read_text()
    (folder / "PKGBUILD").write_text(template.replace("@VERSION@", VERSION))
    # The payload is already built. Host package names need not match Arch.
    subprocess.run(["makepkg", "--nodeps", "--noconfirm", "--nosign"], cwd=folder, check=True,
                   env=dict(os.environ, PKGDEST=str(folder), PACKAGER="WinHarbor maintainers"))
    output = folder / f"winharbor-{VERSION}-1-x86_64.pkg.tar.zst"
    contents = subprocess.check_output(["tar", "--zstd", "-xOf", output, "usr/bin/winharbor"])
    if contents != (stage / "usr/bin/winharbor").read_bytes():
        raise SystemExit("Arch packaging modified the launcher.")
    return output


def build(kind):
    if platform.machine() != "x86_64":
        raise SystemExit("Native packages currently target x86_64.")
    # Use the release commit time when available. Source archives have no .git.
    epoch = int(os.environ.setdefault("SOURCE_DATE_EPOCH", "1"))
    if not 0 < epoch < 2**32:
        raise SystemExit("Invalid SOURCE_DATE_EPOCH for native packages.")
    dist = ROOT / "dist"
    with tempfile.TemporaryDirectory(dir=dist) as tmp:
        folder = Path(tmp)
        stage = folder / "package"
        payload(stage, kind)
        for path in [stage, *stage.rglob("*")]:
            if path.is_dir():
                path.chmod(0o755)
            os.utime(path, (epoch, epoch))
        output = {"deb": deb, "rpm": rpm, "arch": arch}[kind](folder, stage)
        target = output.replace(dist / output.name)
    if kind == "deb":
        shutil.copyfile(dist / "winharbor", dist / f"WinHarbor-{VERSION}-linux-x86_64")
    print(target)


if __name__ == "__main__":
    build(sys.argv[1])
