# -*- coding: utf-8 -*-
"""AC3：按 org 覆盖系数后，同一候选得分随之变化。

对真实数据库（Alembic 迁移建表）操作，不 mock：
  · 种子写在 org_id='default'
  · 覆盖只写目标 org 的行，未覆盖的键仍走 default
  · 每次修改留一条 doc_confidence_config_version
"""
from decimal import Decimal

import pytest
from sqlalchemy import inspect, select, text

import confidence
import config_store
import engine as E
from models import ConfidenceConfig, ConfidenceConfigVersion


CAND = {"field": "total_fen", "extractor": "rule"}
SIG = {"ocr_conf": "0.98", "penalties": ["conflict"]}


def score_with(session, org_id):
    cfg = config_store.resolve(session, org_id)
    return confidence.score_field(CAND, SIG, cfg)


def test_seed_writes_defaults(session):
    rows = session.scalars(select(ConfidenceConfig).where(
        ConfidenceConfig.org_id == E.DEFAULT_ORG)).all()
    keys = {r.config_key for r in rows}
    assert "penalty.conflict" in keys
    assert "extractor_prior.rule" in keys
    assert "review_threshold" in keys
    assert "agreement_bonus" in keys
    assert len(keys) == 9, sorted(keys)   # 3 先验 + 4 惩罚 + 2 标量


def test_default_score_baseline(session):
    r = score_with(session, "org-alpha")
    # 0.98×0.95=0.931，乘 conflict 0.5 → 0.4655
    assert r["confidence"] == "0.465500"


def test_org_override_changes_score(session):
    before = score_with(session, "org-alpha")["confidence"]
    config_store.set_override(session, "org-alpha", "penalty.conflict", "0.80",
                              "tester", "该客户合同冲突多为口径差异，惩罚从宽")
    session.commit()
    after = score_with(session, "org-alpha")["confidence"]
    assert before == "0.465500"
    assert after == "0.744800"        # 0.931 × 0.8
    assert before != after


def test_other_org_unaffected(session):
    """org-beta 没覆盖，必须仍按 default 的 0.5 算。"""
    r = score_with(session, "org-beta")
    assert r["confidence"] == "0.465500"


def test_default_org_row_untouched_by_org_override(session):
    row = session.scalar(select(ConfidenceConfig).where(
        ConfidenceConfig.org_id == E.DEFAULT_ORG,
        ConfidenceConfig.config_key == "penalty.conflict"))
    assert row.config_value == "0.50"


def test_override_writes_version_record(session):
    config_store.set_override(session, "org-gamma", "extractor_prior.rule", "0.99",
                              "tester-b", "该客户合同模板固定")
    session.commit()
    hist = config_store.history(session, "org-gamma")
    assert len(hist) == 1
    h = hist[0]
    assert (h.config_key, h.old_value, h.new_value, h.version) == \
        ("extractor_prior.rule", None, "0.99", 1)
    assert h.changed_by == "tester-b"


def test_second_change_appends_second_version(session):
    config_store.set_override(session, "org-delta", "penalty.fuzzy_located", "0.75",
                              "tester-c")
    config_store.set_override(session, "org-delta", "penalty.fuzzy_located", "0.70",
                              "tester-c")
    session.commit()
    hist = config_store.history(session, "org-delta")
    assert [h.new_value for h in hist] == ["0.75", "0.70"]
    assert [h.version for h in hist] == [1, 2]
    assert hist[1].old_value == "0.75"


def test_override_affects_score_after_reload(session):
    config_store.set_override(session, "org-eps", "penalty.conflict", "0.20",
                              "tester-d")
    session.commit()
    r = score_with(session, "org-eps")
    assert r["confidence"] == "0.186200"      # 0.931 × 0.2
    assert r["flagged"] is True


def test_prior_override_also_changes_score(session):
    config_store.set_override(session, "org-zeta", "extractor_prior.rule", "0.60",
                              "tester-e")
    session.commit()
    r = score_with(session, "org-zeta")
    assert r["confidence"] == "0.294000"      # 0.98 × 0.6 × 0.5


def test_bad_value_is_rejected_before_write(session):
    with pytest.raises(Exception):
        config_store.set_override(session, "org-eta", "penalty.conflict", "abc",
                                  "tester-f")
    row = session.scalar(select(ConfidenceConfig).where(
        ConfidenceConfig.org_id == "org-eta"))
    assert row is None


def test_values_are_stored_as_decimal_text(session):
    row = session.scalar(select(ConfidenceConfig).where(
        ConfidenceConfig.org_id == E.DEFAULT_ORG,
        ConfidenceConfig.config_key == "penalty.conflict"))
    assert isinstance(row.config_value, str)
    assert Decimal(row.config_value) == Decimal("0.50")


def test_migration_created_tables(db_engine):
    insp = inspect(db_engine)
    names = set(insp.get_table_names())
    assert "doc_confidence_config" in names
    assert "doc_confidence_config_version" in names
    assert "alembic_version" in names
    cols = {c["name"] for c in insp.get_columns("doc_confidence_config")}
    # 统一技术约定要求的审计列一个都不能少
    for c in ("id", "org_id", "site_id", "created_at", "created_by",
              "updated_at", "deleted_at"):
        assert c in cols, c


def test_alembic_version_is_head(db_engine):
    with db_engine.connect() as conn:
        v = conn.execute(text("select version_num from alembic_version")).scalar()
    assert v == "0001_init"


def test_unique_constraint_blocks_duplicate_key(session):
    from sqlalchemy.exc import IntegrityError
    session.add(ConfidenceConfig(org_id=E.DEFAULT_ORG, config_key="penalty.conflict",
                                 config_value="0.9", version=1))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
