"""激励数学引擎的测试。

原则：
1. 期望值用"手算的小例子"写成字面数字（注释里写出推导），不用被测代码自己算期望值；
2. 精确解与蒙特卡洛（100 万次）比较时，差距必须 < 3 个标准误（SE）；
3. 同一个种子跑两次，结果完全相同（确定性）。
"""
import math

import numpy as np
import pytest
from scipy.stats import norm

import config
from src.incentive_math.budget_risk import budget_quantile, prize_count_quantile
from src.incentive_math.lottery import lottery_stats
from src.incentive_math.monte_carlo import (
    simulate_campaign_costs,
    simulate_pity,
    simulate_referral,
)
from src.incentive_math.pity import pity_exact
from src.incentive_math.pool_design import design_pool
from src.incentive_math.referral import draws_per_user_dist, referral_expected_cost


# ============================== 1. 单次抽奖 ==============================
def test_lottery_two_prizes_hand_example():
    # E[X] = 10×0.1 + 1×0.5 = 1.5；RTP = 1.5 / 2 = 0.75
    # E[X²] = 100×0.1 + 1×0.5 = 10.5；Var = 10.5 − 1.5² = 8.25
    # 中奖率 = 0.1 + 0.5 = 0.6；期望贡献：A = 1.0，B = 0.5
    s = lottery_stats([("A", 10.0, 0.1), ("B", 1.0, 0.5)], cost_per_draw=2.0)
    assert s["ev_cost"] == pytest.approx(1.5, abs=1e-12)
    assert s["rtp"] == pytest.approx(0.75, abs=1e-12)
    assert s["sd"] == pytest.approx(math.sqrt(8.25), abs=1e-12)
    assert s["p_any_win"] == pytest.approx(0.6, abs=1e-12)
    assert s["contributions"] == pytest.approx({"A": 1.0, "B": 0.5}, abs=1e-12)


def test_lottery_free_draw_has_no_rtp_but_has_cost():
    s = lottery_stats([("A", 10.0, 0.1)], cost_per_draw=0.0)
    assert math.isnan(s["rtp"])                      # 免费抽奖：RTP 无定义
    assert s["ev_cost"] == pytest.approx(1.0, abs=1e-12)  # 但每抽成本照样存在


def test_lottery_zero_value_prize_is_not_a_win():
    s = lottery_stats([("A", 10.0, 0.1), ("谢谢参与", 0.0, 0.9)], cost_per_draw=1.0)
    assert s["p_any_win"] == pytest.approx(0.1, abs=1e-12)


@pytest.mark.parametrize("prizes", [
    [("A", 1.0, 0.7), ("B", 2.0, 0.5)],   # 概率和 1.2 > 1
    [("A", 1.0, -0.1)],                    # 负概率
])
def test_lottery_rejects_invalid_probabilities(prizes):
    with pytest.raises(ValueError):
        lottery_stats(prizes, cost_per_draw=1.0)


def test_lottery_stats_matches_monte_carlo():
    # 1 个用户、每人 1 抽 → 每次"模拟活动"就是一次抽奖
    prizes = [("A", 10.0, 0.1), ("B", 1.0, 0.5)]
    sims = simulate_campaign_costs(1, {1: 1.0}, prizes, n_sims=200_000, seed=config.SEED)
    se = sims.std(ddof=1) / math.sqrt(len(sims))
    assert abs(sims.mean() - 1.5) < 3 * se
    assert sims.std(ddof=1) == pytest.approx(math.sqrt(8.25), rel=0.02)


# ============================== 2. 保底 ==============================
def test_pity_hard_hand_example():
    # p = 0.5，2 抽保底：P(T=1)=0.5，P(T=2)=0.5 → E[T]=1.5，实际大奖率 = 1/1.5 = 2/3
    # 非大奖时，小奖按条件概率 0.25/(1−0.5)=0.5 发放 → 非大奖抽的期望 = 0.5
    # 每抽成本 = (2/3)×10 + (1/3)×0.5 = 41/6
    r = pity_exact(0.5, 2, 10.0, [("small", 1.0, 0.25)])
    assert r["expected_draws_to_big"] == pytest.approx(1.5, abs=1e-12)
    assert r["effective_big_rate"] == pytest.approx(2 / 3, abs=1e-12)
    assert r["expected_cost_per_draw"] == pytest.approx(41 / 6, abs=1e-12)
    assert r["p_pity_triggered"] == pytest.approx(0.5, abs=1e-12)
    dist = r["draws_distribution"]
    assert list(dist["draws"]) == [1, 2]
    assert list(dist["pmf"]) == pytest.approx([0.5, 0.5], abs=1e-12)
    assert list(dist["cdf"]) == pytest.approx([0.5, 1.0], abs=1e-12)


