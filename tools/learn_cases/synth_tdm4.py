"""Synthetic case for the learner's development (docs/LEARN.md): a bit
clock that never stops, a frame sync, four 8-bit slots to a frame, a
message going into whichever slot comes next. Not a catalogue protocol."""
SYNTH = True
FW = "tdm4.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)]
N = 5


def cycles(messages, clk_hz):
    return (len(messages) + 14) * 8 * 24 + 100
