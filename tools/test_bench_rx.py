"""tools/bench_rx.py on the golden model: the pattern made from a judge's
model, the replay that predicts a row, and the WaveForms script (no board,
no AD3).

SPDX-License-Identifier: Apache-2.0
"""

import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import bench_rx as rx  # noqa: E402
import proto_judge as pj  # noqa: E402


def _stim(pid):
    case = rx.case_of(pid)
    rig, rec, oe = rx.record(case)
    return case, rig, rx.stimulus(case, rec)


def test_pattern_fits_the_buffer_and_starts_and_ends_idle():
    case, rig, st = _stim("nes_gamepad")
    assert st["pins"] == [11, 12] and st["n"] <= rx.SAMPLES and st["step_ns"] % rx.AD3_NS == 0
    for p in st["pins"]:
        assert len(st["bits"][p]) == st["n"]
        assert st["bits"][p][:rx.LEAD] == [st["idle"][p]] * rx.LEAD          # the starting level first
        assert set(st["bits"][p]) == {0, 1}
    assert rig.out[0], "the gamepad case reports bytes"


def test_replay_gives_the_judges_outbox_at_every_phase():
    case, rig, st = _stim("nes_gamepad")
    for late, ppm in rx.REPLAYS:
        r2 = rx.replay(case, st, late, ppm)
        assert r2.out[0] == rig.out[0], (late, ppm)


def test_a_wrong_pattern_is_not_predicted_to_pass():
    """The clock line held at its idle level: the firmware reports nothing
    like the judge's run, so the replay is told apart."""
    case, rig, st = _stim("nes_gamepad")
    bad = dict(st, bits=dict(st["bits"]))
    bad["bits"][12] = [st["idle"][12]] * st["n"]
    assert rx.replay(case, bad, 50_000.0, 0.0).out[0] != rig.out[0]


def test_open_drain_rise_is_in_the_replay():
    """A released uio line rises RISE_NS late in the replay and at once
    with no rise time: the two replays differ in when Keyer sees the line."""
    case, rig, st = _stim("lm75")
    assert all(p < 8 for p in st["pins"])                       # I2C: both lines are uio pads, open drain
    slow = rx.replay(case, st, 50_000.0, 0.0)
    fast = rx.replay(case, st, 50_000.0, 0.0, rise={})
    assert slow.edges(4) != fast.edges(4)
    assert slow.out[0] == fast.out[0] == rig.out[0]


def test_a_sender_that_waits_for_keyer_is_refused():
    """eeprom24xx: Keyer is the I2C controller and the model the EEPROM;
    its answers follow Keyer's clock, so a fixed pattern is refused."""
    row = rx.classify("eeprom24xx")
    assert row["mode"] == "no" and "outbox" in row["why"]


@pytest.mark.parametrize("mode", range(4))
def test_spi_rows_one_for_each_mode(mode):
    case = rx.spi_case(mode)
    assert case["symbols"] == {"SPI_MODE": mode} and len(case["inbox"]) <= 16
    rig, rec, _ = rx.record(case)
    assert rig.out[0] == [b for fr in rx.SPI_TX for b in fr]               # the MOSI bytes, in the outbox
    if pj.sigrok_ready():
        case["check"](rig)
        other = rx.spi_case(mode ^ 1)                                       # the other clock phase reads other bytes
        with pytest.raises(AssertionError):
            other["check"](rig)


def test_script_sets_every_pattern_line():
    case, rig, st = _stim("nes_gamepad")
    js = rx.script(st, "rx_test")
    for p, (dio, ch) in rx.LINES.items():
        assert ("Patterns.Channels.%s.Output.text" % ch) in js
    assert js.count('Type.text = "Custom"') == len(st["pins"])
    assert js.count('Constant.text = "Z"') == len(rx.LINES) - len(st["pins"])   # a line not played is released
    assert '.Output.text = "PP"' in js and '.Output.text = "OD"' not in js      # ui pads: push-pull
    assert '.Idle.text = "1"' in js or '.Idle.text = "0"' in js                 # and held at their idle level
    assert "Patterns.States.Repeat.value = 1" in js and "rx_test.go" in js
    case, rig, st = _stim("lm75")
    js = rx.script(st, "rx_test")
    assert '.Output.text = "OD"' in js and '.Output.text = "PP"' not in js      # uio pads: open drain


def test_an_open_drain_line_idles_released():
    """FACTORY_LOG FB-066: with Idle "1" the AD3 drives an open-drain line
    high from the end of its run (measured), against Keyer if Keyer still
    holds it low; the first sweep's ds2408 failed in its last slot so."""
    for pid in ("lm75", "ds2408"):
        case, rig, st = _stim(pid)
        js = rx.script(st, "rx_test")
        assert '.Idle.text = "1"' not in js and '.Idle.text = "0"' not in js
        assert js.count('.Idle.text = "Z"') == len(rx.LINES)
    bad = dict(st, idle={p: 0 for p in st["pins"]})
    with pytest.raises(rx.RxError):
        rx.script(bad, "rx_test")


