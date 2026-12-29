"""计算工况 SI 清单，按特定导出结构离线核对 QFlux 独立重开 JSON，不写入求解器。"""

import argparse
import json
import math
import sys
from pathlib import Path

# 仅适配随附的 steady / k-epsilon / 常物性、单面对单面结构；版本不符须重新取样。
SCHEMA = 872449
GAS_R = 287.05
ABS_TOL = 1e-9
REL_TOL = 1e-6


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def require(ok, key):
    if not ok:
        raise ValueError(str(key))


def num(v):
    require(type(v) in (int, float) and math.isfinite(v), "存在缺失或非有限数值")
    return v


def same(a, b, label):
    require(math.isclose(num(a), num(b), abs_tol=ABS_TOL, rel_tol=REL_TOL), label)


def constant(field):
    """不能把已失效的 const 缓存误认作生效的热边界。"""
    require(field["type"] == 0 and len(field["const"]) == 1, "应为标量常量")
    return field["const"][0]


def unique(items, field):
    table = {x[field]: x for x in items}
    require(len(table) == len(items), "重复 " + field)
    return table


def plan(c):
    """只把入口实际体积流量换算成质量流量；标况流量不能套用。"""
    require(c["basis"] == "actual_L_min" and c["branches"] and c["fans"], "需要实际入口流量、支路和风扇")
    require(num(c["ambient_C"]) > -273.15 and num(c["pump_C"]) > -273.15, "温度低于绝对零度")
    require(c["pressure_basis"] in ("assumed", "measured", "synthetic"), "标明绝压来源")
    require(c["openings"] and c["pump_walls"], "核对开口和泵壁")
    require(0 < num(c["save_every"]) <= num(c["iterations"]), "检查保存间隔和步数")
    groups = c["regions"]
    z = [n for r in groups.values() for n in r["zones"]]
    require(len(z) == len(set(z)) and all(r["zones"] for r in groups.values()), "网格区不能重复或遗漏")
    require(groups[c["air_region"]]["kind"] == "fluid", "检查机箱流体区")
    entries = {}
    for b in c["branches"]:
        k = b["region"]
        require(k not in entries and k != c["air_region"] and groups[k]["kind"] == "fluid", k)
        t = num(b["inlet_C"]) + 273.15
        q = num(b["actual_L_min"]) / 60000
        p = num(groups[k]["pressure_abs_Pa"])
        require(min(t, q, p) > 0, "检查入口温度、流量和绝压")
        require(len(set(b["monitors"])) == len(b["monitors"]) == 3, "每路需三个不同测温面")
        rho = p / (GAS_R * t)
        entries[k] = dict(temperature_K=t, volume_m3_s=q, density_kg_m3=rho, mass_kg_s=q * rho)
    fluid = {k for k, r in groups.items() if r["kind"] == "fluid"}
    require(fluid == set(entries) | {c["air_region"]}, "流体区域与气路定义不一致")
    endpoints = list(c["openings"]) + list(c["pump_walls"])
    endpoints += [b[a] for b in c["branches"] for a in ("inlet", "outlet")]
    for a, b in c["pairs"]:
        endpoints.extend([a, b])
    require(len(set(endpoints)) == len(endpoints), "边界重名、重复驱动或多重配对")
    unique(c["fans"], "source")
    for f in c["fans"]:
        require([f["source"], f["target"]] in c["pairs"], "风扇配对或源端方向未登记")
        vec, table = f["axis"], f["pq_m3_s_Pa"]
        require(len(vec) == 3, "风扇轴向须为三分量")
        same(sum(num(v) ** 2 for v in vec), 1, "风扇方向须为单位向量")
        qs = []
        for q, p in table:
            num(p)
            qs.append(num(q))
        require(len(qs) >= 2 and all(x < y for x, y in zip(qs, qs[1:])), "曲线按体积流量严格递增")
        require(0 < num(f["relax"]) <= 1, "风扇松弛因子")
    return {
        "status": "PLAN_ONLY",
        "basis": c["pressure_basis"],
        "branches": entries,
        "ambient_K": c["ambient_C"] + 273.15,
        "pump_K": c["pump_C"] + 273.15,
        "zone_count": len(z),
        "pair_count": len(c["pairs"]),
        "fans": c["fans"],
    }


