## 2. What the firmware says the hardware lacks

Measured on `fw/*.s` at `origin/fw` = **c622f4d** (129 programs, 11,588
words, no `.word` data anywhere), with that commit's own assembler and
timing checker. The ISA, assembler, SEMANTICS and `src/` are the same at
`keyer-s5` and at `origin/fw` (`git diff --stat keyer-s5 origin/fw --
tools/keyer_isa.py tools/keyerasm.py docs/isa.md docs/SEMANTICS.md src`
prints nothing). Every script is in `review/p2/`, reads the firmware with
`git archive origin/fw fw tools docs` into a temporary directory, and
changes nothing in the repository but its own CSV beside it. All run in
under 10 s.

```sh
git rev-parse --short origin/fw           # c622f4d
python3 review/p2/ngrams.py               # 2.1  ngrams_{op,abs,imm,reg}.csv
python3 review/p2/idioms.py               # 2.1  idioms.csv, idioms_by_program.csv
python3 review/p2/encoding_space.py       # 2.1  free encodings
python3 review/p2/classify.py             # 2.2  classes.csv, loops.csv   (--show FILE.s lists one program word by word)
python3 review/p2/headroom.py             # 2.3  headroom.csv
python3 review/p2/tight.py                # 2.4  tight.csv
python3 review/p2/waivers.py              # 2.5  waivers.csv
python3 review/p2/tables.py               # 2.6  tables.csv
```

A **slot** is one instruction opportunity of a thread: two clock cycles
(SEMANTICS 1, 2.1). "In bit loops" means inside an innermost loop that
touches a pin or the serializer, so a word saved there is one slot (two
cycles) saved every time round.

Of the 129 files, 9 are not protocols of the catalogue: demos and fault
helpers `bitflip.s`, `fault_at.s`, `i2c_meddle.s`, `capture_demo.s`,
`melody.s`, `song.s`; stage tests and companions `spi_ser_master.s`,
`eth_10bt_echo.s`, `sle44xx_reader.s`. They are 559 words together
(`headroom.csv`) and are counted in every total below.

### Answer in brief

| Rank | Addition | Words saved (programs) | Slots saved in bit loops | Rate, waivers, memory |
|---|---|---|---|---|
| 1 | **A. Tick-timed pin writes** `SETW CLRW WRCW p, k`, `OUTRW` (the unused T bit of `SET CLR WRC`) | 361 (71); 495 (88) if k were unlimited | 195 sites, 1 slot each | software clock clock/8 -> clock/4; no waiver; can.s +4 words |
| 2 | **B. Pin shifts** `SHLO SHRO SHLI SHRI` and timed forms (4 free PINR sub-opcodes) | 183 more on top of A (265 alone) (71) | 123 sites, 1 to 2 slots each | timed data bit 3 slots -> 1; with D, FlexRay 10 Mbit/s fits (static count) |
| 3 | **C. Program-memory read** `LDM rd, rs` | about 204 (5), an estimate | none | removes 3 of 4 `JMPR` waivers; usb_ls_device 3 -> about 59 words free, usb_hid_keyboard 17 -> about 101 |
| 4 | **D. CRC unit** (branch `s3a`, as defined there) | 7 measured on the one port that exists; 359 words of software CRC in 16 programs is the ceiling | 34 to 110 slots a byte -> 1 or 2 | FlexRay 5 Mbit/s; part of CAN's 73-slot path; no waiver |
| 5 | E. Shift by n, `SHL r, n` | 115 (31) | 7 sites | none |
| 6 | F. `POP` to a word or to the high byte; `MOV`+`SWAP`; branch on zero | 114 (22), 66 (38), 72 (35), 74 (43); 84 programs have at least one | 3, 12, 8, 23 sites | none |
| 7 | G. 512 words in tiles 1 and 2 | 0 | none | the three programs at 98.8 to 100 % of 256 words |
| 8 | H. Fractional timer period | 0 | none | S/PDIF at 48 kHz (now 46.875 or 48.83 kHz) |
| - | Clock recovery, hardware bit flip, unsynchronised pass-through (candidates 3b, 3c, 3d) | no evidence in the firmware (2.6) | | |

