"""key_numbers.csv 是报告/README/Excel 的唯一数字来源：重复运行要能安全覆盖、顺序稳定。"""
import re

import pandas as pd
import pytest

from src.common.key_numbers import upsert_key_numbers


def _row(metric, value, note=""):
    return {"metric": metric, "value": value, "unit": "USD", "source_file": "x.csv", "note": note}


def test_upsert_replaces_in_place_and_appends_new(tmp_path):
    path = tmp_path / "key_numbers.csv"
    upsert_key_numbers([_row("a", 1), _row("b", 2)], path)
    upsert_key_numbers([_row("a", 10, "更新"), _row("c", 3)], path)
    df = pd.read_csv(path)
    assert list(df.columns) == ["metric", "value", "unit", "source_file", "note"]
    assert list(df["metric"]) == ["a", "b", "c"]   # a 原地更新，c 追加在最后
    assert list(df["value"]) == [10, 2, 3]


def test_upsert_twice_gives_identical_file(tmp_path):
    path = tmp_path / "key_numbers.csv"
    rows = [_row("a", 1.23456789), _row("b", 2)]
    upsert_key_numbers(rows, path)
    first = path.read_bytes()
    upsert_key_numbers(rows, path)
    assert path.read_bytes() == first


def test_upsert_rejects_missing_columns(tmp_path):
    with pytest.raises(ValueError):
        upsert_key_numbers([{"metric": "a", "value": 1}], tmp_path / "k.csv")


def test_upsert_keeps_other_tasks_rows_byte_identical(tmp_path):
    # 场景：羊毛党识别部分先写了整数指标，之后重跑激励数学部分只更新自己的指标 →羊毛党识别部分的行一个字符都不能变
    path = tmp_path / "key_numbers.csv"
    upsert_key_numbers([_row("sim_rings", 20), _row("sim_f1", 0.875)], path)
    upsert_key_numbers([_row("math_pity_n", 500), _row("math_ev", 0.45)], path)
    first = path.read_text(encoding="utf-8")
    upsert_key_numbers([_row("math_pity_n", 500), _row("math_ev", 0.45)], path)
    assert path.read_text(encoding="utf-8") == first
    assert "sim_rings,20," in first and "math_pity_n,500," in first  # 整数不写成 20.0 / 500.0


