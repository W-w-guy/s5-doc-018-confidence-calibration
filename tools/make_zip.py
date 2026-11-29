# -*- coding: utf-8 -*-
"""打包：变异残留闸门 -> 生成 SHA256SUMS -> 打 zip。

两条硬要求：
1) 幂等：同一份源树连打两次，zip 的 sha256 必须相同（固定 date_time 与
   external_attr）。否则买家用同一份源码打出来的包与你交付的对不上。
2) 闸门：源树里出现任何「被改坏的写法」就拒绝打包（rc=2 并报编号）。
   靠「记得还原」不可靠——进程死在被杀那一刻就会把坏代码留在包里。

「怎么判残留」：不能只看改坏后的文本在不在。判据统一为「old 不在了 且 new 在」，
且按【行块】比较——只做子串比较时，new 是 old 前缀会 100% 误报，
old 是 new 前缀会 100% 漏报，两种都踩过。
"""
from __future__ import annotations

import hashlib
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(HERE, "dist")
NAME = "s5_doc_018_confidence_calibration.zip"

INCLUDE = ["pkg", "tests", "tools", "data", "docs", "alembic",
           "alembic.ini", "ACCEPTANCE.md", "DATA_PROVENANCE.md", "README.md",
           "pytest.ini", "verify.py"]

EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", ".hypothesis", ".git",
                "dist", ".mypy_cache", ".ruff_cache"}
EXCLUDE_FILES = {".verify.lock", "SHA256SUMS", ".DS_Store", "_tmp_conf.db"}
# 运行期数据库与临时文件不进包
EXCLUDE_SUFFIX = (".db", ".sqlite", ".sqlite3", ".log~")
# 下划线开头是临时脚本/日志，不是交付物。
# ★ 但 __init__.py 以下划线开头却是必需文件，必须例外（这个坑踩过两次）。
EXCLUDE_PREFIX = ("_",)
KEEP_ALWAYS = {"__init__.py"}

FIXED_MTIME = (2026, 1, 1, 0, 0, 0)

# 进包但不进 SHA256SUMS 的前缀。判据：跑一遍测试后字节会不会变？会变就不进。
# 注意 docs/calibration.* 是【确定性】产物，每次都逐字节相同，所以它进校验和。
SUMS_SKIP_PREFIX = ("docs/verify", "docs/mutate")


def _variants():
    sys.path.insert(0, HERE)
    from tools.mutate import MUTATIONS
    return [(n, rel, old, new) for n, rel, old, new in MUTATIONS]


def _block_in(text, pattern):
    plines = [l.strip() for l in pattern.splitlines() if l.strip()]
    if not plines:
        return False
    tl = [l.strip() for l in text.splitlines()]
    n = len(plines)
    for i in range(len(tl) - n + 1):
        if tl[i:i + n] == plines:
            return True
    return False


def check_no_mutation_residue(root=None):
    """返回 (ok, 残留列表, 锚点失效列表)。三种情况分开报，不能混。

    root 可传临时副本目录——自测要在副本里注入变异体，绝不能在交付树上注入。
    """
    root = root or HERE
    residue, stale = [], []
    for name, rel, old, new in _variants():
        p = os.path.join(root, rel.replace("/", os.sep))
        if not os.path.isfile(p):
            stale.append((name, rel, "文件不存在"))
            continue
        src = open(p, encoding="utf-8").read()
        if _block_in(src, old):
            continue
        if _block_in(src, new):
            residue.append((name, rel))
        else:
            stale.append((name, rel, "old 与 new 都不在"))
    return (not residue), residue, stale


def _walk_files():
    files = []
    for item in INCLUDE:
        p = os.path.join(HERE, item)
        if os.path.isfile(p):
            files.append(item)
            continue
        if not os.path.isdir(p):
            continue
        for dirpath, dirnames, filenames in os.walk(p):
            dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDE_DIRS)
            for f in sorted(filenames):
                if f in EXCLUDE_FILES or f.lower().endswith(EXCLUDE_SUFFIX):
                    continue
                if f.startswith(EXCLUDE_PREFIX) and f not in KEEP_ALWAYS:
                    continue
                full = os.path.join(dirpath, f)
                files.append(os.path.relpath(full, HERE).replace(os.sep, "/"))
    return sorted(set(files))


def write_sums(files):
    lines = []
    for rel in files:
        if rel.startswith(SUMS_SKIP_PREFIX):
            continue
        p = os.path.join(HERE, rel.replace("/", os.sep))
        h = hashlib.sha256(open(p, "rb").read()).hexdigest()
        lines.append("%s  %s" % (h, rel))
    text = "\n".join(lines) + "\n"
    with open(os.path.join(HERE, "SHA256SUMS"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(text)
    return len(lines)


def make_zip(files):
    os.makedirs(DIST, exist_ok=True)
    out = os.path.join(DIST, NAME)
    if os.path.exists(out):
        os.remove(out)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files + ["SHA256SUMS"]:
            p = os.path.join(HERE, rel.replace("/", os.sep))
            zi = zipfile.ZipInfo(rel, date_time=FIXED_MTIME)
            zi.external_attr = (0o644 & 0xFFFF) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, open(p, "rb").read())
    return out


def main(argv):
    ok, residue, stale = check_no_mutation_residue()
    if not ok:
        print("拒绝打包：源树里残留了变异体，打出去就是坏交付件")
        for name, rel in residue:
            print("  - %s  (%s)" % (name, rel))
        print("先还原这些文件再打包；不要靠「记得」还原，这正是闸门存在的理由。")
        return 2
    print("[闸门] 源树无变异残留  PASS（检查 %d 条变异体）" % len(_variants()))
    for name, rel, why in stale:
        print("[闸门][警告] 锚点失效：%s (%s) — %s" % (name, rel, why))

    files = _walk_files()
    n = write_sums(files)
    skipped = len([f for f in files if f.startswith(SUMS_SKIP_PREFIX)])
    print("[校验和] SHA256SUMS 写出 %d 条（跳过运行产物 %d 个）" % (n, skipped))
    if "--check" in argv:
        print("[检查] 只跑闸门，未打包")
        return 0

    out = make_zip(files)
    print("[打包] %s  %d 字节（%d 个文件）"
          % (NAME, os.path.getsize(out), len(files) + 1))
    print("[打包] zip sha256 = %s"
          % hashlib.sha256(open(out, "rb").read()).hexdigest())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