The top two are A and B. Their functional descriptions, with before/after
assembly, are in `review/p2/TOP2.md` (C is described there too).

### 2.1 Recurring instruction sequences

`ngrams.py` counts every sequence of 2 to 8 consecutive instructions (not
crossing an unconditional jump) in four normalisations: opcodes only,
operands abstracted, immediates kept, registers kept. 11,588 words give
the four CSVs; the idioms below were picked from them by hand and then
counted exactly by `idioms.py` (non-overlapping, no branch target inside
the sequence). "Saved" is words saved if one 16-bit instruction replaced
the sequence; 0 means it does not fit in 16 bits or is two words of data.

```sh
python3 review/p2/ngrams.py && python3 review/p2/idioms.py
```

| # | Idiom | Programs | Matches | Words | Saved | In bit loops |
|---|---|---|---|---|---|---|
| 1 | `WAITD k ; SET\|CLR\|WRC\|OUTR p`: change a pin on the tick | 88 | 495 | 990 | 495 | 241 |
|   | ... with k = 1 | 66 | 281 | 562 | 281 | 155 |
|   | ... that fit proposal A (k = 1..4; `OUTR` k = 1) | 71 | 361 | 722 | 361 | 195 |
| 2 | `CMPI r, # ; Bcc`: compare with a constant and branch | 97 | 412 | 824 | 0 | 68 |
|   | ... with # = 0 (a zero test) | 43 | 74 | 148 | 74 | 23 |
| 3 | `LDI ; LDIH`: a 16-bit constant | 105 | 293 | 586 | 0 | 16 |
| 4 | `LDI r, # ; CALL`: a constant byte to a send routine | 41 | 196 | 392 | 0 | 26 |
| 5 | `LDI ; LDIH ; CALL`: a 16-bit constant to a send routine (tables as code) | 7 | 73 | 219 | 146 | 0 |
| 6 | `LDI ; LDIH ; SETT`: timer period from a constant | 64 | 73 | 219 | 0 | 2 |
| 7 | shift across 2 or more registers (`SHL r ; RCL r' ...`) | 31 | 73 | 221 | 0 | 55 |
| 8 | `MOV a, b ; ANDI a, #`: copy and mask a field | 50 | 99 | 198 | 0 | 13 |
| 9 | the same `SHL\|SHR r` 2 or more times in a row | 31 | 54 | 169 | 115 | 7 |
| 10 | `SHL\|SHR r ; WAITD k ; WRC p`: next data bit out on the tick | 20 | 52 | 156 | 104 | 27 |
| 11 | `POP a ; POP b ; SWAP b ; OR a, b`: a 16-bit value from the inbox | 22 | 38 | 152 | 114 | 3 |
| 12 | `ANDI r, # ; BEQ\|BNE`: test bits and branch | 41 | 72 | 144 | 0 | 15 |
| 13 | `MOV a, b ; SWAP a`: the other byte of a register | 35 | 72 | 144 | 72 | 8 |
| 14 | `POP r ; SWAP r`: a popped byte to the high half (MSB-first send) | 38 | 66 | 132 | 66 | 12 |
| 15 | `RDC p ; RCL\|RCR r`: sample a pin into a register | 41 | 62 | 124 | 62 | 50 |
| 16 | `SETD k ; timed wait ; BCS`: a wait with a timeout branch | 15 | 31 | 93 | 0 | 14 |
| 17 | `WAITD k ; WRC p ; SHL\|SHR r` (idiom 10 cut at another point) | 10 | 30 | 90 | 60 | 14 |
| 18 | `SET p ; CLR p` or `CLR p ; SET p`: a one-slot pulse (40 of 42 in aud.s) | 3 | 42 | 84 | 42 | 5 |
| 19 | `SHL\|SHR r ; WRC p` | 28 | 39 | 78 | 39 | 32 |
| 20 | `NOP` or `DELAY` padding | 17 | 69 | 69 | 0 | 23 |
| 21 | `SWAP r ; ANDI r, 255` | 16 | 29 | 58 | 29 | 7 |
| 22 | `DEC r ; BNE` back (not written as `DJNZ`) | 13 | 20 | 40 | 20 | 10 |

