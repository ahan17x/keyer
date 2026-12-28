"""Synthetic case for the learner's development (docs/LEARN.md): levels
with a zero put in after five ones in a row, and no end mark (the line
goes back to rest after the last bit). Not a catalogue protocol."""
SYNTH = True
FW = "stuffend.s"
CLK_HZ = 12_000_000
TX = [18]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (1 + 16 + 4 + 1 + 11) + 6) * 140
