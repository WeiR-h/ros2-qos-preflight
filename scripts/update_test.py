"""Regression for event-driven maps. All timestamps here are synthetic."""
from pathlib import Path
import sys

from acceptance import run_verifier
from set_replay import inputs


def fixture():
    old, new, plan, obs, rules, w = inputs()
    rules.update(schema="ros2-qos-criteria-set/v2",
                 map=dict(unit="planner", endpoint="map_in", expected="B", deadline_ms=300))
    t = w["start_ms"]
    w["update"] = dict(request="2", requested_ms=t, event="2", received_ms=t+200, content="B")
    return old, new, plan, obs, rules, w


def check_updates(cli):
    result = run_verifier(cli, "updates")
    print("PASS event-driven map", result)
    return result


if __name__ == "__main__":
    check_updates(Path(sys.argv[1]).resolve())
