"""pytest for tools/keytiming.py, the static timing check of
`keyerasm.py --check-timing`: slot counts on small programs written for
the purpose, every status, the annotations, a comparison with what the
golden model actually executes, and the firmware in fw/ (no fault)."""

import glob
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyer_isa as isa  # noqa: E402
import keyerasm  # noqa: E402
import keyersim  # noqa: E402
import keytiming as kt  # noqa: E402

FW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fw")


def check(src, symbols=None):
    """{source line of the WAITD: its worst Result}, the program, the report."""
    words, _, _, lines = keyerasm.assemble_lines(src, symbols=symbols)
    prog, results = kt.analyse(words, lines)
    text, faults = kt.report(prog, results, verbose=True)
    return {prog.line[r.waitd]: r for r in kt.worst(results) if r.waitd is not None}, text, faults


def test_straight_line_and_budget():
    r, text, faults = check("""
        ldi   r1, 20
        sett  r1
        waitd 1             ; line 4: the slot after the SETT
        nop
        nop
        waitd 2             ; line 7: three slots after the first WAITD
        halt
    """)
    assert (r[4].slots, r[4].budget, r[4].status) == (1, 10, "ok")
    assert (r[7].slots, r[7].budget, r[7].status) == (3, 20, "ok")
    assert faults == 0 and "2 WAITD checked, 0 faults" in text


def test_late_and_exit_status(tmp_path, capsys):
    src = """
        ldi   r1, 6
        sett  r1
    loop:
        waitd 1
        nop
        nop
        nop
        bra   loop          ; five slots from WAITD to WAITD, three fit in a period of 6
    """
    r, text, faults = check(src)
    assert (r[5].slots, r[5].budget, r[5].status) == (5, 3, "LATE") and faults == 1
    f = tmp_path / "late.s"
    f.write_text(src)
    assert keyerasm.main([str(f), "--check-timing"]) == 1
    assert "LATE" in capsys.readouterr().out
    f.write_text(src.replace("ldi   r1, 6", "ldi   r1, 10"))
    assert keyerasm.main([str(f), "--check-timing"]) == 0


def test_djnz_constant_gives_the_loop_bound():
    r, _, faults = check("""
        ldi   r1, 100
        sett  r1
        waitd 1
        ldi   r2, 7
    spin:
        nop
        djnz  r2, spin      ; 7 times round: 14 slots
        waitd 1             ; line 9: LDI + 14 + this = 16
        halt
    """)
    assert (r[9].slots, r[9].status) == (16, "ok") and faults == 0


def test_delay_costs_its_slots_and_calls_are_followed():
    r, _, _ = check("""
        ldi   r1, 200
        sett  r1
        waitd 1
        call  sub           ; 1
        call  sub           ; 1
        waitd 1             ; line 7: 2 calls + 2 * (DELAY 9 = 10, RET = 1) + this = 25
        halt
    sub:
        delay 9
        ret
    """)
    assert r[7].slots == 25


def test_unbounded_loop_needs_a_bound():
    src = """
        ldi   r1, 100
        sett  r1
        waitd 1
    poll:
        inr   r0, ui3
        bne   poll%s
        waitd 1             ; line 8
        halt
    """
    r, text, faults = check(src % "")
    assert r[8].status == "UNBOUNDED" and r[8].slots is None and faults == 1
    assert "no bound: the loop at line 7" in text
    r, _, faults = check(src % "          ; bound 4")
    # taken 4 times: 5 passes of INR, BNE, then the WAITD
    assert (r[8].slots, r[8].status) == (11, "ok") and faults == 0
    # a DJNZ whose count is not a constant
    src = """
        ldi   r1, 100
        sett  r1
        pop   r2
        waitd 1
    again:
        nop
        djnz  r2, again%s
        waitd 1             ; line 9
        halt
    """
    assert check(src % "")[0][9].status == "UNBOUNDED"
    assert check(src % "    ; bound 3")[0][9].slots == 2 * 4 + 1


