"""Synthetic case for the learner's development (docs/LEARN.md): a pause
code in which a zero's pause depends on the bit before, with a parity bit
after each byte. Not a catalogue protocol."""
SYNTH = True
FW = "pausecode.s"
CLK_HZ = 60_000_000
TX = [19]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (2 + 36 + 2 + 26) + 6) * 240
