"""Shared helpers for the review/p2 measurements (firmware evidence).

Every script in review/p2 reads the firmware and the firmware branch's own
tools from a git revision (default origin/fw), never from the working tree:

    FW_REV=origin/fw python3 review/p2/<script>.py

`tree()` extracts `fw tools docs` of that revision into a temporary
directory once per process (or reuses $KEYER_FW_TREE if it is set to a
directory that already holds such an extract) and puts its `tools/` on
sys.path, so the assembler, the encoding table and the timing check used
are the ones of the measured commit.
"""
import atexit
import glob
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HERE = os.path.dirname(os.path.abspath(__file__))
REV = os.environ.get("FW_REV", "origin/fw")

_tree = None


def rev_sha():
    return subprocess.check_output(["git", "-C", REPO, "rev-parse", "--short", REV], text=True).strip()


def tree():
    """Path of a read-only extract of REV (fw/, tools/, docs/)."""
    global _tree
    if _tree:
        return _tree
    t = os.environ.get("KEYER_FW_TREE")
    if t and os.path.isdir(os.path.join(t, "fw")):
        _tree = t
    else:
        _tree = tempfile.mkdtemp(prefix="keyer-fw-")
        atexit.register(shutil.rmtree, _tree, True)
        ar = subprocess.Popen(["git", "-C", REPO, "archive", REV, "fw", "tools", "docs"], stdout=subprocess.PIPE)
        subprocess.check_call(["tar", "-x", "-C", _tree], stdin=ar.stdout)
        ar.wait()
    sys.path.insert(0, os.path.join(_tree, "tools"))
    return _tree


def programs():
    """Sorted list of (name, path) for every fw/*.s."""
    return [(os.path.basename(p), p) for p in sorted(glob.glob(os.path.join(tree(), "fw", "*.s")))]


class Ins:
    """One assembled word with its source line."""
    __slots__ = ("addr", "word", "name", "ops", "line", "text", "label", "is_data")

    def __repr__(self):
        return "%03X %s %s" % (self.addr, self.name, self.ops)


def assemble(path, symbols=None):
    """Returns (list of Ins in address order, symbols, parsed lines).

    A `.word` is kept as an Ins with name '.word' and is_data = True."""
    tree()
    import keyerasm
    import keyer_isa as isa
    with open(path) as f:
        src = f.read()
    words, syms, _listing, lines = keyerasm.assemble_lines(src, symbols=symbols)
    out = []
    for ln in lines:
        for i, w in enumerate(ln.words):
            x = Ins()
            x.addr, x.word, x.line, x.text = ln.addr + i, w, ln.no, ln.text
            x.label = ln.label if i == 0 else None
            x.is_data = ln.op == ".word"
            if x.is_data:
                x.name, x.ops = ".word", {}
            else:
                ins, ops = isa.decode(w)
                x.name = ins.name if ins else "ILLEGAL"
                x.ops = ops
            out.append(x)
    out.sort(key=lambda x: x.addr)
    return out, syms, lines


def write(path, text):
    with open(os.path.join(HERE, path), "w") as f:
        f.write(text)
