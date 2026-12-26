"""Build an isolated MoonBit host and run two different ROS 2 workloads."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODULE = "WeiR-h/ros2-qos-preflight"
VERSION = re.search(r'^version = "([^"]+)"', (ROOT/"moon.mod").read_text(), re.M)[1]


def build(out, local=False):
    with tempfile.TemporaryDirectory(prefix="preflight-client-") as tmp:
        work = Path(tmp)
        host = work/"host"
        host.mkdir()
        def moon(*args,cwd=host):
            subprocess.run(["moon",*args],check=True,cwd=cwd,timeout=140)
        manifest = 'name = "demo/handoff"\nversion = "0.1.0"\npreferred_target = "js"\n'
        (host/"moon.mod").write_text(manifest)
        if local:
            lib = work/"library"
            lib.mkdir()
            for path in [ROOT/"moon.mod", ROOT/"moon.pkg", *ROOT.glob("*.mbt")]:
                shutil.copyfile(path, lib/path.name)
            (host/"moon.mod").write_text(manifest + f'import {{ "{MODULE}@{VERSION}", }}\n')
            moon("work","init","host","library",cwd=work)
        else:
            moon("add", MODULE+"@"+VERSION)
        (host/"moon.pkg").write_text('import { "' + MODULE + '" @qos, }\npkgtype(kind: "executable")\n')
        shutil.copyfile(ROOT/"examples/consumer/host.mbt.in",host/"main.mbt")
        moon("build","--target","js","--release","--deny-warn")
        files = list(work.rglob("handoff.js"))
        if len(files) != 1:
            raise RuntimeError(files)
        shutil.copyfile(files[0],out)


def send(host, op, *args):
    values = [op]+[v if isinstance(v,str) else json.dumps(v) for v in args]
    raw = subprocess.check_output(["node",str(host)],input=json.dumps(values).encode(),timeout=15)
    doc = json.loads(raw)
    assert doc["tool_version"] == VERSION
    return doc


def audit(host, run, i):
    from handoff_check import project
    model,plan,obs,rules,w = project(run,i)
    return send(host,"audit",model,plan,obs,i,rules,w,w["observed_sha256"])


def nav_inputs(row):
    from update_test import fixture
    old,new,plan,obs,rules,w = fixture()
    request = row["map_stamp"] + "/" + row["request"]
    t = row["clock"]
    obs.update(captured_ms=t["requested"],batch=request)
    rules.update(batch=request)
    for r in rules["rules"]:
        r["max_age_ms"] = 60000
    rules["map"].update(expected=row["label"],deadline_ms=10000,
                        path=dict(grid=row["costmap"],start=row["start"],goal=row["goal"],require_start=True))
    w.update(batch=request,start_ms=t["requested"],end_ms=t["completed"],
             observed_sha256=hashlib.sha256(json.dumps(obs).encode()).hexdigest())
    for route in w["routes"]:
        route["sent"] = route["received"] = [request,request+"/heartbeat"]
    w["update"] = dict(request=request,requested_ms=t["requested"],event=request,received_ms=t["effective"],
                       content=row["label"],planning=dict(request=request,started_ms=t["started"],
                       completed_ms=t["completed"],grid=row["costmap"],points=row["path"],
                       result="no_path" if row["code"]==208 else "success"))
    return old,new,plan,obs,rules,w


def task(host, args):
    w = args[-1]
    return send(host,"task",*args,w["observed_sha256"],w["end_ms"])


def validate_nav(records):
    """Independent geometry and reachability checks on the frozen fixture."""
    from collections import deque
    assert [(r["trial"],r["label"]) for r in records] == [(i,label) for i in (1,2) for label in "ABC"]
    assert len({r["request"] for r in records}) == len({r["map_stamp"] for r in records}) == 6
    for row in records:
        trial, label = row["trial"],row["label"]
        begin,goal = ((9,13),(68,27)) if trial==1 else ((11,38),(67,31))
        assert tuple(row["start"])==begin and tuple(row["goal"])==goal
        grid = row["costmap"]
        assert len(grid)==60 and all(len(line)==80 for line in grid)
        walls = set()
        for y,line in enumerate(grid):
            for x,c in enumerate(line):
                strip = x in (38,39,40,41) if trial==1 else x in (29,30,31,32)
                closed = label=="C" or (label=="B" and (y<40 if trial==1 else y>=17))
                obstacle = x in (0,79) or y in (0,59) or strip and closed
                assert c==("#" if obstacle else ".")
                if obstacle:
                    walls.add((x,y))
        seen, q = {begin},deque([begin])
        while q:
            x,y=q.popleft()
            for nxt in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if nxt not in seen and nxt not in walls:
                    q.append(nxt)
                    seen.add(nxt)
        t=row["clock"]
        assert t["requested"] <= t["effective"] < t["started"] <= t["completed"]
        if goal not in seen:
            assert (row["code"],row["status"],row["path"],row["decision"])==(208,6,[],1)
        else:
            path=row["path"]
            assert (row["code"],row["status"],row["decision"])==(0,4,0)
            assert tuple(map(int,path[0]))==begin and tuple(map(int,path[-1]))==goal
            # Closed-cell segment intersection with obstacle rectangles.
            for a,b in zip(path,path[1:]):
                for tile in walls:
                    lo,hi=0.,1.
                    for u,v,k in zip(a,b,tile):
                        if u==v:
                            if not k<=u<=k+1:
                                lo,hi=1.,0.
                                break
                        else:
                            p,q=sorted(((k-u)/(v-u),(k+1-u)/(v-u)))
                            lo,hi=max(lo,p),min(hi,q)
                            if lo>hi:
                                break
                    assert lo>hi, (trial,label,a,b,tile)


def check_host_data(cli):
    from acceptance import run_cli
    from copy import deepcopy
    import time
    data=json.loads((ROOT/"evidence/host-v0.0.36.json").read_bytes())
    validate_nav(data["nav"])
    assert data["rollout"]["decisions"] == [0]*5
    with tempfile.TemporaryDirectory() as tmp:
        for pos,row in enumerate(data["nav"]):
            def check(code, reason, **patch):
                shifted=deepcopy(row)
                delta=time.time_ns()//1000000-5000-row["clock"]["completed"]
                shifted["clock"]={k:v+delta for k,v in row["clock"].items()}
                old,new,plan,obs,rules,w = nav_inputs(shifted)
                w["update"]["planning"].update(patch)
                result=run_cli(cli,Path(tmp),old,new,plan,code,operation="live-set",stage=0,
                               extra={"--observed":obs,"--criteria":rules,"--window":w})
                assert result["path_reason"]==reason
            check(row["decision"],row["reason"])
            check(2,"unbound_start",started_ms=None)
            if row["label"]=="B":
                check(1,"blocked_segment",points=data["nav"][pos-1]["path"])
    print("PASS 2 Nav2 sessions, 6 requests, start-time and old-trajectory controls")
    return dict(requests=6,clear=4,no_path=2,withdrawn=True)


def exercise(host, records):
    validate_nav(records)
    from handoff_check import DATA
    from transition_case import crossover
    choice = send(host,"plan",*crossover())
    raw = json.loads(DATA.read_bytes())
    assert choice["optimal"] and choice["steps"] == raw["orders"]["bridge"]
    for name in ("bridge","wrong","reader","writer"):
        run = next(r for r in raw["attempts"] if r["case"]==name)
        result = [audit(host,run,i)["exit_code"] for i in range(len(run["stages"]))]
        assert (not any(result)) == (name=="bridge")
    for row in records:
        args = nav_inputs(row)
        ok = task(host,args)
        assert ok["path_reason"] == ("clear" if row["label"]!="C" else "no_path")
        p = args[-1]["update"]["planning"]
        start = p.pop("started_ms")
        assert task(host,args)["exit_code"] == 2
        p["started_ms"] = row["clock"]["effective"]
        assert task(host,args)["exit_code"] == 2
        p["started_ms"] = start
        p["request"] = "different"
        assert task(host,args)["exit_code"] == 2
        del args[-2]["map"]["path"]
        assert task(host,args)["exit_code"] == 0
    print("PASS two host tasks",VERSION,len(records),"Nav2 requests and 4 rollout orders")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--local",action="store_true")
    p.add_argument("--save",type=Path)
    p.add_argument("--build-only",action="store_true")
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        host = a.save or Path(tmp)/"host.js"
        build(host,a.local)
        if not a.build_only:
            records = json.loads((ROOT/"evidence/host-v0.0.36.json").read_bytes())["nav"]
            exercise(host,records)
