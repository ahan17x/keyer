"""Synthetic case for the learner's development (docs/LEARN.md): a fast
asynchronous line (12 slots a bit) with a CRC-24, so that the CRC has to be
worked out while the frame is sent. Not a catalogue protocol."""
SYNTH = True
FW = "crc24f.s"
CLK_HZ = 60_000_000
TX = [19]
MESSAGE = [range(256)] * 6
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (9 * 20 + 40) * 24 + 2000
