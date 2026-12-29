"""Generate the interactive, script-free review from actual CLI output."""
import json

from acceptance import run_cli, ROOT
from award_matrix import check_report
from transition_case import alternating, crossover


def summary(cli, work):
    matrix=check_report()
    def solve(case):
        old,new,plan,options=case
        result=run_cli(cli,work,old,new,plan,0,operation="transition",extra={"--options":options})
        assert result["optimal"]
        return {k:result[k] for k in ("steps","cost","states")}
    options=[solve(alternating()),solve(alternating(1)),solve(alternating(1,True))]
    assert [(r["cost"]["extra"],r["cost"]["peak"],r["cost"]["residence"]) for r in options]==[
        (4,2,12),(6,1,9),(4,1,8)]
    handoff=json.loads((ROOT/"evidence/transition-v0.0.35.json").read_bytes())
    host=json.loads((ROOT/"evidence/host-v0.0.36.json").read_bytes())
    rows=[]
    for name in ("writer","reader","wrong","bridge"):
        group=[r for r in handoff["attempts"] if r["case"]==name]
        assert len(group)==10
        sources=[]
        for r in group:
            assert not r.get("error") and len(r["stages"])==len(handoff["orders"][name])+1
            s=r["stages"][2 if name in ("bridge","wrong") else 1]
            tx={id for _,_,id in s["sent"]}
            rx={id for at,_,id in r["events"] if s["start"]<=at<=s["end"]}
            sources.append(len(tx & rx))
        rows.append(sum(sources))
    assert rows==[0,0,60,60]
    assert host["rollout"]["decisions"]==[0]*5 and [r["decision"] for r in host["nav"]]==[0,0,1]*2
    from acceptance import example
    old, new, plan, allowed, trace = [example("history/"+name) for name in ("old","new","plan","options","history")]
    def history(stages, code):
        return run_cli(cli, work, old, new, plan, code, operation="audit-history",
                       extra={"--options":allowed,"--history":dict(trace, stages=stages)})
    full = history(trace["stages"], 0)
    partial = history(trace["stages"][:-1], 2)
    assert full["audited_stages"] == 5 and full["offline_only"]
    assert partial["first_problem"] == 4 and partial["reason"] == "missing_stage"
    coverage = full["coverage"]
    assert coverage["between_windows_ms"] == 309
    return dict(matrix=matrix, choices=options, critical=rows, cross=solve(crossover()),
                history=dict(coverage=coverage, verified=full["audited_stages"], missing=partial["first_problem"]))


