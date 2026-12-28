"""Synthetic case for the learner's development (docs/LEARN.md): serial
8E1 whose sender takes a data-dependent time before every character.
Not a catalogue protocol."""
SYNTH = True
FW = "serbranch.s"
CLK_HZ = 12_000_000
TX = [23]
MESSAGE = [range(256)] * 4
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * 4 * 13 + 12) * 104
