"""Reproduce a missing map despite two healthy planner heartbeats."""
import hashlib
import json
import time

from acceptance import example, run_verifier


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
    return run_verifier(cli, "live_set")


def check_recovery(cli):
    return run_verifier(cli, "recovery")
