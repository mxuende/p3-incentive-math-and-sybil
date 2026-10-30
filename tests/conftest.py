"""测试共用的数据：完整规模（40,000 账号）和小规模（8,000 账号）的模拟活动各生成一次。

为什么放在 conftest：模拟 + 检测要跑几秒钟，多个测试文件共用同一份结果，整套测试才不会太慢。
scope="session" = 整个 pytest 运行期间只生成一次。
"""
import pytest

import config
from src.campaign_sim.build import simulate_campaign


@pytest.fixture(scope="session")
def full_campaign():
    """与 notebook、报告完全相同的那份数据（默认参数 + SEED）。"""
    return simulate_campaign(n_accounts=config.SIM_N_ACCOUNTS, seed=config.SEED)


@pytest.fixture(scope="session")
def small_campaign():
    """小规模版本：用来测结构和规则，跑得快。"""
    return simulate_campaign(n_accounts=8_000, seed=config.SEED)
