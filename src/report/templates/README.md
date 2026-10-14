English summary: [README_EN.md](README_EN.md)
# Aurora Wallet 激励活动：游戏化激励的概率设计 + 羊毛党识别

虚构的加密钱包 Aurora Wallet 打算做一场新人抽奖活动，运营给了我一版方案：抽奖加保底、邀请裂变返积分，预算按期望成本批。我主要回答三个问题：这套激励的概率设计划不划算，预算到底该批多少，以及羊毛党会怎么把它薅穿。用的工具是概率计算、SQL、关联图谱、规则和孤立森林，最后交付一个运营可以自己改参数的 Excel 计算器。

需要说明的是，**全部是模拟数据**：Aurora Wallet 是虚构产品，参数是按公开常识设定的假设，不代表任何真实公司。

## 核心发现（模拟数据）

- **保底不是免费的**（RTP = 每抽奖品期望价值 ÷ 每抽积分价值；平台毛利率 = 1 − RTP）：无保底时 RTP {lottery_rtp_points:.1%}、平台毛利率 {lottery_platform_margin:.1%}；{pity_n} 抽硬保底让每抽成本从 {lottery_ev_cost_per_draw:.2f} 涨到 {pity_cost_per_draw:.4f} USD，RTP 变成 {pity_rtp_points:.1%}（再加软保底是 {pity_soft_rtp_points:.1%}），平台毛利率变成负数——平台每抽倒贴。要不倒贴，保底至少要放到 {pity_min_n_rtp_le_100:,} 抽。
- **预算要按分位数批，不按期望批**：只按期望 {campaign_expected_cost:,.0f} USD 批，超支概率 {budget_p_over_if_mean:.1%}；按 95% 分位批 {budget_p95_mc:,.0f} USD，只需多留 {budget_buffer_over_mean_mc:.1%}。
- **羊毛党**：占账号 {sybil_account_share:.1%}，却拿走 {sybil_reward_share:.1%} 的奖励预算。推荐"规则自动拦截 + 人工复核"，先看红队结果：羊毛党改掉行为特征后，覆盖 {policy_red_team_block_plus_review_recall:.1%}（复核队列 {policy_red_team_n_review:,} 人）；再加上推迟提现，覆盖 {policy_red_team_delayed_cashout_block_plus_review_recall:.1%}（队列 {policy_red_team_delayed_cashout_n_review:,} 人，超出 {policy_review_capacity:,} 人的复核人力）。基线场景下，自动拦截 + 人工复核（队列 {policy_baseline_n_review:,} 人，**假设每条复核结论都正确**）能覆盖全部羊毛号（{policy_baseline_block_plus_review_recall:.1%}），自动拦截只误杀 {policy_baseline_blocked_legit} 个真实用户；这个覆盖率依赖复核结论，不是自动拦截本身的成绩。
- **奖池重新设计**：同样的每抽成本，线性规划给出的方案 C 把感知中奖率从 {design_current_win_rate:.1%} 提到 {design_C_win_rate:.1%}。
- **Excel = Python**：计算器里的公式和 Python 逐项交叉校验，{excel_crosscheck_n_consistent}/{excel_crosscheck_n_checks} 项一致。

完整分析见报告 [report/激励活动设计与反作弊报告.md](report/激励活动设计与反作弊报告.md)，计算器见 [excel/活动奖池计算器.xlsx](excel/活动奖池计算器.xlsx)。

## 做了哪些

- **游戏化激励的概率设计**：在 `src/incentive_math/` 和 `notebooks/01_incentive_math.ipynb` 里算了每抽期望成本（EV）、RTP 和平台毛利率（= 1 − RTP）两种口径；保底用等比数列公式解，再用马尔可夫链逐抽递推核对；邀请裂变按等比级数算。
- **统计**：`budget_risk.py` 用全方差公式算活动总成本，`monte_carlo.py` 对比中心极限定理和蒙特卡洛的 95% 分位；大奖备货量用二项/泊松分布算，最后用 z 检验核对精确解。
- **SQL**：`notebooks/02_sybil_detection.ipynb` 用 DuckDB 找"一个人控制多个号"的痕迹——共享设备、同一 /24 网段批量注册、同源资金和归集地址。
- **Python**：`src/` 和 `tests/` 里用 pandas / numpy / scipy / scikit-learn，手写并查集做关联图谱，孤立森林做异常检测；pytest 覆盖数学、模拟器、检测器和交付物。
- **安全视角**：`notebooks/02_sybil_detection.ipynb` 里有威胁建模和红队演练，把羊毛党当攻击者看：能力分级、红队绕过规则、延迟提现的代价、奖励锁仓、误杀与申诉。
- **Excel**：`excel/活动奖池计算器.xlsx` 用的是真实公式（SUMPRODUCT、NORMSINV、CRITBINOM），带概率合计校验、概率公示表模板、Excel 与 Python 交叉校验和中文公式说明，运营可以直接改黄色格子。