def test_pity_soft_hand_example():
    # 第 1 抽 0.1；软保底从第 2 抽开始 +0.4 → 第 2 抽 0.5；第 3 抽硬保底 = 1
    # P(T=1)=0.1，P(T=2)=0.9×0.5=0.45，P(T=3)=0.9×0.5=0.45
    # E[T] = 1×0.1 + 2×0.45 + 3×0.45 = 2.35
    r = pity_exact(0.1, 3, 10.0, [], soft_start=2, soft_step=0.4)
    assert list(r["draws_distribution"]["pmf"]) == pytest.approx([0.1, 0.45, 0.45], abs=1e-12)
    assert r["expected_draws_to_big"] == pytest.approx(2.35, abs=1e-12)


def test_pity_reduces_to_geometric():
    p = 0.01
    # 没有保底（pity_n=None）：抽到大奖的抽数 ~ 几何分布 P(T=k) = p(1−p)^(k−1)，E[T] = 1/p
    r = pity_exact(p, None, 100.0, [("s", 1.0, 0.2)])
    assert r["effective_big_rate"] == pytest.approx(p, rel=1e-9)
    assert r["expected_draws_to_big"] == pytest.approx(1 / p, rel=1e-9)
    assert r["expected_cost_per_draw"] == pytest.approx(100 * p + 0.2, rel=1e-9)  # 与无保底的 EV 相同
    pmf = r["draws_distribution"]["pmf"].to_numpy()
    k = np.arange(1, 51)
    assert pmf[:50] == pytest.approx(p * (1 - p) ** (k - 1), rel=1e-12)
    # 保底抽数非常大（N=10000，(0.99)^10000 ≈ 2e-44）：结果应与几何分布一致
    big_n = pity_exact(p, 10_000, 100.0, [("s", 1.0, 0.2)])
    assert big_n["effective_big_rate"] == pytest.approx(p, rel=1e-9)
    assert big_n["expected_draws_to_big"] == pytest.approx(1 / p, rel=1e-9)


@pytest.mark.parametrize("n", [10, 50, 200, 1000])
def test_hard_pity_rate_is_at_least_one_over_n(n):
    # N 抽保底 ⇒ 每个"周期"最多 N 抽 ⇒ E[T] ≤ N ⇒ 实际大奖率 ≥ 1/N（与基础概率无关）
    r = pity_exact(0.001, n, 100.0, [])
    assert r["effective_big_rate"] >= 1 / n - 1e-15


@pytest.mark.parametrize("soft_start, soft_step", [(None, 0.0), (30, 0.02)])  # 软保底到第 49 抽为 42%，硬保底仍会触发
def test_pity_vs_mc(soft_start, soft_step):
    p, n, big, others = 0.02, 50, 100.0, [("s", 1.0, 0.2)]
    exact = pity_exact(p, n, big, others, soft_start=soft_start, soft_step=soft_step)
    mc = simulate_pity(p, n, big, others, n_draws=1_000_000, seed=config.SEED,
                       soft_start=soft_start, soft_step=soft_step)
    lengths, costs = mc["cycle_lengths"], mc["cycle_costs"]
    m = len(lengths)  # 每个完整"周期"（从上次大奖到这次大奖）相互独立同分布 → 标准误 = sd/√m
    # (1) 期望抽数
    se_t = lengths.std(ddof=1) / math.sqrt(m)
    assert abs(lengths.mean() - exact["expected_draws_to_big"]) < 3 * se_t
    # (2) 每个周期的期望成本 = E[T] × 每抽成本（更新回报定理）
    se_c = costs.std(ddof=1) / math.sqrt(m)
    exact_cycle_cost = exact["expected_draws_to_big"] * exact["expected_cost_per_draw"]
    assert abs(costs.mean() - exact_cycle_cost) < 3 * se_c
    # (3) 靠保底送出的大奖比例 = P(T = N)
    hit = (lengths == n).astype(float)
    se_h = hit.std(ddof=1) / math.sqrt(m)
    assert abs(hit.mean() - exact["p_pity_triggered"]) < 3 * se_h


