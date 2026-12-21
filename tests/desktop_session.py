"""Window management inside offline.sh's private X session."""

import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from gi.repository import Gio


@contextmanager
def desktop():
    assert Path.home() == Path("/tmp/winharbor-qa.offline/home") and os.getuid()
    assert {line.partition(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()
            if ":" in line} <= {"lo"}
    root = Path("/opt/test-wm") if Path("/opt/test-wm").is_dir() else Path("/")
    env = dict(os.environ, LD_LIBRARY_PATH=str(root / "usr/lib/x86_64-linux-gnu"),
               XDG_DATA_DIRS=f"{root}/usr/share:/usr/share")
    with subprocess.Popen([root / "usr/bin/openbox", "--sm-disable", "--config-file",
                           root / "etc/xdg/openbox/rc.xml"], env=env) as wm:
        try:
            yield
            assert wm.poll() is None
        finally:
            wm.terminate()
            wm.wait(timeout=5)


def desktop_open(cli, app, document, group=None):
    """Use a real, explicitly enabled GIO file association inside the private HOME."""
    home = Path.home()
    assert home == Path("/tmp/winharbor-qa.offline/home")
    defaults = home / ".config/mimeapps.list"
    original = defaults.read_bytes() if defaults.exists() else None
    cli("app", "edit", app, "--trust")
    if group:
        cli("app", "shortcut", app, "--documents", group)
    with document.open("rb") as stream:
        mime, _ = Gio.content_type_guess(str(document), stream.read(8192))
    entry, = (home / ".local/share/applications").glob(f"*.App{app}.desktop")
    subprocess.run(["desktop-file-validate", entry], check=True, timeout=5)
    # GIO may cache the list of known programs in an existing process.
    listing = subprocess.check_output(["gio", "mime", mime], text=True, timeout=5)
    assert entry.name in listing, (mime, listing)
    assert (defaults.read_bytes() if defaults.exists() else None) == original
    history = {job["id"] for job in cli("status", "--all")}
    subprocess.run(["gio", "launch", entry, document], check=True, timeout=8)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        started = [job for job in cli("status", "--all") if job["id"] not in history]
        if started:
            job, = started
            assert job["app"] == app and not job["error"]
            print(f"PASS GIO opened {document.suffix} using the registered Windows application", flush=True)
            return job
        time.sleep(0.15)
    raise AssertionError("Desktop action did not reach the Windows app")
