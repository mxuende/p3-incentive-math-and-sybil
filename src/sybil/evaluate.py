"""评估：用标准答案（gt.labels）算每种方法的 precision / recall / F1、误杀率和"节省的预算"。

背景：
    风控方案上线前，业务方会问三个问题：
      1. 拦下来的人里，有多少真是羊毛党？（precision，精确率——拦错了要赔笑脸、走申诉）
      2. 羊毛党里，有多少被拦下了？（recall，召回率——漏掉的就是被薅走的钱）
      3. 拦截能省多少钱？误杀了多少真实用户？
    第 3 个问题按激励数学部分示例活动的规则换算：每次抽奖的期望成本 = 0.45 USD（lottery_stats 的 EV），
    拦截一个账号 = 它自己的抽奖作废 + 它作为被邀请人给邀请人带来的抽奖也作废。

口径（常见坑，必须写清楚）：
    - 只把"拦下的真羊毛党"作废的抽奖算作节省；拦错的真实用户的抽奖单独记为"误扣金额"，不算节省。
    - 用"期望成本"而不是实际抽中的金额：实际金额受 100 USD 大奖的运气影响很大，期望成本才是可比的口径。
    - 处置方案（拦截 + 复核）的"复核后节省"假设复核结论正确：复核队列里的羊毛号被拦、真实用户放行。
      这是上限，真实复核会有漏判；复核的代价体现在队列人数上，不换算成钱。
"""
import numpy as np
import pandas as pd

METHOD_ORDER = ["rules", "graph", "isolation_forest", "combined"]


def classification_metrics(y_true, y_pred):
    """手写的二分类指标（与 sklearn 的 zero_division=0 口径一致）：分母为 0 时记 0，不报错。"""
    y_true = np.asarray(y_true).astype(bool)
    y_pred = np.asarray(y_pred).astype(bool)
    tp = int((y_true & y_pred).sum())    # 拦对了
    fp = int((~y_true & y_pred).sum())   # 拦错了（误杀真实用户）
    fn = int((y_true & ~y_pred).sum())   # 漏掉了
    tn = int((~y_true & ~y_pred).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "tp": tp, "fp": fp, "fn": fn, "tn": tn}


def budget_saved(entitlements, blocked_ids, is_sybil, ev_per_draw):
    """拦截后少发的抽奖 → 换算成 USD。

    参数：
        entitlements: draw_entitlements() 的结果（一行 = 一次抽奖资格）
        blocked_ids: 被拦截的账号 id
        is_sybil: Series，index = account_id，值 = 是否羊毛党（标准答案）
        ev_per_draw: 每次抽奖的期望成本（激励数学部分：0.45 USD）
    规则：一次抽奖作废 ⇔ 拿奖的人被拦，或者"触发奖励的被邀请人"被拦（被邀请人违规，邀请奖励不发）。
    """
    blocked = set(pd.Series(list(blocked_ids), dtype="int64").tolist())
    voided = entitlements["recipient_id"].isin(blocked) | entitlements["trigger_id"].isin(blocked)
    recipient_is_sybil = entitlements["recipient_id"].map(is_sybil).astype(bool)
    return {
        "sybil_reward_usd": float(recipient_is_sybil.sum() * ev_per_draw),          # 不拦截时羊毛党能拿走的
        "budget_saved_usd": float((voided & recipient_is_sybil).sum() * ev_per_draw),
        "wrongly_withheld_usd": float((voided & ~recipient_is_sybil).sum() * ev_per_draw),
    }


