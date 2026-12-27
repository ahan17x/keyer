"""tools/bench_record.py and tools/bench_status.py, without the board: a
recording's VCD keeps every level change; the summary and BENCH 8.9's rows
come from the ledger; the marathon's section keeps the prediction beside
each result; the status screen fits the display's font and width.

SPDX-License-Identifier: Apache-2.0
"""

import gzip
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ad3_capture as ad3  # noqa: E402
import bench_record as br  # noqa: E402
import bench_status as bs  # noqa: E402

CSV = """#Digilent WaveForms Logic Analyzer Acquisition
#Sample rate: 1e+06Hz

Time (s),DIO  1,DIO  0
-0.000002,0,1
-0.000001,0,1
0,1,1
0.000001,1,0
0.000002,1,0
0.000003,0,0
"""


def test_a_recording_becomes_a_vcd_with_every_change(tmp_path):
    src = tmp_path / "x.csv"
    src.write_text(CSV)
    dst = br.csv_to_vcd_gz(str(src))
    plain = tmp_path / "x.vcd"
    plain.write_bytes(gzip.open(dst).read())
    t_end, sigs = ad3.read_vcd(str(plain))
    # times start at 0 (a VCD has no negative time); the CSV's start is in a comment
    assert sigs["dio1"] == [(0, 0), (2000, 1), (5000, 0)]
    assert sigs["dio0"] == [(0, 1), (3000, 0)]
    assert t_end == 5000
    assert b"time 0 here is -2000 ns" in gzip.open(dst).read()


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(br, "ROOT", str(tmp_path))
    monkeypatch.setattr(br, "LOGS", str(tmp_path / "captures" / "bench_1225"))
    monkeypatch.setattr(br, "LEDGER", str(tmp_path / "captures" / "bench_1225" / "results.jsonl"))
    monkeypatch.setattr(br, "PAGE", str(tmp_path / "docs" / "bench_1225.md"))
    monkeypatch.setattr(br, "BENCH", str(tmp_path / "docs" / "BENCH.md"))
    monkeypatch.setattr(br, "MARATHON_RESULTS", str(tmp_path / "none.jsonl"))
    os.makedirs(tmp_path / "docs")
    (tmp_path / "docs" / "BENCH.md").write_text(
        "### 8.9 Results\n\n| Run | Date | BUILD | Result | Filmed |\n|---|---|---|---|---|\n| 8.2 | | | | |\n\n### 8.10 Next\n")


