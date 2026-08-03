# semaCAD 0.1.0 macOS 发行证据

记录日期：2026-08-03。本文记录本机完成的 Developer ID、公证和 Gatekeeper
证据，不替代 macOS 14/15/26 干净安装、升级、回滚和真实 Beta 用户验收。

## 最终候选产物

- App：`dist/semaCAD-0.1.0.app`
- DMG：`artifacts/semaCAD-0.1.0-macOS-arm64.dmg`
- DMG 大小：`1,736,596,848` 字节
- staple 后 DMG SHA-256：
  `205aaa3481cc075e1e9538e86b0d48817c3653d112ac37237a20596bdc13d9c7`
- Bundle ID：`com.semacad.desktop`
- 版本：`0.1.0`
- Developer ID：`Developer ID Application: dingyi zhao (MRDBK9Y6TF)`
- Team ID：`MRDBK9Y6TF`

## Apple 公证

- 最终 Submission ID：`bac47c7c-6f09-46fb-bb8b-275ba5813537`
- Apple 状态：`Accepted`
- 状态摘要：`Ready for distribution`
- 公证问题：`issues = null`
- Apple 记录的上传前 DMG SHA-256：
  `e2cdde347906ffa618b4d8bdd20acb6f78f70e6ec1f5784eab1806b0db758aee`
- 公证日志：
  `artifacts/notary-log-bac47c7c-6f09-46fb-bb8b-275ba5813537.json`

`stapler staple` 与 `stapler validate` 均成功。DMG 的 `codesign` 输出包含
Developer ID、secure timestamp 和 `Notarization Ticket=stapled`；DMG 的
Gatekeeper 评估为 `accepted / source=Notarized Developer ID`。

只读挂载 DMG 后，内部 `semaCAD.app` 再次通过严格签名树校验、正式元数据校验
和 Gatekeeper 执行评估，结果同为 `accepted / source=Notarized Developer ID`。

## 流水线纠正记录

首次 Submission `0cce1c16-8a40-4b4c-b577-2deba4b956b9` 也被 Apple 接受，
但首次 DMG 容器自身没有 Developer ID 签名，导致最终 `spctl --type open`
返回 `source=no usable signature`。该文件仅作为审计备份保留为：

`artifacts/semaCAD-0.1.0-macOS-arm64.accepted-unsigned-stapled.dmg`

它不是分发产物。`scripts/create_dmg.sh` 现已强制要求 Developer ID Application
身份，并在公证前签署及验证最终 DMG 容器；测试覆盖该顺序，防止再次回归。

## 尚未完成的外部门禁

- macOS 14、15 的干净下载、安装、首次启动、升级和人工回滚。
- 当前 macOS 26 上带真实下载 quarantine 属性的人工拖拽安装和完整手工 CAD 遍历。
- 至少一名真实机械 CAD Beta 用户试用。
- 正式 HTTPS 下载页及当前版本和前两个已公证版本的回滚资产。

