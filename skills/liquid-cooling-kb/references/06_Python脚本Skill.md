# 06 跨平台 Python 脚本 Skill（FreeCAD / OCC 几何批处理）

> 场景：STEP 实体化、删件、去特征、布尔求补、分区导出。
> 基线：FreeCAD 1.1.1（`freecadcmd.exe` 控制台 / `freecad.exe` 带 GUI）。

## 6.1 两种解释器，别用错

| 用途 | 解释器 | 注意 |
|---|---|---|
| 纯几何批处理 | `freecadcmd.exe` | **不能** `import FreeCADGui / ImportGui`，会报 `Cannot load Gui module in console application` |
| 渲染截图、需要在窗口里看 | `freecad.exe` | 必须显式 `import FreeCADGui as Gui`；脚本末尾要主动退出，否则窗口挂着 |

## 6.2 脚本骨架（可直接复用）

```python
# -*- coding: utf-8 -*-
import os, sys, json, traceback
import FreeCAD as App
import Part

STP = r"C:\case\input.stp"          # 路径写死在脚本里
OUT = r"C:\case\work"
os.makedirs(OUT, exist_ok=True)

def log(*a):
    print(*a); sys.stdout.flush()    # 必须 flush，否则异常退出时日志全丢

def main():
    App.newDocument("s"); App.setActiveDocument("s")
    Part.insert(STP, "s"); App.setActiveDocument("s")
    ...

try:
    main()
except BaseException:
    log("FATAL\n" + traceback.format_exc())
```

## 6.3 六条实战约束

### P-01 路径写死，不要用命令行传中文路径
- 中文路径经 `pwsh -Command` 传参会被 GBK 转码破坏（脚本里显示成乱码）。
- 脚本文件本身用 UTF-8，路径直接写在源码里（或 `os.path.join(r"C:\...", "子目录")`）。

### P-02 脚本必须幂等 + 无未捕获异常
- **实测坑**：`freecadcmd` 捕获到未处理异常时，会**把整个脚本再执行一遍**，副作用翻倍（文档里对象变成 2 倍）。
- 对策：所有循环体、每个 `Part.Solid()` / `exportBrep()` 都包 `try/except BaseException`；打开文档前先清理同名文档。

### P-03 用 `Import.insert` 而不是 `Part.insert`
- `Part.insert` 会丢零件名（全变 `cpu001..`）并打印 deprecated 警告。
- `Import.insert` 保留 PRODUCT 名，且控制台可用。

### P-04 布尔前先 `fuse`，不要拿 compound 直接 `cut`
- compound 直接 cut 会产生越界/碎片化结果（实测出现 bbox 超出 box 的空腔）。
- 正确：`walls = shapes[0].fuse(shapes[1:]).removeSplitter()`，再 `box.cut(walls)`。
- 布尔后校验：`isValid()` 且所有 cavity 的 bbox ⊂ box。

### P-05 面数驱动的"修复"要有判据
- 逐面修复：`f.check(True)` 失败 → `f2 = f.copy(); f2.fix(1e-5,1e-5,1e-5)` → 重建 shell → `Part.Solid`。
- 判据：`isValid() and isClosed()` 且体积差 < 1e-2 mm³；否则保留原状并登记。
- `sewShape(0.01)` 会把外壳缝坏，容差不要 > 1e-3。

### P-06 GUI 脚本里 stdout 会丢
- `freecad.exe script.py` 正常退出前若异常，stdout 可能整段丢失。
- 对策：所有结论写 `json` 文件或 `log.txt`（`open(..., "w", encoding="utf-8")` + `flush()`），不要依赖 print。

## 6.4 常用片段

### Shell → Solid

```python
def to_solid(sh):
    if sh.ShapeType == 'Solid':
        return sh, "already solid"
    if len(sh.Shells) == 0:
        return None, "no shell"
    if not sh.isClosed():
        return None, "open shell (surface proxy)"
    cand = Part.Solid(sh.Shells[0]) if len(sh.Shells) == 1 else Part.makeSolid(sh)
    if cand.isValid() and cand.Volume > 0:
        return cand, "solid(ok)"
    # 逐面修复后重建
    sh2 = sh if len(sh.Shells) == 1 else sh.Shells[0]
    faces, nfix = [], 0
    for f in sh2.Faces:
        try:
            f.check(True)
        except BaseException:
            f2 = f.copy()
            try:
                f2.fix(1e-5, 1e-5, 1e-5); f2.check(True); f = f2; nfix += 1
            except BaseException:
                pass
        faces.append(f)
    shell = Part.makeShell(faces); shell.sewShape(1e-5)
    return Part.Solid(shell), "solid(rebuilt, fixed %d)" % nfix
```

### 布尔求补找内部腔

```python
slab = Part.makeBox(xlen, ylen, zlen, App.Vector(x0, y0, z0))
voids = slab.cut(fused_solid)
for s in sorted(voids.Solids, key=lambda s: -s.Volume):
    if s.Volume < 1: continue
    b = s.BoundBox
    touch = (b.XMin <= x0 + 1e-6 or b.XMax >= x0 + xlen - 1e-6 ...)
```

### 去小特征

```python
cand = [f for f in sh.Faces if f.Area < 0.8 or
        (f.Surface.__class__.__name__ == "Cylinder" and f.Surface.Radius < 0.6 and f.Area < 6.0)]
d = sh.defeaturing(cand)
if d.isValid() and abs(d.Volume - sh.Volume) < 200: sh = d
```

### 导出

```python
Part.makeCompound(shapes).exportStep(os.path.join(OUT, "zone.step"))
```

## 6.5 跨平台注意（Windows / Linux 集群）

| 项 | 做法 |
|---|---|
| 路径 | 一律 `pathlib.Path`；Windows 用 `r"..."`，Linux 用 `/` |
| 编码 | 所有 `open()` 显式 `encoding="utf-8"`；Windows 默认 GBK 会写坏中文 |
| 行尾 | 文本产物用 `\n`；`.bat` 用 `\r\n` |
| 文件名 | 交给 STAR/Gmsh 的文件名**全 ASCII**；中文只用于交付目录 |
| 依赖 | FreeCAD 版本差异大（1.0/1.1 的 OCC 行为不同），脚本头部写版本注释 |
| 并行 | 同一 `freecadcmd` 进程不要并行跑多个文档；用多进程 + 独立输出目录 |

## 6.6 与求解器的衔接规范

1. 几何脚本输出到 `geom/`（ASCII 名：`fluid_water.step` / `solid_base.step` / `cpu_plate.step`）。
2. 单位保持 mm；在 STAR 导入时用 `1.0` 比例，别在 CAD 侧先缩放到 m。
3. 每个分区一件一文件（不要一个文件多个 part 混在一起），导入后 parts 数 = 分区数。
4. 导出前打印：`solids / faces / volume / bbox`，作为下游对账依据。
