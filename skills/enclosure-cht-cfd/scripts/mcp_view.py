"""通过本机 QFlux MCP 导出当前视图；只连接指定 GUI，不打开案例、不加载新场、不求解。"""

import argparse
import json
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time

VERSION = "2025-06-18"
TIMEOUT = 90
REQUIRED = {"list_qflux_hosts", "select_qflux_host", "run_qfx_python"}


class Session:
    """一问一答、按 id 匹配的 stdio 客户端；超时不重放有副作用的命令。"""

    def __init__(self, proc, timeout):
        self.proc, self.timeout, self.i = proc, timeout, 0
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for raw in self.proc.stdout:
                try:
                    msg = json.loads(raw)
                except (ValueError, UnicodeError):
                    continue
                if isinstance(msg, dict) and "id" in msg:
                    self.lines.put(msg)
        finally:
            self.lines.put(None)

    def call(self, method, params=None):
        req = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not method.startswith("notifications/"):
            self.i += 1
            req["id"] = self.i
        self.proc.stdin.write((json.dumps(req) + "\n").encode())
        self.proc.stdin.flush()
        if "id" not in req:
            return
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            try:
                r = self.lines.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                break
            if r is None:
                raise RuntimeError("MCP 已结束")
            if r.get("id") != self.i or "method" in r:
                continue
            if "error" in r:
                raise RuntimeError(method + " 失败，请查本机 MCP 记录")
            return r["result"]
        raise TimeoutError("响应超时，请先查看 GUI 与文件状态，勿盲目重试")

    def tool(self, name, **args):
        r = self.call("tools/call", {"name": name, "arguments": args})
        if r.get("isError"):
            raise RuntimeError(name + " 返回错误")
        v = r.get("structuredContent")
        if v is None:
            v = json.loads(r["content"][0]["text"])
        if isinstance(v, dict):
            if v.get("ok") is False:
                raise RuntimeError(name + " 执行未成功")
            return v.get("result", v)
        return v

    def choose(self, pid):
        ack = self.call(
            "initialize",
            {"protocolVersion": VERSION, "capabilities": {}, "clientInfo": {"name": "cht-view", "version": "1.0"}},
        )
        if ack["protocolVersion"] != VERSION:
            raise RuntimeError("MCP 协议版本不一致")
        self.call("notifications/initialized")
        names = set()
        cursor = None
        for _ in range(20):
            result = self.call("tools/list", {"cursor": cursor} if cursor else {})
            names.update(t["name"] for t in result["tools"])
            cursor = result.get("nextCursor")
            if not cursor:
                break
        if not REQUIRED.issubset(names):
            raise RuntimeError("缺少必需的 QFlux 工具")
        hosts = self.tool("list_qflux_hosts")
        found = [h for h in hosts if str(h.get("pid")) == str(pid)]
        if len(found) != 1 or "gui" not in str(found[0].get("host_type", "")).lower():
            raise RuntimeError("未找到唯一的指定 GUI，请核对 PID、host_type 及桌面会话")
        self.tool("select_qflux_host", host_id=found[0]["host_id"])


def export_code(pid, dat, cells, png, width, height):
    """仅生成固定的只读检查和当前视图导出。路径作为字面量处理，不接受用户脚本。"""
    return f"""
from pathlib import Path
import os
from qfxPyApi import qxcmd as C
from qfxPyApi.qxmod.runtime import getActiveModel
def export_cht_view():
    if os.getpid() != {int(pid)}:
        raise RuntimeError('PID mismatch')
    model = getActiveModel()
    if model is None or not model.currentResult:
        raise RuntimeError('missing result')
    if Path(model.currentResult).resolve() != Path({str(dat)!r}).resolve():
        raise RuntimeError('case data mismatch')
    areas = model.qxZoneMng
    if sum(areas[i].cellCount for i in range(len(areas))) != {int(cells)}:
        raise RuntimeError('unexpected cell count')
    output = Path({str(png)!r})
    if output.exists():
        raise RuntimeError('target already exists')
    op = C.PostImageExportParameter()
    op.FilePath = str(output)
    op.WindowId = -1
    op.ResolutionMode = 4
    op.UseOriginalScale = False
    op.CustomWidth = {int(width)}
    op.CustomHeight = {int(height)}
    C.ICmdExportPostImage(op)
export_cht_view()
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mcp", type=Path, required=True, help="本机已核实的 qflux-mcp 可执行文件")
    ap.add_argument("--cwd", type=Path, help="MCP 启动工作目录，默认取上两级安装目录")
    ap.add_argument("--pid", type=int, required=True, help="本次专用 GUI 的进程号")
    ap.add_argument("--cells", type=int, required=True)
    ap.add_argument("--dat", type=Path, required=True, help="已经在 GUI 中打开的 DAT")
    ap.add_argument("--png", type=Path, required=True, help="尚不存在的本地 PNG")
    ap.add_argument("--width", type=int, default=3840)
    ap.add_argument("--height", type=int, default=2160)
    ap.add_argument("--timeout", type=int, default=TIMEOUT)
    a = ap.parse_args()
    from PIL import Image

    if min(a.pid, a.cells, a.timeout, a.width, a.height) <= 0 or a.width * a.height > 40000000:
        ap.error("检查 PID、网格数、超时与分辨率")
    out = a.png.absolute()
    if out.exists() or out.is_symlink() or out.suffix.lower() != ".png":
        ap.error("输出必须为新 PNG")
    exe = a.mcp.resolve(strict=True)
    dat = a.dat.resolve(strict=True)
    if not dat.is_file() or dat.suffix.lower() != ".dat" or dat.stat().st_size == 0:
        ap.error("请选择已加载的非空 DAT")
    with tempfile.TemporaryDirectory(dir=out.parent) as td:
        tmp = Path(td) / "view.png"
        proc = subprocess.Popen(
            [str(exe)], cwd=a.cwd or exe.parent.parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )
        try:
            rpc = Session(proc, a.timeout)
            rpc.choose(a.pid)
            rpc.tool("run_qfx_python", code=export_code(a.pid, dat, a.cells, tmp, a.width, a.height))
            with Image.open(tmp) as im:
                if im.format != "PNG" or im.size != (a.width, a.height):
                    raise ValueError("分辨率或格式不符")
                im.load()
                lo, hi = im.convert("L").getextrema()
                if hi - lo < 8:
                    raise ValueError("图像近乎纯色，检查远程桌面、可见场和图形上下文")
            # 排他新建，避免覆盖已有报告；仅复制原图字节。
            with out.open("xb") as f:
                f.write(tmp.read_bytes())
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.terminate()  # 只结束本次启动的 MCP 子进程，绝不操作用户的 GUI。
                proc.wait(timeout=5)
            proc.stdout.close()
    print("已导出，请人工检查图例、选中轮廓、截面与当前迭代步：", out)


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ImportError,
        subprocess.SubprocessError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
    ) as e:
        print("未确认导出成功：", e, file=sys.stderr)
        sys.exit(2)
