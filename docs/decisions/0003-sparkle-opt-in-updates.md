# ADR-0003：使用 Sparkle 2 提供可选自动更新

状态：已实现，待 staging 与发行验收

## 决策

semaCAD 将集成经过精确版本和摘要锁定的 Sparkle 2，不自研具有应用替换权限的
updater。保留用户主动触发的“检查新版本”，并在首次询问许可后允许定期后台
检查。0.2.0 Beta 1 不允许静默下载；下载、安装和重启始终由用户确认。安装重启
前必须提示用户，并阻止在存在未保存 CAD 文档时静默退出。

首个实现只分发完整 Apple Silicon 更新包，不生成 delta。更新包必须同时满足：

- HTTPS appcast 与 HTTPS 下载地址；
- semaCAD Developer ID 签名和 Apple 公证；
- Sparkle EdDSA 更新签名；
- 单调递增的 `CFBundleVersion`；
- 兼容当前 Companion Store schema，迁移前生成 build 标记备份。

EdDSA 私钥只保存在发布者 Keychain 或发布 CI 的受控 secret 中，不进入仓库、
App、日志或 appcast；App 只嵌入公钥。Agent Runtime、模型供应商和 Shadow
Worker 都不能触发、批准或修改更新。

下载页继续保留当前版和前两个已公证版本，以支持人工回滚。自动更新失败不得
破坏当前可启动 App，也不得删除用户文档、checkpoint 或 Companion Store。

## 已实现

- 固定 Sparkle 2.9.5 归档大小和 SHA-256；
- 主线程 ObjC++ 桥使用 `SPUUpdater` 的显式 host/application bundle 初始化器和
  `SPUStandardUserDriver`；FreeCAD launcher 的实际进程不具备可用 main bundle，
  因此不能采用只针对 main bundle 的 `SPUStandardUpdaterController`；
- 非沙箱拓扑移除 Installer/Downloader XPC Service，保留并签名 Autoupdate、
  Updater.app、Framework、桥与主 App；
- 固定 beta feed、每日检查、禁用系统画像/JavaScript/自动安装并强制签名 feed；
- Python 只暴露窄桥，Agent Runtime、Provider 和 Shadow Worker 无更新权限；
- FreeCAD 原生关闭流程负责所有打开、未命名和编辑中文档的保存/不保存/取消；
- 发布脚本只在不可变 Release 资产远端大小和哈希匹配后更新 Pages appcast。

## 剩余发行门禁

- 确定正式 HTTPS appcast 和发布资产地址；
- 生成并备份 Sparkle EdDSA 密钥，记录公钥轮换流程；
- 覆盖手动检查、用户拒绝、无更新、下载失败、签名失败、离线、脏文档、安装、
  重启、升级迁移和回滚测试；
- 用两个递增 build 完成签名、公证、staple、Beta staging 更新和人工回滚；
- 完成 macOS 26.6 实机验收。macOS 14/15 是后续独立兼容里程碑。

在这些门禁全部完成前，不得发布 0.2 或把 Beta 间更新标记为已通过生产验收。

## 原因

Sparkle 使用 Apple Code Signing 与 EdDSA 验证更新，并处理应用替换、权限、
quarantine 和原子安装。复用成熟更新框架比在 Python/Qt 层自行下载并替换
`/Applications/semaCAD.app` 更容易审计和失败关闭。

实现依据：[Sparkle 2 官方文档](https://sparkle-project.org/documentation/)和
[安全与可靠性变更](https://sparkle-project.org/documentation/security-and-reliability/)。
