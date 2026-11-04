"""报告、README、run_all 的"质量门槛"测试：结构、措辞、可复现。

- 报告必须先给结论，并包含 6 个规定章节；每个分析章节都按"发现 → 证据 → 建议 → 预期影响 → 局限"写；
- 公开仓库不能出现禁用词（扫描 README、报告、docs、代码、notebook、Excel）；
- run_all.py 要能被 import、暴露 main()，用 pathlib、不写死本机路径，notebook 重跑要逐字节稳定。
"""
import json
import re

import openpyxl
import pytest

import config

ROOT = config.ROOT
REPORT_SECTIONS = ["奖池方案对比与推荐", "保底机制的真实成本", "预算设定（95% 分位）", "概率公示与合规",
                   "羊毛党识别效果与拦截策略", "局限"]
SO_WHAT = ["先看结果", "依据", "我的建议", "预计效果", "需要注意"]
# 禁用词用 unicode 转义编码，避免本测试文件自己出现完整的词；扫描时不区分大小写
BANNED = [
    "\u8d4c",
    "\u535a\u5f69",
    "\u0063\u0061\u0073\u0069\u006e\u006f",
    "\u0067\u0061\u006d\u0062\u006c",
    "\u0062\u0061\u0063\u0063\u0061\u0072\u0061\u0074",
    "\u767e\u5bb6\u4e50",
    "\u8f6e\u76d8",
    "\u0072\u006f\u0075\u006c\u0065\u0074\u0074\u0065",
    "\u5e84\u5bb6",
    "\u0068\u006f\u0075\u0073\u0065\u0020\u0065\u0064\u0067\u0065",
    "\u0068\u006f\u0075\u0073\u0065\u0065\u0064\u0067\u0065",
    "\u4e0b\u6ce8",
    "\u5f69\u7968",
    "\u8001\u864e\u673a",
    "\u8f6c\u76d8",
    "\u771f\u4eba\u89c6\u8baf",
]


def _report():
    return config.REPORT_PATH.read_text(encoding="utf-8")


def _readme():
    return config.README_PATH.read_text(encoding="utf-8")


def _h2(text):
    return [re.sub(r"^\d+\.\s*", "", h).strip() for h in re.findall(r"^## (.+)$", text, flags=re.M)]


def test_report_puts_conclusions_first_and_has_required_sections():
    headings = _h2(_report())
    assert "结论" in headings[0], f"第一个章节应该是结论：{headings[:2]}"
    positions = [headings.index(s) for s in REPORT_SECTIONS]  # 缺章节会在这里报 ValueError
    assert positions == sorted(positions), "章节顺序不对"


def test_each_analysis_section_answers_so_what():
    text = _report()
    chunks = re.split(r"^## ", text, flags=re.M)
    for name in REPORT_SECTIONS[:-1]:
        body = next(c for c in chunks if c.split("\n", 1)[0].endswith(name))
        idx = [body.find(label) for label in SO_WHAT]
        assert -1 not in idx, f"「{name}」缺少 {SO_WHAT[idx.index(-1)]}"
        assert idx == sorted(idx), f"「{name}」没有按 发现→证据→建议→预期影响→局限 的顺序"


def test_report_discloses_honestly():
    text = _report()
    for phrase in ["模拟", "自己出题", "自查复盘后", "延迟提现", "复核"]:
        assert phrase in text, phrase


def test_docs_reference_existing_figures():
    text = _report()
    links = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text)
    assert len(links) >= 7
    for link in links:
        assert (config.REPORT_PATH.parent / link).resolve().exists(), link
    for fig in config.FIGURES_DIR.glob("*.png"):          # 每张图都在报告里用到
        assert fig.name in text, fig.name


def test_readme_first_screen():
    text = _readme()
    first_screen = text[: text.find("## ", text.find("## ") + 3)]  # 第二个二级标题之前
    assert "模拟数据" in first_screen and "Aurora Wallet" in first_screen
    for phrase in ["pip install -r requirements.txt", "python run_all.py", "RTP", "SQL", "Excel"]:
        assert phrase in text, phrase
    assert "激励活动设计与反作弊报告.md" in text and "活动奖池计算器.xlsx" in text


