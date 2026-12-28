"""Synthetic case for the learner's development (docs/LEARN.md): NRZ bytes
with an arithmetic checksum. Not a catalogue protocol."""
SYNTH = True
FW = "sumck.s"
CLK_HZ = 12_000_000
TX = [19]
MESSAGE = [range(256)] * 4
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * 5 * 12 + 12) * 1250
