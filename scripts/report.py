#!/usr/bin/env python3
"""Turn results.json into a readable, careful report (report.md) plus figures.

Wording rules enforced here
  * statistical significance is evidence about the data, never proof;
  * the 95% CI is described as an interval for the estimate under repeated
    sampling, explicitly NOT the range of individual observations;
  * a non-significant result is described as "no evidence of a difference",
    never as "no difference" / equivalence;
  * observational data is never given a causal reading;
  * every number printed comes from results.json.

Figures: matplotlib is used when importable; the chart choice and its rationale
are always recorded in figure_spec.json so the choice can be reviewed even if
no PNG could be produced.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import statlib as S


def f3(x, nd=3):
    if x is None:
        return "NA"
    if isinstance(x, bool):
        return str(x)
    try:
        return "%.*f" % (nd, float(x))
    except (TypeError, ValueError):
        return str(x)


def fdf(x):
    """Format a degree of freedom: integer when integral, else one decimal."""
    try:
        return str(int(x)) if abs(float(x) - round(float(x))) < 1e-9 else f3(x, 1)
    except (TypeError, ValueError):
        return f3(x, 1)


def p_str(p):
    return S.p_text(p)


def sig_phrase(p, alpha):
    if p is None:
        return "无法判定"
    return ("在 alpha=%s 下达到统计学显著" % alpha) if p < alpha else ("在 alpha=%s 下未达到统计学显著" % alpha)


# --------------------------------------------------------------------------- #
# figures
# --------------------------------------------------------------------------- #
def make_figures(results, outdir):
    spec = []
    primary = results.get("primary", {})
    design = results.get("design")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:  # noqa: BLE001
        plt = None

    if design == "independent_groups" and primary.get("groups"):
        groups = list(primary["groups"].keys())
        data = [primary["groups"][g] for g in groups]
        spec.append({
            "figure": "fig_group_distribution.png",
            "type": "box plot with jittered individual observations and mean +/- 95% CI",
            "rationale": ("group comparison with modest n per group: the box shows median/IQR, the points "
                          "show the actual distribution and outliers, the marker shows the mean with its 95% CI "
                          "(a bar chart would hide shape and outliers)"),
            "axes": {"x": "group", "y": primary["outcome"] + " (" + str(primary.get("unit") or "unit not given") + ")"},
        })
        if plt is not None:
            fig, ax = plt.subplots(figsize=(6.4, 4.2))
            try:
                ax.boxplot(data, tick_labels=groups, showfliers=True, widths=0.5)
            except TypeError:
                ax.boxplot(data, labels=groups, showfliers=True, widths=0.5)
            import random as _r
            rnd = _r.Random(20240601)
            for i, vals in enumerate(data, start=1):
                xs = [i + rnd.uniform(-0.12, 0.12) for _ in vals]
                ax.scatter(xs, vals, s=12, alpha=0.55, color="#1f77b4", zorder=3)
                ci = S.mean_ci(vals)
                if ci:
                    ax.errorbar(i + 0.33, ci["mean"],
                                yerr=[[ci["mean"] - ci["ci_low"]], [ci["ci_high"] - ci["mean"]]],
                                fmt="D", color="#d62728", capsize=3, zorder=4)
            ax.set_xlabel("group")
            ax.set_ylabel(primary["outcome"] + ((" (" + primary["unit"] + ")") if primary.get("unit") else ""))
            ax.set_title("Distribution by group: box, individual values, mean with 95% CI")
            fig.tight_layout()
            fig.savefig(os.path.join(outdir, "fig_group_distribution.png"), dpi=140)
            plt.close(fig)

    elif design == "correlation":
        spec.append({
            "figure": "fig_scatter.png",
            "type": "scatter plot of the two variables with the fitted line",
            "rationale": "association between two numeric variables: a scatter shows direction, spread and curvature that a single r would hide",
            "note": "the scatter needs the raw pairs; it is rendered by the pipeline only when the pairs are available",
        })

    elif design == "regression":
        spec.append({
            "figure": "fig_residuals.png",
            "type": "residual vs fitted plot",
            "rationale": "regression diagnostics: checks constant variance and gross misfit; complements the residual normality test",
        })

    if plt is None:
        for s in spec:
            s["rendered"] = False
            s["reason"] = "matplotlib not available in this runtime; chart specification recorded instead"
    else:
        for s in spec:
            s.setdefault("rendered", os.path.exists(os.path.join(outdir, s["figure"])))
    with open(os.path.join(outdir, "figure_spec.json"), "w", encoding="utf-8") as f:
        json.dump({"figures": spec, "matplotlib_available": plt is not None}, f, ensure_ascii=False, indent=2)
    return spec


# --------------------------------------------------------------------------- #
# report text
# --------------------------------------------------------------------------- #
def build_report(results):
    L = []
    A = results.get("alpha", 0.05)
    design = results.get("design")
    prim = results.get("primary", {})
    A_ = L.append

    A_("# Statistical analysis report")
    A_("")
    if results.get("question"):
        A_("**Question.** " + str(results["question"]))
        A_("")

    # ---------------- headline ----------------
    A_("## 1. Headline result")
    A_("")
    if design == "independent_groups":
        t = prim["result"]["test"]
        eff = prim["result"]["effect"]
        stat_name = "F" if "F" in t else ("H" if "H" in t else "t")
        df1_txt = fdf(t.get("df1"))
        df = ("F(%s, %s)" % (df1_txt, f3(t.get("df2"), 1)) if stat_name == "F"
              else ("H(%s)" % df1_txt if stat_name == "H" else "t(%s)" % f3(t.get("df"), 1)))
        A_("- **Method.** %s, %s = %s, alpha = %s." % (
            prim.get("method_label") or prim.get("method"), df, f3(t.get(stat_name)), A))
        A_("- **p value.** %s" % p_str(t.get("p")))
        eff_ci = (", 95%% CI %s to %s (%s)" % (f3(eff.get("ci_low")), f3(eff.get("ci_high")), eff.get("ci_method"))
                  if eff.get("ci_low") is not None else " (CI: %s)" % eff.get("ci_method"))
        A_("- **Effect size.** %s = %s%s. Scale: %s." % (eff["name"], f3(eff["value"]), eff_ci,
                                                         eff.get("interpretation_scale")))
        ms = sorted(prim["by_group"].items(), key=lambda kv: kv[1]["mean"])
        A_("- **Direction.** lowest mean: %s (%s), highest mean: %s (%s)." % (
            ms[0][0], f3(ms[0][1]["mean"]), ms[-1][0], f3(ms[-1][1]["mean"])))
        A_("")
        means = ", ".join("%s %s%s (n=%d)" % (g, f3(v["mean"]), ((" " + prim["unit"]) if prim.get("unit") else ""), v["n"])
                          for g, v in prim["by_group"].items())
        A_("Group means: " + means + ".")
        A_("")
        p = t.get("p")
        if p is not None:
            if p < A:
                A_("结论表述：三组/各组均值差异%s（%s）。这是「在本数据下存在差异」的证据，不是「证明」某个机制；"
                   "差异的**大小**由上面的效应量决定，%s = %s，据此判断其实际意义，而不是只看 p 值。" % (
                       sig_phrase(p, A), p_str(p), eff["name"], f3(eff["value"])))
            else:
                A_("结论表述：%s（%s）。**未达到显著不等于「没有差异」**：样本量与不确定性决定了对小到中等差异的检出能力，"
                   "应结合效应量的置信区间判断哪些差异仍然与数据相容。" % (sig_phrase(p, A), p_str(p)))
        A_("")

    elif design == "correlation":
        res = prim["result"]
        eff = prim["effect"]
        A_("- **Method.** %s, n = %s." % (res["method"], prim["n"]))
        ci = (", 95%% CI %s to %s" % (f3(eff.get("ci_low")), f3(eff.get("ci_high")))
              if eff.get("ci_low") is not None else "")
        A_("- **Effect size.** %s = %s%s, %s." % (eff["name"], f3(eff["value"]), ci, p_str(res.get("p"))))
        A_("- **Linear variance accounted for.** r^2 = %s (%s%% of the variance of %s is linearly associated with %s)." % (
            f3(res.get("r2")), f3((res.get("r2") or 0) * 100, 1), prim["outcome"], prim["predictor"]))
        A_("")
        A_("相关不等于因果：本分析只说明两变量在本数据中的线性关联强度，不含干预或时间先后信息。")
        A_("")

    elif design == "regression":
        A_("- **Model.** OLS of %s on %s, n = %s." % (prim["outcome"], ", ".join(prim["predictors"]), prim["n"]))
        A_("- **Fit.** R^2 = %s, adjusted R^2 = %s, F(%d, %s) = %s, %s." % (
            f3(prim["r2"]), f3(prim["adj_r2"]), len(prim["predictors"]), prim["df_resid"],
            f3(prim.get("F")), p_str(prim.get("p_F"))))
        A_("")
        A_("| term | estimate | SE | t | p | 95% CI |")
        A_("|-|-|-|-|-|-|")
        for c in prim["coefficients"]:
            A_("| %s | %s | %s | %s | %s | %s to %s |" % (
                c["term"], f3(c["coef"], 4), f3(c["se"], 4), f3(c["t"], 2),
                S.fmt_p(c["p"]), f3(c["ci_low"], 4), f3(c["ci_high"], 4)))
        A_("")
        if prim.get("collinearity"):
            A_("Predictor correlations (check before reading individual coefficients): " +
               ", ".join("%s r=%s" % (p["pair"], f3(p["r"])) for p in prim["collinearity"]["predictor_correlations"]) + ".")
            A_("")

    elif design == "categorical_association":
        res = prim["result"]
        A_("- **Method.** Pearson chi-square on a %dx%d table, n = %s." % (res["rows"], res["cols"], prim["n"]))
        A_("- chi^2 = %s, df = %s, %s; Cramer's V = %s." % (
            f3(res["chi2"]), res["df"], p_str(res["p"]), f3(res["cramers_v"])))
        A_("- Expected-count check: smallest expected count %s, %d cells with expected count < 5%s" % (
            f3(res["min_expected"], 2), res["cells_expected_lt5"],
            "; chi-square may be unreliable here, treat as approximate." if res["cells_expected_lt5"] > 0 else "."))
        A_("")

    elif design == "descriptive":
        A_("本研究只做描述统计，不做推断检验；下面给出样本量与分布摘要。")
        A_("")

    # ---------------- data ----------------
    A_("## 2. Data and provenance")
    A_("")
    d = results.get("data", {})
    au = results.get("audit", {})
    A_("- Input: `%s`" % d.get("input"))
    A_("- sha256: `%s`" % d.get("sha256"))
    sm = d.get("source_meta") or {}
    if sm:
        line = "- Format: %s" % sm.get("format")
        if "n_rows" in sm:
            line += ", %s rows x %s columns" % (sm.get("n_rows"), sm.get("n_cols"))
        A_(line)
        if sm.get("sql"):
            A_("- SQL used: `%s`" % sm["sql"])
        if sm.get("tables"):
            A_("- SQLite tables: %s" % ", ".join(sm["tables"]))
    A_("- Rows: raw %s -> analysed %s (excluded %s: %s)" % (
        au.get("n_rows_raw"), au.get("n_rows_used"), au.get("n_rows_dropped_total"),
        au.get("excluded") or "{}"))
    A_("- Exact duplicate rows detected: %s (policy: %s)" % (au.get("exact_duplicate_rows"), au.get("duplicate_policy")))
    A_("- Complete-case variables: %s" % ", ".join(au.get("complete_case_vars") or []))
    A_("")
    A_("缺失值没有填补：按分析变量做完整病例筛选，逐项记录被排除的行数与原因。"
       "若缺失比例较高，结论的外推范围会相应变窄（见第 9 节）。")
    A_("")

    # ---------------- descriptives ----------------
    if prim.get("by_group"):
        A_("## 3. Descriptive statistics")
        A_("")
        A_("| group | n | mean | SD | SE | median | Q1 | Q3 | min | max | skew |")
        A_("|-|-|-|-|-|-|-|-|-|-|-|")
        for g, v in prim["by_group"].items():
            A_("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                g, v["n"], f3(v.get("mean"), 4), f3(v.get("sd"), 4), f3(v.get("se"), 4),
                f3(v.get("median"), 4), f3(v.get("q1"), 4), f3(v.get("q3"), 4),
                f3(v.get("min"), 4), f3(v.get("max"), 4), f3(v.get("skew"), 2)))
        ov = prim.get("overall")
        if ov:
            A_("| **overall** | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                ov["n"], f3(ov["mean"], 4), f3(ov.get("sd"), 4), f3(ov.get("se"), 4),
                f3(ov.get("median"), 4), f3(ov.get("q1"), 4), f3(ov.get("q3"), 4),
                f3(ov.get("min"), 4), f3(ov.get("max"), 4), f3(ov.get("skew"), 2)))
        A_("")
        A_("单位：%s。SD 为样本标准差（n-1），SE = SD/sqrt(n)，分位数用 R type-7 线性插值。" % (
            prim.get("unit") or "数据未标注单位，报告中所有数值沿用原表口径"))
        A_("")
    elif prim.get("descriptives"):
        A_("## 3. Descriptive statistics")
        A_("")
        A_("| variable | n | mean | SD | median | Q1 | Q3 | min | max |")
        A_("|-|-|-|-|-|-|-|-|-|")
        for k, v in prim["descriptives"].items():
            if isinstance(v, dict) and v.get("n"):
                A_("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                    k, v["n"], f3(v.get("mean"), 4), f3(v.get("sd"), 4), f3(v.get("median"), 4),
                    f3(v.get("q1"), 4), f3(v.get("q3"), 4), f3(v.get("min"), 4), f3(v.get("max"), 4)))
        A_("")

    # ---------------- assumptions ----------------
    if prim.get("normality"):
        A_("## 4. Assumption checks")
        A_("")
        A_("| group | n | Shapiro-Francia W | p | AD A2* | AD p bracket | verdict (alpha=0.05) |")
        A_("|-|-|-|-|-|-|-|")
        for g, v in prim["normality"].items():
            sf = v.get("shapiro_francia") or {}
            ad = v.get("anderson_darling") or {}
            A_("| %s | %s | %s | %s | %s | %s | %s |" % (
                g, v["n"], f3(sf.get("W"), 4), S.fmt_p(sf.get("p")), f3(ad.get("A2_star"), 3),
                ad.get("p_bracket", "NA"),
                "compatible with normality" if v.get("normal_at_5pct") else "normality not supported"))
        A_("")
        h = prim.get("homogeneity")
        if h:
            A_("Variance homogeneity (Brown-Forsythe Levene): F(%s, %s) = %s, %s -> %s." % (
                h["df1"], h["df2"], f3(h["F"]), p_str(h["p"]),
                "variances compatible" if h["equal_variance_at_5pct"] else "variances differ"))
            A_("")
        A_("正态性用 Shapiro-Francia（Royston 1993 p 近似）与 Anderson-Darling（Stephens 临界值）两条独立检验交叉判断，"
           "两条都通过才算「与正态相容」。注意正态性检验在小样本时功效低、在大样本时会对轻微偏离敏感，"
           "因此结论里同时参考了每组样本量（CLT 判据）与稳健方法的结果。")
        A_("")

    # ---------------- method selection ----------------
    if prim.get("method"):
        A_("## 5. Why this test")
        A_("")
        A_("- Chosen: **%s**%s" % (prim.get("method_label") or prim["method"],
                                   (" (`%s`)" % prim["method"]) if prim.get("method_label") else ""))
        for r in prim.get("reasons") or []:
            A_("  - %s" % r)
        alts = prim.get("alternatives") or {}
        if alts:
            A_("")
            A_("Candidate tests computed on the same data (for transparency, not cherry-picking):")
            A_("")
            A_("| candidate | statistic | df | p |")
            A_("|-|-|-|-|")
            for nm, v in alts.items():
                dftxt = ("%s, %s" % (fdf(v.get("df1")), fdf(v.get("df2"))) if v.get("df1") is not None
                         else fdf(v.get("df")))
                A_("| %s | %s | %s | %s |" % (nm, f3(v.get("statistic")), dftxt, S.fmt_p(v.get("p"))))
            A_("")
            A_("检验方法是在看到假设检验结果之后按**预先写明的规则**确定的（normality + Levene + 每组 n>=30 的 CLT 判据），"
               "不是按哪个 p 值更好看来挑的。")
        A_("")

    # ---------------- main result ----------------
    if design == "independent_groups" and prim.get("result"):
        A_("## 6. Main result")
        A_("")
        r = prim["result"]
        t = r["test"]
        eff = r["effect"]
        A_("- Statistic: %s" % f3(t.get("F", t.get("H", t.get("t")))))
        A_("- Degrees of freedom: " + ", ".join(
            "%s=%s" % (k, fdf(t[k])) for k in ("df1", "df2", "df") if t.get(k) is not None))
        A_("- p value: %s  (alpha = %s)" % (p_str(t.get("p")), A))
        if r.get("ci_label") and r.get("ci_low") is not None:
            A_("- %s: %s to %s (estimate %s)" % (r["ci_label"], f3(r["ci_low"], 4), f3(r["ci_high"], 4),
                                                 f3(r.get("estimate"), 4)))
            agree = (t.get("p", 1) < A) == ((r["ci_low"] > 0) or (r["ci_high"] < 0))
            A_("- 一致性检查：p < alpha 与 95%% CI 排除 0 %s" % ("一致" if agree else "**不一致**"))
        A_("- Effect size: %s = %s%s; %s" % (
            eff["name"], f3(eff["value"]),
            (", 95%% CI %s to %s" % (f3(eff.get("ci_low")), f3(eff.get("ci_high")))
             if eff.get("ci_low") is not None else ""),
            eff.get("interpretation_scale")))
        A_("")
        A_("**怎么读这个区间**：95% CI 指在重复抽样下，约有 95% 的同类区间会覆盖真实的总体参数；"
           "它描述的是估计的精度，不是个体观测的取值范围（个体范围看第 3 节的 min–max/IQR）。")
        A_("")

    # ---------------- multiplicity ----------------
    fam = results.get("family")
    if fam:
        A_("## 7. Multiple comparisons")
        A_("")
        A_("同一族内共 %d 个检验，用 **%s** 校正（%s）。" % (len(fam["tests"]), fam["correction"], fam["note"]))
        A_("")
        A_("| outcome | method | statistic | p (raw) | p (adjusted) | effect | effect 95% CI | n |")
        A_("|-|-|-|-|-|-|-|-|")
        for t in fam["tests"]:
            if t.get("error"):
                A_("| %s | - | - | - | - | - | - | - |" % t["outcome"])
                continue
            ci = t.get("effect_ci") or [None, None]
            A_("| %s | %s | %s | %s | %s | %s | %s to %s | %s |" % (
                t["outcome"], t["method"], f3(t.get("statistic")), S.fmt_p(t.get("p")),
                S.fmt_p(t.get("p_adj")), f3(t.get("effect"), 4), f3(ci[0]), f3(ci[1]), t.get("n")))
        A_("")
        A_("校正的是「族内至少一次假阳性」的比率（Holm 控制 FWER，BH 控制 FDR）；"
           "未经校正的原始 p 值仅作参考，不作为结论依据。")
        A_("")

    ph = prim.get("posthoc") if isinstance(prim, dict) else None
    if ph:
        A_("### Post-hoc pairwise comparisons")
        A_("")
        A_("%d 组两两比较，%s 校正。%s" % (ph["family_size"], ph["correction"], ph["note"]))
        A_("")
        A_("| pair | statistic | p (raw) | p (adjusted) | effect |")
        A_("|-|-|-|-|-|")
        for pair in ph["pairs"]:
            A_("| %s | %s | %s | %s | %s (%s) |" % (
                pair["pair"], f3(pair.get("stat")), S.fmt_p(pair.get("p")),
                S.fmt_p(pair.get("p_adj")), f3(pair.get("effect")), pair.get("effect_name")))
        A_("")

    # ---------------- sensitivity ----------------
    sens = results.get("sensitivity")
    if sens:
        A_("## 8. Sensitivity analysis")
        A_("")
        if sens.get("n_outliers_removed"):
            A_("- 先按预先设定的异常值规则（组内 IQR×1.5 或 MAD |z|>3.5）识别出 %d 个观测；"
               "剔除后重跑主分析：%s 统计量 %s, %s，%s = %s。" % (
                   sens["n_outliers_removed"], sens["method"], f3(sens["statistic"]),
                   p_str(sens.get("p")), sens["effect_name"], f3(sens["effect"])))
            A_("- 结论是否改变：%s（%s）。" % (
                "改变" if sens.get("conclusion_changed") else "未改变",
                "单点异常值影响结论，需要谨慎" if sens.get("conclusion_changed") else "主结论对异常值不敏感"))
        else:
            A_("- %s" % sens.get("note"))
        A_("")
        A_("异常值先标记、再作为敏感性检验单独处理，不在主分析里静默剔除；"
           "是否剔除取决于它是否是真实观测——这属于需要研究者确认的判断。")
        A_("")

    # ---------------- interpretation & limits ----------------
    A_("## 9. Interpretation and limits")
    A_("")
    A_("- **统计显著 vs 实际意义**：p 值只回答「如果不存在差异，观察到这么大差异的概率有多大」，不表示差异的大小或重要性；"
       "判断是否值得写进报告应看效应量及其置信区间在本领域的量级。")
    A_("- **因果**：本分析基于观测数据，变量间关联不等于因果，且未控制混杂因素；若要作因果结论需要设计层面的证据。")
    A_("- **区间**：95% CI 是估计精度的区间，不是个体取值范围；置信区间跨过无效应值即与「无差异」相容，"
       "但这仍不能证明等效/无差异。")
    if au.get("n_rows_raw") and au.get("n_rows_used") is not None and au["n_rows_raw"] > 0:
        pct = (au["n_rows_raw"] - au["n_rows_used"]) / au["n_rows_raw"] * 100
        if pct > 0:
            A_("- **样本损失**：%.1f%% 的原始行未进入分析（重复/缺失/非数值），"
               "如果缺失与结果相关，估计会有偏；本报告未做插补。" % pct)
    A_("- **外推**：本数据为给定样本（可能是经典基准数据集或数据库导出），结论只陈述在本数据与当前口径下的模式，"
       "不推断到未抽样的总体或其它单位/时间范围。")
    if prim.get("method") in ("kruskal", "mann_whitney"):
        A_("- **秩方法**：非参数检验比较的是分布位置（随机优势），不是均值；效应量用秩二列相关/epsilon²，不能与 Cohen's d 直接互换。")
    if prim.get("method") == "welch_anova":
        A_("- **方差不齐**：主检验用 Welch ANOVA（不要求方差齐性），其 F 与经典 ANOVA 的 F 不同；"
           "表中同时给出经典 ANOVA 与 Kruskal-Wallis 的结果供对照。")
    A_("")

    # ---------------- uncertainty ----------------
    A_("## 10. Uncertainty and items needing human confirmation")
    A_("")
    unc = []
    if prim.get("homogeneity") and not prim["homogeneity"].get("equal_variance_at_5pct"):
        unc.append("方差不齐：已改用 Welch 路径，但若研究设计需要经典 ANOVA 的效应量解释（eta²），需确认报告口径。")
    if any((v.get("normal_at_5pct") is False) for v in (prim.get("normality") or {}).values()):
        unc.append("正态性未通过：主分析按 n>=30 的 CLT 判据保留参数方法；若样本量更小应改用秩方法。")
    if sens and sens.get("n_outliers_removed"):
        unc.append("识别到 %d 个潜在异常值：需确认它们是真实观测还是录入/测量错误（默认保留）。" % sens["n_outliers_removed"])
    if results.get("audit", {}).get("exact_duplicate_rows"):
        unc.append("检测到 %s 行完全重复：需确认是否同一样本的重复记录（当前策略：%s）。" % (
            results["audit"]["exact_duplicate_rows"], results["audit"].get("duplicate_policy")))
    unc.append("单位与字段含义以数据字典/原始表为准；若字典缺失或与列名冲突，需人工确认后再解释数值大小。")
    if fam:
        unc.append("多重比较的「族」由分析计划给定（同一族的因变量）；若族的边界有争议，校正后的 p 会变化。")
    for u in unc:
        A_("- %s" % u)
    A_("")

    # ---------------- reproducibility ----------------
    r = results.get("reproducibility", {})
    A_("## 11. Reproducibility")
    A_("")
    A_("- generated_at: %s" % r.get("generated_at"))
    A_("- python: %s | platform: `%s`" % (r.get("python"), r.get("platform")))
    A_("- library: %s" % r.get("library"))
    A_("- matplotlib: %s" % r.get("matplotlib"))
    A_("- seed: %s | bootstrap resamples: %s | alpha: %s" % (r.get("seed"), r.get("n_boot"), r.get("alpha")))
    A_("- rounding: %s" % r.get("rounding"))
    A_("")
    A_("复跑方式：对同一输入文件（sha256 见上）执行同一 plan.json，即可得到完全相同的数字；"
       "bootstrap 置信区间使用固定随机种子。全流程无随机初始化之外的状态，不联网。")
    A_("")

    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", required=True)
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    results = json.load(open(args.results, encoding="utf-8-sig"))
    figs = make_figures(results, args.outdir)
    md = build_report(results)
    if figs:
        md += "\n## 12. Figures\n\n"
        for f in figs:
            md += "- `%s` — %s\n  - why: %s\n" % (f["figure"], f["type"], f["rationale"])
            if f.get("rendered"):
                md += "  - rendered: yes\n"
            elif f.get("reason"):
                md += "  - rendered: no (%s)\n" % f["reason"]
    with open(os.path.join(args.outdir, "report.md"), "w", encoding="utf-8") as fh:
        fh.write(md)
    print("report written: %d chars, figures=%d" % (len(md), len(figs)), file=sys.stderr)


if __name__ == "__main__":
    main()
