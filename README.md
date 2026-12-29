# ROS 2 滚动升级 QoS 预检

当 ROS 2 两端先升级谁都会断供时，用 MoonBit 算出最少还需哪些临时操作。部署时核对实际来源、收发和可选的 Nav2 规划结果。

[下载最新版](https://github.com/WeiR-h/ros2-qos-preflight/releases/latest) · [Mooncakes](https://mooncakes.io/docs/WeiR-h/ros2-qos-preflight) · [版本记录](CHANGELOG.md) · [评审复验](docs/review.md) · [十二月申报说明](docs/december-application.md)

**[下载可交互离线报告](https://github.com/WeiR-h/ros2-qos-preflight/releases/download/v0.0.39/Ros2QosPreflight-v0.0.39-review.html)**　打开 HTML 即可切换并发上限和检修次序。要重新计算，解压发行包并运行 python scripts/review.py --html review.html。

| 证据 | 结果 | 复核方法 |
| --- | --- | --- |
| 40 次独立启动 ROS 2 软件进程 | 两种原顺序均断供。许可接替 10/10 通过，错误节点接替 0/10 通过 | [原始交付与撤场](docs/handoff.md) |
| 48 个独立枚举的合成迁移 | 只重排能完成 13 个，允许临时接替后为 35 个，余下 13 个无解 | [三后端对照](docs/matrix.md) |
| 80 组含受控重放的 Nav2 输入 | 应暂停的 40 组，错误放行随收发、地图、路径检查依次降为 40、20、0 | [分层复算](docs/matrix.md) |

以下验证由自动程序执行。真实软件实验、合成样本和历史回放分开统计。

## 撤掉临时发布端后，升级真的完成了吗？

解压 [v0.0.39 发行包](https://github.com/WeiR-h/ros2-qos-preflight/releases/download/v0.0.39/qos-preflight-0.0.39.zip)，安装 Node.js 22.13+，在解压目录运行这一条命令。

~~~sh
node dist/qos-preflight.js audit-history --old examples/history/old.json --new examples/history/new.json --plan examples/history/plan.json --options examples/history/options.json --history examples/history/history.json --zh
~~~

MoonBit 重新算出许可的接替顺序，再逐步核对五个窗口内的真实发布来源、通信图和收发记录。样例五个阶段全部通过，另有 309 ms 窗口间隔未观测。去掉撤场记录后，程序会在 S4 报告证据不足。[查看数据格式与反例](docs/history.md)

## 从源码复验 MoonBit 核心

安装 [MoonBit 工具链](https://www.moonbitlang.com/download) 后，在仓库根目录执行第一条命令即可测试核心库。需要运行命令行示例时，安装 Node.js 22.13+ 后继续执行后两条。这个例子无需安装 Python 或 ROS 2。

~~~sh
moon test . --target wasm-gc --deny-warn --frozen
moon build --target js --release --deny-warn --frozen
node _build/js/release/build/cmd/qos-preflight/qos-preflight.js transition --old examples/cross/old.json --new examples/cross/new.json --plan examples/cross/plan.json --options examples/cross/options.json --json
~~~

先看结果中的 `original.status`。值为 `blocked` 表示先换任一端都会断供。再看最外层的 `status` 和 `steps`。值为 `optimal` 时，示例安排临时发布端接替，依次升级相机和订阅端，最后撤掉临时发布端。代价是额外两次操作，同时最多占用一个临时发布端。

核心库直接提供 [MoonBit API](pkg.generated.mbti)。[回放](replay.mbt)和[顺序搜索](suggest.mbt)负责发现断供，[过渡方案搜索](transition.mbt)比较额外操作次数、峰值占用与累计驻留步数，[现场检查](live_set.mbt)和[恢复判定](recovery.mbt)决定能否继续。库可在 JS、Wasm-GC 和 Native 上测试。[命令行入口](cmd/qos-preflight/main.mbt)使用 Node.js 读文件，构建时选择 JS。Python 脚本用于 ROS 采集、独立对照、回放、会话存储和打包。

### 独立验证 CLI

在上面的源码构建目录运行下列命令。使用发行 ZIP 时，在解压目录直接运行 `node dist/qos-verify.js`。程序读取仓库自带的样例，生成不同的测试输入并启动真实 CLI 进程，成功时输出一份 JSON 报告。用 Node.js 重定向输出时，请确保输出文件名尚未使用。

~~~sh
node _build/js/release/build/cmd/qos-verify/qos-verify.js _build/js/release/build/cmd/qos-preflight/qos-preflight.js
~~~

[独立验收程序](cmd/qos-verify/main.mbt)不导入被测算法。它使用 MoonBit 枚举 16 种 QoS 组合，检查错误来源、停启、部署顺序和现场观测偏差，并逐次核实退出码与输入摘要。Node.js 负责文件和进程操作。升级顺序、重启、来源、时限、地图更新和 27 个恢复窗口均可直接复验。完整软件实验还保留 Python 采集与对照。[验收入口与适用范围](docs/acceptance.md)

## 两种任务共用同一个 MoonBit 库

[独立应用](docs/host.md)先通过 transition 安排实际节点接替，每一步核验来源后再继续。它还为两次启动的 Nav2 服务检查路径，4 条可通行路线通过，2 次封路暂停。运行 python scripts/host_client.py 将在新目录安装同版 Mooncakes 包并离线复验。

## 40 次 ROS 2 进程实测

先换发布端和先换订阅端分别有 10 次试验，关键阶段都收到 0/60 条。按 MoonBit 建议引入临时发布端，关键阶段收到 60/60 条，10 次均通过包含撤场的整套检查。故意换成错误节点也能收到 60 条，但 10 次均被拦下。[实验条件、原始记录和复算](docs/handoff.md)

## 让两端在升级期间继续通信

旧版要求可靠传输，新版要求为迟加入的订阅保留消息。先换任一端都会断供。用 transition 检查能否让获准的独立发布端临时接替，升级完成后再撤场。示例通过额外两次操作完成过渡。[约束、成本与独立穷举](docs/transition.md)

~~~sh
node dist/qos-preflight.js transition --old examples/cross/old.json --new examples/cross/new.json --plan examples/cross/plan.json --options examples/cross/options.json --json
~~~

## 所有升级顺序都断供时

suggest 会给出发生阻塞的单元组和首个失败原因的分布。缺证、预算超限均单独返回未知。[怎样复核顺序搜索](docs/search.md)

## 两路发布，一路断供

A 收齐 99 条，B 的 1 条未收到。若要求两路分别交付，合计 99% 仍要暂停。[按来源核对与复验](docs/sources.md)

## 先改发布端，还是先改订阅端

用 ROS 2 自带命令收发字符串，两端从可靠传输迁移至尽力传输。初始和最终都能收到消息。先改发布端，中间阶段接收 0/14。MoonBit 推荐先改订阅端，实测中间阶段接收 14/14。[用独立项目接入公开包](docs/wave.md)，无需安装 Nav2。

## 80 组配对实验

20 组可继续、40 组应暂停、20 组证据不足。针对刻意构造的 40 组通信正常但任务条件不满足的情况，v0.0.26 收发规则允许继续 40 组，启用地图和路径验证后为 0 组。结果只适用于该组输入。[方法、负例与完整数据](docs/effect.md) · 发行包内运行 `python scripts/effect.py` 复算。

## 收到新地图后，规划器真的改道了吗

在 ROS 2 Jazzy 运行真实 Nav2 Planner Server 和 NavFn。固定起终点，先走直路，再封闭直道只留侧门，最后彻底封路。[查看地图、实验和复验方式](docs/planner.md)。仅启用路径验证的任务增加此条件。新图已到但仍沿用旧路径时暂停升级。通信、路径错误、目标不可达和证据不足分别报告。

## 地图更新到达了吗

按需启用[地图更新检查](docs/map.md)。没有加载请求时，静态地图可以保持安静。发起加载后，即使收到 4/4 条消息，也要核对请求、实际内容与交付时限。

## 重启后仍需连续两次通过

使用[持久复测](docs/session.md)逐次提交观测。进程重启后保留首次故障、剩余次数和输入绑定，重复的观测不能充当第二次恢复。原有无状态接口继续可用。

## 心跳正常，为什么还要暂停升级？

[Nav2 现场对照](docs/live.md)中，规划端即使收不到地图，仍会向显示端和记录端发送心跳。只看通信图或任一心跳都会漏掉这次中断。以下是更换地图服务后 S1 的一次受控恢复记录，数字表示同窗内的唯一收发数。

| S1 观测 | 规划端收到地图 | 显示端收到心跳 | 记录端收到心跳 | 动作 |
| --- | ---: | ---: | ---: | --- |
| 首次 | 0/4 | 23/23 | 23/23 | 暂停升级 |
| 复测 1 | 4/4 | 23/23 | 23/23 | 保持暂停 |
| 复测 2 | 4/4 | 26/26 | 26/26 | 允许进入 S2 |

另两组试验中，持续失收或缺少地图记录时，用完三次复测仍停在 S1。地图服务使用 Nav2 map_server，三个下游进程受控。实验说明升级判断的行为，未测试实车导航。

## 三分钟内离线复验

下载 Release 附件中的 qos-preflight 版本 ZIP 并解压。在解压目录运行以下命令。只需 Python 3.10+ 和 Node.js 22.13+，无需 ROS 2、MoonBit 或网络。输出文件名应未被使用。

~~~sh
python scripts/review.py --html review.html
~~~

打开 review.html 查看中文报告，或用 python scripts/review.py --json 获得机器可核对的结果。源码用户先按文末说明构建，传入 --cli 指向生成的 JS。复验会重算推荐顺序、27 个观测窗口的决策、六次原生端点对照和强关联图搜索。

## 接入自己的升级流程

适用范围为 **ROS 2 Jazzy / Fast DDS（rmw_fastrtps_cpp）**。策略检查包括 reliability、durability、可选的 deadline 和输入提供的主题类型信息。

1. 通过 check、suggest 预检原顺序并搜索可行替代。
2. 通过 [ros_capture.py --batch](docs/live.md) 采集当前步骤的图，配合同窗收发序号。live-set 报告所有必需订阅的交付结果。
3. 通过 recover 输入本阶段的完整观测历史。首次未通过后最多复测三次，连续两次全部达标才能继续。缺证据时不放行。

## 其他复验场景

| 复验问题 | 结果与范围 |
| --- | --- |
| 10 个单元共享同一个主题，改动要等多久 | [合成基准](docs/search.md)中，完整建议调用中位数从 16.35 ms 降至 2.40 ms，搜索后仍复验 11 个阶段。 |
| 20 个单元能给出可执行的顺序吗 | [分组搜索](docs/search.md)在四单元场景加入 16 个独立心跳发布端后只搜索 8 个状态，合并后重新核对全部 21 个阶段。 |
| 图匹配就代表收到消息吗 | [现场反例](docs/live.md)中图匹配，记录端在一个窗口收到 0/27。新的 live 命令分别检查图、批次与有效收包数。 |
| 把通信时限从 100 ms 收紧到 20 ms，先升级谁 | 在本机 Jazzy / Fast DDS 连续三次实测，先改订阅端时 S1 每次均收 0/20。先改发布端时三个阶段每次均收 20/20。共 18 个窗口，不能据此推断长期零丢包。 |
| 新旧配置各自都通过，中途会怎样 | 四单元 24 种顺序中 22 种会失去必需来源。两轮 Nav2 收发在原顺序 S1、S2 均复现零接收。 |
| 备机停用后还剩多少独立来源 | 同一主机上的两个发布端点只算一个来源。两个温度源逐台停启可保留至少一个来源。 |
| 实际操作偏离推荐计划时能否发现 | `gate` 在 Nav2 第一阶段和温度源第二阶段均能检出归档图的偏离。 |

### MoonBit 调用与中文诊断

`check` 命令加 `--zh` 可查看首个失败阶段、供需两端和独立来源数量。默认严格模式下单条连接冲突仍可触发退出码 1，有备用来源时摘要会同时说明订阅是否可用。`--json` 和默认英文输出保持不变。

```mbt
let report = @qos.analyze(old_json, new_json, plan_json)
if report.first_impact() is Some(impact) {
  println(impact.unit)
  println(impact.sources)
}
```

在安装 MoonBit 和 Node.js 的环境中运行 `python scripts/consumer.py`。脚本创建空白工程，安装当前版本的公开包，执行[独立调用示例](examples/consumer/review.mbt.in)。加入 `--local` 可完全离线使用本地源码。`Report::verdict` 给出整体结论，`first_affected_step` 优先返回已确认失败的阶段，只有不确定项时返回首个不确定阶段。`first_required_loss` 单独标出必需订阅首次低于门槛的阶段。输入错误由 `InputError` 返回。

### 三分钟复验

解压 GitHub 发行包，在根目录运行 `python scripts/demo.py`（Python 3.10+ 和 Node.js 22.13+，无需 ROS 2）。脚本先回放 24 种升级顺序，再核对备机停用与实际错序，最后把 [v0.0.12 的 Nav2 收发记录](evidence/nav2-v0.0.12.json) 与逐阶段预检结果对照。详见[实测与复现方法](docs/nav2-v0.0.12.md)。

### 双发布源逐台重启

```text
node dist/qos-preflight.js suggest --old examples/restart/old.json --new examples/restart/new.json --plan examples/restart/both-down.json --json
```

输入计划先停两台再启动，第二步会失去供给。保留至少一个来源时，可先恢复左侧再停右侧。把 `min_publisher_units` 改为 2 时，两台中的任何一台离线都会低于要求，单靠调整顺序无法解决。示例是合成快照。

### 双温度源现场验证

发行包中运行 `python scripts/sensor_replay.py` 即可把两条六阶段计划与[实采图及收发记录](docs/temperature.md)逐项核对。先停两台的计划在第二步没有消息来源，逐台恢复可以持续保留至少一台。若必须同时保留两台，需要增加冗余或调整停机约束。

## 来源、时限和实测边界

来源计数按部署单元去重。同一快照内的发布端 GID 若为 32 位非零十六进制值，大小写等价且必须唯一。每步 `required[].identity_evidence` 的 `distinct_gids` 表示每个已确认单元均有不同的端点标识，`logical_units` 表示只依据单元声明，`none` 表示没有已确认来源。GID 无法证明物理设备或故障域相互独立。Linux 上备好 C 编译器后可用 `moon test . --target native --deny-warn --frozen` 复验核心库。

用 `python scripts/deadline_replay.py` 复验 [deadline 现场记录](evidence/deadline-v0.0.16.json)。采集清单使用 `ros2-qos-capture/v2`，新旧及观测快照统一使用 `ros2-qos-snapshot/v2`。端点 `deadline_ns` 为正整数十进制字符串，最大 `9223372036854775807`。`default` 表示无有限时限，缺失、`null` 或 `unknown` 表示未知。发布端承诺的最大间隔必须小于等于订阅端要求，默认发布端无法满足有限时限。这里只检查[策略匹配](https://docs.ros.org/en/jazzy/Concepts/Intermediate/About-Quality-of-Service-Settings.html)，运行中的超期事件需另行观测。v1 继续检查原有两项策略。

MoonBit 调用方可直接使用 `Port`、`Need`、`snapshot()` 和 `rollout()`，枚举限制方向和策略，未观测值使用 `None`。运行 `python scripts/consumer.py` 从公开仓库安装本版并验证[独立调用示例](examples/consumer/review.mbt.in)，加 `--local` 可离线复验。

### 可选的 MoonBit 原生发现对照

运行 `python scripts/bridge_replay.py` 可离线复核[三阶段发现记录](evidence/bridge-v0.0.24.json)。本机 ROS 域 93 的两个 String 端点由 rclpy 创建。原生观察程序通过 SEDP 独立获取 GID、方向、DDS 主题与类型、类型哈希、可靠性、持久性和 deadline。节点名与部署映射由清单提供。两条路径六次端点对比一致，三个阶段分别通过、失败、通过。仅验证该受控主题，不能推断任意 DDS 图的完整性。

在具备 MoonBit RC3、C 编译器和 Jazzy 的 Linux 本机，先激活 ROS 环境，使用空闲域 93 和回环接口。构建命令下载并校验 ros2-mbt 0.17.0 原始公开包，在独立工程内构建，无需修改依赖。也可用 --archive 指定同一份 ZIP。核心包和离线 CLI 无需该依赖。

```sh
python3 scripts/bridge_build.py --out ./observer
python3 scripts/bridge_case.py --observer ./observer --cli dist/qos-preflight.js --out ./observed.json
```

### 有备用发布端时如何判定

默认 `objective` 为 `strict`，任一路已确认 QoS 冲突会导致失败。若只要求指定订阅持续有足够来源，可在计划中设置 `"objective": "required"` 并非空声明 `required`。此时不兼容链路仍计入 `first_qos_mismatch` 且标为 `advisory`，未知策略或不完整图仍会阻止直接放行。查看每步 `confirmed_publisher_units`、`unresolved_publisher_units`、`unavailable_publisher_units`。`min_publisher_units` 不变，指定发布单元时备机不能代替它。建议顺序保留该目标，比较只允许相同目标。

### 图匹配与真实收发

现场逐步放行可使用 [`live` 命令](docs/live.md)。`gate` 保持离线图核对语义。`live` 另查批次、新鲜度、有效收发序号与用户声明的最低条数和最低百分比。未知数据不会放行。[完整复测](evidence/nav2-v0.0.19.json) 中 S4 记录端同窗收到 32/32。另一次[推荐顺序试验](evidence/nav2-delivery-gap-v0.0.19.json)中，图预检通过，S2 记录端却收到 0/27。建议顺序只证明策略兼容，放行仍需核对现场交付。

## CLI 快速复现

下载 GitHub Release 的 ZIP，解压后在解压目录运行以下命令。

```text
node dist/qos-preflight.js check --old examples/old.json --new examples/new.json --plan examples/consumer-first.json
node dist/qos-preflight.js check --old examples/old.json --new examples/new.json --plan examples/camera-first.json
```

两份示例快照是合成输入。全旧都用 BEST_EFFORT，全新都用 RELIABLE。先升订阅者时，S1 是 BEST_EFFORT→RELIABLE，定位到 `/demo/scan` 的 reliability，退出 1；先升发布者时，RELIABLE→BEST_EFFORT 在检查范围内可用，最终退出 0。交换顺序无需更改任一份快照。

加 `--json` 可输出 `ros2-qos-report/v1`，其中 `input_sha256` 记录实际读取的每份输入原始字节。输出到标准输出，输入错误写标准错误，便于接入 CI。

对同一组事实和订阅要求评审两份计划：

```text
node dist/qos-preflight.js compare --old examples/old.json --new examples/new.json --plan examples/consumer-first.json --against examples/camera-first.json --json
```

`compare` 保留两份报告，标记首个影响有差异的阶段。如果仅一份计划通过，`preferred` 指向它。只要任一份存在明确失败，比较命令仍返回 1；实际门禁应用 `check` 验收最终选定的计划。两个计划必须声明相同的必需订阅及发布源约束。

当原顺序失败，可对同一范围搜索替代：

```text
node dist/qos-preflight.js suggest --old examples/old.json --new examples/new.json --plan examples/consumer-first.json --json
```

`suggest` 支持直接替换和显式 `stop/start`，按原动作顺序优先探索，保留订阅门槛与先后约束。要求至少一条必需订阅。按新旧主题、指定发布来源和先后约束分组，整份计划最多 128 个单元，每个关联组最多 10 个单元，共享 50,000 次端点比较预算。每个直接替换单元有两个状态，停启单元有旧版、离线和新版三个状态，每组最多 59,049 种组合。搜索结果会再次回放。退出 0 给出 `recommended_plan`，退出 1 表示所有合法顺序均存在确定失败，退出 2 表示证据或搜索预算不足。

若已经分阶段采集实际图，可核对预期和观测是否一致：

```text
python scripts/bundle_observed.py --stages captured-stage-files --out observed.json
node dist/qos-preflight.js verify --old examples/old.json --new examples/new.json --plan examples/camera-first.json --observed examples/camera-observed.json --json
```

组装器读取从 `state-0.json` 开始的连续文件。每阶段必须保留相同单元 ID，计划中离线的单元应填写空端点列表。对照忽略 GID，只比较声明范围内的端点及两项策略。退出 0 说明图一致，退出 1 为明确偏差，退出 2 为证据不足。已知失配的计划也可能被准确复现，兼容性门禁仍用 `check`。观察文件上限 16 MiB，单次核对最多报告 20,000 项差异。

| 退出码 | 含义 |
|---|---|
| 0 | 两项策略及声明的订阅需求在可比较的范围内通过 |
| 1 | 有明确的端点对 QoS 冲突，或已确认缺少必需发布源 |
| 2 | 无明确硬冲突，但出现待核实的类型哈希、QoS 或图覆盖 |
| 64 | 读取失败、JSON 或计划无效、环境不符，或输入超出预算 |

部署过程中可用 `gate` 核查当前阶段，无需等待整份观测汇总。将采集器输出的单份快照交给 `--observed`，并用 `--stage` 指定实际执行到的阶段。

```text
node dist/qos-preflight.js gate --old examples/old.json --new examples/new.json --plan examples/camera-first.json --stage 1 --observed state-1.json --json
```

退出 0 需要实采图一致且该阶段的计划 QoS 通过。JSON 保留 `graph_status`、`graph_differences` 和 `planned` 两类依据。整条计划仍可预先用 `check` 回放。

## 输入与报告

- 快照 `ros2-qos-snapshot/v1` 提供 `source`、`complete`、`environment` 和 `units`。两版的 distro、RMW、domain_id 和由操作者指定的 config_id 必须一致。请把快照和配置连同报告存档。
- 每个单元 ID 代表一个可替换的部署实例，端点 ID 在单元内唯一。端点填写节点全名、方向、主题全名和 ROS 消息类型。用独立的部署单元 ID 区分同名实例。GID 用于单次观测内的身份核对，不能用来匹配两个版本。增删单元在另一版用空端点数组表达。
- 提供实际的 `type_hash`、`reliability` 和 `durability`。缺失值或 `null`、`SYSTEM_DEFAULT`、`UNKNOWN`、未识别的 QoS 策略值都会保留并进入待核实，已知硬冲突仍然单独列出。
- 计划 `ros2-qos-plan/v1` 的 `steps` 包含两版都有的所有单元，各一次。阶段 S0 为全旧，每一步替换指定单元的完整端点集，最后为全新。`required` 可选，以 `unit` 和 `endpoint` 指定必须持续得到供给的订阅者，还可填 `publisher_unit` 要求指定单元提供。没有声明的业务依赖不会由同主题名推断。
- 每条 `required` 可设置 `min_publisher_units`（默认 1）。设为 2 时，必须有两个不同部署单元能向该订阅供给。报告给出 `confirmed_publisher_units` 和 `unresolved_publisher_units`；同一单元的多个端点只算一个单元。未知策略可能补足门槛时返回待核实。指定 `publisher_unit` 时门槛只能为 1。
- 计划 `ros2-qos-plan/v2` 使用形如 `{"kind":"stop","unit":"camera"}` 的动作。允许直接 `replace`，或先 `stop` 进入 `offline`、再 `start` 新版。每个单元最终必须到达新版。见 [显式停机示例](examples/restart-camera.json)。每步的 `introduced` 和 `resolved` 相对上一状态，S0 的这两个列表为空。
- 两种计划可以设置 `precedence`，例如 `[{"before":"camera","after":"consumer"}]`。`camera` 必须已到达新版，才能开始替换或停止 `consumer`。计划本身须满足这些先后要求。对比要求两份计划的先后约束相同，搜索只评估满足约束的顺序。
- `first_failure`、`first_qos_mismatch`、`first_required_loss` 和 `first_unknown` 是阶段编号或 `null`。`first_new_failure` 跳过 S0 同一条既有问题；所有阶段仍保留全部诊断。多份备用发布源可以让业务订阅保持 `matched`，但明确的端点对冲突仍让本次检查返回 1。
- 输入限制为单文件 2 MiB、每份 128 个单元和 512 个端点、v2 计划最多 256 步，以及整份报告 50,000 次同主题端点比较。真实图请先选定业务关键主题。

匹配方向是发布者提供、订阅者请求。RELIABLE 可以供给 BEST_EFFORT，TRANSIENT_LOCAL 可以供给 VOLATILE。后者只表示在该策略上可匹配，不能据此承诺补发历史样本。其它策略、跨 RMW、跨发行版、并发部署交错、重启间隙和实际消息必达都超出此版检查范围。结果仅对输入捕捉到的拓扑成立。[ROS 2 Jazzy QoS 文档](https://github.com/ros2/ros2_documentation/blob/jazzy/source/Concepts/Intermediate/About-Quality-of-Service-Settings.rst)

## 从运行中的 ROS 2 采集

在已激活 Jazzy 的测试环境里设置相同的 `ROS_DOMAIN_ID` 和 `RMW_IMPLEMENTATION=rmw_fastrtps_cpp`。按 [examples/capture-manifest.json](examples/capture-manifest.json) 填写两个部署各自的端点。旧、新部署各运行一次：

```text
python3 scripts/ros_capture.py --manifest examples/capture-manifest.json --config-id lab-review-v1 --source old-deployment --out old-observed.json
python3 scripts/ros_capture.py --manifest examples/capture-manifest.json --config-id lab-review-v1 --source new-deployment --out new-observed.json
```

采集器通过 rclpy 图 API 对目标主题连续取三次相同样本，记录 GID、QoS 和类型哈希。使用两份实际对应部署的映射清单。重名匹配不唯一时可在当前清单提供显式 GID；GID 变化后重新捕获。目标主题发现未映射端点时默认终止，`--allow-partial` 可以输出 `complete=false` 的证据。稳定样本是发现范围内的观测，仍依赖部署方选择的主题和节点范围。

## 构建与验证

每个本地版本都有 ZIP、SHA-256 和独立解压验收。从 `v0.0.1` 开始记录到 [版本记录](CHANGELOG.md)。原始第一版的 Jazzy / Fast DDS 收发和官方判定对照见 [历史验证](evidence/README.md)。

归档的 Nav2 和温度源收发结果可以用留存输入离线复验，见 [两轮 Nav2 复测](docs/nav2-v0.0.12.md)、[温度源案例](docs/temperature.md) 和 [各版本验收记录](evidence/iterations.md)。

2026-12-29 对照官方 Windows 和 Linux `latest` 清单，使用 `moonc v1.0.0-rc3+59b6157b9`。发布检查按摘要锁定 SDK、核心库和编译器。仓库现行 CI 按平台验证编译器。另提供[带缓存的固定版本模板](docs/workflows/ci.yml)与[定期跟踪最新版的模板](docs/workflows/latest.yml)，需要工作流管理权限才能部署。若固定缓存缺失且上游已更新，脚本将停止并提示重新核验。版本与来源见 [toolchain.json](toolchain.json) 和 [MoonBit 官方说明](https://www.moonbitlang.com/blog/moonbit-1-0-rc)。

```text
moonc -v
moon check --target js --deny-warn
moon test --target js --deny-warn --frozen
moon build --target js --release --deny-warn
python scripts/acceptance.py --cli _build/js/release/build/cmd/qos-preflight/qos-preflight.js
```

本项目源代码以 [Apache-2.0](LICENSE) 开源，随独立运行包分发的 MoonBit 核心库见 [第三方说明](THIRD_PARTY.md)。

离线验收穷举四单元全部 24 种替换顺序。对照归档的 rclpy 判定，共核对 360 项订阅状态（含重复状态），18 种首次在第一步失去来源，4 种首次在第二步失去来源，2 种全程通过。另覆盖 16 种有向组合、两条顺序、已有冲突、未知策略、备用发布者、不同类型、范围不全和输入错误。激活 Jazzy 后可另跑官方 `rclpy.qos_check_compatible` 对照与跨进程 DDS 收发，脚本会保存实采三阶段快照、发送/接收数、计划和报告：

```text
python3 scripts/ros_acceptance.py --cli dist/qos-preflight.js --out evidence/live/reproduction --repeats 3
```

`--out` 必须是新目录。默认在独立域 84 的本机发现范围内运行，使用其它隔离域可传 `--domain`。两端真实收发的样例是受控复现，不能据此声称外部机器人项目已采用。
