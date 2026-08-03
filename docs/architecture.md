# semaCAD V1 架构基线

## 进程与事实源

`semaCAD.app` 的主进程就是包含 FreeCAD Runtime 的 CAD 主进程，而不是连接另一份 FreeCAD：

```text
进程 A：semaCAD / FreeCAD Runtime
  Qt/Coin3D UI + SemaWorkbench + Document Gateway + App::Document
             │                              │
   authenticated local IPC       inherited opaque file descriptors
             │                              │
 Agent Runtime (Python 3.11)          Shadow Worker
             │                  sandbox-local temporary FCStd only
   configured model API
```

- `App::Document` 是运行时几何和特征的唯一事实源。
- `Document Gateway` 是正式文档唯一写入口。
- `SemaSnapshot` 是可重建的只读派生层。
- 对话、别名、checkpoint 与幂等日志位于 FCStd 外的 Companion Store。
- Agent 和 Shadow Worker 永远不接收正式 Document 句柄。
- Shadow 请求 JSON 不含用户路径；主进程预先打开 base/request/preview/response
  文件描述符并继承给 helper，沙箱只在自身临时目录内看见 FCStd 副本。
- Shadow helper 是独立签名的嵌套 App Sandbox bundle。它使用主 App 内锁定
  Runtime 的 APFS clone view：每个代码文件有独立 inode 和相同的已签名字节，
  存储块写时共享；不使用指向签名边界外的符号链接，也不是另一份用户可启动的
  FreeCAD App。

## 信任边界

模型输出只能形成 `CandidatePlan`。本地 Harness 严格校验并编译不可变 `OperationManifest`，由 Shadow Worker 在 `saveCopy` 临时副本上重放。正式写入同时要求：

1. PreviewBundle 与当前基态匹配；
2. 本地 UI 签发的一次性 ApprovalToken；
3. Document Gateway 内的写入门、提交前 checkpoint 和幂等日志；
4. FreeCAD 短事务重放与正式结果验证；
5. 正式结果与 Shadow 结果指纹一致。

正式提交只改变当前内存 Document 并保留 dirty 状态，不自动覆盖用户 FCStd。

## V1 Agent 能力

- 只写一个 Part Design Body，并维持单实体。
- 允许通用 Sketcher 与 Part Design 冻结操作集合。
- Agent 新建或编辑的草图必须完全约束。
- 第三方 Addon、外部文档链接、非白名单对象进入依赖闭包时失败关闭。
- 保存、另存为、导出、路径选择、Undo、checkpoint 和正式提交属于本地 L4，不暴露给模型。

## 版本与发布

- FreeCAD 固定为 1.1.3；运行时启动时再校验实际版本和架构。
- 初始 Beta 只发布 Apple Silicon 完整 DMG，不集成自动更新器。
- Release 禁止 `com.apple.security.get-task-allow`。
- Shadow Worker 的无网络沙箱兼容性是 P0 发布门禁。
