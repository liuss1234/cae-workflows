# 05 STAR-CCM+ Java 宏编写 Skill

> 目标：把"点 GUI 两百次"变成可复现、可审计、可批量的一套宏。
> 版本基线：STAR-CCM+ 2310 (18.06.006)，Windows。

## 5.1 四条编译约束（违反即整宏不执行）

| 约束 | 说明 | 违反表现 |
|---|---|---|
| **类名 = 文件名** | `public class PrepCHT_cpu2` 必须在 `PrepCHT_cpu2.java` | `类 X 是公共的，应在名为 X.java 的文件中声明` |
| **纯 ASCII** | 注释、字符串、路径都不能有中文 | `不可映射字符 (0x80)`，且整个宏不跑 |
| **UTF-8 无 BOM** | PowerShell 5.1 的 `Set-Content -Encoding UTF8` 会写 BOM | `illegal character '\ufeff'` |
| **路径全 ASCII** | 中文目录用 `mklink /J` 映射成 ASCII 链接 | 同第 2 条 |

```java
// 正确：ASCII 注释 + 明确类名
public class PrepCHT_cpu2 extends StarMacro { ... }
```

写文件的安全做法（PowerShell，强制无 BOM）：

```powershell
[System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
```

## 5.2 宏骨架

```java
import star.common.*;
import star.meshing.*;
import star.prismmesher.*;     // NumPrismLayers / PrismLayerStretching / PartsCustomPrismsOption
import star.energy.*;
import star.flow.*;            // MassFlowReport / MassFlowBoundary / PressureBoundary
import star.material.*;
import star.base.report.*;
import star.base.neo.*;
import java.util.*;
import java.lang.reflect.*;

public class MyMacro extends StarMacro {
    static final String SIM = "C:/case/my.sim";   // ASCII only
    Simulation sim;

    public void execute() {
        sim = getActiveSimulation();
        try {
            step1();
            log("DONE");
        } catch (Throwable t) {
            log("FATAL " + t);
            t.printStackTrace();
        }
        sim.saveState(SIM);
    }

    void step1() { ... }
    void log(String s) { System.out.println("[MACRO] " + s); }
}
```

运行：

```powershell
$bat = "D:\Program Files\Siemens\18.06.006\STAR-CCM+18.06.006\star\bin\starccm+.bat"
& $bat "C:\case\my.sim" -batch "C:\case\MyMacro.java" -np 4 *> "C:\case\log_$(Get-Date -Format HHmm).log"
```

> **sim 必须作为位置参数放在 `-batch` 之前**；`-sim` 会报 `Unrecognized argument`。

## 5.3 常用 API 片段

### 导入几何 + 取 part

```java
PartImportManager pim = sim.get(PartImportManager.class);
pim.importCadPart(GEO + "fluid_water.step", "fluid_water", 1.0, 1, 1.0);  // (path, name, scale, ...)
```

### 压印（生成共形接触面）

```java
sim.get(MeshActionManager.class).imprintDiscreteParts(
    new NeoObjectVector(parts.toArray(new Object[parts.size()])), "imprint", 1.0E-4);
```

### 只切进出口面（不要整面切）

```java
for (Object o : fluidPart.getPartSurfaces()) {
    PartSurface ps = (PartSurface) o;
    if (!ps.getPresentationName().toLowerCase().contains("solid")) {   // 非接触面 = 开口面
        fluidPart.hasPartSurfaceManager().splitPartSurfacesByAngle(
            new NeoObjectVector(new Object[] { ps }), 89.0);
        break;
    }
}
```

### 建区 + in-place 接口

```java
sim.getRegionManager().newRegionsFromParts(parts, "OneRegionPerPart", null,
        "OneBoundaryPerPartSurface", null, false);
sim.getInterfaceManager().createDirectRegionInterface(rFluid, rSolid, "fluid_base");
```

### 按几何范围命名边界（Min/MaxReport 取包围盒）

```java
UserFieldFunction fx = ff("xcoord", "$${Position}[0]");   // 注意双美元
MinReport mn = sim.getReportManager().createReport(MinReport.class);
mn.setFieldFunction(fx);
mn.getParts().setObjects(boundary);
double xmin = mn.getValue(boundary);
```

> 一个边界 6 个量 × 数百边界会很慢；先按 `part surface` 命名，能少则少（见 03-E-12）。

### 网格默认值

```java
AutoMeshOperation amo = (AutoMeshOperation) sim.get(MeshOperationManager.class)
        .createAutoMeshOperation(meshers, new NeoObjectVector(parts.toArray()));
Units m = sim.getUnitsManager().getInternalUnits(new IntVector(new int[]{0,1,0,0,0,...}));
Units dl = (Units) sim.getUnitsManager().getObject("");       // 无量纲百分比
amo.getDefaultValues().get(BaseSize.class).setValueAndUnits(0.002, m);
amo.getDefaultValues().get(PartsMinimumSurfaceSize.class).getRelativeSizeScalar().setValueAndUnits(5.0, dl);
amo.getDefaultValues().get(MaximumCellSize.class).getRelativeSizeScalar().setValueAndUnits(200.0, dl);
amo.getDefaultValues().get(NumPrismLayers.class).getNumLayersValue().getQuantity().setValue(3.0);
amo.getDefaultValues().get(PrismLayerStretching.class).getStretchingQuantity().setValueAndUnits(1.2, dl);
```

