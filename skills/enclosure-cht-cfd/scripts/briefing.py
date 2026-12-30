"""诊断简报：可编辑表格和图表。只插入经人工确认的本地原生截图。"""

from pathlib import Path
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt

FONT = "Microsoft YaHei"
NAVY, BLACK, BLUE, ALERT = "17375E", "263C52", "2058A2", "B54D17"


def build(path, master, title, intro, tables, result, views, folder):
    """从零页母版或默认空白版式生成，不覆盖模板，不对云图重着色。"""
    ppt = Presentation(str(master)) if master else Presentation()
    if not master:
        ppt.slide_width, ppt.slide_height = Inches(13 + 1 / 3), Inches(7.5)
    if len(ppt.slides) or abs(ppt.slide_width / ppt.slide_height - 16 / 9) > 0.001:
        raise ValueError("母版须另存为 16:9 零页 PPTX")
    layout = next((m for m in ppt.slide_layouts if m.name.lower() in ("blank", "空白")), None)
    if layout is None:
        raise ValueError("需要名为 Blank 或 空白 的版式")
    factor = ppt.slide_height / Inches(7.5)

    def unit(n):
        return Inches(factor * n)

    def text(s, x, y, w, h, value, size, bold=False, color=BLACK):
        frame = s.shapes.add_textbox(unit(x), unit(y), unit(w), unit(h)).text_frame
        frame.word_wrap = True
        p = frame.paragraphs[0]
        p.text = str(value)
        p.font.name, p.font.size, p.font.bold = FONT, Pt(factor * size), bold
        p.font.color.rgb = RGBColor.from_string(color)

    def page(caption):
        s = ppt.slides.add_slide(layout)
        text(s, 0.49, 0.28, 12.45, 0.68, caption, 26, True, NAVY)
        text(s, 0.49, 6.95, 11.7, 0.34, result["stage"] + "    /    " + intro[1], 11, False, ALERT)
        text(s, 12.15, 6.95, 0.72, 0.34, str(len(ppt.slides)), 11, True, BLUE)
        return s

    s = page(title)
    text(s, 0.51, 1.34, 12, 1.06, intro[0], 29, True, BLUE)
    for i, t in enumerate(intro[1:]):
        text(s, 0.51, 2.50 + 1.02 * i, 12.1, 0.97, t, 17)
    text(s, 0.51, 5.82, 12, 0.63, result["scope"], 15)
    issues = result["issues"] or ["已列项目无告警，尚需人工复核。"]
    for j in range(0, len(issues), 5):
        s = page("需要复核的项目")
        for i, t in enumerate(issues[j : j + 5]):
            text(s, 0.53, 1.25 + i * 1.05, 12.13, 1.00, "%d. %s" % (i + j + 1, t), 16)
    for key, cap, head, note in tables:
        for start in range(0, len(result[key]), 6):
            s = page(cap)
            text(s, 0.50, 1.12, 12.28, 0.76, note, 14)
            records = [head] + result[key][start : start + 6]
            tb = s.shapes.add_table(
                len(records), len(head), unit(0.57), unit(2.05), unit(12.16), unit(0.60 * len(records))
            ).table
            for i, row in enumerate(records):
                for k, datum in enumerate(row):
                    cell = tb.cell(i, k)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor.from_string(
                        BLUE if i == 0 else ("EAF2FA" if i % 2 else "F5F8FC")
                    )
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    p = cell.text_frame.paragraphs[0]
                    p.text = "缺数据" if datum is None else ("%.3f" % datum if type(datum) is float else str(datum))
                    p.alignment = PP_ALIGN.CENTER
                    p.font.name = FONT
                    p.font.size = Pt(factor * (11 if len(head) > 6 else 14))
                    p.font.bold = i == 0
                    p.font.color.rgb = RGBColor.from_string("FFFFFF" if not i else BLACK)
    for j in range(0, len(result["lines"]), 4):
        s = page("管内质量加权温度 (℃)")
        data = CategoryChartData()
        data.categories = ["泵出口", "换热前", "换热后", "交付截面"]
        for row in result["lines"][j : j + 4]:
            data.add_series(str(row[0]) + " " + str(row[1]), row[2:6])
        chart = s.shapes.add_chart(
            XL_CHART_TYPE.LINE_MARKERS, unit(0.58), unit(1.12), unit(12.1), unit(5.49), data
        ).chart
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
    for v in views:
        file = (folder / Path(v["file"])).resolve(strict=True)
        if folder.resolve() not in file.parents or file.suffix.lower() != ".png":
            raise ValueError("只插入报告输入目录内的原生 PNG")
        with Image.open(file) as im:
            w, h = im.size
            lo, hi = im.convert("L").getextrema()
            if im.format != "PNG" or hi - lo < 8:
                raise ValueError("需核对 PNG 格式和空白图")
        s = page(v["title"])
        ratio = min(12.2 / w, 5.03 / h)
        s.shapes.add_picture(
            str(file),
            unit((13 + 1 / 3 - w * ratio) / 2),
            unit(1.05 + (5.03 - h * ratio) / 2),
            width=unit(w * ratio),
            height=unit(h * ratio),
        )
        text(s, 0.49, 6.25, 12.3, 0.57, v["caption"], 13)
    with path.open("xb") as stream:
        ppt.save(stream)
