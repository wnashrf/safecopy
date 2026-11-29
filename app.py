"""SafeCopy prototype. Run: .venv/Scripts/python -m streamlit run app.py
Everything runs on this machine: no document text leaves it."""
import hashlib
import json

import pymupdf
import streamlit as st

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


st.title("SafeCopy")
redaction, anonymiser = st.tabs(["Redaction (PDF)", "Anonymiser (CSV)"])
with redaction:
    redaction_tab()
with anonymiser:
    st.info("Coming next: upload a CSV, generalise columns, see the k-anonymity score.")
