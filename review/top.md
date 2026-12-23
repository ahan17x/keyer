# Independent review of Keyer at `keyer-s5`

Written 2026-12-23 by a fresh reviewer session on branch `review`. The chip
is frozen at tag `keyer-s5` (= `rtl-freeze` = ff7279b; `src/` identical to
gds run 51012864700's). This review changes nothing in it: it measures and
proposes. Every claim carries a command that reproduces it; the scripts and
scratch RTL are under `review/` (`review/README.md` says how to set `LIB`
and `RUN`). This file is generated: `python3 review/assemble.py` builds it
from `review/top.md` and the `SECTION.md` of each part.

## If there were one more layout run

D-101 says no new features, and nothing below argues with that: this is the
answer to "if". The frozen layout has 815,458 um^2 of standard cells at
75.9% utilisation and +2.079 ns of setup slack at the slow corner; area is
the binding constraint (D-083). Areas are Yosys figures by the repository's
recipe (frozen chip 497,326 um^2; the layout is 1.64 times that), share of
the 1,208,170 um^2 core in brackets. **No layout was run for any of this.**

In this order, stopping wherever the time runs out:

| # | Change | Area | Evidence | Risk |
|---|---|---|---|---|
| 1 | **Share the core datapath** in both cores: one ALU adder, one zero detect, one PC-relative adder. No spec, ISA or model change. | **-9,858 um^2** (-0.82%); -10,484 and -11,333 under two other mappings | proven equivalent to the frozen cores, 605 of 605 and 597 of 597 points (1.5) | one more mux level on worst paths 1 to 3: est. +0.3 to +0.6 ns of their +2.08 to +2.5 ns |
| 2 | **Tick-timed pin writes** `SETW CLRW WRCW OUTRW`, all three tiles, in bits of existing encodings that no program sets | +1,339 um^2 (+0.11%), 0 flops | `WAITD k` then a pin write is the commonest fusable pair in the firmware: 361 words in 71 of 129 programs, 195 of them in bit loops (2.1, 2.6); with the encodings unused the cores are proven unchanged (3e) | the pin strobe now waits for the `WAITD` compare: est. +2.5 to +3.0 ns slack |
| 3 | **Pin shifts** `SHLO SHRO SHLI SHRI`, with timed forms, on top of 2 | +866 um^2 more (+0.07%), 0 flops | 183 more words; a timed data bit goes from 3 slots to 1: 30 Mbit/s unrolled and 15 in a loop against 10 and 7.5 today (3e) | ten times item 2's gates; 30 of the 183 sites need the loop re-cut, not a textual swap |
| 4 | **Direct pass-through** on `uo[2]` and `uo[3]`: PASS bit 4 (stored, unused today) selects the raw `ui` pad | +240 um^2 (+0.02%), 0 flops | pad to pad 1.6 to 3.3 ns typ inside the block against 19.7 to 37.0 ns today, 16.7 ns of which is sampling jitter; the run's SDC already allows it, about +4.3 ns slack; proven equal to the frozen crossbar with the bit off, 80 of 80 (3d) | that Tiny Tapeout accepts a combinational path through a project is unverified: fetch it into FACTS first. Outputs no longer all change on a clock edge |
| 5 | **Hardware-timed flip** in the crossbar: after N edges on a pin, invert the passed pins for M clocks (8-bit N and M, one shot) | +3,125 um^2 (+0.26%), 27 flops | the flip lands 1 clock after the Nth edge on a one-clock grid; firmware manages e + 5 or e + 6 on a two-cycle grid (3c). No program in `fw/` asks for it: it is here because flips are the README's headline | bench only, no proof yet; about one session |

Items 1 to 5 together: **-4,288 um^2**, so the run needs no area found
elsewhere. Items 2 and 3 cost about 3 session-days and 16 CI hours to
verify under the merge rule (spec, `keyer_isa.py`, model, `keytiming.py`
anchors, lineage, mutation); no firmware has to be ported.

In the same commit, at no area: `info.yaml:6` still says "Two-thread
pin-oriented CPU" (frozen file), and `docs/info.md`, which becomes the
datasheet, claims CAN "error counters and bus-off" (`fw/can.s` lists both as
not implemented) and that pass-through inversion NACKs an I2C byte
(`docs/faults.md` says pass-through cannot sit in-line on I2C). Part 4 has
41 such findings; the README draft's "No CRC hardware" is also wrong (the
serializer has CRC-5, CRC-16 and CRC-32).

What I would leave out, and why:

- **The CRC unit (3a).** +11,333 um^2 (+0.94%) and it becomes the worst
  path: its own layout run closed at +1.24 ns against +2.08. The lint fix
  is done and proven (64 of 64), but the one port that exists saved 7
  firmware words; the ceiling is 359.
- **Clock recovery (3b).** There is no gap to close: the receivers re-time on
  every edge and take +200,000 / -250,000 ppm (10BASE-T) and +-68,000 ppm
  (low-speed USB, 15,000 asked). What is missing is a FACTS row for the
  802.3 receiver jitter figure, which costs no area.
- **512 words in tiles 1 and 2.** +17,183 um^2 of macro per tile, and the
  512-word macro's 6.66 ns clock-to-output (5.3 ns for the 256) starts every
  one of the 1,000 worst paths. Three programs are within 2% of 256 words
  (2.3); a program-memory read (`LDM`, 2.6, not sized) would help them more.
- **The FIFO `mem2reg` attribute.** Proven, removes 48 flops, but its sign
  depends on the mapping (-8,469 to +4,380 um^2). One run of the layout
  flow's synthesis step settles it; until then it is not counted.

The largest numbers found are not in the chip at all, and are a decision
for Ahan, not a change I would slip into the one run: **6,120 hold cells,
99,533 um^2 (12.2% of standard-cell area)**, 4,684 of them on a flop's own
enable loop, where launch and capture are the same clock pin; they exist
because the flow's 0.25 ns clock uncertainty is applied to hold. With
5,142 tie cells (37,319 um^2; 5,006 of them on flops' unused asynchronous
reset pins) that is 16.8% of the standard-cell area (1.2). No idea here makes any path faster:
the limit is the SRAM's access time plus distance, not logic depth (1.4).

Not done: no layout, lockstep, golden-model or mutation run on any sketch;
standards' receiver figures in 3b are from memory; `WORKLOG.md` and
`docs/HANDOFF.md` are left to the hardware session.
