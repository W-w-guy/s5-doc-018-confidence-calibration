# 验收证据

逐条对应工单四条验收标准，给出可复核命令与真实输出原文。所有输出均为实际运行结果（Windows 11 / Python 3.11.7 与 Ubuntu 22.04 / Python 3.12.3 各跑一遍，见 docs/）。

【验收证据（四元组）】

AC1 原文：公式各分支（有无 llm_self、多个惩罚叠加、截断）均有单元测试且通过
判定方式：四个分支分别立命，期望值全部手算后写死成字面量（不由实现生成）：无 llm_self 时 rule 0.98 → 0.98×0.95=0.931；有 llm_self 时 0.98/0.90 → sqrt(0.98×0.80×0.90)=sqrt(0.7056)=0.840；四惩罚叠加 0.96×0.90×(0.5×0.8×0.85×0.7)=0.864×0.238=0.205632；两惩罚加一致性奖励 0.931×0.4+0.05=0.4224。截断分两向：把 rule 先验配成 1.05 时 1.05 必须被截到 1.0（base 字段仍如实反映 1.05），下限用 E.clamp(-0.3)=0 直测。另加两条反证与精度判据：几何平均必须 ≠ 等差平均（0.840 vs 0.842，只差 0.002，判量级会漏）、两者相等时必须塌缩成同值（证明差异确实来自几何平均）、量化 6 位 ROUND_HALF_UP（0.1234565→0.123457）。
复核命令：python -m pytest tests/test_ac1_formula.py -v
实际输出原文：20 passed。test_rule_without_llm_self PASS（0.931000）、test_geometric_mean_with_llm_self PASS（0.840000）、test_geometric_mean_is_not_arithmetic_mean PASS、test_four_penalties_stack PASS（penalty_product=0.238000、confidence=0.205632）、test_two_penalties_plus_agreement PASS（0.422400）、test_penalty_product_is_multiplication PASS（0.400，非 min=0.5）、test_clamp_high PASS（base=1.050000、confidence=1.000000）、test_clamp_low PASS（clamp(-0.3)=0）、test_quantize_rounds_half_up PASS（0.123457 / 0.123458）、test_float_input_is_rejected PASS。

AC2 原文：命中任一强制核对标记的字段无论分数高低都为 flagged（测试断言）
判定方式：四组必须同时存在，否则写反了顺序也会通过——① 高分（0.99×0.95=0.9405，本身高于 0.90 阈值）配标记，必须 flagged 且理由恰为 forced_marker:<标记>；② 同一组信号去掉标记，必须不 flagged（反证：不是「总是 flagged」）；③ 低分配标记时理由只能出现 forced_marker，不许出现 below_threshold（这条锁的顺序语义就是「先看标记再看分数」）；④ 6 个标记逐个参数化，并断言标记集合恰为 6 个且逐个点名，防止漏掉某个标记。另加：1.0 分 + 标记仍 flagged、多标记同时报出、未知标记不触发、阈值边界用「恰好等于阈值不标红」锁住 < 与 <= 的区别。
复核命令：python -m pytest tests/test_ac2_forced_flag.py -v
实际输出原文：21 passed。test_high_score_with_marker_is_flagged[6 个标记各一次] 全 PASS（confidence=0.940500、flag_reasons=["forced_marker:tax_inconsistent"] 等）；test_same_signals_without_marker_is_not_flagged[6 个标记各一次] 全 PASS（flagged=False、reasons=[]）；test_marker_beats_score_even_at_maximum_confidence PASS（confidence=1.000000 仍 flagged）；test_low_score_with_marker_reports_forced_first PASS（reasons 仅 forced_marker，无 below_threshold）；test_multiple_markers_all_reported PASS（两条理由）；test_unknown_marker_is_ignored PASS；test_exactly_at_threshold_is_not_flagged PASS（阈值配 0.855、置信度 0.855000 → 不标红）；test_decide_flag_direct PASS。

