"""活动模拟器的测试。

测什么、为什么：
1. 确定性：同一个种子生成两次，数据一模一样（报告里的数字才能复现）；
2. 表结构契约：交付物部分（Excel/看板/报告）按固定的表名和列名取数，列一变就会断；
3. 活动规则：抽奖次数、奖品价值必须严格按激励数学部分的示例活动规则产生，这样羊毛党识别部分的"节省预算"才能和激励数学部分的期望成本对上；
4. 标准答案（ground truth）真的埋进去了：每种作案手法的"指纹"、困难样本共用 Wi-Fi，都要在数据里看得到。
"""
import duckdb
import numpy as np
import pandas as pd
import pytest

import config
from src.campaign_sim.build import load_campaign, simulate_campaign, write_campaign_db, write_samples
from src.campaign_sim.rewards import draw_entitlements, invite_levels
from src.incentive_math.referral import draws_per_user_dist

#交付物部分依赖的表结构，外加评估用的 gt.segments
CONTRACT = {
    "accounts": ["account_id", "register_ts", "device_fp", "ip", "ip_prefix24", "inviter_id", "channel",
                 "country_tier"],
    "activity": ["account_id", "ts", "action", "reward_usd"],
    "wallet_funding": ["from_address", "to_account_id", "ts", "amount_usd"],
    "withdrawals": ["account_id", "ts", "to_address", "amount_usd"],
    "labels": ["account_id", "is_sybil", "ring_id", "is_hard_negative"],
    "segments": ["account_id", "segment", "group_id"],
}
START = pd.Timestamp(config.CAMPAIGN_START_UTC)
END = START + pd.Timedelta(days=config.CAMPAIGN_DAYS)
DATA_END = END + pd.Timedelta(days=config.OBSERVE_DAYS)


# ============================== 1. 确定性 + 契约 ==============================
def test_deterministic():
    a = simulate_campaign(n_accounts=3_000, seed=123)
    b = simulate_campaign(n_accounts=3_000, seed=123)
    assert a.keys() == b.keys()
    for name in a:
        pd.testing.assert_frame_equal(a[name], b[name])
    c = simulate_campaign(n_accounts=3_000, seed=124)
    assert not a["accounts"].equals(c["accounts"])  # 换种子 → 数据不同（种子真的起作用）


def test_tables_follow_contract(small_campaign):
    assert set(small_campaign) == set(CONTRACT)
    for name, columns in CONTRACT.items():
        assert list(small_campaign[name].columns) == columns, name


def test_population_shares(full_campaign):
    labels = full_campaign["labels"]
    assert len(full_campaign["accounts"]) == config.SIM_N_ACCOUNTS == len(labels)
    assert labels["account_id"].is_unique
    assert 0.055 <= labels["is_sybil"].mean() <= 0.065            # 约 6% 羊毛账号
    assert 15 <= labels["ring_id"].dropna().nunique() <= 25        # 15–25 个团伙
    assert 0.008 <= labels["is_hard_negative"].mean() <= 0.012     # 约 1% 困难样本
    assert labels.loc[labels["is_sybil"], "ring_id"].notna().all()
    assert labels.loc[~labels["is_sybil"], "ring_id"].isna().all()
    assert not (labels["is_sybil"] & labels["is_hard_negative"]).any()  # 困难样本是真实用户
    seg = full_campaign["segments"].set_index("account_id")["segment"]
    hard = labels.set_index("account_id")["is_hard_negative"]
    assert (hard == seg.reindex(hard.index).isin(["household", "dorm"])).all()


# ============================== 2. 数据本身是否自洽 ==============================
def test_timestamps_inside_campaign_window(small_campaign):
    acc = small_campaign["accounts"]
    assert acc["register_ts"].min() >= START and acc["register_ts"].max() < END
    for name in ["activity", "wallet_funding", "withdrawals"]:
        ts = small_campaign[name]["ts"]
        assert ts.min() >= START and ts.max() < DATA_END, name
    reg = acc.set_index("account_id")["register_ts"]
    act = small_campaign["activity"]
    assert (act["ts"] >= act["account_id"].map(reg)).all()          # 事件都在注册之后
    fund = small_campaign["wallet_funding"]
    assert (fund["ts"] >= fund["to_account_id"].map(reg)).all()
    assert act.loc[act["action"] == "task_complete", "ts"].max() < END  # 新人任务只能在活动期内完成


