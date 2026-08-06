<!-- sparkle-sign-warning:
IMPORTANT: This file was signed by Sparkle. Any modifications to this file requires updating signatures in appcasts that reference this file! This will involve re-running generate_appcast or sign_update.
-->
# semaCAD 0.2.0 Beta 1

首个面向 macOS 26、Apple Silicon 的 0.2 Beta 版本。

## 主要变化

- 默认使用完整 FreeCAD Part Design 工作台与原生开始页，右侧常驻 OpenVac。
- OpenVac 默认支持普通聊天、semaCAD 使用帮助和 CAD 教学；只有明确的建模请求才进入安全建模链。
- 新增计划模式、三档思考强度、连续时间线和新版 composer。
- 建模操作继续经过本地计划、Shadow 试算、预览与一次性确认；确认前不会写入当前文档。
- 新增文档变化后的预览失效与持续自动重算，避免把旧批准用于新文档状态。
- Companion Store schema v4 恢复全局对话、按文档运行、安全事件和 checkpoint。
- 集成 Sparkle 2.9.5；默认每日检查 Beta 更新，但下载、安装和重启均由用户确认。

## 安装说明

- 仅支持 macOS 26 或更高版本的 Apple Silicon Mac。
- 0.1.0 升级到 0.2.0 需要手动下载安装；安装 0.2.0 后，后续 Beta 可使用应用内更新。
- 这是 Beta 软件。操作重要 FCStd 文档前请保留独立备份。