AC3 原文：按 org 覆盖系数后，同一候选得分随之变化（测试通过）
判定方式：对真实数据库操作（Alembic 迁移建表，不用 create_all），不 mock。基线：候选 rule/ocr_conf 0.98 + conflict 惩罚 → 0.931×0.5=0.465500。把 org-alpha 的 penalty.conflict 覆盖成 0.80 后同一候选 → 0.931×0.8=0.744800，断言两者不等且各自等于硬编码值。配四条反证：① 未覆盖的 org-beta 必须仍是 0.465500；② default 行必须原封不动（0.50）；③ 覆盖先验（rule 0.60）也能改分（0.294000），说明不是只对惩罚生效；④ 非法值 "abc" 必须在写库前抛错、库里不留行。另断言每次修改留版本记录（old/new/version/changed_by）、二次修改追加第二条（old=0.75、version=2）、解析顺序为 org→default、alembic_version=0001_init、审计列齐全、唯一约束拦重复键。
复核命令：python -m pytest tests/test_ac3_org_override.py -v
实际输出原文：14 passed。test_default_score_baseline PASS（0.465500）；test_org_override_changes_score PASS（覆盖前 0.465500、覆盖后 0.744800）；test_other_org_unaffected PASS（0.465500）；test_default_org_row_untouched_by_org_override PASS（config_value=0.50）；test_prior_override_also_changes_score PASS（0.294000）；test_override_writes_version_record PASS（config_key=extractor_prior.rule、old=None、new=0.99、version=1、changed_by=tester-b）；test_second_change_appends_second_version PASS（[0.75, 0.70]、version [1, 2]、old=0.75）；test_bad_value_is_rejected_before_write PASS；test_migration_created_tables PASS；test_alembic_version_is_head PASS（0001_init）；test_unique_constraint_blocks_duplicate_key PASS。
第二条独立路径（真 PostgreSQL 16，不是 sqlite）：上述 pytest 的库由 Alembic 迁移创建，但方言是 sqlite。工单【统一技术约定】指定 PostgreSQL 16，两库在唯一约束、CHECK、时区、事务上并不等价，所以另跑一条真库路径 tools/pg_verify.py：用 pgserver 随附的 PostgreSQL 16.2 二进制以固定端口启动独立实例（server_version_num=160002），走 alembic upgrade head 并从 alembic_version 回读 0001_init；列名与顺序从 pg_attribute 读、约束从 pg_constraint 读（不靠 ORM 声明）。同一候选在真库上覆盖前 0.465500、覆盖 penalty.conflict 为 0.80 后 0.744800，org-a 变 0.80 而 default 仍 0.50、default 得分一字符不变；downgrade base 后两张表消失、再 upgrade 结构与版本复原；最后把 5 组输入在 PostgreSQL 与 sqlite 上各算一遍，得分/标红/理由逐字符相同。原始输出见 docs/pg_verify_win.log（17/17 PASS）。该脚本默认先 DROP SCHEMA public 再迁移重建，可重复执行、结果恒定。

AC4 原文：校准报告含 10 个分箱的样本数与实际正确率
判定方式：20 份虚构合同 × 4 字段 = 80 个标注字段，逐字段算置信度后按 [0,0.1) … [0.9,1.0] 十档分箱。样本数与正确数是**硬编码的期望值**（不是「每档 ≥1」这种弱断言——那种断言下系数改坏、样本在箱间移动也会通过）。另出第二张表：剔除命中强制标记的 72 个字段，并断言该表曲线单调不减、最高档准确率恰为 1.0000——这条用来解释「表一最高档准确率为何不是最高」：被强制标记的字段置信度高但抽错了，正说明单靠阈值不够。
复核命令：python -m pytest tests/test_ac4_calibration.py -v ; python tools/calibrate.py
实际输出原文：13 passed。python tools/calibrate.py 输出「字段总数 80（其中带强制标记 8）／分箱样本数 2 1 2 7 11 10 9 7 14 17／分箱正确数 0 0 0 0 0 1 4 4 11 13／分箱正确率 0.0000 0.0000 0.0000 0.0000 0.0000 0.1000 0.4444 0.5714 0.7857 0.7647／去标记样本 2 1 2 7 10 10 9 7 14 10／去标记正确率 0.0000 0.0000 0.0000 0.0000 0.0000 0.1000 0.4444 0.5714 0.7857 1.0000／SUMMARY bins=10 total=80 no_marker=72」。test_ten_bins_present PASS（10 档，边界 0.0~0.9）；test_bin_sample_counts_exact PASS（[2,1,2,7,11,10,9,7,14,17]，合计 80）；test_bin_correct_counts_exact PASS（[0,0,0,0,0,1,4,4,11,13]）；test_curve_is_monotone_after_removing_forced_markers PASS；test_top_bin_is_perfect_after_removing_forced_markers PASS（1.0000）；test_svg_has_two_series_with_ten_points_each PASS（2 条 polyline、20 个 circle）；test_report_is_deterministic PASS（连跑两次三份产物 sha256 相同）。

