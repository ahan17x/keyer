#!/usr/bin/env python3
"""The browser playground's engine (site/playground/).

The page runs this file, unchanged, in the browser through Pyodide, together
with the repository's own assembler and golden model (the files listed in
FILES, copied into site/playground/py/ by `build`, which the site's deploy
runs; they are not committed, so they cannot fall behind the repository). Nothing is rewritten in
JavaScript: the page draws what run_entry() returns and computes nothing itself.

    python3 tools/playground.py build [--learn all|none|ID,ID]
                                                 the catalogue, the copies and the learning box's recordings
                                                 (tools/playground_learn.py), into site/playground/
                                                 (build outputs, not committed; then serve site/)
    python3 tools/playground.py list
    python3 tools/playground.py run ID [--flip] [--json]

An entry is one catalogue program: its firmware, clock, symbols and host
message from its judge's rtl_case() (the case the nightly RTL run and the
bench use), the line docs/faults.md flips, and the fault matrix's recorded
outcome for that flip. The playground lists the programs that need nothing
on the other side of the wire (rtl_case has no line models), that the fault
matrix ran, and that are short enough for a browser (MAX_CYCLES).

`uart` runs as tools/quickstart.py does: tile 0 sends, tile 1 flips one bit
(the stop bit by default), tile 2 receives and reports. Every other program
runs on the fault matrix's own rig (tools/faults.py FaultRig, docs/faults.md
section 1): tile 0 the program, tile 1 fw/fault_at.s flipping one unit
interval of the line where rule 3 puts it, both copies side by side.

Decoded bytes: a UART or SPI decoder in this file, for the entries whose
DECODERS spec says how; tools/test_quickstart.py checks each one against
sigrok's decoder on the same recording. The other programs show the waveform
and the fault matrix's outcome (decoded there by the judge, with sigrok).

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import faults  # noqa: E402
import keyerasm  # noqa: E402
import proto_judge as pj  # noqa: E402
import quickstart as qs  # noqa: E402

SITE = os.path.join(REPO, "site", "playground")
CATALOGUE = os.path.join(SITE, "catalogue.json")
# What the page loads into Pyodide's file system, in the repository's layout.
FILES = ["tools/keyer_isa.py", "tools/keyerasm.py", "tools/keyersim.py", "tools/keyersim_n.py",
         "tools/keyerhost.py", "tools/keyerhost_pc.py", "tools/proto_judge.py", "tools/faults.py", "tools/quickstart.py",
         "tools/playground.py", "fw/fault_at.s",
         # the "Learn it by listening" box (tools/playground_learn.py): the learner, the rig's
         # recorder and comparison, and the 256-word tile they run on
         "tools/playground_learn.py", "tools/keyerlearn.py", "tools/learn_rig.py", "tools/learn_pool.py",
         "tools/keyersim_s0.py", "tools/legacy/keyersim_v061.py", "tools/legacy/keyersim_n_v061.py"]
MAX_CYCLES = 110_000          # about 10 s a run in a browser (Pyodide 314.0.8: some 15,000 cycles/s)
OVERHEAD = (26, 6)            # fault_at.s on the rig: its delay's and width's excess (corrected if off)

# Live decoders, by entry: checked against sigrok's on the same recording
# (tools/test_quickstart.py test_decoder_agrees_with_sigrok).
DECODERS = {
    "rgb_led_spi": dict(kind="spi", sck="sck", mosi="mosi", cs=None),
    "st7735": dict(kind="spi", sck="clk", mosi="mosi", cs="cs"),
    "mrf24j40": dict(kind="spi", sck="sck", mosi="sdi", cs="cs"),
}


class PlaygroundError(Exception):
    pass


# ---------------------------------------------------------------- decoders

def level_at(changes, c):
    lo, hi = 0, len(changes) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if changes[mid][0] <= c:
            lo = mid
        else:
            hi = mid - 1
    return changes[lo][1]


def spi_decode(sck, mosi, cs, end):
    """Mode 0, MSB first, 8 bits: MOSI sampled at each rise of SCK while CS
    (if any) is low; a word restarts when CS rises. [(cycle, byte)]."""
    out, bits, first = [], [], None
    for i in range(1, len(sck)):
        c, v = sck[i]
        if c > end:
            break
        if v != 1 or sck[i - 1][1] != 0:
            continue
        if cs is not None and level_at(cs, c) != 0:
            bits = []
            continue
        if cs is not None and bits and any(cc <= c and vv == 1 for cc, vv in cs if cc > first):
            bits = []
        if not bits:
            first = c
        bits.append(level_at(mosi, c))
        if len(bits) == 8:
            out.append((first, sum(b << (7 - k) for k, b in enumerate(bits))))
            bits = []
    return out


def decode(spec, waves, clk_hz, end):
    """Bytes of one recording by spec, from {pin name: changes}."""
    if spec is None:
        return None
    if spec["kind"] == "uart":
        div = (clk_hz + spec["baud"] // 2) // spec["baud"]
        return [b for _, b, _ in qs.uart_decode(waves[spec["pin"]], div, end)]
    if spec["kind"] == "spi":
        return [b for _, b in spi_decode(waves[spec["sck"]], waves[spec["mosi"]],
                                         waves[spec["cs"]] if spec["cs"] else None, end)]
    raise PlaygroundError("decoder %r" % spec["kind"])


# ---------------------------------------------------------------- the catalogue

def rates():
    """{decoder id: its Rate cell} from docs/PROTOCOLS.md's catalogue tables."""
    out = {}
    with open(os.path.join(REPO, "docs", "PROTOCOLS.md")) as f:
        for ln in f:
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if len(cells) >= 12 and cells[2].startswith("`") and cells[3] == "pass":
                out.setdefault(cells[2].strip("`").replace("-", "_"), cells[8])   # tier 1 (xy2-100 is xy2_100)
            elif len(cells) >= 13 and cells[2].startswith("`") and cells[4] == "pass":
                out.setdefault(cells[2].strip("`"), cells[9])            # tier 2 (Stacks on)
    out.setdefault("uart", "115200 baud 8N1")
    return out


