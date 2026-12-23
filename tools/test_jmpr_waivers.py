"""The `; timing:` reasons on the computed jumps --check-timing cannot bound
(D-103, BUGS 162; FACTORY_LOG F-016 4) are kept true here.

Each reason names the set of addresses its JMPR can go to. The programs' own
tests run with tools/jmpr_record.py, which records every target the golden
model's JMPR really took; each must be in the named set, and each jump must
have been taken (so the check is not empty). The static half: a program
whose reason rests on "no WAITD to time" has none, and the registers the
reason bounds are written only as it says.

SPDX-License-Identifier: Apache-2.0
"""
import json
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
FW = os.path.join(REPO, "fw")
sys.path.insert(0, HERE)
import keyer_isa as isa  # noqa: E402
import keyerasm  # noqa: E402


def program(name):
    with open(os.path.join(FW, name)) as f:
        src = f.read()
    words, symbols, _, lines = keyerasm.assemble_lines(src)
    return src, words, symbols, lines


def jmpr(lines, reg):
    """(line, address, word) of the one `jmpr REG` of a program."""
    hits = [ln for ln in lines if re.match(r"\s*(\w+:)?\s*jmpr\s+%s\b" % reg, ln.text)]
    assert len(hits) == 1, [h.text for h in hits]
    return hits[0].no, hits[0].addr, hits[0].words[0]


def after_calls(words, lo, hi, callee):
    """Return addresses of the CALLs to `callee` in [lo, hi)."""
    out = set()
    for a in range(lo, hi):
        if a in words:
            d = isa.disasm(words[a]).split()
            if d[0].upper() == "CALL" and int(d[-1], 0) == callee:
                out.add(a + 1)
    return out


def cases():
    """name -> (file, register, line, address, word, allowed targets, a target
    other than a table start that the tests must reach, or None)."""
    out = {}
    _, words, sy, lines = program("i2c_slave.s")
    no, a, w = jmpr(lines, "r3")
    out["i2c_slave"] = ("i2c_slave.s", "r3", no, a, w,
                        {sy["TABLE"] + 2 * i for i in range(sy["TABLE_BYTES"])}, None)
    _, words, sy, lines = program("usb_hid_keyboard.s")
    no, a, w = jmpr(lines, "r5")
    starts = {sy[k] for k in ("d_getrep", "d_proto", "d_dev", "d_cfg", "d_rep")}
    out["usb_hid_keyboard"] = ("usb_hid_keyboard.s", "r5", no, a, w,
                               starts | after_calls(words, min(starts), sy["idle"], sy["send2"]), starts)
    _, words, sy, lines = program("usb_ls_device.s")
    no, a, w = jmpr(lines, "r6")
    out["usb_ls_device r6"] = ("usb_ls_device.s", "r6", no, a, w,
                               {sy[k] for k in ("hs_nak", "hs_stall", "in_data", "in_sin")}, None)
    no, a, w = jmpr(lines, "r5")
    labels = sorted(ln.addr for ln in lines if ln.label)
    end = min(x for x in labels if x > sy["cfg"])           # desc_end: the label after the tables
    out["usb_ls_device r5"] = ("usb_ls_device.s", "r5", no, a, w,
                               set(range(sy["dev"], sy["cfg"], 16)) | set(range(sy["cfg"], end, 16)),
                               {sy["dev"], sy["cfg"]})
    return out


CASES = cases()
TESTS = ["tools/test_fw_i2c_slave.py", "tools/test_fw_usb_ls_device.py",
         "tools/judges/test_judge_usb_hid_keyboard.py::test_usb_hid_keyboard_timing",
         "tools/judges/test_judge_usb_hid_keyboard.py::test_usb_hid_keyboard_errors"]


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    out = tmp_path_factory.mktemp("jmpr") / "rec.json"
    watch = {}
    for name, c in CASES.items():
        watch.setdefault(name, []).append([c[3], c[4]])
    env = dict(os.environ, KEYER_JMPR_RECORD=str(out), KEYER_JMPR_WATCH=json.dumps(watch),
               PYTHONPATH=HERE + os.pathsep + os.environ.get("PYTHONPATH", ""))
    p = subprocess.run([sys.executable, "-m", "pytest", "-p", "jmpr_record", "-q", "-p", "no:cacheprovider"]
                       + TESTS, cwd=REPO, env=env, capture_output=True, text=True, timeout=3600)
    assert p.returncode == 0, p.stdout[-3000:] + p.stderr[-2000:]
    with open(str(out)) as f:
        return json.load(f)


@pytest.mark.parametrize("name", sorted(CASES))
def test_every_target_taken_is_in_the_reasons_set(recorded, name):
    f, reg, no, addr, word, allowed, starts = CASES[name]
    seen = recorded.get(name, [])
    assert seen, "%s line %d: the tests never took this jump" % (f, no)
    targets = {t for pc, t, n in seen}
    assert targets <= allowed, "%s line %d (jmpr %s) went to %s, outside the reason's set" % (
        f, no, reg, sorted("0x%03X" % t for t in targets - allowed))
    if starts:
        assert targets - starts, "%s line %d: only table starts taken; no later packet" % (f, no)


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_jump_carries_its_reason_and_the_checker_passes(name):
    f, reg, no, addr, word, allowed, starts = CASES[name]
    with open(os.path.join(FW, f)) as fh:
        text = fh.read().splitlines()[no - 1]
    assert "; timing:" in text, text
    assert keyerasm.main([os.path.join(FW, f), "--check-timing"]) == 0


@pytest.mark.parametrize("f", ["i2c_slave.s", "usb_hid_keyboard.s"])
def test_no_waitd_in_the_programs_whose_reason_says_so(f):
    src, words, sy, lines = program(f)
    assert not [ln.text for ln in lines if re.match(r"\s*(\w+:)?\s*waitd\b", ln.text)]


def test_usb_ls_device_r6_holds_only_its_four_handlers():
    src, words, sy, lines = program("usb_ls_device.s")
    writes = [ln.text.split(";")[0].split() for ln in lines
              if re.search(r"\b(ldi|ldw|mov|add|addi|sub|andi|ori|xori|or|and|xor|rdlr|pop|serrx\w*|"
                           r"rds|swap|shr|shl|inc|dec|djnz|not)\s+r6\b", ln.text.split(";")[0])]
    assert writes and all(w[-2:-1] == ["r6,"] and w[-1] in ("hs_nak", "hs_stall", "in_data", "in_sin")
                          for w in writes), writes
