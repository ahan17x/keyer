"""proto_judge's program-size limit: 256 words (keyer-s0's tile) by default,
512 when a judge for the hybrid's tile 0 asks for it."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proto_judge  # noqa: E402


def _prog(tmp_path, n):
    p = tmp_path / "p.s"
    p.write_text(".equ CLK_HZ, 60000000\n" + "nop\n" * (n - 1) + "halt\n")
    return str(p)


def test_default_limit_is_256_words(tmp_path):
    assert proto_judge.assemble(_prog(tmp_path, 256), 60e6)[2] == 256
    with pytest.raises(ValueError, match="past 256"):
        proto_judge.assemble(_prog(tmp_path, 257), 60e6)


def test_512_word_limit_on_request(tmp_path):
    assert proto_judge.assemble(_prog(tmp_path, 300), 60e6, max_words=512)[2] == 300
    rig = proto_judge.Rig(_prog(tmp_path, 512), 60e6, max_words=512)
    assert rig.words == 512
    with pytest.raises((ValueError, proto_judge.keyerasm.AsmError)):   # the assembler's own 512-word bound
        proto_judge.assemble(_prog(tmp_path, 513), 60e6, max_words=512)
