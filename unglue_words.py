# -*- coding: utf-8 -*-
"""unglue_words.py — split words glued together in the text layer.

The disease: extraction loses spaces and whole spans arrive as one token
(`proponentsoftheextendedmindthesis` / `Bothexperimentsarepreregisteredbetween`).
The mirror image of repair_wordsplits.py (that one repairs EXTRA spaces, this
one repairs MISSING spaces). Exact phrase grep fails completely, and the
embedding of the span degrades.

Method: dynamic-programming segmentation (Norvig-style unigram), dictionary
learned FROM HEALTHY FILES ONLY (same lesson as repair_wordsplits — the defect
writes itself into the dictionary). For every token >= --min-len that is not
itself a word, find a segmentation where EVERY piece is a reliable word;
best sum of log-probabilities wins; every piece must be >= 3 letters (no a/i/s
confetti). If no fully legal segmentation exists, DO NOTHING — that is what
keeps legitimate long words like `psychopharmaceuticals` safe.

PROPOSE, THEN APPLY WHAT YOU READ. A wrong segmentation is made of real words
(`unwarrantedness` -> `unwarranted ness`, a legitimate long word cut up), so no
later check will ever flag it (LESSONS #15). Length cannot be the switch either:
raising the floor only moves the number the next long word breaks through. So
this tool proposes and does not cut. Every proposal is printed for a human to
read; --apply writes only the splits listed in an --approve file, and only when
the proposal is exactly the split listed. Read a proposal against the page
image or the context, then add it: token<TAB>split<TAB>evidence.

Two families are never proposed. One is a token that is part of an address:
anything after `http://`, `https://`, `www.` or `@` with no space in between
(within 200 characters), a token directly followed by `@` (the name part of an
e-mail address), and a token directly followed by a dot and letters (a domain
name; this also leaves a glued sentence end such as `endofthestory.The` alone).
`aka.ms/toolsforthought` is not prose. The other is a two-piece split whose first
piece is a common prefix (`counter offensive`, `anti colonialist`, `self
sufficient`): those are real compounds far more often than glued words.

Discipline: after applying, verify (1) long-token count fell, (2) word count
rose by a plausible amount, (3) READ a few repaired spans. When unsure, do nothing.

Known subclass this method should NOT be the first answer for (LESSONS #20):
some layout-aware extractors normalise em/en dashes to ASCII hyphens and then
drop them at a cell boundary, welding `assembly-it` into `assemblyit`. There the
true value is still in the PDF, so a diff against a dash-preserving extraction
of the same page settles it exactly -- determined, not inferred. Reach for the
dictionary only for the fused spans that source comparison cannot decide.

Usage:
  python unglue_words.py --corpus <txt-root> [--approve <file>]... [--apply]
                         [--preview <dir>] [--exclude <prefix>]...
                         [--backup <dir>] [--full]
  python unglue_words.py --self-test
  Without --approve nothing is ever split: the run lists proposals to read.
  --preview and --apply use the approved splits only.
  --exclude skips subtrees by relative-path prefix (e.g. web-clipping folders
  whose UI artifacts look like glued words but are not prose). Repeat it for
  several; a comma is part of the value.
  An approval covers its token wherever it occurs, so list each token once.
  --full prints every proposal instead of the first four per file.

Files are written back byte for byte except at the applied splits: line
endings stay as they were, and a file that is not valid UTF-8 is skipped
rather than rewritten with replacement characters.

CORPUS_ROOT env var is honored when --corpus is omitted.

Ported from the production tooling of the alexandria librarian role
(https://github.com/kengo006/alexandria). Battle log: LESSONS.md.
"""
import argparse
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter

