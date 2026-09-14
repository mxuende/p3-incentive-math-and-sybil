"""蒙特卡洛模拟：按活动规则"真的抽一遍"，用来独立验证精确公式。

背景：
    精确公式算得快，但推导一旦有错，数字就全错。最常见的追问是："你怎么知道你算对了？"
    回答：用完全不同的方法（随机模拟）再算一遍，两者的差距在 3 个标准误以内，才算通过。

三个模拟器：
    simulate_pity            逐抽模拟保底规则（与 pity.py 的递推互相验证）
    simulate_referral        逐层模拟邀请裂变（与 referral.py 的等比数列互相验证）
    simulate_campaign_costs  模拟整场活动的总成本（与 budget_risk.py 的中心极限定理近似互相验证）
所有模拟器都接收 seed：同一个种子 → 结果完全相同，方便复现。
"""
import bisect

import numpy as np

from config import SEED
from src.incentive_math.referral import k_by_level


def simulate_pity(p, pity_n, big_value, other_prizes, n_draws, seed=SEED,
                  soft_start=None, soft_step=0.0):
    """一个用户连续抽 n_draws 次，逐抽执行保底规则。

    返回 dict：
        cycle_lengths  每个完整"周期"（从上一次大奖之后到这一次大奖）用了几抽
        cycle_costs    每个完整周期发出的奖品总价值
        big_rate       大奖次数 / 总抽数
        cost_per_draw  总成本 / 总抽数
    周期之间相互独立、同分布，所以可以用"样本标准差 / √周期数"算标准误。
    """
    rng = np.random.default_rng(seed)
    # 一次性生成所有随机数；.tolist() 转成 Python 列表，循环里逐个读取比 numpy 数组快
    u_big = rng.random(n_draws).tolist()
    u_other = rng.random(n_draws).tolist()

    # 没中大奖时，其他奖项按条件概率 q_j/(1−p) 发放；把它们累加成"抽奖刻度"
    edges, values = [], []
    acc = 0.0
    for _, value, prob in other_prizes:
        acc += prob / (1 - p)
        edges.append(acc)
        values.append(value)

    since_last, cycle_cost, total_cost, n_big = 0, 0.0, 0.0, 0
    lengths, costs = [], []
    for i in range(n_draws):
        since_last += 1
        # 故意不调用 pity.py 里的函数：模拟要按活动规则"自己再写一遍"，才算独立验证
        if pity_n is not None and since_last >= pity_n:
            prob_big = 1.0
        elif soft_start is not None and since_last >= soft_start:
            prob_big = min(1.0, p + soft_step * (since_last - soft_start + 1))
        else:
            prob_big = p

        is_big = u_big[i] < prob_big
        if is_big:
            value = big_value
        else:
            j = bisect.bisect_right(edges, u_other[i])  # 指针落在第几格；超过所有刻度 = 谢谢参与
            value = values[j] if j < len(values) else 0.0
        cycle_cost += value
        total_cost += value

        if is_big:  # 一个周期结束：记录下来，计数器归零
            n_big += 1
            lengths.append(since_last)
            costs.append(cycle_cost)
            since_last, cycle_cost = 0, 0.0

    return {
        "cycle_lengths": np.array(lengths),
        "cycle_costs": np.array(costs),
        "big_rate": n_big / n_draws,
        "cost_per_draw": total_cost / n_draws,
    }


def simulate_referral(conversion_by_level, max_levels, n_seeds, seed=SEED):
    """模拟 n_seeds 个种子用户各自的裂变树，返回每个种子带来的成功邀请总数（数组）。

    假设每个人的成功邀请数 ~ Poisson(K)。
    技巧：一层里 n 个人各自 Poisson(K) 的总和 ~ Poisson(n × K)，所以不用逐人模拟。
    """
    rng = np.random.default_rng(seed)
    ks = k_by_level(conversion_by_level, max_levels)
    users = np.ones(n_seeds, dtype=np.int64)   # 每棵树当前这一层的人数（第 0 层 = 种子本人）
    total = np.zeros(n_seeds, dtype=np.int64)
    for k in ks:
        users = rng.poisson(k * users)         # 下一层的人数
        total += users
    return total


def simulate_campaign_costs(n_users, draws_per_user_dist, prize_table, n_sims, seed=SEED):
    """模拟 n_sims 次整场活动，返回每次活动的总成本（数组，USD）。

    每次模拟分两步（都是精确抽样，没有用正态近似）：
        1. n_users 个用户里，拿到 1 次 / 2 次 / … 抽奖的各有多少人 → 多项分布 → 总抽奖次数 D；
        2. D 次抽奖里，每种奖项各开出多少个 → 多项分布 → 总成本 = Σ 个数 × 价值。
    """
    rng = np.random.default_rng(seed)
    draw_counts = np.array(list(draws_per_user_dist.keys()), dtype=np.int64)
    draw_probs = np.array(list(draws_per_user_dist.values()), dtype=float)
    draw_probs = draw_probs / draw_probs.sum()  # 消除浮点误差，保证和严格为 1

    values = np.array([value for _, value, _ in prize_table] + [0.0])  # 最后一格 = 谢谢参与
    probs = np.array([prob for _, _, prob in prize_table], dtype=float)
    probs = np.append(probs, max(0.0, 1.0 - probs.sum()))
    probs = probs / probs.sum()

    users_by_count = rng.multinomial(n_users, draw_probs, size=n_sims)  # 形状 (n_sims, 次数种类)
    total_draws = users_by_count @ draw_counts                          # 每次活动的总抽数
    prize_counts = rng.multinomial(total_draws, probs)                  # 形状 (n_sims, 奖项数+1)
    return prize_counts @ values
