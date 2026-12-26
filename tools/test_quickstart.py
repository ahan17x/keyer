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
            "assert 'pytest' not in sys.modules, 'the stand-in was left in sys.modules'\n" % (HERE, str(tmp_path)))
    p = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr + p.stdout
    with open(str(tmp_path / "catalogue.json")) as a, open(str(built[0] / "catalogue.json")) as b:
        assert json.load(a) == json.load(b)
    assert (tmp_path / "files.json").is_file() and (tmp_path / "py" / "tools" / "playground.py").is_file()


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


def deno():
    return shutil.which("deno")


@pytest.mark.skipif(not deno() and not os.environ.get("KEYER_REQUIRE_DENO"),
                    reason="Deno is not installed (the playground workflow installs it)")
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