def test_setd_anchor_budgets():
    src = """
        ldi   r1, 10
        sett  r1
        pop   r0
        setd  %d
        %s
        waitd %d            ; line 7
        halt
    """
    # SETD 2, WAITD 1: 3 ticks, at least 2: 15 slots, 10 if the phase is against it
    r = check(src % (2, "delay 7", 1))[0][7]
    assert (r.slots, r.budget, r.budget_min, r.status) == (9, 15, 10, "ok")
    r = check(src % (2, "delay 11", 1))[0][7]
    assert (r.slots, r.status) == (13, "MARGIN")
    r = check(src % (2, "delay 20", 1))[0][7]
    assert (r.slots, r.status) == (22, "LATE")
    # SETD 0 directly before WAITD 1 waits 0 to 1 tick by design
    r = check(src % (0, "nop", 1))[0][7]
    assert (r.slots, r.budget, r.budget_min, r.status) == (2, 5, 0, "ok")


def test_blocking_instruction_is_named_and_can_be_waived():
    src = """
        ldi   r1, 50
        sett  r1
        waitd 1
        wt1   ui3
        waitd 1%s
        halt
    """
    r, text, faults = check(src % "")
    assert (r[6].status, r[6].slots, faults) == ("WAITS", 2, 1) and "waits at line 5 (wt1 ui3)" in text
    r, text, faults = check(src % "         ; timing: the peer holds the line at most a bit time")
    assert r[6].status == "WAITS" and faults == 0
    assert "WAITS (waived)" in text and "waiver: the peer holds the line at most a bit time" in text


def test_a_waiver_for_a_wait_does_not_cover_lateness():
    """A waiver written for a blocking instruction must not hide a path that
    is too long (fw/spi_master.s at SPI_HALF = 10 did, BUGS 55): LATE is
    waived only by a reason that says "late"."""
    src = """
        ldi   r1, 8
        sett  r1
        waitd 1
        push  r4
        nop
        nop
        nop
        nop
        waitd 1%s
        halt
    """
    late = [x for x in check(src % "")[0].values() if x.status == "LATE"]
    assert late and late[0].slots > late[0].budget
    r, text, faults = check(src % "         ; timing: PUSH blocks only while the outbox is full")
    assert faults == 1 and "LATE (waived)" not in text and "does not mention lateness" in text
    r, text, faults = check(src % "         ; timing: always one slot late at this period, by design")
    assert faults == 0 and "LATE (waived)" in text


def test_unknown_period_reports_the_period_needed():
    r, text, faults = check("""
        pop   r1
        sett  r1
    loop:
        waitd 1
        nop
        nop
        bra   loop
    """)
    assert (r[5].slots, r[5].period, r[5].status, r[5].need) == (4, None, "period?", 8) and faults == 0
    assert "on time for a period of at least 8 cycles" in text


def test_flags_prune_and_jmpr_follows_loaded_labels():
    r, _, _ = check("""
        ldi   r1, 100
        sett  r1
        waitd 1
        ldi   r0, 3
        cmpi  r0, 3
        bne   slow          ; never taken: Z is known
        ldi   r5, fast
        jmpr  r5
    slow:
        delay 40
    fast:
        waitd 1             ; line 13
        halt
    """)
    assert r[13].slots == 6
    # an unknown register: every label loaded into that register
    r, _, _ = check("""
        ldi   r1, 100
        sett  r1
        pop   r0
        cmpi  r0, 0
        ldi   r5, a
        beq   go
        ldi   r5, b
    go: waitd 1
        jmpr  r5
    a:  delay 3
    b:  waitd 1             ; line 12: JMPR, DELAY 3 (4 slots), this
        halt
    """)
    assert r[12].slots == 6


# ---------------------------------------------------------------- against the golden model

def _observed(src, symbols, cycles, feed=()):
    """Run thread 0 on the golden model and measure, for every WAITD, the
    largest number of slots from the completion of the previous deadline
    instruction to the WAITD's first evaluation. {address: slots}."""
    words, _, _, lines = keyerasm.assemble_lines(src, symbols=symbols)
    m = keyersim.Machine(trace=True)
    m.load(keyerasm.to_list(words))
    for b in feed:
        m.host_inbox_push(0, b)
    m.host_run(0, True)
    m.run(cycles)
    worst, anchor_cycle, waiting = {}, None, None
    for rec in m.trace:
        if rec.tid != 0:
            continue
        ins, _ = isa.decode(rec.word)
        name = ins.name if ins else None
        if name == "WAITD" and anchor_cycle is not None and waiting != rec.pc:
            n = (rec.cycle - anchor_cycle) // 2
            worst[rec.pc] = max(worst.get(rec.pc, 0), n)
            waiting = rec.pc                      # later evaluations of a blocked WAITD are not first ones
        if name in kt.ANCHORS and rec.done:
            anchor_cycle, waiting = rec.cycle, None
    return worst, words, lines


