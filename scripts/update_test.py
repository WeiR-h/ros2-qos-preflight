"""Regression for event-driven maps. All timestamps here are synthetic."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from acceptance import run_cli
from set_replay import inputs


def fixture():
    old, new, plan, obs, rules, w = inputs()
    rules.update(schema="ros2-qos-criteria-set/v2",
                 map=dict(unit="planner", endpoint="map_in", expected="B", deadline_ms=300))
    t = w["start_ms"]
    w["update"] = dict(request="2", requested_ms=t, event="2", received_ms=t+200, content="B")
    return old, new, plan, obs, rules, w


def check_updates(cli):
    old, new, plan, obs, rules, w = fixture()
    a, b, c = w["routes"]
    seen = []
    with TemporaryDirectory() as tmp:
        def test(code, reason, window, criteria=rules):
            report = run_cli(cli, Path(tmp), old, new, plan, code, operation="live-set", stage=0,
                             extra={"--observed": obs, "--criteria": criteria, "--window": window})
            if code != 64:
                assert report["map_reason"] == reason
                seen.append(reason)
        test(0, "current", w)
        u = w["update"]
        test(1, "wrong_content", dict(w, update=dict(u, content="A")))
        test(1, "late_update", dict(w, update=dict(u, received_ms=w["end_ms"])))
        test(2, "unbound_delivery", dict(w, update=dict(u, event="other")))
        test(2, "unbound_request", dict(w, update=dict(u, requested_ms=w["start_ms"]-1)))
        test(2, "missing_update", {k:v for k,v in w.items() if k != "update"})
        empty = [a, dict(b, sent=[], received=[]), c]
        test(2, "no_request", dict(w, update=dict(request=None), routes=empty))
        test(1, "not_delivered", dict(w, routes=empty, update=dict(request="2", requested_ms=u["requested_ms"])))
        test(2, "awaiting_update", dict(w, update=dict(u, request="3")), dict(rules, map=dict(rules["map"],deadline_ms=900)))
        test(64, "", w, dict(rules, map=dict(rules["map"], unit="none")))
        test(64, "", w, dict(rules, schema="ros2-qos-criteria-set/v1"))
    print("PASS event-driven map", seen)
    return seen


if __name__ == "__main__":
    check_updates(Path(sys.argv[1]).resolve())
