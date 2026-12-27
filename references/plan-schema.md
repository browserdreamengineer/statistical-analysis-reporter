# plan.json 字段说明

`plan.json` 是分析前写下的判断记录：**它决定方法规则与族边界，因此在看结果之前就该写好**。`analyze.py` 只读取其中出现的键，未给出的键用默认值。

## 公共键

| 键 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `question` | str | 无 | 本次分析的问题原句（会写进 report 第 1 节） |
| `design` | str | `independent_groups` | `independent_groups` / `correlation` / `correlation_matrix` / `regression` / `categorical_association` / `descriptive` |
| `alpha` | float | 0.05 | 显著性水平，全流程统一使用 |
| `correction` | str | `holm` | `holm`（控制 FWER）/ `bh`（控制 FDR）/ `none` |
| `units` | object | 无 | 列名 → 单位（如 `{"Strength": "MPa"}`）；报告里每个统计量都带单位 |
| `duplicate_policy` | str | `flag_only` | `flag_only`（只报告）/ `drop_exact`（删完全重复行，保留首行） |
| `outlier_policy` | str | `sensitivity` | `sensitivity`（主分析保留，另做一次剔除后的敏感性分析）/ `exclude` |
| `seed` | int | 20240601 | bootstrap 与 jitter 的随机种子 |
| `n_boot` | int | 2000 | bootstrap 重抽样次数（内部上限：η² 类 400，秩相关 500） |

## `independent_groups`

| 键 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `outcome` | str | 是 | 结果变量（数值列） |
| `group` | str | 是 | 分组变量（分类列） |
| `group_order` | list | 否 | 组的展示顺序；不给则按字典序 |
| `family_outcomes` | list | 否 | 同一族的其他结果变量；>1 个时做 Holm/BH 校正 |

完整度以 `outcome` + `group`（+ 相关系数/回归的自变量）判定；`family_outcomes` 里的列**不**决定行是否入选，但解析失败的行会在该指标下少计（`n` 逐指标给出）。

## `correlation` / `correlation_matrix`

| 键 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `outcome` | str | 是 | 因变量（y） |
| `predictor` | str | `correlation` 时必填 | 自变量（x） |
| `predictors` | list | `correlation_matrix` 时必填 | 与 `outcome` 分别求相关，族内校正 |

## `regression`

| 键 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `outcome` | str | 是 | 因变量 |
| `predictors` | list | 是 | 自变量列表；含截距项，输出系数、SE、t、p、95% CI、R²、调整 R²、F |

## `categorical_association`

| 键 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `categorical_x` | str | 是 | 分类变量 1 |
| `categorical_y` | str | 是 | 分类变量 2 |

## `descriptive`

| 键 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `outcome` | str | 否 | 要描述的数值列 |
| `group` | str | 否 | 分组描述 |

## 例子

见 `examples/plan.example.json`（多组 + 多指标族）。SQLite 输入时，`plan.json` 与 `--table` / `--query` 一起用：

```bash
python $S/scripts/analyze.py --input study.sqlite --table measurements --plan plan.json --outdir $W
python $S/scripts/analyze.py --input study.sqlite --query "SELECT arm, score FROM measurements WHERE site='A'" --plan plan.json --outdir $W
```

## 常见写错

- 列名大小写/空格不符：脚本报 `column 'X' not in data (have: [...])` 并列出实际列名，按实际列名改 `plan.json`，不要改数据。
- 把分类列写进 `outcome`：`to_numeric` 失败会被计为 `non_numeric:<列>` 并从分析中排除，此时看 `results.json.audit.excluded`。
- 想「多试几个检验挑最好的」：不允许。`alternatives` 字段会自动把所有候选检验都算一遍并全部列入报告，供读者核对。
