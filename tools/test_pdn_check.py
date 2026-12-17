"""scripts/pdn_check.py, the power-grid connectivity check (D-067): its
classifier on the nine real shorts of run 49634432923, the cases it must
refuse, the LEF copy, pass 2's reading of an IR-drop report, and the GDS
facts the waiver rests on."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import pdn_check as pc  # noqa: E402

MACRO_DIR = os.path.join(ROOT, "macro", pc.SRAM)
LEF = open(os.path.join(MACRO_DIR, pc.SRAM + ".lef")).read()
GDS = os.path.join(MACRO_DIR, pc.SRAM + ".gds")

# OpenROAD.IRDropReport of run 49634432923 (gds, 6a01ee6; FACTS T24), verbatim
RUN_49634432923 = """\
[WARNING PSM-0043] Shorted shape on net VPWR to instance u_imem.u_sram at (7.620um, 77.355um) - (10.430um, 83.475um), layer: Metal4.
[WARNING PSM-0043] Shorted shape on net VPWR to instance u_imem.u_sram at (30.100um, 77.355um) - (32.910um, 83.475um), layer: Metal4.
[WARNING PSM-0043] Shorted shape on net VPWR to instance u_imem.u_sram at (52.580um, 77.355um) - (55.390um, 83.475um), layer: Metal4.
[WARNING PSM-0043] Shorted shape on net VPWR to instance u_imem.u_sram at (75.060um, 77.355um) - (77.870um, 83.475um), layer: Metal4.
[WARNING PSM-0043] Shorted shape on net VPWR to instance u_imem.u_sram at (154.410um, 77.355um) - (157.220um, 83.475um), layer: Metal4.
[WARNING PSM-0043] Shorted shape on net VPWR to instance u_imem.u_sram at (176.890um, 77.355um) - (179.700um, 83.475um), layer: Metal4.
[WARNING PSM-0043] Shorted shape on net VPWR to instance u_imem.u_sram at (188.130um, 77.355um) - (190.940um, 83.475um), layer: Metal4.
[WARNING PSM-0043] Shorted shape on net VPWR to instance u_imem.u_sram at (199.370um, 77.355um) - (202.180um, 83.475um), layer: Metal4.
[WARNING PSM-0043] Shorted shape on net VPWR to instance u_imem.u_sram at (233.090um, 77.355um) - (235.900um, 83.475um), layer: Metal4.
[ERROR PSM-0069] Check connectivity failed on VPWR.
"""
ONE = "MACRO_INST u_imem.u_sram %s 3.3600 3.7800 FS\n" % pc.SRAM
# run 49663652464's N = 2 placement: tile 1 1438.72 um to the right (D-068 moved it to 273.12)
TWO = ("MACRO_INST tile0.u_tile.u_imem.u_sram %s 3.3600 3.7800 FS\n"
       "MACRO_INST tile1.u_tile.u_imem.u_sram %s 1442.0800 3.7800 FS\n" % (pc.SRAM, pc.SRAM))

# Tiny Tapeout's example, run 42110088562 (LibreLane 3.1.0.dev4), the lines pass 2 reads
EXAMPLE_REPORT = """\
[INFO PSM-0040] All shapes on net VPWR are connected.
########## IR report #################
Net              : VPWR
Worstcase IR drop: 3.50e-05 V
######################################
[INFO PSM-0040] All shapes on net VGND are connected.
########## IR report #################
Net              : VGND
Worstcase IR drop: 4.30e-05 V
######################################
"""


def run_classify(psm, insts, empty=None):
    return pc.classify(insts + psm, pc.parse_insts(insts), LEF, empty=empty)


def test_the_nine_shorts_of_run_49634432923_are_inside_the_band():
    problems, waived = run_classify(RUN_49634432923.replace("[ERROR PSM-0069] Check connectivity failed on VPWR.\n", ""), ONE)
    assert problems == []
    assert sum(len(v) for v in waived.values()) == 9
    # every waived rectangle is a piece of the band at the VDD!/VDDARRAY! split (local y 39.085 to 45.205)
    assert all((r[1], r[3]) == (39.085, 45.205) for r in waived)


def test_the_same_shorts_on_tile_1_map_to_tile_1():
    moved = RUN_49634432923.replace("u_imem.u_sram", "tile1.u_tile.u_imem.u_sram")
    lines = []
    for line in moved.splitlines():
        m = pc.SHORT.search(line)
        if m:
            x0, x1 = float(m.group(3)) + 1438.72, float(m.group(5)) + 1438.72
            line = line.replace("(%sum," % m.group(3), "(%.3fum," % x0).replace("- (%sum," % m.group(5), "- (%.3fum," % x1)
            lines.append(line)
    problems, waived = run_classify("\n".join(lines), TWO)
    assert problems == [] and sum(len(v) for v in waived.values()) == 9


def test_a_tile_0_short_reported_against_tile_1_is_refused():
    psm = RUN_49634432923.splitlines()[0].replace("u_imem.u_sram", "tile1.u_tile.u_imem.u_sram")
    problems, _ = run_classify(psm, TWO)
    assert len(problems) == 1 and "not inside any Metal4 OBS" in problems[0]


@pytest.mark.parametrize("edit, why", [
    (("77.355um) - (10.430um, 83.475um)", "77.355um) - (10.430um, 90.000um)"), "not inside any Metal4 OBS"),
    (("net VPWR", "net clk"), "not a supply"),
    (("layer: Metal4", "layer: Metal5"), "not Metal4"),
    (("instance u_imem.u_sram", "instance u_core.r_reg"), "not a macro instance"),
])
def test_a_short_outside_the_waiver_is_refused(edit, why):
    psm = RUN_49634432923.splitlines()[0].replace(*edit)
    problems, waived = run_classify(psm, ONE)
    assert len(problems) == 1 and why in problems[0], problems
    assert waived == {}


def test_an_unconnected_shape_or_instance_fails():
    for line in ("[WARNING PSM-0038] Unconnected shape on net VPWR at (2.880um, 135.860um) - (1721.280um, 136.300um), layer: Metal1.",
                 "[WARNING PSM-0039] Unconnected instance tile0.u_tile.x on net VGND."):
        problems, _ = run_classify(line + "\n", ONE)
        assert len(problems) == 1 and problems[0].startswith("PSM-003")


def test_a_short_against_a_rectangle_with_metal_in_the_gds_is_refused():
    psm = RUN_49634432923.splitlines()[0]
    problems, _ = run_classify(psm, ONE, empty=set())
    assert len(problems) == 1 and "has Metal4 in the macro's GDS" in problems[0]


def test_orientations_place_a_rectangle_inside_the_macro():
    w, h, _ = pc.parse_lef_macro(LEF, pc.SRAM)
    r = (1.0, 2.0, 3.0, 5.0)
    assert pc.place(r, 10, 20, "N", w, h) == (11.0, 22.0, 13.0, 25.0)
    assert pc.place(r, 10, 20, "FS", w, h) == (11.0, 20 + h - 5.0, 13.0, 20 + h - 2.0)
    assert pc.place(r, 10, 20, "FN", w, h) == (10 + w - 3.0, 22.0, 10 + w - 1.0, 25.0)
    with pytest.raises(ValueError):
        pc.place(r, 0, 0, "E", w, h)


def test_the_lef_copy_drops_exactly_the_waived_rectangles():
    _, waived = run_classify(RUN_49634432923, ONE)
    out = pc.strip_lef(LEF, pc.SRAM, set(waived))
    _, _, before = pc.parse_lef_macro(LEF, pc.SRAM)
    _, _, after = pc.parse_lef_macro(out, pc.SRAM)
    assert len(before) - len(after) == len(waived) > 0
    assert sorted(set(before) - set(after)) == sorted(("Metal4", r) for r in waived)
    # nothing outside the OBS changes
    assert out[:out.index("\n  OBS")] == LEF[:LEF.index("\n  OBS")]
    with pytest.raises(ValueError):
        pc.strip_lef(LEF, pc.SRAM, {(0.0, 0.0, 0.1, 0.1)})


def test_pass_2_accepts_a_clean_report_and_reads_the_worst_drop():
    problems, worst = pc.verify(EXAMPLE_REPORT)
    assert problems == []
    assert worst == {"VPWR": "3.50e-05", "VGND": "4.30e-05"}


def test_pass_2_refuses_the_failed_report_and_a_missing_net():
    problems, _ = pc.verify(RUN_49634432923)
    assert any("PSM-0069" in p for p in problems) and len(problems) >= 11
    problems, _ = pc.verify(EXAMPLE_REPORT.split("[INFO PSM-0040] All shapes on net VGND")[0])
    assert problems == ["no PSM-0040 for VGND"]


def test_the_cli_round_trip(tmp_path):
    psm = tmp_path / "psm.log"
    psm.write_text(ONE + RUN_49634432923)
    out = tmp_path / "stripped.lef"
    assert pc.main(["classify", "--psm", str(psm), "--lef", os.path.join(MACRO_DIR, pc.SRAM + ".lef"),
                    "--out-lef", str(out), "--json", str(tmp_path / "r.json")]) == 0
    assert out.read_text().count("RECT") < LEF.count("RECT")
    rep = tmp_path / "ir.log"
    rep.write_text(EXAMPLE_REPORT)
    assert pc.main(["verify", "--log", str(rep)]) == 0
    rep.write_text(RUN_49634432923)
    assert pc.main(["verify", "--log", str(rep)]) == 1


@pytest.fixture(scope="module")
def m4():
    gdstk = pytest.importorskip("gdstk")
    cell = [c for c in gdstk.read_gds(GDS).top_level() if c.name == pc.SRAM][0]
    return [p for p in cell.get_polygons(depth=None) if p.layer == 50]


def test_gds_layer_50_is_metal4(m4):
    """GDS 50/2 covers every LEF Metal4 pin rectangle (the macro's own files say which layer is Metal4)."""
    body = LEF[LEF.index("MACRO " + pc.SRAM):LEF.index("\n  OBS")]
    pins, layer = [], None
    for line in body.splitlines():
        t = line.replace(";", " ").split()
        if t[:1] == ["LAYER"]:
            layer = t[1]
        elif t[:1] == ["RECT"] and layer == "Metal4":
            pins.append(tuple(float(v) for v in t[1:5]))
    labels = [p.bounding_box() for p in m4 if p.datatype == 2]
    assert len(pins) == 56
    assert all(any(b[0][0] <= r[0] + 1e-3 and b[0][1] <= r[1] + 1e-3 and b[1][0] >= r[2] - 1e-3 and b[1][1] >= r[3] - 1e-3
                   for b in labels) for r in pins)


def test_every_metal4_obs_rectangle_is_empty_in_the_gds():
    """The waiver may remove only OBS rectangles with no Metal4 behind them:
    in this macro that is all 57 of them (the 16 band pieces included)."""
    pytest.importorskip("gdstk")
    _, _, obs = pc.parse_lef_macro(LEF, pc.SRAM)
    m4obs = {r for (layer, r) in obs if layer == "Metal4"}
    assert len(m4obs) == 57
    assert pc.gds_empty_rects(LEF, GDS) == m4obs


SRAM512 = "RM_IHPSG13_1P_512x16_c2_bm_bist"


def test_the_512_word_macro_has_the_same_empty_metal4_obs():
    """Stage 1 (D-072) uses the 512 x 16 macro, and pdn_check takes the
    macro from the run's src/config.json. FACTS I10 says its Metal4 OBS are
    the same 57 as the 256 x 16's, and that its GDS has no Metal4 behind
    any of them. This checks both, so the waiver holds for it too."""
    pytest.importorskip("gdstk")
    d = os.path.join(ROOT, "macro", SRAM512)
    lef = open(os.path.join(d, SRAM512 + ".lef")).read()
    _, _, obs = pc.parse_lef_macro(lef, SRAM512)
    m4obs = {r for (layer, r) in obs if layer == "Metal4"}
    assert len(m4obs) == 57
    assert pc.gds_empty_rects(lef, os.path.join(d, SRAM512 + ".gds"), SRAM512) == m4obs


def _moved(inst, dx, dy):
    """RUN_49634432923's nine shorts moved to another instance and place."""
    out = []
    for line in RUN_49634432923.splitlines():
        m = pc.SHORT.search(line)
        if m:
            x0, y0, x1, y1 = (float(m.group(k)) for k in (3, 4, 5, 6))
            out.append("[WARNING PSM-0043] Shorted shape on net %s to instance %s at (%.3fum, %.3fum) - (%.3fum, %.3fum), layer: Metal4."
                       % (m.group(1), inst, x0 + dx, y0 + dy, x1 + dx, y1 + dy))
    return out


def test_a_hybrid_design_judges_each_short_by_its_own_macro():
    """D-083's hybrid: a 512 x 16 under tile 0 and a 256 x 16 under tile 1,
    both FS at y 3.78. FS flips y about the macro's height, so the same OBS
    band lies 72.56 um higher on the 512 x 16 (191.34 against 118.78 um)."""
    pytest.importorskip("gdstk")
    d = os.path.join(ROOT, "macro", SRAM512)
    lef512 = open(os.path.join(d, SRAM512 + ".lef")).read()
    w512, h512, _ = pc.parse_lef_macro(lef512, SRAM512)
    w256, h256, _ = pc.parse_lef_macro(LEF, pc.SRAM)
    assert (round(h512 - h256, 2), w512 == w256) == (72.56, True)
    insts = ("MACRO_INST tile0.u_tile.u_imem.u_sram %s 138.2400 3.7800 FS\n"
             "MACRO_INST tile1.u_tile.u_imem.u_sram %s 812.6400 3.7800 FS\n" % (SRAM512, pc.SRAM))
    specs = {SRAM512: (lef512, None), pc.SRAM: (LEF, None)}
    shorts = _moved("tile0.u_tile.u_imem.u_sram", 134.88, h512 - h256) + _moved("tile1.u_tile.u_imem.u_sram", 809.28, 0)
    problems, waived = pc.classify_macros("\n".join(shorts), pc.parse_insts(insts), specs)
    assert problems == [] and sum(len(v) for v in waived.values()) == 18
    assert {m for (m, _) in waived} == {SRAM512, pc.SRAM}
    # the 256 x 16's band height on the 512 x 16 is not its band: refused
    wrong = _moved("tile0.u_tile.u_imem.u_sram", 134.88, 0)[:1]
    problems, _ = pc.classify_macros("\n".join(wrong), pc.parse_insts(insts), specs)
    assert len(problems) == 1 and "not inside any Metal4 OBS" in problems[0]
    # and the command line takes one --macro/--lef per type
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        open(os.path.join(t, "psm.log"), "w").write(insts + "\n".join(shorts) + "\n")
        args = ["classify", "--psm", os.path.join(t, "psm.log")]
        for m, dd in ((SRAM512, d), (pc.SRAM, MACRO_DIR)):
            args += ["--macro", m, "--lef", os.path.join(dd, m + ".lef"), "--out-lef", os.path.join(t, m + ".lef")]
        assert pc.main(args) == 0
        for m in (SRAM512, pc.SRAM):
            assert open(os.path.join(t, m + ".lef")).read().count("RECT") < open(
                os.path.join(d if m == SRAM512 else MACRO_DIR, m + ".lef")).read().count("RECT")
