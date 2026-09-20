"""羊毛团伙的模拟：7 种作案手法（modus operandi），从"粗糙"到"高度伪装"。

背景：
    羊毛党不是一种人。检测方法要按"对手的能力"分层评估，否则一个只会抓粗糙团伙的方法也能拿到漂亮的总分。
    这里每种手法都对应一种真实的薅羊毛成本/收益取舍（像网络安全里给攻击者画"能力画像"）：

    device_farm   设备农场：一台手机/模拟器挂 8 个号，机房代理 IP，头目星形邀请全部小号，同一地址分发 gas、
                  同一地址归集，脚本节奏。成本最低、最粗糙。
    proxy_star    代理网段 + 星形邀请：设备指纹伪造成唯一，资金走交易所（入金来源是热钱包、提现到各自的交易所
                  充值地址），但 IP 都来自同一个机房代理网段，头目邀请全部小号——只剩"同网段 + 邀请"两条弱关系。
    chain_invite  链式邀请：每 4 个号连成一条 A→B→C→D 的链（只奖励前 3 层，链再长也没钱），
                  看起来像"朋友介绍朋友"；但资金来自同一个分发地址。
    funding_hub   同源资金：不邀请、设备唯一、住宅代理 IP，只靠"同一地址打钱 → 同一地址归集"露馅。
    fragmented    拆分小组：知道"同一地址给很多号打钱"会被抓，于是每 4 个号换一个分发/归集地址；
                  但偶尔复用手机（操作失误），把几个小组意外串起来。
    stealth       全面伪装：交易所提币入金（来源是交易所热钱包）、提现到各自的交易所充值地址、
                  住宅代理、设备唯一、节奏加随机抖动、还会随手点几下行情——设备、网络、资金来源都不和别人共用，
                  关联类信号全部失效。但它自己出本金，要在复核窗口内把钱拿走才算赚到：首充后几天内提走 97%
                  （"充值 → 领奖 → 提走"），这是它在基线场景里唯一的破绽；推迟提现可以绕开，代价是资金周转变慢。
    human_farm    真人众包（兼职刷单）：真人、真手机、家庭宽带，组织者发邀请码，每人做完任务领钱就走。
                  唯一的破绽：组织者邀请了很多人，但这些人第二天全都不回来了（邀请质量极低）。

GT（标准答案）：每个账号的 ring_id；手法名写在 segment 列，用于误差分析。

红队场景（adapt_rings）：羊毛党摸清了"行为类"规则之后，只改免费的行为——首充多充一点、随手点几下、
放慢领奖节奏、一半的号隔天回来看一眼；设备、IP、资金、归集、邀请这些要花钱的基础设施不变。
用它来检验：哪些检测信号是"攻击者改一改就没了"的，哪些是"改起来要花钱"的。
不改的还有两样，因为它们不是免费的：
    - 批量注册的节奏（每批 40 个号、几十秒一个）：放慢意味着代理 IP 和设备要租得更久；
    - 提现时间：见下面的"延迟提现"。
红队 + 延迟提现（delay_cashout=True）：在红队的基础上，羊毛党连本金都压在平台上，等审核、发奖之后再提。
    代价：每个号 10–15 USD 的本金要多压几周（notebook §11 量化）、不能周转给下一批号，而且审核时钱还在平台上，
    可疑账号可以先暂停提现再核验。这一档用来检验"如果连提现信号也没有了，还剩什么"。
"""
import numpy as np
import pandas as pd

from src.campaign_sim.entities import (DATA_END_S, DAY, LAST_REGISTER_S, PROFILE_COLUMNS, addresses, device_fps,
                                       ips_in, random_prefixes)