class _PytestName(object):
    """What `pytest.<anything>` is while a judge is imported on a Python
    without pytest: any attribute and any call give this object back, and
    used as a decorator it returns the function unchanged."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self

    def __call__(self, *a, **k):
        if len(a) == 1 and not k and callable(a[0]) and not isinstance(a[0], _PytestName):
            return a[0]
        return self


# What a judge calls while its tests run. The stand-in refuses these: a
# check that reports through pytest.fail() must not pass unseen.
_PYTEST_AT_RUN_TIME = ("fail", "skip", "xfail", "raises", "warns", "exit", "importorskip", "approx")


def _no_pytest(*a, **k):
    raise PlaygroundError("pytest is not installed: a judge's own tests cannot run")


def have_pytest():
    try:
        import pytest
    except ImportError:
        return False
    return getattr(pytest, "__file__", None) is not None      # not the stand-in


class _judges_importable(object):
    """With this open, `import test_judge_X` works on a Python without
    pytest (QA F2: README promises the build with Python alone). The judges
    are pytest files; the catalogue reads only each one's rtl_case(), a
    plain function. If pytest is installed nothing is changed. If it is
    not, a stand-in module named pytest is in sys.modules until the block
    ends; it serves the decorators the judges use at import. A judge's
    tests cannot run with it: what they call at run time (pytest.fail and
    the like) raises."""

    def __enter__(self):
        self.stub = None
        try:
            import pytest  # noqa: F401
        except ImportError:
            import types
            self.stub = types.ModuleType("pytest")
            name = _PytestName()

            def stub_attr(attr):
                if attr.startswith("__"):
                    raise AttributeError(attr)
                return _no_pytest if attr in _PYTEST_AT_RUN_TIME else name
            self.stub.__getattr__ = stub_attr
            sys.modules["pytest"] = self.stub
        return self

    def __exit__(self, *exc):
        if self.stub is not None and sys.modules.get("pytest") is self.stub:
            del sys.modules["pytest"]
        return False


def build_catalogue():
    """The entries, from the judges and docs/faults.md (needs the judges,
    so it runs on the command line, not in the browser; it does not need
    pytest: _judges_importable)."""
    import glob
    import importlib
    jd = os.path.join(HERE, "judges")
    if jd not in sys.path:
        sys.path.insert(0, jd)
    tab, res, rate = faults.table(), faults.results(), rates()
    out = []
    for path in sorted(glob.glob(os.path.join(jd, "test_judge_*.py"))):
        pid = os.path.basename(path)[len("test_judge_"):-3]
        with _judges_importable():
            mod = importlib.import_module("test_judge_" + pid)
        # at the clock the fault matrix runs it at (faults.case_of): the
        # judge's RTL_CLK_HZ where it names one (max72xx: 12 MHz), else 60 MHz
        c = mod.rtl_case(getattr(mod, "RTL_CLK_HZ", pj.CLOCKS[0]))
        row = tab.get(pid)
        if c["models"] or row is None or len(row.lines) != 1:
            continue
        if res.get(pid) not in ("caught", "silent", "masked"):
            continue
        if pid != "uart" and int(c["cycles"]) > MAX_CYCLES:
            continue
        with open(pj.fw_path(c["fw"])) as f:
            src = f.read()
        out.append(dict(id=pid, title=rate.get(pid, ""), fw=c["fw"], source=src,
                        clk_hz=int(c["clk_hz"]), symbols={k: int(v) for k, v in (c.get("symbols") or {}).items()},
                        inbox=[int(b) & 0xFF for b in c["inbox"]], cycles=int(c["cycles"]),
                        max_words=int(c.get("max_words", 256)), pins={k: int(v) for k, v in c["pins"].items()},
                        line=row.lines[0], outcome=res[pid], decoder=DECODERS.get(pid)))
    return out


def load_catalogue(path=CATALOGUE):
    """The built catalogue, or (not built yet) the same made now."""
    if not os.path.exists(path):
        return json.loads(json.dumps(build_catalogue()))
    with open(path) as f:
        return json.load(f)


def entry(pid, cat=None):
    for e in cat if cat is not None else load_catalogue():
        if e["id"] == pid:
            return e
    raise PlaygroundError("no catalogue entry %r" % pid)


# ---------------------------------------------------------------- running

def pin_label(p):
    return "uio%d" % p if p < 8 else "ui%d" % (p - 8) if p < 16 else "uo%d" % (p - 16)


def waves_of(trace, pins):
    """{name: [(cycle, level)] on change} from a [(cycle, pad vector)] trace."""
    out = {}
    for name, p in pins.items():
        ch = []
        for c, v in trace:
            b = (v >> p) & 1
            if not ch or ch[-1][1] != b:
                ch.append((c, b))
        out[name] = ch
    return out


class _Case(dict):
    """A judge's case without the judge: what FaultRig reads."""


