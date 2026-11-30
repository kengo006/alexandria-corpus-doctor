# Changelog

Versioning note: this project starts at v0.1, matching the convention of its
sibling repos — early versions that work but have not yet survived outside
their home corpus.

## v0.6.1 — 2026-11-30 · Self-tests that fail when a guard is removed

An outside review of v0.6 found two self-tests that still passed with the behaviour they named deleted, and
several places where the documentation said more than the code did. Each fix below was checked the same way:
delete the guard or the behaviour, run `--self-test`, and see a case fail.

- **`repair_wordsplits.py --self-test` puts each case in a file of its own.** On shared lines, the French case
  stopped the initials case through guard 5, so the test passed with guard 6 deleted. It now also checks that
  each guard reports at least one stop, and covers both single-letter rules (`t hose`, `the m`), a short file
  selected with `--file`, and a `--file` that matches nothing: 24 cases. Deleting any of the nine guards,
  either single-letter rule, or any of six file-handling behaviours makes it fail (17 deletions tried).
- **`unglue_words.py --self-test` approves the tokens its guards protect.** The URL and prefix cases were not
  approved, so they stayed unsplit with both guards deleted, and the different-split case used a token the tool
  cannot segment. Each is now approved with the split the tool proposes, so only the guard, or the exact-match
  rule, keeps the line as it was, and the report's "not proposed" counts are checked: 12 cases. Nine deletions
  tried, all caught.
- **The address guard in `unglue_words.py` now covers what v0.6 said it did.** v0.6 missed the name part of an
  e-mail address, URL paths with characters such as `_`, `?` or `%`, URLs whose scheme was more than 48
  characters back, and domains outside twelve listed endings. A token is now left alone after `http://`,
  `https://`, `www.` or `@` with no space in between (within 200 characters), when it is followed by `@`, or when
  it is followed by a dot and letters. The last rule also leaves a glued sentence end (`endofthestory.The`) alone.
- **Guard counts in `repair_wordsplits.py` count only sites that would otherwise have been joined.** v0.6
  counted every possessive `s`, every `1920s` and every in-line hyphen, joinable or not. The single-letter rules
  are reported separately ("not joined by the base rules") instead of under `[left alone]`, which now holds only
  pairs whose halves are both words; `--full` lists all of them.
- **`corpus_health.py` gate 3** counts the characters drawn in GlyphLessFont, as `pdf_risk_probe.py` does since
  v0.6. A file that carries the font and draws nothing with it was counted as carrying an OCR layer, and reported
  as an unhandled dual layer when its text layer looked weak; it is now listed apart and not counted.
- `repair_wordsplits.py --file` also takes files under 500 tokens, and stops when it matches no file. Guard 1 no
  longer copies the whole text before every pair.
- `--deny` and `--approve` files may start with a byte-order mark; a list file that is not UTF-8 stops the run
  with its name. `unglue_words.py --exclude` is repeatable and no longer splits on commas.
- `ligature_and_encoding.py --mixed-script` stops on a folder that does not exist, and labels its offsets as
  character positions.
- `examples/approved_splits.tsv` has one line per token (9); an approval covers every occurrence of its token.
- README: `t hose` is no longer the example of a join (v0.6 stopped making it); the write-back promise names the
  three word-repair tools it covers and says how `add_page_markers.py` and `fix_pipeline.py` rewrite a file; the Quickstart's dry run prints the commonest merges, not every one. `pdf_risk_probe.py`
  states its ClearScan thresholds. LESSONS #20 says "token by token".
- This patch changes behaviour, so it gets a release tag.

## v0.6 — 2026-11-30 · The guards upstream learned, and writing back only what changed

The repair tools were ported from the upstream instance in July and had not followed it since. Upstream kept
meeting joins and splits that make a different real word, and each time added a guard to the tool rather than a
fix to the corpus. This release brings those guards over, with a `--self-test` in each tool built from the cases
that forced them. Each new case was also run against v0.5.2, which fails it as described below.

