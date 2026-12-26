"""Encode and decode a short clip using the packaged DLLs in a fresh Wine prefix.

Run with sh tools/isolated.sh tests/media_flow.py /absolute/path/to/bin/wine.
"""

import json
import os
import subprocess
import sys
from array import array
from pathlib import Path


def probe(path):
    result = subprocess.run([
        "ffprobe", "-v", "error", "-count_frames", "-show_entries",
        "stream=codec_name,width,height,sample_rate,channels,nb_read_frames",
        "-of", "json", path,
    ], check=True, stdout=subprocess.PIPE, timeout=30)
    stream, = json.loads(result.stdout)["streams"]
    return stream


def decode(path, *options):
    return subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-threads", "2",
        "-i", path, *options, "-",
    ], check=True, stdout=subprocess.PIPE, timeout=30).stdout


def check_video(path):
    stream = probe(path)
    assert stream == {"codec_name": "h264", "width": 640, "height": 360, "nb_read_frames": "48"}, stream
    # Raw H.264 has no container timestamps. The C fixture checks the clock
    # before saving. Decode in presentation order to catch missing B frames.
    data = decode(path, "-vf", "crop=4:4:0:0", "-fps_mode", "passthrough", "-pix_fmt", "yuv420p",
                  "-f", "rawvideo")
    assert len(data) == 48 * 24, len(data)
    for i, luma in enumerate(data[::24]):
        assert abs(luma - (16 + i * 4)) <= 2, (i, luma)


def check_audio(path):
    stream = probe(path)
    assert stream == {"codec_name": "aac", "sample_rate": "48000", "channels": 2,
                      "nb_read_frames": "75"}, stream
    samples = array("h", decode(path, "-f", "s16le"))
    assert len(samples) == 2 * 76800, len(samples)
    # Detect silence from encoder priming and loss of the final samples.
    # Count rising zero crossings in a full second away from the edges.
    for channel, frequency in enumerate((440, 660)):
        tone = samples[channel::2]
        assert max(map(abs, tone[:256])) > 500, (channel, "silent start")
        assert max(map(abs, tone[-256:])) > 500, (channel, "silent end")
        crossings = sum(tone[i] < 0 <= tone[i + 1] for i in range(10000, 58000))
        assert abs(crossings - frequency) <= 1, (channel, crossings)


def main(loader):
    root = Path(os.environ["WINHARBOR_TEST_ROOT"])
    assert root in Path.home().parents and str(root).startswith("/tmp/winharbor-qa.")
    assert os.getuid() and loader.is_absolute()
    sys.path.insert(0, str(Path("dist/winharbor").resolve(strict=True)))
    from winharbor import media
    from winharbor.common import inspect_file
    from winharbor.wine import Wine

    wine = Wine.detect({"id": "test", "loader": str(loader), "server": str(loader.with_name("wineserver"))})
    work = root / "media"
    work.mkdir()
    program = work / "media.exe"
    subprocess.run([
        "x86_64-w64-mingw32-gcc-posix", "-Os", "-Wall", "-Wextra", "-Werror", "tests/media.c",
        "-o", program, "-lmfplat", "-lmfuuid", "-lole32", "-luuid",
    ], check=True, timeout=30)
    prefix = Path.home() / "media"
    prefix.mkdir()
    session = wine.session(prefix, "win64")
    output = sys.stdout.fileno()
    session.initialize("win10", output, lambda stage: print(stage, flush=True))
    builtin = prefix / "drive_c/windows/system32/mfh264enc.dll"
    original = builtin.read_bytes()
    if not media.configure(session, output):
        raise RuntimeError(f"Media registration failed with {wine.signature}")
    assert builtin.read_bytes() == original
    with session.start(inspect_file(str(program)), [], work, output) as process:
        try:
            result = process.wait(timeout=120)
        except subprocess.TimeoutExpired:
            process.kill()
            raise
        if result:
            raise subprocess.CalledProcessError(result, process.args)
    session.wait_server(timeout=60)
    check_video(work / "video.h264")
    for name in ("audio.aac", "indices.aac"):
        check_audio(work / name)
    os.environ["WINHARBOR_DISABLE_ADAPTERS"] = "1"
    assert not media.configure(session, output)
    assert "GST_PLUGIN_FEATURE_RANK" not in session.env
    registry = (prefix / "system.reg").read_bytes()
    assert all(name.encode() not in registry for name in media._CLASSES)
    del os.environ["WINHARBOR_DISABLE_ADAPTERS"]
    assert media.configure(session, output)
    assert builtin.read_bytes() == original
    print("PASS 1.6 seconds of H.264 and stereo AAC-LC on both audio clocks")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
