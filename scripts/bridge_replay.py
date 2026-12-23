"""Compare an actual SEDP discovery with rclpy on the same two local endpoints."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import copy
import json
from acceptance import ROOT, run_cli


def convert(record, template):
    # The caller supplies the deployment names and ROS node names.
    if record["topic"] != "rt/preflight_probe" or record["message_type"] != "std_msgs::msg::dds_::String_":
        raise ValueError("this mapping is limited to the String probe")
    seconds, fraction = record["seconds"], record["fraction"]
    ns = None
    if seconds is not None and fraction is not None:
        if seconds == 0x7fffffff and fraction == 0xffffffff:
            ns = "default"
        elif seconds >= 0:
            ns = str(seconds * 10**9 + (fraction * 10**9 + 2**31) // 2**32)
    hashes = record["type_hash"]
    return dict(id=template["id"], node=template["node"], direction=record["direction"],
                gid=record["gid"], topic=record["topic"][2:], message_type="std_msgs/msg/String",
                type_hash=hashes[0] if hashes else None, deadline_ns=ns,
                durability={0: "VOLATILE", 1: "TRANSIENT_LOCAL"}.get(record["durability"]),
                reliability={1: "BEST_EFFORT", 2: "RELIABLE"}.get(record["reliability"]))


def check_bridge(cli, record=None):
    if record is None:
        record = json.loads((ROOT / "evidence/bridge-v0.0.17.json").read_bytes())
    stages = record["stages"]
    assert len(stages) == 3
    graphs = []
    reference = [stage["rclpy"] for stage in stages]
    for stage in stages:
        raw = stage["sedp"]
        assert len(raw) == 2
        snapshot = copy.deepcopy(stage["rclpy"])
        snapshot["source"] = "ros2-mbt-" + snapshot["source"]
        for unit in snapshot["units"]:
            target, = unit["endpoints"]
            port, = [r for r in raw if r["direction"] == target["direction"]]
            converted = convert(port, target)
            assert converted == target, (converted, target)
            unit["endpoints"] = [converted]
        graphs.append(snapshot)
    plan = {"schema": "ros2-qos-plan/v1", "steps": ["rx","tx"],
            "required": [{"unit": "rx", "endpoint": "data"}]}
    with TemporaryDirectory() as tmp:
        for samples in (reference, graphs):
            result = run_cli(cli, Path(tmp), samples[0], samples[2], plan, 1)
            assert result["first_required_loss"] == 1
            for i, snap in enumerate(samples):
                check = run_cli(cli, Path(tmp), samples[0], samples[2], plan, int(i == 1),
                                operation="gate", stage=i, extra={"--observed": snap})
                assert check["graph_status"] == "match"
        missing = copy.deepcopy(graphs[0])
        missing["units"][0]["endpoints"][0] = convert(dict(next(r for r in stages[0]["sedp"] if r["direction"] == "publisher"), reliability=None),
                                                        missing["units"][0]["endpoints"][0])
        run_cli(cli, Path(tmp), graphs[0], graphs[2], plan, 2, operation="gate", stage=0,
                extra={"--observed": missing})
    print("PASS ros2-mbt and rclpy: 6 endpoint comparisons, pass/fail/pass")
    return {"endpoints": 6, "statuses": ["pass", "fail", "pass"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "dist/qos-preflight.js")
    check_bridge(parser.parse_args().cli.resolve())
