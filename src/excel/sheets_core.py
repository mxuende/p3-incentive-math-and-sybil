"""计算类工作表（一）：奖池计算器、抽奖次数分布。

背景：
    运营改一个奖项或概率，期望成本、返奖率、波动、预算分位数、保底成本要马上跟着变——
    所以这里每个结果格都写成真实的 Excel 公式（而不是 Python 算好的数字）。
    公式与 src/incentive_math 的 Python 函数一一对应，测试用 formula_eval.py 逐格核对（误差 < 1e-9）。

每个函数都把"关键格子的位置"登记到 cells 字典（名称 → (工作表, 坐标)），
交叉校验页和测试都按名称找格子，不用到处硬编码坐标。
"""
import config
from src.excel import style as S
from src.incentive_math.pool_design import NO_PRIZE

CALC, DIST = "奖池计算器", "抽奖次数分布"
SPARE_ROWS = 2              # 奖池表里留 2 个空行，方便加奖项


def _register(cells, sheet, **names):
    for name, coord in names.items():
        cells[name] = (sheet, coord)


def _result_rows(ws, cells, sheet, first_row, rows, value_col="B"):
    """结果区：每行 (名称, 标签, 公式, 单位, 数字格式, 大白话说明)。"""
    for i, (name, label, formula, unit, fmt, how) in enumerate(rows):
        r = first_row + i
        ws[f"A{r}"] = label
        S.put(ws, f"{value_col}{r}", formula, fmt)
        ws[f"C{r}"], ws[f"D{r}"] = unit, how
        _register(cells, sheet, **{name: f"{value_col}{r}", f"{name}_label": f"A{r}"})


