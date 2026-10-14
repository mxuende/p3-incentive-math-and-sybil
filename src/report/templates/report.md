# 激励活动设计与反作弊报告：Aurora Wallet「新人福利季」

> **数据说明**：本报告的全部数据都是**模拟数据**。Aurora Wallet 是虚构的产品，奖池、人数、转化率、羊毛党团伙都是作者按公开常识设定的假设参数（依据见 `docs/simulation_assumptions.md`），不代表任何真实公司的业务。
> 报告里的每个数字都由 `src/report/render_docs.py` 从 `outputs/tables/key_numbers.csv` 填入，可以追溯到 `outputs/tables/` 里的源表和生成它的 notebook。

## 结论

1. **奖池用方案 C（均衡）**：每抽期望成本不变（{lottery_ev_cost_per_draw:.2f} USD，积分口径 RTP {lottery_rtp_points:.1%}，平台毛利率 {lottery_platform_margin:.1%}），感知中奖率从 {design_current_win_rate:.1%} 提到 {design_C_win_rate:.1%}，{design_budget_usd:,} USD 预算下的超支概率从 {design_current_p_over_budget_mc:.1%} 降到 {design_C_p_over_budget_mc:.1%}；代价是大奖概率从 {design_current_big_prize_prob:.3%} 降到 {design_C_big_prize_prob:.3%}。上线前用 A/B 测试验证"中奖感"是否真的提升留存。
2. **保底不是免费的**：{pity_n} 抽保底把实际大奖率从公示的 {design_current_big_prize_prob:.1%} 推到 {pity_effective_big_rate:.3%}，每抽成本从 {lottery_ev_cost_per_draw:.2f} 涨到 {pity_cost_per_draw:.4f} USD，积分口径 RTP 从 {lottery_rtp_points:.1%} 变成 {pity_rtp_points:.1%}（硬保底；再加软保底为 {pity_soft_rtp_points:.1%}）——平台每抽倒贴 {pity_points_loss_per_draw:.4f} USD。要么把保底放到 {pity_min_n_rtp_le_100:,} 抽以上，要么同步下调基础概率。
3. **预算按 {budget_p95_mc:,.0f} USD 批，不按期望 {campaign_expected_cost:,.0f} USD 批**：只按期望批，超支概率是 {budget_p_over_if_mean:.1%}；按 95% 分位（蒙特卡洛）批，超支概率不超过 5%，只需要在期望上多留 {budget_buffer_over_mean_mc:.1%}。大奖备 {big_prize_p95_count} 个。
4. **反作弊上线"规则自动拦截 + 人工复核"**：模拟的 {sim_n_accounts:,} 个账号里羊毛号占 {sybil_account_share:.1%}，却拿走 {sybil_reward_share:.1%} 的奖励预算。先看红队结果：羊毛党改掉行为特征后，"自动拦截 + 人工复核"覆盖 {policy_red_team_block_plus_review_recall:.1%}（复核队列 {policy_red_team_n_review:,} 人）；如果羊毛党连提现都推迟，覆盖降到 {policy_red_team_delayed_cashout_block_plus_review_recall:.1%}，复核队列涨到 {policy_red_team_delayed_cashout_n_review:,} 人，超出 {policy_review_capacity:,} 人的复核人力。基线场景下，自动拦截 + 人工复核（队列 {policy_baseline_n_review:,} 人，**假设每条复核结论都正确**）能覆盖全部羊毛号（{policy_baseline_block_plus_review_recall:.1%}），自动拦截本身只误杀 {policy_baseline_blocked_legit} 个真实用户——覆盖率依赖复核结论，不是自动拦截的成绩。人力不够时靠关联图谱排优先级（只看前 {policy_review_capacity:,} 个也能覆盖 {delay_cashout_prioritized_coverage:.1%}），并用奖励锁仓拉长对方的资金占用。
5. **诚实声明**：模拟器和检测器都是作者自己写的（自己出题、自己答题），基线成绩偏乐观；"提现跑路"规则和推荐方案都是**自查复盘后**修改的，过程写在 `docs/simulation_assumptions.md §6`。真实上线前，所有参数都要用历史数据重新校准。

