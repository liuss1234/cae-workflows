#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""使用 Gmsh OCC 内核执行可重复的 CAD 几何基础清理。

支持 STEP、IGES/IGS 和 BREP。脚本执行基础拓扑修复与诊断；重复实体碎片化需显式启用。
脚本不识别工程特征或自动去特征；小边/小面修复仍可能影响局部拓扑，关键孔、圆角和薄壁须人工核对。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any


# ===== 可调参数（命令行参数优先） =====
DEFAULT_TOLERANCE = 1.0e-8       # OCC 修复容差，单位与 CAD 文件一致
DEFAULT_FIX_DEGENERATED = True  # 修复退化边/面
DEFAULT_FIX_SMALL_EDGES = True   # 尝试修复小边；须复核邻近窄槽、圆角等特征
DEFAULT_FIX_SMALL_FACES = True   # 尝试修复小面
DEFAULT_SEW_FACES = True         # 缝合相邻面
DEFAULT_MAKE_SOLIDS = True       # 尝试将闭合壳构造成实体
SUPPORTED_INPUT_EXTENSIONS = {".step", ".stp", ".iges", ".igs", ".brep"}
SUPPORTED_OUTPUT_EXTENSIONS = {".step", ".stp", ".brep"}


def load_gmsh() -> Any:
    """导入 Gmsh Python API；缺少依赖时给出明确安装命令。"""
    try:
        import gmsh  # type: ignore
        return gmsh
    except ImportError as exc:
        raise RuntimeError(
            "未找到 gmsh Python 包。请执行：python -m pip install gmsh"
        ) from exc


def parse_args() -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="清理并检查 STEP/IGES/BREP 几何")
    parser.add_argument("input", type=Path, help="输入 CAD 文件")
    parser.add_argument("-o", "--output", type=Path, help="输出文件，建议使用 .step 或 .brep")
    parser.add_argument(
        "--tolerance", type=float, default=DEFAULT_TOLERANCE,
        help=f"OCC 修复容差，默认 {DEFAULT_TOLERANCE:g}"
    )
    parser.add_argument(
        "--no-degenerated-fix", dest="fix_degenerated", action="store_false",
        default=DEFAULT_FIX_DEGENERATED, help="关闭退化几何修复",
    )
    parser.add_argument(
        "--no-small-edge-fix", dest="fix_small_edges", action="store_false",
        default=DEFAULT_FIX_SMALL_EDGES, help="关闭小边修复",
    )
    parser.add_argument(
        "--no-small-face-fix", dest="fix_small_faces", action="store_false",
        default=DEFAULT_FIX_SMALL_FACES, help="关闭小面修复",
    )
    parser.add_argument(
        "--no-sew", dest="sew_faces", action="store_false",
        default=DEFAULT_SEW_FACES, help="关闭相邻面缝合",
    )
    parser.add_argument(
        "--no-make-solids", dest="make_solids", action="store_false",
        default=DEFAULT_MAKE_SOLIDS, help="关闭闭合壳实体构造",
    )
    parser.add_argument(
        "--remove-all-duplicates", action="store_true",
        help="执行 Gmsh removeAllDuplicates；可能对最高维实体做布尔碎片化，默认关闭",
    )
    parser.add_argument("--force", action="store_true", help="允许覆盖已存在的输出文件")
    parser.add_argument("--report", type=Path, help="JSON 检查报告路径")
    return parser.parse_args()


def entity_summary(gmsh: Any) -> dict[str, int]:
    """统计当前模型中点、线、面、实体的数量。"""
    return {
        str(dim): len(gmsh.model.getEntities(dim))
        for dim in range(4)
    }


def bounding_box(gmsh: Any) -> list[float] | None:
    """返回模型包围盒；没有几何实体时返回 None。"""
    entities = gmsh.model.getEntities()
    if not entities:
        return None
    boxes = [gmsh.model.getBoundingBox(dim, tag) for dim, tag in entities]
    return [
        min(box[0] for box in boxes), min(box[1] for box in boxes), min(box[2] for box in boxes),
        max(box[3] for box in boxes), max(box[4] for box in boxes), max(box[5] for box in boxes),
    ]


