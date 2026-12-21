"""Check glyph fallback in DirectWrite layouts, including an existing prefix without CJK fonts."""

import json
import os
import shutil
import subprocess
from pathlib import Path

from PIL import Image

OUT = Path("/evidence")
assert Path.home() == Path("/tmp/winharbor-qa.offline/home") and os.getuid() != 0


def cli(*args):
    return json.loads(subprocess.check_output(["dist/winharbor", "--json", *args], timeout=150))


def draw(env, bits):
    binary = OUT / f"dwrite{bits}.exe"
    shutil.copyfile(f"build/fixtures/dwrite{bits}.exe", binary)
    job = cli("open", binary, "-e", env, "--wait-env")
    output = cli("logs", job["id"])
    assert job["phase"] == "done", output[-900:]
    rows = [line.split()[1:] for line in output.splitlines() if line.startswith("Row ")]
    raw = OUT / "directwrite.bgrx"
    image = Image.frombytes("RGB", (1130, 480), raw.read_bytes(), "raw", "BGRX")
    raw.unlink()
    image.save(OUT / f"directwrite-{bits}.png")
    (OUT / f"directwrite-{bits}.json").write_text(json.dumps(rows))
    assert len(rows) == 12, rows
    for number, (index, count, missing, width, height) in enumerate(rows):
        assert int(index) == number and int(count) == 36 and int(missing) == 0, (bits, rows[number])
        assert 300 < float(width) < 850 and 0 < float(height) < 36, (bits, rows[number])
        sample = image.crop((280, number * 40, 1128, (number + 1) * 40)).convert("L")
        assert sample.getextrema()[0] < 64 and sum(sample.histogram()[:192]) > 300
    print(f"PASS DirectWrite x{bits}: 12 text layouts, 36 glyphs each, no missing glyphs, rendered pixels", flush=True)


def main():
    env = cli("env", "create", "日本語")["id"]
    assert cli("env", "init", env)["phase"] == "done"
    if Path("/inputs").is_dir():
        # Initialize first, then install. A pre-existing prefix must pick up
        # newly added private fonts on the next launch.
        before = cli("env", "fonts", env)
        assert not before["noto"] and before["system_noto"] is False
        assert cli("component", "install", "noto", "--from-dir", "/inputs")["installed"]
        after = cli("env", "fonts", env)
        assert after["noto"] and after["system_noto"] is False
        print("PASS Noto CJK installed after prefix initialization without changing system fonts", flush=True)
    for bits in (64, 32):
        draw(env, bits)


if __name__ == "__main__":
    main()
