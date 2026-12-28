"""Synthetic case for the learner's development (docs/LEARN.md): a clocked
32-bit frame with a half clock period of 6 cycles and no pause inside the
word. Not a catalogue protocol."""
SYNTH = True
FW = "fck6w32.s"
CLK_HZ = 60_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 4
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (32 * 12 + 100) + 300
