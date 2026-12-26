"""tools/evening.py: the bench evening's commands, without the board."""
import os
import sys

import evening as ev


def test_usage():
    assert ev.main([]) == 2
    assert ev.main(["8.99"]) == 2


def test_paths_are_shown_from_the_repo():
    assert ev.shown(ev.ROOT + "/captures/wf/x.csv") == "captures/wf/x.csv"
    assert ".claude" not in ev.shown("at " + ev.ROOT)


def test_a_step_is_shown_logged_and_its_paths_cut(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "LOGS", str(tmp_path))
    r = ev.Run("t")
    code, out = r.sh(sys.executable, "-c", "import sys; print(%r + '/captures/a.csv'); sys.exit(3)" % ev.ROOT)
    assert code == 3
    assert "captures/a.csv" in out and ev.ROOT not in out
    assert r.end(False, "x") == 1
    text = open(r.path).read()
    assert "captures/a.csv" in text and ev.ROOT not in text and text.rstrip().endswith(".log")
    assert "t fail: x" in text


def test_a_missing_need_fails_before_the_board(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "LOGS", str(tmp_path))
    monkeypatch.setattr(ev, "WF", str(tmp_path))          # no workspaces there
    monkeypatch.setattr(ev, "board", lambda r: (_ for _ in ()).throw(AssertionError("board reached")))
    assert ev.main(["8.6"]) == 1
    log = open([os.path.join(tmp_path, f) for f in os.listdir(tmp_path) if f.startswith("8_6") and f.endswith(".log")][0]).read()
    assert "8.6 fail: " in log


def test_a_take_is_in_the_log_name_and_first_line(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "LOGS", str(tmp_path))
    r = ev.Run("8.4", "film")
    assert r.path.endswith("_film.log") and r.take == "film"
    r.end(True)
    first = open(r.path).readline()
    assert first.startswith("[") and first.rstrip().endswith("] take: film")
    assert ev.main(["8.4", "filmed"]) == 2          # only practice or film


def test_video1_keeps_a_fail_and_goes_on(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "LOGS", str(tmp_path))
    monkeypatch.setattr(ev.time, "sleep", lambda s: None)
    monkeypatch.setattr(ev, "port", lambda: (_ for _ in ()).throw(ev.Fail("no Dock")))
    # a fresh checkout has no FPGA image (it is built, not kept in git): the build's name is
    # faked too, or every run stops at "no keyer.fs" before it reaches the Dock (QA, check on fw)
    monkeypatch.setattr(ev, "build", lambda fs="keyer.fs": ev.BUILDS[fs][1])
    monkeypatch.setattr(ev, "waveforms_closed", lambda: None)
    monkeypatch.setattr(ev, "workspaces", lambda *k: None)
    monkeypatch.setattr(ev, "preflight", lambda *a: True)
    assert ev.main(["video1", "practice"]) == 1
    logs = sorted(f for f in os.listdir(tmp_path) if not f.startswith("validation") and f.endswith(".log"))
    assert len(logs) == len(ev.VIDEO1) and all(f.endswith("_practice.log") for f in logs)
    summary = open([os.path.join(tmp_path, f) for f in os.listdir(tmp_path) if f.startswith("validation")][0]).read()
    assert summary.count("FAIL") == len(ev.VIDEO1) and "no Dock" in summary


def test_a_loose_wire_stops_a_video_before_it_starts(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "LOGS", str(tmp_path))
    monkeypatch.setattr(ev, "RUNS", dict(ev.RUNS, lines=lambda r: (False, "DIO 5 loose")))
    ran = []
    monkeypatch.setattr(ev, "one", (lambda real: lambda name, *a, **k: (ran.append(name), real(name, *a, **k))[1])(ev.one))
    assert ev.main(["video1", "film"]) == 1
    assert ran == ["lines"]


