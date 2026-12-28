"""Synthetic case for the learner's development (docs/LEARN.md): a clocked
command frame with fixed leading bits under a CRC-7. Not a catalogue
protocol."""
SYNTH = True
FW = "crc7.s"
CLK_HZ = 12_000_000
TX = [20, 21]
MESSAGE = [range(64), range(256), range(256), range(256)]
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (5 * 20 + 12) * 40 + 1000