# ---------------- 可追溯性：按"指标名 / 行标识"找到源表里的那一格 ----------------
# 旧版测试只要求"源表里随便某个数字等于它"——0、1、20 这种数字几乎总能碰巧找到。
# 现在每个指标都要指明：在 source_file 的哪一行（行标识）、哪一列。
# 写法 1：长表（有 metric/value 两列）→ 源表里的 metric 名；同名的不用写（如 sybil_budget.csv）。
LONG_NAMES = {
    "lottery_ev_cost_per_draw": "ev_cost", "lottery_rtp_points": "rtp_points", "lottery_platform_margin": "platform_margin", "lottery_sd_per_draw": "sd",
    "lottery_p_any_win": "p_any_win",
    "referral_invites_per_seed": "expected_invites_per_seed", "referral_reward_cost_per_seed": "reward_cost_per_seed",
    "referral_infinite_levels_invites": "infinite_levels_invites",
    "referral_total_cost_per_new_user": "total_cost_per_new_user",
    "referral_attack_k15_invites_per_seed": "attack_k1.5_invites_per_seed",
    "referral_level4_plus_population_share": "level4_plus_population_share",
    "referral_mean_draws_incl_level4_plus": "mean_draws_per_user_incl_level4_plus",
    "referral_level4_plus_draws_rel_change": "level4_plus_mean_draws_rel_change",
    "campaign_n_users": "n_users", "campaign_mean_draws_per_user": "mean_draws_per_user",
    "campaign_cost_per_user": "cost_per_user", "campaign_expected_cost": "expected_total_cost",
    "campaign_cost_sd": "total_cost_sd", "budget_p_over_if_mean": "p_over_if_budget_equals_mean",
    "budget_p_over_if_clt": "p_over_if_budget_equals_clt_p95", "budget_buffer_over_mean_mc": "buffer_over_mean_mc",
    "delay_cashout_turnover_slowdown": "turnover_slowdown", "delay_cashout_mean_days_to_cashout": "mean_days_to_cashout",
    "delay_cashout_mean_days_locked": "mean_days_locked_if_delayed",
}
SCHEMES = {"current": "现行方案", "A": "A 中奖感优先", "B": "B 大奖吸睛", "C": "C 均衡"}
SOFT = "软保底（第 480 抽起每抽 +2%）+ 500 抽硬保底"
# 写法 2：宽表 → ({行标识列: 值}, 取值的列)
WIDE = {
    "lottery_big_prize_cost_share": ({"prize": "100 USDT 大奖"}, "cost_share"),
    "lottery_big_prize_square_share": ({"prize": "100 USDT 大奖"}, "square_share"),
    "pity_n": ({"label": "500 抽保底"}, "pity_n"),
    "pity_effective_big_rate": ({"label": "500 抽保底"}, "effective_big_rate"),
    "pity_expected_draws_to_big": ({"label": "500 抽保底"}, "expected_draws_to_big"),
    "pity_cost_per_draw": ({"label": "500 抽保底"}, "cost_per_draw_usd"),
    "pity_rtp_points": ({"label": "500 抽保底"}, "rtp_points"),
    "pity_share_big_from_pity": ({"label": "500 抽保底"}, "share_big_from_pity"),
    "pity_extra_cost_per_draw": ({"label": "500 抽保底"}, "extra_cost_vs_no_pity_usd"),
    "pity_points_loss_per_draw": ({"label": "500 抽保底"}, "points_loss_per_draw_usd"),
    "pity_soft_cost_per_draw": ({"label": SOFT}, "cost_per_draw_usd"),
    "pity_soft_rtp_points": ({"label": SOFT}, "rtp_points"),
    "big_prize_expected_count": ({}, "expected_count"),
    "big_prize_p95_count": ({}, "poisson_quantile"),
    "design_budget_usd": ({"scheme": "现行方案"}, "budget_usd"),
    "design_B_budget_slack_clt_usd": ({"scheme": "B 大奖吸睛"}, "budget_slack_clt_usd"),
    "design_tight_budget_usd": ({"scheme": "B 大奖吸睛"}, "budget_usd"),
    "design_B_big_prize_prob_tight": ({"scheme": "B 大奖吸睛"}, "big_prize_prob"),
    "delay_cashout_prioritized_coverage": ({"item": "按优先级只看前 2,000 个"}, "share"),
    "redteam_combined_saving_per_extra_legit_usd": ({"scenario": "red_team", "auto_block": "combined"},
                                                    "saving_per_extra_legit_usd"),
    "redteam_combined_extra_legit_blocked": ({"scenario": "red_team", "auto_block": "combined"},
                                             "extra_legit_blocked"),
    "policy_red_team_combined_blocked_legit": ({"scenario": "red_team", "policy": "combined_review"},
                                               "blocked_legit"),
    "policy_review_capacity": ({"scenario": "baseline", "policy": "rules_review"}, "review_capacity"),
    "rule_deposit_and_run_legit_hit_rate": ({"name": "deposit_and_run"}, "真实用户命中率"),
    "rule_deposit_and_run_sybil_hit_rate": ({"name": "deposit_and_run"}, "羊毛党命中率"),
}
SCEN = "(baseline|red_team|red_team_delayed_cashout)"
# 写法 3：按命名规律批量生成的指标
PATTERNS = [
    (r"sybil_(rules|graph|isolation_forest|combined)_(precision|recall|f1|hard_negative_fpr|budget_saved_usd)",
     lambda m: ({"method": m[1]}, m[2])),
    (r"sybil_(red_team|red_team_delayed_cashout)_(rules|graph|isolation_forest|combined)_(recall|precision)",
     lambda m: ({"scenario": m[1], "method": m[2]}, m[3])),
    (rf"policy_{SCEN}_(block_plus_review_recall|n_review|blocked_legit)",
     lambda m: ({"scenario": m[1], "policy": "rules_review"}, m[2])),
    (rf"(stealth|human_farm)_{SCEN}_(blocked|reviewed|missed)",
     lambda m: ({"scenario": m[2], "modus_operandi": m[1]}, m[3])),
    (r"design_(current|A|B|C)_(win_rate|big_prize_prob|p_over_budget_mc)", lambda m: ({"scheme": SCHEMES[m[1]]}, m[2])),
    (r"budget_clt_rel_diff_n(\d+)", lambda m: ({"n_users": m[1]}, "clt_vs_mc_rel_diff")),
    (r"budget_clt_p_over_n(\d+)", lambda m: ({"n_users": m[1]}, "p_over_at_clt_budget_mc")),
    (r"sim_(\w+)", lambda m: m[1]),
]
# 写法 4：少数指标本身就是"按定义从整张表里挑出来"的 → 直接写出定义
HARD_PITY = "soft_start != soft_start"  # 软保底起点为空（NaN ≠ NaN）= 只有硬保底的行


