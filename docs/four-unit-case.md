# 四节点滚动升级复验

这个用例包含地图发布者、规划端、显示端、记录端，两条受监测主题是 `/rollout_qos/map` 与 `/rollout_qos/plan`。新版规划端要求 `TRANSIENT_LOCAL` 地图，并提供 `RELIABLE` 的规划心跳。新版显示端和记录端请求可靠心跳。心跳与地图回调独立，便于分别观察两个 QoS 变化。

地图发布者的旧版是能发布 `nav_msgs/msg/OccupancyGrid` 的受控探针。新版在 Nav2 模式使用已安装的官方 `nav2_map_server` 二进制。测试配置并激活节点，再用成功的 `LoadMap` 请求触发新地图发送。测试地图是生成的 2×2 栅格。其它三节点为实验探针。见 [Nav2 Jazzy 地图服务源码](https://github.com/ros-navigation/navigation2/blob/jazzy/nav2_map_server/src/map_server/map_server.cpp)。

## 从采集包离线复跑

以下命令使用同一对端点快照和同一组必要订阅约束。只需要 Node.js。

```text
node dist/qos-preflight.js compare --old examples/four-unit/old.json --new examples/four-unit/new.json --plan examples/four-unit/original-plan.json --against examples/four-unit/recommended-plan.json
node dist/qos-preflight.js suggest --old examples/four-unit/old.json --new examples/four-unit/new.json --plan examples/four-unit/original-plan.json --json
node dist/qos-preflight.js verify --old examples/four-unit/old.json --new examples/four-unit/new.json --plan examples/four-unit/recommended-plan.json --observed examples/four-unit/recommended-observed.json
```

原顺序是显示端、规划端、地图发布者、记录端。显示端先升级会在 S1 让可靠订阅遇到尽力发布，规划端随后升级会在 S2 请求旧地图发布者无法提供的持久性。推荐顺序把地图发布者与规划端提前，按推荐顺序单独运行 `check` 会返回 0。故意将 `--observed` 替换成 `examples/four-unit/original-observed.json` 时，`verify` 应在 S1 报告实际部署和推荐计划不符。

## 复跑真实收发

在隔离的 Jazzy / Fast DDS 环境中安装官方 `ros-jazzy-nav2-map-server` 后运行：

```text
python3 scripts/release_ros_case.py --cli dist/qos-preflight.js --out evidence/live/new-four-unit-run --map-publisher nav2
```

脚本默认使用独立域 86 和本机发现范围。目录必须不存在。它运行官方兼容判定对照，先采集一遍原顺序，再执行工具推荐的顺序，检查每一阶段的观测状态及有无收发。没有 Nav2 时可以使用 `--map-publisher probe` 运行纯 ROS 2 对照，结果会标明发布者类型。当前发行的实际运行数据见 [验收汇总](../evidence/four-unit-release.json)。

实验验证的是受控双主题场景，不代表外部真实部署、跨主机网络质量、任意 ROS 2 策略或重启全过程无丢包。
