"""Open and render local Linux documents with three unmodified Windows ZIP applications."""

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop_session import desktop, desktop_open

HOME = Path.home()
OUT = Path("/evidence")
assert HOME == Path("/tmp/winharbor-qa.offline/home") and os.getuid()
APPS = (
    ("pdf", "SumatraPDF-3.6.1-64.zip", "SumatraPDF-3.6.1-64.exe",
     "98b33a518d42986856d225064b0cd2d3643ecf78cbf84ab873d26cc51877a544"),
    ("png", "qView-7.1-win64.zip", "qView/qView.exe",
     "dce9dc09be15c003d5bf4a73971b7e66790c66692db163813b9f266341bcaa25"),
    ("mp4", "vlc-3.0.24-win64.zip", "vlc-3.0.24/vlc.exe",
     "fcf30850371ad10c9373cc4f0f4501e7dee49e3e9ae9f20c72fb2661a1ca6323"),
)


def cli(*args):
    raw = subprocess.check_output(["dist/winharbor", "--json", *args], timeout=120)
    return json.loads(raw)


def fixtures():
    files = {}
    for ext, *_ in APPS:
        files[ext] = HOME / f"日本語の 資料 & 100%.{ext}"
    image = Image.new("RGB", (640, 360), (240, 35, 44))
    ImageDraw.Draw(image).rectangle((320, 0, 639, 359), fill=(23, 225, 91))
    image.save(files["png"])
    image.save(files["pdf"], resolution=72, quality=95)
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-threads", "1", "-filter_threads", "1",
                    "-loop", "1", "-framerate", "10", "-i", files["png"],
                    "-vf", "hflip=enable='gte(mod(t,4),2)'", "-t", "40", "-pix_fmt", "yuv420p",
                    "-c:v", "libx264", "-threads", "1", files["mp4"]], check=True, timeout=25)
    return files


def rendered(ext, reverse=False, timeout=24):
    # Observe real output, not a process ID or a title. The movie must switch sides.
    deadline = time.monotonic() + timeout
    while True:
        image = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
        small = image.resize((136, 90))
        red_x, green_x = [], []
        for y in range(small.height):
            for x in range(small.width):
                r, g, b = small.getpixel((x, y))[:3]
                if r > 200 and g < 70 and b < 80:
                    red_x.append(x)
                if r < 60 and g > 190 and b < 125:
                    green_x.append(x)
        red, green = len(red_x), len(green_x)
        if min(red, green) > 120 and (sum(red_x) / red > sum(green_x) / green) == reverse:
            if ext == "png" and min(red, green) < 900:
                # qView's first-run modal otherwise covers the image. Only
                # dismiss that specific window, leaving its update checkbox alone.
                if not (OUT / "welcome.png").exists():
                    welcome = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "^ようこそ$"],
                                             check=False, text=True, capture_output=True, timeout=4)
                    if welcome.returncode == 0:
                        image.save(OUT / "welcome.png")
                        subprocess.run(["xdotool", "windowfocus", "--sync", welcome.stdout.strip(),
                                        "key", "--clearmodifiers", "Escape"], check=True, timeout=5)
            else:
                image.save(OUT / f"{ext}{'-next' if reverse else ''}.png")
                return
        if time.monotonic() >= deadline:
            image.save(OUT / f"{ext}-timeout.png")
            tree = subprocess.check_output(["xwininfo", "-root", "-tree"], text=True, timeout=5)
            print(tree[:1250], flush=True)
            raise AssertionError(f"Missing {ext} test pattern (red={red}, green={green})")
        time.sleep(0.2)


