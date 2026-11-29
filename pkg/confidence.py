# -*- coding: utf-8 -*-
"""字段置信度合成：score_field(candidate, signals) -> confidence。

对外 API：
    score_field(candidate, signals, config=None) -> dict
    score_batch(candidates, config=None) -> list[dict]
    flag_only(...) 只是 score_field 的一个薄封装，便于 AC2 单独取证

候选（candidate）：
    {"field": "total_fen", "extractor": "rule" | "ocr_table" | "llm",
     "value": "140000.00"}

信号（signals）：
    {"ocr_conf": 0.98,                 # 所覆盖字符的 OCR 平均置信度
     "llm_self": 0.92 或 None,          # 大模型自评，仅 llm 候选有
     "penalties": ["conflict", ...],    # 命中的惩罚项
     "agreement": False,                # 规则与大模型独立抽取结果是否一致
     "markers": ["amount_case_mismatch"]# 强制核对标记（来自上游校验工单）}

配置（config）：由 config_store.resolve(org_id) 给出，未给则用 engine 默认值。

★ 为什么不直接用 float：置信度会进校准分箱，分箱边界对末位极其敏感。
  全部用 Decimal 并在 engine.quantize 统一到 6 位，两平台结果逐位一致。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import engine as E


def default_config():
    """engine 里的默认值 → 与配置表种子保持同一来源。"""
    cfg = {
        E.KEY_AGREEMENT_BONUS: E.AGREEMENT_BONUS,
        E.KEY_REVIEW_THRESHOLD: E.DEFAULT_REVIEW_THRESHOLD,
    }
    for name, v in E.EXTRACTOR_PRIORS.items():
        cfg[E.KEY_PRIOR % name] = v
    for name, v in E.PENALTIES.items():
        cfg[E.KEY_PENALTY % name] = v
    return cfg


def score_field(candidate, signals, config=None):
    cfg = dict(default_config())
    if config:
        cfg.update(config)

    extractor = candidate.get("extractor")
    # 未知抽取器直接报错，不静默当成某个默认值——否则漏配一个先验就悄悄按 0.8 算
    if extractor not in E.EXTRACTOR_PRIORS:
        raise KeyError("未知 extractor: %r" % (extractor,))
    prior = cfg[E.KEY_PRIOR % extractor]

    ocr_conf = signals.get("ocr_conf")
    if ocr_conf is None:
        ocr_conf = E.dec(1)
    ocr_conf = E.dec(ocr_conf)

    llm_self = signals.get("llm_self")
    if llm_self is not None:
        llm_self = E.dec(llm_self)

    names = list(signals.get("penalties") or [])
    for n in names:
        if n not in E.PENALTIES:
            raise KeyError("未知惩罚项: %r" % (n,))
    # 惩罚系数也允许按 org 覆盖，逐个从配置里取
    prod = E.dec(1)
    for n in names:
        prod = prod * cfg[E.KEY_PENALTY % n]

    agreement = bool(signals.get("agreement"))
    raw = E.combine(ocr_conf, prior, llm_self, prod, agreement,
                    bonus=cfg[E.KEY_AGREEMENT_BONUS])
    conf = E.quantize(raw)

    threshold = E.dec(cfg[E.KEY_REVIEW_THRESHOLD])
    flagged, reasons = E.decide_flag(conf, signals.get("markers"), threshold)

    return {
        "field": candidate.get("field"),
        "extractor": extractor,
        "confidence": str(conf),
        "base": str(E.quantize(E.dec(ocr_conf) * prior)),
        "penalty_product": str(E.quantize(prod)),
        "agreement": agreement,
        "threshold": str(threshold),
        "flagged": flagged,
        "flag_reasons": reasons,
        "markers": list(signals.get("markers") or []),
    }


def score_batch(candidates, config=None):
    """candidates: [(candidate, signals), ...]"""
    return [score_field(c, s, config) for c, s in candidates]


def to_review_queue(results, org_id=None):
    """置信度只决定字段是否标红；任何字段都要进人工核对队列，不得直接对外发送。"""
    return {
        "org_id": org_id,
        "level": "L0",
        "items": [
            {"field": r["field"], "confidence": r["confidence"],
             "review_state": "flagged" if r["flagged"] else "pending_review",
             "flag_reasons": r["flag_reasons"]}
            for r in results
        ],
        "sent_externally": False,
    }
