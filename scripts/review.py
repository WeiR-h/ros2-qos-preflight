"""Offline, version-bound reviewer walkthrough. No ROS, network or deployment."""
import argparse
from contextlib import redirect_stdout
import hashlib
from html import escape
import io
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time

from acceptance import ROOT, run_cli, example
from benchmark import coupled
from bridge_replay import check_bridge
from guarded_replay import replay
from effect import check_comparison
from nav_check import check_planner
from wave_case import check_wave
import award_review


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def review(cli):
    start = time.monotonic()
    version = re.search(r'^version = "([^"]+)"', (ROOT / "moon.mod").read_text(encoding="utf-8"), re.M)[1]
    assert subprocess.check_output(["node", cli, "--version"], text=True).strip() == "ros2-qos-preflight " + version
    receipt = ROOT / "evidence/release.json"
    if receipt.exists():
        release = json.loads(receipt.read_bytes())
        assert release["version"] == "v" + version and release["cli_sha256"] == digest(cli)
        for filename, expected in release["review_inputs"].items():
            assert digest(ROOT / filename) == expected, filename
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        old, new, bad = [example("four-unit/" + x) for x in ("old", "new", "original-plan")]
        award = award_review.summary(cli, work)
        failure = run_cli(cli, work, old, new, bad, 1)
        assert failure["first_required_loss"] == 1
        plan = run_cli(cli, work, old, new, bad, 0, operation="suggest")["recommended_plan"]
        assert plan["steps"] == example("four-unit/recommended-plan")["steps"]
        run_cli(cli, work, old, new, plan, 0)
        fan = run_cli(cli, work, *coupled(10), 0, operation="suggest")
        metrics = fan["metrics"]
        assert len(fan["replayed"]["steps"]) == 11 and metrics["replay_pair_checks"] == 99
        limit = run_cli(cli, work, *coupled(11), 2, operation="suggest")
        assert limit["reason"] == "unit_limit" and limit["recommended_plan"] is None
    with redirect_stdout(io.StringIO()):
        counts = replay(cli)
        bridge = check_bridge(cli)
        planner = check_planner(cli)
        comparison = check_comparison(cli)
        wave = check_wave(cli)
    inputs = ["guarded-v0.0.23.json", "bridge-v0.0.24.json", "search-v0.0.25.json",
              "planner-v0.0.29.json", "matrix-v0.0.30.json", "comparison-v0.0.30.json",
              "wave-v0.0.31.json","transition-v0.0.35.json","host-v0.0.36.json",
              "public-host-v0.0.36.json",f"matrix-v{version}.json"]
    files = [ROOT / "evidence" / name for name in inputs]
    archive = json.loads(files[0].read_bytes())
    baseline, current = [row for row in json.loads(files[2].read_bytes())["rows"] if row["units"] == 10]
    assert current["metrics"] == metrics
    cases = archive["cases"]
    for scenario in ("missing", "gap"):
        assert len(cases[scenario][-1]["decisions"]) == 4
    s1 = cases["recover"][1]["decisions"]
    assert [d["action"] for d in s1] == ["recheck", "recheck", "continue"]
    assert [unit for unit, _, _ in s1[0]["counts"]] == ["display", "planner", "recorder"]
    assert [d["counts"][1][1:] for d in s1] == [[0, 4], [4, 4], [4, 4]]
    return dict(schema="ros2-qos-review/v1", mode="offline", version=version, cli_sha256=digest(cli),
                archive_cli_verified=receipt.exists(), evidence_sha256={p.name: digest(p) for p in files},
                original=bad["steps"], first_required_loss=failure["first_required_loss"],
                recommended=plan["steps"], nav2=counts, s1=s1, planner=planner, comparison=comparison,
                ros2cli=wave,transition=award,
                outcomes={name: dict(last_stage=steps[-1]["stage"], action=steps[-1]["decisions"][-1]["action"],
                                    attempts=len(steps[1]["decisions"])) for name, steps in cases.items()},
                native=bridge, search=metrics, baseline=baseline["metrics"], above_limit=limit["reason"],
                elapsed_seconds=round(time.monotonic()-start, 3))


