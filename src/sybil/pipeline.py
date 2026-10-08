"""把三种方法串起来，给出两种"自动拦截 + 人工复核"的处置方案。

背景：
    三种方法各有盲区：规则抓"想到过的套路"，图谱抓"有关联的团伙"，异常检测抓"和大多数人不一样的号"。
    上线时要决定的不是"用哪个方法"，而是**每个账号怎么处置**——安全运营里的分层处置：
      证据充分 → 自动拦截；有疑点 → 人工复核（补充验证、奖励延迟发放）；其余 → 放行。

    "有疑点"（suspicious）= 图谱判为团伙 / 孤立森林判为异常 / 规则 ≥ 2 分（复核线，一条中等证据）。

    推荐方案（rules_review）：规则 ≥ 4 分（两条证据互相印证）自动拦截；其余有疑点的账号进复核队列。
    对照方案（combined_review）：自动拦截的范围更大——
      A. 规则 ≥ 4 分；
      B. 图谱判为团伙，并且至少有 1 分"行为类"证据（关系 + 行为互相印证）；
      C. 孤立森林判为异常，并且规则至少有 2 分；
    其余有疑点的账号同样进复核队列。
    两个方案"拦截 + 复核"覆盖的账号完全相同（都是全部有疑点的账号），区别只在于：
    B、C 两条命中的账号是直接拦，还是先让人看一眼。notebook §7、§11 用钱算这笔账：
    有复核人力时，直接拦多出来的那部分换来的是误杀，而不是多省的钱。
"""
import pandas as pd

from src.sybil.anomaly import ANOMALY_SHARE, detect_anomalies
from src.sybil.features import build_features
from src.sybil.graph import detect_rings
from src.sybil.rules import score_rules

COMBINED_BEHAVIOUR_MIN = 1     # B：图谱团伙还需要的行为分
COMBINED_ANOMALY_RULE_MIN = 2  # C：异常账号还需要的规则分
REVIEW_MIN_SCORE = 2           # 复核线：规则至少 2 分（一条中等证据）就值得人看一眼
REVIEW_CAPACITY_SHARE = ANOMALY_SHARE  # 复核人力：最多人工看 5% 的账号（与孤立森林的名额是同一个假设）


def combine_flags(rules, graph_flag, anomaly_flag):
    """对照方案的自动拦截名单（见文件开头 A/B/C 三条）。参数都以 account_id 为 index。"""
    a = rules["flag"]
    b = graph_flag & (rules["behaviour_points"] >= COMBINED_BEHAVIOUR_MIN)
    c = anomaly_flag & (rules["score"] >= COMBINED_ANOMALY_RULE_MIN)
    return a | b | c


def review_queue(block, suspicious):
    """人工复核队列 = 有疑点、但没有被自动拦截的账号。"""
    return suspicious & ~block


def run_detection(tables):
    """输入 simulate_campaign / load_campaign 的表（只用 4 张业务表，不碰标准答案），返回各步结果。

    返回 dict：
      features / rules / graph / anomaly：各步的中间结果；
      flags：index = account_id，四列 rules / graph / isolation_forest / combined（True = 该方法会拦截）；
      suspicious：有疑点的账号；
      review：推荐方案（规则拦截）下的人工复核队列 = suspicious 且没有被规则拦截。
    """
    acc, act = tables["accounts"], tables["activity"]
    fund, wd = tables["wallet_funding"], tables["withdrawals"]
    features = build_features(acc, act, fund, wd)
    rules = score_rules(features)
    graph = detect_rings(acc, fund, wd).set_index("account_id")
    anomaly = detect_anomalies(features)
    flags = pd.DataFrame(index=features.index)
    flags["rules"] = rules["flag"]
    flags["graph"] = graph["flag"]
    flags["isolation_forest"] = anomaly["flag"]
    flags["combined"] = combine_flags(rules, graph["flag"], anomaly["flag"])
    suspicious = flags["graph"] | flags["isolation_forest"] | (rules["score"] >= REVIEW_MIN_SCORE)
    return {"features": features, "rules": rules, "graph": graph, "anomaly": anomaly, "flags": flags,
            "suspicious": suspicious, "review": review_queue(flags["rules"], suspicious)}
