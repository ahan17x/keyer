"""Fast tests of tools/keyerlearn.py on small hand-made recordings.

No rig run and no catalogue protocol: the recordings are made here by a
few lines of Python that draw a waveform for a message (an asynchronous
byte format with a start bit, optional parity and a stop bit; a pulse-width
format; a frame with a CRC), in the JSON shape the rig writes (LEARN.md
section 5). Every test runs in a few seconds.
"""
import ast
import json
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerlearn as kl  # noqa: E402


# ----------------------------------------------------------------- made-up speakers

def nrz_frame(msg, t0=600, unit=520, parity=None):
    """Pad 18 (an output, low before the start): high at cycle 6, then per
    byte a low start bit, 8 bits LSB first, an optional parity bit, a high
    stop bit and one more idle bit."""
    ev = [(6, 1)]
    t = t0
    for b in msg:
        bits = [0] + [(b >> i) & 1 for i in range(8)]
        if parity is not None:
            bits.append((bin(b).count("1") + parity) & 1)
        bits += [1, 1]
        for v in bits:
            ev.append((t, v))
            t += unit
    return ev


def pulse_width_frame(msg, t0=900, slot=1000, short=200, long=700):
    """Pad 4 (open drain, high before the start): per bit, MSB first, the
    line is low for `short` (0) or `long` (1) cycles of a slot."""
    ev = []
    t = t0
    for b in msg:
        for i in range(7, -1, -1):
            w = long if (b >> i) & 1 else short
            ev += [(t, 0), (t + w, 1)]
            t += slot
    return ev


def crc8(data, poly=0x07):
    r = 0
    for b in data:
        r ^= b
        for _ in range(8):
            r = ((r << 1) ^ poly) & 0xFF if r & 0x80 else (r << 1) & 0xFF
    return r


def crc_frame(msg, t0=800, unit=400):
    """Pad 18: a high start bit, the bytes MSB first, CRC-8 (x^8+x^2+x+1)
    MSB first, then low."""
    bits = [1]
    for b in list(msg) + [crc8(msg)]:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    bits.append(0)
    return [(t0 + i * unit, v) for i, v in enumerate(bits)]


def edges_of(ev, init):
    """Drops writes that change nothing; puts the level before the start first."""
    out = [[-300, init]]
    level = init
    for t, v in ev:
        if v != level:
            out.append([t, v])
            level = v
    return out


def recordings(frame, nbytes, pad, init, seed=1, nrand=16, extra=None, flips=True):
    rnd = random.Random(seed)
    base = [rnd.randrange(256) for _ in range(nbytes)]
    msgs = [base]
    if flips:
        for j in range(8 * nbytes):
            m = list(base)
            m[j >> 3] ^= 1 << (j & 7)
            msgs.append(m)
    msgs += [[rnd.randrange(256) for _ in range(nbytes)] for _ in range(nrand)]
    recs = []
    for m in msgs:
        e = edges_of(frame(m), init)
        recs.append({"messages": [m], "end": e[-1][0], "windows": [], "edges": [e]})
    d = {"format": 1, "case": 0, "clock_hz": 60000000, "pullups_on_uio": True,
         "listener": {"entries": 511, "delta_bits": 12, "max_windows": 8},
         "channels": [{"pad": pad}], "message_bytes": nbytes, "recordings": recs}
    d.update(extra or {})
    return d


def learn(tmp_path, d, name="rec"):
    p = tmp_path / (name + ".json")
    p.write_text(json.dumps(d))
    out = tmp_path / (name + "_out")
    kl.T_START = kl.time.time()
    res = kl.run(str(p), str(out))
    return res, out


def replay(out, pad, msg, ncycles):
    """The learned program on the simulator: the changes of the pad."""
    words, _ = kl.assemble((out / "program.s").read_text())
    got, _, _ = kl.simulate(words, list(msg), ncycles, [pad])
    return [tuple(x) for x in got[0]]


