"""交付物的测试：Excel 奖池计算器、报告、README、run_all。

Excel 部分的思路：本机没有 Excel，就用 src/excel/formula_eval.py 按 Excel 的规则把【文件里真实存在的公式】
算出来，再和 src/incentive_math 的 Python 函数比较（误差 < 1e-9）。改输入格子后重新算一遍，
证明"改奖项和概率会自动重算"。
"""
import io
import math

import openpyxl
import pandas as pd
import pytest

import config
from src.excel.build_excel import build_workbook, workbook_bytes
from src.excel.formula_eval import WorkbookEvaluator
from src.incentive_math.budget_risk import budget_quantile, campaign_cost_moments
from src.incentive_math.lottery import lottery_stats
from src.incentive_math.pity import pity_exact

TOL = 1e-9
REQUIRED_SHEETS = ["使用说明", "奖池计算器", "抽奖次数分布", "方案对比", "保底成本", "概率公示表", "交叉校验", "公式说明"]


def close(a, b, tol=TOL):
    """绝对误差 tol；大数（如几万 USD 的预算）用相对误差 tol。"""
    return abs(a - b) <= tol * max(1.0, abs(b))


@pytest.fixture(scope="module")
def cells():
    """各个关键格子的位置：名称 → (工作表, 坐标)。由生成代码给出，测试不硬编码坐标。"""
    return build_workbook()[1]


@pytest.fixture()
def wb():
    """已提交的 excel/活动奖池计算器.xlsx（每个测试一份新的，可以随便改输入）。"""
    assert config.EXCEL_PATH.exists(), "先运行 python run_all.py 生成 Excel"
    return openpyxl.load_workbook(config.EXCEL_PATH)


def read_range(wb, cells, name):
    sheet, ref = cells[name]
    return [row[0].value for row in wb[sheet][ref]]


def prizes_from(wb, cells):
    names = read_range(wb, cells, "prize_name_range")
    values = read_range(wb, cells, "prize_value_range")
    probs = read_range(wb, cells, "prize_prob_range")
    return [(n or "", float(v or 0), float(p or 0)) for n, v, p in zip(names, values, probs)]


def dist_from(wb, cells):
    draws = read_range(wb, cells, "draws_range")
    probs = read_range(wb, cells, "draws_prob_range")
    return {int(d): float(p) for d, p in zip(draws, probs)}


def get(ev, cells, name):
    return ev.value(*cells[name])


def put(wb, cells, name, value):
    sheet, coord = cells[name]
    wb[sheet][coord] = value


def big_and_others(prizes):
    """价值最高的奖项 = 大奖，其余 = 其他奖项（与 Excel 里 MAX/SUMIF 的口径相同）。"""
    i = max(range(len(prizes)), key=lambda k: prizes[k][1])
    return prizes[i], prizes[:i] + prizes[i + 1:]


# ============================== Excel：结构 ==============================
def test_excel_has_required_sheets(wb):
    assert wb.sheetnames == REQUIRED_SHEETS


KEY_FORMULAS = ["prob_check", "ev_cost", "ex2", "variance", "sd", "rtp", "p_any_win", "big_prob", "mean_draws",
                "var_draws", "user_mean", "total_mean", "total_sd", "budget_q_clt", "p_over_budget_clt",
                "big_q_count", "pity_hard_cost", "pity_soft_cost", "crosscheck_overall"]


def test_key_cells_are_formulas(wb, cells):
    for name in KEY_FORMULAS:
        sheet, coord = cells[name]
        value = wb[sheet][coord].value
        assert isinstance(value, str) and value.startswith("="), f"{name}（{sheet}!{coord}）不是公式：{value!r}"


def test_every_formula_cell_can_be_evaluated(cells):
    # 防止"说明文字以 = 开头"被 openpyxl 当成公式写进去（Excel 里会显示 #NAME?）：每个公式格都必须算得出来
    wb = build_workbook()[0]
    ev, n = WorkbookEvaluator(wb), 0
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("="):
                    value = ev.value(ws.title, c.coordinate)
                    assert not (isinstance(value, float) and math.isnan(value)), f"{ws.title}!{c.coordinate}"
                    n += 1
    assert n > 8000                                        # 保底递推表 2000 行 × 4 列 + 其他公式


def test_excel_build_is_deterministic_and_committed_file_is_current():
    first = workbook_bytes()
    assert workbook_bytes() == first                       # 同一台机器：同样的输入 → 文件逐字节相同
    # 已提交的文件 vs 现在重新生成：逐格比较（不比字节——不同系统的压缩库/数学库可能在最后一位有差别）
    fresh, committed = openpyxl.load_workbook(io.BytesIO(first)), openpyxl.load_workbook(config.EXCEL_PATH)
    assert committed.sheetnames == fresh.sheetnames
    for ws in fresh.worksheets:
        old = committed[ws.title]
        assert (old.max_row, old.max_column) == (ws.max_row, ws.max_column), f"Excel 过期了（{ws.title}）"
        for new_row, old_row in zip(ws.iter_rows(), old.iter_rows()):
            for a, b in zip(new_row, old_row):
                if isinstance(a.value, float):
                    assert math.isclose(a.value, b.value, rel_tol=1e-12, abs_tol=1e-15), a.coordinate
                else:
                    assert a.value == b.value, f"Excel 过期了（{ws.title}!{a.coordinate}）：请运行 python run_all.py"


