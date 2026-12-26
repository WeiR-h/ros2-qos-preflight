"""Replay Nav2 geometry through MoonBit, with a separate Python grid oracle."""
from pathlib import Path
from collections import deque
import copy
import json
import math
import sys
import tempfile

from acceptance import ROOT, run_cli
from session import submit, FILES
from update_test import fixture


def expected_grid(label):
    rows = []
    for y in range(60):
        inside = list("."*78)
        if label == "C" or (label == "B" and y < 40):
            inside[37:41] = "####"
        rows.append("#" + "".join(inside) + "#" if y not in (0,59) else "#"*80)
    return rows


def reachable(rows):
    q = deque([(10,20)])
    seen = set(q)
    while q:
        x,y = q.popleft()
        if (x,y) == (69,20):
            return True
        for cell in [(x-1,y),(x+1,y),(x,y-1),(x,y+1)]:
            a,b = cell
            if cell not in seen and rows[b][a] == ".":
                seen.add(cell)
                q.append(cell)
    return False


def valid(rows, path):
    # Independent oracle: split segments at all vertical and horizontal grid
    # crossings, then check a midpoint in each nonempty interval.
    if not path or [math.floor(v) for v in path[0]] != [10,20] or [
            math.floor(v) for v in path[-1]] != [69,20]:
        return False
    for a,b in zip(path,path[1:]):
        cuts = {0.,1.}
        for lo,hi in zip(a,b):
            if lo != hi:
                for k in range(math.floor(min(lo,hi))+1,math.ceil(max(lo,hi))):
                    cuts.add((k-lo)/(hi-lo))
        ordered = sorted(cuts)
        for t in [0.,1.] + [(u+v)/2 for u,v in zip(ordered,ordered[1:])]:
            x,y = [math.floor(m+(n-m)*t) for m,n in zip(a,b)]
            if not (0 <= y < len(rows) and 0 <= x < len(rows[y]) and rows[y][x] == "."):
                return False
    return True


def validate_samples(data):
    assert [s["label"] for s in data] == list("ABC")
    for s in data:
        rows = expected_grid(s["label"])
        assert s["costmap"] == rows
        if reachable(rows):
            assert (s["status"],s["code"]) == (4,0) and valid(rows,s["path"])
            assert (max(y for x,y in s["path"]) >= 40) == (s["label"] == "B")
        else:
            assert (s["status"],s["code"],s["path"]) == (6,208,[])
    assert not valid(data[1]["costmap"], data[0]["path"])


def example_data(sample):
    old,new,plan,obs,rules,w = fixture()
    label = sample["label"]
    rules["map"].update(expected=label, path=dict(grid=expected_grid(label),start=[10,20],goal=[69,20]))
    w["update"].update(content=label, planning=dict(
        request="2", completed_ms=w["end_ms"], grid=sample["costmap"],
        result="no_path" if sample["code"] == 208 else "success", points=sample["path"]))
    return old,new,plan,obs,rules,w


def fresh(w,i):
    sample = copy.deepcopy(w)
    offset = i*600
    sample["start_ms"] += offset
    sample["end_ms"] += offset
    u = sample["update"]
    u["requested_ms"] += offset
    u["received_ms"] += offset
    u["planning"]["completed_ms"] += offset
    u["request"] = u["event"] = u["planning"]["request"] = f"{i}:2"
    for r in sample["routes"]:
        r["sent"] = r["received"] = [f"{i}:1", f"{i}:2"]
    return sample


def check_planner(cli):
    samples = json.loads((ROOT/"evidence/planner-v0.0.29.json").read_bytes())
    validate_samples(samples)
    a,b,c = samples
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        def check(sample, code, reason, **override):
            old,new,plan,obs,rules,w = example_data(sample)
            w["update"]["planning"].update(override)
            r = run_cli(cli,work,old,new,plan,code,operation="live-set",stage=0,
                        extra={"--observed":obs,"--criteria":rules,"--window":w})
            if code != 64:
                assert r["path_reason"] == reason and r["transport_status"] == "pass"
        check(a,0,"clear")
        check(b,0,"clear")
        check(c,1,"no_path")
        check(b,1,"blocked_segment",points=a["path"])
        check(b,1,"blocked_segment",points=[[10,20],[69,20]])
        check(b,1,"stale_costmap",grid=a["costmap"])
        check(b,1,"wrong_goal",points=b["path"][:-7])
        check(b,2,"unbound_plan",request="past")
        check(b,2,"no_result",points=[])
        check(b,64,"",points=[[-1,0]])
        corner = json.loads((ROOT/"evidence/corner-v0.0.29.json").read_bytes())
        assert not valid(b["costmap"],corner)
        check(b,1,"blocked_segment",points=corner)
        *args, w = example_data(b)
        inputs = dict(zip(FILES,[json.dumps(x).encode() for x in args],strict=True))
        db = work/"nav.db"
        bad = fresh(w,0)
        bad["update"]["planning"]["points"] = a["path"]
        first = submit(db,cli,inputs,0,bad,create=True)
        assert first["action"] == "recheck" and first["exit_code"] == 1
        plain = copy.deepcopy(args[-1])
        del plain["map"]["path"]
        legacy = dict(inputs, criteria=json.dumps(plain).encode())
        try:
            submit(db,cli,legacy,0,fresh(w,1))
        except ValueError as error:
            assert "configuration" in str(error)
        else:
            raise AssertionError("resumed after policy downgrade")
        assert submit(work/"plain.db",cli,legacy,0,bad,create=True)["exit_code"] == 0
        assert submit(db,cli,inputs,0,fresh(w,1))["action"] == "recheck"
        assert submit(db,cli,inputs,0,fresh(w,2))["action"] == "continue"
    print("PASS Nav2 A/B/C, sparse segments, margin regression, lost policy and recovery")
    return {"points":[len(s["path"]) for s in samples], "stale":"blocked", "recovery":[1,2,0]}


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("do not disable assertions")
    print(check_planner(Path(sys.argv[1]).resolve()))
