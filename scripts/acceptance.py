"""Black-box checks for the compiled offline CLI; no ROS installation required."""
import argparse
import copy
import hashlib
import itertools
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
    schemas = {"audit-stage": "ros2-qos-stage-audit/v1", "transition": "ros2-qos-transition/v1", "check": "ros2-qos-report/v1", "compare": "ros2-qos-comparison/v1",
               "suggest": "ros2-qos-suggestion/v1", "verify": "ros2-qos-verification/v1",
               "gate": "ros2-qos-gate/v1", "live": "ros2-qos-live-gate/v1", "live-set": "ros2-qos-live-set/v1", "recover": "ros2-qos-recovery-report/v1"}
    assert report["schema"] == schemas[operation]
    assert report["input_sha256"] == {key: hashlib.sha256(Path(path).read_bytes()).hexdigest()
                                      for key, path in documents.items()}
    return report

def endpoint(snapshot, unit):
    return snapshot["units"][unit]["endpoints"][0]

def publisher_redundancy(cli, work, old, new, bad):
    before, after = copy.deepcopy(old), copy.deepcopy(new)
    for snapshot in (before, after):
        camera = endpoint(snapshot, 0)
        snapshot["units"][0]["endpoints"].append(dict(camera, id="duplicate_writer", gid=None))
        snapshot["units"].append({"id": "backup", "endpoints": [dict(camera, node="/backup", gid=None)]})
    required = bad["required"][0]
    assert "publisher_unit" not in required
    protected = dict(required, min_publisher_units=2)
    restart = {"schema": "ros2-qos-plan/v2", "required": [protected], "steps": [
        {"kind": "stop", "unit": "backup"}, {"kind": "start", "unit": "backup"},
        {"kind": "replace", "unit": "camera"}, {"kind": "replace", "unit": "consumer"},
    ]}
    report = run_cli(cli, work, before, after, restart, 1)
    required_restart = dict(restart, objective="required")
    check = run_cli(cli, work, before, after, required_restart, 1)
    assert check["first_required_loss"] == 1 and check["steps"][1]["action"]["kind"] == "stop"
    assert run_cli(cli, work, before, after, required_restart, 1, operation="suggest")["recommended_plan"] is None
    assert report["first_required_loss"] == 1
    stages = [stage["required"][0] for stage in report["steps"]]
    assert stages[0]["identity_evidence"] == "logical_units"
    identified, renewed = copy.deepcopy(before), copy.deepcopy(after)
    for i, snap in enumerate((identified, renewed)):
        endpoint(snap, 0)["gid"] = "a1" * 16
        endpoint(snap, 2)["gid"] = ("b2" if i == 0 else "c3") * 16
    checks = run_cli(cli, work, identified, renewed, restart, 1)
    assert all(s["required"][0]["identity_evidence"] == "distinct_gids" for s in checks["steps"])
    endpoint(identified, 2)["gid"] = "A1" * 16
    err = run_cli(cli, work, identified, renewed, restart, 64)
    assert all(f"old.units[{i}].endpoints[0].gid" in err for i in (0, 2))
    endpoint(identified, 2)["gid"] = "0" * 32
    assert run_cli(cli, work, identified, renewed, restart, 1)["steps"][0]["required"][0]["identity_evidence"] == "logical_units"
    endpoint(identified, 2)["gid"] = ""
    assert ".gid" in run_cli(cli, work, identified, renewed, restart, 64)
    assert stages[0]["confirmed_publisher_units"] == ["backup", "camera"]
    assert stages[1]["matched_publishers"] == 2 and stages[1]["confirmed_publisher_units"] == ["camera"]
    assert "独立来源不足，已确认 1/2" in run_cli(cli, work, before, after, restart, 1, text="zh")
    assert "通过" in run_cli(cli, work, before, after, dict(restart, required=[required]), 0, text="zh")
    backup = copy.deepcopy(before)
    endpoint(backup, 2)["reliability"] = "RELIABLE"
    single = dict(bad, steps=["consumer", "camera", "backup"])
    message = run_cli(cli, work, backup, after, single, 1, text="zh")
    assert "单路冲突" in message and "订阅仍可用" in message and "1/1" in message, message
    assert stages[1]["status"] == "unavailable" and stages[2]["status"] == "matched"
    assert run_cli(cli, work, before, after, dict(restart, required=[required]), 0)["first_required_loss"] is None

    uncertain = copy.deepcopy(before)
    endpoint(uncertain, 2)["reliability"] = "UNKNOWN"
    alternate = dict(bad, steps=["camera", "backup", "consumer"], required=[protected])
    unresolved = run_cli(cli, work, uncertain, after, alternate, 2)
    assert unresolved["steps"][0]["required"][0]["unresolved_publisher_units"] == ["backup"]
    assert unresolved["first_required_loss"] is None
    assert "证据不足" in run_cli(cli, work, uncertain, after, alternate, 2, text="zh")
    impossible = dict(alternate, required=[dict(protected, min_publisher_units=3)])
    assert run_cli(cli, work, uncertain, after, impossible, 1)["first_required_loss"] == 0
    for invalid in (0, 1.5, 129, None):
        plan = dict(alternate, required=[dict(protected, min_publisher_units=invalid)])
        assert "min_publisher_units" in run_cli(cli, work, before, after, plan, 64)
    constrained = dict(alternate, required=[dict(protected, publisher_unit="camera")])
    assert "publisher_unit" in run_cli(cli, work, before, after, constrained, 64)
    changed_minimum = dict(alternate, required=[required])
    assert "publisher constraints" in run_cli(cli, work, before, after, alternate, 64,
        operation="compare", extra={"--against": changed_minimum})
    original = dict(alternate, steps=["consumer", "camera", "backup"])
    suggestion = run_cli(cli, work, before, after, original, 0, operation="suggest")
    planned = suggestion["recommended_plan"]
    assert planned["required"][0]["min_publisher_units"] == 2
    assert planned["steps"][-1] == "consumer"
    assert run_cli(cli, work, before, after, planned, 0)["first_required_loss"] is None
    return {"backup_restart_first_loss": report["first_required_loss"],
            "confirmed_units_by_stage": [stage["confirmed_publisher_units"] for stage in stages],
            "reordered_units": planned["steps"]}

