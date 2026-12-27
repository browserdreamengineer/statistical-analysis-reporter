#!/usr/bin/env python3
"""statlib.py — pure standard-library statistics core.

Everything numeric is computed here with ``math`` only, so results do not
depend on whether numpy/scipy are installed in the runtime image.

Provided
  distributions : normal cdf/sf/ppf, t cdf/ppf, F cdf, chi-square cdf,
                  regularized incomplete beta and gamma
  descriptives  : mean/sd/quantiles/skew/kurtosis/MAD/IQR/outlier counts
  tests         : Welch & pooled t, paired t, Mann-Whitney U, Wilcoxon
                  signed-rank, one-way ANOVA, Kruskal-Wallis, chi-square
                  independence, Levene (Brown-Forsythe), normality
                  (Shapiro-Francia + Anderson-Darling), Pearson, Spearman
  effect sizes  : Cohen's d, Hedges' g, eta^2, omega^2, epsilon^2,
                  rank-biserial r, Cliff's delta, Cramer's V, r / rho, R^2
  intervals     : delta-method / Fisher-z / Wilson / bootstrap percentile
  models        : OLS (simple or multiple) with SE, t, p, CI, R^2, F

Every function returns plain Python floats/dicts; odd inputs return
``None`` rather than raising, so the pipeline can report "cannot compute".
"""
from __future__ import annotations

import math
import random

from math import erfc, erf, exp, fabs, floor, lgamma, log, pi, sqrt

Z_975 = 1.959963984540054


# --------------------------------------------------------------------------- #
# distributions
# --------------------------------------------------------------------------- #
def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + erf(x / sqrt(2.0)))


def norm_sf(x: float) -> float:
    return 0.5 * erfc(x / sqrt(2.0))


