# -*- coding: utf-8 -*-
"""一键复跑：标注数据 -> 四条 AC 分项 -> 全量 -> 迁移 -> 变异 -> 闸门 -> PII -> 幂等。

用法：
    python verify.py            # 全量（含变异，约 60 秒）
    python verify.py --fast     # 跳过变异与闸门自测
    python verify.py --strict   # 缺任何依赖即判 FAIL（交付方自验用）

退出码 0 表示全过。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PASS = FAIL = SKIP = 0
FAILED = []

PYTEST_BASE = [sys.executable, "-m", "pytest", "-v", "--no-header",
               "-p", "no:cacheprovider", "-o", "addopts="]


def rec(ok, name, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("[PASS] %s%s" % (name, ("  " + detail) if detail else ""))
    else:
        FAIL += 1
        FAILED.append(name)
        print("[FAIL] %s%s" % (name, ("  " + detail) if detail else ""))


def skip(name, why):
    global SKIP
    SKIP += 1
    print("[SKIP] %s  %s" % (name, why))


def run(args, **kw):
    r = subprocess.run(args, cwd=HERE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", **kw)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def count_passed(out):
    """数 PASSED 行，不解析汇总行。

    坑：包内 pytest.ini 若含 addopts=-q，再传 -q 就是双重静默，输出全是进度点、
    没有汇总行，正则取总数会拿到 0（看起来像一条都没跑）。统一 -o addopts= + -v。
    """
    return len(re.findall(r"\bPASSED\b", out))


def pytest_file(rel, label):
    rc, out = run(PYTEST_BASE + [rel])
    n = count_passed(out)
    rec(rc == 0 and n > 0, label, "%d passed" % n)
    return n


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main(argv):
    strict = "--strict" in argv
    fast = "--fast" in argv

    rc, out = run([sys.executable, "tools/gen_calibration.py", "--check"])
    rec(rc == 0, "AC0 标注数据与手写定义一致（可复现）",
        (out.strip().splitlines() or [""])[-1][:70])

    data = json.load(open(os.path.join(HERE, "data", "calibration.json"),
                         encoding="utf-8"))
    rows = data["rows"]
    rec(len(rows) == 80 and len({r["contract"] for r in rows}) == 20,
        "AC0.1 20 份合同 × 4 字段 = 80 个标注字段",
        "n=%d contracts=%d" % (len(rows), len({r["contract"] for r in rows})))

    n1 = pytest_file("tests/test_ac1_formula.py", "AC1 公式各分支（llm_self/多惩罚/截断）")
    n2 = pytest_file("tests/test_ac2_forced_flag.py", "AC2 强制标记无论分数都 flagged")
    n3 = pytest_file("tests/test_ac3_org_override.py", "AC3 按 org 覆盖系数后得分变化")
    n4 = pytest_file("tests/test_ac4_calibration.py", "AC4 校准报告 10 分箱样本数与正确率")
    n5 = pytest_file("tests/test_contract.py", "AC5 契约/复核队列/迁移可升降")

    rc, out = run(PYTEST_BASE)
    total = count_passed(out)
    rec(rc == 0 and total > 0, "AC6 全量测试", "%d passed" % total)
    s = n1 + n2 + n3 + n4 + n5
    rec(s == total, "AC6.1 分项之和 == 全量",
        "%d + %d + %d + %d + %d = %d / 全量 %d" % (n1, n2, n3, n4, n5, s, total))

    if fast:
        skip("AC7 变异自测", "--fast")
        skip("AC9 打包闸门自测", "--fast")
    else:
        rc, out = run([sys.executable, "tools/mutate.py"])
        m = re.search(r"变异 (\d+) 个：CAUGHT (\d+)，MISSED (\d+)，INVALID (\d+)", out)
        if m:
            tot, c, ms, inv = (int(x) for x in m.groups())
            rec(rc == 0 and ms == 0 and inv == 0 and c == tot,
                "AC7 变异自测", "CAUGHT %d / MISSED %d / INVALID %d" % (c, ms, inv))
        else:
            rec(False, "AC7 变异自测", "输出无法解析")

    rc, out = run([sys.executable, "tools/pii_scan.py"])
    mm = re.search(r"RESULT scanned=(\d+) hits=(\d+)", out)
    rec(rc == 0 and mm and mm.group(2) == "0", "AC8 包内无真实个人信息/客户名称",
        ("scanned=%s hits=%s" % mm.groups()) if mm else "无 RESULT 行")

    if not fast:
        rc, out = run([sys.executable, "tools/selftest_gate.py"])
        rec(rc == 0, "AC9 打包闸门与扫描器自测",
            (out.strip().splitlines() or [""])[-1][:60])

    # AC10 校准报告三件产物必须逐字节可复现（它们进 SHA256SUMS，不幂等就 mismatch）
    names = ("calibration.md", "calibration.csv", "calibration_curve.svg")
    rc1, _ = run([sys.executable, "tools/calibrate.py"])
    h1 = {n: sha(os.path.join(HERE, "docs", n)) for n in names}
    rc2, _ = run([sys.executable, "tools/calibrate.py"])
    h2 = {n: sha(os.path.join(HERE, "docs", n)) for n in names}
    rec(rc1 == 0 and rc2 == 0 and h1 == h2, "AC10 校准报告幂等（连跑两次同 sha256）",
        h1["calibration.csv"][:16] + "...")

    # AC11 打包幂等
    rc3, o3 = run([sys.executable, "tools/make_zip.py"])
    z1 = re.search(r"zip sha256 = ([0-9a-f]{64})", o3)
    rc4, o4 = run([sys.executable, "tools/make_zip.py"])
    z2 = re.search(r"zip sha256 = ([0-9a-f]{64})", o4)
    # ★ 不把 zip 的 sha 写进任何包内文件：zip 内含本日志，写进去就永远收敛不了。
    rec(bool(z1 and z2 and z1.group(1) == z2.group(1)), "AC11 打包幂等（连打两次同 sha256）",
        "两次一致" if (z1 and z2) else "未产出")

    print()
    print("SUMMARY %d/%d PASS | SKIP %d（未真跑，不计入通过）"
          % (PASS, PASS + FAIL, SKIP))
    if strict and SKIP:
        print("STRICT: 有 %d 项被跳过，判 FAIL" % SKIP)
        return 1
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
