"""Synthetic case for the learner's development (docs/LEARN.md): NRZ at
six cycles a bit, 10 Mbit/s at 60 MHz. Not a catalogue protocol."""
SYNTH = True
FW = "fast.s"
CLK_HZ = 60_000_000
TX = [20]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return len(messages) * 160 + 200
