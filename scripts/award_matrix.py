"""Frozen evaluation protocol for independent plans and matched task decisions.

The random seed is the prefix of the v0.0.35 release archive. All generated
cases are kept. Reference answers never come from the tested library.
"""
from copy import deepcopy
from pathlib import Path
import argparse
import hashlib
import json
import math
import random
import shutil
import statistics
import subprocess
import tempfile

from acceptance import ROOT, example
from order_oracle import cross, PROFILES
from transition_case import enumerate_valid, spare
from effect import inputs, TARGET

SEED = 0x763747DC
VERSION = json.loads((ROOT/"version.mbt").read_text().split(" = ")[-1])
REPORT = ROOT/f"evidence/matrix-v{VERSION}.json"
REF = ROOT/"evidence/matrix-v0.0.30.json"
TARGETS = ["js","wasm-gc","native"]


def encode(data):
    return json.dumps(data,sort_keys=True,separators=(",",":"))


def digest(data):
    return hashlib.sha256(encode(data).encode()).hexdigest()


def campaigns():
    rnd = random.Random(SEED)
    for i in range(48):
        if i<24:
            a,b = rnd.choice([(1,2),(2,1)]) if i<16 else rnd.sample(range(4),2)
            old,new,plan = cross(a,b)
            old["source"]=new["source"]="profile-transitions"
            if rnd.randrange(3):
                for doc in (old,new):
                    other = deepcopy(doc["units"][-1])
                    other["id"] = "display"
                    other["endpoints"][0]["node"] = "/display"
                    doc["units"].append(other)
                plan["steps"].append("display")
                plan["required"].append(dict(unit="display",endpoint="input"))
            rnd.shuffle(plan["steps"])
            if i%5==0:
                plan["objective"]="strict"
            if i%7==0:
                plan["required"][0]["publisher_unit"]="camera"
            if i%3==0:
                plan["precedence"]=[dict(before=plan["steps"][0],after=plan["steps"][-1])]
            profile = 3 if i%4 else rnd.randrange(4)
            writer = dict(old["units"][0]["endpoints"][0],
                          reliability=PROFILES[profile][0],durability=PROFILES[profile][1])
            sources = [spare("helper",writer)]
            if i%4==1:
                sources.append(spare("extra",dict(writer,durability="VOLATILE")))
        else:
            old=example("restart/old")
            writers=old["units"][:2]
            if i%2:
                more = deepcopy(writers[0])
                more["id"]="rear"
                more["endpoints"][0]["node"]="/rear"
                old["units"].append(more)
                writers.append(more)
            names=[u["id"] for u in writers]
            rnd.shuffle(names)
            new=deepcopy(old)
            steps=[dict(kind=k,unit=u) for u in names for k in ("stop","start")]
            steps.append(dict(kind="replace",unit="monitor"))
            plan=dict(schema="ros2-qos-plan/v2",steps=steps,objective="required",
                      required=[dict(unit="monitor",endpoint="input",
                                min_publisher_units=len(names)-(1 if i%4==1 else 0))])
            if i%3:
                plan["precedence"]=[dict(before=names[0],after=names[-1])]
            writer=writers[0]["endpoints"][0]
            sources=[spare("backup",dict(writer,topic="/unrelated" if i%5==1 else writer["topic"]))]
        if i%8==0:
            old["units"].reverse()
        # Change topic names too, so case IDs can't be used as shortcuts.
        for row in old["units"]+new["units"]:
            for ep in row["endpoints"]:
                ep["topic"] = f"/robot_{i}"+ep["topic"]
        for row in sources:
            ep=row["publisher"]
            ep["topic"]=f"/robot_{i}"+ep["topic"]
        opts=dict(schema="ros2-qos-transition-options/v1",capacity=0 if i%11==0 else 1,sources=sources)
        yield old,new,plan,opts


def references():
    cases=list(campaigns())
    truth=[]
    for idx,case in enumerate(cases):
        valid=enumerate_valid(*case)
        original=enumerate_valid(*case[:3],dict(case[3],sources=[]))
        cost=min((x for x,_ in valid),default=None)
        truth.append(dict(index=idx,original=bool(original),cost=cost,orders=len(valid),
                          best=[route for c,route in valid if c==cost]))
    return cases,truth