Rows overlap (1 with 10 and 17; 2 with its zero-test line), so the
"saved" column does not add up. Executed cycles are static: a match in a
bit loop saves one slot per iteration per word saved; how often a loop runs
depends on the data and was not simulated. The `WAITD` before a pin write
has k = 1 in 281 cases, 2 in 61, 3 in 11, 4 in 9, 0 in 6, above 4 in 127;
the write is `SET` 213, `CLR` 189, `WRC` 71, `OUTR` 22 (one-off count in
`TOP2.md`; `idioms.py` prints the k = 1 and k = 1..4 lines).

**Free encoding space** (`encoding_space.py` puts all 65,536 words through
`keyer_isa.decode`):

```sh
python3 review/p2/encoding_space.py
```

| | Words |
|---|---|
| canonical encodings of the 98 mnemonics | 28,097 |
| decode, but with bits set that no field uses (`x` bits; T bit where it has no meaning; bit 8 of majors 2 to 9) | 29,599 |
| undefined (a free sub-opcode) | 7,840 |

All 16 majors are used. Free sub-opcodes: ALU2 (major 0) f = 10..15;
ALU1 (major 1) f = 11..15; PIN (major C) f = 13..15; PINR (major D)
f = 2..7; MISC (major F) f = 12..15; serializer function codes g = 6..15
of XFER f = 15 (`s3a` uses 6..13 for the CRC unit). No firmware word is
non-canonical, and none uses an encoding that A, B, C or E would take
(same command, last line). So every idiom marked "saved" above has room;
`CMPI ; Bcc` and the 16-bit constant do not fit one 16-bit word.

`docs/isa.md` at c622f4d lists "Side-set style 'write pin and wait'
fusion" among its open questions (and its header still says "version 0.3
(draft, not yet frozen)"); idiom 1 is the measurement that question
lacked.

### 2.2 Words and slots by function

```sh
python3 review/p2/classify.py
python3 review/p2/classify.py --show flexray.s   # every word of one program with its class
```

Rules, in this order (first match wins), one class per word:

1. `tags.csv`, the hand-checked table (file, line range, class, note): CRC,
   checksum, parity and bit-reversal code, which no opcode identifies. 144
   ranges in 44 programs; the script warns if a range matches no word.
2. `REV8` -> bitrev.
3. timing: `WAITD DELAY SETT SETD RDT RDCYC NOP BDR`, the `LDI`/`LDIH` that
   feed a `SETT`, and loops that do nothing but count.
4. io: pin writes, reads and waits, `PUSH POP`, serializer and capture
   instructions.
5. shift (shifting and packing): `SHL SHR RCL RCR SWAP SETC CLC AND OR XOR
   NOT ANDI ORI XORI`.
6. state (protocol state and branching): branches, `JMP CALL RET JMPR
   RDLR CMP CMPI TST HALT START STOP RDS`.
7. data (not in the brief; what is left): `LDI LDIH MOV ADD SUB ADC SBC
   ADDI INC DEC NEG`.

| Class | Words | Share | Programs | Words in bit loops | Share of loop words |
|---|---|---|---|---|---|
| CRC | 359 | 3.1 % | 16 | 154 | 3.3 % |
| checksum (sums, XOR checks) | 44 | 0.4 % | 8 | 22 | 0.5 % |
| parity | 138 | 1.2 % | 14 | 58 | 1.2 % |
| bit reversal | 5 | 0.0 % | 3 | 14 (callees counted per loop) | 0.3 % |
| shifting, packing | 1,622 | 14.0 % | 126 | 736 | 15.8 % |
| timing | 1,469 | 12.7 % | 111 | 839 | 18.0 % |
| protocol state, branching | 3,366 | 29.0 % | 129 | 1,341 | 28.7 % |
| I/O | 2,561 | 22.1 % | 129 | 1,104 | 23.6 % |
| data (constants, moves, arithmetic) | 2,024 | 17.5 % | 129 | 405 | 8.7 % |
| all | 11,588 | | 129 | 4,673 in 393 loops, 123 programs | |

