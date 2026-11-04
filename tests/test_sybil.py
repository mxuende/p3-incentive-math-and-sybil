"""羊毛党识别的测试。

原则：小例子的期望值都是手算的字面数字（注释写推导），不用被测代码自己算期望值；
评估指标与 sklearn 对照；完整数据上只检查约定的质量门槛（图谱 F1 ≥ 0.8、困难样本误杀率有统计）。
"""
import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import precision_recall_fscore_support

import config
from src.campaign_sim.rewards import draw_entitlements
from src.sybil.evaluate import budget_saved, classification_metrics, evaluate_methods, evaluate_policy
from src.sybil.features import build_features, cashout_ratios
from src.sybil.graph import UnionFind, component_labels, detect_rings
from src.sybil.pipeline import REVIEW_CAPACITY_SHARE, REVIEW_MIN_SCORE, run_detection
from src.sybil.rules import score_rules

T0 = pd.Timestamp("2026-11-01 00:00:00")


def _t(minutes):
    return T0 + pd.Timedelta(minutes=minutes)


# ============================== 1. 并查集 + 关联图谱 ==============================
def test_union_find_components():
    edges = [(0, 1), (1, 2), (3, 4), (2, 0)]  # (2, 0) 时两点已经连通：重复合并不能出错
    uf = UnionFind(7)
    for a, b in edges:
        uf.union(a, b)
    assert uf.find(0) == uf.find(2) and uf.find(3) == uf.find(4)
    assert uf.find(0) != uf.find(3)
    # 每个节点标成"所在连通分量里编号最小的节点"：{0,1,2} {3,4} {5} {6}
    assert component_labels(7, edges) == [0, 0, 0, 3, 3, 5, 6]


def test_union_find_long_chain():
    # 10 万个点连成一条链：find 必须是循环而不是递归，否则会超过 Python 的递归深度
    n = 100_000
    labels = component_labels(n, [(i, i + 1) for i in range(n - 1)])
    assert set(labels) == {0}


def _tiny_graph_tables():
    accounts = pd.DataFrame({
        "account_id": list(range(1, 11)),
        # 1、2 共用设备（强关系，权重 1.0）
        "device_fp": ["d1", "d1", "d3", "d4", "d5", "d6", "d7", "d8", "d9", "d10"],
        # 3、4 只共用 /24 网段（弱关系 0.5，不够阈值）；5、6 也共用网段……
        "ip_prefix24": ["p1", "p2", "p3", "p3", "p5", "p5", "p7", "p8", "p9", "p10"],
        # ……并且 6 是 5 邀请的（弱关系 0.5）→ 5、6 合计 1.0，达到阈值
        "inviter_id": pd.array([None, None, None, None, None, 5, None, None, None, None], dtype="Int64"),
    })
    # 同一个地址给 7–10 打过钱：4 个账号
    funding = pd.DataFrame({"from_address": ["hub"] * 4, "to_account_id": [7, 8, 9, 10]})
    withdrawals = pd.DataFrame({"account_id": pd.Series([], dtype="int64"), "to_address": pd.Series([], dtype=str)})
    return accounts, funding, withdrawals


def _flagged_groups(result):
    flagged = result[result["flag"]]
    return {frozenset(g["account_id"]) for _, g in flagged.groupby("component_id")}


def test_graph_threshold_and_supernodes():
    accounts, funding, withdrawals = _tiny_graph_tables()
    # max_degree=3：给 4 个账号打钱的地址被当成"超级节点"（交易所热钱包）忽略
    result = detect_rings(accounts, funding, withdrawals, threshold=1.0, min_size=2, max_degree=3)
    assert _flagged_groups(result) == {frozenset({1, 2}), frozenset({5, 6})}
    # 放宽超级节点上限后，7–10 因为同一资金来源被连成一个团伙
    result = detect_rings(accounts, funding, withdrawals, threshold=1.0, min_size=2, max_degree=10)
    assert _flagged_groups(result) == {frozenset({1, 2}), frozenset({5, 6}), frozenset({7, 8, 9, 10})}
    # 阈值降到 0.5：只共用网段的 3、4 也被连上
    result = detect_rings(accounts, funding, withdrawals, threshold=0.5, min_size=2, max_degree=3)
    assert frozenset({3, 4}) in _flagged_groups(result)
    # 最小团伙规模 3：两两成对的都不算团伙
    result = detect_rings(accounts, funding, withdrawals, threshold=1.0, min_size=3, max_degree=3)
    assert not result["flag"].any()