def add_calculator(wb, cells):
    ws = wb.create_sheet(CALC)
    S.title(ws, "活动奖池计算器：Aurora Wallet「新人福利季」（模拟参数）",
            "黄色格子是输入，可以改；白色格子是公式，会自动重算。所有数字都是模拟/假设参数，不是真实业务数据。")
    S.header(ws, 4, ["奖项", "平台成本（USD）", "概率", "期望成本贡献\n= 成本 × 概率", "平方贡献\n= 成本² × 概率",
                     "占每抽期望成本", "约每多少抽出 1 次"])
    no_prize_p = 1 - sum(p for _, _, p in config.CAMPAIGN_PRIZES)
    prizes = list(config.CAMPAIGN_PRIZES) + [(None, 0, 0)] * SPARE_ROWS + [(NO_PRIZE, 0, no_prize_p)]
    first, last = 5, 5 + len(prizes) - 1
    for r, (name, value, prob) in enumerate(prizes, start=first):
        S.put(ws, f"A{r}", name, is_input=True)
        S.put(ws, f"B{r}", value, S.USD, is_input=True)
        S.put(ws, f"C{r}", prob, S.PCT, is_input=True)
        S.put(ws, f"D{r}", f"=B{r}*C{r}", S.USD4)
        S.put(ws, f"E{r}", f"=B{r}*B{r}*C{r}", S.USD4)
        S.put(ws, f"F{r}", f"=IF($D${last + 1}>0,D{r}/$D${last + 1},0)", S.PCT1)
        S.put(ws, f"G{r}", f'=IF(C{r}>0,1/C{r},"—")', S.COUNT)
    total = last + 1
    ws[f"A{total}"] = "合计"
    for col, fmt in [("C", S.PCT), ("D", S.USD4), ("E", S.USD4), ("F", S.PCT1)]:
        S.put(ws, f"{col}{total}", f"=SUM({col}{first}:{col}{last})", fmt)
    probs, values = f"C{first}:C{last}", f"B{first}:B{last}"
    ws[f"A{total + 1}"] = "概率校验"
    S.put(ws, f"B{total + 1}", f"=IF(AND(MIN({probs})>=0,MAX({probs})<=1,ABS(C{total}-1)<=1E-9),"
                               f'"通过：每个概率都在 0–1 之间，合计 = 100%",'
                               f'"错误：每个概率要在 0–1 之间、合计必须 = 100%（加奖项后记得调低「谢谢参与」）")')
    S.check_colors(ws, f"B{total + 1}")
    S.probability_validation(ws, probs)
    _register(cells, CALC, prize_name_range=f"A{first}:A{last}", prize_value_range=values,
              prize_prob_range=probs, prob_check=f"B{total + 1}")

    S.section(ws, 15, "其他输入")
    inputs = [("cost_per_draw", "每抽用户付出的价值（USD）", config.COST_PER_DRAW_USD, S.USD,
               "积分兑换价格：500 积分 × 0.001 USD/分；免费赠送的抽奖填 0"),
              ("n_users", "预计参与用户数 n", config.N_USERS, S.COUNT, "与模拟活动同一量级"),
              ("budget_q", "预算分位数 q", config.BUDGET_Q, "0.00", "0.95 = 超支概率不超过 5%"),
              ("budget_usd", "活动预算（USD）", config.DESIGN_BUDGET_USD, S.COUNT, "用来算：按这个预算批，超支概率是多少")]
    for r, (name, label, value, fmt, how) in enumerate(inputs, start=16):
        ws[f"A{r}"], ws[f"C{r}"] = label, how
        S.put(ws, f"B{r}", value, fmt, is_input=True)
        _register(cells, CALC, **{name: f"B{r}"})
    ws["A20"], ws["A21"] = "每人平均抽奖次数 E[N]", "每人抽奖次数的方差 Var(N)"
    S.put(ws, "B20", f"='{DIST}'!B30", S.NUM)
    S.put(ws, "B21", f"='{DIST}'!B32", S.NUM)
    ws["C20"] = ws["C21"] = "来自「抽奖次数分布」页（邀请裂变模型）"

    S.section(ws, 23, "结果（公式自动计算，不要手改）")
    S.header(ws, 24, ["指标", "值", "单位", "怎么算（大白话）"])
    big = f"SUMIF({values},B31,{probs})"   # B31 = 大奖成本（成本最高的奖项）
    _result_rows(ws, cells, CALC, 25, [
        ("ev_cost", "每抽期望成本 E[X]（USD/抽）", f"=SUMPRODUCT({values},{probs})", "USD/抽", S.USD4,
         "每个奖的「成本 × 概率」加起来"),
        ("ex2", "每抽成本平方的期望 E[X²]", f"=SUMPRODUCT({values},{values},{probs})", "USD²", S.USD4,
         "算方差用的中间量"),
        ("variance", "每抽成本的方差 Var(X)", "=MAX(B26-B25*B25,0)", "USD²", S.USD4, "E[X²] − (E[X])²"),
        ("sd", "每抽成本的标准差", "=SQRT(B27)", "USD/抽", S.USD4, "方差开根号：每抽成本上下晃多大"),
        ("rtp", "返奖率 RTP（积分兑换口径）", '=IF(B16>0,B25/B16,"免费抽奖：RTP 无定义，请看期望成本")', "比例", S.PCT1,
         "每抽期望成本 ÷ 每抽用户付出的价值；平台毛利率 = 1 − RTP"),
        ("p_any_win", "感知中奖率", f'=SUMIF({values},">0",{probs})', "比例", S.PCT1, "抽到任何有价值奖品的概率（含手续费券）"),
        ("big_value", "大奖成本", f"=MAX({values})", "USD", S.USD, "成本最高的奖项视为大奖"),
        ("big_prob", "大奖概率", f"={big}", "比例", S.PCT, "大奖那一行的概率"),
        ("user_mean", "每位参与用户的期望成本（USD/人，免费口径）", "=B20*B25", "USD/人", S.USD4,
         "每人平均抽数 × 每抽期望成本（注意：USD/人，不是 USD/抽）"),
        ("user_var", "每位用户成本的方差", "=B20*B27+B21*B25*B25", "USD²", S.USD4,
         "全方差公式：E[N]·Var(X) + Var(N)·E[X]²"),
        ("total_mean", "活动期望总成本", "=B17*B33", "USD", S.USD, "n × 每位用户期望成本"),
        ("total_sd", "活动总成本的标准差", "=SQRT(B17*B34)", "USD", S.USD, "n 个独立用户：方差 × n，标准差 × √n"),
        ("budget_q_clt", "预算 q 分位数（CLT 近似）", "=B35+NORMSINV(B18)*B36", "USD", S.USD,
         "期望 + z × 标准差；用户少时会低估，以蒙特卡洛为准——报告标题里的预算数字用蒙特卡洛结果（key_numbers 指标 budget_p95_mc）"),
        ("p_over_budget_clt", "按上面的预算批，超支概率（CLT 近似）", "=1-NORMSDIST((B19-B35)/B36)", "比例", S.PCT,
         "1 − 正态累计概率"),
        ("total_draws", "活动总抽数（期望）", "=B17*B20", "抽", S.COUNT, "n × 每人平均抽数"),
        ("big_expected_count", "大奖期望个数", "=ROUND(B39,0)*B32", "个", "0.000", "总抽数（取整）× 大奖概率"),
        ("big_q_count", "大奖备货量（q 分位，二项分布）", "=CRITBINOM(ROUND(B39,0),B32,B18)", "个", S.COUNT,
         "准备这么多个大奖，不断货的概率 ≥ q"),
    ])
    S.widths(ws, {"A": 46, "B": 16, "C": 14, "D": 16, "E": 16, "F": 14, "G": 16})
    for r in range(24, 42):                    # "大白话"说明比较长：D–G 合并成一格，读起来不用折好几行
        ws.merge_cells(f"D{r}:G{r}")
    S.wrap_column(ws, "D", 25, 41)
    ws.freeze_panes = "A5"


