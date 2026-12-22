"""Tests of the mutation tool itself: the generator on a small module, and
controls for the Yosys equivalence step (a checker that called a real fault
"equivalent" would hide a survivor; docs/BUGS.md row 10 is the precedent).
Run: python3 -m pytest tools/test_mutate.py -q
"""

import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mutate as M  # noqa: E402

SNIPPET = """`default_nettype none
module snip (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] a,
    output reg  [7:0] q
);
    // a comment with a + b and 1'b1 in it
    wire       go_en = a[0] & ~a[1];
    wire [7:0] sum   = a + 8'd3;
    reg  [7:0] mem [0:3];
    integer i;
    always @(posedge clk) begin
        if (!rst_n) q <= 8'd0;
        else if (go_en) q <= (a < 8'd9) ? sum : q;
        for (i = 0; i < 4; i = i + 1) mem[i] <= mem[i] | q;
    end
`ifdef FORMAL
    always @(*) assert(q != 8'd255);
`endif
`ifndef SYNTHESIS
    initial q = 8'd1;
`endif
`ifdef KEYER_IMEM_FLOPS
    wire spare = a[2] ^ a[3];
`endif
endmodule
"""


def snippet_mutants(tmp_path, text=SNIPPET):
    p = tmp_path / "snip.v"
    p.write_text(text)
    return M.mutants_of(str(p), {})


def test_operators_on_a_small_module(tmp_path):
    ms = snippet_mutants(tmp_path)
    got = {(m["line"], m["op"], m["before"].strip(), m["after"]) for m in ms}
    # operator swaps, a removed negation, constants, on the two wire initialisers
    assert (9, "op", "&", "|") in got and (9, "neg", "~", "") in got
    assert (10, "op", "+", "-") in got and (10, "const", "8'd3", "8'd2") in got
    # stuck-at on the one-bit enable, not on the data bus
    assert (9, "stuck", "a[0] & ~a[1]", "1'b0") in got and (9, "stuck", "a[0] & ~a[1]", "1'b1") in got
    assert not any(m["line"] == 10 and m["op"] == "stuck" for m in ms)
    # the reset branch: negation removed, condition inverted, stuck both ways, reset value
    assert {(14, "neg", "!", ""), (14, "cond", "!rst_n", "!(!rst_n)"), (14, "stuck", "!rst_n", "1'b0"),
            (14, "stuck", "!rst_n", "1'b1"), (14, "const", "8'd0", "8'd1")} <= got
    # the enable, the relational operator (two replacements) and the ternary
    assert (15, "stuck", "go_en", "1'b0") in got and (15, "op", "<", "<=") in got and (15, "op", "<", ">=") in got
    assert (15, "cond", "(a < 8'd9)", "!((a < 8'd9))") in got
    # a `for` header is structure; its body is logic
    assert [(m["op"], m["before"].strip()) for m in ms if m["line"] == 16] == [("op", "|")]


def test_what_is_left_alone(tmp_path):
    ms = snippet_mutants(tmp_path)
    lines = {m["line"] for m in ms}
    assert not lines & {1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 13}        # header, ports, comment, declarations
    assert not lines & {18, 19, 20, 21, 22, 23}                   # FORMAL and simulation-only blocks
    assert all("<=" not in (m["before"], m["after"]) or m["line"] == 15 for m in ms)   # assignments are not relational
    assert all(m["define"] == ("KEYER_IMEM_FLOPS" if m["line"] == 25 else None) for m in ms)
    assert {m["op"] for m in ms if m["line"] == 25} == {"op", "stuck"}
    # nothing inside an index
    assert not any("[" in m["text"] and m["text"].count("[") != SNIPPET.split("\n")[m["line"] - 1].count("[") for m in ms)


def test_each_mutant_changes_one_line_and_ids_are_stable(tmp_path):
    ms = snippet_mutants(tmp_path)
    src = SNIPPET.split("\n")
    assert len({m["id"] for m in ms}) == len(ms)
    for m in ms:
        assert m["text"] != src[m["line"] - 1]
    # the same faults keep their ids when lines are inserted above them
    shifted = snippet_mutants(tmp_path, SNIPPET.replace("    // a comment", "    wire unrelated;\n\n    // a comment"))
    assert {m["id"] for m in shifted} == {m["id"] for m in ms}
    assert {m["line"] for m in shifted} != {m["line"] for m in ms}


def test_literal_flip():
    assert M.flip_literal("1'b0") == "1'b1" and M.flip_literal("1'b1") == "1'b0"
    assert M.flip_literal("16'hFFFF") == "16'hFFFE" and M.flip_literal("8'h4B") == "8'h4A"
    assert M.flip_literal("12'd4095") == "12'd4094" and M.flip_literal("3'd0") == "3'd1"
    assert M.flip_literal("4'bxx01") is None


