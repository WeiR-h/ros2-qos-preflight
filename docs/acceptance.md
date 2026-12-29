# 复核一次升级判断

## 只运行 MoonBit 核心

从源码根目录运行 `moon test . --target wasm-gc --deny-warn --frozen`。命令中的点限定为根库。使用 Node.js 的命令行入口需要 JS 后端。主库也支持 Native，有 C 编译器时可以运行 `moon test . --target native --deny-warn --frozen`。

建议从 [两个互不兼容的升级方向](../cross_wbtest.mbt) 开始。每个测试用公开的端点、快照和计划构造器生成输入。只有先启动临时发布端，原来的可靠订阅和新的持久订阅才都能跨过升级。禁止临时发布端、指定来源、证据不全或达到搜索上限时，分别检查不可行与未知。测试不执行升级操作。

## 不安装 ROS 2，独立核对发布包

解压 GitHub Release 的版本 ZIP，进入解压目录，使用 Node.js 22.13+ 运行 `node dist/qos-verify.js`。不需要访问网络。命令启动多个短期子进程，全部通过后输出一个 JSON 对象。以下三个字段可以快速定位结果。

| 字段 | 应看到的值 | 解释 |
| --- | --- | --- |
| bad_order.first_required_loss | 1 | 先改订阅端时第一步失去必需来源 |
| suggested_order.recommended_plan.steps | camera、consumer | 调整次序后完整回放通过 |
| publisher_redundancy.backup_restart_first_loss | 1 | 一台设备上的两个端点不能冒充两台设备 |

[校验程序](../cmd/qos-verify/probe.mbt) 用单独的 Node.js 进程调用被测 CLI，不复用预检库内部的兼容性判断。成功结果会逐项核对 JSON 协议、退出码和临时文件的 SHA-256。错误输入应返回 64，并保持标准输出为空。任意一项失败都会中止校验并返回非零退出码。

## 复算历史实验

完整复验保留了 Python 的 ROS 2 接口、采集器和独立枚举对照。发行包运行 `python scripts/acceptance.py --cli dist/qos-preflight.js --evidence results.json`。使用源码时先构建所有 JS 命令，将路径替换为 `_build/js/release/build/cmd/qos-preflight/qos-preflight.js`。该命令自动运行上述 MoonBit 校验程序。输入均来自归档和测试构造，不能用作当前机器人现场状态。

[三后端实验](matrix.md) 保存 48 个合成迁移和 80 组配对输入的判定。复测时核对每项决策、代价和历史对照，不要求不同机器上的耗时相同。

源码构建的验收入口会先运行根库 Wasm-GC 测试和整个模块的 JS 测试，再运行独立 CLI 验收。GitHub Actions 的两个系统均调用这一入口。发行 ZIP 使用预编译的 JS 文件，离线复验不要求安装 MoonBit。

## v0.0.39 单独复验一组场景

在发行包内执行 `node dist/qos-verify.js dist/qos-preflight.js . history`，末尾参数可以换成下表中的一项。点代表包含 examples 和 evidence 的项目目录。程序只读取选定样本并调用本地 CLI。每个测试都产生实际的子进程，请为全套复验预留几分钟。

| 参数 | 检查内容 |
| --- | --- |
| history | [完整接替过程](history.md)、截断记录和错误来源 |
| orders、restarts | 24 种升级顺序与历史 rclpy 结果，30 种合法停启顺序与来源下限 |
| scaling | 20 个单元的分组、顺序约束、回放预算和 120 种共享主题顺序 |
| live_gate、live_set、sources | 过期证据、孤立链路中断、99/100 仍断供 |
| recovery、guarded_replay | 最多三次复测，连续两次达标，逐个恢复窗口复核 |
| updates、temperature、deadline、ros2cli | 地图请求、温度源切换、时限和真实 ROS 命令行记录 |

兼容入口仍保留在 scripts 目录。ROS 2 采集、SQLite 持久化、独立枚举基准与发行管理等工作继续使用 Python。被测库、实际 CLI 和独立校验命令均由 MoonBit 编译。
