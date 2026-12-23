#!/usr/bin/env python3
"""Check that every relative link and repo path a document names exists at a git ref.

Usage (repo root):  python3 review/p4/check_paths.py REF PATH [PATH ...]
e.g.  python3 review/p4/check_paths.py origin/readme README.md
      python3 review/p4/check_paths.py keyer-s5 docs/info.md docs/isa.md
Reads with `git show` / `git cat-file`; changes nothing.
"""
import re, subprocess, sys, posixpath

ref, docs = sys.argv[1], sys.argv[2:]
TOPS = ("src/", "fw/", "tools/", "test/", "formal/", "docs/", "scripts/", "synth/",
        "fpga/", "site/", ".github/", "macro/")

def exists(p):
    p = p.rstrip("/")
    return subprocess.run(["git", "cat-file", "-e", "%s:%s" % (ref, p)],
                          stderr=subprocess.DEVNULL).returncode == 0

def glob_exists(p):
    d, _, pat = p.rpartition("/")
    out = subprocess.run(["git", "ls-tree", "--name-only", ref, d + "/"],
                         capture_output=True, text=True).stdout.split()
    rx = re.compile("^" + re.escape(p).replace(r"\*", ".*") + "$")
    return any(rx.match(o) for o in out)

for doc in docs:
    text = subprocess.run(["git", "show", "%s:%s" % (ref, doc)], capture_output=True, text=True).stdout
    base = posixpath.dirname(doc)
    seen, bad, n = set(), [], 0
    for ln, line in enumerate(text.splitlines(), 1):
        cands = []
        for m in re.finditer(r"\]\(([^)#\s]+)(#[^)]*)?\)", line):          # markdown links
            t = m.group(1)
            if re.match(r"[a-z]+://", t):
                continue
            cands.append(("link", posixpath.normpath(posixpath.join(base, t))))
        for m in re.finditer(r"`([^`\s]+)`", line):                          # `path` in backticks
            t = m.group(1)
            if t.startswith(TOPS) or re.match(r"^[A-Za-z_]+\.(md|py|yaml|sh)$", t):
                cands.append(("path", t))
        for m in re.finditer(r"(?<![\w/`.])((?:docs|tools|fw|test|formal|scripts|src)/[\w./*-]+)", line):  # bare paths
            cands.append(("path", m.group(1).rstrip(".,;:)")))
        for kind, p in cands:
            if (p, kind) in seen:
                continue
            seen.add((p, kind)); n += 1
            if p.startswith(".."):
                ok = None                           # leaves the repo (GitHub badge / Actions URL)
            elif "*" in p:
                ok = glob_exists(p)
            else:
                ok = exists(p) or (kind == "path" and "/" not in p and
                                   any(exists(d + p) for d in ("", "docs/", "tools/", "fw/", "src/", "scripts/")))
            if ok is False:
                bad.append((ln, kind, p))
            elif ok is None:
                bad.append((ln, kind + " (outside the repo tree; GitHub-relative)", p))
    print("%s @ %s: %d distinct links/paths, %d not found in the tree" % (doc, ref, n, len(bad)))
    for ln, kind, p in bad:
        print("  line %d: %s %s" % (ln, kind, p))
