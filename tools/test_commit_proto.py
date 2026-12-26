"""scripts/factory/commit_proto.py on a scratch copy of the docs it fills.

The repo move's P5: docs/FACTORY_LOG.md is a development process file and is
not in the public repository, so the script must fill the other docs and skip
the log line when the file is absent (and still append it when present).
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "factory", "commit_proto.py")

ARG = {"order": 7, "id": "foo", "status": "pass", "judge": "j1", "clock": "60 MHz",
       "words": "120", "rate": "1 Mbit/s", "runs": "3", "handins": "1", "tag": "t7",
       "pool_line": "new pool line", "log": "- 2026-12-23 foo passed"}


def doc(name):
    """Where this repository keeps a doc, e.g. docs/PROTOCOLS.md: the repo
    move puts the protocol docs in docs/protocols/ (BUGS 200)."""
    for d, _, files in os.walk(os.path.join(ROOT, "docs")):
        if name in files:
            return os.path.relpath(os.path.join(d, name), ROOT)
    return os.path.join("docs", name)                  # FACTORY_LOG.md: not in the public repository


def write(tmp_path, name, text):
    p = tmp_path / doc(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def make_repo(tmp_path, with_log, status=True):
    (tmp_path / "scripts" / "factory").mkdir(parents=True)
    shutil.copy(SCRIPT, tmp_path / "scripts" / "factory" / "commit_proto.py")
    write(tmp_path, "FACTS_PROTOCOLS.md", "# Facts\n\n## Order 7: foo\n\nbody\n")
    write(tmp_path, "PROTOCOLS.md", "| # | n | id |\n| 7 | 12 | `foo` | old row |\n")
    write(tmp_path, "FACTORY.md", "Passes   0 0 0\nFails    0 0 0\n" + ("Pool:     old\n" if status else ""))
    if with_log:
        write(tmp_path, "FACTORY_LOG.md", "# Log\n")


def run(tmp_path):
    return subprocess.run([sys.executable, str(tmp_path / "scripts" / "factory" / "commit_proto.py"),
                           json.dumps(ARG)], capture_output=True, text=True)


@pytest.mark.parametrize("with_log", [True, False])
def test_commit_proto_fills_docs(tmp_path, with_log):
    make_repo(tmp_path, with_log)
    r = run(tmp_path)
    assert r.returncode == 0, r.stderr
    assert "ok foo" in r.stdout
    assert "| 7 | 12 | `foo` | pass |" in (tmp_path / doc("PROTOCOLS.md")).read_text()
    fac = (tmp_path / doc("FACTORY.md")).read_text()
    assert "Passes   1 0 0" in fac and "Pool:     new pool line" in fac
    if with_log:
        assert (tmp_path / doc("FACTORY_LOG.md")).read_text() == "# Log\n- 2026-12-23 foo passed\n"
    else:
        assert not (tmp_path / doc("FACTORY_LOG.md")).exists()
        assert "FACTORY_LOG.md absent" in r.stdout


def test_commit_proto_without_status_block(tmp_path):
    """Q3: the public FACTORY.md has no status block (no Pool: line)."""
    make_repo(tmp_path, with_log=False, status=False)
    r = run(tmp_path)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / doc("FACTORY.md")).read_text() == "Passes   1 0 0\nFails    0 0 0\n"
    assert "no 'Pool:' status line" in r.stdout