@pytest.mark.parametrize("name,symbols,feed", [
    ("uart.s", {"BAUD_DIV": 40}, [0x55, 0xA3, 0x00]),
    ("spi_master.s", {}, [2, 0x12, 0x34]),
    ("ws2812.s", {}, [2, 0, 0xF0, 0x0F]),
])
def test_static_bound_covers_what_the_model_executes(name, symbols, feed):
    """The static count is an upper bound on what runs, and for these
    programs' bit loops it is exact."""
    src = open(os.path.join(FW, name)).read()
    seen, words, lines = _observed(src, symbols, 6000, feed)
    prog, results = kt.analyse(words, lines)
    static = {r.waitd: r for r in kt.worst(results) if r.waitd is not None}
    assert seen, "the program never reached a WAITD"
    for pc, n in seen.items():
        assert static[pc].slots is not None and n <= static[pc].slots, (prog.line[pc], n, static[pc].slots)
    assert any(n == static[pc].slots for pc, n in seen.items())


# Clocks a firmware cannot run at: it refuses to assemble there (.assert)
# and the timing check is skipped with the reason (D-063).
CANNOT = {("eth_10bt_tx.s", 50_000_000): "10BASE-T needs a 50 ns half-bit: 2.5 cycles at 50 MHz",
          ("eth_10bt_echo.s", 50_000_000): "10BASE-T receive is written for T = 3 at 60 MHz (SEMANTICS 15.9 b)",
          ("eth_10bt_arp_ping.s", 50_000_000): "10BASE-T receive at T = 3 needs 60 MHz (F-021 item 3, its TASK.md)"}

# Programs with a WAITD that is late by design at every clock, with a waiver
# that says so; nothing else in them may be late.
LATE_BY_DESIGN = {
    "can.s": "the error record's pad runs inside the error flag and may lengthen it: "
             "docs/outside_cores.md B14, FACTS_PROTOCOLS OC11, test_fw_can's longest pad",
}


# Programs that fail since BUGS 162 and 163 (computed jumps whose targets
# the check cannot bound; every unreferenced label an entry), until the
# firmware session changes them: the JMPR lines expected to fail, and
# nothing else. A program that changes fails here: update or remove its row.
PENDING = {
    # emptied 2026-12-22 by the firmware session (F-016 4): i2c_slave.s:194,
    # usb_hid_keyboard.s:372 and usb_ls_device.s:217, :320 carry `; timing:`
    # reasons that tools/test_jmpr_waivers.py keeps true
}


def _pending(name, rc, out):
    """For a PENDING program: exactly its JMPR faults, then xfail."""
    faults = sorted(ln.split(":")[0].replace("JMPR", "", 1).strip()
                    for ln in out.splitlines() if ln.startswith("  JMPR  "))
    assert rc == 1 and faults == PENDING[name], out
    assert "LATE  " not in out and "UNBOUNDED" not in out and "LIMIT" not in out, out
    pytest.xfail("BUGS 162/163: JMPR targets not bounded, %s (the firmware session)" % ", ".join(faults))


@pytest.mark.parametrize("clk", [None, 50_000_000, 60_000_000])
@pytest.mark.parametrize("path", sorted(glob.glob(os.path.join(FW, "*.s"))))
def test_firmware_has_no_timing_fault(path, clk, capsys):
    """At the source's own CLK_HZ (None) and at D-063's two clocks."""
    reason = CANNOT.get((os.path.basename(path), clk))
    argv = [path, "--check-timing"] + ([] if clk is None else ["-D", "CLK_HZ=%d" % clk])
    if reason:
        assert keyerasm.main(argv) == 1
        pytest.skip(reason)
    rc = keyerasm.main(argv)
    if os.path.basename(path) in PENDING:
        _pending(os.path.basename(path), rc, capsys.readouterr().out)
    assert rc == 0, capsys.readouterr().out
    out = capsys.readouterr().out
    if os.path.basename(path) in LATE_BY_DESIGN:
        assert out.count("LATE (waived)") == 1, out
        out = out.replace("LATE (waived)", "")
    assert "LATE" not in out and "UNBOUNDED" not in out and "LIMIT" not in out


