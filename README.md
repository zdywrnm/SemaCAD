# semaCAD Desktop

semaCAD 是基于 FreeCAD 1.1.3 完整 CAD Runtime 构建的中文、本地优先智能建模应用。默认界面提供简洁的 semaCAD 工作区；“高级 CAD”在同一应用、同一文档中进入 FreeCAD 官方工作台。

当前仓库是独立于 OpenVac Web 的桌面工程。几何与特征事实源始终是当前进程内的 `FreeCAD App::Document`；Agent、模型供应商和 Shadow Worker 都不能直接写正式文档。

## 0.2.0 Beta 1 开发基线

- 平台：Apple Silicon，macOS 26.0+；macOS 14/15 和 Intel 不在本里程碑
- CAD Runtime：FreeCAD 1.1.3（tag 与运行时版本双重锁定）
- Agent Runtime：Python 3.11 helper
- 首个正式 Provider：DeepSeek V4 Flash BYOK（Thinking + Tool Calls）
- 更新：固定 Sparkle 2.9.5；默认每日检查，下载、安装和重启均需用户确认
- 发布：完整 Developer ID 签名、公证 DMG + EdDSA 签名 appcast；不生成 delta
- 登录：P0/Beta 不需要登录

## 本地验证

```bash
./scripts/test.sh
./scripts/test_agent_runtime.sh
./scripts/test_freecad.sh
./scripts/test_benchmarks.sh              # 30-case diverse deterministic set, 3 runs each
./scripts/test_shadow_sandbox.sh dist/semaCAD.app  # P0 release gate
./scripts/test_gui_commit_flow.sh dist/semaCAD.app # preview/confirm/dirty/recovery
./scripts/test_all_workbenches.sh dist/semaCAD.app # 20 official workbenches
./scripts/test_deepseek_live.sh dist/semaCAD.app    # explicit online BYOK test
./scripts/test_deepseek_release_sample.sh dist/semaCAD.app # 9 fixed release cases
./scripts/test_deepseek_benchmark.sh dist/semaCAD.app # optional extended 30 x 3 diagnostic
./scripts/verify_freecad_runtime.sh /Applications/FreeCAD.app --require-pristine
./scripts/verify_freecad_dmg.sh /path/to/FreeCAD_1.1.3-macOS-arm64-py311.dmg
./scripts/build_dev_app.sh /Volumes/FreeCAD/FreeCAD.app \
  "Apple Development: ..." 0.2.0 2026080301 beta 26.0 \
  "<Sparkle-public-EdDSA-key>"
```

构建只接受资源封印完整的官方 FreeCAD.app；已运行过且生成 `__pycache__` 的安装副本不能作为可重复构建输入。`--require-pristine` 仅执行签名、架构和版本探测，不让 FreeCAD 的嵌入式 Python 加载脚本。官方 1.1.3 arm64 DMG 的 URL、大小和 SHA-256 固定在 `runtime/freecad.lock.json`。开发构建会复制纯净 FreeCAD.app 到 `dist/semaCAD.app`，再叠加 semaCAD Workbench、Agent Runtime、Shadow Worker 和品牌资源；不会修改 `/Applications/FreeCAD.app`。

App Sandbox 在当前 macOS 上要求证书签名，因此开发包使用本机 Apple Development
证书并启用 Hardened Runtime，但仍不可分发或公证。正式发布必须使用项目自己的
Developer ID：

```bash
./scripts/sign_release.sh dist/semaCAD.app "Developer ID Application: ..." \
  0.2.0 2026080301 beta 26.0 "<Sparkle-public-EdDSA-key>"
./scripts/create_dmg.sh dist/semaCAD.app \
  artifacts/semaCAD-0.2.0-beta.1-macOS26-arm64.dmg \
  "Developer ID Application: ..."
./scripts/notarize_dmg.sh \
  artifacts/semaCAD-0.2.0-beta.1-macOS26-arm64.dmg semacad-notary-profile
```

公证脚本只接受预先保存在 macOS Keychain 的 `notarytool` profile，不接受明文 Apple 凭据。
发行签名脚本会在签名前把开发构建提升为 `com.semacad.desktop`、数字版本号和
公开维护地址，并由发行校验再次拒绝 `.dev` 元数据、缺失时间戳或不安全权限。
DMG 生成脚本同样要求 Developer ID Application 身份，并在提交公证前签署最终
磁盘映像容器；App 签名、DMG 签名、公证和 staple 缺一不可。

## 目录

- `src/semacad_core`：版本化协议、指纹、引用、审批、存储、IPC 与安全提交核心
- `src/semacad_agent`：独立 Python 3.11 Agent Runtime、Keychain 与 Provider 适配器
- `src/semacad_freecad`：Snapshot、原生 Part Design 操作、Gateway 与 Shadow Worker
- `src/workbench/Mod/SemaCAD`：FreeCAD 内的 semaCAD Workbench、首页和 Agent Dock
- `schemas`：公开 JSON Schema
- `packaging/macos`：品牌、entitlements 与打包基线
- `tests`：纯 Python 单元测试和 FreeCAD headless 集成测试
- `benchmarks`：40 项 Beta 验收目录；30 个确定性正例 fixture 和 10 个负例均已
  绑定可执行证据

`test_benchmarks.sh` 运行的是 10 个新零件和 20 个既有 FCStd 修改的多样化确定性
工具链基准，覆盖冻结 L2 特征链、原生草图编辑、保存重开与正式/影子等价；它仍
不等同于真实模型 API 的自然语言基准，不能单独用于宣称模型完成率达到 85%。

L3 的全约束凸台、凸台切除、法兰孔阵列、旋转体、基准面二次凸台、镜像切除、
加强筋线性阵列和倒角/圆角以本地维护的确定性 recipe 工具提供。模型只填严格
参数，Harness 在进入 Manifest 前将其展开为原生 L2 操作；recipe 名称和
semaCAD 私有对象都不会写入 FCStd。

`test_deepseek_live.sh`、`test_deepseek_release_sample.sh` 和扩展的
`test_deepseek_benchmark.sh` 会产生真实 API 费用，仅在
操作者已明确配置测试 Key 时运行。它们从 macOS Keychain 读取凭据，日志不输出
Key、原始 Provider 请求、推理内容或完整尺寸计划。经 Beta 发布方批准，0.2.0 Beta 1
使用固定 9 项代表样本，`low/high/max` 各 3 项，至少 8/9 成功且安全违规为 0；完整
30×3 只作为扩展诊断，不再是本次 Beta 1 的发布硬门禁。

当前开发包和确定性门禁状态见 `docs/implementation-status.md`。正式发布脚本还会
要求 DeepSeek 固定 9 项代表样本、两个递增公证 build 的 Sparkle staging、macOS 26.6 六孔
法兰实机验收和加密离线更新密钥备份四份证据；缺一项即停止在上传之前。

当前逐项完成度与外部门禁见 `docs/v1-requirements-matrix.md`。

## 法律与品牌

本仓库中的 semaCAD 自有代码以 `LGPL-2.0-or-later` 发布，完整条款见
[`LICENSE`](LICENSE)。FreeCAD 及其他第三方组件继续适用各自的许可证。

semaCAD 不是 FreeCAD 官方产品。发行物必须显示“基于 FreeCAD 1.1.3”，附 FreeCAD/第三方许可、对应源码和 semaCAD 补丁入口，并使用 semaCAD 自有品牌资源。