Per program: `classes.csv`; per loop, with slots per iteration and what
paces it: `loops.csv`.

- CRC by program: pjon 52, sipi 39, usb_power_delivery 32, atsha204a 27,
  ds28ea00 26, ds2408 25, mlx90614 23, modbus 23, flexray 21, can 15,
  sdcard_sd 15, sdcard_spi 14, ds243x 13, sdcard_spi_m3 13,
  sae_j1850_vpw 12, onewire_network 9. The three USB low-speed programs
  have none: the serializer's CRC-16/CRC-5 does theirs.
- Parity: dcf77 42, swim 17, em4100 15, spdif 13, lin 11, swd 9, qi 7,
  ps2_host 5, em4305 4, xy2_100 4, avr_pdi 3, modbus 3, sbus_futaba 3,
  miller 2. Checksum: lin 16, ook_oregon 7, am230x 5, edid 5, ade77xx 4,
  rfm12 3, maple_bus 2, qi 2. Bit reversal: 4 `REV8` and one hand loop.
- Bit reversal and timing loops are small because the chip already has
  `REV8` and the tick timer: 25 `DELAY` and 44 `NOP` in the whole
  catalogue.

**Slots.** Of the 393 bit loops, 222 are paced by the timer, 70 by a pin
wait, 101 by nothing (straight shifting). Slots per iteration on the worst
path, callees included: timer-paced median 11 (3 to 267), pin-paced
median 5 (2 to 60), unpaced median 3 (1 to 111):

```sh
python3 -c "
import csv,statistics as s
r=list(csv.DictReader(open('review/p2/loops.csv')))
for p in ('timer','pin','free'):
    v=[int(x['slots_per_iteration']) for x in r if x['paced_by']==p]; print(p,len(v),s.median(v),min(v),max(v))"
```

Software CRC cost, slots per input byte on the worst path including the
`CALL` (read by hand from `classify.py --show`; not produced by a script):
sae_j1850_vpw about 34, sdcard_spi_m3 35, mlx90614 36, onewire_network 36,
sdcard_spi 36, atsha204a 41, sdcard_sd 52, ds2408 67, ds243x 68,
ds28ea00 68 (per two bytes), sipi 68 (per 16-bit word),
usb_power_delivery about 100 (CRC-32), pjon about 110 (CRC-32). Bit-serial
CRCs sit in the bit loop instead: flexray 5 words a bit (`flexray.s`
lines 129 to 137, a 9-slot loop), modbus 8 or 9, can 7.

**Threads.** 120 programs run on thread 0 alone. Both threads are used by
aud, can, ds28ea00, i2s, maple_bus, melody, song and uart (8), and
capture_demo runs on thread 1 beside i2c_master (read from the file
headers; `grep -il 'thread 1' fw/*.s` and the lines it finds). maple_bus
needs the second thread only to place edges on odd cycles (one thread's
slots fall on one parity).

### 2.3 Memory headroom

```sh
python3 review/p2/headroom.py
```

Limit: 512 words for the six programs written for tile 0
(usb_hid_keyboard, eth_10bt_echo, spi_ser_master, spiflash_m3,
sdcard_spi_m3, nrf24l01_m3; the list is a table in the script, taken from
the file headers), 256 for the rest. Counts are the same at 60 and 50 MHz
for all six below.

| Program | Words | Limit | Used | Free | Note |
|---|---|---|---|---|---|
| can.s | 256 | 256 | 100.0 % | 0 | D-064 records three features cut to fit (the host packs the frame's bits) |
| usb_power_delivery.s | 254 | 256 | 99.2 % | 2 | |
| usb_ls_device.s | 253 | 256 | 98.8 % | 3 | its header: program memory is full |
| usb_hid_keyboard.s | 495 | 512 | 96.7 % | 17 | the only program over 256 words: tile 0 only |
| aud.s | 219 | 256 | 85.5 % | 37 | 80 of its words are 40 one-slot clock pulses, unrolled |
| seven_segment.s | 208 | 256 | 81.2 % | 48 | |

Within 10 % of the limit: the first four. 80 to 90 %: two. 50 to 80 %:
20. Under 50 %: 103; 103 programs fit in 128 words and 50 in 64.

Other limits, from the sources (not counted by a script unless a command
is given):

- **Registers.** ds28ea00 splits across two threads because "one thread
  has no room for 14 bytes plus its working registers" (`ds28ea00.s`
  line 22); modbus keeps only the first 6 bytes of a request
  (`modbus.s` line 31); microwire's `shift8` uses "no registers but the
  chain" (line 281). There is no data memory; `i2c_slave.s` line 18 keeps
  its data as code.
