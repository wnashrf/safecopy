"""Redaction mode: find personal data in a digital PDF, let a person choose, then truly delete it.

find_items(pdf) -> items to review            (detection, one box per line of each item)
find_text(pdf, query) -> items, source=manual (anything detection missed)
redact(pdf, items) -> new PDF bytes           (text under boxes deleted, metadata/annotations/attachments removed)
verify(new_pdf, items) -> problems            (re-reads the output: is anything still there?)
audit_log(...) -> dict                        (what was done, never the values themselves)
"""
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

import pymupdf

from engine.detect import detect


def _open(pdf_bytes):
    return pymupdf.open(stream=pdf_bytes, filetype="pdf")


def page_texts(doc):
    """Per page: (text, boxes, lines). boxes[i]/lines[i] give the bbox and line number of text[i]
    (None for the separators we insert). Like page.get_text(), except that pieces of one visual row inside a
    block are joined by a space: Word stretches a justified line that ends in a manual break, and PyMuPDF then
    reads each word as its own line ("No. 23," / "Jalan" / "Seroja")."""
    pages = []
    for page in doc:
        text, boxes, lines, n = [], [], [], 0
        for block in page.get_text("rawdict")["blocks"]:
            if block["type"] != 0:  # image block
                continue
            prev = None
            for line in block["lines"]:
                b = line["bbox"]
                if prev and abs(b[1] - prev[1]) < 1 and abs(b[3] - prev[3]) < 1 and b[0] >= prev[2]:
                    text[-1] = " "  # same row, to the right: replace the line break we just added
                prev = b
                for span in line["spans"]:
                    for ch in span["chars"]:
                        text.append(ch["c"])
                        boxes.append(pymupdf.Rect(ch["bbox"]))
                        lines.append(n)
                text.append("\n")
                boxes.append(None)
                lines.append(None)
                n += 1
        pages.append(("".join(text), boxes, lines))
    return pages


def _rects(boxes, lines, start, end):
    """One rectangle per text line covered by [start, end): a wrapped name gets two boxes."""
    by_line = {}
    for i in range(start, end):
        if boxes[i] is not None and not boxes[i].is_empty:
            by_line[lines[i]] = by_line[lines[i]] | boxes[i] if lines[i] in by_line else pymupdf.Rect(boxes[i])
    return [tuple(round(v, 2) for v in r) for r in by_line.values()]


def find_items(pdf_bytes):
    items = []
    for pno, (text, boxes, lines) in enumerate(page_texts(_open(pdf_bytes))):
        for f in detect(text):
            items.append({"id": f"p{pno + 1}-{len(items) + 1}", "page": pno, "type": f["type"], "text": f["text"],
                          "score": f["score"], "source": f["source"], "rects": _rects(boxes, lines, f["start"], f["end"])})
    return items


def find_text(pdf_bytes, query, start_id=1):
    """Every occurrence of text the reviewer typed, even across a line wrap; source="manual"."""
    words = query.split()
    if not words:
        return []
    rx = re.compile(r"\s+".join(map(re.escape, words)), re.IGNORECASE)
    items = []
    for pno, (text, boxes, lines) in enumerate(page_texts(_open(pdf_bytes))):
        for m in rx.finditer(text):
            items.append({"id": f"m{start_id + len(items)}", "page": pno, "type": "MANUAL", "text": m.group(),
                          "score": 1.0, "source": "manual", "rects": _rects(boxes, lines, m.start(), m.end())})
    return items


def redact(pdf_bytes, items):
    """Return a new PDF with the text under every item's boxes deleted (not covered) and hidden data removed."""
    doc = _open(pdf_bytes)
    for page in doc:
        # comments, sticky notes and form fields can hold personal data that detection never sees
        # shortcut: fillable-form values are dropped, not reviewed; flatten and detect them if a client needs forms
        for annot in list(page.annots() or []):
            page.delete_annot(annot)
        for widget in list(page.widgets() or []):
            page.delete_widget(widget)
    for it in items:
        for r in it["rects"]:
            doc[it["page"]].add_redact_annot(pymupdf.Rect(r), fill=(0, 0, 0))
    for page in doc:
        page.apply_redactions()  # deletes the characters under each box from the page content
    # info + XML metadata, attachments, embedded files, JavaScript, links, thumbnails, invisible text
    doc.scrub()
    doc.set_metadata({})
    doc.del_xml_metadata()
    return doc.tobytes(garbage=4, deflate=True, clean=True)  # garbage=4: drop orphaned objects (old content)


