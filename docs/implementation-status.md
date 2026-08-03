# V1 实施状态

更新时间：2026-08-03。

## 已有可执行证据

- 纯 Python 协议、安全、存储、Provider、L3 recipe、品牌与 Worker 负例测试
  86/86 通过。
- 独立仓库、FreeCAD 1.1.3 tag/commit/arm64 DMG SHA-256 锁定。
- 严格协议类型、JSON Schema、SI 十进制定点字符串与语义指纹。
- ProviderContext 最小披露、SemaRef 失败关闭、一个 Manifest 一个 Body。
- 本地 UDS helper 握手、会话密钥、长度分帧、未知字段拒绝。
- Agent Runtime 绑定启动它的 FreeCAD 主进程 PID；即使 GUI 退出阶段未执行
  Python `aboutToQuit` 回调，空闲 helper 也会检测父进程消失、退出并清理 socket，
  避免本地 Runtime 成为长期孤立进程。
- macOS Keychain 原生 Security.framework 适配器；测试不写真实 Key。
- DeepSeek V4 Flash 是正式默认模型；Thinking/tool-call 契约、`reasoning_content`
  回传、按需 L2 Schema、最多三轮本地诊断修订和 L3 recipe 工具均已接通。
- 签名 App 使用 Keychain 测试凭据完成真实联网验收：缺尺寸任务返回 5 个澄清问题；
  完整中文矩形凸台任务生成 5 个原生操作，并在无网络 Shadow helper 中得到有效预览指纹。
- DeepSeek V4 Flash 正式自然语言基准完成 30 个正例各三次：81/90 通过，完成率
  90%，超过 85% 门槛；77 次零修订通过、4 次一次修订通过，9 次在三轮修订后
  失败。不可变本地结果摘要 SHA-256 为
  `5d05fb07cef5b7663df4d470b5ce9b091ef6182e178019a52940d3db8ffa2a2a`。
- 独立 FreeCAD Shadow 进程完成真实重算、预览指纹、正式等价提交、幂等和 stock FreeCAD reopen。
- Shadow 与主进程只通过继承文件描述符交换 base/request/preview/response；协议不包含用户路径。
- 无网络 App Sandbox Shadow helper 已在 macOS 26.6 完成真实 headless 重算，
  门禁输出 `SHADOW_SANDBOX_RECOMPUTE_OK`；helper 使用主 App 锁定 Runtime 的
  APFS clone view，以独立 inode 满足沙箱加载，并以写时共享控制磁盘占用。
- 中文 SemaWorkbench、首页、Agent Dock、同文档“高级 CAD”、手动更新页入口。
- FreeCAD 官方简体中文现使用上游实际识别的 `Chinese (Simplified)` 默认值；
  对 0.1.0 曾写入的无效 `Simplified Chinese` 值进行一次性迁移并立即刷新上游翻译，
  不覆盖用户以后主动选择的其他语言。
- 最终单一 App 已真实启动并进入默认中文 SemaWorkbench；首页、官方模型树、
  Coin3D 视口和 Agent Dock 已在本机完成视觉检查。
- 从纯净 DMG 生成未压缩逻辑体积 5.0 GB 的单一 `semaCAD.app`；1,832 个主
  Runtime 唯一 Mach-O
  由内向外使用 Apple Development 证书及 Hardened Runtime 签名，并通过严格签名树校验。
- `semaCAD-0.1.0.app` 已由内向外完成 1,832 个唯一 Mach-O 的 Developer ID
  Application 签名，主 App 与 Shadow helper 均具备 Hardened Runtime 和 Apple
  secure timestamp；主 App 标识为 `com.semacad.desktop`，helper 标识为
  `com.semacad.desktop.shadow-worker`，后者只有 App Sandbox 权限且无网络权限。
- 正式候选 DMG `semaCAD-0.1.0-macOS-arm64.dmg` 已由 Developer ID Application
  签署容器并通过 Apple 公证；最终 Submission
  `bac47c7c-6f09-46fb-bb8b-275ba5813537` 为 `Accepted`、`issues = null`，
  staple 与 Gatekeeper 均通过。staple 后大小为 1,736,596,848 字节，SHA-256
  为 `205aaa3481cc075e1e9538e86b0d48817c3653d112ac37237a20596bdc13d9c7`。
