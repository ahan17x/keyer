"""Synthetic case for the learner's development (docs/LEARN.md): three
commands of different lengths in one message, each in its own chip select
frame with its own fixed first byte. Not a catalogue protocol."""
SYNTH = True
FW = "cmd3.s"
CLK_HZ = 60_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 6
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (9 * 16 + 24) * 30 + 4000
