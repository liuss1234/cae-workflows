"""标准库自检。合成对象只测读取约定，绝不打开 GUI、调用商业求解器或提交任务。"""

import argparse
import ast
import copy
import json
import math
from pathlib import Path
import tempfile
import unittest

import mcp_view
import qflux_check as q
import report
import vent

ASSETS = Path(__file__).resolve().parent.parent / "assets"


def mock_reopen(c):
    """一套最小合成回读字段，不是可由 QFlux 打开的工程。"""
    unit = q.plan(c)["branches"]["Line"]

    def const(v):
        return {"type": 0, "const": [v]}

    def region(i, k, zones):
        r = c["regions"][k]
        return {
            "id": i,
            "name": k,
            "type": int(i == 2),
            "zone": zones,
            "material": i,
            "znName": [[v, v] for v in r["zones"]],
            "bc": [],
            "solver": {"time": 1, "energy": True, "radiationModel": {"on": False}, "turbModel": {"type": 2}},
            "numericMethod": {"interface": {"interRegion": 0}},
            "operationCondition": {"gravity": {"on": False}, "pressure": {"value": r.get("pressure_abs_Pa")}},
        }

    regs = [region(0, "Air", [0, 1]), region(1, "Line", [2]), region(2, "Metal", [3])]
    mats = [
        {"name": k, "id": i, **{n: const(unit["density_kg_m3"] if v == "from_inlet" else v) for n, v in spec.items()}}
        for i, (k, spec) in enumerate(c["materials"].items())
    ]
    bounds = {}

    def add(n, i, typ, t=None, **kw):
        b = {
            "name": n,
            "type": typ,
            "id": len(bounds) + 100,
            "zone": regs[i]["zone"][0],
            "publicData": {"thermal": {"T": const(t)}, "momentum": kw},
        }
        regs[i]["bc"].append(b)
        bounds[n] = b
        return b

    for n in ("SlotA", "SlotB"):
        add(n, 0, 5, 293.15, totalP=const(0))
    add("Heater", 0, 1, 315.15)
    add("Supply", 1, 3, 343.15, flowType=0, massRate=const(unit["mass_kg_s"]), volumeRate=const(0.0002))
    add("Exit", 1, 6, 293.15, staticP=const(0))
    interfaces = []
    for i, (first, second) in enumerate(c["pairs"]):
        x = add(first, int(i == 2), 10)
        y = add(second, 2 if i > 1 else 0, 10)
        if i < 2:
            bounds["FanIn" if i == 0 else "FanFace"]["zone"] = 1
        for j, (u, v) in enumerate(((x, y), (y, x))):
            u["publicData"]["faceId"] = v["id"]
            if i == 1:
                u["publicData"]["momentum"]["fan"] = {
                    "source": j == 0,
                    "direction": [0, -1, 0],
                    "relaxationFactor": 0.1,
                    "pJump": {"variable": "Q", "type": 1, "table": [[0, 100], [0.02, 50], [0.04, 0]]},
                }
        interfaces.append({"sideA": [x["id"]], "sideB": [y["id"]]})
    return {
        "version": q.SCHEMA,
        "region": regs,
        "material": mats,
        "couplingSolver": {"steady": {"iters": 800, "savedIters": 100}},
        "monitor": [
            {
                "name": k,
                "method": 9,
                "vars": [{"innerName": "T", "state": True}],
                "surfaces": [{"file": k + ".stl"}],
                "regions": [1],
                "on": 1,
            }
            for k in ("Before", "After", "Delivery")
        ],
        "interfaceGroup": interfaces,
    }