def test_pity_rejects_invalid_inputs():
    with pytest.raises(ValueError):
        pity_exact(0.5, 10, 10.0, [("s", 1.0, 0.6)])  # 0.5 + 0.6 > 1
    with pytest.raises(ValueError):
        pity_exact(0.1, 0, 10.0, [])                   # 保底抽数至少为 1
    with pytest.raises(ValueError):
        pity_exact(0.0, None, 10.0, [])                # 概率 0 又没有保底 → 永远抽不到


# ============================== 3. 邀请裂变 ==============================
def test_referral_hand_example():
    # 第 1 层：0.4 人；第 2 层：0.4×0.3 = 0.12；第 3 层：0.12×0.2 = 0.024
    # 合计 0.544 次成功邀请 / 每个种子用户；每次奖励 2 USD → 1.088 USD
    r = referral_expected_cost(2.0, [0.4, 0.3, 0.2], 3)
    assert r["expected_invites_by_level"] == pytest.approx([0.4, 0.12, 0.024], abs=1e-12)
    assert r["expected_total_invites"] == pytest.approx(0.544, abs=1e-12)
    assert r["expected_cost"] == pytest.approx(1.088, abs=1e-12)


def test_referral_constant_k_is_geometric_series():
    # K = 0.5，3 层：0.5 + 0.25 + 0.125 = 0.875 = K(1−K^L)/(1−K)
    r = referral_expected_cost(1.0, 0.5, 3)
    assert r["expected_total_invites"] == pytest.approx(0.875, abs=1e-12)
    # 层数不封顶时：K/(1−K) = 1.0；K ≥ 1 时裂变不会自然停止 → 无穷大
    assert r["infinite_levels_invites"] == pytest.approx(1.0, abs=1e-12)
    assert math.isinf(referral_expected_cost(1.0, 1.2, 3)["infinite_levels_invites"])


def test_referral_vs_mc():
    k, levels = [0.4, 0.3, 0.2], 3
    exact = referral_expected_cost(1.0, k, levels)["expected_total_invites"]
    sims = simulate_referral(k, levels, n_seeds=200_000, seed=config.SEED)
    se = sims.std(ddof=1) / math.sqrt(len(sims))
    assert abs(sims.mean() - exact) < 3 * se


def test_draws_per_user_dist():
    # 每层用户数（每个种子）：1, 0.4, 0.12, 0.024，合计 1.544；被奖励的邀请合计 0.544
    # 每用户抽奖次数 = 1（首充）+ 成功邀请数 → 均值 = 1 + 0.544/1.544
    dist = draws_per_user_dist([0.4, 0.3, 0.2], 3)
    assert sum(dist.values()) == pytest.approx(1.0, abs=1e-12)
    mean = sum(d * pr for d, pr in dist.items())
    assert mean == pytest.approx(1 + 0.544 / 1.544, abs=1e-9)
    # 只抽 1 次 = 没邀请到人：前 3 层各自 Poisson(K) 取 0，第 3 层（最后一层）的邀请不再奖励
    p1 = (math.exp(-0.4) + 0.4 * math.exp(-0.3) + 0.12 * math.exp(-0.2) + 0.024) / 1.544
    assert dist[1] == pytest.approx(p1, abs=1e-12)


# ============================== 4. 预算风险 ==============================
def test_budget_clt_hand_example():
    # 1 个用户抽 1 次，奖品 10 USD 概率 0.5：均值 5，标准差 5
    prize = [("A", 10.0, 0.5)]
    assert budget_quantile(1, {1: 1.0}, prize, q=0.5, method="clt") == pytest.approx(5.0, abs=1e-9)
    assert budget_quantile(1, {1: 1.0}, prize, q=0.975, method="clt") == pytest.approx(
        5 + 1.959963984540054 * 5, abs=1e-9)


def test_budget_clt_includes_draw_count_variance():
    # 抽奖次数 N ∈ {1, 3} 各一半：E[N]=2，Var(N)=1；每抽 μ=5，σ²=25
    # 每用户成本方差 = E[N]σ² + Var(N)μ² = 50 + 25 = 75（全方差公式，漏掉第二项就会错）
    # 100 个用户：均值 1000，方差 7500
    got = budget_quantile(100, {1: 0.5, 3: 0.5}, [("A", 10.0, 0.5)], q=0.95, method="clt")
    assert got == pytest.approx(1000 + norm.ppf(0.95) * math.sqrt(7500), abs=1e-9)


def _example_inputs():
    dist = draws_per_user_dist(config.REFERRAL_K_BY_LEVEL, config.REFERRAL_MAX_LEVELS)
    return config.N_USERS, dist, config.CAMPAIGN_PRIZES


