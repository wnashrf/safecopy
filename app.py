"""SafeCopy prototype. Run: .venv/Scripts/python -m streamlit run app.py
Everything runs on this machine: no document text leaves it."""
import hashlib
import io
import json
from datetime import datetime, timezone

import pandas as pd
import pymupdf
import streamlit as st

from engine.anonymise import apply, suggest
from engine.redact import audit_log, find_items, find_text, redact, verify

LABELS = {"PERSON": "Names", "MY_MYKAD": "MyKad numbers", "MY_PHONE": "Phone numbers", "EMAIL_ADDRESS": "E-mails",
          "MY_ADDRESS": "Addresses", "LOCATION": "Places", "DATE_OF_BIRTH": "Dates of birth",
          "MY_BANK_ACCOUNT": "Bank accounts", "MY_PASSPORT": "Passports", "MANUAL": "Added by hand"}

st.set_page_config(page_title="SafeCopy", layout="wide")


@st.cache_data(show_spinner="Finding personal data (on this machine)...")
def cached_items(pdf_bytes):
    return find_items(pdf_bytes)


def preview(pdf_bytes, page_no, items, ticked):
    """Page image with ticked items boxed in red and unticked ones in grey. Drawn on a copy, never exported."""
    page = pymupdf.open(stream=pdf_bytes, filetype="pdf")[page_no]
    for it in items:
        if it["page"] == page_no:
            on = ticked[it["id"]]
            for r in it["rects"]:
                page.draw_rect(pymupdf.Rect(r), color=(0.85, 0, 0) if on else (0.6, 0.6, 0.6),
                               fill=(1, 0.3, 0.3) if on else None, fill_opacity=0.3, width=1.2)
    return page.get_pixmap(dpi=110).tobytes("png")


def redaction_tab():
    up = st.file_uploader("Digital PDF (not a scan)", type="pdf")
    if not up:
        st.info("Use fictional documents only for this demo.")
        return
    pdf = up.getvalue()
    key = hashlib.sha256(pdf).hexdigest()[:12]
    if st.session_state.get("file") != key:  # new file: forget the previous file's manual items and export
        st.session_state.update(file=key, manual=[], export=None)
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    if not any(page.get_text().strip() for page in doc):
        st.error("This PDF has no text layer (probably a scan). Scanned PDFs are not supported in the prototype.")
        return

    items = cached_items(pdf) + st.session_state.manual
    left, right = st.columns([3, 2])

    with right:
        st.subheader("Review")
        st.caption("Everything found is ticked. Untick anything that should stay. "
                   "Not detected: health details, signatures, text inside images. Read the document yourself too.")
        ticked = {}
        for kind in sorted({it["type"] for it in items}, key=lambda k: list(LABELS).index(k) if k in LABELS else 99):
            group = [it for it in items if it["type"] == kind]
            with st.expander(f"{LABELS.get(kind, kind)} ({len(group)})", expanded=True):
                for it in group:
                    ticked[it["id"]] = st.checkbox(f"{it['text']}  ·  page {it['page'] + 1}", value=True,
                                                   key=f"{key}-{it['id']}")
        with st.form("add_text",clear_on_submit=True):
            query = st.text_input("Missed something? Type the text to redact")
            if st.form_submit_button("Add") and query.strip():
                found = find_text(pdf, query, start_id=len(st.session_state.manual) + 1)
                if found:
                    st.session_state.manual += found
                    st.rerun()
                st.warning("Not found in the document's text.")

        st.subheader("Export")
        reviewer = st.text_input("Reviewer name (goes in the audit log)")
        chosen = [it for it in items if ticked[it["id"]]]
        selection = (key, tuple(it["id"] for it in chosen), reviewer)
        if st.button("Redact and check", type="primary", disabled=not reviewer.strip()):
            out = redact(pdf, chosen)
            problems = verify(pdf, out, chosen)
            log = audit_log(up.name, pdf, out, items, {it["id"] for it in chosen}, reviewer.strip(), problems)
            st.session_state.export = (selection, out, problems, log)
        export = st.session_state.export
        if export and export[0] == selection:  # stale once the reviewer changes anything
            _, out, problems, log = export
            if problems:
                st.error("Check failed, export blocked:\n\n" + "\n".join(f"- {p}" for p in problems))
            else:
                st.success(f"Checked: {len(chosen)} items deleted from the file (not covered), nothing else moved, "
                           "metadata, comments and attachments removed.")
                # neutral file names: the original name may contain a person's name
                st.download_button("Download redacted PDF", out, "safecopy_redacted.pdf", "application/pdf")
                st.download_button("Download audit log", json.dumps(log, indent=2, ensure_ascii=False),
                                   "safecopy_audit.json", "application/json")

    with left:
        page_no = st.number_input("Page", 1, len(doc), 1) - 1 if len(doc) > 1 else 0
        before, after = st.tabs(["Found", "Redacted copy"])
        before.image(preview(pdf, page_no, items, ticked), width="stretch")
        if export and export[0] == selection and not export[2]:
            after.image(preview(export[1], page_no, [], {}), width="stretch")
        else:
            after.info("Press Redact and check to see the redacted copy.")


