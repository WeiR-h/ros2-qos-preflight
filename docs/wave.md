# 两个 ROS 2 命令行节点的滚动升级

发布端 tx 和订阅端 rx 使用 /preflight_wave 传递 std_msgs/msg/String。两端都从 RELIABLE 切换到 BEST_EFFORT。[官方可靠性兼容表](https://github.com/ros2/ros2_documentation/blob/jazzy/source/Concepts/Intermediate/About-Quality-of-Service-Settings.rst#L121-L140)中，尽力传输的发布端不能满足仍要求可靠传输的订阅端。使用的是官方 [pub](https://github.com/ros2/ros2cli/blob/jazzy/ros2topic/ros2topic/verb/pub.py) 和 [echo](https://github.com/ros2/ros2cli/blob/jazzy/ros2topic/ros2topic/verb/echo.py)。

| 升级顺序 | 初始 | 完成第一步 | 完成两步 |
| --- | ---: | ---: | ---: |
| 先 tx 后 rx | 14/14 | 0/14 | 14/14 |
| 先 rx 后 tx | 13/13 | 14/14 | 14/14 |

这是 2026-12-26 在隔离的 Jazzy / Fast DDS 环境中用 ros2topic 0.32.14 记录的结果。每格为同一约 1.4 秒稳定窗口内的接收日志行数 / 发送日志行数。消息内容相同，不能据此计算精确丢包率。保留[实际端点及原始计数](../evidence/wave-v0.0.31.json)，包括发布者和订阅者的策略、类型、节点名及 GID。

## 独立项目调用

安装 MoonBit 工具链和 Node.js 后，在发行包中运行以下命令。第一条只需 Python 和 Node.js，第二条还需要工具链和网络。

```sh
python scripts/wave_case.py dist/qos-preflight.js
python scripts/consumer.py --wave-only
```

第一条用 CLI 对照两种顺序。第二条新建空的 demo/wave 模块，通过 moon add 安装指定版本的 WeiR-h/ros2-qos-preflight，直接调用库。唯一的业务依赖是该 Mooncakes 包，测试不复制预检引擎，不需要 ROS 或 Nav2。提前在库源码上检查可加 --local。

[调用示例](../examples/consumer/wave.mbt.in)由脚本填入观测快照和计划。输入来自本次两端采集，脚本声明 rx 依赖 tx，并把两端映射为部署单元。先调用 analyze 检查首个失配步骤和策略，再用 suggest 求出 rx、tx 的顺序，最后对新计划重跑 analyze。任何步骤不符都会使测试进程失败，适合加入持续集成。

## 重新采集

在装好 ros2topic、rclpy 的 Jazzy Linux 环境中选择隔离测试域。启用本机发现，确认主题空闲，在独立工作目录运行下列命令。

```sh
source /opt/ros/jazzy/setup.bash
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_DOMAIN_ID=91 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
python3 /path/to/scripts/wave_collect.py
```

采集器为每个阶段等待节点重新发现，只重启当前被替换的一端，将结果写入 wave.json。CLI 进程名和 GID 可能因运行而变化。实验由 Codex 自动执行，仅说明这个流水线能复用公开模块。
