"""逐面计算通风量。面积向量必须朝外；同一开口允许局部双向流动。"""

import argparse
import csv
import json
import math
import sys
from pathlib import Path

# 简化格式以 SI 单位输入；STAR 表头来自面心导出，不可使用顶点值。
STD = "x_m,Ax_m2,Ay_m2,Az_m2,Ux_ms,Uy_ms,Uz_ms,T_K".split(",")
STAR = (
    ["X (m)"] + ["Area[%s] (m^2)" % i for i in "ijk"] + ["Velocity[%s] (m/s)" % i for i in "ijk"] + ["Temperature (K)"]
)


def integrate(rows, columns=STD, split=0.0):
    """先分流向再累加。按 x 分组，不把两组净值之和当作单向风量。"""
    if not math.isfinite(split):
        raise ValueError("分组坐标不是有限数")
    result = {
        key: dict(faces=0, area_m2=0.0, in_m3h=0.0, out_m3h=0.0, in_qT=0.0, out_qT=0.0)
        for key in ("all", "left", "right")
    }
    for line, row in enumerate(rows, 2):
        x, a, b, c, u, v, w, temp = [float(row[n]) for n in columns]
        area = math.sqrt(a * a + b * b + c * c)
        flow = (a * u + b * v + c * w) * 3600.0
        if not all(math.isfinite(t) for t in (area, flow, temp, x)) or area <= 0 or temp <= 0:
            raise ValueError("异常面数据，行号 %d" % line)
        side = "out" if flow >= 0 else "in"
        for k in ("all", "left" if x < split else "right"):
            r = result[k]
            r["faces"] += 1
            r["area_m2"] += area
            r[side + "_m3h"] += abs(flow)
            r[side + "_qT"] += abs(flow) * (temp - 273.15)
    if not result["all"]["faces"]:
        raise ValueError("文件中没有面元")
    for r in result.values():
        r["net_in_m3h"] = r["in_m3h"] - r["out_m3h"]
        for side in ("in", "out"):
            q = r[side + "_m3h"]
            qt = r.pop(side + "_qT")
            r[side + "_C"] = qt / q if q else None
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path)
    p.add_argument("--star", action="store_true", help="使用 STAR 面心 CSV 表头")
    p.add_argument("--split-x-m", type=float, default=0.0)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    with a.csv.open("r", encoding="utf-8-sig", newline="") as f:
        r = integrate(csv.DictReader(f), STAR if a.star else STD, a.split_x_m)
    body = json.dumps(r, indent=2, allow_nan=False)
    if a.out:
        with a.out.open("x", encoding="utf8") as f:
            f.write(body + "\n")
    print(body)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as e:
        print("无法积分：", e, file=sys.stderr)
        sys.exit(2)
