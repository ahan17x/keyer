# The top two hardware additions the firmware supports (for sizing)

Firmware measured: `fw/*.s` at `origin/fw` = c622f4d, 129 programs, 11,588
words. Every figure below is printed by a script in `review/p2/`
(`idioms.py`, `tables.py`, `encoding_space.py`, `classify.py`); the full
ranking is `review/p2/SECTION.md` 2.6. Section and rule numbers are
`docs/SEMANTICS.md` at `origin/fw`.

```sh
python3 review/p2/idioms.py           # the idiom counts quoted here
python3 review/p2/encoding_space.py   # free encodings; no firmware word uses the ones proposed
```

Ranking in one line: **A, tick-timed pin writes** (361 to 495 words, 71 to
88 programs) and **B, pin shifts** (183 more words on top of A, 123 sites in
bit loops) are the top two. A third, of a different kind, is described at
the end because it is the only one that helps the programs at the memory
limit: **C, a program-memory read**. The CRC unit of branch `s3a` ranks
below all three by words (candidate 3a sizes it already).

## A. Tick-timed pin writes: `SETW`, `CLRW`, `WRCW` (and `OUTRW`)

**What the firmware does today.** The commonest two-word sequence that one
instruction could replace is `WAITD k` followed by a pin write: 495 times
in 88 of the 129 programs, 241 of them inside bit loops (4.3 % of all
firmware words are the `WAITD` half). k is 1 in 281 cases, 2 to 4 in 81,
0 in 6, above 4 in 127. The pin write is `SET` 213, `CLR` 189, `WRC` 71,
`OUTR` 22.

**The instruction.** A pin write that first waits for the thread's timer,
exactly as `WAITD k` does, and writes the pin in the slot in which the
wait completes.

| Mnemonic | Encoding (major C, PIN: `1100 ffff t xx ppppp`) | At slot c |
|---|---|---|
| `SETW p, k` | f = 0 (`SET`), t = 1, xx = k - 1 | `target = DEADLINE(c) + k`. Completes iff `reached(NOW(c), target)`; then `DEADLINE <= target` and `pinwrite(p, 1)` (5.3), both registered at the end of c. Blocks otherwise, changing nothing (7.1). |
| `CLRW p, k` | f = 1 (`CLR`), t = 1, xx = k - 1 | the same with `pinwrite(p, 0)` |
| `WRCW p, k` | f = 10 (`WRC`), t = 1, xx = k - 1 | the same with `pinwrite(p, C(c))` |
| `OUTRW p, rs` | major D (`1101 rrr fff x ppppp`), f = 0 (`OUTR`), x = 1 | the same with k = 1 and `pinwrite(p, rs[0])` |

k = 1..4. Flags unchanged. No new state: the wait is 6.2's `WAITD` rule,
the write is the existing pin write, gated by "completes". With t = 0 and
xx = 0 the three instructions are today's `SET CLR WRC`.

