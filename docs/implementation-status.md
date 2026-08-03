# V1 实施状态

更新时间：2026-08-03。

## 已有可执行证据

- 纯 Python 协议、安全、存储、Provider、L3 recipe 与 Worker 负例测试 66/66 通过。
- 独立仓库、FreeCAD 1.1.3 tag/commit/arm64 DMG SHA-256 锁定。
- 严格协议类型、JSON Schema、SI 十进制定点字符串与语义指纹。
- ProviderContext 最小披露、SemaRef 失败关闭、一个 Manifest 一个 Body。
- 本地 UDS helper 握手、会话密钥、长度分帧、未知字段拒绝。
- macOS Keychain 原生 Security.framework 适配器；测试不写真实 Key。
- DeepSeek V4 Flash 是正式默认模型；Thinking/tool-call 契约、`reasoning_content`
  回传、按需 L2 Schema、最多三轮本地诊断修订和 L3 recipe 工具均已接通。
- 签名 App 使用 Keychain 测试凭据完成真实联网验收：缺尺寸任务返回 5 个澄清问题；
  完整中文矩形凸台任务生成 5 个原生操作，并在无网络 Shadow helper 中得到有效预览指纹。
- 独立 FreeCAD Shadow 进程完成真实重算、预览指纹、正式等价提交、幂等和 stock FreeCAD reopen。
- Shadow 与主进程只通过继承文件描述符交换 base/request/preview/response；协议不包含用户路径。
- 无网络 App Sandbox Shadow helper 已在 macOS 26.6 完成真实 headless 重算，
  门禁输出 `SHADOW_SANDBOX_RECOMPUTE_OK`；helper 使用主 App 锁定 Runtime 的
  APFS clone view，以独立 inode 满足沙箱加载，并以写时共享控制磁盘占用。
- 中文 SemaWorkbench、首页、Agent Dock、同文档“高级 CAD”、手动更新页入口。
- 最终单一 App 已真实启动并进入默认中文 SemaWorkbench；首页、官方模型树、
  Coin3D 视口和 Agent Dock 已在本机完成视觉检查。
- 从纯净 DMG 生成未压缩逻辑体积 5.0 GB 的单一 `semaCAD.app`；1,832 个主
  Runtime 唯一 Mach-O
  由内向外使用 Apple Development 证书及 Hardened Runtime 签名，并通过严格签名树校验。
- 30 个多样化确定性正例（10 个新零件、20 个既有 FCStd 修改）已逐项对应
  Beta 目录，覆盖完整冻结 L2 特征链、表达式、叶删除、选面新增、原生草图编辑
  和 typed 参数；每项在无网络沙箱 helper 中重放三次，共 90 次结果指纹一致，
  且每项完成正式重放、单实体验证和 stock FreeCAD reopen。当前机器冷进程
  P50 0.2432 秒、P95 0.2689 秒（2026-08-03 最终开发构建复跑）。
- 40 项 Beta 目录中的 10 个负例均已实现，并绑定到可执行测试证据；未确认、
  过期基态、重复 IPC、歧义引用、Worker/Provider/版本失败和第三方依赖均失败关闭。
- L3 全约束矩形凸台 recipe 已在真实 FreeCAD 中展开、重算、保存和 stock reopen；
  定位孔阵列 recipe 已通过严格参数、稳定选面引用和 Manifest 编译，输出只含 L2 原生操作。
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

- 没有 Developer ID、notarytool profile，因此没有可分发、公证或 Gatekeeper 通过的 DMG。
- 40 项目录的 deterministic fixture 已全部实现，但尚未通过真实 DeepSeek
  自然语言 Agent 跑完 30 个正例各三次；当前只有 1 个真实正例和 1 个澄清负例，
  因此不得宣称达到 85% Beta 指标。
- readiness 预热已实现并在当前签名构建通过，但全新下载、Gatekeeper 首开环境仍需复验。
- OpenAI、Anthropic 仅为不联网的预览 mock；自定义 OpenAI-compatible Endpoint 尚未开放。
- 尚未在 macOS 14、15 完成安装、升级、回滚；macOS 26 也仍缺正式公证包的
  Gatekeeper、升级和人工回滚验收。
- opaque 文件 handle 仍未形成独立通用抽象；当前 Agent 不具有文件工具，首页打开/
  最近文档和恢复仅由本地 UI 直接控制。

逐项状态见 `docs/v1-requirements-matrix.md`。
