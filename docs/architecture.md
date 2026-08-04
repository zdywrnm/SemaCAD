# semaCAD 0.2 架构基线

## 进程与事实源

`semaCAD.app` 的主进程就是包含 FreeCAD Runtime 的 CAD 主进程，而不是连接另一份 FreeCAD：

```text
进程 A：semaCAD / FreeCAD Runtime
  Qt/Coin3D UI + SemaWorkbench + Document Gateway + App::Document
             │                              │
   authenticated local IPC       inherited opaque file descriptors
             │                              │
 Agent Runtime (Python 3.11)          Shadow Worker
             │                  sandbox-local temporary FCStd only
   configured model API

主进程另有一个仅能在 GUI 主线程调用的 ObjC++ Sparkle 桥。它不属于 Agent IPC，
Agent Runtime、Provider 和 Shadow Worker 都没有更新权限。
```

- `App::Document` 是运行时几何和特征的唯一事实源。
- `Document Gateway` 是正式文档唯一写入口。
- `SemaSnapshot` 是可重建的只读派生层。
- 对话、别名、checkpoint 与幂等日志位于 FCStd 外的 Companion Store。
- Agent 和 Shadow Worker 永远不接收正式 Document 句柄。
- Shadow 请求 JSON 不含用户路径；主进程预先打开 base/request/preview/response
  文件描述符并继承给 helper，沙箱只在自身临时目录内看见 FCStd 副本。
- Shadow helper 是独立签名的嵌套 App Sandbox bundle。它使用主 App 内锁定
  Runtime 的 APFS clone view：每个代码文件有独立 inode 和相同的已签名字节，
  存储块写时共享；不使用指向签名边界外的符号链接，也不是另一份用户可启动的
  FreeCAD App。

## 信任边界

模型输出只能形成 `CandidatePlan`。本地 Harness 严格校验并编译不可变 `OperationManifest`，由 Shadow Worker 在 `saveCopy` 临时副本上重放。正式写入同时要求：

1. PreviewBundle 与当前基态匹配；
2. 本地 UI 签发的一次性 ApprovalToken；
3. Document Gateway 内的写入门、提交前 checkpoint 和幂等日志；
4. FreeCAD 短事务重放与正式结果验证；
5. 正式结果与 Shadow 结果指纹一致。

正式提交只改变当前内存 Document 并保留 dirty 状态，不自动覆盖用户 FCStd。

## Agent 运行状态

每次任务由不可变 `AgentRunState` 表示，并同时绑定 `task_id`、`generation`、
`document_instance_id` 和 `base_revision`。Provider、编译和 Shadow 的异步返回必须
同时匹配四项；否则直接丢弃。candidate、provider 和 harness revision 相互独立，
预览批准再绑定当前 generation 与 preview hash。

活动任务期间，文档观察器把手工 CAD 变化立即标为 `STALE`，作废 manifest、预览、
覆盖层和批准；连续稳定 1.5 秒后重算。计划模式回到“执行此计划”，直接模式自动
重新 Shadow。semaCAD 自身的正式提交处在内部 mutation scope 中，不触发自循环。

Provider 的 Thinking 协议只在单次工具续传中临时保留 `reasoning_content`。UI 和
Companion Store 只接收阶段、工具活动、真实耗时与脱敏诊断。

## Companion Store v3

首启显式执行 preflight，Store 构造函数不迁移 schema。preflight 使用 SQLite
backup API 获取包含 WAL 的一致副本，记录来源 schema、目标 build、SHA-256 与
integrity check，再以事务迁移到 v3。较新 schema、损坏、备份/迁移失败时不打开
Store，Controller 仅禁用 Agent；手工 CAD 继续可用。

`agent_runs` 和 `agent_events` 保存按文档组织的安全时间线。密钥、审批令牌、完整
Provider 请求、原始推理和未脱敏异常禁止入库。旧 `conversations` 保留，并迁移成
脱敏 legacy 事件。恢复兼容备份前先创建当前库的一致副本，不做有损原地降级。

## Agent 能力边界

- 只写一个 Part Design Body，并维持单实体。
- 允许通用 Sketcher 与 Part Design 冻结操作集合。
- Agent 新建或编辑的草图必须完全约束。
- 第三方 Addon、外部文档链接、非白名单对象进入依赖闭包时失败关闭。
- 保存、另存为、导出、路径选择、Undo、checkpoint 和正式提交属于本地 L4，不暴露给模型。

## 版本与发布

- FreeCAD 固定为 1.1.3；运行时启动时再校验实际版本和架构。
- 0.2.0 Beta 1 只支持 Apple Silicon 与 macOS 26，发布完整 DMG，不生成 delta。
- Sparkle 固定 2.9.5。FreeCAD launcher 会 `exec` 到 `Contents/Resources/bin`，因此
  `NSBundle.mainBundle` 不是更新宿主；主线程 ObjC++ 桥使用官方的 `SPUUpdater`
  自定义 host-bundle API，并配套 `SPUStandardUserDriver` 保持 Sparkle 标准 UI。
- 主 App 非沙箱，Sparkle Installer/Downloader XPC Service 不进入发行包；
  `Autoupdate`、`Updater.app`、Framework、桥和主 App 由内向外分别签名。
- 0.1.0 必须手动安装 0.2；此后的 Beta 可通过签名 appcast 更新。
- 定期检查默认每日一次，可在设置关闭；不静默下载、安装或重启。
- 安装重启前检查所有打开、未命名和编辑中的文档，并交给 FreeCAD 原生关闭流程。
- Release 禁止 `com.apple.security.get-task-allow`。
- Shadow Worker 的无网络沙箱兼容性是 P0 发布门禁。
