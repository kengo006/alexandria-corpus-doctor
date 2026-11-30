# -*- coding: utf-8 -*-
"""pdf_risk_probe.py — 30-second intake probe for PDF text-layer risk.

Run this BEFORE extracting a PDF into your corpus. A census of ~530 real PDFs
showed that text-layer damage is not a property of *what kind of book* a file
is — it is a property of *how the PDF's text layer was generated*. The same
typesetting software produced both the cleanest and the most fragmented files
in that census. A 30-second probe at intake beats a corpus-wide audit later.

Six verdicts:
  1. broken ToUnicode map   — extraction yields glyph IDs, not readable text
  2. per-character layout   — "D e m o c r a c y": word boundaries unrecoverable
  3. legacy OCR             — ClearScan / Paper Capture / ABBYY / hidden layer
  4. image-text reflow      — report-style layouts; reading order is geometric
  5. pure image             — no usable text layer at all
  6. healthy born-digital   — extract normally

Exit code 0 = healthy (verdict 6); 1 = at-risk (verdicts 1-5); 2 = usage, or
PyMuPDF not installed (a missing dependency must never read as a verdict).

Verdict 3 has three signals: the producer string names an OCR product; text
drawn in GlyphLessFont (the invisible font of a hidden OCR layer); or font
names in Acrobat ClearScan's pattern, `Fd<digits>-Identity-H`, which catch the
ClearScan files whose producer string says something else (an "Image
Conversion Plug-in", for one). The font-name signal fires when the first eight
sampled pages use at least four fonts and at least 80% of them have such
names; a smaller or mixed font set is not flagged by it. A GlyphLessFont that is merely present does not
count: born-digital files from some layout software carry it on every page and
draw nothing with it, and counting its presence called them legacy OCR.

Usage:
  uv run --with pymupdf python pdf_risk_probe.py "<path-to-pdf>"
  uv run --with pymupdf python pdf_risk_probe.py --self-test

Ported from the production tooling of the alexandria librarian role
(https://github.com/kengo006/alexandria). Battle log: LESSONS.md.
"""
import os
import re
import sys
import tempfile
from collections import Counter
# Redirected to a file or a pipe, Python on Windows writes in the code page (cp1252, cp950), which cannot print
# the marks below or an accented file name, and the run dies with UnicodeEncodeError. Write UTF-8 instead.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")


def _fitz():
    """Import PyMuPDF only when a PDF is actually opened, so that `--help` and
    this message work without it installed."""
    try:
        import pymupdf as fitz          # the module's current name
    except ImportError:
        try:
            import fitz                 # PyMuPDF before the rename
        except ImportError:
            sys.stderr.write("pdf_risk_probe.py needs PyMuPDF to read PDFs. Install it with\n"
                             "    pip install pymupdf\n"
                             "or run it without installing:\n"
                             "    uv run --with pymupdf python pdf_risk_probe.py \"<path-to-pdf>\"\n")
            sys.exit(2)
    return fitz


# Function-word tables for a cheap language guess (affects only which
# fragmentation threshold is *reported* — not any repair decision).
EN = set("the of and to in that is was for as with it not on be by this are from at or an".split())
FR = set("le la les des une dans qui pour pas sur est plus par ce cette au aux du ne se".split())
DE = set("der die das und ist nicht von mit dem den des ein eine im für auf als".split())

OCR_FLAGS = ("clearscan", "paper capture", "abbyy", "finereader", "tesseract", "ocrmypdf")
# ClearScan's synthesized fonts: `Fd<serial>-Identity-H`, no subset prefix, no real name.
# Born-digital fonts look like `AVPHNJ+TimesNewRomanPSMT`. This is Acrobat's convention,
# not a fingerprint of OCR in general: it adds a subset to OCR_FLAGS, it does not replace it.
CLEARSCAN_FONT = re.compile(r"^Fd\d+-Identity-H$")


