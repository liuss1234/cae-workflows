# CAD 几何清理脚本使用手册

脚本路径：`scripts/clean_cad_geometry.py`

## 1. 适用范围

该脚本适用于对 STEP、IGES/IGS、BREP 几何执行 Gmsh OCC 基础 healing，目标是筛查并改善后续 CFD 前处理和网格划分的可用性。它保留源文件，并在写完同目录临时文件后再替换 CAD 输出和 JSON 报告。

它适合处理：

- CAD 导入后的断裂拓扑或轻微几何不连续
- 相邻面未缝合
- 闭合曲面壳未构造成实体
- 退化项、小边、小面导致的基础拓扑问题

`removeAllDuplicates` 不会默认执行，因为 Gmsh 可能对最高维实体进行布尔碎片化。脚本不自动补齐任意缺失面、不推断设计意图，也不负责生成流体域、识别边界条件或生成网格。

## 2. 安装依赖

建议使用 Python 3.9 或更高版本：

```powershell
python -m pip install gmsh
```

验证安装：

```powershell
python -c "import gmsh; print(gmsh.__version__)"
```

## 3. 最简单用法

在脚本所在目录执行：

```powershell
python clean_cad_geometry.py input.step
```

默认生成：

```text
input_cleaned.step
input_cleaned.json
```

原始 `input.step` 不会被覆盖。

默认输出保留 STEP/BREP 后缀；IGES/IGS 输入默认转出 STEP。输出只支持 STEP/STP 或 BREP。

## 4. 推荐用法

```powershell
python clean_cad_geometry.py `
  "D:\CFD\geometry\housing.step" `
  --output "D:\CFD\cleaned\housing_cleaned.step" `
  --report "D:\CFD\cleaned\housing_report.json" `
  --tolerance 1e-8
```

PowerShell 使用反引号 `` ` `` 换行；也可以写成单行命令。

## 5. 参数说明

| 参数 | 说明 |
|---|---|
| `input` | 输入 STEP、IGES/IGS 或 BREP 文件，必填 |
| `-o` / `--output` | 清理后的输出文件 |
| `--tolerance` | OCC 几何修复容差，必须为正数 |
| `--no-degenerated-fix` | 关闭退化几何修复 |
| `--no-small-edge-fix` | 关闭小边修复 |
| `--no-small-face-fix` | 关闭小面修复 |
| `--no-sew` | 关闭相邻面缝合 |
| `--no-make-solids` | 关闭闭合壳实体构造 |
| `--remove-all-duplicates` | 显式执行 Gmsh `removeAllDuplicates`；可能触发布尔碎片化，启用后须复核区域分割和实体数量 |
| `--force` | 允许覆盖已存在的 CAD 输出和/或 JSON 报告 |
| `--report` | 指定 JSON 检查报告路径 |

### 容差选择

容差必须与 CAD 文件的单位和建模精度一致。默认值为 `1e-8`，只适合作为初始值，不应盲目增大。该参数只传给显式 `healShapes`；`importShapes` 阶段可能发生的修复不受此参数单独控制。容差过大可能把真实窄缝、薄壁或小间隙错误地合并。小边/小面修复可能改变邻近拓扑；对有物理意义的孔、窄槽、圆角和薄壁，应先关闭对应选项并做对照审查。

## 6. 典型场景

### 6.1 常规清理

```powershell
python clean_cad_geometry.py model.step -o model_cleaned.step
```

### 6.2 保留小边和小面

当小孔、窄槽、薄壁或圆角具有明确物理意义时：

```powershell
python clean_cad_geometry.py model.step `
  -o model_cleaned.step `
  --no-small-edge-fix `
  --no-small-face-fix
```

### 6.3 关闭缝合和实体构造

```powershell
python clean_cad_geometry.py model.step `
  -o model_partial_cleaned.step `
  --no-sew `
  --no-make-solids
```

此命令仍会执行启用的退化项和小边/小面 healing；输出名建议改成能反映实际操作的名称。

### 6.4 显式执行重复项清理/碎片化

```powershell
python clean_cad_geometry.py model.step `
  -o model_fragmented.step `
  --remove-all-duplicates
```

该选项会调用 Gmsh `removeAllDuplicates`，它可能对最高维实体执行布尔碎片化。运行后需要比较实体数量、分区和物理区域；不应将其视作无副作用的去重步骤。

### 6.5 已存在输出文件时强制覆盖

```powershell
python clean_cad_geometry.py model.step -o model_cleaned.step --force
```

生产流程中不建议默认使用 `--force`，应保留不同版本输出。

## 7. JSON 报告解读

报告主要字段：

- `entities_before` / `entities_after`：显式 `healShapes` 前后的点、线、面、实体数量
- `measurement_stage_before`：说明“清理前”是导入完成后的状态；`importShapes` 阶段可能已经应用 OCC healing，因此不是原始 B-rep 基线
- `tolerance_scope`：说明 `--tolerance` 只用于显式 `healShapes`，不单独控制导入阶段
- `highest_dimension`：最高几何维度；`3` 表示存在三维实体，但不单独证明实体有效或完全封闭
- `bounding_box_before` / `bounding_box_after`：导入后基线和修复后的包围盒
- `metrics_before` / `metrics_after`：面面积和实体体积的逐项求和，以及按曲线 tag 统计的面边关联；重叠实体可能导致面积/体积重复计数
- `edge_incidence.free_edge_count`：只关联一个面的边数，可用于筛查开放壳或缺口
- `edge_incidence.more_than_two_faces_count`：关联超过两个面的边数，可用于筛查非流形拓扑
- `options`：实际启用的修复选项
- `command_line`：记录实际命令行参数；`units`：说明脚本沿用 CAD 坐标单位但不自动识别/换算
- `warnings`：需要人工复核的事项

边关联统计只是拓扑筛查：不能证明 B-rep 有效、没有曲面自交或不存在缺面。没有自由边也不保证壳有效；如报告中 `edge_incidence.available` 为 `false`，先查看对应错误信息。若 `highest_dimension` 不是 `3`，模型没有三维实体，不能直接当作封闭流体体积使用。

## 8. CFD 后处理前复核

导出后应在目标前处理器中继续检查：

1. 几何是否封闭，是否存在泄漏边或非流形边。
2. 内部流动是否已抽取流体体积。
3. 外部流动远场尺寸和阻塞比是否合理。
4. 小孔、间隙、圆角和薄壁是否符合研究目标。
5. 单位、尺度和坐标方向是否正确。
6. 是否需要重新命名入口、出口、壁面和接口区域。

## 9. 常见错误

### `未找到 gmsh Python 包`

执行：

```powershell
python -m pip install gmsh
```

如果系统存在多个 Python，请使用执行脚本的同一个解释器安装：

```powershell
python -m pip --version
python -c "import sys; print(sys.executable)"
```

### `输入文件不存在`

检查路径是否正确。Windows 路径建议使用引号包围，避免空格导致解析错误。

### `输出文件已存在`

更换输出路径，或确认确实需要覆盖后添加 `--force`。

### 输出仍无法网格化

脚本只执行基础 OCC healing。应在 CAD/CFD 前处理器中进一步执行有工程依据的修补、封孔、流体域抽取和局部特征简化，并定位具体坏面或泄漏位置。不要把 `healShapes` 或边关联计数当作自动补面、自交检测或完整几何有效性证明。

## 10. 安全与可追溯性

- 永远保留原始 CAD 文件。
- 每次清理使用独立输出目录或版本化文件名。
- 保存 JSON 报告和实际命令行参数。
- 不要因为网格困难而未经评估删除可能影响压降、换热、泄漏、分离或声学的几何特征。