## 本地跑

```
pip install -r requirements.txt
python run_all.py
```

- Windows（PowerShell 或 cmd）、macOS、Linux 都是这两条命令；我在 Python 3.13 上测过。精确复现请用 `requirements-lock.txt`（`pip install -r requirements-lock.txt`）。
- `run_all.py` 会依次：生成模拟数据 → 执行两个 notebook → 生成 Excel → 按 `outputs/tables/key_numbers.csv` 重新生成报告和本 README。随机种子固定，重复运行结果逐字节相同（git 里不会出现改动）。
- 想顺便跑测试：`python run_all.py --with-tests`（或单独 `python -m pytest`）。
- 只想看结果：直接打开报告、Excel 和 `notebooks/` 里已经执行好的 notebook。
- CI 在 `.github/workflows/tests.yml`，每次 push / pull request 时用 `requirements-lock.txt` 安装依赖并运行 `python -m pytest -q`。

[![tests](https://github.com/mxuende/p3-incentive-math-and-sybil/actions/workflows/tests.yml/badge.svg)](https://github.com/mxuende/p3-incentive-math-and-sybil/actions/workflows/tests.yml)

## 目录一览

```
config.py                     所有活动参数（奖池、保底、预算、模拟规模、随机种子）
run_all.py                    一键重跑
notebooks/
  01_incentive_math.ipynb     抽奖 EV/RTP、保底、邀请裂变、预算分位数、奖池线性规划、概率公示
  02_sybil_detection.ipynb    活动模拟 → SQL 探索 → 规则 / 关联图谱 / 孤立森林 → 处置方案 → 红队
src/
  incentive_math/             激励数学（抽奖、保底、裂变、预算风险、奖池设计、蒙特卡洛）
  campaign_sim/               活动模拟器（真实用户 + 羊毛党团伙 + 标准答案）
  sybil/                      羊毛党识别（特征、规则、图谱、孤立森林、评估）
  excel/                      生成 Excel 计算器 + 不依赖 Excel 的公式求值器（用来测试公式）
  report/                     报告和 README 的模板与生成器
excel/活动奖池计算器.xlsx       运营用的计算器（黄色格子可改）
report/激励活动设计与反作弊报告.md
outputs/tables/               所有结果表；key_numbers.csv 是报告/README 唯一的数字来源
outputs/figures/              报告用到的图
docs/                         模拟假设（含自查复盘后的修改记录）和数据字典
data/sample/                  模拟数据的样例（完整数据由 run_all.py 生成，不提交）
tests/                        pytest
```

## 数据说明

- 全部数据由 `src/campaign_sim/` 模拟生成，模拟器预埋了"标准答案"（谁是羊毛号、属于哪个团伙），所以检测效果可以量化；参数和依据见 `docs/simulation_assumptions.md`，字段见 `docs/data_dictionary.md`。
- 报告和 README 里的每个数字都从 `outputs/tables/key_numbers.csv` 填入，测试会检查没有手打的数字。

## 后面还想补的

- 红队只覆盖了规则和图谱的几种绕过，孤立森林单独被绕过的情景还没细拆。
- 奖池线性规划目前只跑了三套方案，后面想把保底和预算放在一起优化。

## 已知问题

- 模拟数据只能说明方法和思路，具体数字不能直接搬到真实业务；真实上线要用历史数据校准参数。
- 数据生成器和检测器是同一个人写的（自己出题、自己答题），基线检测效果偏乐观；红队演练只能部分抵消。
- "提现跑路"规则和推荐处置方案是自查复盘后修改的，过程记录在 `docs/simulation_assumptions.md`。
- 合规部分只是通用原则，不构成法律意见。