def render(data):
    history_span = data["history"]["coverage"]
    choices=data["choices"]
    notes=["X 的备用源保持在线，Y 的检修期间同时启用第二个源。",
           "上限只有一个。先撤下 X 的备用源，等 Y 检修结束，再用另一个 X 源。",
           "两次 X 检修可以相邻。一次接替即可覆盖两次检修。"]
    tabs=["固定顺序 · 上限 2","固定顺序 · 上限 1","允许重排 · 上限 1"]
    switches=[]
    panels=[]
    names=dict(left="X 左",right="X 右",middle="Y",monitor="监控",
               tx1="X 备一",tx2="X 备二",ty="Y 备用")
    verbs=dict(activate="上线",withdraw="撤场",replace="更新",stop="停止",start="启动")
    for i, row in enumerate(choices):
        active=0
        steps=[]
        for step in row["steps"]:
            kind=step["kind"]
            active+=int(kind=="activate")-int(kind=="withdraw")
            role=' class="temp"' if kind in ("activate","withdraw") else ""
            steps.append(f'<li{role}>{names[step["unit"]]} · {verbs[kind]}<small>临时源 {active}</small></li>')
        assert active==0
        cost=row["cost"]
        checked=" checked" if i==0 else ""
        switches.append(f'<input type="radio" name="case" id="c{i}"{checked}><label for="c{i}">{tabs[i]}</label>')
        panels.append(f'<article class="p{i}"><div class="numbers"><b>新增 {cost["extra"]} 次</b>'
                      f'<span>峰值 {cost["peak"]} 个</span><span>累计 {cost["residence"]} 源·阶段</span></div>'
                      f'<p>{notes[i]}</p><ol>{"".join(steps)}</ol></article>')
    matrix=data["matrix"]
    rows=[]
    for key,name in (("transport","只查收发"),("map","再核对地图"),("path","再检查路径")):
        s=matrix["scores"][key]
        rows.append(f'<tr><th>{name}</th><td>{s["false_continue"]} / 40</td><td>{s["false_hold"]} / 20</td><td>{s["unknown"]} / 80</td></tr>')
    latency=matrix["latency"]["all"]
    return f"""
<style>
fieldset{{border:0;margin:12px 0;padding:0;min-width:0}}
fieldset input{{position:absolute;opacity:0}}
fieldset label{{display:inline-block;margin:3px 4px 3px 0;padding:7px 10px;border:1px solid #9bb5b4;border-radius:5px;cursor:pointer;font-size:14px}}
fieldset input:checked+label{{background:#075a55;color:white;border-color:#075a55}}
fieldset input:focus-visible+label{{outline:3px solid #d47828;outline-offset:2px}}
fieldset article{{display:none}}#c0:checked~.p0,#c1:checked~.p1,#c2:checked~.p2{{display:block}}
.numbers{{display:flex;flex-wrap:wrap;gap:8px 25px;align-items:baseline;margin:16px 0 6px;font-variant-numeric:tabular-nums}}
.numbers b{{font-size:24px}}article ol{{list-style:none;counter-reset:step;display:grid;grid-template-columns:repeat(auto-fit,minmax(116px,1fr));gap:6px;padding:0}}
article li{{padding:8px;background:#eff3f5;border-radius:4px;font-size:14px}}
article li:before{{display:block;counter-increment:step;content:counter(step,decimal-leading-zero);font-size:11px;color:#516677}}
article .temp{{background:#d7f2eb;color:#074e49}}article small{{margin:0;font-size:11px}}
@media print{{fieldset label{{display:none}}fieldset article{{display:block;break-inside:avoid}}}}
</style>
<h1>两种顺序都会断供，怎样完成升级？</h1>
<p>原来两端都要求可靠传输，升级后都要求保存历史消息。先换发布端不够可靠，先换订阅端又读不到历史消息。允许独立发布端临时接替时，MoonBit 找到只增加两步的过渡方案。</p>
<p><b>备用源上线 → 更新原发布端 → 更新订阅端 → 备用源撤场</b></p>
<h2>真实 ROS 2 节点 · 每组 10 次独立启动</h2>
<section><table><thead><tr><th>方案</th><th>交叉阶段接收</th><th>整套检查通过</th></tr></thead>
<tbody><tr><th>先改发布端</th><td>0 / 60</td><td>0 / 10</td></tr>
<tr><th>先改订阅端</th><td>0 / 60</td><td>0 / 10</td></tr>
<tr><th>错误节点接替</th><td>60 / 60</td><td>0 / 10</td></tr>
<tr><th>许可节点接替</th><td>60 / 60</td><td>10 / 10</td></tr></tbody></table></section>
<p>错误节点也能把消息送到。核对实际发布者后，10 次全部暂停。数据来自 Jazzy / Fast DDS 稳定窗口，不代表切换瞬间零丢包。完整复算可运行 <code>python scripts/handoff_check.py dist/qos-preflight.js</code>。</p>
<h2>切换约束，比较三套最低代价方案</h2>
<p>合成检修任务要求 X 两路、Y 一路持续供数。每次上线或撤场算一次额外操作。先满足硬约束，再依次降低额外操作、峰值与累计驻留。下方三个结果均由发行包离线计算。</p>
<fieldset><legend>检修顺序与临时源并发上限</legend>{''.join(switches)}{''.join(panels)}</fieldset>
<p>同一批 48 个合成任务中，只重排原动作可完成 {matrix["before"]} 个，允许临时接替后可完成 {matrix["solved"]} 个。所有结果均与小规模独立枚举相符。JS 进程内规划中位数 {latency["median_ms"]:.3f} ms，P95 为 {latency["p95_ms"]:.3f} ms，不含节点启动与部署。</p>
<h2>临时发布端最后撤掉了吗？</h2>
<p>从同一次 ROS 2 软件实验取两份记录。完整记录的五个阶段都通过了核对。去掉最后一个窗口，前四个阶段仍然正常，但缺少 S4 撤场证明，结果变为证据不足。</p>
<p>五个观测窗口合计覆盖 {history_span["observed_ms"]} ms。窗口之间有 {history_span["between_windows_ms"]} ms 没有观测，最长间隔 {history_span["largest_gap_ms"]} ms。窗口内的结果无法证明切换瞬间没有丢包。</p>
<h2>同一批 80 组输入，逐项增加验证</h2>
<section><table><thead><tr><th>使用的检查</th><th>错误放行</th><th>确定误拦</th><th>未知</th></tr></thead><tbody>{''.join(rows)}</tbody></table></section>
<p>80 组由 8 类情形各重复 10 次组成。JS、Native、Wasm-GC 对这批输入与上面的 48 个任务逐例一致。运行 <code>python scripts/award_matrix.py</code> 可用 MoonBit 工具链复核。</p>
<h2>地图已送达，升级可以继续吗？</h2>"""
