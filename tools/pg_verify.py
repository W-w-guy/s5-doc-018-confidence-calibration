# -*- coding: utf-8 -*-
"""在真实 PostgreSQL 16 上复核配置表与 AC3（第二条独立验证路径）。

为什么需要这个脚本：
  工单【统一技术约定】指定 PostgreSQL 16 / SQLAlchemy 2 / Alembic，而 pytest 默认
  跑在 sqlite 上（快、无需服务）。两者在「唯一约束、CHECK、审计列、时区、事务」上
  并不等价，所以另开一条真库路径，并与 sqlite 侧交叉验证得分逐字符一致。

用法：
  python tools/pg_verify.py --url postgresql+psycopg2://postgres@127.0.0.1:55434/confdb
  不带 --url 时读环境变量 PG_URL；都没有则 rc=2（明确失败，不静默跳过）。
"""
from __future__ import annotations

import argparse
import os
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "pkg"))

import confidence                      # noqa: E402
import config_store                    # noqa: E402
import engine as E                     # noqa: E402

PASS = FAIL = 0
LINES = []


def rec(ok, name, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        tag = "[PASS]"
    else:
        FAIL += 1
        tag = "[FAIL]"
    line = "%s %s  %s" % (tag, name, detail)
    print(line)
    LINES.append(line)


def scalar(conn, sql, **kw):
    return conn.execute(text(sql), kw).scalar()


CAND = {"field": "total_fen", "extractor": "rule"}
SIGNALS = {"ocr_conf": "0.98", "llm_self": None,
           "penalties": ["conflict"], "agreement": False,
           "markers": []}


def score_with(session, org, cand=CAND, signals=SIGNALS):
    cfg = config_store.resolve(session, org)
    return confidence.score_field(cand, signals, cfg)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=os.environ.get("PG_URL", ""))
    ap.add_argument("--keep", action="store_true",
                    help="保留已有 schema（默认先 DROP SCHEMA public 再重建，保证可重复执行）")
    a = ap.parse_args(argv)
    url = a.url
    if not url:
        print("[FAIL] 未提供 PostgreSQL 连接串：用 --url 或 PG_URL。"
              "本脚本不在 sqlite 上假装验证真库。")
        return 2

    eng = create_engine(url, future=True)
    with eng.connect() as conn:
        ver = scalar(conn, "select version()")
        vnum = scalar(conn, "select current_setting(CAST(:k AS text))",
                      k="server_version_num")
    rec(str(vnum).startswith("16"), "P1 连到的是 PostgreSQL 16",
        "server_version_num=%s ｜ %s" % (vnum, ver))

    if not a.keep:
        # 不清库的话，第二次跑会读到上一次的 org 覆盖行，行数断言就会假红。
        # 从空 schema 重建，跑多少遍结果都一样。
        with eng.begin() as conn:
            conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))

    # ---- 迁移：Alembic Python API 真跑 upgrade ----
    from alembic import command
    from alembic.config import Config as AlembicConfig
    cfg = AlembicConfig(os.path.join(HERE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    os.environ["DATABASE_URL"] = url
    command.upgrade(cfg, "head")
    with eng.connect() as conn:
        rev = scalar(conn, "select version_num from alembic_version")
    rec(rev == "0001_init", "P2 alembic upgrade head 后回读版本", "alembic_version=%s" % rev)

    # ---- 表与列（从 pg_attribute 读，不靠 ORM 声明） ----
    want_cfg = ["id", "org_id", "site_id", "created_at", "created_by",
                "updated_at", "deleted_at", "config_key", "config_value", "version"]
    want_ver = want_cfg[:7] + ["config_key", "old_value", "new_value",
                               "version", "changed_by", "note"]

    def cols(conn, rel):
        rows = conn.execute(text(
            "select a.attname from pg_attribute a "
            "join pg_class c on c.oid=a.attrelid "
            "join pg_namespace n on n.oid=c.relnamespace "
            "where c.relname=:t and n.nspname='public' and a.attnum>0 "
            "and not a.attisdropped order by a.attnum"), {"t": rel}).fetchall()
        return [r[0] for r in rows]

    with eng.connect() as conn:
        t_cfg = cols(conn, "doc_confidence_config")
        t_ver = cols(conn, "doc_confidence_config_version")
    rec(t_cfg == want_cfg, "P3 doc_confidence_config 列名与顺序",
        "%d 列一致" % len(t_cfg) if t_cfg == want_cfg else str(t_cfg))
    rec(t_ver == want_ver, "P4 doc_confidence_config_version 列名与顺序",
        "%d 列一致" % len(t_ver) if t_ver == want_ver else str(t_ver))

    # ---- 唯一约束与 CHECK 真的建在库里 ----
    with eng.connect() as conn:
        uq = conn.execute(text(
            "select conname, contype, pg_get_constraintdef(oid) from pg_constraint "
            "where conrelid='public.doc_confidence_config'::regclass "
            "and contype in ('u','c') order by conname")).fetchall()
        idx = [r[0] for r in conn.execute(text(
            "select indexname from pg_indexes where tablename='doc_confidence_config'")).fetchall()]
    uq_def = {r[0]: r[2] for r in uq}
    ok_uq = "uq_conf_cfg_org_key" in uq_def and "org_id" in uq_def.get("uq_conf_cfg_org_key", "") \
        and "config_key" in uq_def.get("uq_conf_cfg_org_key", "")
    rec(ok_uq, "P5 唯一约束 (org_id, config_key) 存在于 pg_constraint",
        str(uq_def.get("uq_conf_cfg_org_key")))
    rec("ck_conf_cfg_nonempty" in uq_def, "P6 CHECK 非空约束存在",
        str(uq_def.get("ck_conf_cfg_nonempty")))
    rec("ix_doc_confidence_config_org_id" in idx, "P7 org_id 索引存在", ",".join(idx))

    # ---- 种子：默认系数全部落到 org_id='default' ----
    with Session(eng) as s:
        config_store.seed_defaults(s)
        s.commit()
        n_def = s.execute(text(
            "select count(*) from doc_confidence_config where org_id='default' "
            "and deleted_at is null")).scalar()
        n_all = s.execute(text("select count(*) from doc_confidence_config")).scalar()
    want_n = len(config_store.default_values())
    rec(n_def == want_n and n_all == want_n,
        "P8 默认系数种子行数", "default=%s 全表=%s 期望=%s" % (n_def, n_all, want_n))

    # ---- 三级解析：未覆盖时 org 与 default 同分 ----
    with Session(eng) as s:
        base_default = score_with(s, "default")
        base_orgb = score_with(s, "org-b")
    rec(base_orgb["confidence"] == base_default["confidence"],
        "P9 未覆盖的 org 与 default 得分相同（三级兜底生效）",
        "org-b=%s default=%s" % (base_orgb["confidence"], base_default["confidence"]))

    # ---- AC3：按 org 覆盖系数后，同一候选得分随之变化（真库） ----
    with Session(eng) as s:
        config_store.set_override(s, "org-a", "penalty.conflict", "0.80",
                                  "evaluation_engineer", "本单放宽冲突惩罚")
        s.commit()
    with Session(eng) as s:
        org_a = score_with(s, "org-a")
        default_after = score_with(s, "default")
        cfg_a = config_store.resolve(s, "org-a")
        cfg_d = config_store.resolve(s, "default")
    rec(org_a["confidence"] != base_default["confidence"],
        "P10 AC3 同一候选在覆盖前后得分变化（PostgreSQL）",
        "覆盖前=%s 覆盖后=%s" % (base_default["confidence"], org_a["confidence"]))
    rec(str(cfg_a["penalty.conflict"]) == "0.80" and str(cfg_d["penalty.conflict"]) == "0.50",
        "P11 覆盖只影响该 org，default 不变",
        "org-a=%s default=%s" % (cfg_a["penalty.conflict"], cfg_d["penalty.conflict"]))
    rec(default_after["confidence"] == base_default["confidence"],
        "P12 覆盖 org-a 后 default 得分一字符不变",
        "%s" % default_after["confidence"])

    # ---- 版本记录留痕 ----
    with Session(eng) as s:
        h = config_store.history(s, "org-a")
        hh = [(x.config_key, x.old_value, x.new_value, x.version, x.changed_by) for x in h]
    ok_h = len(hh) >= 1 and hh[-1][0] == "penalty.conflict" and hh[-1][2] == "0.80" \
        and hh[-1][4] == "evaluation_engineer"
    rec(ok_h, "P13 版本记录含 old/new/version/changed_by", str(hh[-1]) if hh else "空")

    # 再改一次，version 必须递增（不是覆盖成 1）
    with Session(eng) as s:
        config_store.set_override(s, "org-a", "penalty.conflict", "0.60",
                                  "evaluation_engineer", "再收紧")
        s.commit()
    with Session(eng) as s:
        h2 = config_store.history(s, "org-a")
        rows = [(x.old_value, x.new_value, x.version) for x in h2]
    rec(rows[-1][0] == "0.80" and rows[-1][1] == "0.60" and rows[-1][2] == rows[-2][2] + 1,
        "P14 第二次修改 version 递增且 old_value 是上一次的新值", str(rows))

    # ---- downgrade / upgrade 往返 ----
    command.downgrade(cfg, "base")
    with eng.connect() as conn:
        gone = [r[0] for r in conn.execute(text(
            "select tablename from pg_tables where schemaname='public' "
            "and tablename like 'doc_confidence%'")).fetchall()]
    rec(gone == [], "P15 downgrade base 后两张表消失", str(gone))
    command.upgrade(cfg, "head")
    with eng.connect() as conn:
        back = cols(conn, "doc_confidence_config")
        rev2 = scalar(conn, "select version_num from alembic_version")
    rec(back == want_cfg and rev2 == "0001_init",
        "P16 再 upgrade head 后结构一致、版本回 head", "%d 列 / rev=%s" % (len(back), rev2))

    # ---- 交叉验证：同一输入在 PG 与 sqlite 上得分逐字符相同 ----
    with Session(eng) as s:
        config_store.seed_defaults(s)
        s.commit()
        pg_res = []
        for signals in (SIGNALS,
                        dict(SIGNALS, penalties=["conflict", "fuzzy_located"]),
                        dict(SIGNALS, llm_self="0.70"),
                        dict(SIGNALS, agreement=True),
                        dict(SIGNALS, markers=["amount_case_mismatch"])):
            r = score_with(s, "default", signals=signals)
            pg_res.append((r["confidence"], r["flagged"], tuple(r["flag_reasons"])))

    lite = os.path.join(HERE, "_pgx_sqlite.db")
    if os.path.exists(lite):
        os.remove(lite)
    eng2 = config_store.bootstrap("sqlite:///" + lite.replace(os.sep, "/"))
    with Session(eng2) as s:
        lite_res = []
        for signals in (SIGNALS,
                        dict(SIGNALS, penalties=["conflict", "fuzzy_located"]),
                        dict(SIGNALS, llm_self="0.70"),
                        dict(SIGNALS, agreement=True),
                        dict(SIGNALS, markers=["amount_case_mismatch"])):
            r = score_with(s, "default", signals=signals)
            lite_res.append((r["confidence"], r["flagged"], tuple(r["flag_reasons"])))
    eng2.dispose()
    os.remove(lite)
    diff = [(i, a_, b_) for i, (a_, b_) in enumerate(zip(pg_res, lite_res)) if a_ != b_]
    rec(not diff, "P17 PostgreSQL 与 sqlite 五组输入得分/标红逐字符一致",
        "5 组一致，示例 %s" % (pg_res[0],) if not diff else str(diff))

    print()
    print("SUMMARY %d/%d PASS" % (PASS, PASS + FAIL))
    print("（PostgreSQL %s；%s）" % (vnum, ver.split(" on ")[0]))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
