"""Paired replay on archived Nav2 observations with controlled fault inputs."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import copy
import hashlib
import json
import statistics
import subprocess
import tempfile

from acceptance import ROOT, run_cli
from nav_check import example_data, fresh, expected_grid, reachable, valid

TARGET = {"normal":0, "quiet":2, "late":1, "old_map":1, "old_path":1,
          "sealed":1, "recovered":0, "missing":2}
LABELS = dict(normal="B", quiet="A", late="B", old_map="A", old_path="AB",
              sealed="C", recovered="BBB", missing="B")
BASE = "50d46f0e1fb6dc54a3165cb6cbb06e0019f0fcf0678d07be7f6e48f4a0ff8fa0"


def inputs(row, grids):
    kind = row["case"]
    samples = row["observations"]
    assert "".join(s["label"] for s in samples) == LABELS[kind]
    for s in samples:
        cells = grids[s["label"]]
        if s["label"] == "C":
            assert s["code"] == 208 and s["status"] == 6 and not s["path"] and not reachable(cells)
        else:
            assert s["code"] == 0 and s["status"] == 4 and valid(cells,s["path"])
    last = samples[-1]
    old,new,plan,obs,criteria,window = example_data(dict(last,costmap=grids[last["label"]]))
    if kind == "old_map":
        criteria["map"].update(expected="B")
        criteria["map"]["path"]["grid"] = grids["B"]
    windows = []
    for i,s in enumerate(samples if kind == "recovered" else [last]):
        w = fresh(window,i)
        u = w["update"]
        route = w["routes"][1]
        u["request"] = u["event"] = u["planning"]["request"] = s["request"]
        route["sent"] = route["received"] = [s["map_stamp"], s["request"]]
        u["planning"]["points"] = s["path"]
        if kind == "quiet":
            w["update"] = {"request":None}
            route.update(sent=[],received=[])
        elif kind == "late":
            u["received_ms"] = u["requested_ms"]+400
        elif kind == "old_path":
            old_points = samples[0]["path"]
            assert not valid(grids["B"],old_points)
            u["planning"]["points"] = old_points
        elif kind == "missing":
            del u["planning"]
            # Remove an independent heartbeat record as well.
            del w["routes"][0]
        elif kind == "recovered" and i == 0:
            route["received"] = []
            w["update"] = {"request":u["request"],"requested_ms":u["requested_ms"]}
        windows.append(w)
    return old,new,plan,obs,criteria,windows


def replay_one(cli, legacy_cli, row, grids):
    old,new,plan,obs,criteria,windows = inputs(row,grids)
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        def replay(binary, full, count):
            conf = copy.deepcopy(criteria)
            history = copy.deepcopy(windows[:count])
            if not full:
                conf["schema"] = "ros2-qos-criteria-set/v1"
                del conf["map"]
                for w in history:
                    del w["update"]
            argv = ["node", str(binary),"recover","--json","--stage","0"]
            items = dict(old=old,new=new,plan=plan,observed=obs,criteria=conf,
                         window=dict(schema="ros2-qos-recovery/v"+("2" if full else "1"),windows=history))
            for k,v in items.items():
                path = work/k
                path.write_bytes(json.dumps(v).encode())
                argv.extend(["--"+k,str(path)])
            p = subprocess.run(argv,capture_output=True,timeout=20)
            assert p.returncode in (0,1,2),p.stderr
            out = json.loads(p.stdout)
            assert out["exit_code"] == p.returncode
            return out
        base = replay(legacy_cli,False,len(windows))
        current = replay(cli,True,len(windows))
        if len(windows)>1:
            for binary, full in [(legacy_cli,False),(cli,True)]:
                assert [replay(binary,full,n)["exit_code"] for n in (1,2)] == [1,2]
        beat = {r["unit"] for r in windows[0]["routes"] if r["received"]}
        heart = 0 if {"display","recorder"} <= beat else 2
        attempt = current["attempts"][-1]
        return dict(case=row["case"], repeat=row["repeat"], expected=TARGET[row["case"]],
                    graph=0, heartbeat=heart, delivery=base["exit_code"], path=current["exit_code"],
                    reason=attempt["map_reason"] if attempt["map_reason"]!="current" else attempt["path_reason"])


def compare(cli,baseline=None, *, quick=False):
    if baseline:
        assert hashlib.sha256(baseline.read_bytes()).hexdigest()==BASE
    source = ROOT/"evidence/matrix-v0.0.30.json"
    data = json.loads(source.read_bytes())
    assert data["grids"] == {k:expected_grid(k) for k in "ABC"}
    rows = data["runs"]
    assert len(rows)==80 and {(r["case"],r["repeat"]) for r in rows}=={
        (k,i) for k in TARGET for i in range(10)}
    assert len({s["request"] for r in rows for s in r["observations"]})==110
    if quick:
        rows = rows[:8]
    # Every row uses the same full stage graph; evaluate the shared input once.
    old,new,plan,obs,_,_ = inputs(rows[0],data["grids"])
    with tempfile.TemporaryDirectory() as d:
        run_cli(cli,Path(d),old,new,plan,0,operation="gate",stage=0,extra={"--observed":obs})
    with ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(lambda r: replay_one(cli,baseline or cli,r,data["grids"]),rows))
    scores={}
    for column in ("graph","heartbeat","delivery","path"):
        scores[column]=dict(false_continue=sum(r[column]==0 and r["expected"]==1 for r in results),
                            false_hold=sum(r[column]==1 and r["expected"]==0 for r in results),
                            unknown=sum(r[column]==2 for r in results),
                            unproven_continue=sum(r[column]==0 and r["expected"]==2 for r in results),
                            premature_recovery=sum(r["case"]=="recovered" and column in ("graph","heartbeat")
                                                   for r in results))
    assert all(r["expected"]==r["path"] for r in results)
    return dict(size=len(results),baseline=BASE if baseline else "v1 replay",scores=scores,
                recovery_capture_median_ms=round(statistics.median(
                    r["elapsed_ms"] for r in rows if r["case"]=="recovered"),3),
                input_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),rows=results)


def check_comparison(cli):
    archived=json.loads((ROOT/"evidence/comparison-v0.0.30.json").read_bytes())
    assert archived["baseline"]==BASE and archived["size"]==len(archived["rows"])==80
    subset=compare(cli,quick=True)
    assert subset["input_sha256"]==archived["input_sha256"]
    assert subset["rows"]==archived["rows"][:8]
    print("PASS paired replay: 8 classes, verified 80-case input")
    return archived["scores"]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cli",type=Path,default=ROOT/"dist/qos-preflight.js")
    p.add_argument("--baseline",type=Path,help="original 0.0.26 CLI")
    p.add_argument("--output",type=Path)
    args = p.parse_args()
    if not __debug__:
        p.error("run without -O")
    report=compare(args.cli,args.baseline)
    if args.output:
        args.output.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    else:
        archived=json.loads((ROOT/"evidence/comparison-v0.0.30.json").read_bytes())
        for key in ("input_sha256","rows","scores"):
            assert report[key]==archived[key]
    print(report["size"],"paired cases",report["scores"],report["recovery_capture_median_ms"])
