# 升级迁移与停止清理

升级 skill、重启旧实例、排查迁移失败或清理状态时读取本文件。使用 `start.sh` 和 `stop.sh` 作为入口；保留原账号、群 ID、监听聊天及数据目录。处理写入绑定、旧群迁移或换机时，另读 req-group-protocol 的 [固定监听实例协调](../../req-group-protocol/references/listener-coordination.md)。清理须保留 writer-instance、writer-retired、writer-adoption、writer-binding-setup、binding-journal、writer-coordinator 和 stage-cache；这些是身份、迁移和原操作证据，不是可删除缓存。

## 升级迁移

1. 更新依赖后先停止原监听，再在原聊天重新执行启动命令。已加载的旧守护不会热更新；启动在改写 target、brief、队列及发布事实源前检查运行包。旧包仍加载时直接阻塞，先完成停止。
2. 启动自动执行 `state_lifecycle.py migrate`。首次将无版本数据视为 schema 0，迁到 schema 1；以后以 schema 和实际安装包内容摘要判断是否需要迁移。未知 schema 拒绝启动，避免旧 skill 覆盖新数据。同一 watch root 的启动和离线清理串行。
3. 校验账号与群身份、JSON/NDJSON 格式、任务及发送凭据。损坏数据直接报具体文件，保留原件，不跳过坏行后声称迁移成功。
4. 迁移前保存将修改文件的原字节、原 hash、写入计划到 `migration-backups/<transaction>/`，再持久写 `migration.json`。每次原子替换后登记进度。中断后用同一安装包再次启动，继续同一事务；检测到迁移期间数据发生额外变更则阻塞核查，不能回滚覆盖新证据。备份与迁移记录权限为目录 700、文件 600。
5. 旧 cursor 仅在缺少 `acknowledged.json` 时转换一次。已有 messageId 去重记录始终优先；保留迟到事件、任务状态、原 operation ID、快照、结果、活动唤醒及发送回执。`prepare_restart` 恢复积压；有活动唤醒时保留其 claim，沿原聊天/原 token 核对，不能重投不明结果。
6. 迁移报告列出未知副作用和缺少 checkpoint/issue_review 的旧任务，按原凭据核对并补记实际处理结果。不会伪造缺失证据或把任务改为成功。迁移不重发群消息、不重新写事实源、不重新推进阶段。
7. 启动后由原历史同步水位继续补缺口，失败保留水位并按既有退避重试。迁移完成只表示本地数据兼容；上线还须通过长连、聊天接手及发布核验。更早的漏触发窗口按 [files.md](files.md) 的「升级与漏触发修复」明确范围后补查，不全量重放历史。

状态通过 `status.sh --json` 的 `state_version`、`migration`、`cleanup` 查询。升级前只检查计划可运行：

```bash
python3 <skill>/scripts/state_lifecycle.py migrate --watch-dir <实例目录> \
  --runtime <install-runtime.py返回的目录末级20位摘要> --dry-run
```

`migration.audit.tasks_needing_review` 和 `needs_review` 是恢复待核对清单，不是重执行授权。报告仍有记录时，保留这些记录，按任务交接与副作用核验规则逐项处理。

## 停止触发数据清理

本人发送 `/停止监听` 或执行 `stop.sh`，都会持久记录停止意图和清理请求。群口令直接由守护处理，无需模型唤醒。停止口令的真人与账号校验保持协议规则。

清理进程等待守护、过滤进程、桥接和租约持有者退出；探测被拒绝也视为尚未退出。群停止路径最多后台等待 55 秒，显式 stop 最多等待 5 秒。仍有进程或迁移进行中则记录 `cleanup.status=deferred`。停止本身不因清理失败而失败；下次启动在接管队列前重试。清理尚未完成时不要报告“数据已全部清空”。

| 数据 | 自动策略 |
| --- | --- |
| `.members.json`、`.recent.json` | 停止后删除；启动可从服务端重建 |
| `watch.log`、`codex-bridge.log` | 停止后压缩到 `log-archive/`，核对压缩内容与原文一致才移除原日志；重复执行复用同一内容 hash |
| 压缩日志 | 各保留最新 3 份；超过 30 天且不在最新 3 份中的删除 |
| 迁移备份 | 保留最近 2 次已完成备份；更旧且超过 30 天的删除。未完成或无完成标记的备份一直保留 |
| transcript、events、ack、任务、快照、唤醒、结果、outbox、历史水位及停止标记 | 保留原路径及内容，保证重启补处理、防重、核对及审计 |
| 事实源初始化/写入日志、共享协调账本、七份钉钉文档 | 保留；客户端停止不删除跨机器共享数据或远端文档 |
| 运行包、未知临时文件（如 `fact-source.json.tmp`） | 保留；可能仍被其他实例、旧唤醒命令或不明写入结果引用 |

业务证据目前不自动按年龄删除，也不移动到当前读取链路无法访问的归档目录。停止是可恢复操作，不等于注销需求。无需手工删除目录来升级；若要永久销毁业务历史，应先单独确定需求退役与保留范围，不能用本清理命令替代。运行包的全局回收也需完整跨实例引用核对，本机制不猜测其可删性。

预览及重试清理（均不调用钉钉接口）：

```bash
python3 <skill>/scripts/state_lifecycle.py cleanup --watch-dir <实例目录> --dry-run
python3 <skill>/scripts/state_lifecycle.py cleanup --watch-dir <实例目录> --wait 5
```

结果 `complete` 表示本表允许的清理动作完成；`deferred` 表示等待退出或恢复，退出码为 2；校验/磁盘异常返回 1，并尽量记录可重试错误。清理只作用于所选实例，`stop.sh --all` 逐实例执行。
