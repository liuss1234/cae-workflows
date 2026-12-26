---
name: kiln-combustion-cht
description: "工业窑炉多区稳态燃烧与共轭传热后处理及报告整理：工况参数梳理、STAR-CCM+ 宏导出砖垛/切面温度、速度场、压力场与流线，生成单工况 PPT 并做版式检查。适用于已有网格与算例结果的整理，不替代求解器收敛验收。"
metadata:
  version: "1.0.0"
---

# 窑炉稳态燃烧与共轭传热后处理及报告整理

面向多区工业窑炉（烟气/窑体/砖垛）的稳态燃烧 + 共轭传热 + DO 辐射算例，把已完成的求解结果整理成可交付材料。默认只整理用户指定的单个已完成工况，不做多工况对比；不重新划网格、不修改正在运行的作业或原始结果。

## 阶段路由

| 当前目标 | 阅读与操作 |
|---|---|
| 梳理工况条件、网格统计、材料与边界参数 | [报告结构与数据口径](references/report-pipeline.md) |
| 从已有 .sim 导出后处理图（砖垛温度、切面、速度、压力、流线） | [STAR 后处理宏接口](references/star-macro-api.md) |
| 生成单工况 PPT、图表和版式检查 | [报告结构与数据口径](references/report-pipeline.md) |
| 核对验证范围、已知显示限制与未验证项 | [验证与限制](references/validation.md) |

## 硬约束

1. **单工况**：用户未明确要求时，不加入其他核数/版本/工况对比；删掉模板中的多工况页。
2. **只读原始结果**：不改写已完成算例的 `.sim/.csv/.log`，不干扰仍在运行的作业；后处理输出写到独立子目录。
3. **公开脱敏**：提交到公开仓库或对外材料前，移除主机名/IP/用户名/路径/作业号/客户几何细节；参数用占位符或说明性数值。
4. **不把完成当收敛**：区分“跑完 N 步”“监测波动”“残差未达标”“出口回流”，报告中如实写未完全稳态，不宣称物理有效性已验证。
5. **砖垛表面显示限制**：STAR 中把 Region/Boundary 直接作为 ScalarDisplayer 输入可能空白；优先用固体区水平切面（多个高度）展示砖垛温度并注明切面高度，不要把切面写成“表面温度”。

## 最小工作流

1. **工况清单**：三区网格单元/面/节点数、未闭合与零面积面修正；固体常物性、气体组分与生成焓；边界（质量流量入口、压力出口、外壁对流/发射率、配对 CHT 界面）；模型（稳态 RANS k-ε、EBU+源项限制、DO 辐射、重力、点火区）；求解步数与核数。
2. **结果提取**：从监测 CSV 取典型迭代步温度/组分/速度/出口流量；从求解日志解析每步残差、回流面数、温度限幅；生成温度/残差曲线。
3. **后处理宏**：用 Java 宏在批处理中打开结果 .sim，导出温度切面、砖垛固体切面、速度幅值、压力、流线；见 [STAR 后处理宏接口](references/star-macro-api.md)。
4. **报告生成**：用 python-pptx 按单工况页序组装，图片等比适配并加图注（切面位置、色标范围）；LibreOffice 转 PDF 后用 PyMuPDF 渲染检查版式。
5. **验收**：本地跑仓库检查；报告中写清数据来源、完成步数、残差/回流/未稳态限制。

## 后处理要点

- 切面用 `PartManager.createImplicitPart(...)` 创建 PlaneSection；标量用 `createScalarDisplayer` + `ScalarFillMode.NODE_SMOOTH`，关闭自动范围并固定色标。
- 速度幅值用用户场函数 `mag($$Velocity)`；流线用 `createStreamPart(regions, seedPlane, velocity, N)`，N 为种子数，中心截面 N≈60 可得到覆盖砖缝的密集流线。
- 避免 `setFieldFunctionSpecific` 传 FieldFunction（参数类型是 FieldFunctionCreator）；直接调用 `DisplayQuantity.setFieldFunction(...)`。
- 多部件输入 `setObjects` 需要 `NamedObject[]`；`StreamColorMode` 为正确类名。
- LIC/矢量箭头在当前 STAR 版本可能只显示空白与 `<Select Function>`，未经回读验证不要作为唯一交付图。

## 验证

仓库自动检查只验证结构、链接、打包；STAR 宏在目标版本编译并导出图片、PPT 转 PDF 逐页检查属于人工/目标软件验证。详见 [验证与限制](references/validation.md)。
