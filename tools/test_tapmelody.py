"""Tests of tools/tapmelody.py. Headless: no display, no audio, no librosa.

Every note sequence here is made up (arbitrary numbers), not a tune.
"""

import math
import os
import sys
import wave

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import tapmelody as tm  # noqa: E402
from tapmelody import Note  # noqa: E402


def us(t):
    return round(t * 1_000_000)


def as_us(notes):
    return [(us(n.onset), us(n.duration), n.note, n.velocity) for n in notes]


# ------------------------------------------------------------ keyboard

def test_key_map_is_two_chromatic_rows():
    m = tm.key_offsets()
    assert len(m) == 34
    assert [m[c] for c in tm.LOWER_ROW] == list(range(17))
    assert [m[c] for c in tm.UPPER_ROW] == list(range(12, 29))
    assert tm.keysym_char("comma") == "," and tm.keysym_char("Z") == "z"
    assert tm.keysym_char("Left") is None


# ------------------------------------------------- notes_from_events

def test_plain_notes_start_at_the_first_key_down():
    ev = [(12.5, 61, True), (12.9, 61, False), (13.25, 55, True),
          (13.3, 55, False)]
    assert as_us(tm.notes_from_events(ev)) == [
        (0, 400_000, 61, 100), (750_000, 50_000, 55, 100)]


def test_macos_style_repeat_presses_are_ignored():
    ev = [(1.0, 64, True)] + [(1.5 + 0.033 * k, 64, True) for k in range(10)]
    ev += [(2.2, 64, False)]
    assert as_us(tm.notes_from_events(ev)) == [(0, 1_200_000, 64, 100)]


@pytest.mark.parametrize("gap", [0.0, 0.0004, 0.029])
def test_x11_style_release_press_pairs_are_ignored(gap):
    ev = [(0.0, 50, True)]
    for k in range(8):
        t = 0.6 + 0.04 * k
        ev += [(t, 50, False), (t + gap, 50, True)]
    ev += [(1.7, 50, False)]
    assert as_us(tm.notes_from_events(ev)) == [(0, 1_700_000, 50, 100)]


def test_a_real_restrike_is_two_notes():
    ev = [(0.0, 50, True), (0.3, 50, False), (0.37, 50, True),
          (0.5, 50, False)]
    assert as_us(tm.notes_from_events(ev)) == [
        (0, 300_000, 50, 100), (370_000, 130_000, 50, 100)]


def test_legato_ends_the_held_note_at_the_new_key_down():
    ev = [(0.0, 66, True), (0.41, 59, True), (0.5, 66, False),
          (0.93, 59, False)]
    assert as_us(tm.notes_from_events(ev)) == [
        (0, 410_000, 66, 100), (410_000, 520_000, 59, 100)]


def test_repeats_of_a_key_held_under_a_legato_note_are_ignored():
    # 66 is still held while 59 sounds; both repeat styles for 66
    ev = [(0.0, 66, True), (0.2, 59, True), (0.25, 66, True),
          (0.3, 66, False), (0.3, 66, True), (0.6, 59, False),
          (0.7, 66, False)]
    assert as_us(tm.notes_from_events(ev)) == [
        (0, 200_000, 66, 100), (200_000, 400_000, 59, 100)]


def test_open_note_closes_at_end_time_and_velocity_is_given():
    ev = [(3.0, 70, True)]
    assert as_us(tm.notes_from_events(ev, end_time=3.25, velocity=77)) == [
        (0, 250_000, 70, 77)]


def test_two_keys_of_one_pitch_stay_apart():
    # the recorder's keys are (keysym, note): ',' and 'q' are both base + 12
    ev = [(0.0, (",", 72), True), (0.1, ("q", 72), True),
          (0.15, (",", 72), False), (0.3, ("q", 72), False)]
    assert as_us(tm.notes_from_events(ev)) == [
        (0, 100_000, 72, 100), (100_000, 200_000, 72, 100)]


def test_no_events_no_notes():
    assert tm.notes_from_events([]) == []
    assert tm.notes_from_events([(0.0, 60, False)]) == []


# ----------------------------------------------------------- note list

SEQ = [Note(0.0, 0.3, 57, 100), Note(0.3, 0.0423, 71, 90),
       Note(1.1, 0.5, 64, 100)]


def test_notelist_format_and_round_trip(tmp_path):
    p = tmp_path / "a.txt"
    tm.write_notelist(str(p), SEQ)
    assert p.read_text() == (
        "# keyer note list v1\n"
        "# onset_s duration_s midi_note velocity\n"
        "0.000000 0.300000 57 100\n"
        "0.300000 0.042300 71 90\n"
        "1.100000 0.500000 64 100\n")
    assert as_us(tm.read_notelist(str(p))) == as_us(SEQ)