def test_a_log_line_carries_its_time_and_a_run_keeps_its_files(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "LOGS", str(tmp_path / "logs"))
    monkeypatch.setattr(ev, "ROOT", str(tmp_path))
    monkeypatch.setattr(ev, "KEEP", ["captures/wf"])
    r = ev.Run("8.8")
    os.makedirs(tmp_path / "captures" / "wf")
    (tmp_path / "captures" / "wf" / "n3_mine.csv").write_text("x")
    r.say("a line")
    r.end(True)
    text = open(r.path).read()
    assert "] a line" in text and "kept: 1 files" in text
    assert os.path.exists(r.path[:-4] + "/captures/wf/n3_mine.csv")


def test_a_kept_small_file_does_not_change_with_the_next_run(tmp_path, monkeypatch):
    """FB-047: a tool rewrites its small file in place; the first run's
    kept copy must stay as that run wrote it."""
    monkeypatch.setattr(ev, "LOGS", str(tmp_path / "logs"))
    monkeypatch.setattr(ev, "ROOT", str(tmp_path))
    monkeypatch.setattr(ev, "KEEP", ["out"])
    os.makedirs(tmp_path / "out")
    r1 = ev.Run("8.2")
    (tmp_path / "out" / "a.json").write_text("first")
    assert r1.keep() == 1
    with open(tmp_path / "out" / "a.json", "w") as f:      # in place, as the tools write
        f.write("second")
    kept = os.path.join(r1.path[:-4], "out", "a.json")
    assert open(kept).read() == "first"


# ---- QA F13: 8.8's CAN is counted against what the run sent ----

def _can_run(n0=31, n1=31):
    return ("tile 0: %d frames of 0x244 pushed, %d sent (OUTBOX1: %d x 01, 0 x 02 = lost arbitration, retried)\n"
            "tile 1: %d frames of 0x245 pushed, %d sent (OUTBOX1: %d x 01, 1 x 02 = lost arbitration, retried)\n"
            "n3 OK\n" % (n0, n0, n0, n1, n1, n1))


def _can_wire(n0=31, n1=31, drop=(), byte=None, ack=True):
    out = []
    for k in range(1, max(n0, n1) + 1):
        for ident, n in ((0x244, n0), (0x245, n1)):
            if k > n or (ident, k) in drop:
                continue
            out += ["can-1: Identifier: %d (0x%03x)" % (ident, ident),
                    "can-1: Data byte 0: 0x%02X" % (byte if byte is not None and k == 3 else k)]
            if ack:
                out.append("can-1: ACK slot: ACK")
    return "\n".join(out) + "\n"


def test_8_8_can_as_sent_passes():
    ok, note = ev.can_verdict(_can_wire(), _can_run())
    assert ok and "62 frames ACKed of 62 sent" in note and "every frame with its own byte" in note


def test_8_8_can_silent_for_most_of_the_run_fails():
    """QA's damage: DIO 5 held high from 10 s on leaves 8 frames of 62."""
    ok, note = ev.can_verdict(_can_wire(4, 4), _can_run())
    assert not ok and "8 frames ACKed of 62 sent" in note and "NOT as sent" in note
    ok, note = ev.can_verdict(_can_wire(drop={(0x245, 17)}), _can_run())
    assert not ok and "0x245: 30 frames on the wire for 31 sent" in note


def test_8_8_can_wrong_byte_no_ack_or_no_count_fails():
    assert not ev.can_verdict(_can_wire(byte=0x7F), _can_run())[0]
    assert not ev.can_verdict(_can_wire(ack=False), _can_run())[0]
    assert not ev.can_verdict(_can_wire(), "n3 OK\n")[0]                       # nothing to count against
    assert not ev.can_verdict(_can_wire() + "can-1: Identifier: 291 (0x123)\n", _can_run())[0]
    assert not ev.can_verdict(_can_wire() + "can-1: Stuff error warning\n", _can_run())[0]


def test_8_8_an_earlier_runs_vcd_is_not_read(tmp_path):
    """QA F13: the old file goes first, and a recording with no DIO 5 is an error."""
    import pytest
    import ad3_capture
    csv_ok, csv_bad, vcd = str(tmp_path / "ok.csv"), str(tmp_path / "bad.csv"), str(tmp_path / "n3.vcd")
    with open(csv_ok, "w") as f:
        f.write("Time (s),DIO  5,DIO  0\n0.0,1,0\n0.000001,0,0\n0.000002,1,0\n")
    with open(csv_bad, "w") as f:
        f.write("Time (s),DIO  4,DIO  0\n0.0,1,0\n0.000001,0,0\n0.000002,1,0\n")
    open(vcd, "w").write("an earlier run's")
    ev.can_vcd(csv_ok, vcd)
    assert "an earlier run's" not in open(vcd).read() and "$var" in open(vcd).read()
    with pytest.raises(ad3_capture.Ad3Error):
        ev.can_vcd(csv_bad, vcd)
    assert not os.path.exists(vcd)


