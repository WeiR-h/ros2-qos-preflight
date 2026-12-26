# 用公开库驱动两种任务

[demo/handoff](../examples/consumer/host.mbt.in) 只导入 WeiR-h/ros2-qos-preflight。用 Python 管理试验进程和数据输入，MoonBit 库负责选择顺序、审核交付、验图和路径穿越判定。运行 python scripts/host_client.py --save host.js 在临时目录通过 moon add 安装当前版本、编译应用、复算四种过渡与六个规划请求，保存编译产物。发布前可附加 --local 使用相同源码构建测试工作区。所有验证由自动程序执行。

## 采集与边界

[本版原始记录](../evidence/host-v0.0.36.json)由本版源码的独立调用项目采集。Jazzy / Fast DDS 环境下，普通节点按计算出的步骤接替，采集器把每个已结束的窗口送往 audit_stage，实验中的五次审计都通过后才完成升级。此接口按历史窗口结束时刻复验，生产现场应另用可信时钟校验新鲜度。

Nav2 在两个独立进程中分别启动 map_server、planner_server 和静态变换。第一轮起终点格 (9,13) 至 (68,27)，走上方开口。第二轮改为 (11,38) 至 (67,31)，切换为下方开口。每轮都经历直通、绕行、封路。用独立四邻域搜索确认无路，逐段与障碍方格求交复核成功路径。检查对象为中心线。地图加载、代价地图、规划请求标识、路径及响应时间为真实记录，四单元订阅图及心跳为受控输入。

可在独立 Jazzy 环境解压发行包，将编译出的 host.js 置于包根目录，激活 ROS 并限定本机发现与隔离域，在新的试验目录运行 python3 scripts/host_nav.py。需要 Node.js、rclpy、Nav2 map server、planner、NavFn、tf2_ros 和 Fast DDS。脚本在当前目录写入地图、配置和 results.json。

## 可选的请求时序约束

将 criteria.map.path.require_start 设为 true，要求 received_ms < planning.started_ms <= planning.completed_ms <= end_ms，并核对请求与返回路径。试验的收到时间取地图和代价地图均生效时刻，使用同一台机器的毫秒时钟。缺失或过早的 started_ms 返回未知，阻止继续升级。旧数据没有选择这项检查时仍可重放，若提供开始时刻则校验它。任务没有启用 path 时不因规划证据改变原有通信判断。

把 A 的轨迹交给 B，或复用另一请求的结果，应暂停。暂停后仍用原恢复规则，最多复测三次、两次连续全通过才继续。
