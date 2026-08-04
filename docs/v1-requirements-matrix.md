# semaCAD 0.2.0 Beta 1 需求—证据矩阵

更新时间：2026-08-04。状态只表示当前仓库和本机开发签名包，不等同于正式发行。

| 需求域 | 状态 | 当前证据 | 剩余门禁 |
|---|---|---|---|
| 单一 `semaCAD.app`、FreeCAD 1.1.3、arm64、macOS 26 | 已验证（开发包） | 官方 DMG 锁定；CLI/Workbench 0.2.0；Info.plist 为 26.0；深度签名 1,836 个 Mach-O | Developer ID、公证、quarantine 安装 |
| v4 单栏 Agent Dock | 已自动验证 | 360px 最小、430px 默认、无 Tab、连续时间线、固定 composer、同卡片三阶段、QSS 限定 `#SemaCADAgentDock` | 浅/深色与键盘的实机人工遍历、对比度仪器复核 |
| Agent 状态机与命令接口 | 已验证 | 不可变状态、全部 phase、plan/direct、low/high/max、五个命令、revision 与 generation/document/base 竞态测试 | 真实模型与实机交互长时间运行 |
| 文档变化与持续重算 | 已验证（状态机/Controller） | 活动任务观察、1.5 秒稳定窗口、旧预览/批准失效、计划模式回退、直接模式自动 Shadow、mutation scope | 六孔法兰实机连续编辑验收 |
| DeepSeek Thinking 合约 | 已验证（确定性） | 三档值校验、未知/xhigh 拒绝、每轮 effort、工具后续传 reasoning、UI/Store 不持久化原始推理 | 30×3 当前在线基准 |
| Document Gateway 与 Shadow | 已验证（签名开发包） | 无网络沙箱 helper、FD 协议、跨进程指纹、一次性批准、确认前零写、正式主线程提交与恢复 | 正式包人工取消/过期/文档切换 |
| Companion Store v3 | 已验证 | 显式 preflight、WAL backup API、schema/build/hash/integrity manifest、legacy 安全事件、构造器不迁移、兼容备份恢复 | 大库、磁盘满和真实降级/恢复演练 |
| Sparkle 2.9.5 集成 | 已实现（开发包） | 固定归档大小/hash；ObjC++ 主线程桥；Updater/Autoupdate/Framework/桥独立签名；无 XPC Service；固定安全配置 | 两 build 签名公证 staging 全矩阵 |
| 脏文档 postpone | 已实现（代码） | 检查全部打开、未命名和 Touched 文档；回到 FreeCAD 原生关闭/保存流程 | 安装重启实机 Save/Don’t Save/Cancel |
| 版本、签名、公证、appcast 发布 | 已实现门禁，未发行 | 全参数必填、YYYYMMDDNN、精确 DMG 名、零 delta、远端 hash/大小后最后发布 Pages、最多三版 | 正式 EdDSA Keychain/离线备份、Developer ID、公证、GitHub/Pages |
| 确定性 CAD 验收 | 已验证 | 30 案例 × 3 = 90/90；20 工作台；Agent IPC；Shadow 沙箱；GUI 提交/恢复 | macOS 26.6 六孔法兰人工+脚本验收 |
| 排除项 | 已锁定 | 无 Intel、macOS 14/15、delta、静默安装、远程遥测、原始思维链持久化或新 CAD 操作 | 后续独立里程碑 |

## 当前可复现门禁

```bash
./scripts/test.sh
./scripts/test_agent_runtime.sh
./scripts/test_freecad.sh dist/semaCAD.app
./scripts/test_workbench_widgets.sh dist/semaCAD.app
./scripts/test_all_workbenches.sh dist/semaCAD.app
./scripts/test_benchmarks.sh dist/semaCAD.app
./scripts/test_shadow_sandbox.sh dist/semaCAD.app
./scripts/test_gui_commit_flow.sh dist/semaCAD.app
```

`test_benchmarks.sh` 的 90 次是确定性 Harness/FreeCAD 工具链证据，不是 DeepSeek
质量分数。正式发布还要求 `verify_beta_evidence.py` 对 DeepSeek 30×3、Sparkle
staging、macOS 26.6 六孔法兰和更新密钥备份四份证据全部通过。
