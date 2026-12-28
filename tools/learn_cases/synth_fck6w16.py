"""Synthetic case for the learner's development (docs/LEARN.md): a clocked
16-bit frame with a half clock period of 6 cycles. Not a catalogue protocol."""
SYNTH = True
FW = "fck6w16.s"
CLK_HZ = 60_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (16 * 12 + 80) + 300
