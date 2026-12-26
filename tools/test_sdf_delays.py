"""test/sdf_delays.py's match check (red team 15 G2): every SDF IOPATH entry
must name a netlist cell output (or one the netlist leaves unconnected, as
the clkload cells' are), and every output of a cell with an input must get
an IOPATH delay (only tie cells may have none). Before the check an SDF
whose flops' CELL entries named no netlist instance (QA's plant S2,
test/qa/redteam_15/sdf/make_sdf_plants.py on branch qa) lost every
clock-to-Q delay and exited 0.

A small netlist in the hardened netlist's form, with its SDF in the
layout's form: input pad -> inverter -> flop -> buffer -> flop -> output
pad, a tie cell on the flops' resets, a clkload cell on the clock. The
plants are QA's S1 (every CELL instance renamed), S2 (the flops' CELL
instances renamed) and S3 (every delay x 1.2, here x 20 so the small
design misses the clock)."""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "test", "sdf_delays.py")

CELLS = """
module sg13cmos5l_inv_1 (Y, A);
  output Y;
  input A;
endmodule
module sg13cmos5l_buf_1 (X, A);
  output X;
  input A;
endmodule
module sg13cmos5l_dfrbpq_1 (Q, D, RESET_B, CLK);
  output Q;
  input D, RESET_B, CLK;
endmodule
module sg13cmos5l_tiehi (L_HI);
  output L_HI;
endmodule
"""

NETLIST = """module tt_um_ahan17x_keyer (clk,
    ena,
    rst_n,
    ui_in,
    uio_in,
    uio_oe,
    uio_out,
    uo_out);
 input clk;
 input ena;
 input rst_n;
 input [7:0] ui_in;
 input [7:0] uio_in;
 output [7:0] uio_oe;
 output [7:0] uio_out;
 output [7:0] uo_out;

 wire n_in;
 wire q1;
 wire n_mid;
 wire q2;
 wire hi;

 sg13cmos5l_inv_1 _1_ (.A(ui_in[0]),
    .Y(n_in));
 sg13cmos5l_dfrbpq_1 _2_ (.RESET_B(hi),
    .D(n_in),
    .Q(q1),
    .CLK(clk));
 sg13cmos5l_buf_1 _3_ (.A(q1),
    .X(n_mid));
 sg13cmos5l_dfrbpq_1 _4_ (.RESET_B(hi),
    .D(n_mid),
    .Q(q2),
    .CLK(clk));
 sg13cmos5l_buf_1 _5_ (.A(q2),
    .X(uo_out[0]));
 sg13cmos5l_tiehi _6_ (.L_HI(hi));
 sg13cmos5l_inv_1 clkload0 (.A(clk));
endmodule
"""


def _cell(ctype, inst, arcs):
    lines = "".join("    (IOPATH %s %s (%s) (%s))\n" % a for a in arcs)
    return (' (CELL\n  (CELLTYPE "%s")\n  (INSTANCE %s)\n  (DELAY\n   (ABSOLUTE\n%s   )\n  )\n )\n'
            % (ctype, inst, lines))


def _sdf():
    ic = [("ui_in[0]", "_1_.A"), ("_1_.Y", "_2_.D"), ("clk", "_2_.CLK"), ("clk", "_4_.CLK"),
          ("clk", "clkload0.A"), ("_2_.Q", "_3_.A"), ("_3_.X", "_4_.D"), ("_4_.Q", "_5_.A"),
          ("_5_.X", "uo_out[0]"), ("_6_.L_HI", "_2_.RESET_B"), ("_6_.L_HI", "_4_.RESET_B")]
    top = "".join("    (INTERCONNECT %s %s (0.010:0.020:0.030) (0.010:0.020:0.030))\n" % c for c in ic)
    flop = [("CLK", "Q", "0.300:0.400:0.500", "0.300:0.400:0.500"), ("RESET_B", "Q", "", "0.000:0.000:0.000")]
    s = ('(DELAYFILE\n (SDFVERSION "3.0")\n (DESIGN "tt_um_ahan17x_keyer")\n (DIVIDER .)\n'
         ' (VOLTAGE 1.080::1.080)\n (TEMPERATURE 125.000::125.000)\n (TIMESCALE 1ns)\n'
         ' (CELL\n  (CELLTYPE "tt_um_ahan17x_keyer")\n  (INSTANCE)\n  (DELAY\n   (ABSOLUTE\n%s   )\n  )\n )\n' % top)
    s += _cell("sg13cmos5l_inv_1", "_1_", [("A", "Y", "0.050:0.060:0.070", "0.050:0.060:0.070")])
    s += _cell("sg13cmos5l_dfrbpq_1", "_2_", flop)
    s += _cell("sg13cmos5l_buf_1", "_3_", [("A", "X", "0.100:0.200:0.300", "0.100:0.200:0.300")])
    s += _cell("sg13cmos5l_dfrbpq_1", "_4_", flop)
    s += _cell("sg13cmos5l_buf_1", "_5_", [("A", "X", "0.100:0.200:0.300", "0.100:0.200:0.300")])
    s += _cell("sg13cmos5l_inv_1", "clkload0", [("A", "Y", "0.030:0.030:0.030", "0.030:0.030:0.030")])
    return s + ")\n"


