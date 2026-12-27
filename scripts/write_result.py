#!/usr/bin/env python3
"""Assemble /app/output/result.json and copy the auditable artifacts.

Guarantees every output_contract field is present (missing -> null + an
uncertainty entry), embeds the report / statistics when a field asks for them,
and records sources, uncertainty and changes.

Placeholders usable in answers.json: <report_md> <results_json> <verification_json>
<profile_md> <profile_json> <analysis_log> <figure_spec> — or a bare file name.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import sys


def log(msg):
    print(msg, file=sys.stderr)


def _load_text(path):
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def _load_json(path):
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def _now():
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def contract_fields(contract):
    if isinstance(contract, dict):
        return list(contract.keys())
    if isinstance(contract, list):
        out = []
        for item in contract:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict):
                out.append(item.get("name") or item.get("field") or item.get("id") or item.get("key") or str(item))
        return out
    return []


def collect_uncertainty(results, profile, verification, answers):
    unc = []
    if isinstance(answers.get("uncertainty"), list):
        unc += answers["uncertainty"]
    au = results.get("audit", {})
    if au.get("exact_duplicate_rows"):
        unc.append({"item": "duplicate_rows",
                    "reason": "%s exact duplicate rows detected; policy=%s - confirm whether they are repeated records of the same unit"
                              % (au["exact_duplicate_rows"], au.get("duplicate_policy"))})
    if au.get("n_rows_dropped_total"):
        pct = au["n_rows_dropped_total"] / max(1, au.get("n_rows_raw", 1)) * 100
        unc.append({"item": "rows_excluded",
                    "reason": "%s of %s rows (%.1f%%) did not enter the analysis (%s); no imputation was done"
                              % (au["n_rows_dropped_total"], au.get("n_rows_raw"), pct, dict(au.get("excluded") or {}))})
    sens = results.get("sensitivity") or {}
    if sens.get("n_outliers_removed"):
        unc.append({"item": "outliers",
                    "reason": "%s observations flagged by the IQR/MAD rule; retained in the main analysis, dropped only in the "
                              "sensitivity check - confirm they are real observations" % sens["n_outliers_removed"]})
    prim = results.get("primary", {})
    hom = prim.get("homogeneity")
    if hom and not hom.get("equal_variance_at_5pct"):
        unc.append({"item": "variance_homogeneity",
                    "reason": "Levene p=%.4g: variances differ, so a Welch path was used; confirm whether the classical "
                              "equal-variance result is the one to report" % hom.get("p")})
    for g, v in (prim.get("normality") or {}).items():
        if v.get("normal_at_5pct") is False:
            unc.append({"item": "normality:" + str(g),
                        "reason": "normality not supported at alpha=0.05; parametric test kept only because n>=30 (CLT) - "
                                  "with smaller n a rank-based test is required"})
    for t in (profile.get("field_type_issues") or []):
        unc.append({"item": "field_type:" + str(t["column"]),
                    "reason": "declared %s but observed %s - %s" % (t["declared_type"], t["observed"], t["impact"])})
    for note in (profile.get("notes") or []):
        unc.append({"item": "profile_note", "reason": note})
    for m in (verification.get("mismatches") or []):
        unc.append({"item": "verification:" + str(m.get("check")), "reason": m.get("detail") or "recomputation mismatch"})
    return unc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--verification", default=None)
    ap.add_argument("--answers", default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    case = _load_json(args.case)
    work = args.workdir
    answers = _load_json(args.answers) if args.answers else {}
    if not isinstance(answers, dict):
        answers = {}

    results = _load_json(os.path.join(work, "results.json"))
    profile = _load_json(os.path.join(work, "data_profile.json"))
    verification = _load_json(args.verification or os.path.join(work, "verification.json"))

    case_id = case.get("case_id") or case.get("id") or case.get("caseId") or "unknown"
    contract = case.get("output_contract") or case.get("outputs") or case.get("output") or {}
    fields = contract_fields(contract)

    outdir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(outdir, exist_ok=True)

    artifacts = ["report.md", "results.json", "verification.json", "data_profile.json",
                 "profile_report.md", "analysis_log.md", "figure_spec.json", "plan.json"]
    copied = {}
    for name in artifacts:
        src = os.path.join(work, name)
        dst = os.path.join(outdir, name)
        if os.path.exists(src):
            if os.path.abspath(src) != os.path.abspath(dst):
                shutil.copyfile(src, dst)
            copied[name] = dst
        elif os.path.exists(dst):
            copied[name] = dst
    for name in os.listdir(work):
        if name.startswith("fig_") or name.startswith("raw_snapshot"):
            src = os.path.join(work, name)
            dst = os.path.join(outdir, name)
            if os.path.isfile(src):
                if os.path.abspath(src) != os.path.abspath(dst):
                    shutil.copyfile(src, dst)
                copied[name] = dst

    placeholder = {
        "<report_md>": _load_text(copied.get("report.md")),
        "<results_json>": _load_text(copied.get("results.json")),
        "<verification_json>": _load_text(copied.get("verification.json")),
        "<profile_md>": _load_text(copied.get("profile_report.md")),
        "<profile_json>": _load_text(copied.get("data_profile.json")),
        "<analysis_log>": _load_text(copied.get("analysis_log.md")),
        "<figure_spec>": _load_text(copied.get("figure_spec.json")),
    }

    # ---- status --------------------------------------------------------
    filled = sum(1 for f in fields if answers.get(f) not in (None, "", [], {}))
    status = answers.get("status")
    if status is None:
        if verification.get("consistent") is False:
            status = "partial" if filled else "failed"
        elif fields and filled == len(fields):
            status = "success"
        elif filled:
            status = "partial"
        else:
            status = "failed"

    output = {}
    for f in fields:
        output[f] = answers.get(f)
    for k, v in answers.items():
        if k not in ("status", "sources", "uncertainty", "changes", "output"):
            output.setdefault(k, v)
    if isinstance(answers.get("output"), dict):
        for k, v in answers["output"].items():
            output[k] = v
    for f, v in list(output.items()):
        if isinstance(v, str):
            key = v.strip()
            if key in placeholder and placeholder[key] is not None:
                output[f] = placeholder[key]
            elif key in copied and os.path.exists(copied[key]):
                output[f] = _load_text(copied[key])

    # ---- sources --------------------------------------------------------
    sources = []
    if isinstance(answers.get("sources"), list):
        sources += answers["sources"]
    sm = results.get("data", {})
    sources.append({"type": "input_snapshot", "locator": sm.get("input"), "sha256": sm.get("sha256"),
                    "quote": "rows=%s cols=%s" % (results.get("audit", {}).get("n_rows_raw"),
                                                  (sm.get("source_meta") or {}).get("n_cols"))})
    prim = results.get("primary", {})
    if prim.get("result", {}).get("test"):
        t = prim["result"]["test"]
        sources.append({"type": "computed_statistic", "locator": "results.json#/primary/result/test",
                        "quote": json.dumps({k: t[k] for k in list(t)[:8]}, ensure_ascii=False)[:400]})
    if prim.get("result", {}).get("effect"):
        e = prim["result"]["effect"]
        sources.append({"type": "effect_size", "locator": "results.json#/primary/result/effect",
                        "quote": "%s = %s [%s, %s]" % (e.get("name"), e.get("value"), e.get("ci_low"), e.get("ci_high"))})
    for key in ("reproducibility", "decision_log"):
        if results.get(key):
            sources.append({"type": key, "locator": "results.json#/" + key, "quote": ""})

    # ---- uncertainty ----------------------------------------------------
    uncertainty = collect_uncertainty(results, profile, verification, answers)
    for f in fields:
        if answers.get(f) in (None, "", [], {}):
            uncertainty.append({"item": f, "reason": "output_contract field not answerable from the material"})

    # ---- changes --------------------------------------------------------
    changes = answers.get("changes")
    if not isinstance(changes, list):
        changes = []
    au = results.get("audit", {})
    changes.append({
        "at": _now(),
        "what": "statistical analysis executed and result.json assembled",
        "why": "plan-driven pipeline: profile -> analyze -> report -> verify -> assemble",
        "design": results.get("design"),
        "rows_in": au.get("n_rows_raw"), "rows_used": au.get("n_rows_used"),
        "rows_excluded": au.get("n_rows_dropped_total"),
        "verification": {"consistent": verification.get("consistent"), "n_checks": verification.get("n_checks"),
                         "n_failed": verification.get("n_failed")},
        "artifacts": sorted(copied.keys())})

    result = {"case_id": case_id, "status": status, "output": output,
              "sources": sources, "uncertainty": uncertainty, "changes": changes}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    log("wrote %s status=%s fields=%d sources=%d uncertainty=%d artifacts=%d" % (
        args.out, status, len(fields), len(sources), len(uncertainty), len(copied)))


if __name__ == "__main__":
    main()
