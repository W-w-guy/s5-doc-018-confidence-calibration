# -*- coding: utf-8 -*-
"""打包闸门与 PII 扫描器的自测：证明「检出能力来自闸门本身」。

只断言「干净时通过」等于没有闸门——闸门被改成无条件放行时那种断言照样通过。
所以五组：
  1) 干净树必须通过
  2) 逐条注入 18 个变异体，每次都必须被拒且报出对应编号
  3) 把变异清单置空后再注入，必须【检不出】
  4) 排除规则不能误伤 __init__.py，也不能把运行期数据库打进包
  5) PII 扫描器对每条禁止模式都必须真能命中构造的违规样例
所有注入都在系统临时目录的副本里做，交付树只读。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))

import make_zip
from tools.mutate import MUTATIONS
import pii_scan

COPY = ("pkg", "tools", "data", "tests", "alembic", "docs")
COPY_FILES = ("alembic.ini", "pytest.ini")
FAILED = []


def _rm(path):
    for dirpath, dirnames, filenames in os.walk(path, topdown=False):
        for f in filenames:
            try:
                os.remove(os.path.join(dirpath, f))
            except OSError:
                pass
        for d in dirnames:
            try:
                os.rmdir(os.path.join(dirpath, d))
            except OSError:
                pass
    try:
        os.rmdir(path)
    except OSError:
        pass


def _copy():
    tmp = tempfile.mkdtemp(prefix="gate1942_")
    root = os.path.join(tmp, "root")
    os.makedirs(root, exist_ok=True)
    for d in COPY:
        src = os.path.join(HERE, d)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(root, d),
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for f in COPY_FILES:
        src = os.path.join(HERE, f)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(root, f))
    return tmp, root


def rec(ok, label, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", label,
                           ("  " + detail) if detail else ""))
    if not ok:
        FAILED.append(label)


def main(argv):
    tmp, root = _copy()
    try:
        print("== 1) 干净树必须通过 ==")
        ok, residue, stale = make_zip.check_no_mutation_residue(root)
        rec(ok and not residue, "干净树通过", str(residue))

        print("== 2) 逐条注入必须被拒且报出编号 ==")
        for name, rel, old, new in MUTATIONS:
            path = os.path.join(root, rel.replace("/", os.sep))
            src = open(path, encoding="utf-8").read()
            if old not in src:
                rec(False, name, "锚点没命中（变异本身失效）")
                continue
            injected = src.replace(old, new, 1)
            if injected == src:
                rec(False, name, "注入后内容未变化（变异本身无效）")
                continue
            open(path, "w", encoding="utf-8", newline="\n").write(injected)
            ok2, residue2, _ = make_zip.check_no_mutation_residue(root)
            got = [r[0] for r in residue2]
            rec((not ok2) and (name in got), name, "报出 %s" % got)
            open(path, "w", encoding="utf-8", newline="\n").write(src)

        print("== 3) 闸门失效自证（清单置空则检不出）==")
        name0, rel0, old0, new0 = MUTATIONS[0]
        path0 = os.path.join(root, rel0.replace("/", os.sep))
        src0 = open(path0, encoding="utf-8").read()
        open(path0, "w", encoding="utf-8", newline="\n").write(
            src0.replace(old0, new0, 1))
        ok3, residue3, _ = make_zip.check_no_mutation_residue(root)
        rec((not ok3) and residue3, "有残留时能拦住")
        real = make_zip._variants
        try:
            make_zip._variants = lambda: []
            ok4, residue4, _ = make_zip.check_no_mutation_residue(root)
        finally:
            make_zip._variants = real
        rec(ok4 and not residue4, "清单为空时检不出（证明检出能力来自闸门）")
        open(path0, "w", encoding="utf-8", newline="\n").write(src0)

        print("== 4) 排除规则 ==")
        files = make_zip._walk_files()
        rec("pkg/__init__.py" in files, "__init__.py 保留")
        rec(not any(os.path.basename(f).startswith("_probe") for f in files),
            "_probe.py 排除")
        rec(not any(f.endswith((".db", ".sqlite")) for f in files),
            "运行期数据库不进包",
            str([f for f in files if f.endswith((".db", ".sqlite"))]))
        rec("docs/calibration.csv" in files, "校准报告进包")

        print("== 5) PII 扫描器真能命中（每条模式一条违规样例）==")
        samples = {
            "手机号": "联系电话 13800138000 请回电",
            "身份证": "证件号 11010519491231002X",
            "邮箱": "联系 member.one@example.com",
            "银行卡": "卡号 6222021234567890123",
        }
        for label, rx in pii_scan.PII_PATTERNS:
            rec(bool(rx.search(samples[label])), "模式命中：%s" % label,
                samples[label][:20])
        terms, _ = pii_scan.load_terms()
        rec(bool(terms) and any(t.lower() in "本单来自 BOBO 平台".lower() for t in terms),
            "禁用词命中", str(terms))
        scanned, hits, _, _ = pii_scan.scan()
        rec(hits == [], "交付树 0 命中", "scanned=%d hits=%d" % (scanned, len(hits)))
    finally:
        _rm(tmp)

    if FAILED:
        print("\nGATE SELFTEST FAIL（%d 项失败）：%s" % (len(FAILED), FAILED))
        return 1
    print("\nGATE SELFTEST PASS（0 项失败）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