def _squash(s):
    return re.sub(r"\s+", "", s).lower()


def _kept_chars(src_bytes, items):
    """Per page: the characters of the original that no box covers, with their positions."""
    boxes = {}
    for it in items:
        boxes.setdefault(it["page"], []).extend(pymupdf.Rect(r) for r in it["rects"])
    kept = []
    for pno, (text, rects, _) in enumerate(page_texts(_open(src_bytes))):
        covered = boxes.get(pno, [])
        kept.append([(c, r) for c, r in zip(text, rects)
                     if r is not None and not c.isspace() and not any(b.contains((r.tl + r.br) / 2) for b in covered)])
    return kept


def verify(src_bytes, out_bytes, items):
    """Re-read the redacted PDF. Returns a list of problems; empty means every item's text is gone from its
    boxes, everything else is still there in the same place, and no metadata, annotations or attachments remain."""
    doc = _open(out_bytes)
    problems = []
    # Text that was not redacted must not move or vanish: PyMuPDF 2.0+ shifted the rest of a line left after a
    # redaction, sliding words under the black box (hidden, though not deleted).
    after = [[(c, r) for c, r in zip(text, rects) if r is not None and not c.isspace()]
             for text, rects, _ in page_texts(doc)]
    for pno, (want, got) in enumerate(zip(_kept_chars(src_bytes, items), after)):
        if "".join(c for c, _ in want) != "".join(c for c, _ in got):
            problems.append(f"page {pno + 1}: text outside the boxes changed")
        elif any(abs(a.x0 - b.x0) > 0.5 or abs(a.y0 - b.y0) > 0.5 for (_, a), (_, b) in zip(want, got)):
            problems.append(f"page {pno + 1}: text outside the boxes moved")
    for it in items:
        page = doc[it["page"]]
        left = "".join(page.get_textbox(pymupdf.Rect(r)) for r in it["rects"])
        if _squash(it["text"]) and _squash(it["text"]) in _squash(left):
            problems.append(f"{it['id']}: text still present on page {it['page'] + 1}")
    meta = {k: v for k, v in (doc.metadata or {}).items() if v and k not in ("format", "encryption")}
    if meta:
        problems.append(f"metadata left: {sorted(meta)}")
    if doc.get_xml_metadata():
        problems.append("XML metadata left")
    if doc.embfile_count():
        problems.append("attachments left")
    if any(page.first_annot or page.first_widget for page in doc):
        problems.append("annotations or form fields left")
    return problems


def _audit_key():
    """Secret key for the value fingerprints, kept on this machine only, never in the log.
    shortcut: key file in the user's home; use the client's key store in production."""
    if os.environ.get("SAFECOPY_AUDIT_KEY"):
        return os.environ["SAFECOPY_AUDIT_KEY"].encode()
    path = Path.home() / ".safecopy_audit_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip().encode()


def fingerprint(value):
    """Keyed hash of a value: lets the key holder check "was MyKad X redacted?" without the log storing X.
    A plain hash would not do: MyKad numbers are few enough to guess by brute force."""
    return hmac.new(_audit_key(), _squash(value).encode(), hashlib.sha256).hexdigest()[:32]


def audit_log(file_name, pdf_bytes, out_bytes, items, redacted_ids, reviewer, problems):
    """What was found, what the reviewer decided, and whether the output passed verification.
    Never contains the detected text: only type, page, boxes, source, score and a keyed fingerprint."""
    return {
        "tool": "SafeCopy prototype (redaction)",
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reviewer": reviewer,
        "input": {"sha256": hashlib.sha256(pdf_bytes).hexdigest(),
                  "file_name_fingerprint": fingerprint(file_name)},  # file names often contain a person's name
        "output": {"sha256": hashlib.sha256(out_bytes).hexdigest()},
        "hidden_data_removed": ["metadata", "xml_metadata", "annotations", "form_fields", "attachments",
                                "javascript", "links", "thumbnails", "invisible_text"],
        "verification": {"passed": not problems, "problems": problems},
        "items": [{"id": it["id"], "page": it["page"] + 1, "type": it["type"], "source": it["source"],
                   "score": it["score"], "boxes": it["rects"],
                   "decision": "redacted" if it["id"] in redacted_ids else "kept",
                   "value_fingerprint": fingerprint(it["text"])} for it in items],
    }
