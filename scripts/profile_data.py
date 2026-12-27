#!/usr/bin/env python3
"""Profile a dataset before any statistics: snapshot, shape, field semantics,
missingness, duplicates, outlier counts, SQLite schema and field types.

This script changes nothing. It writes:
  <outdir>/raw_snapshot.*         byte-exact copy of the input (or the sqlite file)
  <outdir>/data_profile.json      machine-readable profile
  <outdir>/profile_report.md      human-readable field dictionary + issues

Usage
  python profile_data.py --input data.csv --outdir /app/work
  python profile_data.py --input data.sqlite --table measurements --outdir /app/work
  python profile_data.py --input data.sqlite --query "SELECT ..." --outdir /app/work
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dataload as D
import statlib as S


def profile_column(header, body, name):
    raw = D.column_series(header, body, name)
    n = len(raw)
    miss = sum(1 for v in raw if D.is_missing(v))
    nonmiss = [v for v in raw if not D.is_missing(v)]
    nums = [D.to_numeric(v) for v in nonmiss]
    n_num = sum(1 for x in nums if x is not None)
    n_bad = len(nonmiss) - n_num
    uniq = Counter(nonmiss)
    n_uniq = len(uniq)
    info = {
        "name": name,
        "n": n,
        "n_missing": miss,
        "missing_rate": round(miss / n, 4) if n else None,
        "n_nonmissing": len(nonmiss),
        "n_unique": n_uniq,
        "n_numeric_parseable": n_num,
        "n_non_numeric": n_bad,
        "examples": nonmiss[:5],
    }
    if n_num == len(nonmiss) and nonmiss:
        vals = [x for x in nums if x is not None]
        info["type"] = "numeric"
        info["integer_like"] = all(abs(v - round(v)) < 1e-9 for v in vals[:200])
        info["min"] = min(vals)
        info["max"] = max(vals)
        info["mean"] = round(S.mean(vals), 6)
        info["sd"] = round(S.sd(vals), 6) if len(vals) > 1 else None
        out_iqr = S.outlier_flags(vals, "iqr", 1.5)
        out_far = S.outlier_flags(vals, "iqr", 3.0)
        out_mad = S.outlier_flags(vals, "mad")
        info["n_outlier_iqr15"] = sum(out_iqr)
        info["n_outlier_iqr30"] = sum(out_far)
        info["n_outlier_mad"] = sum(out_mad)
        info["n_outlier_either"] = sum(1 for a, b in zip(out_iqr, out_mad) if a or b)
    elif n_num > 0:
        info["type"] = "mixed"
        info["note"] = "some values parse as numbers and some do not"
    else:
        info["type"] = "categorical"
        info["top_values"] = dict(uniq.most_common(8))
    if n_uniq == 1 and n > 0:
        info["constant"] = True
    if n and n_uniq / n > 0.98 and info["type"] == "categorical":
        info["identifier_like"] = True
    if miss == n and n:
        info["all_missing"] = True
    return info


def duplicate_summary(header, body):
    norm = [tuple(str(v).strip() for v in row) for row in body]
    c = Counter(norm)
    dups = {k: v for k, v in c.items() if v > 1}
    n_dup_rows = sum(v - 1 for v in dups.values())
    examples = []
    for k, v in list(dups.items())[:5]:
        examples.append({"row": dict(zip(header, k)), "count": v})
    return {"n_rows": len(body), "n_exact_duplicate_rows_extra": n_dup_rows,
            "n_duplicate_groups": len(dups), "examples": examples}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--table", default=None)
    ap.add_argument("--query", default=None)
    ap.add_argument("--sql-file", default=None)
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    query = args.query
    if args.sql_file and os.path.exists(args.sql_file):
        query = D.read_sql_file(args.sql_file)

    header, body, meta = D.load_table(args.input, table=args.table, query=query)

    snap = os.path.join(args.outdir, "raw_snapshot" + os.path.splitext(args.input)[1])
    if os.path.abspath(snap) != os.path.abspath(args.input):
        with open(args.input, "rb") as fi, open(snap, "wb") as fo:
            fo.write(fi.read())

    cols = [profile_column(header, body, c) for c in header]
    dups = duplicate_summary(header, body)

    type_mismatch = []
    if meta.get("format") == "sqlite":
        sch = (meta.get("schema") or {}).get(meta.get("table_used") or "", {})
        declared = {c["name"]: (c.get("type") or "").upper() for c in sch.get("columns", [])}
        for c in cols:
            dec = declared.get(c["name"], "")
            if dec and ("CHAR" in dec or "TEXT" in dec or "CLOB" in dec or dec == "") and c["type"] == "numeric":
                type_mismatch.append({"column": c["name"], "declared_type": dec,
                                      "observed": "numeric",
                                      "impact": "values parsed as numbers; declared TEXT means string sort/comparison semantics may differ in SQL"})
            if dec and ("INT" in dec or "REAL" in dec or "NUM" in dec or "FLOA" in dec or "DOUB" in dec) and c["type"] == "categorical":
                type_mismatch.append({"column": c["name"], "declared_type": dec,
                                      "observed": "categorical/non-numeric",
                                      "impact": "declared numeric but values do not parse as numbers"})
    elif meta["format"] == "delimited_text":
        for c in cols:
            if c["type"] == "mixed":
                type_mismatch.append({"column": c["name"], "declared_type": "text (file)",
                                      "observed": "mixed numeric and non-numeric",
                                      "impact": "must decide per-value whether non-numeric tokens are missing or data"})

    profile = {
        "status": "success",
        "input": {"path": os.path.abspath(args.input), "sha256": D.sha256_file(args.input),
                  "bytes": os.path.getsize(args.input), "snapshot": os.path.abspath(snap)},
        "source": {k: v for k, v in meta.items() if k != "schema"},
        "n_rows": len(body),
        "n_cols": len(header),
        "columns": cols,
        "duplicates": dups,
        "field_type_issues": type_mismatch,
        "notes": [],
    }
    if dups["n_exact_duplicate_rows_extra"]:
        profile["notes"].append(
            f"{dups['n_exact_duplicate_rows_extra']} exact duplicate rows found; "
            "decide whether to drop them and record the decision")
    for c in cols:
        if c.get("constant"):
            profile["notes"].append(f"column '{c['name']}' is constant (zero variance) - unusable as a grouping/outcome variable")
        if c.get("all_missing"):
            profile["notes"].append(f"column '{c['name']}' is entirely missing")
        if c.get("type") == "mixed":
            profile["notes"].append(f"column '{c['name']}' mixes numeric and non-numeric values ({c['n_non_numeric']} non-numeric)")

    with open(os.path.join(args.outdir, "data_profile.json"), "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2, default=str)

    md = ["# Data profile", "",
          f"- input: `{profile['input']['path']}`",
          f"- sha256: `{profile['input']['sha256']}`",
          f"- format: {meta['format']}" + (f" (encoding {meta.get('encoding')}, delimiter {meta.get('delimiter')!r})"
                                           if meta["format"] == "delimited_text"
                                           else f" (sql: {meta.get('sql')})"),
          f"- shape: {len(body)} rows x {len(header)} columns",
          f"- exact duplicate rows (extra): {dups['n_exact_duplicate_rows_extra']} in {dups['n_duplicate_groups']} groups", "",
          "| column | type | n | missing | % missing | unique | min | max | mean | sd | outliers (IQR1.5/mad) |",
          "|-|-|-|-|-|-|-|-|-|-|-|"]
    for c in cols:
        if c["type"] == "numeric":
            md.append(f"| {c['name']} | numeric | {c['n']} | {c['n_missing']} | {c['missing_rate']} | {c['n_unique']} | "
                      f"{c['min']:.6g} | {c['max']:.6g} | {c['mean']:.6g} | "
                      f"{c['sd'] if c['sd'] is None else round(c['sd'], 6)} | {c['n_outlier_iqr15']}/{c['n_outlier_mad']} |")
        else:
            md.append(f"| {c['name']} | {c['type']} | {c['n']} | {c['n_missing']} | {c['missing_rate']} | {c['n_unique']} | - | - | - | - | - |")
    if type_mismatch:
        md += ["", "## Field type / storage issues", ""]
        for t in type_mismatch:
            md.append(f"- `{t['column']}`: declared `{t['declared_type']}`, observed `{t['observed']}` — {t['impact']}")
    if profile["notes"]:
        md += ["", "## Notes", ""] + [f"- {n}" for n in profile["notes"]]
    if meta["format"] == "sqlite":
        md += ["", "## SQLite schema", ""]
        for t, info in (meta.get("schema") or {}).items():
            if "error" in info:
                md.append(f"- `{t}`: error {info['error']}")
                continue
            md.append(f"- `{t}` ({info['n_rows']} rows): " + ", ".join(
                f"{c['name']}:{c['type'] or 'unspecified'}" for c in info["columns"]))
    with open(os.path.join(args.outdir, "profile_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")

    print(f"profiled {len(body)} rows x {len(header)} cols; "
          f"dup_extra={dups['n_exact_duplicate_rows_extra']}; type_issues={len(type_mismatch)}; "
          f"notes={len(profile['notes'])}", file=sys.stderr)


if __name__ == "__main__":
    main()
