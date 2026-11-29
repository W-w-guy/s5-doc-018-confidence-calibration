# -*- coding: utf-8 -*-
"""AC2：命中任一强制核对标记的字段，无论分数高低都为 flagged。

这条最容易写假：只造一个「低分 + 有标记」的用例，
那么把「先看分数」写反了也照样通过（低分本来就会 flagged）。
所以四组都要有：
  ① 高分（0.9405，本身不标红）+ 标记 → 必须 flagged，且理由是 forced_marker
  ② 同一组信号去掉标记 → 必须不 flagged（反证：不是「总是 flagged」）
  ③ 低分 + 标记 → 理由只能是 forced_marker，不能是 below_threshold（顺序断言）
  ④ 6 个标记逐个验，且必须全部覆盖 FORCED_REVIEW_MARKERS 全集
"""
import pytest

import confidence
import engine as E

ALL_MARKERS = list(E.FORCED_REVIEW_MARKERS)


def score(ocr="0.99", markers=(), extractor="rule", config=None):
    s = {"ocr_conf": ocr, "markers": list(markers)}
    return confidence.score_field({"field": "f", "extractor": extractor}, s, config)


def test_marker_set_is_exactly_six():
    assert len(ALL_MARKERS) == 6, ALL_MARKERS
    assert set(ALL_MARKERS) == {
        "amount_case_mismatch", "tax_inconsistent", "milestone_sum_mismatch",
        "uscc_checksum_failed", "number_not_in_source", "location_missing"}


@pytest.mark.parametrize("marker", ALL_MARKERS)
def test_high_score_with_marker_is_flagged(marker):
    r = score(markers=[marker])
    assert r["confidence"] == "0.940500"          # 0.99 × 0.95，远高于 0.90 阈值
    assert r["flagged"] is True, r
    assert r["flag_reasons"] == ["forced_marker:" + marker]


@pytest.mark.parametrize("marker", ALL_MARKERS)
def test_same_signals_without_marker_is_not_flagged(marker):
    r = score(markers=())
    assert r["confidence"] == "0.940500"
    assert r["flagged"] is False
    assert r["flag_reasons"] == []


def test_marker_beats_score_even_at_maximum_confidence():
    """1.0 分 + 标记，仍然 flagged。"""
    r = score(ocr="1.0", markers=["number_not_in_source"])
    assert r["confidence"] == "0.950000"
    r2 = confidence.score_field({"field": "f", "extractor": "rule"},
                                {"ocr_conf": "1.0", "agreement": True,
                                 "markers": ["tax_inconsistent"]})
    assert r2["confidence"] == "1.000000"
    assert r2["flagged"] is True
    assert r2["flag_reasons"] == ["forced_marker:tax_inconsistent"]


def test_low_score_with_marker_reports_forced_first():
    """低分 + 标记时，理由只能是 forced_marker —— 说明判定是先看标记再看分数。"""
    r = score(ocr="0.10", markers=["uscc_checksum_failed"])
    assert r["flagged"] is True
    assert r["flag_reasons"] == ["forced_marker:uscc_checksum_failed"]
    assert not any(x.startswith("below_threshold") for x in r["flag_reasons"])


def test_multiple_markers_all_reported():
    r = score(markers=["amount_case_mismatch", "tax_inconsistent"])
    assert r["flagged"] is True
    assert r["flag_reasons"] == ["forced_marker:amount_case_mismatch",
                                 "forced_marker:tax_inconsistent"]


def test_unknown_marker_is_ignored():
    """非强制标记（例如上游随手加的备注）不许触发标红。"""
    r = score(markers=["some_note_from_upstream"])
    assert r["flagged"] is False
    assert r["flag_reasons"] == []


def test_below_threshold_flag():
    r = score(ocr="0.90")            # 0.855 < 0.90
    assert r["confidence"] == "0.855000"
    assert r["flagged"] is True
    assert r["flag_reasons"] == ["below_threshold:0.90"]


def test_exactly_at_threshold_is_not_flagged():
    """判据是严格小于。恰好等于阈值不标红——边界必须锁住，否则改动 < 为 <= 无人发现。"""
    # 0.9473684210... 太丑，改用配置把阈值设成一个能整除的值
    cfg = {"review_threshold": E.dec("0.855")}
    r = score(ocr="0.90", config=cfg)
    assert r["confidence"] == "0.855000"
    assert r["flagged"] is False


def test_threshold_is_org_overridable():
    r_default = score(ocr="0.90")
    cfg = {"review_threshold": E.dec("0.80")}
    r_loose = score(ocr="0.90", config=cfg)
    assert r_default["flagged"] is True
    assert r_loose["flagged"] is False
    assert r_loose["threshold"] == "0.80"


def test_decide_flag_direct():
    """直接测判定函数，把顺序语义钉在引擎层（变异锚点也在这层）。"""
    f, why = E.decide_flag(E.dec("0.99"), ["amount_case_mismatch"], E.dec("0.90"))
    assert (f, why) == (True, ["forced_marker:amount_case_mismatch"])
    f, why = E.decide_flag(E.dec("0.99"), [], E.dec("0.90"))
    assert (f, why) == (False, [])
    f, why = E.decide_flag(E.dec("0.50"), [], E.dec("0.90"))
    assert f is True and why == ["below_threshold:0.90"]
