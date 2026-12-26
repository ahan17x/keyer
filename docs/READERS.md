# What a first-time reader understands in ten minutes

Fresh readers (AI subagents that were told nothing about the project) were
given only the pages a judge meets first, a role and about ten minutes.
Each said what the chip is, what impressed them, what confused them, what
they did not believe, and where they stopped. This page collects the
findings, worst first. Fixes to the text of the main pages are left to
Ahan; only plain errors were corrected here (section 4).

**The pages:** `README.md`, the website's front page (`site/index.html`),
the playground (`site/playground/`), `docs/info.md`, `docs/EVIDENCE.md`,
`docs/SUBMISSION.md`, as they are on `master` at 35ea5a0 (2026-12-24).
Line numbers are that commit's. "(n of 4)" is how many of a round's
readers raised it without being asked.

The main pages keep their text between rounds, so every round meets the
same large problems again. A round counts as quiet when it finds nothing
significant that is not already in section 2.

**Rounds**

| Round | Date | Readers | Significant findings, new |
|---|---|---|---|
| 1 | 2026-12-26 | digital design engineer; verification engineer; FPGA engineer at a trading firm; someone with five minutes | 21 |

## 1. What they took away

All four described the chip correctly after reading: three small two-thread
processors with fixed instruction timing that bit-bang wire protocols, a
crossbar that can flip a bit in a passing signal, and capture and replay.
None got that from the top of the README. They got it from "Keyer in one
minute" (README:78), the datasheet's opening (info.md:7-17) and the
playground.

**What impressed them most**

| | Who | Where |
|---|---|---|
| The bit-flip demo: "explained the idea in five seconds" | 4 of 4 | the playground with "Flip one bit" on |
| The project attacks its own checks and publishes what got through | 3 of 4 | README:33-38, 65-67; SUBMISSION:165-172 |
| The timing model: one slot an instruction, free branches, `WAITD` | 2 of 4 | info.md:40-46, 102-108 |
| Tests against other people's open cores, which found two real firmware bugs | 3 of 4 | the website only (`site/index.html:278`); **the README never mentions it** |
| 9.17 billion compared cycles; 3,478 mutants accounted for | 3 of 4 | README:27, 46 |

**Where they stopped**
- README:6. All four stopped at the placeholder, then went on without
  knowing what the chip is for.
- README:51-76, the timing-proofs paragraph. All four started skimming
  here. Two of them jumped straight to line 78.
- README:288, the second placeholder. Two finished the page there.
- info.md:292, "How to test". Three of four, because they have no board.
- The website's protocol tables: skipped by all four.

## 2. Findings, worst first

### Significant

1. **The README opens with a placeholder.** README:6, "[First paragraph:
   Ahan writes this.]" (4 of 4). "I thought I had opened an unfinished
   entry." What the chip is first appears at line 78; until then the
   reader gets numbers about something not yet described. Three readers
   named the same single change: open with two to four plain sentences
   and put "Keyer in one minute" directly under them. info.md:7-17 nearly
   has the sentences.
2. **There is no account of how it was made, and the README points to it.**
   README:288 is a placeholder; the table at README:301 sends "How AI
   tools were used" there (4 of 4). SUBMISSION section 5 (line 257) has
   the text.
3. **"Session" reads as a person or a team.** README:27 "a separate QA
   session", :36 "a QA red team", :188 "a separate session that writes no
   firmware"; also EVIDENCE:88-94 and `site/index.html:313` (4 of 4). They
   pictured people, then learned from SUBMISSION:259 that these are Claude
   sessions. "That changed how I read *independent* everywhere." Even
   SUBMISSION does not say outright that the QA session and the writers of
   the hidden tests were AI sessions.
4. **"Independently written golden model" is not believed as worded.**
   README:25-26, 204-205 (3 of 4). Both sides come from one contract and
   from sessions of the same AI tool, so a shared misreading would pass
   lockstep and all 9.17 billion cycles. They want that risk named next to
   the claim, with what guards against it (outside decoders, outside
   cores, formal properties).
5. **The timing-proofs paragraph cannot be followed.** README:51-76 (4 of
   4): 26 lines with the theorem, its exceptions, the pins, a red-team
   story, the unproved list and a demonstration, before slots or cores are
   explained. Afterwards none could say what is proved. The trading-firm
   reader's question was whether a pin edge lands on the cycle the listing
   says. The answer is yes for `SET` and `CLR`, and it is buried at line 64.
   "Machine-proved for every program" (60) and "a written argument" (71)
   are ten lines apart.
