"""The playground's "Learn it by listening" box (tools/playground_learn.py,
site/playground/, docs/LEARN.md), on `uart`, the rig's reference speaker.

1. The build: `uart`'s speaker file holds the recordings file the rig
   writes for the learner (no name in it) and what the browser needs in
   place of the case file. No speaker is one of the 20 drawn protocols.
2. The three steps under CPython: a recording is shown with its label, the
   learner's description and program come back, and the learned program
   beside the speaker gives the comparison's line for a new message; a
   wrong program gives the first difference.
3. The learner's command line is the contract: a learner that declines, one
   that crashes and one that exits without a result are each reported.
4. The same three steps in Pyodide (the page's own glue.py, under Deno)
   return what CPython returns. Needs Deno; KEYER_REQUIRE_DENO=1 fails
   instead of skipping without it.

The page itself is not opened in a browser by these tests.

SPDX-License-Identifier: Apache-2.0
"""
import json
import os
import random
import re
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import learn_pool as lp  # noqa: E402
import learn_rig as lr  # noqa: E402
import playground  # noqa: E402
import playground_learn as pl  # noqa: E402

SEED = 5
WITHIN = re.compile(r"^every change of every pin within (\d+) cycles$")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """`tools/playground.py build --learn uart` into a fresh folder, with
    the page's own glue.py beside it."""
    d = tmp_path_factory.mktemp("site")
    playground.build(str(d), learn=["uart"])
    shutil.copyfile(os.path.join(playground.SITE, "glue.py"), str(d / "glue.py"))
    return d


@pytest.fixture(scope="module")
def spk_text(site):
    with open(str(site / "learn" / "uart.json")) as f:
        return f.read()


@pytest.fixture(scope="module")
def spk(spk_text):
    return json.loads(spk_text)


@pytest.fixture(scope="module")
def learned(spk):
    return pl.learn(spk)


@pytest.fixture(scope="module")
def replayed(spk, learned):
    return pl.replay(spk, learned["program"], SEED)


def test_no_speaker_is_a_drawn_protocol():
    drawn = set(lp.draw(lp.DRAW_R))
    assert len(drawn) == 20 and not drawn & set(pl.SPEAKERS)
    development = lp.order(lp.DRAW_R)[lp.N_DRAW:]
    for jid in pl.SPEAKERS:
        assert jid == "uart" or jid in development
        assert os.path.exists(os.path.join(HERE, "learn_cases", jid + ".py"))
    with pytest.raises(pl.PlaygroundError):
        pl.build_speaker(sorted(drawn)[0])


def test_build(site, spk):
    with open(str(site / "learn" / "index.json")) as f:
        index = json.load(f)
    assert [e["id"] for e in index] == ["uart"] and index[0]["runs"] == 77
    with open(str(site / "files.json")) as f:
        files = json.load(f)
    for rel in ("tools/playground_learn.py", "tools/keyerlearn.py", "tools/learn_rig.py", "tools/keyersim_s0.py"):
        assert rel in files
    # the learner's file is the rig's: the training set of LEARN.md 5 with the development seed, and no name
    c = lr.case("uart")
    f = spk["recordings"]
    assert sorted(f) == ["case", "channels", "clock_hz", "format", "listener", "message_bytes", "pullups_on_uio", "recordings"]
    assert "uart" not in json.dumps(f)
    lists = lr.training_lists(c, lr.DEV_R)
    assert [r["messages"] for r in f["recordings"]] == [ms for _, ms in lists]
    assert spk["kinds"] == [k for k, _ in lists]
    one = lr.record_quick(c, lists[0][1])
    assert one.pop("complete") is True      # the rig keeps only complete runs and drops the flag (LEARN.md 5)
    assert f["recordings"][0] == json.loads(json.dumps(one))
    # and the speaker without its case file
    with open(lr.pj.fw_path("uart.s")) as fh:
        assert spk["source"] == fh.read()
    assert spk["cycles"] == c.cycles(lists[0][1], c.CLK_HZ) <= playground.MAX_CYCLES
    assert spk["tx"] == c.TX and spk["clk_hz"] == c.CLK_HZ and spk["message"] == c.MESSAGE and spk["not_messages"] == []
    assert pl.speaker_words(spk) == lr.speaker_words(c)
    # a second build keeps the fresh file
    lines = []
    pl.build(str(site), ["uart"], log=lines.append)
    assert len(lines) == 1 and "kept" in lines[0]


