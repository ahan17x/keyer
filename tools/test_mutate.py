"""Tests of the mutation tool itself: the generator on a small module, and
controls for the Yosys equivalence step (a checker that called a real fault
"equivalent" would hide a survivor; docs/BUGS.md row 10 is the precedent).
Run: python3 -m pytest tools/test_mutate.py -q
"""

import json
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


# keyer_tile.v's program memory address mux (one line)
ADDR_MUX = "(host_access ? host_imem_addr : cr_access ? cr_mem_addr : fetch_addr),"


def test_memory_stand_ins_are_as_wide_as_the_memories():
    """BUGS 176: the program memory stand-ins of the top-level equivalence
    check and the reset-sequence miter (and the replay of its
    counterexamples) had an 8-bit address after the tile's memory grew to
    512 words (D-072), so address bit 8 was compared by neither, and a
    fault there was proved equivalent. Every stand-in's port widths must
    be the real module's."""
    import re
    import miter_cex as X

    def widths(text, module):
        body = re.search(r"module\s+%s\s*\((.*?)\);" % module, text, re.S).group(1)
        return {m.group(2): m.group(1) or "" for m in
                re.finditer(r"(?:input|output)\s+wire\s*(\[[^\]]*\])?\s*(\w+)", body)}

    real = widths(open(os.path.join(M.SRC, "keyer_imem.v")).read(), "keyer_imem")
    real_s0 = widths(open(os.path.join(M.SRC, "keyer_s0_imem.v")).read(), "keyer_s0_imem")
    assert real["addr"] == "[8:0]" and real_s0["addr"] == "[7:0]", (real, real_s0)
    for text in (M.IMEM_STANDIN, M.RESET_STANDIN, X.BENCH):
        assert widths(text, "keyer_imem") == real, text
    assert widths(M.S0_IMEM_STANDIN, "keyer_s0_imem") == real_s0
    assert "wire [8:0] g_addr, m_addr;" in M.RESET_WRAP


@pytest.mark.skipif(shutil.which("yosys") is None, reason="yosys not installed")
# 80-100 s on a developer machine; over 300 s once on a GitHub runner (BUGS 110); with the three
# keyer_s0_core.v controls 298 s on a shared developer machine (2026-12-22)
@pytest.mark.timeout(900)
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
    # a fault only in bit 8 of the program memory address (BUGS 176: the
    # 8-bit stand-in dropped it and this was "equivalent" at the top level)
    assert verdict(variant(ADDR_MUX, "(9'h100 ^ %s)," % ADDR_MUX[:-1], file="keyer_tile.v")) is None
    assert verdict(variant(".A_DLY      (1'b1),", ".A_DLY      (1'b0),", file="keyer_imem.v")) is None
    # the 256-word tile's core (keyer_s0_core.v): a real fault, a rewrite, and
    # an output keyer_s0_tile leaves unused (the top level is that tile)
    s0 = "keyer_s0_core.v"
    assert verdict(variant("wire exec_io = |x_io;", "wire exec_io = &x_io;", file=s0)) is None
    assert verdict(variant("assign fetch_addr = fetch_hw ? host_pc_val : pc_oth;",
                           "assign fetch_addr = ~fetch_hw ? pc_oth : host_pc_val;", file=s0)) == "module"
    assert verdict(variant("assign dbg_retire = commit;", "assign dbg_retire = ~commit;", file=s0)) == "top"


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
    v, detail = verdict(variant(ADDR_MUX, "(9'h100 ^ %s)," % ADDR_MUX[:-1], file="keyer_tile.v"))
    assert v == "cex", (v, detail)                     # address bit 8 is compared (BUGS 176)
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
    assert groups == ["capture", "ser"] and configs == [""]          # "": the default build (config_of)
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