- **Host FIFO, 16 bytes.** 65 of the 81 timing waivers (2.5) are waits on
  the inbox or outbox inside a timed section, with a stated rule the host
  must keep; dmx512 and rgb_led_spi note frames longer than the inbox.
- **Threads.** 8 programs use both (2.2); none asks for a third.
- **Serializer.** Mode 3 (SPI) exists only in tile 0: the three `_m3`
  programs and spi_ser_master cannot run in tiles 1 and 2 (nor can
  usb_hid_keyboard, for its 495 words).
- **Timer.** One period per thread, a whole number of cycles (2.4,
  S/PDIF).

### 2.4 Rates

How full the timed paths are, from the firmware's own static check
(longest path in slots against the slots a `WAITD` allows):

```sh
python3 review/p2/tight.py     # 90 programs have a budgeted WAITD; 11 use 50 % or more of one, 7 use 75 % or more
```

| Program | Path ends at | Slots used / allowed |
|---|---|---|
| maple_bus.s | line 117 | 1 / 1 |
| lfast.s, sipi.s | lines 78, 230 | 5 / 6 |
| melody.s, song.s (demos) | lines 183, 227 | 13 / 16 |
| xy2_100.s | line 146 | 12 / 15 |
| flexray.s | line 129 | 9 / 12 |
| spi_master.s | line 47 | 5 / 7 |
| can.s | line 129 | 73 / 105 |
| i2s.s, spiflash_m3.s | lines 150, 161 | 3 / 6, 1 / 2 |

A program at more than 50 % cannot double its rate without fewer
instructions per bit. Row ids below are `docs/FACTS_PROTOCOLS.md` (K...)
and `docs/FACTS.md` (O28, U1) at c622f4d.

**Below a standard rate because of the chip:**

| Program | Runs at | Standard | Mechanism | Path |
|---|---|---|---|---|
| flexray.s | 2.5 Mbit/s (24 / 20 cycles a bit) | 2.5, 5, 10 Mbit/s (K2.10); v2.1A defines 10 only (K2.12) | instructions per bit: the loop is 9 slots = 18 cycles, 5 of them the CRC-24 step; 5 Mbit/s allows 6 slots, 10 Mbit/s 3 | `flexray.s` lines 129 to 137 |
| can.s | 250 kbit/s | 1 Mbit/s, 800, 500 kbit/s also standard (O28) | instructions per bit: 73 slots from bit start to the sample point (destuff, CRC-15, record, in software); 500 kbit/s leaves 53 at 60 MHz, 44 at 50 MHz (D-064) | `can.s` line 129 (`waitd CAN_SP`), `python3 tools/keyerasm.py fw/can.s --check-timing` in the extracted tree |
| spdif.s | 46.875 kHz at 60 MHz, 48.83 kHz at 50 MHz | 48 kHz (K16.8), +-1000 ppm for Level II (K16.11) | the timer period is a whole number of cycles: 60 MHz / 6.144 MHz = 9.77 -> 10; inside Level III's +-12.5 % only (K16.12, K16.17) | `spdif.s` `SETT` period |
| nrf24l01_m3.s | SCK 7.5 MHz (6.25 at 50 MHz) | the radio allows 10 MHz (KT4.1) | both SCK phases are T whole cycles, and a phase must cover the radio's output delay plus the pad round trip, 65 ns (KT4m3.1): 3.9 cycles -> T = 4, SCK = clock / 8; T = 3 (10 MHz) has 50 ns phases. Part chip (whole-cycle, equal phases; about 10 ns of pad), part the radio's 55 ns | `nrf24l01_m3.s` lines 35 to 39, 61 to 64 |
| eth_10bt_tx.s, eth_10bt_echo.s | 10 Mbit/s at 60 MHz; refuse 50 MHz | 10 Mbit/s | 50 ns half-bits are 2.5 cycles at 50 MHz: the same integer period | their `.assert` lines |