## 1. 奖池方案对比与推荐

先看结果。这里先把口径定清楚：RTP = 每抽奖品期望价值 ÷ 每抽积分价值，平台毛利率 = 1 − RTP（即每投入一单位积分，平台留下的比例）。现行奖池每抽期望成本（EV）{lottery_ev_cost_per_draw:.2f} USD、积分口径 RTP {lottery_rtp_points:.1%}、平台毛利率 {lottery_platform_margin:.1%}，但感知中奖率只有 {lottery_p_any_win:.1%}，而且每抽成本的波动（标准差 {lottery_sd_per_draw:.2f} USD）几乎全部来自 100 USDT 大奖——成本平方的期望 E[X²] 里有 {lottery_big_prize_square_share:.1%} 是它贡献的。在"RTP 不变、中奖率不低于下限、预算撑得住"的约束下，用线性规划求出三个备选方案：

| 方案 | 感知中奖率 | 大奖概率 | {design_budget_usd:,} USD 预算下的超支概率（蒙特卡洛） |
|---|---|---|---|
| 现行方案 | {design_current_win_rate:.1%} | {design_current_big_prize_prob:.3%} | {design_current_p_over_budget_mc:.2%} |
| A 中奖感优先 | {design_A_win_rate:.1%} | {design_A_big_prize_prob:.3%} | {design_A_p_over_budget_mc:.2%} |
| B 大奖吸睛 | {design_B_win_rate:.1%} | {design_B_big_prize_prob:.3%} | {design_B_p_over_budget_mc:.2%} |
| C 均衡 | {design_C_win_rate:.1%} | {design_C_big_prize_prob:.3%} | {design_C_p_over_budget_mc:.2%} |

依据：`outputs/tables/pool_design_summary.csv`（`notebooks/01_incentive_math.ipynb` 的线性规划 + 蒙特卡洛）。B 方案被"中奖率下限"卡住，预算只剩 {design_B_budget_slack_clt_usd:.0f} USD 的余量（CLT 近似）；预算收紧到 {design_tight_budget_usd:,} USD 时，B 的大奖概率被迫降到 {design_B_big_prize_prob_tight:.3%}。Excel 计算器的「方案对比」页用公式逐个验算了这几个方案，和 Python 的 {excel_crosscheck_n_checks} 项交叉校验全部一致（{excel_crosscheck_n_consistent}/{excel_crosscheck_n_checks}，误差 ≤ {excel_crosscheck_tolerance:.0e}）。

![每个奖项对每抽期望成本和波动的贡献：波动几乎全部来自大奖](../outputs/figures/fig01_prize_cost_vs_volatility.png)

我的建议：采用方案 C（均衡）。A 的中奖率最高，但大奖概率只剩 {design_A_big_prize_prob:.3%}，宣传上没有"大奖"可讲；B 贴着预算上限，一点波动就超支。C 在中奖率、大奖和预算安全之间取中间值。上线时用 A/B 测试对比现行方案，看次日留存和邀请转化，而不只看中奖率。

预计效果：同样的每抽成本下，感知中奖率从 {design_current_win_rate:.1%} 提到 {design_C_win_rate:.1%}，超支概率从 {design_current_p_over_budget_mc:.1%} 降到 {design_C_p_over_budget_mc:.1%}。

需要注意："感知中奖率"把手续费券也算作中奖，用户未必这样认为；手续费券的平台成本按核销率折算，是假设值。"中奖感提升留存"只是假设，需要实验验证。

## 2. 保底机制的真实成本

先看结果：保底（连续 N 抽没出大奖，第 N 抽必出）会改变实际的大奖率。{pity_n} 抽保底下，实际大奖率是 {pity_effective_big_rate:.3%}（公示的基础概率是 {design_current_big_prize_prob:.1%}），平均 {pity_expected_draws_to_big:.0f} 抽出一个大奖，{pity_share_big_from_pity:.1%} 的大奖是靠保底送出去的。结果每抽成本变成 {pity_cost_per_draw:.4f} USD（比无保底多 {pity_extra_cost_per_draw:.4f} USD），积分口径 RTP {pity_rtp_points:.1%}（硬保底；软保底另算，见下）——积分兑换的抽奖，平台每抽倒贴 {pity_points_loss_per_draw:.4f} USD。再加软保底（第 480 抽起每抽 +2%）后，每抽成本是 {pity_soft_cost_per_draw:.4f} USD/抽（RTP {pity_soft_rtp_points:.1%}）。

