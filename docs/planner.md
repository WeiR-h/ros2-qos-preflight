# 规划器是否按新图改道

在独立 ROS 2 Jazzy / Fast DDS 环境中运行官方 Nav2 map_server、planner_server、NavFn 和静态坐标变换。没有控制器、仿真运动或机器人硬件。地图 80 × 60，每格 0.1 米，起终点固定为 (1.05, 2.05) 与 (6.95, 2.05) 米。代价地图取值 254 的格子视作致命障碍。固定测试无未知格，验证的是路径中心线与硬障碍，不代表完整车身可通行。

| 输入 | 实际采集 | 如何复核 |
| --- | --- | --- |
| A 通路 | 规划成功 | 路径不进入上方侧门 |
| B 直道封闭 | 规划成功且绕行 | 在第 40 行及以上通过侧门，逐段检查障碍与起终点 |
| C 彻底封闭 | Nav2 返回错误码 208，无路径 | 另用独立栅格搜索确认目标确实不可达。一般运行中，规划失败本身不能证明无解 |
| B 图注入 A 路径 | 离线负例 | 即使通信合格也拒绝通过 |
| B 图初次试验 | 未配置膨胀层，路径擦入障碍边缘 | 保留 [原始折线](../evidence/corner-v0.0.29.json)。改用 0.22 米半径和 0.38 米膨胀半径后重采 |

[实测数据](../evidence/planner-v0.0.29.json)保留加载时间戳、动作请求标识、代价地图障碍层、状态、规划点与从请求加载到规划响应的耗时。2026-12-26 使用 Jazzy 的 nav2-map-server、nav2-planner 和 nav2-navfn-planner 1.3.14。真实路径和代价地图接入四单元离线样例时，测试重新生成时间与序号，通信计数是受控输入。

## 复验

发行包内运行 `python scripts/nav_check.py dist/qos-preflight.js`。仅需 Node.js 和 Python。Python 从障碍定义重建地图，用可达性搜索与分段中点检查生成独立预期，MoonBit 使用栅格逐格穿越算法。两者都会检查稀疏折线内部的碰撞。

要重新采样，请在装有上述软件、tf2_ros、rclpy 及消息依赖的 Ubuntu 24.04 隔离目录中，激活 Jazzy，选定空闲域，仅在本机发现。采样会在当前目录写 A/B/C 地图、params.yaml 和 samples.json。

```sh
source /opt/ros/jazzy/setup.bash
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_DOMAIN_ID=91 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
python3 /path/to/scripts/nav_collect.py
```

## 启用方式

在[更新规则](map.md)的 map 内加入 path，包含 grid、start、goal。grid 为从底到顶排列的字符串行，点号可行，井号阻塞，宽高各 1 至 256。点为以左下角为原点的栅格坐标，起终点按所在单元格核对。采集端需先统一地图坐标系、分辨率与原点。

在 update 中加入 planning，包含同一 request、当前代价图的 grid、completed_ms、result 与 points。成功用 success 与最多 8192 个点，明确无路用 no_path 与空数组。完整样例见 [example_data](../scripts/nav_check.py)。只有收到本次地图后、窗口结束前的有效结果才能确认通过。未启用时路径不参与通信判定。重启后丢失设置、路径证据过期或缺失时不得放行。