def probe(path):
    doc = _fitz().open(path)
    md = doc.metadata or {}
    prod = ((md.get("producer") or "") + " | " + (md.get("creator") or "")).strip(" |")
    n = doc.page_count
    idx = list(range(0, n, max(1, n // 20)))[:20]          # 20-point sample

    text = "".join(doc[i].get_text("text") for i in idx)
    imgpages = sum(1 for i in idx if doc[i].get_images())
    # Count the characters drawn in GlyphLessFont, not whether the font is there.
    glyph_chars = sum(len(sp["text"].strip())
                      for i in idx[:5]
                      for blk in doc[i].get_text("dict")["blocks"]
                      for ln in blk.get("lines", [])
                      for sp in ln["spans"] if "GlyphLessFont" in sp.get("font", ""))
    glyphless = glyph_chars > 0
    all_fonts = set()
    for i in idx[:8]:
        all_fonts |= {str(f[3]) for f in doc.get_page_fonts(doc[i].number)}
    n_synth = sum(1 for f in all_fonts if CLEARSCAN_FONT.match(f))
    synth_fonts = len(all_fonts) >= 4 and n_synth / len(all_fonts) >= 0.8
    doc.close()

    per_page = len(text) / max(len(idx), 1)
    ctrl = sum(1 for ch in text[:100000] if ord(ch) < 32 and ch not in "\n\r\t\f")
    ctrl_ratio = ctrl / max(min(len(text), 100000), 1) * 100

    toks = re.findall(r"[A-Za-zÀ-ÿ]+", text)
    low = [w.lower() for w in toks]
    c = Counter(low)
    lang = "en"
    if toks:
        en = sum(c[x] for x in EN)
        fr = sum(c[x] for x in FR)
        de = sum(c[x] for x in DE)
        lang = ("fr" if fr >= max(en, de) else "de" if de >= max(en, fr) else "en")
    single = (sum(1 for w in toks if len(w) == 1) / len(toks) * 100) if toks else 0.0

    findings = []
    # 5: pure image
    if per_page < 200:
        findings.append(("5: pure image (no usable text layer)",
                         "run image-side OCR (ocrmypdf / tesseract / RapidOCR); "
                         "page anchors must come from the OCR pass itself"))
    else:
        # 1: broken ToUnicode
        if ctrl_ratio > 0.5:
            findings.append(("1: broken ToUnicode map (extraction yields glyph IDs; "
                             "the page LOOKS fine but the text layer is unreadable)",
                             "do NOT extract directly — go image-side OCR, or find another "
                             "copy of the PDF; re-extracting this one can only yield garbage"))
        # 2: per-character layout
        if single > 30:
            findings.append(("2: per-character positioning ('D e m o c r a c y'; no word boundaries)",
                             "do NOT extract directly — word boundaries are unrecoverable from "
                             "this text layer; go image-side OCR"))
        # 3: legacy OCR
        if any(f in prod.lower() for f in OCR_FLAGS) or glyphless or synth_fonts:
            why = ("producer string" if any(f in prod.lower() for f in OCR_FLAGS)
                   else f"{glyph_chars} characters drawn in GlyphLessFont" if glyphless
                   else f"ClearScan font names ({n_synth} of {len(all_fonts)})")
            findings.append((f"3: legacy OCR product (ClearScan / Paper Capture / ABBYY / hidden layer); signal: {why}",
                             "extract, then ALWAYS run the fragmentation gate (corpus_health.py "
                             "gate 5); above threshold -> re-OCR. GlyphLessFont = hidden OCR "
                             "layer; only DUAL layers are dangerous (see corpus_health gate 3)"))
        # 4: image-text reflow — reported only when 1-3 are absent (scanned files
        # have images on every page anyway, so this would false-positive on them)
        if not findings and imgpages >= len(idx) * 0.7 and per_page > 800:
            findings.append(("4: image-text reflow (report-style layout; reading order is "
                             "geometric, not logical)",
                             "use a layout-model extractor (e.g. docling), then spot-check "
                             "2-3 pages for reading-order coherence"))

    # Post-extraction single-letter-rate thresholds by language. French runs a
    # high baseline because of l'/d' elisions. Calibrated on one ~530-text
    # Western-language humanities corpus — read your own distribution first.
    thr = {"en": "en: >5.5% investigate, >8% fail",
           "fr": "fr: >11% investigate, >13% fail (l'/d' elisions raise the baseline)",
           "de": "de: >6% investigate, >9% fail"}[lang]

    print(f"file    : {path}")
    print(f"pages   : {n} | sampled {len(idx)} | {per_page:,.0f} chars/page")
    print(f"producer: {prod[:90] or '(none)'}")
    print(f"language: {lang} | single-letter rate {single:.2f}% | control chars {ctrl_ratio:.2f}%")
    print(f"fonts   : {len(all_fonts)} | ClearScan-style names {n_synth} | characters in GlyphLessFont {glyph_chars}")
    if not findings:
        print("\nverdict : 6: healthy born-digital -> extract normally")
        print(f"post-extraction gate: single-letter thresholds ({thr})")
        return 0
    print(f"\nverdict : {'; '.join(f[0] for f in findings)}")
    for name, act in findings:
        print(f"  - {name}\n    action: {act}")
    print(f"post-extraction gate: single-letter thresholds ({thr})")
    return 1


def _fixture(path, kind):
    """A four-page PDF in one of four shapes, built with PyMuPDF's base-14 fonts and then renamed."""
    fitz = _fitz()
    body = "The argument of this chapter is that a text layer can be checked before it is trusted. " * 6
    doc = fitz.open()
    for _ in range(4):
        pg = doc.new_page()
        pg.insert_text((50, 80), " " if kind == "glyphless-unused" else body[:90], fontname="helv", fontsize=10)
        pg.insert_text((50, 100), body[90:180], fontname="tiro", fontsize=10)
        pg.insert_text((50, 120), body[180:270], fontname="cour", fontsize=10)
        pg.insert_text((50, 140), body[270:360], fontname="tiro", fontsize=11)
        pg.insert_text((50, 160), body[360:450], fontname="hebo", fontsize=10)
    names = {}
    for pg in doc:
        for f in pg.get_fonts():
            if kind in ("glyphless-unused", "glyphless-drawn") and f[3] == "Helvetica":
                names[f[0]] = "GlyphLessFont"
            elif kind == "clearscan":
                names[f[0]] = f"Fd{100 + f[0]}-Identity-H"
    for xref, new in names.items():
        doc.xref_set_key(xref, "BaseFont", "/" + new)
    doc.save(path)
    doc.close()


def self_test():
    cases = [("healthy", 0), ("glyphless-unused", 0), ("glyphless-drawn", 1), ("clearscan", 1)]
    res = []
    with tempfile.TemporaryDirectory() as tmp:
        for kind, want in cases:
            p = os.path.join(tmp, kind + ".pdf")
            _fixture(p, kind)
            with open(os.devnull, "w", encoding="utf-8") as null:
                old, sys.stdout = sys.stdout, null
                try:
                    got = probe(p)
                finally:
                    sys.stdout = old
            res.append((f"{kind}: exit {want}", got == want, f"got {got}"))
    for name, ok, detail in res:
        print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"  ({detail})"))
    bad = sum(1 for _, ok, _ in res if not ok)
    print(f"{len(res) - bad} of {len(res)} as expected. Range: these cases only.")
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0 if len(sys.argv) >= 2 else 2)
    if sys.argv[1] == "--self-test":
        sys.exit(self_test())
    sys.exit(probe(sys.argv[1]))
