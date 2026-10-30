"""中文字体回退测试：换一台没有某个字体的电脑，图里的中文也不能变成方框。"""
import io
import warnings

import matplotlib

matplotlib.use("Agg")  # 测试时不弹窗口
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from src.common import plot_style  # noqa: E402


def test_finds_a_cjk_font_or_warns_clearly():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        font = plot_style.setup_chinese_font()
    if font is None:  # 这台机器一个中文字体都没有 → 必须给出明确警告
        assert any("中文字体" in str(w.message) for w in caught)
    else:
        assert font in plot_style.FONT_FALLBACK
        assert matplotlib.rcParams["font.sans-serif"][0] == font
    assert matplotlib.rcParams["axes.unicode_minus"] is False  # 负号不显示成方框


def test_warns_when_no_cjk_font_available(monkeypatch):
    monkeypatch.setattr(plot_style, "_available_font_names", lambda: set())
    with pytest.warns(UserWarning, match="中文字体"):
        assert plot_style.setup_chinese_font() is None


def test_fallback_order_is_respected(monkeypatch):
    # 同时有 SimHei 和 WenQuanYi 时，应该选排在前面的 SimHei
    monkeypatch.setattr(plot_style, "_available_font_names",
                        lambda: {"WenQuanYi Zen Hei", "SimHei"})
    assert plot_style.setup_chinese_font() == "SimHei"


def test_chinese_text_renders_without_missing_glyphs():
    if plot_style.setup_chinese_font() is None:
        pytest.skip("本机没有中文字体")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fig, ax = plt.subplots()
        ax.set_title("期望成本 -0.45 USD")  # 注意：图中文字用普通减号；"−"(U+2212) 很多中文字体没有
        ax.plot([-1, 1], [-1, 1])
        fig.savefig(io.BytesIO(), format="png")
        plt.close(fig)
    assert not [w for w in caught if "missing" in str(w.message).lower()]