- **`repair_wordsplits.py`: nine guards** against joins that make a different real word: a spaced apostrophe
  (`one ' s own` → `sown`), a digit on the left (`1920s and` → `1920sand`), a hyphen inside a line
  (`pre-emptively`), a hyphenated right fragment (`the re-contact` → `there-contact`), a foreign-language passage
  (`la raison et les sens` → `lessens`), initials (`H Ennis`), two single letters joined pairwise (`a n d`), a
  letter-spaced run touching a fragment (`hu m a r i rights` → `hu mari`), and named pairs that no rule can tell
  from good joins (`in fractions` → `infractions`; add your own with `--deny`, one pair and its reason per line).
  The report counts what each guard stopped. `--self-test` runs 19 cases; v0.5.2 passes 4, the four repairs.
- **A single letter followed by a word is no longer joined**, even when the letter is not a word: `t hose`,
  `t hat` and `w hen` stay as they are (v0.5.2 joined them). Upstream narrowed this rule after
  `a re-valuation` became `are-valuation`. These sites are not counted under the nine guards; they are listed
  under `[left alone]`, for a human to repair.
- **`repair_wordsplits.py` writes what it reports.** It wrote a file only when a pairwise join happened, so a file
  whose only change was a collapsed display word (`C H A P T E R`) was listed by the dry run and left alone by
  `--apply`. The hyphen branch is gone: it looked hyphenated forms up in a dictionary that holds none, so it never
  fired.
- **`dehyphenate.py`** finds breaks with spaces around the newline (`polit-\n ical`), which the old pattern
  missed; upstream, the old pattern saw about one break in five. A file's own in-line spelling now comes first: a
  book that prints `co-operation` keeps the hyphen where a line breaks inside the word, whatever the corpus
  majority. `--file` (repeatable) and `--deny` are new. `--self-test` runs 11 cases; v0.5.2 passes 5, the
  behaviours that did not change.
- **`unglue_words.py` proposes and no longer cuts on its own.** A wrong segmentation is made of real words
  (LESSONS #15), and length cannot decide it: raising the floor only moves the number the next long word breaks
  through. `--apply` now writes only the splits listed in an `--approve` file (token, split, evidence), and only
  when the proposal is exactly the listed split. Tokens inside URLs, e-mail addresses and domain names are not
  proposed, nor are two-piece splits that start with a common prefix (`counter offensive`). The demo's 15 splits
  are listed in `examples/approved_splits.tsv`, each checked against the synthetic source, and the Quickstart ends
  byte for byte as before.
- **The three repair tools write back only what they changed.** `repair_wordsplits.py` and `unglue_words.py`
  turned CRLF line endings into LF across the whole file, and all three wrote U+FFFD over bytes that were not valid
  UTF-8. Line endings are now kept, and a file that is not valid UTF-8 is skipped. In `repair_wordsplits.py`,
  `--file` is repeatable and a comma is part of the value: file names contain commas, and splitting on them
  selected other files.
- **`pdf_risk_probe.py`, verdict 3.** A GlyphLessFont that is present but draws nothing no longer counts as a
  hidden OCR layer; born-digital files from some layout software carry it on every page. Font names in
  ClearScan's pattern (`Fd<digits>-Identity-H`) now count, for ClearScan files whose producer string does not say
  so. `--self-test` builds four PDFs; v0.5.2 gets two of them wrong. On 40 PDFs sampled from the upstream instance,
  one verdict changed: a file whose 12 fonts all carry ClearScan names.
- **`ligature_and_encoding.py --mixed-script`** lists words that mix Latin with Greek or Cyrillic letters, and
  suggests a Latin reading when every foreign letter is a look-alike (`Τhe` with a Greek Tau). It changes nothing.
  On the upstream instance, 446 of 452 hits are not look-alikes at all, and the six that received a suggestion are
  OCR noise (`onАhe` is "on the"), so each one is checked against the page.
- README: the tool table, the Quickstart's step 3, how the tools write.

## v0.5.2 — 2026-11-05

On Windows, when a tool's output goes to a file or a pipe, Python writes in the system code page (cp1252,
cp950). Ten tools did not set their output encoding, and some of what they print is not in those code pages: a
warning mark, or a file name with an accent (`Rancière` cannot be written in cp950). Measured with the output
redirected, `scan_layer_vs_ocr.py`'s missing-requirement message stopped with `UnicodeEncodeError` under both code
pages, and `corpus_health.py` and `repair_wordsplits.py` did under cp950 on a damaged file with an accented name.

