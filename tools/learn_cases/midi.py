"""Case file of `midi` (docs/LEARN.md 6), written from tools/judges/test_judge_midi.py.

The RTL case sends three MIDI messages that are not one shape (two note-ons
of three bytes sharing a status byte, then a one-byte timing clock), so one
message is the whole inbox, seven bytes, and N = 1. The status bytes (0x90
twice, 0xF8) are commands and keep the RTL case's values; the note and the
velocity of each note-on are data bytes and take the 7-bit values MIDI
allows (the judge's own generator draws them from 0 to 127).
"""
import os
import tempfile

import test_judge_midi as J

MESSAGE = []
for _msg, _pos, _rt in J.RTL_ITEMS:
    assert _pos is None
    MESSAGE += [[_msg[0]]] + [range(128)] * (len(_msg) - 1)
N = 1                      # one inbox of three messages of two shapes


def _items(messages):
    out = []
    for m in messages:
        i = 0
        for msg, pos, rt in J.RTL_ITEMS:
            out.append((list(m[i:i + len(msg)]), pos, rt))
            i += len(msg)
    return out


def cycles(messages, clk_hz):
    """rtl_case()'s run length for the bytes these messages put on the wire."""
    wire, _ = J.running_status(J.host_bytes(_items(messages)))
    return J.budget(0, len(wire), clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the messages replaced, then the timing check
    test_midi_rtl_case makes after it."""
    its = _items(messages)
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        errs = J.content_errors(rig.vcd(os.path.join(d, "rtl.vcd"), {"midi": J.MIDI}), its)
    assert not errs, "\n".join(errs)
    wire, _ = J.running_status(J.host_bytes(its))
    errs = J.timing_errors(rig.edges(J.MIDI), rig.clk_hz, len(wire), rig.cycle)
    assert not errs, "\n".join(errs)