def test_campaign_mc_mean_matches_exact_mean():
    n, dist, prizes = _example_inputs()
    sims = simulate_campaign_costs(n, dist, prizes, n_sims=20_000, seed=config.SEED)
    mean_draws = sum(d * pr for d, pr in dist.items())
    exact_mean = n * mean_draws * lottery_stats(prizes, 0.0)["ev_cost"]
    se = sims.std(ddof=1) / math.sqrt(len(sims))
    assert abs(sims.mean() - exact_mean) < 3 * se


def test_budget_clt_vs_mc():
    # 用户数很多时，中心极限定理（CLT）近似与蒙特卡洛的 95% 分位数应非常接近（< 1%）
    n, dist, prizes = _example_inputs()
    clt = budget_quantile(n, dist, prizes, q=0.95, method="clt")
    mc = budget_quantile(n, dist, prizes, q=0.95, method="mc", n_sims=20_000, seed=config.SEED)
    assert abs(clt - mc) / mc < 0.01


def test_budget_rejects_unknown_method():
    with pytest.raises(ValueError):
        budget_quantile(1, {1: 1.0}, [("A", 1.0, 0.5)], method="magic")


def test_prize_count_quantile():
    # 1000 抽、大奖概率 0.002 → λ = 2；Poisson(2) 累计：0.135, 0.406, 0.677, 0.857, 0.947, 0.983
    # → 95% 分位 = 5 个；二项分布精确值也是 5；一个大奖都不出的概率 e^-2
    r = prize_count_quantile(1000, 0.002, q=0.95)
    assert r["expected_count"] == pytest.approx(2.0, abs=1e-12)
    assert r["poisson_quantile"] == 5
    assert r["binomial_quantile"] == 5
    assert r["p_zero"] == pytest.approx(math.exp(-2), abs=1e-12)


# ============================== 5. 奖池设计（线性规划） ==============================
DESIGN_VALUES = {"大奖": 100.0, "5U 红包": 5.0, "1U 红包": 1.0, "手续费券": 0.5}


def _design():
    n, dist, _ = _example_inputs()
    return design_pool(0.9, 26_000, 0.40, DESIGN_VALUES, cost_per_draw=0.5,
                       n_users=n, draws_per_user_dist=dist, q=0.95, min_prize_prob=1e-4)


def test_design_pool_constraints():
    n, dist, _ = _example_inputs()
    pool = _design()
    assert pool["scheme"].nunique() == 3
    for scheme, g in pool.groupby("scheme"):
        probs = g["probability"].to_numpy()
        assert probs.sum() == pytest.approx(1.0, abs=1e-9)                     # 概率和为 1
        assert (probs >= -1e-12).all()
        listed = g[g["value_usd"] > 0]
        assert (listed["probability"] >= 1e-4 - 1e-12).all()                   # 公示的奖项不能挂名不发
        ev = float((g["value_usd"] * g["probability"]).sum())
        assert ev == pytest.approx(0.9 * 0.5, abs=1e-9)                        # RTP = 90%
        assert listed["probability"].sum() >= 0.40 - 1e-9                      # 感知中奖率 ≥ 40%
        table = list(zip(g["prize"], g["value_usd"], g["probability"]))
        assert budget_quantile(n, dist, table, q=0.95, method="clt") <= 26_000 + 1e-6  # 95% 分位不超预算


def test_design_pool_schemes_trade_off():
    pool = _design()
    win = pool[pool["value_usd"] > 0].groupby("scheme")["probability"].sum()
    big = pool[pool["prize"] == "大奖"].set_index("scheme")["probability"]
    a, b, c = sorted(win.index)  # 方案名以 A/B/C 开头
    assert win[a] >= win.max() - 1e-9            # A：中奖感最强
    assert big[b] >= big.max() - 1e-12           # B：大奖概率最高
    assert big[c] >= big[b] / 2 - 1e-12          # C：大奖至少保留 B 的一半
    assert win[c] >= win[b] - 1e-9               # C 在此前提下中奖率不低于 B