def _run(tmp_path, sdf_text, *extra, corner="nom_slow_1p08V_125C"):
    (tmp_path / "cells.v").write_text(CELLS)
    (tmp_path / "nl.v").write_text(NETLIST)
    (tmp_path / "d.sdf").write_text(sdf_text)
    r = subprocess.run([sys.executable, SCRIPT, str(tmp_path / "nl.v"), str(tmp_path / "d.sdf"),
                        str(tmp_path / "out.v"), "--pick", "max", "--merge", "max",
                        "--corner", corner, "--cells", str(tmp_path / "cells.v"), *extra],
                       capture_output=True, text=True, timeout=60)
    return r


# QA's plants (make_sdf_plants.py), applied to this SDF
def plant_s1(t):
    return re.sub(r"\(INSTANCE ([^)\s]+)\)", lambda m: "(INSTANCE %s_x)" % m.group(1), t)


def plant_s2(t):
    f = lambda m: (m.group(0).replace("(INSTANCE ", "(INSTANCE zz", 1)
                   if '"sg13cmos5l_dfrbpq' in m.group(0) else m.group(0))
    return re.sub(r'\(CELL\s*\(CELLTYPE "\w+"\)\s*\(INSTANCE [^)]*\)', f, t)


def test_matched_sdf_passes_and_counts_every_iopath(tmp_path):
    r = _run(tmp_path, _sdf())
    assert r.returncode == 0, r.stdout + r.stderr
    assert "6 driven nets, 1 with no IOPATH delay, 0 of them on a cell with an input" in r.stdout
    assert ("IOPATH: 6 (instance, output) entries in the SDF; 5 matched to a netlist output, "
            "1 on outputs the netlist leaves unconnected (clkload cells), 0 match no netlist instance or output"
            ) in r.stdout
    assert "FAIL" not in r.stdout
    out = (tmp_path / "out.v").read_text()
    assert "assign #(0.500, 0.500) q1 = \\q1$r ;" in out          # the flop's clock-to-Q, written


def test_qa_plant_s2_flops_iopath_unmatched_fails(tmp_path):
    r = _run(tmp_path, plant_s2(_sdf()))
    assert r.returncode == 1, r.stdout
    assert "no IOPATH delay on 2 outputs of sg13cmos5l_dfrbpq_1" in r.stdout
    assert "IOPATH entries of sg13cmos5l_dfrbpq_1 matching no netlist output: 2" in r.stdout
    assert "FAIL: 2 SDF IOPATH entries match no netlist output" in r.stdout
    assert "FAIL: 2 outputs of cells with inputs have no IOPATH delay" in r.stdout
    assert "a path does not fit the clock" not in r.stdout     # only the match check sees it


def test_qa_plant_s1_every_iopath_unmatched_fails(tmp_path):
    r = _run(tmp_path, plant_s1(_sdf()))
    assert r.returncode == 1, r.stdout
    assert "FAIL: 6 SDF IOPATH entries match no netlist output" in r.stdout
    assert "FAIL: 5 outputs of cells with inputs have no IOPATH delay" in r.stdout


def test_iopath_on_a_missing_output_of_an_existing_cell_fails(tmp_path):
    # an entry for an output pin the cell does not have (a renamed pin)
    t = _sdf().replace("(IOPATH A X (0.100:0.200:0.300)", "(IOPATH A Z (0.100:0.200:0.300)", 1)
    r = _run(tmp_path, t)
    assert r.returncode == 1, r.stdout
    assert "FAIL: 1 SDF IOPATH entries match no netlist output" in r.stdout