def test_soft_pity_cost_and_per_user_cost_are_labelled_differently(wb, cells):
    # 两个数都约 0.6085，但一个是"每抽"（USD/抽），一个是"每位用户"（USD/人），标签必须分得清
    soft = wb[cells["pity_soft_cost_label"][0]][cells["pity_soft_cost_label"][1]].value
    user = wb[cells["user_mean_label"][0]][cells["user_mean_label"][1]].value
    assert "每抽" in soft and "USD/抽" in soft
    assert "每位" in user and "USD/人" in user


# ============================== Excel：公式 = Python ==============================
def test_excel_matches_lottery_stats_on_default_inputs(wb, cells):
    prizes = prizes_from(wb, cells)
    assert [p for p in prizes if p[1] > 0] == list(config.CAMPAIGN_PRIZES)  # 默认输入就是示例活动
    cost = wb[cells["cost_per_draw"][0]][cells["cost_per_draw"][1]].value
    stats = lottery_stats(prizes, cost)
    ev = WorkbookEvaluator(wb)
    assert get(ev, cells, "prob_check").startswith("通过")
    for name, expected in [("ev_cost", stats["ev_cost"]), ("variance", stats["variance"]), ("sd", stats["sd"]),
                           ("rtp", stats["rtp"]), ("p_any_win", stats["p_any_win"]),
                           ("ex2", stats["variance"] + stats["ev_cost"] ** 2)]:
        assert close(get(ev, cells, name), expected), name


def test_excel_recalculates_when_prizes_and_probabilities_change(wb, cells):
    # 改奖池：大奖概率翻倍、5U 红包 3%、启用一个备用奖项"10 USDT 红包"、每抽价格改成 1 USD
    probs = cells["prize_prob_range"]
    sheet, ref = probs
    rows = [c[0].row for c in wb[sheet][ref]]
    wb[sheet][f"C{rows[0]}"] = 0.002
    wb[sheet][f"C{rows[1]}"] = 0.03
    wb[sheet][f"A{rows[4]}"], wb[sheet][f"B{rows[4]}"], wb[sheet][f"C{rows[4]}"] = "10 USDT 红包", 10, 0.005
    others = sum(float(wb[sheet][f"C{r}"].value or 0) for r in rows[:-1])
    wb[sheet][f"C{rows[-1]}"] = 1 - others                  # 谢谢参与 = 剩下的概率
    put(wb, cells, "cost_per_draw", 1.0)
    prizes = prizes_from(wb, cells)
    stats = lottery_stats(prizes, 1.0)
    ev = WorkbookEvaluator(wb)
    assert get(ev, cells, "prob_check").startswith("通过")
    for name in ["ev_cost", "variance", "sd", "rtp", "p_any_win"]:
        assert close(get(ev, cells, name), stats[name]), name
    assert close(get(ev, cells, "big_prob"), 0.002)


def test_free_draw_has_no_rtp_in_excel_either(wb, cells):
    put(wb, cells, "cost_per_draw", 0)
    assert math.isnan(lottery_stats(prizes_from(wb, cells), 0)["rtp"])
    rtp = get(WorkbookEvaluator(wb), cells, "rtp")
    assert isinstance(rtp, str) and "无定义" in rtp


def test_probability_check_flags_bad_inputs(wb, cells):
    sheet, ref = cells["prize_prob_range"]
    wb[sheet][ref.split(":")[0]] = 0.5                     # 大奖概率改成 50%，合计超过 100%
    assert get(WorkbookEvaluator(wb), cells, "prob_check").startswith("错误")


def test_budget_formulas_match_budget_risk(wb, cells):
    put(wb, cells, "n_users", 10_000)                       # 改人数后重算
    prizes, dist = prizes_from(wb, cells), dist_from(wb, cells)
    q = wb[cells["budget_q"][0]][cells["budget_q"][1]].value
    m = campaign_cost_moments(10_000, dist, prizes)
    mean_n = sum(d * p for d, p in dist.items())
    ev = WorkbookEvaluator(wb)
    checks = [("mean_draws", m["mean_draws_per_user"]),
              ("var_draws", sum(d * d * p for d, p in dist.items()) - mean_n**2),
              ("user_mean", m["user_mean"]), ("total_mean", m["mean"]), ("total_sd", m["sd"]),
              ("budget_q_clt", budget_quantile(10_000, dist, prizes, q=q, method="clt"))]
    for name, expected in checks:
        assert close(get(ev, cells, name), expected), name