def test_a_recording_is_shown(spk):
    s = pl.show(spk)
    assert s["runs"] == 77 and s["pins"] == ["tx (uo2)"] and s["message_bytes"] == 7
    assert [r["kind"] for r in s["recordings"]] == ["base", "flip", "flip", "random", "random", "multi"]
    for r in s["recordings"]:
        rec = spk["recordings"]["recordings"][r["index"]]
        assert r["messages"] == rec["messages"] and r["sent"] == " ".join("%02X" % b for b in rec["messages"][0])
        assert r["what"] and r["cycles"] == rec["end"] and r["clk_hz"] == 60_000_000
        (sig,) = r["signals"]
        assert sig["name"] == "tx (uo2)" and sig["wave"] == rec["edges"][0] and len(sig["wave"]) > 10
        assert r["changes"] == len(sig["wave"]) - 1
    # the two flips differ from the first message in one bit
    base = s["recordings"][0]["messages"][0]
    for r in s["recordings"][1:3]:
        assert sum(bin(a ^ b).count("1") for a, b in zip(base, r["messages"][0])) == 1


def test_the_learner_answers(spk, learned):
    assert learned["status"] == "learned" and learned["reason"] == "", learned["reason"]
    assert learned["description"].strip() and learned["program"].strip()
    assert 0 < learned["words"] <= 256 and learned["asm_error"] is None
    kinds = {k for k, _ in learned["blocks"]}
    assert kinds <= {"h1", "h2", "h3", "li", "p", "pre"} and "p" in kinds
    assert all(t.strip() for _, t in learned["blocks"])
    assert learned["recordings"] == 77 and learned["log"]


def test_blocks():
    md = "# T\n\ntwo\nlines\n\n## H\n- a\n- b\n1. one\n\n```\nx = 1\n  y\n```\nend\n"
    assert pl.blocks(md) == [["h1", "T"], ["p", "two lines"], ["h2", "H"], ["li", "a"], ["li", "b"], ["li", "1. one"],
                             ["pre", "x = 1\n  y"], ["p", "end"]]
    assert pl.blocks(None) == [] and pl.blocks("") == []


def test_a_new_message(spk, learned, replayed):
    r = replayed
    assert r["seed"] == SEED and len(r["messages"]) == 1 and len(r["messages"][0]) == 7
    assert r["messages"] not in [x["messages"] for x in spk["recordings"]["recordings"]]
    assert r["same"] is True and r["runs"] == 2
    m = WITHIN.match(r["verdict"])
    assert m and int(m.group(1)) <= pl.TOL, r["verdict"]
    assert [s["role"] for s in r["signals"]] == ["speaker", "learned program"]
    assert [s["name"] for s in r["signals"]] == ["speaker: tx (uo2)", "learned program: tx (uo2)"]
    # the speaker's trace is the rig's own recording of that message
    assert r["signals"][0]["wave"] == lr.record_quick(lr.case("uart"), r["messages"])["edges"][0]
    assert len(r["signals"][1]["wave"]) == len(r["signals"][0]["wave"])
    # no seed: the page's "another message" draws one
    a = pl.draw_message(spk, random.Random(1))
    assert len(a) == 7 and a != r["messages"][0]


def test_a_wrong_program_gives_the_first_difference(spk, learned):
    r = pl.replay(spk, lr.wrong_program(learned["program"]), SEED)
    assert r["same"] is False and r["runs"] == 2
    assert not WITHIN.match(r["verdict"]) and r["verdict"].startswith("pin 18")
    r = pl.replay(spk, "        nosuchinstruction\n", SEED)
    assert r["same"] is False and r["runs"] == 1 and r["verdict"].startswith("the learned program does not assemble")
    assert [s["role"] for s in r["signals"]] == ["speaker"]


