# -*- coding: utf-8 -*-
"""校准：把 20 份虚构合同的标注结果按置信度分 10 箱，输出分箱表与曲线图。

产出（都进交付包与校验和）：
  docs/calibration.md    分箱表（Markdown，含两张表）
  docs/calibration.csv   分箱表（机器可读）
  docs/calibration_curve.svg  校准曲线（手写 SVG，零依赖、字节可复现）

为什么自己写 SVG 而不装 matplotlib：
  交付要能在干净机器上零依赖复跑，且产物要进 SHA256SUMS —— matplotlib 的 SVG
  每次都会写入不同的时间戳与随机 id，字节不可复现，进校验和必然失败。
  手写 SVG：坐标由数据决定、无时间戳，两次运行逐字节相同。

两张表的意义：
  表一 = 全部 80 个字段；表二 = 剔除命中强制核对标记的字段。
  后者用来解释「最高箱准确率为什么不是最高」——被强制标记的字段置信度高但抽错了，
  正说明单靠分数阈值不够，必须有强制核对规则。
"""
from __future__ import annotations

import json
import os
import sys
from decimal import Decimal

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "pkg"))

import confidence  # noqa: E402

DATA = os.path.join(HERE, "data", "calibration.json")
DOCS = os.path.join(HERE, "docs")
N_BINS = 10
BIN_WIDTH = Decimal("0.1")


def load_rows():
    with open(DATA, encoding="utf-8") as f:
        return json.load(f)["rows"]


def bin_index(c: Decimal) -> int:
    """[0,0.1) -> 0 ... [0.9,1.0] -> 9。1.0 归最后一箱。"""
    i = int(Decimal(c) / BIN_WIDTH)
    return N_BINS - 1 if i >= N_BINS else i


def score_all(rows, config=None):
    out = []
    for r in rows:
        signals = {
            "ocr_conf": r["ocr_conf"],
            "llm_self": r["llm_self"],
            "penalties": r["penalties"],
            "agreement": r["agreement"],
            "markers": r["markers"],
        }
        res = confidence.score_field(
            {"field": r["field"], "extractor": r["extractor"]}, signals, config)
        out.append({
            "contract": r["contract"], "field": r["field"],
            "confidence": Decimal(res["confidence"]),
            "flagged": res["flagged"], "reasons": res["flag_reasons"],
            "correct": bool(r["correct"]),
            "has_marker": bool(r["markers"]),
            "bin": bin_index(Decimal(res["confidence"])),
        })
    return out


def build_bins(scored):
    bins = []
    for b in range(N_BINS):
        lo = BIN_WIDTH * b
        hi = lo + BIN_WIDTH
        items = [s for s in scored if s["bin"] == b]
        n = len(items)
        ok = sum(1 for s in items if s["correct"])
        bins.append({
            "bin": b, "lo": str(lo), "hi": str(hi),
            "label": "[%s, %s%s" % (lo, hi, "]" if b == N_BINS - 1 else ")"),
            "n": n, "correct": ok,
            "accuracy": (Decimal(ok) / Decimal(n)) if n else None,
        })
    return bins


def fmt_acc(a):
    if a is None:
        return "-"
    return "%.4f" % a.quantize(Decimal("0.0001"))


