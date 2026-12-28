"""Synthetic case for the learner's development (docs/LEARN.md): an
asynchronous frame of 13 bytes, seven message bytes with a different fixed
byte between each two. Not a catalogue protocol."""
SYNTH = True
FW = "async13.s"
CLK_HZ = 12_000_000
TX = [21]
MESSAGE = [range(256)] * 7
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (13 * 10 + 32) * 500 + 4000
