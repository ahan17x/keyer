"""Synthetic case for the learner's development (docs/LEARN.md): a
checksum over the bytes sent, one of which holds a computed parity bit. Not
a catalogue protocol."""
SYNTH = True
FW = "sum2c.s"
CLK_HZ = 12_000_000
TX = [4, 5, 6]
MESSAGE = [range(128), range(256), range(256)]
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (4 * 16 + 10) * 20 + 1000