> 口径提醒：这里的 {pity_soft_cost_per_draw:.4f} 是**每抽**成本（USD/抽，积分抽奖口径）；「预算设定」一节里每位参与用户的期望成本 {campaign_cost_per_user:.4f} 是**每人**成本（USD/人 = 每人平均抽数 × 每抽成本）。两个数碰巧接近，含义完全不同，Excel 里也用不同的标签和单位分开写。

依据：硬保底有等比数列的公式解，软保底用逐抽递推的马尔可夫链精确求解；两者都用蒙特卡洛核对，最大偏差 {pity_mc_max_abs_z:.2f} 个标准误，在抽样误差之内（`pity_scan.csv`、`pity_mc_validation.csv`）。Excel 的「保底成本」页用同样的公式和递推表算出相同的结果。

![保底抽数 N 与积分口径 RTP：N 越小，平台倒贴越多](../outputs/figures/fig02_pity_rtp_vs_n.png)

*图注：蓝线是含保底的实际 RTP；灰线「下限」是把大奖率压到刚好 1/N（只靠保底、不计自然中奖）时的 RTP，实际大奖率总是不低于 1/N，所以蓝线不会低于灰线。*

![抽到大奖需要的抽数分布：保底把长尾截断在第 N 抽](../outputs/figures/fig03_pity_draws_cdf.png)

我的建议：如果保底是必须的，二选一：(a) 保底抽数放到 {pity_min_n_rtp_le_100:,} 抽以上（此时每抽成本 {pity_breakeven_cost_per_draw:.5f} USD，不再倒贴）；(b) 保留 {pity_n} 抽保底，同时下调大奖基础概率，让含保底的综合 RTP 回到目标值。无论哪种，都要公示含保底的综合概率（见「概率公示与合规」）。

预计效果：避免积分抽奖每抽倒贴 {pity_points_loss_per_draw:.4f} USD；用户看到的"综合概率"和实际一致，减少"概率不实"的投诉。

需要注意：保底成本是"一直抽下去"的长期平均，适用于用积分反复兑换抽奖的重度用户。新人活动每人平均只抽 {campaign_mean_draws_per_user:.2f} 次，几乎碰不到保底，所以「预算设定」一节的新人活动预算没有计入保底；如果新人活动也开保底，要按真实的抽数分布重新算。

## 3. 预算设定（95% 分位）

