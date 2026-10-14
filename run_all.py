"""一键重跑整个项目：模拟数据 → 两个 notebook → Excel 计算器 → 报告和 README。

背景：
    作品集要经得起"在我电脑上能跑吗？"的检验。这个脚本从零生成所有产物，而且重复运行结果逐字节相同
    （固定随机种子、notebook 不记录运行时间、Excel 固定文件时间戳），所以 git 里看到的就是脚本跑出来的。

用法（Windows / macOS / Linux 相同）：
    pip install -r requirements.txt
    python run_all.py               # 全部重跑（约 1 分钟）
    python run_all.py --with-tests  # 跑完再执行 pytest
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402  （要先把仓库根目录加入 import 路径）

NOTEBOOKS = [config.NOTEBOOKS_DIR / "01_incentive_math.ipynb", config.NOTEBOOKS_DIR / "02_sybil_detection.ipynb"]


def nbconvert_command(path):
    """原地执行 notebook。record_timing=False：不把运行时间写进文件，重跑后 git 里没有无意义的改动。"""
    return [sys.executable, "-m", "nbconvert", "--to", "notebook", "--execute", "--inplace",
            "--ExecutePreprocessor.record_timing=False", "--ExecutePreprocessor.timeout=1800", str(path)]


def _env():
    """子进程统一用 UTF-8（Windows 默认是 GBK，中文输出会乱码或报错）。"""
    return dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")


def _step(name, func):
    start = time.perf_counter()
    print(f"▶ {name} ...", flush=True)
    result = func()
    print(f"  完成（{time.perf_counter() - start:.1f} 秒）", flush=True)
    return result


def run_notebook(path):
    subprocess.run(nbconvert_command(path), cwd=ROOT, env=_env(), check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="一键重跑：模拟数据 → notebook → Excel → 报告/README")
    parser.add_argument("--with-tests", action="store_true", help="最后运行 pytest")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")       # 老式 Windows 终端打不出的字符用 ? 代替，不报错

    from src.campaign_sim.build import build_campaign_db
    from src.excel.build_excel import build_excel
    from src.report.render_docs import render_all

    start = time.perf_counter()
    # key_numbers.csv 由各步骤追加写入：先删掉，保证行顺序只取决于运行顺序（从零重跑结果逐字节相同）
    config.KEY_NUMBERS_PATH.unlink(missing_ok=True)
    _step("1/5 模拟活动数据（data/campaign.duckdb + data/sample/）", build_campaign_db)
    for i, nb in enumerate(NOTEBOOKS, start=2):
        _step(f"{i}/5 执行 notebooks/{nb.name}", lambda nb=nb: run_notebook(nb))
    result = _step("4/5 生成 Excel 奖池计算器", build_excel)
    print(f"  Excel 公式 vs Python：{result['n_consistent']}/{result['n_checks']} 项一致")
    _step("5/5 生成报告和 README", render_all)
    if args.with_tests:
        _step("测试", lambda: subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT, env=_env(), check=True))
    print(f"全部完成，用时 {time.perf_counter() - start:.0f} 秒。")


if __name__ == "__main__":
    main()
