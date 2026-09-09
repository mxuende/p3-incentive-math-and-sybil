"""邀请裂变（"邀请好友得奖励"）的期望成本。

背景：
    "每邀请 1 人奖励 1 次抽奖"——被邀请的人自己也会去邀请别人，一层套一层。
    活动预算必须回答：每带来 1 个种子用户，邀请奖励一共要花多少钱？要不要限制奖励层数？

模型：
    第 0 层 = 渠道带来的 1 个种子用户；第 ℓ 层的每个用户平均成功邀请 K_ℓ 人（K 因子）。
    第 ℓ 层的期望人数 = K_0 × K_1 × … × K_{ℓ−1}（每一层都是上一层 × 本层的 K）。
    K 每层相同时就是等比数列：K + K² + … + K^L = K(1 − K^L)/(1 − K)；
    层数不封顶时（L → ∞），K < 1 收敛到 K/(1 − K)，K ≥ 1 则发散（裂变不会自己停下来）。
    期望值只依赖平均数 K，不依赖"每个人邀请人数"的具体分布；
    但抽奖次数的分布需要具体分布——这里假设每人的成功邀请数服从泊松分布 Poisson(K)。
"""
import math

import numpy as np
from scipy.stats import poisson


def k_by_level(conversion_by_level, max_levels):
    """把 K 统一成长度为 max_levels 的列表：传一个数表示每层相同，传列表表示逐层不同。"""
    if isinstance(conversion_by_level, (int, float)):
        ks = [float(conversion_by_level)] * max_levels
    else:
        ks = [float(k) for k in conversion_by_level]
        if len(ks) < max_levels:
            raise ValueError(f"给了 {len(ks)} 层的 K，但 max_levels = {max_levels}")
        ks = ks[:max_levels]
    if any(k < 0 for k in ks):
        raise ValueError("K（每人平均成功邀请数）不能为负")
    return ks


def referral_expected_cost(reward_per_invite, conversion_by_level, max_levels):
    """每个种子用户带来的邀请奖励期望成本。

    参数：
        reward_per_invite: 每成功邀请 1 人发出的奖励（USD，若奖励是抽奖次数，就填每抽期望成本）
        conversion_by_level: K 因子，一个数（每层相同）或列表（第 0 层、第 1 层……）
        max_levels: 奖励的层数上限（只给前几层的邀请发奖励）

    返回 dict：
        expected_invites_by_level  每层的期望成功邀请数（= 该层期望新用户数）
        expected_total_invites     合计
        expected_cost              合计 × 每次奖励
        infinite_levels_invites    如果不限层数（更深的层沿用最后一层的 K），合计会是多少
        infinite_levels_cost       对应的成本
    """
    ks = k_by_level(conversion_by_level, max_levels)
    invites_by_level = []
    users = 1.0  # 第 0 层：1 个种子用户
    for k in ks:
        users *= k  # 下一层的期望人数 = 本层人数 × K
        invites_by_level.append(users)
    total = sum(invites_by_level)

    # 不封顶时，第 L 层之后是公比为 K_last 的等比数列：users × (K + K² + …) = users × K/(1 − K)
    k_last = ks[-1] if ks else 0.0
    if k_last >= 1:
        infinite_total = math.inf  # K ≥ 1：平均每人至少再带来 1 人，裂变不会自己停下来
    else:
        infinite_total = total + users * k_last / (1 - k_last)

    return {
        "expected_invites_by_level": invites_by_level,
        "expected_total_invites": total,
        "expected_cost": reward_per_invite * total,
        "infinite_levels_invites": infinite_total,
        "infinite_levels_cost": reward_per_invite * infinite_total,
    }


def draws_per_user_dist(conversion_by_level, max_levels, max_invites=20):
    """每个参与用户能拿到的抽奖次数分布：1 次（首充）+ 成功邀请的人数（每人 1 次）。

    做法：
        1. 算出每层的期望人数（种子 1 人，下一层 × K），换算成"随便抽一个参与者，他在第几层"的权重；
        2. 第 ℓ 层（ℓ < max_levels）的人，成功邀请数 ~ Poisson(K_ℓ)；
           最后一层的人再邀请也不发奖励了，所以只有 1 次；
        3. 按权重把各层的分布混合起来。
    max_invites 以上的极小尾部概率并入最后一格，保证概率和为 1。

    返回 {抽奖次数: 概率}，可以直接传给 budget_quantile。
    """
    ks = k_by_level(conversion_by_level, max_levels)
    level_sizes = [1.0]
    for k in ks:
        level_sizes.append(level_sizes[-1] * k)
    total_users = sum(level_sizes)

    probs = np.zeros(max_invites + 2)  # 下标 = 抽奖次数（1 … max_invites+1），下标 0 不用
    invites = np.arange(max_invites + 1)
    for level, size in enumerate(level_sizes):
        weight = size / total_users
        if level < len(ks):
            pmf = poisson.pmf(invites, ks[level])
            pmf[-1] += poisson.sf(max_invites, ks[level])  # 尾部并入最后一格
            probs[1 + invites] += weight * pmf
        else:
            probs[1] += weight  # 最后一层：只有首充送的 1 次
    return {int(d): float(probs[d]) for d in range(1, len(probs))}
