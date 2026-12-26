# 复验一轮 ROS 2 滚动升级

## 发行包

下载 [GitHub Release](https://github.com/WeiR-h/ros2-qos-preflight/releases/latest) 的版本 ZIP 和同名 .sha256 文件。在终端计算文件 SHA-256，与发布值核对后解压。Windows 可用 Get-FileHash，Linux 可用 sha256sum。使用 Python 3.10+ 和 Node.js 22.13+。命令只读取发行包内的归档与本机 CLI，HTML 报告没有外部资源或脚本。

~~~sh
python scripts/review.py --html review.html
python scripts/review.py --json
~~~

第一条命令生成中文报告。第二条只把 JSON 写到标准输出，便于自动检查。任一断言不符会以非零状态结束。源码构建时可用 --cli 指定文件，archive_cli_verified 字段明确表示是否匹配发行包记录。源码构建不包含该记录。

| 核对项 | 期望结果 | 原始数据 |
| --- | --- | --- |
| 规划路径 | 直行、绕行、无路，注入旧路径或缺少证据时暂停 | [路径和独立校验](planner.md) |
| 分组对照 | 复算 8 个代表用例并核对完整数据摘要，另可运行 80 组全量复算 | [统计口径](effect.md) |
| 通用场景 | ROS 2 命令行收发示例建议先订阅端后发布端，中间阶段从 0/14 变为 14/14 | [独立调用方](wave.md) |
| 升级顺序 | 原顺序 S1 首次失去必需来源。建议依次升级地图服务、规划、显示、记录 | [四单元快照](../examples/four-unit) |
| 暂停与恢复 | 四组试验共 14 个阶段、27 个窗口。恢复组 S1 两次复测后继续，持续失收与缺证据两组均未执行 S2 | [现场输入及决策](../evidence/guarded-v0.0.23.json) |
| 原生发现 | 与 rclpy 独立观测的端点字段一致，三阶段判定为通过、失败、通过 | [原生记录](../evidence/bridge-v0.0.24.json) |
| 搜索成本 | 十单元共享主题合成图，当前搜索 180 次比较，另做 99 次最终复核。十一单元同组报告超限 | [方法与耗时边界](search.md) |

## 工程取舍

MoonBit 库负责策略、搜索、收发去重和恢复判定。Python 负责操作受控 ROS 节点与采样。公开的 live_set 和 recover API 可由其他部署程序调用。应用须持久保存历史并提供可信时钟与快照摘要。离线回放平移时间，逐次核验每个历史前缀的决策，不能作为现场通行凭据。

[重新运行四组现场试验](live.md)需要隔离的 ROS 测试域。未注入故障也可能出现短窗口失收。保留失败记录并解释差异，不要求不同主机的每个收包数完全相同。

## Mooncakes 调用方

安装相同版本的 MoonBit 工具链后，在发行目录运行 python scripts/consumer.py。它在临时空目录中通过 moon add 请求对应版本，在独立工程中校验 API 和包版本。加 --local 仅测试本地源码。可核对[调用示例](../examples/consumer/review.mbt.in)、[许可证](../LICENSE)和[第三方清单](../THIRD_PARTY.md)。

独立复跑时建议记录操作系统、工具链版本、包版本、输入文件摘要、命令和输出。自动化验收与外部开发者的真实复跑应分别记录。
