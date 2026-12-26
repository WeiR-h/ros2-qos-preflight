"""Independent, bounded reference. Explicit reliability/durability, same type.
Never calls the production planner to assign an expected label.
"""
from copy import deepcopy
from itertools import permutations, product
from pathlib import Path
from tempfile import TemporaryDirectory
from acceptance import example, run_cli

PROFILES = list(product(["BEST_EFFORT", "RELIABLE"], ["VOLATILE", "TRANSIENT_LOCAL"]))


def profile(snapshot, pair):
    for unit in snapshot["units"]:
        unit["endpoints"][0].update(reliability=pair[0], durability=pair[1])
    return snapshot


def cross(a=2, b=1):
    before = profile(example("old"), PROFILES[a])
    after = profile(deepcopy(before), PROFILES[b])
    plan = dict(schema="ros2-qos-plan/v1", steps=["camera", "consumer"], objective="required",
                required=[dict(unit="consumer", endpoint="input")])
    return before, after, plan


def compatible(p, s):
    return (p["topic"] == s["topic"] and p["message_type"] == s["message_type"]
            and (p["reliability"] == "RELIABLE" or s["reliability"] == "BEST_EFFORT")
            and (p["durability"] == "TRANSIENT_LOCAL" or s["durability"] == "VOLATILE"))


def covered(state, plan):
    endpoints = {(unit, e["id"]): e for unit, row in state.items() for e in row["endpoints"]}
    pubs = [(unit, e) for (unit, _), e in endpoints.items() if e["direction"] == "publisher"]
    readers = [e for e in endpoints.values() if e["direction"] == "subscription"]
    if plan.get("objective", "strict") == "strict" and any(
            p["topic"] == s["topic"] and not compatible(p, s) for _, p in pubs for s in readers):
        return False
    for need in plan["required"]:
        reader = endpoints.get((need["unit"], need["endpoint"]))
        if not reader:
            return False
        names = {name for name, p in pubs if need.get("publisher_unit", name) == name
                 and compatible(p, reader)}
        if len(names) < need.get("min_publisher_units", 1):
            return False
    return True


def original_orders(old, new, plan):
    assert len(plan["steps"]) <= 7 and plan["schema"].endswith("/v1")
    result = []
    for order in permutations(plan["steps"]):
        if any(order.index(x["before"]) >= order.index(x["after"]) for x in plan.get("precedence", [])):
            continue
        state = {u["id"]: u for u in old["units"]}
        goal = {u["id"]: u for u in new["units"]}
        valid = covered(state, plan)
        for name in order:
            state[name] = goal[name]
            valid = valid and covered(state, plan)
        if valid:
            result.append(list(order))
    return result


def check_oracle(cli):
    with TemporaryDirectory() as tmp:
        def suggest(args, status):
            return run_cli(cli, Path(tmp), *args, status, operation="suggest")
        blocked = 0
        for a, b in product(range(4), repeat=2):
            args = cross(a, b)
            orders = original_orders(*args)
            doc = suggest(args, 0 if orders else 1)
            if orders:
                assert doc["recommended_plan"]["steps"] in orders
                assert doc["blocking_component"] is None
            else:
                blocked += 1
                proof = doc["blocking_component"]
                assert proof["first_failures"] == {"required_unavailable": 2}
                assert proof["failed_states"] == 2 and proof["explored_states"] == 3
                assert doc["recommended_plan"] is None
        assert blocked == 2
        old, new, plan = cross(0, 0)
        unresolved = suggest((dict(old, complete=False), new, plan), 2)
        assert unresolved["reason"] == "unresolved_qos" and unresolved["blocking_component"] is None
        for i in range(9):
            unit = deepcopy(old["units"][1])
            unit["id"] = f"extra_{i}"
            for snap in (old, new):
                snap["units"].append(unit)
            plan["steps"].append(unit["id"])
        limit = suggest((old, new, plan), 2)
        assert limit["reason"] == "unit_limit" and limit["blocking_component"] is None
    print("PASS 16 profile changes, 32 orders, 2 blocked migrations and two uncertain controls")
    return dict(changes=16, orders=32, blocked=blocked, uncertain=2)