def test_design_pool_per_prize_floors():
    # 线性规划的最优解落在"顶点"上：不帮助目标的奖项会被压到下限。
    # 业务可以逐个奖项给下限（例如现金红包要保持一定出现率），每个方案都必须遵守。
    n, dist, _ = _example_inputs()
    floors = {"大奖": 1e-4, "5U 红包": 0.01, "1U 红包": 0.05, "手续费券": 1e-4}
    pool = design_pool(0.9, 26_000, 0.40, DESIGN_VALUES, cost_per_draw=0.5,
                       n_users=n, draws_per_user_dist=dist, min_prize_prob=floors)
    for _, row in pool[pool["value_usd"] > 0].iterrows():
        assert row["probability"] >= floors[row["prize"]] - 1e-12
    with pytest.raises(ValueError):  # 漏写某个奖项的下限 → 报错，而不是悄悄当成 0
        design_pool(0.9, 26_000, 0.40, DESIGN_VALUES, cost_per_draw=0.5, n_users=n,
                    draws_per_user_dist=dist, min_prize_prob={"大奖": 1e-4})


FLOORS = {"大奖": 1e-4, "5U 红包": 0.01, "1U 红包": 0.05, "手续费券": 1e-4}


def _scheme_b(budget):
    """方案 B 的奖池表、CLT 95% 分位、大奖概率（带业务下限，与 notebook 的示例一致）。"""
    n, dist, _ = _example_inputs()
    pool = design_pool(0.9, budget, 0.40, DESIGN_VALUES, cost_per_draw=0.5, n_users=n,
                       draws_per_user_dist=dist, min_prize_prob=FLOORS)
    g = pool[pool["scheme"].str.startswith("B")]
    table = list(zip(g["prize"], g["value_usd"], g["probability"]))
    big = float(g.loc[g["prize"] == "大奖", "probability"].iloc[0])
    win = float(g.loc[g["value_usd"] > 0, "probability"].sum())
    return budget_quantile(n, dist, table, q=0.95, method="clt"), big, win


def test_design_pool_budget_constraint_binds():
    # 预算 26,000：B 被"中奖率 ≥ 40%"卡住，预算还有余量（预算约束不起作用）
    p95_loose, big_loose, win_loose = _scheme_b(26_000)
    assert win_loose == pytest.approx(0.40, abs=1e-9)
    assert p95_loose < 26_000 - 1
    # 预算降到 25,900：预算约束开始起作用 → B 的 95% 分位正好等于预算，大奖概率被迫降低。
    # 这能抓住"方差上限 σ²_max 算错"的 bug（无论算松还是算紧，等式都会被破坏）
    p95_tight, big_tight, _ = _scheme_b(25_900)
    assert p95_tight == pytest.approx(25_900, abs=1e-6)
    assert big_tight < big_loose


def test_design_pool_rejects_q_at_or_below_half():
    # q ≤ 0.5 时 z ≤ 0，"均值 + z × 标准差"不再是一个安全预算，公式也会除以 0
    n, dist, _ = _example_inputs()
    for q in (0.5, 0.3, 1.0):
        with pytest.raises(ValueError):
            design_pool(0.9, 26_000, 0.40, DESIGN_VALUES, cost_per_draw=0.5,
                        n_users=n, draws_per_user_dist=dist, q=q)


def test_design_pool_infeasible_budget_raises():
    n, dist, _ = _example_inputs()
    with pytest.raises(ValueError):  # 预算连期望成本都覆盖不了
        design_pool(0.9, 1_000, 0.40, DESIGN_VALUES, cost_per_draw=0.5,
                    n_users=n, draws_per_user_dist=dist)


# ============================== 6. 确定性 ==============================
def test_deterministic():
    args = (0.02, 50, 100.0, [("s", 1.0, 0.2)])
    a = simulate_pity(*args, n_draws=50_000, seed=config.SEED)
    b = simulate_pity(*args, n_draws=50_000, seed=config.SEED)
    np.testing.assert_array_equal(a["cycle_lengths"], b["cycle_lengths"])
    np.testing.assert_array_equal(a["cycle_costs"], b["cycle_costs"])
    np.testing.assert_array_equal(simulate_referral([0.4, 0.3], 2, 1000, seed=config.SEED),
                                  simulate_referral([0.4, 0.3], 2, 1000, seed=config.SEED))
    n, dist, prizes = _example_inputs()
    q1 = budget_quantile(n, dist, prizes, method="mc", n_sims=2_000, seed=config.SEED)
    q2 = budget_quantile(n, dist, prizes, method="mc", n_sims=2_000, seed=config.SEED)
    assert q1 == q2
    # 换一个种子，结果应该不同（证明种子真的起作用）
    c = simulate_pity(*args, n_draws=50_000, seed=config.SEED + 1)
    assert not np.array_equal(a["cycle_lengths"], c["cycle_lengths"])
