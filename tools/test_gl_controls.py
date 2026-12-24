"""test/gl_controls.py, the netlist-side negative controls of gl_full and
gl_catalogue (red team 15 G4): the plants change exactly what they say or
refuse, and expect-fail accepts only a run that failed at the pads the way
the plant predicts."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
TEST = os.path.join(HERE, "..", "test")
sys.path.insert(0, TEST)
sys.path.insert(0, HERE)

import gl_controls  # noqa: E402
import test_sdf_delays as sd  # noqa: E402

# the hardened netlist's form (gds run 51012864700): the IRQ pad's buffer and
# tile 0's thread-0 PC bit 0 flop, as they appear there
NETLIST = """module tt_um_ahan17x_keyer (clk,
    uo_out);
 input clk;
 output [7:0] uo_out;

 wire _03935_;
 wire net29544;
 wire \\tile0.u_tile.core_pc0[0] ;

 sg13cmos5l_dfrbpq_1 _88014_ (.RESET_B(net20598),
    .D(_03935_),
    .Q(\\tile0.u_tile.core_pc0[0] ),
    .CLK(clknet_leaf_113_clk_regs));
 sg13cmos5l_dlygate4sd3_1 hold29342 (.A(\\tile0.u_tile.core_pc0[0] ),
    .X(net1));
 sg13cmos5l_buf_1 wire29553 (.A(net29544),
    .X(uo_out[1]));
