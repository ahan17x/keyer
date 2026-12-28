# Sizing study (D-071)

Written 2026-12-16 (session 11) while the stage-0 hardening runs built.
Sections 1 and 2 are Claude's; sections 3 to 5 were gathered by a
read-only subagent from the repository (file:line references are to
branch `multi` at 654a36b) and checked where marked. Estimates are
labelled as such. Defaults taken from it are in section 6.

## 1. The 512 x 16 macro (FACTS I10)

From the IHP Open PDK `dev` at `5f23aff` (fetched 2026-12-16):

| | 256 x 16 (today) | 512 x 16 |
|---|---|---|
| Size | 236.8 x 118.78 um | **236.8 x 191.34 um** (the brief's figure confirmed) |
| Area | 28,127 um^2 | 45,309 um^2 (+17,182) |
| Pins | `A_ADDR[7:0]` ... | the same pins at the same positions, plus `A_ADDR[8]`, `A_BIST_ADDR[8]` |
| Clock to data out, slow / typ / fast | 5.06 / 3.02 / 1.86 ns | **6.31** / 3.77 / 2.32 ns |
| Leakage (datasheet; slow / fast / typ columns) | 327 / 117 / 49.5 nW | 653 / 235 / 99 nW |
| Metal4 OBS | 57 rectangles, 16 in the band at local y 39.085-45.205 | the same 57, the same band |
| Metal4 under the OBS in the GDS | none (57 of 57 empty) | **none (57 of 57 empty)**, `pdn_check.gds_empty_rects` |

- **pdn_check.** The method carries over unchanged: the band sits at the
  same local y, and PSM's shorts against it are against empty
  obstructions. With FS placement at y = 3.78 the band is at die y
  149.915 to 156.035 (3.78 + 191.34 - 45.205 to - 39.085).
- **Timing.** The slow corner's worst path starts at tile 0's SRAM (run
  49688109553, `max.rpt`: startpoint `tile0.u_tile.u_imem.u_sram`, slack
  +2.997 ns at 60 MHz). The 512 x 16 adds 1.25 ns of clock to out there:
  about +1.7 ns is left before the 9-bit PC's own cost. Stage 1 closes at
  60 MHz on paper; the hardening run decides.

## 2. Utilisation and floorplan with 512-word memories and stages 1 to 3

Method (estimates): Yosys area of the real design (D-062 study: N = 2
318,979 um^2, N = 3 476,146 um^2, typical liberty, macros black-boxed),
times the placed/synthesised ratio of run 49688109553 (468,513 / 318,979
= **1.469**, timing-repair buffers included), plus the macros; core area
1,208,170 um^2. Additions are estimated from cell areas in the CMOS5L
typical liberty (flop `dfrbp_1` 52.6 um^2, `mux2_1` 18.1, `xor2_1` 14.5):

| Addition | Where | Estimate (synthesised) |
|---|---|---|
| Stage 1: 9-bit PC x2, LR x2, fetch and host addresses, capture/replay bases, lengths and counts (about 14 flops and their logic) | per tile | 1,300 um^2 |
| Stage 2: PASS (14 bytes) and LOOP (5 bytes) stored whole, the 16-pin two-flop synchroniser (184 flops), the 14 source muxes and 5 loop muxes | chip | 15,000 um^2 |
| Stage 3a: programmable CRC (polynomial, init, xorout 32 bits each, width and reflect: about 104 flops; the update, masking and reflection logic) | per tile | 7,000 um^2 |
| Stage 3b: 10BASE-T receive (both-edge sampling, the frame-to-memory writer: about 25 flops) | per tile | 2,500 um^2 |
| Stage 3c: stuffing select | per tile | 800 um^2 |

| Design | Logic (synth) | Placed (x 1.469) | Macros | Utilisation |
|---|---|---|---|---|
| N = 2 today (256 words) | 318,979 | 468,513 (run) | 56,254 | **43.4%** (run 49688109553) |
| N = 3 today (256 words) | 476,146 | 699,459 | 84,381 | 64.9% (run 49688139810 will tell) |
| N = 2, 512 words, stages 1-3 | 357,179 | 524,700 | 90,619 | **50.9%** |
| N = 3, 512 words, stages 1-3 | 525,946 | 772,615 | 135,928 | **75.2%** |
| N = 3, 512 words, stages 1 and 2 only | 495,046 | 727,223 | 135,928 | 71.4% |

The bound is the merge rule and a gds job under 5 hours (D-071), not a
utilisation figure. The N = 3 run at about 65% is the first data point
for routability and run time at this density; `PL_TARGET_DENSITY_PCT`
must stay above the utilisation (74 on branch `n3`).

**Floorplan.** The die is 1724.16 x 710.64 um; every I/O pin is at the top
left (x 30 to 191). Each tile's SRAM goes under its own tile's logic
(D-068: the placer puts the logic where it likes, about x 354 for tile 0
and x 1010 for tile 1 at N = 2, and the SRAM must follow it). Three 512 x
16 macros along the bottom edge (y 3.78 to 195.12) take 710 um of the
1,724 um width, on the stripe grid x = 3.36 + 44.96 k. Their pins face up
(FS), toward the logic.

## 3. Program memory per firmware, and free opcode space

Commands:
```sh
for f in fw/*.s; do for c in 60000000 50000000; do
  $P tools/keyerasm.py $f -D CLK_HZ=$c -o /dev/null            # "N words (x% of 256)" on stderr
  $P tools/keyerasm.py $f -D CLK_HZ=$c --check-timing; echo rc=$?
done; done
```
`--check-timing` is a keyerasm option (keyerasm.py:338-339, 352-358; tools/keytiming.py). It prints "N WAITD checked, F faults" and exits 1 on a fault. "Words" is the number of addresses emitted (keyerasm.py:370). None of the files use `.word` fill.

Since this table was made: `i2c_master.s` is 117 words and `spi_slave.s`
91, with clock modes 0 to 3 (2026-12-26, docs/PROTOCOLS.md); their rows
here and in section 4 are the files of 2026-12-16.

| File | Words of 256, 60 MHz | 50 MHz | Address range | Threads | check-timing 60 / 50 MHz |
|---|---|---|---|---|---|
| can.s | **256 (100%)** | 256 | 0x00-0xFF | 2 (T0 bit engine, T1 feeder; can.s:3-4) | 16 WAITD, 0 faults / 0 |
| capture_demo.s | 17 | 17 | 0x90-0xA0 (loaded on top of i2c_master.s, capture_demo.s:2,23) | 2 (T1 demo, T0 = I2C master) | 0 WAITD |
| eth_10bt_tx.s | 88 (34%) | **refused**: `.assert` at line 128 (needs a multiple of 20 MHz) | 0x00-0x57 | 1 (line 7) | 2 WAITD, 0 faults / assembler error, rc=1 |
| i2c_master.s | 139 (54%) | 139 | 0x00-0x8A | 1 (+`START` of the other thread on cmd 0x05) | 13, 0 / 0 |
| i2c_slave.s | 86 (34%) | 86 | 0x00-0x55 (data table at word 128) | 1 | 0 WAITD |
| jtag_master.s | 67 (26%) | 67 | 0x00-0x42 | 1 | 4, 0 / 0 |
| melody.s | 135 (53%) | 135 | 0x00-0x86 | 2 | 9, 0 / 0 (one "period?" note, line 235) |
| ps2_host.s | 79 (31%) | 79 | 0x00-0x4E | 1 | 2, 0 / 0 (1 waived) |
| song.s | 141 (55%) | 141 | 0x00-0x8C | 2 | 10, 0 / 0 |
| spi_master.s | 31 (12%) | 31 | 0x00-0x1E | 1 | 3, 0 / 0 (1 waived) |
| spi_slave.s | 55 (21%) | 55 | 0x00-0x36 | 1 | 0 WAITD |
| swd.s | 117 (46%) | 117 | 0x00-0x74 | 1 | 3, 0 / 0 |
| uart.s | 37 (14%) | 37 | 0x00-0x24 | 2 (T0 TX, T1 RX) | 4, 0 / 0 |
| usb_ls_device.s | **253 (99%)** | 253 (BITT 33, +1.01%) | 0x00-0xFC | 1 (thread 1 unused, but memory is full; lines 7-8, 121) | 3, 0 / 0 |
| ws2812.s | 33 (13%) | 33 | 0x00-0x20 | 1 | 4, 0 / 0 (1 waived) |

Two firmware images are at the limit: can.s fills all 256 words, and D-064 records three features cut to fit it. usb_ls_device.s uses 253 words, and its header (lines 28-30) names GET_STATUS and GET_CONFIGURATION as missing because they need 7 more words.

### Free opcode space (tools/keyer_isa.py)

Command: decode all 65536 words with `keyer_isa.decode` and count the undefined ones per major, plus the used and free sub-opcodes per `SUB_FIELD`.

| Major | Group | Sub field | Used | Free sub-opcodes | Undefined encodings of 4096 |
|---|---|---|---|---|---|
| 0 | ALU2 | f[5:2] | 10 (ADD..SBC) | 10-15 | 1536 |
| 1 | ALU1 | f[8:5] | 11 (SHL..REV8, DJNZ) | 11-15 | 1280 |
| 2-8 | ADDI ANDI ORI XORI LDI LDIH CMPI | none | full | none | 0 |
| 9 | Bcc | c[11:9] | 8 of 8 | none | 0 |
| A | BP0/BP1 | l[11] | 2 of 2 | none | 0 |
| B | JMP/CALL | c[11] | 2 of 2 | none | 0 (abs11 bits 10:8 are ignored today) |
| C | PIN | f[11:8] | 13 | 13-15 | 768 |
| D | PINR | f[8:6] | 2 (OUTR, INR) | 2-7 | **3072** |
| E | XFER | f[8:5] | 16 of 16; sub 15 = serializer, g[3:0] 0-5 used | g = 6-15 | 160 (10 g x 2 t x 8 r) |
| F | MISC | f[11:8] | 12 (NOP..SERIC) | 12-15 | 1024 (four 8-bit-immediate slots) |

In total 7840 of 65536 encodings (12.0%) are undefined. There are 98 table entries. Some "used" encodings alias each other: ALU2's x[1:0] are don't-care bits, as are the T bit outside the waits and serializer functions (SEMANTICS 7.4). The largest clean spaces are PINR f = 2-7, MISC f = 12-15 (each takes an imm8, so it can name a 256-entry table) and serializer g = 6-15. SERCFG `mode = 3` is also unused ("0 and 3 are **off**", SEMANTICS.md:719).

### JMP/CALL target width, and everything else that holds an 8-bit PC

- **JMP/CALL**: `abs11` = bits [10:0], 11 bits (keyer_isa.py:12, :41). Only the low 8 bits are used ("`JMP`/`CALL` use the low 8 bits of their 11-bit field", SEMANTICS.md:92-94). Using 9 of the 11 bits for 512 words needs no encoding change. keyerasm already accepts addresses up to 0x7FF (keyerasm.py:231-232).
- **PC arithmetic** is `PC + 1 mod 256` (SEMANTICS.md:63, 91). Branch offsets are relative, but the RTL adds them on 8 bits (keyer_core.v:246-249 `pc_inc`, `pc_rel8/6/5`).
- **8-bit registers and ports in the RTL** that store or carry an address:
  - core: `pc[]`, `lr[]` (keyer_core.v:120-121), `pc_cur/lr_cur/pc_oth` (:174-175), `fetch_addr` (:55), `pc0_out/pc1_out` (:83-84)
  - memory: `keyer_imem.v:27 addr[7:0]`, and the three-way address mux in keyer_tile.v:30-37, 49
  - host: `keyer_host.v:27 imem_addr`, `:36 pc_val`, `:40-41 pc0/pc1`, `:115 imem_addr_q`
  - capture: `keyer_capture.v:49 mem_addr`, `:70 cap_base, rep_base` (and `cap_len`, `rep_len`)
- **LR / RET / JMPR / RDLR**: LR is 8 bits. JMPR and RET use "the low 8 bits of the register / LR" (SEMANTICS.md:93-94). Firmware that builds code addresses in registers uses 8-bit immediates: usb_ls_device.s (`ldi r6, hs_nak` at lines 155, 162, 189, 246; `ldi r5, dev/cfg` at 256, 260; `cmpi r6, in_sin` at 186; JMPR at 217), and i2c_master.s/i2c_slave.s (RDLR/JMPR save LR in r6). Above 255 these become LDW (2 words) and CMP.
- **Host registers**: PC0/PC1 take "byte 0 ... Byte 1 ignored (must be 0)" (SEMANTICS.md:408). IMEM_ADDR takes "byte 0 ... Byte 1 ignored" (:409). The spare byte 1 could carry bit 8. Reads return "PC[t], then 0" and "address, then 0".
- **Capture/replay**: `cap_base[7:0], cap_len[7:0], rep_base, rep_len` (SEMANTICS 14 preamble), and addressing is `(cap_base + cap_w) mod 256` and `(rep_base + rep_f) mod 256` (SEMANTICS.md:643, 667). CAP_BUF and REP_BUF are full 16-bit {len, base} registers with no spare bit, so a 9-bit base needs a third byte or a shorter length.
- **Tools**: `IMEM_WORDS = 256` (keyersim.py:75); keytiming.py masks addresses `& 0xFF` (:109-114, 214, 252, 290, 299-312, 355-382); `--size` defaults to 256 words (keyerasm.py:336).
- **Not addresses**: DELAY n8, WAITD/SETD k8, and the capture entry's 12-bit delta.
- **Memory macro**: today's is `RM_IHPSG13_1P_256x16` (FACTS I1). 512 words means two macros (several are allowed, FACTS C21) or another macro, for which there is no FACTS row.

## 4. Highest bit rate each firmware reaches at 60 MHz

Extra commands (ISS runs written in the scratchpad; they import `tools/test_fw.py` helpers and do not edit the repo):
```sh
cd tools && $P .../scratchpad/i2cq.py      # i2c_master.s SCL period vs I2C_Q, I2cSlaveModel min_high=min_low=1
cd tools && $P .../scratchpad/uartp.py     # uart.s loopback + ideal back-to-back RX, BAUD_DIV 12..40
cd tools && $P .../scratchpad/uartp2.py    # back-to-back RX threshold, TX byte period
for bit in 80 82 83 84; do $P tools/keyerasm.py fw/can.s -D CAN_BPS=$((30000000/bit)) --check-timing | head -1; done
```

| Firmware | What limits it (source) | Fastest at 60 MHz | Standard's top rate (FACTS) | Ratio |
|---|---|---|---|---|
| UART uart.s | `BAUD_DIV >= 12` (uart.s:20). The TX bit loop is 4 slots (wrc, rcr, waitd, djnz; :36-40). | **5.0 Mbaud** (BAUD_DIV 12; loopback passes in the ISS). A TX byte then takes 148 cycles = 12.3 bit times, because SETT restarts every byte. RX of back-to-back frames (no idle after the stop bit) needs **BAUD_DIV >= 25, 2.4 Mbaud** in my ISS run (fails at 24). WTF only sees an edge at the slot in e+2..e+3 (SEMANTICS 7.2), and the stop-bit path reaches it late. The repo tests use 40 (test_fw.py:97-99) and 52. | no FACTS row (P1 framing, P2 the 115200 divider) | n/a; 43x of 115200 |
| SPI master spi_master.s | `SPI_HALF >= 10`: "the low half of the loop is 5 slots" (spi_master.s:5-6, :20). 9 instructions per bit; tested at H = 10 (test_fw.py:140). | **3.0 MHz SCK** (clk/20); each byte boundary stretches one low phase | no FACTS row | n/a |
| SPI slave spi_slave.s | SCK half >= 10 cycles: the byte-boundary bits carry 4 extra slots, so the MOSI sample comes 7 cycles after the edge (spi_slave.s:40-41, 58-61); test_fw_spi_slave.py:19, 266 | **3.0 MHz** (clk/20) | no FACTS row | n/a |
| I2C master i2c_master.s | Each phase is SETT + WAITD of I2C_Q, plus a fixed overhead. Measured SCL period = 3*I2C_Q + 32 cycles (bit_out) / + 34 (bit_in). The header's "~20" (:21) is low, and the I2C_Q formula (:33) ignores the overhead: I2C_HZ = 1 MHz gives Q = 20, which is 638 kHz. | I2C_Q = 10: 62-64 cycles, **0.94-0.97 MHz** (the largest rate at or under Fm+). I2C_Q = 1: 32-34 cycles, 1.76-1.88 MHz. Fm+ tLOW/tHIGH have no FACTS row and are not checked. | 1 Mbit/s Fast-mode Plus (P5; the quote verifies 100 and 400 k) | 0.97 |
| I2C slave i2c_slave.s | SCL low >= 16 and high >= 16 cycles (:64-79). "32 cycles per bit ... 1.88 at 60" (:77-79) | **1.88 Mbit/s** | 1 Mbit/s (P5) | 1.88 |
| CAN can.s | Sample point at 7/8 of the bit (CAN_SP, :58-60). The longest path from bit start to sample point is **73 slots** (the transmit loop, `waitd CAN_SP` at can.s:129). keyerasm: CAN_BIT = 83 ticks of CAN_DIV = 2 gives 0 faults; 82 gives 1 fault. | **361 kbit/s** raw (166 cycles a bit). 250 kbit/s is the fastest standard rate that fits (D-064); test_fw_can.py:169-183 shows 500 k late. | 1 Mbit/s (O27, O28) | 0.25 (standard rates), 0.36 (raw) |
| USB LS usb_ls_device.s | The rate is fixed: BITT = 40 cycles. The firmware works down to BITT = 16 (assert at :126; the response budget is 3T+1 cycles against a 15-slot IN path, :92-97; "At T = 8 the budget is 12 slots, less than the IN path"). | **1.5 Mbit/s** exactly (2.5x headroom: BITT 40 vs 16) | 1.5 Mbit/s (U1). Full speed has no FACTS row; it would be BITT 5 < 16 | 1.0 |
| 10BASE-T TX eth_10bt_tx.s | SYMT = CLK_HZ / 20 MHz = 3 cycles per half-bit (:127-129); 24 slots per byte at 60 MHz (:20-21); the worst gap between byte-queueing instructions is 5 slots (:95-99) | **10 Mbit/s** exactly; 50 MHz does not assemble | 10 Mbit/s (E1, unverified tolerance) | 1.0 |
| PS/2 ps2_host.s | The device clocks. Firmware follows a CLK half period >= 20 cycles (send) or 9 (receive only) (:64-70) | follows up to 1.5 MHz | 10-16.7 kHz (O8, unverified) | 90x headroom |
| JTAG jtag_master.s | "The fastest supported value is 18": the low half of the shift loop is 9 slots (:57-61) | **1.67 MHz TCK** (clk/36); default 500 kHz | no FACTS row | n/a |
| SWD swd.s | SWD_HALF >= 12: the high half is 5 slots (:72-74) | **2.5 MHz SWCLK** (clk/24); default 1 MHz | no FACTS row | n/a |
| WS2812 ws2812.s | "Fastest bit: 26 cycles" (:56-62). WS_BIT = 76 cycles at 60 MHz (:49) | sends 0.79 Mbit/s (1.27 us, the datasheet timing); the loop could reach 2.31 Mbit/s | 800 kbit/s (O1) | 0.98 (2.9x loop headroom) |

The general rule: a thread has one slot every 2 cycles, and a pin edge is a pin write in the slot after a WAITD (SEMANTICS 2.1, 6.2). Bit-banged protocols therefore land at clk/20 to clk/36 (3 to 1.7 MHz). The serializer takes the bit level away: one symbol per timer tick, T >= 1 cycle (SEMANTICS 15.1). Its documented useful lower limits are T >= 4 (NRZI receive) and T >= 2 (Manchester) (SEMANTICS.md:947).

## 5. Missing hardware

### (a) 10BASE-T receive (Manchester, 3 cycles per half-bit at 60 MHz)

What exists. The receiver already has a Manchester mode (mode 2), the 0xD5 sync detector, which serves as the SFD/preamble hunt (SEMANTICS.md:891), and CRC-32 computed bit by bit with a residual check at `end()` (15.1, 15.5). It has edge-driven clock recovery: every mid-bit edge restarts `rx_cnt` (15.6). Since every Manchester bit has a mid-bit edge, frequency drift is re-trimmed every bit, so **a DPLL is not needed**. The engine and status flags are already there.

The problem is the decision window at T = 3. After a mid-bit edge in cycle c the receiver "ignores edges up to and including cycle c + T + (T >> 1) - 1" (SEMANTICS.md:935, 942-944). At T = 3 that is c+3, and the bit-boundary edge is nominally at c+3. A boundary edge seen one cycle late (c+4) is therefore taken as a mid-bit edge. The late margin is **0 cycles**, while the early margin for the next mid-bit edge is 2 cycles. The ideal threshold, 0.75 bit = 4.5 cycles, cannot be represented. Moving it to "accept from c+5" (reload T + (T>>1) - 1 at odd T) would give ±1 cycle. Even then the resolution is 16.7 ns, while FACTS E11 (unverified) allows 20 ns of transmit jitter alone. The receive-side jitter budget has no FACTS row.

The capture engine does not solve this. It records 4-pin nibble changes at the same 1-cycle resolution. Its queue holds 2 entries and it writes 1 entry per free cycle (SEMANTICS 14.1, 14.4): with one thread running, every other cycle is free, which keeps up with an edge every 3 cycles. But `cap_len` is 8 bits (at most 255 entries), which is the 64-bit preamble plus about 10-20 bytes. That makes it a logic analyser for offline decoding, not a receiver.

Throughput: 10 Mbit/s is one byte per 48 cycles (24 slots). A SERRX/PUSH loop keeps up with that. The host link does not: host SCK is at most clk/8 (SEMANTICS.md:364-365), so at least 64 cycles per byte, and the outbox holds 16 bytes (SEMANTICS.md:323). A frame overflows after about 64 bytes. A receiver must therefore filter (address match plus CRC verdict) or buffer the frame on chip: 256 words is 512 bytes and 512 words is 1 KiB, both under a 1518-byte frame (E6, unverified).

Smallest addition (extends the serializer receiver, 15.6):
1. A finer edge timestamp. Sample P on both clock edges (one negedge flop plus one more synchroniser stage: about 3 flops) and give `rx_cnt` half-cycle units (+1 bit). That is 8.3 ns resolution with the threshold at 4.5 cycles, which can be represented. Alternative, almost no flops: only re-centre the window at odd T, which is a constant change and leaves ±1 cycle.
2. Optionally a byte DMA that writes received bytes into IMEM in free cycles, like the capture writer: base plus count, about 18 flops, and it shares the capture port logic.
3. Off chip: a differential comparator with squelch. The receiver reads only `level[P]` (SEMANTICS.md:879), and link pulses do not form 0xD5, so HUNT ignores them.

No CRC hardware, sync detector or DPLL needs to be added.

### (b) CAN at 1 Mbit/s (60 cycles a bit, 30 slots per thread)

At an 87.5% sample point (O28), 1 Mbit/s leaves 26 slots from bit start to sample and about 3-4 slots (7.5 cycles) from sample to bit end. can.s today needs, per `--check-timing`:
- 73 slots to the sample point on the transmit path (can.s:129) and 54 on the receive path (:79);
- 55 slots on the tail (:166);
- up to 8 slots after the sample point (:174 t_ack; 7 at :150 and :207).

So both halves of the bit are 2-3x over. The per-bit work that does not fit:
- `proc` (:270-323): stuff detection (4 instructions); CRC-15 shift and XOR of 0x4599 (about 9); the record shift and push (about 10); the header and DLC index (5-15);
- the transmit-side bit choice (stuff / CRC delimiter / data / CRC, :102-127);
- the thread-to-thread handshake (`call adv` plus `inr NB`, :261-263).

Would stuffing, destuffing and CRC-15 in the serializer make it fit? **Yes, if bit monitoring comes with them.** Firmware would then work per byte: 8 bits x 30 slots = 240 slots per byte, which is ample. ACK, EOF counting and the 6-bit error flag can stay in firmware on the bit grid (a few instructions per bit, as in `tail`).

Arbitration cannot stay in firmware. After a lost bit, the transmitter must stop driving before the next bit, which is 7.5 cycles after the sample. Firmware would need the 2-cycle synchroniser, BP0, a jump and an abort, which is too slow. So the hardware needs:
- an NRZ line mode (mode 3 is free);
- stuffing after 5 equal bits of **either** polarity (today: after 6 ones, 15.3 rule 3), and destuffing with a stuff-error flag (`rx_serr` exists);
- CRC-15: reuse `crc_m[14:0]` with a 0x4599 tap set, init 0, MSB-first or via REV8 in firmware (FACTS O22);
- a **bus-monitor** mode: the receiver samples the bus while transmitting (today it is held in HUNT, 15.4), a single shared CRC over the bus bits, and a sent-recessive/seen-dominant flag that stops driving (arbitration lost or bit error);
- a programmable sample point inside the bit (`rx_cnt` exists; it needs an SP compare, 8 bits, or T - (T>>3));
- a hard sync on the SOF falling edge;
- a frame-length bit counter, because 19 + 8n bits is not byte-aligned (7 bits, or 3 bits of "bits in the last byte").

Rough new state is about 20-35 flops: 8 SP, 7 length, 2-4 flags and polarity, 1-2 for mode and monitor. The rest is muxes on the existing stuffer, CRC and `rx_cnt`. This is far less than the full-duplex option rejected at "about 45 more flops" (SERIALIZER.md section 7), because CAN's transmitter and receiver see the same bits. Resync within the SJW (O27) would cost a few more flops. It is not done today (can.s:32-35).

### (c) SPI master: what sets the limit, and what hardware would give

- The **firmware** master is clk/20, not clk/8 (3 MHz at 60 MHz). `SPI_HALF >= 10` because "the low half of the loop is 5 slots" (spi_master.s:5-6, :20). Every bit costs 9 instructions (rcl, wrc, waitd, set, rdc, rcl, waitd, clr, djnz).
- **clk/8** is the **host** link, a hardware SPI slave (keyer_host.v). SCK half >= 4 cycles because SCK, MOSI and CS_n pass two synchroniser flops and an edge is acted on at e + 2 (SEMANTICS.md:364-371).
- **An SPI mode in the serializer** (mode 3, unused) fits with almost no new state:
  - SCK toggles on every symbol tick (T >= 1). P drives SCK and N drives MOSI from `tx_sh`.
  - `rx_sh`/`rx_hold` shift in MISO from a third pin during transmission (full duplex on one shift count).
  - CS_n stays a firmware pin.
  - The config bits that mean nothing in this mode (`stuff`, `crc32`, `rxskip`) can hold CPOL, CPHA and a 1-2 bit MISO sample delay.
  - New flops: about 2-4 (SCK phase, a 2-bit delay pipe for MISO).

  At T = 1, SCK = clk/2 = **30 MHz** (10x the firmware). At T = 2, 15 MHz. Limits:
  - pad output, about 66 MHz (FACTS C24, an estimate);
  - MISO arrives 2 synchroniser cycles plus the ~10 ns pad round trip (C24) plus the slave's clock-to-out after the edge, so clk/2 needs the programmable sample delay, and clk/4 is the safe default;
  - feeding: a byte is 8 slots at clk/2, which `SERI` tables or a POP/SERTX loop meet; but bytes streamed from the host arrive at most one per 64 cycles (clk/8 host SCK), so sustained host-to-device throughput stays host-bound at about 0.94 MB/s.
- **A plain shift register clocked every cycle** (MOSI only) gives the same clk/2 ceiling for SPI, because each bit still needs an SCK high and low. It is only worth it for clockless streams (WS2812-like), and the serializer mode covers SPI with less new logic.

Key files: `/Users/ahanshah/Desktop/loom/.claude/worktrees/multi/tools/keyer_isa.py`, `.../tools/keyerasm.py`, `.../docs/SEMANTICS.md` (2.4, 10.1-10.3, 14, 15), `.../docs/SERIALIZER.md`, `.../fw/can.s`, `.../fw/usb_ls_device.s`, `.../fw/eth_10bt_tx.s`, `.../src/keyer_core.v`, `.../src/keyer_host.v`, `.../src/keyer_capture.v`, `.../src/keyer_ser.v`. Scratch scripts: `/private/tmp/claude-501/s/832148921333/scratchpad/i2cq.py`, `/private/tmp/claude-501/s/832148921333/scratchpad/uartp.py`, `/private/tmp/claude-501/s/832148921333/scratchpad/uartp2.py`.

## 6. Defaults taken from this study

- **Stage 1** goes ahead as D-071 says (SEMANTICS 0.7, D-072). The
  firmware that loads code addresses with 8-bit immediates
  (`usb_ls_device.s`, the RDLR/JMPR saves of the I2C files) stays valid
  while it lives below word 256, which every file does; a program that
  grows past 255 needs `LDI`+`LDIH` for such addresses (the assembler
  should refuse an 8-bit immediate of a label at 256 or more).
- **Stage 3 order unchanged** (CRC, 10BASE-T receive, stuffing select).
  3b needs more than a mode: the receive window fix (both-edge sampling,
  or a re-centred window, section 5a) and a way to keep a frame (the host
  link cannot drain 10 Mbit/s: the receiver writes into program memory as
  the capture engine does, or filters). It is the largest; it is dropped
  if not through lockstep by 2026-12-30.
- **Not added:** CAN at 1 Mbit/s needs bit monitoring and arbitration in
  hardware, beyond 3c; an SPI mode in the serializer (mode 3 is free,
  about 2 to 4 flops, clk/2 to clk/4 against the firmware's clk/20) is
  cheap but outside Ahan's stage-3 list. Both are in HANDOFF's Questions
  for Ahan, default "not added".
- **N = 3 with everything is about 75%.** If the N = 3 runs show that
  density does not route in under 5 hours, the defaults are N = 3 with
  stages 1 and 2 (about 71.4%), then N = 2 with everything (about 51%).