def geometry_metrics(gmsh: Any) -> dict[str, Any]:
    """统计面面积、实体体积和面边关联；这些数值是诊断量，不是有效性证明。"""
    surfaces = gmsh.model.getEntities(2)
    solids = gmsh.model.getEntities(3)
    metrics: dict[str, Any] = {
        "surface_area_sum": None,
        "solid_volume_sum": None,
        "edge_incidence": {
            "available": False,
            "surface_count": len(surfaces),
            "unique_edge_count": 0,
            "free_edge_count": None,
            "more_than_two_faces_count": None,
            "incidence_histogram": {},
            "error": None,
        },
        "notes": [
            "面积/体积按实体逐项求和；存在重叠或重复实体时可能重复计数。",
            "边关联统计仅按曲线 tag 计数，不能证明 B-rep 有效、无自交或没有缺面。",
        ],
    }

    try:
        metrics["surface_area_sum"] = sum(
            float(gmsh.model.occ.getMass(2, tag)) for _, tag in surfaces
        )
    except Exception as exc:  # noqa: BLE001 - 指标失败不应阻止几何导出
        metrics["surface_area_error"] = str(exc)
    try:
        metrics["solid_volume_sum"] = sum(
            float(gmsh.model.occ.getMass(3, tag)) for _, tag in solids
        )
    except Exception as exc:  # noqa: BLE001 - 指标失败不应阻止几何导出
        metrics["solid_volume_error"] = str(exc)

    if not surfaces:
        metrics["edge_incidence"]["error"] = "模型没有二维面，无法统计面边关联。"
        return metrics

    try:
        edge_surfaces: dict[int, set[int]] = {}
        for _, surface_tag in surfaces:
            boundary = gmsh.model.getBoundary(
                [(2, surface_tag)], combined=False, oriented=False, recursive=False
            )
            # getBoundary 对二维面返回一维曲线；过滤可防版本差异或退化结果。
            for dim, edge_tag in boundary:
                if dim == 1:
                    edge_surfaces.setdefault(int(edge_tag), set()).add(int(surface_tag))
        histogram: dict[str, int] = {}
        incidences = [len(face_tags) for face_tags in edge_surfaces.values()]
        for incidence in incidences:
            key = str(incidence)
            histogram[key] = histogram.get(key, 0) + 1
        metrics["edge_incidence"].update({
            "available": True,
            "unique_edge_count": len(edge_surfaces),
            "free_edge_count": sum(count == 1 for count in incidences),
            "more_than_two_faces_count": sum(count > 2 for count in incidences),
            "incidence_histogram": histogram,
        })
    except Exception as exc:  # noqa: BLE001 - 兼容不同 Gmsh/OCC 版本
        metrics["edge_incidence"]["error"] = str(exc)
    return metrics


def configure_import_healing(gmsh: Any, args: argparse.Namespace) -> dict[str, bool]:
    """设置并记录 Gmsh 导入时的 OCC healing 开关。"""
    options = {
        "fix_degenerated": args.fix_degenerated,
        "fix_small_edges": args.fix_small_edges,
        "fix_small_faces": args.fix_small_faces,
        "sew_faces": args.sew_faces,
        "make_solids": args.make_solids,
    }
    option_names = {
        "fix_degenerated": "Geometry.OCCFixDegenerated",
        "fix_small_edges": "Geometry.OCCFixSmallEdges",
        "fix_small_faces": "Geometry.OCCFixSmallFaces",
        "sew_faces": "Geometry.OCCSewFaces",
        "make_solids": "Geometry.OCCMakeSolids",
    }
    for key, option_name in option_names.items():
        gmsh.option.setNumber(option_name, int(options[key]))
    return options


def clean_geometry(gmsh: Any, args: argparse.Namespace) -> dict[str, Any]:
    """导入、修复、同步并检查几何，返回可序列化报告。"""
    input_path = args.input.resolve()
    gmsh.model.add(input_path.stem)
    import_healing = configure_import_healing(gmsh, args)
    imported = gmsh.model.occ.importShapes(str(input_path), highestDimOnly=False)
    gmsh.model.occ.synchronize()
    before = entity_summary(gmsh)
    before_box = bounding_box(gmsh)
    before_metrics = geometry_metrics(gmsh)

    # healing 返回实体集合在 Gmsh 版本间可能有差异；保留可读数量供追踪。
    healed = gmsh.model.occ.healShapes(
        imported,
        args.tolerance,
        import_healing["fix_degenerated"],
        import_healing["fix_small_edges"],
        import_healing["fix_small_faces"],
        import_healing["sew_faces"],
        import_healing["make_solids"],
    )
    healed_entities = [list(item) for item in healed] if healed is not None else []
    if args.remove_all_duplicates:
        gmsh.model.occ.removeAllDuplicates()
    gmsh.model.occ.synchronize()

    after = entity_summary(gmsh)
    after_box = bounding_box(gmsh)
    after_metrics = geometry_metrics(gmsh)
    highest_dim = max((int(dim) for dim, count in after.items() if count), default=None)
    warnings = [
        "清理不等于物理特征简化；请确认孔、间隙、圆角和薄壁是否应保留。",
        "导入后的基线可能已经受 Gmsh 导入阶段 OCC 修复影响；报告不代表未修改的原始 B-rep 状态。",
        "基础 healing 不会自动推断设计意图、补齐任意缺失面或可靠判定自交。",
        "导出后仍需在目标前处理器中复核封闭性、连通性、单位、流体域和边界命名。",
    ]
    edges = after_metrics["edge_incidence"]
    if edges["available"] and edges["free_edge_count"]:
        warnings.append(f"检测到 {edges['free_edge_count']} 条只关联一个面的自由边；需定位并判断是开放壳还是缺口。")
    if edges["available"] and edges["more_than_two_faces_count"]:
        warnings.append(f"检测到 {edges['more_than_two_faces_count']} 条关联超过两个面的边；需检查非流形拓扑。")
    if after["3"] == 0:
        warnings.append("输出模型没有三维实体；曲面壳不能直接视为封闭流体体积。")
    if args.remove_all_duplicates:
        warnings.append("已启用 removeAllDuplicates；Gmsh 可能对最高维实体执行布尔碎片化，请核对分区和实体数量。")
    return {
        "schema_version": 2,
        "gmsh_version": str(getattr(gmsh, "__version__", "unknown")),
        "input": str(input_path),
        "output": str(args.output),
        "report": str(args.report),
        "command_line": [sys.argv[0], *sys.argv[1:]],
        "units": "沿用 CAD 坐标单位；脚本不自动识别或换算长度单位。",
        "tolerance": args.tolerance,
        "measurement_stage_before": "导入和 importShapes 完成后、显式 healShapes 之前；导入阶段可能已应用 OCC healing，该阶段不由 --tolerance 单独控制。",
        "tolerance_scope": "--tolerance 仅传给显式 occ.healShapes；导入阶段使用的容差/修复行为由 Gmsh/OCC 导入流程决定。",
        "imported_entity_count": len(imported),
        "healing_result_entity_count": len(healed_entities),
        "options": {
            **import_healing,
            "remove_all_duplicates": bool(args.remove_all_duplicates),
        },
        "entities_before": before,
        "entities_after": after,
        "highest_dimension": highest_dim,
        "bounding_box_before": before_box,
        "bounding_box_after": after_box,
        "metrics_before": before_metrics,
        "metrics_after": after_metrics,
        "warnings": warnings,
    }


