# 方法说明（statlib.py 的实现依据）

`scripts/statlib.py` 只用 Python 标准库实现分布函数与统计检验（无 scipy/numpy 依赖，评测环境即使缺包也能跑）。本文件说明每个量的定义、公式与判定阈值，便于复核与答辩。

## 1. 分布函数（函数的解析式与近似）

| 函数 | 实现 |
|---|---|
| `norm_cdf` / `norm_sf` / `norm_ppf` | 误差函数与其逆（Acklam/Wichura 有理逼近，精度 ~1e-12） |
| `betainc` | 正则化不完全 Beta 函数（连分式 Lentz 迭代，收敛阈值 3e-14） |
| `t_cdf` / `t_sf` / `t_ppf` | 由 `betainc` 得 CDF；分位数用二分+Newton 混合法反解（区间 [1e-9, 1e6]） |
| `f_cdf` / `f_sf` | 同上，由 `betainc(df1/2, df2/2, df1 x/(df1 x+df2))` |
| `chi2_cdf` / `chi2_sf` | 由 `gammainc_lower`（级数 + 连分式） |
| `gammainc_lower` | 正则化不完全 Gamma，x<a+1 用级数、否则用连分式 |

## 2. 描述统计

- 均值、样本方差（n-1）、SD、SE = SD/√n。
- 分位数：R type-7 线性插值，`q(p) = x[k] + (p(n-1)-k)(x[k+1]-x[k])`，`k = floor(p(n-1))`（Newton 等 1988 的定义）。
- 偏度（矩估计 $g_1=m_3/m_2^{3/2}$）、超额峰度（$g_2=m_4/m_2^2-3$）。
- 稳健量：median、IQR = q75−q25、MAD = median(|x−median|)。
- 异常值标记：`outlier_flags(v, method, k=1.5, z_cut=3.5)`
  - `iqr`：`x < q1-1.5·IQR` 或 `x > q3+1.5·IQR`
  - `mad`：`|0.6745·(x-median)/MAD| > 3.5`（MAD 为 0 时该规则不触发，避免退化为全标）
  - `either`：两条规则任一命中即标记（本 Skill 的默认口径）
- 均值置信区间：`mean ± t(1-α/2, n-1)·SE`。

## 3. 正态性：两条独立检验交叉判定

**Shapiro-Francia（Shapiro & Francia 1972；p 值用 Royston 1993 近似）**

1. 排序，取标准化次序统计量的期望 $m_i = \Phi^{-1}((i-3/8)/(n+1/4))$，$i=1..n$。$n>5$ 使用 Blom 修正 $m_i$ 的近似形式。
2. $W = \frac{(\sum b_i x_{(i)})^2}{\sum (x_i-\bar x)^2}$，其中 $b = m/\|m\|$。
3. 令 $L=\ln n$：$\mu = 0.0038915L^3-0.083751L^2-0.31082L-1.5861$，$\sigma=\exp(-0.4803-0.082676L+0.0030302L^2)$；$p=\Phi_s((\ln(1-W)-\mu)/\sigma)$。

**Anderson-Darling（Stephens 1974 修正统计量 A²\*）**

$$A^2=-n-\frac1n\sum_{i=1}^{n}(2i-1)\big[\ln F(x_{(i)})+\ln(1-F(x_{(n+1-i)}))\big],\qquad A^{2*}=A^2\left(1+\frac{0.75}{n}+\frac{2.25}{n^2}\right)$$

临界值（Stephens 1974 对应表，显著性 15%/10%/5%/2.5%/1%）：0.576 / 0.656 / 0.787 / 1.092 / 1.341。本 Skill 用 **A²\* ≥ 0.787（5%）判为拒绝正态**。

**判定**：`normal_at_5pct = (SF p >= 0.05) and (AD A2* < 0.787)`，即两条都通过才算与正态相容；两条冲突时取保守（判为非正态）。同时返回 `p_bracket`、结论一致性标记，报告第 4 节逐组展示。

## 4. 方差齐性

Brown-Forsythe 型 Levene：$z_{ij}=|x_{ij}-\tilde{x}_j|$（组中位数中心化，比均值中心化更稳健），对 $z$ 做单因素 ANOVA，$F=(N-k)/(k-1)\cdot\sum n_j(\bar z_j-\bar z)^2/\sum(z_{ij}-\bar z_j)^2$，$df=(k-1, N-k)$。阈值 p < 0.05 判方差不等。

## 5. 均值/分布比较

| 检验 | 统计量 | 自由度 | 效应量 |
|---|---|---|---|
| 等方差 t | $t=\dfrac{\bar x_1-\bar x_2}{s_p\sqrt{1/n_1+1/n_2}}$，$s_p^2=\dfrac{(n_1-1)s_1^2+(n_2-1)s_2^2}{n_1+n_2-2}$ | $n_1+n_2-2$ | Cohen's d = (mean diff)/s_p；Hedges g 校正 $J=1-\frac{3}{4df-1}$ |
| Welch t（Welch 1951） | 同上但用 $s_1^2/n_1+s_2^2/n_2$ | Welch–Satterthwaite $df=\dfrac{(A+B)^2}{A^2/(n_1-1)+B^2/(n_2-1)}$，$A=s_1^2/n_1$ | 同上（用 $s_p$ 作标准化，与 t 同一对比） |
| Mann-Whitney U | 秩和正态近似（含并列校正与连续性校正），$z=(U_1-\mu_U+0.5)/\sigma_U$ | — | rank-biserial r $=1-2U_1/(n_1n_2)$（= Cliff's delta），bootstrap CI |
| 单因素 ANOVA | $F=\dfrac{SSB/(k-1)}{SSW/(N-k)}$ | $k-1, N-k$ | η² = SSB/SST，ω² $=\frac{SSB-(k-1)MSW}{SST+MSW}$，ε² = SSB/SST 的秩版（Kruskal 用） |
| Welch ANOVA | $F=\dfrac{\sum w_j(\bar x_j-\bar x_w)^2/(k-1)}{1+\frac{2(k-2)}{k^2-1}\sum \frac{(1-w_j/W)^2}{n_j-1}}$，$w_j=n_j/s_j^2$ | $k-1$ 与 Welch 调整 $df_2$ | η² 用经典 SS 分解近似，bootstrap CI |
| Kruskal-Wallis | $H=\dfrac{12}{N(N+1)}\sum \frac{R_j^2}{n_j}-3(N+1)$，并列校正 $H^*=H/[1-\sum(t^3-t)/(N^3-N)]$ | $k-1$（χ² 近似） | ε² = H/(N−1) |