def run_rig(e, source, flip):
    """One FaultRig run of entry e (its firmware, or source in its place)."""
    # the catalogue's copy of the firmware (tests keep it equal to fw/), so
    # the browser needs no fw/ directory; the editor's text in its place
    tmp = tempfile.mkdtemp()
    path = os.path.join(tmp, e["fw"])
    with open(path, "w") as f:
        f.write(e["source"] if source is None else source)
    case = _Case(fw=path, clk_hz=e["clk_hz"], symbols=dict(e["symbols"]), inbox=list(e["inbox"]),
                 cycles=e["cycles"], max_words=e["max_words"], pins=dict(e["pins"]), models=[])
    try:
        return faults.FaultRig(case, [e["pins"][e["line"]]], flip=flip, cap=None).go()
    except (keyerasm.AsmError, ValueError) as err:
        raise PlaygroundError("assembler: %s" % err)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def first_difference(a, b, pins):
    """Where two pad traces part ([(cycle, pad vector)], an entry at each
    change, as FaultRig records them): None if they are equal, else
    {"cycle", "signal"}: the first cycle in which the pads differ and a
    pin that differs there (one the entry names if there is one, else the
    lowest-numbered)."""
    for i, (ea, eb) in enumerate(zip(a, b)):
        if ea == eb:
            continue
        c = min(ea[0], eb[0])
        va = ea[1] if ea[0] == c else a[i - 1][1] if i else 0
        vb = eb[1] if eb[0] == c else b[i - 1][1] if i else 0
        x = va ^ vb
        named = sorted((p, n) for n, p in pins.items() if (x >> p) & 1)
        low = (x & -x).bit_length() - 1
        return dict(cycle=c, signal="%s (%s)" % (named[0][1], pin_label(named[0][0])) if named
                    else pin_label(max(low, 0)))
    if len(a) != len(b):
        longer = a if len(a) > len(b) else b
        return dict(cycle=longer[min(len(a), len(b))][0], signal="a later change")
    return None