def matrix():
    archive=json.loads(REF.read_bytes())
    for row in archive["runs"]:
        old,new,plan,obs,rules,history=inputs(row,archive["grids"])
        # Use fixed offline times; retain original delays, IDs, grids and trajectories.
        delta=1000000-obs["captured_ms"]
        obs["captured_ms"]+=delta
        snap=encode(obs)
        checksum=hashlib.sha256(snap.encode()).hexdigest()
        for w in history:
            w["observed_sha256"]=checksum
            for item in (w,w["update"],w["update"].get("planning",{})):
                for key in ("start_ms","end_ms","requested_ms","received_ms","completed_ms"):
                    if key in item:
                        item[key]+=delta
        variants=[]
        for kind in ("transport","map","path"):
            config=deepcopy(rules)
            windows=deepcopy(history)
            if kind=="transport":
                del config["map"]
                config["schema"]="ros2-qos-criteria-set/v1"
                for window in windows:
                    del window["update"]
            if kind=="map":
                del config["map"]["path"]
            variants.extend([encode(config),encode(dict(schema="ros2-qos-recovery/v"+("1" if kind=="transport" else "2"),windows=windows))])
        yield row["case"],[encode(old),encode(new),encode(plan),snap,checksum]+variants



def program(cases, experiments, bench):
    # Use the same MoonBit program and exact string literals on all targets.
    defs = {}
    def literal(value):
        if value not in defs:
            defs[value]="input_"+str(len(defs))
        return defs[value]
    calls=[]
    for idx,case in enumerate(cases):
        args = [literal(encode(x)) for x in case]
        call = "@qos.transition("+",".join(args)+")"
        baseline = "@qos.suggest("+",".join(args[:3])+")"
        if bench:
            calls.append(f"""for rep in 0..<36 {{
      let t = instant()
      let report = {call}
      let elapsed = instant()-t
      if rep >= 5 {{ println(@json.to_json([{{IDX}},elapsed,report.code.to_double()]).stringify()) }}
    }}""".replace("{IDX}",str(idx)+".0"))
        else:
            calls.append(f"""emit({baseline}.code, {call})""")
    if not bench:
        for _,values in experiments:
            args = list(map(literal,values))
            calls.append("println(@json.to_json(["+",".join(
                f"@qos.recover({','.join(args[:4])},0,{args[n]},{args[n+1]},{args[4]},1006000.0).code"
                for n in (5,7,9))+"]).stringify())")
    header = """extern "js" fn instant() -> Double =
  #| () => performance.now()
""" if bench else """fn emit(original : Int32, report : @qos.Report) -> Unit {
  guard report.data is Object(m) else { abort("invalid report") }
  println(Json::array([@json.to_json(original),@json.to_json(report.code),m["cost"],m["steps"],m["states"]]).stringify())
}
"""
    constants="".join("///|\nlet "+name+" : String = "+json.dumps(value)+"\n" for value,name in defs.items())
    return header+"\n"+constants+"\n///|\nfn execute() -> Unit raise {\n"+"\n".join(calls)+"""
}
///|
fn main {
  execute() catch { err => abort(err.to_string()) }
}
"""


def execute(cases, experiments, bench=False):
    with tempfile.TemporaryDirectory(prefix="preflight-check-") as tmp:
        lib=Path(tmp)
        for file in [ROOT/"moon.mod",ROOT/"moon.pkg",*ROOT.glob("*.mbt")]:
            shutil.copyfile(file,lib/file.name)
        app=lib/"probe"
        app.mkdir()
        (app/"moon.pkg").write_text('import { "WeiR-h/ros2-qos-preflight" @qos, "moonbitlang/core/json", }\npkgtype(kind: "executable")\n')
        (app/"main.mbt").write_text(program(cases,experiments,bench),encoding="utf8")
        rows=None
        for target in (["js"] if bench else TARGETS):
            out=subprocess.check_output(["moon","run","probe","--target",target,"--release","--deny-warn"],
                                        cwd=lib,timeout=300)
            results=[json.loads(line) for line in out.splitlines() if line.startswith(b"[")]
            if rows is not None:
                assert rows==results, target
            rows=results
            print("PASS",target,len(rows),"measurements" if bench else "decisions",flush=True)
        return rows


def source_digest():
    names=sorted(p for p in ROOT.glob("*.mbt") if not p.name.endswith("test.mbt"))
    return digest({p.name:hashlib.sha256(p.read_bytes().replace(b"\r\n",b"\n")).hexdigest() for p in names})


def tally(rows):
    return dict(false_continue=sum(x==1 and y==0 for x,y in rows),
                false_hold=sum(x==0 and y==1 for x,y in rows),
                unknown=sum(y==2 for x,y in rows),missing_pass=sum(x==2 and y==0 for x,y in rows))


