"""Synthetic case for the learner's development (docs/LEARN.md): a time
code whose groups of bits each end in their own parity bit. Not a catalogue
protocol."""
SYNTH = True
FW = "parts.s"
CLK_HZ = 12_000_000
TX = [23]
MESSAGE = [range(128), range(64), range(256), range(32)]
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (5 + 29 * 5 + 10) * 300 + 2000
