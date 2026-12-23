"""tools/concurrency.py (docs/concurrency.md): the pool, the draw, the pin
rule and one small triple on the three-tile golden model.

The triple flexray + lfast + sipi has three 60 MHz cases of 2,000 to 6,000
cycles, and all three send on uo5, so the second and third are moved; each
judge's check then decodes its own view with sigrok.
SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import concurrency as cc  # noqa: E402
import proto_judge as pj  # noqa: E402


def test_pool_is_every_judge_but_uart_sorted():
    p = cc.pool()
    assert len(p) == 108 and p == sorted(p) and "uart" not in p
    assert len(set(p)) == len(p)


def test_draw_is_the_documented_rule():
    d = cc.draw(cc.ZEROS, 10)
    assert d[0] == (38, 64, 82)          # docs/concurrency.md section 10, development set
    assert all(a < b < c for a, b, c in d)
    keys = [cc.key(cc.ZEROS, t) for t in d]
    assert keys == sorted(keys)
    with pytest.raises(ValueError):
        cc.draw("0" * 63)


def test_tile0_members():
    need = [p for p in cc.pool() if cc.needs_tile0(cc.case_at(p, cc.judge_clock(p)))]
    assert need == ["nrf24l01_m3", "sdcard_spi_m3", "spiflash_m3", "usb_hid_keyboard"]


def test_pin_symbols_are_the_pin_operands():
    c = cc.case_at("st7735", 60_000_000)
    assert cc.pin_symbols(c) == {"CS": 4, "DC": 23, "MOSI": 22, "SCK": 21}
    c = cc.case_at("nrf24l01_m3", 60_000_000)   # MISO (ui5) is the serializer's: no symbol
    assert 13 not in cc.pin_symbols(c).values()
    assert cc.pin_symbols(cc.case_at("sae_j1850_vpw", 4_000_000)) == {}


def test_view_maps_a_moved_pin_back():
    mb = cc.Member("lin", 1, 2_000_000, {21: 18})
    assert mb.symbols["TX"] == 18
    assert mb.to_view(1 << 18) == (1 << 18) | (1 << 21)
    assert mb.to_view(1 << 21) == 0


@pj.need_sigrok()
def test_a_small_triple_with_moves_passes():
    names = cc.pool()
    t = tuple(sorted(names.index(p) + 1 for p in ("flexray", "lfast", "sipi")))
    r = cc.run_triple(t, log=lambda *a: None)
    assert r["status"] == "passed", r
    tiles = {m["pid"]: m for m in r["members"]}
    assert sum(1 for m in tiles.values() if m["moves"]) >= 2
    used = [p for m in r["members"] for p in m["footprint"]]
    assert len(used) == len(set(used))


@pj.need_sigrok()
def test_a_member_seen_on_the_wrong_pin_fails():
    """The negative control: sipi's TX moved to uo3 but its view not told,
    so its judge looks at uo5, where nothing is sent."""
    mb = cc.Member("sipi", 2, 60_000_000, {21: 19})
    mb.moves = {}
    mb.fp = {19}
    assert cc.run_chip([mb])[0][0] is False


@pj.need_sigrok()
def test_a_triple_with_its_clash_left_in_fails():
    """The negative control for a triple: flexray, lfast and sipi all left
    on uo5, which the three tiles then share (a wired-AND, SEMANTICS 16.3).
    At least one judge must see the others' traffic and fail."""
    clk = 60_000_000
    members = []
    for tile, p in enumerate(("flexray", "lfast", "sipi")):
        mb = cc.Member(p, tile, clk)
        mb.fp = {cc.isa.PIN_NAMES[n] for n in ("uo5", "uo6")} if p == "flexray" else {21}
        members.append(mb)
    results = cc.run_chip(members)
    assert not all(ok for ok, _ in results), results


def test_a_triple_the_harness_cannot_run_fails_the_shard(tmp_path, monkeypatch):
    # FB-028: in the first draw run every triple errored (the judges'
    # import of pytest) and the shards and the report still passed.
    def broken(t, *a, **k):
        raise ImportError("No module named 'pytest'")
    monkeypatch.setattr(cc, "run_triple", broken)
    monkeypatch.setattr(pj, "sigrok_ready", lambda: True)
    out = tmp_path / "s.json"
    assert cc.main(["run", cc.ZEROS, "--only", "1", "-o", str(out)]) == 1
    assert cc.main(["report", str(out)]) == 1
    assert "HARNESS ERRORS: 1" in cc.report([str(out)])