先看结果：{campaign_n_users:,} 个参与用户、每人平均 {campaign_mean_draws_per_user:.3f} 抽（首充送一抽 + 邀请奖励），每位参与用户的期望成本 {campaign_cost_per_user:.4f} USD/人（**每人**，= 每人平均抽数 × 每抽成本；和上一节软保底的 {pity_soft_cost_per_draw:.4f} USD/**抽**数值接近但含义不同），活动期望总成本 {campaign_expected_cost:,.0f} USD，标准差 {campaign_cost_sd:,.0f} USD。只按期望批预算，超支概率是 {budget_p_over_if_mean:.1%}——几乎是抛硬币。

依据：两种方法算 95% 分位：中心极限定理（CLT）近似 {budget_p95_clt:,.0f} USD，只比蒙特卡洛的 {budget_p95_mc:,.0f} USD 低 {budget_clt_rel_diff_n40000!m:.2%}（`budget_quantiles.csv`）。但 CLT 在小活动里不可靠，而且**偏差并不随人数单调变小**：

| 参与人数 | CLT 相对蒙特卡洛的偏差 | 按 CLT 批预算的实际超支概率 |
|---|---|---|
| 200 人 | {budget_clt_rel_diff_n200:+.2%} | {budget_clt_p_over_n200:.1%} |
| 2,000 人 | {budget_clt_rel_diff_n2000:+.2%} | {budget_clt_p_over_n2000:.1%} |
| {campaign_n_users:,} 人 | {budget_clt_rel_diff_n40000:+.2%} | {budget_clt_p_over_n40000:.1%} |

人少时总成本几乎取决于"出了几个大奖"，分布是阶梯状的，CLT 时准时不准；蒙特卡洛的分位数本身也有抽样误差。大奖个数服从二项分布：期望 {big_prize_expected_count:.1f} 个，按 95% 分位要备 {big_prize_p95_count} 个才不容易断货（`big_prize_count.csv`）。

![活动总成本的分布：期望、CLT 和蒙特卡洛的 95% 分位](../outputs/figures/fig04_budget_distribution.png)

我的建议：预算按蒙特卡洛的 95% 分位 {budget_p95_mc:,.0f} USD 批（比期望多留 {budget_buffer_over_mean_mc:.1%}）；小规模活动（几千人以内）一律用蒙特卡洛，不要指望"人多一点 CLT 就准了"。Excel 计算器给运营做快速估算（CLT，用 NORMSINV），正式批预算以 notebook 的蒙特卡洛为准。

预计效果：从"超支概率 {budget_p_over_if_mean:.1%}"变成超支概率不超过 5%，代价是多占用 {budget_buffer_over_mean_mc:.1%} 的预算。

需要注意：模型假设用户之间相互独立；羊毛党团伙"同进同出"会让真实尾部更厚，所以预算要和反作弊一起看（见「羊毛党识别效果与拦截策略」）。裂变模型只把前 3 层算作参与者：第 4 层及以后的被邀请人约占参与者的 {referral_level4_plus_population_share:.2%}，他们每人只有首充送的一抽；算进去后每人平均抽数从 {campaign_mean_draws_per_user:.4f} 变成 {referral_mean_draws_incl_level4_plus:.4f}（{referral_level4_plus_draws_rel_change:+.2%}），影响可以忽略（`referral_summary.csv`）。

## 4. 概率公示与合规

先看结果：用户感受到的概率和公示的基础概率不一定一致。开了 {pity_n} 抽保底后，大奖的实际概率是 {pity_effective_big_rate:.3%}（约每 {pity_expected_draws_to_big:.0f} 抽出一次），不是公示的 {design_current_big_prize_prob:.1%}；"中奖率 {lottery_p_any_win:.1%}"里包含手续费券，如果宣传只写"{lottery_p_any_win:.0%} 中奖"，用户会理解成中现金。

依据：Excel 的「概率公示表」直接引用计算器里的奖项和概率（改概率后公示表自动同步），自动检查概率加起来是不是正好百分之百；保底规则和含保底的综合概率也在同一张表里。`notebooks/01_incentive_math.ipynb` 输出的 `probability_disclosure.csv` 是同一张表的数据版。

我的建议（通用原则，不针对任何国家或地区）：
1. 列出全部奖项（包括"谢谢参与"），概率加起来正好是百分之百，用 Excel 的校验格把关。
2. 写清奖品的价值口径：现金写币种和数量；券类写面值、有效期、使用条件、能否提现，不能写成现金。
3. 有保底时，基础概率、含保底的综合概率和保底规则一起公示。
4. 写明抽奖机会怎么获得、每人上限、活动起止时间和时区。
5. 不用"必中""稳赚"之类的措辞；宣传图里出现大奖时，同时标注它的概率。
6. 抽奖结果在服务端生成并留存日志；概率调整留版本记录并重新公示。
7. 反作弊条款写进活动规则（同一设备或身份多账号参与可以取消资格），并提供申诉渠道。

预计效果：公示表和计算器同源，"公示与实际不一致"这类问题在上线前就能发现；有日志和版本记录，处理投诉和审计时有据可查。

需要注意：以上是通用的产品和风控实践，不是法律意见。不同国家和地区对有奖促销的要求差别很大（是否允许、是否需要备案、奖品价值上限、税务处理等），本项目没有核对任何具体法规，上线前必须由当地法务确认。

## 5. 羊毛党识别效果与拦截策略

先看结果：模拟活动里有 {sim_n_accounts:,} 个账号，其中 {sim_n_sybil:,} 个是羊毛号（{sim_n_rings} 个团伙，标准答案由模拟器预埋），另有 {sim_n_hard_negative} 个共用 Wi-Fi 的真实用户作为"困难样本"。羊毛号占 {sybil_account_share:.1%}，却拿走 {sybil_reward_share:.1%} 的奖励预算（期望 {sybil_expected_reward_usd:,.0f} USD），主要靠星形邀请刷邀请奖励。三种方法各有长短：

| 方法 | 精确率 | 召回率 | 困难样本误杀率 | 红队召回率 | 红队 + 延迟提现召回率 |
|---|---|---|---|---|---|
| 规则打分 | {sybil_rules_precision:.1%} | {sybil_rules_recall:.1%} | {sybil_rules_hard_negative_fpr:.2%} | {sybil_red_team_rules_recall:.1%} | {sybil_red_team_delayed_cashout_rules_recall:.1%} |
| 关联图谱 | {sybil_graph_precision:.1%} | {sybil_graph_recall:.1%} | {sybil_graph_hard_negative_fpr:.1%} | {sybil_red_team_graph_recall:.1%} | {sybil_red_team_delayed_cashout_graph_recall:.1%} |
| 孤立森林 | {sybil_isolation_forest_precision:.1%} | {sybil_isolation_forest_recall:.1%} | {sybil_isolation_forest_hard_negative_fpr:.2%} | {sybil_red_team_isolation_forest_recall:.1%} | {sybil_red_team_delayed_cashout_isolation_forest_recall:.1%} |

规则在基线场景最准，但改行为几乎免费，红队一来就掉；关联图谱靠设备、网段、资金地址这些"要花钱才能换"的基础设施，三个场景召回都是 {sybil_graph_recall:.1%}，代价是单独用时会误杀 {sybil_graph_hard_negative_fpr:.1%} 的共用 Wi-Fi 用户。

"提现跑路"是一条有边界的信号：**对自己出本金的批量账号，在复核窗口内必须把钱拿走才算赚到；推迟提现会让资金周转变慢（见 `sybil_delay_cost.csv`）**。它在羊毛号里命中 {rule_deposit_and_run_sybil_hit_rate:.1%}，在真实用户里命中 {rule_deposit_and_run_legit_hit_rate:.1%}。但真人众包领奖就走、本来不提现；全面伪装团伙推迟提现后，审核时也看不到提现（延迟提现场景下 {stealth_red_team_delayed_cashout_missed:.0%} 漏掉）。

依据：`sybil_eval.csv`、`sybil_redteam.csv`、`sybil_policy_compare.csv`、`sybil_channel_recall.csv`、`sybil_delay_cost.csv`（`notebooks/02_sybil_detection.ipynb`）。推荐方案下每种手法的去向：真人众包在基线场景 {human_farm_baseline_blocked:.0%} 被自动拦截、{human_farm_baseline_reviewed:.0%} 送复核、漏掉 {human_farm_baseline_missed:.0%}，但它只靠"邀请质量"一条行为信号，红队场景里 {human_farm_red_team_missed:.0%} 漏掉；全面伪装团伙在基线场景 {stealth_baseline_reviewed:.0%} 进入复核队列。

![每种作案手法被各方法发现的比例：全面伪装团伙只靠复核队列兜底](../outputs/figures/fig05_sybil_recall_by_modus_operandi.png)

![红队演练：羊毛党改掉行为特征、推迟提现后各方法的召回率](../outputs/figures/fig06_sybil_redteam_recall.png)

![每类真实用户被误杀的比例：宿舍、设备指纹碰撞、小型支付服务入金的用户最容易被图谱误伤，规则拦截最低](../outputs/figures/fig07_sybil_false_positive_by_segment.png)

我的建议：
1. **规则高分（≥ 4 分）自动拦截，其余有疑点的进人工复核**：图谱团伙、孤立森林标出的账号、规则 ≥ 2 分的账号都送复核。被拦用户可申诉，奖励延迟发放而不是直接没收。
2. **不扩大自动拦截**：红队场景下把组合方案也用于自动拦截，会多误杀 {redteam_combined_extra_legit_blocked:.0f} 个真实用户，每多误杀一个真实用户只多省 {redteam_combined_saving_per_extra_legit_usd:.2f} USD——这些羊毛号在复核时照样能拦下。
3. **复核队列超出人力时按图谱排序**：延迟提现场景队列 {policy_red_team_delayed_cashout_n_review:,} 人，超出 {policy_review_capacity:,} 人的人力；先看图谱团伙，只看前 {policy_review_capacity:,} 个也能覆盖 {delay_cashout_prioritized_coverage:.1%} 的羊毛号。
4. **奖励锁仓**：发奖后锁定一段时间才能提现。延迟提现本来就让对方的本金从平均 {delay_cashout_mean_days_to_cashout:.1f} 天收回变成至少 {delay_cashout_mean_days_locked:.1f} 天（下限），周转慢 {delay_cashout_turnover_slowdown:.1f} 倍；锁仓把这个代价一直延长到解锁之后。
5. **邀请奖励每人上限 {invite_cap} 次**：不依赖识别就少发羊毛党 {invite_cap_sybil_saving_usd:,.0f} USD，真实用户只少拿 {invite_cap_legit_cost_usd:,.0f} USD（KOL 走单独的合作结算）。
6. 行为规则保密、定期轮换；复核时核对充值来源和提现目的地是否属于同一家交易所的账户。

预计效果：基线场景自动拦截就省下 {sybil_rules_budget_saved_usd:,.0f} USD（羊毛党期望奖励的 {policy_budget_saved_pct:.1%}），加上复核后 {policy_budget_saved_after_review_usd:,.0f} USD（假设复核结论正确），只误杀 {policy_baseline_blocked_legit} 个真实用户；红队场景拦截 + 复核仍覆盖 {policy_red_team_block_plus_review_recall:.1%}；延迟提现场景如果复核人力足够能覆盖 {policy_red_team_delayed_cashout_block_plus_review_recall:.1%}，人力只够看 {policy_review_capacity:,} 个时按图谱优先排序覆盖 {delay_cashout_prioritized_coverage:.1%}。每个羊毛号的期望收益只有 {reward_per_sybil_account_usd:.2f} USD，稍微提高作案成本（锁仓、上限、复核）就能让大部分团伙无利可图。

需要注意：模拟器和检测器都是作者写的（自己出题、自己答题），检测器难免"照着自己知道的套路"写，基线成绩偏乐观——红队演练只能部分抵消这个偏差，而且只模拟了两档对抗，放慢注册节奏、分散网段没有模拟。"提现跑路"规则是**自查复盘后**补充的（自查复盘时发现全面伪装团伙在提现上有明显破绽），推荐方案也是自查复盘后从"组合方案自动拦截"改成"规则拦截 + 复核"的。误杀一个真实用户的代价（客诉、流失）没有量化；复核人力和复核准确率都是假设。

## 6. 局限

1. **全部是模拟数据**：奖池、人数、K 因子、羊毛党的手法和规模都是假设参数（`docs/simulation_assumptions.md`），结论的方向可以参考，具体数字不能直接搬到真实业务。
2. **自己出题、自己答题**：同一个人写了数据生成器和检测器，检测效果偏乐观；真实环境的对手会持续变化。
3. **事后修改**："提现跑路"规则、推荐处置方案、若干措辞都是看过结果、被自查复盘时发现之后才改的，属于事后补救，过程如实记录在 `docs/simulation_assumptions.md §6`。
4. **独立性假设**：预算模型假设用户相互独立；团伙"同进同出"会让真实成本的尾部更厚。
5. **模型简化**：裂变只算前 3 层参与者（第 4 层及以后约占 {referral_level4_plus_population_share:.2%}，影响可以忽略）；保底成本是长期平均，新用户几乎碰不到保底；手续费券的核销率是假设。
6. **合规部分只是通用原则**，没有核对任何具体法规，不构成法律意见。
7. **没有做的事**：没有真实的 A/B 测试数据验证"中奖感"对留存的影响；误杀的业务代价没有量化。

## 附：怎么复现

```
pip install -r requirements.txt
python run_all.py
```

`run_all.py` 会重新生成模拟数据、执行两个 notebook、生成 Excel 计算器、按 `key_numbers.csv` 重新生成本报告和 README。随机种子固定，重复运行结果逐字节相同。
