"""The day-one kit (tools/dayone/, docs/DAY_ONE.md).

- keyerhost.py has no construct the MicroPython compiler refuses that
  CPython accepts (BUGS 140): runs everywhere, no MicroPython needed.
- The docs/DAY_ONE.md checker of tools/dayone/run.py on small cases.
- With MicroPython (`micropython` on PATH, or MICROPY): the boot step of
  the emulated board under it, and the emulated board's own checks (a
  transaction before a clocked reset, a reset released with CS_n low).
  Skipped without it, unless KEYER_REQUIRE_MICROPYTHON is set (the dayone
  workflow), which makes them fail instead.

The whole first hour is `python3 tools/dayone/run.py` (about a minute and a
half; the dayone workflow runs it).
"""

import ast
import importlib.util
import os
import shutil
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("dayone_run", os.path.join(HERE, "dayone", "run.py"))
dayone = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dayone)

MICROPY = shutil.which(os.environ.get("MICROPY", "micropython"))


def need_micropython():
    if MICROPY is None:
        if os.environ.get("KEYER_REQUIRE_MICROPYTHON"):
            pytest.fail("MicroPython not found and KEYER_REQUIRE_MICROPYTHON is set")
        pytest.skip("MicroPython not installed (brew install micropython)")


# names other tools and tests take from keyerhost (grep of tools/, test/,
# fpga/ on 2026-12-21), from either half since the split
CALLER_NAMES = """BRIDGE_WINDOW BitBangSPI BoardTransport BridgeTransport CLOCK_HZ CR_ARM
CR_DISARM CoreSelect ECHO_PROGRAM FIFO_DEPTH ID_BYTE KeyerError KeyerHost KeyerTimeout
LOOP_BYTES OWN_BYTES PASS_BYTES R_CAP_BUF R_CAP_CFG R_CORESEL R_CR_COUNT R_CR_CTRL R_CTRL
R_ID R_IMEM_ADDR R_IMEM_DATA R_INBOX0 R_INBOX1 R_IRQEN R_IRQSRC R_LEVELS R_LOOP R_MCID
R_OUTBOX0 R_OUTBOX1 R_OWN R_PASS R_PC0 R_PC1 R_PINMODE R_REP_BUF R_REP_CFG R_STAT
SerialTransport SimTransport _pc_main bridge_xfer_reply bridge_xfer_request capture_cycles
capture_listing command decode_capture entries_from_wave expand_capture loop_byte main
parse_capture pass_byte run_sync selftest_all capture_report format_capture DECODERS
USAGE IDLE_DELTA""".split()


def test_keyerhost_keeps_every_name_after_the_split():
    """tools/keyerhost_pc.py's names are keyerhost's too (module __getattr__)."""
    import keyerhost as kh
    missing = [n for n in CALLER_NAMES if not hasattr(kh, n)]
    assert missing == []
    from keyerhost import SimTransport, decode_capture  # noqa: F401
    import keyerhost_pc
    assert kh.SimTransport is keyerhost_pc.SimTransport and kh.KeyerError is keyerhost_pc.KeyerError
    with pytest.raises(AttributeError):
        kh.no_such_name


def test_board_half_does_not_import_the_pc_half():
    with open(os.path.join(HERE, "keyerhost.py")) as f:
        tree = ast.parse(f.read())
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert not any("keyerhost_pc" in ast.dump(n) for n in top)


