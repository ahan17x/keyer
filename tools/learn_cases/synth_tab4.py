"""Synthetic case for the learner's development (docs/LEARN.md): a table
code, two bits pick one of four symbols of different lengths. Not a
catalogue protocol."""
SYNTH = True
FW = "tab4.s"
CLK_HZ = 12_000_000
TX = [22]
MESSAGE = [range(256)]
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (5 + 4 * 8 + 12) + 6) * 250
