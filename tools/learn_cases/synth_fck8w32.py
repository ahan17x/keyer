"""Synthetic case for the learner's development (docs/LEARN.md): clock,
data and a latch pulse after a 32-bit word, half a clock period 8 cycles,
the clock held a little longer between the two halves. Not a catalogue
protocol."""
SYNTH = True
FW = "fck8w32.s"
CLK_HZ = 60_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 4
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (32 * 16 + 150) + 300
