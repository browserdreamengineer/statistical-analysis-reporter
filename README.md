# statistical-analysis-reporter

一个面向「统计分析与结果解读」任务的 Agent Skill：把带缺失、异常、重复的科研表格，变成**方法有依据、数字可复算、结论有分寸**的统计报告。

## 它解决什么

统计任务里最常见的三种失败：

1. **方法没依据**——不看分布就上 t 检验/ANOVA，看到 p 值不满意就换检验。
2. **只给 p 值**——不报效应量与置信区间，把「显著」当成「重要」，把「不显著」说成「没有差异」。
3. **数字对不上**——报告里的均值/统计量无法从原始数据复现，样本量在清洗后对不上账。

本 Skill 用一条固定管线应对：假设检验 → 规则选法 → 统计量+df+p+效应量+CI → 多重比较校正 → 敏感性分析 → **独立公式重算校验** → 按 output_contract 组装 `result.json`。

## 目录结构

```
SKILL.md                      主说明（工作流程、方法规则、硬规则、异常处理、自查清单）
README.md                     本文件
SUBMISSION.md                 作品说明（面向评审：好任务 / 好作品 / 好效果）
references/plan-schema.md     plan.json 字段说明与示例
references/method.md          统计方法、公式、判定阈值与参考文献
examples/iris_like.csv        合成示例数据（45 行，3 组 × 15）
examples/plan.example.json    分析计划示例（多组 + 多指标族）
examples/walkthrough.md       从输入到 result.json 的完整走查
scripts/statlib.py            纯标准库统计核心（分布函数、检验、效应量、校正）
scripts/dataload.py           CSV/TSV/SQLite 容错读取与类型解析
scripts/profile_data.py       数据画像（缺失/重复/异常/字段类型/快照）
scripts/analyze.py            计划驱动的统计分析与决策日志
scripts/report.py             报告生成（12 节）与图表规范
scripts/verify_numbers.py     独立公式重算 + 内部一致性 + 报告数字核对
scripts/write_result.py       组装 /app/output/result.json 并复制产物
```

## 快速开始

```bash
S=/skills/weekly-skill; W=/app/work; mkdir -p $W
python $S/scripts/profile_data.py   --input data.csv --outdir $W
python $S/scripts/analyze.py        --input data.csv --plan examples/plan.example.json --outdir $W
python $S/scripts/report.py         --results $W/results.json --outdir $W
python $S/scripts/verify_numbers.py --input data.csv --plan examples/plan.example.json \
    --results $W/results.json --report $W/report.md --out $W/verification.json
python $S/scripts/write_result.py   --case /input/case.json --workdir $W \
    --verification $W/verification.json --answers $W/answers.json --out /app/output/result.json
```

SQLite 输入统一加 `--table <表名>` 或 `--query "SELECT ..."`（四个脚本都支持）。

## 运行环境

- Python ≥ 3.9（标准库即可；评测环境的 3.13 已验证）。
- **不需要 scipy / numpy / pandas**；matplotlib 可选，缺席时仍生成 `figure_spec.json` 并说明图表选择理由。
- 无网络、无状态、无临时全局变量；bootstrap 与图上 jitter 用固定 `seed`。

## 交付物

| 文件 | 内容 |
|---|---|
| `results.json` | 审计记账、描述统计、假设检验、方法选择与备选检验、效应量+CI、族内校正、事后比较、敏感性、可复现性、决策日志 |
| `report.md` | 12 节报告：结论表述、数据与来源、描述统计、假设检验、为什么用这个检验、主结果、多重比较、敏感性、解释与限度、不确定性、可复现性、图 |
| `verification.json` | 逐项重算与一致性检查（`consistent`, `n_checks`, `n_failed`, `checks[]`） |
| `data_profile.json` / `profile_report.md` | 输入画像与字段类型问题 |
| `figure_spec.json` / `fig_*.png` | 图的选择理由与实际渲染的图 |
| `result.json` | 按 `output_contract` 组装的最终结果（含 `sources` / `uncertainty` / `changes`） |

## 已自测的设计路径

| 设计 | 场景 | 结果 |
|---|---|---|
| `independent_groups`（3 组） | 合成 Iris 型 150 行 | Welch ANOVA F=138.2，η²=0.617，校验 17 项全过 |
| `independent_groups`（2 组，方差齐） | setosa vs versicolor 萼片宽 | 等方差 t，t=9.303，d=1.861，校验 15 项全过 |
| `independent_groups`（2 组，方差齐性/正态性不满足） | SQLite 表，字段声明 TEXT | Welch t，p=5.6e-07，检出字段类型冲突，校验 15 项全过 |
| `correlation` | 萼片长 vs 花瓣长 | Pearson r=0.752，CI [0.672, 0.814]，校验 5 项全过 |
| `regression` | 合成 Concrete 型 200 行 | R²=0.789，系数与 p 齐全，校验 3 项全过 |
| `categorical_association` | 2×2 疗效表 | χ²=10.85，df=1，p=0.00099，V=0.301 |

## 已知边界

- 不做插补、不做因果推断、不做样本量/功效计算、不做机器学习建模。
- 重复测量/配对设计目前只有 `ttest_paired` 与 Wilcoxon 符号秩的底层函数，尚未接入 `analyze.py` 的设计分支（`design` 中无 `paired` 路径）。
- η²/ε² 的区间是组内 bootstrap 百分位法；小样本、极端分组时区间偏窄，报告中已标注方法。
- 图只覆盖「组间分布」「相关散点（规范）」「回归残差（规范）」；热图/森林图等未实现。

## 许可与出处

方法实现的来源见 `references/method.md` 末尾的参考文献；代码为本作品原创，仅使用标准库。
