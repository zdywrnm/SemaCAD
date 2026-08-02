# ADR-0001：semaCAD 是 FreeCAD 发行版，而非外部伴侣

状态：已接受

## 决策

semaCAD 以 FreeCAD 1.1.3 Runtime 为应用主体。默认加载 semaCAD Workbench；高级 CAD 直接切换至同一进程内的官方 Workbench。几何和特征事实源是同一 `App::Document`，不存在文档转换或另一份 FreeCAD 应用。

## 约束

- 保留全部官方 Workbench 和手工 CAD 能力。
- V1 Agent 写能力可以小于手工能力。
- FCStd 内只写原生 FreeCAD 对象。
- 对 FreeCAD 核心的补丁必须单独记录，优先使用 branding、Workbench 和 PySide 扩展点。