def test_ip_prefix24_matches_ip(small_campaign):
    acc = small_campaign["accounts"]
    expected = acc["ip"].str.rsplit(".", n=1).str[0] + ".0/24"   # 1.2.3.4 → 1.2.3.0/24
    assert (acc["ip_prefix24"] == expected).all()


def test_inviter_registered_before_invitee(small_campaign):
    acc = small_campaign["accounts"]
    invited = acc[acc["inviter_id"].notna()]
    reg = acc.set_index("account_id")["register_ts"]
    assert invited["inviter_id"].isin(acc["account_id"]).all()
    assert (invited["register_ts"] > invited["inviter_id"].map(reg)).all()
    assert (invited["channel"] == "referral").all()
    assert (acc.loc[acc["inviter_id"].isna(), "channel"] != "referral").all()


# ============================== 3. 活动规则（与激励数学部分一致） ==============================
def test_invite_levels_hand_example():
    # 邀请链 1→2→3→4→5；6 由 1 邀请；7 是另一个种子（没有邀请人 = 第 0 层）
    ids = [1, 2, 3, 4, 5, 6, 7]
    inviters = [None, 1, 2, 3, 4, 1, None]
    assert list(invite_levels(ids, inviters)) == [0, 1, 2, 3, 4, 1, 0]


def test_draw_entitlements_hand_example():
    # 1→2→3→4→5 都完成了新人任务；6 由 1 邀请但没完成；7 没完成任务，却邀请了完成任务的 8
    accounts = pd.DataFrame({
        "account_id": [1, 2, 3, 4, 5, 6, 7, 8],
        "inviter_id": pd.array([None, 1, 2, 3, 4, 1, None, 7], dtype="Int64"),
    })
    ent = draw_entitlements(accounts, [1, 2, 3, 4, 5, 8])
    # 新人任务：1,2,3,4,5,8 各 1 次 = 6 次
    # 邀请：1←2、2←3、3←4 共 3 次；4←5 不发（4 在第 3 层，只奖励前 3 层）；
    #       1←6 不发（6 没完成任务）；7←8 不发（邀请人自己没完成任务，没有邀请资格）
    assert (ent["kind"] == "task").sum() == 6
    invites = set(map(tuple, ent.loc[ent["kind"] == "invite", ["recipient_id", "trigger_id"]].to_numpy()))
    assert invites == {(1, 2), (2, 3), (3, 4)}
    assert ent["recipient_id"].value_counts().to_dict() == {1: 2, 2: 2, 3: 2, 4: 1, 5: 1, 8: 1}


def test_draws_in_activity_follow_campaign_rules(small_campaign):
    act = small_campaign["activity"]
    done = act.loc[act["action"] == "task_complete", "account_id"]
    assert done.is_unique                                            # 新人任务每人最多 1 次
    ent = draw_entitlements(small_campaign["accounts"], done)
    expected = ent["recipient_id"].value_counts().sort_index()
    actual = act.loc[act["action"] == "draw", "account_id"].value_counts().sort_index()
    pd.testing.assert_series_equal(actual, expected, check_names=False)
    # 新人任务 = 首充 ≥ 10 USD：完成任务的人首充都达标；有首充却没完成的都没达标
    first = small_campaign["wallet_funding"].sort_values("ts").groupby("to_account_id")["amount_usd"].first()
    assert (first.reindex(done) >= config.TASK_MIN_DEPOSIT_USD).all()
    assert (first.drop(done) < config.TASK_MIN_DEPOSIT_USD).all()


def test_rewards_come_from_prize_table(small_campaign):
    act = small_campaign["activity"]
    prize_values = {value for _, value, _ in config.CAMPAIGN_PRIZES} | {0.0}
    assert set(act.loc[act["action"] == "draw", "reward_usd"].unique()) <= prize_values
    assert (act.loc[act["action"] != "draw", "reward_usd"] == 0).all()