def norm_ppf(p: float) -> float:
    """Acklam's inverse normal CDF (absolute error < 1.2e-9)."""
    if p <= 0.0:
        return float("-inf")
    if p >= 1.0:
        return float("inf")
    a = [-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00]
    b = [-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00,
         3.754408661907416e00]
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = sqrt(-2 * log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > phigh:
        q = sqrt(-2 * log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def _betacf(a: float, b: float, x: float) -> float:
    MAXIT, EPS, FPMIN = 300, 3e-15, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if fabs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if fabs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if fabs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if fabs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if fabs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if fabs(delta - 1.0) < EPS:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta I_x(a,b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbt = lgamma(a + b) - lgamma(a) - lgamma(b) + a * log(x) + b * log(1.0 - x)
    bt = exp(lbt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _gser(a: float, x: float) -> float:
    ap, s, d = a, 1.0 / a, 1.0 / a
    for _ in range(1, 1000):
        ap += 1.0
        d *= x / ap
        s += d
        if fabs(d) < fabs(s) * 1e-16:
            break
    return s * exp(-x + a * log(x) - lgamma(a))


def _gcf(a: float, x: float) -> float:
    FPMIN = 1e-300
    b = x + 1.0 - a
    c = 1.0 / FPMIN
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if fabs(d) < FPMIN:
            d = FPMIN
        c = b + an / c
        if fabs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if fabs(de - 1.0) < 1e-16:
            break
    return exp(-x + a * log(x) - lgamma(a)) * h


def gammainc_lower(a: float, x: float) -> float:
    """Regularized lower incomplete gamma P(a,x)."""
    if x <= 0.0:
        return 0.0
    if x < a + 1.0:
        return _gser(a, x)
    return 1.0 - _gcf(a, x)


def t_cdf(t: float, df: float) -> float:
    if df <= 0:
        return float("nan")
    x = df / (df + t * t)
    p = 0.5 * betainc(df / 2.0, 0.5, x)
    return 1.0 - p if t > 0 else p


def t_sf(t: float, df: float) -> float:
    return 1.0 - t_cdf(t, df)


def t_ppf(p: float, df: float) -> float:
    """Quantile of Student t by bisection (stable, no derivative needed)."""
    if p <= 0.0:
        return float("-inf")
    if p >= 1.0:
        return float("inf")
    lo, hi = -1e4, 1e4
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-12:
            break
    return 0.5 * (lo + hi)


def f_cdf(f: float, d1: float, d2: float) -> float:
    if f <= 0:
        return 0.0
    x = d1 * f / (d1 * f + d2)
    return betainc(d1 / 2.0, d2 / 2.0, x)


def f_sf(f: float, d1: float, d2: float) -> float:
    return 1.0 - f_cdf(f, d1, d2)


def chi2_cdf(x: float, df: float) -> float:
    if x <= 0:
        return 0.0
    return gammainc_lower(df / 2.0, x / 2.0)


def chi2_sf(x: float, df: float) -> float:
    return 1.0 - chi2_cdf(x, df)


# --------------------------------------------------------------------------- #
# descriptives
# --------------------------------------------------------------------------- #
def mean(x):
    return sum(x) / len(x) if x else None


def variance(x, ddof=1):
    n = len(x)
    if n - ddof <= 0:
        return None
    m = sum(x) / n
    return sum((v - m) ** 2 for v in x) / (n - ddof)


def sd(x, ddof=1):
    v = variance(x, ddof=ddof)
    return sqrt(v) if v is not None else None


def quantile(x, p):
    """R type-7 (numpy default) linear interpolation quantile."""
    xs = sorted(x)
    n = len(xs)
    if n == 0:
        return None
    if n == 1:
        return xs[0]
    h = (n - 1) * p
    lo = int(floor(h))
    hi = min(lo + 1, n - 1)
    frac = h - lo
    return xs[lo] * (1 - frac) + xs[hi] * frac


def skewness(x):
    n = len(x)
    if n < 3:
        return None
    m = sum(x) / n
    m2 = sum((v - m) ** 2 for v in x) / n
    if m2 == 0:
        return None
    m3 = sum((v - m) ** 3 for v in x) / n
    g1 = m3 / m2 ** 1.5
    return sqrt(n * (n - 1)) / (n - 2) * g1          # bias-adjusted (Fisher-Pearson G1)


def kurtosis_excess(x):
    n = len(x)
    if n < 4:
        return None
    m = sum(x) / n
    s2 = sum((v - m) ** 2 for v in x) / (n - 1)
    if s2 == 0:
        return None
    s = sqrt(s2)
    t = sum(((v - m) / s) ** 4 for v in x)
    return (n * (n + 1) / ((n - 1) * (n - 2) * (n - 3)) * t
            - 3 * (n - 1) ** 2 / ((n - 2) * (n - 3)))


def median(x):
    return quantile(x, 0.5)


def iqr(x):
    if len(x) < 4:
        return None
    return quantile(x, 0.75) - quantile(x, 0.25)


def mad(x):
    if not x:
        return None
    m = median(x)
    return median([fabs(v - m) for v in x])


def outlier_flags(x, method="iqr", k=1.5, z_cut=3.5):
    """Return list of booleans marking outliers. method: 'iqr' | 'mad' | either."""
    n = len(x)
    flags = [False] * n
    if n < 4:
        return flags
    if method in ("iqr", "either"):
        q1, q3 = quantile(x, 0.25), quantile(x, 0.75)
        span = q3 - q1
        lo, hi = q1 - k * span, q3 + k * span
        for i, v in enumerate(x):
            if v < lo or v > hi:
                flags[i] = True
    if method in ("mad", "either"):
        m = median(x)
        md = mad(x) or 0.0
        if md > 0:
            for i, v in enumerate(x):
                if fabs(0.6745 * (v - m) / md) > z_cut:
                    flags[i] = True
    return flags


# --------------------------------------------------------------------------- #
# normality
# --------------------------------------------------------------------------- #
def shapiro_francia(x):
    """Shapiro-Francia W' with Royston (1993) log-normal p approximation."""
    n = len(x)
    if n < 5:
        return None
    xs = sorted(x)
    m = [norm_ppf((i - 0.375) / (n + 0.25)) for i in range(1, n + 1)]
    m2 = sum(v * v for v in m)
    xbar = sum(xs) / n
    sxx = sum((v - xbar) ** 2 for v in xs)
    if sxx <= 0 or m2 <= 0:
        return None
    w = (sum(mi * xi for mi, xi in zip(m, xs)) ** 2) / (m2 * sxx)
    w = min(max(w, 1e-12), 1.0)
    L = log(n)
    mu = 0.0038915 * L ** 3 - 0.083751 * L ** 2 - 0.31082 * L - 1.5861
    sigma = exp(-0.4803 - 0.082676 * L + 0.0030302 * L ** 2)
    y = log(max(1e-300, 1.0 - w))
    z = (y - mu) / sigma
    return {"W": w, "z": z, "p": norm_sf(z),
            "method": "Shapiro-Francia (Royston 1993 p approximation)"}


def anderson_darling_normal(x):
    """Anderson-Darling A^2 for normality with estimated mean/sd (Stephens)."""
    n = len(x)
    if n < 8:
        return None
    xs = sorted(x)
    m = sum(xs) / n
    s = sd(xs)
    if not s:
        return None
    a2 = 0.0
    for i, v in enumerate(xs, 1):
        z1 = (v - m) / s
        z2 = (xs[n - i] - m) / s
        f1 = norm_cdf(z1)
        f2 = norm_cdf(z2)
        f1 = min(max(f1, 1e-300), 1 - 1e-16)
        f2 = min(max(f2, 1e-300), 1 - 1e-16)
        a2 += (2 * i - 1) * (log(f1) + log(1 - f2))
    a2 = -n - a2 / n
    a2s = a2 * (1 + 0.75 / n + 2.25 / n ** 2)
    # critical values (both parameters estimated): 15/10/5/2.5/1 %
    crit = [(0.576, 0.15), (0.656, 0.10), (0.787, 0.05), (1.092, 0.025), (1.341, 0.01)]
    p_bracket = "p >= 0.15"
    for c, pv in crit:
        if a2s >= c:
            p_bracket = f"p < {pv}"
        else:
            break
    return {"A2": a2, "A2_star": a2s, "p_bracket": p_bracket,
            "reject_normality_5pct": a2s >= 0.787, "method": "Anderson-Darling (Stephens)"}


def normality(x):
    """Combined normality verdict: Shapiro-Francia p>=0.05 AND AD not rejecting."""
    out = {"n": len(x)}
    sf = shapiro_francia(x)
    ad = anderson_darling_normal(x)
    out["shapiro_francia"] = sf
    out["anderson_darling"] = ad
    if sf is None and ad is None:
        out["normal_at_5pct"] = None
        out["verdict"] = "insufficient n for a normality test"
        return out
    ok_sf = (sf is None) or (sf["p"] >= 0.05)
    ok_ad = (ad is None) or (not ad["reject_normality_5pct"])
    out["normal_at_5pct"] = bool(ok_sf and ok_ad)
    out["verdict"] = ("consistent with normality at alpha=0.05" if out["normal_at_5pct"]
                      else "normality rejected or borderline at alpha=0.05")
    return out


# --------------------------------------------------------------------------- #
# variance homogeneity
# --------------------------------------------------------------------------- #
def levene_bf(groups):
    """Brown-Forsythe (median-centred) Levene test: ANOVA on |x - median|."""
    gs = [g for g in groups if len(g) >= 2]
    k = len(gs)
    if k < 2:
        return None
    zs = [[fabs(v - median(g)) for v in g] for g in gs]
    res = anova(zs)
    if res is None:
        return None
    return {"F": res["F"], "df1": res["df1"], "df2": res["df2"], "p": res["p"],
            "method": "Brown-Forsythe (median-centred) Levene",
            "equal_variance_at_5pct": res["p"] >= 0.05}


# --------------------------------------------------------------------------- #
# tests: means
# --------------------------------------------------------------------------- #
def ttest_ind(a, b, equal_var=False):
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return None
    m1, m2 = mean(a), mean(b)
    v1, v2 = variance(a), variance(b)
    if v1 is None or v2 is None:
        return None
    diff = m1 - m2
    if equal_var:
        sp2 = ((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2)
        se = sqrt(sp2 * (1 / n1 + 1 / n2))
        df = n1 + n2 - 2
    else:
        se = sqrt(v1 / n1 + v2 / n2)
        df = (v1 / n1 + v2 / n2) ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
    if se == 0:
        return {"t": None, "df": df, "p": None, "mean_diff": diff, "se": 0.0,
                "note": "zero standard error (both groups have zero variance)"}
    t = diff / se
    p = 2 * t_sf(fabs(t), df)
    tcrit = t_ppf(0.975, df)
    return {"t": t, "df": df, "p": p, "mean_diff": diff, "se": se,
            "ci_low": diff - tcrit * se, "ci_high": diff + tcrit * se,
            "n1": n1, "n2": n2, "mean1": m1, "mean2": m2,
            "method": "Welch two-sample t-test" if not equal_var else "pooled-variance two-sample t-test"}


def ttest_paired(a, b):
    n = min(len(a), len(b))
    if n < 2:
        return None
    d = [a[i] - b[i] for i in range(n)]
    md, sdd = mean(d), sd(d)
    if sdd == 0:
        return {"t": None, "df": n - 1, "p": None, "mean_diff": md, "se": 0.0,
                "note": "zero SD of paired differences"}
    se = sdd / sqrt(n)
    t = md / se
    p = 2 * t_sf(fabs(t), n - 1)
    tc = t_ppf(0.975, n - 1)
    return {"t": t, "df": n - 1, "p": p, "mean_diff": md, "se": se,
            "ci_low": md - tc * se, "ci_high": md + tc * se, "n": n, "sd_diff": sdd,
            "method": "paired two-sample t-test"}


def wilcoxon_signed_rank(a, b):
    """Normal approximation with tie correction and continuity correction."""
    n = min(len(a), len(b))
    d = [a[i] - b[i] for i in range(n)]
    d = [v for v in d if v != 0]
    m = len(d)
    if m < 6:
        return None
    absd = [fabs(v) for v in d]
    ranks = _rankdata(absd)
    w_plus = sum(r for r, v in zip(ranks, d) if v > 0)
    mu = m * (m + 1) / 4
    tie_term = _tie_sum(absd)
    var = m * (m + 1) * (2 * m + 1) / 24 - tie_term / 48
    if var <= 0:
        return None
    z = (w_plus - mu - 0.5) / sqrt(var)
    p = 2 * norm_sf(fabs(z))
    return {"W_plus": w_plus, "z": z, "p": p, "n_nonzero": m,
            "method": "Wilcoxon signed-rank (normal approximation, tie & continuity corrected)"}


def mann_whitney(a, b):
    n1, n2 = len(a), len(b)
    if n1 < 3 or n2 < 3:
        return None
    allv = list(a) + list(b)
    ranks = _rankdata(allv)
    r1 = sum(ranks[:n1])
    u1 = r1 - n1 * (n1 + 1) / 2
    u2 = n1 * n2 - u1
    mu = n1 * n2 / 2
    n = n1 + n2
    tie = _tie_sum(allv)
    var = n1 * n2 / 12 * ((n + 1) - tie / (n * (n - 1)))
    if var <= 0:
        return None
    z = (u1 - mu - 0.5 * (1 if u1 > mu else -1)) / sqrt(var)
    p = 2 * norm_sf(fabs(z))
    rbc = 2 * u1 / (n1 * n2) - 1          # rank-biserial correlation
    return {"U1": u1, "U2": u2, "U": min(u1, u2), "z": z, "p": p,
            "rank_biserial_r": rbc, "cliffs_delta": rbc,
            "n1": n1, "n2": n2,
            "method": "Mann-Whitney U (normal approximation, tie & continuity corrected)"}


def anova(groups):
    gs = [g for g in groups if len(g) >= 1]
    k = len(gs)
    n = sum(len(g) for g in gs)
    if k < 2 or n <= k:
        return None
    grand = sum(sum(g) for g in gs) / n
    ssb = sum(len(g) * (mean(g) - grand) ** 2 for g in gs)
    ssw = sum(sum((v - mean(g)) ** 2 for v in g) for g in gs)
    sst = ssb + ssw
    df1, df2 = k - 1, n - k
    msb, msw = ssb / df1, (ssw / df2 if df2 else None)
    if not msw:
        return None
    f = msb / msw
    p = f_sf(f, df1, df2)
    eta2 = ssb / sst if sst else None
    omega2 = (ssb - df1 * msw) / (sst + msw) if sst else None
    eps2 = (ssb - df1 * msw) / sst if sst else None
    return {"F": f, "df1": df1, "df2": df2, "p": p, "SSB": ssb, "SSW": ssw, "SST": sst,
            "MSB": msb, "MSW": msw, "eta2": eta2, "omega2": omega2, "epsilon2": eps2,
            "k": k, "n": n, "method": "one-way ANOVA (independent groups)"}


def kruskal(groups):
    gs = [g for g in groups if len(g) >= 1]
    k = len(gs)
    n = sum(len(g) for g in gs)
    if k < 2 or n <= k:
        return None
    allv = [v for g in gs for v in g]
    ranks = _rankdata(allv)
    idx, ss, pos = 0, 0.0, 0
    for g in gs:
        ni = len(g)
        rsum = sum(ranks[pos:pos + ni])
        ss += rsum ** 2 / ni
        pos += ni
    h = 12.0 / (n * (n + 1)) * ss - 3 * (n + 1)
    tie = _tie_sum(allv)
    corr = 1 - tie / (n ** 3 - n)
    if corr > 0:
        h /= corr
    df = k - 1
    p = chi2_sf(h, df)
    return {"H": h, "df": df, "p": p, "n": n, "k": k,
            "epsilon2": h / (n - 1) if n > 1 else None,
            "method": "Kruskal-Wallis (chi-square approximation, tie corrected)"}


def welch_anova(groups):
    """Welch's one-way ANOVA for unequal variances."""
    gs = [g for g in groups if len(g) >= 2]
    k = len(gs)
    if k < 2:
        return None
    ns = [len(g) for g in gs]
    vs = [variance(g) for g in gs]
    if any(v is None or v == 0 for v in vs):
        return None
    w = [ns[i] / vs[i] for i in range(k)]
    W = sum(w)
    xw = sum(w[i] * mean(gs[i]) for i in range(k)) / W
    a = sum(w[i] * (mean(gs[i]) - xw) ** 2 for i in range(k)) / (k - 1)
    lam = sum((1 - w[i] / W) ** 2 / (ns[i] - 1) for i in range(k))
    b = 1 + 2 * (k - 2) / (k * k - 1) * lam
    f = a / b
    df1 = k - 1
    df2 = (k * k - 1) / (3 * lam) if lam > 0 else None
    if not df2:
        return None
    p = f_sf(f, df1, df2)
    classic = anova(gs)
    return {"F": f, "df1": df1, "df2": df2, "p": p,
            "eta2_approx": classic["eta2"] if classic else None,
            "omega2_approx": classic["omega2"] if classic else None,
            "n": sum(ns), "k": k,
            "method": "Welch one-way ANOVA (unequal variances)"}


# --------------------------------------------------------------------------- #
# tests: categorical / correlation
# --------------------------------------------------------------------------- #
def chi_square_independence(table):
    """table: list of rows (counts). Returns chi2, df, p, expected, Cramer's V."""
    rows = len(table)
    cols = len(table[0]) if rows else 0
    n = sum(sum(r) for r in table)
    if rows < 2 or cols < 2 or n == 0:
        return None
    row_tot = [sum(r) for r in table]
    col_tot = [sum(table[i][j] for i in range(rows)) for j in range(cols)]
    chi2 = 0.0
    exp_min = float("inf")
    n_small = 0
    for i in range(rows):
        for j in range(cols):
            e = row_tot[i] * col_tot[j] / n
            exp_min = min(exp_min, e)
            if e < 5:
                n_small += 1
            if e > 0:
                chi2 += (table[i][j] - e) ** 2 / e
    df = (rows - 1) * (cols - 1)
    p = chi2_sf(chi2, df)
    v = sqrt(chi2 / (n * (min(rows, cols) - 1)))
    return {"chi2": chi2, "df": df, "p": p, "n": n, "cramers_v": v,
            "min_expected": exp_min, "cells_expected_lt5": n_small,
            "rows": rows, "cols": cols,
            "method": "Pearson chi-square test of independence"}


def pearson(x, y):
    n = min(len(x), len(y))
    xs, ys = x[:n], y[:n]
    if n < 3:
        return None
    mx, my = mean(xs), mean(ys)
    sxx = sum((v - mx) ** 2 for v in xs)
    syy = sum((v - my) ** 2 for v in ys)
    if sxx <= 0 or syy <= 0:
        return None
    sxy = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    r = sxy / sqrt(sxx * syy)
    r = max(min(r, 1.0), -1.0)
    t = r * sqrt((n - 2) / max(1e-300, 1 - r * r))
    p = 2 * t_sf(fabs(t), n - 2)
    z, se = math.atanh(r), 1 / sqrt(n - 3) if n > 3 else None
    ci_lo = ci_hi = None
    if se:
        ci_lo, ci_hi = math.tanh(z - Z_975 * se), math.tanh(z + Z_975 * se)
    return {"r": r, "n": n, "t": t, "df": n - 2, "p": p,
            "ci_low": ci_lo, "ci_high": ci_hi, "r2": r * r,
            "method": "Pearson correlation (t test, Fisher-z CI)"}


def spearman(x, y):
    n = min(len(x), len(y))
    if n < 3:
        return None
    rx, ry = _rankdata(x[:n]), _rankdata(y[:n])
    res = pearson(rx, ry)
    if res is None:
        return None
    res = dict(res)
    res["rho"] = res.pop("r")
    res["method"] = "Spearman rank correlation (t approximation on ranks)"
    res["ci_note"] = "Fisher-z CI on ranks is approximate; bootstrap CI preferred"
    return res


# --------------------------------------------------------------------------- #
# effect sizes
# --------------------------------------------------------------------------- #
def cohens_d(a, b):
    """d = (mean_a - mean_b) / pooled_sd, with Hedges' g and delta-method CI."""
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return None
    s1, s2 = sd(a), sd(b)
    if s1 is None or s2 is None:
        return None
    sp = sqrt(((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / (n1 + n2 - 2))
    if sp == 0:
        return None
    d = (mean(a) - mean(b)) / sp
    j = 1 - 3 / (4 * (n1 + n2) - 9)
    g = j * d
    se_d = sqrt((n1 + n2) / (n1 * n2) + d ** 2 / (2 * (n1 + n2)))
    se_g = j * se_d
    return {"cohens_d": d, "hedges_g": g, "sp": sp, "j": j,
            "se_d": se_d, "d_ci_low": d - Z_975 * se_d, "d_ci_high": d + Z_975 * se_d,
            "g_ci_low": g - Z_975 * se_g, "g_ci_high": g + Z_975 * se_g,
            "ci_method": "delta-method (normal) CI on d; Hedges' j correction for g",
            "direction": "positive = first group higher"}


def eta2_ci_bootstrap(groups, n_boot=2000, seed=20240601, level=0.95):
    """Percentile bootstrap CI for eta^2 (resampling within groups)."""
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        boot = []
        for g in groups:
            n = len(g)
            boot.append([g[rng.randrange(n)] for _ in range(n)])
        r = anova(boot)
        if r and r.get("eta2") is not None:
            vals.append(r["eta2"])
    if len(vals) < max(20, n_boot // 10):
        return None
    return _percentile_ci(vals, level)


def welch_eta2_ci_bootstrap(groups, n_boot=400, seed=20240601, level=0.95):
    """Percentile bootstrap CI for the eta^2 reported alongside Welch's F."""
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        boot = [[g[rng.randrange(len(g))] for _ in range(len(g))] for g in groups]
        r = welch_anova(boot)
        if r and r.get("eta2_approx") is not None:
            vals.append(r["eta2_approx"])
    if len(vals) < max(20, n_boot // 10):
        return None
    return _percentile_ci(vals, level)


def _percentile_ci(vals, level=0.95):
    alpha = 1 - level
    lo = quantile(vals, alpha / 2)
    hi = quantile(vals, 1 - alpha / 2)
    return {"ci_low": lo, "ci_high": hi, "n_boot": len(vals)}


def bootstrap_ci(values, stat_fn, n_boot=2000, seed=20240601, level=0.95, paired=None):
    rng = random.Random(seed)
    out = []
    n = len(values)
    for _ in range(n_boot):
        if paired is None:
            s = [values[rng.randrange(n)] for _ in range(n)]
            v = stat_fn(s)
        else:
            idx = [rng.randrange(n) for _ in range(n)]
            v = stat_fn([values[i] for i in idx], [paired[i] for i in idx])
        if v is not None:
            out.append(v)
    if len(out) < max(20, n_boot // 10):
        return None
    return _percentile_ci(out, level)


def wilson_ci(k, n, z=Z_975):
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return {"p_hat": p, "ci_low": max(0.0, centre - half), "ci_high": min(1.0, centre + half),
            "method": "Wilson score interval"}


def mean_ci(x):
    n = len(x)
    if n < 2:
        return None
    m, s = mean(x), sd(x)
    se = s / sqrt(n)
    tc = t_ppf(0.975, n - 1)
    return {"mean": m, "sd": s, "se": se, "ci_low": m - tc * se, "ci_high": m + tc * se,
            "method": "t-based 95% CI for the mean"}


# --------------------------------------------------------------------------- #
# OLS
# --------------------------------------------------------------------------- #
def ols(Xrows, y):
    """Ordinary least squares. Xrows is an n x p matrix of rows INCLUDING the intercept column."""
    n = len(y)
    if not Xrows or n != len(Xrows):
        return None
    p = len(Xrows[0])
    if n <= p:
        return None
    X = [[Xrows[k][j] for k in range(n)] for j in range(p)]   # columns
    XtX = [[sum(X[i][k] * X[j][k] for k in range(n)) for j in range(p)] for i in range(p)]
    Xty = [sum(X[i][k] * y[k] for k in range(n)) for i in range(p)]
    inv = _invert(XtX)
    if inv is None:
        return None
    beta = [sum(inv[i][j] * Xty[j] for j in range(p)) for i in range(p)]
    fitted = [sum(X[j][k] * beta[j] for j in range(p)) for k in range(n)]
    resid = [y[k] - fitted[k] for k in range(n)]
    rss = sum(r * r for r in resid)
    ybar = sum(y) / n
    tss = sum((v - ybar) ** 2 for v in y)
    df = n - p
    s2 = rss / df
    se = [sqrt(s2 * inv[i][i]) for i in range(p)]
    stats = []
    for i in range(p):
        t = beta[i] / se[i] if se[i] > 0 else None
        pv = 2 * t_sf(fabs(t), df) if t is not None else None
        tc = t_ppf(0.975, df)
        stats.append({"coef": beta[i], "se": se[i], "t": t, "p": pv,
                      "ci_low": beta[i] - tc * se[i], "ci_high": beta[i] + tc * se[i]})
    r2 = 1 - rss / tss if tss > 0 else None
    adj = 1 - (1 - r2) * (n - 1) / df if r2 is not None else None
    if r2 is not None and p > 1:
        f = (r2 / (p - 1)) / ((1 - r2) / df) if r2 < 1 else float("inf")
        pf = f_sf(f, p - 1, df)
    else:
        f = pf = None
    return {"coefficients": stats, "r2": r2, "adj_r2": adj, "F": f, "p_F": pf,
            "n": n, "p": p, "df_resid": df, "rss": rss, "tss": tss,
            "residuals": resid, "fitted": fitted,
            "method": "ordinary least squares (normal equations, Gauss-Jordan)"}


def _invert(m):
    n = len(m)
    a = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(m)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            return None
        a[col], a[piv] = a[piv], a[col]
        pv = a[col][col]
        a[col] = [v / pv for v in a[col]]
        for r in range(n):
            if r != col and a[r][col] != 0:
                f = a[r][col]
                a[r] = [a[r][c] - f * a[col][c] for c in range(2 * n)]
    return [row[n:] for row in a]


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _rankdata(vals):
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    ranks = [0.0] * len(vals)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def _tie_sum(vals):
    """Sum over tie groups of (t^3 - t)."""
    from collections import Counter
    c = Counter(vals)
    return sum(t ** 3 - t for t in c.values() if t > 1)


def holm(pvals, alpha=0.05):
    """Holm step-down adjusted p-values (same order as input)."""
    m = len(pvals)
    idx = sorted(range(m), key=lambda i: pvals[i])
    adj = [None] * m
    running = 0.0
    for rank, i in enumerate(idx):
        val = (m - rank) * pvals[i]
        running = max(running, val)
        adj[i] = min(1.0, running)
    return adj


def bh(pvals):
    """Benjamini-Hochberg adjusted p-values (same order as input)."""
    m = len(pvals)
    idx = sorted(range(m), key=lambda i: pvals[i], reverse=True)
    adj = [None] * m
    running = 1.0
    for rank_rev, i in enumerate(idx):
        rank = m - rank_rev
        val = pvals[i] * m / rank
        running = min(running, val)
        adj[i] = min(1.0, running)
    return adj


def fmt_p(p):
    if p is None:
        return "NA"
    if p == 0.0:
        return "< 1e-300"
    if p < 1e-4:
        return f"{p:.3e}"
    return f"{p:.4f}"


def p_text(p):
    """Human-readable p value phrase, never rounds a tiny p to 0."""
    if p is None:
        return "p = NA"
    if p == 0.0:
        return "p < 1e-300"
    if p < 1e-4:
        return f"p = {p:.3e}"
    return f"p = {p:.4f}"


def fmt(x, nd=3):
    if x is None:
        return "NA"
    if isinstance(x, int):
        return str(x)
    return f"{x:.{nd}f}"
