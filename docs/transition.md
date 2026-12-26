# 原动作无解时寻找临时接替方案

运行 README 的 transition 命令，或从 MoonBit 调用 transition(old, new, plan, options)。四个参数都是 JSON 文本，返回 Report。[交叉升级](../examples/cross)的发布和订阅同时从 RELIABLE + VOLATILE 变为 BEST_EFFORT + TRANSIENT_LOCAL。原来的两种顺序各违反一项 [Jazzy 兼容规则](https://github.com/ros2/ros2_documentation/blob/jazzy/source/Concepts/Intermediate/About-Quality-of-Service-Settings.rst#L121-L165)。允许一个兼容的独立源后，12 种上线早于撤场的排列中 2 种通过。严格模式或指定原发布端仍拒绝。

## 输入与输出

options 使用 ros2-qos-transition-options/v1。capacity 是临时源同时在线硬上限，取 0 到 4。sources 是最多四个获准的独立发布端，可传空数组。每项包含 unit、origin 和一个遵循原快照结构的 publisher。原有部署单元名保留为其来源名。临时来源不得与其重合，重复 GID、同源副本与订阅端不能作为独立备用源。业务方要核对内容等价性、重复消息容忍度和真实来源，工具无法据拓扑推断这些事实。

原动作可重排时优先给出零额外动作。只有原动作被确定阻塞时，才把每个临时源的未使用、在线、已撤场三种状态加入搜索。每个源限启停一次。普通动作保持原要求，activate 引入获准发布端，withdraw 撤下它。动作后按原有 QoS、订阅、最少来源数和先后约束核验。终态必须无临时源。输出 steps、原顺序搜索报告 original、成本 cost、访问量及 optimal。规划本身不操作机器人。

## 为什么能判定最低代价

上线时提前计入必须发生的撤场，得到新增操作数的下界。先比较 extra，其次比较同时在线的峰值 peak，最后比较每步结束时在线数之和 residence。三项只增不减。相同原单元进度、临时源状态与历史峰值下，保留累计驻留更少的前缀。历史峰值必须入键，后续更高峰值可能使两条路径的峰值差异消失。完整搜索后另行复核候选路径上的状态。计数不等于物理时间或费用。

| 检修条件 | extra | peak | residence |
| --- | ---: | ---: | ---: |
| [X、Y、X 顺序](../examples/alternating)，最多两个临时源 | 4 | 2 | 12 |
| 固定顺序，上限一个 | 6 | 1 | 9 |
| 上限一个，允许两次 X 检修相邻 | 4 | 1 | 8 |

扩展搜索限原单元总数 10、端点比较 50,000 次，max_states 可在 1 至 50,000 间设置。仅退出码 0 表示模型内确认可行并达到排序目标。1 为许可范围内无解，2 为未知或最优性未证，64 为非法输入。遇到无法确定的可达分支时保守返回 2。feasible_unproven 只展示候选。部署仍要核对真实收发和切换空窗。

运行 python scripts/acceptance.py --cli dist/qos-preflight.js。[外部枚举](../scripts/transition_case.py)不使用主求解器的搜索和剪枝，逐一检查小规模显式策略问题的最低成本和动作序列。
