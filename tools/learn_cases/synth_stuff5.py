"""Synthetic case for the learner's development (docs/LEARN.md): levels
with a zero put in after five ones in a row (bit stuffing). Not a
catalogue protocol."""
SYNTH = True
FW = "stuff5.s"
CLK_HZ = 12_000_000
TX = [21]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (2 + 16 + 3 + 3 + 11) + 6) * 160