MO_SPECS = {
    "device_farm": dict(weight=1.5, per_device=8, ip="proxy", n_prefixes=2, invite="star", per_funder=100,
                        per_collector=150, timing="mechanical", organic=(0.0, 0.0)),
    "proxy_star": dict(weight=1.3, per_device=1, ip="proxy", n_prefixes=1, invite="star", per_funder=None,
                       per_collector=None, timing="jittered", organic=(0.0, 0.0)),
    "chain_invite": dict(weight=1.0, per_device=1, ip="residential", invite="chain", per_funder=200,
                         per_collector=80, timing="mechanical", organic=(0.0, 0.0)),
    "funding_hub": dict(weight=1.2, per_device=1, ip="residential", invite="none", per_funder=100,
                        per_collector=150, timing="jittered", organic=(0.0, 0.0)),
    "fragmented": dict(weight=0.8, per_device=1, device_slip=0.1, ip="residential", invite="none", per_funder=4,
                       per_collector=4, timing="mechanical", organic=(0.0, 0.0)),
    "stealth": dict(weight=0.5, per_device=1, ip="residential", invite="none", per_funder=None,
                    per_collector=None, timing="jittered", organic=(1.5, 0.3)),
    "human_farm": dict(weight=0.7, per_device=1, ip="residential", invite="star", per_funder=None,
                       per_collector=None, timing="human_fast", organic=(0.4, 0.0)),
}
MO_CN = {
    "device_farm": "设备农场（群控/模拟器）", "proxy_star": "代理网段 + 星形邀请", "chain_invite": "链式邀请",
    "funding_hub": "同源资金分发 + 归集", "fragmented": "拆分小组（多分发/归集地址）",
    "stealth": "全面伪装（交易所出入金 + 拟人节奏）", "human_farm": "真人众包（兼职刷单）",
}
# 20 个团伙的手法分布：粗糙的多、高度伪装的少（伪装要花钱：住宅代理、真机、交易所账户都有成本）
RING_PLAN = (["device_farm"] * 4 + ["proxy_star"] * 3 + ["chain_invite"] * 3 + ["funding_hub"] * 4
             + ["fragmented"] * 2 + ["stealth"] * 2 + ["human_farm"] * 2)
SESSION_SIZE = 40  # 脚本一次批量注册的账号数


def ring_sizes(rng, plan, n_sybil, min_size=8):
    """每个团伙的账号数：按手法的相对规模 × 随机波动分配，总数正好等于 n_sybil。"""
    spare = n_sybil - min_size * len(plan)  # 每个团伙先保底 min_size 个，剩下的按相对规模分
    if spare < 0:
        raise ValueError(f"羊毛账号太少（{n_sybil} 个），不够分成 {len(plan)} 个团伙")
    raw = np.array([MO_SPECS[mo]["weight"] for mo in plan]) * rng.lognormal(0, 0.3, len(plan))
    sizes = min_size + np.round(raw / raw.sum() * spare).astype(int)
    sizes[np.argmax(sizes)] += n_sybil - sizes.sum()  # 四舍五入的误差（±几个）记到最大的团伙上
    return sizes


def _register_times(rng, mo, size):
    """注册时间：脚本按批次、每隔几十秒注册一个；众包工人在组织者发任务后几天内陆续注册。"""
    start = rng.uniform(1, 20) * DAY  # 从第 1 天起：头目要提前注册，不能早于活动开始
    if mo == "human_farm":
        reg = start + np.sort(rng.uniform(3_600, 5 * DAY, size))
    else:
        n_sessions = int(np.ceil(size / SESSION_SIZE))
        session_start = start + np.sort(rng.uniform(0, 6, n_sessions)) * DAY
        gap = 45 + rng.uniform(-5, 5, size) if MO_SPECS[mo]["timing"] == "mechanical" else rng.uniform(60, 600, size)
        session = np.arange(size) // SESSION_SIZE
        offsets = np.concatenate([np.cumsum(gap[session == s]) for s in range(n_sessions)])
        reg = session_start[session] + offsets
    if MO_SPECS[mo]["invite"] == "star":  # 头目/组织者先注册（提前几小时到一天）
        reg[0] = reg[1:].min() - rng.uniform(3_600, DAY) if size > 1 else reg[0]
    return np.minimum(reg, LAST_REGISTER_S - size + np.argsort(np.argsort(reg)))


