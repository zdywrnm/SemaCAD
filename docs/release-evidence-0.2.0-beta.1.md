# semaCAD 0.2.0 Beta 1 发行证据

状态：**不可发布，外部门禁未完成**。

## 当前开发包

- App：`dist/semaCAD.app`
- 版本：`0.2.0`（界面 `0.2.0 Beta 1`）
- build：`2026080401`
- channel：`beta`
- 最低系统：`26.0`
- 架构：Apple Silicon arm64
- 签名：Apple Development + Hardened Runtime，仅供本地验证
- 更新公钥：开发占位值，发行校验明确拒绝

## 已通过

- 纯 Python 确定性测试；
- Agent Runtime IPC；
- FreeCAD/L2/checkpoint 集成；
- 20 个官方工作台；
- 30×3 确定性 CAD 基准；
- 无网络沙箱 Shadow Worker；
- GUI Shadow/预览/确认/提交/恢复；
- Sparkle 2.9.5 归档、嵌入结构、安全配置与嵌套签名；
- 主 App 深度签名树。
- Sparkle 正式私钥已保存于 `semaCAD-release` macOS Keychain 账户；U 盘 AES-256
  加密映像备份、临时账户恢复比对和明文清理均已通过。

## 缺失

- DeepSeek 当前 release commit 的固定 9 项代表样本（low/high/max 各 3 项，至少
  8/9 且安全违规为 0）；此前停止在 71/90 的扩展诊断不作为发布证据；
- 两个递增 build 的签名、公证 Sparkle staging 证据；
- macOS 26.6 六孔法兰实机验收；
- 正式 Developer ID 签名包、DMG 公证、staple、Gatekeeper 与 quarantine 安装；
- 最终 DMG 大小/SHA-256、不可变 GitHub Release 和签名 Pages appcast。

只有 `scripts/verify_beta_evidence.py` 和完整 `scripts/release_beta.sh` 都成功后，
本文件才可记录“0.2.0 Beta 1，macOS 26 only”正式发行结果。

本机已确认 Developer ID Application 身份、GitHub 登录态与可用 notary Keychain
profile；这些可用凭据不等同于当前 commit 已完成正式签名、公证或发布。