6. **Two headline claims are taken back inside their own bullet.**
   README:30-38 "Netlist equals RTL, as far as the check reaches" and
   39-45 "could have stayed green" (4 of 4). The honesty was admired, but
   two readers trusted the results less and one could not tell if it was
   good news. **These lines are also out of date**: the checks have since
   been fixed, and the reruns on the frozen layout passed (`lec` run
   51659445477, `gl_full` 51659526282, `gl_catalogue` 51659529779). The
   same goes for EVIDENCE:74, :76 and SUBMISSION:158-164.
7. **There is no link to a page a judge can open.** The README does not
   link the website, and README:140-144 asks the reader to build the
   playground and run a web server (3 of 4). The public address,
   `https://ahan17x.github.io/keyer/`, redirects to a 3D layout viewer,
   and `/playground/` there is a 404 (checked 2026-12-26). The part they
   liked best is the part a judge cannot reach.
8. **The website announces that it is not finished.** "Draft: not
   published" (`site/index.html:12`, `site/playground/index.html:36`),
   "To come" for the video (:22) and the write-up (:363) (4 of 4). Line
   361 also says 32 of the project's figures are stale.
9. **No picture.** Neither the README nor the three docs pages has a block
   diagram, waveform, layout or screenshot (2 of 4). "For an architecture
   entry this is the biggest hole."
10. **Measured, simulated or proved?** Nothing near the top says that
    every claim about this chip rests on simulation, proof or layout
    analysis; README:228-239 and SUBMISSION:236-239 say it late (3 of 4).
    "105 protocols pass" (README:21) was read as the RTL, or as real
    devices.
11. **What "105 protocols" counts.** README:21 (4 of 4 wanted it
    explained). Tier 2 is mostly single chips on SPI, I2C or 1-Wire; tier 1
    includes `morse`, `graycode` and `stepper_motor`. The tier 1 list has
    no UART, SPI, I2C, CAN, JTAG or SWD, which are the protocols the README
    names, and no page says how those were tested. The website adds "QA has
    confirmed 104 of the 105" (:25).
12. **"None survives" is read as too strong.** README:46-49 (2 of 4). 72
    faults were not killed but "judged equivalent on a written reason":
    2 % of the total and more than half of the equivalents.
13. **What the mutation campaign left out is not said, and EVIDENCE had it
    wrong.** README:46 "in the frozen RTL" (1 of 4). EVIDENCE:78 said the
    older core's files were not mutated at all, so the reader concluded
    that two of the three cores were left out. The results file has 656
    faults in `keyer_s0_core.v`; only that core's other copied files were
    left out, and the equivalence proof covers those. EVIDENCE is corrected
    (section 4); the README could name the exclusion in the same line.
14. **The README's test command does not test the chip.** README:155
    `cd test && make` builds two cores by default (`test/Makefile:37`);
    the chip's own build is `make NCORES=3 MEM512=1` (EVIDENCE:71).
    README:25 says "111 cocotb tests ... on all three cores", but no one
    build runs all 111: they are 107, 109 and 110 passes, the rest skipped.
15. **Latency is missing.** The trading-firm reader looks first for pin-in
    to pin-out through firmware and did not find it. It exists:
    `docs/LATENCY.md` measures 5 or 6 clocks (67 to 100 ns), and 17 to 33
    ns for pass-through. Nothing in the README links it.
16. **Jitter is not stated.** info.md:105-106 says every bit edge is "on
    the tick grid", and README:56 "exactly", while info.md:434 shows bits
    of 520 and 522 cycles for a period of 521. A thread acts every second
    clock, so an odd period gives one clock either way. One sentence would
    settle it.
17. **The website's tagline describes one core.** `site/index.html:14`
    "Two-thread pin-oriented CPU" (4 of 4). It comes from `info.yaml:6`,
    which is to change only in the new repository, so the website has to be
    rebuilt there too.
18. **"Tile" means two things.** README:86-87, info.md:9-10 (4 of 4, two
    as significant). The README warns of it, but "three tiles" next to
    "8x4 tiles" still stopped everyone. The README and the playground say
    core; info.md, EVIDENCE and SUBMISSION say tile.
19. **The playground and the fault matrix seem to disagree on UART.** The
    playground's default flip is "Caught"; the matrix has `uart` "silent"
    (`site/index.html:264`) (3 of 4). The playground flips the stop bit,
    the matrix a data bit. Neither page says so.
20. **What it is for.** No page says in a sentence who would want this,
    or why it is better at the job than an ordinary microcontroller or an
    FPGA (2 of 4).