def test_english_summary_is_linked_and_keeps_the_caveats():
    assert _readme().splitlines()[1] == "English summary: [README_EN.md](README_EN.md)"
    en = config.README_EN_PATH.read_text(encoding="utf-8")
    for phrase in ["All data is simulated", "assumes correct review verdicts", "Sybil (airdrop-farming) detection",
                   "lucky draws / referral rewards", "How to run", "Repository layout", "requirements-lock.txt"]:
        assert phrase in en, phrase
    from src.report.render_docs import load_values

    v = load_values()                                   # 红队覆盖率要排在基线 100% 之前
    red = f"{v['policy_red_team_block_plus_review_recall']:.1%}"
    base = f"{v['policy_baseline_block_plus_review_recall']:.1%}"
    assert en.index(red) < en.index(base)


def _public_texts():
    """公开仓库里所有给人看的文字（tests/ 除外：这里要写出禁用词清单）。"""
    paths = [config.README_PATH, config.README_EN_PATH, config.REPORT_PATH, ROOT / "config.py", ROOT / "run_all.py",
             ROOT / "requirements.txt", *ROOT.glob("docs/*.md"), *ROOT.glob("src/**/*.py"),
             *ROOT.glob("src/**/*.md"), *ROOT.glob("outputs/tables/*.csv"), *ROOT.glob("data/sample/*.csv")]
    for path in paths:
        yield path.name, path.read_text(encoding="utf-8")
    for nb in ROOT.glob("notebooks/*.ipynb"):
        for cell in json.loads(nb.read_text(encoding="utf-8"))["cells"]:
            yield nb.name, "".join(cell["source"])
            for out in cell.get("outputs", []):            # 只扫文字输出，不扫图片的 base64
                yield nb.name, "".join(out.get("text", "")) + "".join(out.get("data", {}).get("text/plain", ""))
    wb = openpyxl.load_workbook(config.EXCEL_PATH)
    for ws in wb.worksheets:
        yield config.EXCEL_PATH.name, ws.title + " ".join(str(c.value) for row in ws.iter_rows() for c in row
                                                            if isinstance(c.value, str))


def test_no_banned_wording():
    """禁用词扫描"""
    hits = [(name, word) for name, text in _public_texts() for word in BANNED if word in text.lower()]
    assert hits == []


def test_run_all_exposes_main_and_uses_stable_nbconvert():
    import run_all

    assert callable(run_all.main)
    cmd = run_all.nbconvert_command(ROOT / "notebooks" / "01_incentive_math.ipynb")
    assert "--ExecutePreprocessor.record_timing=False" in cmd and "--inplace" in cmd
    assert [p.name for p in run_all.NOTEBOOKS] == ["01_incentive_math.ipynb", "02_sybil_detection.ipynb"]


def test_code_is_windows_safe():
    # 不写死本机路径、run_all 只用 pathlib；所有 .py 的 open()/read_text()/write_text() 都写明 UTF-8
    for path in [ROOT / "run_all.py", ROOT / "config.py", *ROOT.glob("src/**/*.py")]:
        text = path.read_text(encoding="utf-8")
        assert "/home/" not in text and "C:\\" not in text, path.name
        for call in re.findall(r"(?:open|read_text|write_text)\([^)]*\)", text):
            assert "encoding" in call or "rb" in call or "wb" in call, f"{path.name}: {call}"
    assert "os.path" not in (ROOT / "run_all.py").read_text(encoding="utf-8")


def test_notebooks_have_no_timing_metadata():
    # nbconvert 加 --ExecutePreprocessor.record_timing=False 后，重跑 notebook 文件不会因为时间戳而变化
    for nb in ROOT.glob("notebooks/*.ipynb"):
        for cell in json.loads(nb.read_text(encoding="utf-8"))["cells"]:
            assert "execution" not in cell.get("metadata", {}), nb.name


def test_requirements_include_excel_dependency():
    reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert re.search(r"^openpyxl>=", reqs, flags=re.M)


@pytest.mark.parametrize("phrase", ["对自己出本金的批量账号", "sybil_delay_cost.csv"])
def test_cash_out_signal_is_scoped_not_overclaimed(phrase):
    # "提现是羊毛党唯一跳不过去的一步"是夸大：真人众包不提现，延迟提现也能绕开 → 统一改成有边界的说法
    texts = dict(_public_texts())
    for word in ["唯一跳不过去", "躲不开", "躲不掉"]:
        assert not any(word in t for _, t in _public_texts()), word
    assert phrase in _report() and phrase in texts["features.py"]