def privacy_window():
    # A splash can disappear between XQueryTree and XGetWindowAttributes.
    # Repeat only the read of the window list, within the same 18 seconds.
    deadline = time.monotonic() + 18
    while (remaining := deadline - time.monotonic()) > 0:
        result = subprocess.run(
            ["xdotool", "search", "--onlyvisible", "--name", "^プライバシーとネットワークポリシー$"],
            text=True, capture_output=True, check=False, timeout=remaining)
        if result.returncode == 0:
            window = result.stdout.strip()
            assert window.isdigit(), window
            return window
        if result.returncode != 1 or (result.stderr and "BadWindow" not in result.stderr):
            result.check_returncode()
        time.sleep(0.15)
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(OUT / "privacy-missing.png")
    raise AssertionError("The VLC privacy dialog did not appear")


def privacy(job):
    # Operate only the fresh, isolated VLC profile. Keep both online services off.
    window = privacy_window()
    time.sleep(0.6)
    blocked = subprocess.run(["dist/winharbor", "stop", job["id"]], check=False, timeout=10,
                             capture_output=True, text=True)
    assert blocked.returncode == 1 and "確認画面" in blocked.stderr, (blocked.stdout, blocked.stderr)
    assert any(row["id"] == job["id"] and row["phase"] == "running" for row in cli("status"))
    print("PASS Stop detected the unanswered VLC dialog without accepting it or killing the app", flush=True)
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(OUT / "privacy.png")
    subprocess.run(["xdotool", "windowactivate", "--sync", window], check=True, timeout=5)
    for x, y in ((27, 261), (27, 285)):
        subprocess.run(["xdotool", "mousemove", "--window", window, str(x), str(y), "click", "1"],
                       timeout=4, check=True)
        time.sleep(0.25)
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(OUT / "privacy-off.png")
    subprocess.run(["xdotool", "mousemove", "--window", window, "322", "322", "sleep", "0.15", "click", "1"], timeout=4, check=True)
    deadline = time.monotonic() + 5
    while subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "^プライバシーとネットワークポリシー$"],
                         check=False, capture_output=True, timeout=4).returncode == 0:
        if time.monotonic() >= deadline:
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(OUT / "privacy-timeout.png")
            raise AssertionError("VLC is still waiting for a choice")
        time.sleep(0.15)


def main():
    net = Path("/proc/net/dev").read_text().splitlines()
    assert {s.partition(":")[0].strip() for s in net if ":" in s} <= {"lo"}
    cli("install")
    files = fixtures()
    environment = None
    for ext, filename, member, checksum in APPS:
        package = Path("/inputs") / filename
        with package.open("rb") as source:
            assert hashlib.file_digest(source, "sha256").hexdigest() == checksum
        info = cli("portable", "info", package)
        assert {"path": member, "arch": "x64"} in info["executables"]
        app = cli("portable", "add", package, "--exe", member)
        environment = environment or app["environment"]
        assert app["environment"] == environment == cli("env", "default")["id"]
        path = files[ext]
        original = path.read_bytes()
        print(f"PASS added {app['name']} from {filename} to the shared C: drive", flush=True)
        job = cli("run", app["id"], "--file", path, "--detach")
        if ext == "mp4":
            privacy(job)
        verify_rendering(job, path, member, original)
        group = {"pdf": "pdf", "png": "image", "mp4": "video"}[ext]
        verify_rendering(desktop_open(cli, app["id"], path, group), path, member, original)


def verify_rendering(job, path, member, original):
    ext = path.suffix[1:]
    rendered(ext)
    if ext == "mp4":
        rendered(ext, reverse=True, timeout=6)
    print(f"PASS {member} rendered {path.name}", flush=True)
    cli("stop", job["id"])
    deadline = time.monotonic() + 25
    while cli("status") and time.monotonic() < deadline:
        time.sleep(0.2)
    if remaining := cli("status"):
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(OUT / f"{ext}-close.png")
        raise AssertionError([(j["title"], j["phase"]) for j in remaining])
    result = next(j for j in cli("status", "--all") if j["id"] == job["id"])
    assert result["phase"] == "done" and result["code"] == 0, result["phase"]
    assert path.read_bytes() == original
    print(f"PASS {member} closed normally and left the original unchanged", flush=True)


if __name__ == "__main__":
    with desktop():
        main()