21. **Things a specialist asked for and did not find:**
    - functional coverage, or a sentence saying there is none; line and
      toggle figures are on the website only (:339), and that run was made
      before three source files changed for the freeze;
    - one table of each check and what it caught (the verification
      reader's one change, in place of README:25-76);
    - area by block, and why three cores, two threads and 98 instructions;
    - how one memory port feeds two threads with free branches;
    - a ten-line program with its timing;
    - whether +0.053 ns of hold slack (README:16) includes clock
      uncertainty (AREA:546 gives 0.25 ns for the worst path; no page they
      read says so);
    - what "27 shorts on 18 macro obstruction rectangles, 0 problems" and
      "116,527 markers" mean (EVIDENCE:64-65), beside "routing DRC 0".

### Minor

- **An outsider's access to the evidence.** README:8 calls the repository
  a cleaned-up release of a private one; EVIDENCE:92-94 rests on a branch
  `qa` and on run ids. Two readers could not tell if they would be able to
  open them.
- README:93-94 "are the core of the chip's first three-core design with
  one fix": history the reader does not have; no reason is given for cores
  that differ.
- README:183-185 "35 tests ... 71 skipped" comes after "109 of the 111"
  and looks like a contradiction. It is the older job.
- README:97-98 "1 to 2 clock periods" and EVIDENCE:50 "2 clocks after the
  chip samples" look like two values. They count from different points.
- README:114 "up to 15 MHz": info.md:186 adds that MISO's timing at that
  rate rests on an estimated pad delay.
- README:85 "98 instructions" for every core, though cores 1 and 2 have an
  older instruction set version (README:240).
- info.md:114 "a stuck bus cannot hang a thread" holds only when the
  program uses the timeout form of a wait.
- EVIDENCE:60 "75.9 % (standard cells 73.7 %)" reads as three SRAMs taking
  2.2 %. The two figures seem to have different denominators.
- EVIDENCE:94 "every finding fixed or settled" beside "being fixed" at :74
  and :76. It is right once item 6 is updated.
- SUBMISSION:220 "13 findings" and `site/index.html:341` "10 findings":
  all of QA's, and the red team's alone. The website stops at red team 12;
  EVIDENCE cites 13 to 15.
- SUBMISSION:259 lists "no hardware bring-up" as a constraint, beside the
  bring-up on an FPGA at :236-238.
- SUBMISSION:142 "3,289 pytest cases" was right on 2026-12-23. Today
  `pytest tools --collect-only` finds 3,443.
- The playground's plain run still shows a red row named "Flipped copy"
  (`site/playground/index.html:192`).
- `site/index.html:159` "Of the 76 rows counted": the table under it has
  112 and does not say which are counted.
- The five rows marked frozen in the website's fuzz table add up to 11.37
  M more than its total: one row ran on the netlist of an earlier layout.
- `site/playground/index.html:72, 137, 197` link to files on the work
  branch `fw`.

## 3. Not seen by the readers, found while checking them

- **The three-core chip has now run on an FPGA.** README:233-239,
  info.md:314-317, EVIDENCE:102 and SUBMISSION:235-238, 286 all say it has
  not. Branch `fw` (`docs/BENCH.md` 8.9, `docs/bench_marathon.md`) records
  bench runs of the three-core build on 2026-12-25 and 12-26, among them
  the fault-injection runs, three cores at once and a sweep of 60
  protocols (59 passes, 1 fail). The pages undersell the project until
  that is merged and written in. It also answers part of item 10.
- **The learning experiment** (branch `learn`, `docs/LEARN.md`: 8 of 20
  protocols learned from recordings alone, 5 predicted) is on no page.

## 4. Fixed on this branch

Plain errors only; no claim was changed.

| Where | Was | Now |
|---|---|---|
| SUBMISSION:135 | "Ten layers of checks" | eleven, as VERIFICATION lists |
| SUBMISSION:194 | "The last full campaign" for the older mutation run | "The earlier full campaign" |
| SUBMISSION:228 | bug ledger "175 rows, ids 1 to 189" | 182 rows, 1 to 196 |
| SUBMISSION:263 | "D-001 to D-108" | to D-110 |
| README:102 | "holding SDA low through an address bit" | "the first address bit", as info.md:97 says |
| README:316 | `site/` is "The browser playground" | the web page and the playground |
| EVIDENCE:78 | mutated: "every RTL file but the keyer-s0 copies" | the copies' core was mutated, as VERIFICATION:36 and `docs/mutation_full.jsonl` say |
| EVIDENCE:37 | 21 bugs on two tile kinds, "44 runs" | says one bug runs against two tasks |
| website, fuzzed cycles | 7,754,721,775 | 9,170,901,989, QA's files at the commit EVIDENCE cites |
| website, mutation testing | "No score is given here until the campaign ... has finished" | the finished campaign's counts, from EVIDENCE |

Links: every relative link and anchor in the four Markdown pages, and all
300 links of the website into the repository, resolve. EVIDENCE:92-93
names files that are on branch `qa` only, and says so.
