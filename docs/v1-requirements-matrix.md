# semaCAD V1 需求—证据矩阵

更新时间：2026-08-03。状态只表示当前仓库和本机开发构建的真实证据，不等同于正式发行。

| 需求域 | 状态 | 当前证据 | 剩余门禁 |
|---|---|---|---|
| 独立 `semacad-desktop`、单一 `semaCAD.app`、内置 FreeCAD 1.1.3 | 已验证（开发构建） | tag/commit/arm64 DMG 锁定；5.0 GB App；原版 FCStd 重开；默认 SemaWorkbench 已真实启动 | Developer ID 发行构建 |
| 中文默认工作区与同窗口高级 CAD | 已验证（macOS 26 开发构建） | 默认值修正为 FreeCAD 上游识别的 `Chinese (Simplified)`，并迁移 0.1.0 错误默认；首页、模型树、Coin3D 视口、Agent Dock；20 个官方工作台逐个在签名 App 进程中激活 | 更新包人工语言迁移；macOS 14/15；正式包人工遍历 |
| 手工 CAD 离线可用、无需登录/Provider | 已实现，待完整人工验收 | 主 CAD Runtime 不依赖 Agent 登录；无自动更新器 | 干净离线安装后的完整手工流程 |
| Document Gateway 唯一正式写入口 | 已验证 | Shadow/Provider 不持有正式 Document；GUI 自动验收覆盖预览、确认、dirty、不自动保存、指纹不等回滚和崩溃恢复 | 正式公证包人工验收 |
| Agent Runtime UDS/长度分帧/会话密钥/版本握手 | 已验证 | 81 项纯 Python 门禁；签名 App 内真实 Flash 基准；Keychain 凭据不回传；超时会终止卡住的单请求 helper 并干净重启 | 9 个自然语言失败运行的诊断收敛 |
| Shadow Worker 同版本、无网络、独立临时目录 | 已验证（当前签名构建） | Apple Development 签名沙箱 helper；L2、L3 rectangle、90 次正例和真实 Flash 正例均通过；readiness probe 已接入 | 干净下载/Gatekeeper 首开计时 |
| 严格 JSON Schema、SI 定点字符串、语义指纹 | 已验证 | 嵌套草图字段/维度运行时拒绝；FreeCAD 派生几何量按 SI 容差量化；保存前后 canonical base 检查 | 扩展所有操作字段的逐字段负例覆盖 |
| SemaSnapshot、ProviderContext、SemaRef 失败关闭 | 已验证（V1 范围） | 最小披露、未知对象、歧义引用、第三方依赖和跨 Body 均失败关闭；L0 与草图约束查询只读 | 测距/半径/角度/候选解析仍显式禁用；需几何/邻接签名数据集 |
| 原生草图稳定引用和跨重启编辑 | 已验证 | FreeCAD 原生 `GeometryId` + 命名约束；Shadow/正式指纹相等；stock FreeCAD 重开后仍稳定且完全约束 | 更多旧版未命名草图仅保持失败关闭 |
| 冻结 L2/L3 建模集合 | 已验证（确定性工具链） | 全部 L2 真实重算；10 条 L3 路径覆盖凸台、切除、旋转、基准面、镜像、阵列、倒角和圆角，均在提交前展开为原生 L2 并可由 stock FreeCAD 重开 | 扩充旧文档复杂拓扑样本 |
| 40 项 Beta 目录 | 工具链与自然语言门槛已验证 | 10 新零件 + 20 既有 FCStd 修改的确定性工具链各 3 次全部通过，当前 P50 0.2612 s、P95 0.2873 s；真实 Flash 81/90，通过率 90%；10 负例均绑定单测 | 9 个 Flash 失败运行和三轮修订长尾仍需优化；真实机械 CAD 用户试用 |
| PreviewBundle、Coin3D 临时叠加、确认后提交 | 已自动验证（签名 App） | 真实 overlay、确认、正式写入、dirty、原文件 hash 不变、只读前后 checkpoint 和恢复副本 | 正式包人工取消/过期交互验收 |
| DeepSeek BYOK / Thinking tool calls | 自然语言基准达标 | V4 Flash 默认；Keychain、系统 TLS、Thinking/Schema/recipe tools；30 正例各三次完成，81/90 通过，完成率 90%，结果摘要 SHA-256 `5d05fb07…8ffa2a2a` | 8 次校验失败、1 次 Worker 崩溃；全链路 P95 381.682 s 长尾 |
| OpenAI/Anthropic preview adapter | 仅 mock | 无网络契约测试 | 仍按计划不列为正式 Provider |
| Companion Store、checkpoint、迁移和隐私 | 已验证（开发范围） | 20 次保留、固定版本、10 GB 提示、迁移前备份、高版本拒绝、只读 checkpoint、可写恢复副本、会话关闭/清除 | 大体量长期运行与正式包隐私审计 |
| 文件/网络/Addon/外链边界 | 部分验证 | Shadow 无网络；Provider 最小上下文；第三方对象和跨文档写入失败关闭 | opaque 文件 handle 的完整 UI 端到端审计；全部插件/宏隔离验收 |
| 更新、品牌和许可 | 手动基线已实现；自动更新路线已接受 | 当前版仅手动 HTTPS 下载页；ADR-0003 规定 Sparkle 2、用户许可、Developer ID/公证 + EdDSA 双重验证；自有图标、“基于 FreeCAD 1.1.3”、许可/补丁入口 | 集成 Sparkle、正式 appcast/EdDSA 公钥、脏文档退出保护、更新/迁移/回滚验收、当前版+前两版资产 |
| Developer ID、Hardened Runtime、公证、DMG | 本机发行门已验证 | 1,832 个唯一 Mach-O 与 DMG 容器均完成 Developer ID + secure timestamp；最终 Submission `bac47c7c…` Accepted、issues=null；staple、DMG 与挂载 App Gatekeeper 均为 Notarized Developer ID；最终 SHA-256 `205aaa34…d13d9c7` | macOS 14/15 干净下载；macOS 26 真实 quarantine 拖拽安装；正式下载页 |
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
./scripts/test_deepseek_benchmark.sh dist/semaCAD.app
```

沙箱中的 90 次多样化正例需要显式把 `SEMACAD_SHADOW_EXECUTABLE` 和
`SEMACAD_SHADOW_MODULE_ROOT` 指向签名 helper；这项结果是确定性 Harness/FreeCAD
工具链证据，不是模型 API 质量分数。
