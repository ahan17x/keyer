#!/usr/bin/env python3
"""Build docs/REVIEW.md from review/top.md and the per-part SECTION.md files.

    python3 review/assemble.py          # writes docs/REVIEW.md
    python3 review/assemble.py --check  # exit 1 if docs/REVIEW.md is stale

Each part is written where its scripts live (review/p1 ... review/p4); this
only concatenates them, in order, under one header. A part whose SECTION.md
does not exist yet appears as "pending".
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PARTS = [
    ("## 1. Area and timing in the RTL", ["review/p1/SECTION.md"]),
    ("## 2. What the firmware says the hardware lacks", ["review/p2/SECTION.md"]),
    ("## 3. Candidate additions, sized without a layout run", [
        "review/p3/a_crc/SECTION.md",
        "review/p3/b_clock_recovery/SECTION.md",
        "review/p3/c_bitflip/SECTION.md",
        "review/p3/d_direct_pass/SECTION.md",
        "review/p3/e_top2/SECTION.md",
    ]),
    ("## 4. Reading as a judge", ["review/p4/SECTION.md"]),
]


def read(rel):
    p = os.path.join(ROOT, rel)
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return f.read().strip() + "\n"


def build():
    out = [read("review/top.md") or "# Independent review of Keyer at `keyer-s5`\n"]
    for heading, files in PARTS:
        texts = [(f, read(f)) for f in files]
        first = next((t for _, t in texts if t), "")
        if len(files) > 1 or not first.startswith(heading):
            out.append(heading + "\n")
        if len(files) > 1:
            intro = read("review/p3/INTRO.md")
            if intro:
                out.append(intro)
        for f, t in texts:
            out.append(t if t else "*(pending: `%s`)*\n" % f)
    return "\n".join(out)


def main():
    text = build()
    path = os.path.join(ROOT, "docs/REVIEW.md")
    if "--check" in sys.argv:
        with open(path) as f:
            sys.exit(0 if f.read() == text else 1)
    with open(path, "w") as f:
        f.write(text)
    print("docs/REVIEW.md: %d lines" % text.count("\n"))


if __name__ == "__main__":
    main()
