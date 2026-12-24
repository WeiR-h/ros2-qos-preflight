"""Independent small-graph oracle and large disconnected-plan regression."""
import copy
import itertools
from pathlib import Path
from tempfile import TemporaryDirectory

from acceptance import run_cli, example, endpoint
from benchmark import coupled, scenario


def check_groups(cli):
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        def suggest(old, new, plan, code):
            return run_cli(cli, path, old, new, plan, code, operation="suggest")
        old, new, plan = scenario(20, True)
        result = suggest(old, new, plan, 0)
        metrics = result["metrics"]
        assert metrics["skipped_independent_units"] == 16
        assert metrics["states_evaluated"] == 8 and metrics["pair_checks"] == 24
        assert metrics["replay_pair_checks"] == 63 and len(result["replayed"]["steps"]) == 21
        assert result["recommended_plan"]["steps"][4:] == plan["steps"][4:]
        run_cli(cli, path, old, new, result["recommended_plan"], 0)
        chain = [{"before":a, "after":b} for a,b in zip(plan["steps"],plan["steps"][1:])]
        assert suggest(old,new,dict(plan, precedence=chain),2)["reason"] == "unit_limit"
        assert suggest(dict(old,complete=False),new,plan,2)["reason"] == "unit_limit"

        # Exhaust all 120 orders independently. A reliable reader may only
        # upgrade after the shared publisher changes from best effort.
        small = coupled(5)
        permutations = list(itertools.permutations(small[2]["steps"]))
        valid_fanout = [p for p in permutations if p[0] == "camera"]
        assert len(valid_fanout) == 24
        assert tuple(suggest(*small, 0)["recommended_plan"]["steps"]) == valid_fanout[0]
        fanout = suggest(*coupled(10), 0)
        assert fanout["metrics"]["states_evaluated"] == 20
        assert fanout["metrics"]["pair_checks"] == 180
        assert fanout["metrics"]["replay_pair_checks"] == 99
        run_cli(cli, path, *coupled(10)[:2], fanout["recommended_plan"], 0)
        cap = suggest(*coupled(11), 2)
        assert cap["reason"] == "unit_limit" and cap["recommended_plan"] is None

        # Retiring A first preserves the reader but strands it on the old topic.
        # B must move first, then the reader, then A. This requires backtracking.
        before, after = example("old"), example("old")
        for doc in (before, after):
            doc["units"].append(dict(id="backup", endpoints=[dict(endpoint(doc, 0), node="/backup")]))
        endpoint(after, 0)["topic"] = "/archive"
        endpoint(after, 1)["topic"] = endpoint(after, 2)["topic"] = "/migrated"
        move = dict(example("camera-first"), steps=["camera", "backup", "consumer"])
        migration = suggest(before, after, move, 0)
        assert migration["recommended_plan"]["steps"] == ["backup", "consumer", "camera"]
        run_cli(cli, path, before, after, migration["recommended_plan"], 0)

        # More than ten participants with real, changing subscriptions on all components.
        left,right,links = scenario(4)
        for i in range(8):
            publisher, receiver = f"cam{i}",f"sink{i}"
            for doc, label in ((left,"old"),(right,"new")):
                for position, name in enumerate((publisher, receiver)):
                    port = dict(endpoint(example(label),position), node="/"+name, topic=f"/pair{i}")
                    doc["units"].append({"id":name,"endpoints":[port]})
            links["required"].append({"unit":receiver,"endpoint":"input","publisher_unit":publisher})
            links["steps"].extend([receiver,publisher])
        connected = suggest(left,right,links,0)
        detail = connected["metrics"]
        assert sorted(detail["component_sizes"]) == [2]*8 + [4] and detail["skipped_independent_units"] == 0
        assert detail["replay_pair_checks"] == 231
        assert all(s["status"] == "pass" and len(s["required"]) == 11
                   for s in connected["replayed"]["steps"])
        run_cli(cli,path,left,right,connected["recommended_plan"],0)

        # Individual searches fit, but complete replay would exceed the reporting cap.
        heavy = example("old")
        for i in range(2):
            base = endpoint(heavy,i)
            heavy["units"][i]["endpoints"].extend(dict(base,id="copy"+str(j)) for j in range(29))
        extras = [{"id":f"empty{i}","endpoints":[]} for i in range(55)]
        heavy["units"].extend(extras)
        oversized = example("camera-first")
        oversized["steps"].extend(row["id"] for row in extras)
        no_proof = suggest(heavy,heavy,oversized,2)
        assert no_proof["reason"] == "replay_budget" and no_proof["recommended_plan"] is None

        # Two independent pairs with opposing reliability changes. No CLI calls
        # or report fields are used to calculate the reference paths.
        ids = ["r1","r2","w1","w2"]
        def graph(updated):
            doc = example("old")
            units = []
            for name in ids:
                writer = name[0] == "w"
                strong = updated == (name[1] == "1")
                port = dict(endpoint(doc, 0 if writer else 1), node="/" + name,
                            topic="/channel" + name[1], reliability="RELIABLE" if strong else "BEST_EFFORT")
                units.append({"id": name,"endpoints":[port]})
            doc["units"] = units
            return doc
        a,b = graph(False),graph(True)
        needs = [{"unit":r,"endpoint":"input"} for r in ids[:2]]
        counts = []
        for rules in ([],[("r1","w1")],[("w2","r2")],[("w1","w2")],[("w1","w2"),("r2","r1")]):
            legal = [order for order in itertools.permutations(ids)
                     if all(order.index(x)<order.index(y) for x,y in rules)]
            valid = [order for order in legal if order.index("w1") < order.index("r1")
                     and order.index("r2") < order.index("w2")]
            job = {"schema":"ros2-qos-plan/v1","steps":list(legal[0]), "required":needs,
                   "precedence":[{"before":x,"after":y} for x,y in rules]}
            report = suggest(a,b,job,0 if valid else 1)
            if valid:
                assert tuple(report["recommended_plan"]["steps"]) in valid
                if not rules:
                    assert sorted(report["metrics"]["component_sizes"]) == [2,2]
            else:
                assert report["recommended_plan"] is None
            counts.append([len(legal),len(valid)])
        # A weak component is still checked even if no requirement targets it.
        detached = copy.deepcopy(a)
        endpoint(detached,1)["reliability"] = "RELIABLE"
        endpoint(detached,3)["reliability"] = "BEST_EFFORT"
        job.update(required=needs[:1], steps=ids, precedence=[])
        assert suggest(detached,b,job,1)["reason"] == "no_order_without_known_failure"
        uncertain = copy.deepcopy(a)
        endpoint(uncertain,1)["type_hash"] = None
        assert suggest(uncertain,b,job,2)["reason"] == "unresolved_qos"
        # An unrelated stop/start stays in its exact slots after merging.
        for doc in (a,b):
            doc["units"].append({"id":"spare","endpoints":[]})
        explicit = dict(job, schema="ros2-qos-plan/v2", steps=[{"kind":k,"unit":u} for k,u in [
            ("stop","spare"),("replace","r1"),("replace","r2"),("start","spare"),
            ("replace","w1"),("replace","w2")]])
        fixed = suggest(a,b,explicit,0)["recommended_plan"]
        assert [fixed["steps"][i] for i in (0,3)] == [explicit["steps"][i] for i in (0,3)]
    print("PASS disconnected search: 20 units, 21 replayed stages, exhaustive small orders", counts)
    return dict(metrics=metrics, groups_with_subscriptions=detail, exhaustive_legal_and_valid=counts,
                shared_topic=fanout["metrics"], fanout_orders=[len(permutations), len(valid_fanout)],
                migration=migration["recommended_plan"]["steps"])
