"""Run a MoonBit consumer during a real handoff and after live Nav2 requests."""
import json
from pathlib import Path
import subprocess
import sys

import nav_collect as nav
from host_client import send, audit, nav_inputs, task, VERSION
from transition_case import crossover
from transition_ros import worker

HOST = Path("host.js").resolve()


def alternate(label):
    return ["".join("#" if x in (0,79) or y in (0,59) or (
        29 <= x <= 32 and (label == "C" or label == "B" and y >= 17))
        else "." for x in range(80)) for y in range(60)]


def collect(trial):
    if trial == 1:
        nav.START,nav.GOAL = [9,13],[68,27]
    else:
        nav.START,nav.GOAL = [11,38],[67,31]
        nav.grid = alternate
    data = []
    def process(measure):
        for label in "ABC":
            item = measure(label)
            item.update(trial=trial,start=nav.START,goal=nav.GOAL)
            verdict = task(HOST,nav_inputs(item))
            item["decision"] = verdict["exit_code"]
            item["reason"] = verdict["path_reason"]
            data.append(item)
            Path(f"trial{trial}.json").write_text(json.dumps(data))
            print("host",trial,label,item["decision"],item["reason"],flush=True)
    nav.run(process)


def main():
    choice = send(HOST,"plan",*crossover())
    if choice["status"]!="optimal":
        raise RuntimeError(choice["status"])
    out = Path("handoff.json")
    def approve(run,i):
        run["case"] = "bridge"
        result = audit(HOST,run,i)
        run.setdefault("decisions",[]).append(result["exit_code"])
        if result["exit_code"]!=0:
            raise RuntimeError("stop before next action")
    worker(choice["steps"],False,out,approve)
    result = dict(tool=VERSION,rollout=json.loads(out.read_bytes()),nav=[])
    for trial in (1,2):
        subprocess.run([sys.executable,__file__,str(trial)],check=True,timeout=120)
        result["nav"].extend(json.loads(Path(f"trial{trial}.json").read_bytes()))
        Path("results.json").write_text(json.dumps(result,separators=(",",":"))+"\n")


if __name__ == "__main__":
    if len(sys.argv)>1:
        collect(int(sys.argv[1]))
    else:
        main()
