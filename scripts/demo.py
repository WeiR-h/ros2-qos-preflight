"""Three offline demonstrations driven by the shipped CLI and saved inputs."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from acceptance import ROOT, example, run_cli
from consumer import fixtures
from order_matrix import check_matrix


def demo(cli, work):
    case = fixtures()
    old, new, original = (case[k] for k in ("before", "after", "original"))
    result = run_cli(cli, work, old, new, original, 1)
    assert result["steps"][0]["status"] == result["steps"][-1]["status"] == "pass"
    print("1. 升级评审 | 起点 S0 和终点 S4 都通过。")
    print(run_cli(cli, work, old, new, original, 1, text="zh").strip())
    matrix = check_matrix(cli, work, run_cli, example)
    print("24 种顺序中有 22 种中途失败。可行的两种顺序为")
    for order in matrix["valid_orders"]:
        print("  " + " → ".join(order))
    proposal = run_cli(cli, work, old, new, original, 0, operation="suggest")["recommended_plan"]
    confirmed = run_cli(cli, work, old, new, proposal, 0)
    assert confirmed["first_required_loss"] is None
    print("推荐 " + " → ".join(proposal["steps"]) + "，五个阶段复验通过。")
    print("2. 备机停用 | 要求两个独立发布单元。")
    before, after, plan = (case[k] for k in ("cameras", "upgraded", "restart"))
    stage = run_cli(cli, work, before, after, plan, 1)["steps"][1]["required"][0]
    assert stage["matched_publishers"] == 2 and stage["confirmed_publisher_units"] == ["camera"]
    print("主机上的两个发布端点只能算一个来源。")
    print(run_cli(cli, work, before, after, plan, 1, text="zh").strip())
    print("3. 现场错序 | 以推荐计划核对第一步实际图。")
    correct = example("four-unit/recommended-observed")["stages"][1]["snapshot"]
    for snapshot, expected, graph in [(correct, 0, "match"), (case["observed"], 1, "drift")]:
        gate = run_cli(cli, work, old, new, proposal, expected, operation="gate",
                       stage=1, extra={"--observed": snapshot})
        assert gate["graph_status"] == graph and gate["planned"]["status"] == "pass"
        print("  " + ("先更新地图服务，符合计划。" if expected == 0 else "先更新显示端，检测到偏离，门禁返回 1。"))
    for suffix in ("", "-repeat"):
        replay_measurements(cli, work, suffix)


def replay_measurements(cli, work, suffix):
    receipt = json.loads((ROOT / f"evidence/nav2-v0.0.12{suffix}.json").read_text(encoding="utf-8"))
    print(("复测 " if suffix else "首轮 ") + receipt["tool"] + " 归档的受控收发计数，本次仅做离线复验。")
    for key in ("original", "recommended"):
        counts = receipt[key]["stages"]
        assert len(counts) == 5
        graph = example("nav2-v0.0.12/" + key + suffix + "-observed")
        plan = example("nav2-v0.0.12/" + key + "-plan")
        a, b = [s["snapshot"] for s in (graph["stages"][0], graph["stages"][-1])]
        replay = run_cli(cli, work, a, b, plan, int(key == "original"))
        for stage, sample in zip(replay["steps"], counts, strict=True):
            truth = {r["unit"]: r["received"] > 0 for r in sample["routes"]}
            assert {r["unit"]: r["status"] == "matched" for r in stage["required"]} == truth
        print(key, " | ".join(f"S{row['index']} " + ", ".join(
            f"{r['unit']} {r['received']}/{r['sent']}" for r in row["routes"]) for row in counts))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to keep assertions enabled.")
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "dist/qos-preflight.js")
    with TemporaryDirectory(prefix="qos-demo-") as tmp:
        demo(parser.parse_args().cli.resolve(), Path(tmp))
