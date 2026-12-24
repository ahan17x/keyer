"""Tests of the learning test's pool rule and rig (docs/LEARN.md,
tools/learn_pool.py, tools/learn_rig.py). The reference case is `uart`,
which is not in the pool.

SPDX-License-Identifier: Apache-2.0
"""
import hashlib
import json
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import learn_pool as lp  # noqa: E402
import learn_rig as lr  # noqa: E402

R0 = "0" * 64


def test_pool_rule():
    pool = lp.pool()
    assert len(pool) == 58 and "uart" not in pool and "aud" not in pool and "seven_segment" not in pool
    for j in pool:
        f = lp.facts(j)
        assert f["models"] == 0 and f["inbox"] > 0 and f["max_words"] <= 256 and 1 <= len(f["tx"]) <= 4
    with open(os.path.join(HERE, "..", "docs", "LEARN.md")) as fh:
        doc = fh.read()
    listed = doc.split("**58 of the 109 judges**:")[1].split("Left out by the rule")[0]
    assert sorted(x.strip(" .") for x in listed.replace("\n", " ").split(",")) == pool


def test_draw_is_the_documented_rule():
    pool = lp.pool()
    want = sorted(pool, key=lambda j: hashlib.sha256(("keyer-learn|%s|%s" % (R0, j)).encode("ascii")).hexdigest())
    assert lp.order(R0) == want and lp.draw(R0) == want[:20] and len(set(want)) == 58


def test_routes():
    d = lr.route([4, 5])
    assert d["kind"] == "direct" and d["group"] == 1 and d["mask"] == 3 and d["loop"] is None
    m = lr.route([4, 21, 22])
    assert m["kind"] == "loop" and m["group"] == 3 and m["spare"] == [18]
    assert [c["extra"] for c in m["chan"]] == [2, 0, 0]
    with pytest.raises(ValueError):
        lr.route([4, 5, 6, 7, 21])


def test_lag_is_one_constant_per_route():
    assert lr._lag("direct") == lr._lag("loop") > 0


def _edges_match(c, r, rec):
    for ch, e in zip(lr.route(c.TX)["chan"], r["edges"]):
        truth = [list(x) for x in rec.edges(ch["pad"])]
        got = [x for x in e if x[0] > 0]
        assert got == truth[1:len(got) + 1] and (len(got) == len(truth) - 1 or not r["complete"])


def test_listening_equals_the_pads_uart():
    c = lr.case("uart")
    r, rec = lr.record(c, [[0x4B, 0x65, 0x79, 0x65, 0x72, 0x00, 0xFF]])
    assert r["complete"] and len(r["windows"]) == 1
    _edges_match(c, r, rec)


def test_windows_join_and_mixed_route():
    """A signal of 5000 changes on a uio pin and two uo pins: eight windows,
    every recorded change equal to the pads, cut at MAX_WINDOWS."""
    src = """        ldi r1, 250
        ldi r2, 5
outer:  set 21
        oen 4
        delay 3
        clr 21
        oef 4
        delay 7
        set 22
        clr 22
        djnz r1, outer
        ldi r1, 250
        delay 200
        djnz r2, outer
        halt
"""
    w = lr.assemble_text(src, 60_000_000)
    c = types.SimpleNamespace(TX=[4, 21, 22], CLK_HZ=60_000_000, cycles=lambda m, clk: 70000, ID="x")
    r, rec = lr.record(c, [[1]], words=w)
    assert len(r["windows"]) == lr.MAX_WINDOWS and not r["complete"]
    _edges_match(c, r, rec)
    assert sum(len(e) for e in r["edges"]) > 3000


def test_join_refuses_windows_that_disagree():
    a = [(0, 0), (10, 1), (20, 0), (30, 1)]
    assert lr.join([a, [(15, 1), (20, 0), (30, 1), (40, 0)]])[-1] == (40, 0)
    with pytest.raises(ValueError):
        lr.join([a, [(15, 1), (21, 0), (30, 1), (40, 0)]])
    with pytest.raises(ValueError):
        lr.join([a, [(15, 0), (20, 0), (30, 1), (40, 0)]])


def test_training_lists_follow_section_5():
    c = lr.case("uart")
    t = lr.training_lists(c, R0)
    kinds = [k for k, _ in t]
    assert kinds == ["base"] + ["flip"] * 56 + ["random"] * 16 + ["multi"] * 4
    base = t[0][1][0]
    for _, (m,) in t[1:57]:
        assert sum(bin(a ^ b).count("1") for a, b in zip(m, base)) == 1
    assert t == lr.training_lists(c, R0) and t != lr.training_lists(c, "1" * 64)
    assert lr.trial_messages(c, R0, 1) != lr.trial_messages(c, R0, 2)


