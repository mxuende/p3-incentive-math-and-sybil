"""把账号画像变成具体事件：注册、首充（链上转入）、完成任务、抽奖、自然行为、提现。

背景：
    检测方法看到的只有事件日志，看不到"这个号是谁在操控"。所以画像里的行为计划
    （脚本节奏还是真人节奏、充多少、从哪打钱、提到哪）都要落成和真实埋点一样的事件。

行为节奏（timing）——安全里叫"行为时序特征"，是区分脚本和真人最直接的信号之一：
    human       真人：注册后几十分钟才首充（中位数 40 分钟），完成任务后几分钟才去抽奖
    human_fast  被要求"快点做完"的真人（众包工人）：首充中位数 10 分钟，抽奖中位数 1 分钟
    jittered    加了随机抖动的脚本：首充 2–30 分钟均匀随机，抽奖 10–120 秒
    mechanical  不加掩饰的脚本：首充 90±2 秒，抽奖 4 秒左右——间隔几乎是常数
    evasive     红队场景里"学乖了"的脚本：首充 7–50 分钟、抽奖 40–400 秒随机，刻意避开"脚本节奏"规则
"""
import numpy as np
import pandas as pd

import config
from src.campaign_sim.entities import DATA_END_S, DAY, TASK_DEADLINE_S, fit_in_window
from src.campaign_sim.rewards import draw_entitlements, sample_prizes

ORGANIC_ACTIONS = ["view_market", "swap", "transfer", "stake", "dapp_connect"]  # 与奖励无关的产品使用行为
ORGANIC_PROBS = [0.40, 0.25, 0.20, 0.10, 0.05]


def _delays(rng, timing, kind):
    """按行为节奏生成时间间隔（秒）。kind = deposit（注册→首充）或 draw（获得抽奖→去抽）。"""
    n = len(timing)
    if kind == "deposit":
        options = {"human": np.clip(rng.lognormal(np.log(2_400), 1.5, n), 30, 5 * DAY),
                   "human_fast": np.clip(rng.lognormal(np.log(600), 0.8, n), 30, DAY),
                   "jittered": rng.uniform(120, 1_800, n),
                   "mechanical": 90 + rng.normal(0, 2, n),
                   "evasive": rng.uniform(400, 3_000, n)}
    else:
        options = {"human": np.clip(rng.lognormal(np.log(480), 1.2, n), 5, 3 * DAY - 60),
                   "human_fast": np.clip(rng.lognormal(np.log(60), 0.8, n), 3, DAY),
                   "jittered": rng.uniform(10, 120, n),
                   "mechanical": 4 + np.abs(rng.normal(0, 0.5, n)),
                   "evasive": rng.uniform(40, 400, n)}
    out = np.full(n, np.nan)
    for name, values in options.items():  # 每种节奏都生成一遍再按掩码挑选：随机数的消耗顺序固定，结果可复现
        out = np.where(timing == name, values, out)
    return out


def simulate_events(rng, prof):
    """prof：账号画像（PROFILE_COLUMNS）。返回 activity、funding、withdrawals 三张表（时间为秒、账号为 key）。"""
    key = prof["key"].to_numpy()
    reg = prof["reg_s"].to_numpy(dtype=float)
    timing = prof["timing"].to_numpy()
    deposit = prof["deposit_usd"].to_numpy(dtype=float)

    # 1. 首充（链上转入）：必须在活动期内
    dep_s = fit_in_window(rng, reg, _delays(rng, timing, "deposit"), TASK_DEADLINE_S)
    has_dep = ~np.isnan(deposit)
    funding = pd.DataFrame({"from_address": prof["fund_from"].to_numpy()[has_dep], "key": key[has_dep],
                            "ts": dep_s[has_dep], "amount_usd": deposit[has_dep]})

    # 2. 新人任务：首充 ≥ 门槛，系统确认到账（20–120 秒）后记为完成
    done = has_dep & (deposit >= config.TASK_MIN_DEPOSIT_USD)
    task_s = dep_s + rng.uniform(20, 120, len(key))
    events = [pd.DataFrame({"key": key, "ts": reg, "action": "register"}),
              pd.DataFrame({"key": key[done], "ts": task_s[done], "action": "task_complete"})]

    # 3. 抽奖：资格按活动规则发放；拿到资格的时间 = 触发人完成任务、且自己也完成任务之后
    ent = draw_entitlements(pd.DataFrame({"account_id": key, "inviter_id": prof["inviter_key"].astype("Int64")}),
                            key[done])
    task_of = pd.Series(task_s, index=key)
    earned = np.maximum(ent["trigger_id"].map(task_of).to_numpy(), ent["recipient_id"].map(task_of).to_numpy())
    timing_of = pd.Series(timing, index=key)
    draw_s = earned + _delays(rng, ent["recipient_id"].map(timing_of).to_numpy(), "draw")
    events.append(pd.DataFrame({"key": ent["recipient_id"].to_numpy(), "ts": draw_s, "action": "draw",
                                "reward_usd": sample_prizes(rng, len(ent))}))

    # 4. 自然行为：注册当天（3 小时内）+ 之后几天（1–10 天后，超出数据截止时间的看不到）
    n0 = prof["n_org_day0"].to_numpy()
    n1 = prof["n_org_later"].to_numpy()
    org_key = np.concatenate([np.repeat(key, n0), np.repeat(key, n1)])
    org_ts = np.concatenate([np.repeat(reg, n0) + rng.uniform(0, 3 * 3_600, n0.sum()),
                             np.repeat(reg, n1) + rng.uniform(1, 10, n1.sum()) * DAY])
    events.append(pd.DataFrame({"key": org_key, "ts": org_ts,
                                "action": rng.choice(ORGANIC_ACTIONS, len(org_key), p=ORGANIC_PROBS)}))
    activity = pd.concat(events, ignore_index=True)
    activity["reward_usd"] = activity["reward_usd"].fillna(0.0)
    activity = activity[activity["ts"] < DATA_END_S]

    # 5. 提现：至少在首充 10 分钟之后；超出数据截止时间的看不到
    w = prof["withdraw_to"].notna().to_numpy() & has_dep
    w_s = np.maximum(prof["withdraw_s"].to_numpy(dtype=float), dep_s + 600)
    withdrawals = pd.DataFrame({"key": key[w], "ts": w_s[w], "to_address": prof["withdraw_to"].to_numpy()[w],
                                "amount_usd": np.round(deposit[w] * prof["withdraw_frac"].to_numpy(dtype=float)[w], 2)})
    withdrawals = withdrawals[withdrawals["ts"] < DATA_END_S]
    return activity, funding, withdrawals
