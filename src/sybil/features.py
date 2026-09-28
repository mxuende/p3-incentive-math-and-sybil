"""账号级特征：把原始的注册、设备、IP、资金、行为记录，加工成规则和模型能用的数字。

背景：
    风控规则和异常检测都需要"每个账号一行"的特征表。每个特征背后都有一个安全/反作弊上的理由：

    关联类（这个账号和别人共用了什么资源？）
      device_degree      同一设备指纹下有几个账号。正常人一台手机一个号；群控/模拟器农场一台挂很多号。
      reg_burst_ip24     同一 /24 网段、前后 30 分钟内注册了几个账号（含自己）。脚本批量注册会在短时间内集中爆发；
                         只看"同网段"不够，手机网络 CGNAT 会让很多陌生人共用网段，所以要叠加"时间集中"。
      fund_src_degree    给这个账号打钱的地址一共给多少个账号打过钱（扇出）。羊毛党要先给每个小号转 gas/充值。
      payout_degree      这个账号提现去的地址一共收过多少个账号的钱（扇入）。薅完要"归集"到同一个地址。
      n_invitees / invitee_retention          这个人邀请了几个人、被邀请人 24 小时后还回来的比例（邀请质量）。
      inviter_n_invitees / inviter_invitee_retention   同上，但看的是"邀请我的那个人"。
    行为类（这个账号像不像真人？）
      reg_to_deposit_s   注册到首充用了几秒。脚本几十秒就完成；真人要找入口、看说明、转账，通常几十分钟。
      task_to_draw_s     完成任务到第一次抽奖用了几秒。脚本几秒就点；真人一般过几分钟才看到。
      n_organic          与奖励无关的"自然行为"次数（看行情、兑换、转账……）。只领奖不使用产品是典型羊毛特征。
      returned           24 小时后是否回来过（任何行为都算）。
      deposit_usd        首充金额。羊毛党卡着门槛充 10.0x USD，多一分都不愿意。
      cashout_ratio_7d   首充后 7 天内提走的钱 ÷ 同期充进来的钱（"充值 → 领奖 → 提走"）。
                         对自己出本金的批量账号，在复核窗口内必须把钱拿走才算赚到；推迟提现会让资金周转变慢
                         （见 outputs/tables/sybil_delay_cost.csv）。但它不是所有羊毛党都有的信号：
                         真人众包领奖就走、本来就不提现；愿意推迟提现的团伙，审核时也看不到提现。
                         真人充值是为了用（交易、质押），一周内几乎全部提走的人不到 1%。
                         【自查复盘后补充】第一版没有这个特征，自查复盘时发现"全面伪装"团伙在这里有明显破绽后才加上，
                         见 docs/simulation_assumptions.md §6。
"""
import numpy as np
import pandas as pd

BURST_WINDOW_S = 30 * 60          # 批量注册的时间窗：前后 30 分钟
RETURN_AFTER_S = 24 * 3600        # "回来了" = 注册 24 小时之后还有行为
REWARD_ACTIONS = {"register", "task_complete", "draw"}  # 这些是领奖流程本身，其余都算自然行为
CASHOUT_WINDOW_S = 7 * 24 * 3600  # "充值后多久提走"的观察窗口：7 天 = 活动结束到统一发奖之间的审核期


def _to_seconds(ts):
    """时间戳 → 从 1970 年起的秒数（整数），方便做加减和窗口计数。"""
    return pd.Series(ts).to_numpy().astype("datetime64[s]").astype("int64")


def burst_counts(groups, ts, window_s=BURST_WINDOW_S):
    """每行：同一组（如同一 /24 网段）里、时间在 ±window_s 秒内的行数（含自己）。

    技巧：把"组编号 × 10^10 + 秒数"拼成一个数再排序，不同组之间隔得足够远，
    一次 searchsorted 就能同时数完所有组的窗口，不需要逐组循环。
    """
    codes = pd.factorize(pd.Series(groups))[0].astype("int64")
    key = codes * 10**10 + _to_seconds(ts)
    order = np.sort(key)
    return np.searchsorted(order, key + window_s, side="right") - np.searchsorted(order, key - window_s, side="left")


