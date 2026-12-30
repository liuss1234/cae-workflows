"""按统一截面和符号生成两算例诊断：Markdown、CSV、JSON，可选可编辑简报。"""

import argparse
import csv
import json
import math
from pathlib import Path
import sys

# 不内置验收线。示例阈值仅供演示，真实项目另行审签。
TEMPS = ("pump_C", "hx_in_C", "hx_out_C", "delivery_C")
HEAD = ["算例", "支路", "泵出口 ℃", "换热前 ℃", "换热后 ℃", "交付截面 ℃", "末段变化 K", "质量差 %", "热差 %"]
DIFF = ["支路", "上游贡献 K", "换热段贡献 K", "下游贡献 K", "交付温差 K"]
FLOW = ["算例", "风扇合计", "单向进风", "单向出风", "左排净进风", "右排净进风"]


def val(x):
    if type(x) not in (float, int) or not math.isfinite(x):
        raise ValueError("应提供有限数值，不能用空值代替测量")
    return float(x)


def name(s):
    if not isinstance(s, str) or not s or len(s) > 36 or s[0] in "=+-@" or any(x in s for x in "\r\n\t|<>"):
        raise ValueError("名称应简短，不能包含表格控制符或公式前缀")
    return s


def diagnostics(d):
    """以同边界、同测点为输入前提；筛查不自动代替工程验收。"""
    tag = {"synthetic": "合成演示，不代表工程结果", "case": "阶段诊断，未作设计验收"}[d["source"]]
    limits = {n: val(d["limits"][n]) for n in ("mass_pct", "heat_pct", "drift_K")}
    if min(limits.values()) <= 0 or len(d["cases"]) != 2:
        raise ValueError("需要两组可比较数据和项目另定的正筛查限值")
    a, b = d["cases"]
    if a["id"] == b["id"] or not a["lines"] or a["lines"].keys() != b["lines"].keys():
        raise ValueError("算例名应不同，支路集应相同且非空")
    if a["sections"] != b["sections"] or not a["sections"] or a["window"] != b["window"]:
        raise ValueError("截面版本或迭代统计窗口不一致")
    flags, records, diff, flows = [], [], [], []
    for case in (a, b):
        k = name(case["id"])
        step, window = case["step"], case["window"]
        if type(window) is not int or type(step) is not int or not 0 < window < step:
            raise ValueError("检查步数与统计窗口")
        if not isinstance(case["issues"], list):
            raise ValueError("必须显式记录已知问题")
        flags += [k + "：" + str(issue) for issue in case["issues"]]
        for label, r in case["lines"].items():
            key = k + " / " + name(label)
            temps = [val(r[t]) for t in TEMPS]
            if min(temps) <= -273.15:
                raise ValueError("温度单位应为摄氏度")
            mi, mo = val(r["signed_in_kg_s"]), val(r["signed_out_kg_s"])
            if not mi < 0 < mo:
                raise ValueError(key + " 需统一流入负、流出正，再核对反向流")
            mass = 100 * abs(mi + mo) / max(abs(mi), abs(mo))
            drift = temps[-1] - val(r["earlier_delivery_C"])
            hot, cold = r.get("metal_in_W"), r.get("metal_out_W")
            heat = None
            if hot is None or cold is None or val(hot) <= 0:
                flags.append(key + "：缺少有效金属侧吸热或放热，热差不可判定")
            else:
                heat = 100 * abs(hot - val(cold)) / hot
                if heat > limits["heat_pct"]:
                    flags.append(key + "：金属热收支差 %.2f%% 超出筛查线" % heat)
            if mass > limits["mass_pct"]:
                flags.append(key + "：支路质量差 %.4f%% 超出筛查线" % mass)
            if abs(drift) > limits["drift_K"]:
                flags.append(key + "：末 %d 步交付温度变化 %+.3f K" % (window, drift))
            records.append([k, label, *temps, drift, mass, heat])
        vents = case["vents"]
        fan = sum(val(i) for i in case["fan_m3h"])
        if not case["fan_m3h"] or min(case["fan_m3h"]) <= 0:
            flags.append(k + "：缺少风扇工作点或净流向异常")
        row = [val(vents["all"][x]) for x in ("in_m3h", "out_m3h")]
        if min(row) < 0:
            raise ValueError("单向体积流量应非负")
        for x in ("in_m3h", "out_m3h"):
            if not math.isclose(
                sum(val(vents[i][x]) for i in ("left", "right")), vents["all"][x], rel_tol=1e-5, abs_tol=1e-6
            ):
                raise ValueError(k + "：左右排与总风量不符，检查是否采用未舍入值")
        flows.append(
            [k, fan, *row, *[val(vents[side]["in_m3h"]) - val(vents[side]["out_m3h"]) for side in ("left", "right")]]
        )
    for label, left in a["lines"].items():
        right = b["lines"][label]
        delta = [right[t] - left[t] for t in TEMPS]
        if abs(delta[0]) > 1.0e-6:
            raise ValueError("泵口温度不一致，不能直接作同工况分解")
        diff.append([label, *[delta[i] - delta[i - 1] for i in (1, 2, 3)], delta[3]])
    for i, side in ((4, "左"), (5, "右")):
        if flows[0][i] * flows[1][i] < 0:
            flags.append(side + "排净风向相反：核对法向、压力边界和回流处理")
    return {
        "stage": tag,
        "issues": flags,
        "lines": records,
        "segments": diff,
        "flows": flows,
        "scope": "仅检查已列指标，不替代网格独立性、界面守恒和试验验证。",
        "limits": limits,
    }


