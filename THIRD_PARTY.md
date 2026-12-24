# 第三方组件

- 编译后的 `dist/qos-preflight.js` 包含随 MoonBit `1.0.0-rc3+59b6157b9` 工具链提供的核心库代码。上游为 [moonbitlang/core](https://github.com/moonbitlang/core)，其 [Apache 2.0 许可证](licenses/MoonBit-core-LICENSE.txt) 与 [NOTICE](licenses/MoonBit-core-NOTICE.txt) 随包提供。
- Node.js 是运行依赖，ROS 2 Jazzy、Fast DDS、rclpy 和 Python 只用于采集、对照或实验。发行 ZIP 不内置这些运行环境。

- 原生发现观察器使用 [OJII3/ros2-mbt 0.17.0](https://mooncakes.io/docs/OJII3/ros2-mbt@0.17.0)（MIT）。构建脚本从 Mooncakes 获取原始 ZIP 并验证摘要，不修改源码，不随项目分发依赖或原生二进制。[早期 0.15.2 实验](evidence/bridge-v0.0.17.json)使用过本地 UDP 接口适配。
