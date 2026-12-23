"""Short offline walkthrough, using the CLI distributed in the release archive."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from acceptance import ROOT, run_cli
from benchmark import scenario


def demonstrate(cli):
    with TemporaryDirectory(prefix="qos-review-") as directory:
        work = Path(directory)
        doc = json.loads((ROOT / "evidence/deadline-v0.0.16.json").read_bytes())
        stages = next(row["stages"] for row in doc["runs"] if row["order"][0] == "rx")
        old, _, new = [stage["snapshot"] for stage in stages]
        plan = {"schema":"ros2-qos-plan/v1", "steps":["rx","tx"], "required":[{"unit":"rx","endpoint":"data"}]}
        bad = run_cli(cli,work,old,new,plan,1)
        assert bad["first_required_loss"] == 1
        fixed = run_cli(cli,work,old,new,plan,0,operation="suggest")["recommended_plan"]
        assert fixed["steps"] == ["tx","rx"]
        print("1. 时限从 100 ms 收紧到 20 ms。先改订阅端，S1 失去数据源。建议先改发布端。")
        print(f"   本次用 CLI 重算，现场归档中 S1 收到 {stages[1]['received']}/{stages[1]['sent']}。")
        gap = json.loads((ROOT / "evidence/nav2-delivery-gap-v0.0.19.json").read_bytes())
        snapshots = [stage["snapshot"] for stage in gap["observed"]["stages"]]
        gate = run_cli(cli,work,snapshots[0],snapshots[-1],gap["plan"],0,
                       operation="gate",stage=2,extra={"--observed":snapshots[2]})
        assert gate["graph_status"] == "match"
        route, = [r for r in gap["observations"][2]["routes"] if r["unit"] == "recorder"]
        assert route["received"] == 0 and route["sent"] > 0
        print(f"2. Nav2 反例。推荐顺序 S2 图匹配，记录端却收到 0/{route['sent']}。现场放行还需检查新消息。")
        old, new, order = scenario(20, True)
        result = run_cli(cli,work,old,new,order,0,operation="suggest")
        proof = run_cli(cli,work,old,new,result["recommended_plan"],0)
        metrics = result["metrics"]
        assert len(proof["steps"]) == 21 and metrics["skipped_independent_units"] == 16
        print(f"3. 20 单元模拟。搜索 {metrics['states_evaluated']} 个状态，检查 {metrics['pair_checks']} 对端点。")
        print(f"   合并后重新验证 {len(proof['steps'])} 个阶段，共 {metrics['replay_pair_checks']} 次端点比较，全部通过。")
        print("以上均为离线复验，未连接现场 ROS 节点。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli",type=Path,default=ROOT/"dist/qos-preflight.js")
    demonstrate(parser.parse_args().cli.resolve())
