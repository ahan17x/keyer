"""Synthetic case for the learner's development (docs/LEARN.md): two bytes,
each in its own select pulse, on a clock that rests high with a half
period of 12 cycles. Not a catalogue protocol."""
SYNTH = True
FW = "fck12w16.s"
CLK_HZ = 60_000_000
TX = [0, 1, 2]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (2 * 20 * 12 + 100) + 300
