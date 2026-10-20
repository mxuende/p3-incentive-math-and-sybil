"""说明类工作表：使用说明、概率公示表模板、交叉校验、公式说明（教学）。

背景：
    - 使用说明：第一次打开文件的人 30 秒内知道"改哪里、看哪里"；
    - 概率公示表：合规要求把每个奖项的概率写清楚，这张表直接引用计算器，改概率后公示表自动同步；
    - 交叉校验：Excel 公式的结果和 Python（src/incentive_math）并排放，逐项显示"一致/不一致"；
    - 公式说明：每个公式的数学含义、Excel 写法、大白话——这是给零基础的自己看的教材。
"""
from src.excel import style as S
from src.excel.sheets_analysis import PITY
from src.excel.sheets_core import CALC

README, DISCLOSE, CHECK, TEACH = "使用说明", "概率公示表", "交叉校验", "公式说明"


def _ref(cells, name):
    sheet, coord = cells[name]
    return f"'{sheet}'!{coord}"


def add_readme(wb):
    ws = wb.active
    ws.title = README
    S.title(ws, "Aurora Wallet 活动奖池计算器（模拟数据 · 教学用）",
            "Aurora Wallet 是虚构产品；本文件里的奖池、人数、转化率全部是模拟/假设参数，不是任何真实公司的业务数据。")
    lines = [
        ("怎么用", "只改黄色格子（奖项、成本、概率、价格、人数……），白色格子是公式，会自动重算。"),
        ("颜色", "黄色 = 输入；白色 = 公式（不要手改）；浅蓝 = 表头；校验格通过时变绿、不通过时变红。"),
        ("奖池计算器", "核心页：每抽期望成本、返奖率 RTP、标准差、感知中奖率、每位用户成本、95% 预算、大奖备货量。"),
        ("抽奖次数分布", "每人能抽几次（1 次首充 + 邀请奖励）的概率分布，来自邀请裂变模型。"),
        ("方案对比", "现行奖池 vs 线性规划给出的 3 个备选方案，逐条检查 RTP、中奖率、预算约束。"),
        ("保底成本", "加了 N 抽保底后的真实大奖率和每抽成本：硬保底用公式一步算出，软保底用逐抽递推表。"),
        ("概率公示表", "对用户公示的概率表模板（自动引用计算器），附通用的公示要点。"),
        ("交叉校验", "Excel 公式结果 vs Python 结果，逐项显示是否一致（允许误差 1E-9）。"),
        ("公式说明", "每个公式是什么意思、为什么这样算——先看这一页再看计算器。"),
        ("兼容性", "只用 SUM / SUMPRODUCT / SUMIF / IF / AND / ABS / SQRT / MAX / MIN / ROUND / NORMSINV / "
                 "NORMSDIST / CRITBINOM，Excel 2007 及以上、WPS、LibreOffice 都能打开并自动重算。"),
        ("怎么生成", "由 python run_all.py（src/excel/build_excel.py）生成。手工改过的文件下次运行会被覆盖，"
                 "想保留请另存一份。"),
    ]
    for r, (k, v) in enumerate(lines, start=4):
        ws[f"A{r}"], ws[f"B{r}"] = k, v
        ws[f"A{r}"].font = S.Font(bold=True)
        ws[f"B{r}"].alignment = S.WRAP
    S.widths(ws, {"A": 16, "B": 100})


