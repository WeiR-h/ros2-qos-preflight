"""Run the Jazzy RMW oracle and two real rollout orders for each QoS policy."""
import argparse
import copy
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import rclpy
from rclpy.qos import DurabilityPolicy, LivelinessPolicy, QoSCompatibility, QoSProfile, ReliabilityPolicy, qos_check_compatible
from std_msgs.msg import String

from acceptance import example, endpoint, run_cli
from ros_capture import capture, write_new

TOPIC = "/qos_preflight/scan"
NODES = {"camera": "qos_preflight_camera", "consumer": "qos_preflight_consumer"}

def qos(reliability, durability):
    return QoSProfile(depth=10, reliability=ReliabilityPolicy[reliability],
                      durability=DurabilityPolicy[durability], liveliness=LivelinessPolicy.AUTOMATIC)

def worker(role, reliability, durability, output):
    rclpy.init(args=[])
    node = rclpy.create_node(NODES[role], enable_rosout=False)
    try:
        with open(output, "x", encoding="utf-8", buffering=1) as log:
            profile = qos(reliability, durability)
            if role == "camera":
                pub = node.create_publisher(String, TOPIC, profile)
                counter = itertools.count()
                def send():
                    value = str(next(counter))
                    pub.publish(String(data=value))
                    log.write(value + "\n")
                timer = node.create_timer(0.05, send)
                rclpy.spin(node)
                node.destroy_timer(timer)
            else:
                subscription = node.create_subscription(
                    String, TOPIC, lambda msg: log.write(msg.data + "\n"), profile,
                )
                rclpy.spin(node)
                node.destroy_subscription(subscription)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()

def oracle(cli):
    profiles = list(itertools.product(("BEST_EFFORT", "RELIABLE"), ("VOLATILE", "TRANSIENT_LOCAL")))
    rows = []
    with TemporaryDirectory(prefix="qos-oracle-") as directory:
        for offered, requested in itertools.product(profiles, repeat=2):
            result, reason = qos_check_compatible(qos(*offered), qos(*requested))
            assert result in (QoSCompatibility.OK, QoSCompatibility.ERROR), (result, reason)
            expected = int(result == QoSCompatibility.ERROR)
            value = example("old")
            for i, policy in enumerate((offered, requested)):
                endpoint(value, i).update(zip(("reliability", "durability"), policy))
            report = run_cli(cli, Path(directory), value, value, example("consumer-first"), expected)
            policies = [issue["policy"] for issue in report["steps"][0]["issues"]
                        if issue["code"] == "qos_incompatible"]
            rows.append({"offered": offered, "requested": requested, "rclpy": result.name,
                         "reason": reason, "cli_exit": report["exit_code"], "policies": policies})
    return rows

def count(path):
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0

def stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=4)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=4)

