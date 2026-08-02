# V1 实施状态

更新时间：2026-08-03。

## 已有可执行证据

- 纯 Python 协议、安全、存储、Provider 与 Worker 负例测试 37/37 通过。
- 独立仓库、FreeCAD 1.1.3 tag/commit/arm64 DMG SHA-256 锁定。
- 严格协议类型、JSON Schema、SI 十进制定点字符串与语义指纹。
- ProviderContext 最小披露、SemaRef 失败关闭、一个 Manifest 一个 Body。
- 本地 UDS helper 握手、会话密钥、长度分帧、未知字段拒绝。
- macOS Keychain 原生 Security.framework 适配器；测试不写真实 Key。
- DeepSeek 当前 Thinking/tool-call 契约，含 `reasoning_content` 回传链。
- 独立 FreeCAD Shadow 进程完成真实重算、预览指纹、正式等价提交、幂等和 stock FreeCAD reopen。
- Shadow 与主进程只通过继承文件描述符交换 base/request/preview/response；协议不包含用户路径。
- 中文 SemaWorkbench、首页、Agent Dock、同文档“高级 CAD”、手动更新页入口。
- 从纯净 DMG 生成 2.6 GB 单一 `semaCAD.app`；1,832 个 Mach-O 由内向外 ad-hoc 签名并通过严格签名树校验。

## 明确未完成或阻塞

- 2026-08-03 在当前 macOS 26.6 Apple Silicon 机器实测：无网络权限且启用 App Sandbox 的签名 Shadow helper 在 30 秒内未进入 FreeCAD headless 重算，稳定返回 `WORKER_TIMEOUT`。从官方 bundle 复制出的开发包主可执行文件同样停在 `dyld`；因此 GUI 启动和 App Sandbox Shadow 重算均未通过 P0 门禁。实现没有静默降级为无隔离 Worker。官方 `/Applications/FreeCAD.app` Runtime 本身可运行，独立 Shadow 进程测试使用该已信任 Runtime。
- 没有 Developer ID、notarytool profile，因此没有可分发、公证或 Gatekeeper 通过的 DMG。
- 40 项目录已固定，但只有少量核心正负例有真实 fixture；不得宣称达到 85% Beta 指标。
- `edit_sketch` 仍要求稳定的几何别名持久化；当前实现失败关闭。
- 已实现 preview FCStd 到 Coin3D 半透明临时 SceneGraph 叠加；因复制 app 的 `dyld` 阻塞，尚未在最终单一 app GUI 中完成人工视觉验收。
- OpenAI、Anthropic 仅为不联网的预览 mock；自定义 OpenAI-compatible Endpoint 尚未开放。
- 尚未在 macOS 14、15、26 三版本完成安装、升级、回滚和全部官方工作台人工验收。
