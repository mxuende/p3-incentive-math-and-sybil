"""方法①：规则打分——每条规则命中加分，总分达到拦截线就拦截。

背景：
    规则是风控的第一道防线：上线快、每一次拦截都能说清"为什么"（客服、申诉、合规审计都需要）。
    缺点是规则写死了，羊毛党摸清门槛后很容易绕过（例如充 10.6 USD 而不是 10.0）。

规则分两类，对应两类互相独立的证据：
    关联（和别人共用了资源）：设备、网段批量注册、资金分发、归集、低质量邀请；
    行为（不像真人）：脚本节奏、卡门槛充值、只领奖不用产品、充值后很快全部提走。
    单条行为规则在真实用户里也会出现（有人就是手快、就是只充 10 USD、就是充完又提走），所以只给 1–2 分；
    强关联证据（同设备、同归集地址）给 3 分。

分值的两条线（分层处置，见 pipeline.py）：
    ≥ 4 分 = 拦截线：至少两条证据互相印证，才自动拦截；
    ≥ 2 分 = 复核线：有一条中等证据，送人工复核（不自动拦截）。

"提现跑路"（deposit_and_run）为什么放在"行为"类、只给 2 分：
    它看的是这个账号怎么处理自己的钱，不涉及和别人共用资源，所以是行为证据；
    真实用户里也有约 1% 充完一周内又提走，单独一条不够拦截，但足够送复核。
    它是自查复盘后补充的规则（第一版漏掉了这个信号），见 docs/simulation_assumptions.md §6。

每条规则的条件直接写成 pandas 表达式（expr），notebook 里打印出来就是规则说明书，代码和文档不会对不上。
阈值都是按业务常识定的，不是拿标准答案调出来的。
"""
import pandas as pd

import config
from src.sybil.graph import MAX_ENTITY_DEGREE

RULE_FLAG_THRESHOLD = 4
_MIN = config.TASK_MIN_DEPOSIT_USD

RULES = [
    {"name": "shared_device", "family": "关联", "points": 3, "expr": "device_degree >= 3",
     "why": "一台设备 ≥ 3 个账号：家庭共用平板一般是 2 个，3 个以上多为群控/模拟器"},
    {"name": "ip24_reg_burst", "family": "关联", "points": 2, "expr": "reg_burst_ip24 >= 5",
     "why": "同一 /24 网段 30 分钟内注册 ≥ 5 个：代理/机房 IP 批量注册"},
    {"name": "fund_fanout", "family": "关联", "points": 2,
     "expr": f"fund_src_degree >= 5 and fund_src_degree <= {MAX_ENTITY_DEGREE}",
     "why": f"资金来源给 5–{MAX_ENTITY_DEGREE} 个账号打过钱：分发 gas；更多的是交易所热钱包，排除"},
    {"name": "payout_fanin", "family": "关联", "points": 3, "expr": "payout_degree >= 5",
     "why": "提现地址收过 ≥ 5 个账号的钱：归集"},
    {"name": "low_quality_invites", "family": "关联", "points": 3,
     "expr": "(n_invitees >= 10 and invitee_retention < 0.2) or "
             "(inviter_n_invitees >= 10 and inviter_invitee_retention < 0.2)",
     "why": "邀请 ≥ 10 人但 24 小时后回来的不到 20%：刷邀请（真 KOL 的粉丝会留下来）"},
    {"name": "scripted_timing", "family": "行为", "points": 2, "expr": "reg_to_deposit_s < 300 and task_to_draw_s < 30",
     "why": "注册 5 分钟内首充、且完成任务 30 秒内抽奖：脚本节奏"},
    {"name": "min_deposit", "family": "行为", "points": 1, "expr": f"deposit_usd >= {_MIN} and deposit_usd < {_MIN + 0.5}",
     "why": "首充卡在门槛 10.0–10.5 USD"},
    {"name": "reward_only", "family": "行为", "points": 1, "expr": "n_organic == 0",
     "why": "除了领奖没有任何自然行为"},
    {"name": "deposit_and_run", "family": "行为", "points": 2, "expr": "cashout_ratio_7d >= 0.9",
     "why": "首充后 7 天内提走 ≥ 90%：充值只为领奖，领完就走（自己出本金的批量账号要在复核窗口内提现才算赚到；推迟提现会拖慢资金周转）"},
]


def score_rules(features, rules=RULES, threshold=RULE_FLAG_THRESHOLD):
    """对特征表逐条套用规则。返回：每条规则是否命中（hit_<name>）、两类得分、总分、是否拦截。"""
    out = pd.DataFrame(index=features.index)
    for rule in rules:
        # 条件里有缺失值（如没充值的人没有首充金额）时比较结果为 False，即"不命中"
        out[f"hit_{rule['name']}"] = features.eval(rule["expr"]).fillna(False).astype(bool)
    for family, column in [("关联", "relation_points"), ("行为", "behaviour_points")]:
        out[column] = sum(out[f"hit_{r['name']}"].astype(int) * r["points"] for r in rules if r["family"] == family)
    out["score"] = out["relation_points"] + out["behaviour_points"]
    out["flag"] = out["score"] >= threshold
    return out
