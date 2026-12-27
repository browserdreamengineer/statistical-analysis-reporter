#!/usr/bin/env python3
"""Plan-driven statistical analysis (statlib-backed, pure standard library).

Reads data + plan.json and writes results.json (+ analysis_log.md):
  cleaning decisions (duplicates / missing / outliers, all counted, nothing hidden)
  descriptives (overall and per group, with units)
  assumption checks (normality, variance homogeneity)
  test selection with an explicit decision log
  the test itself (statistic, df, p), plus every candidate test for comparison
  effect size with CI, group means with CI
  multiplicity correction across a family of outcomes, post-hoc pairwise tests
  sensitivity analysis (outliers excluded)
  reproducibility block (seed, n_boot, hashes, python version)

No number is typed by hand: everything is computed here from the input file.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import os
import platform
import sys
from collections import Counter, OrderedDict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dataload as D
import statlib as S


# --------------------------------------------------------------------------- #
# data preparation
# --------------------------------------------------------------------------- #
def select_rows(header, body, plan):
    """Return prepared records + an audit trail of exclusions."""
    design = plan.get("design", "independent_groups")
    outcome = plan.get("outcome")
    group = plan.get("group")
    predictors = plan.get("predictors") or []
    cat_x = plan.get("categorical_x")
    cat_y = plan.get("categorical_y")

    needed = []
    if design in ("independent_groups", "paired"):
        needed = [outcome, group]
    elif design in ("correlation", "correlation_matrix"):
        needed = [outcome] + ([plan.get("predictor")] if plan.get("predictor") else predictors)
    elif design == "regression":
        needed = [outcome] + predictors
    elif design == "categorical_association":
        needed = [cat_x, cat_y]
    elif design == "descriptive":
        needed = [outcome] if outcome else []
    needed = [c for c in needed if c]
    for c in needed:
        if c not in header:
            raise KeyError(f"column '{c}' not in data (have: {header})")
    core = list(needed)

    # extra numeric columns that must be parsed but do NOT decide completeness
    extra = list(plan.get("family_outcomes") or [])
    if design in ("correlation", "correlation_matrix", "regression"):
        extra += list(plan.get("predictors") or [])
    if plan.get("predictor"):
        extra.append(plan["predictor"])
    text_cols = {c for c in (group, cat_x, cat_y) if c}
    idx = {c: header.index(c) for c in dict.fromkeys(core + extra) if c in header}
    audit = {"n_rows_raw": len(body), "excluded": OrderedDict(), "n_rows_used": 0}

    # exact duplicate rows
    dup_cfg = plan.get("duplicate_policy", "flag_only")
    seen, keep_mask, n_dup = {}, [], 0
    for i, row in enumerate(body):
        key = tuple(str(v).strip() for v in row)
        if key in seen:
            n_dup += 1
            keep_mask.append(False)
        else:
            seen[key] = i
            keep_mask.append(True)
    audit["exact_duplicate_rows"] = n_dup
    audit["duplicate_policy"] = dup_cfg
    if dup_cfg == "drop_exact" and n_dup:
        audit["excluded"]["duplicate_row"] = n_dup

    records = []
    ex = Counter()
    for i, row in enumerate(body):
        if dup_cfg == "drop_exact" and not keep_mask[i]:
            continue
        rec = {"__row__": i + 1}
        ok = True
        for c in dict.fromkeys(core + extra):
            if c not in idx:
                continue
            raw = row[idx[c]]
            rec[c + "__raw"] = raw
            if c in text_cols:
                if D.is_missing(raw):
                    if c in core:
                        ex["missing:" + c] += 1
                        ok = False
                    rec[c] = None
                else:
                    rec[c] = str(raw).strip()
                continue
            if D.is_missing(raw):
                if c in core:
                    ex["missing:" + c] += 1
                    ok = False
                rec[c] = None
                continue
            v = D.to_numeric(raw)
            if v is None:
                if c in core:
                    ex["non_numeric:" + c] += 1
                    ok = False
                rec[c] = None
                continue
            rec[c] = v
        rec["__ok__"] = ok
        records.append(rec)

    used = [r for r in records if r["__ok__"]]
    audit["excluded"].update(dict(ex))
    audit["n_rows_used"] = len(used)
    audit["n_rows_dropped_total"] = len(body) - len(used)
    audit["complete_case_vars"] = core
    return used, audit


def describe(vals, unit=None, missing=0):
    if not vals:
        return {"n": 0, "missing": missing}
    sd = S.sd(vals)
    return {
        "n": len(vals), "missing": missing, "unit": unit,
        "mean": S.mean(vals), "sd": sd,
        "se": sd / math.sqrt(len(vals)) if sd is not None else None,
        "median": S.median(vals), "q1": S.quantile(vals, 0.25), "q3": S.quantile(vals, 0.75),
        "iqr": (S.quantile(vals, 0.75) - S.quantile(vals, 0.25)) if len(vals) > 3 else None,
        "min": min(vals), "max": max(vals),
        "skew": S.skewness(vals), "kurtosis_excess": S.kurtosis_excess(vals),
        "cv_percent": (sd / S.mean(vals) * 100) if sd is not None and S.mean(vals) not in (None, 0) else None,
        "mean_ci": S.mean_ci(vals),
    }


# --------------------------------------------------------------------------- #
# designs
# --------------------------------------------------------------------------- #
def analyse_groups(records, plan, outcome, log):
    group_col = plan["group"]
    unit = (plan.get("units") or {}).get(outcome)
    alpha = plan.get("alpha", 0.05)
    rows = [r for r in records if r.get(outcome) is not None and r.get(group_col)]
    if not rows:
        raise ValueError(f"no complete rows for outcome '{outcome}' by '{group_col}'")

    order = plan.get("group_order") or sorted({r[group_col] for r in rows})
    groups = OrderedDict((g, []) for g in order if any(r[group_col] == g for r in rows))
    for r in rows:
        if r[group_col] in groups:
            groups[r[group_col]].append(r[outcome])
    groups = OrderedDict((g, v) for g, v in groups.items() if v)

    overall = describe([r[outcome] for r in rows], unit)
    by_group = OrderedDict((g, describe(v, unit)) for g, v in groups.items())

    # outliers flagged within group by the pre-specified rule; never removed here
    n_out = 0
    for g, vals in groups.items():
        n_out += sum(S.outlier_flags(vals, "either", 1.5))
    log.append("outlier screen: IQR(1.5) or MAD(|z|>3.5) within group flagged %d of %d observations "
               "(retained; outlier_policy=%s)" % (n_out, len(rows), plan.get("outlier_policy", "sensitivity")))

    k = len(groups)
    gvals = list(groups.values())

    # assumption: normality per group
    norm = OrderedDict((g, S.normality(v)) for g, v in groups.items())
    norm_overall = S.normality([r[outcome] for r in rows])
    norm_all_ok = all((v.get("normal_at_5pct") is True) for v in norm.values()) if k > 1 else norm_overall.get("normal_at_5pct")
    for g, v in norm.items():
        sf = v.get("shapiro_francia") or {}
        ad = v.get("anderson_darling") or {}
        log.append("normality[%s]: n=%d, Shapiro-Francia p=%s, AD A2*=%s (%s) -> %s" % (
            g, v["n"], S.fmt_p(sf.get("p")), S.fmt(ad.get("A2_star")), ad.get("p_bracket"),
            "consistent with normality" if v.get("normal_at_5pct") else "normality not supported"))

    homog = S.levene_bf(gvals) if k >= 2 else None
    if homog:
        log.append("variance homogeneity: Brown-Forsythe Levene F(%d,%d)=%.3f, p=%s -> %s" % (
            homog["df1"], homog["df2"], homog["F"], S.fmt_p(homog["p"]),
            "variances compatible" if homog["equal_variance_at_5pct"] else "variances differ"))

    min_n = min(len(v) for v in gvals)
    clt_ok = min_n >= 30
    reasons = []

    if k == 2:
        g1, g2 = list(groups)[:2]
        a, b = groups[g1], groups[g2]
        if norm_all_ok and homog and homog["equal_variance_at_5pct"]:
            method = "student_t"
            reasons.append("两组均与正态相容，且 Levene p>=0.05（方差齐）→ 等方差 t 检验")
        elif norm_all_ok:
            method = "welch_t"
            reasons.append("正态性通过但方差不齐（Levene p<0.05）→ Welch t 检验")
        elif clt_ok:
            method = "welch_t"
            reasons.append("正态性未通过，但最小一组 n=%d>=30 → 按中心极限定理仍可用 Welch t 检验" % min_n)
        else:
            method = "mann_whitney"
            reasons.append("正态性未通过且最小一组 n=%d<30 → Mann-Whitney U（秩检验）" % min_n)

        if method == "student_t":
            t = S.ttest_ind(a, b, equal_var=True)
        elif method == "welch_t":
            t = S.ttest_ind(a, b, equal_var=False)
        else:
            t = S.mann_whitney(a, b)

        if method in ("student_t", "welch_t"):
            d = S.cohens_d(a, b)
            eff = {"name": "Cohen's d (Hedges' g corrected)",
                   "value": d["cohens_d"], "hedges_g": d["hedges_g"],
                   "ci_low": d["d_ci_low"], "ci_high": d["d_ci_high"],
                   "ci_method": d["ci_method"],
                   "direction": "positive = %s higher than %s" % (g1, g2),
                   "interpretation_scale": "|d|~0.2 small, 0.5 medium, 0.8 large (Cohen)"}
            ci_label = "95% CI of the mean difference"
        else:
            eff = {"name": "rank-biserial r (= Cliff's delta)",
                   "value": t["rank_biserial_r"], "ci_low": None, "ci_high": None,
                   "ci_method": "bootstrap percentile",
                   "direction": "positive = %s tends higher than %s" % (g1, g2),
                   "interpretation_scale": "|r|~0.1 small, 0.3 medium, 0.5 large"}
            boot = S.bootstrap_ci(
                a, lambda x, y: S.mann_whitney(x, y)["rank_biserial_r"] if len(x) >= 3 and len(y) >= 3 else None,
                n_boot=min(plan.get("n_boot", 2000), 500), seed=plan.get("seed", 20240601), paired=b)
            if boot:
                eff["ci_low"], eff["ci_high"] = boot["ci_low"], boot["ci_high"]
            ci_label = "U and rank-biserial r (no parametric CI for the location shift)"

        result = {"test": t, "effect": eff,
                  "estimate": t.get("mean_diff", t.get("U")),
                  "estimate_label": "mean difference" if method in ("student_t", "welch_t") else "U statistic",
                  "ci_low": t.get("ci_low"), "ci_high": t.get("ci_high"), "ci_label": ci_label}
        if method in ("student_t", "welch_t"):
            reasons.append("效应量与主检验同一对比（均值差），并给出 95% 置信区间")
        method_label = {"student_t": "等方差 t 检验（pooled）", "welch_t": "Welch t 检验",
                        "mann_whitney": "Mann-Whitney U 检验"}[method]

        alts2 = OrderedDict()
        for nm, fn in (("welch_t", lambda: S.ttest_ind(a, b, equal_var=False)),
                       ("student_t", lambda: S.ttest_ind(a, b, equal_var=True)),
                       ("mann_whitney", lambda: S.mann_whitney(a, b))):
            rr = fn()
            if rr:
                alts2[nm] = {"statistic": rr.get("t", rr.get("U")), "df": rr.get("df"), "p": rr.get("p")}
        return {"outcome": outcome, "unit": unit, "k": k, "groups": groups, "overall": overall,
                "by_group": by_group, "normality": norm, "normality_overall": norm_overall,
                "homogeneity": homog, "method": method, "method_label": method_label,
                "reasons": reasons, "result": result,
                "alternatives": alts2, "n_outliers": n_out, "min_group_n": min_n,
                "alpha": alpha, "design": "independent_groups"}

    # k >= 3
    if not norm_all_ok and not clt_ok:
        method = "kruskal"
    elif homog and not homog["equal_variance_at_5pct"]:
        method = "welch_anova"
    elif norm_all_ok or clt_ok:
        method = "anova"
    else:
        method = "kruskal"

    if method == "anova":
        t = S.anova(gvals)
        eff = {"name": "eta squared (eta^2) with omega squared", "value": t["eta2"],
               "omega2": t["omega2"], "epsilon2": t["epsilon2"],
               "ci_low": None, "ci_high": None,
               "ci_method": "bootstrap percentile (within-group resampling, seed fixed)",
               "interpretation_scale": "eta^2 ~0.01 small, 0.06 medium, 0.14 large (Cohen)"}
        boot = S.eta2_ci_bootstrap(gvals, n_boot=min(plan.get("n_boot", 2000), 400), seed=plan.get("seed", 20240601))
        if boot:
            eff["ci_low"], eff["ci_high"] = boot["ci_low"], boot["ci_high"]
        reasons.append("各组与正态相容（或每组 n>=30）且 Levene p>=0.05（方差齐）→ 单因素方差分析")
    elif method == "welch_anova":
        t = S.welch_anova(gvals)
        eff = {"name": "eta squared (eta^2, classic SS decomposition reported with Welch's F)",
               "value": t["eta2_approx"], "omega2": t["omega2_approx"],
               "ci_low": None, "ci_high": None,
               "ci_method": "bootstrap percentile (within-group resampling, seed fixed)",
               "interpretation_scale": "eta^2 ~0.01 small, 0.06 medium, 0.14 large (Cohen)"}
        boot = S.welch_eta2_ci_bootstrap(gvals, n_boot=min(plan.get("n_boot", 2000), 400),
                                         seed=plan.get("seed", 20240601))
        if boot:
            eff["ci_low"], eff["ci_high"] = boot["ci_low"], boot["ci_high"]
        reasons.append("方差不齐（Levene p<0.05）→ Welch 单因素方差分析（不要求方差齐性）；同时给出经典 ANOVA 结果作对照")
    else:
        t = S.kruskal(gvals)
        eff = {"name": "epsilon squared (Kruskal-Wallis)", "value": t["epsilon2"],
               "ci_low": None, "ci_high": None, "ci_method": "not computed (rank-based)",
               "interpretation_scale": "epsilon^2 ~0.01 small, 0.06 medium, 0.14 large",
               "note": "epsilon^2 = H/(N-1) with tie-corrected H"}
        reasons.append("正态性未通过且最小一组 n=%d<30 → Kruskal-Wallis 秩检验" % min_n)

    result = {"test": t, "effect": eff, "alpha": alpha,
              "estimate": t.get("F", t.get("H")),
              "estimate_label": "F statistic" if "F" in t else "H statistic",
              "ci_label": None}

    # every candidate test, for transparency
    alts = OrderedDict()
    for nm, fn in (("anova_classic", lambda: S.anova(gvals)),
                   ("welch_anova", lambda: S.welch_anova(gvals)),
                   ("kruskal_wallis", lambda: S.kruskal(gvals))):
        rr = fn()
        if rr:
            alts[nm] = {"statistic": rr.get("F", rr.get("H")), "df1": rr.get("df1", rr.get("df")),
                        "df2": rr.get("df2"), "p": rr.get("p"),
                        "eta2": rr.get("eta2"), "eta2_approx": rr.get("eta2_approx"),
                        "epsilon2": rr.get("epsilon2")}

    # post-hoc pairwise comparisons with multiplicity correction
    posthoc = None
    if t.get("p") is not None and t["p"] < alpha and k >= 3:
        pairs = []
        names = list(groups)
        for i in range(k):
            for j in range(i + 1, k):
                a, b = groups[names[i]], groups[names[j]]
                if method == "kruskal":
                    pr = S.mann_whitney(a, b)
                    pairs.append({"pair": "%s vs %s" % (names[i], names[j]),
                                  "p": pr["p"] if pr else None,
                                  "stat": pr.get("U") if pr else None,
                                  "effect": pr.get("rank_biserial_r") if pr else None,
                                  "effect_name": "rank-biserial r"})
                else:
                    pr = S.ttest_ind(a, b, equal_var=False)
                    dd = S.cohens_d(a, b)
                    pairs.append({"pair": "%s vs %s" % (names[i], names[j]),
                                  "p": pr["p"] if pr else None,
                                  "stat": pr.get("t") if pr else None,
                                  "diff": pr.get("mean_diff") if pr else None,
                                  "ci_low": pr.get("ci_low") if pr else None,
                                  "ci_high": pr.get("ci_high") if pr else None,
                                  "effect": dd["cohens_d"] if dd else None,
                                  "effect_name": "Cohen's d"})
        valid = [p for p in pairs if p["p"] is not None]
        if valid:
            method_corr = plan.get("correction", "holm")
            if method_corr == "holm":
                adj = S.holm([p["p"] for p in valid], alpha)
            elif method_corr == "bh":
                adj = S.bh([p["p"] for p in valid])
            else:
                adj = [p["p"] for p in valid]
            for p, a_ in zip(valid, adj):
                p["p_adj"] = a_
            posthoc = {"family_size": len(valid), "correction": method_corr, "pairs": valid,
                       "note": "两两比较用 Welch t（Kruskal-Wallis 路径用 Mann-Whitney），并在两两比较族内做多重比较校正。"}

    return {"outcome": outcome, "unit": unit, "k": k, "groups": groups, "overall": overall,
            "by_group": by_group, "normality": norm, "normality_overall": norm_overall,
            "homogeneity": homog, "method": method,
            "method_label": {"anova": "单因素方差分析（ANOVA）", "welch_anova": "Welch 单因素方差分析",
                             "kruskal": "Kruskal-Wallis 秩检验"}[method],
            "reasons": reasons, "result": result,
            "alternatives": alts, "posthoc": posthoc, "n_outliers": n_out,
            "min_group_n": min_n, "alpha": alpha, "design": "independent_groups"}


def analyse_correlation(records, plan, log):
    outcome = plan["outcome"]
    predictor = plan.get("predictor") or (plan.get("predictors") or [None])[0]
    unit_y = (plan.get("units") or {}).get(outcome)
    unit_x = (plan.get("units") or {}).get(predictor)
    rows = [r for r in records if r.get(outcome) is not None and r.get(predictor) is not None]
    x = [r[predictor] for r in rows]
    y = [r[outcome] for r in rows]
    nx, ny = S.normality(x), S.normality(y)
    n = len(x)
    use_pearson = (nx["normal_at_5pct"] is True and ny["normal_at_5pct"] is True) or n >= 30
    log.append("normality: %s normal_at_5%%=%s, %s normal_at_5%%=%s, n=%d" % (
        predictor, nx["normal_at_5pct"], outcome, ny["normal_at_5pct"], n))

    if use_pearson:
        res = S.pearson(x, y)
        eff = {"name": "Pearson r", "value": res["r"], "ci_low": res["ci_low"], "ci_high": res["ci_high"],
               "ci_method": "Fisher z 95% CI", "r2": res["r2"],
               "interpretation_scale": "|r|~0.1 small, 0.3 medium, 0.5 large"}
        method = "pearson"
        reasons = ["两个变量均与正态相容 → Pearson 积矩相关" if n < 30
                   else "n>=30，按中心极限定理用 Pearson 相关（正态性检验结果已在第 4 节列出）"]
    else:
        res = S.spearman(x, y)
        boot = S.bootstrap_ci(x, lambda a, b: S.spearman(a, b)["rho"] if len(set(a)) > 1 and len(set(b)) > 1 else None,
                              n_boot=min(plan.get("n_boot", 2000), 500), seed=plan.get("seed", 20240601), paired=y)
        eff = {"name": "Spearman rho", "value": res["rho"],
               "ci_low": boot["ci_low"] if boot else None,
               "ci_high": boot["ci_high"] if boot else None,
               "ci_method": "bootstrap percentile (seed fixed)" if boot else "not computed",
               "interpretation_scale": "|rho|~0.1 small, 0.3 medium, 0.5 large"}
        method = "spearman"
        reasons = ["至少一个变量偏离正态且 n<30 → Spearman 秩相关"]
    log.append("correlation method: %s" % method)
    return {"outcome": outcome, "predictor": predictor, "units": {"x": unit_x, "y": unit_y},
            "n": n, "method": method,
            "method_label": {"pearson": "Pearson 积矩相关", "spearman": "Spearman 秩相关"}[method],
            "reasons": reasons, "result": res, "effect": eff,
            "normality": {predictor: nx, outcome: ny},
            "descriptives": {predictor: describe(x, unit_x), outcome: describe(y, unit_y)},
            "design": "correlation"}


def analyse_regression(records, plan, log):
    outcome = plan["outcome"]
    predictors = plan.get("predictors") or []
    unit_y = (plan.get("units") or {}).get(outcome)
    rows = [r for r in records if r.get(outcome) is not None and all(r.get(p) is not None for p in predictors)]
    y = [r[outcome] for r in rows]
    X = [[1.0] + [r[p] for p in predictors] for r in rows]
    res = S.ols(X, y)
    if res is None:
        raise ValueError("OLS failed (singular design matrix or too few rows)")
    names = ["(intercept)"] + predictors
    coefs = []
    for i, nm in enumerate(names):
        c = dict(res["coefficients"][i])
        c["term"] = nm
        c["unit"] = unit_y if i == 0 else "%s per %s" % (unit_y, ((plan.get("units") or {}).get(nm) or nm))
        coefs.append(c)
    resid_norm = S.normality(res["residuals"])
    log.append("OLS with %d predictor(s), n=%d; residual normality normal_at_5%%=%s" % (
        len(predictors), res["n"], resid_norm["normal_at_5pct"]))
    collin = None
    if len(predictors) > 1:
        pairs = []
        for i in range(len(predictors)):
            for j in range(i + 1, len(predictors)):
                xi = [r[predictors[i]] for r in rows]
                xj = [r[predictors[j]] for r in rows]
                pr = S.pearson(xi, xj)
                if pr:
                    pairs.append({"pair": "%s ~ %s" % (predictors[i], predictors[j]), "r": pr["r"]})
        collin = {"predictor_correlations": pairs,
                  "note": "|r|>0.7 between predictors means coefficients are hard to interpret separately"}
    return {"outcome": outcome, "predictors": predictors, "n": res["n"], "unit": unit_y,
            "coefficients": coefs, "r2": res["r2"], "adj_r2": res["adj_r2"],
            "F": res["F"], "p_F": res["p_F"], "df_resid": res["df_resid"],
            "residual_normality": resid_norm, "collinearity": collin,
            "descriptives": {outcome: describe(y, unit_y)}, "design": "regression"}


def analyse_categorical(records, plan, log):
    xcol, ycol = plan["categorical_x"], plan["categorical_y"]
    rows = [r for r in records if r.get(xcol) and r.get(ycol)]
    xs = sorted({r[xcol] for r in rows})
    ys = sorted({r[ycol] for r in rows})
    table = [[sum(1 for r in rows if r[xcol] == a and r[ycol] == b) for b in ys] for a in xs]
    res = S.chi_square_independence(table)
    log.append("contingency %dx%d, n=%d, chi2=%s" % (
        len(xs), len(ys), len(rows), ("%.3f" % res["chi2"]) if res else "not computable"))
    return {"x": xcol, "y": ycol, "levels_x": xs, "levels_y": ys, "table": table,
            "n": len(rows), "result": res, "design": "categorical_association",
            "effect": {"name": "Cramer's V", "value": res["cramers_v"] if res else None,
                       "ci_low": None, "ci_high": None, "ci_method": "not computed",
                       "interpretation_scale": "df-dependent; 0.1 small, 0.3 medium, 0.5 large"} if res else None,
            "reasons": ["两个分类变量的关联 → Pearson 卡方检验，并检查期望频数是否满足近似条件"]}


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--table", default=None)
    ap.add_argument("--query", default=None)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    plan = json.load(open(args.plan, encoding="utf-8-sig"))
    header, body, meta = D.load_table(args.input, table=args.table, query=args.query)

    design = plan.get("design", "independent_groups")
    log = ["design: %s" % design, "alpha: %s" % plan.get("alpha", 0.05)]

    records, audit = select_rows(header, body, plan)
    log.append("rows: raw=%d, used=%d, excluded=%d (%s)" % (
        audit["n_rows_raw"], audit["n_rows_used"], audit["n_rows_dropped_total"], dict(audit["excluded"])))

    out = {"status": "success", "question": plan.get("question"), "design": design,
           "alpha": plan.get("alpha", 0.05),
           "data": {"input": os.path.abspath(args.input), "sha256": D.sha256_file(args.input),
                    "source_meta": {k: v for k, v in meta.items() if k != "schema"},
                    "sqlite_schema": meta.get("schema")},
           "audit": audit}

    if design == "independent_groups":
        primary = analyse_groups(records, plan, plan["outcome"], log)
        out["primary"] = primary

        family = plan.get("family_outcomes") or []
        if len(family) > 1:
            rows_fam = []
            for oc in family:
                if oc not in header:
                    rows_fam.append({"outcome": oc, "error": "column not found"})
                    continue
                sub = analyse_groups(records, plan, oc, [])
                t = sub["result"]["test"]
                eff = sub["result"]["effect"]
                rows_fam.append({
                    "outcome": oc, "method": sub["method"], "p": t.get("p"),
                    "statistic": t.get("F", t.get("H", t.get("t"))),
                    "df1": t.get("df1", t.get("df")), "df2": t.get("df2"),
                    "effect_name": eff["name"], "effect": eff["value"],
                    "effect_ci": [eff.get("ci_low"), eff.get("ci_high")],
                    "n": sub["overall"]["n"]})
            valid = [r for r in rows_fam if r.get("p") is not None]
            if valid:
                corr = plan.get("correction", "holm")
                ps = [r["p"] for r in valid]
                adj = S.holm(ps, out["alpha"]) if corr == "holm" else (S.bh(ps) if corr == "bh" else ps)
                for r, a in zip(valid, adj):
                    r["p_adj"] = a
                    r["significant_adj"] = a < out["alpha"]
            out["family"] = {"correction": plan.get("correction", "holm"), "alpha": out["alpha"],
                             "note": "对同一族内列出的指标做多重比较校正：Holm 控制族错误率（FWER），BH 控制错误发现率（FDR）；"
                                     "每个指标保留自己的检验选择",
                             "tests": rows_fam}

        # sensitivity: drop flagged outliers and re-run the primary outcome
        if plan.get("outlier_policy", "sensitivity") in ("sensitivity", "exclude"):
            grp = plan["group"]
            per_group = {}
            for r in records:
                per_group.setdefault(r.get(grp), []).append(r.get(plan["outcome"]))
            flags_by_group = {}
            for g, vals in per_group.items():
                vv = [v for v in vals if v is not None]
                flags_by_group[g] = S.outlier_flags(vv, "either", 1.5)
            rows_clean, dropped, counter = [], 0, {}
            for r in records:
                g = r.get(grp)
                if r.get(plan["outcome"]) is None or g is None:
                    rows_clean.append(r)
                    continue
                k = counter.get(g, 0)
                counter[g] = k + 1
                fl = flags_by_group.get(g, [])
                if k < len(fl) and fl[k]:
                    dropped += 1
                    continue
                rows_clean.append(r)
            if dropped:
                sub = analyse_groups(rows_clean, plan, plan["outcome"], [])
                st = sub["result"]["test"]
                out["sensitivity"] = {
                    "policy": plan.get("outlier_policy", "sensitivity"),
                    "n_outliers_removed": dropped,
                    "method": sub["method"],
                    "p": st.get("p"),
                    "statistic": st.get("F", st.get("t", st.get("H"))),
                    "effect": sub["result"]["effect"]["value"],
                    "effect_name": sub["result"]["effect"]["name"],
                    "conclusion_changed": (st.get("p") is not None
                                           and primary["result"]["test"].get("p") is not None
                                           and (st["p"] < out["alpha"]) != (primary["result"]["test"]["p"] < out["alpha"]))}
            else:
                out["sensitivity"] = {"policy": plan.get("outlier_policy", "sensitivity"),
                                      "n_outliers_removed": 0,
                                      "note": "no observation was flagged by the pre-specified outlier rule"}

    elif design == "correlation":
        out["primary"] = analyse_correlation(records, plan, log)

    elif design == "correlation_matrix":
        pairs = []
        oc = plan["outcome"]
        for p in plan.get("predictors", []):
            sub = analyse_correlation(records, dict(plan, predictor=p), [])
            pairs.append({"predictor": p, "method": sub["method"],
                          "r": sub["effect"]["value"], "p": sub["result"]["p"],
                          "ci_low": sub["effect"]["ci_low"], "ci_high": sub["effect"]["ci_high"],
                          "n": sub["n"]})
        valid = [p for p in pairs if p["p"] is not None]
        if valid:
            corr = plan.get("correction", "holm")
            ps = [p["p"] for p in valid]
            adj = S.holm(ps) if corr == "holm" else (S.bh(ps) if corr == "bh" else ps)
            for p, a in zip(valid, adj):
                p["p_adj"] = a
        out["primary"] = {"outcome": oc, "design": "correlation_matrix", "pairs": pairs,
                          "correction": plan.get("correction", "holm")}

    elif design == "regression":
        out["primary"] = analyse_regression(records, plan, log)

    elif design == "categorical_association":
        out["primary"] = analyse_categorical(records, plan, log)

    elif design == "descriptive":
        oc = plan.get("outcome")
        vals = [r[oc] for r in records if r.get(oc) is not None] if oc else []
        byg = None
        if plan.get("group"):
            byg = {g: describe([r[oc] for r in records if r.get(plan["group"]) == g and r.get(oc) is not None],
                               (plan.get("units") or {}).get(oc))
                   for g in sorted({r.get(plan["group"]) for r in records})}
        out["primary"] = {"design": "descriptive", "outcome": oc,
                          "descriptives": describe(vals, (plan.get("units") or {}).get(oc)),
                          "by_group": byg}
    else:
        raise SystemExit("unsupported design: %s" % design)

    try:
        import matplotlib as _mpl
        mpl_version = _mpl.__version__
    except Exception:  # noqa: BLE001
        mpl_version = None

    out["reproducibility"] = {
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "seed": plan.get("seed", 20240601),
        "n_boot": plan.get("n_boot", 2000),
        "library": "statlib.py (pure standard library; no scipy/numpy dependency)",
        "matplotlib": mpl_version,
        "alpha": out["alpha"],
        "rounding": {"reported": "3 decimals (p: 4 decimals or scientific)", "internal": "full double precision"},
    }
    out["decision_log"] = log

    with open(os.path.join(args.outdir, "results.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, default=str)
    with open(os.path.join(args.outdir, "analysis_log.md"), "w", encoding="utf-8") as f:
        f.write("# Analysis log\n\n")
        for line in log:
            f.write("- %s\n" % line)
    print("analysis done: design=%s used=%d/%d" % (design, audit["n_rows_used"], audit["n_rows_raw"]),
          file=sys.stderr)


if __name__ == "__main__":
    main()
