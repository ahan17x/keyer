"""Synthetic case for the learner's development (docs/LEARN.md): three
digits, each sent as that many pulses. Not a catalogue protocol."""
SYNTH = True
FW = "dial.s"
CLK_HZ = 250_000
TX = [22]
MESSAGE = [range(1, 11)] * 3
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (3 * (100 + 30) + 60) + 20) * 250
