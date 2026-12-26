"""Synthetic case for the learner's development (docs/LEARN.md): two bits
pick one of four chip patterns. Not a catalogue protocol."""
SYNTH = True
FW = "pair4.s"
CLK_HZ = 12_000_000
TX = [18]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (3 + 32 + 11) + 6) * 120
