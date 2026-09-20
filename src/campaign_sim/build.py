"""一键生成模拟活动数据：画像 → 事件 → 正式的表 → DuckDB（data/campaign.duckdb）+ 样例 CSV（data/sample/）。

背景：
    后面的 SQL、检测、Excel、看板都从同一个数据库取数。这里负责把模拟结果整理成"和真实业务库一样"的表：
      main.accounts / activity / wallet_funding / withdrawals   —— 检测方法只能用这 4 张表
      gt.labels / gt.segments                                     —— 标准答案，只用于评估（放在单独的 schema 里，
                                                                     防止不小心拿答案当特征 = 数据泄漏）
    账号 id 按注册先后自增（和真实系统一样），所以 id 本身不泄露"谁是羊毛党"。
    所有时间都是 UTC，精确到秒。

用法：python -m src.campaign_sim.build      （同一个种子，重跑结果完全一样，可以安全覆盖）
"""
import duckdb
import numpy as np
import pandas as pd

import config
from src.campaign_sim.events import simulate_events
from src.campaign_sim.legit import simulate_legit
from src.campaign_sim.entities import make_pools
from src.campaign_sim.rings import RING_PLAN, adapt_rings, simulate_rings

START = pd.Timestamp(config.CAMPAIGN_START_UTC)
ACTION_ORDER = {"register": 0, "task_complete": 1, "draw": 2}  # 同一秒内的事件按业务顺序排
# 表结构（也是数据字典的权威版本，docs/data_dictionary.md 与此一致）
DDL = {
    "accounts": "account_id BIGINT PRIMARY KEY, register_ts TIMESTAMP NOT NULL, device_fp VARCHAR NOT NULL, "
                "ip VARCHAR NOT NULL, ip_prefix24 VARCHAR NOT NULL, inviter_id BIGINT, channel VARCHAR NOT NULL, "
                "country_tier INTEGER NOT NULL",
    "activity": "account_id BIGINT NOT NULL, ts TIMESTAMP NOT NULL, action VARCHAR NOT NULL, reward_usd DOUBLE NOT NULL",
    "wallet_funding": "from_address VARCHAR NOT NULL, to_account_id BIGINT NOT NULL, ts TIMESTAMP NOT NULL, "
                      "amount_usd DOUBLE NOT NULL",
    "withdrawals": "account_id BIGINT NOT NULL, ts TIMESTAMP NOT NULL, to_address VARCHAR NOT NULL, "
                   "amount_usd DOUBLE NOT NULL",
    "labels": "account_id BIGINT PRIMARY KEY, is_sybil BOOLEAN NOT NULL, ring_id VARCHAR, "
              "is_hard_negative BOOLEAN NOT NULL",
    "segments": "account_id BIGINT PRIMARY KEY, segment VARCHAR NOT NULL, group_id VARCHAR",
}
DB_NAME = {"labels": "gt.labels", "segments": "gt.segments"}  # 其余表在默认的 main schema
SORT_KEYS = {"accounts": ["account_id"], "activity": ["ts", "account_id", "_rank", "action"],
             "wallet_funding": ["ts", "to_account_id"], "withdrawals": ["ts", "account_id"],
             "labels": ["account_id"], "segments": ["account_id"]}


def _ts(seconds):
    """距活动开始的秒数 → UTC 时间戳（去掉小数秒）。"""
    return START + pd.to_timedelta(np.floor(np.asarray(seconds, dtype=float)).astype("int64"), unit="s")


def simulate_campaign(n_accounts=config.SIM_N_ACCOUNTS, seed=config.SEED, adaptive=False, delay_cashout=False):
    """模拟整场活动，返回 6 张表（dict：表名 → DataFrame）。同一个 seed 结果完全相同。

    adaptive=True：红队场景——同一批真实用户、同样的团伙基础设施，但羊毛党改掉了"免费"的行为特征。
    delay_cashout=True（只能和 adaptive=True 一起用）：红队再加一招，把提现推迟到审核之后（要付资金占用的代价）。
    """
    if delay_cashout and not adaptive:
        raise ValueError("delay_cashout 是红队场景的加强版，需要同时设置 adaptive=True")
    assert len(RING_PLAN) == config.SIM_N_RINGS, "团伙手法表 RING_PLAN 的长度要等于 SIM_N_RINGS"
    # 每个环节用独立的随机数流：红队场景只改羊毛党时，真实用户的数据一个字节都不变
    rng_pools, rng_legit, rng_rings, rng_adapt, rng_ev_legit, rng_ev_rings = np.random.default_rng(seed).spawn(6)
    n_sybil = round(n_accounts * config.SIM_SYBIL_SHARE)
    n_hard = round(n_accounts * config.SIM_HARD_NEGATIVE_SHARE)
    pools = make_pools(rng_pools)
    legit = simulate_legit(rng_legit, n_accounts - n_sybil - n_hard, n_hard, pools)
    rings = simulate_rings(rng_rings, n_sybil, pools, key_start=len(legit))
    if adaptive:
        rings = adapt_rings(rng_adapt, rings, delay_cashout=delay_cashout)
    prof = pd.concat([legit, rings], ignore_index=True)
    # 真实用户和羊毛党之间没有邀请关系，可以分开生成事件再合并
    parts = [simulate_events(rng_ev_legit, legit), simulate_events(rng_ev_rings, rings)]
    activity, funding, withdrawals = (pd.concat([a, b], ignore_index=True) for a, b in zip(*parts))

    # 正式账号 id：按注册先后从 1 开始自增
    prof = prof.sort_values(["reg_s", "key"], kind="stable").reset_index(drop=True)
    prof["account_id"] = np.arange(1, len(prof) + 1)
    id_of = pd.Series(prof["account_id"].to_numpy(), index=prof["key"].to_numpy())

    tables = {
        "accounts": pd.DataFrame({
            "account_id": prof["account_id"], "register_ts": _ts(prof["reg_s"]), "device_fp": prof["device_fp"],
            "ip": prof["ip"], "ip_prefix24": prof["ip_prefix24"],
            "inviter_id": prof["inviter_key"].map(id_of).astype("Int64"),
            "channel": prof["channel"], "country_tier": prof["country_tier"].astype("int64")}),
        "activity": pd.DataFrame({
            "account_id": activity["key"].map(id_of), "ts": _ts(activity["ts"]), "action": activity["action"],
            "reward_usd": activity["reward_usd"].astype(float), "_rank": activity["action"].map(ACTION_ORDER).fillna(3)}),
        "wallet_funding": pd.DataFrame({
            "from_address": funding["from_address"], "to_account_id": funding["key"].map(id_of),
            "ts": _ts(funding["ts"]), "amount_usd": funding["amount_usd"].astype(float)}),
        "withdrawals": pd.DataFrame({
            "account_id": withdrawals["key"].map(id_of), "ts": _ts(withdrawals["ts"]),
            "to_address": withdrawals["to_address"], "amount_usd": withdrawals["amount_usd"].astype(float)}),
        "labels": pd.DataFrame({
            "account_id": prof["account_id"], "is_sybil": prof["is_sybil"].astype(bool),
            "ring_id": prof["ring_id"], "is_hard_negative": prof["is_hard_negative"].astype(bool)}),
        "segments": pd.DataFrame({
            "account_id": prof["account_id"], "segment": prof["segment"], "group_id": prof["group_id"]}),
    }
    for name, df in tables.items():
        df = df.sort_values(SORT_KEYS[name], kind="stable").reset_index(drop=True)
        tables[name] = df.drop(columns="_rank") if "_rank" in df else df
    return tables


