#!/usr/bin/env python3
"""Negative controls on the netlist side for the gate-level workflows (red
team 15 G4, D-110 items 3 and 4): a planted fault in the hardened netlist
(or its SDF) that a gate-level run must reject. Before them both controls
of the catalogue changed only the model's side and gl_full had none.

    python3 test/gl_controls.py plant NETLIST.v OUT.v KIND
    python3 test/gl_controls.py expect-fail RESULTS.xml KIND
    python3 test/gl_controls.py plant-sdf-flops LAYOUT.sdf OUT.sdf

plant writes NETLIST.v with KIND's fault, and exits 1 if its target is not
found exactly once (a later netlist with other names must not leave the
control without a fault). expect-fail exits 0 only if RESULTS.xml holds
exactly one test, failed, with the message KIND says: a run that passed,
did not run, or failed for another reason (a compile error, a missing
file) is not the control failing as it must.

KINDs (each with the test it runs and the failure it must give):

  irq_float   the IRQ pad's driver (uo_out[1]) disconnected: the pad floats.
              QA's plant_irq_z (test/qa/redteam_15/h/standin on branch qa)
              moved to the netlist. gl_full's harness (keyer_tb.PadLockstep)
              and the catalogue's (test_catalogue_pads.py, after G3) must
              both fail it at the pads.
  pc0_stuck   tile 0's thread-0 program counter bit 0 stuck at 0 (its flop's
              output disconnected, the net tied low): firmware runs the
              wrong words, which the pads and the end-of-test audit show.
  slow_x2     not a netlist edit here: the slow corner's delays doubled
              (test/sdf_delays.py --scale 2, which itself must report that a
              path does not fit). docs/VERIFICATION.md 7b: this failed
              test_lockstep_alu_and_branches at cycle 37,627. The SDF
              extension (gl_sdf_ext.yaml) runs ir_rc5 on it.

plant-sdf-flops renames the INSTANCE of every flop's CELL entry in an SDF
(QA's plant S2, test/qa/redteam_15/sdf/make_sdf_plants.py): every
clock-to-Q delay is lost, which sdf_delays.py must reject (G2).
"""
import re
import sys
import xml.etree.ElementTree as ET

ALU = "^test\\.test_lockstep_alu_and_branches\\Z"
CATALOGUE_IR = "test_catalogue_pads.test_pads_ir_rc5"

# kind -> (what, {test (module.name): required failure message regex})
CONTROLS = {
    "irq_float": ("the IRQ pad floats",
                  {"test.test_lockstep_alu_and_branches": r"^cycle \d+: uo_out\[7:1\]: model=.. DUT=[01xXzZ]{6}[zZ]",
                   CATALOGUE_IR: r"^cycle \d+: pads differ from the model at uo1 \(pin 17, IRQ\)"}),
    "pc0_stuck": ("tile 0 thread 0's PC bit 0 stuck at 0",
                  {"test.test_lockstep_alu_and_branches": r"^cycle \d+: "}),
    "slow_x2": ("the slow corner's delays doubled",
                {"test.test_lockstep_alu_and_branches": r"^cycle \d+: ",
                 CATALOGUE_IR: r"^cycle \d+: pads differ from the model at "}),
}


def _once(text, pat, what):
    n = len(re.findall(pat, text))
    if n != 1:
        raise SystemExit("plant: %s found %d times, not once: no fault planted" % (what, n))


def _declare(text, decl):
    """Declare a new wire before the netlist's first one (a net must be
    declared before an instance uses it)."""
    k = text.index("\n wire ")
    return text[:k] + "\n" + decl + text[k:]


def plant(text, kind):
    if kind == "irq_float":
        pat = r"\.(\w+)\(uo_out\[1\]\)"
        _once(text, pat, "the driver of uo_out[1]")
        text = re.sub(pat, r".\1(\\keyer_plant_irq )", text)
        return _declare(text, " wire \\keyer_plant_irq ;  // PLANT irq_float (gl_controls.py): uo_out[1] has no driver")
    if kind == "pc0_stuck":
        net = "\\tile0.u_tile.core_pc0[0] "
        pat = r"\.Q\(" + re.escape(net) + r"\)"
        _once(text, pat, "the flop driving %s" % net)
        text = re.sub(pat, lambda m: ".Q(\\keyer_plant_q )", text)
        text = _declare(text, " wire \\keyer_plant_q ;  // PLANT pc0_stuck (gl_controls.py)")
        k = text.rindex("endmodule")
        return text[:k] + " assign %s = 1'b0;  // PLANT pc0_stuck: the flop's output disconnected, the net tied low\n" % net + text[k:]
    raise SystemExit("plant: no netlist plant %r (one of irq_float, pc0_stuck)" % kind)


def plant_sdf_flops(text):
    f = lambda m: (m.group(0).replace("(INSTANCE ", "(INSTANCE keyer_plant_", 1)
                   if '"sg13cmos5l_dfrbpq' in m.group(0) else m.group(0))
    out, n = re.subn(r'\(CELL\s*\(CELLTYPE "\w+"\)\s*\(INSTANCE [^)]*\)', f, text)
    if out == text:
        raise SystemExit("plant-sdf-flops: no flop CELL entry in the SDF: no fault planted")
    return out


def expect_fail(path, kind):
    """(ok, report lines)."""
    what, tests = CONTROLS[kind]
    try:
        cases = list(ET.parse(path).iter("testcase"))
    except (ET.ParseError, OSError) as e:
        return False, ["control %s (%s): no results (%s): the test did not run" % (kind, what, e)]
    if len(cases) != 1:
        return False, ["control %s (%s): %d results, not 1" % (kind, what, len(cases))]
    tc = cases[0]
    name = "%s.%s" % (tc.get("classname"), tc.get("name"))
    if name not in tests:
        return False, ["control %s (%s): ran %s, not one of %s" % (kind, what, name, ", ".join(sorted(tests)))]
    fl = tc.find("failure")
    if fl is None:
        state = "errored" if tc.find("error") is not None else "skipped" if tc.find("skipped") is not None else "passed"
        return False, ["control %s (%s): %s %s; it must fail" % (kind, what, name, state)]
    msg = fl.get("message") or ""
    if not re.search(tests[name], msg):
        return False, ["control %s (%s): %s failed, but not at the pads as it must (want /%s/): %s"
                       % (kind, what, name, tests[name], msg[:300])]
    return True, ["control %s (%s): %s failed as it must: %s" % (kind, what, name, msg[:300])]


def main(argv):
    if len(argv) == 4 and argv[0] == "plant":
        open(argv[2], "w").write(plant(open(argv[1]).read(), argv[3]))
        print("planted %s (%s) into %s" % (argv[3], CONTROLS[argv[3]][0], argv[2]))
        return 0
    if len(argv) == 3 and argv[0] == "plant-sdf-flops":
        open(argv[2], "w").write(plant_sdf_flops(open(argv[1]).read()))
        print("renamed every flop's CELL instance: %s" % argv[2])
        return 0
    if len(argv) == 3 and argv[0] == "expect-fail" and argv[2] in CONTROLS:
        ok, lines = expect_fail(argv[1], argv[2])
        print("\n".join(lines))
        return 0 if ok else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