def add_draw_distribution(wb, cells, dist):
    ws = wb.create_sheet(DIST)
    S.title(ws, "每人抽奖次数的分布（邀请裂变模型）",
            "每人 = 1 次首充抽奖 + 成功邀请的人数（每邀请 1 人再得 1 次）。每层 K 因子 0.4 / 0.3 / 0.2，"
            "只奖励前 3 层，每人邀请数服从泊松分布；由 src/incentive_math/referral.py 的 draws_per_user_dist 算出。")
    S.header(ws, 4, ["每人抽奖次数", "概率", "次数 × 概率", "次数² × 概率"])
    first, last = 5, 5 + len(dist) - 1
    for r, (draws, prob) in enumerate(sorted(dist.items()), start=first):
        ws[f"A{r}"] = draws
        S.put(ws, f"B{r}", prob, "0.000000000", is_input=True)
        S.put(ws, f"C{r}", f"=A{r}*B{r}", S.NUM)
        S.put(ws, f"D{r}", f"=A{r}*A{r}*B{r}", S.NUM)
    ws[f"A{last + 1}"] = "合计"
    for col in "BCD":
        S.put(ws, f"{col}{last + 1}", f"=SUM({col}{first}:{col}{last})", S.NUM)
    ws[f"A{last + 2}"] = "概率校验"
    S.put(ws, f"B{last + 2}", f'=IF(ABS(B{last + 1}-1)<=1E-9,"通过：合计 = 100%","错误：概率合计必须 = 100%")')
    S.check_colors(ws, f"B{last + 2}")
    S.probability_validation(ws, f"B{first}:B{last}")
    assert last + 4 <= 30, "分布太长，会盖住结果区"
    S.section(ws, 29, "结果")
    rng_d, rng_p = f"A{first}:A{last}", f"B{first}:B{last}"
    for r, label, formula in [(30, "每人平均抽奖次数 E[N]", f"=SUMPRODUCT({rng_d},{rng_p})"),
                              (31, "E[N²]", f"=SUMPRODUCT({rng_d},{rng_d},{rng_p})"),
                              (32, "每人抽奖次数的方差 Var(N) = E[N²] − E[N]²", "=B31-B30*B30")]:
        ws[f"A{r}"] = label
        S.put(ws, f"B{r}", formula, S.NUM)
    _register(cells, DIST, draws_range=rng_d, draws_prob_range=rng_p, mean_draws="B30", var_draws="B32",
              dist_check=f"B{last + 2}")
    S.widths(ws, {"A": 40, "B": 16, "C": 16, "D": 16})
