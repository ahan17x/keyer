# Keyer judged by outside software (F-021)

Everything on this page is a **simulation of the frozen chip**: the RTL of
`rtl-freeze` = `keyer-s5` and, where stated, the gate-level netlist of gds
run 51012864700. No real cable, network card, USB port or analyser was
involved (the FPGA runs with a real USB host and a real Ethernet port are
`docs/BENCH.md` 8.12 and 8.16). The judges are programs this project did not write: TShark,
scapy, the Linux kernel's network stack with iputils `ping` and `arping`,
TinyUSB and the usbhostslave Verilog core. The glue between them and the
chip's pins is ours. Each section says which part is ours.

Every chip run goes through the pads only. Except for the USB run, the
golden model (`tools/keyersim_n.py`, the whole chip: three tiles, a
512-word tile 0) runs in lockstep and its pads are compared with the
design's on every cycle. The clock is 60 MHz (16.667 ns).

| | Firmware | Outside judge | Ours | Result |
|---|---|---|---|---|
| 1. 10BASE-T transmit | `fw/eth_10bt_tx.s` | TShark 4.2.2 on GitHub (5.0.1 locally), with its FCS check on; scapy builds the expected frames | the Manchester decoder and the pcap writer (`tools/peers_eth.py`) | **pass**, RTL and gate level, 64 to 1474 bytes |
| 2. 10BASE-T receive | `fw/eth_10bt_echo.s` | scapy builds the frames and their FCS; TShark dissects the echo | the Manchester encoder with clock offset and jitter (`tools/peers_eth.py`) | **pass** at nominal timing and at +-100 ppm; **fail** at the standard's +-13.5 ns jitter (FB-039). The jitter limit is 8 ns on each edge (20,000 frames a point, `docs/RX_TOLERANCE.md`), against the standard's 13.5 ns (section 2's sweep) |
| 3. ARP and ping | `fw/eth_10bt_arp_ping.s` (new, written blind) | scapy's `answers()` and checksums; TShark; the Linux kernel through a TAP device, with iputils `arping` and `ping` | the bridge between the TAP and the simulated wire (`test/test_peers_net.py`) | **pass** with at most 4 ns of jitter on the frames Keyer receives: ARP and pings of 0 and 8 data bytes answered; no 56-byte reply, by design. The receiver's jitter limit is 8 ns on each edge, against the standard's 13.5 ns (section 2) |
| 4. USB low speed | `fw/usb_hid_keyboard.s` | TinyUSB 0.21.0's host stack (enumeration, HID) over usbhostslave 2.2's host core (the packet layer) | TinyUSB's host controller driver for the core (`test/peers_usb/hcd_sim.c`), the register driver and the cable | **pass**: enumerated to the end and the key report read, RTL and gate level |

Independence. The encoder, decoder and judges were written by agents that
did not read the firmware, this project's own protocol models
(`tools/protomodels_eth_10bt.py`, `tools/protomodels_usb_host.py`),
the tests that use them, `docs/SEMANTICS.md` or `src/`. They were given
only the firmware's pins and host interface. The ARP and ping firmware was
written by a separate agent from a task sheet alone, and that agent never
saw the judge. Every external fact used is a row in
`docs/FACTS_PROTOCOLS.md` (PE, PU and PR rows), each from a copy fetched
on 2026-12-24. IEEE 802.3 itself could not be fetched, so every 802.3
figure comes from a secondary restatement and is marked as such there.

## 1. 10BASE-T transmit

Keyer runs `fw/eth_10bt_tx.s` and is given one 16-byte block per frame.
`tools/peers_eth.py` decodes TX+ and TX- (uio0, uio1) into frames and
writes them to a pcap file (LINKTYPE_ETHERNET, with the FCS). TShark
dissects the file with `eth.check_fcs` on. A frame passes when:
- TShark parses it and marks its FCS good;
- its bytes equal the frame scapy builds from the firmware's documented
  format;
- the outbox returns the command byte.

peers_eth 51524977155, on fw 146f58e:

| Test | Frames (bytes, FCS included) | RTL | Gate level |
|---|---|---|---|
| test_tx_min | 64, 64, 64 | pass | pass |
| test_tx_k1_k2 | 118, then 221 staged while the first is on the wire | pass | pass |
| test_tx_k7 | 700 | pass | pass |
| test_tx_k15_n0 | 1459 | pass | pass |
| test_tx_max | 1474 | pass | pass |

- **Wire timing.** Every zero crossing is on the decoder's fitted grid
  (largest deviation 0.0 ns). The bit rate is -20 ppm: the testbench's
  clock is 16.667 ns, not 16.6667 ns. The start-of-idle tail is 300 ns,
  and frames are 10.9 to 11.0 us apart.
- **Maximum length.** The 802.3 maximum is 1518 bytes. This firmware's
  host interface reaches 1474: 15 staged bytes plus at most 15 blocks of
  96. So 1518 is not tested on the chip. The judge's own round trip
  (scapy to encoder to decoder to TShark) is tested at 1518 in
  `tools/test_peers_eth.py`.
- **No link pulses.** No test runs for 16 ms of chip time, so none were
  seen.

## 2. 10BASE-T receive

Keyer runs `fw/eth_10bt_echo.s`. scapy builds each frame with a valid FCS.
`tools/peers_eth.py` encodes it into a line waveform with a clock offset
and jitter. That waveform is sampled at each 60 MHz clock edge, the way a
synchronous input sees it, and drives ui3, standing in for the
comparator's output. "The bytes Keyer hands the host" are checked three
ways:
- the outbox status per frame: 1 echoed, 2 FCS bad, 3 not captured whole;
- the captured words, read back over SPI from word 64: each holds one
  byte, with the FCS included;
- the echo on TX, decoded and dissected by TShark.

Limits used (PE rows):
- **Jitter:** +-13.5 ns per zero crossing. Source: UNH-IOL's restatement
  of IEEE 802.3-2008 14.3.1.3.1, which is secondary; UNH says it does not
  currently run that test.
- **Clock offset:** +-100 ppm. Unverified for 10BASE-T; the source is a
  generic Ethernet statement in a clock datasheet.

Every pass in this table is at no jitter. The receiver's jitter limit is
8 ns on each edge, against the standard's 13.5 ns: below the table.

| Test | What is sent | RTL | Gate level |
|---|---|---|---|
| test_rx_good_small | 64 and 100 bytes | pass | pass |
| test_rx_good_300 | 300 bytes | pass | pass |
| test_rx_good_448 | 448 bytes (the buffer's length) | pass | pass |
| test_rx_too_long | 449 bytes: status 3, no echo, the first 448 bytes in memory | pass | pass |
| test_rx_bad_fcs | two frames with a bad FCS, then a good one: statuses 2, 2, 1 | pass | pass |
| test_rx_ppm_plus | 448 bytes at +100 ppm | pass | pass |
| test_rx_ppm_minus | 448 bytes at -100 ppm | pass | pass |
| test_rx_jitter_alternate | 256 bytes, crossings alternately +13.5 and -13.5 ns | **fail**: no status, no echo | **fail** |
| test_rx_jitter_random | two 256-byte frames, uniform +-13.5 ns | **fail**: status 2 seven and three times, no echo | **fail** |
| test_rx_jitter_ppm | two 256-byte frames: uniform +-13.5 ns at +100 ppm, alternating +-13.5 ns at -100 ppm | **fail**: status 2 four times and once, no echo | **fail** |

**The receiver does not meet the standard's jitter allowance (FB-039).**
**The jitter limit is 8 ns on each edge, against the standard's 13.5
ns.** The figure is the hardware session's, from 20,000 64-byte frames a
point on the frozen receiver (`docs/RX_TOLERANCE.md`, on `master`): none
lost at 8 ns, 404 at 8.5 ns, 1,602 at 9 ns. This page said 9 ns until
2026-12-27, from the sweep below, which has three frames a point and so
reads the limit too high: at 9 ns it lost none. The sweeps report frames
received; they are not pass/fail tests. Three 64-byte frames at each
jitter, on the RTL:

| Jitter (ns) | 0 | 4 | 8 | 9 | 10 | 11 | 12 | 13.5 | 15 | 16 | 18 | 20 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| uniform in +-j | 3 | 3 | 3 | 3 | 3 | 2 | 1 | 1 | 1 | 0 | 0 | 0 |
| +j or -j at random | 3 | 3 | 3 | 3 | 2 | 2 | 1 | 1 | 1 | 0 | 0 | 0 |
| alternately +j and -j | 3 | 3 | 3 | 3 | 2 | 2 | 1 | 1 | 1 | 0 | 0 | 0 |

- **Where it fails.** In this sweep every frame is received up to 9 ns,
  the first losses come at 10 ns, and none are received from 16 ns. With
  20,000 frames a point the first losses are at 8.5 ns
  (`docs/RX_TOLERANCE.md`).
- **Why.** The frozen receiver samples three times a half-bit and
  tolerates about one clock cycle of edge displacement. The same line,
  sampled at 60 MHz by the outside decoder, gave 14 to 16 frames of 16
  at 13.5 ns. So the 60 MHz clock alone does not forbid meeting the
  allowance; the frozen receiver's design does.
- **Status bytes under jitter.** When jitter makes the receiver lose
  lock, "one status byte per frame" does not hold. A frame it never locks
  onto gives no byte; a frame that loses lock gives several status-2
  bytes.
- **Not fixable.** The RTL is frozen, and firmware cannot change how the
  receiver samples.
- **The workflow's count.** peers_eth's `count` job requires these three
  tests to fail and every other test to pass (EXPECTED_FAIL, FB-039), so
  a change in either direction is flagged. Their jobs carry
  `continue-on-error`, so their red does not turn the run red; `count`
  decides. Run 51524977155 still used the first count, which wanted all
  to pass, so its `count` is red. The new rule, applied to that run's 36
  results, gives "36 of 36 results as expected (6 must fail, FB-039)", and
  peers_eth 51538658980 (ccef37d) ran it: `count` green.

## 3. ARP and ping over the simulated wire

**This is a simulation, not a real cable.** The Linux kernel's frames go
through a TAP device into the simulation, where `tools/peers_eth.py`
encodes them onto Keyer's receive pin. Keyer's replies are decoded from
its transmit pair and written back to the TAP.

`fw/eth_10bt_arp_ping.s` was written blind from a one-page task sheet, by
an agent that never saw the judge. It passed on its first hand-in.
- **Words:** 493 of tile 0's 512.
- **Addresses:** Keyer is 02:4b:45:59:45:52 / 10.42.0.2.
- **What it answers:** ARP requests for 10.42.0.2, and ICMP echo requests
  with 0 to 8 data bytes. Every other frame is ignored.
- **How the work is split:**
  - Thread 0 owns the serializer and the Ethernet and IP headers.
  - Thread 1 holds the ICMP identifier, sequence and data, and computes
    the ICMP checksum.
  - The threads signal each other through uo2 to uo7.

**Why at most 8 data bytes.** The default `ping` sends 56 data bytes and
gets no reply. The task sheet's analysis found it cannot be built on this
chip: fail reason `crc`, with `memory` behind it.
- Firmware has no instruction that reads program memory, so a reply must
  be rebuilt from 16 registers: eight per thread.
- The capture and replay engines could carry a longer payload, but the
  replay sends its bytes outside the CRC. The FCS the engine appends
  would then cover the headers alone.
- A bitwise CRC-32 in software might avoid that. It would need far more
  state than the registers hold, so the task asks for 0 to 8 bytes, and
  RFC 1122's "every echo request" is not met beyond that.

Judges:

| Job | What judges it | peers_net 51535344469 (fw e786171) |
|---|---|---|
| judge | `tools/peers/test_judge_eth_10bt_arp_ping.py` on the golden model: about 30 frames per exchange, at +100 and -100 ppm with 4 ns jitter, and once with neither. scapy dissects each reply and checks `answers()` and every checksum; TShark checks the FCS. It also checks the outbox codes, reply timing (12.4 us after the request), link pulses over 60 ms, a firmware that only halts (fails), and the planted faults | pass, 19 tests |
| rtl | `test/test_peers_net.py`, five cases on the RTL (answered, ignored, limits, +100 ppm, -100 ppm), judged the same way | pass, 5 of 5 |
| tap normal | Linux 7.0 (Ubuntu 24.04 runner, azure kernel), iputils 20240117 | pass |
| tap fault | the same, with one bit of every reply flipped on its way to the TAP | pass: no replies |

Jitter is 4 ns in these runs, not 13.5 ns, because of item 2's result
(FACTORY.md question 1, answered by Ahan: keep item 3, F-022). Every pass
in this section depends on Keyer receiving the request, so each holds
only inside the receiver's jitter limit: 8 ns on each edge (section 2),
against the standard's 13.5 ns.

Linux's own output in the normal run:

```
$ sudo -n arping -c 3 -w 400 -i 15 -I tap0 10.42.0.2
Unicast reply from 10.42.0.2 [02:4B:45:59:45:52]  3457.724ms
Unicast reply from 10.42.0.2 [02:4B:45:59:45:52]  11332.955ms
Unicast reply from 10.42.0.2 [02:4B:45:59:45:52]  8209.988ms
Sent 3 probes (2 broadcast(s))
Received 3 response(s)

$ sudo -n ping -n -c 3 -s 0 -i 15 -w 400 10.42.0.2
8 bytes from 10.42.0.2: icmp_seq=1 ttl=64
8 bytes from 10.42.0.2: icmp_seq=2 ttl=64
8 bytes from 10.42.0.2: icmp_seq=3 ttl=64
3 packets transmitted, 3 received, 0% packet loss, time 30194ms

$ sudo -n ping -n -c 3 -s 8 -i 15 -w 400 10.42.0.2
16 bytes from 10.42.0.2: icmp_seq=1 ttl=64
16 bytes from 10.42.0.2: icmp_seq=2 ttl=64
16 bytes from 10.42.0.2: icmp_seq=3 ttl=64
3 packets transmitted, 3 received, 0% packet loss, time 30009ms

$ sudo -n ping -n -c 2 -s 56 -i 15 -w 120 10.42.0.2
8 packets transmitted, 0 received, 100% packet loss, time 107175ms
```

Reading these figures:
- **The times are wall-clock times of the simulation.** A request and its
  reply take a few seconds of real time, because the RTL simulates about
  2,000 cycles a second. They are not network latencies. On the chip's
  own clock, a reply starts 12.4 us after the request ends.
- **The `-s 56` line.** ping was told to stop after two requests, but its
  120 s deadline expired first: it waits for replies, and keeps sending
  every 15 s until one comes. So it sent 8.

**What the Linux judge does not check (FB-040).** iputils 20240117 does
not reject an echo reply whose ICMP checksum is wrong. It computes the
check, then passes 0 in its place for an echo reply (ping/ping.c). Over
this TAP the kernel did not drop such a reply either. The first fault run
flipped a bit of the ICMP sequence number: Linux counted three replies,
which TShark marked as having bad checksums. The fault now flips the IP
TTL instead, which breaks the IP header checksum the kernel always
checks. The ICMP checksum is judged by scapy and TShark in the `judge`
and `rtl` jobs.

## 4. USB low speed

**The host.** TinyUSB 0.21.0's host stack does the enumeration and the HID
class requests:
- `src/host/usbh.c`, `src/class/hid/hid_host.c`, and the example
  application `examples/host/cdc_msc_hid/src/hid_app.c`;
- hathach/tinyusb, tag 0.21.0, commit dae3f9a3; MIT licence.

Underneath it, usbhostslave 2.2's `usbHost` core drives D+ and D- in the
same Verilog simulation as the chip. It handles SYNC, NRZI, bit stuffing,
CRC5 and CRC16, EOP, the timeouts and speed detection:
- by Steve Fielding, from the freecores mirror of OpenCores;
- commit 3508a22f; LGPL-2.1-or-later.

`scripts/peers_usb_fetch.sh` downloads both at those commits, checks their
sha256 and unpacks them outside git; neither is copied into this
repository.

**Ours:**
- `test/peers_usb/hcd_sim.c`, TinyUSB's host controller driver for the
  core: it splits transfers, keeps the data toggles, repeats NAKs and
  maps results. It never reads a descriptor.
- The cocotb driver of the core's registers.
- The cable: the 1.5 kOhm pull-up on D- and the host's pull-downs.
- The step table.

**The device.** Keyer runs `fw/usb_hid_keyboard.s` on tile 0: D+ on uio4,
D- on uio5, a boot keyboard with one key event, 'a', staged in the inbox.

peers_usb 51525101426, on fw efe0935, on the RTL. The same 13 steps pass
on the gate-level netlist: 6.50 ms simulated in 177 s on the RTL and
891 s at gate level.

| # | Step (TinyUSB's request) | Keyer's answer |
|---|---|---|
| 1 | bus reset (SE0, 205 us) | done |
| 2 | GET_DESCRIPTOR device, 8 bytes, address 0 | `12 01 00 02 00 00 00 08` |
| 3 | SET_ADDRESS 1 | ok |
| 4 | GET_DESCRIPTOR device, 18 bytes | VID 0x1209, PID 0x0001 |
| 5, 6 | GET_DESCRIPTOR string 0 (2, then 18 bytes) | STALL, as the firmware documents; TinyUSB goes on |
| 7 | GET_DESCRIPTOR configuration, 9 bytes | wTotalLength 34 |
| 8 | GET_DESCRIPTOR configuration, 34 bytes | one HID boot keyboard interface, EP 0x81, 8 bytes, interval 10 |
| 9 | SET_CONFIGURATION 1 | ok; TinyUSB: "Device configured" |
| 10 | SET_IDLE | ok |
| 11 | SET_PROTOCOL (boot) | ok |
| 12 | GET_DESCRIPTOR HID report, 63 bytes | TinyUSB's parser finds one keyboard report; "Enumeration complete: success = 1" |
| 13 | interrupt IN, EP1 | DATA0 `00 00 04 00 00 00 00 00`: the 'a' key; hid_app.c prints it |

Not exercised: SET_REPORT (the LED byte), GET_REPORT, GET_PROTOCOL and a
key release.

Limits of the harness:
- **Compressed waits.** TinyUSB's waits are scaled to 4 us of simulated
  time per host millisecond, so its 50 ms reset is 205 us of SE0. That is
  short of USB 2.0's 10 ms, though far longer than the 2.5 us after which
  a device may take SE0 as a reset.
- **No keep-alives.** No SOF or low-speed keep-alive is sent.
- **Our controller driver.** A real host controller may retry in
  hardware; ours keeps that logic in `hcd_sim.c`.
- **No lockstep.** The golden model does not run in lockstep here: 390,000
  cycles would take too long.

## 5. Planted faults: each outside judge can fail

| Judge | Fault | What the judge said | Run |
|---|---|---|---|
| TShark (FCS) | one bit of a frame flipped; the FCS changed; a frame cut short | FCS bad, or malformed | `tools/test_peers_eth.py` (22 tests; the `selfcheck` job of peers_eth) |
| our decoder, checked by TShark | TX+ and TX- swapped (inverted polarity) | no frame matches the expected bytes | the same |
| our encoder | jitter past 13.5 ns, or more than 100 ppm off | refused (LimitError), unless a sweep asks for it | the same |
| scapy | a reply with one bit flipped on the wire; a wrong ICMP identifier; a wrong IP checksum; a reply to a frame that must be ignored; a late reply | each rejected; `answers()` false where the identifier is wrong | `test_judge_eth_10bt_arp_ping.py`, self-checks |
| scapy | firmware that only halts | no replies; outbox wrong | the same |
| Linux arping | the last byte of the reply's tpa flipped | "Received 0 response(s)", exit 1 | peers_net `tap fault` |
| Linux ping | the reply's IP TTL flipped (IP header checksum bad) | "0 received", exit 1, at 0 and 8 data bytes | peers_net `tap fault` |
| usbHost and TinyUSB | the cable inverts the last bit before EOP of each data packet | usbHost: CRC_ERROR; TinyUSB retries three times, then "success = 0" | peers_usb `rtl crc` |
| usbHost and TinyUSB | tile 0 runs a program that only halts | usbHost: RX_TIME_OUT on every SETUP; "success = 0" | peers_usb `rtl nofw` |
| usbHost and TinyUSB | D+ and D- crossed in the cable | the device is seen as full speed, then timeouts; "success = 0" | peers_usb `rtl swap` |
| TinyUSB | wTotalLength of the configuration changed to 1024 between the core and TinyUSB | "process_enumeration 2059: ASSERT FAILED"; not mounted | peers_usb `rtl badlen` |

The badlen fault is applied in our harness, not in the firmware: its
author could not read the firmware to find the descriptor's bytes. It
tests TinyUSB's check, not usbHost's.

## 6. Commands

Self-checks (scapy and TShark installed; they skip cleanly without them):

```sh
python -m pytest tools/test_peers_eth.py tools/test_peers_usb.py -q
python -m pytest tools/peers/test_judge_eth_10bt_arp_ping.py -q
```

On the chip, from `test/` (one case per process; this Mac's make 3.81 needs
`PATH=$PWD/../.venv/bin:$PATH` in front):

```sh
make NCORES=3 MEM512=1 KEYER_CLK_PS=16667 SIM_BUILD=sim_build/peers_eth \
     COCOTB_TEST_MODULES=test_peers_eth COCOTB_TEST_FILTER='test_tx_max$'
make NCORES=3 MEM512=1 KEYER_CLK_PS=16667 SIM_BUILD=sim_build/peers_net \
     COCOTB_TEST_MODULES=test_peers_net COCOTB_TEST_FILTER='test_net_answered$'
bash ../scripts/peers_usb_fetch.sh && make -f peers_usb.mk [PEERS_USB_CASE=crc|nofw|swap|badlen] [GATES=yes]
```

The gate-level runs add `GATES=yes`, with the netlist in
`test/gate_level_netlist.v`. On GitHub, a push whose head commit message
holds `[peers]` runs all three workflows; `[peers-eth]`, `[peers-usb]` or
`[peers-net]` runs one. The TAP run needs Linux and sudo:
`.github/workflows/peers_net.yaml` shows the setup.

## 7. Limits, in one place

- **Simulation.** All of this is simulation: no cable, PHY, magnetics,
  comparator or USB port. The RTL is the frozen tree, and the netlist is
  gds run 51012864700's. The pads and the board are not modelled (see
  `docs/LATENCY.md`).
- **Ethernet.**
  - Receive fails at the standard's jitter allowance (FB-039). The
    jitter limit is 8 ns on each edge, against the standard's 13.5 ns
    (`docs/RX_TOLERANCE.md` on `master`, 20,000 frames a point: none lost
    at 8 ns, 404 at 8.5 ns). Section 2's own sweep, three 64-byte frames
    a step on the RTL, lost none up to 9 ns and reads it too high.
  - Transmit reaches 1474 bytes, not 1518.
  - Link pulses are judged only in the ARP and ping run, on the golden
    model.
  - Each IEEE 802.3 figure is from a secondary source.
- **ARP and ping.**
  - Pings of 0 to 8 data bytes only.
  - Jitter of 4 ns, not 13.5. The requests are received through the
    same receiver, whose jitter limit is 8 ns on each edge against the
    standard's 13.5 ns.
  - The Linux judge does not check the ICMP checksum (FB-040).
- **USB.**
  - Compressed waits and no keep-alives.
  - The host controller driver is ours.
  - Four requests are not exercised.
- **Untested.** Anything a test does not send is untested.
