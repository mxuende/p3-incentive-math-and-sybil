"""活动预算风险：总成本的分布、"超预算概率 ≤ 5%"所需的预算、大奖个数。

背景：
    抽奖是随机的，同样 40,000 个用户，这次可能花 2.4 万，下次可能花 2.6 万。
    如果预算只按"平均值"批，大约一半的情况会超支。财务真正需要的是：
    "批多少预算，才能让超支的概率不超过 5%？"——也就是总成本的 95% 分位数。

两种算法：
    clt：中心极限定理近似。总成本 = 很多个独立用户成本之和 ≈ 正态分布，
         预算 = 均值 + z_q × 标准差（z_0.95 ≈ 1.645）。快、可以写成 Excel 公式。
    mc ：蒙特卡洛，直接模拟 n_sims 场活动，取总成本的 q 分位数。慢一点，但不依赖正态假设。
    用户少、大奖贵（分布很偏）时 CLT 会低估尾部，这时以 MC 为准。

每个用户的成本 U = 他的 N 次抽奖奖品之和（N 本身也是随机的），用全方差公式：
    E[U] = E[N] × μ
    Var(U) = E[N] × σ² + Var(N) × μ²     （第一项：奖品的随机性；第二项：抽奖次数的随机性）
其中 μ、σ² 是单抽奖品价值的均值和方差（lottery.py）。
"""
import math

import numpy as np
from scipy.stats import binom, norm, poisson

from config import N_MC_SIMS, SEED
from src.incentive_math.lottery import PROB_TOLERANCE, lottery_stats
from src.incentive_math.monte_carlo import simulate_campaign_costs


def campaign_cost_moments(n_users, draws_per_user_dist, prize_table):
    """整场活动总成本的均值和标准差（精确值，不需要近似）。"""
    if abs(sum(draws_per_user_dist.values()) - 1) > PROB_TOLERANCE:
        raise ValueError("抽奖次数分布的概率之和必须为 1")
    stats = lottery_stats(prize_table, cost_per_draw=0.0)
    mu, var = stats["ev_cost"], stats["variance"]

    mean_n = sum(d * pr for d, pr in draws_per_user_dist.items())
    var_n = sum(d**2 * pr for d, pr in draws_per_user_dist.items()) - mean_n**2

    user_mean = mean_n * mu
    user_var = mean_n * var + var_n * mu**2   # 全方差公式
    return {
        "mean_draws_per_user": mean_n,
        "user_mean": user_mean,
        "user_sd": math.sqrt(user_var),
        # n 个独立用户相加：均值 × n，方差 × n（所以标准差只 × √n，这就是"规模越大越稳"的原因）
        "mean": n_users * user_mean,
        "sd": math.sqrt(n_users * user_var),
    }


def budget_quantile(n_users, draws_per_user_dist, prize_table, q=0.95, method="clt",
                    n_sims=N_MC_SIMS, seed=SEED):
    """让"超预算概率 ≤ 1 − q"的预算，即活动总成本的 q 分位数（USD）。

    参数：
        n_users: 参与用户数
        draws_per_user_dist: {每人抽奖次数: 概率}
        prize_table: 奖池 [(名称, 价值USD, 概率), ...]
        q: 分位数，0.95 表示超支概率 ≤ 5%
        method: 'clt'（正态近似）或 'mc'（蒙特卡洛）
    """
    if method == "clt":
        m = campaign_cost_moments(n_users, draws_per_user_dist, prize_table)
        return m["mean"] + norm.ppf(q) * m["sd"]
    if method == "mc":
        costs = simulate_campaign_costs(n_users, draws_per_user_dist, prize_table, n_sims, seed)
        return float(np.quantile(costs, q))
    raise ValueError(f"method 只能是 'clt' 或 'mc'，收到 {method!r}")


def prize_count_quantile(n_draws, p, q=0.95):
    """大奖要准备几个？n_draws 抽里大奖个数 ~ 二项分布 Binomial(n, p)。

    n 很大、p 很小时，二项分布 ≈ 泊松分布 Poisson(λ = n × p)，泊松只需要一个参数，
    手算和 Excel（POISSON.DIST）都方便。这里两者都算出来，方便对比近似是否够好。
    n_draws 需要是整数（总抽数的期望值请先四舍五入）。

    返回 dict：expected_count（λ）、poisson_quantile、binomial_quantile、p_zero（一个大奖都不出的概率）
    """
    lam = n_draws * p
    return {
        "expected_count": lam,
        "poisson_quantile": int(poisson.ppf(q, lam)),
        "binomial_quantile": int(binom.ppf(q, n_draws, p)),
        "p_zero": float(poisson.pmf(0, lam)),
    }