def pretty(row):
    return [("缺数据" if x is None else ("%.3f" % x if isinstance(x, float) else str(x))) for x in row]


def generate(inp, out, pptx=False, master=None):
    d = json.loads(inp.read_text(encoding="utf-8-sig"))
    result = diagnostics(d)
    a, b = d["cases"]
    boundary = "；".join("%s 第 %d 步" % (s["id"], s["step"]) for s in d["cases"])
    title = "机箱共轭传热对照"
    intro = [
        result["stage"],
        boundary,
        str(d["conditions"]),
        "温差方向：%s 减 %s。统计窗口 %d 步。" % (b["id"], a["id"], a["window"]),
    ]
    content = ["# " + title, *intro, "## 判读", result["scope"]]
    if not result["issues"]:
        content.append("所列检查未触发告警，仍需人工审查。")
    content += ["- " + v for v in result["issues"]]
    tables = [
        ("lines", "气路温度与守恒", HEAD, "管内按质量流量加权。热差按金属净收支差的绝对值除以吸热量。"),
        ("segments", "差值在哪段产生", DIFF, "本段贡献 = 末端软件间温差 − 起点软件间温差。负贡献表示有符号差值减小。"),
        (
            "flows",
            "机箱换气与风扇工作点 (m³/h)",
            FLOW,
            "净进风 = 进风 − 排风。风扇流量包含内循环，不能直接视为外部换气量。",
        ),
    ]
    for key, caption, header, note in tables:
        content += ["## " + caption, note, "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
        content.extend("| " + " | ".join(pretty(r)) + " |" for r in result[key])
    content += [
        "## 筛查限值（本次输入，不是行业标准）",
        "质量差 %(mass_pct)g%%，热差 %(heat_pct)g%%，末段温度变化绝对值 %(drift_K)g K。" % result["limits"],
    ]
    out.mkdir(parents=True, exist_ok=False)
    for key, _, header, _ in tables:
        with (out / (key + ".csv")).open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            writer.writerows(result[key])
    (out / "audit.json").write_text(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf8")
    markdown = "\n\n".join(s for s in content).replace(" |\n\n|", " |\n|").replace("---|\n\n|", "---|\n|")
    (out / "report.md").write_text(markdown + "\n", encoding="utf8")
    if pptx:
        from briefing import build

        build(out / "review.pptx", master, title, intro, tables, result, d.get("views", []), inp.parent)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True, help="新目录")
    ap.add_argument("--pptx", action="store_true", help="附带生成可编辑简报，需 python-pptx")
    ap.add_argument("--master", type=Path, help="自有 16:9 零页母版，须有空白版式")
    ap.add_argument("--strict", action="store_true", help="有告警时输出文件后返回 3")
    a = ap.parse_args()
    if a.master and not a.pptx:
        ap.error("--master 需要 --pptx")
    try:
        result = generate(a.input, a.out, a.pptx, a.master)
        print(result["stage"], "告警", len(result["issues"]), result["scope"])
        return 3 if a.strict and result["issues"] else 0
    except (ValueError, KeyError, IndexError, OSError, TypeError, ImportError, AttributeError) as exc:
        print("报告生成失败，请核对输入并使用新目录：", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
