# SPDX-License-Identifier: Apache-2.0
"""Pair 8 (docs/outside_cores.md): alexforencich's verilog-uart `uart` and
Keyer's fw/uart.s (tile 0), 8N1 at 115200 baud, both clocked at 50 MHz.

Part A: twenty transfers in each direction, run full duplex (transfer i of
each direction starts at the same time). A transfer is 1 to 4 bytes, the
length and the bytes from the seeded generator. Keyer to core: the host
pushes the bytes into inbox 0 (thread 0 sends them on uo2), the core's
AXI-stream output (tready held 1) delivers them. Core to Keyer: the test
offers the bytes on the core's AXI-stream input (valid/ready), thread 1
receives them on ui3 into outbox 1, the host reads them. Pass: every
transfer completes, the bytes match, the core's frame and overrun error
strobes never fire (fw/uart.s has no error report: its framing check
pushes the byte regardless, see the header).
"""
import cocotb
from cocotb.triggers import ClockCycles, RisingEdge

import outside as o

PAIR = "8_uart_af"
BIT = 434                                  # Keyer's BAUD_DIV at 50 MHz


async def axis_send(dut, data):
    """The core's s_axis: one byte per valid/ready handshake."""
    for b in data:
        dut.s_tdata.value = b
        dut.s_tvalid.value = 1
        while True:
            await RisingEdge(dut.clk)
            if int(dut.s_tready.value):    # sampled at this edge: the handshake happened
                break
        dut.s_tvalid.value = 0


@cocotb.test(timeout_time=100, timeout_unit="ms")
async def test_uart_af(dut):
    async def body(rec):
        r = o.rng()
        dut.s_tvalid.value = 0
        dut.s_tdata.value = 0
        host = await o.start(dut)
        prog, syms = o.assemble("uart.s")
        assert syms["BAUD_DIV"] == BIT, syms["BAUD_DIV"]
        await host.load_program(prog)
        await host.set_pc(1, syms["rx_init"])
        await host.run(0b11)
        await ClockCycles(dut.clk, 50)     # thread 0 has set TX high (fw/uart.s: idles high once started)
        assert int(dut.uo_out.value[2]) == 1
        await o.release_core(dut)
        core_rx = []
        cocotb.start_soon(o.watch_strobe(dut.m_tvalid, dut.m_tdata, core_rx))

        sent = 0
        for i in range(o.TRANSFERS):
            k2c = [r.randrange(256) for _ in range(r.randint(1, 4))]
            c2k = [r.randrange(256) for _ in range(r.randint(1, 4))]
            sender = cocotb.start_soon(axis_send(dut, c2k))
            base = len(core_rx)
            sent += len(k2c)
            await host.push(0, k2c)
            limit = (max(len(k2c), len(c2k)) + 3) * 10 * BIT
            # fw/uart.s marks its stream (termios PARMRK): a data byte 0xFF arrives as 0xFF 0xFF
            want = [b for x in c2k for b in ([x, x] if x == 0xFF else [x])]
            got = await host.pop(1, len(want), wait=True)
            await o.until(dut, lambda: len(core_rx) >= base + len(k2c), limit, what="the core to receive")
            await sender
            assert got == want, "transfer %d core->Keyer: sent %s, Keyer got %s" % (i, c2k, got)
            rec.ok("core->Keyer")
            assert core_rx[base:] == k2c, "transfer %d Keyer->core: sent %s, core got %s" % (i, k2c, core_rx[base:])
            rec.ok("Keyer->core")
            dut._log.info("transfer %d: Keyer->core %s, core->Keyer %s" % (
                i, bytes(k2c).hex(), bytes(c2k).hex()))
        await ClockCycles(dut.clk, 2 * 10 * BIT)          # nothing more arrives
        assert len(core_rx) == sent, "the core received %d bytes, %d were sent" % (len(core_rx), sent)
        extra = await host.pop(1)
        assert extra == [], "Keyer received bytes nobody sent: %s" % extra
        assert int(dut.n_frame_err.value) == 0, "the core reported %d framing errors" % int(dut.n_frame_err.value)
        assert int(dut.n_overrun_err.value) == 0, "the core reported %d overruns" % int(dut.n_overrun_err.value)
    await o.run_pair(dut, PAIR, body)