def add_disclosure(wb, cells, descriptions):
    ws = wb.create_sheet(DISCLOSE)
    S.title(ws, "概率公示表（模板）——Aurora Wallet「新人福利季」（示例 · 模拟数据）",
            "奖项和概率自动引用「奖池计算器」；奖品说明请按实际奖品填写（黄色）。")
    S.header(ws, 4, ["奖项", "奖品说明", "公示概率", "约每多少抽出 1 次"])
    sheet, ref = cells["prize_name_range"]
    first, last = (int(x[1:]) for x in ref.split(":"))
    for r in range(first, last + 1):
        name = wb[CALC][f"A{r}"].value
        ws[f"A{r}"] = f"=IF('{CALC}'!A{r}=\"\",\"\",'{CALC}'!A{r})"
        S.put(ws, f"B{r}", descriptions.get(name, ""), is_input=True)
        S.put(ws, f"C{r}", f"=IF('{CALC}'!A{r}=\"\",\"\",'{CALC}'!C{r})", S.PCT)
        S.put(ws, f"D{r}", f"=IF('{CALC}'!C{r}>0,ROUND(1/'{CALC}'!C{r},0),\"—\")", S.COUNT)
    ws[f"A{last + 1}"] = "合计"
    S.put(ws, f"C{last + 1}", f"=SUM(C{first}:C{last})", S.PCT)
    ws[f"A{last + 2}"] = "概率校验"
    S.put(ws, f"B{last + 2}", f"={_ref(cells, 'prob_check')}")
    S.check_colors(ws, f"B{last + 2}")
    S.section(ws, 15, "保底规则（如果开启，必须和基础概率一起公示）")
    for r, label, formula, fmt in [
            (16, "保底抽数 N：连续 N 抽未抽中大奖时，第 N 抽必得大奖", f"={_ref(cells, 'pity_n')}", S.COUNT),
            (17, "含保底的综合大奖概率（长期平均，硬保底）", f"={_ref(cells, 'pity_hard_rate')}", S.PCT),
            (18, "含保底时平均每多少抽出 1 次大奖", f"={_ref(cells, 'pity_hard_expected_draws')}", "0")]:
        ws[f"A{r}"] = label
        S.put(ws, f"C{r}", formula, fmt)
    S.section(ws, 20, "公示要点（通用原则，不针对任何国家/地区，不构成法律意见）")
    points = [
        "列出全部奖项（包括「谢谢参与」），概率合计正好 100%——上面的校验格会自动检查。",
        "写清奖品的价值口径：现金类写币种和数量；券类写面值、有效期、使用条件、能否提现，不能写成现金。",
        "有保底时，同时公示基础概率、含保底的综合概率和保底规则本身。",
        "写明抽奖机会怎么获得、每人上限、活动起止时间（注明时区）。",
        "不使用「必中」「稳赚」「100% 中奖」等误导性措辞；宣传图里出现大奖时同时标注它的概率。",
        "概率调整要留版本记录并重新公示；抽奖结果在服务端生成、留存日志，便于审计和处理投诉。",
        "反作弊条款要写进规则：同一设备/身份多账号参与、批量注册等情况，平台可取消资格；被拦截用户要有申诉渠道。",
        "不同国家/地区对抽奖、有奖促销的要求不同（是否允许、是否需要备案、奖品上限、税务等），上线前请当地法务确认。",
    ]
    for i, text in enumerate(points, start=1):
        ws[f"A{20 + i}"] = f"{i}. {text}"
        ws.merge_cells(f"A{20 + i}:D{20 + i}")
        ws[f"A{20 + i}"].alignment = S.WRAP
        ws.row_dimensions[20 + i].height = 32
    S.widths(ws, {"A": 46, "B": 44, "C": 14, "D": 18})


