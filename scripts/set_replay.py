"""Reproduce a missing map despite two healthy planner heartbeats."""
import hashlib
import json
from pathlib import Path
import time
from tempfile import TemporaryDirectory

from acceptance import example, run_cli


def inputs():
    old, new, plan = [example("four-unit/" + key) for key in ("old", "new", "recommended-plan")]
    batch = "matrix"
    now = time.time_ns() // 1_000_000
    observed = dict(old, batch=batch, captured_ms=now - 5000)
    digest = hashlib.sha256(json.dumps(observed).encode()).hexdigest()
    keys = [dict(unit=r["unit"], endpoint=r["endpoint"]) for r in plan["required"]]
    criteria = dict(schema="ros2-qos-criteria-set/v1", batch=batch,
                    rules=[dict(k, minimum=2, min_percent=90, max_age_ms=60000) for k in keys])
    window = dict(schema="ros2-qos-window-set/v1", batch=batch, stage=0,
                  observed_sha256=digest, start_ms=now - 4500, end_ms=now - 4000,
                  routes=[dict(k, sent=["1", "2"], received=["1", "2"]) for k in keys])
    return old, new, plan, observed, criteria, window


def check_set(cli):
    old, new, plan, observed, criteria, window = inputs()
    a, b, c = window["routes"]
    with TemporaryDirectory() as tmp:
        def probe(code, rules=criteria, **changes):
            return run_cli(cli, Path(tmp), old, new, plan, code, operation="live-set", stage=0,
                           extra={"--observed": observed, "--criteria": rules, "--window": dict(window, **changes)})
        ok = probe(0, routes=[c, b, a])
        assert len(ok["routes"]) == 3
        gap = probe(1, routes=[a, dict(b, received=[]), c])
        assert [x["unit"] for x in gap["routes"] if x["delivery_status"] == "fail"] == ["planner"]
        missing = probe(2, routes=[a, c])
        assert missing["routes"][1]["evidence"] == "missing_sequences"
        probe(1, routes=[dict(a, received=["1", "1"]), c])
        probe(2, batch="obsolete")
        probe(2, observed_sha256="0" * 64)
        probe(2, stage=1)
        probe(2, start_ms=window["end_ms"])
        probe(64, routes=[a, a, b])
        probe(64, routes=[dict(a, stage=1), b, c])
        probe(64, routes=[dict(a, unit="unexpected"), b, c])
        probe(64, rules=dict(criteria, rules=criteria["rules"][:2]))
        probe(64, rules=dict(criteria, rules=criteria["rules"] + criteria["rules"][:1]))
    print("PASS live-set: healthy, isolated outage, missing routes and invalid bindings")
    return {"required": 3, "isolated_loss": "planner/map_in", "missing": "unknown"}
