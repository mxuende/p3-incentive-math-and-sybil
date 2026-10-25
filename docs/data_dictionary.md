# 数据字典：Aurora Wallet「新人福利季」活动模拟数据（羊毛党识别部分）

> **全部是模拟数据**：Aurora Wallet 是虚构产品，账号、设备、IP、链上地址都是随机生成的，不对应任何真实用户或公司。
> 生成方法和每个参数的理由见 [simulation_assumptions.md](simulation_assumptions.md)。

## 这份数据解决什么问题

一场拉新活动结束后，风控要回答两个问题：**哪些账号是羊毛党**、**拦下它们能省多少预算**。
真实业务里没有"标准答案"，只能靠抽查。模拟数据的价值在于：答案已知（`gt` schema），
所以可以量化每种识别方法抓对多少（召回）、误伤多少（误杀率），再决定上线哪一种。

## 怎么拿到数据

| 位置 | 内容 | 是否提交到仓库 |
|---|---|---|
| `data/campaign.duckdb` | 全量：40,000 个账号、30 天活动期 + 7 天观察期 | 否（约 7 MB，可随时重新生成） |
| `data/sample/*.csv` | 样例：75 个账号的全部记录（各类人群都有代表），每张表 ≤ 1000 行 | 是 |

```bash
python -m src.campaign_sim.build        # 种子 SEED=2026，重跑结果逐字节相同
```

```python
import duckdb
con = duckdb.connect("data/campaign.duckdb", read_only=True)
con.sql("SELECT channel, COUNT(*) FROM accounts GROUP BY 1").df()
```

**通用约定**

- 时间都是 **UTC**，精确到秒（`TIMESTAMP`，不带时区）。活动期：2026-11-01 00:00:00 起 30 天；
  数据截止到 2026-12-07 23:59:59（多 7 天观察期，用来看"活动结束后还回不回来"）。
- 金额都是 **USD**（`DOUBLE`，保留 2 位小数）。
- `account_id` 按注册先后从 1 开始自增，和真实系统一样；**id 本身不泄露谁是羊毛党**。

## 两个 schema：检测只能用 `main`，`gt` 只用于评估

| schema | 表 | 用途 |
|---|---|---|
| `main`（默认） | `accounts`、`activity`、`wallet_funding`、`withdrawals` | 业务库里真实能拿到的数据。特征、规则、图谱、模型**只能**读这 4 张表 |
| `gt` | `gt.labels`、`gt.segments` | 标准答案。只在评估时 JOIN 进来；放在单独的 schema 里，防止不小心拿答案当特征（数据泄漏） |

表结构的权威版本是 `src/campaign_sim/build.py` 里的 `DDL`，本文档与它一致。

---

## main.accounts —— 账号（一行一个账号，40,000 行）

| 列 | 类型 | 可空 | 含义 | 示例 |
|---|---|---|---|---|
| `account_id` | BIGINT | 否（主键） | 账号 id，按注册先后自增 | `706` |
| `register_ts` | TIMESTAMP | 否 | 注册时间（UTC）。都在活动期内 | `2026-11-01 12:23:30` |
| `device_fp` | VARCHAR | 否 | 设备指纹（真实系统里是对机型、系统、屏幕等参数的哈希） | `fp_1b783993387c169e` |
| `ip` | VARCHAR | 否 | 注册时的出口 IPv4 | `135.236.73.199` |
| `ip_prefix24` | VARCHAR | 否 | `ip` 所在的 /24 网段，写法 `a.b.c.0/24`，和 `ip` 的前三段一致 | `135.236.73.0/24` |
| `inviter_id` | BIGINT | 是 | 邀请人的 `account_id`；空 = 自然注册或广告来的。邀请人一定比被邀请人先注册 | `1215` |
| `channel` | VARCHAR | 否 | 来源渠道，见下方取值表 | `referral` |
| `country_tier` | INTEGER | 否 | 国家/地区分级 1–3（1 = 高价值市场）。只是画像字段，检测没有用它 | `2` |

**`channel` 取值**

| 值 | 含义 |
|---|---|
| `organic` | 自然注册（应用商店、搜索） |
| `ads` | 广告投放 |
| `referral` | 被邀请注册（`inviter_id` 非空） |
| `kol` | 合作 KOL 本人（粉丝是 `referral`） |

## main.activity —— 行为日志（一行一个事件，311,826 行）

| 列 | 类型 | 可空 | 含义 |
|---|---|---|---|
| `account_id` | BIGINT | 否 | 账号 id |
| `ts` | TIMESTAMP | 否 | 事件时间（UTC） |
| `action` | VARCHAR | 否 | 事件类型，见下表 |
| `reward_usd` | DOUBLE | 否 | 这次事件发出的奖励（平台成本口径，USD）。只有 `draw` 可能非 0，其余恒为 0 |

**`action` 取值**

