"""Synthetic case for the learner's development (docs/LEARN.md): symbols of
four looked-up lengths, two message bits each. Not a catalogue protocol."""
SYNTH = True
FW = "ppm4.s"
CLK_HZ = 12_000_000
TX = [19]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (16 + 8 * 15 + 2 + 100) + 20) * 120
