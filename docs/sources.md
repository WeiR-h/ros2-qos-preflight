# 分发布源交付验证

在 live、live-set 和 recover 的订阅记录中，用 sources 数组替换 sent 和 received。要求两个及以上发布单元时，只有合计值会返回未知。单源旧记录仍按原规则处理。可运行的输入见 [source_case.py](../scripts/source_case.py)。

每条来源提供 unit、endpoint、origin、gid、epoch、sent、received。可信采集器从部署清单取得原始数据源 origin，转发时保留该值，从观测快照取得 16 字节发布端 GID，记录本次进程代次 epoch。发送与接收均保留原消息标签，格式为 小写GID@代次@阶段@窗口开始毫秒@序号。不得给缓存或历史消息重新贴标。工具不能独立认证部署清单或识别伪造的来源声明。

逐源取收发序号交集并去重，每个来源单独满足 minimum 和 min_percent 才计入 min_publisher_units。发布单元和原始来源各计一次。缺失身份、重复来源、错误阶段、代次或过期窗口返回未知，已确认交付不足则暂停。仅退出码 0 允许继续。验收命令为 python scripts/acceptance.py --cli dist/qos-preflight.js。
