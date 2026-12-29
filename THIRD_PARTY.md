# 第三方组件

- 编译后的 `dist/qos-preflight.js` 和 `dist/qos-verify.js` 包含随 MoonBit `1.0.0-rc3+59b6157b9` 工具链提供的核心库代码。上游为 [moonbitlang/core](https://github.com/moonbitlang/core)，其 [Apache 2.0 许可证](licenses/MoonBit-core-LICENSE.txt) 与 [NOTICE](licenses/MoonBit-core-NOTICE.txt) 随包提供。
- Node.js 是 CLI 运行依赖。Python 用于采集、复验和可选的 SQLite 会话管理。ROS 2 Jazzy、Fast DDS 和 rclpy 仅用于现场采集与对照。发行 ZIP 不内置这些运行环境。
- [Navigation2](https://github.com/ros-navigation/navigation2/tree/jazzy) 1.3.14 的 map_server、NavFn（Apache-2.0 与 BSD-3-Clause）和 planner_server（Apache-2.0），以及 [ros2topic](https://github.com/ros2/ros2cli/tree/jazzy/ros2topic) 0.32.14（包声明 Apache-2.0 与 BSD-3-Clause）均按安装包的 package.xml 核对，作为外部进程运行。仓库保留自制地图、配置、观测结果与实验脚本，不分发这些项目的源码或二进制。

- 原生发现观察器使用 [OJII3/ros2-mbt 0.17.0](https://mooncakes.io/docs/OJII3/ros2-mbt@0.17.0)（MIT）。构建脚本从 Mooncakes 获取原始 ZIP 并验证摘要，不修改源码，不随项目分发依赖或原生二进制。[早期 0.15.2 实验](evidence/bridge-v0.0.17.json)使用过本地 UDP 接口适配。