def judge_typed(e, source):
    """The fault matrix's own run (faults.run_one: its judge, with sigrok)
    of entry e with `source` in place of its firmware: (outcome, detail).
    None where the judge cannot run: no sigrok (without it a judge's check
    returns early, FB-032), no pytest (the judges are pytest files, and a
    check may report through pytest.fail) or no judges (the browser)."""
    try:
        if not have_pytest() or not pj.sigrok_ready():
            return None
    except pj.SigrokError:
        return None
    tmp = tempfile.mkdtemp()
    fwdir = os.path.join(tmp, "fw")
    old = os.environ.get("KEYER_FW_DIR")
    try:
        shutil.copytree(os.path.dirname(pj.fw_path(e["fw"])), fwdir)
        with open(os.path.join(fwdir, e["fw"]), "w") as f:
            f.write(source)
        os.environ["KEYER_FW_DIR"] = fwdir
        with _judges_importable():
            res = faults.run_one(e["id"], clk_hz=e["clk_hz"])
        return res.outcome, res.detail
    except ImportError:
        return None
    finally:
        if old is None:
            os.environ.pop("KEYER_FW_DIR", None)
        else:
            os.environ["KEYER_FW_DIR"] = old
        shutil.rmtree(tmp, ignore_errors=True)


def uart_verdict(r):
    """The page's verdict on a uart run, by quickstart.report()'s rules, so
    that the page states nothing the report would not (QA F9). Without a
    flip: "ok" only if the line decodes to the text sent and core 2
    received the text with no error, else "differs" (an edited program can
    send anything). With one: "caught", "silent" or "masked"."""
    if r["flip"]:
        return "caught" if r["caught"] else "silent" if r["received"] != r["sent"] else "masked"
    same = r["clean_decoded"] == r["sent"] and r["received"] == r["sent"] and not r["received_errors"]
    return "ok" if same else "differs"


