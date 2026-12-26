"""Synthetic case for the learner's development (docs/LEARN.md): delay
modulation (a zero's change depends on the bit before). Not a catalogue
protocol."""
SYNTH = True
FW = "delaymod.s"
CLK_HZ = 60_000_000
TX = [20]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (2 + 32 + 13) + 6) * 200
