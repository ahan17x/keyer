"""The structural refusals of the netlist equivalence check (formal/lec),
on tiny designs: QA's red team 14 (docs/QA.md P2) showed seven wrong
designs passing the proof; these are the checks that now refuse their
classes before it. No Yosys run: lec.py on hand-written Yosys JSON,
cells.py and rtl_check.py on text, and rtl_check.py on this checkout's
own src/ (which must pass)."""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEC = os.path.join(ROOT, "formal", "lec")
sys.path.insert(0, LEC)
import cells  # noqa: E402
import lec  # noqa: E402
import rtl_check  # noqa: E402

TOP = lec.TOP


def gate(t, **conn):
    """a single-bit Yosys gate cell; Y (or Q) is the output"""
    return {"type": t, "connections": {p: [b] for p, b in conn.items()},
            "port_directions": {p: ("output" if p in ("Y", "Q") else "input") for p in conn}}


def design(path, cells_, inputs, outputs, names=None):
    ports = {n: {"direction": "input", "bits": [b]} for n, b in inputs.items()}
    ports.update({n: {"direction": "output", "bits": [b]} for n, b in outputs.items()})
    netnames = {n: {"bits": [b], "hide_name": 0} for n, b in (names or {}).items()}
    json.dump({"modules": {TOP: {"ports": ports, "cells": cells_, "netnames": netnames}}},
              open(path, "w"))
    return str(path)


# a: input 2, clk: input 3; y = !a (bit 4) on output port y
BASE = {"inv": gate("$_NOT_", A=2, Y=4)}
INS = {"a": 2, "clk": 3}


def test_clean_design_has_no_findings(tmp_path):
    d = lec.Design(design(tmp_path / "d.json", dict(BASE), INS, {"y": 4}), "gate")
    assert d.bad == []


def test_second_driver_on_a_net_is_refused(tmp_path):
    c = dict(BASE, short=gate("$_AND_", A=2, B=3, Y=4))
    d = lec.Design(design(tmp_path / "d.json", c, INS, {"y": 4}, {"n": 4}), "gate")
    assert len(d.bad) == 1
    assert d.bad[0].startswith("REJECTED (multiply driven net): gate: net n")
    assert "short" in d.bad[0] and "inv" in d.bad[0]


def test_flop_output_shorted_is_refused(tmp_path):
    # QA's qa_short_q: a gate drives the net a flop drives
    c = {"ff": gate("$_DFF_P_", D=2, C=3, Q=5), "short": gate("$_AND_", A=2, B=3, Y=5)}
    d = lec.Design(design(tmp_path / "d.json", c, INS, {"y": 5}), "gate")
    assert any(b.startswith("REJECTED (multiply driven net)") for b in d.bad)


def test_driving_an_input_port_is_refused(tmp_path):
    c = dict(BASE, back=gate("$_NOT_", A=3, Y=2))
    d = lec.Design(design(tmp_path / "d.json", c, INS, {"y": 4}), "gate")
    assert any("input port a[0]" in b for b in d.bad)


def test_used_net_without_driver_is_refused(tmp_path):
    # QA's qa_rtl_undriven: bit 9 is read and nothing drives it
    c = dict(BASE, use=gate("$_AND_", A=4, B=9, Y=6))
    d = lec.Design(design(tmp_path / "d.json", c, INS, {"y": 6}, {"sck_rise": 9}), "gold")
    assert len(d.bad) == 1
    assert d.bad[0].startswith("REJECTED (undriven net): gold: net sck_rise")
    assert d.bad[0].endswith("is used but has no driver (the proof would read it as x, "
                             "a don't care)")


def test_undriven_output_port_is_refused(tmp_path):
    d = lec.Design(design(tmp_path / "d.json", dict(BASE), INS, {"y": 4, "z": 7}), "gate")
    assert any("REJECTED (undriven net)" in b for b in d.bad)


def run_lec(tmp_path, gold_cells, gate_cells, gold_names, gate_names):
    g = design(tmp_path / "gold.json", gold_cells, INS, {"y": 10}, gold_names)
    h = design(tmp_path / "gate.json", gate_cells, INS, {"y": 10}, gate_names)
    return lec.main(["lec.py", g, h, str(tmp_path / "out")])