class TestWorkflow(unittest.TestCase):
    def setUp(self):
        self.c = q.read(ASSETS / "plan.demo.json")
        self.d = q.read(ASSETS / "results.demo.json")

    def test_plan_and_readback(self):
        v = q.check(self.c, mock_reopen(self.c))
        self.assertEqual(v["status"], "CHECKED_FIELDS_ONLY")
        self.assertAlmostEqual(v["branches"]["Line"]["mass_kg_s"], 0.0003248691)
        self.c["basis"] = "standard"
        self.assertRaises(ValueError, q.plan, self.c)

    def test_bad_readback(self):
        for case in ("source", "pair", "energy", "T", "monitor", "cut", "quantity", "pressure"):
            v = mock_reopen(self.c)
            r = v["region"]
            b = {j["name"]: j["publicData"] for i in r for j in i["bc"]}
            if case == "source":
                b["AirSink"]["momentum"]["fan"]["source"] = True
            elif case == "pair":
                b["Bore"]["faceId"] = -1
            elif case == "energy":
                r[2]["solver"]["energy"] = False
            elif case == "T":
                b["Supply"]["thermal"]["T"]["type"] = 1
            elif case == "cut":
                v["monitor"][1]["surfaces"] = v["monitor"][0]["surfaces"]
            elif case == "quantity":
                b["Supply"]["momentum"]["massRate"]["const"] = [0.002]
            elif case == "monitor":
                v["monitor"][1]["method"] = 0
            else:
                r[1]["operationCondition"]["pressure"]["value"] = 1
            with self.subTest(case=case):
                self.assertRaises(ValueError, q.check, self.c, v)

    def test_two_way_faces(self):
        rows = [
            dict(zip(vent.STD, [x, 0, -0.001, 0, u, vy, 0, t]))
            for x, u, vy, t in [(-1, 50, 2, 293.15), (-1, -40, -1, 308.15), (1, 0, -1, 298.15)]
        ]
        v = vent.integrate(rows)
        self.assertAlmostEqual(v["all"]["net_in_m3h"], 0)
        self.assertAlmostEqual(v["all"]["in_m3h"], 7.2)
        self.assertAlmostEqual(v["all"]["out_C"], 30)
        self.assertAlmostEqual(v["left"]["net_in_m3h"], 3.6)
        self.assertIsNone(v["right"]["in_C"])
        self.assertRaises(ValueError, vent.integrate, [])

    def test_missing_heat_and_drift(self):
        result = report.diagnostics(self.d)
        self.assertEqual(result["segments"][0][1:], [3, 5, -2, 6])
        self.assertIsNone(result["lines"][0][-1])
        self.assertEqual(len(result["issues"]), 6)
        for val in (0, float("nan"), math.inf):
            v = copy.deepcopy(self.d)
            v["cases"][0]["lines"]["R"]["signed_out_kg_s"] = val
            self.assertRaises(ValueError, report.diagnostics, v)
        self.d["cases"][1]["sections"] = "other"
        self.assertRaises(ValueError, report.diagnostics, self.d)

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "out"
            report.generate(ASSETS / "results.demo.json", p)
            self.assertEqual(len(json.loads((p / "audit.json").read_text("utf8"))["issues"]), 6)
            self.assertRaises(FileExistsError, report.generate, ASSETS / "results.demo.json", p)

    def test_mcp_binding(self):
        # 仅回放本地工具响应，测试 PID 筛选、两种响应包装，以及输出命令的语法。
        class Fake(mcp_view.Session):
            def __init__(self, hosts):
                self.hosts, self.chosen = hosts, None

            def call(self, method, params=None):
                if method == "initialize":
                    return {"protocolVersion": mcp_view.VERSION}
                if method == "tools/list":
                    return {"tools": [{"name": k} for k in mcp_view.REQUIRED]}
                if method == "tools/call":
                    if params["name"] == "list_qflux_hosts":
                        return {"content": [{"text": json.dumps({"result": self.hosts})}]}
                    self.chosen = params["arguments"]["host_id"]
                    return {"structuredContent": {"ok": True}}

        host = {"pid": 17, "host_type": "gui", "host_id": "demo"}
        rpc = Fake([host])
        rpc.choose(17)
        self.assertEqual(rpc.chosen, "demo")
        self.assertRaises(RuntimeError, rpc.choose, 19)
        self.assertRaises(RuntimeError, Fake([host, host]).choose, 17)
        ast.parse(mcp_view.export_code(17, "demo's.dat", 10, "图.png", 400, 300))


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestWorkflow)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
