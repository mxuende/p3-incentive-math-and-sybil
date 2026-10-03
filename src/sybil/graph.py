"""关联图谱：把"共用设备 / 网段 / 资金来源 / 归集地址 / 邀请关系"的账号连成团伙。

背景：
    单个羊毛账号看起来往往很正常，暴露它的是"关系"——一个人操控几十上百个账号，
    总会在某些资源上复用：同一批手机（设备指纹）、同一批代理 IP、同一个给小号打 gas 的地址、
    同一个最后把钱归集回去的地址。这和网络安全里做威胁情报"关联分析"是同一个思路：
    单个 IOC（失陷指标）不说明问题，多个 IOC 指向同一个基础设施才说明是一伙人。

方法（全部手写，方便逐行看懂）：
    1. 二部图：账号 —— 实体（设备、/24 网段、资金来源地址、提现地址）。
    2. 投影成"账号—账号"的边：两个账号每共用一个实体，边权加上该实体类型的权重；
       邀请关系也算一条边。强关系（设备、资金、归集）权重 1.0，弱关系（同网段、邀请）0.5。
    3. 去掉"超级节点"：被 300 个以上账号共用的实体连的是陌生人，不是团伙，直接忽略——否则全网会被连成
       一个大连通分量。在这份数据里被去掉的只有交易所热钱包（每个给上千人打钱）。
    4. 边权 ≥ 阈值（默认 1.0）才算"真的有关系"：一条强关系，或两条弱关系叠加（同网段 + 邀请）。
       手机网络的 CGNAT 网段靠的是这一条，而不是第 3 步：一个运营商 /24 下有一两百个陌生人，没到 300，
       不会被当成超级节点去掉；但同网段只是 0.5 的弱关系，单独达不到阈值，所以陌生人之间连不上。
    5. 并查集求连通分量；分量里账号数 ≥ 最小团伙规模（默认 6）才判为团伙。
       家庭/宿舍一般只有几个人，规模门槛能挡掉大部分；挡不住的（大宿舍 + 互相邀请）就是误杀，要如实统计。
    注意反过来的漏洞：一个团伙如果让 300 个以上的号共用同一个分发地址或网段，这个实体也会被当成
    "公共设施"忽略（规则里的资金分发同理）——上限要配合地址标签库使用，见 notebook §12。

阈值是按上面的业务逻辑事先定的，不是拿标准答案调出来的；notebook 里的敏感性分析只用来展示取舍。
"""
import numpy as np
import pandas as pd

ENTITY_WEIGHTS = {"device": 1.0, "fund": 1.0, "payout": 1.0, "ip24": 0.5}  # 每共用一个实体，边权加多少
INVITE_WEIGHT = 0.5        # 邀请关系：真实朋友之间也会互相邀请，所以只算弱关系
EDGE_THRESHOLD = 1.0       # 边权 ≥ 1.0 才连边
MIN_RING_SIZE = 6          # 连通分量 ≥ 6 个账号才判为团伙
MAX_ENTITY_DEGREE = 300    # 被超过 300 个账号共用的实体视为公共设施（超级节点），忽略


class UnionFind:
    """并查集：快速回答"两个点是否连通"，并把连通的点合并成一组。

    parent[i] 指向 i 的"上级"，一路往上找到的"根"就是这一组的代表。
    两个小技巧让它在几十万条边上也很快：
      - 按大小合并：总是把小组挂到大组下面，树不会长得太高；
      - 路径减半：找根的路上顺手让节点跳过一级，下次找得更快。
    """

    def __init__(self, n):
        self.parent = list(range(n))  # 一开始每个点自成一组，自己就是根
        self.size = [1] * n

    def find(self, x):
        # 用循环而不是递归：一条很长的链也不会超过 Python 的递归深度上限
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]  # 路径减半：指向"爷爷"
            x = self.parent[x]
        return x

    def union(self, a, b):
        root_a, root_b = self.find(a), self.find(b)
        if root_a == root_b:
            return  # 已经在同一组，什么都不用做
        if self.size[root_a] < self.size[root_b]:
            root_a, root_b = root_b, root_a
        self.parent[root_b] = root_a  # 小组挂到大组下面
        self.size[root_a] += self.size[root_b]