def test_the_real_sources():
    ms = M.all_mutants(M.DEFAULT_FILES)                 # asserts that the ids are unique
    assert len(ms) > 1000
    by_file = {}
    for m in ms:
        by_file.setdefault(m["file"], 0)
        by_file[m["file"]] += 1
    assert set(by_file) == set(M.DEFAULT_FILES)
    for m in ms:
        raw = open(os.path.join(M.SRC, m["file"])).read().split("\n")[m["line"] - 1]
        assert m["text"] != raw and len(m["text"].split("\n")) == 1
    # the flop memory is tested with its define, the macro instantiation without
    imem = [m for m in ms if m["file"] == "keyer_imem.v"]
    assert {m["define"] for m in imem} == {None, "KEYER_IMEM_FLOPS"}


@pytest.mark.skipif(shutil.which("yosys") is None, reason="yosys not installed")
@pytest.mark.timeout(900)  # 80-100 s on a developer machine; over 300 s once on a GitHub runner (BUGS 110)
def test_equivalence_step_controls(tmp_path, monkeypatch):
    """Real faults must not be proven equivalent; rewrites that change
    nothing must be, at the module level and (for a fault on an output the
    top does not connect) at the top level; the macro branch is never judged."""
    monkeypatch.setattr(M, "WORK", str(tmp_path))

    def variant(needle, replacement, file="keyer_core.v", define=None):
        src = open(os.path.join(M.SRC, file)).read().split("\n")
        n = [i for i, l in enumerate(src) if needle in l]
        assert len(n) == 1, (needle, n)
        return dict(id="ctl", file=file, line=n[0] + 1, define=define, text=src[n[0]].replace(needle, replacement))

    def verdict(mt):
        work = os.path.join(str(tmp_path), "w")
        M.prepare(work, mt)
        return M.yosys_equiv(work, mt)

    assert verdict(variant("wire exec_io = |x_io;", "wire exec_io = &x_io;")) is None
    assert verdict(variant("wire fetch_lo = fetch_hw & ~host_pc_hi;", "wire fetch_lo = ~(~fetch_hw | host_pc_hi);")) == "module"
    assert verdict(variant("assign dbg_retire = commit;", "assign dbg_retire = ~commit;")) == "top"
    assert verdict(variant(".A_DLY      (1'b1),", ".A_DLY      (1'b0),", file="keyer_imem.v")) is None


@pytest.mark.skipif(shutil.which("yosys") is None or shutil.which("yosys-abc") is None, reason="yosys or yosys-abc not installed")
@pytest.mark.timeout(900)  # 80-100 s on a developer machine; over 300 s once on a GitHub runner (BUGS 110)
def test_reset_miter_controls(tmp_path, monkeypatch):
    """The reset-sequence miter (prove-equivalents): a fault visible at a pad
    from the first cycle after reset gets a counterexample, a change on an
    output the top does not connect is proved, and the macro instantiation
    is skipped. Both runs take seconds (the proof of a real documented
    equivalent can take minutes and is not a unit test)."""
    monkeypatch.setattr(M, "WORK", str(tmp_path))

    def variant(needle, replacement, file="keyer_core.v", define=None):
        src = open(os.path.join(M.SRC, file)).read().split("\n")
        n = [i for i, l in enumerate(src) if needle in l]
        assert len(n) == 1, (needle, n)
        return dict(id="ctl", file=file, line=n[0] + 1, define=define, text=src[n[0]].replace(needle, replacement))

    def verdict(mt, timeout=600, engine="pdr"):
        work = os.path.join(str(tmp_path), "w")
        M.prepare(work, mt)
        return M.reset_miter(work, mt, timeout, engine)

    v, detail = verdict(variant("tx_shift <= 8'd0; miso <= 1'b0;", "tx_shift <= 8'd0; miso <= 1'b1;", file="keyer_host.v"))
    assert v == "cex", (v, detail)                     # MISO high after reset (SEMANTICS 10.1)
    v, detail = verdict(variant("assign dbg_retire = commit;", "assign dbg_retire = ~commit;"))
    assert v == "proved", (v, detail)
    v, detail = verdict(variant(".A_DLY      (1'b1),", ".A_DLY      (1'b0),", file="keyer_imem.v"))
    assert v == "skipped", (v, detail)
    # every other abc engine on the same two controls: the fault is refuted
    # (or at least never proved), the invisible change is never refuted
    for engine in sorted(set(M.MITER_ENGINES) - {"pdr"}):
        v, detail = verdict(variant("tx_shift <= 8'd0; miso <= 1'b0;", "tx_shift <= 8'd0; miso <= 1'b1;", file="keyer_host.v"),
                            engine=engine)
        assert v == "cex", (engine, v, detail)
        v, detail = verdict(variant("assign dbg_retire = commit;", "assign dbg_retire = ~commit;"), engine=engine)
        assert v == "proved", (engine, v, detail)



