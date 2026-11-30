# -*- coding: utf-8 -*-
"""repair_wordsplits.py — repair words split apart inside the text layer.

The disease: PDF kerning micro-adjustments and stylized initials make one word
arrive as two tokens. Two shapes:
  A  single-letter prefix : `p eople` / `t hese` / `D emocracy` (stylized
                            initials; chapter titles and running heads)
  B  mid-word split       : `polit ical` / `Fou cault` / `dif ference` (kerning)
Exact phrase grep fails (`political` never matches `polit ical`) and the
embedding of that span degrades too.

THE CRITERION IS MORPHOLOGICAL POSSIBILITY, NOT FREQUENCY RATIO:
  merge(a,b) holds iff  (1) `ab` is a common word in YOUR corpus (>= 20), and
                        (2) a or b is NOT itself a word -> the sequence "a b"
                            cannot be a legal two-word sequence
  `p eople` -> neither "p" nor "eople" is a word -> merge.
  `a round` -> both are words -> LEAVE IT.
  A single letter followed by a word of your corpus is left alone, even when
  the letter is not a word: `t hose`, `t hat`, `w hen` stay as they are (when
  `hose`, `hat`, `hen` are words in your corpus), as `a re-valuation` does.
  Upstream narrowed this after `a re-valuation` became `are-valuation`; v0.5.2
  and earlier joined `t hose` into `those`. These sites are not one of the nine
  guards below; the report lists them separately, under "not joined by the base
  rules", for a human to repair.
  Frequency-ratio criteria (freq[ab] > 3*freq[a]) necessarily fail on cases
  like `la rge` / `p eople` where the prefix is itself a common word — that is
  exactly why the standard approach cannot repair them.

THE GUARDS. Every wrong join this tool can make produces a real word (LESSONS
#15), so no downstream gate will ever flag it. Each guard below exists because
the upstream instance made that wrong join, and each one counts the sites it
stopped that would otherwise have been joined, printed at the end: "more
conservative" and "blocked a legitimate repair" look identical in a report that
only counts merges.
  1 apostrophe, also when spaced: `one ' s own` must not become `one ' sown`
  2 digit on the left: `1920s and` is `s` + `and` to a letters-only tokenizer
  3 a hyphen with no break evidence: `pre-emptively` is printed that way
  4 the right fragment carries a hyphen and the left is a word: `the re-contact`
  5 foreign-language context: `la raison et les sens` is French, not `lessens`
  6 initials: `Arie W.` and `H Ennis` are names, not fragments
  7 two single letters are never joined pairwise (letter-spaced words are
    collapsed as a whole run, or not at all)
  8 a letter-spaced run touching a short lowercase fragment is left alone:
    `hu m a r i rights` is `human rights` broken twice, not `hu mari`
  9 named pairs (DENY_JOIN, plus --deny files): `in fractions` is not
    `infractions`, and nothing mechanical tells the two apart from
    `in formation` -> `information`

Discipline: when unsure, do nothing (`a round` / `in to` stay). After applying,
re-run corpus_health.py AND read a few repaired pages with your own eyes —
metrics going green does not prove the text reads correctly.

Usage:
  python repair_wordsplits.py --corpus <txt-root> [--apply] [--file <substr>]...
                              [--deny <file>]... [--preview <dir>] [--backup <dir>]
                              [--full]
  python repair_wordsplits.py --self-test
  --file selects files by substring of the path, bypassing the file-level
  threshold and the 500-token minimum (already-half-repaired files are
  otherwise a blind spot: 13 `demo cratic` sites once hid below the floor).
  Repeat it for several files; a comma is part of the value, because file
  names contain commas. A --file that matches no file stops the run.
  --deny adds named pairs, one per line: left<TAB>right<TAB>why. The why is
  required: an entry nobody can check is an entry nobody can remove.
  --preview writes repaired copies elsewhere so you can read BEFORE applying.
  --full lists every blocked pair instead of the top 25 per guard, and every
  ambiguous pair instead of the first four per file.

Files are written back byte for byte except where a join removes a separator:
line endings are kept as they were (CRLF stays CRLF), and a file that is not
valid UTF-8 is skipped rather than rewritten with replacement characters.

CORPUS_ROOT env var is honored when --corpus is omitted.

Ported from the production tooling of the alexandria librarian role
(https://github.com/kengo006/alexandria). Battle log: LESSONS.md.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter

# DO NOT scan adjacent pairs with re.sub. re.sub consumes matches left to
# right: in `Michel Fou cault` it first matches "Michel Fou" (no merge) and
# CONSUMES "Fou" — so "Fou cault", the pair that should be checked, never gets
# looked at. Symptom: single-letter-prefix cases repair fine (a single letter
# cannot be the second element, so the previous word cannot steal it) while
# mid-word splits repair at exactly zero. Correct approach: positional,
# token-by-token evaluation.
TOKEN = re.compile(r"[A-Za-z]+")

# "Is a word" = DOCUMENT FREQUENCY (DF), not total count. Split fragments
# (`polit` / `ical` / `Fou` / `cault`) occur dozens of times in each damaged
# file, so their total counts pass any threshold — but they live in only a few
# files, while real words spread across the corpus. DF separates the two.
# (This lesson was bought twice; see LESSONS.md #6.)
WORD_MIN_DF = 0.06      # appears in >= 6% of dictionary-source files
MERGE_MIN = 20
REAL_1LETTER = {"a", "i"}
CLEAN_MAX_SP = 2.0      # only files with splitpair < this feed the dictionary

# Guard 8 needs to tell a real two-letter word from a fragment. A closed list,
# on purpose: fragments such as `hu` or `ty` pass a frequency test precisely
# because the damage repeats them across the corpus.
SHORT_REAL = {
    "ad", "ah", "al", "am", "an", "as", "at", "be", "by", "cf", "do", "ed", "eg", "eh", "go", "ha", "he",
    "hi", "ie", "if", "in", "is", "it", "lo", "me", "mr", "ms", "my", "no", "of", "oh", "ok", "on",
    "or", "ox", "pp", "so", "st", "to", "up", "us", "vs", "we", "ye",
}

# Guard 9. Joins that are mechanically identical to good ones (both halves
# words, the joined form overwhelmingly common) and wrong only in meaning.
# There is no rule for this family, so the list grows one entry at a time,
# each with what the text actually said. Keys are lowercase.
DENY_JOIN = {
    ("in", "fractions"): "`in fractions of a second` -> `infractions`",
    ("to", "ward"): "`to ward off` -> `toward off`",
    ("a", "rousing"): "`after a rousing speech` -> `arousing`",
    ("a", "gnostic"): "`not himself a gnostic` -> `agnostic`, the opposite",
    ("in", "corruptible"): "`in corruptible flesh` -> `incorruptible`, the opposite",
}

# Guard 5. Foreign passages sit inside English books one paragraph at a time,
# so a per-file language check cannot see them. Two windows: a wide one for a
# quoted passage, a narrow one for a foreign title inside an English sentence
# (the wide window drowns it in English). "Not fewer foreign than English
# function words" rather than "more": quoted passages carry English editorial
# words, and the two errors are not symmetric — a missed block adds a defect,
# a needless block leaves one site as it was.
FOREIGN_WIN, FOREIGN_NARROW, FOREIGN_MIN = 160, 40, 2
_FW_EN = set("the of and to in that is was for as with it not on be by this are from at "
             "or an he she they we you his her their our but if then than when which "
             "have has had been will would can could should may might do does did".split())
_FW_XX = set(
    # fr
    "le la les des une dans qui pour pas sur est plus par ce cette au aux du ne se "
    "elle il ils elles mais ou où sans sous chez leur leurs cela dont ainsi tout "
    "toute nous vous je tu on et en avec comme entre "
    # de
    "der die das und ist nicht von dem den des ein eine im für auf als zu mit sich "
    "auch nur noch aber oder wie wenn dass ihr ihre sein seine man dann doch schon "
    # es / it / la
    "el los las una por con para como más pero sus este esta que se lo del al "
    "che di il un per non sono nel alla della cum sed non est quod qui quae".split())

# Hyphens come in many Unicode flavors: U+2011 NON-BREAKING HYPHEN looks
# identical to ASCII "-" but is a different codepoint (1,086 occurrences in one
# file taught us this). Enumerating literal strings WILL miss variants —
# normalize first, then classify.
HYPHENS = "‐‑‒–—­-"
SOFT_HYPHEN = chr(0xAD)

BASE_RULES = ["single letter after a word", "single letter before a word"]
GUARDS = ["1 apostrophe (also spaced)", "2 digit on the left", "3 hyphen without break evidence",
          "4 right fragment hyphenated, left is a word", "5 foreign-language context",
          "6 initials", "7 two single letters", "8 letter-spaced run touching a fragment",
          "9 named pair (deny list)"]


def walk_txt(root):
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if not d.startswith("_")]
        for fn in fns:
            if fn.lower().endswith(".txt") and not fn.startswith("_"):
                yield os.path.join(dp, fn)


def rd(p):
    """Lenient read for counting words: a bad byte costs one token, not the file."""
    return open(p, "rb").read().decode("utf-8", "replace").replace("\r\n", "\n")


def rd_exact(p):
    """Strict read for files that may be written back: no newline translation and no
    replacement characters, so writing the result back changes only what a join changed.
    Returns None if the file is not valid UTF-8."""
    try:
        return open(p, "rb").read().decode("utf-8")
    except UnicodeDecodeError:
        return None


def write_exact(path, text):
    with open(path, "wb") as fh:
        fh.write(text.encode("utf-8"))


def load_deny(paths):
    deny = dict(DENY_JOIN)
    for path in paths or []:
        try:
            lines = open(path, encoding="utf-8-sig").read().splitlines()   # -sig: a BOM is not part of line 1
        except UnicodeDecodeError:
            sys.exit(f"{path}: not valid UTF-8")
        for n, line in enumerate(lines, 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 3 or not parts[0].strip() or not parts[1].strip() or not parts[2].strip():
                sys.exit(f"{path}:{n}: expected left<TAB>right<TAB>why, got {line!r}")
            deny[(parts[0].strip().lower(), parts[1].strip().lower())] = parts[2].strip()
    return deny


def _foreign_score(text, at, half):
    toks = [x.lower() for x in re.findall(r"[^\W\d_]+", text[max(0, at - half):at + half])]
    xx = sum(1 for x in toks if x in _FW_XX)
    return xx >= FOREIGN_MIN and xx >= sum(1 for x in toks if x in _FW_EN)


def context_is_foreign(text, at):
    return _foreign_score(text, at, FOREIGN_WIN) or _foreign_score(text, at, FOREIGN_NARROW)


def build_freq(root):
    """Learn the dictionary FROM HEALTHY FILES ONLY.
    First-run lesson: learning from the whole corpus lets fragments
    (`polit`/`ical`) accumulate into "words", and then criterion (2) —
    "both sides are words, leave it" — blocks exactly the merges that matter
    (27 `polit ical` sites in one file, all skipped). THE DEFECT WRITES ITSELF
    INTO THE DICTIONARY. Two passes: rough corpus-wide counts to estimate each
    file's splitpair, then rebuild counts from clean files only."""
    rough = Counter()
    allf = []
    for p in walk_txt(root):
        allf.append(p)
        rough.update(w.lower() for w in re.findall(r"[A-Za-z]+", rd(p)))

    def sp_of(s, fr):
        t = re.findall(r"[A-Za-z]+", s)
        if len(t) < 500:
            return 0.0
        n = sum(1 for a, b in zip(t, t[1:])
                if len(a + b) >= 5 and fr[(a + b).lower()] >= 30
                and fr[(a + b).lower()] > 3 * max(fr[a.lower()], fr[b.lower()]))
        return n / len(t) * 1000

    clean = Counter()
    df = Counter()               # document frequency: how many clean files carry the word
    n_src = 0
    for p in allf:
        s = rd(p)
        if len(re.findall(r"[一-鿿]", s)) > len(s) * 0.05:
            continue
        if sp_of(s, rough) < CLEAN_MAX_SP:
            ws = [w.lower() for w in re.findall(r"[A-Za-z]+", s)]
            clean.update(ws)
            df.update(set(ws))
            n_src += 1
    print(f"  dictionary sources: {n_src}/{len(allf)} files (clean only)")
    return clean, df, n_src, allf


