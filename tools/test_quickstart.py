"""tools/quickstart.py and the browser playground (FACTORY_LOG F-016 1 and 2).

1. The quickstart's two commands work with Python alone, inside a minute:
   `run` decodes the text, `flip` shows core 2's receiver catching the
   flipped stop bit. A data bit flipped instead is silent (8N1 has no check
   on it), and the report says so.
2. `tools/playground.py build` (the page's copies of the repository's
   files and its catalogue, build outputs that are not committed) makes
   what the page needs.
3. The playground in Pyodide (the page's own glue.py, under Deno) returns
   what `python3 tools/playground.py run ... --json` prints for the same
   program, flipped or not, typed or not. Needs Deno; KEYER_REQUIRE_DENO=1
   (the playground workflow) fails instead of skipping without it.
4. The page's decoders agree with sigrok's on the same recordings.

SPDX-License-Identifier: Apache-2.0
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import playground  # noqa: E402
import proto_judge as pj  # noqa: E402
import quickstart as qs  # noqa: E402

TEXT = qs.TEXT
K = TEXT.index("K")
HEX = re.compile(r"^[0-9A-Fa-f]{2}$")


def data_of(anns, row):
    """The bytes of one sigrok row (its start and stop bit texts left out)."""
    return [int(a.text, 16) for a in anns if a.row == row and HEX.match(a.text)]


@pytest.fixture(scope="module")
def clean():
    return qs.run_demo()


@pytest.fixture(scope="module")
def caught():
    return qs.run_demo(flip_byte=K)


def test_run_decodes_the_text(clean):
    sent = list(TEXT.encode())
    assert [d["byte"] for d in clean["decoded"]] == sent
    assert all(d["stop_ok"] for d in clean["decoded"])
    assert clean["received"] == sent and clean["received_errors"] == []
    assert clean["flip"] is None and not clean["caught"]
    assert "OK: the line decodes to the text" in qs.report(clean)


def test_flip_of_the_stop_bit_is_caught(caught):
    sent = list(TEXT.encode())
    f = caught["flip"]
    assert (f["byte"], f["bit"], f["char"], f["bit_was"]) == (K, "stop", "K", 1)
    assert f["width"] == caught["div"]                       # one bit period, to the cycle
    assert caught["clean_decoded"] == sent                    # the clean copy is untouched
    assert [i for i, d in enumerate(caught["decoded"]) if not d["stop_ok"]] == [K]
    assert caught["received"] == sent and caught["received_errors"] == [K]
    assert caught["caught"]
    assert "CAUGHT: core 2's receiver reported" in qs.report(caught)
    assert caught["runs"] == 2                                # fault_at.s's overheads are right


def test_flip_at_the_chips_clock_takes_the_nearest_slot():
    """At 60 MHz a bit is 521 cycles, an odd count, and a thread acts every
    2 cycles: the flip lands one cycle off and is taken (the D-108 review:
    `flip --clock 60e6` stopped with "did not land the flip")."""
    r = qs.run_demo(clk_hz=60_000_000, flip_byte=K)
    sent = list(TEXT.encode())
    f = r["flip"]
    assert r["div"] == 521 and abs(f["width"] - 521) <= 1
    assert all(abs(x) <= 1 for x in f.get("off", [0, 0]))
    assert r["clean_decoded"] == sent
    assert [i for i, d in enumerate(r["decoded"]) if not d["stop_ok"]] == [K]
    assert r["received"] == sent and r["received_errors"] == [K] and r["caught"]
    r5 = qs.run_demo(clk_hz=60_000_000, flip_byte=K, flip_bit=5)
    want = list(sent)
    want[K] ^= 1 << 5
    assert r5["received"] == want and r5["received_errors"] == [] and not r5["caught"]


def test_a_long_run_says_it_is_alive(capsys, monkeypatch):
    t = [0.0]
    monkeypatch.setattr(qs.time, "time", lambda: t.__setitem__(0, t[0] + 3.0) or t[0])
    assert qs.main(["run", "--text", "KEYER", "--vcd", os.devnull]) == 0
    err = capsys.readouterr().err
    assert "cycles of this model run" in err


def test_flip_of_a_data_bit_is_silent():
    r = qs.run_demo(flip_byte=K, flip_bit=5)
    sent = list(TEXT.encode())
    want = list(sent)
    want[K] ^= 1 << 5                                         # 'K' becomes 'k'
    assert r["received"] == want and r["received_errors"] == [] and not r["caught"]
    assert "SILENT" in qs.report(r)


def test_no_flip_no_difference(clean):
    """The negative control: without tile 1 the two copies are equal."""
    assert clean["waves"]["line_flipped"] == clean["waves"]["line_clean"]
    assert all(v == 0 for _, v in clean["flip_bit_wave"])


def test_the_two_commands_need_only_python(tmp_path):
    """Run as a judge would, with no site-packages (-S) and isolated (-I),
    under a minute each; the waveform files are written."""
    for cmd, want in (([], "OK: the line decodes"), (["flip"], "CAUGHT: core 2's receiver")):
        t = time.time()
        p = subprocess.run([sys.executable, "-I", "-S", os.path.join(HERE, "quickstart.py")] + cmd,
                           cwd=tmp_path, capture_output=True, text=True, timeout=120)
        took = time.time() - t
        assert p.returncode == 0, p.stderr
        assert want in p.stdout, p.stdout
        assert took < 60, "%s took %.1f s" % (cmd, took)
    for name in ("keyer_quickstart.vcd", "keyer_quickstart_flip.vcd"):
        text = (tmp_path / name).read_text()
        assert "$enddefinitions $end" in text and "line_flipped" in text


@pj.need_sigrok()
def test_the_vcd_decodes_in_sigrok_as_the_report_says(tmp_path, caught):
    vcd = qs.write_vcd(caught, str(tmp_path / "q.vcd"))
    for line, errors in (("line_clean", []), ("line_flipped", [K])):
        anns = pj.decode(vcd, ["uart:rx=%s:baudrate=%d" % (line, qs.BAUD)])
        data = data_of(anns, "RX data")
        assert data == list(TEXT.encode()), line
        frame = [a for a in anns if "Frame error" in a.text]
        assert len(frame) == len(errors), (line, [a.text for a in frame])


# ---------------------------------------------------------------- the playground

@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """`tools/playground.py build` into a fresh folder, with the page's own
    glue.py beside it: what the deployed page serves."""
    d = tmp_path_factory.mktemp("site")
    cat = playground.build(str(d))
    shutil.copyfile(os.path.join(playground.SITE, "glue.py"), str(d / "glue.py"))
    return d, cat


def test_playground_build(built):
    d, cat = built
    with open(str(d / "files.json")) as f:
        files = json.load(f)
    assert files == playground.FILES + ["fw/uart.s"]
    for rel in files:
        with open(os.path.join(REPO, rel)) as a, open(str(d / "py" / rel)) as b:
            assert a.read() == b.read(), rel
    for e in cat:
        with open(pj.fw_path(e["fw"])) as f:
            assert e["source"] == f.read(), e["id"]
        assert e["outcome"] in ("caught", "silent", "masked") and e["pins"][e["line"]] >= 0
        assert e["id"] == "uart" or e["cycles"] <= playground.MAX_CYCLES
    assert {"uart", "flexray", "st7735", "sipi", "xy2_100"} <= {e["id"] for e in cat}
    assert all(e["title"] for e in cat)


def test_playground_build_needs_no_pytest(tmp_path, built):
    """QA F2: README says the build needs Python alone. Run with no
    site-packages (-I -S), where pytest cannot be imported: the three
    outputs are written and the catalogue is the one built with pytest."""
    code = ("import sys\nsys.path.insert(0, %r)\n"
            "try:\n    import pytest\nexcept ImportError:\n    pass\nelse:\n    sys.exit('pytest is importable here')\n"
            "import playground\nplayground.build(%r)\n"
            "assert 'pytest' not in sys.modules, 'the stand-in was left in sys.modules'\n"
            # a judge imported with the stand-in cannot report through it unseen, and is not used to judge
            "import test_judge_flexray as j\n"
            "try:\n    j.pytest.fail('x')\nexcept playground.PlaygroundError:\n    pass\n"
            "else:\n    sys.exit('pytest.fail passed unseen')\n"
            "assert not playground.have_pytest()\n"
            "e = playground.entry('flexray')\nassert playground.judge_typed(e, e['source']) is None\n"
            % (HERE, str(tmp_path)))
    p = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr + p.stdout
    with open(str(tmp_path / "catalogue.json")) as a, open(str(built[0] / "catalogue.json")) as b:
        assert json.load(a) == json.load(b)
    assert (tmp_path / "files.json").is_file() and (tmp_path / "py" / "tools" / "playground.py").is_file()


def faults_md_flips():
    """{id: (outcome, "start + width")} from docs/faults.md section 6.3."""
    with open(os.path.join(REPO, "docs", "faults.md")) as f:
        sec = f.read().split("\n### 6.3 ", 1)[1].split("\n### ", 1)[0]
    out = {}
    for ln in sec.splitlines():
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(c) >= 5 and c[0].startswith("`"):
            out[c[0].strip("`")] = (c[2].strip("*"), c[4])
    return out


def test_playground_runs_each_entry_at_the_fault_matrixs_clock(built):
    """QA F11: an entry runs at the clock the fault matrix runs its judge's
    case at (the judge's RTL_CLK_HZ where it names one), so the flip is the
    one docs/faults.md records. max72xx: 12 MHz, 5042 + 120; it ran at 60
    MHz and flipped at 24962 for 600."""
    import faults
    cat = built[1]
    for e in cat:
        if e["id"] != "uart":
            assert e["clk_hz"] == int(faults.case_of(e["id"])["clk_hz"]), e["id"]
    rec = faults_md_flips()
    for pid in ("max72xx", "flexray"):
        e = playground.entry(pid, cat)
        r = playground.run_entry(e, flip=True)
        assert (e["outcome"], "%d + %d" % (r["flip"]["start"], r["flip"]["width"])) == rec[pid], pid
    assert playground.entry("max72xx", cat)["clk_hz"] == 12_000_000 and rec["max72xx"][1] == "5042 + 120"


def page():
    with open(os.path.join(playground.SITE, "index.html")) as f:
        return f.read()


def test_playground_page_links_master():
    """QA F3 and F11: the page's links to the repository name master (the
    branch the deployed page is built from), not a side branch, and each
    names a file of this checkout."""
    links = re.findall(r"github\.com/ahan17x/keyer/blob/([^/]+)/([^\s\"'#<>\\]+)", page())
    assert len(links) >= 3
    for branch, rel in links:
        assert branch == "master", (branch, rel)
        assert os.path.isfile(os.path.join(REPO, rel)), rel


def cli(args):
    p = subprocess.run([sys.executable, os.path.join(HERE, "playground.py"), "run"] + args + ["--json"],
                       capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr + p.stdout
    return json.loads(p.stdout)


def test_uart_verdict_claims_only_what_the_report_does(clean):
    """QA F9: the page's verdict on a uart run comes from the result
    (playground.uart_verdict), by the report's rules. An edited program
    that sends something else, or nothing, is not "received unchanged"."""
    uart = playground.entry("uart")
    sent = list(TEXT.encode())
    r = playground.run_entry(uart)
    assert (r["verdict"], r["sent"], r["received"]) == ("ok", sent, sent) and "\nOK: the line decodes" in r["report"]
    assert "pop   r0 " in uart["source"] and "\ntx_init:" in uart["source"]
    all_a = uart["source"].replace("pop   r0 ", "pop   r0\n        ldi   r0, 'A'\n        ; ", 1)
    r = playground.run_entry(uart, source=all_a)                # QA's req_t_uart_allA.json
    assert r["decoded_clean"] == r["received"] == [ord("A")] * len(sent) and not r["received_errors"]
    assert r["verdict"] == "differs" and "OK:" not in r["report"]
    nothing = uart["source"].replace("\ntx_init:", "\ntx_init: bra tx_init\ntx_was:", 1)
    r = playground.run_entry(uart, source=nothing)              # a program that sends nothing
    assert r["decoded_clean"] == r["received"] == [] and r["verdict"] == "differs" and "OK:" not in r["report"]
    r = playground.run_entry(uart, flip=True)
    assert r["verdict"] == "caught" and "\nCAUGHT:" in r["report"]
    r = playground.run_entry(uart, flip=True, flip_bit="5")
    assert r["verdict"] == "silent" and "\nSILENT:" in r["report"]
    # the page prints the OK sentence under that verdict and nowhere else
    html = page()
    at = [m.start() for m in re.finditer("received it unchanged", html)]
    assert len(at) == 1
    branch = html.rfind("if (", 0, at[0])
    assert html[branch:at[0]].startswith('if (r.verdict === "ok")'), html[branch:at[0]]
    assert "r.caught ?" not in html


def test_an_edited_programs_flip_is_not_given_the_catalogues_outcome(tmp_path):
    """QA F10: the outcome in the catalogue was recorded for the catalogue's
    program. For an edited one the result says whether its unflipped run is
    that program's; where it is not, nothing calls the outcome this run's."""
    fx = playground.entry("flexray")
    assert fx["source"].count("0xFEDC ") == 1
    r = playground.run_entry(fx, flip=True)
    assert (r["edited"], r["clean_copy"], r["clean_differs_at"], r["runs"]) == (False, "catalogue", None, 2)
    same = fx["source"].replace("\n", "\n; typed\n", 1)
    r = playground.run_entry(fx, source=same, flip=True)
    assert (r["edited"], r["clean_copy"], r["clean_differs_at"], r["runs"]) == (True, "same", None, 3)
    crc = fx["source"].replace("0xFEDC ", "0xFEDD ")          # QA's flexray_crcinit.s: the CRC's start value
    r = playground.run_entry(fx, source=crc, flip=True)
    assert (r["edited"], r["clean_copy"], r["outcome"]) == (True, "differs", "caught")
    assert r["clean_differs_at"]["signal"] == "txd (uo5)" and 2708 < r["clean_differs_at"]["cycle"] < r["cycles"]
    assert playground.run_entry(fx, source=crc)["clean_copy"] == "unchecked"
    assert playground.run_entry(fx, source=fx["source"], flip=True)["clean_copy"] == "catalogue"
    # the page says "calls this flip" only where the clean copy is the catalogue's or equal to it
    html = page()
    at = html.index("calls this flip")
    assert html.count("calls this flip") == 1
    assert html.rfind('if (r.clean_copy === "differs")', 0, at) > html.rfind("if (r.flip)", 0, at) > 0
    assert html.rfind("} else {", 0, at) > html.rfind('if (r.clean_copy === "differs")', 0, at)
    # the command line
    f = tmp_path / "flexray_crcinit.s"
    f.write_text(crc)
    p = subprocess.run([sys.executable, os.path.join(HERE, "playground.py"), "run", "flexray", "--flip",
                        "--source", str(f)], capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr
    assert "outcome for the catalogue's program (its judge, with sigrok): caught" in p.stdout
    assert "unflipped run differs from the catalogue program's" in p.stdout and "not this run's" in p.stdout
    assert "outcome for this flip" not in p.stdout
    if pj.sigrok_ready():
        assert "the judge on this program: the clean copy fails" in p.stdout
        assert "the clean copy does not pass the judge" in p.stdout and "frame CRC 0xF0AA92, expected 0x17C861" in p.stdout
    else:
        assert "the judge was not run on this program" in p.stdout


def test_first_difference():
    pins = {"txd": 21, "txen": 22}
    a = [(0, 0xFA), (2, 0xFA | 1 << 22), (10, 0xFA | 1 << 22 | 1 << 21 | 1 << 15), (30, 0xFA)]
    assert playground.first_difference(a, list(a), pins) is None
    later = a[:2] + [(12, a[2][1]), (30, 0xFA)]               # the same change, two cycles later
    assert playground.first_difference(a, later, pins) == {"cycle": 10, "signal": "txd (uo5)"}
    assert playground.first_difference(later, a, pins) == {"cycle": 10, "signal": "txd (uo5)"}
    other = a[:2] + [(10, a[2][1] ^ 1 << 3), (30, 0xFA)]      # a pin the entry does not name
    assert playground.first_difference(a, other, pins) == {"cycle": 10, "signal": "uio3"}
    assert playground.first_difference(a, a[:3], pins) == {"cycle": 30, "signal": "a later change"}


def cli_error(args):
    p = subprocess.run([sys.executable, os.path.join(HERE, "playground.py"), "run"] + args + ["--json"],
                       capture_output=True, text=True, timeout=600)
    assert p.returncode == 2, p.stderr + p.stdout
    out = json.loads(p.stdout)
    assert set(out) == {"error"}
    return out


def deno():
    return shutil.which("deno")


need_deno = pytest.mark.skipif(not deno() and not os.environ.get("KEYER_REQUIRE_DENO"),
                               reason="Deno is not installed (the playground workflow installs it)")

# Typed programs the assembler refuses (QA F8, F11): each is st7735's program
# with one .equ whose expression is the text here.
REFUSED = {
    "not1500": "not " * 1500 + "1",        # ended Pyodide (a stack overflow in ast.parse) before the limit
    "neg1500": "- " * 1500 + "1",          # the same; on the command line a RecursionError traceback
    "bigdec": "1" + "0" * 4400 + " % 7",   # assembled on Python 3.9, refused by 3.11 and later
}


@need_deno
def test_playground_in_pyodide_refuses_what_the_command_line_refuses(tmp_path, built):
    """QA F8: a typed program with a deeply nested expression gets the
    assembler's own error in the page's Python, the command line's word for
    word, and the next run (an unedited program) still works."""
    st = playground.entry("st7735")
    reqs, want = [], []
    for name, expr in sorted(REFUSED.items()):
        typed = st["source"].replace("\n", "\n        .equ ZZ, %s\n" % expr, 1)
        f = tmp_path / (name + ".s")
        f.write_text(typed)
        reqs.append(dict(id="st7735", flip=False, source=typed))
        want.append(cli_error(["st7735", "--source", str(f)]))
        assert "expression too long" in want[-1]["error"], name
    reqs.append(dict(id="flexray", flip=False))
    req = tmp_path / "req.json"
    req.write_text(json.dumps(reqs))
    p = subprocess.run([deno(), "run", "-A", os.path.join(HERE, "playground_pyodide.mjs"), str(req), str(built[0])],
                       capture_output=True, text=True, timeout=1200)
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])["results"]
    assert got[:-1] == want
    assert "error" not in got[-1] and playground.core(got[-1]) == cli(["flexray"])


def test_glue_reports_any_exception_as_this_runs_error(monkeypatch):
    """QA F8: glue.py's handle() turns an exception run_json did not report
    into {"error"}, so the page shows it and Python stays usable."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("playground_glue", os.path.join(playground.SITE, "glue.py"))
    glue = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(glue)
    assert glue.playground is playground

    def deep(*a, **k):
        raise RecursionError("maximum recursion depth exceeded")
    monkeypatch.setattr(playground, "run_json", deep)
    assert json.loads(glue.handle(json.dumps(dict(id="uart")), None)) == {
        "error": "RecursionError: maximum recursion depth exceeded"}
    assert "error" in json.loads(glue.handle("not json", None))


