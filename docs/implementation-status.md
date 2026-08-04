# semaCAD 0.2.0 Beta 1 实施状态

更新时间：2026-08-04。状态仅表示当前分支和本机开发签名包，不等同于正式发行。

## 已实现并有当前证据

- 新增不可变 `AgentRunState` 和纯应用服务，覆盖计划/直接模式、三档推理、完整阶段、
  generation/document/base 守卫、candidate/provider/harness revision、一次性预览批准、
  取消、修订与过期回调丢弃。
- Controller 已接入活动任务范围内的 FreeCAD 文档观察、1.5 秒稳定窗口、持续自动
  重算和内部 mutation scope。手工变化立即废弃旧 manifest、预览、覆盖层与批准。
- Agent Dock 已改为 v4 单栏：`Sema Agent`、连续安全时间线、底部固定 composer、
  计划/直接模式、低/高/最大，同一卡片完成计划、试算和批准；无旧四 Tab。
- DeepSeek 合约严格接受 `low/high/max`，拒绝 `xhigh` 和未知值；每轮显式传递
  `reasoningEffort`，工具续传保留当次 `reasoning_content`，UI/Store 不保存原始推理。
- Companion Store schema v3 包含 `agent_runs` 和 `agent_events`。显式首启 preflight
  使用 SQLite backup API 备份 WAL 一致视图，记录 schema/build/hash/integrity 后再
  事务迁移；Store 构造函数不再承担迁移。旧 conversations 保留并生成脱敏 legacy 事件。
- Sparkle 固定为 2.9.5、15,557,500 字节、SHA-256
  `015336b601493e05c237964954bff6191370003d94edefe663724c88840d73cc`。
  FreeCAD 非标准 launcher 不能使用只认 main bundle 的 `SPUStandardUpdaterController`；
  主线程 ObjC++ 桥改用官方 `SPUUpdater` 显式 host bundle API 和标准 user driver。
  Python 只暴露初始化、检查、
  定检设置、脏文档同步和恢复重启。非沙箱包不含 Installer/Downloader XPC Service。
- 版本、build、channel、最低系统和更新公钥在构建/发布脚本中均为必填；开发包为
  `0.2.0` / `2026080301` / `beta` / `macOS 26.0` / arm64。CLI 与 Workbench 均显示
  `semaCAD 0.2.0`。
- 发布编排按“门禁 → 嵌入/签名 → DMG 公证/staple → 冻结 hash → EdDSA appcast →
  不可变 Release → 远端 hash/大小校验 → 最后 Pages appcast”执行，并保留最多三版、
  禁止 delta。缺少外部验收证据会在任何上传前失败关闭。

## 本轮验证结果

- 纯 Python 确定性测试：115/115 通过。
- Agent Runtime IPC：`AGENT_RUNTIME_IPC_OK`。
- FreeCAD 建模、checkpoint 恢复、原生草图编辑与 L2 能力：通过。
- 20 个官方工作台逐个在签名 App 进程中激活：20/20。
- 确定性 CAD 基准：30 个案例各 3 次，90/90；本轮冷进程 P95 约 0.3283 秒。
- 无网络 App Sandbox Shadow helper：`SHADOW_SANDBOX_RECOMPUTE_OK`。
- GUI 提交流程：跨进程 Shadow 指纹、确认前零修改、一次确认、正式提交、dirty、
  只读 checkpoint 和可写恢复副本均通过，输出 `SEMACAD_GUI_COMMIT_FLOW_OK`。
- 开发包深度签名有效，共检查 1,836 个 Mach-O；Sparkle Framework、Updater.app、
  Autoupdate、ObjC++ bridge 和 Shadow Worker 均通过独立签名校验。

## 尚未完成，当前不可发布

- 尚未重新执行 0.2 所需的 DeepSeek `low/high/max` 各 30 个任务，因此没有当前
  81/90、每档 24/30 和零越权写入证据。0.1 阶段的旧结果不作替代。
- 尚未用两个递增 build 的签名公证包完成 Beta 1 → Beta 2 Sparkle staging；无更新、
  离线、TLS/格式错误、错误 EdDSA、关闭定检、脏文档延期和人工回滚仍需真实包证据。
- 尚未完成 macOS 26.6 六孔圆法兰实机全流程和重启后的安全时间线/checkpoint 恢复验收。
- 正式 Sparkle EdDSA 私钥 Keychain 账户、加密离线备份及恢复演练尚无验收文件；当前
  开发包只使用公开的不可发布占位键，发行校验会显式拒绝它。
- 当前 0.2 开发包使用 Apple Development 签名，未使用 Developer ID、未公证、未
  staple、未生成最终 DMG，且未上传 GitHub Release 或 Pages appcast。
- macOS 14/15、Intel、delta、静默安装、远程遥测和新 CAD 操作能力均不属于本里程碑。

0.1.0 的历史 Developer ID、公证与 DMG 证据保留在
`docs/release-evidence-0.1.0.md`，但不能证明 0.2.0 Beta 1 已通过发行门禁。
