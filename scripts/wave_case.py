"""Reconstruct a two-node rollout directly from the recorded ROS CLI endpoints."""
import json
from pathlib import Path
import tempfile

from acceptance import ROOT, run_cli


def records():
    data = json.loads((ROOT/"evidence/wave-v0.0.31.json").read_bytes())
    original, reverse = data["cases"]
    assert [original["order"],reverse["order"]] == [["tx","rx"],["rx","tx"]]
    def spec(row, label):
        return dict(schema="ros2-qos-snapshot/v1", environment=data["environment"],
                    complete=True,source=label,units=[
                        dict(id=unit,endpoints=[dict(row[unit],id="wave")]) for unit in ("tx","rx")])
    plan = dict(schema="ros2-qos-plan/v1",steps=original["order"],
                required=[dict(unit="rx",endpoint="wave",publisher_unit="tx")])
    before,after = original["states"][0],original["states"][-1]
    for case in data["cases"]:
        assert len(case["states"])==3
        for step,row in enumerate(case["states"]):
            assert row["sent"]>0
            for unit in ("tx","rx"):
                source = after if unit in case["order"][:step] else before
                for key in ("topic","direction","message_type","type_hash","durability","reliability"):
                    assert row[unit][key]==source[unit][key]
    return dict(wave_before=spec(before,"initial"),wave_after=spec(after,"target"),wave_plan=plan),data


def check_wave(cli):
    fixture, data = records()
    old,new,plan = fixture.values()
    counts=[]
    with tempfile.TemporaryDirectory() as d:
        work=Path(d)
        for case in data["cases"]:
            order = dict(plan,steps=case["order"])
            report=run_cli(cli,work,old,new,order,1 if order==plan else 0)
            assert report.get("first_required_loss") == (1 if order==plan else None)
            tally=[]
            for i,row in enumerate(case["states"]):
                assert (row["received"]>0)==(report.get("first_required_loss")!=i)
                tally.append([row["received"],row["sent"]])
            counts.append(tally)
        proposed=run_cli(cli,work,old,new,plan,0,operation="suggest")["recommended_plan"]
        assert proposed["steps"] == data["cases"][1]["order"]
    print("PASS ROS CLI rollout",counts)
    return dict(counts=counts, order=proposed["steps"], package=data["ros2topic"])


if __name__ == "__main__":
    import sys
    if not __debug__:
        raise SystemExit("do not disable assertions")
    print(check_wave(Path(sys.argv[1]).resolve()))
