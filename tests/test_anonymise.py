"""Anonymiser: no direct identifiers survive, k-anonymity is reached and reported honestly, report holds no values."""
import json

import pandas as pd
import pytest

from demo import make_csv
from engine.anonymise import apply, k_anonymity, l_diversity, pseudonym, suggest


@pytest.fixture(scope="module")
def data():
    mp = pytest.MonkeyPatch()
    mp.setenv("SAFECOPY_AUDIT_KEY", "test-key")
    df = pd.read_csv(make_csv.main(), dtype=str)
    plan = suggest(df)
    out, report = apply(df, plan, k=5)
    yield df, plan, out, report
    mp.undo()


def test_suggested_roles(data):
    _, plan, _, _ = data
    roles = {c: (p["role"], p["action"]) for c, p in plan.items()}
    assert roles["nama"] == ("direct", "drop") and roles["telefon"] == ("direct", "drop")
    assert roles["no_kp"] == ("direct", "pseudonym")
    assert roles["umur"] == ("quasi", "age_band") and roles["poskod"] == ("quasi", "postcode")
    assert roles["tarikh_lahir"] == ("quasi", "drop") and roles["bandar"] == ("quasi", "drop")
    assert roles["catatan"] == ("text", "redact") and roles["diagnosis"] == ("sensitive", "keep")


def test_unlabelled_columns_judged_by_values():
    df = pd.DataFrame({"kolum_a": ["880512-17-5532", "910203-18-6641", "750619-20-1187"],
                       "kolum_b": ["12", "7", "30"]})
    plan = suggest(df)
    assert plan["kolum_a"]["role"] == "direct" and plan["kolum_b"]["role"] == "keep"


def test_no_direct_identifiers_left(data):
    df, _, out, _ = data
    cells = set(out.fillna("").astype(str).to_numpy().ravel())
    blob = " ".join(cells)
    for col in ("nama", "no_kp", "telefon", "emel", "tarikh_lahir", "bandar"):
        leaked = [v for v in df[col].dropna().unique() if v in cells]
        assert not leaked, (col, leaked[:3])
    assert not [v for v in df["no_kp"] if v in blob]  # not even inside notes
    assert {"nama", "telefon", "emel", "tarikh_lahir", "bandar"}.isdisjoint(out.columns)


def test_notes_redacted(data):
    df, _, out, _ = data
    mentioned = df["catatan"].str.extract(r"(?:Dr\. |Waris: |oleh )([A-Z][\w/ ]+?)(?:,|$)")[0].dropna()
    assert len(mentioned) > 20
    notes = " ".join(out["catatan"].dropna())
    assert not [n for n in mentioned.unique() if n in notes]
    assert "[PERSON]" in notes and "[MY_PHONE]" in notes


def test_k_reached_and_reported(data):
    df, _, out, report = data
    assert report["k_original"] == 1 and report["k_final"] >= 5
    assert k_anonymity(out, report["quasi_identifiers"]) == report["k_final"]
    assert report["rows_out"] == len(out) and report["rows_suppressed"] == len(df) - len(out)
    assert report["rows_suppressed"] < 0.15 * len(df)  # generalising did most of the work
    assert set(out["umur"]) <= {"10-19", "20-29", "30-39", "40-49", "50-59", "60-69", "70+"}
    assert out["poskod"].str.fullmatch(r"\d\dxxx").all()
    assert "does not remove" in report["caveat"]


def test_report_has_no_values(data):
    df, _, _, report = data
    dumped = json.dumps(report, ensure_ascii=False)
    for col in ("nama", "no_kp", "telefon", "emel"):
        assert not [v for v in df[col].unique() if v in dumped]


def test_pseudonym_stable_and_distinct(monkeypatch):
    monkeypatch.setenv("SAFECOPY_AUDIT_KEY", "test-key")
    assert pseudonym("880512-17-5532") == pseudonym("880512-17-5532 ")
    token = pseudonym("880512-17-5532")
    assert token != pseudonym("880512-17-5533")
    monkeypatch.setenv("SAFECOPY_AUDIT_KEY", "other-key")  # without the key, tokens cannot be recomputed
    assert pseudonym("880512-17-5532") != token


def test_k_anonymity_small_example():
    df = pd.DataFrame({"age": ["30-39"] * 3 + ["40-49"] * 2, "sex": ["F", "F", "F", "M", "M"]})
    assert k_anonymity(df, ["age", "sex"]) == 2
    assert k_anonymity(df, []) == 5


def test_l_diversity_flags_same_value_groups():
    df = pd.DataFrame({"umur": ["41", "45", "48", "33", "35", "37"], "jantina": ["P"] * 6,
                       "diagnosis": ["Asma", "Asma", "Asma", "Asma", "Migrain", "Anemia"]})
    plan = {"umur": {"role": "quasi", "action": "age_band", "param": 10},
            "jantina": {"role": "quasi", "action": "keep", "param": None},
            "diagnosis": {"role": "sensitive", "action": "keep", "param": None}}
    _, report = apply(df, plan, k=3)
    assert report["sensitive"]["diagnosis"] == {"l": 1, "rows_in_same_value_groups": 3}  # all 40-49s: Asma
    assert l_diversity(df, [], "diagnosis") == (3, 0)


def test_demo_diagnosis_is_sensitive(data):
    _, plan, _, report = data
    assert plan["diagnosis"]["role"] == "sensitive"
    assert report["sensitive"]["diagnosis"]["l"] >= 2
