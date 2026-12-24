"""Synthetic case for the learner's development (docs/LEARN.md): every half
byte followed by its parity bit, on one wire. Not a catalogue protocol."""
SYNTH = True
FW = "nibpar.s"
CLK_HZ = 12_000_000
TX = [21]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return len(messages) * 36 * 600 + 4000