ROLES = ["direct", "quasi", "sensitive", "text", "keep"]
ACTIONS = ["keep", "drop", "pseudonym", "age_band", "year", "postcode", "redact"]


@st.cache_data(show_spinner="Reading the columns (on this machine)...")
def cached_suggest(csv_bytes):
    return suggest(read_csv(csv_bytes))


def read_csv(csv_bytes):
    for enc in ("utf-8-sig", "cp1252"):  # Excel on Windows often saves cp1252
        try:
            return pd.read_csv(io.BytesIO(csv_bytes), dtype=str, encoding=enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("Could not read this CSV's text encoding.")


def anonymiser_tab():
    up = st.file_uploader("CSV file", type="csv", key="csv")
    if not up:
        st.info("Use fictional data only for this demo (python -m demo.make_csv makes a clinic dataset).")
        return
    raw = up.getvalue()
    try:
        df = read_csv(raw)
    except (ValueError, pd.errors.ParserError) as e:
        st.error(f"Could not read this CSV: {e}")
        return
    key = hashlib.sha256(raw).hexdigest()[:12]
    st.caption(f"{len(df):,} rows, {len(df.columns)} columns")

    st.subheader("1. Review what happens to each column")
    st.caption("direct: identifies a person on its own · quasi: identifies in combination (age, postcode, sex) · "
               "sensitive: kept (diagnosis, salary) but checked · text: free text, personal data inside is replaced · "
               "keep: unchanged")
    suggested = cached_suggest(raw)
    table = pd.DataFrame([{"column": c, "role": p["role"], "action": p["action"], "setting": p["param"],
                           "why": p["why"]} for c, p in suggested.items()])
    edited = st.data_editor(table, key=f"plan-{key}", hide_index=True, width="stretch",
                            height=35 * (len(table) + 1) + 3, column_config={  # every column visible, no scrolling
        "column": st.column_config.TextColumn(disabled=True),
        "role": st.column_config.SelectboxColumn(options=ROLES, required=True),
        "action": st.column_config.SelectboxColumn(options=ACTIONS, required=True),
        "setting": st.column_config.NumberColumn(min_value=1, max_value=20, step=1,
                                                 help="age_band: years per band (default 10); postcode: digits kept (default 2)"),
        "why": st.column_config.TextColumn("suggested because", disabled=True)})
    plan = {r.column: {"role": r.role, "action": r.action,
                       "param": None if pd.isna(r.setting) else int(r.setting), "why": r.why}
            for r in edited.itertuples()}
    k = st.slider("k: each row must look like at least k-1 others on the quasi columns", 2, 20, 5)

    out, report = apply(df, plan, k)
    st.subheader("2. Result")
    c1, c2, c3 = st.columns(3)
    c1.metric("k before", report["k_original"])
    c2.metric("k after", report["k_final"])
    share = report["rows_suppressed"] / max(report["rows_in"], 1)
    c3.metric("rows removed", f"{report['rows_suppressed']:,} ({share:.1%})")
    if not report["quasi_identifiers"]:
        st.warning("No quasi columns: k is not measured. Mark age, postcode, sex and similar columns as quasi.")
    elif share > 0.10:
        st.warning(f"{share:.0%} of rows were removed to reach k={k}. Generalise more (wider age bands, fewer "
                   "postcode digits, drop a quasi column) or lower k. Small tables lose many rows.")
    for col, s in report["sensitive"].items():
        if s["rows_in_same_value_groups"]:
            st.warning(f"{s['rows_in_same_value_groups']:,} rows are in groups where everyone has the same {col}: "
                       f"knowing someone is in the group reveals their {col}. Generalise more or raise k.")
        else:
            st.success(f"{col}: every group has at least {s['l']} different values (no group where everyone "
                       "shares one).")
    st.caption(report["caveat"])
    before, after = st.tabs(["Original (first rows)", "Safe copy (first rows)"])
    before.dataframe(df.head(10), hide_index=True)
    after.dataframe(out.head(10), hide_index=True)

    st.subheader("3. Export")
    reviewer = st.text_input("Reviewer name (goes in the change report)", key="csv_reviewer")
    if not reviewer.strip():
        st.caption("Enter a reviewer name to export.")
        return
    report = dict(report, tool="SafeCopy prototype (anonymiser)", reviewer=reviewer.strip(),
                  exported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  input_sha256=hashlib.sha256(raw).hexdigest())
    # utf-8-sig so Excel shows Malay text correctly; neutral names, the original may contain a person's name
    st.download_button("Download safe copy (CSV)", out.to_csv(index=False).encode("utf-8-sig"),
                       "safecopy_anonymised.csv", "text/csv")
    st.download_button("Download change report", json.dumps(report, indent=2, ensure_ascii=False),
                       "safecopy_change_report.json", "application/json")


st.title("SafeCopy")
redaction, anonymiser = st.tabs(["Redaction (PDF)", "Anonymiser (CSV)"])
with redaction:
    redaction_tab()
with anonymiser:
    anonymiser_tab()