def main(argv=None):
    ap = argparse.ArgumentParser(description="Repair words split apart in the text layer")
    ap.add_argument("--corpus", default=os.environ.get("CORPUS_ROOT"))
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    ap.add_argument("--file", action="append", default=None,
                    help="substring of a file's path; only matching files, threshold bypassed. "
                         "Repeat for several; a comma is part of the value")
    ap.add_argument("--deny", action="append", default=None,
                    help="file of named pairs never to join: left<TAB>right<TAB>why per line")
    ap.add_argument("--preview", default=None,
                    help="write repaired copies to this dir instead of applying (READ THEM)")
    ap.add_argument("--backup", default=os.path.join("_backup", "repair_wordsplits"))
    ap.add_argument("--full", action="store_true", help="list every blocked pair")
    ap.add_argument("--self-test", action="store_true", help="run the built-in cases and exit")
    args = ap.parse_args(argv)
    if args.self_test:
        sys.exit(self_test())
    if not args.corpus or not os.path.isdir(args.corpus):
        ap.error("--corpus <dir> is required (or set CORPUS_ROOT)")
    deny = load_deny(args.deny)
    only = [x.strip().lower() for x in (args.file or []) if x.strip()]

    print("building corpus dictionary...", flush=True)
    freq, df, n_src, allf = build_freq(args.corpus)
    print(f"  {len(freq):,} word types\n", flush=True)
    if n_src < 20:
        print("WARNING: fewer than 20 clean dictionary-source files. The repair criterion")
        print("depends on a real corpus to learn from; on a tiny corpus, do not trust it.")

    def is_word(x):
        """DF criterion: real words spread across the corpus; split fragments
        live only in the few damaged files."""
        x = x.lower()
        if len(x) == 1:
            return x in REAL_1LETTER
        return df[x] / max(n_src, 1) >= WORD_MIN_DF

    # MEASUREMENT dictionary = whole corpus (comparable with corpus_health);
    # REPAIR criterion uses the clean dictionary above.
    gfreq = Counter()
    for p in allf:
        gfreq.update(w.lower() for w in re.findall(r"[A-Za-z]{2,}", rd(p)))

    def splitpair(s):
        t = re.findall(r"[A-Za-z]+", s)
        if len(t) < 500:
            return None
        n = sum(1 for a, b in zip(t, t[1:])
                if len((a + b)) >= 5 and gfreq[(a + b).lower()] >= 30
                and gfreq[(a + b).lower()] > 3 * max(gfreq[a.lower()], gfreq[b.lower()]))
        return n / len(t) * 1000

    targets = []
    n_selected = 0
    for p in allf:
        rel = os.path.relpath(p, args.corpus)
        if only and not any(x in rel.lower() for x in only):
            continue
        s = rd(p)
        if len(re.findall(r"[一-鿿]", s)) > len(s) * 0.05:
            continue
        sp = splitpair(s)
        # --file bypasses the floor: files already repaired below 5 permille
        # are otherwise a permanent blind spot for their remaining sites. It also
        # takes files under 500 tokens, which have no splitpair rate at all.
        if only:
            n_selected += 1
            targets.append((sp if sp is not None else 0.0, p, rel))
        elif sp is not None and sp >= 5.0:
            targets.append((sp, p, rel))
    if only and not n_selected:
        sys.exit(f"--file matched no file: {args.file}")
    targets.sort(reverse=True)
    print(f"targets: {len(targets)} files ({'APPLY' if args.apply else 'dry-run'})\n")

    blocked = {g: Counter() for g in GUARDS}
    held = {r: Counter() for r in BASE_RULES}
    grand = Counter()
    for sp0, p, rel in targets:
        s = rd_exact(p)
        if s is None:
            print(f"  skipped (not valid UTF-8; would be rewritten with replacement characters): {rel}")
            grand["skipped"] += 1
            continue
        stat = Counter()
        examples = Counter()
        skipped = Counter()

        def collapse_runs(text):
            """Letter-spaced display words (`C H A P T E R`) must be collapsed
            as a WHOLE RUN, never pairwise: pairwise merging yields `CH AP TE R`,
            and `ch`/`ap` — accumulated corpus-wide from headings — would pass
            the dictionary test (the circular-contamination trap again)."""
            out, n = [], 0
            pos = 0
            toks = list(TOKEN.finditer(text))
            i = 0
            while i < len(toks):
                j = i
                while (j + 1 < len(toks) and len(toks[j].group(0)) == 1
                       and len(toks[j + 1].group(0)) == 1
                       and text[toks[j].end():toks[j + 1].start()] == " "):
                    j += 1
                if j - i + 1 >= 4:                       # >= 4 single letters = display word
                    run = "".join(t.group(0) for t in toks[i:j + 1])
                    # Guard 8: a short lowercase fragment right next to the run means the
                    # word extends past it (`hu m a r i rights`); collapsing would build
                    # `hu mari`, which the dictionary accepts because damage repeats it.
                    prev = (toks[i - 1].group(0) if i > 0
                            and text[toks[i - 1].end():toks[i].start()] == " " else "")
                    nxt = (toks[j + 1].group(0) if j + 1 < len(toks)
                           and text[toks[j].end():toks[j + 1].start()] == " " else "")
                    if any(len(t) == 2 and t.islower() and t not in SHORT_REAL for t in (prev, nxt)):
                        if freq[run.lower()] >= MERGE_MIN:          # count only what would have been collapsed
                            blocked[GUARDS[7]][f"{prev}|<{' '.join(t.group(0) for t in toks[i:j + 1])}>|{nxt}"] += 1
                        i = j + 1
                        continue
                    if freq[run.lower()] >= MERGE_MIN:   # collapse only into a real word
                        out.append(text[pos:toks[i].start()])
                        out.append(run)
                        pos = toks[j].end()
                        n += 1
                        examples[f"<{' '.join(t.group(0) for t in toks[i:j+1])}> -> {run}"] += 1
                    i = j + 1
                else:
                    i += 1
            out.append(text[pos:])
            return "".join(out), n

        def classify_sep(sep):
            """Return (processable?, contains-hyphen?). Normalize all hyphen
            variants to '-' and all whitespace to ' ' BEFORE judging. Key field
            observation: much line-break splitting arrives as "newline PLUS one
            extra space" (`Sci\\n ence` / `philosophi-\\n cal`) — tools that
            expect exactly `word-\\nword` or `word\\nword` miss all of it.

            Guard 3: a hyphen is evidence of a line-break split only when the
            separator also holds whitespace or a soft hyphen. `pre-emptively`
            (nothing around the hyphen) is printed that way; `discrimi- nated`
            is a break the extractor folded into a space. The normalization
            above erases exactly that difference, so it is read first. A soft
            hyphen (U+00AD) is never punctuation, only a permitted break.
            Returns (processable, guard 3 applies)."""
            break_evidence = any(c in " \t\n\r" for c in sep) or SOFT_HYPHEN in sep
            norm = "".join("-" if c in HYPHENS else (" " if c in " \t\n\r" else c) for c in sep)
            norm = re.sub(r" +", " ", norm)
            if norm.strip("-") not in ("", " "):
                return False, False
            if "-" in norm and not break_evidence:
                return False, True
            return (norm in ("", " ", "-", " -", "- ", " - ")), False

        def repair_once(text):
            toks = list(TOKEN.finditer(text))
            merges = []            # (start, end, replacement)
            i = 0
            while i < len(toks) - 1:
                m1, m2 = toks[i], toks[i + 1]
                sep = text[m1.end():m2.start()]
                if len(sep.replace("\r\n", "\n")) > 4:
                    i += 1; continue
                ok, g3 = classify_sep(sep)
                if not ok and not g3:
                    i += 1; continue
                a, b = m1.group(0), m2.group(0)
                j = (a + b).lower()
                aw, bw = is_word(a), is_word(b)
                # Third layer of contamination defense (bought with 13 missed
                # `demo cratic` sites): `cratic` fragments spread across 40+
                # damaged files, so even DF got polluted. When both sides pass
                # the word test, still merge if the joined form OVERWHELMS the
                # weaker fragment (>10x): democratic 21,537 vs cratic 147 = 146x.
                # Legal pairs (in to / a round / can not) have joined forms in
                # the same league as their parts and never trigger this.
                overwhelming = freq[j] > 10 * min(freq[a.lower()], freq[b.lower()])
                base = freq[j] >= MERGE_MIN and (not (aw and bw) or overwhelming)
                # Guard 1: the s of `the author's own` must not merge forward — and
                # extraction often spaces the apostrophe (`one ' s own`), so look past
                # the spaces (a short window: slicing the whole prefix for every pair
                # makes a long file quadratic). Measured upstream, every join this
                # blocked was a possessive turned into a real word (`sown`, `sand`).
                back = text[max(0, m1.start() - 64):m1.start()].rstrip(" \t")
                if g3:
                    why = GUARDS[2]
                elif back and back[-1] in "'’":
                    why = GUARDS[0]
                # Guard 2: the tokenizer drops digits, so `1920s and` reads as `s` + `and`.
                elif m1.start() > 0 and text[m1.start() - 1].isdigit():
                    why = GUARDS[1]
                # Guard 4: `the re-contact` -> `there-contact`. A hyphen right after the
                # second token makes it a prefix, not a fragment. Only when the left
                # token is a word and the separator holds no line break: a break is
                # itself the evidence (`com<NL>pliant`), whatever follows.
                elif (aw and "\n" not in sep and "\r" not in sep
                        and m2.end() < len(text) and text[m2.end()] in HYPHENS):
                    why = GUARDS[3]
                elif not base:
                    why = None
                elif len(b) == 1 and aw:
                    why = BASE_RULES[0]                               # Robert E / of T
                elif len(a) == 1 and len(b) == 1:
                    why = GUARDS[6]                                   # a n d / T h e
                elif len(a) == 1 and bw:
                    why = BASE_RULES[1]                               # B and / t hose
                elif (len(b) == 1 and b.isupper()) or (len(a) == 1 and a.isupper() and b[:1].isupper()):
                    why = GUARDS[5]                                   # Arie W / H Ennis
                elif (a.lower(), b.lower()) in deny:
                    why = GUARDS[8]
                elif context_is_foreign(text, m1.start()):
                    why = GUARDS[4]
                else:
                    why = None
                # Count a stop only where the pair would otherwise have been joined:
                # a possessive `s` before `book` is not a stop when `sbook` is no word.
                if base and why is not None:
                    (blocked[why] if why in blocked else held[why])[f"{a}|{b} -> {j}"] += 1
                if base and why is None:
                    merges.append((m1.end(), m2.start(), ""))
                    stat["merged"] += 1
                    examples[f"{a}[{sep.replace(chr(13), '').replace(chr(10), '<NL>')}]{b} -> {j}"] += 1
                    i += 2
                    continue
                if why is not None:
                    i += 1; continue
                if freq[j] >= MERGE_MIN:
                    skipped[f"{a}|{b}"] += 1
                i += 1
            for st, en, repl in reversed(merges):
                text = text[:st] + repl + text[en:]
            return text, len(merges)

        new, n_run = collapse_runs(s)       # collapse display words first, then pairs
        for _ in range(4):                  # iterate to fixpoint (merges expose new pairs)
            new, n = repair_once(new)
            if n == 0:
                break
        stat["runs"] = n_run
        sp1 = splitpair(new.replace("\r\n", "\n"))
        grand["merged"] += stat["merged"]
        grand["runs"] += n_run
        grand["files changed"] += new != s
        print(f"  {sp0:6.2f} -> {(sp1 if sp1 is not None else -1):6.2f} permille  "
              f"merged {stat['merged']:>5}  display {stat.get('runs', 0):>3}  "
              f"ambiguous {sum(skipped.values()):>5}  {os.path.basename(rel)[:38]}")
        for k, v in examples.most_common(5):
            print(f"        {v:>4}x  {k}")
        if skipped:
            shown = skipped.most_common(None if args.full else 4)
            more = "" if args.full or len(skipped) <= 4 else f"  ... {len(skipped) - 4} more (--full)"
            print(f"        [left alone] {'  '.join(f'{k}({v})' for k, v in shown)}{more}")
        if args.preview:
            os.makedirs(args.preview, exist_ok=True)
            write_exact(os.path.join(args.preview, os.path.basename(rel)), new)
        elif args.apply and new != s:
            # Write whenever the content changed. This used to require a pairwise
            # merge, so a file whose only change was a collapsed display word was
            # reported in the dry run and silently left alone on --apply.
            b = os.path.join(args.backup, rel)
            os.makedirs(os.path.dirname(b), exist_ok=True)
            if not os.path.exists(b):
                shutil.copy2(p, b)
            write_exact(p, new)

    print(f"\ntotal merges: {grand['merged']:,}  display words: {grand['runs']:,}  "
          f"files changed: {grand['files changed']:,}"
          + (f"  skipped (not UTF-8): {grand['skipped']}" if grand["skipped"] else ""))
    print("sites that would have been joined, and were not:")
    for label, c in [(f"guard {g}", blocked[g]) for g in GUARDS] + \
                    [(f"not joined by the base rules: {r}", held[r]) for r in BASE_RULES]:
        print(f"  {label}: {sum(c.values())} at {len(c)} distinct pairs")
        for k, v in c.most_common(None if args.full else 25):
            print(f"       {v:>4}x  {k}")
        if not args.full and len(c) > 25:
            print(f"       ... {len(c) - 25} more (--full lists them)")
    if args.apply:
        print(f"backups: {args.backup}")
    else:
        print("[dry-run] nothing written.")


