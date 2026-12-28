"""Synthetic case for the learner's development (docs/LEARN.md): step and
direction lines; the step period is a number in the message, the
direction a level. The numbers of steps are fixed (three, then two), as a
case file fixes the bytes that give a message its shape. Not a catalogue
protocol."""
SYNTH = True
FW = "steps.s"
CLK_HZ = 2_000_000
TX = [20, 21]
MESSAGE = [range(2), [3], range(4, 64), range(2), [2], range(4, 64)]
N = 1


def cycles(messages, clk_hz):
    return (len(messages) * 5 * 64 + 40) * 100
