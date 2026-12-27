---
name: statistical-analysis-reporter
description: Plan-driven statistical analysis that reports results together with their computation basis. Reads a research table (CSV/TSV/SQLite), screens missing values/duplicates/outliers without imputing, checks normality and variance homogeneity before choosing a test, reports statistic + df + p + effect size + 95% CI, corrects multiple comparisons, runs a sensitivity analysis, and re-derives every headline number from the raw file to prove the report matches the data. Use when a case asks for group comparisons, correlations, regressions, descriptive statistics, or statistical interpretation.
---

# 统计分析与结果解读 Skill

把「一组带缺失、异常、重复的科研数据」变成**能被别人复算的统计结论**：先看数据长什么样，再按写明的规则决定用什么检验，最后把统计量、自由度、p 值、效应量与 95% 置信区间一并给出，并说明它能不能写进报告。

原则三条：**方法按假设检验的结果选，不按哪个 p 值好看选；结论的强度由效应量和区间决定，不由单个 p 值决定；报告里的每个数字都能被独立重算。**

## 何时使用

- 任务要求：两组/多组比较、相关、回归、分类关联、描述统计，且需要给出效应量、置信区间与结果解读。
- 输入是观测表（CSV/TSV/SQLite/数据库查询结果），可能带缺失值、删失标记、重复行、单位与字段类型问题。
- 任务要求「先做假设检验再选方法」「不能只给 p 值」「要能被复核」。

**不适用**：实验方案设计、样本量估算、论文写作；不做数据填补；不做因果推断（没有设计层面的证据时只陈述关联）；不做机器学习建模。

## 运行前必读（先读文件，不凭标签猜）

1. `/input/case.json`：`case_id`、`output_contract`（必须逐字段填）、材料路径、任务说明。
2. `task.md`（位置用 `ls` 确认：`/input/task.md`、`/app/task.md`）。
3. `environment/resources.yaml`：材料与工具的实际路径。
4. 数据文件本身 + 数据字典（若有）：**字段含义与单位以实测内容为准**，不凭文件名/领域标签编造。

## 工作流程（按序执行，每步落盘）

设 `S` 为本 Skill 安装根目录（通常 `/skills/weekly-skill`；用 `ls /skills/*/scripts` 确认）；工作目录 `W=/app/work`，最终产物 `/app/output`。下文用 `python`，若环境只提供 `python3` 则替换为 `python3`；脚本只用标准库，不需要安装任何依赖。

**第 1 步 · 画像（只读，不改数据）**

```bash
python $S/scripts/profile_data.py --input <数据文件> --outdir $W
# SQLite: 加 --table <表名> 或 --query "SELECT ..."
```

产出 `data_profile.json` / `profile_report.md`：sha256 快照、行列数、每列类型、缺失率、唯一值、异常值计数、完全重复行、字段类型问题（SQLite 声明 TEXT 但存数值等）。**先读这份画像**，再决定分析口径。

**第 2 步 · 写分析计划 `plan.json`**（判断在这里，规则要写死）

| 任务问的是什么 | `design` | 关键字段 |
|---|---|---|
| 两组/多组均值（或分布位置）是否有差异 | `independent_groups` | `outcome`, `group`, `group_order`, `family_outcomes` |
| 两个数值变量是否相关 | `correlation` | `outcome`, `predictor` |
| 一个变量是否与多个变量相关（多对相关） | `correlation_matrix` | `outcome`, `predictors` |
| 用若干自变量预测/解释一个因变量 | `regression` | `outcome`, `predictors` |
| 两个分类变量是否关联 | `categorical_association` | `categorical_x`, `categorical_y` |
| 只要描述统计 | `descriptive` | `outcome`, `group`（可选） |

其余常用键：`alpha`（默认 0.05）、`correction`（`holm`/`bh`/`none`）、`units`（每列单位）、`duplicate_policy`（`flag_only`/`drop_exact`）、`outlier_policy`（`sensitivity`/`exclude`）、`seed`、`n_boot`。完整字段见 `references/plan-schema.md`，可运行样例见 `examples/`。

**第 3 步 · 分析**

```bash
python $S/scripts/analyze.py --input <数据文件> --plan $W/plan.json --outdir $W
# SQLite 时同样加 --table 或 --query
```

