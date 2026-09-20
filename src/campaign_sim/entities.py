"""模拟器的公共零件：时间窗口、设备指纹、IP、链上地址。

背景：
    真实用户和羊毛党在"用什么资源"上的差别，就是识别的依据。这里统一生成这些资源，
    让 legit.py（真实用户）和 rings.py（羊毛团伙）用同一套"世界"：
      - 交易所热钱包：很多真实用户从交易所提币到钱包，链上看到的来源是交易所的热钱包地址，
        一个地址给成千上万人打钱——它是"超级节点"，不能当成团伙证据；
      - 运营商 CGNAT 网段：手机网络里大量陌生人共用同一批出口 IP，同一个 /24 下可能有上百个真实用户。
    模拟内部的时间一律用"距活动开始的秒数"（整数），最后统一转换成 UTC 时间戳。
"""
import numpy as np

import config

DAY = 86_400
CAMPAIGN_S = config.CAMPAIGN_DAYS * DAY                        # 活动期结束（秒）
DATA_END_S = (config.CAMPAIGN_DAYS + config.OBSERVE_DAYS) * DAY  # 数据截止（活动结束 + 观察期）
LAST_REGISTER_S = CAMPAIGN_S - 3_600                            # 最晚注册时间：留 1 小时完成新人任务
TASK_DEADLINE_S = CAMPAIGN_S - 300                              # 首充最晚时间：确保任务在活动期内完成

N_HOT_WALLETS = 12        # 交易所热钱包个数
N_CARRIER_PREFIXES = 120  # 运营商 CGNAT 出口网段个数
# 真实用户的上线时间（UTC 小时）分布：凌晨少、午后到夜间多（只用于让数据更自然，不作为检测特征）
HOUR_WEIGHTS = np.array([3, 2, 1, 1, 1, 1, 2, 3, 4, 5, 5, 6, 7, 7, 7, 7, 8, 8, 9, 9, 9, 8, 6, 4], dtype=float)
HOUR_WEIGHTS /= HOUR_WEIGHTS.sum()

# "账号画像"表的列：legit.py 和 rings.py 都产出这张表（一行 = 一个账号的属性 + 行为计划），
# events.py 再按计划生成具体的事件。key 是临时编号，最后按注册先后换成正式的 account_id。
PROFILE_COLUMNS = [
    "key", "inviter_key", "reg_s", "device_fp", "ip", "ip_prefix24", "channel", "country_tier",
    "is_sybil", "ring_id", "is_hard_negative", "segment", "group_id",   # 标准答案（只用于评估）
    "timing",                     # 行为节奏：human / human_fast / jittered / mechanical
    "deposit_usd", "fund_from",   # 首充金额（NaN = 没充值）和资金来源地址
    "n_org_day0", "n_org_later",  # 自然行为次数：注册当天 / 之后几天
    "withdraw_to", "withdraw_s", "withdraw_frac",  # 提现地址、时间、提走首充的比例（None/NaN = 不提现）
]


def addresses(rng, n):
    """n 个随机的链上地址（0x + 40 位十六进制）。"""
    parts = rng.integers(0, 2**63, size=(n, 3))
    return np.array([f"0x{a:016x}{b:016x}{c % 2**32:08x}" for a, b, c in parts], dtype=object)


def device_fps(rng, n):
    """n 个随机的设备指纹（真实系统里是对机型、系统、屏幕等参数的哈希）。"""
    return np.array([f"fp_{x:016x}" for x in rng.integers(0, 2**63, size=n)], dtype=object)


def random_prefixes(rng, n):
    """n 个随机的 /24 网段前缀 "a.b.c"（避开 127 回环段）。"""
    a = rng.integers(11, 224, size=n)
    a[a == 127] = 128
    b, c = rng.integers(0, 256, size=n), rng.integers(0, 256, size=n)
    return np.array([f"{x}.{y}.{z}" for x, y, z in zip(a, b, c)], dtype=object)


def ips_in(rng, prefixes):
    """给每个前缀随机配一个主机号 → 完整 IP；同时返回 /24 网段写法 "a.b.c.0/24"。"""
    prefixes = np.asarray(prefixes, dtype=object)
    hosts = rng.integers(1, 255, size=len(prefixes))
    ips = np.array([f"{p}.{h}" for p, h in zip(prefixes, hosts)], dtype=object)
    return ips, np.array([f"{p}.0/24" for p in prefixes], dtype=object)


def make_pools(rng):
    """整个模拟共用的公共资源池。"""
    return {"hot_wallets": addresses(rng, N_HOT_WALLETS), "carrier_prefixes": random_prefixes(rng, N_CARRIER_PREFIXES)}


def human_register_times(rng, n, launch_share=0.2):
    """真实用户的注册时间（秒）：活动头 3 天有一波上线热度，其余均匀分布；一天内按 HOUR_WEIGHTS。"""
    day = np.where(rng.random(n) < launch_share, rng.integers(0, 3, n), rng.integers(0, config.CAMPAIGN_DAYS, n))
    hour = rng.choice(24, size=n, p=HOUR_WEIGHTS)
    s = day * DAY + hour * 3_600 + rng.integers(0, 3_600, n)
    return np.minimum(s, LAST_REGISTER_S)


def fit_in_window(rng, start_s, delay_s, end_s):
    """start + delay 超出截止时间的，改成在剩余时间内均匀随机——事件不丢，也不会全挤在截止那一刻。"""
    start_s = np.asarray(start_s, dtype=float)
    delay_s = np.asarray(delay_s, dtype=float)
    room = np.maximum(end_s - start_s, 1.0)
    late = start_s + delay_s >= end_s
    delay_s = np.where(late, rng.random(len(start_s)) * room, delay_s)
    return start_s + delay_s