def test_the_s0_core_runs_in_the_hybrid_with_the_d100_proof():
    """D-100: keyer_s0_core.v (the 256-word tile's core, keyer-s0's with the
    fix) is mutated, in the hybrid chip's cocotb build (test/Makefile
    NCORES=3 MEM512=1, where tiles 1 and 2 are keyer_s0_tile and test_h3's
    256-word case runs) and against formal/legacy_s0/fix.sh. The other
    keyer_s0_* files are keyer-s0's text and are refused. Every other file
    keeps its configuration, so its baseline key and its mutants are as before."""
    ms = M.all_mutants(["src/keyer_s0_core.v"])
    assert len(ms) > 400 and all(m["id"].startswith("s0_core-") for m in ms)
    assert {M.config_of(m) for m in ms} == {M.HYBRID} and {m["define"] for m in ms} == {None}
    assert M.needs(ms) == ([M.HYBRID], ["s0_fix"])
    # the fix itself is mutated (d100.patch's lines)
    fix = [m for m in ms if "fetch_hw" in m["before"] or "fetch_hw" in m["after"]]
    assert {m["op"] for m in fix} >= {"stuck", "cond"}
    for f in M.NOT_MUTATED:
        with pytest.raises(SystemExit, match="not mutated"):
            M.all_mutants([f])
    assert "keyer_s0_core.v" in M.LEGACY             # still compiled with every mutant
    # the default files: configurations as before (the define, or none)
    rest = M.all_mutants(M.DEFAULT_FILES)
    assert {M.config_of(m) for m in rest} == {"", "KEYER_IMEM_FLOPS"}
    assert all(M.config_of(m) == (m["define"] or "") for m in rest)
    assert M.needs(rest)[0] == ["", "KEYER_IMEM_FLOPS"]
    # together: both configurations' tests and both proofs
    assert M.needs(M.all_mutants(["keyer_core.v", "keyer_s0_core.v"])) == (["", M.HYBRID], ["core", "s0_fix"])


def test_front_end_and_crossbar_run_in_the_chip_build():
    """BUGS 190: keyer_front.v and keyer_xbar.v mutants are judged in the
    hybrid chip's build (NCORES=3 MEM512=1), where test_keyer_n's three-tile
    tests run; keyer_tile.v and the top keep the default build."""
    ms = M.all_mutants(["keyer_front.v", "keyer_xbar.v"])
    assert len(ms) > 250 and {M.config_of(m) for m in ms} == {M.HYBRID}
    assert M.needs(ms)[0] == [M.HYBRID]
    assert {M.config_of(m) for m in M.all_mutants(["keyer_tile.v", "tt_um_ahan17x_keyer.v"])} == {""}


def test_cocotb_command_per_configuration(tmp_path):
    """The hybrid configuration's make variables go on test/Makefile's command
    line (it builds the top with them, and test_h3 reads KEYER_MEM512); a
    define goes in COMPILE_ARGS as before; the default build gets neither."""
    w = str(tmp_path)
    cmd, env = M.cocotb_cmd(w, M.HYBRID, "test_h3.test_h3_tile1_256_pc_write_in_start_cycle")
    assert "NCORES=3" in cmd and "MEM512=1" in cmd and "COMPILE_ARGS" not in env
    assert "COCOTB_TEST_MODULES=test_h3" in cmd and "SIM_BUILD=" + os.path.join(w, "sim_build") in cmd
    cmd, env = M.cocotb_cmd(w, "KEYER_IMEM_FLOPS", None)
    assert env["COMPILE_ARGS"] == "-DKEYER_IMEM_FLOPS" and not any(c.startswith(("NCORES", "MEM512")) for c in cmd)
    cmd, env = M.cocotb_cmd(w, "", None)
    assert "COMPILE_ARGS" not in env and not any(c.startswith(("NCORES", "MEM512")) for c in cmd)


def test_fix_verdicts():
    """formal/legacy_s0/fix.sh's lines as the s0_fix group reads them: a FAIL
    (a trace from reset, BMC or the induction's base case) is a kill; an
    UNPROVEN induction step is not (it is noted, as the ser proof's
    UNKNOWN); a missing line or ERROR is an error, never a kill."""
    ok = "FIX bmc PASS (70 s; bmc depth 20, induction k 1)\n"
    assert M.fix_verdict([ok, "FIX prove PASS (44 s; bmc depth 20, induction k 1)\n"]) == ("pass", "")
    assert M.fix_verdict(["assert failed\nFIX bmc FAIL (9 s; bmc depth 20, induction k 1)\n"])[0] == "fail"
    assert M.fix_verdict([ok, "FIX prove FAIL (5 s)\n"])[0] == "fail"
    assert M.fix_verdict([ok, "FIX prove UNPROVEN (50 s)\n"])[0] == "inconclusive"
    assert M.fix_verdict([ok, "FIX prove ERROR (1 s)\n"])[0] == "error"
    assert M.fix_verdict(["fix: no tag keyer-s0 in this checkout\n"])[0] == "error"
    assert M.fix_verdict([ok])[0] == "pass"                  # bmc alone, before prove runs


