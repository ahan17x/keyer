"""Synthetic case for the learner's development (docs/LEARN.md): NRZ with
start, even parity and stop, 38400 baud at 12 MHz. Not a catalogue protocol."""
SYNTH = True
FW = "nrz_par.s"
CLK_HZ = 12_000_000
TX = [21]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return (sum(len(m) for m in messages) * 12 + 12) * 313
