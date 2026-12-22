"""Test GIO's file manager suggestions. Do not run any of the Windows applications."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from gi.repository import Gio

root = Path(os.environ["WINHARBOR_TEST_ROOT"])
home = Path.home()
config = Path(os.environ["XDG_CONFIG_HOME"])
data = Path(os.environ["XDG_DATA_HOME"])
assert os.getuid() and str(root).startswith("/tmp/winharbor-qa.")
assert all(root in path.resolve().parents for path in (home, config, data))
program = Path("dist/winharbor").resolve()
sys.path.insert(0, str(program))

from winharbor import documents


def cli(*args):
    return json.loads(subprocess.check_output([program, "--json", *args], timeout=20))


def main():
    preferences = config / "mimeapps.list"
    # GNOME may already declare a system default for empty files. Supply a
    # known handler so that the expected extra recommendation is deterministic.
    handler = data / "applications/empty-test.desktop"
    handler.parent.mkdir(parents=True, exist_ok=True)
    handler.write_text("[Desktop Entry]\nType=Application\nName=Empty\nExec=/bin/true %f\n"
                       "MimeType=application/x-zerosize;\n")
    baseline = (b"[Default Applications]\ntext/plain=old.desktop;\napplication/zip=previous.desktop;\n"
                b"application/x-zerosize=empty-test.desktop;\n")
    preferences.write_bytes(baseline)
    cli("install")
    executable = home / "自由なアプリ & %F.exe"
    shutil.copyfile("build/fixtures/probe.exe", executable)
    record = cli("app", "add", executable)
    assert not record["trusted"]
    options = [value for ext in documents.EXACT_TYPES for value in ("--documents", ext)]
    cli("app", "shortcut", record["id"], "--multiple", *options)
    entry, = (data / "applications").glob("*.App*.desktop")
    subprocess.run(["desktop-file-validate", entry], check=True, timeout=6)
    info = Gio.DesktopAppInfo.new_from_filename(str(entry))
    expected = {mime for types in documents.EXACT_TYPES.values() for mime in types}
    assert set(info.get_supported_types()) == expected | {"application/x-zerosize"}
    assert Gio.AppInfo.get_default_for_type("application/x-zerosize", False).get_id() == handler.name
    assert len(expected) == 89 and len(documents.EXACT_TYPES) == 99
    for suffix, types in documents.EXACT_TYPES.items():
        doc = home / ("文書 & %F 原本" + suffix)
        doc.touch()
        mime, _ = Gio.content_type_guess(str(doc), None)
        assert any(Gio.content_type_equals(t, mime) for t in types), (suffix, mime)
        assert any(a.get_id() == entry.name for a in Gio.AppInfo.get_all_for_type(mime)), (suffix, mime)
        assert documents.selected_file(suffix, doc) == str(doc)
    print("PASS GIO found all 99 file name extensions and their Windows shortcut (89 format types plus empty files)")
    cli("app", "shortcut", record["id"], "--documents", "none")
    assert "MimeType=" not in entry.read_text()
    assert preferences.read_bytes() == baseline and not cli("status", "--all")
    print("PASS registration and removal neither launched the app nor rewrote the defaults")


if __name__ == "__main__":
    main()