def _have_tag():
    import subprocess
    return subprocess.run(["git", "-C", M.ROOT, "rev-parse", "-q", "--verify", "keyer-s0^{commit}"],
                          capture_output=True).returncode == 0


@pytest.mark.skipif(not any(shutil.which(t, path=M.env_with_venv()["PATH"]) for t in ("yowasp-sby", "sby")) or not _have_tag(),
                    reason="sby or the tag keyer-s0 missing")
@pytest.mark.timeout(900)  # about 10 s on a developer machine (the BMC fails in its first steps)
def test_s0_fix_group_kills_a_reset_value(tmp_path, monkeypatch):
    """The s0_fix group in a mutant's scratch copy (prepare): fix.sh reads the
    copy's src/ and builds beside it. A mutant of keyer_s0_core.v that resets
    one DEADLINE to 1 gets a trace from reset (P2, every flop equal), so a
    kill; the unmutated design's pass is the baseline's check."""
    monkeypatch.setattr(M, "WORK", str(tmp_path))
    src = open(os.path.join(M.SRC, "keyer_s0_core.v")).read().split("\n")
    reset = "period[tt] <= 16'd0; prescale[tt] <= 16'd0; now[tt] <= 16'd0; deadline[tt] <= 16'd0;"
    line = 1 + min(i for i, l in enumerate(src) if l.strip() == reset)        # the reset branch's copy
    mt = [m for m in M.all_mutants(["keyer_s0_core.v"]) if m["line"] == line and m["op"] == "const"]
    mt = max(mt, key=lambda m: m["col"])                                       # DEADLINE's, the last on the line
    assert mt["text"].strip() == reset.replace("deadline[tt] <= 16'd0", "deadline[tt] <= 16'd1")
    work = os.path.join(str(tmp_path), "w")
    M.prepare(work, mt)
    assert M.formal(work, "s0_fix", 800) == ("fail", "formal:s0_fix")
    assert os.path.isdir(os.path.join(work, "formal", "legacy_s0", "build"))  # built in the copy


def test_report_names_mutants_without_a_result(tmp_path, capsys):
    """BUGS 157: a shard stopped by the job's time limit leaves the mutants
    it had not finished without a row, and the merged report counted only
    the rows (run 50898517842: 1,157 of 1,159, reported as 0 errors). With
    --expected and the selection `run` was given, they are named and the
    report fails; with every row present it passes."""
    ms = M.all_mutants(["keyer_fifo.v"])
    rows = [{"id": m["id"], "file": m["file"], "line": m["line"], "op": m["op"], "before": m["before"],
             "after": m["after"] or "(removed)", "status": "killed", "killed_by": "t", "note": "", "seconds": 1}
            for m in ms]
    full, cut = tmp_path / "full.jsonl", tmp_path / "cut.jsonl"
    full.write_text("".join(json.dumps(r) + "\n" for r in rows))
    cut.write_text("".join(json.dumps(r) + "\n" for r in rows[2:]))
    assert M.main(["report", str(full), "--expected", "--files", "src/keyer_fifo.v"]) == 0
    assert "0 of the selection's mutants have no result." in capsys.readouterr().out
    assert M.main(["report", str(cut)]) == 0                     # without --expected: as before
    capsys.readouterr()
    assert M.main(["report", str(cut), "--expected", "--files", "src/keyer_fifo.v"]) == 1
    out = capsys.readouterr().out
    assert "2 of the selection's mutants have no result:" in out
    assert ms[0]["id"] in out and ms[1]["id"] in out and ms[2]["id"] not in out.split("have no result")[1]
    # a sample: only the sampled mutants are expected
    sample = M.select(M.argparse.Namespace(files=["keyer_fifo.v"], only=None, sample=5, seed=3, shard=None))
    part = tmp_path / "part.jsonl"
    part.write_text("".join(json.dumps(r) + "\n" for r in rows if r["id"] in {m["id"] for m in sample}))
    assert M.main(["report", str(part), "--expected", "--files", "src/keyer_fifo.v", "--sample", "5", "--seed", "3"]) == 0