def check(c, d):
    """重开回读检查。只认可明确支持的字段，缺项立即终止。"""
    out = plan(c)
    require(str(d["version"]) == str(SCHEMA), "导出版本不同，请复核字段与枚举")
    regions = unique(d["region"], "name")
    mats = unique(d["material"], "id")
    require(regions.keys() == c["regions"].keys(), "区域名称集合不同")
    steps = d["couplingSolver"]["steady"]
    require((steps["iters"], steps["savedIters"]) == (c["iterations"], c["save_every"]), "步数或保存间隔")
    zone_ids = set()
    owner = {}
    for k, r in regions.items():
        spec = c["regions"][k]
        names = [z[0] for z in r["znName"]]
        require(len(names) == len(r["zone"]) == len(set(names)) and set(names) == set(spec["zones"]), k + " 网格区")
        for i in r["zone"]:
            require(i not in zone_ids, k + " 网格区重复")
            zone_ids.add(i)
        require(r["type"] == {"fluid": 0, "solid": 1}[spec["kind"]], k + " 流固类型")
        require(r["solver"]["time"] == 1 and r["solver"]["energy"], k + " 稳态能量")
        require(r["numericMethod"]["interface"]["interRegion"] == c["inter_region"], k + " 接口插值")
        require(not r["solver"]["radiationModel"]["on"], k + " 未按本配置关闭辐射")
        mat = mats[r["material"]]
        require(mat["name"] == spec["material"], k + " 材料")
        props = c["materials"][mat["name"]]
        fluid = spec["kind"] == "fluid"
        prop_keys = ["density", "thermal", "specialHeat"] + (["viscosity"] if fluid else [])
        for name in prop_keys:
            val = props[name]
            if name == "density" and val == "from_inlet":
                val = out["branches"][k]["density_kg_m3"]
            require(mat[name]["type"] == 0 and num(val) > 0, k + " 常物性 " + name)
            same(mat[name]["const"][0], val, k + " 材料 " + name)
        if fluid:
            require(r["solver"]["turbModel"]["type"] == 2, k + " 湍流模型")
            require(not r["operationCondition"]["gravity"]["on"], k + " 重力设置")
            same(r["operationCondition"]["pressure"]["value"], spec["pressure_abs_Pa"], k + " 参考绝压")
        for b in r["bc"]:
            require(b["zone"] in r["zone"], b["name"] + " 所属网格区")
            owner[b["name"]] = k
    all_bc = [b for r in regions.values() for b in r["bc"]]
    bc = unique(all_bc, "name")
    by_id = unique(all_bc, "id")
    require(len(bc) == c["boundary_count"], "边界总数")
    air = c["air_region"]
    monitors = unique(d["monitor"], "name")

    def thermal(n, k, typ, target):
        b = bc[n]
        require(b["type"] == typ and owner[n] == k, n + " 类型或所属区")
        data = b["publicData"]
        same(constant(data["thermal"]["T"]), target, n + " 温度")
        return data.get("momentum", {})

    for n in c["pump_walls"]:
        thermal(n, air, 1, out["pump_K"])
    for n in c["openings"]:
        m = thermal(n, air, 5, out["ambient_K"])
        same(constant(m["totalP"]), 0, n + " 总表压")
    checked_surfaces = set()
    for b in c["branches"]:
        k = b["region"]
        values = out["branches"][k]
        m = thermal(b["inlet"], k, 3, values["temperature_K"])
        require(m["flowType"] == 0, k + " 流量类型")
        same(constant(m["massRate"]), values["mass_kg_s"], k + " 入口质量流量")
        same(constant(m["volumeRate"]), values["volume_m3_s"], k + " 入口体积流量")
        m = thermal(b["outlet"], k, 6, out["ambient_K"])
        same(constant(m["staticP"]), 0, k + " 出口静表压")
        for n in b["monitors"]:
            v = monitors[n]
            require(v["on"] and v["method"] == 9 and v["regions"] == [regions[k]["id"]], n + " 质量加权监测")
            require([x["innerName"] for x in v["vars"] if x["state"]] == ["T"], n + " 监测变量")
            require(len(v["surfaces"]) == 1, n + " 截面数量")
            key = (k, v["surfaces"][0]["file"])
            require(key[1] and key not in checked_surfaces, n + " 监测截面文件为空或重复")
            checked_surfaces.add(key)
    pairs = {frozenset(x) for x in c["pairs"]}
    got = set()
    for g in d["interfaceGroup"]:
        require(len(g["sideA"]) == len(g["sideB"]) == 1, "只核对一对一接口组")
        got.add(frozenset(by_id[g[key][0]]["name"] for key in ("sideA", "sideB")))
    require(len(got) == len(d["interfaceGroup"]) and got == pairs, "接口清单不同")
    fan_side = {}
    for f in c["fans"]:
        fan_side[f["source"]] = (f, True)
        fan_side[f["target"]] = (f, False)
    for a, b in c["pairs"]:
        for u, v in ((a, b), (b, a)):
            p = bc[u]["publicData"]
            require(bc[u]["type"] == 10 and p["faceId"] == bc[v]["id"], u + " 反向配对")
            fan = p.get("momentum", {}).get("fan")
            require((fan is not None) == (u in fan_side), u + " 风扇驱动归属")
            if fan is not None:
                f, source = fan_side[u]
                pq = fan["pJump"]
                require(
                    owner[u] == air and fan["source"] is source and pq["type"] == 1 and pq["variable"] == "Q",
                    u + " 风扇来源",
                )
                same(fan["relaxationFactor"], f["relax"], u + " 风扇松弛")
                require(fan["direction"] == f["axis"] and len(pq["table"]) == len(f["pq_m3_s_Pa"]), u + " 方向或点数")
                for (q, p0), (q1, p1) in zip(pq["table"], f["pq_m3_s_Pa"]):
                    same(q, q1, u + " 曲线流量")
                    same(p0, p1, u + " 曲线静压")
    require({n for n, b in bc.items() if b["type"] == 5} == set(c["openings"]), "压力入口清单")
    require({n for n, b in bc.items() if b["type"] == 3} == {e["inlet"] for e in c["branches"]}, "气体入口清单")
    require({n for n, b in bc.items() if b["type"] == 6} == {e["outlet"] for e in c["branches"]}, "气体出口清单")
    require({n for n, b in bc.items() if b["type"] == 10} == set().union(*pairs), "接口存在遗漏")
    out["status"] = "CHECKED_FIELDS_ONLY"
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", type=Path, required=True)
    ap.add_argument("--reopen", type=Path, help="从保存后的 QFX 在新进程导出")
    ap.add_argument("--out", type=Path, help="只写入新文件")
    args = ap.parse_args()
    try:
        cfg = read(args.case)
        result = check(cfg, read(args.reopen)) if args.reopen else plan(cfg)
        data = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        if args.out:
            with args.out.open("x", encoding="utf8") as f:
                f.write(data + "\n")
        print(data)
    except (ValueError, TypeError, KeyError, IndexError, OSError, AttributeError) as exc:
        print("核查中止，不能视为通过：", exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
