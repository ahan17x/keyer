"""Synthetic case for the learner's development (docs/LEARN.md): NRZ bytes
with a Fletcher checksum (two sums modulo 255). Not a catalogue protocol."""
SYNTH = True
FW = "fletch.s"
CLK_HZ = 12_000_000
TX = [20]
MESSAGE = [range(256)] * 5
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * 7 * 12 + 12) * 312
