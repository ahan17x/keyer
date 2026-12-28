"""Synthetic case for the learner's development (docs/LEARN.md): pulse
width code with a half-byte checksum over half bytes. Not a catalogue
protocol."""
SYNTH = True
FW = "nibsum.s"
CLK_HZ = 12_000_000
TX = [20]
MESSAGE = [range(16), range(256), range(256)]
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (14 + 24 * 4 + 20) * 400 + 2000
