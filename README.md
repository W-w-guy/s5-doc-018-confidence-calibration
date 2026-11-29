# S5-DOC-018 字段置信度合成公式、标红阈值与校准报告

把多个信号合成为 0–1 的字段置信度（`score_field`），按阈值与强制核对标记决定
是否标红，并给出 20 份虚构合同、10 个分箱的校准报告。系数放在配置表里，可按
org 覆盖且留版本记录。

零第三方依赖之外只用到 SQLAlchemy 2 + Alembic（配置表与迁移需要）。

## 运行与测试

```bash
python -m pytest -v                    # 全部测试
python verify.py --strict              # 一键复跑
python tools/gen_calibration.py --check   # 标注数据与手写定义是否一致
python tools/calibrate.py              # 重新生成校准报告（md/csv/svg）
python tools/mutate.py                 # 变异测试（18 处改坏必须全被抓到）
python tools/pii_scan.py               # 包内 PII 与客户名称扫描
python tools/make_zip.py               # 打包（含变异残留闸门与幂等校验）
python tools/pg_verify.py --url postgresql+psycopg2://postgres@127.0.0.1:55434/confdb
                                       # 可选：在真实 PostgreSQL 16 上复核配置表与 AC3（17 项）
```

数据库：`DATABASE_URL` 环境变量指定；未指定时默认 `sqlite:///./_tmp_conf.db`（零依赖，买家 clone 即可跑）。
真库路径另跑 `tools/pg_verify.py`（需要自备 PostgreSQL 16 与 psycopg2）：它用 Alembic 建表、
从 `pg_attribute` / `pg_constraint` 读列与约束、在真库上重做 org 覆盖（0.465500 → 0.744800）、
做 downgrade/upgrade 往返，并把 5 组输入与 sqlite 侧逐字符比对。原始输出见 `docs/pg_verify_win.log`。
迁移：`alembic upgrade head`（`alembic.ini` 是**纯 ASCII** 的——Alembic 用系统
locale 读它，zh-CN Windows 是 GBK，写中文会在跑任何迁移之前就 UnicodeDecodeError）。

## 对外 API

```python
from pkg import confidence, config_store

cfg = config_store.resolve(session, org_id)          # Decimal 字典，含 org 覆盖
r = confidence.score_field(
        {"field": "total_fen", "extractor": "rule"},
        {"ocr_conf": "0.98", "llm_self": None,
         "penalties": ["conflict"], "agreement": False,
         "markers": ["amount_case_mismatch"]},
        cfg)
# r["confidence"]   "0.466000" 之类的十进制字符串（6 位小数）
# r["flagged"]      True / False
# r["flag_reasons"] ["forced_marker:amount_case_mismatch"] 或 ["below_threshold:0.90"]
```

数值一律用 `Decimal`/字符串，**不接受 float**：置信度要进分箱，末位必须可控。

## 判定规则表

| 步骤 | 规则 | 出处 |
|---|---|---|
| 1 | 基础分 = `ocr_conf × extractor_prior` | 工单【本单范围】 |
| 2 | 有 `llm_self` 时，基础分与 `llm_self` 取**几何平均**（`sqrt(a×b)`） | 同上 |
| 3 | 逐个乘以命中的惩罚系数（多个同时命中＝相乘） | 同上 |
| 4 | 一致性奖励：规则与大模型独立抽取结果一致时 +`agreement_bonus` | 同上 |
| 5 | 截断到 `[0, 1]`，量化到 6 位小数（ROUND_HALF_UP） | 同上 |
| 6 | 命中任一强制核对标记 → **无论分数高低**都 `flagged` | 同上 |
| 7 | 否则 `confidence < review_threshold`（按 org 覆盖，默认 0.90）→ `flagged` | 同上 |
| 8 | 所有字段（标红与否）都进人工核对队列，`level=L0`、`sent_externally=False` | 同上 |

默认系数：

| 键 | 默认值 | 说明 |
|---|---|---|
| `extractor_prior.rule` | 0.95 | 规则抽取 |
| `extractor_prior.ocr_table` | 0.90 | OCR 表格 |
| `extractor_prior.llm` | 0.80 | 大模型抽取 |
| `penalty.conflict` | 0.50 | 规则与大模型结论冲突 |
| `penalty.fuzzy_located` | 0.80 | 模糊定位 |
| `penalty.ambiguous_location` | 0.85 | 位置有歧义 |
| `penalty.stamp_overlap` | 0.70 | 与印章区域重叠 |
| `agreement_bonus` | 0.05 | 一致性奖励 |
| `review_threshold` | 0.90 | 标红阈值 |

强制核对标记（6 个，命中即标红）：
`amount_case_mismatch`、`tax_inconsistent`、`milestone_sum_mismatch`、
`uscc_checksum_failed`、`number_not_in_source`、`location_missing`。

## 配置表

`doc_confidence_config`：每个 org 每个键一行，值为十进制**字符串**（不是 REAL，
0.95 在浮点里存不住精确值）。唯一约束 `(org_id, config_key)`。

`doc_confidence_config_version`：每次修改留一条，含 `old_value` / `new_value` /
`version` / `changed_by` / `note`。

解析顺序：**org 行 → default 行 → engine 默认值**，三级兜底且顺序写死。

## 目录

```
pkg/engine.py        系数、公式、判定顺序、钳制（变异测试只改这里，也是最该审计的一处）
pkg/confidence.py    score_field / score_batch / to_review_queue
pkg/config_store.py  种子、按 org 覆盖、版本记录、解析（含 Alembic 引导）
pkg/models.py        两张表（业务表统一审计列）
alembic/             迁移（0001_init），sqlite 与 PostgreSQL 都能跑
data/calibration.json  80 个标注字段（20 份合同 × 4 字段，手写）
docs/calibration.md|csv|svg  校准报告（每次运行逐字节相同）
tests/               按 AC 分项的测试
tools/               校准数据生成、校准脚本、变异、打包闸门、PII 扫描、闸门自测
```

## 数据说明

20 份合同、80 个字段的信号与「抽得对不对」的人工标注全部写死在
`tools/gen_calibration.py` 里，不来自任何真实业务数据，也不由被测实现生成。
`python tools/gen_calibration.py --check` 可校验磁盘上的标注数据与手写定义一致。
交付物中不出现客户名称（`tools/pii_scan.py` 实测 0 命中）。