- **All tools now write UTF-8** to stdout and stderr; `extract_disagree.py` and `align_two_witnesses.py` already
  did. `tokenwalk.py` and `ligature_and_encoding.py` set it only when run directly: they are also imported for
  their functions, and importing them leaves the caller's output as it was.
- `extract_disagree.py`'s self-test counts what it skipped, as `scan_layer_vs_ocr.py` does:
  `7 of 7 as expected, 2 skipped`.
- What the tools write changed, so this release gets a tag.

## v0.5.1 — 2026-11-04

A clean-environment install of v0.5, run by following the README word for word, found two things in
`scan_layer_vs_ocr.py`; checking them found a third.

- **It now names every missing requirement in one run.** It needs PyMuPDF, pyspellchecker and the tesseract
  binary, and it looked for them one at a time: without PyMuPDF, the run stopped with Python's
  `ModuleNotFoundError` traceback instead of its own "cannot run" (exit 3), and you learned that pyspellchecker
  and tesseract were missing only after installing PyMuPDF. It now checks all three first and, if any is
  missing, prints them all with how to get each, and exits 3.
- **The self-test's skip lines name what is missing and count what was skipped.** One read
  `skip  end to end (No module named 'pymupdf' not available)`; they now read
  `skip  end to end, 1 check (not installed: PyMuPDF, pyspellchecker, tesseract)`, and the summary ends
  `4 of 4 as expected, 3 skipped`.
- The README says the 290 MB for PyMuPDF was measured with pip; with uv it is about 244 MB.
- The tool's behaviour when a requirement is missing changed, so this release gets a tag.

## v0.5 — 2026-11-02

Three tools that compare one reading of a text with another, from the home corpus. alexandria v4.3 asks for
the comparisons (a control group has to read something different); these are the tools.

- **`extract_disagree.py`** compares your text layer with the PDF read directly, word by word, page by page.
  Where two independent paths agree they are very unlikely to be wrong the same way, so the disagreements are
  the defects, including real-word damage (`modem` for `modern`) that every non-word gate misses. A join that
  is "equal once glued" is classified (glued / split / correct hyphenation) by the corpus's own word
  frequencies, built at run time from `--corpus`. Upstream, against 63 articles with a full human read on
  record, it found 83% of the defects marked "fix"; most misses are in its declared blind spots.
- **`align_two_witnesses.py`** aligns two independent witnesses (two editions, two scans) and lists the
  divergences. A divergence is not a defect: either OCR may be wrong, or the editions may really differ. It
  writes nothing.
- **`scan_layer_vs_ocr.py`** compares a scan's own OCR layer with a fresh tesseract OCR on five pages, and says
  whether to switch to re-OCR (lower by >= 1 point and >= 15%). Calibrated on two scans, one each way.
- Each takes `--self-test`; the scan comparison's builds a synthetic scan with a wrong invisible layer.
- New tools change what the repository does, so this release gets a tag.

## v0.4.1 — 2026-11-02

README only, from a clean-environment install that followed it word for word. The tools are unchanged.

- **Your own corpus**: `export CORPUS_ROOT=/path/...` and POSIX paths are the main example; the Windows `set` line is marked as such.
- **Python**: 3.11, 3.12 and 3.13 are tested (standard library only); systems that only have `python3` should type that.
- **The optional PyMuPDF** is not small: version 2.0 brings in onnxruntime, numpy, networkx and its layout packages, about 290 MB in a fresh virtual environment.
- **`_backup/`**: the repair tools write it in the directory you run them from (or at `--backup`), holding the originals of the files they rewrote; if that directory is under version control, add `_backup/` to its `.gitignore`.

## v0.4 — 2026-09-28

Two lessons from the home corpus, and the gate change the first of them asked for.

