# Concurrency matrix: three catalogue protocols on one chip at once (F-015 b)

Pre-registered: this file, up to section 9, is committed and pushed
before any triple of the draw is run and before the round's value exists.
Section 10 is filled in afterwards and nothing above it changes. A
correction to the rule after the push is a new dated paragraph in section
10, never an edit above it.

## 1. The question

Keyer-N has three tiles. They share only the pads, through the crossbar
(SEMANTICS 16.3), and the host front end. Each catalogue protocol was
judged alone, on one tile. Does each still pass its own judge when two
others run beside it on the same chip, in the same cycles? If a protocol
passes alone and fails beside others, that is the finding.

## 2. The pool

Every judge in `tools/judges/` whose row in `docs/PROTOCOLS.md` reads
`pass`, at the commit that adds this file: **108 judges** (tiers 1 and 2,
and the three serializer-mode-3 versions). The UART reference judge
(`test_judge_uart.py`) is not a catalogue protocol and is left out. Pool
number n (1 to 108) is the judge's name (`test_judge_NAME.py` without
prefix and suffix) in sorted order, as Python's `sorted()` orders the
names.

## 3. The draw

The beacon, its checks and the relays are those of `docs/catalogue.md`
section 2 (drand quicknet, FACTS R1 to R3).

| | |
|---|---|
| **Round** | **35041012** |
| Round start | genesis 1692803367 + (35041012 - 1) x 3 = 1797926400 = **2026-12-22 08:00:00 UTC** |

The push that adds this file is made at least one hour before the round
starts. Its time is recorded in section 10 from GitHub's record of the
push. Both relays must return the same randomness and signature, and
SHA-256 of the signature must equal the randomness.

`R` is the round's randomness as 64 lowercase hex characters. Each triple
of pool numbers a < b < c gets the key SHA-256 of the ASCII string
`keyer-concurrency|R|a,b,c` (decimal, no spaces or padding). The draw is
the **150 triples with the smallest keys**, compared as lowercase hex
digests and taken in that order.

```python
import hashlib, itertools
R = "..."   # the round's randomness
key = lambda t: hashlib.sha256(("keyer-concurrency|%s|%d,%d,%d" % ((R,) + t)).encode("ascii")).hexdigest()
draw = sorted(itertools.combinations(range(1, 109), 3), key=key)[:150]
```

## 4. Placing a triple

Pins use isa.md's pin space: uio k is k, ui k is 8 + k, uo k is 16 + k.
The host interface pins (ui0 to ui2, uo0, uo1) belong to no protocol.

**Footprint.** A protocol's footprint on a tile is the union of:
- the pins its judge's `rtl_case` names in `pins`;
- the pins its firmware's `.equ` lines name (a symbol whose value is a
  pin name);
- every uo pin whose level changes, and every uio pin whose output enable
  is set, at any cycle of its solo run;
- every ui or uio pin whose outside level the case's models change in its
  solo run.

**Solo run.** The protocol alone on a three-tile golden model
(`tools/keyersim_n.KeyerN(3)`) on the given tile, the other tiles idle. Its
output pins are owned by its tile (OWN, exclusive) and its case runs as
the catalogue runs it: `rtl_case` at its own clock (the judge's
`RTL_CLK_HZ`, else 60 MHz), the inbox fed as `proto_judge.Rig` feeds it,
`check()` on what it records. Its judge sees pins through a view that maps
any moved pin back to the pin the judge knows.

**Tiles.** A protocol whose firmware needs more than 256 words, or tile
0's serializer mode 3, goes to tile 0. That is 4 of the 108:
`usb_hid_keyboard`, `nrf24l01_m3`, `sdcard_spi_m3` and `spiflash_m3`. The
other members fill the remaining tiles in pool-number order. A triple
with two members that need tile 0 is **not possible (tile 0)**.

**Moves.** Members are taken in tile order 0, 1, 2. Tile 0's member keeps
its pins. A later member keeps its pins if its footprint does not meet the
footprints of the members already placed. Otherwise each pin p where they
meet must be moved:
- The member's firmware must name p with `.equ` symbols. Every symbol
  equal to p is given, through the assembler's predefined symbols (`-D`,
  which win over `.equ`), the lowest pin of the same kind (uo2 to uo7, ui3
  to ui7, uio0 to uio7) that is in no member's footprint, its own
  included.
- The judge's view maps the new pin back to p.
- The member's solo run on its tile with the moves must pass its judge.

If any of these fails, the triple is **not possible (pins)**. Footprints
are then recomputed from the moved solo run.

## 5. The run

