"""真实用户的模拟：普通用户（按激励数学部分的裂变模型邀请好友）、KOL 及其粉丝、共用 Wi-Fi 的家庭/宿舍（困难样本）。

背景：
    检测方法好不好，一半看"抓到多少羊毛党"，另一半看"误伤多少真人"。所以真实用户不能模拟得太"干净"，
    要包含现实里最容易被误杀的人群：
      - KOL：一个人邀请几十个粉丝，邀请树和羊毛党的"星形邀请"长得一样；区别是粉丝会留下来用产品。
      - 家庭/宿舍（困难样本，约占 1%）：同一个 Wi-Fi 出口 IP、互相邀请、有时共用一台平板、
        家长给孩子的钱包打钱——单看"关系"很像团伙，但人数少、行为是真人节奏。
      - 手机网络 CGNAT：大量陌生人共用同一批出口网段。
      - 设备指纹碰撞：低端机型的参数（型号、系统、分辨率）完全相同，指纹算法区分不开，几个陌生人"共用"一个指纹。
      - 未打标签的小型支付/OTC 服务：它的出金地址给几十个真实用户打过钱，看起来像"同一资金来源"。

普通用户的邀请完全按激励数学部分的模型：第 ℓ 层每个完成任务的人成功邀请 Poisson(K_ℓ) 人（K = 0.4/0.3/0.2）。
实现上先按 Poisson(K/p) 生成注册，每人再以概率 p 完成任务——泊松分布"随机筛选"后仍是泊松（Poisson(K)），
所以完成任务的用户的抽奖次数分布和激励数学部分的理论分布一致（测试会核对人均抽奖次数）。
"""
import numpy as np
import pandas as pd

import config
from src.campaign_sim.entities import (DAY, LAST_REGISTER_S, PROFILE_COLUMNS, addresses, device_fps, fit_in_window,
                                       human_register_times, ips_in, random_prefixes)

P_COMPLETE = 0.90          # 注册后完成新人任务（首充 ≥ 10 USD）的比例
P_MOBILE = 0.45            # 用手机网络（CGNAT 出口）的比例
P_EXCHANGE_FUNDED = 0.65   # 从交易所提币来充值的比例（来源地址是交易所热钱包）
P_RETURNER = 0.55          # 注册当天之后还会回来用产品的比例
P_WITHDRAW = 0.20          # 活动期间提现的比例
INVITE_DELAY_MEAN_S = 1.5 * DAY  # 邀请人注册后，被邀请人平均多久注册
N_KOL, KOL_FOLLOWERS = 8, (12, 36)  # 8 个 KOL，各邀请 12–35 个粉丝
REFERRAL_USERS_PER_SEED = 1 + 0.4 + 0.4 * 0.3 + 0.4 * 0.3 * 0.2  # = 1.544，与激励数学部分一致
N_SERVICE_HUBS, SERVICE_FANOUT = 3, (30, 81)  # 3 个小型支付服务，各给 30–80 个真实用户打钱
N_COMMON_FPS, FP_COLLISION_SHARE = 40, 0.005  # 0.5% 的真实用户落在 40 个"撞车"的常见指纹上


def _grow_forest(rng, seed_reg_s, first_children=None):
    """从种子用户出发，逐层生成邀请树。返回 DataFrame(local, parent, tree, level, reg_s, completes)。

    first_children：给 KOL 用——直接指定每个种子的粉丝数，而不是按 Poisson(K) 随机。
    """
    n = len(seed_reg_s)
    completes = np.ones(n, bool) if first_children is not None else rng.random(n) < P_COMPLETE
    levels = [pd.DataFrame({"local": np.arange(n), "parent": -1, "tree": np.arange(n), "level": 0,
                            "reg_s": np.asarray(seed_reg_s, float), "completes": completes})]
    next_id = n
    for lvl, k in enumerate(config.REFERRAL_K_BY_LEVEL):
        par = levels[-1][levels[-1]["completes"]]  # 只有完成任务的人才有邀请资格
        if lvl == 0 and first_children is not None:
            counts = np.asarray(first_children)[par["local"].to_numpy()]
        else:
            counts = rng.poisson(k / P_COMPLETE, len(par))
        m = int(counts.sum())
        par_reg = np.repeat(par["reg_s"].to_numpy(), counts)
        reg = fit_in_window(rng, par_reg, 60 + rng.exponential(INVITE_DELAY_MEAN_S, m), LAST_REGISTER_S)
        levels.append(pd.DataFrame({
            "local": np.arange(next_id, next_id + m), "parent": np.repeat(par["local"].to_numpy(), counts),
            "tree": np.repeat(par["tree"].to_numpy(), counts), "level": lvl + 1,
            "reg_s": np.maximum(reg, par_reg + 1), "completes": rng.random(m) < P_COMPLETE}))
        next_id += m
    return pd.concat(levels, ignore_index=True)


