# 进程重启后继续复测

Python 3.10+ 标准库负责本机 SQLite 文件，MoonBit 的 `recover` 负责判定。一次升级的每个阶段指定唯一且固定的本地数据库路径。先解压发行包，准备[同一批次的输入](live.md)，按以下形式调用。每次只交一个 window-set，时间和摘要必须对应当前真实采样。

```sh
python scripts/session.py begin --db step1.db --stage 1 --old old.json --new new.json --plan plan.json --criteria rules.json --observed graph.json --window first.json
```

退出码 1 或 2 且操作为 `recheck` 时，把 begin 换成 append，传入下一次新采集的窗口，其他输入保持不变。采样后中断时用 resume 替换 begin，移除 --window，先处理待判定记录。只有收到 `continue` 且退出码为 0 才能继续。禁止在重启时自动调用 begin。输入出错或记录缺失返回 64，保持暂停。

- 每阶段最多一次初检和三次复测。首次未通过后必须连续两次通过。复测只采样，不重新部署。
- 严格历史 `ros2-qos-recovery/v2` 要求同一订阅的发送序号跨窗口唯一，推荐用发布者实例和递增序列组成标签。原始 v1 行为不变。
- 本地事务先保存采样，再计算并保存决定，最后打印结果。终态不重复输出放行。若保存决定后输出前发生中断、输入变化、无效样本卡在 pending 或超过时效，应停下核对现场和数据库，不能新开同一任务绕过历史。
- 数据库与 CLI、阶段及五份输入文件的原始字节绑定。它依赖调用者管理唯一任务路径和可信磁盘，不处理外部部署操作的原子性或恶意修改。

运行 `python scripts/session_test.py dist/qos-preflight.js` 复验三次进程强制退出、配置变化、跨窗重放和预算耗尽。测试在临时目录内完成。