def test_normal_users_match_referral_model_draws(full_campaign):
    # 正常用户（不含 KOL、家庭/宿舍、羊毛党）里完成新人任务的人，人均抽奖次数应等于激励数学部分的理论 E[N]
    dist = draws_per_user_dist(config.REFERRAL_K_BY_LEVEL, config.REFERRAL_MAX_LEVELS)
    theory = sum(d * p for d, p in dist.items())                   #激励数学部分：1.3523 抽/人
    segment = full_campaign["segments"].set_index("account_id")["segment"]
    act = full_campaign["activity"]
    done = act.loc[act["action"] == "task_complete", "account_id"]
    normal_done = done[done.map(segment) == "normal"]
    draws = act.loc[act["action"] == "draw", "account_id"].value_counts().reindex(normal_done, fill_value=0)
    se = draws.std() / np.sqrt(len(draws))
    assert abs(draws.mean() - theory) < 3 * se


def test_ring_signatures_are_embedded(full_campaign):
    acc = full_campaign["accounts"].merge(full_campaign["segments"], on="account_id")
    fund = full_campaign["wallet_funding"]
    # 设备农场：平均每台设备挂 3 个以上账号
    farm = acc[acc["segment"] == "device_farm"]
    per_ring = farm.groupby("group_id").agg(n=("account_id", "size"), devices=("device_fp", "nunique"))
    assert (per_ring["devices"] * 3 < per_ring["n"]).all()
    # 全面伪装：设备全部唯一；资金全部来自"超级节点"（给几百上千个账号打过钱的交易所热钱包）
    stealth = acc[acc["segment"] == "stealth"]
    assert len(stealth) > 0 and stealth["device_fp"].is_unique
    fan_out = fund.groupby("from_address")["to_account_id"].nunique()
    stealth_sources = fund.loc[fund["to_account_id"].isin(stealth["account_id"]), "from_address"]
    assert (stealth_sources.map(fan_out) > 300).all()
    # 真人众包：一个组织者邀请了团伙里其余所有人（星形）
    for _, ring in acc[acc["segment"] == "human_farm"].groupby("group_id"):
        assert ring["inviter_id"].dropna().nunique() == 1
        assert ring["inviter_id"].notna().sum() == len(ring) - 1
    # 困难样本：每个家庭/宿舍的成员共用同一个出口 IP（同一个 Wi-Fi）
    hard = acc[acc["segment"].isin(["household", "dorm"])]
    assert (hard.groupby("group_id")["ip"].nunique() == 1).all()


def test_legit_confounders_are_embedded(full_campaign):
    # 真实用户里也有"像团伙"的人：低端机型设备指纹碰撞、未打标签的小型支付服务给几十个人打钱
    acc = full_campaign["accounts"].merge(full_campaign["segments"], on="account_id")
    fund = full_campaign["wallet_funding"]
    collide = acc[acc["segment"] == "fp_collision"]
    per_fp = acc.groupby("device_fp").size()
    assert len(collide) > 0 and (collide["device_fp"].map(per_fp) >= 2).mean() > 0.9
    served = acc[acc["segment"] == "service_funded"]
    fan_out = fund.groupby("from_address")["to_account_id"].nunique()
    sources = fund.loc[fund["to_account_id"].isin(served["account_id"]), "from_address"].map(fan_out)
    assert len(served) > 0 and sources.between(5, 300).all()   # 扇出在"团伙区间"，但他们是真实用户
    assert not full_campaign["labels"].set_index("account_id").loc[served["account_id"], "is_sybil"].any()


