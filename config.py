"""本项目的全局常量：路径、随机种子、示例活动参数。

背景：
    所有脚本、notebook、测试都从这里读取同一套参数，保证"改一个地方，处处一致"。
    示例活动「Aurora Wallet 新人福利季」的奖池和规则也放在这里，
    后续的 Excel 计算器（交付物部分）和羊毛党分析（羊毛党识别部分）会复用同一套数字。

注意：下面的活动参数全部是【模拟/假设】的演示数据，不是任何真实公司的业务数据。
"""
from pathlib import Path

# ---------------- 路径（用 pathlib，Windows / macOS / Linux 都能用） ----------------
ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
OUTPUTS_DIR = ROOT / "outputs"
TABLES_DIR = OUTPUTS_DIR / "tables"
FIGURES_DIR = OUTPUTS_DIR / "figures"
KEY_NUMBERS_PATH = TABLES_DIR / "key_numbers.csv"
NOTEBOOKS_DIR = ROOT / "notebooks"
EXCEL_PATH = ROOT / "excel" / "活动奖池计算器.xlsx"              #交付物部分：Excel 奖池计算器（由脚本生成）
REPORT_PATH = ROOT / "report" / "激励活动设计与反作弊报告.md"    #交付物部分：报告（由模板 + key_numbers 生成）
README_PATH = ROOT / "README.md"
README_EN_PATH = ROOT / "README_EN.md"                      # 英文摘要（同样由模板 + key_numbers 生成）

# ---------------- 随机种子：同一个种子 → 每次运行结果完全一样 ----------------
SEED = 2026

# ================= 示例活动：Aurora Wallet「新人福利季」（模拟参数） =================
# 规则：新用户完成首充 → 送 1 次抽奖；每成功邀请 1 位好友完成首充 → 再送 1 次抽奖。
# 奖池：(奖项名称, 平台的成本 USD, 每次抽奖抽中的概率)；概率之和不足 1 的部分 = "谢谢参与"。
CAMPAIGN_PRIZES = [
    ("100 USDT 大奖", 100.0, 0.001),
    ("5 USDT 红包", 5.0, 0.02),
    ("1 USDT 红包", 1.0, 0.10),
    # 手续费券面值 1 USD，但不是每个人都会用掉它；按假设的 50% 核销率，平台的期望成本是 0.5 USD
    ("手续费券（面值 1 USD）", 0.5, 0.30),
]
BIG_PRIZE_NAME = "100 USDT 大奖"

# 抽奖次数也可以用积分兑换：500 积分换 1 次，积分按 0.001 USD/分 估值 → 用户每抽"付出"0.5 USD。
# 有了"用户付出的价值"，RTP（返奖率）= 每抽期望奖励 ÷ 0.5 USD 才有定义；
# 免费送的抽奖没有"付出"，只能报"每抽/每用户的期望成本"。
POINTS_PER_DRAW = 500
USD_PER_POINT = 0.001
COST_PER_DRAW_USD = POINTS_PER_DRAW * USD_PER_POINT  # = 0.5

# 保底：连续 N 抽没出大奖，第 N 抽必出大奖（"硬保底"）。用于评估"给积分抽奖加保底"的真实成本。
PITY_N = 500
PITY_SCAN_N = [200, 500, 1000, 2000, 5000]  # 比较不同保底抽数
# 软保底示例：从第 480 抽开始，每抽大奖概率 +2 个百分点（再叠加第 500 抽的硬保底）
SOFT_PITY_START = 480
SOFT_PITY_STEP = 0.02

# 邀请裂变：第 i 层的每个用户平均成功邀请多少人（K 因子 = 发出邀请数 × 转化率）。
# 第 0 层 = 渠道带来的新用户，第 1 层 = 他们邀请来的人……层数越深，积极性越低。
REFERRAL_K_BY_LEVEL = [0.4, 0.3, 0.2]
REFERRAL_MAX_LEVELS = 3          # 只给前 3 层的邀请发奖励

# 预算：预计参与用户数（与羊毛党识别部分模拟的约 40,000 个账号同一量级）
N_USERS = 40_000
BUDGET_Q = 0.95                  # "超预算概率 ≤ 5%" → 取总成本的 95% 分位数做预算
N_MC_SIMS = 20_000               # 蒙特卡洛模拟活动的次数
BUDGET_CLT_CHECK_SIZES = [200, 2_000, N_USERS]  # 检查 CLT 近似在不同活动规模下准不准（人数）

# 奖池设计（线性规划）的业务目标
DESIGN_TARGET_RTP = 0.90         # 积分口径的目标返奖率
DESIGN_BUDGET_USD = 26_000       # 免费抽奖部分的活动预算
DESIGN_TIGHT_BUDGET_USD = 25_900 # 对照：预算收紧后，预算约束开始"卡住"大奖概率
DESIGN_WIN_RATE_MIN = 0.40       # 用户感知的中奖率（抽到任何奖品的概率）至少 40%
# 每个奖项的概率下限：合规要求公示的奖项至少万分之一（不能"挂名不发"）；
# 运营要求现金红包保持一定出现率（否则线性规划会把它们压到最低）
DESIGN_PRIZE_FLOORS = {
    "100 USDT 大奖": 0.0001,
    "5 USDT 红包": 0.01,
    "1 USDT 红包": 0.05,
    "手续费券（面值 1 USD）": 0.0001,
}

# =================羊毛党识别部分：活动模拟 + 羊毛党识别（模拟参数） =================
# 模拟一次 30 天的「新人任务 + 抽奖 + 邀请返佣」活动，规则与上面的示例活动完全相同：
#   新人任务 = 注册后完成首充（≥ TASK_MIN_DEPOSIT_USD）→ 送 1 次抽奖；
#   每成功邀请 1 位完成新人任务的好友 → 邀请人再得 1 次抽奖（只奖励前 REFERRAL_MAX_LEVELS 层）。
CAMPAIGN_DB_PATH = DATA_DIR / "campaign.duckdb"  # 完整模拟数据（由脚本生成，不提交 git）
SAMPLE_DIR = DATA_DIR / "sample"                 # 每张表 ≤ 1000 行的样例（提交 git，方便直接看）
CAMPAIGN_START_UTC = "2026-11-01 00:00:00"       # 活动开始时间（UTC）
CAMPAIGN_DAYS = 30           # 活动期：注册、完成新人任务都必须在这 30 天内
OBSERVE_DAYS = 7             # 活动结束后、统一发奖前的观察期：风控在发奖前用全部数据审核一次
TASK_MIN_DEPOSIT_USD = 10.0  # 新人任务的首充门槛
SIM_N_ACCOUNTS = 40_000      # 参与账号总数
SIM_SYBIL_SHARE = 0.06       # 羊毛账号占比
SIM_N_RINGS = 20             # 羊毛团伙数（要求 15–25 个）
SIM_HARD_NEGATIVE_SHARE = 0.01  # 困难样本：共用 Wi-Fi 的真实家庭/宿舍用户
