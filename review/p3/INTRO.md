Five candidates, each with a spec note, an RTL sketch under `review/p3/`,
Yosys area by the repository's recipe (`synth/run_sram.ys`'s commands, typ
liberty), a pre-layout timing estimate (ABC, logic only, no wires) and the
cost to verify. No layout was run for any of them. Shares are of the
1,208,170 um^2 core; the frozen chip is 497,326 um^2 by the same recipe and
815,458 um^2 of standard cells in layout run 51012864700 (1.64 times).

| | Candidate | Yosys area | Share of core | Worst path (slow, pre-layout) | Checked here | To verify | Verdict |
|---|---|---|---|---|---|---|---|
| 3a | CRC unit of `s3a`, `chain` restructured | +11,333 um^2, +64 flops (tile 0) | 0.94% | tile 8.80 -> 10.72 ns, becomes the worst path; `s3a`'s own layout: slack +1.24 ns against +2.08 | proven equal to `s3a`'s unit, 64 of 64; lint clean | rebase (8 conflicts, none in `src/`), suite, one gds; no mutation run has covered it | not worth the slack: 7 firmware words measured, 359 at most |
| 3b | Filtered phase for the Manchester receiver | +1,335 um^2, +7 flops | 0.11% | 6.00 -> 6.42 ns in the serializer (mapping noise) | 720 simulated logs equal with the filter off | 2 to 3 session-days, 45 to 50 runner-hours | do not add: there is no offset gap, and it buys random jitter only |
| 3c | Hardware-timed flip in the crossbar | +3,125 um^2 (8/8 bits, one shot) to +8,784 (16/16 with delay) | 0.26% to 0.73% | front end 2.83 -> 4.43 ns, far from the worst | bench, 8,675 cycle checks; no proof | about one session, one gds | sound and small; no firmware asks for it |
| 3d | Direct pass-through, no synchroniser | +240 um^2 (`uo[2]`, `uo[3]`) to +1,790 (14 outputs), 0 flops | 0.02% to 0.15% | pad to pad 1.6 to 3.3 ns typ in the block, against 19.7 to 37.0 ns today | proven equal to keyer-s5's crossbar with the bit off, 80 of 80; bench | about two days, one gds; no SDC change needed | cheap; one unverified fact first (below) |
| 3e A | Tick-timed pin writes, three tiles | +1,339 um^2, 0 flops | 0.11% | pin-strobe path 3.69 -> 4.19 ns, not the worst | proven equal with the new encodings unused, 605 of 605 and 597 of 597; bench | about 2 session-days | first addition: 361 words in 71 programs |
| 3e B | Pin shifts, on top of A | +866 um^2 more (A + B 2,205), 0 flops | 0.18% for both | as A (4.40 ns for A + B) | as A | about 1 more session-day; CI about 16 hours for both | second: 183 more words, timed bit from 3 slots to 1 |

Three things the sizing found that the brief or part 2 did not expect:

- **3b: the receivers already recover the clock.** Both re-time on every line
  edge. Measured on the frozen RTL, 10BASE-T receive takes +200,000 /
  -250,000 ppm of offset and low-speed USB +68,000 / -69,000 ppm (15,000
  asked, FACTS U1). The one open point is 10BASE-T edge jitter (16.5 ns
  between consecutive edges tolerated), and the standard's receiver figure
  is not in FACTS: +-13.5 ns here is **unverified, from memory**.
- **3d: the flow already allows it.** Run 51012864700's SDC gives a pad-to-pad
  path 9.75 ns and the estimate leaves about +4.3 ns at the slow corner. That
  Tiny Tapeout's top level accepts a combinational path through a project is
  **unverified (no FACTS row)** and must be fetched before building it.
- **3e corrects part 2's `TOP2.md`** on three points: 30 of B's 183 sites are
  not a textual replacement (`WAITD ; WRC ; SHL` writes the old carry); a
  software clock goes from clock/8 to clock/4 only unrolled (clock/10 to
  clock/6 in a `DJNZ` loop); and the timed forms act in the completing slot,
  one slot earlier against the tick, so a port must re-check its sampling
  point.
