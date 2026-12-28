"""Synthetic case for the learner's development (docs/LEARN.md): pulse
width coding on an open-drain line. Not a catalogue protocol."""
SYNTH = True
FW = "pwm_od.s"
CLK_HZ = 60_000_000
TX = [3]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (400 + 24 * 71 + 110) + 100) * 60