产出 `results.json`（全部数字与决策日志）与 `analysis_log.md`。核心内容：清洗审计（重复/缺失/异常，逐项计数）、描述统计、正态性与方差齐性检验、方法选择理由 + 备选检验结果、主检验、效应量与 CI、族内多重比较校正、事后两两比较、敏感性分析。

**第 4 步 · 报告与图**

```bash
python $S/scripts/report.py --results $W/results.json --outdir $W
```

产出 `report.md`（结论表述、假设检验、方法选择、结果、多重比较、敏感性、解释与限度、不确定性、可复现性）与 `figure_spec.json`、`fig_*.png`（可选）。

**第 5 步 · 独立校验（必须过）**

```bash
python $S/scripts/verify_numbers.py --input <数据文件> --plan $W/plan.json \
  --results $W/results.json --report $W/report.md --out $W/verification.json
```

用**另一套手写公式**从原始文件重算：组均值/SD/中位数、检验统计量、自由度、效应量、CI、R²，并检查内部一致性（p<α 与 CI 排除 0 是否一致、CI 是否包含点估计、η²∈[0,1]、样本量记账）以及报告中的数字是否真的出现。必须 `consistent: true`（`n_failed: 0`）；不过则回第 2/3 步修口径，**不得手改 report.md 的数字**。

**第 6 步 · 组装结果**

```bash
python $S/scripts/write_result.py --case /input/case.json --workdir $W \
  --verification $W/verification.json --answers $W/answers.json --out /app/output/result.json
```

`answers.json` 按 `output_contract` 逐字段填；值可写文本，也可用占位符嵌入文件：`<report_md>`、`<results_json>`、`<verification_json>`、`<profile_md>`、`<analysis_log>`、`<figure_spec>`，或直接写文件名。脚本会把报告、统计、校验、画像、日志、图一并复制到 `/app/output`。

## 方法选择规则（写死在代码里，可在报告第 5 节看到）

| 情形 | 选择 |
|---|---|
| 2 组，正态性通过 + Levene p≥0.05 | 等方差 t 检验（pooled） |
| 2 组，正态性通过 + Levene p<0.05 | Welch t 检验 |
| 2 组，正态性不通过但每组 n≥30 | 仍用 Welch t（中心极限定理），并在报告注明 |
| 2 组，正态性不通过且 n<30 | Mann-Whitney U（效应量：rank-biserial r） |
| ≥3 组，正态性通过/每组 n≥30，方差齐 | 单因素 ANOVA（η²、ω²） |
| ≥3 组，方差不齐 | Welch ANOVA（不要求方差齐性；同时给出经典 ANOVA 对照） |
| ≥3 组，正态性不通过且 n<30 | Kruskal-Wallis（ε²） |
| 主检验显著且 ≥3 组 | 事后两两比较 + 多重比较校正（Holm/BH） |
| 相关：两变量正态或 n≥30 | Pearson r（Fisher-z CI） |
| 相关：不满足上述 | Spearman ρ（bootstrap CI） |
| 分类×分类 | Pearson χ²（含期望频数检查）+ Cramér's V |

正态性用 **Shapiro-Francia** 与 **Anderson-Darling** 两条独立检验交叉判定（都通过才算相容）；方差齐性用 **Brown-Forsythe 中位数中心化 Levene**。

## 输出契约

`/app/output/result.json`：

```json
{
  "case_id": "取自 case.json",
  "status": "success | partial | failed",
  "output": { "…output_contract 的每个字段…": "…" },
  "sources": [ { "type": "input_snapshot|computed_statistic|effect_size", "locator": "…", "sha256": "…", "quote": "…" } ],
  "uncertainty": [ { "item": "…", "reason": "…" } ],
  "changes": [ { "at": "ISO", "what": "…", "why": "…", "design": "…", "verification": {} } ]
}
```

`status`：校验通过且契约字段齐全 = `success`；校验不一致或字段缺失 = `partial`；数据不可读、无法完成 = `failed`。

## 硬规则（违反即视为做错）

