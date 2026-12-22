# 两台温度发布源能否轮流停机

在单机 ROS 2 Jazzy / Fast DDS 环境运行两个独立发布进程和一个监控订阅。消息类型为 `sensor_msgs/msg/Temperature`，温度为合成读数。每个在线发布进程每阶段发送 12 条消息，监控端按来源、版本、阶段和序号核对。表中为实际接收数 / 发送数。已停机表示当前阶段没有发布进程，不计为消息丢失。

| 计划 | 阶段 | 动作 | 左侧 | 右侧 |
|---|---|---|---|---|
| 原顺序 | S0 | 初始 | 12/12 | 12/12 |
| 原顺序 | S1 | stop left | 已停机 | 12/12 |
| 原顺序 | S2 | stop right | 已停机 | 已停机 |
| 原顺序 | S3 | start left | 12/12 | 已停机 |
| 原顺序 | S4 | start right | 12/12 | 12/12 |
| 原顺序 | S5 | replace monitor | 12/12 | 12/12 |
| 推荐 | S0 | 初始 | 12/12 | 12/12 |
| 推荐 | S1 | stop left | 已停机 | 12/12 |
| 推荐 | S2 | start left | 12/12 | 12/12 |
| 推荐 | S3 | stop right | 12/12 | 已停机 |
| 推荐 | S4 | start right | 12/12 | 12/12 |
| 推荐 | S5 | replace monitor | 12/12 | 12/12 |

## 结果

要求一个来源时，原顺序 S2 两台均已停机，预检和接收端都看到零来源。推荐顺序先恢复左侧再停右侧，S2 有两个来源。原 S2 的图用推荐计划核对，`gate` 报告偏离。要求两个来源时，任意一台停机都会违反要求，搜索返回无可行顺序。两条顺序各六个稳定阶段，两个来源共核对 24 项，有无收到消息与预检一致。此结果不涵盖切换瞬间、物理传感器精度或跨主机网络。

## 复验

解压发行包后运行 `python scripts/sensor_replay.py`。脚本会独立调用 check、suggest、verify 和 gate，并逐阶段核对[收发计数](../evidence/temperature-v0.0.14.json)与[观测输入](../examples/temperature)。使用 MoonBit 库可运行 `python scripts/consumer.py` 从注册表安装当前版本。

在装有 Jazzy、rclpy、sensor_msgs、rmw_fastrtps_cpp 和 Node.js 的 Ubuntu 环境中选一个空闲 ROS 域，用未使用的目录实测。

```bash
source /opt/ros/jazzy/setup.bash
python3 scripts/sensor_case.py --cli dist/qos-preflight.js --domain 87 --out evidence/live/temperature
```

这些是项目自测数据。来源为回环接口上的 ROS 消息，不涉及外部用户或实车。
