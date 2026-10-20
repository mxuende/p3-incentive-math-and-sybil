"""生成 excel/活动奖池计算器.xlsx，并把"Excel 公式 vs Python"的交叉校验结果写进 key_numbers。

背景：
    运营和财务不写 Python，他们要的是一个能自己改奖项、概率、人数、保底抽数，然后马上看到
    期望成本 / 返奖率 / 95% 预算 / 保底成本的 Excel。本文件用 openpyxl 写出【真实公式】的工作簿，
    再用 formula_eval.py 把这些公式算一遍，和 src/incentive_math 的 Python 结果逐项核对——
    Excel 和 Python 算出来不一样，说明有一边写错了，不能交付。

用法：python -m src.excel.build_excel（run_all.py 会调用 build_excel()）。
"""
import io
import zipfile

import openpyxl
import pandas as pd
from scipy.stats import norm

import config
from src.common.key_numbers import upsert_key_numbers
from src.excel import sheets_analysis, sheets_core, sheets_text
from src.excel.formula_eval import WorkbookEvaluator
from src.incentive_math.budget_risk import budget_quantile, campaign_cost_moments, prize_count_quantile
from src.incentive_math.lottery import lottery_stats
from src.incentive_math.pity import pity_exact
from src.incentive_math.pool_design import NO_PRIZE
from src.incentive_math.referral import draws_per_user_dist

TOLERANCE = 1e-9                                   # Excel 与 Python 允许的相对误差
FIXED_TIME = (2026, 1, 1, 0, 0, 0)                 # 固定文件时间戳：同样的输入 → 逐字节相同的文件
CHECK_CSV = config.TABLES_DIR / "excel_crosscheck.csv"
SUMMARY_CSV = config.TABLES_DIR / "excel_crosscheck_summary.csv"
SCHEME_TAGS = {"现行方案": "current", "A 中奖感优先": "A", "B 大奖吸睛": "B", "C 均衡": "C"}


def campaign_prizes():
    """示例活动的完整奖池（含"谢谢参与"），与 notebook 01 相同。"""
    no_prize = 1 - sum(p for _, _, p in config.CAMPAIGN_PRIZES)
    return list(config.CAMPAIGN_PRIZES) + [(NO_PRIZE, 0.0, no_prize)]


def load_schemes():
    """现行方案 + 线性规划的 3 个备选方案（notebook 01 输出的 pool_design*.csv）。"""
    design = pd.read_csv(config.TABLES_DIR / "pool_design.csv", encoding="utf-8")
    summary = pd.read_csv(config.TABLES_DIR / "pool_design_summary.csv", encoding="utf-8").set_index("scheme")
    schemes = {"现行方案": campaign_prizes()}
    for name, g in design.groupby("scheme", sort=False):
        schemes[name] = list(zip(g["prize"], g["value_usd"].astype(float), g["probability"].astype(float)))
    names = [[p for p, _, _ in table] for table in schemes.values()]
    assert all(n == names[0] for n in names), "各方案的奖项顺序必须一致（方案对比页共用一列奖项价值）"
    return schemes, {name: float(summary.loc[name, "p_over_budget_mc"]) for name in schemes}


def disclosure_descriptions():
    """概率公示表里"奖品说明"一列：沿用 notebook 01 的公示表。"""
    path = config.TABLES_DIR / "probability_disclosure.csv"
    table = pd.read_csv(path, encoding="utf-8", dtype=str)
    return dict(zip(table["奖项"], table["奖品说明"]))