# ============================== 2. 特征 + 规则打分 ==============================
def test_features_hand_example():
    accounts = pd.DataFrame({
        "account_id": [1, 2, 3, 4, 5],
        "register_ts": [_t(0), _t(10), _t(35), _t(120), _t(5)],
        "device_fp": ["d1", "d1", "d3", "d4", "d5"],
        "ip": ["1.1.1.1", "1.1.1.2", "1.1.1.3", "1.1.1.4", "2.2.2.2"],
        "ip_prefix24": ["1.1.1.0/24"] * 4 + ["2.2.2.0/24"],
        "inviter_id": pd.array([None, 1, 1, None, None], dtype="Int64"),
    })
    funding = pd.DataFrame({
        "from_address": ["X", "X", "X", "Y", "Z"],
        "to_account_id": [1, 2, 3, 4, 5],
        "ts": [_t(2), _t(11.5), _t(95), _t(130), _t(65)],
        "amount_usd": [10.2, 10.3, 50.0, 5.0, 20.0],
    })
    withdrawals = pd.DataFrame({
        "account_id": [1, 2, 4], "ts": [_t(3000), _t(3000), _t(4000)],
        "to_address": ["C", "C", "E"], "amount_usd": [10.0, 10.0, 4.0],
    })
    rows = [
        (1, _t(0), "register"), (1, _t(3), "task_complete"), (1, _t(3) + pd.Timedelta(seconds=4), "draw"),
        (1, _t(3000), "view_market"),                                     # 2 天后又回来了
        (2, _t(10), "register"), (2, _t(12), "task_complete"), (2, _t(12) + pd.Timedelta(seconds=10), "draw"),
        (3, _t(35), "register"), (3, _t(96), "task_complete"), (3, _t(100), "draw"), (3, _t(110), "swap"),
        (4, _t(120), "register"), (4, _t(125), "view_market"), (4, _t(140), "swap"),
        (5, _t(5), "register"), (5, _t(66), "task_complete"), (5, _t(70), "draw"),
    ]
    activity = pd.DataFrame(rows, columns=["account_id", "ts", "action"])
    activity["reward_usd"] = 0.0
    f = build_features(accounts, activity, funding, withdrawals)

    assert list(f.index) == [1, 2, 3, 4, 5]
    assert list(f["device_degree"]) == [2, 2, 1, 1, 1]
    # 同网段 ±30 分钟内注册的人数（含自己）：1 看到 {1,2}；2 看到 {1,2,3}；3 看到 {2,3}；4、5 只有自己
    assert list(f["reg_burst_ip24"]) == [2, 3, 2, 1, 1]
    assert list(f["fund_src_degree"]) == [3, 3, 3, 1, 1]
    assert list(f["payout_degree"]) == [2, 2, 0, 1, 0]                  # 没提现 = 0
    assert list(f["deposit_usd"]) == [10.2, 10.3, 50.0, 5.0, 20.0]
    assert list(f["reg_to_deposit_s"]) == [120, 90, 3600, 600, 3600]
    assert f["task_to_draw_s"].tolist()[:3] == [4, 10, 240] and np.isnan(f.loc[4, "task_to_draw_s"])
    assert list(f["n_organic"]) == [1, 0, 1, 2, 0]
    assert list(f["returned"]) == [True, False, False, False, False]
    # 1 邀请了 2、3，两人都没在 24 小时后回来 → 被邀请人留存 0%
    assert list(f["n_invitees"]) == [2, 0, 0, 0, 0]
    assert f.loc[1, "invitee_retention"] == 0.0 and np.isnan(f.loc[2, "invitee_retention"])
    assert list(f["inviter_n_invitees"]) == [0, 2, 2, 0, 0]
    assert f.loc[2, "inviter_invitee_retention"] == 0.0 and np.isnan(f.loc[1, "inviter_invitee_retention"])
    # 首充后 7 天内提走的比例：1 提走 10.0/10.2，2 提走 10.0/10.3，4 提走 4.0/5.0；3、5 没提现 = 0
    assert f["cashout_ratio_7d"].tolist() == pytest.approx([10.0 / 10.2, 10.0 / 10.3, 0.0, 0.8, 0.0])


