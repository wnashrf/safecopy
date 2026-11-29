"""Redaction must truly delete text, keep everything else in place, and leave no hidden copies."""
import json
import re

import pymupdf
import pytest

from demo import make_docs
from engine.redact import audit_log, find_items, find_text, redact, verify


@pytest.fixture(scope="module")
def docs(monkeypatch_module):
    monkeypatch_module.setenv("SAFECOPY_AUDIT_KEY", "test-key")
    make_docs.main()
    truth = json.loads((make_docs.OUT / "truth.json").read_text(encoding="utf-8"))
    return {name: ((make_docs.OUT / name).read_bytes(), expected) for name, expected in truth.items()}


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def text_of(pdf_bytes):
    return "".join(page.get_text() for page in pymupdf.open(stream=pdf_bytes))


def present(value, text):
    """Readable anywhere, even split by a line break (Word wraps "850917-19-" / "6342")."""
    return re.sub(r"\s+", "", value) in re.sub(r"\s+", "", text)


@pytest.mark.parametrize("name", list(make_docs.DOCS))
def test_redact_all_found_items(docs, name):
    src, expected = docs[name]
    items = find_items(src)
    out = redact(src, items)
    assert verify(src, out, items) == []  # deleted from boxes, nothing else moved, no hidden data
    after = text_of(out)
    leaked = [v for kind, v in expected if kind not in make_docs.GAP_TYPES and present(v, after)]
    assert not leaked, leaked


def test_metadata_with_personal_data_removed(docs):
    src, _ = docs["surat_kelulusan.pdf"]
    assert "Zaleha" in pymupdf.open(stream=src).metadata["author"]  # the demo file really has it
    out = redact(src, find_items(src))
    meta = pymupdf.open(stream=out).metadata
    assert not any(v for k, v in meta.items() if k not in ("format", "encryption"))


def test_unticked_item_is_kept(docs):
    src, _ = docs["surat_kelulusan.pdf"]
    items = find_items(src)
    keep = next(it for it in items if it["text"] == "Nur Syafiqah Hamzah")
    out = redact(src, [it for it in items if it is not keep])
    assert "Nur Syafiqah Hamzah" in text_of(out)
    assert verify(src, out, [it for it in items if it is not keep]) == []


def test_manual_item_including_line_wrap(docs):
    src, _ = docs["surat_kelulusan.pdf"]
    items = find_text(src, "Pengarah") + find_text(src, "03-8912 4455")  # the phone wraps onto the next line
    assert all(it["source"] == "manual" for it in items) and len(items) == 2
    assert len(items[1]["rects"]) == 2  # one box per line
    out = redact(src, items)
    assert verify(src, out, items) == []
    assert "Pengarah" not in text_of(out) and "4455" not in text_of(out)


def test_existing_annotations_removed():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 80), "Laporan kes.", fontsize=11)
    page.add_text_annot((60, 60), "Pemohon: Siti Aminah binti Rahman, 880512-17-5532")  # sticky note
    doc.embfile_add("nota.txt", b"Siti Aminah binti Rahman")
    src = doc.tobytes()
    out = redact(src, find_items(src))
    assert verify(src, out, []) == []
    raw = pymupdf.open(stream=out)
    assert raw[0].first_annot is None and raw.embfile_count() == 0


def test_audit_log_has_no_personal_values(docs):
    src, _ = docs["senarai_kakitangan.pdf"]
    items = find_items(src)
    chosen = [it for it in items if it["type"] != "EMAIL_ADDRESS"]  # reviewer keeps e-mails, say
    out = redact(src, chosen)
    log = audit_log("Senarai - Chan Mei Yee.pdf", src, out, items, {it["id"] for it in chosen}, "Reviewer A",
                    verify(src, out, chosen))
    dumped = json.dumps(log, ensure_ascii=False)
    assert not [it["text"] for it in items if it["text"] in dumped]
    assert "Chan Mei Yee" not in dumped  # file name is fingerprinted too
    assert log["verification"]["passed"]
    assert {i["decision"] for i in log["items"] if i["type"] == "EMAIL_ADDRESS"} == {"kept"}
    assert all(len(i["value_fingerprint"]) == 32 for i in log["items"])


def test_stretched_row_read_as_one_line():
    """Word stretches a justified line that ends in a manual break; its words must still read as one line."""
    doc = pymupdf.open()
    page = doc.new_page()
    for x, word in [(50, "No. 23,"), (200, "Jalan"), (350, "Seroja"), (500, "5")]:
        page.insert_text((x, 80), word, fontsize=11)
    page.insert_text((50, 100), "81300 Skudai", fontsize=11)
    src = doc.tobytes()
    items = find_items(src)
    assert any(it["text"] == "No. 23, Jalan Seroja 5" for it in items), [it["text"] for it in items]
    out = redact(src, items)
    assert verify(src, out, items) == [] and "Seroja" not in text_of(out)
