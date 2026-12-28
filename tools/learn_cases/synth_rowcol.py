"""Synthetic case for the learner's development (docs/LEARN.md): a matrix
of half bytes with a parity bit after every row and a row of column
parities, Manchester coded. Not a catalogue protocol."""
SYNTH = True
FW = "rowcol.s"
CLK_HZ = 12_000_000
TX = [21]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (5 + 30 + 5 + 4) * 500 + 3000