def test_cashout_ratio_hand_example():
    # "充值 → 领奖 → 提走"：首充后 7 天内提现总额 ÷ 同一窗口内的充值总额
    d = pd.Timedelta(days=1)
    funding = pd.DataFrame({
        "to_account_id": [1, 2, 3, 5, 6, 6],
        "ts": [T0, T0, T0, T0, T0, T0 + pd.Timedelta(hours=1)],
        "amount_usd": [10.0, 20.0, 50.0, 12.0, 10.0, 30.0],
    })
    withdrawals = pd.DataFrame({
        "account_id": [1, 1, 2, 3, 5, 6],
        "ts": [T0 + d, T0 + 3 * d, T0 + 8 * d, T0 + 2 * d, T0 + 7 * d, T0 + d],
        "amount_usd": [6.0, 3.8, 19.5, 10.0, 12.0, 10.0],
    })
    r = cashout_ratios(funding, withdrawals, [1, 2, 3, 4, 5, 6])
    # 1：两笔共 9.8 / 10 = 0.98（典型的"薅完就走"）
    # 2：第 8 天才提，超出 7 天窗口 → 0（耐心的攻击者能绕过，见 notebook §12）
    # 3：提走 10 / 50 = 0.2（真人：留下大部分钱继续用）
    # 4：没充值也没提现 → 0
    # 5：恰好第 7 天整提走 12 / 12 → 1.0（窗口含边界）
    # 6：窗口内充了 10 + 30，提走 10 → 0.25（看总充值，不只看第一笔）
    assert list(r.index) == [1, 2, 3, 4, 5, 6]
    assert r.tolist() == pytest.approx([0.98, 0.0, 0.2, 0.0, 1.0, 0.25])


def test_rules_scores_known_cases():
    nan = np.nan
    cols = ["device_degree", "reg_burst_ip24", "fund_src_degree", "payout_degree", "n_invitees",
            "invitee_retention", "inviter_n_invitees", "inviter_invitee_retention", "reg_to_deposit_s",
            "task_to_draw_s", "n_organic", "deposit_usd", "cashout_ratio_7d"]
    rows = {
        "设备农场": [5, 6, 20, 20, 0, nan, 0, nan, 90, 4, 0, 10.2, 0.97],
        "家庭用户": [2, 2, 2, 1, 2, 0.5, 0, nan, 3000, 600, 5, 50.0, 0.3],
        "交易所入金": [1, 1, 2000, 0, 0, nan, 0, nan, 4000, 900, 0, 10.0, 0.0],
        "众包组织者": [1, 1, 1, 0, 30, 0.0, 0, nan, 1500, 100, 1, 10.3, 0.0],
        "KOL": [1, 1, 1, 0, 30, 0.6, 0, nan, 2000, 300, 8, 200.0, 0.0],
        "众包工人": [1, 1, 1, 0, 0, nan, 30, 0.0, 600, 60, 0, 10.1, 0.0],
        "设备恰好3": [3, 1, 1, 0, 0, nan, 0, nan, 2000, 300, 3, 80.0, 0.0],
        "提现跑路": [1, 1, 1, 1, 0, nan, 0, nan, 1200, 60, 2, 18.0, 0.97],
        "提现差一点": [1, 1, 1, 1, 0, nan, 0, nan, 1200, 60, 2, 18.0, 0.89],
    }
    features = pd.DataFrame.from_dict(rows, orient="index", columns=cols)
    s = score_rules(features)
    # 设备农场 = 设备3 + 网段批量注册2 + 资金分发2 + 归集3 + 脚本节奏2 + 卡门槛1 + 只领奖1 + 提现跑路2 = 16
    # 家庭用户：设备 2 个 < 3、批量 2 < 5、资金扇出 2 < 5 → 0
    # 交易所入金：扇出 2000 > 300 是超级节点（不算资金分发）；卡门槛 1 + 只领奖 1 = 2
    # 众包组织者：≥10 个被邀请人且留存 0% → 3；卡门槛 1 → 4（刚好到拦截线）
    # KOL：被邀请人留存 60% → 不算；0
    # 众包工人：邀请人有 30 个被邀请人且留存 0% → 3；卡门槛 1；只领奖 1 → 5
    # 设备恰好 3 个账号：3（边界：≥ 3 命中），但 < 4 不拦截
    # 提现跑路（全面伪装团伙的样子）：首充后 7 天内提走 97% → 2 分，只有一条证据：不拦截，但到了复核线
    # 提现差一点：89% < 90% → 不命中（边界）
    assert s["score"].to_dict() == {"设备农场": 16, "家庭用户": 0, "交易所入金": 2, "众包组织者": 4,
                                    "KOL": 0, "众包工人": 5, "设备恰好3": 3, "提现跑路": 2, "提现差一点": 0}
    assert s["flag"].to_dict() == {"设备农场": True, "家庭用户": False, "交易所入金": False, "众包组织者": True,
                                   "KOL": False, "众包工人": True, "设备恰好3": False, "提现跑路": False,
                                   "提现差一点": False}
    assert s.loc["设备农场", "relation_points"] == 10 and s.loc["设备农场", "behaviour_points"] == 6
    assert s.loc["提现跑路", "hit_deposit_and_run"] and s.loc["提现跑路", "score"] >= REVIEW_MIN_SCORE