def test_pity_formulas_match_exact_solution(wb, cells):
    put(wb, cells, "pity_n", 1096)                          # 改保底抽数后重算
    (_, big_v, big_p), others = big_and_others(prizes_from(wb, cells))
    hard = pity_exact(big_p, 1096, big_v, others)
    soft_start = wb[cells["soft_start"][0]][cells["soft_start"][1]].value
    soft_step = wb[cells["soft_step"][0]][cells["soft_step"][1]].value
    soft = pity_exact(big_p, 1096, big_v, others, soft_start=soft_start, soft_step=soft_step)
    ev = WorkbookEvaluator(wb)
    for name, expected in [("pity_hard_expected_draws", hard["expected_draws_to_big"]),
                           ("pity_hard_rate", hard["effective_big_rate"]),
                           ("pity_hard_share", hard["p_pity_triggered"]),
                           ("pity_hard_cost", hard["expected_cost_per_draw"]),
                           ("pity_soft_expected_draws", soft["expected_draws_to_big"]),
                           ("pity_soft_cost", soft["expected_cost_per_draw"])]:
        assert close(get(ev, cells, name), expected), name
    assert get(ev, cells, "pity_table_check").startswith("通过")


def test_scheme_sheet_matches_python_for_every_pool_design(wb, cells):
    sheet = cells["scheme_value_range"][0]
    values = [float(c[0].value) for c in wb[sheet][cells["scheme_value_range"][1]]]
    prizes0 = prizes_from(wb, cells)
    dist = dist_from(wb, cells)
    ev = WorkbookEvaluator(wb)
    for tag in ["current", "A", "B", "C"]:
        probs = [float(c[0].value) for c in wb[sheet][cells[f"scheme_{tag}_prob_range"][1]]]
        table = [(str(i), v, p) for i, (v, p) in enumerate(zip(values, probs))]
        s = lottery_stats(table, config.COST_PER_DRAW_USD)
        p95 = budget_quantile(config.N_USERS, dist, table, q=config.BUDGET_Q, method="clt")
        for name, expected in [("ev", s["ev_cost"]), ("sd", s["sd"]), ("win_rate", s["p_any_win"]),
                               ("rtp", s["rtp"]), ("p95", p95)]:
            assert close(get(ev, cells, f"scheme_{tag}_{name}"), expected), (tag, name)
    assert prizes0  # 方案对比页与计算器页使用同一套奖项价值
    assert values[:4] == [v for _, v, _ in config.CAMPAIGN_PRIZES]


def test_crosscheck_sheet_is_all_consistent_and_matches_key_numbers(wb, cells):
    ev = WorkbookEvaluator(wb)
    assert get(ev, cells, "crosscheck_overall").startswith("全部一致")
    key = pd.read_csv(config.KEY_NUMBERS_PATH, encoding="utf-8").set_index("metric")["value"]
    sheet, ref = cells["crosscheck_rows"]
    n_linked = 0
    for metric_cell, _, python_cell in wb[sheet][ref]:
        if metric_cell.value in key.index:                  # Excel 的 Python 列 = key_numbers（保留 6 位小数）
            assert abs(python_cell.value - key[metric_cell.value]) <= 5e-7 + 1e-9 * abs(python_cell.value)
            n_linked += 1
    assert n_linked >= 15


# ============================== 报告 / README：数字可追溯 ==============================
def test_docs_are_rendered_from_key_numbers_and_up_to_date():
    # 报告和 README 由模板 + key_numbers.csv 生成：已提交的文件必须等于"现在重新生成"的结果
    from src.report.render_docs import DOCS, load_values, render

    values = load_values()
    for template, output in DOCS:
        assert output.exists(), f"缺少 {output.name}：请运行 python run_all.py"
        expected = render(template.read_text(encoding="utf-8"), values)
        assert output.read_text(encoding="utf-8") == expected, f"{output.name} 过期了：请运行 python run_all.py"


def test_every_number_in_docs_is_traceable_to_key_numbers():
    # 模板里的数字只能是 {指标名:格式} 占位符（从 key_numbers.csv 填入）；
    # 手打的数字只允许 config.py 里的活动参数（如"95% 分位"），清单见 render_docs.allowed_literals()
    from src.report.render_docs import DOCS, load_values, render, untraced_numbers

    values = load_values()
    for template, output in DOCS:
        marked = render(template.read_text(encoding="utf-8"), values, mark=True)
        assert untraced_numbers(marked) == [], f"{template.name} 里有不能追溯到 key_numbers 的数字"


def test_untraced_number_detector_catches_hand_typed_numbers():
    from src.report.render_docs import render, untraced_numbers

    marked = render("每抽成本 {x:.2f} USD，预算按 95% 分位批；手打的 25,619 USD 不行", {"x": 0.45}, mark=True)
    assert untraced_numbers(marked) == ["25,619"]
