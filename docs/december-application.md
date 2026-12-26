# Ros2QosPreflight · ROS 2 滚动升级 QoS 预检

**申报方向**　12 月新项目申报，参与季度评选。项目于 12 月首次公开，使用 Apache-2.0 许可证，兼容性判断、阶段回放和顺序搜索由 MoonBit 实现。 [GitHub 仓库](https://github.com/WeiR-h/ros2-qos-preflight) · [最新版本](https://github.com/WeiR-h/ros2-qos-preflight/releases/latest)

## 要解决的问题

机器人软件滚动升级时，新旧节点会同时在线。升级前后各自正常的两套配置，混用时可能发生发布端 QoS 无法满足订阅端要求的问题，导致地图或规划心跳在中间阶段断收。项目面向 ROS 2 开发与部署人员，把两份端点快照和升级步骤变成可审查的阶段报告，给出首次失败的位置、受影响的订阅和可行的升级顺序。

## 最新复验

解压当前发行包后运行 `python scripts/review.py --html review.html`。报告展示[真实 Nav2 规划路径](planner.md)、[80 组配对实验](effect.md)与[两节点独立接入](wave.md)。地图确认送达后，若规划仍穿过新障碍，已启用路径检查的任务暂停升级。连续两次全部达标才恢复，最多复测三次。[进程重启](session.md)保留复测次数与配置。未启用的项目继续按原有通信条件判断。

数据来自隔离软件环境和明确标注的故障注入，不涉及实车或外部用户部署。

## 本期交付

- 升级前用 `check` 回放替换和停机，声明必需订阅、独立发布源下限及部署先后要求。
- 原计划失败时用 `suggest` 寻找符合先后要求的替换或停启顺序。明确无解、证据不足和计算超限有各自的结果。
- 升级中用 `gate` 核对当前实采图与预期，同时检查该阶段的 QoS。发布包可在 Node.js 上离线使用。

## 可复验的三项任务

解压发行包后执行 `python scripts/demo.py`。先复现 24 种升级顺序中 22 种会中途失败，再检查停用备机后同一主机的两个发布端点为何只算一个来源，最后把实采的错误阶段交给推荐计划，观察门禁拒绝继续。

[两轮 Nav2 收发](nav2-v0.0.12.md)保留了成功与异常计数。另运行 `python scripts/sensor_replay.py` 可核对[双温度发布源的停启实验](temperature.md)，运行 `python scripts/consumer.py` 可从空目录安装当前 Mooncakes 模块并调用 MoonBit 接口。

## 早期验收证据

ROS 2 Jazzy、Fast DDS 和官方 Nav2 `map_server` 的单机四节点实验中，原顺序在 S1 导致规划心跳断收，在 S2 导致地图断收，两次均发送 32 条、收到 0 条。工具推荐的顺序在五个稳定阶段里，三个必需订阅均收到消息。另有 16 组显式 QoS 配置与 ROS 2 的 `rclpy.qos_check_compatible` 对照。采集快照、场景脚本和输入哈希可公开复验。 [四节点案例](four-unit-case.md) · [实测记录](../evidence/four-unit-release.json)

验收范围为指定 ROS 2 环境中的稳定态、reliability、durability 与可比较的消息类型，跨主机运行和阶段切换瞬间的消息交付仍需在目标环境测量。 [逐版验收](../evidence/iterations.md)