# The smallest divider each program's header supports (HANDOFF task 4 of
# session 7: the check used to run at the defaults only). `late` lists the
# programs in which a WAITD is knowingly late there, with a waiver that
# says so; everywhere else nothing may be late.
SMALLEST = [
    ("uart.s", {"BAUD_DIV": 12}, False),
    ("spi_master.s", {"SPI_HALF": 10}, True),         # the wait before CS_n rises: BUGS 55
    ("spi_master.s", {"SPI_HALF": 12}, False),
    ("i2c_master.s", {"I2C_Q": 30}, False),           # the old thirds: 403 kHz at 50 MHz
    ("i2c_master.s", {"I2C_HZ": 400_000}, False),                         # Fast-mode at 60 MHz: 150 cycles
    ("i2c_master.s", {"CLK_HZ": 50_000_000, "I2C_HZ": 400_000}, False),   # and at 50 MHz: 126 cycles
    ("spi_slave.s", {"SPI_MODE": 1}, False),          # no divider: each clock mode's own loop
    ("spi_slave.s", {"SPI_MODE": 2}, False),
    ("spi_slave.s", {"SPI_MODE": 3}, False),
    ("jtag_master.s", {"JTAG_HALF": 18}, False),
    ("swd.s", {"SWD_HALF": 12}, False),
    ("ps2_host.s", {"PS2_TICK": 2500}, False),        # 50 us at 50 MHz: the device's longest CLK low
    ("ws2812.s", {"WS_T0H": 6, "WS_T1H": 10, "WS_BIT": 26}, False),
    ("usb_ls_device.s", {"CLK_HZ": 24_000_000}, False),   # BITT 16
    ("eth_10bt_tx.s", {"CLK_HZ": 20_000_000}, False),     # SYMT 1
]


@pytest.mark.parametrize("name,symbols,late", SMALLEST)
def test_firmware_has_no_timing_fault_at_its_smallest_divider(name, symbols, late, capsys):
    argv = [os.path.join(FW, name), "--check-timing"]
    for k, v in symbols.items():
        argv += ["-D", "%s=%d" % (k, v)]
    rc = keyerasm.main(argv)
    if name in PENDING:
        _pending(name, rc, capsys.readouterr().out)
    assert rc == 0, capsys.readouterr().out
    out = capsys.readouterr().out
    assert "UNBOUNDED" not in out and "LIMIT" not in out
    assert ("LATE (waived)" in out) == late and "LATE  " not in out.replace("LATE (waived)", ""), out


@pytest.mark.parametrize("name,symbols", [
    ("swd.s", {"SWD_HALF": 11}),                                   # one below the header's minimum
    ("ws2812.s", {"WS_T0H": 11, "WS_T1H": 22, "WS_BIT": 34}),      # WS_BIT - WS_T1H under 16
])
def test_below_the_smallest_divider_is_a_fault(name, symbols, capsys):
    """Controls for the table above: a setting the header rules out is
    reported, also where the late WAITD carries a waiver for something else
    (ws2812.s: the POPT waiver)."""
    argv = [os.path.join(FW, name), "--check-timing"]
    for k, v in symbols.items():
        argv += ["-D", "%s=%d" % (k, v)]
    assert keyerasm.main(argv) == 1
    assert "LATE" in capsys.readouterr().out


def test_check_timing_also_writes_hex_and_listing(tmp_path, capsys):
    """QA C1: the README's command `keyerasm.py fw/uart.s -l X --check-timing`
    printed the timing report and wrote no listing. Both files and the
    report now come from one command, with the check's exit status."""
    lst, hx = tmp_path / "uart.lst", tmp_path / "uart.hex"
    rc = keyerasm.main([os.path.join(FW, "uart.s"), "-l", str(lst), "-o", str(hx), "--check-timing"])
    assert rc == 0
    assert "Symbols:" in lst.read_text()
    assert hx.read_text().count("\n") >= keyerasm.IMEM_WORDS
    assert "WAITD" in capsys.readouterr().out
