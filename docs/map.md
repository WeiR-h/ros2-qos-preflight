# 按请求确认地图更新

原有 live-set 规则保持不变。需要检查新地图时，把 criteria 的 schema 改成 `ros2-qos-criteria-set/v2`，保留 batch 和所有 rules，按以下格式增加一个 map 对象。

```json
{"unit":"planner","endpoint":"map_in","expected":"map-B","deadline_ms":300}
```

为 window-set 增加 update 对象，时间为 Unix 毫秒。以下时间仅用于说明字段。

```json
{"request":"load-18","requested_ms":1000,"event":"load-18","received_ms":1200,"content":"map-B"}
```

采集方提前指定期望内容标识，按加载请求分配唯一序号，关联本次发布与订阅记录，分别写入 sent 与 received。content 必须来自实际接收内容，生产中可用规范化栅格摘要。不要从预期值复制。时间窗内应同时采集请求和响应。判定依赖采集方可信，不能从收发数量推断内容。

- 明确没有请求时传 `{"request":null}`。空数组不再判定静态图断供，结果为未知，不增加恢复次数。缺少 update 也不能放行。
- 有请求且完整观测到超时未交付、错误内容或迟到时失败。观测未结束或无法关联时暂停核查。通信、地图和最终结果分别报告。
- recover 使用 `ros2-qos-recovery/v2`，每次复测要重新发起独立请求。运行 `python scripts/update_test.py dist/qos-preflight.js` 可验证所有示例分支。
