# 走查：从一张表到可复算的报告

> 本目录的 `iris_like.csv` 是**合成数据**（45 行，3 组 × 15，由已发表的 Iris 各组均值/标准差按固定种子生成），仅用于演示流程。下列数字来自本次示例运行，不是任何正式案例的结论。

## 0. 输入

`examples/iris_like.csv`（45 行 × 5 列：`Species` + 4 个测量列，单位 cm），`examples/plan.example.json`（问 3 个种的 sepal 长度是否不同，并把 4 个测量列声明为同一「族」）。

## 1. 画像（`profile_data.py`）

```
profiled 45 rows x 5 cols; dup_extra=0; type_issues=0; notes=0
```

45 行、5 列、无完全重复行、无字段类型冲突、4 个测量列均识别为数值列。

## 2. 分析（`analyze.py`）

```
analysis done: design=independent_groups used=45/45
```

| 步骤 | 结果 |
|---|---|
| 样本量记账 | raw 45 → used 45（无缺失、无重复、无非数值） |
| 正态性（Shapiro-Francia + AD） | setosa p=0.3463、versicolor p=0.6225、virginica p=0.3656，三组均与正态相容 |
| 方差齐性（Brown-Forsythe Levene） | F=2.2886，p=0.1139 → 方差相容 |
| 方法选择 | 正态 + 方差齐 → 单因素 ANOVA（规则写在 SKILL.md，不按 p 值挑） |
| 主检验 | F(2, 42) = 35.406，p < 1e-300 |
| 效应量 | η² = 0.628，bootstrap 95% CI [0.508, 0.790] |
| 事后比较（Holm） | setosa vs versicolor d=-2.081（p_adj=1.3e-05）、setosa vs virginica d=-3.059（p_adj=9e-08）、versicolor vs virginica d=-1.133（p_adj=0.0045） |
| 敏感性 | 预先规则未标记任何异常值，`n_outliers_removed=0` |

同一族内 4 个测量列的检验**各自按规则选方法**，被同一次 Holm 校正：

| outcome | 方法 | 原始 p | 校正 p | 效应量 |
|---|---|---|---|---|
| SepalLength | anova | 9.7e-10 | 2.9e-09 | η²=0.628 |
| SepalWidth | anova | 1.8e-05 | 1.8e-05 | η²=0.406 |
| PetalLength | welch_anova | <1e-300 | <1e-300 | η²=0.944 |
| PetalWidth | kruskal | 4.5e-09 | 9.0e-09 | ε²=0.873 |

> 这一族恰好演示了三种不同路径（方差齐→ANOVA；方差不齐→Welch ANOVA；正态不满足且 n<30→Kruskal-Wallis），说明方法选择由假设检验结果驱动，而不是一律 ANOVA。

## 3. 报告（`report.py`）

`report.md` 共 12 节：结论表述 → 数据与来源 → 描述统计 → 假设检验 → 为什么用这个检验（含候选检验对照表）→ 主结果 → 多重比较 → 敏感性 → 解释与限度 → 不确定性 → 可复现性 → 图。
图表选择记录在 `figure_spec.json`：组间比较用「箱线图 + 个体散点 + 均值 95% CI」，理由写在 `rationale` 字段（条形图会掩盖分布形状与离群点）。

## 4. 校验（`verify_numbers.py`）

```
verification: checks=16 failed=0
```

用另一套手写公式从原始 CSV 重算：组均值/SD/中位数、ANOVA 的 SSB/SSW 与 F、η²、自由度关系（df1=k-1、df2=N-k）、η²∈[0,1]、CI 是否包含点估计、样本量记账，以及报告里是否真的出现 3 位小数的效应量与各组均值、极小 p 是否写成不等式而非 0。

## 5. 组装（`write_result.py`）

```bash
python $S/scripts/write_result.py --case /input/case.json --workdir $W \
    --verification $W/verification.json --answers $W/answers.json --out /app/output/result.json
```

`result.json` 含 `case_id`、`status`、`output`（`output_contract` 的每个字段）、`sources`、`uncertainty`、`changes`；报告、统计、校验、画像、分析日志、图一并复制到 `/app/output`。

## 本次示例得到的 4 条不确定性

- 异常值 0 个（预规则未标记）→ 敏感性一节给的是说明而不是数字。
- 方差不齐的 `PetalLength` 走了 Welch 路径，η² 用经典 SS 分解近似并给 bootstrap CI。
- `PetalWidth` 正态性未通过且 n=15<30 → 用 Kruskal-Wallis，效应量 ε² 不能与 Cohen's d 互换。
- 族的边界由分析计划给定，若族边界有争议，校正后 p 会随之变化。
