"""Replay stable windows from the isolated ROS 2 transition experiment."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import statistics
from tempfile import TemporaryDirectory

from acceptance import run_cli, ROOT
from order_oracle import compatible
from transition_case import crossover

TYPE_HASH = "RIHS01_df668c740482bbd48fb39d76a70dfd4bd59db1288021743503259e948f6b1a18"
DATA = ROOT / "evidence/transition-v0.0.35.json"


def project(run, i):
    old, new, plan, options = crossover()
    stage = run["stages"][i]
    expected = {u["id"]: u["endpoints"][0] for u in old["units"]}
    target = {u["id"]: u["endpoints"][0] for u in new["units"]}
    for row in run["stages"][1:i+1]:
        step = row["action"]
        if step["kind"] == "activate":
            expected["relay"] = options["sources"][0]["publisher"]
        elif step["kind"] == "withdraw":
            del expected["relay"]
        else:
            expected[step["unit"]] = target[step["unit"]]
    env = run["environment"]
    assert env["distro"] == "jazzy" and env["rmw"] == "rmw_fastrtps_cpp"
    observed = {ep["node"][1:]:ep for ep in stage["endpoints"]}
    assert len(observed) == len(stage["endpoints"]) == len(expected)
    obs_units, units, sources = [], [], []
    for name, ep in expected.items():
        actual = "rogue" if name == "relay" and run["case"] == "wrong" else name
        seen = observed[actual]
        units.append(dict(id=name, endpoints=[dict(ep,type_hash=TYPE_HASH)]))
        obs_units.append(dict(id=name, endpoints=[dict(seen,id=ep["id"])]))
        if name == "consumer":
            continue
        gid = seen["gid"]
        tx = [tag for t,g,tag in stage["sent"] if g == gid and stage["start"] <= t <= stage["end"]]
        rx = [tag for t,g,tag in run["events"] if g == gid and stage["start"] <= t <= stage["end"]]
        assert len(set(tx)) == 6
        if compatible(ep, expected["consumer"]):
            sources.append(dict(unit=name,origin=actual,endpoint="output",gid=gid,
                                epoch=stage["epochs"][actual],sent=tx,received=rx))
        else:
            assert not set(tx).intersection(rx)
    model = dict(old,source="expected",environment=env,units=units)
    batch = run["id"]
    obs = dict(model,source="rclpy",units=obs_units,batch=batch,captured_ms=stage["start_ms"])
    digest = hashlib.sha256(json.dumps(obs).encode()).hexdigest()
    want = dict(unit="consumer",endpoint="input")
    criteria = dict(schema="ros2-qos-criteria-set/v1",batch=batch,
                    rules=[dict(want,minimum=1,min_percent=90,max_age_ms=5000)])
    window = dict(schema="ros2-qos-window-set/v1",batch=batch,stage=i,
                  observed_sha256=digest,start_ms=stage["start_ms"],end_ms=stage["end_ms"],
                  routes=[dict(want,sources=sources)])
    return model,dict(plan,steps=list(expected)),obs,criteria,window


def history_case(run):
    """Use the original snapshot bytes and exact windows from a Jazzy trial."""
    old, new, plan, options = crossover()
    for doc in (old, new):
        doc["environment"] = run["environment"]
        for unit in doc["units"]:
            unit["endpoints"][0]["type_hash"] = TYPE_HASH
    options["sources"][0]["publisher"]["type_hash"] = TYPE_HASH
    stages = []
    for i, stage in enumerate(run["stages"]):
        _, _, snapshot, rules, window = project(run, i)
        stages.append(dict(action=stage["action"], snapshot=json.dumps(snapshot), window=window))
    history = dict(schema="ros2-qos-history/v1", criteria=rules, stages=stages)
    return old, new, plan, options, history


def check_history(cli, work, run):
    old, new, plan, options, history = history_case(run)
    report = run_cli(cli, work, old, new, plan, int(run["case"] == "wrong"),
                     operation="audit-history", extra={"--options": options, "--history": history})
    assert report["offline_only"] and report["expected_stages"] == 5
    if run["case"] == "bridge":
        assert report["audited_stages"] == 5 and report["status"] == "verified"
        assert report["first_problem"] is None
    else:
        assert report["first_problem"] == 1 and report["status"] == "failed"
    return report["exit_code"]


def verify(cli, data, times=10):
    assert data["seed"] == 260035
    jobs = ["writer","reader","bridge","wrong"]*times
    random.Random(data["seed"]).shuffle(jobs)
    assert jobs == [r["case"] for r in data["attempts"]]
    assert len({r["id"] for r in data["attempts"]}) == len(jobs)
    passed, samples, gaps, windows = Counter(), Counter(), {}, 0
    with TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        old, new, plan, options = crossover()
        steps = run_cli(cli,tmp,old,new,plan,0,operation="transition",extra={"--options":options})["steps"]
        assert data["orders"]["bridge"] == data["orders"]["wrong"] == steps
        for label,names in (("writer",["camera","consumer"]),("reader",["consumer","camera"])):
            assert data["orders"][label] == [dict(kind="replace",unit=n) for n in names]
        for run in data["attempts"]:
            assert "error" not in run
            label = run["case"]
            if label in ("bridge", "wrong"):
                check_history(cli, tmp, run)
            rows = run["stages"]
            assert [r["action"] for r in rows] == [None]+data["orders"][label]
            assert {e["node"] for e in rows[-1]["endpoints"]} == {"/camera","/consumer"}
            result = []
            for i, stage in enumerate(rows):
                model,scope,obs,rules,w = project(run,i)
                outage = label in ("writer","reader") and i==1
                wrong = label == "wrong" and 0<i<len(rows)-1
                code = 1 if outage or wrong else 0
                report = run_cli(cli,tmp,model,model,scope,code,operation="audit-stage",stage=i,
                                 extra={"--observed":obs,"--criteria":rules,"--window":w})
                assert report["offline_only"] and report["stage"] == i
                assert report["gate"]["graph_status"] == ("drift" if wrong else "match")
                ids = {tag for _,_,tag in stage["sent"]}
                received = {tag for t,_,tag in run["events"] if stage["start"] <= t <= stage["end"]}
                if outage:
                    assert not ids & received
                if (label in ("writer","reader") and i==1) or (label in ("bridge","wrong") and i==2):
                    samples[label] += len(ids & received)
                result.append(report["exit_code"])
                windows += 1
            assert not result[0] and not result[-1]
            passed[label] += int(not any(result))
            ticks = [t for t,_,_ in run["events"]]
            gaps.setdefault(label,[]).append(max(b-a for a,b in zip(ticks,ticks[1:])))
        assert passed == Counter(bridge=times)
    summary = dict(attempts=len(jobs),windows=windows,passed=dict(passed),critical_rx=dict(samples),
                   gap_ms={k:dict(median=statistics.median(v),maximum=max(v)) for k,v in gaps.items()})
    print("PASS Jazzy transition",summary)
    return summary


def check_handoff(cli):
    return verify(cli,json.loads(DATA.read_bytes()))


if __name__ == "__main__":
    import sys
    check_handoff(Path(sys.argv[1]).resolve())