def test_the_summary_and_8_9_come_from_the_ledger(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    es = [dict(run="8.2", take="film", video="video 1", start="2026-12-25 16:01:02", result="pass", why="",
               notes=["last step shown: 1471 kHz"], log="captures/bench_1225/8_2_x_film.log"),
          dict(run="8.3", take="film", video="video 1", start="2026-12-25 16:05:00", result="fail",
               why="bench_rates stopped", notes=[], log="captures/bench_1225/8_3_x_film.log")]
    for e in es:
        br.add(e)
    text = open(br.page()).read()
    assert "| 12-25 16:01 | 8.2" in text and "**pass**" in text and "**fail**: bench_rates stopped" in text
    assert "(../captures/bench_1225/8_3_x_film.log)" in text
    br.add_89(es)
    bench = open(br.BENCH).read()
    table = bench[bench.index("### 8.9"):bench.index("### 8.10")]
    assert table.count("\n| 8.") == 3 and "fail; bench_rates stopped" in table
    assert "| yes |" in table and table.rstrip().endswith("| yes |")


def test_a_run_on_another_bitstream_and_a_later_note_are_in_both(tmp_path, monkeypatch):
    """A row names its own build when it was not keyer.fs (8.12 on the USB
    build, 8.13 on the 60 MHz one), and a note added after the run is in
    the page and in 8.9, marked as added afterwards."""
    _setup(tmp_path, monkeypatch)
    e = dict(run="8.12", take="", video="", start="2026-12-27 00:51:02", result="fail", why="see the lines above",
             notes=[], log="captures/bench_1225/8_12_x.log", build="328f8e0 N=3 USB=1",
             annotation="the harness's limit, not the bus")
    br.add(e)
    text = open(br.page()).read()
    assert "| 12-27 00:51 | 8.12" in text and "(build 328f8e0 N=3 USB=1)" in text
    assert "(note added after the run: the harness's limit, not the bus)" in text
    assert "8.12" not in text[text.index("## Not run"):text.index("## Not run") + 600]
    br.add_89([e])
    bench = open(br.BENCH).read()
    row = [ln for ln in bench.splitlines() if ln.startswith("| 8.12")][-1]
    assert "| 328f8e0 N=3 USB=1 |" in row and "note added after the run: the harness's limit, not the bus" in row


def test_the_marathon_section_keeps_the_prediction(tmp_path, monkeypatch):
    plan = {"rows": [{"id": "a", "mode": "record", "prediction": "pass"},
                     {"id": "b", "mode": "buffered", "prediction": "pass"},
                     {"id": "c", "mode": "skip", "prediction": None}]}
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    (tmp_path / "res.jsonl").write_text(json.dumps({"id": "a", "result": "pass"}) + "\n" +
                                        json.dumps({"id": "b", "result": "fail", "why": "no trigger"}) + "\n")
    doc = tmp_path / "m.md"
    doc.write_text("## 4. The prediction\n\nfixed\n\n## 5. Results\n\nNone yet.\n")
    monkeypatch.setattr(br, "MARATHON_PLAN", str(tmp_path / "plan.json"))
    monkeypatch.setattr(br, "MARATHON_RESULTS", str(tmp_path / "res.jsonl"))
    monkeypatch.setattr(br, "MARATHON_DOC", str(doc))
    c = br.marathon_counts()
    assert (c["listed"], c["done"], c["pass"], c["fail"], c["as_predicted"]) == (2, 2, 1, 1, 1)
    assert br.marathon_section()
    text = doc.read_text()
    assert text.startswith("## 4. The prediction\n\nfixed\n\n## 5. Results")
    assert "| `b` | pass | **fail** |" in text and "None yet" not in text


def test_the_status_screen_fits_the_display():
    s = bs.screen(["video 1   3 of 9", "fault: lin_x", "a" * 30])
    assert len(s) == 8 and all(len(t) <= bs.WIDTH for t in s)
    assert "FAULT: LIN X" in s and all(set(t) <= bs.FONT for t in s)


# ---- the filmed runs judged again: what the top of the page says ----

def _rj(run, start, orig, now):
    stamp = start.replace("-", "").replace(":", "").replace(" ", "_")
    return dict(run=run, start=start, original=orig, rejudged=now, detail="", date="2026-12-26 15:00:00",
                log="captures/bench_1225/%s_%s_film.log" % (run, stamp))


def test_the_top_says_no_filmed_result_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(br, "LOGS", str(tmp_path))
    rj = [_rj("lines", "2026-12-25 18:15:04", "pass", "pass"), _rj("ready", "2026-12-25 18:14:59", "pass", "not judged again")]
    top = br.rejudge_top(rj)[0]
    assert "no filmed result changes" in top and "the 1 filmed runs" in top


def test_the_top_names_a_filmed_run_that_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(br, "LOGS", str(tmp_path))
    rj = [_rj("8.8", "2026-12-25 18:23:19", "pass", "fail"), _rj("lines", "2026-12-25 18:15:04", "pass", "pass")]
    top = br.rejudge_top(rj)[0]
    assert "1 filmed results change" in top and "8.8 of 12-25 18:23 (was pass, now fail)" in top


def test_the_top_names_a_row_that_reads_differently_inside_a_sweep(tmp_path, monkeypatch):
    monkeypatch.setattr(br, "LOGS", str(tmp_path))
    r = _rj("sweep", "2026-12-25 21:49:22", "fail", "fail")
    rows = [dict(id="aud", original="fail", result="pass"), dict(id="dsi", original="fail", result="fail"),
            dict(id="midi", original="fail", result="no recording")]
    with open(tmp_path / "rejudge_sweep_20261225_214922_film.jsonl", "w") as f:
        f.write("".join(json.dumps(x) + "\n" for x in rows))
    out = br.rejudge_top([r])
    assert "no filmed run's result changes; 1 row inside a sweep reads differently" in out[0]
    assert "`aud` in the sweep of 12-25 21:49 was a fail on film and is a pass now" in out[0]
    assert "No row that passed on film fails now." in out[0]
    assert any("FB-053" in x for x in out)                   # why, for this row
    rows[1] = dict(id="dsi", original="pass", result="fail")
    with open(tmp_path / "rejudge_sweep_20261225_214922_film.jsonl", "w") as f:
        f.write("".join(json.dumps(x) + "\n" for x in rows))
    out = br.rejudge_top([r])
    assert "1 row that passed on film fails now." in out[0] and "`dsi`" in out[0]
