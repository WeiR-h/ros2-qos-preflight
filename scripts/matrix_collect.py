"""Produce 80 independent software fixtures with a live Nav2 planner."""
import json
import statistics
import time
from pathlib import Path
from nav_collect import run

SCENARIOS = {"normal":"B", "quiet":"A", "late":"B", "old_map":"A", "old_path":"AB",
             "sealed":"C", "recovered":"BBB", "missing":"B"}


def collect(measure):
    samples, grids = [], {}
    for repeat in range(10):
        for case, labels in SCENARIOS.items():
            begin = time.monotonic_ns()
            trace = []
            for k in labels:
                item = measure(k)
                rows = item.pop("costmap")
                if grids.setdefault(k,rows) != rows:
                    raise RuntimeError("inconsistent maps")
                trace.append(item)
            samples.append(dict(case=case, repeat=repeat, observations=trace,
                                elapsed_ms=round((time.monotonic_ns()-begin)/1e6,3)))
    Path("matrix.json").write_text(json.dumps(dict(grids=grids, runs=samples),separators=(",",":")))
    print("Independent cases",len(samples),"Nav2 requests",sum(len(x["observations"]) for x in samples))
    print("Three real measurement windows (ms)",statistics.median(x["elapsed_ms"] for x in samples if x["case"]=="recovered"))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("do not disable assertions")
    run(collect)