# ---- QA F17: what song.py judged ----

def test_a_plan_with_no_buzzer_tone_says_so():
    note = ev.song_note("MIDI: 712 of 712 messages, framing errors 0\nbuzzer: 0 of 0 edges, worst 0.0 us\n")
    assert "712 of 712" in note and "not judged" in note and "every buzzer edge" not in note
    note = ev.song_note("MIDI: 40 of 40 messages\nbuzzer: 96 of 96 edges, worst 0.4 us\n")
    assert "every buzzer edge as the plan (96 of 96)" in note and "not judged" not in note


# ---- QA F16: 8.2 and 8.3 can fail ----

class _R:
    def __init__(self, results, name):
        self.notes, self.results, self.name = [], results, name

    def sh(self, *argv, env=None):
        import json
        d = os.path.join(ev.ROOT, "captures", "bench")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, self.name), "w") as f:
            json.dump(dict(results=self.results), f)
        return 0, ""

    def say(self, *a):
        pass
    step = say


def _rates(monkeypatch, tmp_path):
    monkeypatch.setattr(ev, "ROOT", str(tmp_path))
    monkeypatch.setattr(ev, "build", lambda fs="keyer.fs": "x")
    monkeypatch.setattr(ev, "board", lambda r: None)
    monkeypatch.setattr(ev, "port", lambda: "none")


def test_8_2_fails_when_the_first_rate_is_not_shown(monkeypatch, tmp_path):
    _rates(monkeypatch, tmp_path)
    nack = [dict(i2c_q=1, khz=94, step=0, acked=False, status=[1], seen=False)]
    assert ev.run_8_2(_R(nack, "oled_rate.json"))[0] is False
    good = [dict(i2c_q=1, khz=94, step=0, acked=True, status=[0], seen=True),
            dict(i2c_q=2, khz=390, step=1, acked=True, status=[0], seen=False)]
    assert ev.run_8_2(_R(good, "oled_rate.json"))[0] is True


def test_8_3_fails_when_the_nominal_timing_is_not_seen(monkeypatch, tmp_path):
    _rates(monkeypatch, tmp_path)
    no = [dict(sweep="t0h", t0h_ns=400, t1h_ns=800, status=0, seen=False),
          dict(sweep="t1h", t0h_ns=400, t1h_ns=800, status=0, seen=True)]
    ok, why = ev.run_8_3(_R(no, "ws_margin.json"))
    assert ok is False and "t0h" in why
    assert ev.run_8_3(_R([], "ws_margin.json"))[0] is False
    yes = [dict(sweep="t0h", t0h_ns=400, t1h_ns=800, status=0, seen=True),
           dict(sweep="t0h", t0h_ns=500, t1h_ns=800, status=0, seen=False),
           dict(sweep="t1h", t0h_ns=400, t1h_ns=800, status=0, seen=True)]
    assert ev.run_8_3(_R(yes, "ws_margin.json"))[0] is True


def test_the_filmed_seven_are_video1():
    assert ev.VIDEO1 == ["8.5-lin", "8.5-midi", "8.5-song", "8.5-delay", "8.8", "8.11", "8.6"]


# ---- QA F23: a sweep's verdict is on one run ----

IDS = ("midi", "lin", "dali")        # three rows of the sweep that are predicted to pass


