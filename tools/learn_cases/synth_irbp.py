"""Synthetic case for the learner's development (docs/LEARN.md): a bi-phase
code of 36 kHz carrier bursts, 14 bits. Not a catalogue protocol."""
SYNTH = True
FW = "irbp.s"
CLK_HZ = 2_000_000
TX = [20]
MESSAGE = [range(32), range(128)]
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (14 * 64 + 2040) + 100) * 56