def test_qa_plant_s3_scaled_delays_fail_the_clock(tmp_path):
    # S3 is the layout's delays x 1.2; this design needs more to miss 16.666 ns
    r = _run(tmp_path, _sdf(), "--scale", "40")
    assert r.returncode == 1, r.stdout
    assert "FAIL: a path does not fit the clock" in r.stdout
    assert "match no netlist" not in r.stdout.split("FAIL")[1]


# QA's P3b (test/qa/recheck_110/p3/plant_sdf.py on branch qa): SDF files
# that do not carry the layout's delays and used to pass
IC_LINE = re.compile(r"^ *\(INTERCONNECT .*\n", re.M)


def _refused(r, *texts):
    assert r.returncode == 1, r.stdout + r.stderr
    for t in texts:
        assert "FAIL: " + t in r.stdout, r.stdout


def test_p3b_n1_every_wire_delay_missing_fails(tmp_path):
    _refused(_run(tmp_path, IC_LINE.sub("", _sdf())),
             "10 cell input pins and 1 output ports have no INTERCONNECT entry")


def test_p3b_n2_some_wire_delays_missing_fails(tmp_path):
    t = _sdf().replace("    (INTERCONNECT _3_.X _4_.D (0.010:0.020:0.030) (0.010:0.020:0.030))\n", "")
    _refused(_run(tmp_path, t), "1 cell input pins and 0 output ports have no INTERCONNECT entry")
    t = _sdf().replace("    (INTERCONNECT _5_.X uo_out[0] (0.010:0.020:0.030) (0.010:0.020:0.030))\n", "")
    _refused(_run(tmp_path, t), "0 cell input pins and 1 output ports have no INTERCONNECT entry")


def test_p3b_n4_an_entry_in_another_form_fails(tmp_path):
    t = _sdf().replace("_3_.X _4_.D (0.010:0.020:0.030) (0.010:0.020:0.030)", "_3_.X _4_.D (0.030)")
    _refused(_run(tmp_path, t), "1 SDF INTERCONNECT entries are in a form this script does not read")
    t = _sdf().replace("(IOPATH A X (0.100:0.200:0.300) (0.100:0.200:0.300))", "(IOPATH A X (0.300))")
    _refused(_run(tmp_path, t), "2 SDF IOPATH entries are in a form this script does not read")


def test_p3b_n7_another_corners_file_fails(tmp_path):
    for corner in ("nom_fast_1p32V_m40C", "nom_typ_1p20V_25C", "nom_slow_1p08V_m40C"):
        _refused(_run(tmp_path, _sdf(), corner=corner), "the SDF's header is not corner %s's" % corner)
    for a, b in (("(TIMESCALE 1ns)", "(TIMESCALE 1ps)"), (" (VOLTAGE 1.080::1.080)\n", "")):
        assert a in _sdf()
        _refused(_run(tmp_path, _sdf().replace(a, b)), "the SDF's header is not corner")


def test_a_negative_temperature_is_read(tmp_path):
    t = _sdf().replace("1.080::1.080", "1.320::1.320").replace("125.000::125.000", "-40.000::-40.000")
    assert _run(tmp_path, t, corner="nom_fast_1p32V_m40C").returncode == 0


def test_one_triple_is_both_edges_delay(tmp_path):
    """A form the layout's SDF files hold (FACTS V9, BUGS 199)."""
    t = _sdf().replace("_3_.X _4_.D (0.010:0.020:0.030) (0.010:0.020:0.030)", "_3_.X _4_.D (0.011:0.022:0.044)")
    r = _run(tmp_path, t)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "assign #(0.044, 0.044) \\n_mid$l0  = n_mid;" in (tmp_path / "out.v").read_text()
    assert "not read: 0 INTERCONNECT, 0 IOPATH" in r.stdout


def test_a_cell_entry_of_another_type_fails(tmp_path):
    t = _sdf().replace('(CELLTYPE "sg13cmos5l_buf_1")\n  (INSTANCE _3_)', '(CELLTYPE "sg13cmos5l_inv_1")\n  (INSTANCE _3_)')
    assert t != _sdf()
    _refused(_run(tmp_path, t), "1 CELL entries give another cell type than the netlist")
