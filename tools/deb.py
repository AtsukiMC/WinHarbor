"""Build a root-owned Debian package without root privileges or maintainer scripts."""

import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.build import DOCS
from winharbor import DESKTOP_ID, ICON_NAME, VERSION
from winharbor.desktop import render


def build():
    if platform.machine() != "x86_64":
        raise SystemExit("The Debian package currently targets amd64.")
    dist = ROOT / "dist"
    name = f"winharbor_{VERSION}_amd64.deb"
    with tempfile.TemporaryDirectory(dir=dist) as folder:
        stage = Path(folder) / "package"

        def add(path, content, mode=0o644):
            target = stage / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            target.chmod(mode)
            return target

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
            if document != "LICENSE":
                add("usr/share/doc/winharbor/" + document, (ROOT / document).read_bytes())
        add("usr/share/doc/winharbor/copyright", (ROOT / "LICENSE").read_bytes())
        add("DEBIAN/control", f"""Package: winharbor
Version: {VERSION}
Section: utils
Priority: optional
Architecture: amd64
Maintainer: AtsukiMC <234357904+AtsukiMC@users.noreply.github.com>
Depends: python3 (>= 3.11), python3-gi, gir1.2-gtk-4.0 (>= 4.10), gir1.2-adw-1 (>= 1.4), libx11-6, libc6 (>= 2.34), desktop-file-utils
Recommends: ca-certificates, xdg-utils, python3-nautilus (>= 4.0), fonts-noto-cjk | fonts-ipafont-gothic
Suggests: gh
Description: Manage Windows applications and documents on Linux
 WinHarbor manages Wine environments, application shortcuts and file handling
 for the current user. Wine and Windows applications are not bundled.
""".encode())
        for path in [stage, *stage.rglob("*")]:
            if path.is_dir():
                path.chmod(0o755)
        output = Path(folder) / name
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", stage, output],
                       env=dict(os.environ, SOURCE_DATE_EPOCH="1"), check=True)
        output.replace(dist / name)
    shutil.copyfile(dist / "winharbor", dist / f"WinHarbor-{VERSION}-linux-x86_64")
    print(dist / name)


if __name__ == "__main__":
    build()
