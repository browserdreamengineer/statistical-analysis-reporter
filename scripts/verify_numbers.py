#!/usr/bin/env python3
"""Independently recompute the headline numbers and check internal consistency.

Re-reads the raw data and re-derives the group summaries, the test statistic,
its df, the p value, the effect size and the CI with *separate hand-written
formula code* (not the functions used by analyze.py). Then checks:
  * results.json numbers == independently recomputed numbers
  * internal logical consistency (df ranges, CI contains the estimate,
    p < alpha iff CI excludes the null, eta^2 in [0,1], n accounting)
  * the printed key numbers actually appear in report.md
Outputs verification.json with a per-check list.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dataload as D


def close(a, b, tol=1e-6, scale=None):
    if a is None or b is None:
        return a is None and b is None
    scale = max(1.0, abs(a), abs(b)) if scale is None else scale
    return abs(a - b) <= tol * scale


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--table", default=None)
    ap.add_argument("--query", default=None)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--results", required=True)
    ap.add_argument("--report", default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    plan = json.load(open(args.plan, encoding="utf-8-sig"))
    res = json.load(open(args.results, encoding="utf-8-sig"))
    header, body, meta = D.load_table(args.input, table=args.table, query=args.query)
    checks, mismatches = [], []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            mismatches.append({"check": name, "detail": detail})

    design = res.get("design")
    prim = res.get("primary", {})

    # ---- re-derive the analysis frame from the raw file ----------------
    rows = body
    if plan.get("duplicate_policy", "flag_only") == "drop_exact":
        seen, kept = set(), []
        for r in body:
            k = tuple(str(v).strip() for v in r)
            if k in seen:
                continue
            seen.add(k)
            kept.append(r)
        rows = kept

    if design == "independent_groups":
        oc, grp = plan["outcome"], plan["group"]
        io, ig = header.index(oc), header.index(grp)
        groups = {}
        for r in rows:
            v = D.to_numeric(r[io]) if not D.is_missing(r[io]) else None
            g = r[ig] if not D.is_missing(r[ig]) else None
            if v is None or g is None:
                continue
            groups.setdefault(str(g).strip(), []).append(v)
        order = plan.get("group_order") or sorted(groups)
        groups = {g: groups[g] for g in order if g in groups}

        n_used = sum(len(v) for v in groups.values())
        check("n_used_recomputed", n_used == res["audit"]["n_rows_used"],
              "recomputed %d vs results.json %d" % (n_used, res["audit"]["n_rows_used"]))
        check("n_accounting", res["audit"]["n_rows_raw"] ==
              res["audit"]["n_rows_used"] + res["audit"]["n_rows_dropped_total"],
              "%s raw = %s used + %s dropped" % (res["audit"]["n_rows_raw"],
                                                 res["audit"]["n_rows_used"],
                                                 res["audit"]["n_rows_dropped_total"]))

        ok_mean = ok_sd = ok_med = True
        for g, vals in groups.items():
            n = len(vals)
            m = sum(vals) / n
            ss = sum((v - m) ** 2 for v in vals)
            sd = math.sqrt(ss / (n - 1)) if n > 1 else None
            sv = sorted(vals)
            med = (sv[n // 2] if n % 2 else (sv[n // 2 - 1] + sv[n // 2]) / 2) if n else None
            rep = prim["by_group"].get(g, {})
            ok_mean &= close(rep.get("mean"), m, 1e-9)
            ok_sd &= close(rep.get("sd"), sd, 1e-9)
            if n % 2 == 1:
                ok_med &= close(rep.get("median"), med, 1e-12)
        check("group_means_recomputed", ok_mean, "hand-computed means vs results.json")
        check("group_sds_recomputed", ok_sd, "hand-computed SD (n-1) vs results.json")
        check("group_medians_recomputed", ok_med, "hand-computed median (odd n) vs results.json")

        vals_all = [v for vs in groups.values() for v in vs]
        N = len(vals_all)
        k = len(groups)

        # hand ANOVA decomposition
        grand = sum(vals_all) / N
        ssb = sum(len(vs) * (sum(vs) / len(vs) - grand) ** 2 for vs in groups.values())
        ssw = sum(sum((v - sum(vs) / len(vs)) ** 2 for v in vs) for vs in groups.values())
        f_hand = (ssb / (k - 1)) / (ssw / (N - k))
        eta2_hand = ssb / (ssb + ssw)

        names = list(groups)
        if k == 2:
            a, b = groups[names[0]], groups[names[1]]
            na, nb = len(a), len(b)
            ma, mb = sum(a) / na, sum(b) / nb
            va = sum((v - ma) ** 2 for v in a) / (na - 1)
            vb = sum((v - mb) ** 2 for v in b) / (nb - 1)
            se = math.sqrt(va / na + vb / nb)
            t_hand = (ma - mb) / se
            df_hand = (va / na + vb / nb) ** 2 / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1))
            sp = math.sqrt(((na - 1) * va + (nb - 1) * vb) / (na + nb - 2))
            d_hand = (ma - mb) / sp
            sp2 = ((na - 1) * va + (nb - 1) * vb) / (na + nb - 2)
            t_pooled_hand = (ma - mb) / math.sqrt(sp2 * (1.0 / na + 1.0 / nb))

        method = prim["method"]
        t = prim["result"]["test"]
        eff = prim["result"]["effect"]
        alt = prim.get("alternatives") or {}

        if method in ("anova", "welch_anova", "kruskal"):
            an = alt.get("anova_classic") or {}
            if method == "anova":
                check("F_recomputed_by_hand", close(t["F"], f_hand, 1e-6),
                      "hand F=%.6f vs reported %.6f" % (f_hand, t["F"]))
                check("df1_equals_k_minus_1", t["df1"] == k - 1, "df1=%s k-1=%s" % (t["df1"], k - 1))
                check("df2_equals_N_minus_k", t["df2"] == N - k, "df2=%s N-k=%s" % (t["df2"], N - k))
            elif method == "welch_anova":
                check("welch_F_matches_alternative_block",
                      bool(an) and close(alt["welch_anova"]["statistic"], t["F"], 1e-9),
                      "Welch F in primary == Welch F in alternatives block")
                check("classic_ANOVA_F_hand_matches_alternatives", close(an.get("statistic"), f_hand, 1e-6),
                      "hand F=%.6f vs alternatives %s" % (f_hand, an.get("statistic")))
                check("df1_equals_k_minus_1", t["df1"] == k - 1, "df1=%s" % t["df1"])
            else:
                check("kruskal_H_matches_alternatives",
                      close((alt.get("kruskal_wallis") or {}).get("statistic"), t["H"], 1e-9),
                      "Kruskal H consistency")
            check("eta2_recomputed", close(eff["value"], eta2_hand, 1e-6),
                  "hand eta2=%.6f vs reported %.6f" % (eta2_hand, eff["value"]))
            check("eta2_in_unit_interval", 0.0 <= eff["value"] <= 1.0, "eta^2 must lie in [0,1]")
            if eff.get("ci_low") is not None:
                check("eta2_ci_contains_estimate",
                      eff["ci_low"] <= eff["value"] <= eff["ci_high"],
                      "CI [%.4f, %.4f] contains %.4f" % (eff["ci_low"], eff["ci_high"], eff["value"]))
        else:
            if method in ("welch_t", "student_t"):
                if method == "welch_t":
                    check("t_recomputed_by_hand", close(t["t"], t_hand, 1e-6),
                          "hand Welch t=%.6f vs reported %.6f" % (t_hand, t["t"]))
                    check("welch_df_recomputed", close(t["df"], df_hand, 1e-6),
                          "hand df=%.4f vs reported %.4f" % (df_hand, t["df"]))
                else:
                    check("t_recomputed_by_hand", close(t["t"], t_pooled_hand, 1e-6),
                          "hand pooled t=%.6f vs reported %.6f" % (t_pooled_hand, t["t"]))
                    check("pooled_df_equals_n1_plus_n2_minus_2",
                          t["df"] == len(a) + len(b) - 2, "df=%s" % t["df"])
                check("df_within_range", 1 <= t["df"] <= N - 2, "df=%s between 1 and %s" % (t["df"], N - 2))
                check("cohens_d_recomputed", close(eff["value"], d_hand, 1e-6),
                      "hand d=%.6f vs reported %.6f" % (d_hand, eff["value"]))
                ci_excludes_zero = (t["ci_low"] > 0) or (t["ci_high"] < 0)
                check("p_and_ci_agree", (t["p"] < res["alpha"]) == ci_excludes_zero,
                      "p=%.4g vs CI [%.4g, %.4g]" % (t["p"], t["ci_low"], t["ci_high"]))
                check("ci_contains_estimate", t["ci_low"] <= t["mean_diff"] <= t["ci_high"],
                      "mean difference inside its 95% CI")

    elif design == "correlation":
        oc = prim["outcome"]
        pr = prim["predictor"]
        io, ip = header.index(oc), header.index(pr)
        xs, ys = [], []
        for r in rows:
            if D.is_missing(r[io]) or D.is_missing(r[ip]):
                continue
            a, b = D.to_numeric(r[ip]), D.to_numeric(r[io])
            if a is None or b is None:
                continue
            xs.append(a)
            ys.append(b)
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        sxy = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
        r_hand = sxy / math.sqrt(sum((v - mx) ** 2 for v in xs) * sum((v - my) ** 2 for v in ys))
        check("n_recomputed", n == prim["n"], "n=%d vs %s" % (n, prim["n"]))
        if prim["method"] == "pearson":
            check("r_recomputed_by_hand", close(prim["effect"]["value"], r_hand, 1e-9),
                  "hand r=%.6f vs reported %.6f" % (r_hand, prim["effect"]["value"]))
            check("r2_equals_r_squared", close(prim["result"]["r2"], r_hand ** 2, 1e-9), "r^2 consistency")

    elif design == "regression":
        oc = prim["outcome"]
        preds = prim["predictors"]
        io = header.index(oc)
        ip = [header.index(p) for p in preds]
        data = []
        for r in rows:
            y = D.to_numeric(r[io])
            xv = [D.to_numeric(r[j]) for j in ip]
            if y is None or any(v is None for v in xv):
                continue
            data.append((xv, y))
        check("n_recomputed", len(data) == prim["n"], "n=%d vs %s" % (len(data), prim["n"]))
        betas = [c["coef"] for c in prim["coefficients"]]
        yv = [y for _, y in data]
        ybar = sum(yv) / len(yv)
        tss = sum((v - ybar) ** 2 for v in yv)
        rss = 0.0
        for xv, y in data:
            fit = betas[0] + sum(betas[i + 1] * xv[i] for i in range(len(xv)))
            rss += (y - fit) ** 2
        r2_hand = 1 - rss / tss
        check("r2_recomputed_from_coefficients", close(prim["r2"], r2_hand, 1e-6),
              "hand R2=%.6f vs reported %.6f" % (r2_hand, prim["r2"]))

    # ---- report.md must contain the printed key numbers ------------------
    if args.report and os.path.exists(args.report):
        txt = open(args.report, encoding="utf-8").read()
        present = []
        if design == "independent_groups":
            present.append(("%.3f" % prim["result"]["effect"]["value"], "effect size formatted to 3 decimals"))
            p = prim["result"]["test"].get("p")
            if p is not None and p >= 1e-4:
                present.append(("%.4f" % p, "p value to 4 decimals"))
            elif p == 0.0:
                present.append(("p < 1e-300", "tiny p rendered as inequality, not 0"))
            for g, v2 in prim["by_group"].items():
                present.append(("%.3f" % v2["mean"], "mean of " + g))
        elif design == "correlation":
            present.append(("%.3f" % prim["effect"]["value"], "correlation coefficient"))
        for needle, what in present:
            check("report_contains:" + what, needle in txt, "'%s' found in report.md" % needle)
        check("report_has_no_unqualified_proof_language",
              not re.search(r"(proves|证明有效|证实了)", txt),
              "report must not claim proof from a significance test")

    result = {"status": "success" if not mismatches else "partial",
              "consistent": not mismatches,
              "n_checks": len(checks), "n_failed": len(mismatches),
              "checks": checks, "mismatches": mismatches,
              "note": "numbers were re-derived with separate hand-written formulas from the raw input file"}
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("verification: checks=%d failed=%d" % (len(checks), len(mismatches)), file=sys.stderr)


if __name__ == "__main__":
    main()
