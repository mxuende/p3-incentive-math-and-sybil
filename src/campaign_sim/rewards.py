"""活动规则：谁能拿到几次抽奖、每次抽奖抽到什么。

背景：
    "拦截羊毛党能省多少钱"必须按活动规则算，不能拍脑袋。规则（与激励数学部分的示例活动完全相同）：
      1. 新人任务：注册后首充 ≥ 10 USD → 送 1 次抽奖；
      2. 邀请返佣：被邀请人完成新人任务 → 邀请人再得 1 次抽奖；
         只奖励前 3 层裂变（邀请人在第 0、1、2 层），邀请人自己也必须完成过新人任务（有邀请资格）。
    模拟器用这里的函数"发"抽奖，评估模块用同一套函数算"拦截后少发了多少"，保证两边口径一致。
"""
import numpy as np
import pandas as pd

import config

PRIZE_VALUES = np.array([value for _, value, _ in config.CAMPAIGN_PRIZES] + [0.0])  # 最后一格 = 谢谢参与
PRIZE_PROBS = np.array([prob for _, _, prob in config.CAMPAIGN_PRIZES]
                       + [1 - sum(prob for _, _, prob in config.CAMPAIGN_PRIZES)])


def invite_levels(account_ids, inviter_ids):
    """每个账号在邀请树里的层级：没有邀请人 = 第 0 层（种子），否则 = 邀请人的层级 + 1。

    做法：先把种子标成 0，然后一轮一轮往下推——每一轮，邀请人层级已知的账号就能确定自己的层级。
    邀请树有几层就推几轮（不用递归，几万个账号也很快）。
    """
    ids = pd.Series(list(account_ids))
    inviters = pd.Series(list(inviter_ids), dtype="Float64")  # 可以有空值的数字列
    level = pd.Series(np.nan, index=ids.to_numpy())
    level[inviters.isna().to_numpy()] = 0
    while level.isna().any():
        known = level.dropna()
        inviter_level = inviters.map(known).to_numpy(dtype=float, na_value=np.nan)  # 邀请人的层级（未知 = NaN）
        newly = np.isnan(level.to_numpy()) & ~np.isnan(inviter_level)
        if not newly.any():
            raise ValueError("邀请关系里有环或者引用了不存在的邀请人")
        level[newly] = inviter_level[newly] + 1
    return level.astype(int).to_numpy()


def draw_entitlements(accounts, task_done_ids):
    """按活动规则列出每一次抽奖资格：一行 = 一次抽奖。

    参数：
        accounts: 至少含 account_id、inviter_id 两列
        task_done_ids: 完成了新人任务的账号 id
    返回 DataFrame：recipient_id（谁拿到这次抽奖）、trigger_id（因为谁完成任务而发）、kind（task / invite）
    """
    done = set(pd.Series(list(task_done_ids)).tolist())
    acc = accounts[["account_id", "inviter_id"]].copy()
    acc["level"] = invite_levels(acc["account_id"], acc["inviter_id"])
    acc["done"] = acc["account_id"].isin(done)

    task = acc.loc[acc["done"], ["account_id"]].assign(trigger_id=lambda d: d["account_id"], kind="task")
    task = task.rename(columns={"account_id": "recipient_id"})

    # 邀请奖励：被邀请人完成任务 + 邀请人在前 3 层（层级 < 3）+ 邀请人自己也完成了任务
    level_of = acc.set_index("account_id")["level"]
    done_of = acc.set_index("account_id")["done"]
    invited = acc[acc["done"] & acc["inviter_id"].notna()].copy()
    inviter = invited["inviter_id"].astype("int64")
    ok = (inviter.map(level_of) < config.REFERRAL_MAX_LEVELS) & inviter.map(done_of).astype(bool)
    invite = pd.DataFrame({"recipient_id": inviter[ok].to_numpy(),
                           "trigger_id": invited.loc[ok, "account_id"].to_numpy(), "kind": "invite"})

    out = pd.concat([task[["recipient_id", "trigger_id", "kind"]], invite], ignore_index=True)
    out[["recipient_id", "trigger_id"]] = out[["recipient_id", "trigger_id"]].astype("int64")
    return out


def sample_prizes(rng, n):
    """按激励数学部分的奖池概率抽 n 次奖，返回每次奖品的平台成本（USD）。"""
    return rng.choice(PRIZE_VALUES, size=n, p=PRIZE_PROBS)
