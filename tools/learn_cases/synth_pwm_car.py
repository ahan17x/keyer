"""Synthetic case for the learner's development (docs/LEARN.md): a pulse
width code of carrier bursts. Not a catalogue protocol."""
SYNTH = True
FW = "pwm_car.s"
CLK_HZ = 12_000_000
TX = [21]
MESSAGE = [range(256), range(16)]
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (96 + 24 + 12 * 72 + 520) + 100) * 300