def test_notelist_rejects_overlap_bad_header_and_range(tmp_path):
    with pytest.raises(ValueError, match="overlaps"):
        tm.write_notelist(str(tmp_path / "x.txt"),
                          [Note(0.0, 0.5, 60), Note(0.499999, 0.1, 61)])
    with pytest.raises(ValueError, match="0..127"):
        tm.write_notelist(str(tmp_path / "x.txt"), [Note(0.0, 0.5, 128)])
    p = tmp_path / "y.txt"
    p.write_text("0.0 0.1 60 100\n")
    with pytest.raises(ValueError, match="first line"):
        tm.read_notelist(str(p))


# ---------------------------------------------------------------- MIDI

def test_vlq_matches_the_specs_examples():
    # S50 "Variable-length quantities" table (FACTS M21)
    table = [(0x00, "00"), (0x40, "40"), (0x7F, "7F"), (0x80, "81 00"),
             (0x2000, "C0 00"), (0x3FFF, "FF 7F"), (0x4000, "81 80 00"),
             (0x100000, "C0 80 00"), (0x1FFFFF, "FF FF 7F"),
             (0x200000, "81 80 80 00"), (0x8000000, "C0 80 80 00"),
             (0xFFFFFFF, "FF FF FF 7F")]
    for n, h in table:
        assert tm.vlq(n) == bytes.fromhex(h)
        assert tm._read_vlq(bytes.fromhex(h), 0) == (n, len(h.split()))


# Derived by hand from the spec (FACTS M20 to M24) and checked by a separate
# computation (Fraction tick times, a bit-string VLQ) before it was written
# here. Ticks: 0.3 s * 960 = 288; 0.3423 s * 960 = 328.608 -> 329;
# 1.1 s -> 1056; 1.6 s -> 1536. Deltas 0, 288, 0, 41, 727, 480, 0.
EXPECTED_TRACK = bytes.fromhex(
    "00 FF 51 03 07 A1 20"   # tempo 500000 us per quarter
    "00 90 39 64"            # on 57 vel 100
    "82 20 80 39 40"         # +288 off 57
    "00 90 47 5A"            # on 71 vel 90
    "29 80 47 40"            # +41 off 71
    "85 57 90 40 64"         # +727 on 64
    "83 60 80 40 40"         # +480 off 64
    "00 FF 2F 00")           # end of track
EXPECTED_FILE = (b"MThd" + bytes.fromhex("00000006 0000 0001 01E0")
                 + b"MTrk" + bytes.fromhex("00000026") + EXPECTED_TRACK)


def test_midi_bytes_match_a_hand_built_file():
    assert len(EXPECTED_TRACK) == 0x26
    assert tm.midi_bytes(SEQ) == EXPECTED_FILE


def test_midi_round_trip_exact_ticks(tmp_path):
    p = tmp_path / "a.mid"
    tm.write_midi(str(p), SEQ)
    parsed = tm.parse_midi(p.read_bytes())
    assert parsed["format"] == 0 and parsed["division"] == 480
    assert parsed["tempos"] == [(0, 500_000)]
    assert [(m.on_tick, m.off_tick, m.note, m.velocity)
            for m in parsed["notes"]] == [
        (0, 288, 57, 100), (288, 329, 71, 90), (1056, 1536, 64, 100)]
    back = tm.read_midi(str(p))
    for a, b in zip(SEQ, back):  # within half a tick (1/1920 s)
        assert abs(a.onset - b.onset) <= 1 / 1920
        assert abs(a.onset + a.duration - b.onset - b.duration) <= 1 / 1920
    # .mid -> .txt -> .mid gives the same ticks, byte for byte
    t = tmp_path / "b.txt"
    tm.write_notelist(str(t), back)
    assert tm.midi_bytes(tm.read_notelist(str(t))) == EXPECTED_FILE


def test_midi_rounding_bound_on_arbitrary_times():
    import random
    rng = random.Random(7)
    t, notes = 0.0, []
    for _ in range(200):
        t += rng.uniform(0.0, 0.05)
        d = rng.uniform(0.002, 0.4)
        notes.append(Note(round(t, 6), round(d, 6), rng.randrange(40, 90)))
        t += d
    ticks = tm.parse_midi(tm.midi_bytes(notes))["notes"]
    assert len(ticks) == len(notes)
    for n, m in zip(notes, ticks):
        assert abs(m.on_tick / 960 - n.onset) <= 1 / 1920 + 1e-9
        assert abs(m.off_tick / 960 - n.onset - n.duration) <= 1 / 1920 + 1e-9
    for a, b in zip(ticks, ticks[1:]):
        assert a.off_tick <= b.on_tick


