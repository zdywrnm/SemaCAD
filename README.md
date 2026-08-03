# semaCAD Desktop

semaCAD 是基于 FreeCAD 1.1.3 完整 CAD Runtime 构建的中文、本地优先智能建模应用。默认界面提供简洁的 semaCAD 工作区；“高级 CAD”在同一应用、同一文档中进入 FreeCAD 官方工作台。

当前仓库是独立于 OpenVac Web 的桌面工程。几何与特征事实源始终是当前进程内的 `FreeCAD App::Document`；Agent、模型供应商和 Shadow Worker 都不能直接写正式文档。

## 当前开发基线

- 平台：Apple Silicon，macOS 14+
- CAD Runtime：FreeCAD 1.1.3（tag 与运行时版本双重锁定）
- Agent Runtime：Python 3.11 helper
- 首个正式 Provider：DeepSeek BYOK
- 发布：完整 Developer ID 签名、公证 DMG；初始 Beta 不自动更新
- 登录：P0/Beta 不需要登录

## 本地验证

```bash
./scripts/test.sh
./scripts/test_agent_runtime.sh
./scripts/test_freecad.sh
./scripts/test_benchmarks.sh              # 30-case deterministic smoke set, 3 runs each
./scripts/test_shadow_sandbox.sh dist/semaCAD.app  # P0 release gate
./scripts/verify_freecad_runtime.sh /Applications/FreeCAD.app
./scripts/verify_freecad_dmg.sh /path/to/FreeCAD_1.1.3-macOS-arm64-py311.dmg
./scripts/build_dev_app.sh /Volumes/FreeCAD/FreeCAD.app "Apple Development: ..."
```

构建只接受资源封印完整的官方 FreeCAD.app；已运行过且生成 `__pycache__` 的安装副本不能作为可重复构建输入。官方 1.1.3 arm64 DMG 的 URL、大小和 SHA-256 固定在 `runtime/freecad.lock.json`。开发构建会复制纯净 FreeCAD.app 到 `dist/semaCAD.app`，再叠加 semaCAD Workbench、Agent Runtime、Shadow Worker 和品牌资源；不会修改 `/Applications/FreeCAD.app`。

App Sandbox 在当前 macOS 上要求证书签名，因此开发包使用本机 Apple Development
证书并启用 Hardened Runtime，但仍不可分发或公证。正式发布必须使用项目自己的
Developer ID：

```bash
./scripts/sign_release.sh dist/semaCAD.app "Developer ID Application: ..."
./scripts/create_dmg.sh dist/semaCAD.app artifacts/semaCAD.dmg
./scripts/notarize_dmg.sh artifacts/semaCAD.dmg semacad-notary-profile
```

公证脚本只接受预先保存在 macOS Keychain 的 `notarytool` profile，不接受明文 Apple 凭据。

## 目录

- `src/semacad_core`：版本化协议、指纹、引用、审批、存储、IPC 与安全提交核心
- `src/semacad_agent`：独立 Python 3.11 Agent Runtime、Keychain 与 Provider 适配器
- `src/semacad_freecad`：Snapshot、原生 Part Design 操作、Gateway 与 Shadow Worker
- `src/workbench/Mod/SemaCAD`：FreeCAD 内的 semaCAD Workbench、首页和 Agent Dock
- `schemas`：公开 JSON Schema
- `packaging/macos`：品牌、entitlements 与打包基线
- `tests`：纯 Python 单元测试和 FreeCAD headless 集成测试
- `benchmarks`：40 项 Beta 验收目录；10 个负例已绑定可执行证据，未实现的多样化
  正例 fixture 明确标记为 `planned`

`test_benchmarks.sh` 运行的是 10 个新零件和 20 个既有 FCStd 参数修改的确定性
工具链冒烟集，不等同于目录中覆盖完整 L2 能力和自然语言歧义处理的 Beta 基准，
也不能单独用于宣称模型完成率达到 85%。

## 法律与品牌

semaCAD 不是 FreeCAD 官方产品。发行物必须显示“基于 FreeCAD 1.1.3”，附 FreeCAD/第三方许可、对应源码和 semaCAD 补丁入口，并使用 semaCAD 自有品牌资源。
