# -*- coding: utf-8 -*-
"""系数、阈值、公式与判定逻辑全部集中在本文件。

为什么集中：变异脚本按 ENGINE_REL 逐个替换锚点；若公式散落在 confidence.py，
那些锚点会「没命中」，看起来是变异无效，实际是那条防线从未被验证。
另外要修某个口径时只有一处可改，配置表种子与文档也引用这里的默认值。
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

# ---- 精度：全程 Decimal，避免两平台浮点表示差异 ----
CONF_DECIMALS = "0.000001"          # 置信度保留 6 位小数
ROUNDING = ROUND_HALF_UP

# ---- 抽取器先验 ----
EXTRACTOR_PRIORS = {
    "rule": Decimal("0.95"),
    "ocr_table": Decimal("0.90"),
    "llm": Decimal("0.80"),
}

# ---- 惩罚系数（各一个，多个同时命中时相乘） ----
PENALTIES = {
    "conflict": Decimal("0.50"),             # 规则与大模型结论冲突
    "fuzzy_located": Decimal("0.80"),        # 位置是模糊定位出来的
    "ambiguous_location": Decimal("0.85"),   # 位置有歧义
    "stamp_overlap": Decimal("0.70"),        # 与印章区域重叠
}

# ---- 一致性奖励 ----
AGREEMENT_BONUS = Decimal("0.05")
USE_AGREEMENT_BONUS = True

# ---- 合成方式 ----
# 有 llm_self 时，把「ocr_conf × prior」与 llm_self 取几何平均
USE_GEOMETRIC_MEAN_WITH_LLM_SELF = True
# 截断到 [0, 1]
CLAMP_LOW = Decimal("0")
CLAMP_HIGH = Decimal("1")

# ---- 标红规则 ----
# 命中任一强制核对标记时，无论分数高低一律 flagged
FORCED_REVIEW_MARKERS = (
    "amount_case_mismatch",
    "tax_inconsistent",
    "milestone_sum_mismatch",
    "uscc_checksum_failed",
    "number_not_in_source",
    "location_missing",
)
# 字段字典里的默认复核阈值（可按 org 覆盖）
DEFAULT_REVIEW_THRESHOLD = Decimal("0.90")

# 配置修改是否留版本记录（关掉会破坏可审计性，仅供变异自证）
RECORD_CONFIG_VERSION = True

# ---- 配置键名（配置表里用字符串键，value 用十进制字符串存，避免浮点漂移） ----
KEY_PRIOR = "extractor_prior.%s"
KEY_PENALTY = "penalty.%s"
KEY_AGREEMENT_BONUS = "agreement_bonus"
KEY_REVIEW_THRESHOLD = "review_threshold"
DEFAULT_ORG = "default"


def dec(v) -> Decimal:
    """把入参统一成 Decimal —— 不接受 float，float 会引入二进制误差。"""
    if isinstance(v, Decimal):
        return v
    if isinstance(v, int):
        return Decimal(v)
    if isinstance(v, str):
        return Decimal(v)
    raise TypeError("只能用 Decimal/int/str 表示精确数值，收到 %r" % type(v).__name__)


def clamp(x: Decimal) -> Decimal:
    if x < CLAMP_LOW:
        return CLAMP_LOW
    if x > CLAMP_HIGH:
        return CLAMP_HIGH
    return x


def combine(ocr_conf, prior, llm_self, penalty_product, agreement: bool,
            bonus=None) -> Decimal:
    """基础分 = ocr_conf × prior（有 llm_self 时与之取几何平均）
    → 乘各惩罚系数 → 加一致性奖励 → 截断到 [0,1]。

    bonus 由配置表给出（可 org 覆盖），未给则用引擎默认 AGREEMENT_BONUS。
    """
    base = dec(ocr_conf) * dec(prior)
    if llm_self is not None:
        if USE_GEOMETRIC_MEAN_WITH_LLM_SELF:
            base = (base * dec(llm_self)).sqrt()
    score = base * dec(penalty_product)
    if agreement and USE_AGREEMENT_BONUS:
        score = score + (AGREEMENT_BONUS if bonus is None else dec(bonus))
    return clamp(score)


def quantize(x: Decimal) -> Decimal:
    return x.quantize(Decimal(CONF_DECIMALS), rounding=ROUNDING)


def decay_product(names):
    """多个惩罚叠加＝逐个相乘，不是取最小也不是相加。"""
    p = Decimal("1")
    for n in names or ():
        p = p * PENALTIES[n]
    return p


def decide_flag(confidence: Decimal, markers, threshold: Decimal):
    """返回 (flagged, reasons)。

    ★ 顺序即语义：先判强制核对标记，再看分数。
      反过来写的话，一个 0.99 分但带 amount_case_mismatch 的字段会漏标——
      AC2 要的正是这种情况。
    """
    reasons = []
    forced = [m for m in (markers or ()) if m in FORCED_REVIEW_MARKERS]
    if forced:
        for m in forced:
            reasons.append("forced_marker:" + m)
        return True, reasons
    if confidence < threshold:
        reasons.append("below_threshold:%s" % threshold)
        return True, reasons
    return False, reasons
