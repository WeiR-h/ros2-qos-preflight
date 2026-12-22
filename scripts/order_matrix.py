"""Exhaustively check the archived four-unit case against recorded rclpy verdicts."""
from itertools import permutations
from pathlib import Path
import json


def check_matrix(cli, work, run_cli, example):
    old, new = (example("four-unit/" + name) for name in ("old", "new"))
    plan = example("four-unit/original-plan")
    table_file = Path(__file__).resolve().parents[1] / "evidence/four-unit-oracle.json"
    rows = json.loads(table_file.read_text(encoding="utf-8"))
    oracle = {(tuple(r["offered"]), tuple(r["requested"])): r["rclpy"] for r in rows}
    assert len(oracle) == 16 and set(oracle.values()) == {"OK", "ERROR"}
    versions = [{u["id"]: u["endpoints"] for u in doc["units"]} for doc in (old, new)]
    assert len(plan["steps"]) == 4 and len(plan["required"]) == 3 and not plan.get("precedence")
    assert old["complete"] and new["complete"] and old["environment"] == new["environment"]

    def profile(ep):
        return ep["reliability"], ep["durability"]

    def reference(upgraded):
        # Each subscription in this fixture specifies a single publishing unit.
        expected = {}
        for rule in plan["required"]:
            unit, endpoint, source = rule["unit"], rule["endpoint"], rule["publisher_unit"]
            assert rule.get("min_publisher_units", 1) == 1
            sub, = [e for e in versions[unit in upgraded][unit]
                    if e["direction"] == "subscription" and e["id"] == endpoint]
            pub, = [e for e in versions[source in upgraded][source]
                    if e["direction"] == "publisher" and e["topic"] == sub["topic"]]
            assert pub["message_type"] == sub["message_type"]
            assert pub["type_hash"] and pub["type_hash"] == sub["type_hash"]
            ok = oracle[profile(pub), profile(sub)] == "OK"
            expected[unit, endpoint, source] = "matched" if ok else "unavailable"
        return expected

    passed, histogram, comparisons = [], {}, 0
    for order in permutations(plan["steps"]):
        expected = [reference(set(order[:i])) for i in range(5)]
        first = next((i for i, stage in enumerate(expected)
                      if "unavailable" in stage.values()), None)
        result = run_cli(cli, work, old, new, dict(plan, steps=order), int(first is not None))
        assert result["steps"][0]["status"] == result["steps"][-1]["status"] == "pass"
        assert result["first_required_loss"] == first, order
        for stage, truth in zip(result["steps"], expected, strict=True):
            actual = {(r["unit"], r["endpoint"], r["publisher_unit"]): r["status"]
                      for r in stage["required"]}
            assert actual == truth and len(stage["required"]) == len(truth), (order, stage)
            comparisons += len(truth)
        if first is None:
            passed.append(list(order))
        else:
            histogram[str(first)] = histogram.get(str(first), 0) + 1
    assert histogram == {"1": 18, "2": 4} and len(passed) == 2 and comparisons == 360
    suggestion = run_cli(cli, work, old, new, plan, 0, operation="suggest")
    assert suggestion["recommended_plan"]["steps"] in passed
    return {"source": "offline snapshots and archived rclpy profile table",
            "orders": 24, "first_required_loss": histogram, "valid_orders": passed,
            "subscription_checks_including_repeated_states": comparisons}