def actual_rollout(node, cli, work, policy, order):
    work.mkdir()
    old_profile = ("BEST_EFFORT", "VOLATILE") if policy == "reliability" else ("RELIABLE", "VOLATILE")
    new_profile = ("RELIABLE", "VOLATILE") if policy == "reliability" else ("RELIABLE", "TRANSIENT_LOCAL")
    active = {}
    streams = {}
    paths = {}
    manifest = {"schema": "ros2-qos-capture/v1", "units": [
        {"id": role, "endpoints": [{"id": ep, "direction": direction, "node": "/" + NODES[role],
                                   "topic": TOPIC, "message_type": "std_msgs/msg/String"}]}
        for role, ep, direction in (("camera", "output", "publisher"), ("consumer", "input", "subscription"))
    ]}
    snapshots, observations = [], []

    def start(role, profile, generation):
        paths[role] = work / f"{role}-{generation}.txt"
        streams[role] = (work / f"{role}-{generation}.log").open("x", encoding="utf-8")
        active[role] = subprocess.Popen(
            [sys.executable, __file__, "_worker", role, *profile, str(paths[role])],
            stdout=streams[role], stderr=subprocess.STDOUT,
        )

    def check(step, upgraded=None):
        previous = {}
        if upgraded:
            previous = {(unit["id"], entry["id"]): entry["gid"]
                        for unit in snapshots[-1]["units"] if unit["id"] == upgraded
                        for entry in unit["endpoints"]}
        snap = capture(node, manifest, "ros2-qos-preflight/isolated-demo", f"{policy}-S{step}",
                       timeout=20, previous_gids=previous)
        write_new(work / f"state-{step}.json", snap)
        snapshots.append(snap)
        assert all(p.poll() is None for p in active.values()), "worker stopped before observation"
        pub_start, sub_start = count(paths["camera"]), count(paths["consumer"])
        time.sleep(1.5)
        sent = count(paths["camera"]) - pub_start
        received = count(paths["consumer"]) - sub_start
        assert all(p.poll() is None for p in active.values()), "worker stopped during observation"
        assert sent >= 10, (step, sent, received)
        observation = {"step": step, "sent": sent, "received": received, "upgraded": upgraded}
        write_new(work / f"observation-{step}.json", observation)
        observations.append(observation)

    try:
        for role in NODES:
            start(role, old_profile, "old")
        check(0)
        for step, role in enumerate(order, 1):
            stop(active.pop(role))
            streams.pop(role).close()
            start(role, new_profile, "new")
            check(step, role)
    finally:
        for proc in active.values():
            stop(proc)
        for stream in streams.values():
            stream.close()

    broken = order[0] == "consumer"
    assert observations[0]["received"] > 0 and observations[2]["received"] > 0, observations
    assert (observations[1]["received"] == 0) == broken, observations
    plan = dict(example("camera-first"), steps=list(order))
    write_new(work / "plan.json", plan)
    report = run_cli(cli, work, snapshots[0], snapshots[2], plan, int(broken))
    write_new(work / "report.json", report)
    assert report["first_qos_mismatch"] == report["first_required_loss"] == (1 if broken else None)
    if broken:
        assert [row["policy"] for row in report["steps"][1]["issues"] if row["code"] == "qos_incompatible"] == [policy]
    for snapshot, state in zip(snapshots, report["steps"]):
        expected_live = state["required"][0]["status"] == "matched"
        seen = observations[state["index"]]["received"] > 0
        assert expected_live == seen, (snapshot, state)
    return {"policy": policy, "order": list(order), "observations": observations,
            "first_required_loss": report["first_required_loss"]}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--domain", type=int, default=84)
    options = parser.parse_args()
    if not 1 <= options.repeats <= 10 or not 1 <= options.domain <= 232:
        parser.error("use 1 to 10 repeats and an isolated domain from 1 to 232")
    options.out.mkdir(parents=True, exist_ok=False)
    os.environ.update(ROS_DOMAIN_ID=str(options.domain), RMW_IMPLEMENTATION="rmw_fastrtps_cpp",
                      ROS_AUTOMATIC_DISCOVERY_RANGE="LOCALHOST")
    rclpy.init(args=[])
    node = rclpy.create_node("qos_preflight_observer", enable_rosout=False)
    try:
        comparison = oracle(options.cli.resolve())
        write_new(options.out / "oracle.json", comparison)
        outcomes = []
        for run in range(1, options.repeats + 1):
            for policy, order in itertools.product(
                    ("reliability", "durability"), (("consumer", "camera"), ("camera", "consumer"))):
                path = options.out / f"run-{run}-{policy}-{order[0]}-first"
                result = actual_rollout(node, options.cli.resolve(), path, policy, order)
                outcomes.append(result)
                print(path.name, result["observations"], flush=True)
        write_new(options.out / "summary.json", {
            "status": "pass", "distro": os.environ["ROS_DISTRO"], "rmw": os.environ["RMW_IMPLEMENTATION"],
            "domain_id": options.domain, "oracle_cases": len(comparison), "scenarios": outcomes,
        })
    finally:
        node.destroy_node()
        rclpy.try_shutdown()

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "_worker":
        worker(*sys.argv[2:])
    else:
        main()
