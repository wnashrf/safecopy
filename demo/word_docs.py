"""Fictional documents exported to PDF by Microsoft Word, to check redaction on PDFs we did not draw ourselves
(Word splits text into pieces, justifies lines, repeats headers/footers, writes its own metadata).
Run on a machine with Word: .venv/Scripts/python -m demo.word_docs
Writes demo/docs/word/*.docx, *.pdf and truth.json, then prints detection results and the redaction check.
"""
import json
import subprocess
from collections import Counter

import pymupdf

from demo.make_docs import OUT
from engine.redact import find_items, redact, verify
from tests.doc_accuracy import measure

WORD = OUT / "word"

STYLE = ("<style>body{font-family:Calibri;font-size:11pt} p{text-align:justify;margin:0 0 8pt 0}"
         "td{font-family:Calibri;font-size:10.5pt;padding:3pt;vertical-align:top}</style>")

LETTER = """
<p style="text-align:right">Ruj. Kami: PPD.BP/700-4/2/118<br>Tarikh: 9 November 2026</p>
<p>Encik Mohamad Hafiz bin Rosli<br>No. 23, Jalan Seroja 5<br>Taman Seroja Indah<br>81300 Skudai, Johor</p>
<p>Tuan,</p>
<p><b>TAWARAN PELANTIKAN SEBAGAI PEMBANTU TADBIR (GRED N19)</b></p>
<p>Dengan hormatnya saya diarah merujuk kepada permohonan tuan bertarikh 2 Ogos 2026 dan temu duga yang telah
diadakan pada 14 Oktober 2026 di Pejabat Pendidikan Daerah Batu Pahat. Sukacita dimaklumkan bahawa tuan,
Mohamad Hafiz bin Rosli (No. Kad Pengenalan: 850917-19-6342), telah dipilih untuk dilantik ke jawatan tersebut
secara tetap dan berpencen, tertakluk kepada syarat-syarat yang dinyatakan dalam lampiran surat ini.</p>
<p>2. Tuan dikehendaki melapor diri kepada Puan Noraini binti Ismail, Ketua Unit Pentadbiran, pada 1 Disember
2026 jam 8.00 pagi. Sila bawa bersama dokumen asal sijil akademik, salinan kad pengenalan dan penyata bank
yang menunjukkan nombor akaun 5621 0844 3390 bagi tujuan pembayaran gaji.</p>
<p>3. Sekiranya tuan mempunyai sebarang pertanyaan, sila hubungi Encik Thanabalan a/l Subramaniam di talian
07-431 2280 atau e-mel thanabalan.s@ppdbp.example. Tuan juga boleh menghubungi beliau melalui telefon bimbit
012-718 4093 pada waktu pejabat.</p>
<p>Sekian, terima kasih.</p>
<p><b>"BERKHIDMAT UNTUK NEGARA"</b></p>
<p>Saya yang menjalankan amanah,</p>
<p><br><b>(NORAINI BINTI ISMAIL)</b><br>Ketua Unit Pentadbiran<br>b.p. Pegawai Pendidikan Daerah Batu Pahat</p>
"""

FORM = """
<p style="text-align:center"><b>BORANG MAKLUMAT PERIBADI PEGAWAI BAHARU</b></p>
<table border="1" cellspacing="0" width="100%">
<tr><td width="35%">Nama penuh</td><td>RAJESWARI A/P KRISHNAN</td></tr>
<tr><td>No. Kad Pengenalan</td><td>920104-20-5518</td></tr>
<tr><td>Tarikh lahir</td><td>04/01/1992</td></tr>
<tr><td>No. Pasport (jika ada)</td><td>A38210457</td></tr>
<tr><td>Alamat kediaman</td><td>Lot 1142, Kampung Parit Haji Ali, 83000 Batu Pahat, Johor</td></tr>
<tr><td>No. telefon bimbit</td><td>016-552 9081</td></tr>
<tr><td>E-mel peribadi</td><td>rajes.krishnan92@mel.example</td></tr>
<tr><td>Bank dan no. akaun gaji</td><td>Bank Simpanan Contoh, akaun 1402 7719 2056 33</td></tr>
</table>
<p></p>
<p><b>Waris untuk dihubungi semasa kecemasan</b></p>
<table border="1" cellspacing="0" width="100%">
<tr><td><b>Nama</b></td><td><b>Hubungan</b></td><td><b>No. telefon</b></td></tr>
<tr><td>Krishnan a/l Muthusamy</td><td>Bapa</td><td>011-2384 6610</td></tr>
<tr><td>Kavitha Devi a/p Krishnan</td><td>Adik</td><td>017-640 3318</td></tr>
</table>
<p></p>
<p>Saya mengaku bahawa maklumat di atas adalah benar.</p>
<p>Tandatangan: ____________________ &nbsp;&nbsp; Tarikh: 20 November 2026</p>
"""