@pytest.mark.parametrize("clk_b, want", [("$_DFF_P_", 0), ("$_DFF_N_", 1)])
def test_duplicate_flop_must_share_its_clock(tmp_path, capsys, clk_b, want):
    # gold: flops qa and qb both sample input a, qb on clk_b's edge; y = qa ^ qb.
    # gate: one flop qa, y = qa ^ qa. A duplicate is removed only if it is
    # clocked like the flop it duplicates (QA red team 14, gap 5).
    gold_c = {"fa": gate("$_DFF_P_", D=2, C=3, Q=5), "fb": gate(clk_b, D=2, C=3, Q=6),
              "x": gate("$_XOR_", A=5, B=6, Y=10)}
    gate_c = {"fa": gate("$_DFF_P_", D=2, C=3, Q=5), "x": gate("$_XOR_", A=5, B=5, Y=10)}
    rc = run_lec(tmp_path, gold_c, gate_c, {"qa": 5, "qb": 6}, {"qa": 5})
    out = capsys.readouterr().out
    assert rc == want
    if want:
        assert "UNPAIRED gold flop qb" in out
    else:
        assert "1 duplicates of a paired flop" in out


def test_definedness_cells_are_named_per_side(tmp_path):
    rc = run_lec(tmp_path, {"x": gate("$_NOT_", A=2, Y=10)}, {"x": gate("$_NOT_", A=2, Y=10)},
                 {}, {})
    assert rc == 0
    for side in ("gold", "gate"):
        m = json.load(open(tmp_path / "out" / f"{side}_cut.json"))["modules"][side]
        defs = [c for c in m["cells"] if c.startswith("lec_def_")]
        assert defs and all(c.startswith(f"lec_def_{side}_") for c in defs)


NET = """module tt_um_ahan17x_keyer (a, y);
 input a;
 output y;
 sg13cmos5l_inv_1 _1_ (.A(a), .Y(n1));
 sg13cmos5l_buf_2 /* ECO */ \\u.x[0]  (.A(n1), .X(y));
 (* keep *) sg13cmos5l_tiehi \\t//0  (.L_HI(h));
endmodule
"""


def test_cells_found_through_comments_and_attributes():
    assert cells.used_cells(NET) == ["sg13cmos5l_buf_2", "sg13cmos5l_inv_1", "sg13cmos5l_tiehi"]
    assert cells.defined_modules(NET) == [TOP]


def test_netlist_with_its_own_model_is_refused(tmp_path, capsys):
    # QA's qa_own_model: the file defines a cell model of its own
    own = NET + "module sg13cmos5l_inv_16 (Y, A);\n output Y;\n input A;\n buf (Y, A);\nendmodule\n"
    assert cells.defined_modules(own) == [TOP, "sg13cmos5l_inv_16"]
    (tmp_path / "n.v").write_text(own)
    (tmp_path / "lib.v").write_text("")
    assert cells.main(["cells.py", str(tmp_path / "lib.v"), str(tmp_path / "n.v")]) == 1
    assert "REJECTED (netlist defines a module)" in capsys.readouterr().err


def test_module_word_inside_comment_or_escaped_name_is_not_a_module():
    t = NET.replace("output y;", "output y; // module fake (x);\n wire \\module ;")
    assert cells.defined_modules(t) == [TOP]


def classes(text, defined=()):
    return [c for c, _ in rtl_check.check_text("f.v", text, set(defined))]


def test_rtl_level_sensitive_list_is_refused():
    assert classes("always @(hit or rsel) begin x = 1; end\n") == ["event list"]
    assert classes("always @(posedge clk or b) x <= 1;\n") == ["event list"]
    assert classes("always @(*) x = a;\nalways @* y = b;\n"
                   "always @(posedge clk or negedge rst_n) z <= c;\n"
                   "always @(posedge clk) w <= d; // always @(a)\n") == []


