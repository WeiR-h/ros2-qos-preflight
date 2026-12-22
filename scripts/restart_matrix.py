"""Independent enumeration for two restarting writers and a monitor."""
from itertools import permutations
from copy import deepcopy


def check_restarts(cli, work, run_cli, example):
    before, after, plan = (example("restart/" + name) for name in ("old", "new", "both-down"))
    initial = plan["steps"]
    keys = [(a["kind"], a["unit"]) for a in initial]

    def feasible(order, minimum):
        # Identical known-compatible profiles. Only the two writer lifetimes matter.
        active = {"left", "right"}
        for kind, unit in order:
            if kind == "stop":
                active.remove(unit)
            if kind == "start":
                active.add(unit)
            if len(active) < minimum:
                return False
        return True

    legal = [order for order in permutations(keys) if all(
        order.index(("stop", unit)) < order.index(("start", unit)) for unit in ("left", "right"))]
    assert len(legal) == 30
    result = run_cli(cli, work, before, after, plan, 1)
    assert result["first_required_loss"] == 2
    summary = {}
    for minimum in (1, 2):
        requirement = [dict(plan["required"][0], publisher_unit=None, min_publisher_units=minimum)]
        current = dict(plan, required=requirement)
        safe = [order for order in legal if feasible(order, minimum)]
        assert len(safe) == (10 if minimum == 1 else 0)
        proposal = run_cli(cli, work, before, after, current, int(not safe), operation="suggest")
        assert proposal["metrics"]["possible_states"] == 18
        if safe:
            choice = proposal["recommended_plan"]
            assert choice["schema"] == "ros2-qos-plan/v2"
            assert [dict({"min_publisher_units": 1}, **r) for r in choice["required"]] == requirement
            assert tuple((a["kind"], a["unit"]) for a in choice["steps"]) in safe
            assert run_cli(cli, work, before, after, choice, 0)["first_required_loss"] is None
        else:
            assert proposal["recommended_plan"] is None
            assert proposal["reason"] == "no_order_without_known_failure"
            assert any(row["offline"] == [] and row["attempted_action"]["kind"] == "stop"
                       for row in proposal["examples_of_rejected_states"])
        summary[str(minimum)] = {"valid": len(safe), "legal": len(legal)}

    constraint = [{"before": "right", "after": "monitor"}]
    limited = run_cli(cli, work, before, after, dict(plan, precedence=constraint), 0, operation="suggest")
    selected = limited["recommended_plan"]
    assert selected["precedence"] == constraint
    assert selected["steps"].index({"kind": "start", "unit": "right"}) < selected["steps"].index(
        {"kind": "replace", "unit": "monitor"})
    run_cli(cli, work, before, after, selected, 0)
    uncertain = deepcopy(before)
    uncertain["complete"] = False
    result = run_cli(cli, work, uncertain, after, plan, 2, operation="suggest")
    assert result["reason"] == "unresolved_qos" and result["recommended_plan"] is None
    print("PASS: 30 legal restart orders, 10 with one source, zero with two")
    return summary
