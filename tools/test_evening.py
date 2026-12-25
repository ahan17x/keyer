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
