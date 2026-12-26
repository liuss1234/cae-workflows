# STAR-CCM+ 后处理 Java 宏接口

适用于已有结果 `.sim` 的离线批处理后处理。以下接口在 STAR-CCM+ 21.06 环境编译并导出验证；其他版本需先在目标版本做小规模编译和回读验证。

## 1. 批处理调用方式

```bash
STAR="/path/to/STAR-CCM+21.06/star/bin/starccm+"
"$STAR" -batch PostMacro.java -np 128 -licpath "$CDLMD_LICENSE_FILE" result.sim > pp.log 2>&1
```

- 在独立输出目录写图；不要覆盖原始 `.sim` 和已有结果。
- 宏执行结束打印固定标记（如 `PP END`），批处理脚本用 `grep -q "PP END" pp.log` 判断成功。
- 128 核下加载 20 GB 级 `.sim` 并导出 10 余张 2400×1680 图约需 2–3 分钟；首次运行先用 2–3 张图做冒烟验证。

## 2. 标量切面（PlaneSection + ScalarDisplayer）

```java
import star.common.*;
import star.base.neo.*;
import star.vis.*;

PlaneSection plane(Simulation s, Region reg, double[] normal, double[] origin) {
    return (PlaneSection) s.getPartManager().createImplicitPart(
        new NeoObjectVector(new Object[]{reg}),
        new DoubleVector(normal), new DoubleVector(origin),
        0, 1, new DoubleVector(new double[]{0}), null);
}

void scalarPlane(Simulation s, String name, Region reg, double[] normal, double[] origin,
                 FieldFunction field, double rmin, double rmax,
                 double[] pos, double[] focal, double[] up, double scale, String outPng) {
    Scene scene = s.getSceneManager().createScene(name);
    scene.initializeAndWait();
    PlaneSection p = plane(s, reg, normal, origin);
    ScalarDisplayer sd = scene.getDisplayerManager().createScalarDisplayer(name + "-sc");
    sd.getInputParts().setObjects(p);
    sd.setFillMode(ScalarFillMode.NODE_SMOOTH);
    sd.getScalarDisplayQuantity().setFieldFunction(field);
    sd.getScalarDisplayQuantity().setAutoRange(false);
    sd.getScalarDisplayQuantity().setRange(new double[]{rmin, rmax});
    sd.getLegend().setVisible(true);
    sd.getLegend().setNumberOfLabels(6);
    VisView v = scene.getCurrentView();
    v.setPosition(new DoubleVector(pos));
    v.setFocalPoint(new DoubleVector(focal));
    v.setViewUp(new DoubleVector(up));
    v.setProjectionModeToParallel();
    v.setParallelScale(scale);
    scene.printAndWait(outPng, 1, 2400, 1680);
    s.getSceneManager().remove(scene);
}
```

要点：

- 常用场函数：`Temperature`、`Pressure`（均为 `s.getFieldFunctionManager().getFunction(...)`）。
- 视角：水平面（法向 z）用顶视 `pos = {cx, cy, z+9}`、`focal = {cx, cy, z}`、`up = {0,1,0}`、`scale ≈ 半宽+余量`；竖直面按法向选相机轴，`up = {0,0,1}`，`scale` 需按视口宽高比放大以容纳长边。
- 温度切面建议色标 300–1600 K（核心火焰区饱和），砖垛固体切面 300–1250 K；压力按切面实测范围设置。
- 压力范围可先用 `MinReport`/`MaxReport` 在临时 PlaneSection 上取值，再固定色标。

## 3. 用户场函数（速度幅值）

```java
UserFieldFunction vm = s.getFieldFunctionManager().createFieldFunction();
vm.getTypeOption().setSelected(FieldFunctionTypeOption.Type.SCALAR);
vm.setFunctionName("VelMagPP");
vm.setDimensions(Dimensions.Builder().length(1).time(-1).build());
vm.setDefinition("mag($$Velocity)");
```

## 4. 三维流线（StreamPart + StreamDisplayer）

```java
Region gas = s.getRegionManager().getRegion("Fluid");
FieldFunction vv = s.getFieldFunctionManager().getFunction("Velocity");
PlaneSection seed = plane(s, gas, new double[]{1,0,0}, new double[]{xMid, yMid, zMid});
StreamPart sp = s.getPartManager().createStreamPart(
    new NeoObjectVector(new Object[]{gas}), seed, vv, 60);   // 最后一个 int 为种子数量
Scene scene = s.getSceneManager().createScene("stream_center");
scene.initializeAndWait();
StreamDisplayer std = scene.getDisplayerManager().createStreamDisplayer("stream-d");
std.getInputParts().setObjects(sp);
std.setFieldFunction(vv);
std.getColoringDisplayQuantity().setFieldFunction(vm);
std.getColoringDisplayQuantity().setAutoRange(false);
std.getColoringDisplayQuantity().setRange(new double[]{0.0, 40.0});
std.setColorMode(StreamColorMode.SCALAR);
std.setMode(StreamDisplayerMode.LINES);
std.setWidth(1.5);
std.getLegend().setVisible(true);
```

- 种子数 `1` 只得到极少流线；`60` 在窑膛中心横截面可得到覆盖砖缝通道的密集流线。
- 多部件输入使用 `List<NamedObject>` 与 `setObjects(parts.toArray(new NamedObject[0]))`，不能传 `Object[]`。
- 入口边界逐个创建 StreamPart 也可以工作，但每个边界仅少量流线，视觉效果不如中心截面多种子。

## 5. 已验证的踩坑与替代方案

| 现象 | 原因 | 处理 |
|---|---|---|
| 宏编译报 `setFieldFunctionSpecific` 参数不兼容 | 该接口要求 `FieldFunctionCreator`，不是 `FieldFunction/UserFieldFunction` | 改用 `vd.getVectorDisplayQuantity().setFieldFunction(vv)` 与 `getColoringDisplayQuantity().setFieldFunction(vm)` |
| `Region`/`Boundary` 作为 ScalarDisplayer 输入只显示空白与色标 | 当前版本界面边界/固体区域表面不渲染或不可见 | 改用固体 `Region` 的 PlaneSection 多高度切面；不要反复尝试同一路径 |
| LIC 或 VectorDisplayer 图空白、图例显示 `<Select Function>` | 矢量/LIC 显示器的场函数绑定未生效 | 以速度幅值标量切面 + StreamPart 流线作为交付；若必须用 LIC 需单独回读验证 |
| 砖垛固体竖直切面空白 | 切面落在砖垛之间的烟气缝，未与固体相交 | 选择已知穿过砖垛的高度切面，或先核对几何位置 |
| 渲染慢或内存高 | 单图分辨率高、场景未释放 | 每张图后 `remove(scene)`；分辨率 2400×1680 足够 PPT 使用 |

## 6. 图面检查清单

- 每张图有坐标三轴、图例与单位；色标范围写进 PPT 图注。
- 检查切面是否真正穿过目标区域（固体切面尤其容易落在缝隙中）。
- 流线图确认线密度与颜色映射；图例名称如为默认 `User Field Function N`，在图注中说明其含义。
- 导出后先缩略图拼版检查，再下载全部图片。