def python_checks(schemes):
    """Python 侧的参考值：[(检查项, key_numbers 指标名, Excel 格子名称, Python 值), ...]。"""
    prizes = campaign_prizes()
    stats = lottery_stats(prizes, config.COST_PER_DRAW_USD)
    dist = draws_per_user_dist(config.REFERRAL_K_BY_LEVEL, config.REFERRAL_MAX_LEVELS)
    m = campaign_cost_moments(config.N_USERS, dist, prizes)
    p95 = budget_quantile(config.N_USERS, dist, prizes, q=config.BUDGET_Q, method="clt")
    (_, big_v, big_p), others = prizes[0], prizes[1:]
    counts = prize_count_quantile(round(config.N_USERS * m["mean_draws_per_user"]), big_p, config.BUDGET_Q)
    hard = pity_exact(big_p, config.PITY_N, big_v, others)
    soft = pity_exact(big_p, config.PITY_N, big_v, others,
                      soft_start=config.SOFT_PITY_START, soft_step=config.SOFT_PITY_STEP)
    cost = config.COST_PER_DRAW_USD
    checks = [
        ("每抽期望成本（USD/抽）", "lottery_ev_cost_per_draw", "ev_cost", stats["ev_cost"]),
        ("每抽成本的标准差（USD/抽）", "lottery_sd_per_draw", "sd", stats["sd"]),
        ("返奖率 RTP（积分口径）", "lottery_rtp_points", "rtp", stats["rtp"]),
        ("感知中奖率", "lottery_p_any_win", "p_any_win", stats["p_any_win"]),
        ("大奖概率", "design_current_big_prize_prob", "big_prob", big_p),
        ("每人平均抽奖次数", "campaign_mean_draws_per_user", "mean_draws", m["mean_draws_per_user"]),
        ("每位参与用户的期望成本（USD/人）", "campaign_cost_per_user", "user_mean", m["user_mean"]),
        ("活动期望总成本（USD）", "campaign_expected_cost", "total_mean", m["mean"]),
        ("活动总成本的标准差（USD）", "campaign_cost_sd", "total_sd", m["sd"]),
        ("95% 预算（CLT 近似，USD）", "budget_p95_clt", "budget_q_clt", p95),
        ("按预算批时的超支概率（CLT 近似）", "", "p_over_budget_clt",
         float(norm.sf((config.DESIGN_BUDGET_USD - m["mean"]) / m["sd"]))),
        ("大奖期望个数", "big_prize_expected_count", "big_expected_count", counts["expected_count"]),
        ("大奖 95% 备货量（二项分布；key_numbers 里是泊松近似，两者相同）", "big_prize_p95_count", "big_q_count",
         float(counts["binomial_quantile"])),
        ("硬保底：抽到大奖平均需要的抽数", "pity_expected_draws_to_big", "pity_hard_expected_draws",
         hard["expected_draws_to_big"]),
        ("硬保底：实际每抽大奖率", "pity_effective_big_rate", "pity_hard_rate", hard["effective_big_rate"]),
        ("硬保底：靠保底送出的大奖占比", "pity_share_big_from_pity", "pity_hard_share", hard["p_pity_triggered"]),
        ("硬保底：长期每抽成本（USD/抽）", "pity_cost_per_draw", "pity_hard_cost", hard["expected_cost_per_draw"]),
        ("硬保底：积分口径 RTP", "pity_rtp_points", "pity_hard_rtp", hard["expected_cost_per_draw"] / cost),
        ("硬保底比无保底每抽多花（USD/抽）", "pity_extra_cost_per_draw", "pity_hard_extra",
         hard["expected_cost_per_draw"] - stats["ev_cost"]),
        ("软保底：抽到大奖平均需要的抽数", "", "pity_soft_expected_draws", soft["expected_draws_to_big"]),
        ("软保底：长期每抽成本（USD/抽，不是 USD/人）", "pity_soft_cost_per_draw", "pity_soft_cost",
         soft["expected_cost_per_draw"]),
        ("软保底：积分口径 RTP", "pity_soft_rtp_points", "pity_soft_rtp", soft["expected_cost_per_draw"] / cost),
    ]
    for name, table in schemes.items():
        tag = SCHEME_TAGS[name]
        s = lottery_stats(table, cost)
        scheme_p95 = budget_quantile(config.N_USERS, dist, table, q=config.BUDGET_Q, method="clt")
        checks += [
            (f"{name}：每抽期望成本（USD/抽）", "", f"scheme_{tag}_ev", s["ev_cost"]),
            (f"{name}：感知中奖率", f"design_{tag}_win_rate", f"scheme_{tag}_win_rate", s["p_any_win"]),
            (f"{name}：大奖概率", f"design_{tag}_big_prize_prob", f"scheme_{tag}_big_prob", table[0][2]),
            (f"{name}：95% 预算（CLT 近似，USD）", "budget_p95_clt" if tag == "current" else "",
             f"scheme_{tag}_p95", scheme_p95),
            (f"{name}：预算余量（USD）", "design_B_budget_slack_clt_usd" if tag == "B" else "",
             f"scheme_{tag}_slack", config.DESIGN_BUDGET_USD - scheme_p95),
        ]
    return checks


