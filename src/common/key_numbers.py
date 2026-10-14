"""关键数字表 outputs/tables/key_numbers.csv 的读写。

背景：
    报告、README、Excel、讲解文档里会反复引用同一批数字（例如"每抽期望成本 0.45 USD"）。
    如果每个地方各算各的，迟早会不一致。所以规定：所有关键数字只写进这一张表，
    其他地方一律从这里引用——这张表就是"唯一的数字来源"。

列：metric（指标英文名）, value（数值）, unit（单位）, source_file（来自哪张表）, note（中文说明）
多个 notebook 会往同一张表里写数字，所以用"有则原地更新、无则追加"的方式，
重复运行时文件内容和行顺序都保持不变。
"""
import pandas as pd

from config import KEY_NUMBERS_PATH

COLUMNS = ["metric", "value", "unit", "source_file", "note"]


def upsert_key_numbers(rows, path=KEY_NUMBERS_PATH):
    """把 rows（list[dict]，每个 dict 含 COLUMNS 这 5 个键）写入 key_numbers.csv。

    已存在的 metric：原地更新数值（行的位置不变）；新的 metric：追加到最后。
    """
    new = pd.DataFrame(rows, dtype=object)  # object：整数和小数混在一列时，不把整数变成 500.0
    missing = [c for c in COLUMNS if c not in new.columns]
    if missing:
        raise ValueError(f"key_numbers 缺少列：{missing}")
    new = new[COLUMNS]

    records = []
    if path.exists():
        # dtype=str：已有的行按原文读回、原样写出（否则 20 会被 pandas 读成 20.0，重跑后文件就变了）
        # keep_default_na=False：空的 note 读回来仍是空字符串，而不是 NaN
        records = pd.read_csv(path, encoding="utf-8", dtype=str, keep_default_na=False).to_dict("records")
    position = {r["metric"]: i for i, r in enumerate(records)}  # 指标名 → 第几行
    for row in new.to_dict("records"):
        if row["metric"] in position:
            records[position[row["metric"]]] = row  # 已有：原地替换
        else:
            position[row["metric"]] = len(records)
            records.append(row)                     # 新的：追加
    # dtype=object：每个值保持自己的类型（整数写成 500 而不是 500.0）
    table = pd.DataFrame(records, columns=COLUMNS, dtype=object)

    path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(path, index=False, encoding="utf-8")
