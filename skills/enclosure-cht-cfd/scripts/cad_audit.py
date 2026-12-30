"""用 Gmsh/OCC 只读回查装配拓扑。不会修补、合并、删除几何，也不会生成网格。"""

import argparse
import collections
import hashlib
import json
import math
from pathlib import Path

# 默认只报告拓扑。用户给出最小网格尺寸后，才对 1/3 阈值进行候选筛查。
SCALE = {"mm": 1.0, "m": 1000.0}
LIMIT = 24


def audit(g, unit, h_mm, limit):
    """面、边编号仅在本次导入有效；各体独立统计，保留圆柱接缝的重复边。"""
    m, occ = g.model, g.model.occ
    scale = SCALE[unit]
    threshold = h_mm / 3.0
    solids, owners = [], collections.defaultdict(list)
    all_faces = {i for _, i in m.getEntities(2)}

    def children(dim, key):
        return [abs(tag) for _, tag in m.getBoundary([(dim, key)], combined=False, oriented=True)]

    def locator(dim, tag):
        return {"tag": tag, "center_mm": [x * scale for x in occ.getCenterOfMass(dim, tag)]}

    for _, tag in m.getEntities(3):
        faces = children(3, tag)
        refs = collections.Counter()
        for face in faces:
            owners[face].append(tag)
            refs.update(children(2, face))
        length = {i: occ.getMass(1, i) * scale for i in refs}
        bad = [i for i, count in refs.items() if count != 2]
        short = sorted((i for i in refs if length[i] < threshold), key=length.get)
        area = {i: occ.getMass(2, i) * scale**2 for i in faces}
        small = sorted((i for i in area if area[i] < threshold**2), key=area.get)
        solids.append(
            {
                **locator(3, tag),
                "volume_mm3": occ.getMass(3, tag) * scale**3,
                "faces": len(faces),
                "free_edge_candidates": sum(n == 1 for n in refs.values()),
                "nonmanifold_candidates": sum(n > 2 for n in refs.values()),
                "edge_samples": [dict(locator(1, i), uses=refs[i]) for i in bad[:limit]],
                "short_edge_count": len(short),
                "tiny_face_count": len(small),
                "short_edges": [dict(locator(1, i), length_mm=length[i]) for i in short[:limit]],
                "tiny_faces": [dict(locator(2, i), area_mm2=area[i]) for i in small[:limit]],
            }
        )
    orphan = sorted(all_faces - set(owners))
    conflict = [f for f, ids in owners.items() if len(ids) > 2 or len(set(ids)) != len(ids)]
    blocked = (
        not solids
        or orphan
        or conflict
        or any(v["volume_mm3"] <= 0 or v["free_edge_candidates"] or v["nonmanifold_candidates"] for v in solids)
    )
    return {
        "screen": "REVIEW" if blocked else "NO_OBVIOUS_OPEN_EDGE",
        "scope": "仅筛查引用次数。接缝、退化边须复核；不证明水密、通流、无穿透或接口匹配。",
        "import_unit": unit,
        "threshold_mm": threshold,
        "bodies": solids,
        "orphan_faces": len(orphan),
        "orphan_sample": orphan[:limit],
        "shared_face_count": sum(len(set(ids)) == 2 for ids in owners.values()),
        "conflicts": conflict,
        "bbox_mm": [x * scale for x in m.getBoundingBox(-1, -1)],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--cad", type=Path, help="经审查的 STEP 或 BREP 副本")
    src.add_argument("--demo", action="store_true", help="只在内存构造两个共面的合成体")
    ap.add_argument("--unit", choices=SCALE, required=True, help="OCC 导入后的坐标单位，不是文件名标注")
    ap.add_argument("--h-mm", type=float, default=0, help="最小目标网格尺寸，零表示不筛尺寸")
    ap.add_argument("--limit", type=int, default=LIMIT, help="每体每类最多列出的定位条数")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    if args.out.exists() or not math.isfinite(args.h_mm) or args.h_mm < 0 or args.limit < 1:
        ap.error("输出须为新文件；尺寸应为非负有限数，定位条数至少为 1")
    if args.cad and args.cad.suffix.lower() not in (".step", ".stp", ".brep", ".brp"):
        ap.error("只接收 STEP/BREP")
    import gmsh

    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("audit")
        occ = gmsh.model.occ
        if args.demo:
            a = occ.addBox(0, 0, 0, 12, 8, 5)
            b = occ.addBox(12, 0, 0, 3, 8, 5)
            occ.fragment([(3, a)], [(3, b)])
        else:
            occ.importShapes(str(args.cad.resolve(strict=True)), highestDimOnly=False)
        occ.synchronize()
        result = audit(gmsh, args.unit, args.h_mm, args.limit)
        result["gmsh"] = gmsh.__version__
        if args.cad:
            sha = hashlib.sha256()
            with args.cad.open("rb") as f:
                for block in iter(lambda: f.read(1048576), b""):
                    sha.update(block)
            result["sha256"] = sha.hexdigest()
    finally:
        gmsh.finalize()
    with args.out.open("x", encoding="utf8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
    print(result["screen"], "bodies:", len(result["bodies"]), "shared:", result["shared_face_count"])
    return 2 if result["screen"] == "REVIEW" else 0


if __name__ == "__main__":
    raise SystemExit(main())
