"""计算类工作表（二）：保底成本、方案对比。

背景：
    1. 保底成本：运营说"加个 500 抽保底让用户安心"，财务要知道每抽成本会涨多少。
       硬保底有等比数列的公式解（一步算出）；软保底要逐抽递推——递推表每一行就是马尔可夫链的一个状态
       （"距离上次大奖第几抽"），和 src/incentive_math/pity.py 的 pity_exact 完全对应。
    2. 方案对比：线性规划（src/incentive_math/pool_design.py）给出 3 个备选奖池，这里用公式验算
       每个方案的期望成本、RTP、中奖率、95% 预算，并逐条检查约束是否满足。
"""
from src.excel import style as S
from src.excel.sheets_core import CALC, _register, _result_rows

PITY, SCHEME = "保底成本", "方案对比"
PITY_TABLE_ROWS = 2000      # 递推表的行数 = 支持的最大保底抽数
TABLE_FIRST = 32            # 递推表第一行（k = 1）；上一行是 k = 0


def add_pity(wb, cells, pity_n, soft_start, soft_step):
    ws = wb.create_sheet(PITY)
    S.title(ws, "保底机制的真实成本：连续 N 抽没出大奖，第 N 抽必出",
            "大奖和其他奖品的数字自动取自「奖池计算器」；黄色格子可以改。软保底的结果来自第 31 行起的逐抽递推表。")
    S.section(ws, 4, "输入")
    for r, label, value, fmt, is_input in [
            (5, "大奖的基础概率 p（公示概率）", f"='{CALC}'!B32", S.PCT, False),
            (6, "大奖成本 V（USD）", f"='{CALC}'!B31", S.USD, False),
            (7, "其他奖品的每抽期望成本（USD/抽）", f"='{CALC}'!B25-B5*B6", S.USD4, False),
            (8, "每抽用户付出的价值（USD）", f"='{CALC}'!B16", S.USD, False),
            (9, "硬保底抽数 N（最大 2000）", pity_n, S.COUNT, True),
            (10, "软保底起点（第几抽开始加概率；填 0 = 不用软保底）", soft_start, S.COUNT, True),
            (11, "软保底每抽加成（概率增加多少）", soft_step, S.PCT1, True)]:
        ws[f"A{r}"] = label
        S.put(ws, f"B{r}", value, fmt, is_input=is_input)
    _register(cells, PITY, pity_n="B9", soft_start="B10", soft_step="B11")

    S.section(ws, 13, "A. 只有硬保底（等比数列公式，一步算出）")
    _result_rows(ws, cells, PITY, 14, [
        ("pity_hard_expected_draws", "抽到大奖平均需要的抽数 E[T]", "=(1-(1-B5)^B9)/B5", "抽", "0.00",
         "等比数列求和：1 + (1−p) + … + (1−p)^(N−1)"),
        ("pity_hard_rate", "实际每抽大奖率 = 1 / E[T]", "=1/B14", "比例", S.PCT, "长期看每 E[T] 抽出一个大奖；保底让它 ≥ 1/N"),
        ("pity_hard_share", "靠保底送出的大奖占比", "=(1-B5)^(B9-1)", "比例", S.PCT1, "前 N−1 抽都没中的概率"),
        ("pity_hard_cost", "硬保底：长期每抽成本（USD/抽）", "=B15*B6+(1-B15)*B7/(1-B5)", "USD/抽", S.USD4,
         "大奖率 × 大奖成本 + 没中大奖的抽 × 其他奖品的条件期望"),
        ("pity_hard_rtp", "硬保底：积分口径 RTP", '=IF(B8>0,B17/B8,"免费抽奖：无定义")', "比例", S.PCT1,
         "超过 100% = 平台每抽倒贴"),
        ("pity_hard_extra", "硬保底比无保底每抽多花（USD/抽）", f"=B17-'{CALC}'!B25", "USD/抽", S.USD4,
         "保底带来的额外成本"),
    ])
    last = TABLE_FIRST + PITY_TABLE_ROWS - 1
    S.section(ws, 21, "B. 软保底 + 硬保底（逐抽递推，第 31 行起）")
    _result_rows(ws, cells, PITY, 22, [
        ("pity_soft_expected_draws", "抽到大奖平均需要的抽数 E[T]", f"=SUM(E{TABLE_FIRST}:E{last})", "抽", "0.00",
         "Σ k × P(T = k)"),
        ("pity_soft_rate", "实际每抽大奖率 = 1 / E[T]", "=1/B22", "比例", S.PCT, ""),
        ("pity_soft_cost", "软保底：长期每抽成本（USD/抽，积分抽奖口径）", "=B23*B6+(1-B23)*B7/(1-B5)", "USD/抽",
         S.USD4, "每抽成本，不是每位用户的成本"),
        ("pity_soft_rtp", "软保底：积分口径 RTP", '=IF(B8>0,B24/B8,"免费抽奖：无定义")', "比例", S.PCT1, ""),
        ("pity_table_check", "递推表校验",
         f'=IF(ABS(SUM(D{TABLE_FIRST}:D{last})-1)<=1E-9,"通过：表格够长，P(T = k) 合计 = 100%",'
         f'"错误：保底抽数 N 不能超过 {PITY_TABLE_ROWS}")', "", None, "所有 P(T = k) 加起来必须是 1"),
    ])
    S.check_colors(ws, "B26")
    ws["A27"] = ("注意：本页的成本都是【每抽】成本（USD/抽）。「奖池计算器」里的「每位参与用户的期望成本」是【每人】成本"
                 "（USD/人 = 每人平均抽数 × 每抽期望成本）。示例里两者碰巧都约 0.61，含义完全不同，不要混用。")
    ws["A27"].alignment = S.WRAP
    ws.merge_cells("A27:E27")
    ws.row_dimensions[27].height = 45

    S.header(ws, 30, ["k（距上次大奖的第几抽）", "这一抽出大奖的概率 h_k", "连续 k 抽都没出 S_k",
                      "第 k 抽才出 P(T = k) = S_(k−1) × h_k", "k × P(T = k)"])
    ws["A31"], ws["C31"] = 0, 1    # k = 0：还没开始抽，"都没出"的概率是 1
    for r in range(TABLE_FIRST, last + 1):
        ws[f"A{r}"] = r - TABLE_FIRST + 1
        ws[f"B{r}"] = (f"=IF(A{r}>=$B$9,1,IF(AND($B$10>0,A{r}>=$B$10),"
                       f"MIN(1,$B$5+$B$11*(A{r}-$B$10+1)),$B$5))")
        ws[f"C{r}"] = f"=C{r - 1}*(1-B{r})"
        ws[f"D{r}"] = f"=C{r - 1}*B{r}"
        ws[f"E{r}"] = f"=A{r}*D{r}"
    S.widths(ws, {"A": 44, "B": 18, "C": 18, "D": 26, "E": 16})
    S.wrap_column(ws, "D", 14, 26)


