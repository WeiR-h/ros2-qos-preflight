"""Small, independently enumerated transition problems. No production search code."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from acceptance import run_cli, example
from order_oracle import covered, cross


def spare(name, writer):
    return dict(unit=name, origin=name, publisher=dict(writer, node="/"+name))


def crossover():
    old, new, plan = cross()
    source = spare("relay", old["units"][0]["endpoints"][0])
    source["publisher"]["durability"] = "TRANSIENT_LOCAL"
    return old, new, plan, dict(schema="ros2-qos-transition-options/v1", capacity=1, sources=[source])


def alternating(capacity=2, free=False):
    old = example("restart/old")
    left, right, monitor = old["units"]
    y = deepcopy(left)
    y["id"] = "middle"
    y["endpoints"][0].update(topic="/demo/middle", node="/middle")
    monitor["endpoints"].append(dict(monitor["endpoints"][0], id="middle", topic="/demo/middle"))
    old["units"].append(y)
    units = ["left", "middle", "right"]
    steps = [dict(unit=name, kind=kind) for name in units for kind in ("stop", "start")]
    steps.append(dict(unit="monitor", kind="replace"))
    edges = [("left", "right"), ("right", "monitor"), ("middle", "monitor")] if free else list(zip(units, units[1:]+["monitor"]))
    plan = dict(schema="ros2-qos-plan/v2", steps=steps, objective="required",
                precedence=[dict(before=a, after=b) for a, b in edges],
                required=[dict(unit="monitor", endpoint="input", min_publisher_units=2),
                          dict(unit="monitor", endpoint="middle")])
    options = dict(schema="ros2-qos-transition-options/v1", capacity=capacity,
                   sources=[spare("tx1", left["endpoints"][0]), spare("ty", y["endpoints"][0]),
                            spare("tx2", right["endpoints"][0])])
    return old, deepcopy(old), plan, options


def enumerate_valid(old, new, plan, options):
    """Enumerate every allowed action at each prefix. Only prune invalid stages."""
    baseline = {u["id"]: u for u in old["units"]}
    goal = {u["id"]: u for u in new["units"]}
    pending = [(s, "replace") if isinstance(s, str) else (s["unit"], s["kind"]) for s in plan["steps"]]
    allow = {s["unit"]: dict(id=s["unit"], endpoints=[s["publisher"]]) for s in options["sources"]}
    edges = [(e["before"], e["after"]) for e in plan.get("precedence", [])]
    def visit(state, todo, available, active, trace, peak, held):
        if not covered(state, plan):
            return
        if not todo and not active:
            yield (len(trace)-len(pending), peak, held), trace
            return
        moves = list(todo) + [(u, "withdraw") for u in sorted(active)]
        if len(active) < options["capacity"] and todo:
            moves += [(u, "activate") for u in sorted(available)]
        for u, k in moves:
            next_state = state.copy()
            work, pool, running = todo.copy(), available, active
            if k == "activate":
                next_state[u] = allow[u]
                pool, running = pool-{u}, active|{u}
            elif k == "withdraw":
                del next_state[u]
                running = active-{u}
            else:
                if k == "start" and (u, "stop") in todo:
                    continue
                if any(b == u and any(z == a for z, _ in todo) for a, b in edges):
                    continue
                work.remove((u, k))
                if k == "stop":
                    del next_state[u]
                else:
                    next_state[u] = goal[u]
            yield from visit(next_state, work, pool, running, trace+[(u, k)], max(peak,len(running)), held+len(running))
    return list(visit(baseline, pending, set(allow), set(), [], 0, 0))


def check_transition(cli):
    with TemporaryDirectory() as tmp:
        def probe(args, code):
            a,b,p,opt = args
            return run_cli(cli, Path(tmp), a,b,p,code,operation="transition",extra={"--options":opt})
        def verify(args, target):
            valid = enumerate_valid(*args)
            assert min((cost for cost, _ in valid), default=None) == target
            report = probe(args, 0 if target is not None else 1)
            if target is None:
                assert not report["steps"] and report["status"] == "infeasible"
            else:
                cost = tuple(report["cost"][k] for k in ("extra","peak","residence"))
                route = [(s["unit"], s["kind"]) for s in report["steps"]]
                assert report["optimal"] and cost == target and (cost,route) in valid, report
            return report
        base = crossover()
        assert len(enumerate_valid(*base)) == 2
        report = verify(base, (2,1,3))
        verify((*cross(0,0),base[3]), (0,0,0))
        verify((*base[:2],dict(base[2],objective="strict"),base[3]), None)
        pin = deepcopy(base)
        pin[2]["required"][0]["publisher_unit"] = "camera"
        verify(pin, None)
        verify(alternating(), (4,2,12))
        verify(alternating(1), (6,1,9))
        verify(alternating(1,True), (4,1,8))
        missing = alternating(1)
        missing[3]["sources"].pop()
        verify(missing, None)
        verify((*base[:3],dict(base[3],capacity=0)), None)
        assert probe((*base[:3],dict(base[3],max_states=1)),2)["status"] == "budget"
        limited = probe((*base[:3],dict(base[3],max_states=report["states"]-1)),2)
        assert limited["status"] == "feasible_unproven" and not limited["optimal"]
        bad = alternating()
        bad[3]["sources"][1]["origin"] = "tx1"
        probe(bad,64)
    print("PASS transition: exhaustive costs 4/2/12, 6/1/9, 4/1/8; strict, pinned and limit controls")
    return dict(crossover=report["cost"], feasible_orders=2, legal_orders=12)