def svg_curve(bins_all, bins_nm):
    W, H = 520, 320
    L, R, T, B = 56, 16, 24, 44
    pw, ph = W - L - R, H - T - B

    def x(i):
        # 每个箱的中心点
        return L + pw * (i + 0.5) / N_BINS

    def y(v):
        return T + ph * (1 - float(v))

    parts = []
    parts.append('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
                 'viewBox="0 0 %d %d" font-family="Helvetica,Arial,sans-serif">'
                 % (W, H, W, H))
    parts.append('<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H))
    # 网格与 y 轴刻度
    for k in range(0, 6):
        v = Decimal(k) / 5
        yy = y(v)
        parts.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#e6e6e6" '
                     'stroke-width="1"/>' % (L, yy, W - R, yy))
        parts.append('<text x="%d" y="%.1f" font-size="10" fill="#666666" '
                     'text-anchor="end">%s</text>' % (L - 6, yy + 3, v))
    # 轴
    parts.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#333333" '
                 'stroke-width="1"/>' % (L, T, L, T + ph))
    parts.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#333333" '
                 'stroke-width="1"/>' % (L, T + ph, W - R, T + ph))
    # x 轴刻度
    for b in bins_all:
        parts.append('<text x="%.1f" y="%d" font-size="9" fill="#666666" '
                     'text-anchor="middle">%s</text>'
                     % (x(b["bin"]), T + ph + 14, b["lo"]))
    parts.append('<text x="%d" y="%d" font-size="10" fill="#333333" '
                 'text-anchor="middle">confidence bin (lower bound)</text>'
                 % (L + pw // 2, H - 6))
    parts.append('<text x="14" y="%d" font-size="10" fill="#333333" '
                 'transform="rotate(-90 14 %d)" text-anchor="middle">accuracy</text>'
                 % (T + ph // 2, T + ph // 2))

    def polyline(bins, color, width):
        pts = []
        for b in bins:
            if b["n"] == 0 or b["accuracy"] is None:
                continue
            pts.append("%.1f,%.1f" % (x(b["bin"]), y(b["accuracy"])))
        if not pts:
            return
        parts.append('<polyline points="%s" fill="none" stroke="%s" '
                     'stroke-width="%d"/>' % (" ".join(pts), color, width))
        for b in bins:
            if b["n"] == 0 or b["accuracy"] is None:
                continue
            parts.append('<circle cx="%.1f" cy="%.1f" r="3" fill="%s"/>'
                         % (x(b["bin"]), y(b["accuracy"]), color))

    polyline(bins_all, "#1f6feb", 2)
    polyline(bins_nm, "#d29922", 2)
    # 图例（文字不用中文，避免字体缺失时观感异常；中文说明在 Markdown 表里）
    parts.append('<text x="%d" y="%d" font-size="10" fill="#1f6feb">all 80 fields'
                 '</text>' % (L + 8, T + 12))
    parts.append('<text x="%d" y="%d" font-size="10" fill="#d29922">'
                 'excluding forced-marker fields</text>' % (L + 8, T + 26))
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def md_report(bins_all, bins_nm, total, nm_total):
    lines = []
    lines.append("# 校准报告：置信度分箱与实际正确率")
    lines.append("")
    lines.append("数据：%d 份虚构合同 × 4 个字段 = %d 个标注字段（%s）。"
                 % (len({r["contract"] for r in load_rows()}), total,
                    "标注正确/错误由人工写死在 tools/gen_calibration.py，"
                    "不由被测实现生成"))
    lines.append("")
    lines.append("分箱：置信度按 [0,0.1)、[0,0.1)... 十档划分，最后一档为 [0.9,1.0]。")
    lines.append("")
    lines.append("## 表一 全部字段")
    lines.append("")
    lines.append("| 分箱 | 区间 | 样本数 | 其中正确 | 实际正确率 |")
    lines.append("|---|---|---|---|---|")
    for b in bins_all:
        lines.append("| %d | %s | %d | %d | %s |"
                     % (b["bin"], b["label"], b["n"], b["correct"], fmt_acc(b["accuracy"])))
    lines.append("| 合计 | - | %d | %d | %s |"
                 % (total, sum(b["correct"] for b in bins_all),
                    fmt_acc(Decimal(sum(b["correct"] for b in bins_all)) / Decimal(total))))
    lines.append("")
    lines.append("## 表二 剔除命中强制核对标记的字段")
    lines.append("")
    lines.append("这些字段的置信度可能很高，但因为带强制核对标记（金额大小写不一致、"
                 "税率不一致、比例合计不平、统一社会信用代码校验失败、"
                 "数字不在原文、位置缺失），无论分数高低都必须标红——"
                 "所以它们不该参与「分数能否预测正确率」的校准。")
    lines.append("")
    lines.append("| 分箱 | 区间 | 样本数 | 其中正确 | 实际正确率 |")
    lines.append("|---|---|---|---|---|")
    for b in bins_nm:
        lines.append("| %d | %s | %d | %d | %s |"
                     % (b["bin"], b["label"], b["n"], b["correct"], fmt_acc(b["accuracy"])))
    lines.append("| 合计 | - | %d | %d | %s |"
                 % (nm_total, sum(b["correct"] for b in bins_nm),
                    fmt_acc(Decimal(sum(b["correct"] for b in bins_nm)) / Decimal(nm_total))
                    if nm_total else "-"))
    lines.append("")
    lines.append("## 曲线")
    lines.append("")
    lines.append("![calibration curve](calibration_curve.svg)")
    lines.append("")
    lines.append("蓝线＝全部字段，黄线＝剔除强制标记字段。")
    lines.append("")
    return "\n".join(lines) + "\n"


def csv_report(bins_all, bins_nm):
    out = ["table,bin,lo,hi,n,correct,accuracy"]
    for tag, bins in (("all", bins_all), ("no_forced_marker", bins_nm)):
        for b in bins:
            out.append("%s,%d,%s,%s,%d,%d,%s"
                       % (tag, b["bin"], b["lo"], b["hi"], b["n"], b["correct"],
                          fmt_acc(b["accuracy"])))
    return "\n".join(out) + "\n"


def main(argv):
    rows = load_rows()
    scored = score_all(rows)
    scored_nm = [s for s in scored if not s["has_marker"]]
    bins_all = build_bins(scored)
    bins_nm = build_bins(scored_nm)

    os.makedirs(DOCS, exist_ok=True)
    with open(os.path.join(DOCS, "calibration.md"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(md_report(bins_all, bins_nm, len(scored), len(scored_nm)))
    with open(os.path.join(DOCS, "calibration.csv"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(csv_report(bins_all, bins_nm))
    with open(os.path.join(DOCS, "calibration_curve.svg"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(svg_curve(bins_all, bins_nm))

    print("字段总数 %d（其中带强制标记 %d）" % (len(scored), len(scored) - len(scored_nm)))
    print("分箱样本数  " + " ".join("%d" % b["n"] for b in bins_all))
    print("分箱正确数  " + " ".join("%d" % b["correct"] for b in bins_all))
    print("分箱正确率  " + " ".join(fmt_acc(b["accuracy"]) for b in bins_all))
    print("去标记样本  " + " ".join("%d" % b["n"] for b in bins_nm))
    print("去标记正确率 " + " ".join(fmt_acc(b["accuracy"]) for b in bins_nm))
    empty = [b["bin"] for b in bins_all if b["n"] == 0]
    if empty:
        print("[警告] 空箱：%s（10 分箱的样本数会缺档）" % empty)
        return 1
    print("SUMMARY bins=%d total=%d no_marker=%d" % (N_BINS, len(scored), len(scored_nm)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
