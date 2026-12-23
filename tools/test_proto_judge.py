"""proto_judge's program-size limit: 256 words (keyer-s0's tile) by default,
512 when a judge for the hybrid's tile 0 asks for it."""
import json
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


def test_trace_lines_reads_unescaped_quotes():
    """FB-010: sigrok-cli 0.7.2 does not escape a double quote inside an
    annotation, so its trace is not JSON; trace_lines still reads it."""
    text = ('{"traceEvents": [\n'
            '{"ph": "B", "ts": 1.5, "pid": "nrf24l01-1", "tid": "Commands", "name": "Reg STATUS = "0E""},\n'
            '{"ph": "E", "ts": 2.5, "pid": "nrf24l01-1", "tid": "Commands", "name": "Reg STATUS = "0E""},\n'
            ']}\n')
    try:
        json.loads(text)
        raise AssertionError("the sample should not be valid JSON")
    except ValueError:
        pass
    ev = proto_judge.trace_lines(text)
    assert [(e["ph"], e["ts"], e["pid"], e["tid"], e["name"]) for e in ev] == [
        ("B", 1.5, "nrf24l01-1", "Commands", 'Reg STATUS = "0E"'),
        ("E", 2.5, "nrf24l01-1", "Commands", 'Reg STATUS = "0E"')]


def test_write_vcd_keeps_order_within_a_step(tmp_path):
    """FB-012: a signal set to 1 at cycle 0 and pulled to 0 at cycle 3 of a
    recording coarse enough that both round to step 0 must read 0 at step 0
    (the later change), not 1."""
    clk = 60_000_000
    path = proto_judge.write_vcd(tmp_path / "x.vcd", clk, {"a": [(0, 1), (3, 0), (600_000, 1)]},
                                 t_end=600_001, res_ns=100)
    lines = open(path).read().split("$enddefinitions $end\n")[1].split()
    i = lines.index("#0")
    step0 = []
    for tok in lines[i + 1:]:
        if tok.startswith("#"):
            break
        step0.append(tok)
    assert step0[-1] == "0!", step0


@proto_judge.need_sigrok()
def test_output_logic_decoders_start():
    """FB-015: pca9571 and tca6408a register srd.OUTPUT_LOGIC, which
    libsigrokdecode 0.5.3 lacks; decode() runs them through the shim and
    they start (an empty capture decodes to nothing, with no exception)."""
    import os
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        vcd = proto_judge.write_vcd(os.path.join(d, "idle.vcd"), 1_000_000,
                           {"scl": [(0, 1)], "sda": [(0, 1)]}, 100)
        for top in proto_judge.OUTPUT_LOGIC_SHIM:
            assert proto_judge.decode(vcd, ["i2c:scl=scl:sda=sda", top]) == []
    assert proto_judge.decoder_dir(["i2c"]) == proto_judge.DECODERS


def test_decode_keeps_texts_with_newlines():
    """FB-016: sigrok-cli 0.7.2 leaves newlines inside annotation texts
    unescaped; both the JSON path and the line path keep such events."""
    raw = ('{"traceEvents": [\n'
           '{"ph": "B", "ts": 1.0, "pid": "x-1", "tid": "row", "name": "STATUS\nINT: 1"},\n'
           '{"ph": "E", "ts": 2.0, "pid": "x-1", "tid": "row", "name": "STATUS\nINT: 1"}\n'
           ']}')
    assert json.loads(raw, strict=False)["traceEvents"][0]["name"] == "STATUS\nINT: 1"
    quoted = raw.replace("INT: 1", 'INT: "1"')
    ev = proto_judge.trace_lines(quoted)
    assert [e["name"] for e in ev] == ['STATUS\nINT: "1"'] * 2


def test_required_sigrok_missing_fails_instead_of_passing(monkeypatch, tmp_path):
    """FB-032: a judge's check returns early when sigrok_ready() is False;
    with KEYER_REQUIRE_SIGROK set, missing decoders must fail the run."""
    import pytest
    monkeypatch.setattr(proto_judge, "DECODERS", str(tmp_path / "none"))
    monkeypatch.setattr(proto_judge, "REQUIRE", True)
    with pytest.raises(proto_judge.SigrokError):
        proto_judge.sigrok_ready()
    monkeypatch.setattr(proto_judge, "REQUIRE", False)
    assert proto_judge.sigrok_ready() is False
