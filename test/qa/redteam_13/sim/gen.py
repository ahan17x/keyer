#!/usr/bin/env python3
"""Write the frozen RTL of one tile kind (git show keyer-s5:src/...) into OUT,
with mutant MUT (rt.py's MUTS) applied, or none for 'frozen'.
    python3 gen.py MUT keyer_|keyer_s0_ OUT"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "harness", "formal", "timing"))
import run as R, rt
mut, pre, out = sys.argv[1:4]
os.makedirs(out, exist_ok=True)
for f in R.TILE_FILES + ["isa"]:
    name = pre + f + (".vh" if f == "isa" else ".v")
    text = R.frozen(name)
    if mut != "frozen" and rt.MUTS[mut][0] == f:
        text = rt.MUTS[mut][1](text, pre == "keyer_s0_")
    open(os.path.join(out, name), "w").write(text)