def run_entry(e, source=None, flip=False, text=None, flip_bit="stop", flip_byte=None):
    """Run one entry; a JSON-able dict that the page draws. source: the
    editor's program in place of the entry's firmware."""
    t0 = time.time()
    if e["id"] == "uart":
        text = qs.TEXT if text is None else text
        fb = (len(text) // 2 if flip_byte is None else flip_byte) if flip else None
        r = qs.run_demo(text, qs.CLK_HZ, qs.BAUD, fb, flip_bit, source=source)
        out = dict(id="uart", kind="quickstart", clk_hz=r["clk_hz"], cycles=r["cycles"], runs=r["runs"],
                   signals=[dict(name="TX (uo2, core 0)", wave=r["waves"]["tx"]),
                            dict(name="clean copy (uio2)", wave=r["waves"]["line_clean"]),
                            dict(name="flipped copy (uio0): core 2's RX", wave=r["waves"]["line_flipped"]),
                            dict(name="core 1's XOR bit", wave=r["flip_bit_wave"])],
                   flip=r["flip"], sent=r["sent"], verdict=uart_verdict(r), decoded_clean=r["clean_decoded"],
                   decoded_flipped=[d["byte"] for d in r["decoded"]],
                   flipped_errors=[i for i, d in enumerate(r["decoded"]) if not d["stop_ok"]],
                   received=r["received"], received_errors=r["received_errors"], caught=r["caught"],
                   report=qs.report(r))
        out["seconds"] = round(time.time() - t0, 2)
        return out
    line_pin = e["pins"][e["line"]]
    runs = 1
    flip_info = None
    # The outcome in the catalogue is the fault matrix's, recorded for the
    # catalogue's program. For an edited program it is this run's only if
    # the unflipped run is the same, pad for pad and cycle for cycle; the
    # judge itself needs sigrok and is not run here (QA F10).
    edited = source is not None and source != e["source"]
    clean_copy, differs_at = ("unchecked" if edited else "catalogue"), None
    if not flip:
        rig = run_rig(e, source, None)
    else:
        probe = run_rig(e, source, None)
        if edited:
            ref = run_rig(e, None, None)
            runs += 1
            # the pads as recorded (FaultRig keeps them as .raw once a view is taken)
            differs_at = first_difference(getattr(ref, "raw", ref.trace), getattr(probe, "raw", probe.trace),
                                          e["pins"])
            clean_copy = "differs" if differs_at else "same"
        edges = probe.view("clean").edges(line_pin)
        if probe.first_edge is None:
            raise PlaygroundError("the line never changes")
        try:
            start, ui = faults.choose(edges, probe.first_edge)
        except faults.Unfit as err:
            raise PlaygroundError("no flip: %s" % err)
        o_b, o_w = OVERHEAD
        for _ in range(4):
            d = start - probe.first_edge - o_b
            w = ui - o_w
            rig = run_rig(e, source, (d, w))
            runs += 1
            got = rig.flip_span()
            if got is None:
                raise PlaygroundError("the run ends before the flip")
            if got == (start, ui):
                break
            o_b += got[0] - start
            o_w += got[1] - ui
        else:
            raise PlaygroundError("tile 1 did not land the flip at %d (got %r)" % (start, got))
        flip_info = dict(start=got[0], width=got[1], line=e["line"], pin=pin_label(line_pin))
    named = dict(e["pins"])
    sig_pins = sorted(named.items(), key=lambda kv: kv[1])
    clean = waves_of(rig.view("clean").trace, named)
    flipped = waves_of(rig.view("flip").trace, named)
    signals = [dict(name="%s (%s)" % (n, pin_label(p)), wave=clean[n]) for n, p in sig_pins]
    if flip:
        signals.append(dict(name="%s, flipped copy (uio0)" % e["line"], wave=flipped[e["line"]]))
        signals.append(dict(name="core 1's XOR bit",
                            wave=waves_of([(c, int(b)) for c, b in enumerate(rig.b)], {"b": 0})["b"]))
    spec = e.get("decoder")
    end = rig.cycle
    out = dict(id=e["id"], kind="rig", clk_hz=e["clk_hz"], cycles=e["cycles"], runs=runs,
               signals=signals, flip=flip_info, decoder=spec,
               decoded_clean=decode(spec, clean, e["clk_hz"], end),
               decoded_flipped=decode(spec, flipped, e["clk_hz"], end) if flip else None,
               outcome=e["outcome"], line=e["line"],
               edited=edited, clean_copy=clean_copy, clean_differs_at=differs_at)
    out["seconds"] = round(time.time() - t0, 2)
    return out


def core(res):
    """What the page must reproduce exactly: everything but the time."""
    return {k: v for k, v in res.items() if k != "seconds"}


def run_json(pid, flip=False, source=None, text=None, flip_bit="stop", catalogue_json=None):
    """The page's one call: JSON in the browser, the same on the command line."""
    cat = json.loads(catalogue_json) if catalogue_json else None
    try:
        res = run_entry(entry(pid, cat), source=source, flip=flip, text=text, flip_bit=flip_bit)
    except (PlaygroundError, qs.QuickstartError) as err:
        return json.dumps(dict(error=str(err)))
    return json.dumps(res, sort_keys=True)


# ---------------------------------------------------------------- build

def build(dest=SITE, learn=()):
    """Into dest (site/playground/): catalogue.json, files.json and the
    copies of FILES under py/, next to the page's own index.html and
    glue.py. These are build outputs, not committed (.gitignore): the page
    is served after this runs, so its copies are always the repository's
    files as they are then. learn: the speakers of the "Learn it by
    listening" box whose recordings are made too, into learn/ (None: all
    of them, minutes; the command line's default. tools/playground_learn.py)."""
    cat = build_catalogue()
    os.makedirs(dest, exist_ok=True)
    with open(os.path.join(dest, "catalogue.json"), "w") as f:
        json.dump(cat, f, indent=1, sort_keys=True)
        f.write("\n")
    files = FILES + ["fw/uart.s"]          # uart.s: the quickstart's, in the uart entry
    for rel in files:
        dst = os.path.join(dest, "py", rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(REPO, rel), dst)
    with open(os.path.join(dest, "files.json"), "w") as f:
        json.dump(files, f, indent=1)
        f.write("\n")
    import playground_learn                # it imports this module
    playground_learn.build(dest, learn, log=print if learn is None or learn else None)
    return cat


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--learn", default="all", help="the speakers whose recordings are made for the learning box: "
                   "all (minutes the first time), none, or ids with commas between")
    sub.add_parser("list")
    r = sub.add_parser("run")
    r.add_argument("id")
    r.add_argument("--flip", action="store_true")
    r.add_argument("--bit", default="stop", help="for uart: the bit tile 1 flips")
    r.add_argument("--text", default=None, help="for uart: what tile 0 sends")
    r.add_argument("--source", default=None, help="a file whose program replaces the entry's firmware")
    r.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        cat = build(learn=None if a.learn == "all" else [] if a.learn == "none" else a.learn.split(","))
        print("%d entries -> %s" % (len(cat), os.path.relpath(CATALOGUE, REPO)))
        return 0
    if a.cmd == "list":
        for e in load_catalogue():
            print("%-16s %9d cycles at %5.1f MHz  line %-6s fault matrix: %s"
                  % (e["id"], e["cycles"], e["clk_hz"] / 1e6, e["line"], e["outcome"]))
        return 0
    source = None
    if a.source:
        with open(a.source) as f:
            source = f.read()
    out = json.loads(run_json(a.id, flip=a.flip, flip_bit=a.bit, text=a.text, source=source))
    if a.json or "error" in out:
        print(json.dumps(core(out) if "error" not in out else out, sort_keys=True))
        return 2 if "error" in out else 0
    if out["kind"] == "quickstart":
        print(out["report"])
    else:
        print("%s: %d cycles at %g MHz, %d run(s)" % (out["id"], out["cycles"], out["clk_hz"] / 1e6, out["runs"]))
        if out["flip"]:
            print("  tile 1 flipped %s (%s) for %d cycles at cycle %d" % (
                out["flip"]["line"], out["flip"]["pin"], out["flip"]["width"], out["flip"]["start"]))
        if out["decoded_clean"] is not None:
            print("  decoded, clean:   %s" % " ".join("%02X" % b for b in out["decoded_clean"]))
            if out["decoded_flipped"] is not None:
                print("  decoded, flipped: %s" % " ".join("%02X" % b for b in out["decoded_flipped"]))
        if not out["edited"]:
            print("  the fault matrix's outcome for this flip (its judge, with sigrok): %s" % out["outcome"])
            return 0
        print("  the fault matrix's outcome for the catalogue's program (its judge, with sigrok): %s" % out["outcome"])
        if out["clean_copy"] == "same":
            print("  this edited program's unflipped run equals the catalogue program's, pad for pad: the outcome is its own too")
        elif out["clean_copy"] == "differs":
            print("  this edited program's unflipped run differs from the catalogue program's (first at cycle %d, %s):"
                  % (out["clean_differs_at"]["cycle"], out["clean_differs_at"]["signal"]))
            print("  that outcome is not this run's")
        if out["flip"]:
            judged = judge_typed(entry(a.id), source)
            if judged is None:
                print("  the judge was not run on this program (it needs pytest, sigrok-cli and the pinned decoders)")
            elif judged[1].startswith("the clean copy does not pass the judge"):
                print("  the judge on this program: the clean copy fails, so there is no outcome for the flip (%s)" % judged[0])
                print("    %s" % judged[1][:300])
            else:
                print("  the judge on this program: %s" % judged[0])
                print("    %s" % judged[1][:300])
    return 0


if __name__ == "__main__":
    sys.exit(main())
