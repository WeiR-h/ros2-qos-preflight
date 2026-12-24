"""Prove a four-unit rollout with actual ROS endpoints across two topic routes."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
from xml.etree import ElementTree

import rclpy
from nav_msgs.msg import OccupancyGrid
from rclpy.executors import ExternalShutdownException
from std_msgs.msg import String

from bundle_observed import bundle
from ros_acceptance import count, oracle, qos, stop
from ros_capture import capture, write_new

MAP = "/rollout_qos/map"
PLAN = "/rollout_qos/plan"
UNITS = ("map", "planner", "display", "recorder")
BAD_ORDER = ["display", "planner", "map", "recorder"]
DEPENDENCIES = [
    {"unit": "planner", "endpoint": "map_in", "publisher_unit": "map"},
    {"unit": "display", "endpoint": "plan_in", "publisher_unit": "planner"},
    {"unit": "recorder", "endpoint": "plan_in", "publisher_unit": "planner"},
]

def make_node_name(unit):
    return "rollout_" + unit

def scope():
    def selector(unit, eid, direction, topic):
        return {"id": eid, "node": "/" + make_node_name(unit), "direction": direction,
                "topic": topic, "message_type": "nav_msgs/msg/OccupancyGrid" if topic == MAP else "std_msgs/msg/String"}
    return {"schema": "ros2-qos-capture/v1", "units": [
        {"id": "map", "endpoints": [selector("map", "map_out", "publisher", MAP)]},
        {"id": "planner", "endpoints": [selector("planner", "map_in", "subscription", MAP),
                                        selector("planner", "plan_out", "publisher", PLAN)]},
        *({"id": unit, "endpoints": [selector(unit, "plan_in", "subscription", PLAN)]}
          for unit in ("display", "recorder")),
    ]}

def worker(unit, version, sent_file, received_file):
    rclpy.init(args=[])
    node = rclpy.create_node(make_node_name(unit), enable_rosout=False)
    durability = "VOLATILE" if version == "old" else "TRANSIENT_LOCAL"
    reliability = "BEST_EFFORT" if version == "old" else "RELIABLE"
    try:
        with open(sent_file, "x", encoding="utf-8", buffering=1) as sent, \
             open(received_file, "x", encoding="utf-8", buffering=1) as received:
            if unit == "map":
                writer = node.create_publisher(OccupancyGrid, MAP, qos("RELIABLE", durability))

                def send_map():
                    message = OccupancyGrid()
                    message.header.frame_id = "map"
                    stamp = node.get_clock().now().to_msg()
                    message.header.stamp = stamp
                    message.info.resolution = 0.05
                    message.info.width = message.info.height = 2
                    message.info.origin.orientation.w = 1.0
                    message.data = [0, 100, 0, 100]
                    writer.publish(message)
                    sent.write(f"{time.time_ns()} {stamp.sec}.{stamp.nanosec}\n")

                node.create_timer(0.05, send_map)
            elif unit == "planner":
                writer = node.create_publisher(String, PLAN, qos(reliability, "VOLATILE"))
                sequence = itertools.count()
                def record_map(message):
                    stamp = message.header.stamp
                    if not Path(received_file + ".pause").exists():
                        received.write(f"{time.time_ns()} {stamp.sec}.{stamp.nanosec}\n")

                def heartbeat():
                    label = f"{version}/{next(sequence)}"
                    writer.publish(String(data=label))
                    sent.write(f"{time.time_ns()} {label}\n")

                sub = node.create_subscription(OccupancyGrid, MAP, record_map, qos("RELIABLE", durability))
                # Independent heartbeat isolates this route from the map application's behavior.
                node.create_timer(0.05, heartbeat)
            else:
                sub = node.create_subscription(
                    String, PLAN, lambda msg: received.write(f"{time.time_ns()} {msg.data}\n"),
                    qos(reliability, "VOLATILE"))
            if unit != "map":
                ready = Path(received_file + ".ready")
                def check_match():
                    if not ready.exists() and sub.get_publisher_count() > 0:
                        ready.write_text(str(time.time_ns()), encoding="ascii")
                node.create_timer(0.01, check_match)
            try:
                rclpy.spin(node)
            except (ExternalShutdownException, KeyboardInterrupt):
                pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()

def service(node, interface, name, request):
    client = node.create_client(interface, name)
    try:
        if not client.wait_for_service(timeout_sec=10):
            raise RuntimeError(f"service not discovered: {name}")
        future = client.call_async(request)
        rclpy.spin_until_future_complete(node, future, timeout_sec=10)
        if not future.done():
            raise RuntimeError(f"service timed out: {name}")
        return future.result()
    finally:
        node.destroy_client(client)

class Nav2Publisher:
    def __init__(self, work):
        from ament_index_python.packages import get_package_prefix
        # Require the installed stock binary. The Python probe is a separate mode.
        prefix = Path(get_package_prefix("nav2_map_server"))
        self.executable = prefix / "lib/nav2_map_server/map_server"
        if not self.executable.is_file():
            raise RuntimeError("install ros-jazzy-nav2-map-server to use the Nav2 mode")
        self.version = ElementTree.parse(prefix / "share/nav2_map_server/package.xml").findtext("version")
        self.map_path = work / "grid.yaml"
        (work / "grid.pgm").write_bytes(b"P5\n2 2\n255\n" + bytes([254, 0, 254, 0]))
        self.map_path.write_text(
            "image: grid.pgm\nmode: trinary\nresolution: 0.05\norigin: [0.0, 0.0, 0.0]\n"
            "negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n", encoding="utf-8",
        )

    def command(self):
        return [self.executable, "--ros-args", "-r", "__node:=" + make_node_name("map"),
                "-p", f"topic_name:={MAP}", "-p", f"yaml_filename:={self.map_path}"]

    def activate(self, node):
        from lifecycle_msgs.msg import Transition
        from lifecycle_msgs.srv import ChangeState
        name = "/" + make_node_name("map") + "/change_state"
        for transition in (Transition.TRANSITION_CONFIGURE, Transition.TRANSITION_ACTIVATE):
            response = service(node, ChangeState, name, ChangeState.Request(transition=Transition(id=transition)))
            assert response.success, (name, transition)

    def publish_fresh(self, node):
        from nav2_msgs.srv import LoadMap
        name = "/" + make_node_name("map") + "/load_map"
        response = service(node, LoadMap, name, LoadMap.Request(map_url=str(self.map_path)))
        assert response.result == response.RESULT_SUCCESS, (name, response.result)
        assert (response.map.info.width, response.map.info.height) == (2, 2)
        stamp = response.map.header.stamp
        return f"{stamp.sec}.{stamp.nanosec}"

@dataclass
class Actor:
    process: subprocess.Popen
    sent: Path
    received: Path
    native: bool

def rollout(node, work, order, publisher, guard=None):
    work.mkdir()
    active = {}
    launched = {}
    batch = uuid.uuid4().hex
    snapshots, counts = [], []
    config = "four-unit-nav2/v1" if publisher else "four-unit-probe/v1"
    manifest = scope()
    write_new(work / "scope.json", manifest)

    def start(unit, version):
        stem = work / f"{unit}-{version}"
        sent = stem.with_suffix(".sent.txt")
        received = stem.with_suffix(".received.txt")
        native = unit == "map" and version == "new" and publisher is not None
        argv = publisher.command() if native else [
            sys.executable, __file__, "_worker", unit, version, str(sent), str(received),
        ]
        with stem.with_suffix(".log").open("x", encoding="utf-8") as log:
            launched[unit] = time.time_ns()
            process = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT)
        active[unit] = Actor(process, sent, received, native)
        if native:
            publisher.activate(node)

    def observe(index, replaced=None):
        previous = {}
        if replaced:
            previous = {(unit["id"], ep["id"]): ep["gid"]
                        for unit in snapshots[-1]["units"] if unit["id"] == replaced
                        for ep in unit["endpoints"]}
        seen = capture(node, manifest, config, f"{work.name}-S{index}", previous_gids=previous, batch=batch)
        captured = time.time_ns()
        snapshots.append(seen)
        write_new(work / f"state-{index}.json", seen)
        assert all(actor.process.poll() is None for actor in active.values()), "a worker exited before sampling"
        # Observe new sends after graph stabilization, rather than counting historical samples.
        time.sleep(0.25)
        if index == 0:
            # Start each trial only after the initial compatible readers report a DDS match.
            # Measure every later transition with the original fixed delay, including S4.
            expiry = time.monotonic() + 6
            ready_files = {k: Path(str(active[k].received) + ".ready") for k in ("planner", "display", "recorder")}
            while not all(file.exists() for file in ready_files.values()) and time.monotonic() < expiry:
                time.sleep(0.02)
            if not all(file.exists() for file in ready_files.values()):
                raise RuntimeError("initial subscriptions did not match before the startup timeout")
            write_new(work / "startup.json", {k: (int(file.read_text()) - captured)/1e6
                                           for k,file in ready_files.items()})
        if guard is not None:
            return guard.check(index, active, batch, work / f"state-{index}.json", publisher, node)
        before = {name: (count(actor.sent), count(actor.received)) for name, actor in active.items()}
        start_ns = time.time_ns()
        deadline = time.monotonic() + 1.6
        nav2_sends = 0
        if active["map"].native:
            for _ in range(4):
                publisher.publish_fresh(node)
                nav2_sends += 1
                time.sleep(0.10)
        time.sleep(max(0, deadline - time.monotonic()))
        assert all(actor.process.poll() is None for actor in active.values()), "a worker exited during sampling"
        end_ns = time.time_ns()
        if index == 4:
            def events(file):
                return [(int(ts), seq) for line in file.read_text(encoding="utf-8").splitlines()
                        for ts, seq in [line.split()]]
            sends = events(active["planner"].sent)
            incoming = events(active["recorder"].received)
            ready = Path(str(active["recorder"].received) + ".ready")
            launched_at = launched["recorder"]
            def offset(value):
                return (value - launched_at) / 1_000_000 if value else None
            write_new(work / "s4-timing.json", {
                "recorder_launch_ns": str(launched_at), "stable_graph_ms": offset(captured),
                "first_match_ms": offset(int(ready.read_text())) if ready.exists() else None,
                "first_callback_ms": offset(incoming[0][0]) if incoming else None,
                "start_after_launch_ms": offset(start_ns), "duration_ms": (end_ns-start_ns) / 1_000_000,
            })
            write_new(work / "s4-window.json", {
                "schema":"ros2-qos-window/v1", "batch":batch, "stage":4,
                "unit":"recorder", "endpoint":"plan_in",
                "observed_sha256":sha256((work / "state-4.json").read_bytes()).hexdigest(),
                "start_ms":start_ns // 1_000_000, "end_ms":end_ns // 1_000_000,
                "sent":[seq for ts,seq in sends if start_ns <= ts < end_ns],
                "received":[seq for ts,seq in incoming if start_ns <= ts < end_ns],
            })
        delta = {name: (count(actor.sent) - before[name][0], count(actor.received) - before[name][1])
                 for name, actor in active.items()}
        map_sends = nav2_sends if active["map"].native else delta["map"][0]
        assert map_sends >= 3 and delta["planner"][0] >= 10, delta
        observation = {"index": index, "upgraded": replaced, "participants": len(active),
                       "routes": [
                           {"unit": unit, "endpoint": eid, "topic": topic,
                            "sent": sent, "received": delta[unit][1]}
                           for unit, eid, topic, sent in (
                               ("planner", "map_in", MAP, map_sends),
                               ("display", "plan_in", PLAN, delta["planner"][0]),
                               ("recorder", "plan_in", PLAN, delta["planner"][0]),
                           )]}
        counts.append(observation)
        print(f"{work.name} S{index}: {[(row['unit'],row['sent'],row['received']) for row in observation['routes']]}", flush=True)

    try:
        for unit in UNITS:
            start(unit, "old")
        if observe(0) is False:
            return
        for index, unit in enumerate(order, 1):
            stop(active.pop(unit).process)
            start(unit, "new")
            if observe(index, unit) is False:
                return
    finally:
        for actor in active.values():
            stop(actor.process)
    write_new(work / "observed.json", bundle(snapshots))
    write_new(work / "delivery.json", counts)
    return counts

def invoke(cli, command, paths, output, code):
    argv = ["node", str(cli), command, "--json"]
    for key, path in paths.items():
        argv.extend(["--" + key, str(path)])
    result = subprocess.run(argv, capture_output=True, encoding="utf-8", timeout=25)
    if result.returncode != code or result.stderr:
        raise RuntimeError(f"{command}: expected {code}, got {result.returncode}: {result.stderr} {result.stdout[:1500]}")
    report = json.loads(result.stdout)
    assert report["input_sha256"] == {key: sha256(path.read_bytes()).hexdigest() for key, path in paths.items() if key != "stage"}
    write_new(output, report)
    return report

def validate_delivery(report, samples):
    for step, captured in zip(report["steps"], samples, strict=True):
        predicted = {(row["unit"], row["endpoint"]): row["status"] for row in step["required"]}
        for route in captured["routes"]:
            expected = "matched" if route["received"] > 0 else "unavailable"
            assert route["sent"] > 0 and predicted[(route["unit"], route["endpoint"])] == expected, (step, route)

def run(node, cli, work, strategy):
    control = oracle(cli)
    assert len(control) == 16
    write_new(work / "oracle.json", control)
    publisher = Nav2Publisher(work) if strategy == "nav2" else None
    bad_dir = work / "original"
    good_dir = work / "recommended"
    bad_samples = rollout(node, bad_dir, BAD_ORDER, publisher)
    bad_plan = work / "original-plan.json"
    good_plan = work / "recommended-plan.json"
    write_new(bad_plan, {"schema": "ros2-qos-plan/v1", "steps": BAD_ORDER, "required": DEPENDENCIES})
    snapshots = {"old": bad_dir / "state-0.json", "new": bad_dir / "state-4.json"}
    bad_input = dict(snapshots, plan=bad_plan)
    bad = invoke(cli, "check", bad_input, work / "original-report.json", 1)
    assert (bad["first_failure"], bad["first_qos_mismatch"], bad["first_required_loss"]) == (1, 1, 1)
    for index, policy, topic in ((1, "reliability", PLAN), (2, "durability", MAP)):
        failure = [issue for issue in bad["steps"][index]["issues"] if issue["code"] == "qos_incompatible"]
        assert [(row["policy"], row["topic"]) for row in failure] == [(policy, topic)]
    validate_delivery(bad, bad_samples)
    assert invoke(cli, "verify", dict(bad_input, observed=bad_dir / "observed.json"),
                  work / "original-verified.json", 0)["status"] == "match"
    proposal = invoke(cli, "suggest", bad_input, work / "search.json", 0)
    chosen = proposal["recommended_plan"]
    assert chosen["steps"] == ["map", "planner", "display", "recorder"], chosen
    write_new(good_plan, chosen)
    comparison = invoke(cli, "compare", dict(bad_input, against=good_plan), work / "comparison.json", 1)
    assert comparison["preferred"] == "against" and comparison["first_effect_difference"] == 1

    good_samples = rollout(node, good_dir, chosen["steps"], publisher)
    good_input = dict(snapshots, plan=good_plan)
    window = json.loads((good_dir / "s4-window.json").read_bytes())
    timing = json.loads((good_dir / "s4-timing.json").read_bytes())
    criteria = dict(schema="ros2-qos-criteria/v1", batch=window["batch"], unit="recorder",
                    endpoint="plan_in", minimum=10, min_percent=90, max_age_ms=60000)
    write_new(good_dir / "criteria.json", criteria)
    tx, rx = set(window["sent"]), set(window["received"])
    expected = int(len(tx & rx) < 10 or len(tx & rx) * 100 < 90 * len(tx))
    observed = good_dir / "state-4.json"
    decision = invoke(cli, "live", dict(good_input, observed=observed, stage=4, criteria=good_dir / "criteria.json",
                      window=good_dir / "s4-window.json"), work / "live-gate.json", expected)
    assert decision["graph_status"] == "match" and decision["received_unique"] == len(tx & rx)
    print("S4 recorder", len(tx & rx), "/", len(tx), timing, flush=True)
    good = invoke(cli, "check", good_input, work / "recommended-report.json", 0)
    validate_delivery(good, good_samples)
    assert invoke(cli, "verify", dict(good_input, observed=good_dir / "observed.json"),
                  work / "recommended-verified.json", 0)["status"] == "match"
    drift = invoke(cli, "verify", dict(good_input, observed=bad_dir / "observed.json"),
                   work / "order-drift.json", 1)
    assert drift["first_drift"] == 1
    write_new(work / "summary.json", {
        "schema": "ros2-qos-four-unit-validation/v1", "status": "pass",
        "tool": subprocess.check_output(["node", str(cli), "--version"], text=True).strip(),
        "cli_sha256": sha256(cli.read_bytes()).hexdigest(),
        "environment": {"distro": os.environ["ROS_DISTRO"], "rmw": os.environ["RMW_IMPLEMENTATION"],
                        "domain": node.context.get_domain_id()},
        "initial_match_relative_to_stable_graph_ms": {
            label: json.loads((folder / "startup.json").read_bytes())
            for label, folder in (("original", bad_dir), ("recommended", good_dir))},
        "live_gate": dict(criteria=criteria, window=window, report=decision, timing=timing,
                          observed=json.loads(observed.read_bytes())),
        "new_map_publisher": "Nav2 map_server" if publisher else "rclpy probe",
        "nav2_version": publisher.version if publisher else None,
        "package_versions": {p: subprocess.run(
            ["dpkg-query", "-W", "-f=${Version}", p], capture_output=True, text=True).stdout.strip() or "unreported"
            for p in ("ros-jazzy-rclpy", "ros-jazzy-rmw-fastrtps-cpp")}
            if Path("/usr/bin/dpkg-query").is_file() else {},
        "node_version": subprocess.check_output(["node", "--version"], text=True).strip(),
        "units": list(UNITS), "oracle_cases": len(control),
        "original": {"order": BAD_ORDER, "first_failure": bad["first_failure"], "stages": bad_samples},
        "recommended": {"order": chosen["steps"], "first_failure": good["first_failure"], "stages": good_samples},
        "wrong_order_first_drift": drift["first_drift"],
    })

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--domain", type=int, default=86)
    parser.add_argument("--map-publisher", choices=("nav2", "probe"), default="nav2")
    args = parser.parse_args()
    if not 1 <= args.domain <= 232 or os.environ.get("ROS_DISTRO") != "jazzy":
        parser.error("activate ROS 2 Jazzy and choose an isolated domain from 1 to 232")
    args.out.mkdir(parents=True, exist_ok=False)
    os.environ.update(RMW_IMPLEMENTATION="rmw_fastrtps_cpp", ROS_DOMAIN_ID=str(args.domain),
                      ROS_AUTOMATIC_DISCOVERY_RANGE="LOCALHOST")
    rclpy.init(args=[])
    node = rclpy.create_node("rollout_evidence", enable_rosout=False)
    try:
        run(node, args.cli.resolve(), args.out.resolve(), args.map_publisher)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    print("PASS: RMW oracle, four-unit original and recommended rollouts, observed graph verification", flush=True)

if __name__ == "__main__":
    if len(sys.argv) == 6 and sys.argv[1] == "_worker":
        worker(*sys.argv[2:])
    else:
        main()