def add_schemes(wb, cells, schemes, mc_over_budget):
    """schemes：{方案名: [(奖项, 价值, 概率), ...]}（第一个是现行方案）；mc_over_budget：{方案名: 蒙特卡洛超支概率}。"""
    ws = wb.create_sheet(SCHEME)
    S.title(ws, "奖池方案对比：现行方案 vs 线性规划给出的 3 个备选",
            "备选方案的概率由 Python 线性规划求出（src/incentive_math/pool_design.py）；这里用公式验算每个方案是否满足约束。"
            "黄色概率可以改着试。")
    names = list(schemes)
    cols = "CDEF"
    S.header(ws, 4, ["奖项", "平台成本（USD）"] + names)
    first_table = schemes[names[0]]
    first, last = 5, 5 + len(first_table) - 1
    for r, (prize, value, _) in enumerate(first_table, start=first):
        ws[f"A{r}"] = prize
        S.put(ws, f"B{r}", value, S.USD, is_input=True)
    for col, name in zip(cols, names):
        for r, (_, _, prob) in enumerate(schemes[name], start=first):
            S.put(ws, f"{col}{r}", prob, S.PCT, is_input=True)
        S.put(ws, f"{col}{last + 1}", f"=SUM({col}{first}:{col}{last})", S.PCT)
        S.put(ws, f"{col}{last + 2}", f'=IF(ABS({col}{last + 1}-1)<=1E-9,"通过","错误：合计 ≠ 100%")')
        S.check_colors(ws, f"{col}{last + 2}")
        S.probability_validation(ws, f"{col}{first}:{col}{last}")
    ws[f"A{last + 1}"], ws[f"A{last + 2}"] = "概率合计", "概率校验"

    S.section(ws, 13, "约束（业务目标）")
    ws["A14"], ws["A15"] = "目标 RTP（积分口径）", "最低感知中奖率"
    S.put(ws, "B14", 0.9, S.PCT1, is_input=True)
    S.put(ws, "B15", 0.4, S.PCT1, is_input=True)
    S.header(ws, 17, ["指标", "单位"] + names)
    v, c = f"$B${first}:$B${last}", f"'{CALC}'!"
    # (名称, 标签, 单位, 公式)：公式是函数 f(X, P)，X = 本方案所在的列，P = 本列的概率区域
    rows = [
        ("ev", "每抽期望成本 E[X]", "USD/抽", lambda X, P: f"=SUMPRODUCT({v},{P})"),
        ("ex2", "E[X²]", "USD²", lambda X, P: f"=SUMPRODUCT({v},{v},{P})"),
        ("sd", "每抽成本的标准差", "USD/抽", lambda X, P: f"=SQRT(MAX({X}19-{X}18*{X}18,0))"),
        ("rtp", "RTP（积分口径）", "比例", lambda X, P: f'=IF({c}$B$16>0,{X}18/{c}$B$16,"无定义")'),
        ("win_rate", "感知中奖率", "比例", lambda X, P: f'=SUMIF({v},">0",{P})'),
        ("big_prob", "大奖概率（第一行奖项）", "比例", lambda X, P: f"={X}{first}"),
        ("user_mean", "每位参与用户的期望成本", "USD/人", lambda X, P: f"={c}$B$20*{X}18"),
        ("total_mean", "活动期望总成本", "USD", lambda X, P: f"={c}$B$17*{X}24"),
        ("total_sd", "活动总成本的标准差", "USD",
         lambda X, P: f"=SQRT({c}$B$17*({c}$B$20*({X}20*{X}20)+{c}$B$21*{X}18*{X}18))"),
        ("p95", "95% 预算（CLT 近似）", "USD", lambda X, P: f"={X}25+NORMSINV({c}$B$18)*{X}26"),
        ("slack", "预算余量 = 预算 − 95% 预算", "USD", lambda X, P: f"={c}$B$19-{X}27"),
        ("mc_over", "超支概率（蒙特卡洛，Python 算好的固定值）", "比例", None),
        ("ok_rtp", "约束：RTP = 目标", "", lambda X, P: f'=IF(ABS({X}21-$B$14)<=1E-9,"满足","不满足")'),
        ("ok_win", "约束：中奖率 ≥ 下限", "", lambda X, P: f'=IF({X}22>=$B$15-1E-9,"满足","不满足")'),
        ("ok_budget", "约束：95% 预算 ≤ 预算", "", lambda X, P: f'=IF({X}28>=-1E-6,"满足","不满足")'),
    ]
    fmts = {"USD/抽": S.USD4, "USD²": S.USD4, "比例": S.PCT, "USD/人": S.USD4, "USD": S.USD}
    for i, (key, label, unit, template) in enumerate(rows):
        r = 18 + i
        ws[f"A{r}"], ws[f"B{r}"] = label, unit
        for col, name in zip(cols, names):
            tag = name.split(" ")[0] if name != names[0] else "current"
            value = mc_over_budget[name] if template is None else template(col, f"{col}{first}:{col}{last}")
            S.put(ws, f"{col}{r}", value, fmts.get(unit))
            _register(cells, SCHEME, **{f"scheme_{tag}_{key}": f"{col}{r}"})
            if key.startswith("ok_"):
                S.check_colors(ws, f"{col}{r}")
    for col, name in zip(cols, names):
        tag = name.split(" ")[0] if name != names[0] else "current"
        _register(cells, SCHEME, **{f"scheme_{tag}_prob_range": f"{col}{first}:{col}{last}"})
    _register(cells, SCHEME, scheme_value_range=f"B{first}:B{last}")
    ws["A34"] = "推荐方案 C（均衡）：同样的 RTP 下中奖率明显提高、预算更安全；代价是大奖概率低于现行方案。理由见报告。"
    ws["A34"].font = S.Font(bold=True)
    S.widths(ws, {"A": 40, "B": 16, "C": 16, "D": 16, "E": 16, "F": 16})
