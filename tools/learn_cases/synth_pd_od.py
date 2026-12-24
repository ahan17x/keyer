"""Synthetic case for the learner's development (docs/LEARN.md): pulse
distance coding on an open-drain line, MSB first, two start pulses and a
stop pulse. Not a catalogue protocol."""
SYNTH = True
FW = "pd_od.s"
CLK_HZ = 12_000_000
TX = [5]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return (len(messages) * (12 + 16 * 3 + 3 + 30) + 10) * 300
