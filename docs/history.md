# 撤场以后，原订阅还在正常接收吗？

有些升级先让一个临时发布端承担供给，再替换发布端和订阅端，最后撤掉临时发布端。只检查升级前后两张图，无法确认中间步骤的交付情况。用 `audit-history` 可以把一次已发生的升级和 MoonBit 重新求出的方案逐步核对。

## 最短复现

在 [v0.0.39 发行包](https://github.com/WeiR-h/ros2-qos-preflight/releases/tag/v0.0.39) 的解压目录运行。仅需 Node.js 22.13+，不需要 ROS 2 或 Python。

~~~sh
node dist/qos-preflight.js audit-history --old examples/history/old.json --new examples/history/new.json --plan examples/history/plan.json --options examples/history/options.json --history examples/history/history.json --zh
~~~

源码用户先运行 `moon build --target js --release --deny-warn --frozen`，将 CLI 路径换成 `_build/js/release/build/cmd/qos-preflight/qos-preflight.js`。换用 `--json` 可以得到各阶段的原始判断、活动来源、覆盖时间和输入文件摘要。直接运行 `node dist/qos-verify.js dist/qos-preflight.js . history` 可以额外验证记录截断、操作错序、时间重叠、快照错配和来源冒名等反例。

| 阶段 | 执行后应满足的事实 |
| --- | --- |
| S0 起点 | 相机和订阅端都在旧版本上 |
| S1 启用 relay | 临时发布端已出现，来源符合许可清单 |
| S2 替换 camera | 新发布端不能单独满足旧订阅，接替源必须实际送达 |
| S3 替换 consumer | 新订阅端能使用新相机 |
| S4 撤下 relay | 临时端已离开通信图，新相机继续交付 |

这份[样例](../examples/history/history.json)取自 [v0.0.35 软件实验](../evidence/transition-v0.0.35.json) 中编号为 `d2685ce076484e0d803450f61eb9872f` 的许可接替记录。五个窗口总长 987 ms，窗口间累计 309 ms 未观测，最大间隔 86 ms。删去最后一个阶段后，前四步仍然正常，报告会指出 S4 证据不足。数据取自已归档的稳定窗口，无法证明切换瞬间零丢包。

## 数据与判定

- 使用 [old](../examples/history/old.json)、[new](../examples/history/new.json)、[plan](../examples/history/plan.json)、[options](../examples/history/options.json) 重新求解。只支持替换动作和自动选出的临时发布端启停。只接受实际求出的那条确定顺序，同代价的其他顺序也要另行核对。本命令不接受显式停机重启计划。
- `ros2-qos-history/v1` 包含同一个批次的 `criteria` 和按时间排列的 `stages`。每项包含 `action`、`snapshot`、`window`。S0 的 action 必须为 null。其余动作应与建议逐项相同。snapshot 保存原始 JSON 文本字符串，不能将其解析后重排或重排版再计算摘要。
- 要求 `ros2-qos-criteria-set/v1` 和按发布源分列的 `ros2-qos-window-set/v1`。普通来源的 origin 对应单元名，接替源使用 options 中预先许可的 origin。运行者需独立确认采集和来源清单可信。摘要用于将观测绑定到窗口，不提供设备身份认证。
- [MoonBit 库接口](../audit_history.mbt) 为 `audit_history(old, new, plan, options, history, sha256)`。调用方提供对 UTF-8 原始字符串计算 SHA-256 的函数，输出 64 位十六进制文本。CLI 和[独立客户端](../examples/consumer/review.mbt.in) 使用 Node.js 的内置实现。
- 首个问题会终止本次审计。JSON 的 `first_problem` 给出首次发现问题的阶段，`coverage` 只统计完成了单阶段审计的窗口。退出码 0 表示审计通过，1 表示发现冲突，2 表示证据不足或搜索未完成，64 表示输入不符合协议。CLI 将 history 文件限制在 16 MiB。结果总是离线用途，不能代替现场门禁。

## 如何复核

`python scripts/handoff_check.py dist/qos-preflight.js` 在原有 40 次进程实验、160 个阶段的逐窗核验之外，重新组装 10 条正确接替和 10 条错误来源的完整记录。正确接替全部通过，错误来源在 S1 全部拦下。其余两组共 20 条原始顺序仅做逐窗检查。新审计复用了历史数据，没有增加实车或软件现场实验次数。