def test_rtl_synthesis_dependent_code_is_refused():
    simonly = "`ifdef SYNTHESIS\n localparam V = 2;\n`else\n localparam V = 3;\n`endif\n"
    assert set(classes(simonly)) == {"SYNTHESIS"}
    assert classes("`ifndef SYNTHESIS\n assign x = 1;\n`endif\n") == ["SYNTHESIS"]
    assert classes("`ifndef SYNTHESIS\n initial x = 0;\n`else\n assign x = 1;\n`endif\n") == \
        ["SYNTHESIS"]
    assert classes("`define SYNTHESIS\n") == ["SYNTHESIS"]
    # what src/keyer_imem.v has: initial values for simulation only
    ok = ("`ifndef SYNTHESIS\n integer i;\n initial begin // sim\n"
          "  for (i = 0; i < 4; i = i + 1) begin m[i] = 0; end\n  q = 0;\n end\n`endif\n")
    assert classes(ok) == []


def test_rtl_unknown_macro_and_hot_comments_are_refused():
    assert classes("`ifdef KEYER_FRONT_V3\n`endif\n") == ["macro"]
    assert classes("`ifdef FORMAL\n`endif\n`ifndef KEYER_IMEM_FLOPS\n`endif\n") == []
    assert classes("`ifdef OWN\n`endif\n", defined={"OWN"}) == []
    assert classes("// synopsys translate_off\n") == ["hot comment"]
    assert classes("case (s) // synopsys full_case\n") == ["hot comment"]
    assert classes("(* parallel_case *) case (s)\n") == ["hot comment"]
    assert classes("(* keep *) wire a; // a comment that says synthesis reads it\n") == []


def test_rtl_unreviewed_config_key_is_refused(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "info.yaml").write_text('project:\n  top_module:  "tt_um_ahan17x_keyer"\n'
                                        '  source_files:\n    - "a.v"\n\npinout:\n')
    (tmp_path / "src" / "a.v").write_text("module a; endmodule\n")
    cfg = {"SYNTH_PARAMETERS": ["NCORES=3"], "VERILOG_DEFINES": ["X"]}
    (tmp_path / "src" / "config.json").write_text(json.dumps(cfg))
    found, n = rtl_check.check_root(str(tmp_path))
    assert n == 1
    assert [c for c, _ in found] == ["config key"]
    assert "VERILOG_DEFINES" in found[0][1]


def test_this_checkouts_rtl_passes():
    r = subprocess.run([sys.executable, "-I", os.path.join(LEC, "rtl_check.py"), ROOT],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_qa_cases_each_name_a_class_run_sh_prints():
    out = subprocess.run([sys.executable, "-I", os.path.join(LEC, "plant_qa.py"), "--ids"],
                         capture_output=True, text=True, check=True).stdout
    ids = json.loads(out)
    assert len(ids) == 7
    srcs = "".join(open(os.path.join(LEC, f)).read()
                   for f in ("run.sh", "lec.py", "cells.py", "rtl_check.py"))
    for i in ids:
        reason = subprocess.run([sys.executable, "-I", os.path.join(LEC, "plant_qa.py"),
                                 "--reason", i], capture_output=True, text=True,
                                check=True).stdout.strip()
        assert f"REJECTED ({reason})" in srcs or f'("{reason}"' in srcs, (i, reason)


@pytest.mark.parametrize("hide", [
    " // synopsys translate_off\n sg13cmos5l_and2_1 s (.A(a), .B(a), .X(n1));\n // synopsys translate_on\n",
    " `ifndef SYNTHESIS\n sg13cmos5l_and2_1 s (.A(a), .B(a), .X(n1));\n `endif\n",
])
def test_netlist_text_hidden_from_yosys_is_refused(tmp_path, capsys, hide):
    # Yosys skips translate_off text and defines SYNTHESIS: a cell hidden
    # that way would be in the layout and not in the proof
    t = NET.replace("endmodule", hide + "endmodule")
    assert cells.hidden_text(t)
    assert cells.hidden_text(NET) == []
    (tmp_path / "n.v").write_text(t)
    (tmp_path / "lib.v").write_text("")
    assert cells.main(["cells.py", str(tmp_path / "lib.v"), str(tmp_path / "n.v")]) == 1
    assert "REJECTED (netlist text Yosys reads differently)" in capsys.readouterr().err
