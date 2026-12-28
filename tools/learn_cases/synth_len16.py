"""Synthetic case for the learner's development (docs/LEARN.md): a pulse
whose length is a 12-bit number in two bytes (low byte first), and one
whose length falls as a byte rises. Not a catalogue protocol."""
SYNTH = True
FW = "len16.s"
CLK_HZ = 2_000_000
TX = [2]
MESSAGE = [range(256), range(1, 8), range(256)]
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (2 * 2048 + 200 + 300 + 500) + 100) * 20