**At a standard rate, reduced feature set:**

| Program | What is offered | What is not, and why |
|---|---|---|
| usb_ls_device, usb_hid_keyboard, usb_power_delivery | USB low speed 1.5 Mbit/s (U1; 40 cycles a bit; +1.01 % at 50 MHz, inside +-1.5 %) | full speed, 12 Mbit/s = 5 cycles a bit: the receiver is "meant for T >= 4" (SEMANTICS 15.6) but a byte would leave the firmware 20 slots |
| sdcard_sd.s | identification mode, 250 kHz (K29.5: up to 400 kHz) | data transfer mode (to 25 MHz, K29.5) is not offered; its software CRC alone is 52 slots a byte |
| swim.s | low-speed format (K8.6, K8.7) | "No high-speed mode, no SWIM CSR" (`swim.s` line 45); the file gives no reason |
| lfast.s, sipi.s | LFAST low-speed mode, 5 Mbit/s (12 cycles a bit), 5 of 6 slots used | the high-speed mode is not offered |
| maple_bus.s | sends at the usual peripheral rate (250 ns phases, K31.13), needs both threads; receives the console's 160 ns phases | sending at the 2 Mbit/s maximum (K31.10) |
| ad79x0.s | SCLK 1 MHz | data valid in 250 ns, not the datasheet's 40 ns (PROTOCOLS.md row T40): a slave's reply passes the synchroniser and a slot |
| can.s | CAN 2.0A, host packs the frame bits | features cut for the 256-word limit (D-064) |
| spiflash_m3, sdcard_spi_m3 | SCK 15 MHz (12.5 at 50 MHz), T = 2 | T = 1 (30 MHz) fails the MISO rule; sdcard_spi_m3's software CRC (35 slots a byte) is longer than the 16-slot byte, so it spaces the bytes |