def test_changes_the_model_makes_apart_never_share_a_sample():
    """FB-066: the judge's I2C master changes SDA 0.3 us after SCL falls;
    at 530 ns a sample the two shared a sample nine times in rtc8564, and
    the board saw SDA first (a START in the middle of the address). Each
    change now has a sample of its own, in the model's order."""
    case, rig, st = _stim("rtc8564")
    b4, b5 = st["bits"][4], st["bits"][5]
    assert st["step_ns"] > 300 and st["moved"] >= 9
    assert not [k for k in range(1, st["n"]) if b4[k] != b4[k - 1] and b5[k] != b5[k - 1]]
    for late, ppm in rx.REPLAYS:
        assert rx.replay(case, st, late, ppm).out[0] == rig.out[0]
    case, rig, st = _stim("nes_gamepad")                   # a row with nothing to move is as it was
    assert st["moved"] == 0


def test_plan_is_the_surveys():
    """docs/bench_rx.json: every row has a mode and a reason or a pattern,
    and its settings are the tool's."""
    with open(rx.PLAN) as f:
        d = json.load(f)
    assert d["samples"] == rx.SAMPLES and [list(x) for x in d["replays"]] == [list(x) for x in rx.REPLAYS]
    ids = [r["id"] for r in d["rows"]]
    assert ids == rx.candidates() and len(set(ids)) == len(ids)
    for r in d["rows"]:
        assert r["mode"] in ("play", "no"), r         # "error": the survey stopped on the row (FB-069)
        if r["mode"] == "play":
            assert r["samples"] <= rx.SAMPLES and not r["why"] and all(x in (9, 10, 13, 14, 15) for x in r["lines"])
        else:
            assert r["why"]
    assert all(("spi_slave_mode%d" % m) in ids for m in range(4))


def test_the_page_is_the_plans_and_the_two_sweeps():
    """docs/bench_rx.md is `bench_rx.py page`: fresh, the first sweep's two
    fails in it with the second's 21 passes beside them."""
    for d, _, _ in rx.SWEEPS:
        if not os.path.exists(os.path.join(rx.OUT_DIR, d, "results.jsonl")):
            pytest.skip("the sweeps' ledgers are not in this checkout")
    text = rx.page_text()
    with open(rx.DOC) as f:
        assert f.read() == text, "run tools/bench_rx.py page"
    assert "**19 of 21 pass**, 2 fail" in text and "**21 of 21 pass**, 0 fail" in text
    rows = [ln for ln in text.splitlines() if ln.startswith("| ") and "`ds2408`" in ln or "`rtc8564`" in ln]
    assert len(rows) == 2 and all("**fail**" in ln and ln.rstrip().endswith("| **pass** |") for ln in rows)


@pj.need_sigrok()
def test_a_check_that_reads_the_outbox_gets_it():
    """swd's check reads Keyer's outbox, which a recording does not carry:
    the survey gives it the run's, and the row is "not played" for a reason
    of the wire's, not an AttributeError (FB-069). The check reads the wire
    with sigrok: the `protocols` workflow runs this, `check` skips it
    (FB-071)."""
    row = rx.classify("swd")
    assert row["mode"] == "no" and "AttributeError" not in row["why"], row
    assert "sampled at 1 MS/s" in row["why"] and "every 20 ns" in row["why"], row["why"]
    with open(rx.PLAN) as f:
        assert [r for r in json.load(f)["rows"] if r["id"] == "swd"][0]["why"] == row["why"]


@pj.need_sigrok()
def test_what_the_spi_rows_tell_apart():
    """Each SPI row against each build of the target, on the model: modes 1
    and 3 pass only with their own build; mode 0 also passes with build 3
    and mode 2 with build 1 (the page says so). sigrok reads each one: the
    `protocols` workflow runs this, `check` skips it (FB-071)."""
    got = {m: tuple(b for b in range(4) if rx.spi_cross(m, b)) for m in range(4)}
    assert got == rx.SPI_CROSS, got
    assert "not which of the two builds was loaded" in rx.page_text()


def test_no_survey_sweep_or_judging_without_sigrok(monkeypatch):
    """Without sigrok-cli or the pinned decoders a row's check returns
    before it reads the wire, so the survey would call a row playable, and
    a sweep would pass it, unseen: the three commands and spi_cross refuse
    (FB-071). The page is made from kept results and needs neither."""
    monkeypatch.setattr(pj, "sigrok_ready", lambda: False)
    for argv in (["survey", "nes_gamepad"], ["run", "--serial", "/dev/null"], ["judge", "nes_gamepad"]):
        with pytest.raises(rx.RxError, match="sigrok"):
            rx.main(argv)
    with pytest.raises(rx.RxError, match="sigrok"):
        rx.spi_cross(0, 0)
    assert "not which of the two builds was loaded" in rx.page_text()


def test_the_protocols_workflow_runs_these_with_sigrok():
    """`check` has no sigrok-cli, so the tests above that need it skip
    there; the `protocols` workflow has it and the pinned decoders, and
    runs this file with KEYER_REQUIRE_SIGROK set (FB-071)."""
    with open(os.path.join(ROOT, ".github", "workflows", "protocols.yaml")) as f:
        text = f.read()
    step = [ln for ln in text.splitlines() if "tools/test_bench_rx.py" in ln]
    assert len(step) == 1 and "pytest" in step[0], step
    before = text[:text.index(step[0])].splitlines()[-1]
    assert "KEYER_REQUIRE_SIGROK=1" in before and "KEYER_SIGROK_DECODERS=" in before, before
