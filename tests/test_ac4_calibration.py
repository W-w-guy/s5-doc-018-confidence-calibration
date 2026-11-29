# -*- coding: utf-8 -*-
"""AC4：校准报告含 10 个分箱的样本数与实际正确率。

★ 期望计数与正确数是硬编码的字面量，不是「每箱 >= 1」这种弱断言。
  理由：只判非空的话，把某个系数改坏导致样本在箱间移动，断言照样通过。
  硬编码后，任何分箱结果变化都会红——这正是我们想要的敏感性。
"""
import csv
import hashlib
import io
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(HERE, "docs")

# 全部 80 个字段
EXPECTED_N = [2, 1, 2, 7, 11, 10, 9, 7, 14, 17]
EXPECTED_CORRECT = [0, 0, 0, 0, 0, 1, 4, 4, 11, 13]
# 剔除命中强制核对标记的 72 个字段
EXPECTED_N_NM = [2, 1, 2, 7, 10, 10, 9, 7, 14, 10]
EXPECTED_CORRECT_NM = [0, 0, 0, 0, 0, 1, 4, 4, 11, 10]


def run_calibrate():
    r = subprocess.run([sys.executable, "tools/calibrate.py"], cwd=HERE,
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    assert r.returncode == 0, (r.stdout, r.stderr)
    return r.stdout


def read_csv():
    with open(os.path.join(DOCS, "calibration.csv"), encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_report_files_exist():
    for name in ("calibration.md", "calibration.csv", "calibration_curve.svg"):
        p = os.path.join(DOCS, name)
        assert os.path.exists(p), name
        assert os.path.getsize(p) > 0, name


def test_ten_bins_present():
    run_calibrate()
    rows = [r for r in read_csv() if r["table"] == "all"]
    assert len(rows) == 10
    assert [int(r["bin"]) for r in rows] == list(range(10))
    # 区间边界逐档核对，防止把 [0,0.1) 写成别的宽度
    assert [r["lo"] for r in rows] == ["0.0", "0.1", "0.2", "0.3", "0.4",
                                       "0.5", "0.6", "0.7", "0.8", "0.9"]


def test_bin_sample_counts_exact():
    run_calibrate()
    rows = [r for r in read_csv() if r["table"] == "all"]
    assert [int(r["n"]) for r in rows] == EXPECTED_N
    assert sum(EXPECTED_N) == 80


def test_bin_correct_counts_exact():
    run_calibrate()
    rows = [r for r in read_csv() if r["table"] == "all"]
    assert [int(r["correct"]) for r in rows] == EXPECTED_CORRECT


def test_bin_accuracy_is_correct_over_n():
    run_calibrate()
    rows = [r for r in read_csv() if r["table"] == "all"]
    for r in rows:
        n, ok = int(r["n"]), int(r["correct"])
        assert n > 0, r
        assert r["accuracy"] == "%.4f" % (ok / n), r


def test_excluding_forced_marker_table():
    run_calibrate()
    rows = [r for r in read_csv() if r["table"] == "no_forced_marker"]
    assert len(rows) == 10
    assert [int(r["n"]) for r in rows] == EXPECTED_N_NM
    assert [int(r["correct"]) for r in rows] == EXPECTED_CORRECT_NM
    assert sum(EXPECTED_N_NM) == 72


def test_curve_is_monotone_after_removing_forced_markers():
    """剔除强制标记后曲线必须单调不减——这是校准有效性的核心判据。

    若某次改动让曲线在某处倒挂，说明要么数据变了、要么公式变了，必须查。
    """
    run_calibrate()
    rows = [r for r in read_csv() if r["table"] == "no_forced_marker"]
    accs = [float(r["accuracy"]) for r in rows]
    assert accs == sorted(accs), accs


def test_top_bin_is_perfect_after_removing_forced_markers():
    run_calibrate()
    rows = [r for r in read_csv() if r["table"] == "no_forced_marker"]
    assert rows[-1]["accuracy"] == "1.0000"


def test_markdown_has_two_tables_and_ten_rows_each():
    run_calibrate()
    md = open(os.path.join(DOCS, "calibration.md"), encoding="utf-8").read()
    assert "表一 全部字段" in md and "表二" in md
    assert md.count("| 分箱 |") == 2
    # 每张表 10 行数据 + 1 行合计
    assert md.count("| 合计 |") == 2
    for b in range(10):
        assert "| %d | [" % b in md


def test_svg_has_two_series_with_ten_points_each():
    run_calibrate()
    svg = open(os.path.join(DOCS, "calibration_curve.svg"), encoding="utf-8").read()
    assert svg.startswith("<svg")
    assert svg.rstrip().endswith("</svg>")
    assert svg.count("<polyline") == 2
    assert svg.count("<circle") == 20      # 2 条线 × 10 个非空箱


def test_report_is_deterministic():
    """连跑两次，三个产物逐字节相同。产物进 SHA256SUMS，不幂等就会在买家侧 mismatch。"""
    run_calibrate()
    names = ("calibration.md", "calibration.csv", "calibration_curve.svg")
    first = {n: hashlib.sha256(open(os.path.join(DOCS, n), "rb").read()).hexdigest()
             for n in names}
    run_calibrate()
    second = {n: hashlib.sha256(open(os.path.join(DOCS, n), "rb").read()).hexdigest()
              for n in names}
    assert first == second


def test_calibration_data_is_handwritten_and_matches():
    """标注数据必须与手写定义一致（防止有人手改 data/calibration.json 让报告好看）。"""
    r = subprocess.run([sys.executable, "tools/gen_calibration.py", "--check"],
                       cwd=HERE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS" in r.stdout


def test_calibration_data_shape():
    import json
    data = json.load(open(os.path.join(HERE, "data", "calibration.json"),
                          encoding="utf-8"))
    rows = data["rows"]
    assert len(rows) == 80
    assert len({r["contract"] for r in rows}) == 20
    assert {r["field"] for r in rows} == {"party_a", "total_fen", "sign_date", "uscc"}
    # 每个字段在每份合同里各出现一次
    seen = {}
    for r in rows:
        seen.setdefault(r["contract"], []).append(r["field"])
    for c, fs in seen.items():
        assert sorted(fs) == sorted(data["fields"]), (c, fs)
