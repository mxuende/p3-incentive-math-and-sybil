"""保底机制（"连续 N 抽没出大奖，第 N 抽必出"）的精确计算。

背景：
    奖池公示"大奖概率 0.1%"，再加一句"500 抽保底"，看起来只是让用户安心，
    但它会把【实际】大奖率和每抽成本推高——推高多少？只靠模拟只能给近似值，
    这里用马尔可夫链 / 递推给出【精确解】，再用蒙特卡洛（monte_carlo.py）交叉验证。

核心思路（马尔可夫链）：
    状态 = "距离上一次大奖，这是第几抽"（k = 1, 2, ..., N）。
    h_k = 第 k 抽抽中大奖的概率（"风险率"）：
        普通抽：h_k = p；软保底区间：h_k = p + 每抽加成；第 N 抽：h_N = 1（硬保底）。
    S_k = 连续 k 抽都没中大奖的概率 = (1−h_1)(1−h_2)…(1−h_k)
    P(T = k) = S_{k−1} × h_k          （前 k−1 抽没中，第 k 抽中）
    E[T] = Σ k × P(T = k)             （平均多少抽出一次大奖）
    实际每抽大奖率 = 1 / E[T]         （更新过程：长期看，每个"周期"平均 E[T] 抽、出 1 个大奖）
硬保底的一个关键推论：T ≤ N ⇒ E[T] ≤ N ⇒ 实际大奖率 ≥ 1/N，无论公示的基础概率多低。

其他奖项怎么发：
    一抽没出大奖时，其他奖项按"基础奖池里、未中大奖条件下"的概率发放，即 q_j / (1 − p)。
    所以长期平均每抽成本 = 实际大奖率 × 大奖价值 + (1 − 实际大奖率) × E[其他奖品 | 没中大奖]。
"""
import numpy as np
import pandas as pd

from src.incentive_math.lottery import validate_prizes

# 没有硬保底时，抽数分布理论上无限长；当"一直没中"的概率 < 1e-12 时停止（剩下的概率可以忽略）
TAIL_TOLERANCE = 1e-12


def big_prob_at_draw(k, p, pity_n=None, soft_start=None, soft_step=0.0):
    """距离上一次大奖的第 k 抽（k 从 1 开始数）抽中大奖的概率 h_k。"""
    if pity_n is not None and k >= pity_n:
        return 1.0  # 硬保底：第 N 抽必出
    if soft_start is not None and k >= soft_start:
        # 软保底：从第 soft_start 抽开始，每多一抽，大奖概率多 soft_step，最多到 100%
        return min(1.0, p + soft_step * (k - soft_start + 1))
    return p


def _validate(p, pity_n, big_value, other_prizes, soft_start, soft_step):
    # 大奖和其他奖项放在一起检查：概率都在 [0,1]、加起来 ≤ 1、价值不为负
    validate_prizes([("大奖", big_value, p)] + list(other_prizes))
    if pity_n is not None and pity_n < 1:
        raise ValueError("保底抽数 pity_n 至少为 1（或用 None 表示没有保底）")
    if soft_step < 0:
        raise ValueError("软保底每抽加成 soft_step 不能为负")
    has_ramp = soft_start is not None and soft_step > 0
    if pity_n is None and not has_ramp and p <= 0:
        raise ValueError("大奖概率为 0 又没有保底：永远抽不到大奖，期望抽数是无穷大")


def pity_exact(p, pity_n, big_value, other_prizes, soft_start=None, soft_step=0.0):
    """带保底时的精确结果。

    参数：
        p: 大奖的基础概率（公示概率）
        pity_n: 硬保底抽数 N（第 N 抽必出）；None 表示没有保底
        big_value: 大奖价值（USD）
        other_prizes: 其他奖项 [(名称, 价值USD, 基础概率), ...]
        soft_start, soft_step: 可选的软保底（从第 soft_start 抽开始每抽概率 +soft_step）

    返回 dict：
        effective_big_rate     实际每抽大奖率 = 1 / E[T]
        expected_draws_to_big  抽到大奖平均需要的抽数 E[T]
        expected_cost_per_draw 长期平均每抽成本（USD）
        p_pity_triggered       大奖靠硬保底送出的比例 P(T = N)
        draws_distribution     DataFrame[draws, pmf, cdf]：第几抽出大奖的概率分布
    """
    _validate(p, pity_n, big_value, other_prizes, soft_start, soft_step)

    # 递推：survival = 到目前为止一直没中大奖的概率 S_{k−1}
    pmf = []
    survival = 1.0
    k = 0
    while survival >= TAIL_TOLERANCE:
        k += 1
        h = big_prob_at_draw(k, p, pity_n, soft_start, soft_step)
        pmf.append(survival * h)   # P(T = k) = S_{k−1} × h_k
        survival *= 1 - h          # S_k = S_{k−1} × (1 − h_k)；硬保底那一抽之后变成 0，循环结束

    pmf = np.array(pmf)
    draws = np.arange(1, len(pmf) + 1)
    expected_draws = float((draws * pmf).sum())
    big_rate = 1.0 / expected_draws

    # 没中大奖的那些抽里，其他奖品的期望价值：E[其他 | 没中大奖] = Σ q_j v_j / (1 − p)
    other_ev = sum(value * prob for _, value, prob in other_prizes)
    other_ev_given_no_big = other_ev / (1 - p) if p < 1 else 0.0
    cost_per_draw = big_rate * big_value + (1 - big_rate) * other_ev_given_no_big

    # 循环可能在第 N 抽之前就因为尾部概率可忽略而结束（N 极大时），此时保底几乎不会触发
    p_pity = float(pmf[pity_n - 1]) if pity_n is not None and pity_n <= len(pmf) else 0.0

    return {
        "effective_big_rate": big_rate,
        "expected_draws_to_big": expected_draws,
        "expected_cost_per_draw": cost_per_draw,
        "p_pity_triggered": p_pity,
        "draws_distribution": pd.DataFrame({"draws": draws, "pmf": pmf, "cdf": np.cumsum(pmf)}),
    }