PAGE_RUNPYTHON = r"""
const html = await Deno.readTextFile(Deno.args[0]);
const m = html.match(/function runPython\(request\) \{[\s\S]*?\n\}\n/);
if (!m) throw new Error("runPython not found in the page");
let dead = "", catText = "", calls = 0, mode = "ok";
class PythonError extends Error {}
const py = { globals: { get: () => () => {
  calls++;
  if (mode === "python") throw new PythonError("Traceback: boom");
  if (mode === "fatal") throw new RangeError("Maximum call stack size exceeded");
  return JSON.stringify({ ok: calls });
} } };
const runPython = eval("(" + m[0] + ")");
const out = [];
for (mode of ["ok", "python", "ok", "fatal", "ok", "ok"]) out.push(runPython({}));
console.log(JSON.stringify({ out, calls, dead }));
"""


@need_deno
def test_page_says_when_pyodide_has_stopped(tmp_path):
    """QA F8: the page's own runPython() (taken from index.html, run under
    Deno with a stand-in for Pyodide). A Python exception is that run's
    error and the next run goes on; any other error means Pyodide is
    finished, and from then on the page says to reload and calls nothing."""
    js = tmp_path / "runpython.mjs"
    js.write_text(PAGE_RUNPYTHON)
    p = subprocess.run([deno(), "run", "--allow-read", str(js), os.path.join(playground.SITE, "index.html")],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    r = json.loads(p.stdout.strip().splitlines()[-1])
    out = r["out"]
    assert out[0] == {"ok": 1} and out[2] == {"ok": 3}
    assert "boom" in out[1]["error"] and "Reload" not in out[1]["error"]
    assert "Maximum call stack size exceeded" in out[3]["error"] and "Reload the page" in out[3]["error"]
    assert out[4] == out[3] == out[5] and r["dead"] == out[3]["error"]
    assert r["calls"] == 4          # nothing is called once Pyodide has stopped


PAGE_SHOW = r"""
// The page's own script, run with stand-ins for the document, fetch and
// Pyodide: show() is given results of tools/playground.py and what it
// writes into the page is printed.
const html = await Deno.readTextFile(Deno.args[0]);
const results = JSON.parse(await Deno.readTextFile(Deno.args[1]));
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
if (scripts.length !== 1) throw new Error("expected one inline script, found " + scripts.length);
const els = {};
const el = (id) => els[id] || (els[id] = { value: "", innerHTML: "", textContent: "", hidden: false,
                                           checked: false, disabled: false, clientWidth: 1000, appendChild() {} });
const env = {
  document: { getElementById: el, createElement: () => ({}) },
  window: {},
  fetch: () => new Promise(() => {}),          // never answers: the page stays as loaded
  loadPyodide: async () => ({}),
  requestAnimationFrame: (f) => f(),
};
const page = new Function(...Object.keys(env), scripts[0] + "\nreturn { show };")(...Object.values(env));
const out = {};
for (const [name, r] of Object.entries(results)) {
  for (const id of ["verdict", "bytesout", "status", "wave"]) { el(id).innerHTML = ""; el(id).textContent = ""; }
  page.show(r);
  out[name] = { verdict: el("verdict").innerHTML, bytes: el("bytesout").innerHTML, status: el("status").textContent,
                wave: el("wave").innerHTML.length };
}
console.log(JSON.stringify(out));
"""


@need_deno
def test_page_shows_what_the_result_says(tmp_path):
    """QA F9, F10: the page's own show() (index.html's script under Deno,
    with a stand-in document) on results of tools/playground.py: the
    sentence it prints for each is the one the result supports."""
    uart, fx = playground.entry("uart"), playground.entry("flexray")
    all_a = uart["source"].replace("pop   r0 ", "pop   r0\n        ldi   r0, 'A'\n        ; ", 1)
    crc = fx["source"].replace("0xFEDC ", "0xFEDD ")
    typed = fx["source"].replace("\n", "\n; typed\n", 1)
    results = dict(
        uart_ok=playground.run_entry(uart),
        uart_all_a=playground.run_entry(uart, source=all_a),
        uart_caught=playground.run_entry(uart, flip=True),
        uart_silent=playground.run_entry(uart, flip=True, flip_bit="5"),
        fx_catalogue=playground.run_entry(fx, flip=True),
        fx_same=playground.run_entry(fx, source=typed, flip=True),
        fx_differs=playground.run_entry(fx, source=crc, flip=True),
        fx_noflip=playground.run_entry(fx, source=crc),
        error=dict(error="assembler: line 2: expression too long"),
    )
    js, res = tmp_path / "show.mjs", tmp_path / "results.json"
    js.write_text(PAGE_SHOW)
    res.write_text(json.dumps(results))
    p = subprocess.run([deno(), "run", "--allow-read", str(js), os.path.join(playground.SITE, "index.html"), str(res)],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    ok_line = "The line decodes to the text, and core 2 received it unchanged."
    assert ok_line in out["uart_ok"]["verdict"] and "class=diff" not in out["uart_ok"]["bytes"]
    assert ok_line not in out["uart_all_a"]["verdict"] and "Not the text" in out["uart_all_a"]["verdict"]
    assert out["uart_all_a"]["bytes"].count("<span class=diff>A</span>") == 2 * len(TEXT)   # the line's and core 2's
    assert out["uart_caught"]["verdict"].startswith("<div class='verdict caught'>Caught:")
    assert out["uart_silent"]["verdict"].startswith("<div class='verdict silent'>Silent:")
    said = "calls this flip <i>caught</i>"
    assert said in out["fx_catalogue"]["verdict"] and "edited" not in out["fx_catalogue"]["verdict"]
    assert said in out["fx_same"]["verdict"] and "equals the catalogue program's" in out["fx_same"]["verdict"]
    assert said not in out["fx_differs"]["verdict"] and "calls this flip" not in out["fx_differs"]["verdict"]
    assert "is the catalogue program's, not this run's" in out["fx_differs"]["verdict"]
    assert "txd (uo5)" in out["fx_differs"]["verdict"] and "class='verdict plain'" in out["fx_differs"]["verdict"]
    assert out["fx_noflip"]["verdict"] == ""
    assert out["error"]["status"] == "Error: assembler: line 2: expression too long" and out["error"]["verdict"] == ""
    for name in results:
        if name != "error":
            assert out[name]["wave"] > 1000, name                      # the waveform was drawn


@need_deno
def test_playground_in_pyodide_equals_the_command_line(tmp_path, built):
    st = playground.entry("st7735")
    typed = st["source"].replace("\n", "\n; typed in the playground's editor\n", 1)
    src_file = tmp_path / "typed.s"
    src_file.write_text(typed)
    cases = [
        (dict(id="uart", flip=False), []),
        (dict(id="uart", flip=True), ["--flip"]),
        (dict(id="uart", flip=True, bit="5", text="Keyer!"), ["--flip", "--bit", "5", "--text", "Keyer!"]),
        (dict(id="st7735", flip=True), ["--flip"]),
        (dict(id="st7735", flip=True, source=typed), ["--flip", "--source", str(src_file)]),
        (dict(id="flexray", flip=False), []),
    ]
    req = tmp_path / "req.json"
    req.write_text(json.dumps([c[0] for c in cases]))
    p = subprocess.run([deno(), "run", "-A", os.path.join(HERE, "playground_pyodide.mjs"), str(req), str(built[0])],
                       capture_output=True, text=True, timeout=1200)
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["version"] == "314.0.8"
    # QA F11: 314.0.8 is Pyodide's version, not Python's; the page's status
    # line shows sys.version's, read with the expression the harness uses
    assert re.match(r"3\.\d+\.\d+$", got["python"]), got["python"]
    read = 'py.runPython("import sys; sys.version.split()[0]")'
    with open(os.path.join(HERE, "playground_pyodide.mjs")) as f:
        assert read in f.read()
    assert read in page() and '"Ready (Python " + py.version' not in page()
    assert len(got["results"]) == len(cases)
    for (r, args), res in zip(cases, got["results"]):
        assert "error" not in res, (r["id"], res)
        want = cli([r["id"]] + args)
        assert playground.core(res) == want, (r["id"], args)
    # and the page's uart entry is the quickstart's own result
    q = qs.result_core(qs.run_demo(flip_byte=K))
    u = got["results"][1]
    assert u["received"] == q["received"] and u["received_errors"] == q["received_errors"] == [K]
    assert u["flip"] == q["flip"] and u["caught"]


@pj.need_sigrok()
@pytest.mark.parametrize("pid", sorted(playground.DECODERS))
def test_decoder_agrees_with_sigrok(tmp_path, pid):
    e = playground.entry(pid)
    spec = e["decoder"]
    assert spec == playground.DECODERS[pid]
    rig = playground.run_rig(e, None, None)
    waves = playground.waves_of(rig.view("clean").trace, e["pins"])
    ours = playground.decode(spec, waves, e["clk_hz"], rig.cycle)
    assert ours, "nothing decoded"
    vcd = pj.write_vcd(str(tmp_path / "d.vcd"), e["clk_hz"], {n: waves[n] for n in e["pins"]}, rig.cycle)
    if spec["kind"] == "spi":
        opt = "spi:clk=%s:mosi=%s" % (spec["sck"], spec["mosi"]) + (":cs=%s" % spec["cs"] if spec["cs"] else "")
        anns = pj.decode(vcd, [opt])
        theirs = data_of(anns, "MOSI data")
    else:
        anns = pj.decode(vcd, ["uart:rx=%s:baudrate=%d" % (spec["pin"], spec["baud"])])
        theirs = data_of(anns, "RX data")
    assert ours == theirs
