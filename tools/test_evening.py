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
    log = open([os.path.join(tmp_path, f) for f in os.listdir(tmp_path) if f.startswith("8_6")][0]).read()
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