CI 与 p 的关系是**同源**的：均值差的 95% CI 由 $t(1-\alpha/2,df)\cdot SE$ 构造，因此「p<α」与「CI 不含 0」在数值上必然一致；`verify_numbers.py` 会把这条一致性作为检查项。η²、ε² 的区间用**组内重抽样**的 bootstrap 百分位法（固定 `seed`，重抽样次数上限 400 以控制耗时）。

## 6. 相关与回归

- **Pearson r**：$r=\frac{\sum(x-\bar x)(y-\bar y)}{\sqrt{\sum(x-\bar x)^2\sum(y-\bar y)^2}}$，CI 用 Fisher z：$z=\operatorname{arctanh}r\pm 1.96/\sqrt{n-3}$ 再反变换。
- **Spearman ρ**：对秩求 Pearson；CI 用配对 bootstrap（上限 500 次）。
- **回归**：正规方程 $\hat\beta=(X^\top X)^{-1}X^\top y$（高斯-约当求逆），$s^2=RSS/(n-p)$，$SE(\hat\beta_j)=\sqrt{s^2 (X^\top X)^{-1}_{jj}}$，$t_j=\hat\beta_j/SE$（$df=n-p$），$R^2=1-RSS/TSS$，$\bar R^2=1-(1-R^2)\frac{n-1}{n-p}$，整体 $F=\frac{R^2/(p-1)}{(1-R^2)/(n-p)}$。
- 设计矩阵奇异或行列式近 0 → 返回 `None`，`analyze.py` 报错并记录（不返回带病态符号的系数）。
- 残差正态性用同一套 Shapiro-Francia + AD；多自变量时给出两两相关作为共线性提示（|r|>0.7 需注意）。

## 7. 分类关联

Pearson χ² = Σ(O−E)²/E，df=(r−1)(c−1)，期望频数 = 行合计×列合计/n；检查最小期望频数与期望数 <5 的格子数（>0 提示 χ² 近似可能不可靠）；Cramér's V = √(χ²/(n·min(r−1,c−1)))。

## 8. 多重比较

- **Holm（1979）**：p 升序，$p_{(i)}^{adj}=\max_{j\le i} \min(1,(m-j+1)p_{(j)})$，控制 FWER。
- **Benjamini-Hochberg（1995）**：p 升序，$p_{(i)}^{adj}=\min_{j\ge i} \min(1, m p_{(j)}/j)$，控制 FDR。
- 族由 `plan.json` 的 `family_outcomes`（或 `correlation_matrix` 的 `predictors`）定义；事后两两比较在各自的比较族内校正。原始 p 与校正 p 都输出。

## 9. 复现性

所有随机过程（bootstrap CI、图上 jitter）使用 `plan.json` 的 `seed`（默认 20240601）；不使用系统时间、不联网、不依赖文件顺序；同一输入（sha256 见报告第 2 节）+ 同一 plan 复跑得到完全相同的数字。`results.json.reproducibility` 记录 Python 与平台版本、matplotlib 版本、seed、n_boot、alpha 与舍入规则（内部双精度，报告 3 位小数、p 值 4 位小数或科学计数）。

## 参考文献（标准方法来源）

- Shapiro, S. S., & Francia, R. S. (1972). An approximate analysis of variance test for normality. *JASA*, 67, 215–216.
- Royston, P. (1993). A pocket-calculator algorithm for the Shapiro-Francia test for non-normality. *Statistics in Medicine*, 12, 181–184.
- Stephens, M. A. (1974). EDF statistics for goodness of fit and some comparisons. *JASA*, 69, 730–737.
- Brown, M. B., & Forsythe, A. B. (1974). Robust tests for the equality of variances. *JASA*, 69, 364–367.
- Welch, B. L. (1951). On the comparison of several mean values: an alternative approach. *Biometrika*, 38, 330–336.
- Kruskal, W. H., & Wallis, W. A. (1952). Use of ranks in one-criterion variance analysis. *JASA*, 47, 583–621.
- Cohen, J. (1988). *Statistical Power Analysis for the Behavioral Sciences* (2nd ed.). Erlbaum.
- Holm, S. (1979). A simple sequentially rejective multiple test procedure. *Scandinavian Journal of Statistics*, 6, 65–70.
- Benjamini, Y., & Hochberg, Y. (1995). Controlling the false discovery rate. *JRSS-B*, 57, 289–300.
- Newton, H. J., et al. (1988). *Statistics for Engineers and Scientists*（type-7 分位数定义）。