MIN_LEN = 15            # only tokens this long are candidates (short = too ambiguous)
GLUE_THR = 3.0          # file-level floor: long tokens per 1k
MIN_PIECE = 3           # every piece >= 3 letters
WORD_MIN_DF = 0.06
# A two-piece split starting with one of these is a compound far more often than a glue.
SPLIT_PREFIX_DENY = {
    "mis", "counter", "over", "under", "trans", "non", "anti", "pre", "post",
    "sub", "inter", "intra", "multi", "self", "semi", "pseudo", "quasi",
    "super", "ultra", "micro", "macro", "meta", "proto", "neo", "re", "co",
}
_URL_LEFT = re.compile(r"(?:https?://|www\.|@)\S*$")      # inside an address: no space since the scheme
_URL_RIGHT = re.compile(r"@|\.[A-Za-z]{2,}")                  # an e-mail name, or a domain label


def walk_txt(root):
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if not d.startswith("_")]
        for fn in fns:
            if fn.lower().endswith(".txt") and not fn.startswith("_"):
                yield os.path.join(dp, fn)


def rd(p):
    """Lenient read for the dictionary: a bad byte costs one token, not the file."""
    return open(p, "rb").read().decode("utf-8", "replace").replace("\r\n", "\n")


def rd_exact(p):
    """Strict read for files that may be written back. None if not valid UTF-8."""
    try:
        return open(p, "rb").read().decode("utf-8")
    except UnicodeDecodeError:
        return None


def write_exact(path, text):
    with open(path, "wb") as fh:
        fh.write(text.encode("utf-8"))