def _one_ring(rng, mo, ring_id, size, pools):
    spec = MO_SPECS[mo]
    reg = _register_times(rng, mo, size)
    order = np.argsort(reg, kind="stable")  # 按注册先后排列：脚本按顺序注册，链式邀请也按这个顺序
    reg = reg[order]
    p = pd.DataFrame({"local": np.arange(size), "reg_s": reg})

    # 设备：轮流用 n 台设备；拆分小组偶尔复用别的小组的手机
    devices = device_fps(rng, int(np.ceil(size / spec["per_device"])))
    p["device_fp"] = devices[np.arange(size) % len(devices)]
    if spec.get("device_slip"):
        slip = np.flatnonzero(rng.random(size) < spec["device_slip"])
        p.loc[slip, "device_fp"] = p["device_fp"].to_numpy()[rng.integers(0, size, len(slip))]

    # 网络：机房/代理网段（少数几个 /24）或住宅代理（每个号一个不同网段）
    prefixes = (rng.choice(random_prefixes(rng, spec["n_prefixes"]), size) if spec["ip"] == "proxy"
                else random_prefixes(rng, size))
    p["ip"], p["ip_prefix24"] = ips_in(rng, prefixes)

    # 邀请结构
    if spec["invite"] == "star":
        p["parent"] = np.where(p["local"] == 0, -1, 0)
    elif spec["invite"] == "chain":
        p["parent"] = np.where(p["local"] % 4 == 0, -1, p["local"] - 1)
    else:
        p["parent"] = -1
    p["channel"] = np.where(p["parent"] < 0, rng.choice(["organic", "ads"], size, p=[0.6, 0.4]), "referral")

    # 充值：卡门槛 10.0–10.5 USD；伪装团伙随机 10–25；众包工人 80% 按组织者要求充 10
    if mo == "stealth":
        p["deposit_usd"] = np.round(rng.uniform(10, 25, size), 2)
    elif mo == "human_farm":
        p["deposit_usd"] = np.where(rng.random(size) < 0.8, np.round(rng.uniform(10, 10.5, size), 2),
                                    np.round(rng.uniform(10, 30, size)))
    else:
        p["deposit_usd"] = np.round(10 + rng.uniform(0, 0.5, size), 2)
    if spec["per_funder"]:  # 分发地址：每 per_funder 个号共用一个
        funders = addresses(rng, int(np.ceil(size / spec["per_funder"])))
        p["fund_from"] = funders[np.arange(size) // spec["per_funder"]]
    else:                   # 从交易所提币：来源是交易所热钱包（超级节点）
        p["fund_from"] = rng.choice(pools["hot_wallets"], size)

    # 提现：归集到少数几个地址（批量、间隔 30 秒）；伪装团伙提到各自的交易所充值地址；众包工人不提现
    p["withdraw_frac"] = 0.97
    if spec["per_collector"]:
        collectors = addresses(rng, int(np.ceil(size / spec["per_collector"])))
        p["withdraw_to"] = collectors[np.arange(size) // spec["per_collector"]]
        p["withdraw_s"] = reg.max() + rng.uniform(1, 3) * DAY + 30 * np.arange(size)
    elif mo in ("stealth", "proxy_star"):  # 提到各自的交易所充值地址（每人一个，看不出归集）
        p["withdraw_to"] = addresses(rng, size)
        p["withdraw_s"] = reg + rng.uniform(1, 6, size) * DAY
    else:
        p["withdraw_to"], p["withdraw_s"] = None, np.nan

    p["timing"] = spec["timing"]
    day0, later = spec["organic"]
    p["n_org_day0"] = rng.poisson(day0, size)
    p["n_org_later"] = (rng.random(size) < later).astype(int)
    tier = rng.choice([1, 2, 3], p=[0.1, 0.3, 0.6])
    p["country_tier"] = np.where(rng.random(size) < 0.8, tier, rng.choice([1, 2, 3], size))
    p["segment"], p["group_id"], p["ring_id"] = mo, ring_id, ring_id
    return p


def simulate_rings(rng, n_sybil, pools, key_start):
    """生成全部羊毛团伙的账号画像（PROFILE_COLUMNS）。团伙编号 R01…R20，手法随机打乱分配。"""
    plan = list(rng.permutation(RING_PLAN))
    sizes = ring_sizes(rng, plan, n_sybil)
    parts = []
    for i, (mo, size) in enumerate(zip(plan, sizes)):
        p = _one_ring(rng, mo, f"R{i + 1:02d}", int(size), pools)
        key_of = np.arange(key_start, key_start + size)
        p["key"] = key_of
        p["inviter_key"] = np.where(p["parent"] < 0, np.nan, key_of[np.maximum(p["parent"], 0)])
        key_start += size
        parts.append(p)
    prof = pd.concat(parts, ignore_index=True)
    prof["is_sybil"], prof["is_hard_negative"] = True, False
    return prof[PROFILE_COLUMNS]


def adapt_rings(rng, prof, delay_cashout=False):
    """红队场景：只改"免费"的行为，绕开行为类规则（卡门槛充值、只领奖、脚本节奏、邀请留存）。

    delay_cashout=True：再把提现推迟到数据截止（活动结束 + 7 天审核期）之后——审核时看不到任何提现。
    不额外消耗随机数，所以除了提现，其余数据和红队场景逐字节相同。
    """
    p = prof.copy()
    n = len(p)
    p["deposit_usd"] = np.round(rng.uniform(10.6, 15, n), 2)            # 多充一点，不再卡 10.0–10.5
    p["n_org_day0"] = 1 + rng.poisson(1.5, n)                            # 随手点几下行情
    p["n_org_later"] = (rng.random(n) < 0.5).astype(int)                 # 一半的号隔天回来看一眼（拉高"留存"）
    p["timing"] = np.where(p["timing"] == "human_fast", "human_fast", "evasive")  # 脚本加长随机等待
    if delay_cashout:
        p["withdraw_s"] = np.where(p["withdraw_to"].notna(), DATA_END_S + DAY, np.nan)  # 审核、发奖之后再提
    return p
