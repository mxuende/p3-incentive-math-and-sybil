"""方法③：无监督异常检测（IsolationForest），作为规则和图谱的补充。

背景：
    规则只能抓"想到过的"作案手法；没有标签时，异常检测可以把"和大多数人不一样"的账号挑出来给人工复核。
    IsolationForest 的直觉：随机切几刀就能被单独切出来的点 = 异常（正常点挤在人群里，要切很多刀）。

它的局限（常见疑问，notebook §6、§11 用结果说明）：
    1. contamination 是"名额"，不是"阈值"：这里固定标出最异常的 5%（2,000 个号）。一个号会不会被标，
       不取决于它本身多可疑，而取决于有多少号比它更极端。所以：
       - 同一种手法，大团伙的号（归集地址收了 150 个号的钱）比小团伙的号（收了 90 个号的钱）更极端，
         前者几乎全被标、后者大多落在名额线以下——攻击者把团伙拆小一点就能掉出名额；
       - 反过来，当羊毛党整体变得"不极端"（例如把提现推迟到审核之后），名额会被真实用户里的长尾填满，
         精确率骤降。名额应该跟着复核人力走，但不能指望它稳定地对准羊毛党。
    2. 常被提到的"掩蔽效应"（一大群相同的异常点互相掩护）在这里并不明显：IsolationForest 每棵树只随机抽
       256 个样本，几百个号的团伙在样本里只剩一两个点——子采样本来就是为了缓解掩蔽（原论文的设计动机）。
       这份数据里最密集、最同质的设备农场反而 100% 被标出来，因为它在好几个特征上都处于极端。
    3. 它找的是"稀少"的点：一个信号如果有 6% 的账号都具备（例如"充值后很快全部提走"），它就不稀少，
       IsolationForest 不会因为它把全面伪装团伙挑出来——这类信号要写成规则。
    4. 它只会给出"异常程度"，不会告诉你为什么；拦截前仍需要规则或人工给出理由。
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

import config

ANOMALY_SHARE = 0.05  # 每场活动最多拿出 5% 的账号做人工复核/拦截
LOG_FEATURES = ["reg_to_deposit_s", "task_to_draw_s", "deposit_usd", "device_degree", "reg_burst_ip24",
                "fund_src_degree", "payout_degree", "n_invitees", "n_organic"]  # 长尾分布：先取 log 再进模型
PLAIN_FEATURES = ["returned", "cashout_ratio_7d"]  # 本身就在 0–1 附近，不取 log


def anomaly_matrix(features):
    """模型输入：长尾特征取 log(1+x)；缺失值（没充值、没抽奖的人）填中位数，即"不提供异常信息"。"""
    x = np.log1p(features[LOG_FEATURES].astype(float).clip(lower=0))
    x = x.fillna(x.median())
    for column in PLAIN_FEATURES:
        x[column] = features[column].astype(float)
    return x


def detect_anomalies(features, share=ANOMALY_SHARE, seed=config.SEED):
    """返回 DataFrame（index = account_id）：anomaly_score（越大越异常）、flag（最异常的 share 比例）。"""
    x = anomaly_matrix(features)
    model = IsolationForest(n_estimators=300, contamination=share, random_state=seed)
    model.fit(x)
    out = pd.DataFrame(index=features.index)
    out["anomaly_score"] = -model.score_samples(x)  # sklearn 的分数越小越异常，取负号让"越大越异常"
    out["flag"] = model.predict(x) == -1
    return out
