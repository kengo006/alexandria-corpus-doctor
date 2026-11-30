# -*- coding: utf-8 -*-
"""dehyphenate.py — join end-of-line hyphenated words, against the corpus lexicon.

The disease: `deliber-\\n ation` in the text layer means exact grep for
"deliberation" fails. The danger of naive joining: in two-column extractions
"the next line" may belong to the OTHER column, and blind joining fabricates
words that never existed (we saw "sociowork" and "dyseconomic" invented this
way before this gate existed). So a join requires BOTH signals:

  1. the line really ends with a hyphen (explicit signal, not positional guess)
  2. the joined form is genuinely frequent in YOUR corpus
     (cross-column garbage fails this gate)

Anything below both bars is left untouched. Three verdicts per site:
  JOIN  joined form frequent and dominant      -> deliberation
  HYPH  hyphenated form frequent and dominant  -> decision-making (keep hyphen,
                                                  still merge the line break)
  SKIP  neither is convincing                  -> leave as-is

The file's own usage comes first. If a file writes `co-operation` inside a
line and never `cooperation`, a break in `co-\\noperation` keeps its hyphen,
whatever the rest of the corpus prefers: the corpus majority is not this
book's spelling. A prefix alone is not evidence (`pre-\\nsent` is `present`);
only the file's own in-line `a-b` is.

Most extractors put spaces around the break (`polit-\\n ical`, `grate-\\n ful`);
the pattern allows spaces and tabs on either side of the newline, never a
blank line (that is a paragraph break, not a word). Upstream, the version that
required a letter right after the newline saw about one break in five.

Usage:
  python dehyphenate.py --corpus <txt-root>            # dry-run (report only)
  python dehyphenate.py --corpus <txt-root> --apply    # write (backup first)
  python dehyphenate.py --corpus <txt-root> --file <substr> [--file ...] [--deny <file>]...
  python dehyphenate.py --self-test
  --file narrows which files are changed, never the lexicon: "is this join
  common in the corpus" needs the whole corpus to mean anything. A --file that
  matches no file stops the run (a typo and a clean corpus would otherwise
  print the same report).
  --deny lists hyphenated forms never to join or rejoin, one per line:
  a-b<TAB>why. Use it where the lexicon cannot know which spelling this book
  prints (a contested term, a two-column page that joins across columns).

Files are written back byte for byte except at the joined sites; a file that
is not valid UTF-8 is skipped rather than rewritten with replacement characters.

CORPUS_ROOT env var is honored when --corpus is omitted.
Backups go to --backup (default: ./_backup/dehyphenate/).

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

SPLIT = re.compile(r"([A-Za-z]{2,})-[ \t]*\r?\n[ \t]*([a-z]{2,})")
_PLAIN_RE = re.compile(r"\b[A-Za-z]{3,}\b")
_HYPH_RE = re.compile(r"\b[A-Za-z]{2,}-[A-Za-z]{2,}\b")
_OWN_HYPH = re.compile(r"(?<![a-z-])([a-z]{2,}-[a-z]{2,})(?![a-z-])")


def walk_txt(root):
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if not d.startswith("_")]
        for fn in fns:
            if fn.lower().endswith(".txt") and not fn.startswith("_"):
                yield os.path.join(dp, fn)


def build_dict(root):
    plain, hyph = Counter(), Counter()
    for p in walk_txt(root):
        s = open(p, "rb").read().decode("utf-8", errors="replace")
        plain.update(w.lower() for w in _PLAIN_RE.findall(s))
        hyph.update(w.lower() for w in _HYPH_RE.findall(s))
    return plain, hyph


def load_deny(paths):
    deny = {}
    for path in paths or []:
        try:
            lines = open(path, encoding="utf-8-sig").read().splitlines()   # -sig: a BOM is not part of line 1
        except UnicodeDecodeError:
            sys.exit(f"{path}: not valid UTF-8")
        for n, line in enumerate(lines, 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 2 or "-" not in parts[0] or not parts[1].strip():
                sys.exit(f"{path}:{n}: expected a-b<TAB>why, got {line!r}")
            deny[parts[0].strip().lower()] = parts[1].strip()
    return deny


def decide(a, b, plain, hyph, own=None, deny=()):
    pm = plain.get((a + b).lower(), 0)
    ph = hyph.get((a + "-" + b).lower(), 0)
    if (a + "-" + b).lower() in deny:
        return "SKIP"
    if own is not None:                       # the file's own in-line usage first
        own_hyph, own_plain = own
        if own_hyph.get((a + "-" + b).lower(), 0) >= 1 and own_plain.get((a + b).lower(), 0) == 0:
            return "HYPH"
    if pm >= 3 and pm > ph * 2:
        return "JOIN"
    if ph >= 2 and ph > pm:
        return "HYPH"
    return "SKIP"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Join end-of-line hyphenated words")
    ap.add_argument("--corpus", default=os.environ.get("CORPUS_ROOT"))
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    ap.add_argument("--file", action="append", default=None,
                    help="substring of a file's path: change only matching files (repeatable)")
    ap.add_argument("--deny", action="append", default=None,
                    help="file of hyphenated forms never to join: a-b<TAB>why per line")
    ap.add_argument("--backup", default=os.path.join("_backup", "dehyphenate"),
                    help="backup directory used with --apply")
    ap.add_argument("--self-test", action="store_true", help="run the built-in cases and exit")
    args = ap.parse_args(argv)
    if args.self_test:
        sys.exit(self_test())
    if not args.corpus or not os.path.isdir(args.corpus):
        ap.error("--corpus <dir> is required (or set CORPUS_ROOT)")
    deny = load_deny(args.deny)
    only = [x.lower() for x in (args.file or []) if x.strip()]

    print("building corpus lexicon...", flush=True)
    plain, hyph = build_dict(args.corpus)
    print(f"  {len(plain):,} plain word types | {len(hyph):,} in-line hyphenated types\n")

    tot = Counter()
    changed = []
    skipped_bad = []
    n_selected = 0
    for p in walk_txt(args.corpus):
        rel = os.path.relpath(p, args.corpus)
        if only and not any(x in rel.lower() for x in only):
            continue
        n_selected += 1
        try:
            raw = open(p, "rb").read().decode("utf-8")
        except UnicodeDecodeError:
            skipped_bad.append(rel)
            continue
        n = {"JOIN": 0, "HYPH": 0, "SKIP": 0}
        low = raw.lower()
        own = (Counter(_OWN_HYPH.findall(low)), Counter(re.findall(r"[a-z]+", low)))

        def rep(m):
            a, b = m.group(1), m.group(2)
            d = decide(a, b, plain, hyph, own, deny)
            n[d] += 1
            if d == "JOIN":
                return a + b
            if d == "HYPH":
                return a + "-" + b
            return m.group(0)

        new = SPLIT.sub(rep, raw)
        for k, v in n.items():
            tot[k] += v
        if new != raw:
            changed.append((rel, n, p, new))
    if only and n_selected == 0:
        sys.exit(f"--file matched no file: {args.file}")

    print(f"line-end hyphen sites{' in the selected files' if only else ''}: {sum(tot.values()):,}")
    print(f"  JOIN        {tot['JOIN']:>7,} ({tot['JOIN']/max(sum(tot.values()),1)*100:.1f}%)")
    print(f"  HYPH kept   {tot['HYPH']:>7,} ({tot['HYPH']/max(sum(tot.values()),1)*100:.1f}%)")
    print(f"  SKIP        {tot['SKIP']:>7,} ({tot['SKIP']/max(sum(tot.values()),1)*100:.1f}%)")
    print(f"  files that would change: {len(changed)}")
    if skipped_bad:
        print(f"  skipped, not valid UTF-8 (would be rewritten with replacement characters): {len(skipped_bad)}")
        for rel in skipped_bad[:8]:
            print(f"    {rel}")
    print()

    print("largest 8:")
    for rel, n, _, _ in sorted(changed, key=lambda x: -(x[1]["JOIN"] + x[1]["HYPH"]))[:8]:
        print(f"  join {n['JOIN']:>5}  hyph {n['HYPH']:>4}  skip {n['SKIP']:>4}  {rel}")

    if not args.apply:
        print("\n[dry-run] nothing written. Add --apply to write (with automatic backup).")
        return
    os.makedirs(args.backup, exist_ok=True)
    for rel, n, p, new in changed:
        b = os.path.join(args.backup, rel)
        os.makedirs(os.path.dirname(b), exist_ok=True)
        if not os.path.exists(b):
            shutil.copy2(p, b)
        with open(p, "wb") as fh:
            fh.write(new.encode("utf-8"))
    print(f"\n[applied] {len(changed)} files modified - originals in {args.backup}")


# ---------------------------------------------------------------------------
# Self-test: a synthetic corpus, one case per behaviour, applied to copies.
# ---------------------------------------------------------------------------
_LEX = ("deliberation deliberation deliberation deliberation political political political political "
        "cooperation cooperation cooperation cooperation cooperation decision-making decision-making "
        "decision-making the of and to in that is was for as with it not on be by this\n")
# name: (file stem, damaged text, expected text after --apply)
_CASES = {
    "JOIN: joined form dominant": ("c_join", "the deliber-\nation was long\n", "the deliberation was long\n"),
    "HYPH: hyphenated form dominant": ("c_hyph", "a decision-\nmaking body\n", "a decision-making body\n"),
    "SKIP: neither convincing": ("c_skip", "the zorb-\nquix thing\n", "the zorb-\nquix thing\n"),
    "spaces around the newline": ("c_space", "the polit-\n ical order\n", "the political order\n"),
    "the file's own hyphen wins": ("c_own", "co-operation here, and co-\noperation there\n",
                                   "co-operation here, and co-operation there\n"),
    "a blank line is not a break": ("c_para", "the polit-\n\nical order\n", "the polit-\n\nical order\n"),
    "CRLF stays CRLF": ("c_crlf", "the deliber-\r\nation was long\r\nend\r\n", "the deliberation was long\r\nend\r\n"),
}


def run_cases(script):
    py = [sys.executable, "-B", script]
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    res = []
    with tempfile.TemporaryDirectory() as tmp:
        corpus = os.path.join(tmp, "corpus")
        os.makedirs(corpus)
        for k in range(5):
            open(os.path.join(corpus, f"lex_{k}.txt"), "wb").write(_LEX.encode())
        for stem, text, _ in _CASES.values():
            open(os.path.join(corpus, stem + ".txt"), "wb").write(text.encode())
        subprocess.run(py + ["--corpus", corpus, "--apply", "--backup", os.path.join(tmp, "bak")],
                       capture_output=True, env=env)
        for name, (stem, _, want) in _CASES.items():
            got = open(os.path.join(corpus, stem + ".txt"), "rb").read().decode()
            res.append((name, got == want, f"got {got!r}"))

        # --file changes only the selected file; the lexicon is still the whole corpus.
        for stem in ("s_one", "s_two"):
            open(os.path.join(corpus, stem + ".txt"), "wb").write(b"the deliber-\nation\n")
        subprocess.run(py + ["--corpus", corpus, "--file", "s_one", "--apply", "--backup", os.path.join(tmp, "bak2")],
                       capture_output=True, env=env)
        one = open(os.path.join(corpus, "s_one.txt"), "rb").read()
        two = open(os.path.join(corpus, "s_two.txt"), "rb").read()
        res.append(("--file narrows the change", one == b"the deliberation\n" and two == b"the deliber-\nation\n",
                    f"s_one {one!r} s_two {two!r}"))
        r = subprocess.run(py + ["--corpus", corpus, "--file", "no_such_file"], capture_output=True, env=env)
        res.append(("--file matching nothing stops", r.returncode != 0 and b"matched no file" in r.stderr,
                    f"exit {r.returncode}"))

        # --deny keeps a listed form as it is; the unlisted one beside it is still joined.
        open(os.path.join(corpus, "d_case.txt"), "wb").write(b"the deliber-\nation and the polit-\nical\n")
        deny = os.path.join(tmp, "deny.tsv")
        open(deny, "wb").write("\ufeff# saved with a BOM\ndeliber-ation\tthis book prints it hyphenated\n".encode())
        subprocess.run(py + ["--corpus", corpus, "--file", "d_case", "--deny", deny, "--apply",
                             "--backup", os.path.join(tmp, "bak3")], capture_output=True, env=env)
        got = open(os.path.join(corpus, "d_case.txt"), "rb").read()
        res.append(("--deny keeps a listed form", got == b"the deliber-\nation and the political\n", f"got {got!r}"))

        # A file that is not UTF-8 is left byte for byte.
        bad = os.path.join(corpus, "b_case.txt")
        bad_bytes = b"the deliber-\nation \xff\n"
        open(bad, "wb").write(bad_bytes)
        subprocess.run(py + ["--corpus", corpus, "--apply", "--backup", os.path.join(tmp, "bak4")],
                       capture_output=True, env=env)
        res.append(("a non-UTF-8 file is left alone", open(bad, "rb").read() == bad_bytes, ""))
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
