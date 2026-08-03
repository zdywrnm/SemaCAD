# semaCAD V1 需求—证据矩阵

更新时间：2026-08-03。状态只表示当前仓库和本机开发构建的真实证据，不等同于正式发行。

| 需求域 | 状态 | 当前证据 | 剩余门禁 |
|---|---|---|---|
| 独立 `semacad-desktop`、单一 `semaCAD.app`、内置 FreeCAD 1.1.3 | 已验证（开发构建） | tag/commit/arm64 DMG 锁定；5.0 GB App；原版 FCStd 重开；默认 SemaWorkbench 已真实启动 | Developer ID 发行构建 |
| 中文默认工作区与同窗口高级 CAD | 已验证（macOS 26 开发构建） | 首页、模型树、Coin3D 视口、Agent Dock；20 个官方工作台逐个在签名 App 进程中激活 | macOS 14/15；正式包人工遍历 |
| 手工 CAD 离线可用、无需登录/Provider | 已实现，待完整人工验收 | 主 CAD Runtime 不依赖 Agent 登录；无自动更新器 | 干净离线安装后的完整手工流程 |
| Document Gateway 唯一正式写入口 | 已验证 | Shadow/Provider 不持有正式 Document；GUI 自动验收覆盖预览、确认、dirty、不自动保存、指纹不等回滚和崩溃恢复 | 正式公证包人工验收 |
| Agent Runtime UDS/长度分帧/会话密钥/版本握手 | 已验证 | 66 项纯 Python 门禁；签名 App 内真实 Flash 澄清与正例；Keychain 凭据不回传 | 30 个自然语言正例基准 |
| Shadow Worker 同版本、无网络、独立临时目录 | 已验证（当前签名构建） | Apple Development 签名沙箱 helper；L2、L3 rectangle、90 次正例和真实 Flash 正例均通过；readiness probe 已接入 | 干净下载/Gatekeeper 首开计时 |
| 严格 JSON Schema、SI 定点字符串、语义指纹 | 已验证 | 嵌套草图字段/维度运行时拒绝；FreeCAD 派生几何量按 SI 容差量化；保存前后 canonical base 检查 | 扩展所有操作字段的逐字段负例覆盖 |
| SemaSnapshot、ProviderContext、SemaRef 失败关闭 | 已验证（V1 范围） | 最小披露、未知对象、歧义引用、第三方依赖和跨 Body 均失败关闭；L0 与草图约束查询只读 | 测距/半径/角度/候选解析仍显式禁用；需几何/邻接签名数据集 |
| 原生草图稳定引用和跨重启编辑 | 已验证 | FreeCAD 原生 `GeometryId` + 命名约束；Shadow/正式指纹相等；stock FreeCAD 重开后仍稳定且完全约束 | 更多旧版未命名草图仅保持失败关闭 |
| 冻结 L2/L3 建模集合 | 已验证（确定性工具链） | 全部 L2 真实重算；L3 rectangle recipe 真实重算/reopen，hole-pattern recipe 稳定引用/Manifest 编译；recipe 均在提交前展开为 L2 | 30 个自然语言正例与最多三轮修订完成率 |
| 40 项 Beta 目录 | fixture 已实现 | 10 新零件 + 20 既有 FCStd 修改各 3 次，共 90 次；10 负例均绑定单测；最终复跑 P50 0.2432 s、P95 0.2689 s；真实 Flash 仅 1 正例 + 1 澄清负例 | 尚未完成 30 个自然语言正例，不能宣称 85% Agent 完成率 |
| PreviewBundle、Coin3D 临时叠加、确认后提交 | 已自动验证（签名 App） | 真实 overlay、确认、正式写入、dirty、原文件 hash 不变、只读前后 checkpoint 和恢复副本 | 正式包人工取消/过期交互验收 |
| DeepSeek BYOK / Thinking tool calls | 单例端到端已验证 | V4 Flash 默认；Keychain、系统 TLS、Schema/recipe tools；真实澄清负例和真实 5 操作 Shadow 正例 | 30 正例各三次与 85% 指标 |
| OpenAI/Anthropic preview adapter | 仅 mock | 无网络契约测试 | 仍按计划不列为正式 Provider |
| Companion Store、checkpoint、迁移和隐私 | 已验证（开发范围） | 20 次保留、固定版本、10 GB 提示、迁移前备份、高版本拒绝、只读 checkpoint、可写恢复副本、会话关闭/清除 | 大体量长期运行与正式包隐私审计 |
| 文件/网络/Addon/外链边界 | 部分验证 | Shadow 无网络；Provider 最小上下文；第三方对象和跨文档写入失败关闭 | opaque 文件 handle 的完整 UI 端到端审计；全部插件/宏隔离验收 |
| 更新、品牌和许可 | 开发基线已实现 | 手动 HTTPS 下载页、自有图标、“基于 FreeCAD 1.1.3”、许可/补丁入口 | 正式下载页和当前版+前两版回滚资产 |
| Developer ID、Hardened Runtime、公证、DMG | 外部阻塞 | Apple Development 开发包已签 1,832 个唯一 Mach-O 并通过严格签名树 | 缺 Developer ID、notarytool profile；当前 App 不可分发 |
| macOS 14/15/26、安装升级回滚、真实 Beta 用户 | 部分验证 | macOS 26.6 开发构建功能门禁和 20 工作台通过 | macOS 14/15；正式包安装升级回滚；至少一名机械 CAD Beta 用户 |

## 当前可复现门禁

```bash
./scripts/test.sh
./scripts/test_freecad.sh
./scripts/test_benchmarks.sh
./scripts/test_shadow_sandbox.sh dist/semaCAD.app
./scripts/test_gui_commit_flow.sh dist/semaCAD.app
./scripts/test_all_workbenches.sh dist/semaCAD.app
./scripts/test_deepseek_live.sh dist/semaCAD.app
```

沙箱中的 90 次多样化正例需要显式把 `SEMACAD_SHADOW_EXECUTABLE` 和
`SEMACAD_SHADOW_MODULE_ROOT` 指向签名 helper；这项结果是确定性 Harness/FreeCAD
工具链证据，不是模型 API 质量分数。