def build_workbook():
    """生成工作簿（不写文件）。返回 (workbook, cells)；cells = {格子名称: (工作表, 坐标)}。"""
    wb, cells = openpyxl.Workbook(), {}
    schemes, mc_over = load_schemes()
    dist = draws_per_user_dist(config.REFERRAL_K_BY_LEVEL, config.REFERRAL_MAX_LEVELS)
    sheets_text.add_readme(wb)
    sheets_core.add_calculator(wb, cells)
    sheets_core.add_draw_distribution(wb, cells, dist)
    sheets_analysis.add_schemes(wb, cells, schemes, mc_over)
    sheets_analysis.add_pity(wb, cells, config.PITY_N, config.SOFT_PITY_START, config.SOFT_PITY_STEP)
    sheets_text.add_disclosure(wb, cells, disclosure_descriptions())
    sheets_text.add_crosscheck(wb, cells, python_checks(schemes), TOLERANCE)
    sheets_text.add_teaching(wb, cells)
    for ws in wb.worksheets:                         # 打印时横向、宽度缩放到一页（否则宽表会被拆到好几页）
        ws.page_setup.orientation = "landscape"
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    wb.properties.creator = "Aurora Wallet 作品集（模拟数据）"
    wb.properties.created = wb.properties.modified = pd.Timestamp("2026-01-01").to_pydatetime()
    return wb, cells


def workbook_bytes(wb=None):
    """把工作簿存成字节串。openpyxl 会写入"当前时间"，这里统一改成固定时间，保证重复运行文件不变。"""
    wb = wb or build_workbook()[0]
    raw = io.BytesIO()
    wb.save(raw)
    out = io.BytesIO()
    with zipfile.ZipFile(raw) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "docProps/core.xml":
                text = data.decode("utf-8")
                start = text.index("<dcterms:modified")
                end = text.index("</dcterms:modified>")
                head = text[start:text.index(">", start) + 1]
                data = (text[:start] + head + "2026-01-01T00:00:00Z" + text[end:]).encode("utf-8")
            info = zipfile.ZipInfo(item.filename, date_time=FIXED_TIME)
            info.compress_type, info.external_attr, info.create_system = zipfile.ZIP_DEFLATED, 0o600 << 16, 0
            dst.writestr(info, data)
    return out.getvalue()


def crosscheck_table(wb, cells):
    """用公式求值器把交叉校验页算一遍：每一项 Excel 值、Python 值、是否一致。"""
    ev = WorkbookEvaluator(wb)
    sheet, ref = cells["crosscheck_rows"]
    first, last = (int(x[1:]) for x in ref.split(":"))
    rows = []
    for r in range(first, last + 1):
        rows.append({"check": ev.value(sheet, f"A{r}"), "metric": ev.value(sheet, f"B{r}") or "",
                     "excel_value": round(ev.value(sheet, f"C{r}"), 9),
                     "python_value": round(ev.value(sheet, f"D{r}"), 9),
                     "consistent": ev.value(sheet, f"F{r}")})
    return pd.DataFrame(rows), ev.value(*cells["crosscheck_overall"])


def build_excel(path=config.EXCEL_PATH):
    """写出 Excel + 交叉校验表，并把校验结果登记到 key_numbers.csv。Excel 与 Python 不一致就报错。"""
    wb, cells = build_workbook()
    table, overall = crosscheck_table(wb, cells)
    n_ok = int((table["consistent"] == "一致").sum())
    if n_ok != len(table):
        raise AssertionError(f"Excel 公式与 Python 不一致：\n{table[table['consistent'] != '一致']}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(workbook_bytes(wb))
    table.to_csv(CHECK_CSV, index=False, encoding="utf-8", lineterminator="\n")
    summary = pd.DataFrame([
        {"metric": "excel_crosscheck_n_checks", "value": len(table), "note": "交叉校验页的检查项数"},
        {"metric": "excel_crosscheck_n_consistent", "value": n_ok, "note": "Excel 公式结果 = Python 结果的项数"},
        {"metric": "excel_crosscheck_n_linked", "value": int((table["metric"] != "").sum()),
         "note": "其中能对上 key_numbers 指标的项数"},
        {"metric": "excel_crosscheck_tolerance", "value": TOLERANCE, "note": "允许的相对误差"},
    ], dtype=object)                                   # object：整数写成 42 而不是 42.0
    summary.to_csv(SUMMARY_CSV, index=False, encoding="utf-8", lineterminator="\n")
    source = SUMMARY_CSV.relative_to(config.ROOT).as_posix()
    units = {"excel_crosscheck_tolerance": "比例"}
    upsert_key_numbers([{"metric": r.metric, "value": r.value, "unit": units.get(r.metric, "项"),
                         "source_file": source, "note": r.note} for r in summary.itertuples()],
                       config.KEY_NUMBERS_PATH)
    return {"path": path, "n_checks": len(table), "n_consistent": n_ok, "overall": overall}


if __name__ == "__main__":
    result = build_excel()
    print(f"已生成 {result['path'].name}：{result['n_consistent']}/{result['n_checks']} 项与 Python 一致")