E1 原文（工单【交付物】清单：置信度模块、配置表迁移与默认系数种子、校准脚本、校准报告（分箱表与曲线图）、pytest 测试、README）
判定方式：逐项清点文件，且分项测试数之和必须等于全量（漏跑文件会立刻暴露）。
复核命令：python -m pytest -v --no-header -p no:cacheprovider -o addopts=
实际输出原文：78 passed。分项之和 = 全量：AC1 20 + AC2 21 + AC3 14 + AC4 13 + 契约 10 = 78。交付物对应：置信度模块 pkg/confidence.py + pkg/engine.py + pkg/models.py；配置表迁移 alembic/versions/0001_init.py + 默认系数种子 pkg/config_store.py::seed_defaults（9 个键）；校准脚本 tools/calibrate.py；校准报告 docs/calibration.md + calibration.csv + calibration_curve.svg；测试 tests/ 五个文件 78 条；README.md（含判定规则表与默认系数表）。

E2 原文（质量要求）：变异测试——把规则改坏后断言必须变红，且不许把坏代码留在交付件里
判定方式：18 处关键规则逐个改坏，每轮跑全量业务测试必须变红；三类结果分开计（CAUGHT / MISSED / INVALID）。所有变异只在系统临时目录的副本里做，交付树全程只读，跑完比对 12 个源文件的 sha256；打包环节另设闸门，源树出现任何被改坏的写法即拒绝打包（rc=2 并报编号），闸门自身另有 24 项自测含「失效则检不出」的自证与「注入后内容真的变了」的前置断言。
复核命令：python tools/mutate.py ; python tools/selftest_gate.py
实际输出原文：变异 18 个：CAUGHT 18，MISSED 0，INVALID 0；「交付树未被改动 PASS | 12 个文件 sha256 一致」。GATE SELFTEST PASS（0 项失败）。

【一键复跑】

复核命令：python verify.py --strict
实际输出原文（Windows 11 / Python 3.11.7，从交付 zip 解压到全新目录后运行）：
[PASS] AC0 标注数据与手写定义一致（可复现）  [CHECK] 标注数据与手写定义一致  80 行  PASS
[PASS] AC0.1 20 份合同 × 4 字段 = 80 个标注字段  n=80 contracts=20
[PASS] AC1 公式各分支（llm_self/多惩罚/截断）  20 passed
[PASS] AC2 强制标记无论分数都 flagged  21 passed
[PASS] AC3 按 org 覆盖系数后得分变化  14 passed
[PASS] AC4 校准报告 10 分箱样本数与正确率  13 passed
[PASS] AC5 契约/复核队列/迁移可升降  10 passed
[PASS] AC6 全量测试  78 passed
[PASS] AC6.1 分项之和 == 全量  20 + 21 + 14 + 13 + 10 = 78 / 全量 78
[PASS] AC7 变异自测  CAUGHT 18 / MISSED 0 / INVALID 0
[PASS] AC8 包内无真实个人信息/客户名称  scanned=<随产物数量变化> hits=0（契约是 hits=0）
[PASS] AC9 打包闸门与扫描器自测  GATE SELFTEST PASS（0 项失败）
[PASS] AC10 校准报告幂等（连跑两次同 sha256）  971d9b77812cecc7...
[PASS] AC11 打包幂等（连打两次同 sha256）  两次一致（zip 自身的 sha256 不写进包内任何文件，否则包一改就自我矛盾；真实值见交付说明）
SUMMARY 14/14 PASS | SKIP 0（未真跑，不计入通过）

【真库验证（PostgreSQL 16）】

工单【统一技术约定】指定 PostgreSQL 16 / SQLAlchemy 2 / Alembic。pytest 默认跑在 sqlite 上（零依赖、无需服务，
买家 clone 下来就能跑），但 sqlite 不等价于 PostgreSQL，所以另有一条真库路径：

复核命令：python tools/pg_verify.py --url postgresql+psycopg2://postgres@127.0.0.1:55434/confdb
准备：initdb -D <pgdata> -U postgres -A trust -E UTF8 --locale=C；postgres -D <pgdata> -h 127.0.0.1 -p 55434 &
（Windows 与 Ubuntu 两侧都用 pgserver 随附的 PostgreSQL 16.2 二进制，独立 pgdata、固定端口，不是 sqlite、不是内存模拟）

