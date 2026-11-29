# 数据来源与可复核性

## 一句话

本交付件里 20 份合同、80 个标注字段的信号与「抽得对不对」的人工标注，全部是
`tools/gen_calibration.py` 里的**手写字面量**，不含任何真实业务数据；生成与校验
都可用一条命令复跑。

## 生成物与生成方式

| 产出 | 来源 | 规模 | 重跑命令 |
|---|---|---|---|
| `data/calibration.json` | `tools/gen_calibration.py` | 20 份合同 × 4 字段 = 80 行标注 | `python tools/gen_calibration.py` |
| `docs/calibration.md` | `tools/calibrate.py` | 两张 10 行分箱表 | `python tools/calibrate.py` |
| `docs/calibration.csv` | 同上 | 20 行（两张表各 10 行） | 同上 |
| `docs/calibration_curve.svg` | 同上 | 手写 SVG，2 条曲线各 10 点 | 同上 |

**为什么不需要随机种子**：标注数据是写死的字面量（不是采样），报告是纯函数式的
产物（无时间戳、无随机 id），所以每次生成**逐字节相同**。`verify.py` 的 AC10 会连
跑两次比对 sha256，`tools/gen_calibration.py --check` 会比对磁盘与字面量是否一致。

**为什么期望输出（标注）是手写的**：如果「这个字段抽得对不对」由被测实现判断，
那么实现错了标注也跟着错，校准报告永远好看。手写标注 + 独立计算才构成两条路径。

## 三条保证（不是真实数据）

1. 合同编号只用 C01–C20，字段只用 `party_a / total_fen / sign_date / uscc` 四类，
   不含任何真实企业名、真实合同文本。
2. 金额、日期、统一社会信用代码均为构造值，不指向任何真实主体。
3. 交付物中不出现客户名称，全文以「会员空间平台」「集成方」指代。

## PII 扫描（可复核）

复核命令：`python tools/pii_scan.py`

```
扫描文件 28 个（跳过：SHA256SUMS, data/forbidden_terms.txt, tools/pii_scan.py, tools/selftest_gate.py）
禁用词 2 个（来源 forbidden_terms.txt）
PII 与客户名称命中：无
RESULT scanned=28 hits=0
```

跳过的四个文件及原因：`tools/pii_scan.py` 含正则原文与示例；`data/forbidden_terms.txt`
是词表本身；`tools/selftest_gate.py` 必须内置违规样例才能证明扫描器真能命中（否则
「0 命中」无法证伪）；`SHA256SUMS` 只是哈希清单。跳过的文件名会逐个打印，所以
「0 命中」是可复核的，不是靠隐藏。

`scanned=` 的数字会随运行产物变化（跑过 pytest 会多出 `docs/` 下的日志），
**契约只有一条：`hits=0`**。

## 扫描器自己的反向自测

`python tools/selftest_gate.py` 第 5 组：为每条禁止模式（手机号/身份证/邮箱/银行卡）
各构造一条违规样例，断言必须命中；再对整包扫描断言 0 命中。两条都过才算扫描器有效。

## 数据库与迁移

配置表通过 Alembic 迁移建立（`alembic/versions/0001_init.py`），默认 `sqlite`，
可用 `DATABASE_URL` 指向 PostgreSQL。测试不用 `create_all` 建表——建表权归迁移，
这样「迁移写错」不会被 ORM 声明掩盖。