endmodule
"""


def test_plant_irq_float_disconnects_the_pad_driver_only():
    out = gl_controls.plant(NETLIST, "irq_float")
    assert "(uo_out[1])" not in out
    assert ".X(\\keyer_plant_irq ));" in out
    assert out.index(" wire \\keyer_plant_irq ;") < out.index(" sg13cmos5l_")      # declared before use
    assert out.replace(" wire \\keyer_plant_irq ;  // PLANT irq_float (gl_controls.py): uo_out[1] has no driver\n",
                       "").replace("\\keyer_plant_irq ", "uo_out[1]") == NETLIST


def test_plant_pc0_stuck_ties_the_flop_output_net_low():
    out = gl_controls.plant(NETLIST, "pc0_stuck")
    assert ".Q(\\keyer_plant_q )," in out
    assert "hold29342 (.A(\\tile0.u_tile.core_pc0[0] )," in out                   # the loads keep the net
    assert " assign \\tile0.u_tile.core_pc0[0]  = 1'b0;" in out
    assert out.rindex("assign") < out.rindex("endmodule")


@pytest.mark.parametrize("kind", ["irq_float", "pc0_stuck"])
def test_plant_refuses_when_the_target_is_not_there_once(kind):
    other = NETLIST.replace("uo_out[1]", "uo_out[2]").replace("core_pc0[0]", "core_pcX[0]")
    with pytest.raises(SystemExit, match="found 0 times"):
        gl_controls.plant(other, kind)
    twice = NETLIST.replace("endmodule", NETLIST.split("\n\n")[2] + "\nendmodule")
    with pytest.raises(SystemExit, match="found 2 times"):
        gl_controls.plant(twice, kind)
    with pytest.raises(SystemExit):
        gl_controls.plant(NETLIST, "no_such_plant")


def _xml(tmp_path, cls, name, inner):
    p = tmp_path / "r.xml"
    p.write_text('<testsuites><testsuite><testcase classname="%s" name="%s" time="1">%s</testcase>'
                 '</testsuite></testsuites>' % (cls, name, inner))
    return str(p)


# the failure messages the two harnesses give for the IRQ plant: gl_full's on
# QA's stand-in (test/qa/redteam_15/h/run_glfull_plant_irq_z.log on branch
# qa) and the catalogue's on the stand-in after G3 (this branch)
GLFULL_IRQ = "cycle 0: uo_out[7:1]: model=00 DUT=000000Z0 (ui_in SCK/MOSI/CS_n, recent: [0])"
CATALOGUE_IRQ = ("cycle 0: pads differ from the model at uo1 (pin 17, IRQ); uo_out model=00000000 "
                 "design=000000Z0; ui_in 00000000 uio_ext 11111111")


def test_expect_fail_accepts_the_predicted_failure(tmp_path):
    p = _xml(tmp_path, "test", "test_lockstep_alu_and_branches", '<failure message="%s"/>' % GLFULL_IRQ)
    assert gl_controls.expect_fail(p, "irq_float")[0]
    p = _xml(tmp_path, "test_catalogue_pads", "test_pads_ir_rc5", '<failure message="%s"/>' % CATALOGUE_IRQ)
    assert gl_controls.expect_fail(p, "irq_float")[0]
    p = _xml(tmp_path, "test", "test_lockstep_alu_and_branches",
             '<failure message="cycle 37627: uo_out[0] (MISO): model=1 DUT=00000000"/>')
    assert gl_controls.expect_fail(p, "slow_x2")[0] and gl_controls.expect_fail(p, "pc0_stuck")[0]


def test_expect_fail_rejects_a_pass_an_error_a_skip_and_other_failures(tmp_path):
    for inner, want in (("", "passed"), ('<error message="x"/>', "errored"), ("<skipped/>", "skipped")):
        ok, lines = gl_controls.expect_fail(_xml(tmp_path, "test", "test_lockstep_alu_and_branches", inner), "pc0_stuck")
        assert not ok and want in lines[0], lines
    # failed, but not at the pads (a missing file, a compile problem surfacing as an exception)
    p = _xml(tmp_path, "test", "test_lockstep_alu_and_branches",
             '<failure message="[Errno 2] No such file or directory: \'fw/x.s\'"/>')
    ok, lines = gl_controls.expect_fail(p, "pc0_stuck")
    assert not ok and "not at the pads" in lines[0]
    # the IRQ plant must show at the IRQ pad, not at another
    p = _xml(tmp_path, "test", "test_lockstep_alu_and_branches",
             '<failure message="cycle 5: uo_out[7:1]: model=00 DUT=00000100"/>')
    assert not gl_controls.expect_fail(p, "irq_float")[0]
    # another test than the control's
    p = _xml(tmp_path, "test", "test_lockstep_uart_loopback", '<failure message="%s"/>' % GLFULL_IRQ)
    assert not gl_controls.expect_fail(p, "irq_float")[0]
    # no results file: the simulation never ran
    ok, lines = gl_controls.expect_fail(str(tmp_path / "none.xml"), "irq_float")
    assert not ok and "did not run" in lines[0]


def test_plant_sdf_flops_is_rejected_by_sdf_delays(tmp_path):
    planted = gl_controls.plant_sdf_flops(sd._sdf())
    assert planted.count("(INSTANCE keyer_plant_") == 2
    r = sd._run(tmp_path, planted)
    assert r.returncode == 1 and "FAIL: 2 SDF IOPATH entries match no netlist output" in r.stdout, r.stdout
    with pytest.raises(SystemExit):
        gl_controls.plant_sdf_flops(sd._sdf().replace("dfrbpq", "dfxxxx"))


def test_command_line(tmp_path):
    nl = tmp_path / "nl.v"
    nl.write_text(NETLIST)
    run = lambda *a: subprocess.run([sys.executable, os.path.join(TEST, "gl_controls.py"), *map(str, a)],
                                    capture_output=True, text=True, timeout=60)
    r = run("plant", nl, tmp_path / "out.v", "irq_float")
    assert r.returncode == 0 and "\\keyer_plant_irq" in (tmp_path / "out.v").read_text(), r.stdout + r.stderr
    r = run("plant", tmp_path / "out.v", tmp_path / "out2.v", "irq_float")
    assert r.returncode == 1 and "no fault planted" in r.stdout + r.stderr
    p = _xml(tmp_path, "test", "test_lockstep_alu_and_branches", "")
    r = run("expect-fail", p, "irq_float")
    assert r.returncode == 1 and "it must fail" in r.stdout