@pytest.mark.skipif(shutil.which("yosys") is None or shutil.which("yosys-abc") is None or shutil.which("iverilog") is None,
                    reason="yosys, yosys-abc or iverilog not installed")
def test_miter_counterexample_replays(tmp_path, monkeypatch):
    """tools/miter_cex.py: a counterexample of the reset-sequence miter is
    reproduced on the unreduced miter and on the RTL, at the same frame, with
    the difference where the fault is (MISO, uo_out[0], high after reset). A
    trace with the fault removed from the mutant shows no difference: the
    replay compares the two designs and does not just echo abc."""
    import miter_cex as X
    monkeypatch.setattr(M, "WORK", str(tmp_path))
    src = open(os.path.join(M.SRC, "keyer_host.v")).read().split("\n")
    n = [i for i, l in enumerate(src) if "tx_shift <= 8'd0; miso <= 1'b0;" in l]
    assert len(n) == 1
    mt = dict(id="ctl", file="keyer_host.v", line=n[0] + 1, define=None,
              text=src[n[0]].replace("miso <= 1'b0;", "miso <= 1'b1;"))
    work = os.path.join(str(tmp_path), "w")
    M.prepare(work, mt)
    v, detail = M.reset_miter(work, mt, 600, "pdr")
    assert v == "cex", (v, detail)
    r = X.replay(work)
    assert r["aig_frame"] is not None and r["constraint_broken"] is None, r["aig_frame"]
    d = r["first_difference"]
    assert d == r["aig_frame"], (d, r["aig_frame"])
    assert r["gold"][d][0][-1] == "0" and r["mut"][d][0][-1] == "1", (r["gold"][d], r["mut"][d])
    assert r["gold"][d][1:] == r["mut"][d][1:]
    shutil.copy(os.path.join(M.SRC, "keyer_host.v"), os.path.join(work, "src", "keyer_host.v"))
    assert X.replay(work)["first_difference"] is None


def test_miter_fallback_uses_the_engines_own_reduction():
    """BUGS 60: when signal correspondence merges every register, the
    combinational check that decides the miter must run after the same
    reduction the engine used, or a proof scorr -F 2 reached is lost."""
    for engine, script in M.MITER_ENGINES.items():
        red = M.miter_reduction(engine)
        assert script.startswith(red + "; print_stats"), (engine, red)
        assert "scorr" in red, engine
    assert M.miter_reduction("scorr2") == "scorr -F 2"


def test_a_shared_baseline_must_cover_the_shard(tmp_path, monkeypatch, capsys):
    """BUGS 130: the workflow proves the unmutated design once (`baseline`)
    and passes the file to every shard (`run --baseline`). A file that lacks
    a configuration or a proof a shard's mutants need is refused before any
    mutant runs, not silently proved again or skipped."""
    files = ["keyer_ser.v", "keyer_capture.v", "keyer_tile.v"]
    configs, groups = M.needs(M.all_mutants(files))
    assert groups == ["capture", "ser"] and configs == [None]
    full = {"tests": {"": {"test_x.test_y": 1.0}}, "formal": {"capture": 36.0, "ser": 1713.0}}
    assert M.covers(full, configs, groups)
    assert not M.covers({"tests": full["tests"], "formal": {"capture": 36.0}}, configs, groups)
    assert not M.covers({"tests": {}, "formal": full["formal"]}, configs, groups)
    # run with a file that lacks the ser proof: refused, nothing run, no baseline of its own
    bad = tmp_path / "base.json"
    bad.write_text('{"tests": {"": {}}, "formal": {"capture": 36.0}}')
    monkeypatch.setattr(M, "WORK", str(tmp_path / "work"))
    monkeypatch.setattr(M, "baseline", lambda *a, **k: pytest.fail("ran its own baseline"))
    monkeypatch.setattr(M, "run_one", lambda *a, **k: pytest.fail("ran a mutant"))
    out = tmp_path / "r.jsonl"
    assert M.main(["run"] + ["src/" + f for f in files] + ["--shard", "0/16", "--baseline", str(bad), "--out", str(out)]) == 2
    assert "does not cover" in capsys.readouterr().out
    assert out.read_text() == ""
    # a file that covers them: used as it is, and the mutants run
    good = tmp_path / "good.json"
    good.write_text('{"tests": {"": {"test_x.test_y": 1.0}}, "formal": {"capture": 36.0, "ser": 1713.0}}')
    seen = []

    def fake_run_one(mt, args, base):
        seen.append(base["formal"]["ser"])
        return {"id": mt["id"], "status": "killed", "killed_by": "x", "seconds": 0, "note": ""}
    monkeypatch.setattr(M, "run_one", fake_run_one)
    assert M.main(["run"] + ["src/" + f for f in files] + ["--shard", "0/64", "--baseline", str(good),
                                                           "-j", "1", "--out", str(out)]) == 0
    assert seen and set(seen) == {1713.0}
    assert len(out.read_text().splitlines()) == len(seen)
