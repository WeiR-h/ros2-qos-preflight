"""Black-box checks for the compiled offline CLI; no ROS installation required."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]

def example(name):
    return json.loads((ROOT / "examples" / (name + ".json")).read_text(encoding="utf-8"))

def run_cli(cli, directory, before, after, plan, expected, *, text=False, operation="check", extra=None, stage=None):
    paths = []
    for name, document in zip(("旧 snapshot", "新 snapshot", "升级 plan"), (before, after, plan)):
        path = directory / (name + ".json")
        path.write_text(document if isinstance(document, str) else json.dumps(document), encoding="utf-8")
        paths.append(str(path))
    old, new, order = paths
    command = ["node", str(cli), operation, "--old", old, "--new", new, "--plan", order]
    if stage is not None:
        command.extend(["--stage", str(stage)])
    documents = dict(zip(("old", "new", "plan"), paths))
    for index, (flag, data) in enumerate((extra or {}).items()):
        path = directory / f"extra input {index}.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        command.extend([flag, str(path)])
        documents[flag[2:]] = path
    result = subprocess.run(
        command + (["--zh"] if text == "zh" else [] if text else ["--json"]),
        capture_output=True, encoding="utf-8", timeout=10,
    )
    assert result.returncode == expected, result
    if expected == 64:
        assert result.stderr and not result.stdout, result
        return result.stderr
    if text:
        return result.stdout
    report = json.loads(result.stdout)
    assert report["exit_code"] == expected and not result.stderr, result
    schemas = {"audit-history": "ros2-qos-history-audit/v1", "audit-stage": "ros2-qos-stage-audit/v1", "transition": "ros2-qos-transition/v1", "check": "ros2-qos-report/v1", "compare": "ros2-qos-comparison/v1",
               "suggest": "ros2-qos-suggestion/v1", "verify": "ros2-qos-verification/v1",
               "gate": "ros2-qos-gate/v1", "live": "ros2-qos-live-gate/v1", "live-set": "ros2-qos-live-set/v1", "recover": "ros2-qos-recovery-report/v1"}
    assert report["schema"] == schemas[operation]
    assert report["input_sha256"] == {key: hashlib.sha256(Path(path).read_bytes()).hexdigest()
                                      for key, path in documents.items()}
    return report

def endpoint(snapshot, unit):
    return snapshot["units"][unit]["endpoints"][0]

def run_verifier(cli, section="all", record=None):
    """Run the standalone MoonBit CLI verifier from a build or release."""
    cli = Path(cli).resolve()
    sibling = cli.with_name("qos-verify.js")
    compiled = cli.parent.parent / "qos-verify" / "qos-verify.js"
    verifier = sibling if sibling.is_file() else compiled
    if not verifier.is_file():
        raise RuntimeError("Build both commands with moon build --target js --release")
    command = ["node", str(verifier), str(cli), str(ROOT), section]
    if record is not None:
        command.append(str(record))
    return json.loads(subprocess.check_output(command, timeout=360))


def run_suite(cli):
    result = run_verifier(cli)
    assert result["guarded_replay"]["windows"] == 27
    assert result["history"]["verified"] == 1 and result["history"]["offline_only"]
    assert result["order_matrix"]["subscription_checks_including_repeated_states"] == 360
    assert result["restart_matrix"]["1"]["valid"] == 10
    assert result["recovery"]["consecutive"] == 2
    assert result["status"] == "pass" and result["explicit_profile_pairs"] == 16
    assert result["publisher_redundancy"]["backup_restart_first_loss"] == 1
    return result


def archived_ros_case(cli):
    case = ROOT / "examples" / "four-unit"
    if not case.is_dir():
        return None
    old,new = case / "old.json", case / "new.json"
    original, recommended = case / "original-plan.json", case / "recommended-plan.json"

    def check(command, plan, expected, observed=None):
        paths = {"old": old, "new": new, "plan": plan}
        if observed is not None:
            paths["observed"] = case / observed
        args = ["node", str(cli), command, "--json"]
        for key, path in paths.items():
            args.extend(["--" + key, str(path)])
        result = subprocess.run(args, capture_output=True, encoding="utf-8", timeout=15)
        assert result.returncode == expected and not result.stderr, result
        report = json.loads(result.stdout)
        assert report["input_sha256"] == {key: hashlib.sha256(path.read_bytes()).hexdigest()
                                          for key, path in paths.items()}
        return report

    original_report = check("check", original, 1)
    assert original_report["first_failure"] == 1
    assert check("check", recommended, 0)["first_failure"] is None
    live_confirmed = check("verify", recommended, 0, "recommended-observed.json")
    assert live_confirmed["status"] == "match"
    wrong_order = check("verify", recommended, 1, "original-observed.json")
    assert wrong_order["first_drift"] == 1
    old_doc, new_doc = example("four-unit/old"), example("four-unit/new")
    original_doc, recommended_doc = example("four-unit/original-plan"), example("four-unit/recommended-plan")
    original_stage = example("four-unit/original-observed")["stages"][1]["snapshot"]
    recommended_stage = example("four-unit/recommended-observed")["stages"][1]["snapshot"]
    with TemporaryDirectory(prefix="qos-gate-case-") as directory:
        work = Path(directory)
        cases = [
            (recommended_doc, recommended_stage, 0, "match", "pass"),
            (recommended_doc, original_stage, 1, "drift", "pass"),
            (original_doc, original_stage, 1, "match", "fail"),
        ]
        for plan_doc, stage_doc, code, graph, qos in cases:
            gate = run_cli(cli, work, old_doc, new_doc, plan_doc, code, operation="gate", stage=1,
                           extra={"--observed": stage_doc})
            assert (gate["stage"], gate["graph_status"], gate["planned"]["status"]) == (1, graph, qos)
        impossible = dict(original_doc, precedence=[{"before": "display", "after": "map"}])
        blocked = run_cli(cli, work, old_doc, new_doc, impossible, 1, operation="suggest")
        assert blocked["reason"] == "no_order_without_known_failure"
        rules = [{"before": "display", "after": "recorder"}, {"before": "planner", "after": "recorder"}]
        permitted = dict(original_doc, precedence=rules)
        suggestion = run_cli(cli, work, old_doc, new_doc, permitted, 0, operation="suggest")
        plan = suggestion["recommended_plan"]
        assert plan["precedence"] == rules
        assert plan["steps"] == ["map", "planner", "display", "recorder"]
        reversed_rules = dict(plan, precedence=list(reversed(rules)))
        assert run_cli(cli, work, old_doc, new_doc, plan, 0, operation="compare",
                       extra={"--against": reversed_rules})["first_effect_difference"] is None
    return {"verified_original_exact_bytes": original_report["input_sha256"],
            "verified_recommended_exact_bytes": live_confirmed["input_sha256"],
            "wrong_order_first_drift": wrong_order["first_drift"],
            "stage_one_gate_cases": len(cases),
            "constrained_orders": {"blocked": blocked["reason"], "allowed": plan["steps"]}}


def test_source(cli):
    """Source builds include the portable core plus the JS command packages."""
    if not cli.is_relative_to(ROOT / "_build"):
        return
    for args in ([".", "--target", "wasm-gc"], ["--target", "js"]):
        command = ["moon", "test", *args, "--deny-warn", "--frozen"]
        print("Running", *command, flush=True)
        subprocess.run(command, check=True, cwd=ROOT, timeout=150)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O to keep assertions enabled")
    test_source(args.cli.resolve())
    evidence = run_suite(args.cli.resolve())
    if (ROOT / "examples/four-unit/old.json").is_file():
        from live_replay import check_capture_stamp
        check_capture_stamp()
        from session_test import check_sessions
        evidence["sessions"] = check_sessions(args.cli.resolve())
        from nav_check import check_planner
        evidence["planner"] = check_planner(args.cli.resolve())
        from effect import check_comparison
        evidence["paired_cases"] = check_comparison(args.cli.resolve())
        from award_matrix import check_report
        from host_client import validate_nav
        evidence["matrix"] = check_report()
        public=json.loads((ROOT/"evidence/public-host-v0.0.36.json").read_bytes())
        assert public["tool"] == public["registry"]["version"] == "0.0.36"
        assert public["rollout"]["decisions"] == [0]*5
        validate_nav(public["nav"])
        from host_client import check_host_data
        evidence["host_tasks"] = check_host_data(args.cli.resolve())
        from handoff_check import check_handoff
        evidence["handoff"] = check_handoff(args.cli.resolve())
        from transition_case import check_transition
        evidence["transition"] = check_transition(args.cli.resolve())
        from order_oracle import check_oracle
        evidence['orders'] = check_oracle(args.cli.resolve())
        from bridge_replay import check_bridge
        evidence["bridge"] = check_bridge(args.cli.resolve())
        print("PASS: 24 orders, 360 subscription checks, first losses 18/4, valid 2")
    evidence["archived_ros_case"] = archived_ros_case(args.cli.resolve())
    if args.evidence:
        args.evidence.parent.mkdir(parents=True, exist_ok=True)
        args.evidence.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("PASS: CLI replay, 16 directional QoS pairs, unknowns, backup routes, invalid input")
    if evidence["archived_ros_case"]:
        print("PASS: archived Nav2 snapshots, both plan verdicts, and wrong-order graph drift")

if __name__ == "__main__":
    main()