**Encoding space.** Bit 7 (T) and bits 6:5 of `SET CLR WRC`, and bit 5 of
`OUTR`, carry nothing today (7.4: "The T bit has no meaning for any other
instruction of the PIN and XFER majors and is ignored there"). No word of
the 129 programs sets them (`encoding_space.py`: 0 hits, 0 non-canonical
words), so the lineage rule is one more "no program uses" constraint in
section 17, like stage 3a's constraint 8. No sub-opcode is spent.

**Timing consequence to state in a spec.** With `WAITD k ; SET p` the edge
is registered at the end of the slot *after* the one in which the wait
completes; with `SETW p, k` it is registered at the end of the completing
slot, two cycles earlier relative to the tick. Every edge a loop makes
moves by the same two cycles, so periods do not change; a program that
mixes fused and unfused writes on related edges must count the difference.

**What it saves.** 361 words in 71 programs with the encoding above
(`timed_pin_write_enc`; 495 if k were not limited to 4), 195 of the 361 in
bit loops, where each is one slot (two cycles) less per edge. Largest:
sipi 28, lfast 20, eeprom24xx 19, mcp230xx 18, tca6408a 17, atsha204a 16,
cjtag 16, microwire 13. A clock made by software
(`WAITD 1 ; SET ; WAITD 1 ; CLR`, four slots) becomes two slots: the
fastest timer-paced clock one thread can make goes from clock / 8 to
clock / 4 (7.5 to 15 MHz at 60 MHz). No program at the memory limit gains
more than 4 words (can.s 4; usb_power_delivery, usb_ls_device and
usb_hid_keyboard have no such sequence).

**Before and after** (`fw/adf435x.s` lines 78 to 90 at c622f4d, the bit
loop and the latch pulse; 13 words become 9, the loop's 8 slots become 6):

```
bit:    wrc     DAT             ; DATA = this bit (CLK is low)      bit:    wrc     DAT
        waitd   1                                                           setw    CLK, 1
        set     CLK             ; rising edge                               shl     r2
        shl     r2                                                          rcl     r1
        rcl     r1              ; C = next bit                              clrw    CLK, 1
        waitd   1                                                           djnz    r4, bit
        clr     CLK             ; falling edge
        djnz    r4, bit
        waitd   1               ; CLK low one tick before LE rises          setw    LE, 1
        set     LE              ; latch the word                            clrw    LE, 1
        waitd   1
        clr     LE
        jmp     word                                                        jmp     word
```

**Cost to verify (estimate).** One new completion condition on four
existing opcodes; the golden model and RTL each gain a branch. Tests: the
`WAITD` vectors of `tools/test_iss.py` rerun with the fused forms (on
time, late, k = 1..4, timer disabled, deadline wrap), lockstep, the
lineage proof of section 17 with the new constraint, and
`tools/keytiming.py` must treat the three as anchors (today `ANCHORS =
("SETT", "SETD", "WAITD")`), which is the largest tool change.

## B. Pin shifts: `SHLO`, `SHRO`, `SHLI`, `SHRI`, each with a tick-timed form

**What the firmware does today.** Serial data leaves a register one bit at
a time through the carry: `SHL r` (or `SHR r`) puts the bit in C and
`WRC p` writes it, with a `WAITD` between them when the bit is timed.
Data arrives the other way: `RDC p` then `RCL r` (or `RCR r`).

| Sequence | Matches | Programs | In bit loops |
|---|---|---|---|
| `SHL\|SHR r ; WAITD k ; WRC p` | 52 | 20 | 27 |
| `WAITD k ; WRC p ; SHL\|SHR r` (the same loop cut at another point) | 30 | 10 | 14 |
| `SHL\|SHR r ; WRC p` | 39 | 28 | 32 |
| `RDC p ; RCL\|RCR r` | 62 | 41 | 50 |

**The instructions.** Major D (PINR, `1101 rrr fff x ppppp`) has
sub-opcodes 2 to 7 free and one unused bit (x, bit 5).

| Mnemonic | f | At slot c (x = 0) | Equals today's |
|---|---|---|---|
| `SHLO p, r` | 2 | `v = r[15]`; `r <= r << 1`; `C <= v`; `Z <=` (new r = 0); `pinwrite(p, v)` | `SHL r ; WRC p` |
| `SHRO p, r` | 3 | `v = r[0]`; `r <= r >> 1`; `C <= v`; `Z <=` (new r = 0); `pinwrite(p, v)` | `SHR r ; WRC p` |
| `SHLI r, p` | 4 | `r <= {r[14:0], level(c)[p]}`; `C <= r[15]` (old); `Z <=` (new r = 0) | `RDC p ; RCL r` |
| `SHRI r, p` | 5 | `r <= {level(c)[p], r[15:1]}`; `C <= r[0]` (old); `Z <=` (new r = 0) | `RDC p ; RCR r` |

With x = 1 (`SHLOW SHROW SHLIW SHRIW`) the instruction first waits as
`WAITD 1` does (complete iff `reached(NOW(c), DEADLINE(c) + 1)`, then
`DEADLINE <= DEADLINE + 1`) and does the above in the completing slot;
blocked, it changes nothing. The flags and the register are exactly what
the two-instruction sequence leaves, so a port is a textual replacement.
`level` is the synchronised level of 5.2, as `RDC` reads it.

**Encoding space.** Four of the six free PINR sub-opcodes; no firmware
word decodes there (`encoding_space.py`). An undefined encoding completes
with no effect today (2.2), so the lineage constraint is again "no
program uses them".

**What it saves.** Alone: 104 + 60 + 39 + 62 = 265 words. On top of A
(which already turns the timed ones from three words into two): 52 + 30 +
39 + 62 = 183 words, 123 of the sites in bit loops. Largest: lfast (29
sites), sipi (24), maple_bus (8 shift-ins), sle44xx (7). A timed data bit
costs one slot instead of three (`SHLOW`), so an unrolled byte goes out at
clock / 2 (30 Mbit/s at 60 MHz) and a `DJNZ` loop at clock / 4; today the
same two shapes give clock / 6 and clock / 8. That is what FlexRay at its
original 10 Mbit/s needs (6 cycles a bit at 60 MHz, three slots; today's
loop is 9 slots with the CRC in it, SECTION.md 2.4), together with a CRC
out of the bit loop. These rates are static slot counts, not simulations.

**Before and after** (`fw/lfast.s` lines 78 to 99 at c622f4d, one byte of
the 5 Mbit/s transmitter, bits 7 to 1; 22 words become 9):

```
byte:   WAITD 1                                   byte:   WRCW  TX, 1         ; bit 7 (C from the SHL before `byte`)
        WRC   TX          ; bit 7                         POP   r1
        POP   r1          ; next byte                     SWAP  r1
        SWAP  r1                                          SHLOW TX, r0        ; bit 6
        SHL   r0                                          SHLOW TX, r0        ; bit 5
        WAITD 1                                           SHLOW TX, r0        ; bit 4
        WRC   TX          ; bit 6                         SHLOW TX, r0        ; bit 3
        SHL   r0                                          SHLOW TX, r0        ; bit 2
        WAITD 1                                           SHLOW TX, r0        ; bit 1
        WRC   TX          ; bit 5
        SHL   r0
        WAITD 1
        WRC   TX          ; bit 4
        ...               ; bits 3 and 2 the same
        SHL   r0
        WAITD 1
        WRC   TX          ; bit 1
```

(Bit 7 uses A's `WRCW`: its `SHL` is before the label. With B and not A
it would stay `WAITD 1 ; WRC TX`, 10 words.)

**Cost to verify (estimate).** Four sub-opcodes in the PINR decoder; the
datapath needs the ALU's one-bit shift with the shifted-in bit taken from
the pin level (the `RCL`/`RCR` path with `level[p]` in place of C) and the
pin write's data taken from the shifted-out bit (the `WRC` path with that
bit in place of C). Tests: each of the eight forms against its
two-instruction equivalent on random registers, pins 0 to 23 (writes to
pins 8 to 15 ignored, reads of 16 to 23 return the drive, 5.2), both
thread parities, the blocked case; lockstep; lineage; `keytiming.py` (the
timed forms are anchors).

## C (third, not one of the two): a program-memory read, `LDM rd, rs`

Named here because A and B do nothing for the programs within 10 % of
their memory limit, and this does.

**What the firmware does today.** The core has no data memory and no way
to read program memory (`fw/i2c_slave.s` line 18), so constants are
instructions: `SERIC n ; CALL chk` per descriptor byte in
`usb_ls_device.s` (86 words for 43 bytes, in a program with 3 words
free), `LDW r, v ; CALL send` in `usb_hid_keyboard.s` (159 words in runs,
17 words free of 512) and `edid.s` (120 words), `LDI r0, byte ; RET` pairs
reached by `JMPR` in `i2c_slave.s` (2 words a byte). `tables.py` finds 470
words in such runs in 12 programs. Three of the four computed-jump timing
waivers exist only to walk such tables (`i2c_slave.s:194`,
`usb_hid_keyboard.s:372`, `usb_ls_device.s:320`).

**The instruction.** `LDM rd, rs`: `rd <= IMEM[rs[8:0]]` (`rs[7:0]` in a
256-word tile), Z set, C unchanged. Encoding: major 0 (ALU2, `0000 ddd
sss ffff xx`), f = 10 (10 to 15 are free). It takes two slots: at slot c
the thread presents `rs` to the memory port in cycle c + 1, the cycle in
which the port would have fetched that thread's next instruction (2.1:
the port serves thread t's fetch in the cycle before t's slot, so that
cycle is never the other thread's); at slot c + 2 the word is on the
memory's output, `rd` is registered and the instruction completes; the
next instruction is fetched in c + 3 and runs at c + 4. The other
thread's slots and fetches are untouched. The capture and replay engines
use the port only in fetch cycles of a thread that is not running (2.1,
14.1), so they never collide with a running thread's `LDM`.

**What it saves (estimate, not a measurement).** With the data at two
bytes a word and 8 words of loop per run (an assumption): about 204 words
in all: usb_hid_keyboard 84, usb_ls_device 56, edid 56, pan1321 5,
eth_10bt_tx 3 (`tables.py`). It takes usb_ls_device from 3 words free to
about 59 and usb_hid_keyboard from 17 to about 101, lets the three
table-walking `JMPR` waivers go, and gives `i2c_slave.s` four times the
bytes per word of host-loaded table.

**Cost to verify (estimate).** The only one of the three that touches the
memory port and adds a two-slot instruction: a per-thread "data read
pending" bit, an address mux input, and new rows in 2.1's fetch-validity
rule. It needs its own directed tests against the engines and the host
port (10.5) and a formal property that the other thread's fetch is never
displaced.