def test_wrong_program_adds_one_instruction():
    src = "start:  pop r3\n        push r3\n        jmp start\n"
    w = lr.wrong_program(src)
    assert w.count("xori r3, 0xFF") == 1 and len(w.splitlines()) == 4
    with pytest.raises(ValueError):
        lr.wrong_program("        halt\n")


@lr.pj.need_sigrok()
def test_uart_case_accepted_and_checked():
    c = lr.case("uart")
    assert lr.accept(c, log=lambda s: None)
    with open(os.path.join(HERE, "..", "fw", "uart.s")) as fh:
        src = fh.read()
    assert lr.check(c, src, lr.DEV_R)["passed"]
    assert not any(p for p, _ in lr.check(c, src, lr.DEV_R, wrong=True)["trials"])
    assert not lr.check(c, "        nosuch r1\n", lr.DEV_R)["passed"]
    words = lr.assemble_text(src, c.CLK_HZ)
    assert lr.twin(c, words, lr.trial_messages(c, lr.DEV_R, 1))[0]
    assert not lr.twin(c, lr.assemble_text(lr.wrong_program(src), c.CLK_HZ), lr.trial_messages(c, lr.DEV_R, 1))[0]


def test_recordings_file_names_nothing(monkeypatch):
    c = lr.case("uart")
    monkeypatch.setattr(lr, "training_lists", lambda c, R: [("base", [[1, 2, 3, 4, 5, 6, 7]]),
                                                            ("random", [[9, 8, 7, 6, 5, 4, 3]]),
                                                            ("random", [[0, 0, 0, 0, 0, 0, 0]])])
    f = lr.recordings_file(c, R0, case_no=7)
    text = json.dumps(f)
    assert "uart" not in text.lower() and f["case"] == 0 and f["channels"] == [{"pad": 18}]    # no draw position
    assert sorted(f) == ["case", "channels", "clock_hz", "format", "listener", "message_bytes",
                         "pullups_on_uio", "recordings"]
    assert sorted(f["recordings"][0]) == ["edges", "end", "messages", "windows"]
    for r in f["recordings"]:              # `end` is the last capture entry's cycle, not the judge's run length
        w = r["windows"][-1]
        assert r["end"] == w["armed"] + lr._lag("loop") + sum(d for d, _ in w["entries"])
        assert r["edges"][0][-1][0] <= r["end"]
    g = lr.recordings_file(c, R0, case_no=7, shuffle=True)
    assert [r["messages"] for r in g["recordings"]] == [[[9, 8, 7, 6, 5, 4, 3]], [[0] * 7], [[1, 2, 3, 4, 5, 6, 7]]]
    assert [r["edges"] for r in g["recordings"]] == [r["edges"] for r in f["recordings"]]


def test_quick_recording_equals_the_rig():
    """record_quick (development only) gives record()'s changes after the
    start, on the reference case and on a uio pin beside uo pins."""
    c = lr.case("uart")
    msgs = [[0x4B, 0x65, 0x79, 0x65, 0x72, 0x00, 0xFF]]
    a, _ = lr.record(c, msgs)
    b = lr.record_quick(c, msgs)
    assert [[x for x in e if x[0] > 0] for e in a["edges"]] == [[x for x in e if x[0] > 0] for e in b["edges"]]
    assert [e[0][1] for e in a["edges"]] == [e[0][1] for e in b["edges"]] and b["complete"]
    src = "        delay 100\n        od 4\n        clr 4\n        set 21\n        delay 9\n        set 4\n        clr 21\n        halt\n"
    w = lr.assemble_text(src, 60_000_000)
    c2 = types.SimpleNamespace(TX=[4, 21], CLK_HZ=60_000_000, cycles=lambda m, clk: 600, ID="x")
    a, _ = lr.record(c2, [[1]], words=w)
    b = lr.record_quick(c2, [[1]], words=w)
    assert [[x for x in e if x[0] > 0] for e in a["edges"]] == [[x for x in e if x[0] > 0] for e in b["edges"]]


