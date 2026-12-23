"""Exercise actual writer-first and reader-first transitions with Jazzy and Fast DDS."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import time
import uuid

os.environ["ROS_AUTOMATIC_DISCOVERY_RANGE"] = "LOCALHOST"
os.environ["RMW_IMPLEMENTATION"] = "rmw_fastrtps_cpp"
os.environ.setdefault("ROS_DOMAIN_ID", "92")

import rclpy
from rclpy.duration import Duration
from rclpy.executors import SingleThreadedExecutor
from rclpy.qos import DurabilityPolicy, ReliabilityPolicy, QoSProfile, LivelinessPolicy, qos_check_compatible
from std_msgs.msg import String

from ros_capture import capture, write_new
from deadline_replay import replay_deadlines


def profile(ms):
    return QoSProfile(depth=30, reliability=ReliabilityPolicy.RELIABLE,
                      durability=DurabilityPolicy.VOLATILE, liveliness=LivelinessPolicy.AUTOMATIC,
                      deadline=Duration(nanoseconds=ms * 1_000_000))


def run_order(nodes, executor, order, rep):
    tx, rx, observer = nodes
    topic = "/qos_preflight/deadline_" + uuid.uuid4().hex
    manifest = {"schema": "ros2-qos-capture/v2", "units": [
        {"id": name, "endpoints": [{"id": "data", "node": "/qos_deadline_" + name,
          "topic": topic, "message_type": "std_msgs/msg/String", "direction": direction}]}
        for name, direction in (("tx", "publisher"), ("rx", "subscription"))]}
    seen = set()
    entries = []
    sent = {}
    writer = reader = None

    def spin(seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            executor.spin_once(timeout_sec=0.002)

    try:
        for index, replaced in enumerate([None] + order):
            if replaced in (None, "tx"):
                if writer is not None:
                    tx.destroy_publisher(writer)
                sent["tx"] = profile(20 if replaced else 100)
                writer = tx.create_publisher(String, topic, sent["tx"])
            if replaced in (None, "rx"):
                if reader is not None:
                    rx.destroy_subscription(reader)
                sent["rx"] = profile(20 if replaced else 100)
                reader = rx.create_subscription(String, topic, lambda m: seen.add(m.data), sent["rx"])
            snap = capture(observer, manifest, "deadline-local-v2", f"{order[0]}-first-r{rep}-S{index}")
            spin(0.15)
            matched = writer.get_subscription_count()
            expected, reason = qos_check_compatible(sent["tx"], sent["rx"])
            keys = [f"{index}/{i}" for i in range(20)]
            for key in keys:
                writer.publish(String(data=key))
                spin(0.005)
            spin(0.2)
            row = dict(index=index, snapshot=snap, api=expected.name, reason=reason, matched=matched,
                       sent=len(keys), received=len(seen.intersection(keys)))
            print(rep, order, index, [u["endpoints"][0]["deadline_ns"] for u in snap["units"]],
                  expected.name, matched, row["received"], flush=True)
            entries.append(row)
    finally:
        if reader is not None:
            rx.destroy_subscription(reader)
        if writer is not None:
            tx.destroy_publisher(writer)
    return dict(repetition=rep, order=order, stages=entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=False)
    cli = args.cli.resolve()
    rclpy.init(args=[])
    nodes = [rclpy.create_node("qos_deadline_" + n, enable_rosout=False) for n in ("tx", "rx", "observer")]
    executor = SingleThreadedExecutor()
    for node in nodes[:2]:
        executor.add_node(node)
    try:
        runs = [run_order(nodes, executor, order, i) for i in range(1, 4)
                for order in (["rx", "tx"], ["tx", "rx"])]
        report = dict(schema="ros2-qos-deadline-validation/v1", runs=runs,
                      cli_sha256=hashlib.sha256(cli.read_bytes()).hexdigest(),
                      tool=subprocess.check_output(["node", str(cli), "--version"], text=True).strip())
        write_new(args.out / "observations.json", report)
        report["checks"] = replay_deadlines(cli, report)
        write_new(args.out / "deadline.json", dict(report, status="pass"))
    finally:
        executor.shutdown()
        for node in nodes:
            node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