# ============================== 3. 评估指标 + 预算 ==============================
def test_eval_metrics_match_sklearn():
    rng = np.random.default_rng(0)
    y_true = rng.random(500) < 0.1
    y_pred = rng.random(500) < 0.15
    m = classification_metrics(y_true, y_pred)
    p, r, f1, _ = precision_recall_fscore_support(y_true, y_pred, average="binary", zero_division=0)
    assert (m["precision"], m["recall"], m["f1"]) == pytest.approx((p, r, f1))
    # 手算：tp=2（第 1、5 个）、fp=1（第 3 个）、fn=1（第 2 个）→ P = R = F1 = 2/3
    m = classification_metrics([1, 1, 0, 0, 1], [1, 0, 1, 0, 1])
    assert (m["tp"], m["fp"], m["fn"]) == (2, 1, 1)
    assert m["f1"] == pytest.approx(2 / 3)
    # 一个都没拦：precision 记 0（与 sklearn 的 zero_division=0 一致），不能报除零错误
    m = classification_metrics(y_true, np.zeros(500, dtype=bool))
    assert (m["precision"], m["recall"], m["f1"]) == (0.0, 0.0, 0.0)


def test_budget_saved_hand_example():
    # 1 是羊毛党头目，邀请了羊毛党 2、3；4 是真实用户，邀请了真实用户 5；5 人都完成了新人任务
    accounts = pd.DataFrame({"account_id": [1, 2, 3, 4, 5],
                             "inviter_id": pd.array([None, 1, 1, None, 4], dtype="Int64")})
    ent = draw_entitlements(accounts, [1, 2, 3, 4, 5])  # 5 次新人任务抽奖 + 3 次邀请抽奖
    is_sybil = pd.Series([True, True, True, False, False], index=[1, 2, 3, 4, 5])
    res = budget_saved(ent, blocked_ids=[2, 4], is_sybil=is_sybil, ev_per_draw=0.45)
    # 羊毛党本来能拿：1、2、3 的新人任务 3 次 + 1 的邀请 2 次 = 5 次 × 0.45
    assert res["sybil_reward_usd"] == pytest.approx(5 * 0.45)
    # 拦住 2：2 自己的 1 次作废，1 因为邀请 2 得的 1 次也作废（被邀请人违规，邀请奖励不发）→ 省 2 次
    assert res["budget_saved_usd"] == pytest.approx(2 * 0.45)
    # 误拦 4（真实用户）：4 自己的 1 次 + 邀请 5 的 1 次被错扣 → 这不是"节省"，是误杀成本
    assert res["wrongly_withheld_usd"] == pytest.approx(2 * 0.45)