def route_figure():
    a,b,_ = json.loads((ROOT/"evidence/planner-v0.0.29.json").read_bytes())
    def points(row):
        return " ".join(f"{x:.3f},{60-y:.3f}" for x,y in row["path"])
    return f'''<svg viewBox="0 0 80 54" role="img" aria-label="地图 B 上的旧直线穿墙，新路径从上方绕行"
      style="width:100%;max-height:310px;background:#f3f6f6;border-radius:6px">
      <rect x="38" y="20" width="4" height="34" fill="#30485a"/>
      <polyline fill="none" stroke="#c34b2a" stroke-width=".65" stroke-dasharray="1.3 1" points="{points(a)}"/>
      <polyline fill="none" stroke="#007c69" stroke-width=".8" points="{points(b)}"/>
      <g font-size="3" fill="#142c37"><text x="7" y="46">起点</text><text x="66" y="46">终点</text>
      <text x="31" y="9">新图可通行侧门</text></g></svg>'''


def render(data):
    assert data["outcomes"]["gap"] == data["outcomes"]["missing"] == {
        "last_stage": 1, "action": "review", "attempts": 4}
    rows = []
    for index, d in enumerate(data["s1"]):
        cells = "".join(f"<td>{a}/{b}</td>" for _, a, b in d["counts"])
        label = "首次检查" if not index else f"复测 {index}"
        status = "允许进入 S2" if d["action"] == "continue" else "暂停，继续复测"
        rows.append(f"<tr><th>{label}</th>{cells}<td>{status}</td></tr>")
    metrics = data["search"]
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ROS 2 滚动升级复验 · v{escape(data['version'])}</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#edf3f2;color:#142c37;font:16px/1.6 system-ui,'Microsoft YaHei',sans-serif}}
main{{margin:3vh auto;max-width:900px;background:white;padding:clamp(18px,4vw,52px);border-top:6px solid #08746a}}
h1,h2{{line-height:1.3}}h1{{font-size:clamp(25px,4vw,39px);margin:.4em 0}}h2{{font-size:20px;margin:1.5em 0 .4em}}
header,b{{color:#00675c}}header{{font-size:14px;font-weight:bold;letter-spacing:.04em}}
p{{margin:8px 0}}section{{overflow:auto}}table{{width:100%;text-align:left;white-space:nowrap;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{padding:10px;border-bottom:1px solid #d5e0df}}thead{{background:#f0f6f5}}tbody tr:first-child td:nth-child(3){{color:#ac372a;font-weight:bold}}
tbody tr:last-child{{background:#e2f5ec;color:#045a48}}small{{display:block;margin-top:22px;color:#526775;overflow-wrap:anywhere}}
code{{font-size:.92em;overflow-wrap:anywhere}}@media print{{main{{margin:0;padding:10px}}body{{background:white}}}}
</style><main><header>ROS 2 &nbsp; / &nbsp; MOONBIT &nbsp; · &nbsp; v{escape(data['version'])} &nbsp; · &nbsp; 离线复验</header>
{award_review.render(data['transition'])}
<p>绿色实线是 Nav2 在地图 B 上规划的绕行路径。红色虚线来自旧地图 A，继续沿用会穿过新障碍。两条线取自真实软件规划，旧路径复用为受控注入。</p>
{route_figure()}
<h2>如何复核规划路径</h2>
<p>对 40 组必须暂停的构造场景，按通信量判断会放行 {data['comparison']['delivery']['false_continue']} 组，启用地图与路径检查后放行 {data['comparison']['path']['false_continue']} 组。20 组合格，另 20 组证据不足，单独统计。</p>
<p>本页重算 8 个代表用例和 3 个成本示例，核对其他归档输入。完整复算旧版配对实验可运行 <code>python scripts/effect.py</code>。结果限于给定的实验分布。</p>
<h2>另一个场景　发布端和订阅端应该先改谁？</h2>
<p>用 ROS 2 命令行收发字符串，将两端从可靠传输切换到尽力传输。下表是同一窗口内两端的日志条数，按接收 / 发送排列。</p>
<section><table><thead><tr><th>顺序</th><th>初始</th><th>中间阶段</th><th>完成</th></tr></thead>
<tbody>{''.join('<tr><th>'+name+'</th>'+''.join(f'<td>{r}/{s}</td>' for r,s in row)+'</tr>' for name,row in zip(['先发布端','先订阅端'],data['ros2cli']['counts']))}</tbody></table></section>
<p>MoonBit 推荐先改订阅端。独立调用示例见 <code>python scripts/consumer.py --wave-only</code>，需要 MoonBit 工具链与网络。</p>
<h2>四节点场景　怎样确认地图供应已经恢复？</h2>
<p>这里使用地图服务、规划、显示、记录四个节点。原顺序在 S{data['first_required_loss']} 失去必需来源。重新搜索后，以下顺序通过通信图预检。</p>
<p><b>{escape(" → ".join(data['recommended']))}</b></p>
<p><b>S1　更换地图服务后，连续两次复测通过才恢复升级</b></p>
<p>每格表示同一时间窗内收到的唯一消息数与发送数。规划端受控忽略第一次输入，此后连续两次全部达标才放行。</p>
<section><table><thead><tr><th>观测</th><th>显示心跳</th><th>规划地图</th><th>记录心跳</th><th>决策</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></section>
<p>持续失收和证据缺失两组均用完 3 次复测，停在 S1，未执行 S2。</p>
<h2>复验范围</h2>
<p><b>现场归档</b>　Jazzy / Fast DDS，真实 Nav2 map_server 和三个受控进程。重算 {data['nav2']['cases']} 组、{data['nav2']['stages']} 个阶段、{data['nav2']['windows']} 个观测窗口。结果只描述这些链路。</p>
<p><b>原生发现</b>　MoonBit 与 rclpy 的 {data['native']['endpoints']} 次端点对比一致。三个阶段的结果为通过、失败、通过。</p>
<p><b>搜索</b>　十单元合成图的搜索比较次数从 v0.0.20 的 {data['baseline']['pair_checks']} 次降至 {metrics['pair_checks']} 次。另做 {metrics['replay_pair_checks']} 次全量回放比较。十一单元单组超过上限，无推荐。</p>
<small>本次离线复验用时 {data['elapsed_seconds']} 秒。未连接机器人，不用于现场放行。<br>CLI SHA-256　{data['cli_sha256']}</small></main></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "dist/qos-preflight.js")
    parser.add_argument("--json", action="store_true", help="one JSON document on stdout")
    parser.add_argument("--html", type=Path, help="write a standalone report to a new file")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    result = review(args.cli.resolve())
    if args.html:
        with args.html.open("x", encoding="utf-8") as output:
            output.write(render(result))
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("ROS 2 QoS · 离线复验 v" + result["version"])
        m = result["transition"]["matrix"]
        print("合成迁移任务 48 个，仅重排可完成",m["before"],"个，允许临时接替后",m["solved"],"个")
        print("按收发、地图、路径逐项增加检查的错误放行", [m["scores"][k]["false_continue"] for k in ("transport","map","path")])
        print("Nav2 直行、绕行、无路的路径点数",result["planner"]["points"])
        print("80 组归档，抽查 8 组。40 组应暂停任务的错误放行",result["comparison"]["delivery"]["false_continue"],"→",result["comparison"]["path"]["false_continue"])
        print("ROS 2 命令行示例推荐顺序"," → ".join(result["ros2cli"]["order"]))
        print("原顺序 S1 失去必需来源。建议顺序", " → ".join(result["recommended"]))
        for i, d in enumerate(result["s1"]):
            print("S1", i, "  ".join(f"{unit} {a}/{b}" for unit, a, b in d["counts"]), d["action"])
        counts = result["nav2"]
        print(f"持续失收、缺少证据均停在 S1。已复验 {counts['cases']} 组、{counts['stages']} 阶段、{counts['windows']} 个窗口。")
        print("MoonBit 与 rclpy 六次端点对照一致。三阶段通过、失败、通过。")
        print("十单元合成图搜索比较次数", result["baseline"]["pair_checks"], "→", result["search"]["pair_checks"])
        print("全量回放比较", result["search"]["replay_pair_checks"], "次。超出单组上限时不给建议。")
        print("离线用时", result["elapsed_seconds"], "秒。未连接现场节点。")
