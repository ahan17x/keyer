"""Synthetic case for the learner's development (docs/LEARN.md): three
pulse positions, each a number (a byte) in units of 4 us. Not a catalogue
protocol."""
SYNTH = True
FW = "ppmnum.s"
CLK_HZ = 12_000_000
TX = [20]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (3 * (75 + 175 + 255) + 75 + 1000) + 100) * 48
