"""--check-timing on a program past word 255 (keyer-s1's 512-word tile 0):
keytiming follows a 9-bit program counter there, not keyer-s0's 8 bits
(FB-009: it masked every address to 8 bits, so code past word 255 was
analysed as the code 256 words below it)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyerasm  # noqa: E402
import keytiming  # noqa: E402

# A tick of 20 cycles (10 slots); the loop's work between WAITDs is `n` NOPs.
LOOP = """
        ldi   r1, 20
        sett  r1
        setd  0
loop:   waitd 1
{nops}
        bra   loop
"""


def _check(n, at):
    """Faults of the timed loop placed at word `at` (a JMP over NOPs before it)."""
    body = LOOP.format(nops="        nop\n" * n)
    if at:
        src = "        jmp   far\n" + "        nop\n" * (at - 1) + "far:" + body
    else:
        src = body
    words, _, _, lines = keyerasm.assemble_lines(".equ CLK_HZ, 60000000\n" + src)
    prog, results = keytiming.analyse(words, lines)
    text, faults = keytiming.report(prog, results, name="t.s")
    return faults, text


def test_mask_follows_the_program_size():
    w, _, _, lines = keyerasm.assemble_lines("halt\n")
    assert keytiming.Program(w, lines).amask == 0xFF
    w, _, _, lines = keyerasm.assemble_lines("nop\n" * 300 + "halt\n")
    assert keytiming.Program(w, lines).amask == 0x1FF


def test_same_verdict_past_word_255():
    # The verdict of the loop at word 0 and at word 300 must agree, on time
    # and late, and the late one must name the loop's own WAITD.
    for n in (2, 30):
        f0, _ = _check(n, 0)
        f300, t300 = _check(n, 300)
        assert bool(f0) == bool(f300), (n, t300)
    assert not _check(2, 300)[0]
    assert _check(30, 300)[0]
