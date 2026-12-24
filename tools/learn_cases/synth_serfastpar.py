"""Synthetic case for the learner's development (docs/LEARN.md): serial
8E1 at eight cycles a bit, the parity worked out before the character.
Not a catalogue protocol."""
SYNTH = True
FW = "serfastpar.s"
CLK_HZ = 60_000_000
TX = [22]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return len(messages) * 3 * 200 + 400
