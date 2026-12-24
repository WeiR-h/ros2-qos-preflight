# 现场门禁

`gate` 可以离线复核一份历史图。`live` 还检查当前批次的一条必需订阅在指定窗口内是否有足够的新消息。图匹配和收包达标均需要独立证据。一个订阅达标无法证明其他订阅都可用。

```sh
node dist/qos-preflight.js live --old old.json --new new.json --plan plan.json --stage 4 --observed state-4.json --criteria criteria.json --window window.json --json
```

运行通用采集器时加上批次。例如在激活 Jazzy 的环境中执行以下命令。每轮实验更换批次和输出文件名，旧的离线采集命令仍可省略批次。

```sh
python3 scripts/ros_capture.py --manifest scope.json --config-id four-unit-nav2/v1 --source S0 --batch trial-77 --out state-0.json
```

采集器等到三次连续观测一致后，用同一时刻生成 UTC 时间和毫秒时间。保存后不要改写快照。省略批次、时间过期或与窗口不匹配时，现场检查不会放行。

1. 部署方给本次实验分配唯一批次。采集器在快照中追加 `batch` 和 `captured_ms`，后者是采集完成时的 Unix 毫秒时间。快照保存后计算文件原始字节的 SHA-256。三份文件使用同一可信时钟和批次。
2. 部署方提前指定需要验证的订阅和门槛。下例要求观测不超过 60 秒，至少收到 10 个唯一新序号，且至少覆盖窗口内发出的 90%。
3. 在同一时间窗口的发送和接收日志中提取序号，写入窗口文件。序号须由业务方保证在批次和来源范围内唯一。多发布端可使用“发布实例/序号”作为标签。组件根据声明核对数据，不能证明日志真实。

```json
{"schema":"ros2-qos-criteria/v1","batch":"trial-77","unit":"recorder","endpoint":"plan_in","max_age_ms":60000,"minimum":10,"min_percent":90}
```

窗口格式见下方。时间和摘要仅作示例。每个数组至多 20,000 条字符串。发送、接收分别去重后取交集，重复包以及不属于当前发送集合的标签不能增加有效条数。

```json
{"schema":"ros2-qos-window/v1","batch":"trial-77","stage":4,"unit":"recorder","endpoint":"plan_in","observed_sha256":"替换为实际快照的64位十六进制摘要","start_ms":1798020000000,"end_ms":1798020001600,"sent":["11","12","13"],"received":["11","11","old"]}
```

`graph_status` 是图核对结果，`new_message` 表示是否收到当前窗口内的消息，`delivery_status` 说明交付门槛是否满足。必须满足采集完成 ≤ 窗口开始 < 窗口结束 ≤ 当前时间。过期、批次不符、缺失收发数组等会返回不确定。两个空数组表示观测到静默，未达门槛。总退出码 0 为通过，1 为存在确定失败，2 为缺少有效证据，64 为输入错误。旧归档用离线复验，直接传给 `live` 会因时效被拦截。

## 本机实测与边界

Jazzy / Fast DDS，四个部署单元，地图服务替换为 Nav2 map_server，其余由受控 rclpy 进程构造。规划端定时发送心跳，与地图接收独立。S4 核对的是规划端到记录端的消息，并非 Nav2 导航成功率。首次匹配时间按订阅端每 10 ms 查询一次记录，首次回调可能早于首次查询。图稳定时间是采集器第三次得到相同观测的时刻。

- [起始阶段反例](../evidence/nav2-startup-v0.0.19.json) 中，固定等待 250 ms 后，S0 规划端在采样窗收到 0/32。后续实验要求起始订阅在 6 秒内报告匹配，记录相对图稳定的时间。后续步骤继续采用固定延迟与 1.6 秒窗口。
- [推荐顺序的收发反例](../evidence/nav2-delivery-gap-v0.0.19.json) 中，图预检通过，S1、S2 规划端各收到 0/4，S2 记录端收到 0/27。该轮未通过整轮收发校验，S4 记录端的同窗交集为 32/32。单独的 S4 通过不能替代逐步验证。保留原始计数，未确定这些短窗口中断的原因。
- [完整复测](../evidence/nav2-v0.0.19.json) 同时给出原顺序和建议顺序。只有建议顺序的 S4 记录端使用去重序号和同窗交集，其他位置的计数来自阶段前后日志行数差，不能用来计算精确丢包率。S4 同窗交集为 32/32，按行计数为 33/33，时间边界的差异可见。记录端首次匹配检查约为启动后 773 ms，采集器确认图稳定约为 1516 ms。