All three firmware are loaded, OWN is set (each tile owns its members'
output pins, exclusively), and each inbox is fed. The three tiles are
started in the same cycle by one CTRL write with all three selected
(SEMANTICS 16.2). The run lasts until the longest case's cycle count,
counted from that start. Each member's judge then runs its own `check()`
on its own view, as in the solo run. Each member's models see the chip's
pads through the same view.

A triple **passes** when all three members pass. A member **changes** when
its result in the triple differs from its solo run with the same tile and
moves.

## 6. What is reported

- How many of the 150 triples were possible, with the reasons for the
  others (tile 0, pins).
- How many possible triples passed.
- Every member that changed: the protocol, the triple, the tile, the
  moves, and what its judge said.
- Each protocol's appearances, moved or not, and its results.
- The development triples (section 9), separately.

## 7. The prediction

Made on 2026-12-22 before any run. It was made after a static look at the
pool, not at any result: 108 of the 109 judged firmware name every pin by
`.equ` alone (`sae_j1850_vpw` also uses a pin literal), and 4 need tile 0.

- **Possible: 135 of 150** (90%). The misses come from pins fixed by an
  engine (capture or replay groups, the serializer's pin set) that `.equ`
  cannot move, from inputs that clash, and from the rare triple with two
  tile-0 protocols.
- **Passed: every possible triple.** The tiles share nothing but the
  pads, and the pads are kept apart.
- **Members that change: none.**
- **RTL sample (section 8): the RTL's pads equal the model's in every
  cycle** of every sampled triple.

The prediction is wrong if a possible triple fails, or if any member
changes. Those are the results worth reporting, not hiding.

## 8. Where it runs

- **The model, in CI:** `tools/concurrency.py` and
  `tools/test_concurrency.py`, in a workflow of its own
  (`.github/workflows/concurrency.yaml`), sharded, sigrok installed as in
  the `faults` workflow. It runs on demand and when its own files change;
  F-015 3 holds the runners.
- **The RTL, nightly:** two possible triples a night, taken in draw order,
  are replayed into the three-tile RTL with every input of every cycle.
  The RTL's pads are compared with the model's in every cycle, as
  `test/test_faults.py` does for the fault matrix. A sampled triple passes
  when no pad differs.

## 9. Development

The harness is built and checked before the round on triples drawn with
`R` = 64 zeros (the development set). The 10 smallest keys under that `R`
are run while the harness is built, and their results are reported in
section 10, apart from the draw. If one of them is also drawn, it is
counted in the draw like any other; its earlier development run is noted.

## 10. Results

### 2026-12-22, before the round: what the harness does where sections 4 and 5 are silent or wrong

Written while building `tools/concurrency.py` on the development set, before
round 35041012's value existed, and pushed before 07:00 UTC. Sections 1
to 9 were pushed in 9bc2bd4 at 03:11:14 UTC, 4 h 49 min before the round,
as GitHub's repository activity for `refs/heads/fw` records it (`gh api
repos/ahan17x/keyer/activity`). That push carried `[skip ci]`, so no
workflow run records it. Nothing above is changed. Where this paragraph and sections 4 and
5 differ, the harness follows this paragraph.

1. **One clock.** A chip has one clock, and the pool's cases are judged at
   clocks from 2 kHz (`dcf77`) to 60 MHz (each judge's `RTL_CLK_HZ`, F-005).
   A triple runs at the **highest of its members' clocks**. Each member's
   case is its judge's `rtl_case(that clock)`, and its solo runs are at
   that clock too. Two new "not possible (clock)" cases:
   - a member fails alone at that clock;
   - the longest case is more than **8,000,000 cycles** at that clock.
     The model runs about 30,000 cycles a second, and `dcf77`'s one
     minute of DCF77 is 3.6e9 cycles at 60 MHz.

   Over all 204,156 triples of the pool, 11.8% are over the 8,000,000-cycle
   limit, computed from each case's cycles at its own clock scaled to the
   triple's. That is a property of the rule, computed over every triple,
   not a look at the draw.
2. **Which symbols name a pin.** Some firmware name pins by number, for
   example `.equ SCL, 4` with no pin name, so "a symbol whose value is a
   pin name" misses them. A symbol **names a pin when an instruction uses
   it in a pin operand**, as keyer_isa's "pin" fields define those
   operands. Its value is the one at the case's clock and symbols. Both
   the footprint's static part and the moves use these symbols. A pin used
   only through an engine is named by no symbol and cannot be moved, for
   example the serializer's MISO in the `_m3` firmware.
3. **The solo run's ownership.** The footprint is not known before the
   solo run, so in it the member's tile owns every uio and uo pin.
4. **Each member's run ends with its own case.** Its recording, its
   outbox and its line models stop at its own case's cycle count, as in
   its solo run, even when the triple runs longer. Its firmware keeps
   running on pins that no other member uses.
5. **Where the draw runs.** GitHub starts a dispatched workflow only from
   the default branch, and this session does not move master. So the
   draw runs on the push to `fw` that sets `DRAW_R` in
   `tools/concurrency.py` and whose message holds `[conc-draw]`. It runs
   on 8 shards. The merged results are committed as
   `docs/concurrency_results.json`, which the nightly RTL sample reads.
6. **The prediction.** Section 7's prediction stands and is the one
   scored. It did not foresee item 1. Item 1 alone is expected to make
   about 12% of the 150 triples not possible, so the expectation, made now
   and not scored, is about 120 possible triples, all of them passing.

### Development set (R = 64 zeros)

Run on 2026-12-22 from about 03:16 to 03:47 UTC with `tools/concurrency.py dev`, on this
machine, one process (31 min of CPU for the ten). **10 of 10 possible, 10 of 10
passed; no member changed.** Moves are physical pin for the pin the judge
knows.

| Order | Triple | Clock | Cycles | Tile 0 | Tile 1 | Tile 2 | Result |
|---|---|---|---|---|---|---|---|
| 1 | 38,64,82 | 60 MHz | 4,686,262 | `ir_nec` | `nrf905` (uo5 to uo2) | `sdcard_sd` (uo5 to uo3) | passed |
| 2 | 19,66,77 | 60 MHz | 256,200 | `cfp` | `onewire_link` (uio4 to uio0) | `rgb_led_spi` | passed |
| 3 | 18,25,96 | 20 MHz | 3,948,000 | `cec` | `ds2408` (uio4 to uio0) | `swim` (uio4 to uio1) | passed |
| 4 | 8,55,97 | 60 MHz | 679,800 | `amulet_ascii` | `miller` (uo5 to uo2) | `t55xx` (uo5 to uo3) | passed |
| 5 | 10,20,95 | 60 MHz | 291,667 | `arm_itm` | `cjtag` (uo5 to uo2) | `stepper_motor` (uo5 to uo3) | passed |
| 6 | 10,29,48 | 60 MHz | 721,200 | `arm_itm` | `edid` | `ltc26x7` (uio4 to uio0, uio5 to uio1) | passed |
| 7 | 45,50,69 | 12 MHz | 3,822,843 | `lin` | `max72xx` (uo5 to uo2) | `ook_oregon` (uo5 to uo3) | passed |
| 8 | 31,45,77 | 60 MHz | 448,751 | `eeprom93xx` | `lin` | `rgb_led_spi` (uo5 to uo2) | passed |
| 9 | 14,65,92 | 60 MHz | 537,600 | `avr_isp` | `nunchuk` | `ssi32` (ui3 to ui6, uo5 to uo2) | passed |
| 10 | 1,31,42 | 60 MHz | 49,800 | `ad5626` | `eeprom93xx` (uio4 to uio0) | `jtag_ejtag` (ui3 to ui6, uo5 to uo2, uo6 to uo3) | passed |

Checks of the harness itself (`tools/test_concurrency.py`):
- A small triple whose members all send on uo5 (`flexray`, `lfast`,
  `sipi`, 6,124 cycles at 60 MHz) passes with two moves.
- The same three left together on uo5 (a three-way wired-AND) fail, all
  three of them. A clash the rule missed would therefore show.
- `sipi` moved to uo3 with its view not told fails: the judge looks at
  uo5 and sees nothing.
- The same small triple replayed into the three-tile RTL
  (`test/test_concurrency.py`, `KEYER_CONC_TRIPLE=35,44,87`) has every pad
  equal to the model's in all 61,089 cycles, from reset.

### The draw

Round 35041012 of drand's quicknet chain (52db9ba7…e971), due 2026-12-22
08:00:00 UTC, was fetched at 08:00:14 UTC from both relays (section 2, by way of `docs/catalogue.md` section 2),
`api.drand.sh` and `drand.cloudflare.com`. The two answers are identical, and
in each the randomness is sha256 of the signature:

- signature `ae97607980986da7596ecac302d948dc1c58cc26640ca27404717a1dd306df8d3a77a1d3c3eaba309e0e8b1b4390aab0`
- randomness **R = `4ec16474f9252c39e347f1aa49f1bb60f337ddac9849b4b619a19a2385157247`**

GitHub's activity record for `fw` gives the pushes before the round:
the pre-registration (9bc2bd4) at 03:11:14 UTC and the amendment (ed8a0a3) at
03:49:40 UTC, 4 h 49 min and 4 h 10 min before it. Nothing in the rule, the
pool or the prediction changed after the round.

`tools/concurrency.py draw R 150` gives the 150 triples; the first five are
34,44,89 (`enc28j60`, `lfast`, `spdif`), 5,52,98 (`adns5020`, `mdio`,
`tca6408a`), 4,27,33 (`adf435x`, `ds28ea00`, `em4305`), 8,36,66
(`amulet_ascii`, `graycode`, `onewire_link`) and 1,13,80 (`ad5626`, `aud`,
`sbus_futaba`). `DRAW_R` in `tools/concurrency.py` holds R, and the push that
set it ran the draw on the model in CI (workflow `concurrency`, 8 shards).

That first run (9a61b6a, run 51005944156) judged nothing. Its model job had
no pytest, which the judges import, so all 150 triples stopped with a
harness error, and the shards still passed (FACTORY_LOG FB-028). The fix's
push ran the same 150 triples again; R and the rule are unchanged.

### Results

Run 51006681510 on caa89f1, 8 shards on the golden model, 2026-12-22
08:05 to 09:09 UTC. Every triple's record is in
`docs/concurrency_results.json`; `tools/concurrency.py report
docs/concurrency_results.json` prints the full table.

| | Triples |
|---|---|
| Drawn | 150 |
| **Possible** | **84** |
| **Passed** (all three members) | **84** |
| Failed | 0 |
| Not possible: pins | 31 |
| Not possible: clock | 35 |

- **Members.** The 84 possible triples are 252 member runs of 94 different
  protocols. All 252 passed in the triple and all 252 passed alone at the
  triple's clock.
- **Changed.** **No member's result changed** when two others ran beside
  it.
- **Moves.** Every possible triple needed at least one move, 193 moves in
  all. Each was judged on the moved pin through its view.
- **Clocks.** 76 of the 84 ran at 60 MHz; the others at 24, 20, 10 and
  8 MHz. The longest was 4,686,262 cycles.

Why the 66 were not possible:

| Reason | Triples | Members that caused it |
|---|---|---|
| Pins: a clashing pin is not named by a symbol, so it cannot move | 23 | `spdif` 5, `seven_segment` 5, `aud` 3, `sae_j1850_vpw` 3, `usb_power_delivery` 3, `usb_packet` 2, `ltc242x` 1, `usb_request` 1 |
| Pins: no free pin of the same kind | 6 | `tdm_audio`, `x2444m`, `ir_sirc`, `st7735`, `t55xx`, `nes_gamepad` |
| Pins: the moved member fails alone | 2 | `xy2_100` (uio4 to uio0), `usb_power_delivery` (uio4 to uio0) |
| Clock: the longest case is past 8,000,000 cycles | 17 | `ook_oregon` 6, `morse` 5, `dcf77` 4, `rc_encode` 2 |
| Clock: a member's case exists only at 250 kHz | 18 | `ook` 7, `rfm12` 6, `dsi` 4, `ir_rc5` 1 |

The last row is how the harness applied amendment item 1. These four
judges' `rtl_case` builds its case at the judge's `RTL_CLK_HZ` of 250 kHz
whatever clock it is given. So at a triple's higher clock the member has no
case, and the triple counts as not possible (clock). The report's text for
them, "rtl_case takes no clock", is loose wording for this. The 11.8%
estimate of item 6 counted only the cycle limit and did not foresee these
18.

### Against the prediction

| Section 7 | Predicted | Result | |
|---|---|---|---|
| Possible | 135 of 150 | **84** | missed |
| Passed, of the possible | all | **84 of 84** | held |
| Members whose result changes | none | **none** | held |

The amendment's unscored expectation of about 120 possible was also too
high.

The count missed because the prediction assumed that most clashes could be
moved and that only the cycle limit would rule triples out. In fact:
- 23 triples clash on a pin that firmware names directly, not through a
  symbol, so the rule cannot move it;
- 18 meet a judge whose RTL case exists only at 250 kHz.

What the prediction was about held: when three protocols share the chip,
no protocol's result changes. That covers 84 triples, 252 member runs and
94 protocols.

### On the RTL

From 2026-12-23 the `concurrency` workflow's nightly job replays two
possible triples a night, in draw order, into the three-tile RTL, pad for
pad (`test/test_concurrency.py`). Its results are added here as they come.
