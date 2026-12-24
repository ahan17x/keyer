"""Synthetic case for the learner's development (docs/LEARN.md): a frame of
nine bytes on one wire that the device says twice. Not a catalogue
protocol."""
SYNTH = True
FW = "twice9.s"
CLK_HZ = 12_000_000
TX = [21]
MESSAGE = [range(256)] * 9
N = 1


def cycles(messages, clk_hz):
    return len(messages) * (2 * (90 + 14) + 30) * 600 + 4000
