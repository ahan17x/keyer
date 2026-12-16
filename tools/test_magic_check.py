"""scripts/magic_check.py: every Magic DRC marker inside a macro box (D-086)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import magic_check as mc  # noqa: E402

LEF = """MACRO BIG
  CLASS BLOCK ;
  SIZE 100.0 BY 50.0 ;
END BIG
MACRO SMALL
  CLASS BLOCK ;
  SIZE 20.0 BY 10.0 ;
END SMALL
"""
DEF = """UNITS DISTANCE MICRONS 1000 ;
COMPONENTS 4 ;
    - a BIG + FIXED ( 10000 5000 ) FS ;
    - b SMALL + FIXED ( 300000 5000 ) E ;
    - c sg13cmos5l_buf_1 + PLACED ( 1000 1000 ) N ;
END COMPONENTS
"""
HEAD = "tt_um_x\n----------------------------------------\nSome rule\n----------------------------------------\n"


def rpt(*rects):
    return HEAD + "".join(" %.3fum %.3fum %.3fum %.3fum\n" % r for r in rects)


def test_markers_inside_both_macros_pass_and_rotation_swaps_the_size():
    # b is E (rotated): its box is 10 wide and 20 high
    text = rpt((10.0, 5.0, 11.0, 6.0), (109.0, 54.0, 110.0, 55.0), (300.0, 5.0, 310.0, 25.0))
    boxes, markers, per, outside = mc.check(text, DEF, [LEF])
    assert len(boxes) == 2 and len(markers) == 3 and outside == []
    assert per == {"a": 2, "b": 1}
    assert markers[0][0] == "Some rule"


def test_a_marker_outside_every_macro_fails():
    text = rpt((10.0, 5.0, 11.0, 6.0), (111.0, 5.0, 112.0, 6.0), (300.0, 5.0, 320.0, 15.0))
    _, _, _, outside = mc.check(text, DEF, [LEF])
    # one beside a, and one that would fit b unrotated (20 x 10) but not as placed (10 x 20)
    assert [r for _, r in outside] == [(111.0, 5.0, 112.0, 6.0), (300.0, 5.0, 320.0, 15.0)]


def test_a_marker_straddling_a_macro_edge_fails():
    _, _, _, outside = mc.check(rpt((109.5, 5.0, 110.5, 6.0)), DEF, [LEF])
    assert len(outside) == 1


def test_the_cli(tmp_path):
    for name, text in (("r.rpt", rpt((10.0, 5.0, 11.0, 6.0))), ("d.def", DEF), ("m.lef", LEF)):
        (tmp_path / name).write_text(text)
    args = ["--rpt", str(tmp_path / "r.rpt"), "--def", str(tmp_path / "d.def"), "--lef", str(tmp_path / "m.lef")]
    assert mc.main(args) == 0
    assert mc.main(args + ["--expect", "2"]) == 1          # the run's own Magic step saw another count
    (tmp_path / "r.rpt").write_text("")
    assert mc.main(args) == 1                              # an empty report is no evidence
    (tmp_path / "r.rpt").write_text(rpt((500.0, 5.0, 501.0, 6.0)))
    assert mc.main(args) == 1
    (tmp_path / "m.lef").write_text(LEF.replace("BIG", "OTHER").replace("SMALL", "NONE"))
    (tmp_path / "r.rpt").write_text(rpt())
    assert mc.main(args) == 1                              # no macro placed: nothing to be inside
