"""Build the x64 Media Foundation transforms from source."""

import hashlib
import io
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

MEDIA = Path(__file__).resolve().parent / "media"
COMPILER = "x86_64-w64-mingw32-gcc-posix"
ARCHIVE = "vo-aacenc_0.1.3.orig.tar.gz"
URL = "https://deb.debian.org/debian/pool/main/v/vo-aacenc/" + ARCHIVE
# Debian's vo-aacenc_0.1.3-2.dsc pins the upstream archive.
SIZE = 612463
SHA256 = "e51a7477a359f18df7c4f82d195dab4e14e7414cbd48cf79cc195fc446850f36"
LIBRARIES = ("-lmfplat", "-lmfuuid", "-lwmcodecdspuuid", "-lole32", "-loleaut32",
             "-luuid", "-lstrmiids", "-ladvapi32")


def _source() -> bytes:
    cache = Path(os.getenv("XDG_CACHE_HOME", ""))
    if not cache.is_absolute():
        cache = Path.home() / ".cache"
    path = cache / "winharbor-build" / ARCHIVE
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise RuntimeError(f"Expected a regular file at {path}")
    cached = path.is_file()
    with path.open("rb") if cached else urlopen(URL, timeout=30) as stream:
        data = stream.read(SIZE + 1)
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
        raise RuntimeError(f"Unexpected size or SHA-256 for {path if cached else URL}")
    if not cached:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as work:
            download = Path(work) / ARCHIVE
            download.write_bytes(data)
            download.replace(path)
    return data


def build(stage: Path) -> dict[str, Path]:
    with tempfile.TemporaryDirectory(dir=stage) as work:
        # Extract the exact bytes just verified, even if the cache changes.
        with tarfile.open(fileobj=io.BytesIO(_source()), mode="r:gz") as archive:
            archive.extractall(work, filter="data")
        source = Path(work) / "vo-aacenc-0.1.3"
        includes = ["-Icommon/include", "-Iaacenc/basic_op", "-Iaacenc/inc"]
        sources = [Path("common/cmnMemory.c")]
        for directory in ("aacenc/basic_op", "aacenc/src"):
            sources.extend(path.relative_to(source) for path in sorted((source / directory).glob("*.c")))
        # The fixed-point codec relies on wrapping signed arithmetic. Compile
        # it separately so our own sources retain strict warnings.
        subprocess.run([COMPILER, "-O2", "-fwrapv", "-fno-strict-aliasing", *includes,
                        "-c", *sources], cwd=source, check=True)
        objects = [path.stem + ".o" for path in sources]
        for name, inputs in (("aac", [MEDIA / "aac.c", MEDIA / "vo.c", *objects]),
                             ("h264", [MEDIA / "h264.c"])):
            subprocess.run([
                COMPILER, "-Os", "-s", "-shared", "-Wall", "-Wextra", "-Werror",
                "-Wl,--no-insert-timestamp", f"-ffile-prefix-map={MEDIA}=tools/media",
                *includes, *inputs, *LIBRARIES, "-o", f"wh-{name}.dll",
            ], cwd=source, check=True)

        notice = source / "vo-aacenc-NOTICE.txt"
        notice.write_bytes(b"\n\n".join((source / name).read_bytes()
                                        for name in ("NOTICE", "aacenc/NOTICE", "COPYING")))
        assets = {}
        for name in ("wh-aac.dll", "wh-h264.dll", notice.name):
            assets[f"winharbor/assets/{name}"] = (source / name).replace(stage / name)
        return assets