def evaluate_methods(flags, labels, entitlements, ev_per_draw):
    """每种方法一行：precision, recall, f1, budget_saved_usd（交付物部分依赖这前 5 列），后面是误杀分析的辅助列。

    flags: DataFrame，index = account_id，每列是一种方法的拦截结果（True = 拦截）。
    """
    lab = labels.set_index("account_id").reindex(flags.index)
    is_sybil = lab["is_sybil"].astype(bool)
    legit = ~is_sybil
    hard = lab["is_hard_negative"].astype(bool)
    rows = []
    for method in [m for m in METHOD_ORDER if m in flags.columns]:
        pred = flags[method].astype(bool)
        m = classification_metrics(is_sybil, pred)
        money = budget_saved(entitlements, pred[pred].index, is_sybil, ev_per_draw)
        rows.append({
            "method": method,
            "precision": m["precision"], "recall": m["recall"], "f1": m["f1"],
            "budget_saved_usd": money["budget_saved_usd"],
            "n_flagged": int(pred.sum()), "tp": m["tp"], "fp": m["fp"], "fn": m["fn"],
            "legit_fpr": float(pred[legit].mean()),               # 所有真实用户里被误杀的比例
            "hard_negative_fpr": float(pred[hard].mean()),        # 共用 Wi-Fi 的困难样本里被误杀的比例
            "budget_saved_pct": money["budget_saved_usd"] / money["sybil_reward_usd"],
            "wrongly_withheld_usd": money["wrongly_withheld_usd"],
        })
    return pd.DataFrame(rows)


def recall_by_group(flags, labels, segments):
    """按团伙（标准答案的 ring_id）统计每种方法的召回率——用来做"哪些团伙漏了、为什么"的误差分析。"""
    seg = segments.set_index("account_id")
    lab = labels.set_index("account_id")
    sybil = lab.index[lab["is_sybil"].astype(bool)]
    table = flags.loc[sybil].astype(float)
    table["ring_id"] = lab.loc[sybil, "ring_id"]
    table["modus_operandi"] = seg.loc[sybil, "segment"]
    out = table.groupby(["ring_id", "modus_operandi"]).agg(
        n_accounts=(flags.columns[0], "size"), **{f"recall_{m}": (m, "mean") for m in flags.columns})
    return out.reset_index()


def false_positives_by_segment(flags, labels, segments):
    """真实用户按人群（普通 / KOL 粉丝 / 家庭 / 宿舍）统计误杀率——看误杀集中在哪类人身上。"""
    lab = labels.set_index("account_id")
    legit = lab.index[~lab["is_sybil"].astype(bool)]
    table = flags.loc[legit].astype(float)
    table["segment"] = segments.set_index("account_id").loc[legit, "segment"]
    out = table.groupby("segment").agg(
        n_accounts=(flags.columns[0], "size"), **{f"fpr_{m}": (m, "mean") for m in flags.columns})
    return out.reset_index()


def evaluate_policy(block, review, labels, entitlements, ev_per_draw, review_capacity):
    """评估一个处置方案：block = 自动拦截名单，review = 人工复核队列（都是以 account_id 为 index 的布尔 Series）。

    review_capacity：复核人力上限（账号数）；队列超过它，方案就落不了地。
    """
    lab = labels.set_index("account_id").reindex(block.index)
    is_sybil = lab["is_sybil"].astype(bool)
    block, review = block.astype(bool), review.astype(bool)
    money = budget_saved(entitlements, block[block].index, is_sybil, ev_per_draw)
    after = block | (review & is_sybil)  # 假设复核结论正确：队列里的羊毛号也被拦，真实用户放行
    money_after = budget_saved(entitlements, after[after].index, is_sybil, ev_per_draw)
    return {
        "n_blocked": int(block.sum()), "blocked_legit": int((block & ~is_sybil).sum()),
        "n_review": int(review.sum()), "n_sybil_in_review": int((review & is_sybil).sum()),
        "review_sybil_share": float((review & is_sybil).sum() / max(int(review.sum()), 1)),
        "review_capacity": int(review_capacity), "within_capacity": bool(review.sum() <= review_capacity),
        "block_recall": float((block & is_sybil).sum() / is_sybil.sum()),
        "block_plus_review_recall": float(((block | review) & is_sybil).sum() / is_sybil.sum()),
        "hard_negative_blocked": int((block & lab["is_hard_negative"].astype(bool)).sum()),
        "budget_saved_usd": money["budget_saved_usd"],
        "wrongly_withheld_usd": money["wrongly_withheld_usd"],
        "budget_saved_after_review_usd": money_after["budget_saved_usd"],
    }
