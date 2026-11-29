# -*- coding: utf-8 -*-
"""变异测试：把关键规则逐处改坏，断言测试必须变红。

三条纪律（踩过多次）：
  1) 变异只在系统临时目录的副本里做，交付树全程只读；跑完比对 pkg/ 的 sha256。
     不能「改了再 finally 还原」——进程被墙钟杀掉就会把坏代码留在包里。
  2) 结果分三类：CAUGHT / MISSED / INVALID。INVALID = 锚点没命中，意思是
     这条防线压根没被验证，必须当缺陷修，不能当噪声放过。
  3) 锚点必须是文件里的【完整一行】（含行尾注释）。写子串会两头翻车：
     new 是 old 的前缀时闸门 100% 误报，old 是 new 的前缀时 100% 漏报。
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = "pkg/engine.py"

MUTATIONS = [
    ("M1 rule 先验 0.95->0.90", ENGINE,
     'EXTRACTOR_PRIORS = {\n    "rule": Decimal("0.95"),\n    "ocr_table": Decimal("0.90"),\n    "llm": Decimal("0.80"),\n}',
     'EXTRACTOR_PRIORS = {\n    "rule": Decimal("0.90"),\n    "ocr_table": Decimal("0.90"),\n    "llm": Decimal("0.80"),\n}'),
    ("M2 关掉几何平均（改用基础分直接乘）", ENGINE,
     "USE_GEOMETRIC_MEAN_WITH_LLM_SELF = True",
     "USE_GEOMETRIC_MEAN_WITH_LLM_SELF = False"),
    ("M3 conflict 惩罚 0.50->0.60", ENGINE,
     '    "conflict": Decimal("0.50"),             # 规则与大模型结论冲突',
     '    "conflict": Decimal("0.60"),             # 规则与大模型结论冲突'),
    ("M4 一致性奖励 0.05->0.10", ENGINE,
     'AGREEMENT_BONUS = Decimal("0.05")', 'AGREEMENT_BONUS = Decimal("0.10")'),
    ("M5 关掉一致性奖励", ENGINE,
     "USE_AGREEMENT_BONUS = True", "USE_AGREEMENT_BONUS = False"),
    ("M6 上限截断 1->0.99", ENGINE,
     'CLAMP_HIGH = Decimal("1")', 'CLAMP_HIGH = Decimal("0.99")'),
    ("M7 下限截断 0->0.01", ENGINE,
     'CLAMP_LOW = Decimal("0")', 'CLAMP_LOW = Decimal("0.01")'),
    ("M8 多惩罚叠加改成取最小", ENGINE,
     "        p = p * PENALTIES[n]", "        p = min(p, PENALTIES[n])"),
    ("M9 阈值判据 < 改成 <=", ENGINE,
     "    if confidence < threshold:", "    if confidence <= threshold:"),
    # ★ 不能用「删掉一整行」的写法：删除型变异没有「改坏后的文本」可供闸门比对
    #   （new 为空串时闸门只能判成锚点失效），必须改成替换。
    ("M10 强制标记改写（tax_inconsistent 失效）", ENGINE,
     '    "tax_inconsistent",', '    "tax_inconsistent_v2",'),
    ("M11 置信度精度 6 位->4 位", ENGINE,
     'CONF_DECIMALS = "0.000001"          # 置信度保留 6 位小数',
     'CONF_DECIMALS = "0.0001"            # 置信度保留 6 位小数'),
    # ★ 不能用 `ROUNDING = ROUND_DOWN`：engine 只 import 了 ROUND_HALF_UP，
    #   改完是导入期 NameError，测试整套红但一行 FAILED 都没有——会被误记成 MISSED。
    #   decimal 的舍入常量本身是字符串，直接在调用点换值才不会引入导入错误。
    ("M12 舍入方式 HALF_UP->DOWN", ENGINE,
     "    return x.quantize(Decimal(CONF_DECIMALS), rounding=ROUNDING)",
     '    return x.quantize(Decimal(CONF_DECIMALS), rounding="ROUND_DOWN")'),
    ("M13 默认复核阈值 0.90->0.85", ENGINE,
     'DEFAULT_REVIEW_THRESHOLD = Decimal("0.90")',
     'DEFAULT_REVIEW_THRESHOLD = Decimal("0.85")'),
    ("M14 score_field 不套用外部配置（org 覆盖失效）", "pkg/confidence.py",
     "    if config:\n        cfg.update(config)",
     "    if False:\n        cfg.update(config)"),
    ("M15 resolve 只读 default 行（org 覆盖失效）", "pkg/config_store.py",
     "            ConfidenceConfig.org_id.in_([E.DEFAULT_ORG, org]),",
     "            ConfidenceConfig.org_id.in_([E.DEFAULT_ORG]),"),
    ("M16 不留配置版本记录", ENGINE,
     "RECORD_CONFIG_VERSION = True", "RECORD_CONFIG_VERSION = False"),
    ("M17 分箱边界 [0,0.1) 改成按 0.2 宽（少一半箱）", "tools/calibrate.py",
     'BIN_WIDTH = Decimal("0.1")', 'BIN_WIDTH = Decimal("0.2")'),
    ("M18 分箱正确率分母用总数而非箱内数", "tools/calibrate.py",
     '            "accuracy": (Decimal(ok) / Decimal(n)) if n else None,',
     '            "accuracy": (Decimal(ok) / Decimal(len(scored))) if n else None,'),
]

BUSINESS_TESTS = (
    "tests/test_ac1_formula.py",
    "tests/test_ac2_forced_flag.py",
    "tests/test_ac3_org_override.py",
    "tests/test_ac4_calibration.py",
    "tests/test_contract.py",
)
COPY_DIRS = ("pkg", "tests", "tools", "data", "alembic", "docs")
COPY_FILES = ("pytest.ini", "alembic.ini")


def _fingerprint(root):
    h = {}
    for d in ("pkg", "alembic", "tools", "data"):
        base = os.path.join(root, d)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [x for x in dirnames if x != "__pycache__"]
            for f in sorted(filenames):
                if f.endswith((".py", ".json", ".ini")):
                    p = os.path.join(dirpath, f)
                    h[os.path.relpath(p, root).replace(os.sep, "/")] = \
                        hashlib.sha256(open(p, "rb").read()).hexdigest()
    return h


def _copy_tree(dst):
    for d in COPY_DIRS:
        src = os.path.join(HERE, d)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(dst, d),
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc",
                                                          ".pytest_cache"))
    for f in COPY_FILES:
        src = os.path.join(HERE, f)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(dst, f))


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


def _run(root):
    args = [sys.executable, "-m", "pytest", "-v", "--no-header",
            "-p", "no:cacheprovider", "-o", "addopts="] + list(BUSINESS_TESTS)
    r = subprocess.run(args, cwd=root, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (r.stdout or "") + (r.stderr or "")
    failed = set()
    for line in out.splitlines():
        for tag in ("FAILED ", "ERROR "):
            if tag in line:
                tail = line.split(tag, 1)[1].strip()
                if "::" in tail:
                    failed.add(tail.split("::")[0].strip())
                elif tail and not tail.startswith("[") and " " not in tail.strip():
                    failed.add(tail.strip())
                break
    # ★ 只看 FAILED 行会漏掉「导入期就崩」的变异：那时 rc!=0 但一行 FAILED 都没有，
    #   会被误记成 MISSED（假阴性）。rc!=0 一律算抓到，并在备注里说明是哪种。
    if r.returncode != 0 and not failed:
        failed.add("<非零退出：无 FAILED 行，通常是导入期错误>")
    return r.returncode, sorted(x for x in failed if x.startswith("<") or "/" in x or True)


def main(argv):
    before = _fingerprint(HERE)
    tmp = tempfile.mkdtemp(prefix="mut1942_")
    root = os.path.join(tmp, "root")
    _copy_tree(root)

    rc0, failed0 = _run(root)
    if rc0 != 0:
        print("原件（未变异）就不绿，变异测试无意义：%s" % failed0)
        _rm(tmp)
        return 3
    print("%-50s %-8s 全部业务测试通过" % ("原件（未变异）", "PASS"))

    caught = missed = invalid = 0
    for name, rel, old, new in MUTATIONS:
        path = os.path.join(root, rel.replace("/", os.sep))
        src = open(path, encoding="utf-8").read()
        if old not in src:
            invalid += 1
            print("%-50s [INVALID] 锚点没命中（%s）" % (name, rel))
            continue
        open(path, "w", encoding="utf-8", newline="\n").write(src.replace(old, new, 1))
        rc, failed = _run(root)
        open(path, "w", encoding="utf-8", newline="\n").write(src)
        if rc != 0 and failed:
            caught += 1
            print("%-50s [CAUGHT]  %s"
                  % (name, ",".join(f.split("/")[-1] for f in failed)))
        else:
            missed += 1
            print("%-50s [MISSED]  仍然全绿" % name)

    rc1, failed1 = _run(root)
    print("%-50s %-8s %s" % ("还原后复跑", "PASS" if rc1 == 0 else "FAIL", failed1))

    after = _fingerprint(HERE)
    same = before == after
    changed = sorted(k for k in before if before[k] != after.get(k))
    print("%-50s %-8s %s" % ("交付树未被改动", "PASS" if same else "FAIL",
                             "%d 个文件 sha256 一致%s"
                             % (len(after), "" if same else "，变了：%s" % changed)))
    _rm(tmp)

    print()
    print("变异 %d 个：CAUGHT %d，MISSED %d，INVALID %d"
          % (len(MUTATIONS), caught, missed, invalid))
    if not same:
        return 4
    return 0 if (missed == 0 and invalid == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