- **`corpus_health.py` gate 6 gains a registry of real words** (`GLUE_REAL_WORDS`,
  word → reason, empty by default). Long tokens you have read and judged to be
  real words — a field's technical terms — are excluded from the glue rate;
  every other long token in the same file still counts, and the output prints
  how many were excluded, in how many files. It registers words, never files:
  exempting a file would also hide the day it really does glue. (LESSONS #21: a
  false alarm that had been judged but not recorded kept one book red on every
  run.)
- **LESSONS #22: a defect common enough that the corpus's own dictionary knows
  it.** A repair that decides wordhood from the corpus waves through a broken
  form that several books share; the fix is an oracle the corpus did not build,
  read type by type. From one run: 1,024 occurrences flagged, 111 repaired, and
  the census down by exactly 111.
- LESSONS and README now say twenty-two.

Checked on three synthetic cases before release: with the registry empty the
file stays red; registering the word clears it and reports 30 exclusions;
registering the word while the file also carries an unregistered long token
leaves it red. The Quickstart's gate 6 result is unchanged (6.39 per mille).
This release changes a gate's behaviour, so it gets a release tag.

## v0.3.2 — 2026-09-24

A clean-environment run of the README (fresh clone, empty virtualenv, Python
3.11 and 3.14, CRLF and LF checkouts) reproduced every number in the
Quickstart, and found three things that did not hold; fixing them found a fourth.

- `pdf_risk_probe.py` and `fix_pipeline.py` imported PyMuPDF at the top, so
  without it even `--help` died with `ModuleNotFoundError`. Both now import it
  only when a PDF is actually opened; without it they stop with an install hint
  and exit code 2. For `pdf_risk_probe.py` this is more than politeness: its
  exit code 1 means "at-risk PDF", and a missing dependency must never read as
  a verdict. `pdf_risk_probe.py --help` now prints the usage instead of trying
  to open a file called `--help`.
- `corpus_health.py` gate 5 told every run to use `fix_pipeline.py`, including
  `--no-pdf` runs that have no PDFs to re-extract. It now names
  `repair_wordsplits.py` first (the repair the Quickstart uses), and
  `fix_pipeline.py --pdf` for those who have the source PDFs.
- `corpus_health.py --pdf` without PyMuPDF printed a note, then reported gate 3
  as `OK` and the whole run as `ALL GREEN` with exit code 0: a gate you asked
  for had checked nothing and still passed. It now reports gate 3 as `NOT RUN`,
  the result reads `INCOMPLETE` (never containing the words `ALL GREEN`, so a
  log check for them cannot pass by accident), and the exit code is 1. An empty
  scan and an impossible scan are different results.
- All three tools now import PyMuPDF under its current name, `pymupdf`, and fall
  back to `fitz` only on older releases (PyMuPDF 1.28 warns that `fitz` will be
  removed).
- The README now says which tools need PyMuPDF and how to install it, and how
  to restore the demo corpus after step 3.

This patch changes behaviour, so unlike v0.3.1 it gets a release tag.

## v0.3.1 — 2026-08-11

- README said LESSONS documents "the **twelve** mistakes"; it documents twenty.
  ⚠ The count had drifted *before* today's nineteen→twenty bump, so the tree-wide
  sweep for the old value (`nineteen`) could not see it — a site that drifted
  earlier carries a different number and is invisible to a sweep for the one you
  are replacing. Nor does grouping by noun help here: the README counts
  "mistakes" and LESSONS counts "failures". Reading both files is what found it.
- README now points at this changelog.

**No release tag for this patch.** It carries documentation fixes only and ships
no behaviour change, so the last tagged release remains v0.3. Recorded here so
that the gap between this file and the tag list reads as a decision rather than
an omission.

## v0.3 — 2026-08-11

**One lesson, and it is the one that tells the segmenter when to stop guessing.**