# ---------------------------------------------------------------------------
# Self-test: a synthetic corpus with one case per guard, plus the repairs the
# guards must not stop. Word frequencies are planted so that each guard has a
# wrong join to stop (the dictionary would accept every one of them). Cases are
# drawn from wrong joins the upstream instance actually made. Each case sits in
# a file of its own: on shared lines, one guard's context (a French line) can
# stop the case written for another, and the test would pass with that other
# guard deleted.
# ---------------------------------------------------------------------------
_VOCAB = ("political people democracy democratic sown sand preemptively discriminated there are "
          "lessens toward infractions arousing chapter mari nd hennis guardrail those hose "
          "the of and to in that is was for as with it not on be by this from at or an he his her").split()
_FILLER = ("the people of the democracy were political and the democratic people said that it was "
           "for them to be with it on this and that from the start or at the end").split()


def _clean_text(k):
    words = []
    for r in range(40):
        words.extend(_VOCAB)
        words.extend(_FILLER[(r + k) % len(_FILLER):] + _FILLER[:(r + k) % len(_FILLER)])
    return " ".join(words) + "\n"


_PAD = " ".join(_FILLER * 30)
# name: (line in the damaged file, text expected after repair)
_CASES = {
    "repairs a mid-word split": ("the polit ical order", "the political order"),
    "repairs a single-letter prefix": ("the p eople voted", "the people voted"),
    "repairs a hyphen plus space break": ("they were discrimi- nated against", "they were discriminated against"),
    "guard 1: spaced apostrophe": ("one ' s own way", "one ' s own way"),
    "guard 2: digit on the left": ("in the 1920s and after", "in the 1920s and after"),
    "guard 3: hyphen inside a line": ("attempted to pre-emptively address", "attempted to pre-emptively address"),
    "guard 4: the re-contact": ("in the re-contact study", "in the re-contact study"),
    "guard 4: a re-valuation": ("a re-valuation of values", "a re-valuation of values"),
    "guard 5: French quotation": ("comme dit Pascal, la raison et les sens ne sont pas dans le meme ordre",
                                  "comme dit Pascal, la raison et les sens ne sont pas dans le meme ordre"),
    "guard 6: initials": ("Robert H Ennis wrote", "Robert H Ennis wrote"),
    "guard 7: two single letters": ("x a n d y", "x a n d y"),
    "guard 8: run touching a fragment": ("hu m a r i rights", "hu m a r i rights"),
    "guard 9: built-in named pair": ("in fractions of a second", "in fractions of a second"),
    "base rule: a single letter before a word (t hose)": ("t hose people", "t hose people"),
    "base rule: a single letter after a word (the m)": ("they told the m all", "they told the m all"),
    "collapses a display word": ("C H A P T E R one", "CHAPTER one"),
}
_DENY_CASE = ("the guard rail held", "the guard rail held")   # run on its own, with --deny


