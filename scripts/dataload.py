#!/usr/bin/env python3
"""dataload.py — tolerant table loading shared by the pipeline.

Sources
  * delimited text (csv/tsv/;/, with BOM, CRLF, quoted fields)
  * SQLite database (whole table, or an explicit SQL query)

Design notes
  * Nothing is coerced implicitly: every cell stays a string until an
    analysis column explicitly asks for numeric parsing, and the number of
    unparseable / missing cells is reported rather than silently dropped.
  * SQLite columns declared TEXT but holding numbers are reported as a
    "storage/type mismatch" so the caller can decide, not guessed away.
"""
from __future__ import annotations

import csv
import hashlib
import os
import re
import sqlite3

MISSING_TOKENS = {"", "na", "n/a", "n.a.", "n.a", "nan", "null", "none", "?", "-", "--",
                  "n.d.", "n.d", "nd", "missing", "#n/a", "."}
NUM_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


def is_missing(v) -> bool:
    if v is None:
        return True
    return str(v).strip().lower() in MISSING_TOKENS


def to_numeric(v):
    """Return float or None. Accepts thousands separators and unicode minus."""
    if v is None:
        return None
    s = str(v).strip().replace("\u2212", "-").replace("\u00a0", " ")
    if s.lower() in MISSING_TOKENS:
        return None
    s = s.replace(",", "")
    if not NUM_RE.match(s):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text_table(path: str):
    raw = open(path, "rb").read()
    enc = None
    for cand in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw.decode(cand)
            enc = cand
            break
        except UnicodeDecodeError:
            continue
    if enc is None:
        raise ValueError("cannot decode text table")
    sample = "\n".join(text.splitlines()[:30])
    delim = "\t" if sample.count("\t") > sample.count(",") else ","
    if sample.count(";") > max(sample.count(","), sample.count("\t")):
        delim = ";"
    rows = list(csv.reader(text.splitlines(), delimiter=delim))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        raise ValueError("empty table")
    header = [h.strip().lstrip("\ufeff") for h in rows[0]]
    body = rows[1:]
    width = len(header)
    ragged = sum(1 for r in body if len(r) != width)
    body = [r + [""] * (width - len(r)) if len(r) < width else r[:width] for r in body]
    meta = {"format": "delimited_text", "encoding": enc, "delimiter": delim,
            "n_rows": len(body), "n_cols": width, "ragged_rows": ragged}
    return header, body, meta


def read_sqlite(path: str, table: str | None = None, query: str | None = None):
    uri = "file:" + os.path.abspath(path) + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    cur = con.cursor()
    tables = [r[0] for r in cur.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','view') ORDER BY name")]
    schema = {}
    for t in tables:
        try:
            cols = [dict(name=c[1], type=c[2], notnull=c[3], pk=c[5])
                    for c in cur.execute(f'PRAGMA table_info("{t}")')]
            n = cur.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            schema[t] = {"columns": cols, "n_rows": n}
        except sqlite3.Error as exc:
            schema[t] = {"error": str(exc)}
    if query:
        sql = query
    elif table:
        sql = f'SELECT * FROM "{table}"'
    elif tables:
        table = tables[0]
        sql = f'SELECT * FROM "{table}"'
    else:
        con.close()
        raise ValueError("no tables in database and no query supplied")
    try:
        cur.execute(sql)
    except sqlite3.Error as exc:
        con.close()
        raise ValueError(f"SQL failed: {exc}") from exc
    header = [d[0] for d in cur.description]
    body = [[("" if v is None else (v if isinstance(v, str) else v)) for v in row] for row in cur.fetchall()]
    con.close()
    body = [[("" if v is None else v) for v in row] for row in body]
    meta = {"format": "sqlite", "database": os.path.abspath(path), "tables": tables,
            "schema": schema, "sql": sql, "table_used": table,
            "n_rows": len(body), "n_cols": len(header)}
    return header, body, meta


def read_sql_file(path: str) -> str:
    return open(path, encoding="utf-8").read().strip()


def load_table(path: str, table: str | None = None, query: str | None = None):
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    low = path.lower()
    if low.endswith((".db", ".sqlite", ".sqlite3")):
        return read_sqlite(path, table=table, query=query)
    return read_text_table(path)


def column_series(header, body, name):
    if name not in header:
        raise KeyError(f"column not found: {name}")
    j = header.index(name)
    return [str(r[j]) if r[j] is not None else "" for r in body]


def numeric_column(header, body, name):
    """Return (values_with_None, n_unparseable, n_missing) for numeric parsing."""
    raw = column_series(header, body, name)
    vals, bad, miss = [], 0, 0
    for v in raw:
        if is_missing(v):
            vals.append(None)
            miss += 1
            continue
        x = to_numeric(v)
        if x is None:
            bad += 1
            vals.append(None)
        else:
            vals.append(x)
    return vals, bad, miss
