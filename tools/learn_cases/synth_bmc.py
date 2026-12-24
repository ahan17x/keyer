"""Synthetic case for the learner's development (docs/LEARN.md): biphase
mark code. Not a catalogue protocol."""
SYNTH = True
FW = "bmc.s"
CLK_HZ = 60_000_000
TX = [18]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * 30 + 6) * 300
