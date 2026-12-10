"""`pos recall <words>`: the lines around the best matches in the Markdown and CSVs of the home.

Skills are found by search, never listed in the prompt, so the fixed cost of a request is the same with 7 skills
or 700. records/ and inbox/ (PHI) are never searched.
"""
import glob
import os
import re

from . import home

SKIP = ("records/", "inbox/", "sessions/", ".git/")


def head(lines):
    """A file's head: its frontmatter or first lines, up to the first empty line."""
    out = []
    for line in lines[:12]:
        if not line.strip() and out and out[0].strip() != "---":
            break
        out.append(line.rstrip())
        if len(out) > 1 and line.strip() == "---":
            break
    return " ".join(x for x in out if x.strip() and x.strip() != "---")[:200]


def search(words, hits=8, around=3):
    terms = [w.lower() for w in re.findall(r"[\w'-]+", " ".join(words)) if len(w) > 1]
    if not terms:
        return "give some words to search for"
    found = []
    files = glob.glob(home.path("**", "*.md"), recursive=True) + glob.glob(home.path("**", "*.csv"), recursive=True)
    for f in files:
        rel = os.path.relpath(f, home.HOME)
        if rel.startswith(SKIP):
            continue
        with open(f, errors="replace") as fh:
            lines = fh.readlines()
        low = [line.lower() for line in lines]
        for i, line in enumerate(low):
            if not any(t in line for t in terms):
                continue
            window = " ".join(low[max(0, i - around):i + around + 1])
            score = sum(1 for t in terms if t in window) * 10 + sum(window.count(t) for t in terms)
            found.append((score, rel, i, lines))
    found.sort(key=lambda x: -x[0])
    out, taken = [], {}
    for score, rel, i, lines in found:
        if any(abs(i - j) <= around * 2 for j in taken.get(rel, [])):
            continue
        taken.setdefault(rel, []).append(i)
        lo, hi = max(0, i - around), min(len(lines), i + around + 1)
        out.append(f"== {rel}:{lo + 1}  ({head(lines)})\n" + "".join(lines[lo:hi]).rstrip())
        if len(out) >= hits:
            break
    return "\n\n".join(out) or f"nothing found for: {' '.join(terms)}. Try other words for the same thing."
