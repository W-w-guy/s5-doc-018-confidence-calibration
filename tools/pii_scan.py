# -*- coding: utf-8 -*-
"""包内自检：真实个人信息与客户名称扫描。

两类：
  A) PII 模式扫描：手机号、18 位身份证、邮箱、银行卡号。交付物里的所有样本
     都是虚构的（身份证号是构造的、手机号不存在），所以期望 0 命中。
  B) 客户名称扫描：读 data/forbidden_terms.txt。

★ 关于「跳过自身」：扫描脚本自身与词表自身必然含有这些词，若把它们也扫进来，
  永远报命中、且命中的是检查器而不是数据。所以显式跳过并在输出里报出跳过了谁，
  让「0 命中」是可以被复核的，而不是靠隐藏。
"""
from __future__ import annotations

import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 为什么跳过这三个：
#   · tools/pii_scan.py      含正则原文与示例
#   · data/forbidden_terms.txt 是词表本身
#   · tools/selftest_gate.py 必须内置「违规样例」才能证明扫描器真能命中，
#     它含有构造的假号码——不跳过就会永远报命中，且命中的是检查器不是数据。
# 跳过的文件在输出里逐个列出，所以「0 命中」是可复核的。
SKIP_FILES = {"tools/pii_scan.py", "data/forbidden_terms.txt",
              "tools/selftest_gate.py", "SHA256SUMS"}
SKIP_DIRS = {"__pycache__", ".git", "dist", ".pytest_cache", ".hypothesis"}
TEXT_EXT = {".py", ".md", ".txt", ".json", ".ini", ".log", ".csv", ".svg"}

PII_PATTERNS = [
    ("手机号", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("身份证", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
    ("邮箱", re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}")),
    ("银行卡", re.compile(r"(?<!\d)\d{16,19}(?!\d)")),
]


def load_terms():
    p = os.path.join(HERE, "data", "forbidden_terms.txt")
    terms = []
    if not os.path.exists(p):
        return None, p
    for line in open(p, encoding="utf-8"):
        s = line.strip()
        if s and not s.startswith("#"):
            terms.append(s)
    return terms, p


def iter_files():
    for dirpath, dirnames, filenames in os.walk(HERE):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for f in sorted(filenames):
            if os.path.splitext(f)[1].lower() not in TEXT_EXT:
                continue
            rel = os.path.relpath(os.path.join(dirpath, f), HERE).replace(os.sep, "/")
            if rel in SKIP_FILES:
                continue
            yield rel, os.path.join(dirpath, f)


def scan():
    terms, term_path = load_terms()
    hits = []
    scanned = 0
    for rel, path in iter_files():
        scanned += 1
        try:
            text = open(path, encoding="utf-8").read()
        except UnicodeDecodeError:
            continue
        for label, rx in PII_PATTERNS:
            for m in rx.finditer(text):
                hits.append((rel, label, m.group(0)[:14]))
        for t in (terms or []):
            if t.lower() in text.lower():
                hits.append((rel, "禁用词", t))
    return scanned, hits, terms, term_path


def main(argv):
    scanned, hits, terms, term_path = scan()
    if terms is None:
        print("[FAIL] 找不到词表 %s，扫描无从进行（不静默通过）" % term_path)
        return 2
    print("扫描文件 %d 个（跳过：%s）" % (scanned, ", ".join(sorted(SKIP_FILES))))
    print("禁用词 %d 个（来源 %s）" % (len(terms), os.path.basename(term_path)))
    if hits:
        print("命中 %d 处：" % len(hits))
        for rel, label, val in hits[:20]:
            print("  - %s  [%s] %s" % (rel, label, val))
        return 1
    print("PII 与客户名称命中：无")
    print("RESULT scanned=%d hits=0" % scanned)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
