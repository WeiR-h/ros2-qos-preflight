# 第三方组件

- 编译后的 `dist/qos-preflight.js` 包含随 MoonBit `1.0.0-rc1+3c0520448` 工具链提供的核心库代码。上游为 [moonbitlang/core](https://github.com/moonbitlang/core)，其 [Apache 2.0 许可证](licenses/MoonBit-core-LICENSE.txt) 与 [NOTICE](licenses/MoonBit-core-NOTICE.txt) 随包提供。
- Node.js 是运行依赖，ROS 2 Jazzy、Fast DDS、rclpy 和 Python 只用于采集、对照或实验。发行 ZIP 不内置这些运行环境。