1. **不填补缺失**：只用完整病例，逐项记录被排除的行数、比例与原因；缺失比例高要说明外推受限。
2. **不删异常值了事**：先标记（IQR×1.5 / MAD |z|>3.5），主分析保留，另做敏感性分析看结论是否改变。
3. **重复记录必须交代**：检出几行完全重复、采取什么策略，不能让样本量凭空变大。
4. **先假设检验再选方法**，规则事先写明；同时列出备选检验的结果，避免"挑 p 值"的嫌疑。
5. **p 值不是结论**：必须同时报效应量与 95% CI；不用「证明/证实有效」这类表述；不显著只能说「未提供差异的证据」，不能说「没有差异/等效」。
6. **CI 的读法**：它是估计精度（重复抽样下覆盖真值的区间），不是个体取值范围；必须写清这一点。
7. **多重比较必须校正**：族由分析计划给定，同时报原始 p 与校正后 p，结论以校正后为准。
8. **关联不等于因果**：观测数据只说关联，并说明未控制混杂。
9. **单位与字段口径**：每个统计量标单位；SQLite 声明类型与实际类型不符要报告，不能默默当数值用。
10. **数字必须可复算**：`verify_numbers.py` 用独立公式重算；不一致时改口径重跑，不改报告数字。

## 异常处理

| 情况 | 处置 |
|---|---|
| 样本量过小（n<3，或每组 n<5） | 不做该检验，`status=partial` 并说明无法检验；描述统计照给 |
| 组内方差为 0 / 常数列 | 该列不可作结果或分组变量；ANOVA/Levene 返回 `None` 并记录原因，改报告口径 |
| 缺失比例过高（如 >30%） | 保留分析但标明外推受限；不插补 |
| 主键含重复行 | `profile_data.py` 报出；`duplicate_policy` 决定删或留并记录 |
| 设计矩阵奇异 / 多重共线性 | OLS 返回 `None` → 换精简模型或改用相关；若无解给 `status=partial` |
| 列名不存在 / SQL 失败 | 报错并给出实际列名或 SQL 错误信息，不猜测列名 |
| SQLite 字段声明 TEXT 但存数值 | 在画像中标为 field_type_issue，报告里说明，仍然按数值解析但保留提示 |
| 编码/BOM | 读取按 `utf-8-sig → utf-8 → cp1252 → latin-1` 回退；JSON 输入用 `utf-8-sig` |
| 假设检验两法结论冲突 | 取保守判定（判为非正态），并在报告中写出冲突 |
| 超时 | 先落盘已得 `report.md` / `results.json`，在 `status` 与 `uncertainty` 标明未完成部分 |

## 自查清单（提交前逐项打勾）

- `verification.json`：`consistent == true`、`n_failed == 0`。
- `report.md` 同时含：方法、统计量、自由度、p、效应量、95% CI、假设检验、多重比较、敏感性、限度。
- `round(p,4)` 与 CI 是否互相一致（p<α ⟺ CI 排除 0）。
- `results.json.audit` 的样本量记账：`n_rows_raw = n_rows_used + n_rows_dropped_total`。
- 报告没有出现「证明/证实有效」等表述，没有把 CI 说成个体范围。
- `result.json` 含 `case_id`、全部 `output_contract` 字段、`sources`、`uncertainty`、`changes`。
- 每个数字都能在 `results.json` 找到出处（`verify_numbers.py` 已自动核对报告中的关键数字）。

## 最小调用示例（合成数据，示意输出）

见 `examples/plan.example.json` 与 `examples/walkthrough.md`（其中的数字均为示意，不是任何正式案例结果）：

```bash
S=/skills/weekly-skill; W=/app/work; mkdir -p $W
python $S/scripts/profile_data.py  --input examples/iris_like.csv --outdir $W
python $S/scripts/analyze.py       --input examples/iris_like.csv --plan examples/plan.example.json --outdir $W
python $S/scripts/report.py        --results $W/results.json --outdir $W
python $S/scripts/verify_numbers.py --input examples/iris_like.csv --plan examples/plan.example.json \
    --results $W/results.json --report $W/report.md --out $W/verification.json
python $S/scripts/write_result.py  --case /input/case.json --workdir $W \
    --verification $W/verification.json --answers $W/answers.json --out /app/output/result.json
```
