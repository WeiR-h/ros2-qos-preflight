"""Offline verification of the recorded ROS 2 two-source experiment."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from acceptance import ROOT, example, run_cli


def check_temperature(cli, work):
    data = json.loads((ROOT / "evidence/temperature-v0.0.14.json").read_text(encoding="utf-8"))
    assert data["status"] == "pass" and data["source_stage_checks"] == 24
    cases = {key: example("temperature/" + key + "-observed") for key in ("original", "recommended")}
    old, new = [s["snapshot"] for s in (cases["original"]["stages"][0], cases["original"]["stages"][-1])]
    plan = example("temperature/original-plan")
    fixed = run_cli(cli, work, old, new, plan, 0, operation="suggest")["recommended_plan"]
    assert fixed == example("temperature/recommended-plan")
    stages = {}
    for name, current, code in (("original", plan, 1), ("recommended", fixed, 0)):
        report = run_cli(cli, work, old, new, current, code)
        assert report["first_required_loss"] == (2 if code else None)
        check = run_cli(cli, work, old, new, current, 0, operation="verify",
                        extra={"--observed": cases[name]})
        assert check["status"] == "match"
        assert len(data[name]) == 6
        stages[name] = []
        for step, sample in zip(report["steps"], data[name], strict=True):
            assert sample["index"] == step["index"]
            assert set(sample["sent"]) == set(sample["received"]) == {"left", "right"}
            assert all(0 <= n <= sample["sent"][k] for k, n in sample["received"].items())
            received = sorted(k for k, n in sample["received"].items() if n)
            assert received == step["required"][0]["confirmed_publisher_units"]
            stages[name].append(len(received))
        gate = run_cli(cli, work, old, new, fixed, code, operation="gate", stage=2,
                       extra={"--observed": cases[name]["stages"][2]["snapshot"]})
        assert gate["graph_status"] == ("drift" if code else "match")
    assert stages == {"original": [2, 1, 0, 1, 2, 2], "recommended": [2, 1, 2, 1, 2, 2]}
    strict = dict(plan, required=[dict(plan["required"][0], min_publisher_units=2)])
    blocked = run_cli(cli, work, old, new, strict, 1, operation="suggest")
    assert blocked["reason"] == "no_order_without_known_failure"
    print("PASS: temperature sources", stages, "stage 2 drift, two required sources infeasible")
    return stages


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to keep assertions enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "dist/qos-preflight.js")
    with TemporaryDirectory(prefix="qos-temperature-") as tmp:
        check_temperature(parser.parse_args().cli.resolve(), Path(tmp))