def evaluate():
    cases,ref=references()
    experiments=list(matrix())
    assert len(cases)==48 and len(experiments)==80
    raw=execute(cases,experiments)
    assert len(raw)==128
    decisions=[]
    for r,(original,current,cost,actions,states) in zip(ref,raw):
        assert original==int(not r["original"])
        assert current==int(r["cost"] is None)
        if current==0:
            assert tuple(cost[k] for k in ("extra","peak","residence"))==r["cost"]
            assert [(a["unit"],a["kind"]) for a in actions] in r["best"]
        else:
            assert cost is None and not actions
        decisions.append(dict(case=r["index"],original=original,current=current,cost=cost,states=states))
    replay=[dict(case=name,expected=TARGET[name],transport=a,map=b,path=c)
            for (name,_),(a,b,c) in zip(experiments,raw[48:])]
    scores={k:tally([(r["expected"],r[k]) for r in replay]) for k in ("transport","map","path")}
    assert all(row["expected"]==row["path"] for row in replay)
    print("paired",scores,flush=True)
    timing=execute(cases,[],True)
    assert len(timing)==31*len(cases)
    assert all(int(code)==decisions[int(idx)]["current"] for idx,_,code in timing)
    def distribution(values):
        values=sorted(values)
        return dict(n=len(values),median_ms=round(statistics.median(values),6),
                    p95_ms=round(values[math.ceil(.95*len(values))-1],6))
    bench={}
    for kind in ("all","original","rescued","infeasible"):
        bench[kind]=distribution(ms for idx,ms,code in timing if kind=="all" or
                                 kind==("infeasible" if code else "rescued" if decisions[int(idx)]["original"] else "original"))
    report=dict(seed=SEED,targets=TARGETS,source=source_digest(),plans_sha256=digest(cases),
                replay_sha256=digest(experiments),oracle_sha256=digest(ref),scores=scores,plans=decisions,replay=replay,
                solved=sum(r["current"]==0 for r in decisions),before=sum(r["original"]==0 for r in decisions),
                latency=bench,samples_ms=[[round(t,6) for j,t,_ in timing if j==i] for i in range(len(cases))],
                node=subprocess.check_output(["node","-v"],text=True).strip(),
                compiler=subprocess.check_output(["moonc","-v"],text=True).strip())
    print("order only",report["before"],"with transition",report["solved"],"bench",bench)
    return report


def check_report():
    data=json.loads(REPORT.read_bytes())
    cases,ref=references()
    assert data["seed"]==SEED and data["targets"]==TARGETS and data["source"]==source_digest()
    assert digest(cases)==data["plans_sha256"] and digest(ref)==data["oracle_sha256"]
    assert digest(list(matrix()))==data["replay_sha256"]
    assert len(data["plans"])==len(ref)==48 and len(data["replay"])==80
    for r,d in zip(ref,data["plans"]):
        assert r["index"]==d["case"] and int(not r["original"])==d["original"]
        assert d["current"]==int(r["cost"] is None)
        if r["cost"] is not None:
            assert tuple(d["cost"][k] for k in ("extra","peak","residence"))==r["cost"]
    assert data["solved"]==sum(r["cost"] is not None for r in ref)
    assert data["before"]==sum(r["original"] for r in ref)
    for k in ("transport","map","path"):
        assert tally([(r["expected"],r[k]) for r in data["replay"]])==data["scores"][k]
    assert all(row["expected"]==TARGET[row["case"]]==row["path"] for row in data["replay"])
    samples=data["samples_ms"]
    assert len(samples)==48 and all(len(row)==31 for row in samples)
    times=sorted(t for row in samples for t in row)
    total=data["latency"]["all"]
    assert total["n"]==len(times) and abs(total["median_ms"]-statistics.median(times))<=.000001
    assert total["p95_ms"]==times[math.ceil(.95*len(times))-1]
    return {k:data[k] for k in ("before","solved","scores","latency")}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path)
    opts=p.parse_args()
    if not __debug__:
        raise SystemExit("enable assertions")
    data=evaluate()
    if opts.output:
        opts.output.write_text(json.dumps(data,indent=2)+"\n",encoding="utf8")
    elif REPORT.is_file():
        expected=json.loads(REPORT.read_bytes())
        for k in ("plans","replay","scores","source","plans_sha256","replay_sha256","oracle_sha256"):
            assert data[k]==expected[k],k
