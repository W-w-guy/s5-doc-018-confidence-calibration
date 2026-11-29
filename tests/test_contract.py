# -*- coding: utf-8 -*-
"""契约层：返回结构、复核队列、只走 Decimal、迁移可升降。

这些不是编号 AC，但工单正文写了：置信度只决定标红、任何字段都要进人工核对队列、
不得直接对外发送、L0 级别登记。
"""
import ast
import os
import sys
from decimal import Decimal

import pytest

import confidence
import config_store
import engine as E

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULT_KEYS = {"field", "extractor", "confidence", "base", "penalty_product",
               "agreement", "threshold", "flagged", "flag_reasons", "markers"}


def one(ocr="0.99", **kw):
    s = {"ocr_conf": ocr}
    s.update(kw)
    return confidence.score_field({"field": "total_fen", "extractor": "rule"}, s)


def test_result_shape():
    assert set(one().keys()) == RESULT_KEYS


def test_confidence_is_string_decimal():
    r = one()
    assert isinstance(r["confidence"], str)
    assert Decimal(r["confidence"]) == Decimal("0.9405")


def test_no_float_in_pkg():
    """置信度要进分箱，全程只允许 Decimal：pkg/ 的 AST 里不许出现浮点常量或 float()。"""
    bad = []
    pkg = os.path.join(HERE, "pkg")
    for name in sorted(os.listdir(pkg)):
        if not name.endswith(".py"):
            continue
        src = open(os.path.join(pkg, name), encoding="utf-8").read()
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                bad.append((name, node.lineno, "浮点常量", repr(node.value)))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id == "float":
                bad.append((name, node.lineno, "float() 调用", ""))
    assert bad == [], bad


def test_review_queue_is_l0_and_not_sent():
    results = [one(), one(ocr="0.10")]
    q = confidence.to_review_queue(results, org_id="org-x")
    assert q["level"] == "L0"
    assert q["sent_externally"] is False
    assert q["org_id"] == "org-x"
    assert len(q["items"]) == 2
    states = [i["review_state"] for i in q["items"]]
    assert states == ["pending_review", "flagged"]


def test_every_field_goes_to_queue_even_if_not_flagged():
    """置信度只决定是否标红；不标红的字段也必须进队列，不能直接对外。"""
    r = one()
    assert r["flagged"] is False
    q = confidence.to_review_queue([r])
    assert len(q["items"]) == 1
    assert q["items"][0]["review_state"] == "pending_review"
    assert q["sent_externally"] is False


def test_threshold_is_reported_in_result():
    assert one()["threshold"] == "0.90"


def test_batch_scoring_matches_single():
    cands = [({"field": "a", "extractor": "rule"}, {"ocr_conf": "0.98"}),
             ({"field": "b", "extractor": "llm"}, {"ocr_conf": "0.9", "llm_self": "0.8"})]
    batch = confidence.score_batch(cands)
    single = [confidence.score_field(c, s) for c, s in cands]
    assert [b["confidence"] for b in batch] == [s["confidence"] for s in single]


def test_default_config_matches_engine_defaults():
    cfg = confidence.default_config()
    assert cfg[E.KEY_PRIOR % "rule"] == E.EXTRACTOR_PRIORS["rule"]
    assert cfg[E.KEY_PENALTY % "conflict"] == E.PENALTIES["conflict"]
    assert cfg[E.KEY_REVIEW_THRESHOLD] == E.DEFAULT_REVIEW_THRESHOLD
    assert len(cfg) == 9


def test_migration_upgrade_downgrade_upgrade(tmp_path):
    """降级再升级必须能回到可用的表结构 —— 证明 down 脚本不是摆设。"""
    from alembic import command
    from alembic.config import Config as AC
    from sqlalchemy import inspect
    db = tmp_path / "m.sqlite"
    url = "sqlite:///" + str(db).replace("\\", "/")
    cfg = AC(os.path.join(HERE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    os.environ["DATABASE_URL"] = url
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    from sqlalchemy import create_engine
    insp = inspect(create_engine(url))
    assert "doc_confidence_config" not in insp.get_table_names()
    command.upgrade(cfg, "head")
    insp = inspect(create_engine(url))
    assert "doc_confidence_config" in insp.get_table_names()


def test_config_values_round_trip_as_decimal(session):
    cfg = config_store.resolve(session, "org-rt")
    for k, v in cfg.items():
        assert isinstance(v, Decimal), (k, type(v))
