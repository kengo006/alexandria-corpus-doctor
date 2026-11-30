# alexandria-corpus-doctor

**Diagnose and repair the text layer of a PDF-derived corpus — because your grep can lie.**
Companion tooling for [alexandria](https://github.com/kengo006/alexandria), a role-based protocol for running a personal research library with AI agents.

<!-- zh-intro -->

[中文簡介](#中文簡介)

<!-- /zh-intro -->

A text file extracted from a PDF can look complete and still be unsearchable:
words split apart by kerning (`polit ical`), sentences glued into single tokens
(`Researchisneededto`), accents systematically misread (`Collège` → `Collége`),
pages that cannot be cited because no anchor survived extraction. Nothing
crashes. The search just returns nothing — and "no results" quietly becomes
"the source doesn't say that." For any workflow where an agent's *negative*
claims matter (citation checking, literature review, RAG), this is the failure
mode that hurts most, because nobody suspects the text layer.

This repo is the toolkit that came out of debugging exactly that, across a real
corpus of ~530 scholarly texts: an intake probe, a six-gate health check, and
statistical repair tools that fix the text using the corpus's own word
frequencies.

<!-- zh-intro -->

## 中文簡介

**診斷並修復由 PDF 抽出的語料文字層，因為你的 grep 可能會說謊。**
這是 [alexandria](https://github.com/kengo006/alexandria) 的配套工具；alexandria 是一套以角色分工、讓 AI 代理協助經營個人研究圖書館的協定。

從 PDF 抽出的文字檔，可能看起來完整，卻搜不到東西：字距（kerning）把單字拆開（`polit ical`），整句黏成單一詞元（`Researchisneededto`），重音被系統性地誤讀（`Collège` → `Collége`），頁面因為抽取後沒有留下任何錨點而無法引用。沒有任何東西當掉，搜尋只是什麼也沒找到，而「找不到」就悄悄變成了「原文沒有這樣說」。凡是在乎代理*否定性*主張的工作流程（引文核對、文獻回顧、RAG），這都是傷害最大的失敗模式，因為沒有人會懷疑文字層。

這個 repo 收錄的，是為了除錯這個問題而做出的工具，在約 530 份學術文本的真實語料上一路修出來：一支入庫探針、一套六道閘的健康檢查，以及利用語料本身的詞頻來修復文字的統計修復工具。

<!-- /zh-intro -->

## How this differs from better parsers

The mainstream answer to bad extractions is a better parser (docling, MinerU,
olmOCR, marker). We tested that road and it did not reach: re-extracting our
damaged files with a modern layout-model parser produced nearly identical
output — because the damage (kerning micro-adjustments, per-character
positioning) lives **in the PDF text layer itself**, and a faithful parser
faithfully reproduces it. Re-OCR from images swaps one disease for another
(word gluing went up 20–80× on born-digital files).

What worked is corpus-statistical repair: **use the library's own word
frequencies to fix the library's own files.** The core criterion is
*morphological possibility*, not frequency ratio — `p eople` merges not because
"people" is common, but because neither "p" nor "eople" is a word, so "p eople"
cannot be a legal two-word sequence. That is what lets it repair `la rge`, where
the prefix is itself a common word and every ratio-based rule fails. (A single
letter followed by a word, `t hose`, is left for a human: from the letters alone
it cannot be told from `a re-valuation`.) No models, no training, no API calls; plain Python. PyMuPDF is optional,
used by `pdf_risk_probe.py`, `fix_pipeline.py`, `extract_disagree.py`,
`scan_layer_vs_ocr.py` and the `--pdf` gate of `corpus_health.py` (`pip install
pymupdf`, or prefix the command with `uv run --with pymupdf`);
`scan_layer_vs_ocr.py` also needs `pyspellchecker` and the `tesseract` binary.
Nothing in the Quickstart needs any of them. It is not small: PyMuPDF 2.0 brings in onnxruntime, numpy,
networkx and its own layout packages, about 290 MB in a fresh virtual
environment with pip (about 244 MB with uv, which does not compile `.pyc` files
by default). `scan_layer_vs_ocr.py` names every missing requirement in one run.

**Python**: 3.11, 3.12 and 3.13 are tested; the tools use the standard library
only. The commands below say `python`; on systems that only have `python3`
(stock Ubuntu, for one), type `python3` instead.

## The tools

| tool | job |
|---|---|
| `pdf_risk_probe.py` | 30-second **intake probe**: classify a PDF into six risk types *before* extraction (broken ToUnicode, per-char layout, legacy OCR, reflow, pure image, healthy); legacy OCR is read from the producer string, text drawn in a hidden-layer font, or ClearScan's font names |
| `corpus_health.py` | **six-gate health check** over the whole corpus: phrase density, accent misreads, hidden OCR layers, page anchors, splitpair rate, glue rate — each gate fires only on true damage |
| `dehyphenate.py` | join end-of-line hyphenations, only when the joined form is corpus-attested (no fabricated words); a file's own in-line spelling (`co-operation`) outranks the corpus majority |
| `repair_wordsplits.py` | repair words split apart (`polit ical`, `p eople`) via the morphological-possibility criterion; nine guards stop joins that would make a different real word (`one ' s own` → `sown`, `in fractions` → `infractions`), and the report counts what each stopped |
| `unglue_words.py` | propose splits for glued spans (`proponentsoftheextendedmind`) via DP segmentation over a clean-file dictionary; applies only the splits you have read and listed (`--approve`) |
| `fix_pipeline.py` | escalation ladder: cheap re-extraction + repair first, *measured*; only files that still fail get queued for re-OCR |
| `tokenwalk.py` | the **single implementation** of adjacent-token joining — and a runnable counter-example (`join_pairs_resub_BROKEN`) showing what `re.sub` does instead |
| `ligature_and_encoding.py` | ligature expansion, line-end dehyphenation, and font-encoding garble detection — **adapted from four upstream parsers** (docling, Kreuzberg, marker, RAGFlow) with attribution and re-measured thresholds — see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md); `--mixed-script` lists words that mix Latin with Greek or Cyrillic look-alikes (`Τhe` with a Greek Tau), for checking against the page |
| `add_page_markers.py` | recover printed page anchors from running heads swept into OCR text (LIS outlier removal, four gates, no fuzzy alignment) |
| `extract_disagree.py` | **two extraction paths, word by word**: your text layer against the PDF read directly; where they disagree is where the defects are, including damage that leaves real words (`modem` for `modern`) |
| `align_two_witnesses.py` | **two independent witnesses** of the same text (two editions, two scans): lists every divergence for a human to settle on the page image; writes nothing |
| `scan_layer_vs_ocr.py` | for a scan that ships its own OCR layer: is that layer worse than a fresh OCR of the page images? five pages decide the extraction route |

All repair tools are dry-run by default, back up before writing, and follow one
discipline: **when unsure, do nothing.** A false repair is worse than a missed
one, and a false page anchor is worse than no anchor. The three word-repair
tools (`repair_wordsplits.py`, `dehyphenate.py`, `unglue_words.py`) write a
file back unchanged except where they repaired it: line endings stay as they
were, and a file that is not valid UTF-8 is skipped rather than rewritten with
replacement characters. Two other tools rewrite a file differently:
`add_page_markers.py --apply` writes it back with LF line endings, and
`fix_pipeline.py` replaces it with a fresh extraction. Most tools carry `--self-test`, a set of cases drawn from the
mistakes each guard exists for.

**The criterion that governs all of them: findability, not correctness.** The
text layer *locates*; the PDF is the authority. So a defect matters when it
stops a content word from being found, and not otherwise — page numbers,
running heads, footnote markers and stop words are **decided not to fix**,
which is a different state from *not yet fixed*. See LESSONS #13; this is the
one judgement that changes what the whole ladder is for.

## Quickstart (2 minutes, synthetic corpus included)

```bash
git clone https://github.com/kengo006/alexandria-corpus-doctor
cd alexandria-corpus-doctor

# 1) diagnose the bundled demo corpus - two files are damaged, each fires its own gate
python corpus_health.py --corpus examples/corpus --no-pdf
#    -> gate 5 RED on wordsplit-damaged.txt (10.3 permille)
#    -> gate 6 RED on glued-damaged.txt    (6.4 permille)

# 2) watch the repairs (dry-run prints the commonest merges per file, and the splits to read)
python repair_wordsplits.py --corpus examples/corpus
python unglue_words.py     --corpus examples/corpus

# 3) apply and re-check (the demo's splits are already read and listed in
#    examples/approved_splits.tsv; on your corpus, you list them after reading)
python repair_wordsplits.py --corpus examples/corpus --apply
python unglue_words.py     --corpus examples/corpus --approve examples/approved_splits.tsv --apply
python corpus_health.py    --corpus examples/corpus --no-pdf
```

The demo corpus is synthetic (an original passage with damage injected by
`examples/make_synthetic.py`, deterministic seed). Note that the repair tools
will *warn you* on it: a three-file dictionary is a toy. Diagnosis is valid
anywhere; the repair criterion earns its statistical footing on a real corpus.
`unglue_words.py` splits nothing without `--approve`: a wrong segmentation is
made of real words, so it proposes and you decide (LESSONS #15). An approval
covers its token wherever it occurs, so the list has one line per token.

Step 3 rewrites the two damaged demo files in place and leaves a `_backup/`
folder where you ran it. To run the Quickstart again, restore the damaged files
with `python examples/make_synthetic.py` (fixed seed, byte-identical output);
`_backup/` can be deleted. On your own corpus, the repair tools write `_backup/`
in the directory you run them from (or wherever `--backup` points), holding the
original of every file they rewrote; if that directory is under version
control, add `_backup/` to its `.gitignore`.

## Your own corpus

The input is a folder tree of `.txt` files, one per source PDF (the same
text-layer convention alexandria uses; page boundaries as `\f` or
`===== page N =====`). Files and directories starting with `_` are ignored.

```bash
export CORPUS_ROOT=/path/to/your/text-layer   # or pass --corpus
# Windows cmd: set CORPUS_ROOT=C:\path\to\your\text-layer

python corpus_health.py --pdf /path/to/your/pdfs      # full check incl. gate 3
python fix_pipeline.py  --pdf /path/to/your/pdfs      # ladder over flagged files
```

**Calibration discipline:** the absolute floors (splitpair ≥ 5‰, glue ≥ 3‰,
single-letter thresholds per language) were calibrated on one ~530-text
Western-language humanities corpus (reference distribution: splitpair median
0.20‰, P95 2.91‰). Run the health check once, *read your own distribution*,
and only then decide what to trust. Gate 1 (phrase density) is
median-relative and adapts to your corpus automatically. When gate 6 flags a
file whose long tokens you have read and found to be real words (a field's
technical terms), record each **word** with its reason in `GLUE_REAL_WORDS` at
the top of `corpus_health.py` — not the file. The gate then excludes those
tokens and prints how many it excluded (LESSONS #21).

## Scope, honestly

- **Latin-script corpora** (English/French/German function-word tables ship;
  the criteria generalize to other Latin-script languages, unverified). CJK
  files are detected and skipped, not processed.
- Dictionaries are **learned from your corpus at runtime** — nothing
  pre-trained ships in this repo, and files never leave your machine.
- The repair tools change files. They back up first, dry-run by default, and
  print what they change (`--preview` in `repair_wordsplits.py` and
  `unglue_words.py` writes the repaired copies for you to read in full) — but
  on your corpus, **read a repaired page before you
  trust a green metric.** That rule is the single most expensive lesson in
  [LESSONS.md](LESSONS.md).

## The battle log

[LESSONS.md](LESSONS.md) documents the twenty-two mistakes that shaped these
tools — circular dictionary contamination (the defect writes itself into the
lexicon used to detect it), the `re.sub` adjacent-pair bug, why "must halve
the metric" is mathematically impossible for mid-band files, and the general
laws they add up to. If you build corpus tooling of your own, start there.

## Part of the alexandria family

- **[alexandria](https://github.com/kengo006/alexandria)** — the protocol: role
  charters, verification gates, and evidence discipline for running a personal
  research library with AI agents. This repo is its corpus-quality layer:
  alexandria's librarian role runs these checks at intake and before release.
- **[alexandria-semantic-recall](https://github.com/kengo006/alexandria-semantic-recall)** —
  the retrieval layer: local, cross-lingual semantic recall over the same text
  layer (recall-only by contract; quotes are always verified against the PDF).

## License

MIT

Release history, and the reasoning behind each change, is in
[CHANGELOG.md](CHANGELOG.md).
