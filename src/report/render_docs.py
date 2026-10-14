"""报告和 README 的生成器：模板 + key_numbers.csv → Markdown。

背景：
    报告里的数字如果是手打的，改一次参数、重跑一次模型，报告就悄悄过期了，而且没人发现。
    所以报告和 README 都写成模板：数字一律写成 {指标名:格式} 占位符，从 outputs/tables/key_numbers.csv 填入。
    再用 untraced_numbers() 扫一遍生成结果：除了占位符填进来的数字，只允许 allowed_literals() 里
    少数几个来自 config.py 的活动参数（例如"95% 分位"）。出现任何别的数字就报错——
    这样"报告里的每个数字都能追溯到 key_numbers.csv"是被测试保证的，而不是靠自觉。

模板语法（就是 Python 的 str.format）：
    {lottery_ev_cost_per_draw:.2f}   → 0.45
    {budget_p95_mc:,.0f}             → 25,619
    {budget_clt_rel_diff_n200!m:.2%} → 1.19%（!m = 取绝对值：表里存的是 −1.19%，"低估 1.19%"更好读）
    {{ 和 }} 表示字面的花括号。
"""
import re
import string
from pathlib import Path

import pandas as pd

import config
from src.sybil.pipeline import REVIEW_MIN_SCORE
from src.sybil.rules import RULE_FLAG_THRESHOLD

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
DOCS = [(TEMPLATES_DIR / "README.md", config.README_PATH),
        (TEMPLATES_DIR / "report.md", config.REPORT_PATH),
        (TEMPLATES_DIR / "README_EN.md", config.README_EN_PATH)]
GENERATED_NOTE = ("<!-- 本文件由 python run_all.py 自动生成：模板在 src/report/templates/，"
                  "数字来自 outputs/tables/key_numbers.csv。请改模板，不要直接改本文件。 -->\n")
MARK_START, MARK_END = "\x00", "\x01"           # 标记"由占位符填入"的数字，只在检查时使用


def load_values(path=config.KEY_NUMBERS_PATH):
    """key_numbers.csv → {指标名: 数值}。整数保持整数（格式化成 "40,000" 而不是 "40,000.0"）。"""
    table = pd.read_csv(path, encoding="utf-8", dtype=str, keep_default_na=False)
    return {m: int(v) if re.fullmatch(r"-?\d+", v) else float(v) for m, v in zip(table["metric"], table["value"])}


class _Formatter(string.Formatter):
    def __init__(self, mark):
        super().__init__()
        self.mark = mark

    def convert_field(self, value, conversion):
        if conversion == "m":                  # !m：绝对值
            return abs(value)
        return super().convert_field(value, conversion)

    def format_field(self, value, format_spec):
        text = format(value, format_spec)
        return f"{MARK_START}{text}{MARK_END}" if self.mark else text


def render(template, values, mark=False):
    """把模板里的 {指标名:格式} 换成 key_numbers 的数值。mark=True 时给填入的数字加上标记（供检查用）。"""
    return GENERATED_NOTE + _Formatter(mark).vformat(template, (), values)


def allowed_literals():
    """允许直接写在模板里的数字：都是 config.py / 规则代码里的活动参数，不是分析结果。"""
    prizes = [name for name, _, _ in config.CAMPAIGN_PRIZES]
    return prizes + [
        f"{config.BUDGET_Q:.0%} 分位",                                  # 预算分位数（章节名也用它）
        f"超支概率不超过 {1 - config.BUDGET_Q:.0%}",
        *[f"{n:,} 人" for n in config.BUDGET_CLT_CHECK_SIZES],          # CLT 检查用的活动规模
        "F1",                                                           # 指标名，不是数字
        f"第 {config.SOFT_PITY_START} 抽起每抽 +{config.SOFT_PITY_STEP:.0%}",  # 软保底规则
        f"前 {config.REFERRAL_MAX_LEVELS} 层", f"第 {config.REFERRAL_MAX_LEVELS + 1} 层",
        f"{config.CAMPAIGN_DAYS} 天", f"{config.OBSERVE_DAYS} 天",
        f"≥ {config.TASK_MIN_DEPOSIT_USD:g} USD",
        f"≥ {RULE_FLAG_THRESHOLD} 分", f"≥ {REVIEW_MIN_SCORE} 分",
        f"随机种子 {config.SEED}",
        "1 − RTP", "1/N",                                                # 公式里的常数，不是分析结果
        "/24",                                                          # IP 网段的写法，不是数字结论
        "Python 3.13",                                                  # 作者测试用的 Python 版本
        f"{config.BUDGET_Q * 100:.0f}th percentile",                    # README_EN：预算分位数的英文写法
    ]


def untraced_numbers(marked):
    """返回 marked（render(..., mark=True) 的结果）里不能追溯到 key_numbers 的数字。"""
    text = re.sub(f"{MARK_START}.*?{MARK_END}", " ", marked, flags=re.S)   # 占位符填入的数字
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)                     # HTML 注释
    text = re.sub(r"```.*?```", " ", text, flags=re.S)                      # 代码块（命令、文件名）
    text = re.sub(r"`[^`\n]*`", " ", text)                                  # 行内代码（文件名、函数名）
    text = re.sub(r"\]\([^)]*\)", "]", text)                                # 链接地址（图片文件名）
    text = re.sub(r"^(#+\s*)\d+\.\s", r"\1", text, flags=re.M)              # 章节编号 "## 1. "
    text = re.sub(r"^(\s*)\d+\.\s", r"\1", text, flags=re.M)                # 有序列表编号 "1. "
    for literal in sorted(allowed_literals(), key=len, reverse=True):
        text = text.replace(literal, " ")
    return [t.rstrip(".,") for t in re.findall(r"\d[\d,.]*", text)]


def render_all():
    """生成 README.md 和报告；有不能追溯的数字就报错（不写文件）。"""
    values = load_values()
    for template_path, output in DOCS:
        template = template_path.read_text(encoding="utf-8")
        bad = untraced_numbers(render(template, values, mark=True))
        if bad:
            raise ValueError(f"{template_path.name} 里有不能追溯到 key_numbers.csv 的数字：{bad}")
        output.parent.mkdir(parents=True, exist_ok=True)
        text = render(template, values)
        output.write_text(text, encoding="utf-8", newline="\n")   # 统一用 \n 换行：Windows 上生成的文件也和 git 里一致
    return [output for _, output in DOCS]


if __name__ == "__main__":
    for path in render_all():
        print(f"已生成 {path.relative_to(config.ROOT).as_posix()}")
