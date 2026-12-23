"""Jazzy endpoints for an independent, local-only SEDP comparison."""
import os
import subprocess
import argparse
import hashlib
import json
from pathlib import Path

os.environ["ROS_DOMAIN_ID"] = "93"
os.environ["RMW_IMPLEMENTATION"] = "rmw_fastrtps_cpp"
os.environ["ROS_AUTOMATIC_DISCOVERY_RANGE"] = "LOCALHOST"

import rclpy
from std_msgs.msg import String
from deadline_case import profile
from ros_capture import capture, write_new
from bridge_replay import check_bridge

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--cli", type=Path, required=True)
parser.add_argument("--observer", type=Path, required=True)
parser.add_argument("--out", type=Path, required=True)
args = parser.parse_args()
profile_xml = Path(__file__).resolve().parents[1] / "examples/bridge/loop.xml.in"
if not profile_xml.is_file():
    raise FileNotFoundError(profile_xml)
os.environ["ROS_AUTOMATIC_DISCOVERY_RANGE"] = "SYSTEM_DEFAULT"
os.environ["FASTRTPS_DEFAULT_PROFILES_FILE"] = str(profile_xml)
rclpy.init(args=[])
tx = rclpy.create_node("probe_tx", enable_rosout=False)
rx = rclpy.create_node("probe_rx", enable_rosout=False)
obs = rclpy.create_node("probe_observer", enable_rosout=False)
topic = "/preflight_probe"
writer = tx.create_publisher(String, topic, profile(100))
reader = rx.create_subscription(String, topic, lambda _: None, profile(100))
manifest = {"schema": "ros2-qos-capture/v2", "units": [
    {"id": n, "endpoints": [{"id": "data", "node": "/probe_" + n, "topic": topic,
       "direction": d, "message_type": "std_msgs/msg/String"}]}
    for n, d in (("tx","publisher"),("rx","subscription"))]}
try:
    stages = []
    for i in range(3):
        previous = {}
        if i:
            unit = "rx" if i == 1 else "tx"
            previous = {(u["id"],"data"): u["endpoints"][0]["gid"]
                        for u in stages[-1]["rclpy"]["units"] if u["id"] == unit}
            if i == 1:
                rx.destroy_subscription(reader)
                reader = rx.create_subscription(String, topic, lambda _: None, profile(20))
            else:
                tx.destroy_publisher(writer)
                writer = tx.create_publisher(String, topic, profile(20))
        actual = capture(obs, manifest, "local", "probe-S" + str(i), previous_gids=previous)
        lines = subprocess.check_output([str(args.observer.resolve())], text=True, timeout=30).splitlines()
        print("S", i, lines, flush=True)
        rows = [json.loads(line) for line in lines if line.startswith("{")]
        stages.append({"rclpy": actual, "sedp": rows})
    result = dict(schema="ros2-qos-bridge/v1", stages=stages,
                  upstream="OJII3/ros2-mbt@0.15.2 + temporary RC3 UDP API adaptation",
                  observer_sha256=hashlib.sha256(args.observer.read_bytes()).hexdigest(),
                  cli_sha256=hashlib.sha256(args.cli.read_bytes()).hexdigest(),
                  tool=subprocess.check_output(["node", str(args.cli.resolve()), "--version"], text=True).strip())
    checks = check_bridge(args.cli.resolve(), result)
    write_new(args.out, dict(result, status="pass", checks=checks))
finally:
    tx.destroy_node()
    rx.destroy_node()
    obs.destroy_node()
    rclpy.try_shutdown()