def test_reader_parses_the_specs_format_0_example():
    # S50's example file, 96 ticks per quarter, with running status and
    # program changes (FACTS M22)
    data = (b"MThd" + bytes.fromhex("00000006 0000 0001 0060") + b"MTrk"
            + bytes.fromhex(
                "0000003B 00FF5804 04021808 00FF5103 07A12000 C00500C1"
                "2E00C246 00923060 003C6060 91434060 904C2081 40823040"
                "003C4000 81434000 804C4000 FF2F00"))
    p = tm.parse_midi(data)
    assert p["division"] == 96 and p["tempos"] == [(0, 500_000)]
    assert [(m.on_tick, m.off_tick, m.note, m.velocity, m.channel)
            for m in p["notes"]] == [
        (0, 384, 48, 96, 2), (0, 384, 60, 96, 2), (96, 384, 67, 64, 1),
        (192, 384, 76, 32, 0)]


def test_reader_format_1_note_on_velocity_0_and_alien_chunk(tmp_path):
    tempo_trk = bytes.fromhex("00FF5103 0F4240 00FF2F00")  # 1,000,000 us
    note_trk = bytes.fromhex("00 90 3E 50  83 60 3E 00  00 41 46"
                             "81 70 41 00  00 FF 2F 00")
    data = (b"MThd" + bytes.fromhex("00000006 0001 0002 01E0")
            + b"XYZW" + bytes.fromhex("00000002 ABCD")
            + b"MTrk" + len(tempo_trk).to_bytes(4, "big") + tempo_trk
            + b"MTrk" + len(note_trk).to_bytes(4, "big") + note_trk)
    p = tmp_path / "f1.mid"
    p.write_bytes(data)
    # 480 ticks at 60 bpm = 1 s; 240 ticks = 0.5 s
    assert as_us(tm.read_midi(str(p))) == [
        (0, 1_000_000, 62, 80), (1_000_000, 500_000, 65, 70)]


# ---------------------------------------------- convert, quantize, transpose

def test_convert_keeps_timing_unless_asked(tmp_path):
    src = tmp_path / "in.txt"
    notes = [Note(0.0, 0.123457, 60), Note(0.2001, 0.33, 63),
             Note(0.61, 0.07, 58)]
    tm.write_notelist(str(src), notes)
    out = tmp_path / "out.txt"
    assert tm.main(["convert", str(src), "-o", str(out)]) == 0
    assert out.read_text() == src.read_text()
    assert tm.main(["convert", str(src), "-o", str(out),
                    "--quantize", "0.1"]) == 0
    assert as_us(tm.read_notelist(str(out))) == [
        (0, 100_000, 60, 100), (200_000, 300_000, 63, 100),
        (600_000, 100_000, 58, 100)]


def test_quantize_keeps_notes_monophonic():
    q = tm.quantize([Note(0.0, 0.01, 60), Note(0.02, 0.2, 61)], 0.05)
    # 60 snaps to [0, 0.05) (kept one grid step), 61 to [0, 0.2): the later
    # note at the same onset wins
    assert as_us(q) == [(0, 200_000, 61, 100)]


def test_transpose(tmp_path):
    src = tmp_path / "in.txt"
    tm.write_notelist(str(src), SEQ)
    out = tmp_path / "out.mid"
    assert tm.main(["convert", str(src), "-o", str(out),
                    "--transpose", "-5"]) == 0
    assert [n.note for n in tm.read_midi(str(out))] == [52, 66, 59]
    with pytest.raises(ValueError):
        tm.transpose(SEQ, 60)


def test_make_monophonic():
    m = tm.make_monophonic([Note(0.0, 1.0, 60), Note(0.5, 0.2, 62),
                            Note(0.5, 0.3, 64)])
    assert as_us(m) == [(0, 500_000, 60, 100), (500_000, 300_000, 64, 100)]


# ------------------------------------------------------ pitch and sound

def test_note_frequency_matches_the_tuning_table():
    # S51 MIDI Tuning frequency-data examples (FACTS M25)
    for n, hz in [(0, 8.1758), (1, 8.6620), (12, 16.3516), (60, 261.6256),
                  (61, 277.1827), (120, 8372.0190), (127, 12543.88)]:
        assert tm.note_freq(n) == pytest.approx(hz, rel=1e-5)
    assert tm.note_freq(69) == 440.0
    assert tm.hz_to_midi(440.0) == 69.0