def _breakeven_row(s):
    """积分口径 RTP ≤ 100% 的硬保底行里，保底抽数最小的那一行（盈亏点）。"""
    ok = s.query(HARD_PITY).query("rtp_points <= 1").dropna(subset=["pity_n"])
    return ok.loc[ok["pity_n"].idxmin()]


AGGREGATES = {
    "pity_mc_max_abs_z": lambda s: pd.to_numeric(s["z"]).abs().max(),      # 精确解 vs 蒙特卡洛的最大 |z|
    "pity_min_n_rtp_le_100": lambda s: _breakeven_row(s)["pity_n"],
    "pity_breakeven_cost_per_draw": lambda s: _breakeven_row(s)["cost_per_draw_usd"],
}


def locate(metric, source):
    """返回 metric 在源表 source（DataFrame）中对应的那一格；找不到行标识就报错。"""
    if metric in AGGREGATES:
        return float(AGGREGATES[metric](source))
    spec = WIDE.get(metric) or LONG_NAMES.get(metric)
    for pattern, make in PATTERNS:
        if spec is None and re.fullmatch(pattern, metric):
            spec = make(re.fullmatch(pattern, metric))
    if spec is None and "metric" in source.columns and metric in set(source["metric"]):
        spec = metric                                   # 长表里同名
    if spec is None:
        raise KeyError(f"{metric}：没有写明它在源表里的位置（在本文件的 LONG_NAMES / WIDE / PATTERNS 里补一条）")
    where, col = ({"metric": spec}, "value") if isinstance(spec, str) else spec
    mask = pd.Series(True, index=source.index)
    for c, v in where.items():
        mask &= source[c].astype(str) == str(v)
    assert mask.sum() == 1, f"{metric}：行标识 {where} 在源表里匹配到 {mask.sum()} 行"
    return float(pd.to_numeric(source.loc[mask, col]).iloc[0])


def test_key_numbers_traceable_to_source_tables_by_identifier():
    # 全局约束：每个关键数字都必须能在它标注的 source_file 的【那一格】找到（key_numbers 保留 6 位小数）
    from config import KEY_NUMBERS_PATH, ROOT

    if not KEY_NUMBERS_PATH.exists():
        pytest.skip("尚未生成 key_numbers.csv（先运行 python run_all.py）")
    key = pd.read_csv(KEY_NUMBERS_PATH, encoding="utf-8")
    assert key["metric"].is_unique
    wrong = []
    for _, row in key.iterrows():
        source = pd.read_csv(ROOT / row["source_file"], encoding="utf-8")
        found = locate(row["metric"], source)
        if not abs(found - row["value"]) <= 5e-7 + 1e-9 * abs(row["value"]):
            wrong.append((row["metric"], row["value"], found))
    assert wrong == []


def test_locate_rejects_ambiguous_or_unknown_metrics():
    source = pd.DataFrame({"method": ["rules", "rules"], "recall": [0.9, 0.8]})
    with pytest.raises(AssertionError):
        locate("sybil_rules_recall", source)          # 行标识不唯一 → 不能算"追溯到了"
    with pytest.raises(KeyError):
        locate("some_new_metric", source)             # 新指标必须先写明位置
