# v0.1.0 验证记录

验证日期为 2026-12-02。Windows 使用与官方 latest 检验和一致的 MoonBit `moonc v1.0.0-rc1+3c0520448`，执行 JS 检查与发行构建，使用 Node.js 24.13.0 验收。将同一 CLI 装入 ZIP，并在全新目录解压复跑。

真实收发使用 WSL 内隔离的官方 Jazzy ROS Core 镜像文件系统，Node.js 24.13.0、rclpy 7.1.13、rmw_fastrtps_cpp 8.4.5，域 84，发现限定本机。发布者与订阅者是两个进程。每个阶段等待发现图稳定后采样，再观察 1.5 秒。全旧与全新在每次实验中都有收发。

| 策略 | 首先升级 | 三次 S1 实测（发送/接收） | MoonBit 预检 |
|---|---|---|---|
| Reliability | 订阅者 | 30/0，30/0，30/0 | S1 发布者 BEST_EFFORT，订阅者 RELIABLE |
| Reliability | 发布者 | 30/30，30/30，30/30 | 两项策略和声明的订阅需求通过 |
| Durability | 订阅者 | 30/0，30/0，30/0 | S1 发布者 VOLATILE，订阅者 TRANSIENT_LOCAL |
| Durability | 发布者 | 30/20，30/30，30/30 | 两项策略和声明的订阅需求通过 |

16 个显式 profile 对照案例与 `rclpy.qos_check_compatible` 的兼容/不兼容分类一致。12 次升级实验、36 个阶段的声明订阅可用性预测均与观察窗中的有无收发一致。观察到收发不表示无丢包或覆盖重启间隙。此处是受控 Jazzy 复现，未验证外部机器人部署。

- [Windows 离线报告](offline.json)
- [Linux 离线报告](offline-linux.json)
- [ROS 2 收发汇总](ros2-live.json)
- [rclpy 判定对照](ros2-oracle.json)
- [镜像及 Node.js 校验记录](ros2-image.json)

工作区的 `evidence/live/work-O44WXVZx/live/` 另保留各阶段的实采快照、顺序、MoonBit 报告和发送/接收记录。