def _human_profile(rng, n, pools, completes):
    """真实用户的属性和行为计划（设备、网络、充值、自然行为、提现）。"""
    mobile = rng.random(n) < P_MOBILE
    prefixes = np.where(mobile, rng.choice(pools["carrier_prefixes"], n), random_prefixes(rng, n))
    ip, ip24 = ips_in(rng, prefixes)
    # 首充：完成任务的人金额 ≥ 10（真人常输整数，太少的按门槛 10 充）；没完成的人 40% 充了不到 10 USD
    amount = np.maximum(config.TASK_MIN_DEPOSIT_USD, rng.lognormal(np.log(50), 1.0, n))
    amount = np.where(rng.random(n) < 0.7, np.round(amount), np.round(amount, 2))
    small = np.round(rng.uniform(1, config.TASK_MIN_DEPOSIT_USD - 0.01, n), 2)
    deposit = np.where(completes, amount, np.where(rng.random(n) < 0.4, small, np.nan))
    from_exchange = rng.random(n) < P_EXCHANGE_FUNDED
    fund_from = np.where(from_exchange, rng.choice(pools["hot_wallets"], n), addresses(rng, n))
    returner = rng.random(n) < P_RETURNER
    withdraw = (rng.random(n) < P_WITHDRAW) & ~np.isnan(deposit)
    return {
        "device_fp": device_fps(rng, n), "ip": ip, "ip_prefix24": ip24,
        "country_tier": rng.choice([1, 2, 3], n, p=[0.25, 0.45, 0.30]), "timing": "human",
        "deposit_usd": deposit, "fund_from": np.where(np.isnan(deposit), None, fund_from),
        "n_org_day0": np.where(returner, 1 + rng.poisson(2, n), rng.poisson(2.5, n)),
        "n_org_later": np.where(returner, 1 + rng.poisson(3, n), 0),
        "withdraw_to": np.where(withdraw, addresses(rng, n), None),
        "withdraw_frac": rng.uniform(0.2, 1.0, n), "withdraw_s": rng.uniform(1, 20, n) * DAY,  # 相对注册时间，下面再加
    }


def _forest_profiles(rng, forest, pools, segment, group_prefix=None):
    """把邀请树变成账号画像（local 编号 → 画像行）。"""
    n = len(forest)
    prof = pd.DataFrame(_human_profile(rng, n, pools, forest["completes"].to_numpy()))
    prof["local"] = forest["local"].to_numpy()
    prof["parent"] = forest["parent"].to_numpy()
    prof["reg_s"] = forest["reg_s"].to_numpy()
    prof["withdraw_s"] = prof["withdraw_s"] + prof["reg_s"]
    is_seed = prof["parent"] < 0
    prof["channel"] = np.where(is_seed, rng.choice(["organic", "ads"], n, p=[0.45, 0.55]), "referral")
    if group_prefix:  # KOL：整棵树归为一个组
        prof.loc[is_seed, "channel"] = "kol"
        prof["group_id"] = [f"{group_prefix}{t + 1:02d}" for t in forest["tree"]]
    else:
        prof["group_id"] = None
    prof["segment"] = segment
    return prof