STUBS = {
    "declined": ("import json, os, sys\nout = sys.argv[2]\nos.makedirs(out, exist_ok=True)\n"
                 "assert sys.argv[1] == 'recordings.json' and os.path.exists(sys.argv[1]) and __name__ == '__main__'\n"
                 "assert sorted(os.listdir('.')) == ['keyer_isa.py', 'keyerasm.py', 'keyerlearn.py', 'keyersim.py', 'out', 'recordings.json']\n"
                 "json.dump(dict(status='declined', reason='the stub hears nothing it can send'), open(os.path.join(out, 'result.json'), 'w'))\n"
                 "open(os.path.join(out, 'description.md'), 'w').write('# Declined\\n\\nthe stub hears nothing it can send\\n')\n"
                 "print('declined')\n"),
    "raises": "print('listening')\nraise RuntimeError('the stub broke')\n",
    "exits": "import sys\nsys.stderr.write('usage: nothing\\n')\nsys.exit(2)\n",
    "no_program": ("import json, os, sys\nos.makedirs(sys.argv[2])\n"
                   "json.dump(dict(status='learned', reason=''), open(os.path.join(sys.argv[2], 'result.json'), 'w'))\n"),
}


@pytest.mark.parametrize("name", sorted(STUBS))
def test_a_learner_that_does_not_learn_is_reported(spk, tmp_path, name):
    """The box reads the learner by its command line and output files only."""
    stub = tmp_path / "stub.py"
    stub.write_text(STUBS[name])
    cwd, argv, path = os.getcwd(), list(sys.argv), list(sys.path)
    r = pl.learn(spk, learner=str(stub))
    assert (os.getcwd(), sys.argv, sys.path) == (cwd, argv, path)
    assert r["program"] is None and r["words"] is None
    if name == "declined":
        assert r["status"] == "declined" and r["reason"] == "the stub hears nothing it can send"
        assert r["blocks"] == [["h1", "Declined"], ["p", "the stub hears nothing it can send"]]
    else:
        assert r["status"] == "crashed" and r["reason"]
        assert {"raises": "the stub broke", "exits": "exit 2", "no_program": "without program.s"}[name] in r["reason"]
    out = json.loads(json.dumps(r))
    assert out == r


def test_the_learner_does_not_learn_from_nothing(spk):
    """The real learner, given a file with no recording: a decline (or a
    crash), with a reason, and the box says so."""
    empty = json.loads(json.dumps(spk))
    empty["recordings"]["recordings"] = []
    r = pl.learn(empty)
    assert r["status"] in ("declined", "crashed") and r["reason"] and r["program"] is None


def test_handle_json(spk_text, learned, replayed):
    show = json.loads(pl.handle_json(json.dumps(dict(op="show")), spk_text))
    assert show == pl.show(json.loads(spk_text))
    got = json.loads(pl.handle_json(json.dumps(dict(op="learn")), spk_text))
    assert pl.core(got) == json.loads(json.dumps(pl.core(learned)))
    assert json.loads(pl.handle_json(json.dumps(dict(op="dance")), spk_text)) == dict(error="no such step 'dance'")
    assert "error" in json.loads(pl.handle_json(json.dumps(dict(op="show")), "[]"))


def test_the_page_says_what_is_live():
    with open(os.path.join(playground.SITE, "index.html")) as f:
        page = f.read()
    assert 'id="learn"' in page and "handle_learn" in page and "learn/index.json" in page
    assert "docs/LEARN.md" in page and "when this page was built" in page and "capture engine" in page
    with open(os.path.join(playground.SITE, "glue.py")) as f:
        assert "def handle_learn(" in f.read()


def deno():
    return shutil.which("deno")


@pytest.mark.skipif(not deno() and not os.environ.get("KEYER_REQUIRE_DENO"),
                    reason="Deno is not installed (the playground workflow installs it)")
def test_the_box_in_pyodide_equals_cpython(tmp_path, site, spk, learned, replayed):
    """The page's three calls, in the page's Pyodide, with the built files:
    the learner runs there unchanged and writes the same program."""
    reqs = [dict(op="show", id="uart"), dict(op="learn", id="uart"),
            dict(op="replay", id="uart", program=learned["program"], seed=SEED)]
    req = tmp_path / "req.json"
    req.write_text(json.dumps(reqs))
    p = subprocess.run([deno(), "run", "-A", os.path.join(HERE, "playground_pyodide.mjs"), str(req), str(site)],
                       capture_output=True, text=True, timeout=1200)
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["version"] == "314.0.8" and len(got["results"]) == 3
    show, le, rp = got["results"]
    assert show == pl.show(spk)
    assert pl.core(le) == json.loads(json.dumps(pl.core(learned)))
    assert pl.core(rp) == json.loads(json.dumps(pl.core(replayed)))