def test_a_run_that_cannot_be_recorded_is_left_out(monkeypatch):
    """LEARN.md 5: a run that needs more than 8 windows, or that the engine
    could not record, is not in the file; the others are."""
    c = lr.case("uart")
    lists = [("base", [[1] * 7]), ("random", [[2] * 7]), ("random", [[3] * 7]), ("random", [[4] * 7])]
    monkeypatch.setattr(lr, "training_lists", lambda c, R: lists)
    real = lr.record

    def fake(c, msgs, words=None, io_list=None):
        if msgs[0][0] == 2:
            raise lr.NotRecorded("windows disagree where they overlap")
        r, rec = real(c, msgs, words, io_list)
        if msgs[0][0] == 3:
            r["complete"] = False
        return r, rec

    monkeypatch.setattr(lr, "record", fake)
    f = lr.recordings_file(c, R0)
    assert [r["messages"][0][0] for r in f["recordings"]] == [1, 4]
    assert [(k, why) for k, _, why in lr.LEFT_OUT] == [("random", "windows disagree where they overlap"),
                                                       ("random", "more than 8 windows")]


def test_the_judge_counts_from_the_start():
    """rig.cycle, rig.m.cycle and the outbox times are counted from the
    cycle the firmware starts, as the trace is (not from reset)."""
    c = lr.case("uart")
    msgs = [[1, 2, 3, 4, 5, 6, 7]]
    n = int(c.cycles(msgs, c.CLK_HZ))
    rec, _ = lr.run_chip(lr.speaker_words(c), lr.LEARNED, c.TX, lr.inbox_of(msgs), n, c.CLK_HZ)
    assert rec.t0 > 1000 and rec.cycle == n and rec.m.cycle == n
    assert rec.trace[-1][0] < n and all(0 <= t <= n for t in rec.out_at[0])


@lr.pj.need_sigrok()
def test_wrong_program_control_that_cannot_be_made(tmp_path, monkeypatch):
    """A learned program with no literal POP, or one that no longer fits
    with the added instruction, makes the wrong-program control 'not
    testable', neither held nor failed; the changed-message control runs."""
    c = lr.case("uart")
    with open(os.path.join(HERE, "..", "fw", "uart.s")) as fh:
        src = fh.read()
    d = tmp_path / "l"
    (d / "out").mkdir(parents=True)
    (d / "out_shuffled").mkdir()
    (d / "out" / "result.json").write_text('{"status": "learned", "reason": ""}')
    (d / "out" / "program.s").write_text(src)
    (d / "out_shuffled" / "result.json").write_text('{"status": "declined", "reason": "labels"}')
    monkeypatch.setattr(lr, "wrong_program", lambda s: (_ for _ in ()).throw(ValueError("the program has no POP")))
    monkeypatch.setattr(lr, "twin", lambda *a, **k: (True, "skipped in this test"))
    r = lr.verdict(c, lr.DEV_R, str(d))
    assert r["passed"] and r["wrong"]["held"] is None and "no POP" in r["wrong"]["note"]
    assert r["changed"]["held"] and len(r["changed"]["trials"]) == 3
    t = lr.report([])
    assert "0 of 0" in t
    p = tmp_path / "result-uart.json"
    p.write_text(json.dumps(r))
    t = lr.report([str(p)], planned=["uart", "nosuch"])
    assert "not testable" in t and "| nosuch | - | - | no verdict |" in t and "**1 of 2 pass.**" in t


@lr.pj.need_sigrok()
def test_quick_check_equals_the_rig(monkeypatch):
    """run_tile (check --quick, development only) shows the judge what
    run_chip shows it: the same changes at the same cycles and the same
    verdicts, on the reference case."""
    c = lr.case("uart")
    msgs = lr.trial_messages(c, lr.DEV_R, 1)
    n = int(c.cycles(msgs, c.CLK_HZ))
    w = lr.speaker_words(c)
    a, _ = lr.run_chip(w, lr.LEARNED, c.TX, lr.inbox_of(msgs), n, c.CLK_HZ)
    b, _ = lr.run_tile(w, c.TX, lr.inbox_of(msgs), n, c.CLK_HZ)
    assert [x for x in a.edges(c.TX[0]) if x[0] > 1] == [x for x in b.edges(c.TX[0]) if x[0] > 1]
    assert a.out == b.out and b.cycle == n and b.m.cycle == n
    monkeypatch.setattr(lr, "QUICK", True)
    with open(os.path.join(HERE, "..", "fw", "uart.s")) as fh:
        src = fh.read()
    assert lr.check(c, src, lr.DEV_R)["passed"]
    assert not any(p for p, _ in lr.check(c, src, lr.DEV_R, wrong=True)["trials"])
    assert lr.twin(c, w, msgs)[0]
