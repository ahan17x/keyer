"""Synthetic case for the learner's development (docs/LEARN.md): a zero
is a change of the line, a one is none, and a change is put in after six
ones in a row (bit stuffing). Not a catalogue protocol."""
SYNTH = True
FW = "stuff6.s"
CLK_HZ = 12_000_000
TX = [22]
MESSAGE = [range(256)] * 4
N = 4


def cycles(messages, clk_hz):
    return (len(messages) * (4 + 32 + 5 + 2 + 11) + 6) * 120
