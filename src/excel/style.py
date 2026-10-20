"""Excel 的统一样式：哪些是输入格、哪些是公式格、标题和表头长什么样。

背景：
    业务同事打开计算器，第一眼要知道"哪里能改、哪里别动"。约定：
      黄色底 = 输入（可以改）；白底 = 公式（自动计算，不要手改）；浅蓝底 = 表头；
      校验格通过时变绿、不通过时变红（条件格式，Excel / WPS / LibreOffice 都支持）。
    样式集中在这里，几个工作表看起来是"一套"。
"""
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

INPUT_FILL = PatternFill("solid", start_color="FFF2CC")   # 黄色：输入
HEADER_FILL = PatternFill("solid", start_color="DDEBF7")  # 浅蓝：表头
OK_FILL = PatternFill("solid", start_color="C6EFCE")      # 绿：校验通过
BAD_FILL = PatternFill("solid", start_color="FFC7CE")     # 红：校验不通过
WRAP = Alignment(wrap_text=True, vertical="top")

# 数字格式：概率用百分比，金额用千分位
PCT = "0.000%"
PCT1 = "0.0%"
USD = "#,##0.00"
USD4 = "0.0000"
COUNT = "#,##0"
NUM = "0.000000"


def title(ws, text, note=None):
    """第 1 行标题，第 2 行说明。"""
    ws["A1"] = text
    ws["A1"].font = Font(bold=True, size=14)
    if note:
        ws["A2"] = note
        ws["A2"].font = Font(color="666666")


def header(ws, row, labels, col=1):
    """一行表头。"""
    for i, text in enumerate(labels):
        cell = ws.cell(row=row, column=col + i, value=text)
        cell.font = Font(bold=True)
        cell.fill = HEADER_FILL
        cell.alignment = WRAP


def section(ws, row, text):
    """小节标题（加粗）。"""
    ws.cell(row=row, column=1, value=text).font = Font(bold=True, size=12)


def put(ws, coord, value, fmt=None, is_input=False):
    """写一个格子：is_input=True 时涂成黄色（可以改）。"""
    ws[coord] = value
    if fmt:
        ws[coord].number_format = fmt
    if is_input:
        ws[coord].fill = INPUT_FILL
    return ws[coord]


def widths(ws, mapping):
    """设置列宽：{"A": 30, "B": 14, ...}。"""
    for col, width in mapping.items():
        ws.column_dimensions[col].width = width


def wrap_column(ws, col, first_row, last_row):
    for r in range(first_row, last_row + 1):
        ws[f"{col}{r}"].alignment = WRAP


def check_colors(ws, ref, ok_words=("通过", "一致", "满足")):
    """校验格的条件格式：以"通过/一致/满足"开头 → 绿，否则 → 红。LEFT 函数各家软件都支持。"""
    first = ref.split(":")[0]
    ok = ",".join(f'LEFT({first},2)="{w}"' for w in ok_words)
    ws.conditional_formatting.add(ref, FormulaRule(formula=[f"OR({ok})"], fill=OK_FILL))
    ws.conditional_formatting.add(ref, FormulaRule(formula=[f"NOT(OR({ok}))"], fill=BAD_FILL))


def probability_validation(ws, ref):
    """数据验证：概率格只能填 0–1 之间的小数，填错了 Excel 会弹窗提示。"""
    dv = DataValidation(type="decimal", operator="between", formula1="0", formula2="1", allow_blank=True,
                        showErrorMessage=True, errorTitle="概率要在 0 到 1 之间",
                        error="请填 0 到 1 之间的小数，例如 2% 填 0.02。")
    ws.add_data_validation(dv)
    dv.add(ref)
