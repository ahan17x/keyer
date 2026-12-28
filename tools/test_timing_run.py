"""formal/timing/run.py without its engines: the free stand-ins that tile_W
and tile_H prove against, and the planted bugs' edits."""
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "formal", "timing"))
import run  # noqa: E402

CHIP = ("tt_um_ahan17x_keyer", "keyer_front", "keyer_xbar")
UNITS = [p + u for p in ("keyer_", "keyer_s0_") for u in run.TILE_FILES[1:]]


def src(name):
    return open(os.path.join(ROOT, "src", name + ".v")).read()


def ports(text):
    text = re.sub(r"/\*.*?\*/|//[^\n]*", " ", text, flags=re.S)
    head = re.search(r"^module\b.*?\)\s*;", text, re.M | re.S).group(0)
    return re.findall(r"\b(input|output)\s+(?:wire|reg)\s*(\[[^\]]*\])?\s*(\w+)", head)


@pytest.mark.parametrize("unit", UNITS)
def test_a_stand_in_has_the_ports_and_every_output_free(unit):
    text = src(unit)
    stub = run.free_stub(text)
    assert ports(stub) == ports(text) and len(ports(text)) > 4
    outs = [n for d, _, n in ports(text) if d == "output"]
    assert re.findall(r"assign (\w+) = \$anyseq;", stub) == outs
    body = stub.split(");", 1)[1]
    assert len([ln for ln in body.split("\n") if ln.strip()]) == len(outs) + 1   # and endmodule
    assert "assume" not in stub and "always" not in stub


def test_a_stand_in_with_an_output_it_cannot_read_is_an_error():
    with pytest.raises(SystemExit):
        run.free_stub("module m (\n input wire a,\n output logic [1:0] b\n);\nendmodule\n")


def test_every_bug_names_real_tasks_and_edits_one_place():
    tasks = run.tasks()
    for name, bug in run.BUGS.items():
        olds = bug[1] if isinstance(bug[1], tuple) else (bug[1],)
        news = bug[2] if isinstance(bug[2], tuple) else (bug[2],)
        assert len(olds) == len(news) and bug[3], name
        chip = bug[0] in CHIP                 # one file for the chip, not one per tile kind
        assert all(t in tasks and (t == "chip_T" if chip else "s0" + t in tasks) for t in bug[3]), name
        for pre in ([""] if chip else [bug[5]] if len(bug) > 5 else ["keyer_", "keyer_s0_"]):
            for o in olds:
                o = run.s0name(o) if pre == "keyer_s0_" else o
                assert src(pre + bug[0]).count(o) == 1, (name, pre)


def test_the_attack_rounds_are_whole_and_in_the_suite():
    assert {n: len(r) for n, r in run.ROUNDS.items()} == {1: 20, 2: 20, 3: 20}
    names = [b for r in run.ROUNDS.values() for b in r]
    assert len(set(names)) == 60 and set(names) <= set(run.BUGS)
    assert not set(names) & set(run.QA_P1B) and len(run.QA_P1B) == 18
