"""统一的图表风格 + 中文字体回退。

背景：
    图表是给业务方看的。同一个项目里的图要"长得像一套"：配色、字号、网格线一致；
    更重要的是，换一台电脑（Windows / macOS / Linux）中文不能变成方框。
    所以这里按顺序尝试常见中文字体，找到第一个可用的；一个都没有时给出明确警告。

配色来自 dataviz 规范的默认色板（已用其校验脚本验证色盲可区分）：
    蓝色 = 主角（要强调的那条线/那根柱），灰色 = 背景对照，橙色 = 第二个系列。
    文字一律用黑/灰两种墨色，不用数据颜色写字。
"""
import logging
import warnings

import matplotlib
from matplotlib import font_manager

from config import FIGURES_DIR

# 中文字体回退顺序：Windows → Windows → macOS → Linux → Linux
FONT_FALLBACK = ["Microsoft YaHei", "SimHei", "PingFang SC", "WenQuanYi Zen Hei", "Noto Sans CJK SC"]

COLORS = {
    "blue": "#257de0",        # 系列 1 / 强调
    "orange": "#f47230",      # 系列 2（对比度偏低，必须配直接标注）
    "gray": "#b3b3b3",        # 背景对照（de-emphasis）
    "ink": "#191919",         # 主文字
    "ink_secondary": "#666666",  # 坐标轴、图例、参考线
    "grid": "#e7e7e7",        # 网格线（细、实线、退后）
    "axis": "#c2c2c2",        # 坐标轴线
}


def _available_font_names():
    """本机 matplotlib 能找到的所有字体名（单独成函数，方便测试时模拟"没有中文字体"）。"""
    return {f.name for f in font_manager.fontManager.ttflist}


def setup_chinese_font():
    """按 FONT_FALLBACK 的顺序找第一个可用的中文字体并设为默认；返回字体名，找不到返回 None。"""
    # 负号默认用的是 Unicode 的"−"，很多中文字体没有这个字形，会显示成方框，所以改用普通减号
    matplotlib.rcParams["axes.unicode_minus"] = False
    # 有的中文字体只有一种字重（如文泉驿只有 500），matplotlib 每画一次都会打印"找不到 normal 字重"，
    # 这不影响显示，只是噪音，所以把字体管理器的日志级别调高（缺字形的警告不受影响，仍会提示）
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    available = _available_font_names()
    for name in FONT_FALLBACK:
        if name in available:
            # 把找到的字体放最前面，其余候选和英文字体留作后备
            others = [f for f in FONT_FALLBACK if f != name]
            matplotlib.rcParams["font.family"] = "sans-serif"
            matplotlib.rcParams["font.sans-serif"] = [name, *others, "DejaVu Sans"]
            return name
    warnings.warn(
        "没有找到可用的中文字体（尝试过：" + "、".join(FONT_FALLBACK) + "），图中的中文可能显示为方框。"
        "Windows 一般自带 Microsoft YaHei；Linux 可安装 fonts-wqy-zenhei。",
        UserWarning,
        stacklevel=2,
    )
    return None


def apply_style():
    """设置中文字体和统一的图表风格（细线、浅网格、去掉上/右边框）。返回使用的中文字体名。"""
    font = setup_chinese_font()
    matplotlib.rcParams.update({
        "figure.figsize": (8, 4.5),
        "figure.dpi": 100,
        "savefig.dpi": 150,
        "font.size": 10,
        "axes.titlesize": 12,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.titlecolor": COLORS["ink"],
        "axes.labelcolor": COLORS["ink_secondary"],
        "axes.edgecolor": COLORS["axis"],
        "axes.linewidth": 1,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.axisbelow": True,
        "grid.color": COLORS["grid"],
        "grid.linewidth": 1,
        "grid.linestyle": "-",
        "xtick.color": COLORS["ink_secondary"],
        "ytick.color": COLORS["ink_secondary"],
        "text.color": COLORS["ink"],
        "lines.linewidth": 2,
        "legend.frameon": False,
    })
    return font


def save_figure(fig, filename):
    """把图保存到 outputs/figures/（自动建目录），并关闭图释放内存。返回保存路径。"""
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    path = FIGURES_DIR / filename
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    matplotlib.pyplot.close(fig)
    return path
