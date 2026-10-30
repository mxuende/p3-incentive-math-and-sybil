"""迷你公式计算器（src/excel/formula_eval.py）的测试。

为什么需要它：本机没有 Excel / LibreOffice，openpyxl 只会读写公式、不会计算。
要证明 Excel 里的公式算得对，就得有一个按 Excel 规则计算公式的小工具——它本身也要先被测对。
期望值都按 Excel 的规则手算（注释里写出过程）。
"""
import pytest
from openpyxl import Workbook
from scipy.stats import binom, norm

from src.excel.formula_eval import WorkbookEvaluator


def _evaluator(cells, title="表一"):
    wb = Workbook()
    ws = wb.active
    ws.title = title
    for coord, value in cells.items():
        ws[coord] = value
    return WorkbookEvaluator(wb)


def test_arithmetic_follows_excel_precedence():
    ev = _evaluator({"A1": 2, "A2": 3,
                     "B1": "=A1+A2*2^2",      # 先乘方再乘再加：2 + 3×4 = 14
                     "B2": "=-A1^2",          # Excel 的负号比乘方先算：(−2)² = 4（和数学课本不同！）
                     "B3": "=(A1+A2)/A2-1",   # 5/3 − 1
                     "B4": "=1E-9*1E9",       # 科学计数法
                     "B5": "=A9+1"})          # 空格子当 0
    assert ev.value("表一", "B1") == 14
    assert ev.value("表一", "B2") == 4
    assert ev.value("表一", "B3") == pytest.approx(2 / 3, abs=1e-15)
    assert ev.value("表一", "B4") == pytest.approx(1.0, abs=1e-15)
    assert ev.value("表一", "B5") == 1


def test_range_functions():
    ev = _evaluator({"A1": 1, "A2": 2, "A3": 3, "B1": 0.5, "B2": 0, "B3": 0.25, "C1": "文字",
                     "D1": "=SUM(A1:A3)",                 # 1+2+3
                     "D2": "=SUMPRODUCT(A1:A3,B1:B3)",    # 1×0.5 + 2×0 + 3×0.25 = 1.25
                     "D3": "=SUMPRODUCT(A1:A3,A1:A3,B1:B3)",  # 1×0.5 + 0 + 9×0.25 = 2.75
                     "D4": '=SUMIF(B1:B3,">0",A1:A3)',    # B>0 的行：1 + 3 = 4
                     "D5": "=SUMIF(A1:A3,3,B1:B3)",       # A=3 的那一行：0.25
                     "D6": "=MAX(A1:A3)-MIN(B1:B3)",      # 3 − 0
                     "D7": "=SUM(A1:C1)"})                # 文字和空格子在 SUM 里被忽略：1 + 0.5
    assert ev.value("表一", "D1") == 6
    assert ev.value("表一", "D2") == pytest.approx(1.25)
    assert ev.value("表一", "D3") == pytest.approx(2.75)
    assert ev.value("表一", "D4") == 4
    assert ev.value("表一", "D5") == pytest.approx(0.25)
    assert ev.value("表一", "D6") == 3
    assert ev.value("表一", "D7") == pytest.approx(1.5)


def test_if_is_lazy_and_logic_functions():
    ev = _evaluator({"A1": 0, "A2": -2.5,
                     "B1": '=IF(A1>0,1/A1,"无定义")',      # 条件不成立时不会去算 1/0
                     "B2": '=IF(AND(A1>=0,A1<=1,ABS(A2)=2.5),"通过","错误")',
                     "B3": "=ROUND(2.5,0)",                # Excel 四舍五入（远离 0）：3，不是 Python 的 2
                     "B4": "=ROUND(A2,0)",                 # −3
                     "B5": "=SQRT(16)+ROUND(1.23456,2)",
                     "B6": '=IF(A1<>0,"非零","零")'})
    assert ev.value("表一", "B1") == "无定义"
    assert ev.value("表一", "B2") == "通过"
    assert ev.value("表一", "B3") == 3
    assert ev.value("表一", "B4") == -3
    assert ev.value("表一", "B5") == pytest.approx(5.23)
    assert ev.value("表一", "B6") == "零"


def test_statistical_functions_match_scipy():
    ev = _evaluator({"A1": "=NORMSINV(0.95)", "A2": "=NORMSDIST(1.5)",
                     "A3": "=CRITBINOM(1000,0.01,0.95)"})
    assert ev.value("表一", "A1") == pytest.approx(norm.ppf(0.95), abs=1e-15)
    assert ev.value("表一", "A2") == pytest.approx(norm.cdf(1.5), abs=1e-15)
    # CRITBINOM = 累计概率 ≥ 0.95 的最小个数，和 scipy 的 binom.ppf 定义相同
    assert ev.value("表一", "A3") == binom.ppf(0.95, 1000, 0.01)


def test_cross_sheet_references_with_chinese_names():
    wb = Workbook()
    wb.active.title = "奖池"
    wb["奖池"]["B2"] = 0.45
    wb.create_sheet("结果")["A1"] = "='奖池'!B2*2"
    wb["结果"]["A2"] = "=SUM('奖池'!B1:B3)+$A$1"   # $ 表示绝对引用，计算时不影响结果
    ev = WorkbookEvaluator(wb)
    assert ev.value("结果", "A1") == pytest.approx(0.9)
    assert ev.value("结果", "A2") == pytest.approx(1.35)


def test_long_dependency_chain_does_not_overflow():
    # 保底递推表就是这样一条长链：第 k 行引用第 k−1 行。2,000 行也不能栈溢出
    cells = {"A1": 1}
    for r in range(2, 3001):
        cells[f"A{r}"] = f"=A{r - 1}*0.999"
    cells["B1"] = "=SUM(A1:A3000)"
    ev = _evaluator(cells)
    expected = sum(0.999**k for k in range(3000))
    assert ev.value("表一", "B1") == pytest.approx(expected, rel=1e-12)


def test_unsupported_function_raises():
    # 没实现的函数必须报错，而不是悄悄算成 0——否则测试会"假通过"
    ev = _evaluator({"A1": "=VLOOKUP(1,B1:C3,2,FALSE)"})
    with pytest.raises(NotImplementedError):
        ev.value("表一", "A1")
