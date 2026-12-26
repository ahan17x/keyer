"""tools/bench_marathon.py without a board (docs/bench_marathon.md): the
survey's sorting and prediction on a few cases, one of each kind, and the
runner's resume rule.

SPDX-License-Identifier: Apache-2.0
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.join(HERE, "judges")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bench_marathon as bm  # noqa: E402
import proto_judge as pj  # noqa: E402


def test_the_wiring_map():
    # the bench set of F-007, plus BENCH 8.1's DIO 0 to 2 on uo3, uo4, uo2
    assert bm.DIO[21] == 6 and bm.DIO[11] == 13
    assert (bm.DIO[18], bm.DIO[19], bm.DIO[20]) == (2, 0, 1)
    assert len(set(bm.DIO.values())) == len(bm.DIO)
    assert not {3, 4, 5} & set(bm.DIO.values())      # the OLED's and the fault run's lines stay out


def test_a_case_with_a_model_is_not_run():
    r = bm.classify("spiflash")
    assert r["mode"] == "model"


def test_a_long_case_is_not_simulated():
    r = bm.classify("dcf77")
    assert r["mode"] == "long" and r["run_s"] > 60


@pj.need_sigrok()
def test_record_mode_case_predicted_to_pass():
    # uart's tx is uo2, recorded by DIO 2 on BENCH 8.1's wiring
    r = bm.classify("uart")
    assert r["mode"] == "record" and r["prediction"] == "pass", r


@pj.need_sigrok()
def test_a_slow_clock_case_is_timed_by_its_own_clock():
    # rtl_case() at 250 kHz: the times come from the case's clock
    r = bm.classify("ir_rc5")
    assert r["clk_hz"] == 250_000
    assert r["mode"] == "record" and r["prediction"] == "pass", r


@pj.need_sigrok()
def test_buffered_case_predicted_to_pass():
    r = bm.classify("flexray")
    assert r["mode"] == "buffered" and r["prediction"] == "pass", r
    assert r["pre_max_us"] > bm.BUFFERS["buffered"][2]      # the 5 us before the trigger hold no earlier edge


@pj.need_sigrok()
def test_a_case_too_long_for_the_fast_buffer_takes_the_slow_one():
    r = bm.classify("adf435x")
    assert r["mode"] == "buffered10" and r["prediction"] == "pass", r


def test_resume_skips_rows_with_a_result(tmp_path):
    path = tmp_path / "m.jsonl"
    path.write_text(json.dumps({"id": "uart", "result": "pass"}) + "\n" + "not json\n"
                    + json.dumps({"id": "lin", "result": "fail"}) + "\n")
    assert bm.done_ids(str(path)) == {"uart", "lin"}
    assert bm.done_ids(str(tmp_path / "none.jsonl")) == set()


@pj.need_sigrok()
def test_the_run_loop_with_the_board_replaced(tmp_path, monkeypatch):
    """`run` over a two-row plan, the board run replaced by a recording made
    from the model (what bench_catalogue.run_board would return): one
    result a line, and --resume skips what has a result."""
    plan = {"rows": [bm.classify("uart"), bm.classify("ir_rc5"), bm.classify("spiflash")]}
    ppath = tmp_path / "plan.json"
    ppath.write_text(json.dumps(plan))
    calls = []

    def fake_run_board(case, args, name):
        pid = name[len("cat_"):]
        calls.append((pid, args.buffered, args.seconds))
        c = bm.case_of(pid)
        rig = bm.golden(c)
        edges = {p: rig.edges(p) for p in c["pins"].values()}
        path = str(tmp_path / (name + ".csv"))
        bm.write_csv(path, edges, int(c["cycles"]), bm.RECORD_RATE, 0, 2e6, int(c["clk_hz"]))
        return path, [0x12]
    monkeypatch.setattr(bm.bc, "run_board", fake_run_board)
    res = tmp_path / "m.jsonl"
    assert bm.main(["run", "--serial", "none", "--build", "test", "--plan", str(ppath), "--results", str(res)]) == 0
    got = [json.loads(ln) for ln in res.read_text().splitlines()]
    assert [(g["id"], g["result"]) for g in got] == [("uart", "pass"), ("ir_rc5", "pass")]
    assert [c[0] for c in calls] == ["uart", "ir_rc5"] and not any(c[1] for c in calls)
    assert all(c[2] >= 11 for c in calls)                   # 8 s before, the run, 3 s after
    assert got[0]["outbox"] == "12" and got[0]["build"] == "test"
    calls.clear()
    assert bm.main(["run", "--serial", "none", "--build", "test", "--plan", str(ppath), "--results", str(res),
                    "--resume"]) == 0
    assert calls == [] and len(res.read_text().splitlines()) == 2



def test_a_capture_that_never_started_stops_the_sweep(tmp_path, monkeypatch):
    """FB-052: the capture tool not starting (no .status file) is no result.
    The row is tried once more; a second time stops the sweep with nothing
    written for it, and the rows after it are not run."""
    plan = {"rows": [bm.classify("uart"), bm.classify("ir_rc5")]}
    ppath = tmp_path / "plan.json"
    ppath.write_text(json.dumps(plan))
    monkeypatch.setattr(bm, "ROOT", str(tmp_path))          # no captures/wf/*.status here
    calls = []

    def no_capture(case, args, name):
        calls.append(name)
        raise RuntimeError("the capture failed (captures/wf/%s.status)" % name)
    monkeypatch.setattr(bm.bc, "run_board", no_capture)
    res = tmp_path / "m.jsonl"
    assert bm.main(["run", "--serial", "none", "--build", "test", "--plan", str(ppath), "--results", str(res)]) == 3
    assert calls == ["cat_uart", "cat_uart"] and not res.exists()
    # a capture that ran and went wrong (its .status exists) is that row's fail, and the sweep goes on
    (tmp_path / "captures" / "wf").mkdir(parents=True)
    (tmp_path / "captures" / "wf" / "cat_uart.status").write_text("done\n")     # an earlier take's
    calls.clear()
    assert bm.main(["run", "--serial", "none", "--build", "test", "--plan", str(ppath), "--results", str(res)]) == 3
    assert calls == ["cat_uart", "cat_uart"] and not res.exists()                # the stale file did not count

    def went_wrong(case, args, name):
        calls.append(name)
        (tmp_path / "captures" / "wf" / (name + ".status")).write_text("error the capture did not complete\n")
        raise RuntimeError("the capture failed (captures/wf/%s.status)" % name)
    monkeypatch.setattr(bm.bc, "run_board", went_wrong)
    calls.clear()
    assert bm.main(["run", "--serial", "none", "--build", "test", "--plan", str(ppath), "--results", str(res)]) == 1
    got = [json.loads(ln) for ln in res.read_text().splitlines()]
    assert [(g["id"], g["result"]) for g in got] == [("uart", "fail"), ("ir_rc5", "fail")] and len(calls) == 2


def test_the_large_count_reads_the_results_and_adds(tmp_path):
    import io
    import json
    import bench_marathon as bm
    res = tmp_path / "m.jsonl"
    res.write_text(json.dumps(dict(id="a", result="pass")) + "\n" + json.dumps(dict(id="b", result="fail")) + "\n"
                   + json.dumps(dict(id="other", result="pass")) + "\n")
    out = io.StringIO()
    c = bm.Count(["a", "b", "c"], str(res), out=out)
    assert c.text() == "2 of 3 done   1 pass   1 fail"
    c.draw("c (record)")
    c.add("c", "pass")
    assert c.text() == "3 of 3 done   2 pass   1 fail"
    c.close()
    s = out.getvalue()
    assert "\033#3" not in s and "now: c (record)" in s and s.endswith("\033[r\n")    # plain size
    assert res.read_text().count("\n") == 3          # it only draws
