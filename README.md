# SafeCopy

Make a safe copy of documents and datasets by finding and removing Malaysian personal data, on your own machine.

- **Redaction (PDF):** finds names, MyKad numbers, phone numbers, e-mails, addresses, bank accounts, passports and dates of birth; a person reviews them; the text under each box is deleted from the file (not covered), hidden data is stripped, and the output is checked before it can be downloaded.
- **Anonymiser (CSV):** suggests what to do with each column (drop, replace with a code, generalise, redact free text), measures k-anonymity and l-diversity, removes rows that would still stand out, and exports the copy with a change report.

> **Prototype.** Built for a demo, not for production. Use fictional data only.

## Why it works this way

- **Nothing leaves the machine.** Detection uses [Presidio](https://github.com/microsoft/presidio), [spaCy](https://spacy.io) and rules for Malaysian formats, all local. No cloud or AI APIs are called; a test fails if detection opens a network connection. Streamlit's usage statistics are turned off.
- **A person decides.** Every finding can be unticked, missed text can be added by hand, and nothing is exported without a reviewer name.
- **Redaction is checked, not assumed.** After redacting, the tool re-reads the output: each redacted item must be gone, every other character must be unchanged and in the same place, and no metadata, comments, attachments or form fields may remain. If the check fails, there is no download.
- **Logs hold no personal data.** The audit log and change report record types, pages, positions, decisions and counts. Values are stored only as keyed fingerprints (HMAC), so the log is not a second copy of the data.
- **No "zero risk" claims.** The Anonymiser shows how many rows were removed to reach k, warns when that is a lot, flags groups where everyone shares the same diagnosis, and says that risk is reduced, not removed.

## Run it

Needs Python 3.14 (Windows commands shown; on macOS/Linux use `.venv/bin/python`).

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m demo.make_docs     # fictional PDFs  -> demo/docs/
.venv/Scripts/python -m demo.make_csv      # fictional clinic dataset -> demo/docs/pesakit_klinik.csv
.venv/Scripts/python -m streamlit run app.py
```

The first run creates a secret key at `~/.safecopy_audit_key` for the fingerprints and pseudonym codes (or set `SAFECOPY_AUDIT_KEY`). Keep it private: with the key, a fingerprint can be checked against a guessed value.

## Tests and measurements

```
.venv/Scripts/python -m pytest                # all tests
.venv/Scripts/python -m tests.name_accuracy   # Malay, Chinese and Indian names in sentences
.venv/Scripts/python -m tests.doc_accuracy    # the fictional demo PDFs against their answer key
.venv/Scripts/python -m demo.word_docs        # PDFs exported by Microsoft Word (needs Word installed)
```

The accuracy numbers these print come from test data written by the same person who wrote the rules, so they overstate real-world accuracy. A fair figure needs documents written by someone who has not seen the rules.

## Known limits

- Health details (diagnoses) in documents are not detected.
- Scanned PDFs (no text layer) are refused; there is no OCR.
- Missed items are added by typing the text; drawing a box with the mouse is not supported, so images and signatures cannot be redacted.
- Values typed into fillable PDF form fields are removed with the fields rather than reviewed.
- Tested on generated PDFs and PDFs exported by Microsoft Word; not yet on Google Docs, LibreOffice or other sources.
- Name detection uses word lists and patterns; uncommon names without a cue (bin/binti, a/l, a/p, a title, a label) can be missed.
- Small tables lose many rows when anonymised (about 40% of 600 rows at k=5 in the demo data).

## Notes

- `pymupdf` is pinned to 1.28.2: versions 2.0 and 2.1 shift the rest of a line left after a redaction, sliding words under the black box. The position check in `verify()` catches this if the pin is ever lifted.
- Demo data is fictional. MyKad numbers use place-of-birth codes 17-20, which are never issued, and e-mails use the reserved `.example` domain.

## Layout

```
app.py                  Streamlit app (both tabs)
engine/recognizers.py   Malaysian formats and name rules
engine/detect.py        detect(text): one detection function shared by both modes
engine/redact.py        find, redact, verify, audit log
engine/anonymise.py     suggest, apply, k-anonymity, l-diversity, pseudonyms
demo/                   generators for the fictional PDFs and CSV
tests/                  tests and accuracy measurements
```
