"""Synthetic case for the learner's development (docs/LEARN.md): a break,
a sync byte, an identifier with parity bits, data and a checksum with
end-around carry. Not a catalogue protocol."""
SYNTH = True
FW = "linlike.s"
CLK_HZ = 12_000_000
TX = [18]
MESSAGE = [range(64), range(256), range(256)]
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (16 + 5 * 12 + 4) + 10) * 625