def run_cases(script):
    """Run `script` on a synthetic corpus; return [(case, ok, detail)]."""
    py = [sys.executable, "-B", script]
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    res = []
    with tempfile.TemporaryDirectory() as tmp:
        corpus = os.path.join(tmp, "corpus")
        os.makedirs(corpus)
        for k in range(30):
            write_exact(os.path.join(corpus, f"clean_{k:02d}.txt"), _clean_text(k))
        for n, (line, _) in enumerate(_CASES.values()):
            write_exact(os.path.join(corpus, f"case_{n:02d}.txt"), line + "\n" + _PAD + "\n")
        out = os.path.join(tmp, "preview")
        r = subprocess.run(py + ["--corpus", corpus, "--file", "case_", "--preview", out],
                           capture_output=True, env=env)
        for n, (name, (_, want)) in enumerate(_CASES.items()):
            gp = os.path.join(out, f"case_{n:02d}.txt")
            line = open(gp, encoding="utf-8").read().split("\n")[0] if os.path.exists(gp) else "(no output)"
            res.append((name, line == want, f"got {line!r}"))
        if r.returncode != 0:
            res.append(("cases run", False, r.stderr.decode("utf-8", "replace")[-300:]))
        # Every guard, and the single-letter base rule, reports at least one stop.
        report = r.stdout.decode("utf-8", "replace")
        silent = [g for g in GUARDS[:8] + BASE_RULES
                  if not re.search(re.escape(g) + r": [1-9]", report)]
        res.append(("each guard counts its stop", not silent, f"reported 0 for {silent}"))
        for n in range(len(_CASES)):
            os.remove(os.path.join(corpus, f"case_{n:02d}.txt"))

        # --file takes a file under 500 tokens, and stops when it selects nothing.
        write_exact(os.path.join(corpus, "short_case.txt"), "the polit ical order\n")
        out4 = os.path.join(tmp, "preview4")
        subprocess.run(py + ["--corpus", corpus, "--file", "short_case", "--preview", out4],
                       capture_output=True, env=env)
        p4 = os.path.join(out4, "short_case.txt")
        line = open(p4, encoding="utf-8").read().split("\n")[0] if os.path.exists(p4) else "(no output)"
        res.append(("--file takes a short file", line == "the political order", f"got {line!r}"))
        os.remove(os.path.join(corpus, "short_case.txt"))
        r = subprocess.run(py + ["--corpus", corpus, "--file", "no_such_file"], capture_output=True, env=env)
        res.append(("--file matching nothing stops", r.returncode != 0 and b"matched no file" in r.stderr,
                    f"exit {r.returncode}"))

        # A named pair from a --deny file (left<TAB>right<TAB>why).
        write_exact(os.path.join(corpus, "deny_case.txt"), _DENY_CASE[0] + "\n" + _PAD + "\n")
        deny = os.path.join(tmp, "deny.tsv")
        write_exact(deny, "\ufeff# test entry, saved with a BOM\nguard\trail\tprinted as two words\n")
        out3 = os.path.join(tmp, "preview3")
        subprocess.run(py + ["--corpus", corpus, "--file", "deny_case", "--deny", deny, "--preview", out3],
                       capture_output=True, env=env)
        p3 = os.path.join(out3, "deny_case.txt")
        line = open(p3, encoding="utf-8").read().split("\n")[0] if os.path.exists(p3) else "(no output)"
        res.append(("guard 9: --deny file", line == _DENY_CASE[1], f"got {line!r}"))
        os.remove(os.path.join(corpus, "deny_case.txt"))

        # The file name holds a comma; --file takes it whole, so the other file is untouched.
        for name in ("Smith, Jones.txt", "Jones notes.txt"):
            write_exact(os.path.join(corpus, name), "the polit ical order\n" + _PAD + "\n")
        out2 = os.path.join(tmp, "preview2")
        subprocess.run(py + ["--corpus", corpus, "--file", "Smith, Jones", "--preview", out2],
                       capture_output=True, env=env)
        seen = sorted(os.listdir(out2)) if os.path.isdir(out2) else []
        res.append(("--file keeps a comma", seen == ["Smith, Jones.txt"], f"previewed {seen}"))
        for name in ("Smith, Jones.txt", "Jones notes.txt"):
            os.remove(os.path.join(corpus, name))

        # --apply: CRLF stays CRLF; a display word alone is still written; a file that is
        # not UTF-8 is left byte for byte.
        crlf = os.path.join(corpus, "crlf_case.txt")
        open(crlf, "wb").write(("the polit ical order\r\n" + _PAD + "\r\n").encode())
        disp = os.path.join(corpus, "display_only.txt")
        open(disp, "wb").write(("C H A P T E R one\n" + _PAD + "\n").encode())
        bad = os.path.join(corpus, "not_utf8.txt")
        bad_bytes = b"the polit ical order \xff\n" + _PAD.encode() + b"\n"
        open(bad, "wb").write(bad_bytes)
        for stem in ("crlf_case", "display_only", "not_utf8"):     # one run each: one finding per case
            subprocess.run(py + ["--corpus", corpus, "--file", stem, "--apply", "--backup", os.path.join(tmp, "bak")],
                           capture_output=True, env=env)
        b = open(crlf, "rb").read()
        res.append(("--apply keeps CRLF", b.startswith(b"the political order\r\n")
                    and b.count(b"\n") == b.count(b"\r\n"), f"starts {b[:24]!r}"))
        res.append(("--apply writes a display-word-only change",
                    open(disp, "rb").read().startswith(b"CHAPTER one"), f"starts {open(disp, 'rb').read()[:18]!r}"))
        res.append(("--apply leaves a non-UTF-8 file alone", open(bad, "rb").read() == bad_bytes, ""))
    return res


def self_test(script=None):
    res = run_cases(script or os.path.abspath(__file__))
    for name, ok, detail in res:
        print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"  ({detail})"))
    bad = sum(1 for _, ok, _ in res if not ok)
    print(f"{len(res) - bad} of {len(res)} as expected. Range: these cases only.")
    return 1 if bad else 0


if __name__ == "__main__":
    # Redirected to a file or a pipe, Python on Windows writes in the code page (cp1252, cp950), which cannot print
    # the marks below or an accented file name, and the run dies with UnicodeEncodeError. Write UTF-8 instead.
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    main()