**Limited by something other than the chip** (`docs/PROTOCOLS.md` says so
in the row): the bit-banged SPI, I2C, JTAG and MDIO programs run at 100
kHz to 1 MHz because the bench's Analog Discovery 3 samples at 1 MS/s
(nrf24l01 250 kHz of 10 MHz, mrf24j40, sdcard_spi 250 kHz of 25 MHz,
max72xx 100 kHz of 10 MHz, adf435x 200 kHz, cfp MDC 1 MHz with "4 MHz not
judged"). For these the chip's ceiling was not measured by anyone; the
static ceiling of a software SPI is in 2.6 A and B.

### 2.5 Timing waivers

```sh
python3 review/p2/waivers.py    # waivers.csv: file, line, instruction, reason, verdict, what it waits on
```

81 waiver lines in 39 programs (`grep -c 'timing:'` gives 82: 
`onewire_link.s` line 33 is a header comment). A `; timing:` reason on a
`WAITD` waives WAITS, MARGIN and UNBOUNDED (LATE only if it says "late");
on a `JMPR` it waives "targets not bounded" (`tools/keytiming.py`, D-103).
With the waivers the checker reports 0 faults in all 129 programs.

| Group | Lines | Programs | Rule waived | Stated reason, in short | Hardware that would remove it |
|---|---|---|---|---|---|
| host `POP` inside a timed section | 48 | 25 | WAITS | the host has the byte in the inbox before the bit needs it | none on the chip (a deeper FIFO moves the rule, it does not remove it) |
| host `PUSH` inside a timed section | 11 | 10 | WAITS | the host drains the outbox | none |
| both | 6 | 6 | WAITS | | none |
| a pin wait inside a timed section | 2 | modbus.s:106, usb_power_delivery.s:233 | WAITS | waits for the line by design | none |
| late by design | 1 | can.s:233 (`e_six: waitd CAN_BIT`) | LATE | the error pad outlasts the flag (FACTS_PROTOCOLS OC11) | none |
| computed jump | 4 | i2c_slave.s:194, usb_hid_keyboard.s:372, usb_ls_device.s:320 (tables), usb_ls_device.s:217 (state pointer) | JMPR | the targets are the table's rows | **C** removes the three table walks |
| waiver present, checker reports nothing to waive at the default clock | 9 | 5 programs: ir_nec.s:102, :121, mcp230xx.s:150, melody.s:183, :216, song.s:124, :169, :227, swim.s:221 | | two (melody.s:216, song.s:169) are on a `BFE`, which the checker never reads | |

Per program: seven_segment 16; melody 5, song 5; eeprom24xx, mcp230xx,
sae_j1850_vpw 3 each; 13 programs with 2; 20 with 1 (`waivers.csv`).

No waiver concerns a pin edge the software could not place, clock
tolerance, or the synchroniser: the waivers give no support to clock
recovery, a hardware bit flip or an unsynchronised path.

**PENDING / xfail.** `tools/test_keytiming.py` at c622f4d has `PENDING =
{}`. `docs/HANDOFF.md` and D-103 still describe the four `JMPR` lines as
pending; they now carry `; timing:` reasons that
`tools/test_jmpr_waivers.py` keeps true. The documents are behind the
sources here.

```sh
git show origin/fw:tools/test_keytiming.py | grep -n 'PENDING'
```

### 2.6 Hardware additions the evidence supports, ranked

Words are from 2.1 unless marked as an estimate; "sites in loops" are
places where one slot (2 cycles) is saved per iteration.

**A. Tick-timed pin writes** (rank 1). `SETW p, k`, `CLRW p, k`,
`WRCW p, k` (k = 1..4) and `OUTRW p, rs`: wait as `WAITD k` does, write
the pin in the completing slot. Uses the T bit and bits 6:5 of `SET CLR
WRC` and bit 5 of `OUTR`, which mean nothing today. 361 words in 71
programs (3.1 % of the catalogue; sipi 28, lfast 20, eeprom24xx 19,
mcp230xx 18, tca6408a 17, atsha204a 16, cjtag 16), 195 sites in loops. A
software clock goes from 4 slots a period to 2 (clock/8 to clock/4: 7.5
to 15 MHz at 60 MHz). No new state. Does not help the programs at the
memory limit (can 4 words; the USB programs 0).

**B. Pin shifts** (rank 2). `SHLO p, r` / `SHRO p, r` (shift, write the
bit shifted out to the pin), `SHLI r, p` / `SHRI r, p` (shift the pin's
level in), each with a form that waits one tick first. Four of the six
free PINR sub-opcodes. 265 words alone; 183 beyond A, in 71 programs, 123
sites in loops (lfast 29 sites, sipi 24). A timed data bit is 1 slot
instead of 3, so the two programs at 5 of 6 slots (lfast, sipi) drop to 3
of 6, and with D FlexRay's bit loop (`flexray.s` lines 129 to 137, 9
slots) becomes `CRC1 r0 ; SHROW TXD, r0 ; DJNZ` on a bit-reversed byte: 3
slots = 6 cycles = 10 Mbit/s at 60 MHz. That is a count of the loop only;
the work between bytes was not laid out and nothing was simulated.

**C. Program-memory read** (rank 3). `LDM rd, rs`: `rd <= IMEM[rs]`, two
slots. `tables.py` finds 15 runs of constants written as instructions
(317 bytes in 470 words, 12 programs); with data at two bytes a word and
an assumed 8-word loop per run, about 204 words: usb_hid_keyboard 84,
edid 56, usb_ls_device 56, pan1321 5, eth_10bt_tx 3. It is the only
addition that relieves two of the four programs at the limit, and it
removes three `JMPR` waivers. It is the dearest to verify (it touches the
memory port).

**D. The CRC unit of `s3a`** (rank 4; sized as candidate 3a). Its
instructions (SEMANTICS 15.10 on `origin/s3a`): `CRCB rs` (8 steps),
`CRC1 rs`, `CRCWL/CRCWH`, `CRCPL/CRCPH`, `CRCRL/CRCRH`; one unit, in the
512-word tile only.

