"""Anonymiser mode: make a safer copy of a table (CSV) and say honestly how safe it is.

suggest(df) -> plan          (a role and an action per column; the person reviews it)
apply(df, plan, k) -> (out, report)
k_anonymity(df, quasi) -> smallest group of rows that share the same quasi-identifier values

Roles: direct (identifies on its own: name, MyKad, phone...) -> drop or pseudonym
       quasi (identifies in combination: age, postcode, sex, dates) -> generalise, then suppress rare rows
       text (free text that may mention people) -> detected items replaced by [TYPE]
       sensitive (diagnosis, salary: kept, it is why the data is shared) -> checked for groups that all share one value
       keep (everything else, unchanged)
k-anonymity says every row looks like at least k-1 others on the quasi columns. It does not make re-identification
impossible (rare diagnoses, outside data, small groups with the same diagnosis), so it is never shown as "zero risk".
"""
import hashlib
import hmac
import re
from functools import lru_cache

import pandas as pd

from engine.detect import detect
from engine.redact import _audit_key

DIRECT_TYPES = {"PERSON", "MY_MYKAD", "MY_PHONE", "EMAIL_ADDRESS", "MY_BANK_ACCOUNT", "MY_PASSPORT", "MY_ADDRESS"}
# Column-name hints (Malay and English): role, action, setting, name pattern, reason shown to the reviewer.
# shortcut: hand-made, grow from demo files.
HINTS = [
    ("direct", "drop", None, r"nama|name|telefon|phone|tel|e-?mel|email|alamat|address|akaun|account|pasport|passport",
     "identifies a person on its own"),
    ("direct", "pseudonym", None, r"no_?kp|mykad|ic|nric|kad_?pengenalan|id|id_|_id",
     "ID number: replaced by a code, so one person's rows stay linked"),
    ("quasi", "drop", None, r"lahir|birth|dob",
     "exact birth date makes rows unique; the age band keeps the useful part (choose year if there is no age)"),
    ("quasi", "age_band", 10, r"umur|^age|_age|age_", "age: grouped into bands, 70+ as one band"),
    ("quasi", "postcode", 2, r"poskod|postcode|post_?code|zip", "postcode: only the first digits kept"),
    ("quasi", "drop", None, r"bandar|town|city|daerah|district", "town would undo the shortened postcode"),
    ("quasi", "keep", None, r"jantina|gender|sex|negeri|state|bangsa|race|etnik|ethnic|agama|religion",
     "kept, but counted when measuring k"),
    ("sensitive", "keep", None, r"diagnos|penyakit|ubat|medic|gaji|salary|pendapatan|income",
     "sensitive: kept, but checked for groups where everyone has the same value"),
]


def _cells(series, n=30):
    return [str(v) for v in series.dropna().head(n) if str(v).strip()]


def suggest(df):
    """A starting plan: {column: {"role", "action", "param", "why"}}. Column names first, then the values."""
    plan = {}
    for col in df.columns:
        name = col.lower()
        hint = next((h for h in HINTS if re.search(h[3], name)), None)
        cells = _cells(df[col])
        # values that are (almost) entirely one detected item: a column of names, MyKads, phones...
        hits = [f["type"] for c in cells for f in detect(c) if f["type"] in DIRECT_TYPES and f["end"] - f["start"] >= 0.6 * len(c)]
        if hint:
            role, action, param, _, why = hint
        elif cells and len(hits) >= 0.5 * len(cells):
            role, action, param, why = "direct", "drop", None, f"values look like {max(set(hits), key=hits.count)}"
        elif cells and sum(len(c) for c in cells) / len(cells) > 25 and any(detect(c) for c in cells):
            role, action, param, why = "text", "redact", None, "free text that mentions personal data"
        else:
            role, action, param, why = "keep", "keep", None, "no personal data found in a sample"
        plan[col] = {"role": role, "action": action, "param": param, "why": why}
    return plan


def pseudonym(value):
    """Same value -> same token, so rows of one person stay linked; the token cannot be reversed without the key.
    Separate from the audit fingerprint, so tokens cannot be matched against audit logs."""
    digest = hmac.new(_audit_key(), b"pseudonym:" + re.sub(r"\s+", "", str(value)).lower().encode(), hashlib.sha256)
    return "P-" + digest.hexdigest()[:12]