def _shared_wifi_groups(rng, n_target, pools):
    """困难样本：家庭（2–5 人）和宿舍（5–10 人），同一个 Wi-Fi 出口 IP。"""
    sizes, kinds = [], []
    while sum(sizes) < n_target:
        kind = "household" if rng.random() < 0.6 else "dorm"
        sizes.append(int(rng.integers(2, 6) if kind == "household" else rng.integers(5, 11)))
        kinds.append(kind)
    sizes[-1] -= sum(sizes) - n_target  # 最后一组截短，保证总数正好
    if sizes[-1] < 2:
        sizes[-2] += sizes.pop()
        kinds.pop()
    groups = []
    for g, (kind, size) in enumerate(zip(kinds, sizes)):
        p = pd.DataFrame(_human_profile(rng, size, pools, rng.random(size) < P_COMPLETE))
        prefix = random_prefixes(rng, 1)
        ip, ip24 = ips_in(rng, prefix)
        p["ip"], p["ip_prefix24"] = ip[0], ip24[0]                      # 同一个 Wi-Fi = 同一个出口 IP
        p["parent"] = -1
        if rng.random() < (0.6 if kind == "household" else 0.7):       # 一个人把其他人都拉进来
            p.loc[1:, "parent"] = 0
        first = human_register_times(rng, 1)[0]
        if kind == "dorm" and rng.random() < 0.5:                       # 一起注册：同一晚、两小时内
            reg = first + np.sort(rng.uniform(60, 7_200, size))
        else:                                                           # 各自注册：前后几天
            reg = first + np.sort(rng.exponential(1.0 * DAY, size)) + 60
        reg[0] = first
        p["reg_s"] = np.minimum(reg, LAST_REGISTER_S - size + np.arange(size))
        if kind == "household":
            if size >= 2 and rng.random() < 0.3:                        # 共用一台家庭平板
                p.loc[1, "device_fp"] = p.loc[0, "device_fp"]
            if rng.random() < 0.4:                                      # 家长给孩子的钱包打钱
                parent_wallet = addresses(rng, 1)[0]
                p["fund_from"] = np.where(p["deposit_usd"].isna(), None, parent_wallet)
        p["withdraw_s"] = p["withdraw_s"] + p["reg_s"]
        p["channel"] = np.where(p["parent"] < 0, rng.choice(["organic", "ads"], size), "referral")
        p["segment"] = kind
        p["group_id"] = f"{'H' if kind == 'household' else 'D'}{g + 1:03d}"
        p["local"] = np.arange(size)
        groups.append(p)
    return groups


def _add_confounders(rng, prof):
    """从普通用户里挑出两类"长得像团伙"的真实用户：小型支付服务入金、设备指纹碰撞。"""
    candidates = rng.permutation(np.flatnonzero((prof["segment"] == "normal") & prof["deposit_usd"].notna()))
    n_served = rng.integers(*SERVICE_FANOUT, size=N_SERVICE_HUBS)
    served = candidates[:n_served.sum()]
    prof.loc[served, "fund_from"] = np.repeat(addresses(rng, N_SERVICE_HUBS), n_served)
    prof.loc[served, "segment"] = "service_funded"
    n_collide = round(FP_COLLISION_SHARE * len(prof))
    collide = candidates[n_served.sum():n_served.sum() + n_collide]
    prof.loc[collide, "device_fp"] = rng.choice(device_fps(rng, N_COMMON_FPS), n_collide)
    prof.loc[collide, "segment"] = "fp_collision"
    return prof


def simulate_legit(rng, n_normal, n_hard_negative, pools, key_start=0):
    """生成全部真实用户的账号画像（PROFILE_COLUMNS）。"""
    kol_forest = _grow_forest(rng, human_register_times(rng, N_KOL, launch_share=1.0),
                              first_children=rng.integers(*KOL_FOLLOWERS, size=N_KOL))
    parts = [_forest_profiles(rng, kol_forest, pools, "kol", group_prefix="K")]
    n_rest = n_normal - len(kol_forest)
    n_seeds = int(n_rest / REFERRAL_USERS_PER_SEED * 1.1) + 10
    forest = _grow_forest(rng, human_register_times(rng, n_seeds))
    forest = forest.sort_values(["tree", "level", "local"]).head(n_rest)  # 按种子顺序截取，只有最后一棵树被截断
    parts.append(_forest_profiles(rng, forest, pools, "normal"))
    parts += _shared_wifi_groups(rng, n_hard_negative, pools)

    out = []
    for part in parts:  # 每部分内部的 local/parent 编号 → 全局唯一的 key / inviter_key
        key_of = pd.Series(np.arange(key_start, key_start + len(part)), index=part["local"].to_numpy())
        part = part.assign(key=key_of.to_numpy(), inviter_key=part["parent"].map(key_of).to_numpy())
        key_start += len(part)
        out.append(part)
    prof = _add_confounders(rng, pd.concat(out, ignore_index=True))
    prof["is_sybil"] = False
    prof["ring_id"] = None
    prof["is_hard_negative"] = prof["segment"].isin(["household", "dorm"])
    return prof[PROFILE_COLUMNS]