def add_crosscheck(wb, cells, checks, tolerance):
    """checks：[(检查项, key_numbers 指标名或空, 格子名称, Python 值), ...]。"""
    ws = wb.create_sheet(CHECK)
    S.title(ws, "交叉校验：Excel 公式 vs Python（src/incentive_math）",
            "Python 列是生成本文件时写入的固定值。改了黄色输入后 Excel 列会变、Python 列不会——这时出现「不一致」是正常的"
            "（你在做假设分析）；恢复默认输入或重新运行 python run_all.py 即可。")
    ws["A3"] = "允许的相对误差"
    S.put(ws, "B3", tolerance, "0.0E+00")
    first, last = 7, 7 + len(checks) - 1
    ws["A4"] = "总体结论"
    S.put(ws, "B4", f'=IF(SUM(G{first}:G{last})=0,"全部一致：Excel 公式与 Python 结果相同","有不一致的项，见下表")')
    S.check_colors(ws, "B4", ok_words=("全部",))
    S.header(ws, 6, ["检查项", "key_numbers 指标", "Excel 公式结果", "Python 结果（生成时写入）", "绝对差", "是否一致",
                     "不一致 = 1"])
    for r, (label, metric, cell_name, python_value) in enumerate(checks, start=first):
        ws[f"A{r}"], ws[f"B{r}"] = label, metric
        S.put(ws, f"C{r}", f"={_ref(cells, cell_name)}", S.NUM)
        S.put(ws, f"D{r}", python_value, S.NUM)
        S.put(ws, f"E{r}", f"=ABS(C{r}-D{r})", "0.0E+00")
        S.put(ws, f"F{r}", f'=IF(E{r}<=$B$3*MAX(1,ABS(D{r})),"一致","不一致")')
        S.put(ws, f"G{r}", f'=IF(F{r}="一致",0,1)')
    S.check_colors(ws, f"F{first}:F{last}")
    cells["crosscheck_overall"] = (CHECK, "B4")
    cells["crosscheck_rows"] = (CHECK, f"B{first}:D{last}")
    S.widths(ws, {"A": 36, "B": 36, "C": 18, "D": 22, "E": 12, "F": 10, "G": 10})


