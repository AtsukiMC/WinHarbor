"""Check pinned upstream files without installing or running any of them."""

import argparse
import sys
import tempfile
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from winharbor import (
    components,
    discord_updates,
    line_setup,
    packages,
    redistributables,
    wine_mono,
)
from winharbor.common import Problem


def sources():
    # Both Wine builds must stay available, regardless of the CI host's choice.
    for package in [*components.CATALOG.values(), components.WINEHQ, components.WOW64]:
        yield from package.sources
    for installer in [*redistributables.CATALOG.values(), *wine_mono.RELEASES.values()]:
        yield installer.source
    yield redistributables._CODE_SIGNING
    yield redistributables._TIME_STAMP
    yield packages.CLAUDE_MSIX
    yield line_setup.FULL
    for version in discord_updates.CATALOG:
        for _, file in discord_updates.downloads(version):
            yield file


class HeadRedirect(components.SecureRedirect):
    def redirect_request(self, *args):
        request = super().redirect_request(*args)
        # urllib would change HEAD into GET when following a download redirect.
        request.method = "HEAD"
        return request


def check(source, verify):
    if verify:
        with tempfile.TemporaryDirectory() as tmp:
            components.fetch(source, Path(tmp) / "payload", lambda received: None)
    else:
        with build_opener(HeadRedirect()).open(Request(source.url, method="HEAD"), timeout=15) as response:
            size = response.getheader("Content-Length")
            if response.status != 200 or size != str(source.size):
                raise Problem(f"HTTP {response.status}, size {size} (expected {source.size})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Download and verify size and SHA-256 (over 1 GB).")
    args = parser.parse_args()
    files = list(dict.fromkeys(sources()))
    failed = 0
    for source in files:
        try:
            check(source, args.verify)
        except (Problem, OSError, HTTPException) as exc:
            print(f"FAIL {source.url}: {exc}", file=sys.stderr)
            failed += 1
        else:
            print(f"OK {source.url}", flush=True)
    print(f"{len(files)} files checked, {failed} failures")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
