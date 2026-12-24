"""Case file of `i2s` (docs/LEARN.md 6), written from tools/judges/test_judge_i2s.py.

One message is one stereo frame as the host sends it: four inbox bytes, left
high, left low, right high, right low, any value, except that a frame of two
zero words is not a message (it is silence, which the judge leaves out of
what it compares; the judge's own messages() never sends one). The RTL case
sends three frames, so N = 3.
"""
import os
import tempfile

import test_judge_i2s as J

MESSAGE = [range(256)] * 4
N = len(J.RTL_FRAMES)      # the RTL case sends three frames


def valid(message):
    return any(message)


def _sck_hz(clk_hz):
    return J.SCK_HZ if clk_hz == J.pj.CLOCKS[0] else J.BENCH_SCK_HZ


def _frames(messages):
    return [((m[0] << 8) | m[1], (m[2] << 8) | m[3]) for m in messages]


def cycles(messages, clk_hz):
    """rtl_case()'s run length for this many frames."""
    per = J.period_cycles(clk_hz, _sck_hz(clk_hz))
    return int(400 + (2 + 2 * J.WORD * (len(messages) + 2)) * per)


def judge(rig, messages):
    """rtl_case()'s check with the frames replaced, then the timing check
    that test_i2s_rtl_case makes after it."""
    msg = _frames(messages)
    sck, ws, sd = rig.edges(J.SCK), rig.edges(J.WS), rig.edges(J.SD)
    words, problems = J.words_from_edges(sck, ws, sd)
    assert not problems, problems[:5]
    mine, order = J.frames_of([(c, v) for c, v, _ in words])
    assert not order, order
    assert J.sound(mine) == msg, "sent %s, the edges read %s" % (msg, mine)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        frames, problems = J.decoded(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    assert J.sound(frames) == msg, "sent %s, sigrok read %s" % (msg, frames)
    t_ns = 1e9 / _sck_hz(rig.clk_hz)
    problems = J.timing_problems(rig.edges(J.SCK), rig.edges(J.WS), rig.edges(J.SD), rig.clk_hz, rig.cycle,
                                 0.9 * t_ns, 1.1 * t_ns)
    assert not problems, problems[:5]
