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
import netlist_form  # noqa: E402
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


@pytest.mark.parametrize("script,n", [("plant_qa.py", 7), ("plant_qa2.py", 25)])
def test_qa_cases_each_name_a_class_run_sh_prints(script, n):
    out = subprocess.run([sys.executable, "-I", os.path.join(LEC, script), "--ids"],
                         capture_output=True, text=True, check=True).stdout
    ids = json.loads(out)
    assert len(ids) == n
    srcs = "".join(open(os.path.join(LEC, f)).read()
                   for f in ("run.sh", "lec.py", "cells.py", "rtl_check.py", "netlist_form.py"))
    for i in ids:
        reason = subprocess.run([sys.executable, "-I", os.path.join(LEC, script),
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


# ------------------------------------------- red team 19 (docs/QA.md P2b)

LIB = netlist_form.lib_cells(["""
module sg13cmos5l_buf_1 (X, A);
  output X;
  input A;
  `ifdef USE_POWER_PINS inout VDD, VSS; `endif
  buf (X, A);
endmodule
module sg13cmos5l_ebufn_2 (Z, A, TE_B);
  output Z;
  input A, TE_B;
  bufif0 (Z, A, TE_B);
endmodule
""", """
module RM_X (input A_CLK, input [2:0] A_ADDR,
    output [1:0] A_DOUT);
endmodule
"""])
HEAD = ("module tt_um_ahan17x_keyer (clk,\n ena,\n rst_n,\n ui_in,\n uio_in,\n uio_oe,\n uio_out,\n uo_out);\n"
        " input clk;\n input ena;\n input rst_n;\n input [7:0] ui_in;\n input [7:0] uio_in;\n"
        " output [7:0] uio_oe;\n output [7:0] uio_out;\n output [7:0] uo_out;\n wire a;\n wire \\t.q[0] ;\n")
GOOD = (HEAD + " sg13cmos5l_buf_1 _1_ (.A(ui_in[0]),\n    .X(a));\n"
        " sg13cmos5l_buf_1 \\u.x[1]  (.A(a), .X(\\t.q[0] ));\n"
        " RM_X m (.A_CLK(clk), .A_ADDR({a, \\t.q[0] , ui_in[7]}), .A_DOUT({uo_out[1], uo_out[0]}));\nendmodule\n")


def form(text):
    try:
        return [w for _, w in netlist_form.check(text, LIB)[0]]
    except netlist_form.Refused as e:
        return [str(e)]


def test_library_reader():
    assert LIB["sg13cmos5l_buf_1"] == ({"X": ("output", 1), "A": ("input", 1)}, False)
    assert LIB["sg13cmos5l_ebufn_2"][1]
    assert LIB["RM_X"][0] == {"A_CLK": ("input", 1), "A_ADDR": ("input", 3), "A_DOUT": ("output", 2)}


def test_a_netlist_of_cells_and_wires_passes():
    assert form(GOOD) == []


@pytest.mark.parametrize("old,new,why", [
    (" wire a;\n", " wand a;\n", "'wand' is no wire"),
    (" wire a;\n", " (* \\wand *) wire a;\n", "no part of a netlist"),
    (" wire a;\n", " wire [1:0] a;\n", "a wire with a range"),
    (" wire a;\n", " wire a;\n wire a;\n", "declared twice"),
    (" wire a;\n", " wire a;\n wire \\a ;\n", "declared twice"),
    (" wire a;\n", "", "no declared wire"),
    (" wire a;\n", " wire a, b;\n", "where ';' belongs"),
    (" wire a;\n", " // note\n wire a;\n", "no part of a netlist"),
    (" wire a;\n", " `define X\n wire a;\n", "no part of a netlist"),
    (" wire a;\n", " wire a;\n assign a = clk;\n", "no part of a netlist"),
    (" wire a;\n", " wire a;\n initial begin end\n", "'initial' is no wire"),
    (" wire a;\n", " wire a;\n defparam x;\n", "'defparam' is no wire"),
    ("(.A(a),", "(.A(1'b0),", "no part of a netlist"),
    ("(.A(a),", "(.A({a, a}),", "2 nets on pin A, which has 1"),
    ("(.A(a),", "(.A(),", "0 nets on pin A, which has 1"),
    ("(.A(a),", "(.A(ui_in),", "ui_in, which is no declared wire"),
    ("(.A(a),", "(.A(ui_in[8]),", "ui_in[8], which is no declared wire"),
    ("(.A(a),", "(.A(a), .A(clk),", "given twice"),
    ("(.A(a), ", "(", "input pin A of sg13cmos5l_buf_1 is not connected"),
    ("(.A(a), .X(", "(.A(a), .VDD(ena), .X(", "has no pin VDD"),
    ("(.A(a), .X(\\t.q[0] ))", "(a, \\t.q[0] )", "where '.' belongs"),
    ("{a, \\t.q[0] , ui_in[7]}", "{\\t.q[0] , ui_in[7]}", "2 nets on pin A_ADDR, which has 3"),
    ("sg13cmos5l_buf_1 _1_", "sg13cmos5l_buf_1 #(1) _1_", "no part of a netlist"),
    ("sg13cmos5l_buf_1 _1_", "buf _1_", "not a cell of the PDK"),
    ("sg13cmos5l_buf_1 _1_", "sg13cmos5l_buf_1 m", "used twice"),
    ("sg13cmos5l_buf_1 _1_ (.A(ui_in[0]),\n    .X(a))",
     "sg13cmos5l_ebufn_2 _1_ (.A(ui_in[0]), .TE_B(ena), .Z(a))", "can float"),
    ("output [7:0] uo_out", "output [0:7] uo_out", "port range [0:7]"),
    ("input ena", "output ena", "not the top's port"),
    (" input ena;\n", "", "ports not declared"),
    ("endmodule\n", "endmodule\nmodule sg13cmos5l_buf_1 (X, A);\nendmodule\n", "after endmodule"),
    ("endmodule\n", "", "no endmodule"),
])
def test_any_other_netlist_form_is_refused(old, new, why):
    assert GOOD.count(old) == 1, old
    got = form(GOOD.replace(old, new))
    assert got and any(why in g for g in got), got


@pytest.mark.parametrize("text,want", [
    ("reg v;\ninitial v = 1;\n", ["initial value"]),
    ("`ifndef SYNTHESIS\ninitial v = 1;\n`endif\n`ifdef FORMAL\ninitial v = 0;\n`endif\n", []),
    ("`ifdef FORMAL\n`else\ninitial v = 0;\n`endif\n", ["initial value"]),
    ("`ifndef SYNTHESIS\ninitial force w = 2;\n`endif\n", ["SYNTHESIS"]),
    ("wand w;\n", ["net type"]),
    ("(* \\wand *) wire w;\n", ["net type", "escaped name", "attribute"]),
    ("(* wand = 1 *) wire w;\n", ["net type", "attribute"]),
    ("(* mem2reg *) reg [1:0] r [0:3];\n(* keep *) wire k;\n", []),
    ("assign y = e ? a : 8'bz;\n", ["floating net"]),
    ("assign y = 4'b1z0?;\ncasez (a)\n 4'b1??0: y = 1;\nendcase\n", ["floating net"]),
    ("wire \\rd// ; always @(a) begin\n", ["escaped name"]),
    ("`define KEYER_IMEM_FLOPS\n", ["macro"]),
    ("`define M(K) \\\n  .a(K), \\\n  .b(K)\n", []),
])
def test_rtl_red_team_19_classes(text, want):
    assert classes(text) == want


def _root(tmp_path, listing, files, params=("NCORES=3", "MEM512=1")):
    (tmp_path / "src").mkdir()
    (tmp_path / "info.yaml").write_text('project:\n  top_module:  "tt_um_ahan17x_keyer"  # top\n'
                                        '  source_files:\n' + listing + '\n# The pinout\npinout:\n  ui[0]: "x"\n')
    for f, t in files.items():
        (tmp_path / "src" / f).write_text(t)
    (tmp_path / "src" / "config.json").write_text(json.dumps({"SYNTH_PARAMETERS": list(params)}))
    return rtl_check.check_root(str(tmp_path))[0], rtl_check.source_files(str(tmp_path))[0]


@pytest.mark.parametrize("listing,files,want,read", [
    ('    - "a.v"  # the top\n    # a note\n\n    - b.v\n', {"a.v": "", "b.v": ""}, [], ["a.v", "b.v"]),
    ('    - "a.v"\n    - {x: 1}\n', {"a.v": ""}, ["source list"], ["a.v"]),
    ('    - "a.v"\n    - "a.v"\n', {"a.v": ""}, ["source list"], ["a.v", "a.v"]),
    ('    - "c.vh"\n    - "a.v"\n', {"a.v": "", "c.vh": "`define X 1\n"}, ["source list"], ["c.vh", "a.v"]),
    ('    - "c.vh"\n    - "a.v"\n', {"a.v": '`include "c.vh"\n', "c.vh": "`ifndef C_VH\n`define C_VH\n`endif\n"},
     [], ["c.vh", "a.v"]),
    ('    - "b.v"\n    - "a.v"\n', {"b.v": "`define OPT\n", "a.v": "`ifdef OPT\n`endif\n"}, ["macro"], ["b.v", "a.v"]),
    ('    - "b.v"\n    - "a.v"\n', {"b.v": "`define W 1\n", "a.v": "`define W 2\n"}, ["macro"], ["b.v", "a.v"]),
])
def test_source_list_and_macros_across_files(tmp_path, listing, files, want, read):
    found, names = _root(tmp_path, listing, files)
    assert [c for c, _ in found] == want, found
    assert names == read


def test_only_the_parameters_the_tests_set(tmp_path):
    found, _ = _root(tmp_path, '    - "a.v"\n', {"a.v": ""}, params=("NCORES=3", "MCID3=0"))
    assert [c for c, _ in found] == ["config key"]


@pytest.mark.parametrize("side,bit,bad", [("gate", "z", 1), ("gate", "x", 1), ("gold", "z", 1), ("gold", "x", 0),
                                          ("gate", "0", 0)])
def test_floating_constant_is_refused(tmp_path, side, bit, bad):
    d = lec.Design(design(tmp_path / "d.json", {"inv": gate("$_NOT_", A=bit, Y=4)}, INS, {"y": 4}), side)
    assert len([b for b in d.bad if "REJECTED (floating net)" in b]) == bad


def test_initial_value_is_refused(tmp_path):
    p = design(tmp_path / "d.json", dict(BASE), INS, {"y": 4}, names={"v": 4})
    j = json.load(open(p))
    j["modules"][TOP]["netnames"]["v"]["attributes"] = {"init": "1"}
    json.dump(j, open(p, "w"))
    assert any("REJECTED (initial value)" in b for b in lec.Design(p, "gold").bad)
