"""Case file of `tdm_audio` (docs/LEARN.md 6), written from tools/judges/test_judge_tdm_audio.py.

One message is one frame as the host writes it: eight inbox bytes, the four
16-bit slots high byte first, any value. The RTL case sends two frames, so
N = 2. A frame of eight zero bytes is silence to the judge (it cannot tell
it from a frame with no data), so it is not a message. The judge's RTL case
takes its frames as one message that silence must not split; so does
judge() here with the frames of a run.
"""
import os
import tempfile

import test_judge_tdm_audio as J

MESSAGE = [range(256)] * (2 * J.SLOTS)
N = 2                      # the RTL case sends two frames


def valid(message):
    return any(message)


def cycles(messages, clk_hz):
    """rtl_case()'s run length: a frame more than the frames sent, and four bits."""
    F = J.frame_cycles(int(clk_hz), J.BENCH_FS_HZ)
    return int((len(messages) + 1) * F + 4 * J.bit_cycles(int(clk_hz), J.BENCH_FS_HZ))


def judge(rig, messages):
    """rtl_case()'s check with the frames replaced (test_tdm_audio_rtl_case
    adds no other check)."""
    msg = bytes(b for m in messages for b in m)
    edges = {n: rig.edges(p) for n, p in J.PINS.items()}
    frames, partial, errors = J.receiver_frames(edges)
    assert not errors, errors[:3]
    bad = J.compare(frames, partial, [msg])
    assert not bad, "the judge's receiver: " + "; ".join(bad)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        frames, partial, problems = J.sigrok_frames(rig.vcd(os.path.join(d, "rtl.vcd"), J.PINS))
    assert not problems, problems[:5]
    bad = J.compare(frames, partial, [msg])
    assert not bad, "sigrok: " + "; ".join(bad)
