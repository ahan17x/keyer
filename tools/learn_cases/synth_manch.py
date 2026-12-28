"""Synthetic case for the learner's development (docs/LEARN.md): Manchester
with a preamble, about 100 kbit/s at 60 MHz. Not a catalogue protocol."""
SYNTH = True
FW = "manch.s"
CLK_HZ = 60_000_000
TX = [22]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return len(messages) * 31 * 602 + 3000
