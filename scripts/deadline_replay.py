"""Replay the v2 observations with the local CLI. No ROS installation required."""
import argparse
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from acceptance import ROOT, run_cli, endpoint
from bundle_observed import bundle

ARCHIVE = ROOT / "evidence/deadline-v0.0.16.json"


def replay_deadlines(cli, report=None):
    if report is None:
        report = json.loads(ARCHIVE.read_bytes())
    assert len(report["runs"]) == 6
    assert {(r["order"][0], r["repetition"]) for r in report["runs"]} == {
        (kind, rep) for kind in ("tx", "rx") for rep in range(1, 4)}
    required = [{"unit": "rx", "endpoint": "data"}]
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for row in report["runs"]:
            order = row["order"]
            wrong = order[0] == "rx"
            plan = {"schema": "ros2-qos-plan/v1", "steps": order, "required": required}
            stages = row["stages"]
            snapshots = [s["snapshot"] for s in stages]
            before, middle, after = snapshots
            verdict = run_cli(cli, work, before, after, plan, int(wrong))
            assert verdict["first_failure"] == (1 if wrong else None)
            for i, stage in enumerate(stages):
                bad = i == 1 and wrong
                ms = [20 if u in order[:i] else 100 for u in ("tx", "rx")]
                assert [endpoint(snapshots[i], k)["deadline_ns"] for k in (0, 1)] == [str(t * 1000000) for t in ms]
                assert stage["api"] == ("ERROR" if bad else "OK"), stage
                assert stage["matched"] == int(not bad)
                assert stage["sent"] == 20 and stage["received"] == (0 if bad else 20)
                assert verdict["steps"][i]["status"] == ("fail" if bad else "pass")
            run_cli(cli, work, before, after, plan, 0, operation="verify", extra={"--observed": bundle(snapshots)})
            run_cli(cli, work, before, after, plan, int(wrong), operation="gate", stage=1, extra={"--observed": middle})
            if wrong:
                assert verdict["steps"][1]["issues"][0]["policy"] == "deadline_ns"
                fixed = run_cli(cli, work, before, after, plan, 0, operation="suggest")["recommended_plan"]
                assert fixed["steps"] == ["tx", "rx"] or [s["unit"] for s in fixed["steps"]] == ["tx", "rx"]
                run_cli(cli, work, before, after, plan, 1, operation="compare", extra={"--against": fixed})
        for bad in (0, "-1", "0", "01", "9223372036854775808", "1e6"):
            invalid = copy.deepcopy(before)
            endpoint(invalid, 0)["deadline_ns"] = bad
            assert "deadline_ns" in run_cli(cli, work, invalid, after, plan, 64)
        unknown = copy.deepcopy(before)
        del endpoint(unknown, 0)["deadline_ns"]
        run_cli(cli, work, unknown, after, plan, 2)
        run_cli(cli, work, before, after, plan, 2, operation="gate", stage=0, extra={"--observed": unknown})
        drift = copy.deepcopy(before)
        endpoint(drift, 0)["deadline_ns"] = "100000001"
        run_cli(cli, work, before, after, plan, 1, operation="gate", stage=0, extra={"--observed": drift})
        run_cli(cli, work, dict(before, schema="ros2-qos-snapshot/v1"), after, plan, 64)
    print("PASS deadline: 6 rollouts, 18 stages, reader-first S1 0/20, writer-first all 20/20")
    return {"runs": 6, "stages": 18, "mismatches": 3, "compatible": 15}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "dist/qos-preflight.js")
    replay_deadlines(parser.parse_args().cli.resolve())