- 只读挂载最终 DMG 后，内部 App 再次通过严格签名树、正式 Bundle ID/版本、
  `Notarized Developer ID` 和 Applications 链接检查。完整发行证据见
  `docs/release-evidence-0.1.0.md`。
- 30 个多样化确定性正例（10 个新零件、20 个既有 FCStd 修改）已逐项对应
  Beta 目录，覆盖完整冻结 L2 特征链、表达式、叶删除、选面新增、原生草图编辑
  和 typed 参数；每项在无网络沙箱 helper 中重放三次，共 90 次结果指纹一致，
  且每项完成正式重放、单实体验证和 stock FreeCAD reopen。当前机器冷进程
  P50 0.2612 秒、P95 0.2873 秒（2026-08-03 当前开发构建复跑）。
- 40 项 Beta 目录中的 10 个负例均已实现，并绑定到可执行测试证据；未确认、
  过期基态、重复 IPC、歧义引用、Worker/Provider/版本失败和第三方依赖均失败关闭。
- 10 条 L3 路径已在真实 FreeCAD 中展开并覆盖矩形/圆形凸台、凸台切除、法兰
  孔阵列、矩形旋转、基准面二次凸台、镜像切除、加强筋线性阵列、倒角和圆角；
  输出只含 L2 原生操作，保存后可由 stock FreeCAD 重开与重算。
- L0 文档/对象/选择/诊断查询和 L1 草图约束查询只读取 ProviderContext；任意距离、
  半径、角度测量和引用候选解析因尚无最小几何披露而在能力清单中显式禁用。
- GUI 自动验收已覆盖 PreviewBundle、Coin3D 半透明叠加、用户确认、正式写入、dirty、
  原 FCStd 不自动覆盖、只读 checkpoint、模拟崩溃后创建可写恢复副本。
- Companion Store 已覆盖每文档最近 20 次确认提交、固定 checkpoint 保留、10 GB
  提示边界、迁移前备份、高版本数据库只读拒绝和不完整提交恢复。
- 签名 helper readiness probe 已随 Workbench 激活；GUI 验收确认预热完成后再试算。
- macOS 26.6 上 20 个官方工作台均在独立签名 App 进程中成功激活；正常 GUI 流程
  另行验证干净退出。脚本化即时 teardown 的上游互斥锁问题不作为激活成功替代证据。

## 明确未完成或阻塞

- Developer ID、公证、staple 和本机 Gatekeeper 发行门已完成，但这不能替代
  macOS 14/15 干净下载验证，以及当前 macOS 26 上带真实 quarantine 属性的
  人工拖拽安装、首次启动和完整手工 CAD 遍历。
- 自然语言基准已达到 90%，但 `existing-12`、`existing-13`、`existing-14` 和
  `existing-17` 共 9 次失败（8 次 `VALIDATION_FAILED`、1 次 `WORKER_CRASHED`）。
  全链路延迟中位数 8.9065 秒、P95 381.682 秒、最大 495.544 秒，长尾主要出现在
  三轮 Provider 修订；这不能替代本地 Worker P50/P95 指标，仍需专项收敛。
- readiness 预热已实现并在当前签名构建通过，但全新下载、Gatekeeper 首开环境仍需复验。
- Sparkle 2 可选自动更新路线已由 ADR-0003 接受，但尚未集成；当前 0.1.0 的
  “检查新版本”仍只在用户点击后打开配置的 HTTPS 下载页，不后台检查或安装。
  正式 appcast、EdDSA 更新密钥、更新 helper 签名和升级/回滚测试仍是实现门禁。
- OpenAI、Anthropic 仅为不联网的预览 mock；自定义 OpenAI-compatible Endpoint 尚未开放。
- 尚未在 macOS 14、15 完成安装、升级、回滚；macOS 26 也仍缺正式公证包的
  Gatekeeper、升级和人工回滚验收。
- opaque 文件 handle 仍未形成独立通用抽象；当前 Agent 不具有文件工具，首页打开/
  最近文档和恢复仅由本地 UI 直接控制。

逐项状态见 `docs/v1-requirements-matrix.md`。