def write_campaign_db(tables, path=config.CAMPAIGN_DB_PATH):
    """写入 DuckDB。先删除旧文件再重建，重复运行结果一致。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    for old in [path, path.with_name(path.name + ".wal")]:
        old.unlink(missing_ok=True)
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE SCHEMA IF NOT EXISTS gt")
        for name, columns in DDL.items():
            table = DB_NAME.get(name, name)
            con.execute(f"CREATE TABLE {table} ({columns})")
            con.register("frame", tables[name])
            con.execute(f"INSERT INTO {table} SELECT * FROM frame")
            con.unregister("frame")


def load_campaign(path=config.CAMPAIGN_DB_PATH):
    """从 DuckDB 读回 6 张表（与 simulate_campaign 的结果逐值相同）。"""
    tables = {}
    with duckdb.connect(str(path), read_only=True) as con:
        for name in DDL:
            order = ", ".join(k for k in SORT_KEYS[name] if k != "_rank")
            if name == "activity":  # 与 simulate_campaign 相同的排序：同一秒内按业务顺序
                order = ("ts, account_id, CASE action WHEN 'register' THEN 0 WHEN 'task_complete' THEN 1 "
                         "WHEN 'draw' THEN 2 ELSE 3 END, action")
            tables[name] = con.sql(f"SELECT * FROM {DB_NAME.get(name, name)} ORDER BY {order}").df()
    tables["accounts"]["inviter_id"] = tables["accounts"]["inviter_id"].astype("Int64")
    for name, column in [("labels", "ring_id"), ("segments", "group_id")]:
        tables[name][column] = tables[name][column].astype(object).where(tables[name][column].notna(), None)
    return tables


def write_samples(tables, sample_dir=config.SAMPLE_DIR, max_rows=1000):
    """导出一份小样例（每张表 ≤ 1000 行）：1 个家庭、1 个宿舍、2 个团伙的前 12 个号、40 个普通用户。"""
    seg = tables["segments"]
    picks = []
    for kind in ["household", "dorm"]:
        first_group = seg.loc[seg["segment"] == kind, "group_id"].min()
        picks.append(seg.loc[seg["group_id"] == first_group, "account_id"])
    for mo in ["device_farm", "human_farm"]:
        first_ring = seg.loc[seg["segment"] == mo, "group_id"].min()
        picks.append(seg.loc[seg["group_id"] == first_ring, "account_id"].head(12))
    normal = seg.loc[seg["segment"] == "normal", "account_id"]
    picks.append(normal.sample(40, random_state=config.SEED))
    ids = set(pd.concat(picks))

    sample_dir.mkdir(parents=True, exist_ok=True)
    id_column = {"wallet_funding": "to_account_id"}
    file_name = {"labels": "gt_labels.csv", "segments": "gt_segments.csv"}
    for name, df in tables.items():
        part = df[df[id_column.get(name, "account_id")].isin(ids)].head(max_rows)
        part.to_csv(sample_dir / file_name.get(name, f"{name}.csv"), index=False, encoding="utf-8",
                    date_format="%Y-%m-%d %H:%M:%S")


def build_campaign_db(path=config.CAMPAIGN_DB_PATH, sample_dir=config.SAMPLE_DIR, seed=config.SEED):
    """模拟 + 写库 + 导出样例，返回 6 张表。"""
    tables = simulate_campaign(seed=seed)
    write_campaign_db(tables, path)
    write_samples(tables, sample_dir)
    return tables


if __name__ == "__main__":
    result = build_campaign_db()
    print({name: len(df) for name, df in result.items()})