### 局部表面控制（加密）

```java
SurfaceCustomMeshControl scc = amo.getCustomMeshControls().createSurfaceControl();
scc.setPresentationName("cavity_refine");
scc.getGeometryObjects().setObjects(targetPartSurface);        // 绑整张面，不是边界
scc.getCustomConditions().get(PartsTargetSurfaceSizeOption.class)
   .setSelected(PartsTargetSurfaceSizeOption.Type.CUSTOM);
scc.getCustomValues().get(PartsTargetSurfaceSize.class)
   .getRelativeSizeScalar().setValueAndUnits(25.0, dl);
```

### 固体禁用棱柱层

```java
SurfaceCustomMeshControl np = amo.getCustomMeshControls().createSurfaceControl();
np.getGeometryObjects().setObjects(new NeoObjectVector(solidSurfaces.toArray()));
PartsCustomizePrismMesh pc = np.getCustomConditions().get(PartsCustomizePrismMesh.class);
pc.getCustomPrismOptions().setSelected(PartsCustomPrismsOption.Type.DISABLE);   // PARENT / CUSTOMIZE / DISABLE
```

### 物性（反射，规避方法名差异）

```java
MaterialProperty mp = mpm.getMaterialProperty((Class) ConstantDensityProperty.class);
Object method = mp.getMethod();
Object q = method.getClass().getMethod("getQuantity").invoke(method);
q.getClass().getMethod("setValue", double.class).invoke(q, 992.2);
```

### 体积热源（两步：先开 condition，再设 value）

```java
Class<?> optC  = Class.forName("star.energy.EnergyUserVolumeSourceOption");
Class<?> typeC = Class.forName("star.energy.EnergyUserVolumeSourceOption$Type");
Object opt = region.getConditions().get((Class) optC);
Object type = null;
for (Object e : typeC.getEnumConstants())
    if (e.toString().equals("VOLUMETRIC_HEAT_SOURCE")) type = e;
optC.getMethod("setSelected", java.lang.Enum.class).invoke(opt, type);   // 关键：形参是 Enum
// 然后从 region.getValues().getObjects() 里找名字含 "source" 的对象，设 getQuantity().setValue(W/m3)
```

### 边界条件

```java
inlet.setBoundaryType(MassFlowBoundary.class);
MassFlowRateProfile mf = inlet.getValues().get(MassFlowRateProfile.class);
((ConstantScalarProfileMethod) mf.getMethod()).getQuantity().setValue(0.0248);

outlet.setBoundaryType(PressureBoundary.class);
outlet.getValues().get(StaticPressureProfile.class)...setValue(0.0);
outlet.getValues().get(StaticTemperatureProfile.class)...setValue(313.15);  // 回流温度，必须设
```

### 运行与保存

```java
sim.getSimulationIterator().step(100);      // 比 run() 可控；run() 会跑到停止条件
sim.saveState("C:/case/out.sim");
```

## 5.4 版本差异速查（2310 实测）

| 想做的事 | 不能用 | 应该用 |
|---|---|---|
| 取单元数 | `MeshManager.getCellCount()` | 日志里的 `Cells:` 行，或 report |
| 质量流量报告 | `star.base.report.MassFlowReport` | `star.flow.MassFlowReport` |
| 报告取值 | `Report.getValue()` | `getValue(part)` |
| 热源开关 | `setSelected(Type)` | `setSelected(java.lang.Enum)` |
| 网格器管理 | `sim.getMeshOperationManager()` | `sim.get(MeshOperationManager.class)` |
| 固体连续体 | 只选 Solid + Solid Energy | 还需 Equation of State（常密度） |
| 最大/最小报告取 parts | `getParts().setObjects(b)` 后 `getValue(b)` | 同左（注意两处都要传 b） |

## 5.5 编译错误对照表

| 报错（GBK 乱码前的原文） | 根因 | 处置 |
|---|---|---|
| `类 X 是公共的, 应在名为 X.java 的文件中声明` | 文件名≠类名 | 改名或改类名 |
| `不可映射字符 (0x80)` | 文件含中文 | 转 ASCII；路径用 junction |
| `illegal character '\ufeff'` | BOM | 用 UTF8Encoding($false) 重写 |
| `找不到符号: 类 MassFlowReport` | import 错包 | `import star.flow.*` |
| `找不到符号: 方法 getCellCount()` | 版本无此方法 | 见 5.4 |
| `NoSuchMethodException: ...setSelected(...Type)` | 形参是 Enum | `getMethod("setSelected", java.lang.Enum.class)` |
| `Continuum or phase "X" is missing required models: [Equation of State]` | 固体连续体缺 EOS | `enable(ConstantDensityModel.class)` + 给 ρ |
| `Failed to create Interface X between A and B` | 接口在无网格时创建 / 配对失败 | 删接口，在含网格 sim 上重建；或改 contact |