实际输出原文（Windows 侧，见 docs/pg_verify_win.log；Ubuntu 侧见 docs/pg_verify_ubuntu.log）：
[PASS] P1 连到的是 PostgreSQL 16  server_version_num=160002 ｜ PostgreSQL 16.2 on x86_64-pc-windows-mingw64
[PASS] P2 alembic upgrade head 后回读版本  alembic_version=0001_init
[PASS] P3 doc_confidence_config 列名与顺序  10 列一致
[PASS] P4 doc_confidence_config_version 列名与顺序  13 列一致
[PASS] P5 唯一约束 (org_id, config_key) 存在于 pg_constraint  UNIQUE (org_id, config_key)
[PASS] P6 CHECK 非空约束存在  CHECK ((config_value <> ''::text))
[PASS] P7 org_id 索引存在  doc_confidence_config_pkey,uq_conf_cfg_org_key,ix_doc_confidence_config_org_id
[PASS] P8 默认系数种子行数  default=9 全表=9 期望=9
[PASS] P9 未覆盖的 org 与 default 得分相同（三级兜底生效）  org-b=0.465500 default=0.465500
[PASS] P10 AC3 同一候选在覆盖前后得分变化（PostgreSQL）  覆盖前=0.465500 覆盖后=0.744800
[PASS] P11 覆盖只影响该 org，default 不变  org-a=0.80 default=0.50
[PASS] P12 覆盖 org-a 后 default 得分一字符不变  0.465500
[PASS] P13 版本记录含 old/new/version/changed_by  ('penalty.conflict', None, '0.80', 1, 'evaluation_engineer')
[PASS] P14 第二次修改 version 递增且 old_value 是上一次的新值  [(None, '0.80', 1), ('0.80', '0.60', 2)]
[PASS] P15 downgrade base 后两张表消失  []
[PASS] P16 再 upgrade head 后结构一致、版本回 head  10 列 / rev=0001_init
[PASS] P17 PostgreSQL 与 sqlite 五组输入得分/标红逐字符一致  5 组一致，示例 ('0.465500', True, ('below_threshold:0.90',))
SUMMARY 17/17 PASS

三条设计要点（否则这条容易变成摆设）：
1. 列名、约束、索引全部从 pg_attribute / pg_constraint / pg_indexes 读，不从 ORM 声明读——ORM 声明的表和迁移建出来的表是两件事。
2. 每次运行先 DROP SCHEMA public CASCADE 再走迁移重建。不这么做的话第二次跑会读到上一次留下的 org 覆盖行，行数断言会假红，看起来像缺陷。
3. 这条不是「声称支持 PostgreSQL」，而是拿 16.2 的真实例跑出来的：包括 downgrade base 后表消失、再 upgrade 复原，以及同一批输入两库得分逐字符相同。
4. 跨平台各跑一遍，两侧都是 17/17 PASS：Windows 侧是 x86_64-pc-windows-mingw64 的 16.2，Ubuntu 22.04 侧是 x86_64-pc-linux-gnu 的 16.2（两套独立编译的二进制）。两侧日志文件字节级可比：docs/pg_verify_ubuntu.log 1,658 字节 sha256 986a6c90…、docs/verify_ubuntu.log 1,040 字节 sha256 f8c96835…，与验证机上 `sha256sum` 的结果逐位相同。

【实现过程中修掉的四个真实缺陷】

1. **分数合成里的一致性奖励盖不到配置**：第一版把奖励额度写死在 engine，org 覆盖 agreement_bonus 不起作用（配置表里有一行却永远读不到）。改成 combine() 接受 bonus 参数、由 confidence 传配置值。
2. **未知抽取器被静默当成默认值**：第一版 `cfg.get(KEY_PRIOR % extractor, PRIORS.get(extractor))` 在抽取器未知时返回 None 再参与乘法，抛的是 TypeError 而不是明确的配置错误；改成显式 KeyError。
3. **变异 M12 是「导入期崩溃」型的假变异**：`ROUNDING = ROUND_DOWN` 里 ROUND_DOWN 没 import，注入后整套测试报 ERROR 而一行 FAILED 都没有，采集器只看 FAILED 行会把它记成 MISSED。改成在调用点换 `rounding="ROUND_DOWN"`（decimal 的常量本身就是字符串），并给采集器加「rc≠0 但没有 FAILED 行也算抓到」的分支。
4. **删除型变异无法被闸门检出**：M10 第一版是「删掉一整行标记」，删除后没有「改坏后的文本」可供比对，闸门只能判成锚点失效。改成替换（tax_inconsistent → tax_inconsistent_v2），既改变行为又可检出。

【交付件不含客户名称】

工单要求交付物中不出现客户名称。全文以「会员空间平台」「集成方」这类通用行业描述指代，
`tools/pii_scan.py` 对整包做手机号/身份证/邮箱/银行卡与禁用词扫描，实测「PII 与客户名称命中：无」。
该扫描器自身也有反向自测：每条模式都配一条违规样例，必须真能命中（见 AC9）。
