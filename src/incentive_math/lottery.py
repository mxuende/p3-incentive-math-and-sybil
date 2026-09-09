"""单次抽奖（抽奖/盲盒）的期望成本、返奖率、波动。

背景：
    运营给出一张奖池表（奖项、价值、概率），老板最关心三件事：
    1. 平均每抽要花多少钱？（期望成本 EV）
    2. 用户每付出 1 元能拿回多少？（返奖率 RTP，只有"用户付出了价值"时才有定义）
    3. 成本波动有多大、用户觉得自己"中奖"的概率是多少？（标准差、感知中奖率）
    Excel 计算器（交付物部分）的公式必须和这里的结果一致（误差 < 1e-9）。

两种口径（一定要说清楚）：
    (a) 付费/积分兑换抽奖：RTP = 每抽期望奖励价值 ÷ 每抽用户付出的价值（cost_per_draw）。
    (b) 免费赠送的抽奖：用户没有付出，RTP 无定义（返回 NaN），改看"每抽/每用户期望成本"。
"""
import math

# 浮点数相加会有极小误差（例如 0.1+0.2 = 0.30000000000000004），校验概率和时留一点余量
PROB_TOLERANCE = 1e-9


def validate_prizes(prizes):
    """检查奖池表是否合法；不合法就直接报错，避免算出看似正常的错误数字。

    prizes: [(名称, 价值USD, 概率), ...]；概率之和可以 < 1，剩下的部分视为"谢谢参与"（价值 0）。
    """
    total = 0.0
    for name, value, prob in prizes:
        if not 0 <= prob <= 1:
            raise ValueError(f"奖项「{name}」的概率 {prob} 不在 [0, 1] 之间")
        if value < 0:
            raise ValueError(f"奖项「{name}」的价值 {value} 不能为负")
        total += prob
    if total > 1 + PROB_TOLERANCE:
        raise ValueError(f"所有奖项的概率之和 {total:.6f} 超过了 1")


def lottery_stats(prizes, cost_per_draw):
    """计算一次抽奖的关键数字。

    参数：
        prizes: [(名称, 价值USD, 概率), ...]，概率之和 ≤ 1，剩余概率 = 未中奖。
        cost_per_draw: 用户每抽付出的价值（USD）；免费抽奖填 0。

    返回 dict：
        ev_cost       每抽期望成本 E[X] = Σ 概率 × 价值（平台角度是成本，用户角度是期望奖励）
        rtp           返奖率 = ev_cost / cost_per_draw；免费抽奖为 NaN
        platform_margin 平台毛利率 = 1 − RTP（每投入 1 单位积分平台留下的比例）；免费抽奖为 NaN
        variance, sd  每抽奖励的方差、标准差：Var = E[X²] − (E[X])²
        p_any_win     抽到任何"有价值"奖品的概率（用户感知的中奖率）
        contributions 各奖项对期望成本的贡献 {名称: 概率 × 价值}
    """
    validate_prizes(prizes)
    if cost_per_draw < 0:
        raise ValueError("cost_per_draw 不能为负")

    # 期望 = 每个结果的"价值 × 概率"加起来；未中奖的价值是 0，不影响求和
    contributions = {name: value * prob for name, value, prob in prizes}
    ev = sum(contributions.values())

    # 方差用"平方的期望 − 期望的平方"，比逐项算 (x − μ)² 更好写，也更容易手算核对
    ev_square = sum(value**2 * prob for _, value, prob in prizes)
    variance = max(ev_square - ev**2, 0.0)  # 防止浮点误差出现 −1e-18 这样的负数

    # 价值为 0 的奖项（比如显式写出的"谢谢参与"）不算中奖
    p_any_win = sum(prob for _, value, prob in prizes if value > 0)

    rtp = ev / cost_per_draw if cost_per_draw > 0 else math.nan
    return {
        "ev_cost": ev,
        "rtp": rtp,
        "platform_margin": 1 - rtp,   # NaN 减去 1 仍是 NaN，免费口径自然无定义
        "variance": variance,
        "sd": math.sqrt(variance),
        "p_any_win": p_any_win,
        "contributions": contributions,
    }