def precedence_constraints(cli, work, old, new, bad, good):
    camera_first = {"before": "camera", "after": "consumer"}
    consumer_first = {"before": "consumer", "after": "camera"}
    assert "precedence requires camera" in run_cli(
        cli, work, old, new, dict(bad, precedence=[camera_first]), 64)
    assert run_cli(cli, work, old, new, dict(good, precedence=[camera_first]), 0)["status"] == "pass"
    for rules in ([camera_first, camera_first], [dict(camera_first, after="camera")],
                  [dict(camera_first, before="unknown-unit")], [camera_first, consumer_first]):
        assert "precedence" in run_cli(cli, work, old, new, dict(good, precedence=rules), 64)
    stopped = {"schema": "ros2-qos-plan/v2", "precedence": [camera_first], "steps": [
        {"kind": "stop", "unit": "consumer"}, {"kind": "replace", "unit": "camera"},
        {"kind": "start", "unit": "consumer"},
    ]}
    assert "precedence requires camera" in run_cli(cli, work, old, new, stopped, 64)
    constrained = dict(bad, precedence=[consumer_first])
    blocked = run_cli(cli, work, old, new, constrained, 1, operation="suggest")
    assert blocked["reason"] == "no_order_without_known_failure" and blocked["recommended_plan"] is None
    assert "precedence" in run_cli(cli, work, old, new, constrained, 64, operation="compare",
                                   extra={"--against": bad})
    return {"original_order_search_result": blocked["reason"]}

