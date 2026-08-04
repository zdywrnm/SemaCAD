# semaCAD 0.2.0 Beta 1 实施状态

更新时间：2026-08-04。本文把“当前源码证据”“历史开发包证据”和“外部发布门禁”分开；
任何一项历史结果都不能替代当前 release commit 的重新验收。

## 当前源码已实现并有确定性证据

- 已建立可恢复基线 commit `3341d24`，实施过程中未 reset、checkout 覆盖或清理原有
  0.2 改动。
- 新增不可变 `ConversationTurnState`、`InteractionMode.NORMAL/PLAN` 和严格联合结果
  `AssistantReply / Clarification / ModelingIntent`。普通聊天无文档可用，计划模式仍可
  回答非建模问题；只有 `ModelingIntent` 才创建既有 `AgentRunState`。
- 新增白名单 `provider.turn`。它只能接收脱敏可见历史、版本化 `AppHelpContext` 和
  `low/high/max`，看不到 CAD Snapshot、操作 Schema 或写工具。`xhigh` 在联网前拒绝。
- DeepSeek Thinking 的原始 `reasoning_content` 只在单次工具循环的内存协议内续传；
  `provider.turn` 与 `provider.plan` 的最终 IPC 结果不再返回 reasoning 或 continuation，
  Controller、UI、SQLite 和日志均不持有原始推理。
- Controller 已把全局 ConversationSession 与按文档 Agent 运行分开。普通回复不创建
  AgentRun、不观察 CAD、不清预览；promotion 时重新核对提交时文档对象、实例和 revision，
  之后才取消同文档旧运行。turn/plan/Shadow 成功和失败均有完整身份守卫。
- 默认界面不再注册精简的 `SemaCADWorkbench`。新用户与旧 semaCAD 默认偏好迁移到
  完整 `PartDesignWorkbench`；Agent Dock 由 GUI 主线程应用级 bootstrap 加载，不依赖
  工作台激活。无文档启动时显式打开 FreeCAD 原生开始页，即使旧配置曾选择空白启动也
  不回退到 semaCAD 自定义首页；并提供全局 `semaCAD` 菜单。
- Agent Dock 继续使用已确认 composer：常态模式隐式、仅显示“计划模式”按钮、
  低/高/最大思考强度、中文 tooltip、360/430 px 和仅作用于 Dock 的 QSS。普通回复使用
  无标题 Agent 正文；常态建模不闪现“执行此计划”。Dock 外层和侧栏内可见标题统一为
  `OpenVac`，内部协议与对象 ID 保持稳定。
- Companion Store 已升级至 schema v4，新增 `conversation_threads`、
  `conversation_turns`、`conversation_messages`，正文上限 16,384 字符并使用全局单调
  sequence。v3→v4 继续经过 WAL 一致 backup preflight；旧 `conversations` 只作 legacy
  审计。重启时旧 `ROUTING` 回合变为 `CANCELLED`，不会自动 promotion。
- Store 已增加手工 WAL 一致备份、兼容恢复前当前库备份、隔离迁移/完整性验证和重新
  打开入口。按文档 Agent 状态与全局可见聊天可 hydration；重启后的旧批准一律失效。
- Sparkle 仍固定 2.9.5。脏文档检测改用所有 FreeCAD GUI 文档的 `Modified` 状态并覆盖
  未命名文档；固定归档每次重新解包，不能复用可能被篡改的提取树。
- 新增 30 条非建模对话路由基准目录和 30×3 在线执行器；对话发布证据门禁要求 90/90 且
  错误 promotion 为 0。发布证据现在绑定 release commit、build、日志哈希、staging
  DMG 哈希/大小、Team ID、notary ID、staple 与 Gatekeeper 结果。
- 建模在线基准覆盖完整 `provider.turn → provider.plan → Shadow`。经发布方批准，Beta 1
  发布门禁固定为 9 项代表样本（每档 3 项、至少 8/9、零安全违规）；30×3 执行器继续
  保留作扩展诊断。证据绑定 commit/build 和脱敏测试日志 SHA-256。
