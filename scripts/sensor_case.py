"""Measure two ROS 2 temperature writers, their restart gap and the proposed fix."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
import select
from pathlib import Path
import subprocess
import sys
import time

import rclpy
from sensor_msgs.msg import Temperature

from bundle_observed import bundle
from ros_acceptance import qos, stop
from ros_capture import capture, write_new

TOPIC = "/qos_preflight/temperature"
WRITERS = ("left", "right")
SEND = 12


def writer(unit, generation):
    rclpy.init(args=[])
    node = rclpy.create_node("thermo_" + unit, enable_rosout=False)
    try:
        pub = node.create_publisher(Temperature, TOPIC, qos(
            "RELIABLE" if generation == "new" else "BEST_EFFORT", "VOLATILE"))
        for line in sys.stdin:
            stage = int(line)
            for seq in range(SEND):
                msg = Temperature()
                msg.header.stamp = node.get_clock().now().to_msg()
                msg.header.frame_id = f"{unit}_{generation}_{stage}_{seq}"
                msg.temperature = 20.0 if unit == "left" else 25.0
                pub.publish(msg)
                time.sleep(0.035)
            print(f"{unit} {generation} {stage} {SEND}", flush=True)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


def retire(proc):
    proc.stdin.close()
    try:
        proc.wait(timeout=4)
    except subprocess.TimeoutExpired:
        stop(proc)
    finally:
        proc.stdout.close()


def scope(active):
    rows = []
    for unit in (*WRITERS, "monitor"):
        sub = unit == "monitor"
        endpoint = dict(id="input" if sub else "output", node="/thermo_" + unit,
                        direction="subscription" if sub else "publisher",
                        topic=TOPIC, message_type="sensor_msgs/msg/Temperature")
        rows.append(dict(id=unit, endpoints=[endpoint] if sub or unit in active else []))
    return dict(schema="ros2-qos-capture/v1", units=rows)


def rollout(node, work, plan):
    work.mkdir()
    active, captured, counts, messages = {}, [], [], []

    def listen():
        return node.create_subscription(Temperature, TOPIC, lambda msg: messages.append(
            msg.header.frame_id), qos("BEST_EFFORT", "VOLATILE"))

    def start(unit, generation):
        assert unit not in active
        proc = subprocess.Popen([sys.executable, __file__, "_writer", unit, generation],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        active[unit] = (proc, generation)

    def observe(index):
        snapshot = capture(node, scope(active), "temperature-restart-v1",
                           f"{work.name}-S{index}", timeout=15.0)
        assert snapshot["complete"]
        captured.append(snapshot)
        messages.clear()
        for proc, _ in active.values():
            assert proc.poll() is None
            proc.stdin.write(f"{index}\n")
            proc.stdin.flush()
        deadline = time.monotonic() + 1.20
        while time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.04)
        sent = {unit: 0 for unit in WRITERS}
        for unit, (proc, generation) in active.items():
            if not select.select([proc.stdout], [], [], 3)[0]:
                raise RuntimeError("writer acknowledgement timed out")
            assert proc.stdout.readline().strip() == f"{unit} {generation} {index} {SEND}"
            sent[unit] = SEND
        assert len(set(messages)) == len(messages)
        received = Counter()
        for key in messages:
            unit, generation, stage, seq = key.split("_")
            assert stage == str(index) and 0 <= int(seq) < SEND
            assert active[unit][1] == generation
            received[unit] += 1
        assert set(received) == set(active)
        result = dict(index=index, sent=sent, received={unit: received[unit] for unit in WRITERS})
        counts.append(result)
        print(work.name, result, flush=True)

    listener = listen()
    try:
        for unit in WRITERS:
            start(unit, "old")
        observe(0)
        for index, step in enumerate(plan["steps"], 1):
            unit = step["unit"]
            if step["kind"] == "stop":
                retire(active.pop(unit)[0])
            elif step["kind"] == "start":
                start(unit, "new")
            else:
                assert step == {"kind": "replace", "unit": "monitor"}
                node.destroy_subscription(listener)
                listener = listen()
            observe(index)
    finally:
        for proc, _ in active.values():
            retire(proc)
        node.destroy_subscription(listener)
    write_new(work / "observed.json", bundle(captured))
    write_new(work / "delivery.json", counts)
    return captured, counts


def measure(cli, work, node):
    plan = {"schema": "ros2-qos-plan/v2", "steps": [
        {"kind": kind, "unit": unit} for kind, unit in (
            ("stop", "left"), ("stop", "right"), ("start", "left"),
            ("start", "right"), ("replace", "monitor"))],
        "required": [{"unit": "monitor", "endpoint": "input", "min_publisher_units": 1}]}
    original, first = rollout(node, work / "original", plan)
    old, new = original[0], original[-1]

    def command(operation, current, expected, *, observed=None, stage=None):
        inputs = dict(old=old, new=new, plan=current)
        if observed is not None:
            inputs["observed"] = observed
        argv = ["node", str(cli), operation, "--json"]
        if stage is not None:
            argv.extend(["--stage", str(stage)])
        for key, data in inputs.items():
            path = work / ("input-" + key + ".json")
            path.write_text(json.dumps(data), encoding="utf-8")
            argv.extend(["--" + key, str(path)])
        result = subprocess.run(argv, capture_output=True, text=True, timeout=15)
        assert result.returncode == expected and not result.stderr, result
        return json.loads(result.stdout)

    proposal = command("suggest", plan, 0)["recommended_plan"]
    recommended, second = rollout(node, work / "recommended", proposal)
    for label, current, captured, samples, code in (
            ("original", plan, original, first, 1),
            ("recommended", proposal, recommended, second, 0)):
        write_new(work / (label + "-plan.json"), current)
        result = command("check", current, code)
        assert result["first_required_loss"] == (2 if code else None)
        assert command("verify", current, 0, observed=bundle(captured))["status"] == "match"
        for stage, sample in zip(result["steps"], samples, strict=True):
            expected = stage["required"][0]["confirmed_publisher_units"]
            actual = sorted(k for k, count in sample["received"].items() if count)
            assert expected == actual, (stage, sample)
    gate = command("gate", proposal, 1, observed=original[2], stage=2)
    assert gate["graph_status"] == "drift" and gate["planned"]["status"] == "pass"
    assert command("gate", proposal, 0, observed=recommended[2], stage=2)["graph_status"] == "match"
    strict = dict(plan, required=[dict(plan["required"][0], min_publisher_units=2)])
    blocked = command("suggest", strict, 1)
    assert blocked["reason"] == "no_order_without_known_failure"
    assert command("check", strict, 1)["first_required_loss"] == 1
    write_new(work / "summary.json", {
        "schema": "ros2-qos-temperature-validation/v1", "status": "pass",
        "tool": subprocess.check_output(["node", str(cli), "--version"], text=True).strip(),
        "cli_sha256": sha256(cli.read_bytes()).hexdigest(), "environment": old["environment"],
        "topic": TOPIC, "message_type": "sensor_msgs/msg/Temperature",
        "packages": {p: subprocess.run(["dpkg-query", "-W", "-f=${Version}", p], capture_output=True,
                     text=True).stdout.strip() or "unreported" for p in ("ros-jazzy-rclpy",
                     "ros-jazzy-rmw-fastrtps-cpp", "ros-jazzy-sensor-msgs")}
                     if Path("/usr/bin/dpkg-query").is_file() else {},
        "source_stage_checks": len(WRITERS) * (len(first) + len(second)),
        "original": first, "recommended": second, "required_two": blocked["reason"],
        "wrong_order_gate": {"stage": 2, "graph_status": gate["graph_status"]},
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--domain", type=int, default=87)
    args = parser.parse_args()
    if not __debug__ or not 1 <= args.domain <= 232 or os.environ.get("ROS_DISTRO") != "jazzy":
        parser.error("run Python without -O in ROS 2 Jazzy on an isolated domain from 1 to 232")
    args.out.mkdir(parents=True, exist_ok=False)
    os.environ.update(RMW_IMPLEMENTATION="rmw_fastrtps_cpp", ROS_DOMAIN_ID=str(args.domain),
                      ROS_AUTOMATIC_DISCOVERY_RANGE="LOCALHOST")
    rclpy.init(args=[])
    node = rclpy.create_node("thermo_monitor", enable_rosout=False)
    try:
        measure(args.cli.resolve(), args.out.resolve(), node)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    print("PASS: both temperature rollouts, captured graphs, delivery and gate")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "_writer":
        writer(*sys.argv[2:])
    else:
        main()