| 值 | 类别 | 含义 |
|---|---|---|
| `register` | 领奖流程 | 注册。每个账号恰好 1 条，时间 = `accounts.register_ts` |
| `task_complete` | 领奖流程 | 完成新人任务（首充 ≥ 10 USD 到账后由系统记录） |
| `draw` | 领奖流程 | 用掉 1 次抽奖。`reward_usd` 是抽中的奖品成本：100 / 5 / 1 / 0.5（手续费券，按 50% 核销率折算）/ 0（谢谢参与），奖池与激励数学部分完全相同 |
| `view_market` | 自然行为 | 看行情 |
| `swap` | 自然行为 | 兑换 |
| `transfer` | 自然行为 | 转账 |
| `stake` | 自然行为 | 质押 |
| `dapp_connect` | 自然行为 | 连接 DApp |

"领奖流程"之外的都算**自然行为**——和奖励无关的产品使用，是区分"真用户"和"只领奖的号"的关键。

**抽奖资格（活动规则，和激励数学部分一致）**：完成新人任务 → 自己 1 次；被邀请人完成新人任务 → 邀请人再 1 次
（只奖励第 0–2 层的邀请人，且邀请人自己也要完成过任务）。规则的代码在 `src/campaign_sim/rewards.py`，
模拟器"发奖"和评估"算省了多少"用的是同一个函数。

## main.wallet_funding —— 链上转入（首充，37,737 行）

| 列 | 类型 | 可空 | 含义 |
|---|---|---|---|
| `from_address` | VARCHAR | 否 | 转出地址（`0x` + 40 位十六进制）。交易所提币时是**交易所热钱包**，一个地址给上千人打钱 |
| `to_account_id` | BIGINT | 否 | 收款账号 |
| `ts` | TIMESTAMP | 否 | 到账时间（UTC） |
| `amount_usd` | DOUBLE | 否 | 金额。≥ 10 才算完成新人任务；没完成的人里有一部分充了不到 10 |

每个账号最多 1 条（只模拟首充）。没有记录 = 没充值。

## main.withdrawals —— 提现（8,355 行）

| 列 | 类型 | 可空 | 含义 |
|---|---|---|---|
| `account_id` | BIGINT | 否 | 提现账号 |
| `ts` | TIMESTAMP | 否 | 提现时间（UTC），至少在首充 10 分钟之后；超出数据截止时间的看不到 |
| `to_address` | VARCHAR | 否 | 收款地址。很多账号提到同一个地址 = **归集** |
| `amount_usd` | DOUBLE | 否 | 金额 |

---

## gt.labels —— 标准答案（只用于评估，40,000 行）

| 列 | 类型 | 可空 | 含义 |
|---|---|---|---|
| `account_id` | BIGINT | 否（主键） | 账号 id |
| `is_sybil` | BOOLEAN | 否 | 是否羊毛账号（2,400 个，6%） |
| `ring_id` | VARCHAR | 是 | 所属团伙 `R01`–`R20`；真实用户为空 |
| `is_hard_negative` | BOOLEAN | 否 | 困难样本：共用 Wi-Fi 的真实家庭/宿舍用户（400 个，1%）。用来专门度量误杀 |

## gt.segments —— 人群细分（只用于误差分析，40,000 行）

契约之外额外提供的一张表：把"为什么会被误杀 / 为什么会漏掉"拆到具体人群。

| 列 | 类型 | 可空 | 含义 |
|---|---|---|---|
| `account_id` | BIGINT | 否（主键） | 账号 id |
| `segment` | VARCHAR | 否 | 人群，见下表 |
| `group_id` | VARCHAR | 是 | 所属小组：KOL 树 `K01`–`K08`、家庭 `H###`、宿舍 `D###`、团伙 `R01`–`R20`；其余为空 |

**`segment` 取值**

| 值 | 真实/羊毛 | 含义 |
|---|---|---|
| `normal` | 真实 | 普通用户（按激励数学部分的裂变模型互相邀请） |
| `kol` | 真实 | KOL 本人及其邀请来的粉丝（一个人邀请几十人，粉丝会留下来用产品） |
| `household` | 真实（困难样本） | 家庭：2–5 人、同一个 Wi-Fi 出口 IP，可能共用平板、家长给孩子打钱 |
| `dorm` | 真实（困难样本） | 宿舍：5–10 人、同一个 Wi-Fi 出口 IP，常常一起注册、互相邀请 |
| `service_funded` | 真实（干扰项） | 入金来自同一个小型支付/OTC 服务（未被打上"交易所"标签），看起来像"同源资金" |
| `fp_collision` | 真实（干扰项） | 设备指纹"撞车"：低端机型参数完全相同，几个陌生人落在同一个指纹上 |
| `device_farm` 等 7 种 | 羊毛 | 团伙的作案手法（modus operandi），见下表 |

**团伙手法（`segment` 取值，羊毛部分）**

