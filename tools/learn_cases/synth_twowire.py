"""Synthetic case for the learner's development (docs/LEARN.md): one pulse
per bit on either of two lines, with two parity bits. Not a catalogue
protocol."""
SYNTH = True
FW = "twowire.s"
CLK_HZ = 1_000_000
TX = [4, 5]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (26 * 420 + 2400) + 1000
