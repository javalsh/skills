# 历史服务恢复

此文件只适用于已经实际运行过旧 HTTP 协调服务、尚有未知结果的群。新启动使用 [固定监听实例协调](listener-coordination.md)，不部署 stage-coordinator.py，不需要 endpoint / coordinator_id / tokens。

旧 stage_client.py、coordinator-setup.py 和服务入口保留供原环境回读历史凭据与测试；listener_stage.py 在进程内复用串行执行及写前日志实现，不启动 HTTP 服务，也不加载旧客户端令牌。

迁移前：

1. 停止新的业务写入；用原账号、原服务状态目录与原 operation_id 核验未知写入、通知 outbox。只做结果回读，不换账号或 ID 重放。
2. sending / needs_review 通知未核对完不能迁移。旧服务无法连接不等于原操作未执行。
3. 记录旧写入方已全部停止及未知结果已核对的实际证据，按 listener-binding.py bind-existing 绑定现有监听实例。保留原阶段、完整历史和服务备份。
4. 各角色更新 skill 后重启原监听并 observe。旧 stage-cache/requests 仍未确认的项产生 needs_review，不直接转交新路径执行。

不要清空旧服务数据、复制状态目录到多台机器或修改协调身份来解除阻塞。原凭据不可恢复时应人工核对，不能宣称升级已自动完成。