| 值 | 中文名 | 一句话特征 |
|---|---|---|
| `device_farm` | 设备农场（群控/模拟器） | 一台设备挂 8 个号、机房代理网段、星形邀请、同源资金 + 归集、脚本节奏 |
| `proxy_star` | 代理网段 + 星形邀请 | 设备唯一、交易所出入金，只剩"同一个代理 /24 + 头目邀请全部小号" |
| `chain_invite` | 链式邀请 | 每 4 个号连成 A→B→C→D 的链；资金来自同一个分发地址 |
| `funding_hub` | 同源资金分发 + 归集 | 不邀请、设备唯一、住宅代理，只靠"同一地址打钱、同一地址归集"露馅 |
| `fragmented` | 拆分小组 | 每 4 个号换一个分发/归集地址；偶尔复用手机，把小组意外串起来 |
| `stealth` | 全面伪装 | 交易所出入金、住宅代理、设备唯一、拟人节奏——关联类信号全部失效；基线场景里唯一的破绽是首充后几天内提走 97%（红队推迟提现后这条也失效，见 `sybil_delay_cost.csv`） |
| `human_farm` | 真人众包（兼职刷单） | 真人真机，组织者发邀请码；基线场景里唯一的破绽是被邀请的人第二天全都不回来（红队里被邀请人隔天回来看一眼，这条也失效） |

每个团伙的手法和账号数见 `outputs/tables/campaign_rings.csv`。

---

## 派生特征（`src/sybil/features.py`，每个账号一行）

检测方法不直接读原始表，而是读这张特征表。每个特征的业务理由写在 `features.py` 文件开头。

| 特征 | 类别 | 含义 |
|---|---|---|
| `device_degree` | 关联 | 同一设备指纹下的账号数 |
| `reg_burst_ip24` | 关联 | 同一 /24 网段、前后 30 分钟内注册的账号数（含自己） |
| `fund_src_degree` | 关联 | 给这个账号打钱的地址一共给多少个账号打过钱（扇出） |
| `payout_degree` | 关联 | 这个账号的提现地址一共收过多少个账号的钱（扇入） |
| `n_invitees` / `invitee_retention` | 关联 | 邀请了几个人；被邀请人 24 小时后还回来的比例（没邀请过 = 空） |
| `inviter_n_invitees` / `inviter_invitee_retention` | 关联 | 同上，看"邀请我的那个人" |
| `reg_to_deposit_s` | 行为 | 注册到首充的秒数 |
| `task_to_draw_s` | 行为 | 完成任务到第一次抽奖的秒数 |
| `deposit_usd` | 行为 | 首充金额 |
| `cashout_ratio_7d` | 行为 | 首充后 7 天内提现总额 ÷ 同期充值总额（"充值 → 领奖 → 提走"）；没充值 = 0。自查复盘后补充的特征 |
| `n_organic` | 行为 | 自然行为次数 |
| `returned` | 行为 | 注册 24 小时后是否还有任何行为 |

## 结果表（`outputs/tables/`，由 `notebooks/02_sybil_detection.ipynb` 生成）

| 文件 | 内容 |
|---|---|
| `sybil_eval.csv` | **接口契约**：前 5 列 `method, precision, recall, f1, budget_saved_usd`；之后是补充列（拦截数、TP/FP/FN、真实用户误杀率、困难样本误杀率、节省比例、误扣真实用户的奖励） |
| `sybil_rules.csv` | 9 条规则的条件、分值、理由，以及在真实用户/羊毛党里的命中率 |
| `sybil_ring_recall.csv` | 每个团伙被每种方法抓到的比例；`recall_recommended` = 推荐方案（规则拦截 + 复核）发现的比例 |
| `sybil_channel_recall.csv` | 推荐方案下，每种手法的羊毛号去了哪里：自动拦截 / 复核队列 / 漏掉（三个场景） |
| `sybil_false_positives.csv` | 每类真实人群被每种方法误杀的比例 |
| `sybil_budget.csv` | 羊毛党拿走的期望奖励、占预算比例、单号收益等（与激励数学部分的期望成本口径一致） |
| `sybil_redteam.csv` | 三个场景（基线 / 红队：改掉免费行为 / 红队 + 延迟提现）的各方法指标，列与 `sybil_eval.csv` 相同 |
| `sybil_policy_compare.csv` | 两个处置方案（推荐：规则拦截 + 复核；对照：组合方案拦截 + 复核）在三个场景下的拦截数、误杀数、复核队列、是否超出人力、覆盖率、节省 |
| `sybil_policy_tradeoff.csv` | 扩大自动拦截（组合方案 / 图谱大团伙直接拦）相对于规则拦截：多拦的羊毛号、多误杀的真实用户、多省和多误扣的钱（`budget_saved()` 口径） |
| `sybil_delay_cost.csv` | 红队延迟提现的代价：本金、周转天数 |
| `sybil_review_priority.csv` | 延迟提现场景：复核队列按来源的构成，以及按优先级只看 2,000 个时的覆盖率 |
| `sybil_sensitivity_graph.csv` / `sybil_sensitivity_rules.csv` | 阈值敏感性（只展示取舍，默认阈值是事先定的） |
| `campaign_summary.csv` / `campaign_rings.csv` | 数据规模和团伙清单 |

`budget_saved_usd` 的口径：被拦截后作废的抽奖资格里，领取人是羊毛党的部分 × 每抽期望成本 0.45 USD
（来自激励数学部分的 `lottery_summary.csv`）。误扣真实用户的部分单独记在 `wrongly_withheld_usd`，不从节省里扣。