MEMO_PAGE = """
<p><b>{title}</b></p>
<p>Following the meeting on 5 November 2026, Mr. Tan Boon Huat from the finance unit raised a concern that the
payroll extract shared with the vendor still contained staff identity card numbers. One example given was the
record for Wong Mei Ling (IC 011130-17-0287), which appeared in full in the test file sent on 28 October. The
vendor contact, Jessica Lau, confirmed by email (jessica.lau@vendor.example) that the file has been deleted from
their shared folder, and Ms. Lau has been asked to put this in writing.</p>
<p>The committee agreed that every extract leaving the department must first be reviewed. Dr. Ahmad Firdaus
bin Kamarudin will draft the review checklist, and Lim Siew Ling will collect the extracts sent in the past six
months so that each one can be checked. Staff who need help can call the helpdesk at 03-4021 7765 during office
hours. The next review is scheduled for 3 December 2026.</p>
"""

MEMO = (MEMO_PAGE.format(title="1. Payroll extract sent to vendor")
        + "<br style='page-break-before:always'>"
        + MEMO_PAGE.format(title="2. Follow-up actions (repeated for the second page)")
        + "<table border='1' cellspacing='0' width='100%'><tr><td><b>Attendee</b></td><td><b>Unit</b></td></tr>"
          "<tr><td>Tan Boon Huat</td><td>Finance</td></tr><tr><td>Lim Siew Ling</td><td>Administration</td></tr>"
          "<tr><td>Dr. Ahmad Firdaus bin Kamarudin</td><td>IT</td></tr></table>")

# name: (header, footer, html, answer key)
DOCS = {
    "word_surat_tawaran": ("PEJABAT PENDIDIKAN DAERAH BATU PAHAT", "SULIT", LETTER, [
        ("PERSON", "Mohamad Hafiz bin Rosli"), ("MY_ADDRESS", "No. 23, Jalan Seroja 5"),
        ("MY_ADDRESS", "Taman Seroja Indah"), ("MY_ADDRESS", "81300 Skudai"), ("MY_MYKAD", "850917-19-6342"),
        ("PERSON", "Noraini binti Ismail"), ("PERSON", "NORAINI BINTI ISMAIL"), ("MY_BANK_ACCOUNT", "5621 0844 3390"),
        ("PERSON", "Thanabalan a/l Subramaniam"), ("MY_PHONE", "07-431 2280"),
        ("EMAIL_ADDRESS", "thanabalan.s@ppdbp.example"), ("MY_PHONE", "012-718 4093")]),
    "word_borang_peribadi": ("BORANG KP/PEG-01", "Maklumat peribadi: SULIT", FORM, [
        ("PERSON", "RAJESWARI A/P KRISHNAN"), ("MY_MYKAD", "920104-20-5518"), ("DATE_OF_BIRTH", "04/01/1992"),
        ("MY_PASSPORT", "A38210457"), ("MY_ADDRESS", "Lot 1142, Kampung Parit Haji Ali"),
        ("MY_ADDRESS", "83000 Batu Pahat"), ("MY_PHONE", "016-552 9081"),
        ("EMAIL_ADDRESS", "rajes.krishnan92@mel.example"), ("MY_BANK_ACCOUNT", "1402 7719 2056 33"),
        ("PERSON", "Krishnan a/l Muthusamy"), ("MY_PHONE", "011-2384 6610"),
        ("PERSON", "Kavitha Devi a/p Krishnan"), ("MY_PHONE", "017-640 3318")]),
    "word_memo_dalaman": ("Internal memo: data sharing review", "Prepared by: Lim Siew Ling", MEMO, [
        ("PERSON", "Tan Boon Huat"), ("PERSON", "Wong Mei Ling"), ("MY_MYKAD", "011130-17-0287"),
        ("PERSON", "Jessica Lau"), ("EMAIL_ADDRESS", "jessica.lau@vendor.example"), ("PERSON", "Lau"),
        ("PERSON", "Ahmad Firdaus bin Kamarudin"), ("PERSON", "Lim Siew Ling"), ("MY_PHONE", "03-4021 7765")]),
}