def load_approved(paths):
    """token<TAB>split<TAB>evidence per line; the evidence is required."""
    ok = {}
    for path in paths or []:
        try:
            lines = open(path, encoding="utf-8-sig").read().splitlines()   # -sig: a BOM is not part of line 1
        except UnicodeDecodeError:
            sys.exit(f"{path}: not valid UTF-8")
        for n, line in enumerate(lines, 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 3 or not all(x.strip() for x in parts[:3]):
                sys.exit(f"{path}:{n}: expected token<TAB>split<TAB>evidence, got {line!r}")
            ok[parts[0].strip().lower()] = " ".join(parts[1].split()).lower()
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description="Split glued words via DP segmentation")
    ap.add_argument("--corpus", default=os.environ.get("CORPUS_ROOT"))
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    ap.add_argument("--preview", default=None, help="write repaired copies here instead")
    ap.add_argument("--exclude", action="append", default=None,
                    help="relative-path prefix to skip (repeatable; a comma is part of the value)")
    ap.add_argument("--backup", default=os.path.join("_backup", "unglue_words"))
    ap.add_argument("--approve", action="append", default=None,
                    help="file of splits you have read and checked: token<TAB>split<TAB>evidence")
    ap.add_argument("--full", action="store_true", help="print every proposal")
    ap.add_argument("--self-test", action="store_true", help="run the built-in cases and exit")
    args = ap.parse_args(argv)
    if args.self_test:
        sys.exit(self_test())
    if not args.corpus or not os.path.isdir(args.corpus):
        ap.error("--corpus <dir> is required (or set CORPUS_ROOT)")
    excludes = [x.strip() for x in (args.exclude or []) if x.strip()]
    approved = load_approved(args.approve)

    print("building clean dictionary (healthy files only)...", flush=True)
    files = list(walk_txt(args.corpus))

    def glue_rate(s):
        t = re.findall(r"[A-Za-z]+", s)
        if len(t) < 300:
            return None
        return sum(1 for w in t if len(w) >= 18) / len(t) * 1000

    freq, df, n_src = Counter(), Counter(), 0
    for p in files:
        s = rd(p)
        if len(re.findall(r"[一-鿿]", s)) > len(s) * 0.05:
            continue
        g = glue_rate(s)
        if g is not None and g < 1.5:                 # healthy files feed the dictionary
            ws = [w.lower() for w in re.findall(r"[A-Za-z]+", s)]
            freq.update(ws); df.update(set(ws)); n_src += 1
    print(f"  sources {n_src} files | {len(freq):,} word types\n", flush=True)
    if n_src < 20:
        print("WARNING: fewer than 20 clean dictionary-source files - do not trust")
        print("segmentation learned from a tiny corpus.")

    total = sum(freq.values())

    def dfr(x):
        return df[x.lower()] / max(n_src, 1)

    def is_glued_pair(x):
        """Is this piece itself two very common function words glued together
        (`ofthe` = of+the)? Then it is an artifact, not a word. BUT legitimate
        compounds must be exempted first: `understand` (under+stand) and
        `classroom` (class+room) also decompose into two very common pieces —
        the first version lacked this exemption, declared them artifacts, and
        the DP then split real words apart (`Can under stand completely`).
        Criterion: a form that is itself common enough IS a real word."""
        if dfr(x) >= 0.35:
            return False
        for k in range(2, len(x) - 1):
            if dfr(x[:k]) >= 0.55 and dfr(x[k:]) >= 0.55:
                return True
        return False

    def is_word(x):
        """Usable as a segmentation piece = high DF (spread corpus-wide) + long
        enough + not itself a glue artifact. Raw counts alone will not do:
        `ofthe` / `oft` / `tion` / `san` all have high totals."""
        x = x.lower()
        if len(x) < MIN_PIECE or dfr(x) < WORD_MIN_DF:
            return False
        return not is_glued_pair(x)

    def already_word(x):
        """The token itself is a legal word (however rare) -> never split.
        `environmentalism` / `paradigmatically` / `psychopharmaceuticals`
        survive on this rule."""
        x = x.lower()
        return freq[x] >= 5 or df[x] >= 3

    # Scoring uses LOG PROBABILITIES (negative): more pieces = lower score, so
    # fewer/longer pieces win naturally. The first version used log(freq)
    # (positive) — "the more you cut, the higher the score" — and produced
    # `What Make san Institu tion`-grade over-segmentation.
    logp = {w: math.log(freq[w] / total) for w in freq}
    # Extra penalty per piece. 3.0 was still too low (`Canunderstandcompletely`
    # got cut into `Can under stand completely`, splitting a real word) ->
    # 8.0 makes fewer-and-longer win decisively.
    PIECE_PENALTY = 8.0

    def segment(tok):
        """DP segmentation; returns list of pieces or None."""
        low = tok.lower()
        n = len(low)
        best = [None] * (n + 1)
        best[0] = (0.0, [])
        for i in range(1, n + 1):
            for j in range(max(0, i - 22), i):
                if best[j] is None:
                    continue
                piece = low[j:i]
                if not is_word(piece):
                    continue
                score = best[j][0] + logp.get(piece, -30.0) - PIECE_PENALTY
                if best[i] is None or score > best[i][0]:
                    best[i] = (score, best[j][1] + [(j, i)])
        if best[n] is None or len(best[n][1]) < 2:
            return None
        return [tok[a:b] for a, b in best[n][1]]

    targets = []
    for p in files:
        s = rd(p)
        if len(re.findall(r"[一-鿿]", s)) > len(s) * 0.05:
            continue
        g = glue_rate(s)
        if g is not None and g >= GLUE_THR:
            targets.append((g, p, os.path.relpath(p, args.corpus)))
    targets.sort(reverse=True)
    mode = "PREVIEW" if args.preview else ("APPLY" if args.apply else "dry-run")
    print(f"targets: {len(targets)} files ({mode})\n")

    n_prop = n_applied = n_url = n_pfx = 0
    for g0, p, rel in targets:
        s = rd_exact(p)
        if s is None:
            print(f"  {g0:6.2f} permille  [not valid UTF-8 - skip] {os.path.basename(rel)[:44]}")
            continue
        # German exemption: compounds are legitimately long. Ratio-based call.
        t_all = [w.lower() for w in re.findall(r"[A-Za-z]+", s)]
        de = sum(1 for w in t_all if w in {"der", "die", "das", "und", "nicht", "von", "dem", "den", "ist"})
        en = sum(1 for w in t_all if w in {"the", "of", "and", "to", "in", "that", "is", "was"})
        if de > en:
            print(f"  {g0:6.2f} permille  [German file - exempt] {os.path.basename(rel)[:48]}")
            continue
        # Guards: tiny files (risk > benefit) and base64/code-dense files.
        n_words = len(re.findall(r"[A-Za-z]+", s))
        # Real base64 must contain digits or +/ ; PURE-LETTER long runs are
        # exactly the glued words we are here to repair (the first version
        # lacked this distinction and skipped a genuinely glued target).
        b64 = len(re.findall(r"(?=[A-Za-z0-9+/]{40,})(?=[^ ]*[0-9+/])[A-Za-z0-9+/]{40,}={0,2}", s))
        if n_words < 2000:
            print(f"  {g0:6.2f} permille  [file too small: {n_words} words - skip] {os.path.basename(rel)[:44]}")
            continue
        if any(rel.replace("\\", "/").startswith(x) for x in excludes):
            print(f"  {g0:6.2f} permille  [excluded prefix - skip] {os.path.basename(rel)[:44]}")
            continue
        if b64 >= 20:
            print(f"  {g0:6.2f} permille  [base64/code-dense: {b64} runs - skip] {os.path.basename(rel)[:40]}")
            continue
        done, kept, pend = [], [], []

        def rep(m):
            nonlocal n_url, n_pfx
            tok = m.group(0)
            if len(tok) < MIN_LEN or already_word(tok):
                return tok
            if _URL_LEFT.search(s[max(0, m.start() - 200):m.start()]) or _URL_RIGHT.match(s, m.end()):
                n_url += 1
                return tok
            seg = segment(tok)
            if seg is None:
                kept.append(tok)
                return tok
            if len(seg) == 2 and seg[0].lower() in SPLIT_PREFIX_DENY:
                n_pfx += 1
                return tok
            prop = " ".join(seg)
            if approved.get(tok.lower()) == prop.lower():
                done.append((tok, prop))
                return prop
            pend.append((tok, prop))
            return tok

        new = re.sub(r"[A-Za-z]+", rep, s)
        n_prop += len(pend)
        n_applied += len(done)
        g1 = glue_rate(new)
        nt0 = len(re.findall(r"[A-Za-z]+", s))
        nt1 = len(re.findall(r"[A-Za-z]+", new))
        print(f"  {g0:6.2f} -> {(g1 if g1 is not None else -1):5.2f} permille  "
              f"split (approved) {len(done):>4}  to read {len(pend):>4}  kept {len(kept):>4}  "
              f"words {nt0:,} -> {nt1:,}  {os.path.basename(rel)[:40]}")
        for a, b in done[:4]:
            print(f"        {a[:44]} -> {b[:56]}")
        shown = pend if args.full else pend[:4]
        for a, b in shown:
            print(f"        to read: {a[:44]} -> {b[:56]}  (not applied)")
        if len(pend) > len(shown):
            print(f"        ... {len(pend) - len(shown)} more proposals not printed (--full prints them)")
        if kept[:3]:
            print(f"        [left alone] {'  '.join(k[:26] for k in kept[:3])}")
        if args.preview:
            os.makedirs(args.preview, exist_ok=True)
            write_exact(os.path.join(args.preview, os.path.basename(rel)), new)
        elif args.apply and new != s:
            b = os.path.join(args.backup, rel)
            os.makedirs(os.path.dirname(b), exist_ok=True)
            if not os.path.exists(b):
                shutil.copy2(p, b)
            write_exact(p, new)
    print(f"\napplied {n_applied} approved splits; {n_prop} proposals to read"
          f"; not proposed: {n_url} inside URLs or addresses, {n_pfx} prefix compounds")
    if n_prop and not approved:
        print("nothing is split without --approve: read the proposals, then list the ones you checked")
        print("in a file (token<TAB>split<TAB>evidence) and pass it with --approve.")
    if args.apply:
        print(f"backups: {args.backup}")


