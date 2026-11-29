# -*- coding: utf-8 -*-
"""20 份虚构合同的标注结果（校准用的标注数据，全部手写）。

★ 每一行都是【手写】的：合同编号、字段、信号与「该字段抽得对不对」的人工标注
  都在这里写死，不由被测实现生成。这样校准报告里的「实际正确率」才是独立的证据，
  而不是实现自己算一遍再自己比一遍。

字段含义：
  (合同, 字段, 抽取器, ocr_conf, llm_self, 惩罚项, 一致性, 强制标记, 标注是否正确)

用法：
    python tools/gen_calibration.py            # 写 data/calibration.json
    python tools/gen_calibration.py --check    # 只校验磁盘与手写定义一致
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "data", "calibration.json")

# (合同, 字段, 抽取器, ocr_conf, llm_self, penalties, agreement, markers, correct)
ROWS = [
    # ---- 高置信区：规则抽取、OCR 干净、无惩罚 ----
    ("C01", "party_a", "rule", "0.99", None, (), False, (), True),
    ("C01", "total_fen", "rule", "0.98", None, (), False, (), True),
    ("C01", "sign_date", "rule", "0.97", None, (), False, (), True),
    ("C01", "uscc", "rule", "0.96", None, (), False, (), True),
    ("C02", "party_a", "rule", "0.95", None, (), False, (), True),
    ("C02", "total_fen", "rule", "0.94", None, (), False, (), True),
    ("C02", "sign_date", "rule", "0.93", None, (), False, (), True),
    ("C02", "uscc", "rule", "0.92", None, (), False, (), False),
    # ---- 规则 + 一致性奖励（接近 1，用于验证截断） ----
    ("C03", "total_fen", "rule", "1.00", None, (), True, (), True),
    ("C03", "party_a", "rule", "1.00", None, (), True, (), True),
    ("C03", "sign_date", "rule", "0.99", None, (), True, (), True),
    ("C03", "uscc", "rule", "0.98", None, (), True, (), True),
    # ---- ocr_table 中高区 ----
    ("C04", "party_a", "ocr_table", "0.99", None, (), False, (), True),
    ("C04", "total_fen", "ocr_table", "0.98", None, (), False, (), True),
    ("C04", "sign_date", "ocr_table", "0.97", None, (), False, (), False),
    ("C04", "uscc", "ocr_table", "0.96", None, (), False, (), True),
    # ---- llm 候选（有 llm_self，几何平均） ----
    ("C05", "party_a", "llm", "0.97", "0.95", (), False, (), True),
    ("C05", "total_fen", "llm", "0.95", "0.94", (), False, (), True),
    ("C05", "sign_date", "llm", "0.93", "0.90", (), False, (), True),
    ("C05", "uscc", "llm", "0.91", "0.88", (), False, (), False),
    ("C06", "party_a", "llm", "0.96", "0.93", (), False, (), True),
    ("C06", "total_fen", "llm", "0.94", "0.91", (), False, (), True),
    ("C06", "sign_date", "llm", "0.92", "0.86", (), False, (), False),
    ("C06", "uscc", "llm", "0.90", "0.84", (), False, (), False),
    # ---- 单惩罚：stamp_overlap ----
    ("C07", "party_a", "rule", "0.97", None, ("stamp_overlap",), False, (), True),
    ("C07", "total_fen", "rule", "0.96", None, ("stamp_overlap",), False, (), True),
    ("C07", "sign_date", "rule", "0.95", None, ("stamp_overlap",), False, (), False),
    ("C07", "uscc", "rule", "0.94", None, ("stamp_overlap",), False, (), False),
    # ---- 单惩罚：ambiguous_location ----
    ("C08", "party_a", "ocr_table", "0.98", None, ("ambiguous_location",), False, (), True),
    ("C08", "total_fen", "ocr_table", "0.96", None, ("ambiguous_location",), False, (), True),
    ("C08", "sign_date", "ocr_table", "0.94", None, ("ambiguous_location",), False, (), False),
    ("C08", "uscc", "ocr_table", "0.92", None, ("ambiguous_location",), False, (), True),
    # ---- 单惩罚：fuzzy_located ----
    ("C09", "party_a", "llm", "0.95", "0.92", ("fuzzy_located",), False, (), True),
    ("C09", "total_fen", "llm", "0.93", "0.90", ("fuzzy_located",), False, (), False),
    ("C09", "sign_date", "llm", "0.91", "0.87", ("fuzzy_located",), False, (), False),
    ("C09", "uscc", "llm", "0.89", "0.85", ("fuzzy_located",), False, (), False),
    # ---- 双惩罚叠加 ----
    ("C10", "party_a", "rule", "0.98", None, ("stamp_overlap", "fuzzy_located"), False, (), True),
    ("C10", "total_fen", "rule", "0.96", None, ("stamp_overlap", "fuzzy_located"), False, (), False),
    ("C10", "sign_date", "rule", "0.94", None, ("stamp_overlap", "fuzzy_located"), False, (), False),
    ("C10", "uscc", "rule", "0.92", None, ("stamp_overlap", "fuzzy_located"), False, (), False),
    ("C11", "party_a", "ocr_table", "0.99", None, ("ambiguous_location", "fuzzy_located"), False, (), True),
    ("C11", "total_fen", "ocr_table", "0.95", None, ("ambiguous_location", "fuzzy_located"), False, (), False),
    ("C11", "sign_date", "ocr_table", "0.93", None, ("ambiguous_location", "fuzzy_located"), False, (), False),
    ("C11", "uscc", "ocr_table", "0.90", None, ("ambiguous_location", "fuzzy_located"), False, (), False),
    # ---- 冲突（重罚） ----
    ("C12", "party_a", "rule", "0.97", None, ("conflict",), False, (), False),
    ("C12", "total_fen", "rule", "0.96", None, ("conflict",), False, (), False),
    ("C12", "sign_date", "rule", "0.95", None, ("conflict",), False, (), False),
    ("C12", "uscc", "rule", "0.94", None, ("conflict",), False, (), False),
    ("C13", "party_a", "llm", "0.94", "0.90", ("conflict",), False, (), False),
    ("C13", "total_fen", "llm", "0.92", "0.88", ("conflict",), False, (), False),
    ("C13", "sign_date", "llm", "0.90", "0.85", ("conflict",), False, (), False),
    ("C13", "uscc", "llm", "0.88", "0.82", ("conflict",), False, (), False),
    # ---- 冲突 + 其它，最低区 ----
    ("C14", "party_a", "rule", "0.95", None, ("conflict", "stamp_overlap"), False, (), False),
    ("C14", "total_fen", "rule", "0.93", None, ("conflict", "stamp_overlap"), False, (), False),
    ("C14", "sign_date", "rule", "0.90", None, ("conflict", "stamp_overlap"), False, (), False),
    ("C14", "uscc", "rule", "0.88", None, ("conflict", "fuzzy_located"), False, (), False),
    ("C15", "party_a", "ocr_table", "0.92", None, ("conflict", "ambiguous_location"), False, (), False),
    ("C15", "total_fen", "ocr_table", "0.90", None, ("conflict", "ambiguous_location"), False, (), False),
    ("C15", "sign_date", "ocr_table", "0.86", None, ("conflict", "ambiguous_location", "fuzzy_located"), False, (), False),
    ("C15", "uscc", "ocr_table", "0.80", None, ("conflict", "ambiguous_location", "fuzzy_located", "stamp_overlap"), False, (), False),
    # ---- 低 OCR 置信 ----
    ("C16", "party_a", "ocr_table", "0.62", None, (), False, (), False),
    ("C16", "total_fen", "ocr_table", "0.58", None, (), False, (), False),
    ("C16", "sign_date", "ocr_table", "0.55", None, (), False, (), False),
    ("C16", "uscc", "ocr_table", "0.20", None, ("conflict",), False, (), False),
    ("C17", "party_a", "llm", "0.70", "0.60", (), False, (), False),
    ("C17", "total_fen", "llm", "0.66", "0.55", (), False, (), False),
    ("C17", "sign_date", "llm", "0.60", "0.50", (), False, (), False),
    ("C17", "uscc", "llm", "0.30", "0.25", ("conflict", "stamp_overlap"), False, (), False),
    # ---- 强制核对标记：分数很高但必须 flagged ----
    ("C18", "party_a", "rule", "0.99", None, (), False, ("amount_case_mismatch",), True),
    ("C18", "total_fen", "rule", "0.99", None, (), False, ("tax_inconsistent",), False),
    ("C18", "sign_date", "rule", "0.98", None, (), False, ("number_not_in_source",), False),
    ("C18", "uscc", "rule", "0.99", None, (), False, ("uscc_checksum_failed",), False),
    ("C19", "party_a", "rule", "0.98", None, (), False, ("location_missing",), True),
    ("C19", "total_fen", "rule", "0.97", None, (), False, ("milestone_sum_mismatch",), False),
    ("C19", "sign_date", "rule", "0.96", None, (), True, ("amount_case_mismatch", "tax_inconsistent"), True),
    ("C19", "uscc", "rule", "0.95", None, (), False, (), True),
    # ---- 混合：冲突但被标记，验证「标记优先于分数」 ----
    ("C20", "party_a", "llm", "0.93", "0.91", ("conflict",), False, ("amount_case_mismatch",), False),
    ("C20", "total_fen", "llm", "0.91", "0.89", ("conflict",), False, (), False),
    ("C20", "sign_date", "llm", "0.89", "0.86", (), True, (), True),
    ("C20", "uscc", "llm", "0.87", "0.90", (), False, (), True),
]

FIELDS = ("party_a", "total_fen", "sign_date", "uscc")


def rows_as_dicts():
    out = []
    for r in ROWS:
        out.append({
            "contract": r[0], "field": r[1], "extractor": r[2],
            "ocr_conf": r[3], "llm_self": r[4],
            "penalties": list(r[5]), "agreement": r[6],
            "markers": list(r[7]), "correct": r[8],
        })
    return out


def main(argv):
    data = rows_as_dicts()
    payload = json.dumps({"fields": list(FIELDS), "rows": data},
                         ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if "--check" in argv:
        old = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else None
        if old != payload:
            print("[FAIL] 标注数据与手写定义不一致（有人手改过 data/calibration.json？）")
            return 2
        print("[CHECK] 标注数据与手写定义一致  %d 行  PASS" % len(data))
        return 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(payload)
    print("写出 %d 行标注数据（%d 份合同 × %d 字段）-> %s"
          % (len(data), len({r[0] for r in ROWS}), len(FIELDS), OUT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