# Word via COM: HTML -> .docx with header/footer/page numbers -> PDF (Word's own export)
EXPORT_PS = r"""
$ErrorActionPreference = "Stop"
$word = New-Object -ComObject Word.Application
$word.Visible = $false; $word.DisplayAlerts = 0
try {
  foreach ($job in (Get-Content -Raw -Encoding UTF8 '{jobs}' | ConvertFrom-Json)) {
    $doc = $word.Documents.Open($job.html, $false, $false)
    $doc.SaveAs2($job.docx, 16)
    $sec = $doc.Sections.Item(1)
    $sec.Headers.Item(1).Range.Text = $job.header
    $sec.Footers.Item(1).Range.Text = $job.footer
    $sec.Footers.Item(1).PageNumbers.Add(2) | Out-Null
    $doc.Save()
    $doc.ExportAsFixedFormat($job.pdf, 17)
    $doc.Close($false)
  }
} finally {
  foreach ($d in @($word.Documents)) { $d.Close([ref]0) }  # 0 = discard: a failed run must not leave Word hidden and stuck
  $word.Quit([ref]0)
}
"""


def build():
    WORD.mkdir(parents=True, exist_ok=True)
    jobs = []
    for name, (header, footer, body, _) in DOCS.items():
        html = WORD / f"{name}.html"
        html.write_text(f"<html><head><meta charset='utf-8'>{STYLE}</head><body>{body}</body></html>", encoding="utf-8")
        jobs.append({"html": str(html), "docx": str(WORD / f"{name}.docx"), "pdf": str(WORD / f"{name}.pdf"),
                     "header": header, "footer": footer})
    (WORD / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
    script = WORD / "export.ps1"
    script.write_text(EXPORT_PS.replace("{jobs}", str(WORD / "jobs.json")), encoding="utf-8-sig")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)], check=True)
    for name in DOCS:
        doc = pymupdf.open(WORD / f"{name}.pdf")
        # Word may write the Office user's real name; these are demo files, so refuse rather than keep it
        assert not doc.metadata["author"] and "dc:creator" not in doc.get_xml_metadata(), f"{name}: author in PDF"
    (WORD / "truth.json").write_text(json.dumps({f"{n}.pdf": d[3] for n, d in DOCS.items()}, indent=1,
                                                ensure_ascii=False), encoding="utf-8")


def check():
    for name, (header, footer, _, expected) in DOCS.items():
        pdf = WORD / f"{name}.pdf"
        results, wrong = measure(pdf, expected)
        c = Counter(r for _, _, r in results)
        print(f"\n{name}: found {c['found']}/{len(results)}, partial {c['partial']}, missed {c['missed']}, "
              f"not in text {c['not in extracted text']}, wrong hits {len(wrong)}")
        for kind, value, res in results:
            if res != "found":
                print(f"   {res:22} {kind:16} {value!r}")
        for f in wrong:
            print(f"   wrong hit              {f['type']:16} {f['text']!r}")
        src = pdf.read_bytes()
        items = find_items(src)
        out = redact(src, items)
        problems = verify(src, out, items)
        left = "".join(p.get_text() for p in pymupdf.open(stream=out))
        leaked = [v for _, v in expected if "".join(v.split()) in "".join(left.split())]  # even split by a wrap
        print(f"   redaction check: {'passed' if not problems else problems}; values still readable: {leaked or 'none'}")


if __name__ == "__main__":
    build()
    check()