# ---------------------------------------------------------------------------
# Self-test: a synthetic corpus; each case is a line in one damaged file.
# ---------------------------------------------------------------------------
_WORDS = ("every claim about the collection was measured against the source and whoever trusted "
          "the search could read what they found because nothing was left out of the record "
          "counter offensive colonialist sufficient thought tools").split()


def _clean(k):
    w = []
    for r in range(70):
        w.extend(_WORDS[(r + k) % len(_WORDS):] + _WORDS[:(r + k) % len(_WORDS)])
    return " ".join(w) + "\n"


_BODY = " ".join(_WORDS * 60)
_GLUE = ("everyclaimaboutthecollection whoevertrustedthesearch nothingwasleftoutoftherecord "
         "theycouldreadwhattheyfound ") * 4


def run_cases(script):
    py = [sys.executable, "-B", script]
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    res = []
    with tempfile.TemporaryDirectory() as tmp:
        corpus = os.path.join(tmp, "corpus")
        os.makedirs(corpus)
        for k in range(25):
            write_exact(os.path.join(corpus, f"clean_{k:02d}.txt"), _clean(k))
        # name, line, expected line after --apply. Every token below is approved with the
        # split the tool proposes, except where the case is about the approval itself, so
        # only the guard (or the exact-match rule) can keep a line unchanged.
        cases = [
            ("an approved split is applied",
             "approved: everyclaimaboutthecollection", "approved: every claim about the collection"),
            ("an unapproved proposal is not applied",
             "unapproved: theycouldreadwhattheyfound", "unapproved: theycouldreadwhattheyfound"),
            ("an approval for a different split is not applied",
             "other split: whoevertrustedthesearch", "other split: whoevertrustedthesearch"),
            ("a URL path is not split (with an underscore)",
             "url: see https://example.org/a_b/toolsthoughtcollection now",
             "url: see https://example.org/a_b/toolsthoughtcollection now"),
            ("a long URL is not split",
             "long: https://example.org/" + "x" * 60 + "/toolsthoughtcollection end",
             "long: https://example.org/" + "x" * 60 + "/toolsthoughtcollection end"),
            ("an e-mail name is not split",
             "mail: write to toolsthoughtcollection@example.org today",
             "mail: write to toolsthoughtcollection@example.org today"),
            ("a domain name is not split",
             "host: visit toolsthoughtcollection.example.net soon",
             "host: visit toolsthoughtcollection.example.net soon"),
            ("a prefix compound is not split",
             "prefix: a counteroffensive began", "prefix: a counteroffensive began"),
        ]
        target = os.path.join(corpus, "target.txt")
        write_exact(target, "\r\n".join(c[1] for c in cases) + "\r\n" + _GLUE + "\r\n" + _BODY + "\r\n")
        appr = os.path.join(tmp, "approved.tsv")
        write_exact(appr, "\ufeff# saved with a BOM\n"
                          "everyclaimaboutthecollection\tevery claim about the collection\tsynthetic source\n"
                          "whoevertrustedthesearch\twhoever trusted these arch\twrong on purpose\n"
                          "toolsthoughtcollection\ttools thought collection\tsynthetic source\n"
                          "counteroffensive\tcounter offensive\tsynthetic source\n")
        r = subprocess.run(py + ["--corpus", corpus, "--apply", "--approve", appr, "--backup", os.path.join(tmp, "b")],
                           capture_output=True, env=env)
        got = open(target, "rb").read().decode("utf-8", "replace").split("\r\n")
        for (name, _, want), g in zip(cases, got + [""] * len(cases)):
            res.append((name, g == want, f"got {g!r}"))
        raw = open(target, "rb").read()
        res.append(("CRLF stays CRLF", raw.count(b"\n") == raw.count(b"\r\n") and raw.count(b"\n") > 0, ""))
        out = r.stdout.decode("utf-8", "replace")
        res.append(("proposals are printed to read", "to read:" in out, out[-200:]))
        m = re.search(r"not proposed: (\d+) inside URLs or addresses, (\d+) prefix compounds", out)
        res.append(("the report counts both guards", bool(m) and int(m.group(1)) >= 4 and int(m.group(2)) >= 1,
                    m.group(0) if m else out[-200:]))

        bad = os.path.join(corpus, "not_utf8.txt")
        bad_bytes = (_GLUE + " \xff " + _BODY).encode("latin-1", "replace")
        open(bad, "wb").write(bad_bytes)
        subprocess.run(py + ["--corpus", corpus, "--apply", "--approve", appr, "--backup", os.path.join(tmp, "b2")],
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
