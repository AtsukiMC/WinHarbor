"""Measure launcher-side manifest selection in a synthetic library. Never run Steam."""

import argparse
import hashlib
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch


def measure(binary):
    sys.path.insert(0, str(binary))
    from winharbor import VERSION, games
    from winharbor.store import Store

    with tempfile.TemporaryDirectory(prefix="winharbor-steam-bench-") as home, patch.dict(
            os.environ, {"HOME": home, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}, clear=True):
        store = Store()
        apps = Path(home) / ".local/share/Steam/steamapps"
        (apps / "common/Benchmark").mkdir(parents=True)
        for number in range(1000, 2000):
            content = (f'"AppState" {{ "appid" "{number}" "name" "Game {number}" '
                       '"installdir" "Benchmark" "StateFlags" "4" }')
            (apps / f"appmanifest_{number}.acf").write_text(content)

        key = games.bookmark(store, "Sample", "1821")["id"]
        parse = games._manifest
        reads = 0

        def inspect(path):
            nonlocal reads
            reads += 1
            return parse(path)

        def selected(current, platform, target, client):
            assert current is store
            return platform, target, client

        with (patch.object(games, "steam_clients", lambda _: {"system": ["test"]}),
              patch.object(games, "_manifest", inspect), patch.object(games, "launch", selected)):
            times, counts = [], []
            for _ in range(21):
                reads = 0
                start = time.perf_counter_ns()
                result = games.run_saved(store, key)
                times.append((time.perf_counter_ns() - start) / 1_000_000)
                counts.append(reads)
                assert result == ("steam", "1821", "system")
            assert len(set(counts)) == 1
        return {
            "version": VERSION, "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            "manifests": 1000, "warm_runs": 20, "opened": counts[-1],
            "median_ms": round(statistics.median(times[1:]), 3),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?", default=Path("dist/winharbor"),
                        help="Path to a trusted local WinHarbor build")
    print(json.dumps(measure(parser.parse_args().binary.resolve(strict=True))))