def test_an_only_run_is_sharded_and_reported_as_selected(tmp_path, capsys):
    """BUGS 164: `run --only ... --shard I/N` returned every named mutant to
    every shard (each would have run N times), and `report --expected` had
    no --only, so an --only run's report named every other mutant of the
    files as missing. --only now selects and --shard slices that; report
    --expected --only expects exactly the ids named."""
    ms = M.all_mutants(["keyer_fifo.v"])
    only = ",".join(m["id"] for m in ms[3:10])
    ns = dict(files=["keyer_fifo.v"], only=only, sample=None, seed=1)
    shards = [M.select(M.argparse.Namespace(shard="%d/3" % i, **ns)) for i in range(3)]
    got = [m["id"] for s in shards for m in s]
    assert sorted(got) == sorted(only.split(",")) and len(got) == 7          # each once, in some shard
    assert all(shards)
    rows = [{"id": m["id"], "file": m["file"], "line": m["line"], "op": m["op"], "before": m["before"],
             "after": m["after"] or "(removed)", "status": "killed", "killed_by": "t", "note": "", "seconds": 1}
            for m in ms[3:10]]
    res = tmp_path / "only.jsonl"
    res.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert M.main(["report", str(res), "--expected", "--files", "src/keyer_fifo.v", "--only", only]) == 0
    assert "0 of the selection's mutants have no result." in capsys.readouterr().out
    res.write_text("".join(json.dumps(r) + "\n" for r in rows[1:]))
    assert M.main(["report", str(res), "--expected", "--files", "src/keyer_fifo.v", "--only", only]) == 1
    out = capsys.readouterr().out
    assert "1 of the selection's mutants have no result:" in out and ms[3]["id"] in out


def test_a_line_that_starts_with_a_macro_is_logic(tmp_path):
    """BUGS 158: every line whose first character was a backtick was skipped
    as a compiler directive, and with them the cores' instruction case items
    (`KEYER_ADD: begin sum = ... + ...; end`), 92 lines in each core. A case
    item is logic and is mutated; a directive is not."""
    text = """`default_nettype none
`timescale 1ns/1ps
`include "keyer_isa.vh"
module m (input wire [3:0] op, input wire [7:0] a, input wire [7:0] b, output reg [7:0] y);
    always @(*) begin
        case (op)
            `KEYER_ADD: y = a + b;
            `KEYER_AND, `KEYER_OR: begin y = a & 8'd1; end
            default: y = 8'd0;
        endcase
    end
endmodule
"""
    p = tmp_path / "m.v"
    p.write_text(text)
    ms = M.mutants_of(str(p), {})
    got = {(m["line"], m["op"], m["before"].strip(), m["after"]) for m in ms}
    assert (7, "op", "+", "-") in got
    assert (8, "op", "&", "|") in got and (8, "const", "8'd1", "8'd0") in got
    assert not {m["line"] for m in ms} & {1, 2, 3}
    # the real cores: their ADD lines
    for f, mac in (("keyer_core.v", "`KEYER_ADD:"), ("keyer_s0_core.v", "`KEYER_S0_ADD:")):
        src = open(os.path.join(M.SRC, f)).read().split("\n")
        n = 1 + [i for i, l in enumerate(src) if l.strip().startswith(mac)][0]
        assert any(m["line"] == n and m["op"] == "op" and m["before"] == "+" for m in M.all_mutants([f])), f


def test_report_counts_documented_compile_failures_as_invalid(tmp_path, monkeypatch, capsys):
    """An `error` row that does not compile and whose id tools/mutate_invalid.md
    lists is `invalid`: outside the score and not a remaining error, so a
    campaign whose only errors are listed passes. The same id with another
    kind of error (a timeout), and an unlisted compile failure, stay errors
    (BUGS 122: a compile failure can be the tool's own defect)."""
    ms = M.all_mutants(["keyer_fifo.v"])[:4]
    doc = tmp_path / "invalid.md"
    doc.write_text("| Id | Where | Mutation | Message | Why |\n|---|---|---|---|---|\n"
                   "| `%s` | x | y | z | w |\n| `%s` | x | y | z | w |\n" % (ms[0]["id"], ms[1]["id"]))
    monkeypatch.setattr(M, "INVALID_DOC", str(doc))

    def row(m, status, note=""):
        return {"id": m["id"], "file": m["file"], "line": m["line"], "op": m["op"], "before": m["before"],
                "after": m["after"] or "(removed)", "status": status, "killed_by": "", "note": note, "seconds": 1}

    res = tmp_path / "r.jsonl"
    rows = [row(ms[0], "error", "does not compile: x.v:1: error: ..."), row(ms[2], "killed"), row(ms[3], "killed")]
    res.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert M.main(["report", str(res)]) == 0
    out = capsys.readouterr().out
    assert "| **all** | **3** | **2** | **0** | **0** | **1** | **0** | **100.0%** |" in out, out
    assert "Invalid (the design does not compile; tools/mutate_invalid.md): `%s`." % ms[0]["id"] in out
    rows[0] = row(ms[0], "error", "timeout after 300 s")                     # listed, but not a compile failure
    res.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert M.main(["report", str(res)]) == 1
    assert "| error | `%s`" % ms[0]["id"] in capsys.readouterr().out
    rows[0] = row(ms[2], "error", "does not compile: x.v:1: error: ...")     # not listed
    res.write_text("".join(json.dumps(r) + "\n" for r in rows[:1] + [row(ms[3], "killed")]))
    assert M.main(["report", str(res)]) == 1
    capsys.readouterr()