def cashout_ratios(funding, withdrawals, account_ids, window_s=CASHOUT_WINDOW_S):
    """每个账号：首充之后 window_s 秒内（含边界）提现总额 ÷ 同一窗口内的充值总额。没充值 = 0。

    分母用窗口内的全部充值而不只是第一笔：先充 10、再充 30、提走 10 的人只提走了 25%，不算"跑路"。
    """
    ids = pd.Index(list(account_ids))
    start = funding.groupby("to_account_id")["ts"].min()                     # 首充时间
    end = start + pd.Timedelta(seconds=window_s)
    fund_in = funding[funding["ts"] <= funding["to_account_id"].map(end)]
    paid_in = fund_in.groupby("to_account_id")["amount_usd"].sum()
    w_start, w_end = withdrawals["account_id"].map(start), withdrawals["account_id"].map(end)
    in_window = (withdrawals["ts"] >= w_start) & (withdrawals["ts"] <= w_end)  # 没充值的人 map 出 NaT → False
    paid_out = withdrawals[in_window].groupby("account_id")["amount_usd"].sum()
    ratio = (paid_out.reindex(ids, fill_value=0.0) / paid_in.reindex(ids)).fillna(0.0)
    return ratio.astype(float)


def build_features(accounts, activity, funding, withdrawals):
    """返回特征表：index = account_id（顺序与 accounts 一致），每列一个特征（含义见文件开头）。"""
    acc = accounts.set_index("account_id")
    f = pd.DataFrame(index=acc.index)

    # ---------- 关联类 ----------
    f["device_degree"] = acc.groupby("device_fp")["device_fp"].transform("size")
    f["reg_burst_ip24"] = burst_counts(acc["ip_prefix24"], acc["register_ts"])

    fan_out = funding.groupby("from_address")["to_account_id"].nunique()      # 每个资金地址给几个账号打过钱
    src_deg = funding.assign(d=funding["from_address"].map(fan_out)).groupby("to_account_id")["d"].max()
    f["fund_src_degree"] = src_deg.reindex(f.index, fill_value=0)
    fan_in = withdrawals.groupby("to_address")["account_id"].nunique()        # 每个提现地址收过几个账号的钱
    pay_deg = withdrawals.assign(d=withdrawals["to_address"].map(fan_in)).groupby("account_id")["d"].max()
    f["payout_degree"] = pay_deg.reindex(f.index, fill_value=0)

    # ---------- 行为类 ----------
    first_fund = funding.sort_values("ts").groupby("to_account_id")[["ts", "amount_usd"]].first()
    deposit_ts = first_fund["ts"].reindex(f.index)
    f["reg_to_deposit_s"] = (deposit_ts - acc["register_ts"]).dt.total_seconds()
    f["deposit_usd"] = first_fund["amount_usd"].reindex(f.index)
    f["cashout_ratio_7d"] = cashout_ratios(funding, withdrawals, f.index).to_numpy()

    task_ts = activity[activity["action"] == "task_complete"].groupby("account_id")["ts"].min().reindex(f.index)
    draw_ts = activity[activity["action"] == "draw"].groupby("account_id")["ts"].min().reindex(f.index)
    f["task_to_draw_s"] = (draw_ts - task_ts).dt.total_seconds()  # 抽奖只能在完成任务之后，第一次抽奖就是任务奖励

    organic = activity[~activity["action"].isin(REWARD_ACTIONS)]
    f["n_organic"] = organic.groupby("account_id").size().reindex(f.index, fill_value=0)
    since_reg = (activity["ts"] - activity["account_id"].map(acc["register_ts"])).dt.total_seconds()
    came_back = activity.loc[since_reg >= RETURN_AFTER_S, "account_id"].unique()
    f["returned"] = f.index.isin(came_back)

    # ---------- 邀请质量（真实 KOL 的粉丝会留下来用产品；众包刷单的人领完奖就走） ----------
    inviter = acc["inviter_id"]
    has_inviter = inviter.notna()
    by_inviter = f.loc[has_inviter, "returned"].groupby(inviter[has_inviter].astype("int64"))
    f["n_invitees"] = by_inviter.size().reindex(f.index, fill_value=0)
    f["invitee_retention"] = by_inviter.mean().reindex(f.index)          # 没邀请过人 = NaN（不是 0）
    inviter_ids = inviter.astype("Float64")
    f["inviter_n_invitees"] = inviter_ids.map(f["n_invitees"]).fillna(0).astype("int64")
    f["inviter_invitee_retention"] = inviter_ids.map(f["invitee_retention"]).astype(float)
    return f
