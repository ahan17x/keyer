"""Synthetic case for the learner's development (docs/LEARN.md): a 32-bit
frame in a select pulse on a clock with a half period of 14 cycles, data
changing with the rising edge. Not a catalogue protocol."""
SYNTH = True
FW = "fck14w32.s"
CLK_HZ = 60_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 4
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (34 * 28 + 150) + 300
