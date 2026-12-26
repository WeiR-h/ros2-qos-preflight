"""Run the per-source counterexample through the published CLI."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import time

from acceptance import example, run_cli


def source(unit, gid, epoch, sent, received, origin=None):
    return dict(unit=unit, endpoint="output", origin=origin or unit, gid=gid, epoch=epoch,
                sent=sent, received=received)


def check_sources(cli):
    old, new, plan = [example("restart/" + x) for x in ("old", "new", "both-down")]
    plan["required"][0]["min_publisher_units"] = 2
    for snapshot in (old, new):
        for i in range(2):
            snapshot["units"][i]["endpoints"][0]["gid"] = str(i + 1) * 32
    now = time.time_ns() // 1000000
    start = now - 2000
    obs = dict(old, batch="two", captured_ms=start-10)
    key = dict(unit="monitor", endpoint="input")
    rules = dict(schema="ros2-qos-criteria-set/v1", batch="two",
                 rules=[dict(key, minimum=1, min_percent=90, max_age_ms=60000)])
    def writer(unit, gid, n):
        labels = [f"{gid}@1@0@{start}@{i}" for i in range(n)]
        return source(unit, gid, 1, labels, labels)
    left, right = writer("left", "1"*32, 99), writer("right", "2"*32, 1)
    with TemporaryDirectory() as tmp:
        def probe(code, **evidence):
            window = dict(schema="ros2-qos-window-set/v1", batch="two", stage=0,
                          observed_sha256=hashlib.sha256(json.dumps(obs).encode()).hexdigest(),
                          start_ms=start, end_ms=start+1000, routes=[dict(key, **evidence)])
            r = run_cli(cli, Path(tmp), old, new, plan, code, operation="live-set", stage=0,
                        extra={"--observed": obs, "--criteria": rules, "--window": window})
            if code != 64:
                return r["routes"][0]
        assert probe(0, sources=[right, left])["received_unique"] == 100
        loss = probe(1, sources=[left, dict(right, received=[])])
        assert loss["received_unique"] == 99 and loss["sources"][1]["pass"] is False
        probe(2, sent=left["sent"]+right["sent"], received=left["sent"])
        probe(2, sources=[left])
        probe(2, sources=[left, dict(right, origin="left")])
        probe(2, sources=[left, dict(right, gid=left["gid"])])
        probe(2, sources=[left, dict(right, epoch=2)])
        probe(2, sources=[left, dict(right, origin=None)])
        probe(1, sources=[left, dict(right, received=left["sent"])])
        probe(64, sources=[left, right], sent=[], received=[])
    print("PASS two-source delivery: 99/100 blocked, stale and alias cases held")
    return {"cases": 10, "single_writer_loss": loss["evidence"]}