def _sweep(monkeypatch, tmp_path, rows_before, take):
    import json
    import bench_record
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(dict(rows=[dict(id=i, mode="record", prediction="pass") for i in IDS])))
    res = tmp_path / "marathon.jsonl"
    res.write_text("".join(json.dumps(x) + "\n" for x in rows_before))
    monkeypatch.setattr(bench_record, "MARATHON_RESULTS", str(res))
    monkeypatch.setattr(bench_record, "MARATHON_PLAN", str(plan))
    monkeypatch.setattr(ev, "LOGS", str(tmp_path / "logs"))
    monkeypatch.setattr(ev, "build", lambda fs="keyer.fs": "this build")
    monkeypatch.setattr(ev, "board", lambda r: None)
    monkeypatch.setattr(ev, "port", lambda: "none")
    monkeypatch.setattr(ev, "waveforms_closed", lambda: None)
    monkeypatch.setattr(ev, "workspaces", lambda *k: None)
    monkeypatch.setattr(ev.subprocess, "run", lambda *a, **k: type("P", (), {"returncode": 1})())
    monkeypatch.delenv("BENCH_MARATHON_ONLY", raising=False)

    class R:
        notes = []

        def __init__(self):
            self.notes, self.take, self.said = [], take, []

        def say(self, t=""):
            self.said.append(t)

        def sh(self, *argv, env=None):         # the sweep itself: --resume runs what has no result
            have = {json.loads(ln)["id"] for ln in res.read_text().splitlines()} if res.exists() else set()
            out = []
            with open(res, "a") as f:
                for n, i in enumerate(x for x in IDS if x not in have):
                    f.write(json.dumps(dict(id=i, build="this build", result="pass",
                                            date=ev.time.strftime("%Y-%m-%d %H:%M:%S"))) + "\n")
                    out.append("[%d/3] %s  pass  record" % (n + 1, i))
            return 0, "\n".join(out) + "\nsweep: %d pass, 0 fail\n" % len(out)
    return R(), res


def test_a_sweep_does_not_pass_on_an_earlier_runs_rows(monkeypatch, tmp_path):
    """QA's stale_sweep.py: all rows but one from another day and build; the run does one row."""
    old = [dict(id=i, build="another build", date="2026-12-20 10:00:00", result="pass") for i in IDS[:2]]
    r, res = _sweep(monkeypatch, tmp_path, old, "")
    ok, why = ev.run_8_10(r)
    assert not ok and "2 rows are not this run's: %s %s" % IDS[:2] in why, (ok, why)


def test_a_film_take_starts_from_an_empty_results_file(monkeypatch, tmp_path):
    old = [dict(id=i, build="another build", date="2026-12-20 10:00:00", result="pass") for i in IDS[:2]]
    r, res = _sweep(monkeypatch, tmp_path, old, "film")
    ok, why = ev.run_8_10(r)
    assert ok, why
    assert any("earlier results moved aside" in t for t in r.said)
    aside = [f for f in os.listdir(tmp_path / "logs") if f.startswith("sweep_results_before_")]
    assert len(aside) == 1 and "another build" in open(tmp_path / "logs" / aside[0]).read()
    assert len(res.read_text().splitlines()) == 3 and "another build" not in res.read_text()


def test_8_4_loads_a_board_that_was_just_plugged_in(monkeypatch):
    """`bench 8.4` is one command: a Dock that does not answer with 3 tiles
    yet is loaded as `bench ready` loads it, and one that answers is not."""
    calls = []

    class R:
        def __init__(self, answers):
            self.answers = answers

        def sh(self, *argv, env=None):
            calls.append(argv[1] if argv[0] == "python" else argv[0])
            return (0, self.answers.pop(0)) if "keyerhost" in calls[-1] else (0, "")

        def step(self, *a):
            pass
        say = step
    monkeypatch.setattr(ev, "build", lambda fs="keyer.fs": "x")
    monkeypatch.setattr(ev, "port", lambda: "none")
    monkeypatch.setattr(ev.time, "sleep", lambda s: None)
    ev.loaded(R(["no answer", "MCID tiles 3"]))
    assert calls == ["tools/keyerhost.py", "openFPGALoader", "tools/keyerhost.py", "tools/bench_garageband.py"]
    del calls[:]
    ev.loaded(R(["MCID tiles 3"]))
    assert calls == ["tools/keyerhost.py"]
    try:
        ev.loaded(R(["no answer", "still nothing"]))
        raise AssertionError("a board that never answers is not a pass")
    except ev.Fail:
        pass