def same(got, ev, init, tol=2):
    want = [tuple(x) for x in edges_of(ev, init)[1:]]
    return len(got) == len(want) and all(g[1] == w[1] and abs(g[0] - w[0]) <= tol for g, w in zip(got, want))


# ----------------------------------------------------------------- the parts

def test_fitter_constant_bit_affine():
    rnd = random.Random(3)
    msgs = [[rnd.randrange(256), rnd.randrange(256)] for _ in range(40)]
    fit = kl.Fitter(msgs)

    def col(fn):
        y = 0
        for r, m in enumerate(msgs):
            if fn(m):
                y |= 1 << r
        return y

    assert fit.fit(0) == ("C", 0)
    assert fit.fit(fit.ALL) == ("C", 1)
    assert fit.fit(col(lambda m: (m[1] >> 3) & 1)) == ("B", 11, 0)
    assert fit.fit(col(lambda m: not (m[0] >> 7) & 1)) == ("B", 7, 1)
    d = fit.fit(col(lambda m: bin(m[0]).count("1") & 1))
    assert d[0] == "A" and d[1] == 0xFF and d[2] == 0
    assert fit.value(d, [0x07, 0x55]) == 1
    assert fit.fit(col(lambda m: m[0] > m[1]))[0] == "U"


def test_compare_reports_first_difference():
    a = [[(10, 1), (20, 0)]]
    assert kl.compare(a, [[(11, 1), (20, 0)]], 100, tol=2)[0] is None
    assert kl.compare(a, [[(15, 1), (20, 0)]], 100, tol=2)[0][0] == "time"
    assert kl.compare(a, [[(10, 1)]], 100, tol=2)[0][0] == "extra"
    assert kl.compare(a, [[(10, 1), (20, 0), (30, 1)]], 100, tol=2)[0][0] == "missing"


def test_crc_run_matches_a_table_crc():
    msg = [0x31, 0xC4, 0x5A]
    bits = [(b >> i) & 1 for b in msg for i in range(7, -1, -1)]
    # the register is kept bit-reversed and shifts right: taps are the reversed polynomial
    R = kl.crc_run(bits, 0, len(bits), {}, 0xE0, 8)
    assert sum(R[t] << (7 - t) for t in range(8)) == crc8(msg)


# ----------------------------------------------------------------- whole runs on made-up recordings

def test_learns_start_stop_bytes(tmp_path):
    d = recordings(nrz_frame, 3, 18, 0)
    res, out = learn(tmp_path, d)
    assert res["status"] == "learned", res
    text = (out / "description.md").read_text()
    assert "LSB first" in text
    assert len(kl.assemble((out / "program.s").read_text())[0]) <= 256
    msg = [0xA5, 0x00, 0xFF]                      # not a training message
    ev = nrz_frame(msg)
    assert same(replay(out, 18, msg, ev[-1][0] + 50), ev, 0)


def test_learns_parity(tmp_path):
    d = recordings(lambda m: nrz_frame(m, parity=1), 2, 18, 0, seed=5)
    res, out = learn(tmp_path, d)
    assert res["status"] == "learned", res
    assert "parity" in (out / "description.md").read_text()
    msg = [0x13, 0xFE]
    ev = nrz_frame(msg, parity=1)
    assert same(replay(out, 18, msg, ev[-1][0] + 50), ev, 0)


def test_learns_pulse_width_on_open_drain(tmp_path):
    d = recordings(pulse_width_frame, 2, 4, 1, seed=7)
    res, out = learn(tmp_path, d)
    assert res["status"] == "learned", res
    assert "MSB first" in (out / "description.md").read_text()
    msg = [0x3C, 0x81]
    ev = pulse_width_frame(msg)
    assert same(replay(out, 4, msg, ev[-1][0] + 50), ev, 1)


