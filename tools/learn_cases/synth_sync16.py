"""Synthetic case for the learner's development (docs/LEARN.md): Manchester
with a fixed word of 16 bits before the data. Not a catalogue protocol."""
SYNTH = True
FW = "sync16.s"
CLK_HZ = 12_000_000
TX = [22]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return len(messages) * 43 * 600 + 3000
