"""奖池设计：在"RTP 目标 + 预算 + 用户感知中奖率"的约束下，用线性规划求各奖项的概率。

背景：
    运营问："奖品就这几种（100U 大奖、5U、1U、手续费券），概率怎么定？"
    凭感觉拍的概率，要么超预算，要么用户觉得"根本抽不中"。
    这里把业务要求写成数学约束，让 scipy.optimize.linprog 求出满足全部约束的概率，
    并给出 3 个各有侧重的备选方案，供业务挑选。

决策变量：每个奖项的概率 p_i（另加一项"谢谢参与"，价值 0）。
约束（全部是 p 的线性式，所以是线性规划）：
    1. Σ p_i = 1                                   概率之和为 1
    2. Σ p_i v_i = μ = 目标RTP × 每抽价格          期望成本（返奖率）达标
    3. Σ_{v_i>0} p_i ≥ 最低感知中奖率               用户觉得"经常能中"
    4. 列出的奖项 p_i ≥ min_prize_prob             公示了的奖项不能"挂名不发"（合规）
    5. 预算：总成本的 q 分位数 ≤ 预算
       CLT：均值 + z × 标准差 ≤ 预算；均值已被约束 2 固定，所以等价于"方差不能超过某个上限"
       单抽方差 σ² = Σ p_i v_i² − μ²，μ 固定时它是 p 的线性式 → Σ p_i v_i² ≤ μ² + σ²_max
三个方案（目标函数不同）：
    A 中奖感优先：最大化感知中奖率（把钱尽量分散到便宜的奖上）
    B 大奖吸睛：  最大化大奖概率（宣传效果最好，但预算波动最大）
    C 均衡：      大奖概率至少保留 B 的一半，在此前提下最大化中奖率（多目标的"ε-约束法"）
"""
import numpy as np
import pandas as pd
from scipy.optimize import linprog
from scipy.stats import norm

NO_PRIZE = "谢谢参与"
BALANCED_BIG_SHARE = 0.5  # 方案 C：大奖概率保留方案 B 的多少


def _draw_count_moments(draws_per_user_dist):
    """每人抽奖次数 N 的均值 E[N] 和方差 Var(N)。"""
    mean_n = sum(d * pr for d, pr in draws_per_user_dist.items())
    var_n = sum(d**2 * pr for d, pr in draws_per_user_dist.items()) - mean_n**2
    return mean_n, var_n


def _max_prize_variance(mu, budget, n_users, draws_per_user_dist, q):
    """预算约束换算成"单抽奖品价值的方差上限 σ²_max"。

    总成本 S 的方差 = n × (E[N]σ² + Var(N)μ²)（与 budget_risk.py 相同的全方差公式）。
    要求 E[S] + z × sd(S) ≤ 预算 ⇒ sd(S) ≤ (预算 − E[S]) / z ⇒ 解出 σ² 的上限。
    """
    if not 0.5 < q < 1:
        # q ≤ 0.5 时 z ≤ 0："均值 + z × 标准差"不再是安全预算（q = 0.5 还会除以 0）
        raise ValueError(f"预算分位数 q 必须在 (0.5, 1) 之间，收到 {q}")
    mean_n, var_n = _draw_count_moments(draws_per_user_dist)
    mean_total = n_users * mean_n * mu
    if mean_total > budget:
        raise ValueError(f"预算 {budget:,.0f} 连期望成本 {mean_total:,.0f} 都覆盖不了")
    max_total_sd = (budget - mean_total) / norm.ppf(q)
    sigma2_max = (max_total_sd**2 / n_users - var_n * mu**2) / mean_n
    if sigma2_max < 0:
        raise ValueError("预算太紧：只靠抽奖次数本身的波动就会超出预算")
    return sigma2_max


def _prize_floors(prize_values, min_prize_prob):
    """每个奖项的概率下限。线性规划的最优解落在"顶点"上，不帮助目标的奖项会被压到下限，
    所以业务想保留的奖项（如现金红包）要用下限明确写出来。"""
    if not isinstance(min_prize_prob, dict):
        return [float(min_prize_prob)] * len(prize_values)
    missing = [name for name in prize_values if name not in min_prize_prob]
    if missing:
        raise ValueError(f"这些奖项没有给概率下限：{missing}")
    return [float(min_prize_prob[name]) for name in prize_values]


def design_pool(target_rtp, budget, perceived_win_rate_min, prize_values, *,
                cost_per_draw, n_users, draws_per_user_dist, q=0.95, min_prize_prob=1e-4):
    """求出 3 个满足全部约束的奖池方案。

    参数：
        target_rtp: 目标返奖率（例如 0.9 = 用户每付出 1 USD，平均拿回 0.9 USD）
        budget: 活动预算（USD）；要求总成本的 q 分位数 ≤ budget
        perceived_win_rate_min: 最低感知中奖率（抽到任何奖品的概率）
        prize_values: {奖项名称: 价值USD}，价值最高的视为"大奖"
        cost_per_draw: 每抽用户付出的价值（USD），用来把 RTP 换算成每抽期望成本
        n_users, draws_per_user_dist: 参与人数、{每人抽奖次数: 概率}（预算约束要用）
        q: 预算分位数
        min_prize_prob: 公示奖项的最低概率；一个数 = 所有奖项相同，
                        dict = 逐个奖项指定（例如现金红包要保持一定出现率），必须覆盖所有奖项

    返回 DataFrame[scheme, prize, value_usd, probability, expected_cost_usd]（每个方案 × 每个奖项一行）。
    """
    names = list(prize_values) + [NO_PRIZE]
    values = np.array([float(v) for v in prize_values.values()] + [0.0])
    mu = target_rtp * cost_per_draw  # 目标每抽期望成本
    sigma2_max = _max_prize_variance(mu, budget, n_users, draws_per_user_dist, q)

    is_prize = (values > 0).astype(float)
    big = np.zeros_like(values)
    big[int(np.argmax(values))] = 1.0

    # 等式约束 A_eq @ p = b_eq：概率和为 1；期望成本 = μ
    a_eq, b_eq = [np.ones_like(values), values], [1.0, mu]
    # 不等式约束 A_ub @ p ≤ b_ub（"≥"两边乘 −1 变成"≤"）：中奖率 ≥ 下限；E[X²] ≤ μ² + σ²_max
    a_ub, b_ub = [-is_prize, values**2], [-perceived_win_rate_min, mu**2 + sigma2_max]
    bounds = [(floor, 1.0) for floor in _prize_floors(prize_values, min_prize_prob)] + [(0.0, 1.0)]

    def solve(maximize, extra_a=(), extra_b=()):
        # linprog 只会"最小化"，所以最大化某个量 = 最小化它的相反数
        res = linprog(-maximize, A_ub=np.array(a_ub + list(extra_a)), b_ub=b_ub + list(extra_b),
                      A_eq=np.array(a_eq), b_eq=b_eq, bounds=bounds, method="highs")
        if not res.success:
            raise ValueError(f"约束无法同时满足，请放宽 RTP/预算/中奖率要求：{res.message}")
        return res.x

    p_a = solve(is_prize)
    p_b = solve(big)
    p_c = solve(is_prize, extra_a=[-big], extra_b=[-BALANCED_BIG_SHARE * float(big @ p_b)])

    rows = []
    for scheme, probs in [("A 中奖感优先", p_a), ("B 大奖吸睛", p_b), ("C 均衡", p_c)]:
        for name, value, prob in zip(names, values, probs):
            rows.append({"scheme": scheme, "prize": name, "value_usd": value,
                         "probability": prob, "expected_cost_usd": prob * value})
    return pd.DataFrame(rows)