def component_labels(n, edges):
    """n 个点、给定边 → 每个点所在连通分量的标签（= 分量里编号最小的点，结果稳定、可复现）。"""
    uf = UnionFind(n)
    for a, b in edges:
        uf.union(int(a), int(b))
    smallest = {}  # 根 → 这一组里最小的编号
    labels = []
    for i in range(n):  # i 从小到大，第一次遇到某个根时的 i 就是该组最小编号
        root = uf.find(i)
        smallest.setdefault(root, i)
        labels.append(smallest[root])
    return labels


def entity_links(accounts, funding, withdrawals):
    """二部图的边：(account_id, entity_type, entity)。同一账号重复使用同一实体只算一次。"""
    parts = [
        accounts[["account_id", "device_fp"]].set_axis(["account_id", "entity"], axis=1).assign(entity_type="device"),
        accounts[["account_id", "ip_prefix24"]].set_axis(["account_id", "entity"], axis=1).assign(entity_type="ip24"),
        funding[["to_account_id", "from_address"]].set_axis(["account_id", "entity"], axis=1).assign(entity_type="fund"),
        withdrawals[["account_id", "to_address"]].set_axis(["account_id", "entity"], axis=1).assign(entity_type="payout"),
    ]
    return pd.concat(parts, ignore_index=True).drop_duplicates(ignore_index=True)


def weighted_pairs(accounts, funding, withdrawals, max_degree=MAX_ENTITY_DEGREE):
    """投影后的"账号—账号"边：(a, b, weight)，a < b，weight = 所有共用实体的权重 + 邀请权重之和。"""
    links = entity_links(accounts, funding, withdrawals)
    degree = links.groupby(["entity_type", "entity"])["account_id"].transform("size")
    useful = links[(degree >= 2) & (degree <= max_degree)]  # 只有 1 个账号用的实体连不出边；超级节点忽略
    pairs = useful.merge(useful, on=["entity_type", "entity"], suffixes=("_a", "_b"))
    pairs = pairs[pairs["account_id_a"] < pairs["account_id_b"]]  # 每对只留一次，去掉自己连自己
    pairs = pd.DataFrame({"a": pairs["account_id_a"], "b": pairs["account_id_b"],
                          "weight": pairs["entity_type"].map(ENTITY_WEIGHTS)})

    invited = accounts[accounts["inviter_id"].notna()]
    inviter = invited["inviter_id"].astype("int64").to_numpy()
    invitee = invited["account_id"].to_numpy()
    invites = pd.DataFrame({"a": np.minimum(inviter, invitee), "b": np.maximum(inviter, invitee),
                            "weight": INVITE_WEIGHT})
    both = pd.concat([pairs, invites], ignore_index=True)
    return both.groupby(["a", "b"], as_index=False)["weight"].sum()


def rings_from_pairs(account_ids, pairs, threshold=EDGE_THRESHOLD, min_size=MIN_RING_SIZE):
    """已经算好"账号—账号"边权时，按阈值连边、求连通分量（敏感性分析时可以只算一次边权）。"""
    strong = pairs[pairs["weight"] >= threshold]
    ids = np.asarray(account_ids)
    position = pd.Series(np.arange(len(ids)), index=ids)  # account_id → 第几个点
    edges = zip(position[strong["a"]].to_numpy(), position[strong["b"]].to_numpy())
    labels = np.array(component_labels(len(ids), edges))
    out = pd.DataFrame({"account_id": ids, "component_id": ids[labels]})
    out["component_size"] = out.groupby("component_id")["account_id"].transform("size")
    out["flag"] = out["component_size"] >= min_size
    return out


def detect_rings(accounts, funding, withdrawals, threshold=EDGE_THRESHOLD, min_size=MIN_RING_SIZE,
                 max_degree=MAX_ENTITY_DEGREE):
    """返回每个账号的团伙判定：account_id, component_id, component_size, flag。"""
    pairs = weighted_pairs(accounts, funding, withdrawals, max_degree)
    return rings_from_pairs(accounts["account_id"], pairs, threshold, min_size)