def add_teaching(wb, cells):
    ws = wb.create_sheet(TEACH)
    S.title(ws, "公式说明：每个数字是怎么算出来的", "最后一列是当前的值（引用计算器，自动更新）。")
    S.header(ws, 4, ["概念", "数学公式", "Excel 写法（在格子里输入时前面加 =）", "大白话", "现在的值"])
    rows = [
        ("每抽期望成本 E[X]", "E[X] = Σ 概率ᵢ × 成本ᵢ", "SUMPRODUCT(成本列, 概率列)",
         "平均每抽一次平台花多少钱：把每个奖的「成本 × 抽中概率」加起来。「谢谢参与」成本是 0，不影响。", "ev_cost"),
        ("方差与标准差", "Var(X) = E[X²] − (E[X])²；SD = √Var", "MAX(E[X²]−E[X]², 0)；SQRT(方差)",
         "每抽成本上下晃多大。大奖越贵越稀有，晃得越厉害——示例里波动几乎全来自大奖。", "sd"),
        ("返奖率 RTP", "RTP = E[X] ÷ 每抽用户付出的价值", "IF(价格>0, E[X]/价格, \"无定义\")",
         "用户每付出 1 元平均拿回多少。只有用户真的付出了价值（例如用积分兑换）才有定义；免费送的抽奖看期望成本。", "rtp"),
        ("感知中奖率", "Σ（成本 > 0 的奖项）概率", "SUMIF(成本列, \">0\", 概率列)",
         "抽到任何有价值东西的概率，决定用户觉得「能不能中」。注意手续费券也算在内，用户未必这样想。", "p_any_win"),
        ("概率校验", "0 ≤ pᵢ ≤ 1，Σ pᵢ = 1", "IF(AND(MIN(...)>=0, MAX(...)<=1, ABS(SUM(...)−1)<=1E-9), ...)",
         "公示概率必须正好加到 100%。用「差的绝对值 ≤ 1E-9」而不是「= 1」，因为电脑里 0.1 + 0.2 并不严格等于 0.3。", "prob_check"),
        ("每人平均抽数 E[N]", "E[N] = Σ n × P(N = n)", "SUMPRODUCT(次数列, 概率列)",
         "每个用户能抽几次是随机的（首充 1 次 + 每邀请 1 人再 1 次）。", "mean_draws"),
        ("每位用户的期望成本", "E[U] = E[N] × E[X]（全期望公式）", "E[N]*E[X]",
         "平均抽几次 × 平均每次花多少。单位是 USD/人，和「每抽成本」（USD/抽）不是一回事。", "user_mean"),
        ("每位用户成本的方差", "Var(U) = E[N]·Var(X) + Var(N)·E[X]²（全方差公式）", "E[N]*Var(X)+Var(N)*E[X]^2",
         "两部分波动：奖品本身随机 + 抽几次随机。", "user_var"),
        ("活动总成本", "E[S] = n·E[U]；SD(S) = √(n·Var(U))", "n*E[U]；SQRT(n*Var(U))",
         "n 个用户相互独立：均值 × n，方差 × n，所以标准差只 × √n——人越多，相对波动越小。", "total_mean"),
        ("95% 预算（中心极限定理）", "B = E[S] + z_q × SD(S)，z_0.95 ≈ 1.645", "E[S]+NORMSINV(q)*SD(S)",
         "很多人的成本加起来近似正态分布。按这个数批预算，超支概率约 5%。用户少、大奖贵时会低估，要用蒙特卡洛核对。",
         "budget_q_clt"),
        ("超支概率", "P(S > 预算) ≈ 1 − Φ((预算 − E[S]) / SD(S))", "1-NORMSDIST((预算-E[S])/SD(S))",
         "给定一个预算，花超的概率有多大。", "p_over_budget_clt"),
        ("大奖备货量", "大奖个数 ~ 二项分布(总抽数, p)", "CRITBINOM(总抽数, p, q)",
         "准备几个大奖才能有 q 的把握不断货。CRITBINOM = 「累计概率 ≥ q 的最小个数」；总抽数大、p 小时也可以用泊松分布近似。",
         "big_q_count"),
        ("约每多少抽出 1 次", "1 / p", "IF(p>0, 1/p, \"—\")", "把小概率翻译成用户看得懂的说法：0.1% = 约每 1000 抽 1 次。",
         None),
        ("硬保底：期望抽数", "E[T] = (1 − (1−p)^N) / p", "(1-(1-p)^N)/p",
         "等比数列求和。保底保证 T ≤ N，所以实际大奖率 1/E[T] ≥ 1/N，和公示的基础概率无关。", "pity_hard_expected_draws"),
        ("保底后的每抽成本", "r = 1/E[T]；成本 = r·V + (1−r)·其他奖品期望/(1−p)", "见「保底成本」第 17 行",
         "长期看每 E[T] 抽出一个大奖；没出大奖的抽，其他奖品按「没中大奖的条件下」的概率发。", "pity_hard_cost"),
        ("软保底：逐抽递推", "S_k = S_(k−1)·(1−h_k)；P(T=k) = S_(k−1)·h_k；E[T] = Σ k·P(T=k)", "见「保底成本」第 31 行起",
         "马尔可夫链：状态 = 距离上次大奖第几抽。每一行只依赖上一行，所以表格可以一行行往下算。", "pity_soft_cost"),
        ("函数兼容性", "—", "NORMSINV / NORMSDIST / CRITBINOM",
         "新版 Excel 的 NORM.S.INV / NORM.S.DIST / BINOM.INV 结果相同；老写法在 Excel、WPS、LibreOffice 里都能用，所以用老写法。",
         None),
    ]
    for r, (concept, math_text, excel_text, plain, cell_name) in enumerate(rows, start=5):
        ws[f"A{r}"], ws[f"B{r}"], ws[f"C{r}"], ws[f"D{r}"] = concept, math_text, excel_text, plain
        if cell_name:
            S.put(ws, f"E{r}", f"={_ref(cells, cell_name)}", S.NUM)
        for col in "ABCD":
            ws[f"{col}{r}"].alignment = S.WRAP
        ws.row_dimensions[r].height = 48
    S.widths(ws, {"A": 22, "B": 36, "C": 34, "D": 60, "E": 16})
    _ = PITY  # 公式说明里提到的「保底成本」页