在独立的 Linux 测试环境激活 ROS 2 Jazzy，并安装 Nav2 地图服务、rclpy、Node.js 和相关消息包后，运行以下命令。使用空闲域和新目录，测试程序会创建本机测试节点和一张临时测试地图。

```sh
python3 scripts/release_ros_case.py --cli dist/qos-preflight.js --out ./run-one --domain 86 --map-publisher nav2
```

## 一次检查整个阶段

将 live 命令换成 live-set，其他参数不变。两个输入仍分别使用 --criteria 和 --window。下方是单条规则示意，真实计划的每条必需订阅都要填写规则并记录收发序号。完整三订阅构造见 [set_replay.py](../scripts/set_replay.py)。

~~~json
{"schema":"ros2-qos-criteria-set/v1","batch":"trial-77","rules":[{"unit":"planner","endpoint":"map_in","max_age_ms":60000,"minimum":1,"min_percent":90}]}
~~~

~~~json
{"schema":"ros2-qos-window-set/v1","batch":"trial-77","stage":0,"observed_sha256":"替换为实际快照摘要","start_ms":1798020000000,"end_ms":1798020001600,"routes":[{"unit":"planner","endpoint":"map_in","sent":["map-1"],"received":[]}]}
~~~

批次、图摘要、阶段和起止时间由整组共享，采集方负责在同一时钟下取数。缺少一条记录记为未知。明确失败优先于未知，只有全部通过才返回 0。重复、计划外的订阅或缺少规则视为输入错误。MoonBit 调用 live_set 的参数顺序与 live_gate 一致。

## 暂停、复测和继续

recover 沿用 live-set 的输入，但 --window 接收 {"schema":"ros2-qos-recovery/v1","windows":[…]}。数组保存当前步骤的初次观测和最多三次复测，每项都是完整的 window-set。调用方持久保存原始记录，逐次追加并重新提交完整历史。每次复测只重新采样，不重新部署。批次、快照和规则固定，时间窗必须严格有序且不重叠。证据需在整个复测期间有效。快照过期或拓扑变化时停止并重新核查。命令无持久状态，不能防止调用方删改历史或伪造日志。

初次通过可直接继续。首次未通过后，需要连续两次全部达标。失败或缺证据会中断连续次数。只有 action 为 continue 且退出码为 0 才能执行下一步。recheck 继续采样，review 保持暂停转人工核查。1 表示本次有明确故障，2 包括证据不足和恢复尚未确认。64 表示输入错误，停止执行。

在独立 Linux 环境激活 ROS 2 Jazzy / Fast DDS，安装 Nav2 地图服务与 Node.js，确保本机域 86 空闲。运行以下命令。

~~~sh
python3 scripts/guarded_case.py --cli dist/qos-preflight.js --out ./fresh-guard
~~~

[现场记录](../evidence/guarded-v0.0.23.json)覆盖四组试验。地图升级后使用真实 Nav2 map_server，规划、显示、记录端为受控进程。规划端以地图消息时间戳匹配加载响应，心跳使用发布实例和序号。每个窗口至少收到两个唯一标识，覆盖率至少 80%。受控失收通过让规划端应用忽略地图输入实现，缺证据通过省略该订阅记录实现。结果不能推断 DDS 丢包率或整机导航成功率。

- 无注入组 S2 首轮地图只匹配 2/4，之后连续两轮 4/4 通过，未确定最初失收原因。
- 恢复组 S1 收到 0/4、4/4、4/4。S4 记录端还出现 0/23、13/23、22/22、23/23，第三次复测后才放行。
- 持续失收和缺证据组均停在 S1，未部署 S2。

运行 python scripts/guarded_replay.py 可在发行包中复验。脚本先验证原始快照摘要，再在内存中平移时间到当前时钟，重算摘要并用编译后的 CLI 核对收发计数与最终动作。离线复验结果只用于回归测试。
