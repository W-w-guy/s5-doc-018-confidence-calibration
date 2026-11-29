# -*- coding: utf-8 -*-
"""AC1：公式各分支（有无 llm_self、多个惩罚叠加、截断）均有单元测试且通过。

期望值全部是手算后写死的字面量，不由实现生成：
  rule 0.98 → 0.98×0.95 = 0.931
  llm  0.98/llm_self 0.90 → sqrt(0.98×0.80×0.90) = sqrt(0.7056) = 0.840
  四惩罚叠加 → 0.96×0.90 × (0.5×0.8×0.85×0.7) = 0.864×0.238 = 0.205632
  两惩罚 + 一致性 → 0.931×0.4 + 0.05 = 0.4224
"""
from decimal import Decimal

import pytest

import confidence
import engine as E


def score(extractor, ocr, llm_self=None, penalties=(), agreement=False,
          markers=(), config=None):
    s = {"ocr_conf": ocr, "llm_self": llm_self,
         "penalties": list(penalties), "agreement": agreement,
         "markers": list(markers)}
    return confidence.score_field({"field": "f", "extractor": extractor}, s, config)


# ---------------- 无 llm_self ----------------
def test_rule_without_llm_self():
    r = score("rule", "0.98")
    assert r["confidence"] == "0.931000"
    assert r["base"] == "0.931000"
    assert r["penalty_product"] == "1.000000"


def test_ocr_table_prior_is_090():
    assert score("ocr_table", "1.00")["confidence"] == "0.900000"


def test_llm_prior_without_self_score_is_080():
    assert score("llm", "1.00")["confidence"] == "0.800000"


# ---------------- 有 llm_self：几何平均 ----------------
def test_geometric_mean_with_llm_self():
    r = score("llm", "0.98", llm_self="0.90")
    assert r["confidence"] == "0.840000"
    # base 字段仍是 ocr_conf × prior，几何平均只体现在 confidence 上
    assert r["base"] == "0.784000"


def test_geometric_mean_is_not_arithmetic_mean():
    """反证：等差平均是 (0.784+0.90)/2 = 0.842，与 0.840 不同。

    这条专门防「把几何平均改成算术平均」的变异——两者只差 0.002，
    若断言只判量级（如 <0.9）会静默通过。
    """
    r = score("llm", "0.98", llm_self="0.90")
    arithmetic = (Decimal("0.784") + Decimal("0.90")) / 2
    assert Decimal(r["confidence"]) != arithmetic
    assert Decimal(r["confidence"]) == Decimal("0.840000")


def test_geometric_mean_with_equal_values_collapses_to_same():
    """反证的另一面：两者相等时几何平均与算术平均必然相同（0.8）。
    这说明上面的差异确实来自几何平均，而不是别的位偏。"""
    r = score("llm", "1.00", llm_self="0.80")
    assert r["confidence"] == "0.800000"


# ---------------- 多个惩罚叠加 ----------------
def test_penalty_product_is_multiplication():
    p = E.decay_product(["conflict", "fuzzy_located"])
    assert p == Decimal("0.400")   # 0.5 × 0.8，不是 min(0.5,0.8)=0.5，也不是相加 1.3


def test_four_penalties_stack():
    r = score("ocr_table", "0.96",
              penalties=["conflict", "fuzzy_located", "ambiguous_location", "stamp_overlap"])
    assert r["penalty_product"] == "0.238000"       # 0.5×0.8×0.85×0.7
    assert r["confidence"] == "0.205632"            # 0.864 × 0.238


def test_penalty_order_does_not_matter():
    a = score("rule", "0.97", penalties=["conflict", "stamp_overlap"])["confidence"]
    b = score("rule", "0.97", penalties=["stamp_overlap", "conflict"])["confidence"]
    assert a == b


def test_unknown_penalty_raises():
    with pytest.raises(KeyError):
        score("rule", "0.9", penalties=["not_a_penalty"])


def test_unknown_extractor_raises():
    with pytest.raises(KeyError):
        score("magic", "0.9")


# ---------------- 一致性奖励 ----------------
def test_agreement_bonus_adds_exactly_005():
    base = Decimal(score("rule", "0.98")["confidence"])
    with_bonus = Decimal(score("rule", "0.98", agreement=True)["confidence"])
    assert with_bonus - base == Decimal("0.05")


def test_two_penalties_plus_agreement():
    r = score("rule", "0.98", penalties=["conflict", "fuzzy_located"], agreement=True)
    assert r["confidence"] == "0.422400"


def test_agreement_bonus_can_be_overridden_by_config():
    cfg = {"agreement_bonus": Decimal("0.02")}
    r = score("rule", "0.98", agreement=True, config=cfg)
    assert r["confidence"] == "0.951000"           # 0.931 + 0.02


# ---------------- 截断 ----------------
def test_clamp_high():
    """rule 先验被 org 调到 1.05 时，1.05 必须被截到 1.0。"""
    cfg = {"extractor_prior.rule": Decimal("1.05")}
    r = score("rule", "1.00", config=cfg)
    assert r["base"] == "1.050000"                 # base 如实反映未截断的值
    assert r["confidence"] == "1.000000"           # 截断发生在这里


def test_clamp_low():
    assert E.clamp(Decimal("-0.3")) == Decimal("0")
    assert E.clamp(Decimal("-0.000001")) == Decimal("0")


def test_exact_upper_bound_not_clamped():
    """恰好 1.0 不该被当成越界（0.95 + 0.05 = 1.0）。"""
    assert score("rule", "1.00", agreement=True)["confidence"] == "1.000000"


# ---------------- 精度 ----------------
def test_quantize_rounds_half_up():
    assert str(E.quantize(Decimal("0.1234565"))) == "0.123457"
    assert str(E.quantize(Decimal("0.1234575"))) == "0.123458"
    assert str(E.quantize(Decimal("0.0000004"))) == "0.000000"


def test_confidence_always_has_six_decimals():
    for r in (score("rule", "0.98"), score("llm", "0.98", llm_self="0.9"),
              score("ocr_table", "0.96", penalties=["conflict"])):
        assert len(r["confidence"].split(".")[1]) == 6


def test_float_input_is_rejected():
    """不接 float：0.1 在二进制里不精确，conf 要进分箱，末位必须可控。"""
    with pytest.raises(TypeError):
        E.dec(0.1)
    with pytest.raises(TypeError):
        score("rule", 0.98)