@pytest.mark.skipif(shutil.which("iverilog") is None, reason="iverilog not installed")
def test_documented_invalid_mutants_do_not_compile(tmp_path, monkeypatch):
    """Every mutant tools/mutate_invalid.md lists is a mutant of the present
    sources and is refused by the campaign's compile check; the unmutated
    design compiles. A row that no longer applies fails here."""
    monkeypatch.setattr(M, "WORK", str(tmp_path))
    ids = M.documented_invalid()
    assert ids, "tools/mutate_invalid.md lists no mutant"
    files = sorted({f for f in M.DESIGN if f not in M.NOT_MUTATED})
    mutants = {m["id"]: m for m in M.all_mutants(files)}
    work = os.path.join(str(tmp_path), "w")
    M.prepare(work, None)
    assert M.compile_ok(work, None)[0] == "ok"
    for i in ids:
        assert i in mutants, "%s is not a mutant of the present sources (the line changed?)" % i
        M.prepare(work, mutants[i])
        status, out = M.compile_ok(work, mutants[i]["define"])
        assert status == "fail" and "error" in out, (i, status, out[:300])


def test_report_fails_on_a_documented_mutant_that_was_killed(tmp_path, monkeypatch, capsys):
    """BUGS 177: a mutant id is a hash of its line's text and of which copy of
    that text it is; when the reset line of keyer_host.v gained `buf_idx`
    (2be68ff), the ids of tools/mutate_equivalents.md's `rep_cfg_we` and
    `rep_buf_we` reset rows passed to the identical clearing line of the
    else branch, a real fault (killed by test_capture_registers), and the
    rows would have called it equivalent had that test stopped killing it.
    A listed id whose row is killed now makes the report fail; a listed
    survivor is equivalent as before."""
    ms = M.all_mutants(["keyer_fifo.v"])[:3]
    eq, inv = tmp_path / "eq.md", tmp_path / "inv.md"
    eq.write_text("| Id | a | b | c | d |\n|---|---|---|---|---|\n| `%s` | x | y | z | w |\n| `%s` | x | y | z | w |\n"
                  % (ms[0]["id"], ms[1]["id"]))
    inv.write_text("")
    monkeypatch.setattr(M, "EQUIV_DOC", str(eq))
    monkeypatch.setattr(M, "INVALID_DOC", str(inv))

    def row(m, status, by=""):
        return {"id": m["id"], "file": m["file"], "line": m["line"], "op": m["op"], "before": m["before"],
                "after": m["after"] or "(removed)", "status": status, "killed_by": by, "note": "", "seconds": 1}

    res = tmp_path / "r.jsonl"
    res.write_text("".join(json.dumps(r) + "\n" for r in [row(ms[0], "survived"), row(ms[1], "survived"),
                                                          row(ms[2], "killed", "test.t")]))
    assert M.main(["report", str(res)]) == 0
    assert "Killed, but listed" not in capsys.readouterr().out
    res.write_text("".join(json.dumps(r) + "\n" for r in [row(ms[0], "survived"), row(ms[1], "killed", "test.t"),
                                                          row(ms[2], "killed", "test.t")]))
    assert M.main(["report", str(res)]) == 1
    out = capsys.readouterr().out
    assert "Killed, but listed" in out and "| `%s` |" % ms[1]["id"] in out.split("Killed, but listed")[1]
    inv.write_text("| `%s` | x | y | z | w |\n" % ms[2]["id"])                   # the invalid table too
    monkeypatch.setattr(M, "EQUIV_DOC", str(tmp_path / "none.md"))
    assert M.main(["report", str(res)]) == 1
    assert "| `%s` |" % ms[2]["id"] in capsys.readouterr().out.split("Killed, but listed")[1]
