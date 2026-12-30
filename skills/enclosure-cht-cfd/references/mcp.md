# QFlux MCP：从专用 GUI 到原生 PNG

## 先分清三种程序

MCP 客户端与安装包内的 `qflux-mcp` 通过 stdio 交换 JSON-RPC。服务再选中原生 GUI 宿主，`run_qfx_python` 的 Python 在该宿主内执行。独立 API 进程适合批量写入、重开核查，不代表拥有可用的原生视窗。不要将供应商程序、DLL、授权、端口或桌面地址写进仓库。

运行脚本的机器必须同时能访问 MCP、当前 GUI、数据与图像输出路径。在远程工作站执行时用工作站的文件路径，结束后再传回原图并比对哈希。保留一个本次专用的窗口和 PID，不复用用户正在编辑的其他工程。

## 已有客户端的调用顺序

| 顺序 | 请求或工具 | 核查 |
|---|---|---|
| 1 | `initialize` → `notifications/initialized` → `tools/list` | 版本协商、分页、实际参数模式 |
| 2 | `list_qflux_hosts` | 只接受本次专用进程号和 GUI 类型的唯一匹配 |
| 3 | `select_qflux_host`，传入该条的 `host_id` | 若重启过，重新选取，不使用旧 ID |
| 4 | `run_qfx_python` | 在宿主二次校验 PID、模型、网格数及当前数据绝对路径 |
| 5 | 打开或选择正确的结果，显示指定对象，设置图例和相机 | 先小图试导。若窗口已加载正确结果，跳过加载 |
| 6 | `ICmdExportPostImage` | 校验文件新建、可解码、尺寸、非纯色、图例、方向、步号 |

从已核准的空白专用窗口加载时，分别调用 `ICmdOpenCaseParameter` / `ICmdOpenCase` 和 `ICmdOpenDataParameter` / `ICmdOpenData`。QFX 与 DAT 必须来自同网格、同工况。用 `getActiveModel()` 检查 `qxZoneMng` 总单元数、`currentResult` 和区名，另查原生监测的实际步号。不要对正在编辑的项目调用替换或关闭操作。外部 Python 变量不会自动出现在 GUI 的解释器里。

## 随包的独立导出器

在已加载正确 DAT、选好图例和视角的专用窗口上执行。以下 PowerShell 交互录入本机参数，不需要在文件中写死路径。程序只启动自己的 MCP 客户端子进程链，不启动求解，不修改工程设置。

```powershell
$server = Read-Host '本机 qflux-mcp 可执行文件完整路径'
$gui = Read-Host '本次专用 QFlux GUI 进程号'
$data = Read-Host '当前已打开的 DAT 完整路径'
$cells = Read-Host '本次全域网格总数'
python scripts/mcp_view.py --mcp $server --pid $gui --dat $data --cells $cells --png view01.png
```

默认从 MCP 可执行文件上两级目录启动，必要时提供 `--cwd`。使用已安装的 Pillow 校验本地 PNG。协议样本为 `2025-06-18`，不匹配时会停止。正文只提交固定的导出动作，不接受任意脚本文件。独立导出器**不负责**加载模型、清除高亮、查迭代步或设置相机。请在导出前准备这些状态。

## 视图准备与问题处置

- 云图：`setPostObjectsVisible` 控制显示，`ICmdSetPostFaceResultScalar` 选温度或速度，`ICmdSetPostContour` 应用显示属性。按字段名查找当前标量 ID，不照搬上次编号。取消对象树选中，关闭 `attribute.highlight` 与轮廓高亮，保留图例和坐标方向。临时标记面、种子点和不用的截面均隐藏。
- 统一可比图的量纲、上下限、视角、投影和裁切。`ICmdSetPostScalarLegendRange`、`ICmdSetPostCamera` 设置后回读相机。整体与局部窄色标应分别列出上下限；高温饱和区与选中红线不是同一件事。
- 流线：从风扇出口下游的流体单元放起始点，避开壁面和跳压面。用 `StreamLineUIParam`、`ICmdAddTraceLine`、`ICmdSetTraceLineResultScalar` 指定速度向量、积分方向和速度模值着色。检查箭头与面流量同向，另存侧视和正视；流线条数不代表流量分配。
- 选择 `PostImageExportParameter` 的自定义分辨率，样本中 `WindowId=-1`、`ResolutionMode=4`、`UseOriginalScale=False`，显式给宽高。图例单位保留 K 时，标题表格以 ℃ 表达并写清换算。
- 若黑图或只有图例：先检查原生窗口和活动数据，再检查远程桌面是否断开、最小化或无图形上下文。恢复可见桌面，先试导一张再批量。超时不等于未执行，先核对窗口和新文件，避免重复加截面、重复保存或重启求解。
- 新文件通过解码和亮度极差检查也可能只有坐标轴。最终逐张目视检查。MCP 响应只记录成功、失败和必要摘要，不把整份会话、主机列表或本机路径放进报告。
