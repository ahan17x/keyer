"""Synthetic case for the learner's development (docs/LEARN.md): clock,
mode and data lines; a reset sequence on the mode line once, then for each
message a few mode bits around 16 data bits. Not a catalogue protocol."""
SYNTH = True
FW = "tap.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return 300 + len(messages) * (21 * 40 + 120) + 300