- Words: 359 words of software CRC in 16 programs is the ceiling. The one
  port that exists saved 7 words (usb_power_delivery 254 -> 247, 32 of
  them CRC by 2.2's count): loading a 32-bit polynomial once, presetting
  the register and reading it back in two places cost most of what the
  15-word subroutine and its set-up gave back. Applying "CRC words
  minus 8 of set-up" to the other 15 gives about 230; applying the
  measured 22 % gives about 80. Neither is a measurement.
- Slots: 34 to 110 a byte become 1 (`CRCB`) or 2 (`REV8 ; CRCB` for
  MSB-first CRCs). That frees sdcard_spi_m3 from spacing its bytes, takes
  FlexRay's loop from 9 slots to 5 (10 cycles: 5 Mbit/s fits, 12 cycles a
  bit), and takes about 6 slots off CAN's 73-slot path (500 kbit/s needs
  53 or fewer, so D alone does not get there).
- 15 of the 16 programs are written for a 256-word tile; they can use the
  unit only when loaded into tile 0, one at a time.

```sh
T=$(mktemp -d) && git archive origin/s3a tools/keyerasm.py tools/keyer_isa.py fw/usb_power_delivery.s fw/usb_power_delivery_crc.s | tar -x -C $T && (cd $T && python3 -c "
import sys; sys.path.insert(0,'tools'); import keyerasm
for f in ('usb_power_delivery','usb_power_delivery_crc'): print(f, len(keyerasm.assemble_lines(open('fw/%s.s'%f).read())[0]))")   # 254, 247
```

**E. Shift by n**, `SHL r, n` / `SHR r, n` in the five unused low bits of
the ALU1 shifts: 115 words in 31 programs (dcf77, ook_oregon,
usb_power_delivery 4 runs each), 7 sites in loops.

**F. Byte handling.** `POP` of two bytes into one register 114 words (22
programs); `POP` into the high byte 66 (38); `MOV` with swap 72 (35);
branch on zero or non-zero without `CMPI r, 0` 74 (43). Each is small;
together about 300 words, almost none in loops.

**G. 512 words in tiles 1 and 2.** can (0 free), usb_power_delivery (2)
and usb_ls_device (3) are at the 256-word limit and can.s lost features
to it (D-064); all three already fit tile 0. This matters only for
running two of them at once. Area is part 1's subject.

**H. Fractional timer period.** S/PDIF only (2.4).

**Not supported by the firmware:** a parity instruction (138 words in 14
programs, 42 of them in dcf77 alone and 58 inside bit loops, where the
parity is one `XOR` per bit beside work the loop does anyway; what an
instruction would save was not counted); clock recovery in the serializer
(candidate 3b): no program waives or works round receive tolerance, and
the 50 MHz refusal of 10BASE-T is the transmit divider; the hardware bit
flip (3c): one 28-word demo (`bitflip.s`) does it in software with edges
within 2 cycles of the bit, and nothing in the catalogue asks for more; an
unsynchronised pass-through (3d): the only related figure is ad79x0's 250
ns reply against 40 ns, which is a core reply, not a passed signal.

### Not measured, and soft spots

- No simulation was run: every cycle and rate figure is a static slot
  count. The rates A, B and D "unlock" are counts of slots, not passing
  judges.
- The CRC slots-per-byte figures and the two-thread list were read by
  hand.
- `tags.csv` is hand-made. Known soft spots: `modbus.s` lines 107 to 108;
  em4100's column parity is only partly tagged; the CRC and parity
  classes count the computation, not sending or comparing the result.
- C's 204 words assume an 8-word read loop; D's range is two
  extrapolations from one port.
- The reasons PROTOCOLS.md gives for slow bit-banged rates (the bench's
  sample rate) were taken from that file, not checked against
  `docs/FACTORY_LOG.md`.
- Documents behind the sources at c622f4d: HANDOFF and D-103 on the
  PENDING list (2.5); `docs/isa.md`'s "version 0.3 (draft, not yet
  frozen)" header against ISA version 4 in `tools/keyer_isa.py`.