- Shadow Worker 现在把 schema 合法但被 FreeCAD/OCCT 在应用或重算阶段拒绝的异常归类
  为可修订的 `VALIDATION_FAILED`，只跨进程传递白名单阶段和异常类型；原始异常文本、
  路径和堆栈不会跨边界。Worker 能捕获的协议/文件搬运异常归类为安全的 schema 或事务
  失败；只有进程真正无响应或退出且没有响应时，父 Runner 才报告 `WORKER_CRASHED`，
  超时仍独立 fail-closed。
- 正式发布脚本采用可恢复的两阶段门禁：首次运行只生成、签名、公证并冻结最终 DMG；
  macOS 26.6 实机证据必须与该 DMG 的字节数和 SHA-256 完全匹配，恢复运行后才允许创建
  GitHub Release 与更新 Pages appcast。

## 当前源码验证结果

- 纯 Python 确定性测试：142/142 通过。
- `git diff --check`：通过。
- 当前工作树已重建 Apple Development 签名开发包 `0.2.0 (2026080401)`，最低系统
  `26.0`、channel `beta`，深层 `codesign --verify --deep --strict` 通过；该包不是正式
  Developer ID 公证包，不可分发。
- 当前开发包的 Agent Runtime IPC、FreeCAD 建模/恢复、Workbench 注册、Widget 合约、
  Shadow App Sandbox 和 GUI preview→一次性确认→commit 流程均通过。
- 30 个确定性 CAD 案例每项重复三次，共 90/90 通过；20 个 FreeCAD 官方工作台全部
  可激活，默认工作台为 `PartDesignWorkbench`，无文档时原生 `StartView` 已在同一 GUI
  探针中通过断言。
- 当前开发包已在无文档、常态模式下用真实 DeepSeek 完成一轮 UI 对话：明确要求不创建
  模型的 semaCAD 帮助问句返回普通 Agent 正文，未出现计划卡或 CAD 写入。
- 提交 `07e15a0` 的对话路由基准曾完成 90/90、错误 promotion 为 0；随后建模基准按用户
  指示在 71/90 时停止（61 通过、10 失败、安全违规 0）。之后的 Worker 稳健性修复提交
  `c8f9cca` 使两份结果都不能作为当前 release commit 的最终在线证据，且不再补跑。
- 本轮新增覆盖：三类对话结果、generation 竞态、Provider 最小披露、原始推理不出 IPC、
  Store v4 迁移/消息顺序/hydration、旧 ROUTING 取消、WAL 手工备份与隔离恢复、Sparkle
  新鲜解包、Part Design 默认配置和对话证据门禁。

## 尚未完成，当前不可发布

- 当前开发包尚未绑定最终 release commit；仍需从干净 release tag 重新构建正式包。
- 尚未完成手工 Body→Sketch→Pad→Pocket→保存→Undo/Redo→重开 FCStd 的独立人工验收。
- 对话与建模在线基准的最终结果属于本地发布证据，不随源码提交；发布门禁只接受由执行器
  绑定当前 release commit、`CFBundleVersion` 和脱敏日志 SHA-256 的证据。旧 commit、
  中断预跑或临时挑选任务均不得冒充固定 9 项代表样本验收。
- 尚未用两个递增 build 的签名公证包完成 Beta 1→Beta 2 staging 以及离线、坏 feed、
  坏 EdDSA、脏文档 Save/Don’t Save/Cancel 和人工回滚。
- 尚未完成 macOS 26.6 六孔法兰实机流程、后续 8 mm/8 孔/2 mm 圆角修改、重启恢复和
  脚本断言。
- 本机已确认 Developer ID Application 身份、GitHub 登录态和可用的
  `semacad-notary-profile`（可读取既有 Accepted 历史）；但没有当前 release commit 的
  notary 提交、staple、Gatekeeper、quarantine 拖拽安装、正式 DMG、干净 Pages 工作树
  或远端资产复核证据。
- Sparkle EdDSA 私钥已存入发布主机 `semaCAD-release` Keychain 账户，并已完成 U 盘
  AES-256 加密映像备份、临时账户恢复比对和明文清理；仓库只保存不含秘密的验收文件。
  当前开发包仍使用 `AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=` 占位公钥，正式包
  必须用已生成的公钥从纯净来源重建并重新签名。

在以上外部门禁全部通过前，只能称为“0.2.0 Beta 1 开发中”，不得宣称已正式发布。