def test_evaluate_policy_hand_example():
    # 同上的 5 个账号：自动拦截 2（羊毛）和 4（真实用户），3（羊毛）进人工复核队列
    accounts = pd.DataFrame({"account_id": [1, 2, 3, 4, 5],
                             "inviter_id": pd.array([None, 1, 1, None, 4], dtype="Int64")})
    ent = draw_entitlements(accounts, [1, 2, 3, 4, 5])
    labels = pd.DataFrame({"account_id": [1, 2, 3, 4, 5], "is_sybil": [True, True, True, False, False],
                           "is_hard_negative": [False] * 5})
    idx = pd.Index([1, 2, 3, 4, 5], name="account_id")
    block = pd.Series([False, True, False, True, False], index=idx)
    review = pd.Series([False, False, True, False, False], index=idx)
    p = evaluate_policy(block, review, labels, ent, ev_per_draw=0.45, review_capacity=1)
    assert (p["n_blocked"], p["blocked_legit"], p["n_review"], p["n_sybil_in_review"]) == (2, 1, 1, 1)
    assert p["block_recall"] == pytest.approx(1 / 3) and p["block_plus_review_recall"] == pytest.approx(2 / 3)
    assert p["within_capacity"]
    # 自动拦截：2 自己 + 1 邀请 2 → 省 2 次；误扣 4 自己 + 4 邀请 5 → 2 次
    assert p["budget_saved_usd"] == pytest.approx(2 * 0.45)
    assert p["wrongly_withheld_usd"] == pytest.approx(2 * 0.45)
    # 假设复核结论正确：复核队列里的羊毛号 3 也被拦（3 自己 + 1 邀请 3），真实用户放行
    assert p["budget_saved_after_review_usd"] == pytest.approx(4 * 0.45)
    # 复核队列超过人力上限时要标出来
    assert not evaluate_policy(block, block | review, labels, ent, 0.45, review_capacity=1)["within_capacity"]


# ============================== 4. 完整数据上的检测质量 ==============================
@pytest.fixture(scope="module")
def full_detection(full_campaign):
    return run_detection(full_campaign)


def test_detection_quality(full_campaign, full_detection):
    act = full_campaign["activity"]
    ent = draw_entitlements(full_campaign["accounts"], act.loc[act["action"] == "task_complete", "account_id"])
    table = evaluate_methods(full_detection["flags"], full_campaign["labels"], ent, ev_per_draw=0.45)
    assert list(table.columns[:5]) == ["method", "precision", "recall", "f1", "budget_saved_usd"]
    assert list(table["method"]) == ["rules", "graph", "isolation_forest", "combined"]
    assert table.set_index("method").loc["graph", "f1"] >= 0.8   # 约定的质量门槛
    # 困难样本的误杀率必须统计出来（报告要写），并且数据里确实有困难样本
    assert full_campaign["labels"]["is_hard_negative"].sum() > 0
    assert table["hard_negative_fpr"].between(0, 1).all()
    # 节省的预算 > 0，且不会超过羊毛党本来能拿走的总额
    assert table["budget_saved_pct"].between(0, 1, inclusive="right").all()
    # 推荐方案（规则拦截 + 人工复核）：每一个团伙都要被发现——自动拦截或进入复核队列都算，
    # 并且复核队列不能超过人力上限（5% 的账号）
    lab = full_campaign["labels"].set_index("account_id")
    found = full_detection["flags"]["rules"] | full_detection["review"]
    per_ring = found[lab["is_sybil"]].groupby(lab.loc[lab["is_sybil"], "ring_id"]).mean()
    assert len(per_ring) == config.SIM_N_RINGS and per_ring.min() >= 0.9
    assert full_detection["review"].sum() <= REVIEW_CAPACITY_SHARE * len(lab)


def test_detection_deterministic(small_campaign):
    a = run_detection(small_campaign)["flags"]
    b = run_detection(small_campaign)["flags"]
    pd.testing.assert_frame_equal(a, b)
    assert list(a.columns) == ["rules", "graph", "isolation_forest", "combined"]
    assert a.index.equals(pd.Index(small_campaign["accounts"]["account_id"]))


def test_review_queue_is_tiered(small_campaign):
    # 分层处置：规则 ≥ 4 分 → 自动拦截；有疑点（图谱团伙 / 孤立森林异常 / 规则 ≥ 2 分）但没到拦截线 → 人工复核
    result = run_detection(small_campaign)
    flags, review, suspicious = result["flags"], result["review"], result["suspicious"]
    score = result["rules"]["score"]
    assert review.index.equals(flags.index) and suspicious.index.equals(flags.index)
    assert (suspicious == (flags["graph"] | flags["isolation_forest"] | (score >= REVIEW_MIN_SCORE))).all()
    assert (review == (suspicious & ~flags["rules"])).all()
    assert not (review & flags["rules"]).any()      # 复核队列和拦截名单不重叠
