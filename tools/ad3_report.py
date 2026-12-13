"""Report on a capture of the melody demo: the MIDI bytes and the buzzer
tones, decoded from the pins and compared with the plan tools/melody.py
made, and the MIDI turned back into a Standard MIDI File.

    python3 tools/ad3_report.py CAPTURE.vcd --plan plan.json [--mid out.mid]
        [--midi 0] [--buzzer 1] [--json report.json]

CAPTURE is a VCD from tools/ad3_capture.py or a WaveForms Logic CSV
export (tools/ad3_capture.py reads both). Default channels as wired in
docs/BENCH.md: MIDI on DIO 0, the buzzer on DIO 1.

The capture has no common time origin with the chip, so the plan's times
are aligned on the first MIDI start bit; every other onset is compared
after that. MIDI: 8N1 at 31,250 baud (FACTS M10); Note-On 9n kk vv (vv 0
counts as a Note-Off), Note-Off 8n kk vv. A tone is a run of buzzer edges
whose spacing stays within `tol` of its first half-period; the frequency
is from the first to the last edge (half-periods counted), its error in
cents is 1200 log2(f / f_target).

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ad3_capture as ad3  # noqa: E402
import tapmelody  # noqa: E402

BAUD = 31250


def midi_messages(edges, t_end, baud=BAUD):
    """[(t_ns of the status byte's start bit, [status, d1, d2])] for Note-On
    and Note-Off; other bytes and framing errors are listed apart."""
    msgs, other, errors = [], [], []
    cur, t_cur = None, None
    for t, b, ok in ad3.uart_decode(edges, t_end, baud):
        if not ok:
            errors.append((t, b))
            continue
        if b & 0x80:
            if cur:
                other.append((t_cur, cur))
            cur, t_cur = ([b], t) if b & 0xE0 == 0x80 else (None, None)
            if cur is None:
                other.append((t, [b]))
        elif cur is not None:
            cur.append(b)
            if len(cur) == 3:
                msgs.append((t_cur, cur))
                cur = None
        else:
            other.append((t, [b]))
    return msgs, other, errors


def midi_notes(msgs):
    """Pair Note-On with the next Note-Off of the same key: tapmelody Notes,
    onsets from the first message."""
    if not msgs:
        return []
    t0 = msgs[0][0]
    open_, notes = {}, []
    for t, (st, key, vel) in msgs:
        on = st & 0xF0 == 0x90 and vel > 0
        if on:
            open_[key] = (t, vel)
        elif key in open_:
            ts, v = open_.pop(key)
            notes.append(tapmelody.Note(round((ts - t0) / 1e9, 6), round((t - ts) / 1e9, 6), key, v))
    return sorted(notes)


def tones(edges, tol_ns):
    """Runs of edges with a steady spacing: [(t_first_ns, t_last_ns, edge count)]."""
    ev = [t for t, _ in edges[1:]]          # edges[0] is the level at the start
    out, i = [], 0
    while i + 1 < len(ev):
        h = ev[i + 1] - ev[i]
        j = i + 1
        while j + 1 < len(ev) and abs((ev[j + 1] - ev[j]) - h) <= tol_ns:
            j += 1
        out.append((ev[i], ev[j], j - i + 1))
        i = j + 1
    return out


def cents(f, ref):
    return 1200 * math.log2(f / ref)


def analyse(sigs, t_end, plan, midi_ch="0", buz_ch="1", sample_ns=None):
    """The comparison, as a dict. sample_ns: the capture's sample period
    (the tolerance for an edge's position); taken from the edges (the GCD
    of their times) if None."""
    clk_ns = 1e9 / plan["clock_hz"]
    m_edges = ad3.signal(sigs, midi_ch)
    b_edges = ad3.signal(sigs, buz_ch)
    if sample_ns is None:       # the sample grid: the GCD of the edge times
        g = 0
        for t, _ in m_edges[1:] + b_edges[1:]:
            g = math.gcd(g, int(round(t)))
        sample_ns = max(g, clk_ns)
    msgs, other, errors = midi_messages(m_edges, t_end)
    rep = {"sample_ns": sample_ns, "midi_framing_errors": len(errors),
           "midi_other": other, "messages": len(msgs)}
    want = plan["midi"]
    if not msgs:
        rep["ok"] = False
        return rep
    origin = msgs[0][0] - want[0]["cycle"] * clk_ns
    rep["origin_ns"] = origin
    rows = []
    for (t, b), w in zip(msgs, want):
        rows.append({"bytes": b, "want": w["bytes"],
                     "error_ns": t - (origin + w["cycle"] * clk_ns)})
    rep["midi"] = rows
    rep["midi_bytes_ok"] = len(msgs) == len(want) and all(r["bytes"] == r["want"] for r in rows)
    rep["midi_max_error_ns"] = max(abs(r["error_ns"]) for r in rows)

    tone_rows = []
    runs = tones(b_edges, tol_ns=2 * sample_ns + clk_ns)
    for (t1, t2, n), w in zip(runs, plan["tones"]):
        f = (n - 1) / (2.0 * (t2 - t1) / 1e9) if n > 1 else 0.0
        tone_rows.append({"onset_error_ns": t1 - (origin + w["first_edge"] * clk_ns),
                          "edges": n, "want_edges": w["half_periods"],
                          "hz": f, "plan_hz": w["hz"], "target_hz": w["target_hz"],
                          "cents_vs_note": cents(f, w["target_hz"]) if f else None,
                          "cents_vs_plan": cents(f, w["hz"]) if f else None})
    rep["tones"] = tone_rows
    rep["tone_count_ok"] = len(runs) == len(plan["tones"])
    if tone_rows:
        rep["tone_max_onset_error_ns"] = max(abs(r["onset_error_ns"]) for r in tone_rows)
        rep["tone_max_cents_vs_note"] = max(abs(r["cents_vs_note"] or 0) for r in tone_rows)
    rep["notes_from_midi"] = [list(n) for n in midi_notes(msgs)]
    rep["ok"] = (rep["midi_bytes_ok"] and rep["tone_count_ok"] and not errors
                 and all(r["edges"] == r["want_edges"] for r in tone_rows))
    return rep


def text(rep):
    if "midi" not in rep:
        return "no MIDI decoded: check the channel (--midi) and the wiring"
    lines = ["sample period %.0f ns" % rep["sample_ns"],
             "MIDI: %d messages, bytes %s, start bits within %.1f us of the plan, %d framing errors"
             % (rep["messages"], "as planned" if rep["midi_bytes_ok"] else "DIFFERENT",
                rep["midi_max_error_ns"] / 1e3, rep["midi_framing_errors"])]
    if rep["tones"]:
        lines.append("buzzer: %d tones%s, onsets within %.1f us, pitch within %.3f cent of the notes"
                     % (len(rep["tones"]), "" if rep["tone_count_ok"] else " (the plan has a different count)",
                        rep["tone_max_onset_error_ns"] / 1e3, rep["tone_max_cents_vs_note"]))
        for i, r in enumerate(rep["tones"]):
            lines.append("  %2d  %9.3f Hz  %+7.3f cent  onset %+8.1f us  %d edges%s"
                         % (i, r["hz"], r["cents_vs_note"] or 0, r["onset_error_ns"] / 1e3, r["edges"],
                            "" if r["edges"] == r["want_edges"] else " (plan %d)" % r["want_edges"]))
    lines.append("result: %s" % ("as planned" if rep["ok"] else "DIFFERENT from the plan"))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("capture")
    ap.add_argument("--plan", required=True)
    ap.add_argument("--midi", default="0", help="MIDI channel (DIO number or VCD name)")
    ap.add_argument("--buzzer", default="1")
    ap.add_argument("--mid", help="write the decoded MIDI as a .mid file")
    ap.add_argument("--json", help="write the report as JSON")
    a = ap.parse_args(argv)
    with open(a.plan) as f:
        plan = json.load(f)
    t_end, sigs = ad3.read_capture(a.capture)
    rep = analyse(sigs, t_end, plan, a.midi, a.buzzer)
    print(text(rep))
    if a.mid and rep.get("notes_from_midi"):
        tapmelody.write_midi(a.mid, [tapmelody.Note(*n) for n in rep["notes_from_midi"]])
        print("wrote %s (%d notes)" % (a.mid, len(rep["notes_from_midi"])))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(rep, f, indent=1)
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