def test_board_half_imports_in_a_small_heap():
    """T50: the board compiles tools/keyerhost.py; the split brought the
    heap it needs on the 64-bit unix port from 295 KB to 157 KB."""
    need_micropython()
    import subprocess
    p = subprocess.run([MICROPY, "-X", "heapsize=192k", "-c",
                        "import sys; sys.path.insert(0, %r); import keyerhost; "
                        "print('keyerhost_pc' in sys.modules)" % HERE],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
    assert p.returncode == 0 and p.stdout.strip() == "False", p.stdout


def test_keyerhost_has_no_await_in_a_comprehension():
    """BUGS 140: MicroPython refuses `await` inside a comprehension (in
    its element, a condition or a later `for`)."""
    with open(os.path.join(HERE, "keyerhost.py")) as f:
        tree = ast.parse(f.read())
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            # the first `for`'s iterable is evaluated outside the
            # comprehension's own scope: an await there is fine (and used)
            first = node.generators[0]
            inside = [first.target] + first.ifs + node.generators[1:]
            inside += [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
            for part in inside:
                if any(isinstance(sub, ast.Await) for sub in ast.walk(part)):
                    bad.append(node.lineno)
    assert bad == [], "await inside a comprehension at line(s) %s" % bad


DOC = """text
```console
$ python3 tools/keyerhost.py id
id 0x4B version 4
$ mpremote connect list
/dev/ttyACM0 ...
>>> u.read()
b'Hello'
$ python3 tools/keyerhost.py capture listing
...
    1      522  TX rise
...
```
"""


def test_doc_checker_accepts_a_matching_transcript():
    t = ["$ python3 tools/keyerhost.py id\n", "id 0x4B version 4\n", ">>> time.sleep_ms(1)\n",
         ">>> u.read()\n", "b'Hello'\n", "$ python3 tools/keyerhost.py capture listing\n",
         "header\n", "    0        0  trigger\n", "    1      522  TX rise\n", "    2  idle\n"]
    assert dayone.check_doc(DOC, t) == []


def test_doc_checker_finds_a_changed_output_and_a_wrong_order():
    t = ["$ python3 tools/keyerhost.py id\n", "id 0x4B version 3\n",
         ">>> u.read()\n", "b'Hello'\n", "$ python3 tools/keyerhost.py capture listing\n",
         "    1      522  TX rise\n"]
    p = dayone.check_doc(DOC, t)
    assert len(p) == 1 and "id" in p[0] and "version 3" in p[0], p
    t2 = [">>> u.read()\n", "b'Hello'\n", "$ python3 tools/keyerhost.py id\n", "id 0x4B version 4\n",
          "$ python3 tools/keyerhost.py capture listing\n", "    1      522  TX rise\n"]
    p = dayone.check_doc(DOC, t2)
    assert len(p) == 1 and "u.read()" in p[0], p


def test_day_one_doc_has_console_blocks():
    with open(os.path.join(os.path.dirname(HERE), "docs", "DAY_ONE.md")) as f:
        entries = dayone.doc_entries(f.read())
    cmds = [c for c, _ in entries if c.startswith(dayone.CHECKED)]
    assert "$ python3 tools/keyerhost.py selftest" in cmds
    assert len(cmds) > 30


def test_boot_under_micropython():
    need_micropython()
    assert dayone.main(["--micropython", MICROPY, "--only", "boot"]) == 0


def _board():
    chip = dayone.chipmod.DemoBoardChip()
    return chip, dayone.BoardProcess(chip, MICROPY)


def test_emulated_board_flags_a_transaction_before_a_reset():
    """Select and clock the project but never reset it with the clock
    running, then talk to it: the emulated board reports it."""
    need_micropython()
    chip, b = _board()
    try:
        st, out = b.exec("import keyerhost\n"
                         "from ttboard.demoboard import DemoBoard\n"
                         "t = keyerhost.BoardTransport()\n"
                         "tt = DemoBoard.get()\n"
                         "tt.shuttle.tt_um_ahan17x_keyer.enable()\n"
                         "print(keyerhost.run_sync(keyerhost.KeyerHost(t).id()))")
    finally:
        b.close()
    assert st == 0, out
    assert any("before the chip saw a clocked reset" in e for e in chip.errors), chip.errors


def test_emulated_board_flags_a_reset_released_with_csn_low():
    need_micropython()
    chip, b = _board()
    try:
        st, out = b.exec("from machine import Pin\n"
                         "import time\n"
                         "from ttboard.demoboard import DemoBoard\n"
                         "csn = Pin(19, Pin.OUT, value=0)\n"
                         "tt = DemoBoard.get()\n"
                         "tt.shuttle.tt_um_ahan17x_keyer.enable()\n"
                         "tt.reset_project(True)\n"
                         "time.sleep_us(1)\n"
                         "tt.reset_project(False)\n")
    finally:
        b.close()
    assert st == 0, out
    assert any("CS_n low" in e for e in chip.errors), chip.errors
