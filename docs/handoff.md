# 交叉升级实测与历史审计

ROS 2 Jazzy，Fast DDS，隔离 Linux 用户空间，限制本机发现。采集器按种子 260035 打乱四组顺序，每次新启一个 Python 进程，进程内有独立 rclpy 节点。每阶段发现端点、短暂等待后，每个发布端发 6 条带唯一标记的 String。先记录全部收发和 QoS，再独立审计。失败对照在隔离环境中继续执行，以便核对终态。生产部署不能据此越过暂停。

| 顺序 | 交叉阶段实收 | 全阶段通过 | 每次最大收包间隔的中位数 / 最大值 |
| --- | ---: | ---: | ---: |
| 先发布端 | 0/60 | 0/10 | 417 / 421 ms |
| 先订阅端 | 0/60 | 0/10 | 410 / 425 ms |
| 获准临时源接替 | 60/60 | 10/10 | 151 / 175 ms |
| 临时源节点名错误 | 60/60 | 0/10 | 148 / 154 ms |

交叉阶段指两原端中只有一端完成升级时。临时接替有两个发布者，表中对比的是能与此时订阅端匹配的那个源。错误节点仍然能供数，预期节点和发现结果的差异让图检查拒绝放行。全部 40 次试验共 160 个稳定窗口，最后均回到两个目标节点，未出现超时或未知。按实验预期，错误放行 0/30，误拦 0/10。间隔含节点重建、发现和采集等待，不能当成实际停机时长。没有执行机器人运动。

[正式记录](../evidence/transition-v0.0.35.json)和[两轮预试](../evidence/transition-pilots-v0.0.35.json)分开保存。首轮预试回调缺少 publisher_gid，4 次报错。改用发现 API 获取 GID，并由受控发布端写入消息，再与发送日志相交。第二轮 4 次预试完成。消息中的标记来自应用层，不能证明外部任意节点的真实性。部署清单须确认来源。

## 复验

- 离线运行 python scripts/handoff_check.py dist/qos-preflight.js。逐窗按原始阶段与时钟调用 MoonBit audit_stage，核对当步预期快照、实际节点、交付序号和撤场。报告带有 offline_only 字段，仅做历史审计。CLI 的 audit-stage 需要把同一个预期阶段快照同时传给 --old 和 --new。在线部署使用 live-set。
- 在装有 rclpy、std_msgs 和 Node.js 的独立 Jazzy 环境激活 setup.bash，选择空闲的 ROS_DOMAIN_ID，设置 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST 和 RMW_IMPLEMENTATION=rmw_fastrtps_cpp。运行 python3 scripts/transition_ros.py --out fresh.json。输出文件须为新路径。复算新文件可从 scripts 目录导入 handoff_check.verify，传入 CLI 绝对路径与解析后的 JSON。
