# V1 实施状态

更新时间：2026-08-03。

## 已有可执行证据

- 纯 Python 协议、安全、存储、Provider 与 Worker 负例测试 45/45 通过。
- 独立仓库、FreeCAD 1.1.3 tag/commit/arm64 DMG SHA-256 锁定。
- 严格协议类型、JSON Schema、SI 十进制定点字符串与语义指纹。
- ProviderContext 最小披露、SemaRef 失败关闭、一个 Manifest 一个 Body。
- 本地 UDS helper 握手、会话密钥、长度分帧、未知字段拒绝。
- macOS Keychain 原生 Security.framework 适配器；测试不写真实 Key。
- DeepSeek 当前 Thinking/tool-call 契约，含 `reasoning_content` 回传链。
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
- 30 个确定性结构冒烟正例（10 个新零件、20 个既有 FCStd 参数修改）各连续
  在无网络沙箱 helper 中重放三次，共 90 次结果指纹一致；当前机器冷进程
  P50 0.2974 秒、P95 0.3427 秒。
- 40 项 Beta 目录中的 10 个负例均已实现，并绑定到可执行测试证据；未确认、
  过期基态、重复 IPC、歧义引用、Worker/Provider/版本失败和第三方依赖均失败关闭。

## 明确未完成或阻塞

- 没有 Developer ID、notarytool profile，因此没有可分发、公证或 Gatekeeper 通过的 DMG。
- 40 项目录已固定且负例已齐；20 个多样化既有 FCStd 和 10 个覆盖完整 L2
  能力的新零件正例仍未全部实现。当前 30 项结构冒烟集不能代替自然语言 Agent
  基准，因此不得宣称达到 85% Beta 指标。
- `edit_sketch` 仍要求稳定的几何别名持久化；当前实现失败关闭。
- 已实现 preview FCStd 到 Coin3D 半透明临时 SceneGraph 叠加；最终 App 本身已
  通过视觉启动检查，但真实预览差异叠加仍需在 GUI 内完成人工验收。
- OpenAI、Anthropic 仅为不联网的预览 mock；自定义 OpenAI-compatible Endpoint 尚未开放。
- 尚未在 macOS 14、15、26 三版本完成安装、升级、回滚和全部官方工作台人工验收。