def run_suite(cli, work):
    old, new = example("old"), example("new")
    bad, good = example("consumer-first"), example("camera-first")
    bad_result = run_cli(cli, work, old, new, bad, 1)
    assert bad_result["first_failure"] == bad_result["first_new_failure"] == 1
    assert bad_result["first_qos_mismatch"] == bad_result["first_required_loss"] == 1
    stages = bad_result["steps"]
    assert [stage["active_versions"] for stage in stages] == [
        {"camera": "old", "consumer": "old"},
        {"camera": "old", "consumer": "new"},
        {"camera": "new", "consumer": "new"},
    ]
    assert [s["required"][0]["status"] for s in stages] == ["matched", "unavailable", "matched"]
    conflict = stages[1]["issues"][0]
    assert [conflict[x] for x in ("topic", "policy", "offered", "requested")] == [
        "/demo/scan", "reliability", "BEST_EFFORT", "RELIABLE",
    ]
    assert (conflict["publisher"]["version"], conflict["subscription"]["version"]) == ("old", "new")
    assert run_cli(cli, work, old, new, bad, 1) == bad_result
    assert "First new failure: S1" in run_cli(cli, work, old, new, bad, 1, text=True)
    good_result = run_cli(cli, work, old, new, good, 0)
    assert not any(good_result[key] is not None for key in ("first_failure", "first_new_failure", "first_unknown"))

    # Independent expected RxO cases for all four explicit profiles on each side.
    profiles = [("BEST_EFFORT", "VOLATILE"), ("RELIABLE", "VOLATILE"),
                ("BEST_EFFORT", "TRANSIENT_LOCAL"), ("RELIABLE", "TRANSIENT_LOCAL")]
    for offered, requested in itertools.product(profiles, repeat=2):
        case = copy.deepcopy(old)
        endpoint(case, 0).update(zip(("reliability", "durability"), offered))
        endpoint(case, 1).update(zip(("reliability", "durability"), requested))
        expected = []
        if offered[0] == "BEST_EFFORT" and requested[0] == "RELIABLE":
            expected.append("reliability")
        if offered[1] == "VOLATILE" and requested[1] == "TRANSIENT_LOCAL":
            expected.append("durability")
        result = run_cli(cli, work, case, case, bad, 1 if expected else 0)
        assert [i["policy"] for i in result["steps"][0]["issues"] if i["code"] == "qos_incompatible"] == expected
        assert result["first_new_failure"] is None

    # An already-broken baseline must not conceal a different new failure.
    previous = copy.deepcopy(old)
    endpoint(previous, 1)["durability"] = "TRANSIENT_LOCAL"
    baseline = run_cli(cli, work, previous, new, good, 1)
    assert baseline["first_failure"] == 0 and baseline["first_new_failure"] is None
    baseline_then_new = run_cli(cli, work, previous, new, bad, 1)
    assert baseline_then_new["first_failure"] == 0 and baseline_then_new["first_new_failure"] == 1
    assert baseline_then_new["steps"][0]["issues"][0]["policy"] == "durability"
    assert baseline_then_new["steps"][1]["issues"][0]["policy"] == "reliability"

    mixed = copy.deepcopy(new)
    endpoint(mixed, 1)["durability"] = "SYSTEM_DEFAULT"
    unknown = run_cli(cli, work, old, mixed, good, 2)
    assert unknown["first_unknown"] == 2 and unknown["first_failure"] is None
    known_and_unknown = run_cli(cli, work, old, mixed, bad, 1)
    assert known_and_unknown["first_unknown"] == 1 and known_and_unknown["first_failure"] == 1
    assert known_and_unknown["steps"][1]["required"][0]["status"] == "unavailable"

    def with_spare(snapshot):
        value = copy.deepcopy(snapshot)
        spare = dict(endpoint(value, 0), id="spare", node="/backup", reliability="RELIABLE")
        value["units"].append({"id": "backup", "endpoints": [spare]})
        return value
    with_backup = dict(bad, steps=["consumer", "camera", "backup"])
    spare_result = run_cli(cli, work, with_spare(old), with_spare(new), with_backup, 1)
    assert spare_result["first_qos_mismatch"] == 1 and spare_result["first_required_loss"] is None
    assert spare_result["steps"][1]["required"][0]["matched_publishers"] == 1
    continuity = dict(with_backup, objective="required")
    protected = run_cli(cli, work, with_spare(old), with_spare(new), continuity, 0)
    assert protected["first_qos_mismatch"] == 1 and protected["first_failure"] is None
    assert protected["steps"][1]["issues"][0]["severity"] == "advisory"
    assert "单路冲突" in run_cli(cli, work, with_spare(old), with_spare(new), continuity, 0, text="zh")
    route = protected["steps"][1]["required"][0]
    assert route["confirmed_publisher_units"] == ["backup"] and route["unavailable_publisher_units"] == ["camera"]
    recommended = run_cli(cli, work, with_spare(old), with_spare(new), continuity, 0, operation="suggest")
    assert recommended["recommended_plan"]["objective"] == "required"
    assert recommended["recommended_plan"]["steps"] == continuity["steps"]
    assert run_cli(cli, work, old, new, dict(bad, objective="required"), 1)["first_required_loss"] == 1
    for invalid in (dict(bad, objective="other"), dict(bad, objective="required", required=[])):
        run_cli(cli, work, old, new, invalid, 64)
    assert "objective" in run_cli(cli, work, old, new, good, 64, operation="compare",
                                 extra={"--against": dict(bad, objective="required")})
    run_cli(cli, work, dict(old, complete=False), new, dict(good, objective="required"), 2)
    fixed_source = dict(with_backup, required=[dict(bad["required"][0], publisher_unit="camera")])
    assert run_cli(cli, work, with_spare(old), with_spare(new), fixed_source, 1)["first_required_loss"] == 1

    absent = copy.deepcopy(new)
    absent["units"][0]["endpoints"] = []
    no_source = run_cli(cli, work, old, absent, good, 1)
    assert no_source["first_required_loss"] == 1
    partial = run_cli(cli, work, old, dict(absent, complete=False), good, 2)
    assert partial["steps"][1]["required"][0]["status"] == "unresolved"

    different_type = copy.deepcopy(new)
    endpoint(different_type, 0)["message_type"] = "std_msgs/msg/Int64"
    assert run_cli(cli, work, old, different_type, good, 1)["first_qos_mismatch"] is None
    no_hash = copy.deepcopy(new)
    endpoint(no_hash, 0).pop("type_hash")
    assert run_cli(cli, work, old, no_hash, good, 2)["first_unknown"] == 1
    endpoint(no_hash, 0)["type_hash"] = "RIHS01_" + "0" * 64
    assert run_cli(cli, work, old, no_hash, good, 2)["first_unknown"] == 1
    endpoint(no_hash, 0)["type_hash"] = "RIHS01_" + "b" * 64
    assert run_cli(cli, work, old, no_hash, good, 1)["first_required_loss"] == 1

    assert "duplicate unit" in run_cli(cli, work, old, new, dict(good, steps=["camera", "camera"]), 64)
    assert "every unit" in run_cli(cli, work, old, new, dict(good, steps=["camera"]), 64)
    assert "must match" in run_cli(cli, work, old, dict(new, environment=dict(new["environment"], domain_id=85)), good, 64)
    assert "requires Jazzy" in run_cli(cli, work, old, dict(new, environment=dict(new["environment"], rmw="rmw_zenoh_cpp")), good, 64)
    assert "duplicate" in run_cli(cli, work, '{"a":1,"a":2}', new, good, 64).lower()
    oversized = json.dumps(old) + " " * (2 * 1024 * 1024)
    assert "2 MiB" in run_cli(cli, work, oversized, new, good, 64)
    missing = subprocess.run(["node", str(cli), "check", "--old", "nonexistent"], capture_output=True)
    assert missing.returncode == 64 and not missing.stdout and missing.stderr

    # Explicit downtime is a distinct failure even when no two endpoints conflict.
    restart = example("restart-camera")
    gap = run_cli(cli, work, old, new, restart, 1)
    assert gap["first_required_loss"] == 1 and gap["first_qos_mismatch"] is None
    assert gap["steps"][1]["active_versions"]["camera"] == "offline"
    assert gap["steps"][1]["action"] == {"kind": "stop", "unit": "camera"}
    assert gap["steps"][1]["upgraded_unit"] is None
    assert [i["code"] for i in gap["steps"][1]["introduced"]] == ["required_unavailable"]
    assert [i["code"] for i in gap["steps"][2]["resolved"]] == ["required_unavailable"]
    assert gap["steps"][3]["status"] == "pass"
    assert "preceding stop" in run_cli(cli, work, old, new, dict(restart, steps=restart["steps"][1:]), 64)
    assert "every unit" in run_cli(cli, work, old, new, dict(restart, steps=restart["steps"][:1]), 64)
    bad_action = dict(restart, steps=[dict(restart["steps"][0], typo=True), *restart["steps"][1:]])
    assert "unexpected field" in run_cli(cli, work, old, new, bad_action, 64)
    assert "unexpected field" in run_cli(cli, work, old, new, dict(good, requird=good["required"]), 64)

    a_vs_b = run_cli(cli, work, old, new, bad, 1, operation="compare", extra={"--against": good})
    assert a_vs_b["preferred"] == "against" and a_vs_b["first_effect_difference"] == 1
    assert a_vs_b["plan"]["first_new_failure"] == 1 and a_vs_b["against"]["first_failure"] is None
    b_vs_a = run_cli(cli, work, old, new, good, 1, operation="compare", extra={"--against": bad})
    assert b_vs_a["preferred"] == "plan"
    equal = run_cli(cli, work, old, new, good, 0, operation="compare", extra={"--against": good})
    assert equal["preferred"] is None and equal["first_effect_difference"] is None
    unresolved = run_cli(cli, work, old, mixed, good, 2, operation="compare", extra={"--against": good})
    assert unresolved["preferred"] is None
    assert "same required subscriptions" in run_cli(
        cli, work, old, new, good, 64, operation="compare", extra={"--against": dict(bad, required=[])},
    )
    assert "missing --against" in run_cli(cli, work, old, new, good, 64, operation="compare")

    proposed = run_cli(cli, work, old, new, bad, 0, operation="suggest")
    assert proposed["recommended_plan"]["steps"] == ["camera", "consumer"]
    assert proposed["replayed"]["exit_code"] == 0 and proposed["replayed"]["first_failure"] is None
    run_cli(cli, work, old, new, proposed["recommended_plan"], 0)
    assert run_cli(cli, work, old, new, bad, 0, operation="suggest") == proposed

    # Each unit provides one route while tightening the opposite route.
    # Both endpoints of the rollout are valid, but both first choices fail.
    def coupled(snapshot):
        paired = copy.deepcopy(snapshot)
        return_topic = "/demo/return"
        paired["units"][0]["endpoints"].append(
            dict(endpoint(paired, 0), id="return_in", direction="subscription", topic=return_topic))
        paired["units"][1]["endpoints"].append(
            dict(endpoint(paired, 1), id="return_out", direction="publisher", topic=return_topic))
        return paired
    xo, xn = coupled(old), coupled(new)
    closed = dict(bad, required=[*bad["required"], {"unit": "camera", "endpoint": "return_in"}])
    for permutation in itertools.permutations(closed["steps"]):
        assert run_cli(cli, work, xo, xn, dict(closed, steps=permutation), 1)["first_failure"] == 1
    blocked = run_cli(cli, work, xo, xn, closed, 1, operation="suggest")
    assert blocked["status"] == "blocked" and blocked["recommended_plan"] is None
    assert {row["issue"]["topic"] for row in blocked["examples_of_rejected_states"]} == {"/demo/scan", "/demo/return"}
    indeterminate = run_cli(cli, work, old, mixed, good, 2, operation="suggest")
    assert indeterminate["reason"] == "unresolved_qos" and indeterminate["recommended_plan"] is None
    assert run_cli(cli, work, old, new, restart, 1, operation="suggest")["reason"] == "no_order_without_known_failure"
    assert "at least one required" in run_cli(cli, work, old, new, dict(bad, required=[]), 64, operation="suggest")
    too_many = [{"id": f"spare-{i}", "endpoints": [dict(endpoint(old, 0), node=f"/aux_{i}")]} for i in range(9)]
    wide = dict(bad, steps=[*bad["steps"], *(unit["id"] for unit in too_many)])
    limited = run_cli(cli, work, dict(old, units=[*old["units"], *too_many]),
                      dict(new, units=[*new["units"], *too_many]), wide, 2, operation="suggest")
    assert limited["reason"] == "unit_limit" and limited["recommended_plan"] is None
    crowded = copy.deepcopy(old)
    for i in range(2):
        template = endpoint(crowded, i)
        crowded["units"][i]["endpoints"].extend(dict(template, id=f"{i}-{k}") for k in range(249))
    budget = run_cli(cli, work, crowded, crowded, bad, 2, operation="suggest")
    assert budget["reason"] == "pair_budget" and budget["metrics"]["pair_checks"] == 50000

    observed = example("camera-observed")
    matched = run_cli(cli, work, old, new, good, 0, operation="verify", extra={"--observed": observed})
    assert matched["status"] == "match" and matched["first_drift"] is None
    for stage in observed["stages"]:
        endpoint(stage["snapshot"], 0)["gid"] = "unrelated-runtime-identity"
    reidentified = run_cli(cli, work, old, new, good, 0, operation="verify", extra={"--observed": observed})
    assert reidentified.pop("input_sha256")["observed"] != matched["input_sha256"]["observed"]
    assert reidentified == {key: value for key, value in matched.items() if key != "input_sha256"}

    # A replay can be known-bad and still be an accurate forecast.
    bad_observed = copy.deepcopy(observed)
    mixed_actual = copy.deepcopy(old)
    mixed_actual["units"][1] = copy.deepcopy(new["units"][1])
    bad_observed["stages"][1]["snapshot"] = mixed_actual
    assert run_cli(cli, work, old, new, bad, 0, operation="verify",
                   extra={"--observed": bad_observed})["status"] == "match"

    drift = copy.deepcopy(observed)
    endpoint(drift["stages"][1]["snapshot"], 0)["reliability"] = "BEST_EFFORT"
    changed = run_cli(cli, work, old, new, good, 1, operation="verify", extra={"--observed": drift})
    assert changed["first_drift"] == 1
    assert changed["stages"][1]["differences"] == [{
        "severity": "drift", "code": "endpoint_changed", "unit": "camera", "endpoint": "output",
        "field": "reliability", "expected": "RELIABLE", "observed": "BEST_EFFORT",
    }]
    endpoint(drift["stages"][1]["snapshot"], 0)["reliability"] = "SYSTEM_DEFAULT"
    assert run_cli(cli, work, old, new, good, 2, operation="verify",
                   extra={"--observed": drift})["first_unknown"] == 1
    drift["stages"][1]["snapshot"]["units"][0]["endpoints"] = []
    absent_now = run_cli(cli, work, old, new, good, 1, operation="verify", extra={"--observed": drift})
    assert absent_now["stages"][1]["differences"][0]["code"] == "endpoint_missing"
    drift["stages"][1]["snapshot"]["complete"] = False
    assert run_cli(cli, work, old, new, good, 2, operation="verify",
                   extra={"--observed": drift})["first_unknown"] == 1
    drift["stages"][1]["snapshot"]["environment"]["domain_id"] += 1
    changed_env = run_cli(cli, work, old, new, good, 1, operation="verify", extra={"--observed": drift})
    assert changed_env["stages"][1]["differences"][0]["code"] == "environment_changed"

    restart_observed = copy.deepcopy(observed)
    offline_actual = copy.deepcopy(old)
    offline_actual["units"][0]["endpoints"] = []
    restart_observed["stages"].insert(1, {"index": 1, "snapshot": offline_actual})
    for i, stage in enumerate(restart_observed["stages"]):
        stage["index"] = i
    assert run_cli(cli, work, old, new, restart, 0, operation="verify",
                   extra={"--observed": restart_observed})["status"] == "match"
    assert "exactly one" in run_cli(cli, work, old, new, good, 64, operation="verify",
        extra={"--observed": dict(observed, stages=observed["stages"][:2])})
    observed["stages"][0]["index"] = 1
    assert "stage index 0" in run_cli(cli, work, old, new, good, 64, operation="verify",
                                     extra={"--observed": observed})

    assert run_cli(cli, work, old, new, bad, 0, operation="gate", stage=0,
                   extra={"--observed": old})["stage"] == 0
    incomplete = dict(old, complete=False)
    uncertain_gate = run_cli(cli, work, old, new, good, 2, operation="gate", stage=0,
                             extra={"--observed": incomplete})
    assert (uncertain_gate["graph_status"], uncertain_gate["planned"]["status"]) == ("unknown", "pass")
    for invalid_stage in (-1, 3, "00", "1.5", "256000000000"):
        assert "stage" in run_cli(cli, work, old, new, good, 64, operation="gate", stage=invalid_stage,
                                  extra={"--observed": old})
    assert "missing --stage" in run_cli(cli, work, old, new, good, 64, operation="gate",
                                         extra={"--observed": old})

    evidence = {"schema": "ros2-qos-offline-acceptance/v1", "status": "pass",
                "oracle": "explicit independent expectations; no live ROS in this suite",
                "explicit_profile_pairs": 16, "bad_order": bad_result, "good_order": good_result,
                "explicit_restart": gap, "comparison": a_vs_b,
                "suggested_order": proposed, "unsatisfiable_order": blocked,
                "matching_observations": matched, "captured_drift": changed,
                "publisher_redundancy": publisher_redundancy(cli, work, old, new, bad),
                "deployment_precedence": precedence_constraints(cli, work, old, new, bad, good)}
    return evidence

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O to keep assertions enabled")
    with TemporaryDirectory(prefix="qos-preflight-") as directory:
        evidence = run_suite(args.cli.resolve(), Path(directory))
        if (ROOT / "examples/four-unit/old.json").is_file():
            from search_replay import check_groups
            evidence["scaling"] = check_groups(args.cli.resolve())
            from live_replay import check_live
            evidence["live_gate"] = check_live(args.cli.resolve())
            from set_replay import check_set
            evidence["live_set"] = check_set(args.cli.resolve())
            from set_replay import check_recovery
            evidence["recovery"] = check_recovery(args.cli.resolve())
            from guarded_replay import replay as replay_guarded
            evidence["guarded_replay"] = replay_guarded(args.cli.resolve())
            from session_test import check_sessions
            evidence["sessions"] = check_sessions(args.cli.resolve())
            from update_test import check_updates
            evidence["updates"] = check_updates(args.cli.resolve())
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
            from source_case import check_sources
            evidence["sources"] = check_sources(args.cli.resolve())
            from wave_case import check_wave
            evidence["ros2cli"] = check_wave(args.cli.resolve())
            from bridge_replay import check_bridge
            evidence["bridge"] = check_bridge(args.cli.resolve())
            from deadline_replay import replay_deadlines
            evidence["deadline"] = replay_deadlines(args.cli.resolve())
            from sensor_replay import check_temperature
            evidence["temperature"] = check_temperature(args.cli.resolve(), Path(directory))
            from restart_matrix import check_restarts
            evidence["restart_matrix"] = check_restarts(args.cli.resolve(), Path(directory), run_cli, example)
            from order_matrix import check_matrix
            evidence["order_matrix"] = check_matrix(args.cli.resolve(), Path(directory), run_cli, example)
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