def main() -> int:
    """程序入口，负责参数校验、异常捕获和输出。"""
    args = parse_args()
    temporary_paths: list[Path] = []
    initialized = False
    try:
        if not args.input.is_file():
            raise FileNotFoundError(f"输入文件不存在：{args.input}")
        args.input = args.input.resolve()
        if args.input.suffix.lower() not in SUPPORTED_INPUT_EXTENSIONS:
            raise ValueError(f"不支持的输入格式：{args.input.suffix}；支持 {', '.join(sorted(SUPPORTED_INPUT_EXTENSIONS))}")
        if not math.isfinite(args.tolerance) or args.tolerance <= 0:
            raise ValueError("--tolerance 必须是有限正数")
        if args.output is None:
            default_suffix = args.input.suffix.lower()
            if default_suffix in {".iges", ".igs"}:
                default_suffix = ".step"
            args.output = args.input.with_name(f"{args.input.stem}_cleaned{default_suffix}")
        args.output = args.output.resolve()
        if args.output.suffix.lower() not in SUPPORTED_OUTPUT_EXTENSIONS:
            raise ValueError(f"不支持的输出格式：{args.output.suffix}；支持 {', '.join(sorted(SUPPORTED_OUTPUT_EXTENSIONS))}")
        if args.output == args.input:
            raise ValueError("输出文件不能覆盖输入文件，请使用新的输出路径")
        if args.report is None:
            args.report = args.output.with_suffix(".json")
        args.report = args.report.resolve()
        if args.report in {args.input, args.output}:
            raise ValueError("报告路径不能与输入或 CAD 输出路径相同")
        existing_paths = [path for path in (args.output, args.report) if path.exists()]
        if existing_paths and not args.force:
            raise FileExistsError(
                "目标文件已存在；如需覆盖请使用 --force：" + ", ".join(str(path) for path in existing_paths)
            )

        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.report.parent.mkdir(parents=True, exist_ok=True)

        gmsh = load_gmsh()
        gmsh.initialize([sys.argv[0], "-no_popup"])
        initialized = True
        gmsh.option.setNumber("General.Terminal", 0)
        try:
            report = clean_geometry(gmsh, args)
            cad_fd, cad_temp_name = tempfile.mkstemp(
                prefix=f".{args.output.stem}.",
                suffix=f".tmp{args.output.suffix}",
                dir=str(args.output.parent),
            )
            os.close(cad_fd)
            cad_temp = Path(cad_temp_name)
            temporary_paths.append(cad_temp)
            report_fd, report_temp_name = tempfile.mkstemp(
                prefix=f".{args.report.stem}.", suffix=".tmp.json", dir=str(args.report.parent)
            )
            os.close(report_fd)
            report_temp = Path(report_temp_name)
            temporary_paths.append(report_temp)

            # 先完整写入临时文件，成功后再替换目标，避免中断留下半个 CAD/JSON 文件。
            gmsh.write(str(cad_temp))
            report_temp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        finally:
            try:
                gmsh.finalize()
            finally:
                initialized = False

        os.replace(cad_temp, args.output)
        temporary_paths.remove(cad_temp)
        os.replace(report_temp, args.report)
        temporary_paths.remove(report_temp)

        print(f"清理完成：{args.output}")
        print(f"检查报告：{args.report}")
        return 0
    except Exception as exc:  # noqa: BLE001 - 命令行工具需要把错误转成可读信息
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    finally:
        if initialized:
            try:
                gmsh.finalize()  # type: ignore[name-defined]
            except Exception:  # noqa: BLE001 - 清理阶段不覆盖主错误
                pass
        for temporary_path in temporary_paths:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