def _age_band(s, width, top=70):
    """"30-39"; ages from `top` up become one band ("70+"): the few very old people would otherwise stand out."""
    n = pd.to_numeric(s, errors="coerce")
    lo = (n // width * width).astype("Int64")
    band = lo.astype(str) + "-" + (lo + width - 1).astype(str)
    return band.where(n < top, f"{top}+").where(n.notna(), pd.NA)


def _year(s):
    return pd.to_datetime(s, errors="coerce", dayfirst=True, format="mixed").dt.year.astype("Int64").astype(str)


def _postcode(s, digits):
    return s.astype(str).str.strip().str.zfill(5).str[:digits] + "x" * (5 - digits)


@lru_cache(maxsize=50_000)  # the screen re-applies the plan on every change; notes only need detecting once
def _redact_text(value):
    if pd.isna(value):
        return value
    text = str(value)
    for f in sorted(detect(text), key=lambda f: f["start"], reverse=True):
        text = text[:f["start"]] + f"[{f['type']}]" + text[f["end"]:]
    return text


def l_diversity(df, quasi, column):
    """(l, rows): l = fewest distinct values of `column` in any quasi group; rows = rows in groups where everyone
    has the same value (their value is revealed by knowing which group a person is in)."""
    if df.empty:
        return 0, 0
    if not quasi:
        return int(df[column].nunique(dropna=False)), 0
    distinct = df.groupby(list(quasi), dropna=False)[column].transform(lambda s: s.nunique(dropna=False))
    return int(distinct.min()), int((distinct == 1).sum())


def k_anonymity(df, quasi):
    """Size of the smallest group of rows with identical values in all quasi columns (missing counts as a value)."""
    if not quasi or df.empty:
        return len(df)
    return int(df.groupby(list(quasi), dropna=False).size().min())


def apply(df, plan, k=5):
    """Returns (anonymised copy, report). Rows whose quasi values are shared by fewer than k rows are removed
    (suppressed). The report holds counts and settings only, never values."""
    out = df.copy()
    for col, p in plan.items():
        a = p["action"]
        if a == "drop":
            out = out.drop(columns=col)
        elif a == "pseudonym":
            out[col] = out[col].map(lambda v: v if pd.isna(v) else pseudonym(v))
        elif a == "age_band":
            out[col] = _age_band(out[col], p["param"] or 10)
        elif a == "year":
            out[col] = _year(out[col])
        elif a == "postcode":
            out[col] = _postcode(out[col], p["param"] or 2)
        elif a == "redact":
            out[col] = out[col].map({v: _redact_text(v) for v in out[col].dropna().unique()})  # notes repeat: detect once each
        elif a != "keep":
            raise ValueError(f"unknown action {a!r} for column {col!r}")
    quasi = [c for c, p in plan.items() if p["role"] == "quasi" and c in out.columns]
    k_before_suppress = k_anonymity(out, quasi)
    if quasi:
        size = out.groupby(quasi, dropna=False)[quasi[0]].transform("size")
        out = out[size >= k]
    report = {
        "rows_in": len(df), "rows_out": len(out), "rows_suppressed": len(df) - len(out),
        "k_target": k, "k_original": k_anonymity(df, [c for c in quasi if c in df.columns]),
        "k_after_generalising": k_before_suppress, "k_final": k_anonymity(out, quasi),
        "quasi_identifiers": quasi,
        "sensitive": {c: dict(zip(("l", "rows_in_same_value_groups"), l_diversity(out, quasi, c)))
                      for c, p in plan.items() if p["role"] == "sensitive" and c in out.columns},
        "columns": [{"column": c, "role": p["role"], "action": p["action"], "param": p["param"]} for c, p in plan.items()],
        "caveat": ("k-anonymity lowers re-identification risk; it does not remove it. If everyone in a group shares "
                   "the same diagnosis, the group hides who they are but not what they have."),
    }
    return out.reset_index(drop=True), report
