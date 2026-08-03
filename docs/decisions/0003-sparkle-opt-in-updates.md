# ADR-0003：使用 Sparkle 2 提供可选自动更新

状态：已接受，待实现

## 决策

semaCAD 将集成经过精确版本和摘要锁定的 Sparkle 2，不自研具有应用替换权限的
updater。保留用户主动触发的“检查新版本”，并在首次询问许可后允许定期后台
检查。自动下载可以由用户单独开启；安装和重启前必须提示用户，并阻止在存在
未保存 CAD 文档时静默退出。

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

## 实现门禁

- 确定正式 HTTPS appcast 和发布资产地址；
- 生成并备份 Sparkle EdDSA 密钥，记录公钥轮换流程；
- 将 Sparkle Framework、Updater helper/XPC 从内向外纳入 Developer ID 签名；
- 为 Qt/FreeCAD 主程序增加窄的本地 updater 适配层；
- 覆盖手动检查、用户拒绝、无更新、下载失败、签名失败、离线、脏文档、安装、
  重启、升级迁移和回滚测试；
- 重新完成公证、staple、Gatekeeper 和 macOS 14/15/26 干净安装验证。

在这些门禁全部完成前，产品仍只显示当前真实存在的手动下载页行为，不得把
“自动更新”标记为已交付。

## 原因

Sparkle 使用 Apple Code Signing 与 EdDSA 验证更新，并处理应用替换、权限、
quarantine 和原子安装。复用成熟更新框架比在 Python/Qt 层自行下载并替换
`/Applications/semaCAD.app` 更容易审计和失败关闭。

实现依据：[Sparkle 2 官方文档](https://sparkle-project.org/documentation/)和
[安全与可靠性变更](https://sparkle-project.org/documentation/security-and-reliability/)。