def test_learns_crc8(tmp_path):
    d = recordings(crc_frame, 2, 18, 0, seed=9)
    res, out = learn(tmp_path, d)
    assert res["status"] == "learned", res
    assert "CRC of 8 bits" in (out / "description.md").read_text()
    msg = [0xDE, 0x42]
    ev = crc_frame(msg)
    assert same(replay(out, 18, msg, ev[-1][0] + 50), ev, 0)


def test_shuffled_labels_are_declined_quickly(tmp_path):
    d = recordings(nrz_frame, 3, 18, 0)
    recs = d["recordings"]
    msgs = [r["messages"] for r in recs]
    for i, r in enumerate(recs):                 # every recording carries another one's message
        r["messages"] = msgs[(i + 7) % len(recs)]
    t0 = kl.time.time()
    res, out = learn(tmp_path, d, "shuf")
    assert res["status"] == "declined", res
    assert not (out / "program.s").exists()
    assert kl.time.time() - t0 < 60


def test_trigger_origin_sets_idle_levels(tmp_path):
    def frame(m):                                 # idles high; cycle 0 is the first change
        ev = nrz_frame(m, t0=0, unit=521)[1:]
        return ev

    d = recordings(frame, 2, 18, 1, seed=11, extra={"origin": "trigger"})
    res, out = learn(tmp_path, d, "trig")
    assert res["status"] in ("learned", "declined")
    if res["status"] == "learned":
        msg = [0x5A, 0x0F]
        got = replay(out, 18, msg, 60000)
        assert got[0][1] == 1 and got[0][0] < 100          # the idle level comes first, at once
        first = got[1][0]
        want = edges_of(frame(msg), 1)[1:]
        assert len(got) - 1 == len(want)
        assert all(g[1] == w[1] and abs(g[0] - first - w[0]) <= 6 for g, w in zip(got[1:], want))


def test_empty_file_and_garbage_decline_without_crashing(tmp_path):
    d = recordings(nrz_frame, 2, 18, 0)
    d["recordings"] = []
    res, _ = learn(tmp_path, d, "empty")
    assert res["status"] == "declined" and "no recording" in res["reason"]
    p = tmp_path / "bad.json"
    p.write_text("{not json")
    res = kl.run(str(p), str(tmp_path / "bad_out"))
    assert res["status"] == "declined"
    assert json.loads((tmp_path / "bad_out" / "result.json").read_text())["status"] == "declined"


def test_time_budget_is_a_decline(tmp_path):
    d = recordings(nrz_frame, 2, 18, 0)
    p = tmp_path / "rec.json"
    p.write_text(json.dumps(d))
    kl.T_START = kl.time.time() - kl.BUDGET_S - 5          # as if the budget were already spent
    try:
        res = kl.run(str(p), str(tmp_path / "late"))
    finally:
        kl.T_START = kl.time.time()
    assert res["status"] == "declined" and "time budget" in res["reason"]


# ----------------------------------------------------------------- hygiene: what the file imports and opens

def test_imports_and_paths():
    src = open(os.path.join(HERE, "keyerlearn.py")).read()
    tree = ast.parse(src)
    allowed = {"json", "os", "sys", "time", "traceback", "keyerasm", "keyer_isa", "keyersim"}
    opens = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                assert a.name.split(".")[0] in allowed, a.name
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] in allowed, node.module
        elif isinstance(node, ast.Call) and getattr(node.func, "id", None) == "open":
            opens += 1
            arg = node.args[0]
            # only the recordings path and files joined under the output directory
            ok = (isinstance(arg, ast.Name) and arg.id == "path") or (
                isinstance(arg, ast.Call) and getattr(arg.func, "attr", "") == "join"
                and getattr(arg.args[0], "id", "") == "outdir")
            assert ok, ast.dump(arg)
        elif isinstance(node, ast.Attribute):
            assert node.attr not in ("system", "popen", "urlopen", "listdir", "walk", "remove"), node.attr
    assert opens >= 2
    for word in ("socket", "urllib", "subprocess", "requests", "glob"):
        assert word not in src


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
