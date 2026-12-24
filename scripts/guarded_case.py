"""Bounded live recovery on a local Nav2 map server and three controlled readers."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import time

import rclpy
from release_ros_case import Nav2Publisher, rollout, write_new, DEPENDENCIES


def events(path, start, end):
    result = []
    for line in path.read_text(encoding="utf-8").splitlines():
        when, label = line.split()
        if start <= int(when) // 1_000_000 < end:
            result.append(label)
    return result


def sample(active, server, node, stage, batch, digest, mode):
    # The controlled fault is at the planner's application input, not DDS transport.
    marker = Path(str(active["planner"].received) + ".pause")
    if mode == "gap":
        marker.touch()
    elif marker.exists():
        marker.unlink()
    start = time.time_ns() // 1_000_000
    if active["map"].native:
        maps = []
        for _ in range(4):
            maps.append(server.publish_fresh(node))
            time.sleep(0.12)
        if len(set(maps)) != 4 or "0.0" in maps:
            maps = None
    else:
        time.sleep(0.48)
    time.sleep(0.65)
    end = time.time_ns() // 1_000_000
    if not active["map"].native:
        maps = events(active["map"].sent, start, end)
    beats = events(active["planner"].sent, start, end)
    routes = []
    for dep in DEPENDENCIES:
        unit = dep["unit"]
        if unit == "planner" and mode == "missing":
            continue
        routes.append(dict(unit=unit, endpoint=dep["endpoint"],
                           sent=maps if unit == "planner" else beats,
                           received=events(active[unit].received, start, end)))
    return dict(schema="ros2-qos-window-set/v1", stage=stage, batch=batch,
                observed_sha256=digest, start_ms=start, end_ms=end, routes=routes)


class Guard:
    def __init__(self, cli, case, fixtures):
        self.cli, self.case, self.fixtures = cli, case, fixtures
        self.stages = []

    def check(self, index, active, batch, observed, publisher, node):
        base = observed.parent
        criteria = dict(schema="ros2-qos-criteria-set/v1", batch=batch, rules=[
            dict(unit=d["unit"], endpoint=d["endpoint"], minimum=2, min_percent=80, max_age_ms=60000)
            for d in DEPENDENCIES])
        rules = base / f"criteria-{index}.json"
        write_new(rules, criteria)
        history = dict(schema="ros2-qos-recovery/v1", windows=[])
        record = dict(stage=index, snapshot=json.loads(observed.read_bytes()), criteria=criteria,
                      history=history, decisions=[])
        self.stages.append(record)
        for retry in range(4):
            mode = "normal"
            if index == 1:
                if self.case == "recover" and retry == 0:
                    mode = "gap"
                if self.case in ("gap", "missing"):
                    mode = self.case
            window = sample(active, publisher, node, index, batch, sha256(observed.read_bytes()).hexdigest(), mode)
            if not all(a.process.poll() is None for a in active.values()):
                raise RuntimeError("participant exited")
            history["windows"].append(window)
            path = base / f"history-{index}-{retry}.json"
            write_new(path, history)
            argv = ["node", self.cli, "recover", "--json", "--stage", str(index),
                    "--old", self.fixtures / "old.json", "--new", self.fixtures / "new.json",
                    "--plan", self.fixtures / "recommended-plan.json", "--observed", observed,
                    "--criteria", rules, "--window", path]
            result = subprocess.run(argv, text=True, capture_output=True, timeout=10)
            if result.returncode not in (0, 1, 2):
                raise RuntimeError(result.stderr)
            report = json.loads(result.stdout)
            write_new(base / f"decision-{index}-{retry}.json", report)
            latest = report["attempts"][-1]
            rows = [[r["unit"], r["received_unique"], r["sent_unique"]] for r in latest["routes"]]
            action = report["action"]
            print(self.case, index, retry, mode, action, rows, flush=True)
            record["decisions"].append(dict(mode=mode, action=action, code=result.returncode, counts=rows))
            if action == "continue" and result.returncode == 0:
                return True
            if action != "recheck":
                return False
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    fixtures = Path(__file__).resolve().parents[1] / "examples/four-unit"
    os.environ.update(ROS_DOMAIN_ID="86", RMW_IMPLEMENTATION="rmw_fastrtps_cpp",
                      ROS_AUTOMATIC_DISCOVERY_RANGE="LOCALHOST")
    rclpy.init(args=[])
    node = rclpy.create_node("preflight_recovery", enable_rosout=False)
    cli = args.cli.resolve()
    try:
        server = Nav2Publisher(out)
        cases = {}
        for case in ("normal", "recover", "gap", "missing"):
            guard = Guard(cli, case, fixtures)
            rollout(node, out / case, ["map", "planner", "display", "recorder"], server, guard)
            cases[case] = guard.stages
            write_new(out / f"{case}.json", guard.stages)
            expected = 5 if case in ("normal", "recover") else 2
            assert len(guard.stages) == expected
            actions = [d["action"] for d in guard.stages[1]["decisions"]]
            if case == "recover":
                assert actions == ["recheck", "recheck", "continue"]
            if expected == 2:
                assert actions == ["recheck"] * 3 + ["review"]
            else:
                assert all(s["decisions"][-1]["action"] == "continue" for s in guard.stages)
        write_new(out / "guarded.json", dict(schema="ros2-qos-guarded-case/v1", cases=cases,
                  tool=subprocess.check_output(["node", cli, "--version"], text=True).strip(),
                  cli_sha256=sha256(cli.read_bytes()).hexdigest(), nav2=server.version,
                  status="pass", scope="Jazzy Fast DDS; Nav2 map_server; three controlled participants"))
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
