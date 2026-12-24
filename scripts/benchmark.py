"""Compare two MoonBit sources in the same JS runtime, excluding launches and builds."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def scenario(n, populated=False):
    def load(name):
        return json.loads((ROOT / "examples/four-unit" / (name + ".json")).read_bytes())
    old, new, plan = load("old"), load("new"), load("original-plan")
    for i in range(n - 4):
        name = f"idle{i}"
        plan["steps"].append(name)
        for snapshot in (old, new):
            ports = []
            if populated:
                ports = [{"id":"heartbeat", "node":"/" + name, "topic":"/independent/" + name,
                          "direction":"publisher", "message_type":"std_msgs/msg/String",
                          "reliability":"RELIABLE", "durability":"VOLATILE"}]
            snapshot["units"].append({"id":name, "endpoints":ports})
    return old, new, plan


def coupled(n):
    """One writer and n-1 readers on a shared changing QoS profile."""
    def graph(suffix):
        doc = json.loads((ROOT / "examples" / (suffix + ".json")).read_bytes())
        tx, rx = doc["units"]
        doc["units"] = [tx] + [dict(id=f"sink{i}", endpoints=[
            dict(rx["endpoints"][0], node=f"/sink{i}")]) for i in range(n - 1)]
        return doc
    readers = [f"sink{i}" for i in range(n - 1)]
    return graph("old"), graph("new"), {
        "schema": "ros2-qos-plan/v1", "steps": readers + ["camera"],
        "required": [dict(unit=u, endpoint="input") for u in readers]}


def measure(n, populated, root, repeat, shared=False):
    folder = root / "cmd" / "timing"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "moon.pkg").write_text('import { "WeiR-h/ros2-qos-preflight" @qos, }\npkgtype(kind: "executable")\n')
    values = [json.dumps(json.dumps(doc, separators=(",",":"))) for doc in (coupled(n) if shared else scenario(n, populated))]
    (folder / "main.mbt").write_text('''///|
extern "js" fn clock_ms() -> Double =
  #| () => performance.now()

///|
fn trial() -> @qos.Report raise @qos.InputError {
  @qos.suggest(''' + ",".join(values) + ''')
}

///|
fn main {
  let first = trial() catch { _ => panic() }
  println(first.data.stringify())
  if first.code != 0 { return }
  for _ in 0..<8 { ignore(trial() catch { _ => panic() }) }
  for _ in 0..<''' + str(repeat) + ''' {
    let t = clock_ms()
    let result = trial() catch { _ => panic() }
    let elapsed = clock_ms() - t
    if result.code != 0 { panic() }
    println(elapsed)
  }
}
''', encoding="utf-8")
    subprocess.run(["moon","build","cmd/timing","--target","js","--frozen","--release","--deny-warn"],
                   cwd=root, capture_output=True, check=True)
    js = root / "_build/js/release/build/cmd/timing/timing.js"
    lines = subprocess.check_output(["node",str(js)],text=True).splitlines()
    report = json.loads(lines[0])
    sample = [float(v) for v in lines[1:]]
    if report["exit_code"] == 0:
        assert len(sample) == repeat and report["replayed"]["exit_code"] == 0
    return dict(version=report["tool_version"], units=n, populated=populated,
                code=report["exit_code"], reason=report["reason"], metrics=report["metrics"],
                median_ms=statistics.median(sample) if sample else None, samples_ms=sample,
                js_sha256=hashlib.sha256(js.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default="v0.0.14")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--coupled", action="store_true", help="measure four-unit control and shared-topic fanout")
    args = parser.parse_args()
    env = dict(platform=platform.platform(), node=subprocess.check_output(["node","--version"],text=True).strip(),
               compiler=subprocess.check_output(["moonc","-v"],text=True).strip())
    data = dict(environment=env, baseline=args.baseline, method="JS release, in-process suggest including parsing and full replay, 8 warmups, 31 measured calls, no CLI/file I/O", rows=[])
    with TemporaryDirectory() as tmp:
        roots = [Path(tmp) / "base", Path(tmp) / "head"]
        for path in roots:
            path.mkdir()
        data["baseline_commit"] = subprocess.check_output(["git", "rev-parse", args.baseline + "^{commit}"], cwd=ROOT, text=True).strip()
        names = subprocess.check_output(["git","ls-tree","--full-tree","--name-only",args.baseline],cwd=ROOT,text=True).splitlines()
        for name in names:
            if name.endswith(".mbt") or name in ("moon.pkg","moon.mod"):
                (roots[0]/name).write_bytes(subprocess.check_output(["git","show",args.baseline+":"+name],cwd=ROOT))
        for path in [*ROOT.glob("*.mbt"),ROOT/"moon.mod",ROOT/"moon.pkg"]:
            shutil.copyfile(path,roots[1]/path.name)
        data["sources"] = {path.name: {f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(path.glob("*.mbt")) if not f.name.endswith("test.mbt")} for path in roots}
        cases = [(4,False),(10,False),(10,True),(20,True)]
        if args.coupled:
            cases = [(4,False),(10,True),(11,True)]
        for n, populated in cases:
            for path in roots:
                try:
                    result = measure(n,populated,path,31,shared=args.coupled and n > 4)
                    result["shape"] = "shared" if args.coupled and n > 4 else "four-unit plus independent"
                except subprocess.CalledProcessError as e:
                    print(e.stderr)
                    raise
                print(n, populated, result["version"], result["code"], result["median_ms"], result["metrics"], flush=True)
                data["rows"].append(result)
    with args.out.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data,f,indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