def test_render_wav(tmp_path):
    p = tmp_path / "a.wav"
    tm.render_wav(str(p), [Note(0.0, 0.05, 69), Note(0.05, 0.05, 72)],
                  rate=8000)
    with wave.open(str(p)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == \
            (1, 2, 8000)
        assert w.getnframes() == int(0.3 * 8000 + 1)


def test_play_without_afplay_leaves_the_wav(monkeypatch, capsys):
    monkeypatch.setattr(tm.shutil, "which", lambda _name: None)
    path = tm.play_notes([Note(0.0, 0.02, 60)])
    try:
        assert os.path.getsize(path) > 44
        assert "no afplay" in capsys.readouterr().out
    finally:
        os.remove(path)


# ---------------------------------------------------------- transcriber

def hz(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def test_segmenter_on_a_synthetic_f0_track():
    nan = float("nan")
    hop = 0.01
    f0 = [hz(57.1)] * 20                    # 0.00-0.20: note 57
    f0 += [nan] * 5                         # gap
    f0 += [hz(60 + 0.45 * math.sin(k)) for k in range(30)]  # wobbly 60
    f0 += [hz(70)] * 3                      # 30 ms blip in the same run
    f0 += [hz(59.8)] * 12                   # 59.8 -> 60 again
    f0 += [None] * 4
    f0 += [hz(66)] * 2                      # isolated 20 ms: dropped
    f0 += [0.0] * 3
    f0 += [hz(63.2)] * 15                   # frame 79 on: note 63
    notes = tm.segment_f0(f0, hop, min_note_s=0.08, velocity=90)
    assert as_us(notes) == [
        (0, 200_000, 57, 90),
        (250_000, 450_000, 60, 90),
        (790_000, 150_000, 63, 90)]


def test_segmenter_splits_steps_inside_one_voiced_run():
    f0 = [hz(62)] * 10 + [hz(64.2)] * 10 + [hz(61.9)] * 10
    assert [(n.note, us(n.duration)) for n in
            tm.segment_f0(f0, 0.02, min_note_s=0.1)] == [
        (62, 200_000), (64, 200_000), (62, 200_000)]


def test_transcribe_without_librosa_names_the_pip_command(
        monkeypatch, capsys, tmp_path):
    monkeypatch.setitem(sys.modules, "librosa", None)  # import fails
    with pytest.raises(SystemExit) as e:
        tm.main(["transcribe", str(tmp_path / "x.wav"),
                 "-o", str(tmp_path / "x.txt")])
    assert e.value.code != 0
    assert "pip install librosa" in capsys.readouterr().err


# --------------------------------------------------------- edit helpers

def test_edit_helpers():
    ns = [Note(0.0, 0.2, 60), Note(0.25, 0.1, 62), Note(0.4, 0.3, 64)]
    assert tm.edit_nudge(ns, 1, 1)[1].note == 63
    assert as_us(tm.edit_merge(ns, 0))[0] == (0, 350_000, 60, 100)
    assert len(tm.edit_merge(ns, 2)) == 3
    sp = tm.edit_split(ns, 2)
    assert as_us(sp[2:]) == [(400_000, 150_000, 64, 100),
                             (550_000, 150_000, 64, 100)]
    assert [n.note for n in tm.edit_delete(ns, 0)] == [62, 64]


# ------------------------------------------------------------------ CLI

@pytest.mark.parametrize("cmd", [[], ["record"], ["convert"], ["play"],
                                 ["transcribe"], ["edit"]])
def test_help(cmd, capsys):
    with pytest.raises(SystemExit) as e:
        tm.main(cmd + ["--help"])
    assert e.value.code == 0
    assert "usage" in capsys.readouterr().out


def test_record_window_builds_when_a_display_exists():
    tk = pytest.importorskip("tkinter")
    # Tk 8.5 (the macOS system Python's, Tcl/Tk 8.5.9) never returns from
    # update() here: its event loop redraws without end and grew to 75 GB
    # (BUGS 91, 98). The repo's .venv has Tk 9.1.
    if tk.TkVersion < 8.6:
        pytest.skip("Tk %s: update() does not return on this macOS (BUGS 98); use .venv" % tk.TkVersion)
    # a process that may not open windows (no window-server access on
    # macOS) is killed by Tk with SIGTRAP, not given a TclError: try in a
    # child process first (BUGS 79)
    import subprocess
    probe = subprocess.run([sys.executable, "-c", "import tkinter; tkinter.Tk().destroy()"],
                           capture_output=True, timeout=60)
    if probe.returncode != 0:
        pytest.skip("Tk cannot open a window here (status %d)" % probe.returncode)
    # the window itself is built in a child too, with a time limit, so a Tk
    # that loops cannot hold the suite (BUGS 98)
    here = os.path.dirname(os.path.abspath(__file__))
    code = ("import sys; sys.path.insert(0, %r); import tkinter, tapmelody\n"
            "tkinter.Tk.mainloop = lambda self, n=0: (self.update(), self.destroy())\n"
            "sys.exit(tapmelody.main(['record']))" % here)
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        pytest.fail("the record window did not build within 30 s (BUGS 98)")
    assert r.returncode == 0, r.stderr.decode()[-2000:]
