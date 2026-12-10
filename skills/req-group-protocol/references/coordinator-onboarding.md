# 升级旧协调模式

正常启动已改为 [固定监听实例协调](listener-coordination.md)，无需服务地址、服务实例 ID 或账号访问令牌。不要为新使用者运行 coordinator-setup.py，也不要因为缺少 coordinator.json 阻止监听。

- 新事实源：创建时绑定当前实例，六文档回读并注册后台处理。
- 已有未绑定事实源：保留原数据，在确认旧写入方停止、未知结果已核验后，用 listener-binding.py bind-existing 完成一次迁移。
- 已绑定事实源：沿用原实例；换机通过 export-handoff / adopt-handoff，不自动选举。
- 已运行旧 HTTP 服务：先在原运行环境核对旧未知写入与通知，停止旧写入服务，再迁移。start 更新轮询脚本并保留 stage-coordination.legacy.json；旧请求不会自动通过新路径重放。

旧服务配置只用于核对历史未决操作，不能自动生成真实服务地址或凭空补齐访问令牌。详见 [历史服务恢复](stage-coordinator.md)。
