---
name: enclosure-cht-cfd
description: 处理带双风扇、压缩机、翅片换热器和独立工艺气路的机箱共轭传热（CHT），包括制氧机散热。用于 FreeCAD 保流道简化与水密复核、STAR-CCM+ 切割体网格、QFlux 多区设置和回读、MCP 原生出图、换气与热平衡诊断，以及不同网格或求解器的对照报告。不推断氧浓度、吸附周期或泵内部性能。
metadata:
  version: "1.0.0"
---

# 风冷机箱与工艺气路共轭传热

**先把机箱冷却空气、管内热气、传热固体分开，再检查三者的连接。** 风扇总风量不等于机箱换气量；翅片温度不等于气体入塔温度。默认只完成用户指定阶段，不自动发起求解或续算。

## 选择当前阶段

| 用户要做什么 | 先做什么 | 最小交付 |
|---|---|---|
| 清理 STEP、重构阀组、提取流体 | [几何与连通](references/geometry.md) | 原件副本、删保清单、分域体积、端口与界面核查 |
| 划切割体、加密薄片和缝隙 | [STAR 网格与传递](references/mesh.md) | 网格、实际计数、质量极值位置、分区与接口清单 |
| 配 QFlux、给工况、从超算续算 | [多区设置与运行](references/qflux.md) | 工况表、QFX、新进程导出与逐项差异、作业状态 |
| 从原生窗口取云图、去高亮、画流线 | [MCP 操作](references/mcp.md) | 指定进程和数据，原图与视图清单 |
| 解释软件差异、形成汇报 | [量化判读与报告](references/report.md) | 双向风量、分段温差、热收支、可编辑简报与待核项 |

拿到新项目，先复制[交接单](assets/review-sheet.md)到案例目录。资料不足时保留“未知/假设”，不要继承前案的孔径、流量基准、温度、网格尺寸或验收阈值。

## 五分钟演练

在本目录执行。前三条只需 Python 3.8+ 标准库，不启动商业软件。演示工况是**单支路最小设置**，演示报告是**另一个双支路合成对比**；两份数据不代表同一模型。

```text
python scripts/self_test.py
python scripts/qflux_check.py --case assets/plan.demo.json
python scripts/report.py --input assets/results.demo.json --out demo-review
```

报告中应同时看到一个缺热流的支路和相反的左右净风向。加 `--strict` 时，有告警会保留输出并以 3 退出。零退出码只表示完成了所选动作。报告返回 2 代表输入或执行错误；中断后换新目录，不把残留输出当作成品。

可选模块（按需安装 `gmsh`、`python-pptx`、`Pillow`，各依赖按自己的许可证使用）：

```text
python scripts/cad_audit.py --demo --unit mm --out demo-topology.json
python scripts/report.py --input assets/results.demo.json --out demo-deck --pptx
```

## 交付前必须回答

1. 泵入口、排口、分离塔入口和最终出口是否分清？哪条路径是等效的？哪些截面不应有流量？
2. 输入是每路还是总量、实际还是标况、绝压还是表压？环境压力与管内参考压力是否独立？
3. 机箱外界进风、排风、风扇通流和支路质量守恒是否分开统计？是否有同一开口双向流？
4. 温度是气体质量加权、金属面面积加权还是空气体积加权？是否检查了界面两侧热流与金属净热收支？
5. 读取的真是所报告工况与步号吗？开口风向相反、负温、限幅、热差缺失等是否仍显示在简报？

详见[验证范围与复测](references/validation.md)。本工作流不是自动建模器，不安装厂商软件、不携带 CAD、项目结果、许可证、远程地址或企业母版。
