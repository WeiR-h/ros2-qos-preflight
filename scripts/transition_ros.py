"""Local Jazzy / Fast DDS experiment. Each attempt starts a new ROS process."""
import argparse
import json
from pathlib import Path
import random
import subprocess
import sys
import time
import traceback
import uuid

ROOT = Path(__file__).resolve().parents[1]
TOPIC = "/demo/scan"
SEED = 260035


def worker(steps, wrong, output, approve=None):
    import rclpy
    from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy
    from std_msgs.msg import String
    from ros_capture import discovered, environment
    rclpy.init()
    clock = time.monotonic_ns
    base = clock()
    def ms():
        return (clock()-base)//1000000
    nodes, writers, epochs = {}, {}, {}
    events = []
    observed = rclpy.create_node("transition_observer")
    record = dict(environment=environment(observed, "transition-v1"), stages=[], events=events,
                  id=uuid.uuid4().hex)
    def receive(msg):
        events.append([ms(), msg.data.partition("@")[0], msg.data])
    def start(unit, reliable, transient):
        node = rclpy.create_node(unit)
        nodes[unit] = node
        qos = QoSProfile(depth=16, reliability=(ReliabilityPolicy.RELIABLE if reliable
                           else ReliabilityPolicy.BEST_EFFORT), durability=(
                           DurabilityPolicy.TRANSIENT_LOCAL if transient else DurabilityPolicy.VOLATILE))
        if unit == "consumer":
            node.create_subscription(String, TOPIC, receive, qos)
        else:
            writers[unit] = node.create_publisher(String, TOPIC, qos)
            epochs[unit] = epochs.get(unit, 0)+1
    def stop(unit):
        writers.pop(unit, None)
        nodes.pop(unit).destroy_node()
    def spin(seconds):
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            rclpy.spin_once(nodes["consumer"], timeout_sec=0.003)
    try:
        start("camera", True, False)
        start("consumer", True, False)
        for i, action in enumerate([None]+steps):
            begin = ms()
            if action:
                unit = action["unit"]
                if unit == "relay" and wrong:
                    unit = "rogue"
                if action["kind"] == "activate":
                    start(unit, True, True)
                elif action["kind"] == "withdraw":
                    stop(unit)
                else:
                    stop(unit)
                    start(unit, False, True)
            deadline = time.monotonic()+4
            while True:
                endpoints = discovered(observed,TOPIC,"publisher")+discovered(observed,TOPIC,"subscription")
                if len(endpoints) == len(nodes) and {e["node"][1:] for e in endpoints} == set(nodes):
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError("endpoint discovery")
                spin(.02)
            spin(.06)
            gids = {e["node"][1:]:e["gid"] for e in endpoints}
            stamp = time.time_ns()//1000000
            stage = dict(action=action, begin=begin, start_ms=stamp, start=ms(),
                         endpoints=endpoints, sent=[], epochs=dict(epochs))
            record["stages"].append(stage)
            for seq in range(6):
                for name, writer in writers.items():
                    gid = gids[name]
                    value = f"{gid}@{epochs[name]}@{i}@{stamp}@{seq}"
                    writer.publish(String(data=value))
                    stage["sent"].append([ms(),gid,value])
                spin(.024)
            spin(.04)
            stage.update(end=ms(),end_ms=time.time_ns()//1000000)
            output.write_text(json.dumps(record))
            if approve:
                approve(record, i)
    except Exception:
        record["error"] = traceback.format_exc()
        raise
    finally:
        output.write_text(json.dumps(record))
        for name in list(nodes):
            stop(name)
        observed.destroy_node()
        rclpy.shutdown()


def collect(cli, target, repetitions, seed):
    from transition_case import crossover
    from acceptance import run_cli
    from tempfile import TemporaryDirectory
    old,new,plan,options = crossover()
    with TemporaryDirectory() as tmp:
        report = run_cli(cli,Path(tmp),old,new,plan,0,operation="transition",extra={"--options":options})
        orders = {"writer":[dict(kind="replace",unit=u) for u in ("camera","consumer")],
                  "reader":[dict(kind="replace",unit=u) for u in ("consumer","camera")],
                  "bridge":report["steps"],"wrong":report["steps"]}
        cases = list(orders)*repetitions
        random.Random(seed).shuffle(cases)
        data = dict(seed=seed, tool=report["tool_version"], orders=orders, attempts=[])
        if target.exists():
            raise FileExistsError(target)
        for i, case in enumerate(cases):
            output = Path(tmp)/f"{i}.json"
            try:
                run = subprocess.run([sys.executable, __file__, "--worker",json.dumps(orders[case]),
                                      "--out",str(output)]+(["--wrong"] if case=="wrong" else []),
                                      capture_output=True, timeout=24)
                item = json.loads(output.read_bytes()) if output.exists() else {}
                if run.returncode:
                    item["error"] = run.stderr.decode(errors="replace")[-1800:]
            except Exception:
                item = dict(error=traceback.format_exc())
            data["attempts"].append(dict(item, case=case))
            target.write_text(json.dumps(data, separators=(",",":"))+"\n")
            print(i,case,item.get("error",len(item.get("events",[]))),flush=True)
        if any("error" in r for r in data["attempts"]):
            raise RuntimeError("attempt failed; raw data retained")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT/"dist/qos-preflight.js")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--worker")
    parser.add_argument("--wrong", action="store_true")
    parser.add_argument("--repeat",type=int,default=10)
    parser.add_argument("--seed",type=int,default=SEED)
    args=parser.parse_args()
    if args.worker:
        worker(json.loads(args.worker),args.wrong,args.out)
    else:
        collect(args.cli.resolve(),args.out,args.repeat,args.seed)