def test_adaptive_rings_change_only_cheap_behaviour():
    # 红队场景：羊毛党摸清了行为规则后，只改"免费"的行为（充多一点、随手点几下、放慢节奏、隔天回来），
    # 设备、IP、资金、归集、邀请这些"要花钱"的基础设施不变；真实用户是同一批人、同样的行为
    base = simulate_campaign(n_accounts=8_000, seed=config.SEED)
    adapt = simulate_campaign(n_accounts=8_000, seed=config.SEED, adaptive=True)
    for name in ["accounts", "labels", "segments"]:
        pd.testing.assert_frame_equal(base[name], adapt[name])
    sybil = set(adapt["labels"].loc[adapt["labels"]["is_sybil"], "account_id"])
    legit_rows = ~base["activity"]["account_id"].isin(sybil)
    pd.testing.assert_frame_equal(base["activity"][legit_rows].reset_index(drop=True),
                                  adapt["activity"][~adapt["activity"]["account_id"].isin(sybil)].reset_index(drop=True))
    fund = adapt["wallet_funding"]
    sybil_fund = fund[fund["to_account_id"].isin(sybil)]
    assert (sybil_fund["amount_usd"] > config.TASK_MIN_DEPOSIT_USD + 0.5).all()   # 不再卡门槛
    act = adapt["activity"]
    organic = act[~act["action"].isin(["register", "task_complete", "draw"]) & act["account_id"].isin(sybil)]
    assert organic["account_id"].nunique() == len(sybil)                           # 每个号都有自然行为
    # 基础设施不变：资金来源地址和归集地址与基线完全相同
    pd.testing.assert_series_equal(base["wallet_funding"]["from_address"].sort_values(ignore_index=True),
                                   fund["from_address"].sort_values(ignore_index=True))


def test_delayed_cashout_variant_only_hides_sybil_withdrawals():
    # 红队 + 延迟提现：羊毛党把钱压在平台上，等审核/发奖之后再提（要付出资金占用的代价）。
    # 和红队场景相比，唯一的区别是审核时看不到羊毛党的提现；其余所有表、真实用户的提现都一模一样
    adapt = simulate_campaign(n_accounts=8_000, seed=config.SEED, adaptive=True)
    patient = simulate_campaign(n_accounts=8_000, seed=config.SEED, adaptive=True, delay_cashout=True)
    for name in ["accounts", "activity", "wallet_funding", "labels", "segments"]:
        pd.testing.assert_frame_equal(adapt[name], patient[name])
    sybil = set(patient["labels"].loc[patient["labels"]["is_sybil"], "account_id"])
    assert not patient["withdrawals"]["account_id"].isin(sybil).any()
    legit_w = adapt["withdrawals"][~adapt["withdrawals"]["account_id"].isin(sybil)].reset_index(drop=True)
    pd.testing.assert_frame_equal(legit_w, patient["withdrawals"].reset_index(drop=True))
    with pytest.raises(ValueError):  # "延迟提现"是红队场景的加强版，单独使用没有意义
        simulate_campaign(n_accounts=8_000, seed=config.SEED, delay_cashout=True)


# ============================== 4. 落库与样例 ==============================
def test_write_db_and_samples_roundtrip(small_campaign, tmp_path):
    db = tmp_path / "campaign.duckdb"
    write_campaign_db(small_campaign, db)
    write_campaign_db(small_campaign, db)  # 重跑：安全覆盖，不报"表已存在"
    with duckdb.connect(str(db), read_only=True) as con:
        names = {f"{s}.{t}" for s, t in con.sql(
            "SELECT table_schema, table_name FROM information_schema.tables").fetchall()}
    assert {"main.accounts", "main.activity", "main.wallet_funding", "main.withdrawals",
            "gt.labels", "gt.segments"} <= names
    loaded = load_campaign(db)
    for name, df in small_campaign.items():
        pd.testing.assert_frame_equal(loaded[name], df, check_dtype=False, obj=name)

    sample_dir = tmp_path / "sample"
    write_samples(small_campaign, sample_dir)
    assert sorted(p.name for p in sample_dir.glob("*.csv")) == sorted([
        "accounts.csv", "activity.csv", "wallet_funding.csv", "withdrawals.csv",
        "gt_labels.csv", "gt_segments.csv"])
    for path in sample_dir.glob("*.csv"):
        assert len(pd.read_csv(path)) <= 1000, path.name
    sample_ids = pd.read_csv(sample_dir / "accounts.csv")["account_id"]
    assert pd.read_csv(sample_dir / "activity.csv")["account_id"].isin(sample_ids).all()
    labels = pd.read_csv(sample_dir / "gt_labels.csv")
    assert labels["is_sybil"].any() and labels["is_hard_negative"].any()  # 样例里两种都有，方便观察
