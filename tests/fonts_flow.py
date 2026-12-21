"""Real GDI glyph, DPI and pixel checks, with or without host fonts."""

import json
import os
import shutil
import subprocess
from pathlib import Path

from PIL import Image

OUT = Path("/evidence")
assert Path.home() == Path("/tmp/winharbor-qa.offline/home") and os.getuid() != 0


def cli(*args):
    result = subprocess.run(["dist/winharbor", "--json", *args], capture_output=True, text=True, check=False, timeout=180)
    assert result.returncode == 0, (args, result.stderr)
    return json.loads(result.stdout)


def capture(env, bits, height, name):
    program = OUT / f"type{bits}.exe"
    if not program.exists():
        shutil.copyfile(f"build/fixtures/type{bits}.exe", program)
    job = cli("open", program, "-e", env, "--wait-env", "--", str(height))
    output = cli("logs", job["id"])
    assert job["phase"] == "done", output[-900:]
    dpi = next(int(line.split()[1]) for line in output.splitlines() if line.startswith("DPI "))
    rows = [list(map(int, line.split())) for line in output.splitlines() if line[:1].isdigit() and ":" not in line]
    assert len(rows) == 16 and [row[0] for row in rows] == list(range(16)), rows
    raw = OUT / "letters.bgrx"
    image = Image.frombytes("RGB", (1400, 736), raw.read_bytes(), "raw", "BGRX")
    raw.unlink()
    image.save(OUT / f"{name}.png")
    (OUT / f"{name}.json").write_text(json.dumps({"dpi": dpi, "metrics": rows}))
    for index, total, ascent, width, missing in rows:
        # Keep the original bounds up to 150%. The last two sizes need a wider canvas.
        max_height, max_width = (31, 805) if height <= 21 else (41, 1070)
        assert 0 < ascent <= total < max_height and 200 < width < max_width, (name, index, width)
        line = image.crop((320, index * 46, 320 + width, (index + 1) * 46))
        assert line.convert("L").getextrema()[0] < 64
        if index in (2, 3, 4, 5, 6, 7, 8, 13):
            assert missing == 0, (name, index, missing)
    return dpi, image


def main():
    bundled = Path("/inputs").is_dir()
    if bundled:
        assert cli("component", "install", "fonts", "--from-dir", "/inputs")["installed"]
        assert not Path("/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf").exists()
        print("PASS Verified private IPA fonts, no system CJK fonts mounted", flush=True)
    env = cli("env", "create", "日本語")["id"]
    assert cli("env", "init", env)["phase"] == "done"
    settings = cli("env", "fonts", env)
    assert settings["missing"] == 0 and settings["fonts"] == bundled, settings
    assert capture(env, 64, 14, "original")[0] == 96
    print("PASS GDI x64: Japanese names, digits, glyph coverage and row bounds at 96 DPI", flush=True)
    cli("env", "fonts", env, "--scale", "125", "--render", "lcd", "--repair")
    dpi, lcd = capture(env, 32, 17, "larger")
    assert dpi == 120, dpi
    print("PASS GDI x86: 125% scale reported 120 DPI, checked glyph coverage and row bounds", flush=True)
    cli("env", "fonts", env, "--scale", "150", "--render", "gray")
    dpi, gray = capture(env, 64, 21, "grayscale")
    assert dpi == 144, dpi
    assert any(r != b or r != g for r, g, b in lcd.getdata())
    assert not any(r != b or r != g for r, g, b in gray.getdata())
    print("PASS GDI x64: 150% scale reported 144 DPI. RGB and grayscale differ at pixel level", flush=True)
    for scale, bits, height in ((175, 32, 24), (200, 64, 28)):
        cli("env", "fonts", env, "--scale", str(scale))
        dpi, _ = capture(env, bits, height, f"scale-{scale}")
        assert dpi == scale * 96 // 100 and cli("env", "fonts", env)["render"] == "gray"
        print(f"PASS GDI x{bits}: {scale}% scale reported {dpi} DPI, grayscale preference retained", flush=True)
    cli("env", "fonts", env, "--reset")
    assert capture(env, 32, 14, "reset")[0] == 96
    assert cli("env", "fonts", env)["render"] == "auto"
    print("PASS Restored the original display settings", flush=True)
    for item in OUT.glob("type*.exe"):
        item.unlink()


if __name__ == "__main__":
    main()
