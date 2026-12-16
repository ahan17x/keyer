"""src/config.json guards that no test of the design itself would see."""
import fnmatch
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The cells of sg13cmos5l_io that have a logic function, as Yosys read them
# from the pad library in gds run 49780377207 (BUGS 112). Corner and Filler
# cells have no function and abc cannot map to them.
PAD_CELLS_WITH_LOGIC = [
    "sg13cmos5l_IOPadIn",
    "sg13cmos5l_IOPadOut4mA", "sg13cmos5l_IOPadOut16mA", "sg13cmos5l_IOPadOut30mA",
    "sg13cmos5l_IOPadTriOut4mA", "sg13cmos5l_IOPadTriOut16mA", "sg13cmos5l_IOPadTriOut30mA",
    "sg13cmos5l_IOPadInOut4mA", "sg13cmos5l_IOPadInOut16mA", "sg13cmos5l_IOPadInOut30mA",
]


def test_synthesis_cannot_map_logic_to_io_pad_cells():
    # LibreLane 3.1.0rc1 gives synthesis the pad library too; one buffer
    # mapped to an output pad stopped global placement (D-081).
    with open(os.path.join(ROOT, "src", "config.json")) as f:
        cfg = json.load(f)
    pats = cfg.get("EXTRA_EXCLUDED_CELLS") or []
    for cell in PAD_CELLS_WITH_LOGIC:
        assert any(fnmatch.fnmatch(cell, p) for p in pats), cell
    for p in pats:  # and no standard cell by accident
        assert not fnmatch.fnmatch("sg13cmos5l_buf_1", p), p
