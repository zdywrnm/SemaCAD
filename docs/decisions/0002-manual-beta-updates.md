# ADR-0002：初始 Beta 使用完整 DMG 手动更新

状态：已接受

## 决策

首个 Beta 不集成 Sparkle、不生成增量包，也不自研 updater。用户主动检查版本后进入官方 HTTPS 下载页，退出 semaCAD 并用完整、签名、公证的 DMG 替换应用。

下载页保留当前版本和前两个已公证版本。Companion Store 每次迁移前生成按 build 标记的备份，紧邻上一版可选择旧备份完成回滚。

## 原因

FreeCAD/Qt/Python/插件形成大量嵌套 Mach-O。先稳定签名、公证、脏文档退出和版本矩阵，再评估应用内更新，风险更可控。