- **New lesson 20 — glued words with a knowable cause.** `unglue_words.py`
  segments a fused token by dictionary probability because the space is normally
  just gone, and nothing in the file records where it stood. One subclass is not
  like that: some layout-aware extractors normalise em and en dashes to ASCII
  hyphens and then drop them at an internal cell boundary, welding the two sides
  into one token. Measured on one 18-page article — 29 em dashes and 58 en
  dashes in a plain text-flow extraction, **zero of either** in the layout-aware
  one, and 6 fused pairs as a result. The true value is still in the PDF, so
  these can be repaired **against the source** rather than inferred; and
  dictionary segmentation is exactly the method whose wrong answers arrive as
  real words (lesson 15). `unglue_words.py` now carries the pointer in its own
  docstring, beside the discipline it qualifies.
- ⚠ **Scope, stated plainly:** the cause is documented, the source-diff repair is
  **not implemented here**. What ships is the lesson and the boundary — which
  fused spans a dictionary should never be the first answer for.
- LESSONS heading and its opening line both move from nineteen to twenty. *(The
  count lives in two places in this file; changing one and not the other is the
  failure this project's own release checklist exists to catch.)*
- 20 lessons, 18 files.

## v0.2 — 2026-07-31

**Two new tools, seven new lessons, and one judgement that reframes the rest.**

- **New** `tokenwalk.py` — the single implementation of adjacent-token joining,
  with `join_pairs_resub_BROKEN` kept **executable** beside it. A rule with no
  runnable counter-example teaches "don't do X" without showing what X does;
  running the module prints the walk converging and `re.sub` returning the
  input unchanged.
- **New** `ligature_and_encoding.py` — ligature expansion, line-end
  dehyphenation, and font-encoding garble detection, **adapted from four
  upstream parsers with attribution** (docling MIT, Kreuzberg MIT, marker
  Apache-2.0, RAGFlow Apache-2.0; licenses verified against each project's
  LICENSE file). Two deviations are ours and are documented at the functions:
  the hyphen must be **attached** to the preceding word (upstream's guard reads
  word tokens, so a line ending in a spaced hyphen joins across and invents a
  word), and garble detection returns a **rate with its denominator** rather
  than a boolean. Thresholds were re-measured rather than carried over:
  upstream flags at 0.5 — 500 permille — while the worst file in this corpus
  sits at 2.458 permille, two hundred times below it. A boolean at the upstream
  threshold reports every one of them as clean.
- **LESSONS #13–#19** — repairing what nobody searches for (the P0/P1/P2
  criterion); eight domain gaps that are one disease; a repair whose wrong
  output is a real word; "new" as a judgement relative to a list; mechanism-side
  versus symptom-side scanning; the self-referential stopping condition; and a
  test runner that skips but reports passing.
- **README**: the governing criterion is stated up front — **findability, not
  correctness**.

## v0.1 — 2026-07-20

First public release. The toolkit as it emerged from a three-day remediation
campaign on a ~530-text scholarly corpus (final state: 519/530 files healthy
and searchable, 0 unrepaired defects, 11 files honestly registered as limited).

- `pdf_risk_probe.py` — six-type intake probe (each type validated against a
  real specimen during the campaign)
- `corpus_health.py` — six-gate corpus health check; every gate built from a
  damage type that had slipped past naive checks
- `dehyphenate.py`, `repair_wordsplits.py`, `unglue_words.py` — the three
  repair tools, one per damage direction (line-break hyphens / extra spaces /
  missing spaces), all corpus-lexicon-driven, dry-run by default
- `fix_pipeline.py` — measure-then-decide escalation ladder (cheap
  re-extraction first, re-OCR queue only on measured failure)
- `add_page_markers.py` — OCR-free page-anchor recovery via running heads +
  LIS, generalized here to a `--file`/`--heads` CLI (the upstream original was
  hard-wired to one book)
- `examples/` — deterministic synthetic demo corpus; two damaged files that
  each fire exactly their own health gate
- `LESSONS.md` — the twelve failures and three laws behind the design

Differences from the upstream production scripts: paths are CLI arguments
instead of constants, all documentation is in English, thresholds are
annotated with their calibration provenance, and one corpus-specific
skip-list became the generic `--exclude` option. Repair criteria are ported
unchanged.