## 5.6 宏开发流程（固定动作）

1. **先 Probe**：打印目标对象的 `getClass().getMethods()`（名字 + 形参），确认签名。
2. **小步跑**：一步一个宏，每步 `saveState`，失败可回退。
3. **每步 log**：`[TAG] 动作 + 关键数值`，日志重定向到带时间戳的文件。
4. **回读校验**：关键值（热源、BC、接口数、单元数）必须在日志尾部打印出来。
5. **验收宏**：单独写 `Verify_*.java` 只读检查，作为交付前固定动作。
6. **禁止静默 catch**：`catch (Throwable t) { log("STEP FAIL " + t); }`，且失败要让日志可检索（统一 `FAIL` 前缀）。

## 5.7 反模式

- 在一个宏里从导入做到求解 —— 任何一步失败全部重来。
- `catch {}` 空捕获 —— 最典型的静默失败来源（热源没设上却"跑完了"）。
- 用 `run()` 代替 `step(n)` 做试算 —— 会一直跑到停止条件。
- 宏里写相对路径 —— 工作目录随调用方式变化，一定写绝对 ASCII 路径。
- 用 GUI 点选做命名/加密 —— 不可复现、不可审计。

---

## 5.8 2310 实测补充（2026-11，CPU1/CPU2 共用）

以下是 5.4 表格之外的补充项，**均已在本机 18.06.006 上实测**。

| 想做的事 | 正确写法 | 说明 |
|---|---|---|
| 取总单元数 | `((FvRepresentation) sim.getRepresentationManager().getObject("Volume Mesh")).getCellCount()` | 该路径可用；但**没有按区域的重载**，分区单元数只能靠 report 或日志 |
| 场函数取坐标 | `f.setDefinition("$${Position}[1]")` | **双美元**。`${Position}[1]`、`$Position[1]` 均报 `compilation error: syntax error`。[0]=X [1]=Y [2]=Z |
| Min/MaxReport 取包围盒 | `mn.setFieldFunction(f); mn.getParts().setObjects(b); mn.getValue(b)` | 变量声明成 `MinReport`/`MaxReport`，不能声明成基类 `Report`（`getParts()` 不在基类） |
| 遍历连续体 | `for (Object o : sim.getContinuumManager().getObjects()) { if (!(o instanceof PhysicsContinuum)) continue; … }` | 返回的是基类 `Continuum`，直接写 `PhysicsContinuum` 会编译失败 |
| 液体比热 | `star.energy.SpecificHeatProperty`，其方法类为 **`star.energy.ConstantSpecificHeat`** | 不是 `ConstantMaterialPropertyMethod`；用反射 `method.getQuantity().setValue(x)` 可绕过差异 |
| 固体密度/比热 | **查不到属正常** | 定常纯导热只暴露 `ThermalConductivityProperty`，不需要 ρ、cp |
| 体积热源枚举 | `Class.forName("star.energy.EnergyUserVolumeSourceOption$Type")` | 是**嵌套枚举**；父类 `getEnumConstants()` 返回 `null`。常量：`NONE / VOLUMETRIC_HEAT_SOURCE / TOTAL_SOURCE / HEAT_EXCHANGER / SPECIFIC_HEAT_SOURCE` |
| 边界面积/形心 | 无 API | 2310 的 `Boundary` 没有 `getSurfaceArea()`/`getCentroid()`，只能用 Min/MaxReport + 场函数 |
| 停止条件管理器 | `sim.getSolverStoppingCriterionManager()` | `sim.getSimulationIterator().getSolverStoppingConditionsManager()` 不存在 |
| 导入几何 | `pim.importCadPart(路径, 名称, 1.0, 1, 1.0)` | **先是文件路径**，传反报 `File <name> not found` |

### 5.8.1 为什么不用 VolumeSource 做局部加密
本版本 `createBrickVolumeShape()` 返回基类 `VolumeShape`，
`VolumeSourceSize` 不是 `VolumeSource` 的子对象，`getAbsoluteSize()` 上也没有尺寸 setter。
→ 局部加密统一走 **Surface Custom Mesh Control**（绑 part surface），
效果等价且正好只加密浸润面。

### 5.8.2 写宏的两个工程习惯
- **日志独占**：每次运行用带时间戳的新日志名；两个 STAR 进程同时重定向同一文件会
  `FileOpenFailure` 并截断输出，容易误判为"卡死"。
- **无 BOM 落盘**（PowerShell 5.1 的 `Set-Content -Encoding UTF8` 会写 BOM）：
  ```powershell
  [System.IO.File]::WriteAllText($p, $s, (New-Object System.Text.UTF8Encoding($false)))
  ```