"""Synthetic case for the learner's development (docs/LEARN.md): a pulse
distance code of 38 kHz carrier bursts with a leader, 16 bits; two
messages back to back fit the capture memory. Not a catalogue protocol."""
SYNTH = True
FW = "irpd16.s"
CLK_HZ = 4_000_000
TX = [19]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (342 + 171 + 16 * 85 + 21 + 1020) + 100) * 104
