"""Build a standalone JS-target MoonBit consumer from an empty directory."""
import argparse
import copy
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
MODULE = "WeiR-h/ros2-qos-preflight"


def fixtures():
    def load(name):
        return json.loads((ROOT / "examples" / (name + ".json")).read_text(encoding="utf-8"))

    old, new = load("old"), load("new")
    for doc in (old, new):
        camera = doc["units"][0]["endpoints"][0]
        doc["units"][0]["endpoints"].append(dict(camera, id="duplicate"))
        doc["units"].append({"id": "backup", "endpoints": [dict(camera, node="/backup")]})
    restart = {"schema": "ros2-qos-plan/v2", "required": [
        {"unit": "consumer", "endpoint": "input", "min_publisher_units": 2}],
        "steps": [{"unit": u, "kind": k} for u, k in (
            ("backup", "stop"), ("backup", "start"), ("camera", "replace"), ("consumer", "replace"))]}
    uncertain = copy.deepcopy(old)
    uncertain["complete"] = False
    measured = load("temperature/original-observed")["stages"]
    fixed = load("temperature/recommended-observed")["stages"]
    return dict(sensor_old=measured[0]["snapshot"], sensor_new=measured[-1]["snapshot"],
                sensor_plan=load("temperature/original-plan"), both_off=measured[2]["snapshot"],
                recovered=fixed[2]["snapshot"], before=load("four-unit/old"), after=load("four-unit/new"),
                original=load("four-unit/original-plan"), safe=load("four-unit/recommended-plan"),
                observed=load("four-unit/original-observed")["stages"][1]["snapshot"],
                cameras=old, upgraded=new, restart=restart, uncertain=uncertain)


def exercise(local):
    version = re.search(r'^version = "([^"]+)"', (ROOT / "moon.mod").read_text(encoding="utf-8"), re.M)[1]
    with TemporaryDirectory(prefix="qos-consumer-") as name:
        work = Path(name)
        app = work / "client"
        app.mkdir()
        def run(*args, cwd=app):
            subprocess.run(["moon", *args], check=True, cwd=cwd, timeout=120)
        manifest = 'name = "demo/review"\nversion = "0.1.0"\npreferred_target = "js"\n'
        (app / "moon.mod").write_text(manifest, encoding="utf-8")
        if local:
            lib = work / "library"
            lib.mkdir()
            for path in [ROOT / "moon.mod", ROOT / "moon.pkg", *ROOT.glob("*.mbt")]:
                shutil.copyfile(path, lib / path.name)
            (app / "moon.mod").write_text(manifest + f'import {{ "{MODULE}@{version}", }}\n', encoding="utf-8")
            run("work", "init", "client", "library", cwd=work)
        else:
            run("add", MODULE + "@" + version)
        (app / "moon.pkg").write_text('import { "' + MODULE + '" @qos, }\n', encoding="utf-8")
        body = (ROOT / "examples/consumer/review.mbt.in").read_text(encoding="utf-8")
        data = dict(fixtures(), version=version)
        for key, item in data.items():
            value = item if isinstance(item, str) else json.dumps(item, separators=(",", ":"))
            body = body.replace("{{" + key + "}}", json.dumps(value, ensure_ascii=False))
        (app / "review.mbt").write_text(body, encoding="utf-8")
        run("test", "--target", "js", "--deny-warn")
        print("PASS", MODULE + "@" + version, "workspace" if local else "registry",
              "rollout, duplicate publishers, stage drift, unknown and invalid input, sensor restarts, typed deadline")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="use this source tree without the registry")
    exercise(parser.parse_args().local)
