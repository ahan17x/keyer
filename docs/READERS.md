# What a first-time reader understands in ten minutes

Fresh readers (AI subagents that were told nothing about the project) were
given only the pages a judge meets first, a role and about ten minutes.
Each said what the chip is, what impressed them, what confused them, what
they did not believe, and where they stopped. This page collects the
findings, worst first. Fixes to the text of the main pages are left to
Ahan; only plain errors were corrected here (section 4).

**22 rounds, 88 readers.** Rounds 21 and 22 found nothing significant that was not
already here, and that was the rule for stopping. To edit, use the table "By
page" in section 2.

**The pages:** `README.md`, the website's front page (`site/index.html`),
the playground (`site/playground/`), `docs/info.md`, `docs/EVIDENCE.md`,
`docs/SUBMISSION.md`. Rounds 1 to 9 read them as they were on `master` at
35ea5a0 (2026-12-24), later rounds as they are at 62eb9d0. Line numbers are those of `master` at 62eb9d0
(2026-12-26), merged here, with the small corrections of section 4. "(n of 88)" is how many of the readers so
far raised it without being asked.

The main pages keep their text between rounds, so every round meets the
same large problems again. A round counts as quiet when it finds nothing
significant that is not already in section 2.

**Rounds**

| Round | Date | Readers | Significant findings, new |
|---|---|---|---|
| 1 | 2026-12-26 | digital design engineer; verification engineer; FPGA engineer at a trading firm; someone with five minutes | 21 |
| 2 | 2026-12-26 | embedded firmware engineer; physical design and signoff engineer; formal methods and programming languages; second-year electronics student | 12 (items 22 to 33) |
| 3 | 2026-12-26 | computer architecture academic; a judge with a pile of entries; hobbyist with a demo board; hardware security tester | 9 (items 34 to 42) |
| 4 | 2026-12-26 | automotive bus test engineer; technical editor; software developer new to hardware; engineering manager sceptical of AI-made work | 8 (items 43 to 50) |
| 5 | 2026-12-26 | lead of a chip team; technology journalist; low-latency engineer at a trading firm who has judged before; university teacher | 4 (items 51 to 54) |
| 6 | 2026-12-26 | test and measurement engineer; compiler and language engineer; statistician; Tiny Tapeout hobbyist | 4 (items 55 to 58) |
| 7 | 2026-12-26 | board designer; USB and Ethernet specialist; recruiter, not an engineer; processor architect on a jury | 4 (items 59 to 62) |
| 8 | 2026-12-26 | engineer at the trading firm, judging a stack of entries; FPGA engineer who uses a functional language; robustness tester who injects faults into buses; second-year student whose first language is not English | 3 (items 63 to 65) |
| 9 | 2026-12-26 | senior design engineer on the jury; product manager for embedded tools; auditor of technical claims; software engineer on a phone with two minutes | **0** |
| 10 | 2026-12-26 | hardware lead at the trading firm, one of three judges; contributor to open-source chip tools; experimental scientist who reviews papers; repairer of old equipment with unknown buses | 4 (items 66 to 69) |
| 11 | 2026-12-26 | jury engineer in a final round, judging the architecture; verification lead who runs signoff reviews; the competition's organiser, with one minute to introduce it; software engineer at the trading firm asked for a second opinion | 2 (items 70 and 71) |
| 12 | 2026-12-26 | judge with a scoring sheet; engineer who writes drivers from reference manuals; reviewer of AI-assisted projects; FPGA engineer at a trading firm, ten minutes before a meeting | 1 (item 72) |
| 13 | 2026-12-26 | digital design engineer with many tape-outs, judging after work; verification engineer on the jury; embedded developer who saw a link on a forum; engineering manager at the sponsor | **0** |
| 14 | 2026-12-26 | judge choosing one of three finalists; engineer with twenty years of serial-link and fieldbus work; FPGA engineer at a trading firm planning what to reproduce; someone with five minutes | 3 (items 73 to 75) |
| 15 | 2026-12-26 | design engineer who has to draw the chip for two other judges; firmware lead with an in-house protocol to port; validation engineer about to connect it to real equipment; verification engineer following five claims to their evidence | 2 (items 76 and 77) |
| 16 | 2026-12-26 | digital design engineer on the jury, tired, ten minutes; FPGA engineer at a trading firm on the jury; verification engineer writing two paragraphs for the other judges; mechanical engineer with five minutes, sent the link by a friend | **0** |
| 17 | 2026-12-26 | designer of communication blocks for microcontrollers; engineer at the trading firm preparing a call with the author; owner of a nightly regression who would take over the checks; high-school robotics teacher with five minutes | 2 (items 78 and 79) |
| 18 | 2026-12-26 | digital design engineer who starts with the datasheet; verification engineer who starts with EVIDENCE; network-card engineer at a trading firm who starts with the website; software project manager with five minutes | 1 (item 80) |
| 19 | 2026-12-26 | design engineer on the jury asking whether it is good and whether it is the author's; verification consultant judging the evidence as for a safety review; FPGA engineer at a trading firm scoring four criteria; web developer with five minutes | **0** |
| 20 | 2026-12-26 | design engineer who has taken chips through Tiny Tapeout and asks if this one will work; verification engineer who asks what bug could still be in there; engineer at a trading firm who builds test equipment; technology journalist with five minutes | 1 (item 81) |
| 21 | 2026-12-26 | designer of instruction sets and pipelines; verification engineer who has never used open-source tools and must explain the checks to a colleague; second-year FPGA engineer at a trading firm pre-reading entries; retired radio engineer with five minutes | **0** |
| 22 | 2026-12-26 | design engineer on the jury who starts with SUBMISSION; verification lead choosing three interview questions; impatient FPGA engineer at a trading firm after a stack of entries; university admissions tutor with five minutes | **0** |

## 1. What they took away

All eighty-eight described the chip correctly after reading: three small
two-thread processors with fixed instruction timing that bit-bang wire
protocols, a crossbar that can flip a bit in a passing signal, and capture
and replay. None got that from the top of the README. They got it from
"Keyer in one minute" (README:80), the datasheet's opening
(info.md:7-17) and the playground.

**What impressed them most**

| | Readers of 88 | Where |
|---|---|---|
| Flipping one bit in a passing signal: "I understood it at once and want to try it" | 55 | README:139, the playground with "Flip one bit" on |
| The project attacks its own checks and publishes what got through | 51 | README:33-38, 67-69; SUBMISSION:166-173 |
| The timing model: one slot an instruction, free branches, `WAITD` | 30 | info.md:40-46, 102-108 |
| Tests against other people's open cores, which found two real firmware bugs | 63 | the website only (`site/index.html:278`); **the README never mentions it** |
| 9.17 billion compared cycles; 3,478 mutants accounted for | 29 | README:27, 48 |
| The bring-up steps with exact commands and exact output: "I have rarely had this from a silicon vendor" | 9 | info.md:339-502 |
| Signoff numbers per corner, each with its run and script | 4 | EVIDENCE:59 |

**Where they stopped**
- README:6. All eighty-eight met the placeholder and went on without knowing what
  the chip is for.
- README:30 and 53. Most began skimming at the netlist bullet or
  the timing proofs. The formal-methods reader and the academic read the
  proofs two or three times. Those who skipped picked up again at line 78.
- README:303, the second placeholder: the page ends there for most.
- info.md:292, "How to test": about half of them, having no board. The firmware
  engineer and the hobbyist read it line by line and liked it best.
- The website's protocol tables: skimmed or skipped by almost all.
- EVIDENCE: used as a lookup table, as it says it is. Nobody read it
  through.

**The judge's notes** (round 3, ten minutes, a pile of entries):

> 1. Three deterministic dual-thread 16-bit cores, pin crossbar with
>    in-line bit flip, capture/replay, USB-LS/10BASE-T serializer; hardened
>    at 60 MHz in 8x4, all corners met, 76 % full.
> 2. Verification [...] (lockstep, 9 G fuzz cycles, mutation, LEC) and
>    unusually honest about its gaps; but AI-written
>    throughout, "105 protocols" is a model result, and the final
>    three-core chip has not run on an FPGA.
> 3. Pages unfinished: blank intro and "how it was made", draft banners, no
>    video, no block diagram; the README buries a good idea under caveats.
>
> Look deeper? Yes. [...] If those links were dead, or the placeholders
> were still there at the deadline, I would mark it down noticeably.

**The recruiter's decision** (round 7): "I would hold the name today. I
would pass it on once the author's own account is on the front page." They
"nearly sent him on as a chip designer", because the README does not say who
did what.

**A judge's scores** (round 8, out of ten): verification 9, engineering 8,
originality 7, **presentation 4**. "The work is strong, but at present the
first thing a judge meets is an unwritten paragraph and then a wall of
qualified numbers." Every reason given for the 4 is an item below: the
placeholders (1, 2), the draft banner (8), no diagram (9), and the caveats
up front (5, 6).

**A second judge's sheet** (round 12, another reader, who had not seen the
first): 34 of 50. Difficulty 9, originality 8, completeness 7, usefulness 6,
**presentation 4 again**. "Presentation is the cheapest score to raise.
Filling the two placeholders and reordering the README would move it to 7
without touching the chip." Usefulness was 6 because "the pages never name a
user or compare it with the obvious alternatives" (20, 35); completeness 7
because of the board run (section 3) and the missing texts (1, 2, 8).

**A judge who must pick one of three tonight** (round 14): "The reason to say
yes is a chip that corrupts its own traffic on purpose, plus unusually
serious verification. The reason to say no is that the page looks
unfinished, no person speaks on it, and nothing of the three-core chip has
run on hardware. I would keep it in the final. I would not pick it tonight
while README:6 and README:303 are blank."

**A protocol engineer checked the arithmetic** (round 14): USB, 10BASE-T, SPI,
CAN, UART and capture. "I found nothing fudged. The claims about how much is
implemented are weaker" (45).

**Five claims followed to their evidence** (round 15). All five stand; what
each lacks at the claim itself:

| Claim | Verdict | Missing where it is made |
|---|---|---|
| 105 protocols (README:21) | stands on the model | "in simulation"; and the stronger fact that 109 of 109 judges pass on the netlist (EVIDENCE:77) |
| Timing proofs (README:53) | stand for the parts | that the whole is an argument (72) comes ten lines after "machine-proved" (62) |
| 9.17 billion cycles (README:27) | the sum is right | the website's row of 11.37 M that is left out |
| Netlist equals RTL (README:30) | stands, "the best-worded claim of the five" | nothing |
| No fault survives (README:48) | the sum is right | what was not mutated (13) |

A sixth, "111 tests on all three cores" (README:25), does not stand as worded
(14).

**What one judge would tell the others** (round 16, verification engineer).
For: "the authors attacked their own checks", and the test against other
people's cores, which is "on their website but not in the README".
Against: no silicon, and no page reports the three-core chip on an FPGA;
"independent" means "separate AI sessions barred from each other's files",
which SUBMISSION says, "but the README section meant to explain it is still an
unfilled placeholder". The verdict: "I rate the verification method very highly
and the presentation as unfinished". They would ask to see the timing proofs
run live.

**Five questions for a call with the author** (round 17, engineer at the
trading firm, after reading the pages). A judge may ask the same.
[GUIDE.md](GUIDE.md) section 10 says where each answer is.

| Question | A good answer | A weak one |
|---|---|---|
| Which design decision was yours, where you overruled or redirected the AI? What did it cost? | one real decision, its trade-off from memory, and what you would now do differently | a description of the process |
| The same AI wrote everything, and outside cores then found bugs in the UART and CAN programs. Why had your tests missed them? | "the RTL matches the model" is not "the program is right about the protocol"; the missed UART case; the risk that remains | "9.17 billion cycles" |
| From a `WAITD 1` to an edge on the pin: what is proved, what is tested, what if the loop is late? | slots, the late case, `SET` and `CLR` proved to the pin, and that the last step is a written argument | "all timing is formally proved" |
| How many of the 105 passed the hidden test at the first try, and what did the writer see after a failure? Why a hundred protocols while SPI slave modes 1 to 3 and 400 kHz I2C are open? | the figure, the rule on feedback, a test that was itself wrong, an honest reason | not knowing that the post names those targets |
| If the first chips fail, what will it be, and how would you find out in the first hour? | one named risk; that a slower clock helps setup but not hold; the self-test per core | "all checks pass" |

**Three interview questions** (round 22, verification lead): defend one of the
twelve findings settled by changing the specification; reconcile "82.8 % of
lines" with "none survives"; say what the timing proofs meant when a core with
every pin one cycle late passed them. GUIDE.md section 10 has the answers the
record gives.

**An admissions tutor** (round 22): "a well-checked project and almost nothing
about the applicant". A reader who stops at the README "would credit him with
writing it all, or suspect concealment if they found out later".

**What a junior engineer would tell a senior one** (round 21, trading firm):
"yes, give it a second look, mainly for the verification method and the
bit-flip crossbar. First ask who or what wrote the 'independent' sides, and
wait for the unfinished sections."

**A journalist's first sentence** (round 20): "A chip whose circuit design,
tests and documentation were written entirely by an AI, with a human who set
the goals and approved the decisions, has been entered in Jane Street's
chip-design competition". The second: "It has never been made." The story is
there, "but the front page does not tell me what it is": it is at
SUBMISSION:260.

**A table three verification engineers asked for** (rounds 19 to 21), at the
top of the README: one row for each claim or block, saying what checks it, who
or what did the checking, and what bug could still get through.

**What would stand in a safety review** (round 19, verification consultant).
Stands: netlist against RTL with its planted faults, the gate-level runs,
lockstep and fuzzing as evidence that the RTL matches the model, the formal
proofs within their stated limits. Stands with more work: the 72 faults
argued harmless, timing (state the assumptions), the layout checks (explain
the markers and the waiver). Does not stand as worded: "independently
written", "a separate QA session" as a claim of independence, and "105
protocols pass" as a claim about the chip.

**Is it the author's?** (round 19, design engineer): "I can credit him with
direction and approval only, because the place where he would claim more is
empty." That place is README:303.

**How a judge would argue** (round 10, hardware lead at the trading firm).
"My vote: for, on architecture and verification, on condition that the
placeholders are filled. The strongest attack I expect is 'all simulation,
all one AI'. The best answers are the outside-core results and the netlist
proof, and the README should lead with the first and explain the second in
one line." Against the entry this judge would say: nothing of the three-core
chip has run on hardware (it has: section 3), breadth over depth (66), and
one AI wrote both sides (4).

**On elegance** (round 11, the final-round judge, who took it as given that
the chip works): "The ideas are good enough to win on elegance. At present I
had to assemble them myself from info.md and SUBMISSION section 2, while the
front page argued that the chip works, which I had already accepted." The two
ideas named: the deadline that is also the timeout, and fault injection that
needs no fault engine because the pin's owner drives the XOR.

**What an organiser would read out** (round 11): what it is; that it can flip
one bit on a live line and show whether the protocol notices, "and most did
not"; that 105 protocols pass tests the firmware's author never saw; that
there is no chip yet; and who made it and how. "That covers the minute and
both questions I expect: does it work on real hardware, and who or what
built it?"

**What a stranger would pass on** (round 9, a software engineer on a phone,
who closed the page after two minutes): "Is this finished? The first line of
the README is literally '[First paragraph: Ahan writes this.]'. ... The cool
bit is that it can sit on a UART line and flip one bit on purpose. ... Send
it again when there's an intro and a link I can tap."

## 2. Findings, worst first

**The ten to fix first, over all rounds.** The numbers are the items below,
which are grouped by the round that found them and worst first in each.

1. The two placeholders on the README's front page (1, 2).
2. The README explains the chip at line 78, not line 6 (1), and no page has
   a picture (9, 77) or a program (22, 76).
3. The three-core chip has run on an FPGA, and every page says it has not
   (section 3); the board's cores 1 and 2 are not quite the chip's (75).
4. No link to a working playground (7), and draft banners on the site (8).
5. "Session" and "independent" without saying these are AI sessions (3, 4).
6. The timing-proofs paragraph, which buries the evidence under its
   exceptions, and two long bullets above it (5, 6, 26).
7. "105 protocols": the README's own command skips their tests in silence
   (73), and the claim stands without saying it is simulation, or where UART, SPI,
   I2C and CAN are (10, 11, 40, 45). The stronger lines are missing: the list
   was fixed in public first and the prediction was 34 of 45 (56), 43 of
   45 passed on the first blind try (48), and all 105 pass on the frozen
   RTL (51).
8. Sentences that are wrong or claim more than their source (29, 30, 34, 43,
   52, 57, 58, 67). One could damage a chip (59), and one admits a gap that
   is not there (71).
9. No comparison with PIO and the like, no reason to want one,
      and no reason for the design (20, 35, 60). No table of the
   competition's target rates against what Keyer reaches (66).
10. The tests against other people's cores, which sixty-three readers named among
    the best things here, are not in the README.

### By page, for editing

Every significant item, on the page where the edit goes (a few need an edit in
two places). Numbers in
brackets are the items below. Start with the lines in bold. None of these edits
has been made.

**README**

| Line | What | Items |
|---|---|---|
| **:6** | **write the opening: what it is, what for, in simulation only, who wrote it; then the flip picture** | 1, 9, 10, 20, 47, 65 |
| :6 | how it differs from the pin engines of a microcontroller; why it was built this way | 35, 60 |
| :15-20 | the conditions of "timing met"; which check is waived | 32, 24 |
| **:21-24** | **"105 protocols": on the model and on the frozen RTL; UART, SPI, I2C and CAN are not among them; how they were chosen, how many tries, what "pass" means** | 11, 40, 45, 48, 51, 56, 62, 76 |
| **:25-27** | **"independent", "session", QA: say that these are AI sessions** | 3, 4 |
| :27 | what the fuzzer finds and how fast | 55 |
| :30-51 | shorten; what was left out of the mutation run | 6, 12, 13 |
| **:53-78** | **timing proofs: split into proved, argued, not covered; or move** | 5, 26, 27 |
| :38-39 | name the SRAM macros | 81 |
| new | the tests against other people's cores; one thing not made here | 46 |
| :86-111 | "tile"; the wire from `uo2` to `ui7`; what faults and how aimed; "small logic analyser"; the wrong core at :111 | 18, 77, 63, 38, 57 |
| :116 | 15 MHz, and how much data really moves | 78 |
| **:142-157** | **a link to the live page; the test command that tests the chip and does not skip the 105** | 7, 14, 73 |
| :133-167 | running a program of one's own; five lines of a program | 44, 22 |
| :224 | "an unknown device" | 67 |
| :243-254 | when a chip could be had; what is still open and by when | 41, 54 |
| **:263-264** | **delete: a gap that does not exist** | 71 |
| **:303** | **how it was made, and what Ahan decided** | 2, 47, 72 |
| :334 | what runs on every push, every night, by hand; what can be reused | 79, 69 |

**docs/info.md**

| Line | What | Items |
|---|---|---|
| **:202-205** | **the MISO line cannot be shared** | 43 |
| **:248, :510-522** | **CAN: not on a live bus, and how to connect it; parts that could damage the chip; pin voltage** | 74, 49, 59 |
| :29 | do cores 1 and 2 receive 10BASE-T? | 53 |
| :79 | pass-through delay, and the delay from an input edge to an answer | 39, 15 |
| :105-115 | jitter; a late `WAITD`; "cannot hang" | 16, 61, 30 |
| :125-138 | the recorder's limits; how to record someone else's bus | 58, 38, 37 |
| :195-200 | what a driver writer needs | 31 |
| :274 | says more than its source | 29 |
| :227-256 | the competition's target rates; rates and limits in one place; `uart.s` marks its stream; a recipe for the flip on one's own wires; how threads talk | 66, 42, 23, 36, 70 |

**docs/SUBMISSION.md**

| Line | What | Items |
|---|---|---|
| **:77** | **`WAITD` is defined wrongly** | 52 |
| **:84, :88, :98-100, :183, :277** | **sentences that say more than their source** | 29, 30 |
| :3-15 | the notes to the author come first; no links; the best results are missing | 50, 28 |
| :260, :283 | what Ahan did; the record that is left out | 47, 72 |

**docs/EVIDENCE.md**

| Line | What | Items |
|---|---|---|
| **:6-7** | **the runs disappear in March 2027** | 68 |
| :65 | "27 shorts ... 0 problems" | 25 |
| :103 | which cores were on the board | 75 |
| new | conditions of the timing figures, area by block, and the rest of the specialists' list | 21 |

**The website**

| Line | What | Items |
|---|---|---|
| **`site/index.html:12`, :22, :363** | **"Draft", two "To come"; no chip exists yet** | 8, 80 |
| **:14** | **the tagline describes one core** (from `info.yaml:6`) | 17 |
| :18 | "no check that covers that bit" is wrong for four rows | 34 |
| :264 | UART "silent" here, "caught" in the playground: say which bit | 19 |
| the protocol tables | no rates | 33 |
| :307, :339 | out of date: the RTL runs, the coverage | 51, 64 |

### Significant, from round 1

1. **The README opens with a placeholder.** README:6, "[First paragraph:
   Ahan writes this.]" (88 of 88). "I thought I had opened an unfinished
   entry." What the chip is first appears at line 78; until then the
   reader gets numbers about something not yet described. Three readers
   named the same single change: open with two to four plain sentences
   and put "Keyer in one minute" directly under them. info.md:7-17 nearly
   has the sentences.
2. **There is no account of how it was made, and the README points to it.**
   README:303 is a placeholder; the table at README:316 sends "How AI
   tools were used" there (88 of 88). SUBMISSION section 5 (line 257) has
   the text.
3. **"Session" reads as a person or a team.** README:27 "a separate QA
   session", :36 "a QA red team", :190 "a separate session that writes no
   firmware"; also EVIDENCE:90-96 and `site/index.html:313` (77 of 88). They
   pictured people, then learned from SUBMISSION:260 that these are Claude
   sessions. "That changed how I read *independent* everywhere." Even
   SUBMISSION does not say outright that the QA session and the writers of
   the hidden tests were AI sessions.
4. **"Independently written golden model" is not believed as worded.**
   README:25-26, 206-207 (68 of 88). Both sides come from one contract and
   from sessions of the same AI tool, so a shared misreading would pass
   lockstep and all 9.17 billion cycles. They want that risk named next to
   the claim, with what guards against it (outside decoders, outside
   cores, formal properties).
5. **The timing-proofs paragraph cannot be followed.** README:53-78 (87 of
   88): 26 lines with the theorem, its exceptions, the pins, a red-team
   story, the unproved list and a demonstration, before slots or cores are
   explained. Afterwards none could say what is proved. The trading-firm
   reader's question was whether a pin edge lands on the cycle the listing
   says. The answer is yes for `SET` and `CLR`, and it is buried at line 64.
   "Machine-proved for every program" (60) and "a written argument" (71)
   are ten lines apart.
6. **Two headline claims were taken back inside their own bullet.** README:30
   "Netlist equals RTL, as far as the check reaches" and "could have stayed
   green" (23 of 88). **Answered on master on 2026-12-26**: the checks were
   fixed, the runs repeated, and the bullets rewritten (README:30-47,
   EVIDENCE:74-76, SUBMISSION:154-165). What is left is length: the two
   bullets are 18 lines of history in a list called "In numbers", before
   the reader knows what the chip is.
7. **There is no link to a page a judge can open.** The README does not
   link the website, and README:142-146 asks the reader to build the
   playground and run a web server (23 of 88). The public address,
   `https://ahan17x.github.io/keyer/`, redirects to a 3D layout viewer,
   and `/playground/` there is a 404 (checked 2026-12-26). The part they
   liked best is the part a judge cannot reach.
8. **The website announces that it is not finished.** "Draft: not
   published" (`site/index.html:12`, `site/playground/index.html:36`),
   "To come" for the video (:22) and the write-up (:363) (86 of 88). Line
   361 also says 32 of the project's figures are stale.
9. **No picture.** Neither the README nor the three docs pages has a block
   diagram, waveform, layout or screenshot (38 of 88). "For an architecture
   entry this is the biggest hole."
10. **Measured, simulated or proved?** Nothing near the top says that
    every claim about this chip rests on simulation, proof or layout
    analysis; README:243-254 and SUBMISSION:237-240 say it late (62 of 88).
    "105 protocols pass" (README:21) was read as the RTL, or as real
    devices.
11. **What "105 protocols" counts.** README:21 (55 of 88 wanted it
    explained). Tier 2 is mostly single chips on SPI, I2C or 1-Wire; tier 1
    includes `morse`, `graycode` and `stepper_motor`. The tier 1 list has
    no UART, SPI, I2C, CAN, JTAG or SWD, which are the protocols the README
    names, and no page says why. The
    reason is a good one: the 45 were to be protocols no firmware existed
    for yet, and those six were "already in fw/" (`docs/heldout.md:86-92`).
    They were tested against the ten open-source cores and by sigrok. The website adds "QA has
    confirmed 104 of the 105" (:25).
12. **"None survives" is read as too strong.** README:48-51 (39 of 88). 72
    faults were not killed but "judged equivalent on a written reason":
    2 % of the total and more than half of the equivalents.
13. **What the mutation campaign left out is not said, and EVIDENCE had it
    wrong.** README:48 "in the frozen RTL" (3 of 88). EVIDENCE:79 said the
    older core's files were not mutated at all, so the reader concluded
    that two of the three cores were left out. The results file has 656
    faults in `keyer_s0_core.v`; only that core's other copied files were
    left out, and the equivalence proof covers those. EVIDENCE is corrected
    (section 4); the README could name the exclusion in the same line.
14. **The README's test command does not test the chip.** README:157
    `cd test && make` builds two cores by default (`test/Makefile:37`);
    the chip's own build is `make NCORES=3 MEM512=1` (EVIDENCE:71).
    README:25 says "111 cocotb tests ... on all three cores", but no one
    build runs all 111: they are 107, 109 and 110 passes, the rest skipped.
15. **Latency is missing.** The trading-firm reader looks first for pin-in
    to pin-out through firmware and did not find it. It exists:
    `docs/LATENCY.md` measures 5 or 6 clocks (67 to 100 ns), and 17 to 33
    ns for pass-through. Nothing in the README links it.
16. **Jitter is not stated.** info.md:105-106 says every bit edge is "on
    the tick grid", and README:58 "exactly", while info.md:434 shows bits
    of 520 and 522 cycles for a period of 521. A thread acts every second
    clock, so an odd period gives one clock either way. One sentence would
    settle it.
17. **The website's tagline describes one core.** `site/index.html:14`
    "Two-thread pin-oriented CPU" (86 of 88). It comes from `info.yaml:6`,
    which is to change only in the new repository, so the website has to be
    rebuilt there too.
18. **"Tile" means two things.** README:88-89, info.md:9-10 (87 of 88, five
    as significant). The README warns of it, but "three tiles" next to
    "8x4 tiles" still stopped everyone. The README and the playground say
    core; info.md, EVIDENCE and SUBMISSION say tile.
19. **The playground and the fault matrix seem to disagree on UART.** The
    playground's default flip is "Caught"; the matrix has `uart` "silent"
    (`site/index.html:264`) (59 of 88). The playground flips the stop
    bit, the matrix a data bit. The website's command-line paragraph says
    "stop bit"; neither the matrix row nor the playground's result does.
20. **What it is for.** No page says in a sentence who would want this,
    or why it is better at the job than an ordinary microcontroller or an
    FPGA (37 of 88).
21. **Things a specialist asked for and did not find:**
    - functional coverage, or a sentence saying there is none; line and
      toggle figures are on the website only (:339), and that run was made
      before three source files changed for the freeze;
    - one table of each check and what it caught (the verification
      reader's one change, in place of README:25-78);
    - area by block, and why three cores, two threads and 98 instructions;
    - how one memory port feeds two threads with free branches;
    - a ten-line program with its timing;
    - whether +0.053 ns of hold slack (README:16) includes clock
      uncertainty (AREA:546 gives 0.25 ns for the worst path; no page they
      read says so);
    - what "27 shorts on 18 macro obstruction rectangles, 0 problems" and
      "116,527 markers" mean (EVIDENCE:64-65), beside "routing DRC 0".

### Significant, new in round 2

Worst first again. Every one was checked against the source it is about.

22. **No page shows a program.** info.md:46 says a program's timing "can be
    read off the listing" and README:166 says to read the listing, but no
    listing is on any page (22 of 88 asked). The firmware engineer's one
    change: ten lines of the UART transmit loop near the top, the slots
    beside each line and the waveform under it. `fw/uart.s:44-49` is
    those lines.
23. **The datasheet leaves out that `uart.s` marks its receive stream.**
    info.md:241 says "full-duplex 8N1 UART". The program sends the host
    0xFF 0xFF for a received 0xFF, and 0xFF 0x00 before a byte with a bad
    stop bit (`fw/uart.s:12-16`). A driver written from the datasheet would
    corrupt binary data.
24. **Which check is waived?** README:291 "needs one waiver of a Tiny
    Tapeout check", 250 lines after "precheck passes all ten checks"
    (README:19-20). The signoff reader could not tell if it is one of the
    ten, if the pass includes it, or who allows it; "it is the go/no-go
    question". VERIFICATION section 7 has the answer: the ten pass. The
    check is OpenROAD's power-grid check inside the layout flow, and
    Tiny Tapeout's own SRAM example trips it in the same way.
25. **"27 shorts ... 0 problems" reads as a failure.** EVIDENCE:65. All 27
    are supply stripes crossing rectangles that the SRAM's abstract marks
    as blocked and its real layout leaves empty (VERIFICATION section 7).
    One sentence would do.
26. **What is machine-proved and what is argued.** README:62 "This is
    machine-proved" and :72-73 "a written argument" are about the parts
    and the whole. The formal-methods reader read it three times to find
    out, and asked for the theorem in five lines and a three-row table:
    proved, argued, not covered. PROOFS.md:148 has the exact statement.
27. **"Exactly when the deadline is reached" leaves out a late `WAITD`.**
    README:58-59. A thread that comes late completes at once
    (info.md:106-108), and a thread acts only in its own slot. The theorem
    says "in the first of its slots in which the deadline has been
    reached" (PROOFS.md:196). README:75-78, "never to reach a `WAITD`
    late", makes no sense until that is said.
28. **The timing theorem is on the README only.** SUBMISSION section 3
    (173-183), info.md's Verification (277-282) and the website do not
    mention it.
29. **Four sentences say more than their source.**
    - SUBMISSION:277 "Checks that do not depend on trusting the author:
      formal proofs". A proof depends on who wrote the property, as
      README:67-69 shows.
    - SUBMISSION:183 "no path between tiles but the pads". LOOP is one
      (info.md:87-90), and the proved property names it
      (`formal/xbar_props.sv:18`).
    - info.md:274 and SUBMISSION:88 "every program in `fw/` passes" the
      timing check, where 77 waits carry a written reason instead of a
      bound.
    - SUBMISSION:99 the Ethernet frames are checked "against the
      standard's timing templates"; README:120-122 says 12 of that model's
      15 figures are not yet checked against the standard.
30. **"A stuck bus cannot hang a thread"** (info.md:114, SUBMISSION:84).
    Only when the program uses the timeout form of the wait (15 of 88).
31. **A driver writer needs three things the datasheet does not have:** what
    raises and clears the IRQ pin and its polarity; the host registers
    other than the six of the front end, with one example in bytes; what
    happens when the 16-byte outbox is full (the thread waits, so a UART
    receiver then misses bytes). They are in SEMANTICS 10 and 11.
    Round 12's driver writer read it for exactly this: "No, I could not write
    a driver from it." Also missing for them: the register table itself
    (info.md:195-200 lists the names in prose, 0x70 to 0x75 alone have
    addresses), and the CS_n times, which SEMANTICS 10.1 has: up no sooner
    than four cycles after the last SCK rise, and high for four between
    transactions. info.md:194 gives the rule without numbers, and
    SUBMISSION:201-204 tells of the byte that was once lost there.
32. **"Timing met" without the conditions.** README:15-17 (18 of 88). The
    signoff reader would not repeat it without the corners (1.32 V -40 C,
    1.20 V 25 C, 1.08 V 125 C), the 0.25 ns clock uncertainty and the 3.33
    ns pad delays. All are in FACTS V5 and V6; a line in EVIDENCE:59 would
    carry them.
33. **No rates beside the 105 protocols.** The passes are listed without
    speeds, while the slower ones (SD card and nRF24 at 250 kHz, SPI flash
    at 1 MHz) appear only in the website's peripherals section.

### Significant, new in round 3

34. **"A silent row says the protocol has no check that covers that bit" is
    wrong for four rows.** `site/index.html`, "Breaking a bit on purpose"
    (`tools/build_site.py:425`); two readers noticed that SD commands
    carry a CRC and are listed silent. `docs/faults.md:297-304` has the
    truth: `sdcard_sd`'s decoder shows the CRC and does not check it, and
    in `am230x`, `pjon` and `qi` the broken frame never reached the check.
    "The decoder noticed nothing" is what was measured.
35. **Nothing is compared with the machines a judge already knows.**
    SUBMISSION:58 "What is unique about it". The academic and the judge
    looked for PIO (the RP2350 on the demo board has it), XMOS, TI's PRU
    and the PRET processors, and found none. Hardware threads with fixed
    slots and deadline waits are known from those; the readers thought
    the new parts are the timing proofs on the RTL, capture in an idle
    thread's slots and the bit-flipping crossbar. `PLAN.md:17` has a
    one-paragraph comparison with PIO that no page uses. This is most of
    the answer to item 20.
36. **There is no recipe for the headline trick on a reader's own wires.**
    The datasheet's steps cover the chip talking to itself (5 of 88: "How
    do I inject a fault into my own line?"). `fw/fault_at.s`, which does
    it, is missing from the firmware table (info.md:239-256).
37. **There is no recipe for recording someone else's bus** (2 of 88).
    Every example records the chip's own firmware. "I could not tell
    whether an idle core can simply watch an outside bus." It can.
38. **How long a capture lasts is not said, and it is short.** A quiet line
    costs one entry every 4,095 cycles, so 511 entries last at most 35 ms
    and 255 at most 17 ms. info.md:137-138 reads as one extra entry per
    gap, and README:110 says "a small logic analyser" (9 of 88).
39. **Pass-through latency reads as a contradiction** (24 of 88). info.md:79,
    EVIDENCE:50 and SUBMISSION:114 say "two clocks after the chip samples"
    and "1 to 2 clock periods" after a real edge. Two clocks after the
    sampling edge would be 2 to 3 periods. LATENCY.md counts from the
    cycle in which the pad changed. "17 to 33 ns after the edge" alone
    would be enough.
40. **"45 of 45" leaves out how the 45 were chosen.** README:22. Lines
    191-195 say one rule was "a rate the chip can reach" and 23 decoders
    were left out. The academic: "partly true by construction".
41. **Can I have one?** Nothing says when, or on which shuttle, a chip could
    be on a board, or that an FPGA board is the way to use it today (10 of
    88). README:247 says only "No silicon yet".
42. **The bench limits are not in one place:** the fastest line that can be
    faulted (8 cycles a bit, 7.5 Mbit/s: `docs/faults.md` rule 4), what
    happens when data is passed through and its clock is not (the copy is
    two cycles late against the clock), pins per capture, recording time,
    and the I/O voltage.

### Significant, new in round 4

43. **The datasheet says the MISO line "can be shared". It cannot.**
    info.md:202-205. The chip drives MISO low when it is idle, on an output
    pad that never lets go (`uo[0]`), so it would fight any other device
    on the line. "A board designer might follow it." "Probed" is right.
44. **A newcomer cannot run a program of their own.** README:133-167 runs
    ready-made demos or only assembles. `tools/keyersim.py` runs any `.s`
    file on the model and prints every pin change, with Python alone, and
    no page mentions it. This works today:

    ```
            ldw   r1, 1000
            sett  r1            ; the timer ticks every 1000 cycles
    loop:   set   uo5
            waitd 1
            clr   uo5
            waitd 1
            bra   loop
    ```

    `python3 tools/keyersim.py first.s --cycles 5200` lists `uo5` changing
    about every 1,000 cycles. It would also answer item 22.
45. **What "pass" means for a protocol.** README:21, `site/index.html:25`.
    The bus engineer: "in bus work, *passes* implies a conformance suite".
    Here it means that an independent test and sigrok's decoder accepted
    the pins. No page gives role, rate or scope: `flexray` transmits at
    2.5 Mbit/s, not 10 (`docs/PROTOCOLS.md:38`). One sentence at the
    number would answer it.
46. **What rests on something neither Ahan nor Claude made?** The sceptic
    put the list together from four pages: Tiny Tapeout's flow and
    precheck, the solvers, sigrok, published CRC values and an Ethernet
    frame, ten open-source cores, the FPGA board. "No page gives this
    list", and it is the best answer to item 4.
47. **What did Ahan do?** SUBMISSION:260 has two sentences and no example of
    a decision made, rejected or reversed; nor does it say who wrote the
    contract everything is checked against. Raw material: 47 entries of
    `docs/DECISIONS.md` are headed as Ahan's, 57 as Claude's. Examples:
    D-019 (two threads), D-035 (no hardware) and D-057, which reversed it
    for the demo, D-083 (area decides), D-100 (fix H3 in the frozen RTL).
    The same sentence still lists "no hardware bring-up" as a constraint.
48. **How many tries did the hidden tests take?** "104 of 105 passing is
    suspiciously good without the number of attempts", and the scientist
    asks whether tests were changed after a fail. Both are recorded: a
    writer had at most three, 43 of the 45 passed on the first blind one
    and the other two later (`docs/heldout.md:169`), and all 59 of tier 2 on the first (`docs/FACTORY.md:50`). Three
    tests that failed a correct program were wrong themselves, were fixed and
    judged the same hand-in again (`cjtag`, `ook_oregon`, `nunchuk`:
    `docs/FACTORY_LOG.md` FB-006, FB-011, FB-013). This is stronger than the
    headline now on the README.
49. **CAN: how to connect it, and what the test hides.** `can.s` uses one
    open-drain pin; a transceiver has two. The External hardware list
    (info.md:510-522) says nothing about CAN or LIN (6 of 88). Two cores
    on one clock (info.md:92-95) also never show a clock difference,
    which is where the missing resynchronisation would matter.
50. **SUBMISSION undersells the project.** Lines 239 and 290 say every
    protocol claim rests on the protocol models, while the website reports 27 fault runs and ten pairs against other people's cores. The
    design engineer who began there (round 22) also missed the 105
    protocols and the 9.17 billion cycles, met the author's notes to himself first
    (:3-15), and could not click on anything: the page has no links.

### Significant, new in round 5

51. **All 105 protocols pass on the frozen RTL, and no page says so.** The
    README (:198-202) says "the hidden tests run on the model" first. The
    website says rows T58 to T60 are "not yet run on the RTL in CI" and
    speaks of "the candidate's RTL" (`site/index.html:307`); SUBMISSION:149
    says 104. The chip lead: "I found no statement that all 105 pass on the
    frozen RTL." They do: the nightly `protocols` run 51772132774 of
    2026-12-25 on `master`, whose `src/` is the same as tag `keyer-s5`,
    passed a test for every one of the 105. (It uses the test bench's
    default build, two tiles of 256 words, not the chip's; see item 14.) This belongs in the
    README's first bullet.
52. **SUBMISSION defines the chip's central instruction wrongly.**
    SUBMISSION:77 "`WAITD k` waits until the timer reaches the deadline and
    advances it by k ticks". The contract (`docs/SEMANTICS.md:228`) and
    info.md:104 say it waits until the deadline *plus k*. Suggested: "waits
    until k ticks after the last deadline, and makes that the new
    deadline".
53. **Do cores 1 and 2 receive 10BASE-T?** README:255 says no. The table at
    info.md:29 says "Manchester receive: on the transmit pair". Both are
    true: they have the older receiver, which cannot decode the line rate
    at 60 MHz (`docs/SEMANTICS.md:1117-1140`). The table needs those words.
54. **What is still open, and who does it by when?** "The chip looks
    finished. The entry does not." Open work is spread over
    README:243-300 and the website's two "To come". One
    short list with dates would look like a team that is in control.

### Significant, new in round 6

55. **How good is the fuzzer?** README:27 "9.17 billion fuzzed cycles, 0
    divergences". The statistician: "how many planted bugs does it find,
    and how fast?" QA measured it, and no page says so: 60 faults planted
    in the RTL, 56 found, the other four explained (two are found since the
    generator gained three scenarios, two change nothing at the pins).
    Half were found within 597,000 cycles, and the slowest took 12.7
    million (`docs/QA.md`, "Farm sensitivity", on branch `qa`). Beside
    that, 9.17 billion means something. It was measured on an RTL version
    before the freeze, and on core 0 only.
56. **The list of protocols was fixed in public before the work, and no page
    says so.** The statistician asked "whether the six rules were fixed
    before anyone knew what would work". They were: `docs/heldout.md` was
    pushed on 2026-12-15, before the draw, with the 23 left out and the
    reason for each. The prediction, pushed before the draw as well, was
    34 of 45; the result was 45 (`docs/catalogue.md:113`). For tier 2 it was
    54 of 60; the result was 59 (:348). README:21 and :191-194 give only
    the results.
57. **README names the wrong core.** README:111-112 "the core being recorded
    runs one thread". It is the core that *records* that gives up a thread
    (info.md:134-135). Tried on the model: core 1 recorded a `uio` pin of
    core 0 to the cycle while both of core 0's threads ran. The README makes
    the feature look weaker than it is. One limit belongs beside it: a core
    does not see another's output-only pins (`uo`) unless they are looped
    back or wired to an input.
58. **Recording has no specifications, and one sentence is too strong.**
    info.md:125 and SUBMISSION:64 "an edge is never lost silently". That
    holds for edges the chip has sampled; a pulse shorter than one clock
    (16.7 ns) can fall between two samples and leave no trace. The
    instrument engineer read three pages for resolution, shortest pulse,
    fastest edge rate, pin groups, trigger types (none before the trigger)
    and shortest replay step. Ten lines in info.md would do; the README does
    not even link `docs/CAPTURE.md`.

### Significant, new in round 7

59. **An owner could damage the chip by following the hardware list.**
    info.md:511-522 puts a PS/2 keyboard straight on the pins and asks for
    pull-ups without naming the voltage. The board designer: "PS/2 is
    normally a 5 V bus". The WS2812B in the next clause does get a level
    shifter. No page gives the pins' voltage, whether they stand 5 V, their
    drive strength, or their state in reset (`uio` released, `uo` low:
    `src/keyer_pins.v:180`). The reader adds, from general knowledge, that several
    of the 105 (LIN, DALI, DMX512, USB PD) are not 3.3 V signals either; no
    page says whether they need a transceiver. `docs/FACTS.md` has no row for the pads' limits, so this
    needs a source first; "unknown, treat as 3.3 V only" would do until
    then.
60. **No page says why it was designed this way.** A past judge: "I got
    facts and very few reasons." The architect on the jury asked the same:
    why two threads, three cores, 16 bits, two versions of the core, a
    hardware serializer beside programs. The reasons are recorded, with
    what was rejected: `docs/DECISIONS.md` D-003 (16 bits), D-019 (two
    threads: four would halve the rate of each), D-020 (record and replay
    as the main feature), D-036 (the serializer), D-083 (area decides at
    three cores), D-085 (why two stayed the older version). Six sentences
    in the README would do.
61. **What happens after a missed deadline is only half told.** info.md:106-108
    says that a late `WAITD` finishes at once. The architect: "Is there a
    flag? Otherwise a late edge is silent." There is no flag
    (`docs/SEMANTICS.md:228`), but a program can ask how late it is before
    it waits (`RDT`, :229), `fw/song.s` does, and the static check looks at
    every program. One sentence with those three facts belongs there.
62. **USB has never met a real computer, and the first bullet counts a USB
    keyboard.** README:22. It passes a hidden test against a host model. The
    run on a Mac is written and not done (`docs/BENCH.md` 8.12). The
    README's limitations do not mention it, no page says that suspend is
    missing (`fw/usb_ls_device.s:28`), and the keyboard is not in the
    firmware table (info.md:239-256). It answers many more requests than the
    small device that is in the table.

### Significant, new in round 8

63. **What faults can it inject, how are they aimed, and how fast?** The
    robustness tester is the customer the headline feature is made for, and
    found "one inverted bit and one SDA hold". Wanted: a list (stuck line,
    dropped or extra edge, glitch, bad CRC, burst) and a way to aim ("bit 5
    of the third byte after address X", "every 1000th frame"). What exists
    is narrower than the pages suggest: `fw/fault_at.s` inverts the line
    once a run, for 16 cycles or more, at a time counted from the line's
    first edge. It does not look at the data. Say what it does today and
    what a program could do; one small table would hold both.
64. **The website's coverage figure contradicts "none survives", and it is
    out of date.** `site/index.html:339` "The suite alone: line 946/1142
    (82.8%)". "How does a suite that misses 17 % of lines leave no
    surviving mutant?" It was measured on 2026-12-21. Nearly all the
    missed lines were in the older core of cores 1 and 2. For that core the
    mutation run found the same hole, and `test/test_mut_tiles.py` closed it
    on 12-22. The older design's other files (139 of the 196 missed lines)
    were not mutated (VERIFICATION:858-861): they rest on the proof of
    equality with keyer-s0 and on the fuzz farm, which takes the figure to
    99.1 % in the same line of the page. Give the 99.1 % first, the date
    beside the 82.8 %, and say that "none survives" is about the mutated
    files.
65. **The first 50 lines need a dozen words that are never explained.** The
    student, who knows UART and Verilog, stopped at setup slack, corners,
    LVS, antenna errors, precheck, golden model, lockstep, fuzzed, netlist,
    hardened, red team and mutation testing. Also "hidden tests" ("hidden
    from whom?"). The journalist and the recruiter stopped at the same
    lines.

### Significant, new in round 10

66. **The competition names target rates, and no page sets Keyer against
    them.** The judge from the trading firm wants "a table of target against
    achieved". The post asks for common UART rates, SPI modes 0 to 3, and
    I2C at 100 and 400 kHz (FACTS C17). The answer is one hard sentence in
    the datasheet (info.md:227-237): UART yes; SPI in any mode only from
    core 0's serializer, the bit-banged master and slave are mode 0; I2C at
    100 kHz yes; at 400 kHz the target side keeps up, the controller has run
    at some 430 kHz but no test checks Fast mode's timing, and asking for
    400,000 gives about 300 kHz. The README says part of it at line 281 and
    does not say that the post asks for it. A judge will look for this first.
67. **"Learning ... an unknown device" promises something else.** README:223-226.
    The repairer: "I thought this meant: clip onto a mystery bus and it works
    out the format. It needs the bytes for every recording, which is exactly
    what I do not have." It also needs many recordings: 37 to 107 for each of
    the playground's eight speakers, which are Keyer's own programs. Saying
    "a device whose messages you can choose, in a format you do not know"
    would be right.
68. **Most of the evidence disappears in March 2027.** The pages prove their
    numbers with GitHub run ids. The repository keeps logs and artifacts for
    90 days: those of the freeze's layout run 51012864700 go on 2027-03-22
    (checked 2026-12-26). There is no GitHub release, so nothing holds the
    final layout, netlist and reports. EVIDENCE:6-7 says the runs are "this
    repository's", and the planned move to a new one (D-110) needs new run
    ids or a sentence. (Today the repository is public and its runs and branch
    `qa` can be opened; README:8 calls it a release of a private one, so eight
    readers assumed they could not.) One release with the submission's files, the reports
    and the result files would settle it.
69. **"What can I reuse on its own?"** The tools contributor would lift the
    netlist check, and asks which pieces work on another Tiny Tapeout
    design: that check, the gate-level run with real delays, the power-grid
    check, the mutation tool, the SRAM power plugin. No page says, and
    `formal/lec/run.sh:45` has this chip's name in it. Tool and PDK versions
    are in `docs/AREA.md` and `docs/SETUP.md` only.

### Significant, new in round 11

70. **How do the two threads of a core talk to each other?** The final-round
    judge inferred from `can.s` in the firmware table (info.md:248) that they
    share nothing, and called it "the design's weakest point, and no page
    discusses it". It is so: no shared register, no data memory. They signal
    through `uo` pins that the program does not use, which read back with no
    delay (`fw/can.s:39-46` uses five), and with `START`, `STOP` and the
    "other thread running" condition. Say it before a judge finds it, with
    what it costs (pins) and why it was accepted.
71. **The README admits a gap that does not exist, in the block a reviewer
    attacks first.** README:263-264 "no test runs it at exactly clk/8". Tests
    do: `test/test.py:122` ("SCK = clk/8 (the limit)") and some forty other places in
    `test/` that set a half period of four clocks, and QA's fuzzer, which
    takes clk/8 three times in eight (`tools/qa/fuzz.py:549` on branch `qa`).
    The verification lead read that line together with README:211-212 (no
    formal proof of the host interface), :71-72 (its decoding is outside the
    timing proofs) and SUBMISSION:134-135 (the harness mirrors its traffic)
    and named the host port "the hole I would raise first". The answer is on
    no page: the pads-only tests, the 9.17 billion fuzzed cycles, which load
    every program through that port, and one bug found there late (56).

### Significant, new in round 12

72. **The record of how it was made is left out, and the page says so.**
    SUBMISSION:283-285: the standing instructions and the running log "are not
    part of this release". The reviewer of AI-made work: "So I must take the
    process on trust." They had just praised the process, and with item 2
    empty this is all a reader gets. If the log stays out (D-095's plan for
    the move), a few real extracts would do: one decision Ahan reversed, one
    bug a separate session caught. Their other question goes with item 47:
    "Did any human read the RTL, the contract or the proof properties?" The
    page says who did not write them, not whether anyone reviewed them.

### Significant, new in round 14

73. **The README's test command leaves out the headline result without
    saying so.** README:155-156 installs `cocotb` and `pytest` and runs
    `pytest tools/`. The 105 hidden tests need `sigrok-cli` and a pinned set
    of decoders (`scripts/sigrok_decoders.sh`). Without them the tests that
    decode are **skipped**, not failed: `test_judge_midi.py` gives "5 passed,
    8 skipped" (tried here). So a judge who follows the README sees a
    green run that has not checked line 21. README, SETUP and
    `scripts/setup_mac.sh` never say to install sigrok; EVIDENCE:85 names
    `sigrok-cli` but not the decoders. `KEYER_REQUIRE_SIGROK=1` turns the
    skips into failures, and no page mentions it. The reader who planned a
    day of reproduction wants one block: a clean clone, one install line for
    every tool, the commands for the chip's own build (item 14), and each
    one's last line and time.
74. **No page says to keep the CAN program off a live bus.** info.md:248 lists
    "not implemented: error counters, bus-off", and the protocol engineer
    asked what follows from it, and what happens to frames with 29-bit
    identifiers. Tried here on the model, a sender on the same wire: 12 of
    12 standard frames came through and were acknowledged; **12 of 12
    29-bit frames were destroyed**, because `can.s` reads them as standard
    ones, finds an error and sends an error flag. With no error counters it
    never stops doing so. On a car's or a truck's bus that breaks other
    nodes' traffic. It belongs beside the damage warnings of item 59.
75. **Which cores are in the FPGA build?** EVIDENCE:103 gives `NCORES=3` "for
    the three-tile chip". The chip is `NCORES=3 MEM512=1`.
    `fpga/tangprimer25k/build.sh` sets only the first, on `master` and on
    `fw`, and the default gives **all three** cores core 0's design with
    512 words. So the board has run three cores, but its cores 1 and 2 are
    not the chip's. This matters for the sentence that will replace "has not
    run on an FPGA" (section 3): say it, or build once with `MEM512=1`.

### Significant, new in round 15

76. **"Could it speak my protocol?" cannot be answered from the pages.** The
    firmware lead pieced it together from three of them and still had "no
    idea what the code looks like" (22). Missing in one place: one
    instruction of one thread takes 2 clocks, 33 ns, 30 million a second
    (stated nowhere as a number); the cycles a bit that firmware has really
    reached, sending and receiving (`docs/PROTOCOLS.md` has them per
    protocol, down to 10); 512 or 256 words and no data memory; 16-byte
    queues; 14 driven pins; and what the serializer cannot do for a
    protocol of one's own: no plain shifting, no other sync word or CRC
    (`docs/SERIALIZER.md:250`). They call it a "will it fit?" box.
77. **A designer cannot draw the chip from the pages.** The reader who had to
    explain it to two other judges could draw the blocks, but not: who uses
    the program memory in which cycle; which write wins when two threads
    write one pin (the later one, `docs/isa.md:73`); and what an output pin
    goes through, in order, between OWN, PASS, the inversion and LOOP
    (`docs/SEMANTICS.md` 16.3, 18.2, 18.3). Even the headline demonstration's
    path had to be guessed, and the guess was wrong: core 0's signal leaves
    on `uo2` and **comes back in on `ui7` through a jumper**
    (`tools/quickstart.py:23`). README:97-106, the playground and the website
    do not say that a wire is needed. One diagram with that signal traced
    on it answers this and item 9.

### Significant, new in round 17

78. **How much data can it move?** README:116 offers an SPI master "up to 15
    MHz", and info.md:192 lets the host talk at an eighth of the clock, 7.5
    MHz. The peripheral designer did the sum: the chip cannot stream to or from
    the host at 15 MHz, and no page gives a sustained rate or says how
    quickly a host must empty a 16-byte queue. The repository says it
    (`docs/SIZING.md:174`: "The host link does not" keep up with 10 Mbit/s, at
    least 64 cycles a byte). So a fast frame must fit in program memory or in
    the queue. At 60 MHz the ceiling is 937,500 bytes a second before any
    command byte, shared by three cores. One sentence beside the 15 MHz
    would be honest and would answer it.
79. **What runs on every push, what every night, and what by hand?** The
    regression owner would "have to take over tomorrow" and could not say. README:334
    says `scripts/check_all.sh` "runs every check except mutation
    testing". It also leaves out the timing proofs, the netlist proof, the
    gate-level and delay runs, Magic, the power grid, the outside decoders'
    own workflow, the concurrency runs and the fuzz farm. The good news is not told
    either: the script builds the chip's own configuration as well as the
    default one, and it fails if the number of skipped tests changes
    (`scripts/cocotb_results.py`, `--skips`). They ask for one table in EVIDENCE:
    check, command, trigger, time, tools, expected passes and skips.

### Significant, new in round 18

80. **The website never says that no chip exists.** The words silicon and
    fabricated are not in `site/index.html`. The only sign of its state is :22,
    the bench video, "To come: filmed on the FPGA board on the bench evening".
    The network-card engineer, who began there, "assumed it was running". The
    truth is at README:247-254. One sentence under the tagline: layout
    finished, no chip made yet, and what has run on an FPGA.

### Significant, new in round 20

81. **The part the chip stands or falls on is never named.** All three cores
    run from SRAM macros, and README:38-39 and :74 say the checks do not cover
    their insides. The design engineer asked which macros they are and
    whether they have worked in silicon on this process: "the risk I cannot
    judge from these pages is physical". The answers are in the repository
    and on no page a judge reads:
    - They are IHP's own, unmodified, from its open design kit: one of 512
      words and two of 256 (`macro/`). The competition's FAQ allows them, and
      Tiny Tapeout's own SRAM example uses the 256-word one (FACTS I9, T21).
    - They were made for a sister process, SG13G2. The note in
      `macro/RM_IHPSG13_1P_256x16_c2_bm_bist/README.md` says "a CMOS5L SRAM
      has not been taped out yet". It names no source for that, so check it
      before using it.
    - If one core's memory fails, the others can still be used: each is
      selected and given its pins by the host (info.md:68-75, DAY_ONE:300).
      Nothing records a test of the chip with core 0 dead.

### Minor

- **An outsider's access to the evidence.** README:8 calls the repository
  a cleaned-up release of a private one; EVIDENCE:94-96 rests on a branch
  `qa` and on run ids. Two readers could not tell if they would be able to
  open them.
- README:95-96 "are the core of the chip's first three-core design with
  one fix": history the reader does not have; no reason is given for cores
  that differ.
- README:185-187 "35 tests ... 71 skipped" comes after "109 of the 111"
  and looks like a contradiction. It is the older job.
- README:116 "up to 15 MHz": info.md:186 adds that MISO's timing at that
  rate rests on an estimated pad delay.
- README:87 "98 instructions" for every core, though cores 1 and 2 have an
  older instruction set version (README:255).
- EVIDENCE:60 "75.9 % (standard cells 73.7 %)" reads as three SRAMs taking
  2.2 %. The two figures seem to have different denominators.
- SUBMISSION:221 "13 findings" and `site/index.html:341` "10 findings":
  all of QA's, and the red team's alone. The website stops at red team 12;
  EVIDENCE cites 13 to 15.
- SUBMISSION:260 "no hardware bring-up": decision D-035, which D-057
  reversed for the demo (item 47).
- SUBMISSION:142 "3,289 pytest cases" was right on 2026-12-23. Today
  `pytest tools --collect-only` finds 3,443.
- The playground's plain run still shows a red row named "Flipped copy"
  (`site/playground/index.html:192`).
- `site/index.html:159` "Of the 76 rows counted ... 59 came out as
  predicted": five readers recounted the table and got other figures. The
  76 are the first 88 rows less the 12 marked "(seen)"
  (`docs/faults.md:112`); the 24 rows added later are not in it. Over the
  whole table it is 81 of 100, which is the better figure as well.
- The five rows marked frozen in the website's fuzz table add up to 11.37
  M more than its total: one row ran on the netlist of an earlier layout.
- README:62 "every depth" was read as pipeline or call depth. It means for
  unlimited time.
- info.md:274 gives 77 waits the timing check cannot bound, without saying
  out of how many.
- SUBMISSION:72-74 a transaction "recorded from a real device ... and
  played back at the device": no page shows it.
- EVIDENCE:103 "within 2.76 us of the plan" needs its reason beside it, on a
  chip described as exact to the cycle.
- `site/index.html:159`: rows marked "(seen)" are not explained. They ran
  before the predictions were written.
- The board steps (info.md:299-309) do not say that `mpremote` mounts the
  driver, so nothing has to be copied. DAY_ONE.md does.
- The website's tables give no rate or role (transmit, receive or both)
  for a protocol.
- Labels no page explains: "D-110" (EVIDENCE:17), "keyer-s0" (EVIDENCE:79),
  "H3" (SUBMISSION:190).
- README:10-11 "every number the README states" is in EVIDENCE. Three are
  not: 454 bytes (README:118), 15 MHz (:116), the 255-entry capture (:108).
- README:334 `check_all.sh` "runs every check except mutation testing". It
  does not run the netlist check, the gate-level runs or the fuzz farm.
- README:274-276 a unit "dropped ... because its lint check failed" sounds
  as if the real reason is missing.
- README:284-287 the sentence on 802.3's jitter limit takes three readings.
  The IEEE GET programme needs an account (FACTS.md, "Not reachable"). A
  session cannot make one; Ahan can, and that would settle the 12
  unverified figures.
- README:74 "Values ... are not covered" means that the results of
  instructions are not proved. That is a lot for one word.
- `site/index.html:307` "master's RTL", "the candidate's RTL" and "the
  frozen chip": which one is submitted?
- README:204 links the bit-flip matrix without its result, though the
  editor called it the most original one.
- `site/index.html`: "xy2-100" in one table and "xy2_100" in the other.
- SUBMISSION:260 names a "compute budget" and gives no figure, nor which
  Claude models or how many sessions.
- The name is explained in info.md:7 and SUBMISSION:19 only. The journalist
  called the telegraph keyer "lovely" and wanted it on the README.
- `site/index.html`: `hdcp` shows "fail" with no reason beside it. README:269
  has it, and it is a good story.
- A teacher asked for a five-minute check that compares RTL and model. There
  is one, `make 'COCOTB_TEST_FILTER=test_lockstep_uart_loopback'` in `test/`,
  in no page a judge reads.
- EVIDENCE:64 gives 116,527 Magic DRC markers; README:294 mentions them
  without the number (46 of 88 noticed).
- info.md:326-333: 50 MHz is not 120 MHz over a whole number. The page does
  not say that the source clock changes.
- No page gives a power figure beyond the IR drop.
- README:64 "21 planted bugs caught" is not a detection rate: ten of them
  passed the first version of the proofs and got checks afterwards
  (EVIDENCE:37). README:67-69 tells that story but not the number.
- README:50 "judged equivalent on a written reason": SUBMISSION:200-202
  tells of one such row, in an earlier campaign, that hid a fault in the
  RTL. EVIDENCE:79 says 28 of the 72 have a proof from that campaign.
- `site/index.html:159`: always guessing "silent" would be right in 50 of the
  73 rows with an outcome; the predictions were right in 55.
- info.md:234 `I2C_HZ=400000` "gives only about 300 kHz" reads as a bug.
- info.md:294: the board must be the one with an RP2350. Older demo boards
  have another chip, and an owner of one cannot tell what will work.
- README:266 "no host PC write": read as a personal computer. It is the
  program counter.
- info.md:512 "None." is followed by ten lines of external hardware. It
  also leaves out the oscillator that info.md:335 asks for (10BASE-T).
- info.md:58 "makes I2C and similar buses safe": read as electrically safe.
- info.md:329 the test bench runs USB at 48 MHz and 10BASE-T at 40. No page
  says which tests ran them on the RTL at 60.
- README:237-239 compares what Keyer *receives* with the limit on what a
  device *transmits*.
- The pages never say who Ahan is; the journalist and the recruiter looked.
- README:48-51 does not say what caught the faults: 3,321 fell to a test in
  `test/` and 19 to a proof (`docs/mutation_full.jsonl`, `killed_by`).
- Which file should a reader open first? README:319-335 names only the top
  file and a generated header. The RTL is about 4,000 lines without
  comments, in two versions of one core; `src/keyer_tile.v`, then
  `src/keyer_core.v`, is the way in. One named example (this program, its
  test, its waveform) was asked for as well.
- Words that mislead a second-language reader: "beside" for "in addition
  to" (README:13, :118), "but" for "except" (README:59),  "a crossbar that
  can lie" (SUBMISSION:109), "written blind" (`site/index.html:24`).
- info.md:46 "two straight-line programs": both contain loops.
- README:104 the NACK trick does nothing to the address 0x25 that the
  datasheet's own example uses (info.md:244).
- The website's `rfm12` row shows raw, cut-off test output.
- "(seen)" in the website's fault table is not explained (4 readers). It
  marks 12 rows whose outcome was known before the prediction, so "Each row
  was predicted before it ran" just above is not true of them.
- `site/index.html` lists one protocol as `xy2-100` in one table and
  `xy2_100` in the other.
- info.md:69-70: what a read returns while several cores are selected.
- README:236-239 compares the USB receiver with the 1.5 % a low-speed
  *device* may be off. Keyer is the device, so it hears a host, whose limit
  is another one. The margin is ample; the comparison is the wrong one.
- SUBMISSION:111-113, info.md:93-95 "an I2C controller and target, or two CAN
  nodes, with arbitration and clock stretching": only CAN arbitrates here.
  `fw/i2c_master.s` has no arbitration.
- info.md:241 `uart.s` sends a byte about every 11 bit times, not 10: it
  starts its timer again for each byte and waits one tick (about 91 % of the
  line's rate; seen in the playground's waveform, confirmed in the source).
- The playground's banner says "corrupted byte (6)" while the letter shown is
  still a correct "K": only its stop bit was hit. Flipping a data bit, which
  goes unnoticed, teaches more, and nothing suggests trying it.
- info.md:386 types `import keyerhost` at the board's prompt without saying
  how the file got there (`python3 tools/keyerhost.py` on the PC mounts
  `tools/` on the board: DAY_ONE.md:31).
- info.md:242 does not mention the one outside SPI slave that `spi_master.s`
  reads wrongly (0 of 20, on the website).
- info.md:29, 88, 152: `k` and `j` in pin names are never defined, and in
  info.md:104 `k` is a number of ticks.
- SUBMISSION:137-138 says its counts are "those of this tree (2026-12-23)",
  but the runs it cites at :158 and :165 are of 2026-12-24 (EVIDENCE:74-75).
- EVIDENCE:71: the chip's own build skips one test of the 111. Which one, and
  why?
- info.md:176 "a link pulse is 67 ns, short of the nominal 100 ns": 100 ns is
  six clocks, so a reader asks why it is not simply six.
- README:87 and :255: what does instruction set version 4 add over 3?
- info.md:229 "`uart.s` assembles for any rate down to 12 cycles a bit":
  assembling is not receiving. Which rate was tested, and how far off may the
  other side's clock be?
- info.md:241 says only "8N1". A designer of UARTs looks for parity, two stop
  bits, break and flow control, and wants to read "not supported".
- EVIDENCE:7-8 says a value still being produced is marked "pending". No row
  is.
- README:294 gives no number for Magic's markers. EVIDENCE:64 does: 116,527.
  Three readers found that worse than reading it at once.
- The playground could say what to try next: flip a data bit, and the wrong
  letter goes unnoticed (the teacher: "that is the teachable point").
- Four totals for the protocols: 105 (README:21), 104 confirmed (website), 106
  and 109 judges (EVIDENCE:77). They fit: 105 protocols, one UART reference,
  three rewrites for the serializer. Only the website says so.
- info.md:32 and README:96 "with one fix": neither says which. (A thread
  started at its old place if the host moved it in that cycle: BUGS 154.)
- info.md:140 "group 7 is the serializer", after groups 0 to 5: what is 6?
- README:23 tier 2 is "on top of UART, SPI, I2C and 1-Wire", but the list has
  USB, JTAG and radio decoders as well.
- EVIDENCE:95-96: QA's gate has no run, date or count, and the next row's "How to
  check it" is empty. A reader asks for one more column: "run it here, N
  minutes", "open this log", or "our record only".
- README:27 9.17 billion cycles is 153 seconds of the chip's time at 60 MHz.
  Two readers worked it out and one asked what the runs covered (item 55).
- SUBMISSION:221-224: twelve of QA's thirteen findings were closed by changing
  the specification. A reviewer will ask who approved that. The record has the
  answer and no page gives it: Ahan accepted them and set the rule for later
  ones (D-100, points 2 and 3).
- README:32 "15,312 of 15,312 points": no page says what a point is, "the first
  thing my colleague would ask". VERIFICATION, row 6d of its first table, has the answer: every flip-flop's data, clock and reset, the memories' pins,
  the output pins, and 160 merged duplicates.
- An engineer from industry knows none of the tools by name (Yosys,
  SymbiYosys, cocotb, Icarus, Magic). One line each, "does the job of", would do.
- The website's fuzz table has a column "Model" with versions 0.12 to 0.14.1.
  Two readers asked why the model changed while the chip was frozen. The
  last step, 0.14 to 0.14.1, was a sentence in the specification, not a change to the chip (D-101, point 4).
- The name comes from the telegraph keyer (info.md:7-8) and the chip has a
  Morse program, but the README names Morse only as something the learner
  declined. "That would have been my way in" (retired radio engineer).
- When were the RTL bugs found? The verification lead wants the curve. The
  ledger has it: five on 2026-10-01 and 10-02, one on 11-12, three on 12-16
  and one on 12-22 (rows 9, 12 to 15, 56, 104, 105, 107, 154), none since.
- Asynchronous inputs, reset and unknown values: no page says how they are
  checked. `test/test_latency.py` moves the input edge at random inside a
  cycle, and QA's red team 2 started the chip from all-unknown (`docs/QA.md`
  on branch `qa`). There is no clock-crossing review.
- Why 60 MHz? It gives 40 clocks a USB bit and 3 a 10BASE-T half bit
  (info.md:162-165). The reason is a good one and is not given as one.
- 9.17 billion cycles is about two and a half minutes of the chip's time.
  Two readers worked that out; a programs-tried count may say more.
- "From firmware alone" (`site/index.html`, first paragraph) and README:93-94,
  against the USB, Ethernet and SPI hardware (README:113-116): no page states
  the rule that decided what went into hardware.
- EVIDENCE:96 has an empty "How to check it" cell.
- info.md has no title: four blank lines, then "How it works".
- README:239 "and the 10BASE-T receiver with it +20 % / -25 % off" does not
  read as a sentence.
- SUBMISSION:171-172 "copies the register into the model every cycle" makes a
  careful reader ask whether that hides a wrong register. It does not: the
  register is read back and each bit tried at the pin
  (`test/test_host.py:142`, `test/test_mut_host.py:49`). The page could say so.
- README:225-235 does not say what "learned" means: three new random
  messages, all three right (`docs/LEARN.md` section 7).
- README:42 "two cannot run there, for stated reasons": a reader wants the
  reasons in one line.
- The outside cores' one failed pair (`fw/spi_master.s` with one SPI slave)
  is not among the README's limitations.
- SUBMISSION:91 "A serializer that reaches USB and Ethernet" is a heading
  that will be repeated without its limits.
- The website's "21 caught, 55 silent" does not say whether that is good or
  bad for Keyer. It says something about the protocols, not the chip.
- "Tier 1" and "tier 2" (README:191-197) read as grades of quality.
- The playground shows a red "Flipped copy" row while the flip is switched
  off (22 of 88).

- README:37 "found none of them in this netlist": two of the kinds listed
  (simulation-only code, sensitivity lists) are faults of the RTL text, so
  the sentence should speak about the RTL as well.
- README:265-268: the one assumption leaves out exactly the cycle in which
  the fixed core is meant to differ from the old one. It reads as a hole.
- README:133 "In one minute" gives no `git clone` line.
- README:259-260 "The whole suite now runs on the netlist": 109 of 111.
- README:28 the 9.17 billion include 106.8 million gate-level cycles;
  README:219 says all of it is RTL.
- README:27: is 9.17 billion a lot? It is about two and a half minutes of
  chip time. A reader wanted to be told what it covers.
- info.md:232-235 `I2C_HZ=400000` gives 300 kHz and `I2C_Q` reaches 430
  kHz. It does not say which to use for a 400 kHz part.
- info.md:415-422 one byte fills 64 entries over 3.9 ms: the idle line adds
  an entry every 4,095 cycles (:137). Say so at the step.
- info.md:413, 462 `capture 5 1 0 1 40 40` and the 14 values of `own`: the
  order of the arguments is not on the page.
- info.md:512 "None" for external hardware, while step 5 may need two
  resistors (:443-444).
- SUBMISSION:7 and :13 have notes to the author ("fetch the post again
  before submitting").
- EVIDENCE:7-8 promises "pending" for unfinished values; no row uses it.
- No page has a list of what is trusted (Yosys, the solvers, the SRAM's
  model, the properties) or says that spec to RTL is tested, RTL to
  netlist proved. Two verification readers asked in particular which tool
  proves the netlist, and whether it is the one that did the synthesis. It
  is: Yosys does both (`formal/lec/README.md`). The answer to the worry
  exists, but no page gives it: the gate-level runs compare the same
  netlist with the Python model in a simulator, without Yosys.
- `site/playground/index.html:72, 137, 197` link to files on the work
  branch `fw`.

## 3. Not seen by the readers, found while checking them

- **Three protocols at once, a strong result that no page mentions.** The
  product manager asked which protocols can run together.
  `docs/concurrency.md` answers it: 150 triples of protocols were drawn by
  a public random value after the rules were pushed. 84 could share the
  pins and the clock, and in all 84 every one of the three passed its own
  hidden test, with no result changed by the neighbours (94 different
  protocols, on the model; two triples a night are replayed on the RTL).
  The prediction of how many could share a chip was missed, 135 against
  84, and the page says why. This is what three cores are for, and no
  judge-facing page links it.
- **"What does a user have to write?"** Also asked in round 9.
  `docs/NEW_PROTOCOL.md` walks one protocol from its data sheet to a passed
  test, and `tools/keyerhost.py` is a Python driver (load, run, push, pop,
  capture, replay). No page links the first or shows the second in use.
- **The playground's build command now takes minutes.** README:143,
  `python3 tools/playground.py build`, took a second until the learning box
  was merged on 2026-12-26. It now makes that box's recordings first: 9 min
  49 s here on a busy Mac, 4 min 26 s of it computing, with nothing said on
  the page. `build --learn none` takes 1 s and leaves the box empty.
- **The ten outside cores are not in the README's Credits** (:336-346).
  `docs/outside_cores.md:32-43` has their authors and licences.
- **The three-core chip has now run on an FPGA.** README:248-254,
  info.md:314-317, EVIDENCE:104 and SUBMISSION:236-239, 287 all say it has
  not. Branch `fw` (`docs/BENCH.md` 8.9, `docs/bench_marathon.md`) records
  bench runs of the three-core build on 2026-12-25 and 12-26, among them
  the fault-injection runs, three cores at once and a sweep of 60
  protocols (59 passes, 1 fail). The pages undersell the project until
  that is merged and written in, with item 75's difference stated. It also answers part of item 10.
- **The learning experiment** (`docs/LEARN.md`, 8 of 20) came to the README
  (:223-235) and EVIDENCE (:87) on 2026-12-26, after round 8. Rounds 1 to 9
  did not see it.
- **The demonstration command fails at the chip's own clock.**
  `python3 tools/quickstart.py flip` runs at 12 MHz. With `--clock 60e6`, the
  speed every page gives, it stops: "tile 1 did not land the flip at (10973,
  521) (got (10974, 522))", exit code 2 (run here with `--text Key`,
  2026-12-26). The firmware is right: a bit is 521 cycles there and core 1
  acts every second cycle, so it is one cycle off. The script accepts only the
  exact cycle (`tools/quickstart.py:301-315`). No test uses 60 MHz, and the
  comment at :337 says the delays were measured there. The playground has
  no clock setting, so it is not affected. A judge who knows the chip runs
  at 60 MHz will type this. To fix: accept one cycle either way, or round to
  an even cycle. Not changed here, since it is code, not text.

## 4. Fixed on this branch

Plain errors only; no claim was changed.

| Where | Was | Now |
|---|---|---|
| SUBMISSION:135 | "Ten layers of checks" | eleven, as VERIFICATION lists |
| SUBMISSION:195 | "The last full campaign" for the older mutation run | "The earlier full campaign" |
| SUBMISSION:229 | bug ledger "175 rows, ids 1 to 189" | 183 rows, 1 to 197 |
| SUBMISSION:264 | "D-001 to D-108" | to D-111 |
| README:104 | "holding SDA low through an address bit" | "the first address bit", as info.md:97 says |
| README:331 | `site/` is "The browser playground" | the web page and the playground |
| EVIDENCE:79 | mutated: "every RTL file but the keyer-s0 copies" | the copies' core was mutated, as VERIFICATION:36 and `docs/mutation_full.jsonl` say |
| EVIDENCE:37 | 21 bugs on two tile kinds, "44 runs" | says one bug runs against two tasks |
| EVIDENCE:74 | "seven wrong designs", then six in the list | says that one kind was tried in two places, as `formal/lec/plant_qa.py` has it |
| website, fuzzed cycles | 7,754,721,775 | 9,170,901,989, QA's files at the commit EVIDENCE cites |
| website, mutation testing | "No score is given here until the campaign ... has finished" | the finished campaign's counts, from EVIDENCE |
| playground, status line | "Python 314.0.8" | Pyodide 314.0.8, which is what the number is |
| website, QA's figures | 204 rows, but the counts add up to 207 | says a row with mixed parts counts under each, as QA's file does |

Links: every relative link and anchor in the four Markdown pages, and all
300 links of the website into the repository, resolve. EVIDENCE:94-95
names files that are on branch `qa` only, and says so.

## 5. The guide, tested the same way

[GUIDE.md](GUIDE.md) explains the chip in plain words. Its readers get that page
only, then answer questions from memory.

| Test | Readers | Questions right | What had to change |
|---|---|---|---|
| 1 | electronics student; digital design engineer; the project's owner preparing for questions | 10, 9.5 and 10 of 10 | reaction time counted from the wrong moment; the example's first edge unexplained; the demonstration's wire not mentioned; the summary of the checks credited lockstep and fuzzing with bugs that reading had found |
| 2 | the owner preparing for judges; software developer new to hardware; verification engineer | 12, 12 and 12 of 12 | how core 1 knows which bit to flip; the demonstration in real cycle numbers; the ten Verilog faults one by one, each with the check that found it; "the faults they would miss are known" was too strong |
| 3 | the owner rehearsing a three-minute talk; first-year student without electronics; processor designer | 12, 12 and 12 of 12 | whether the demonstration has run on real pins, and what happens at 60 MHz; its table seemed to break the rule about odd and even cycles; the drawing put the outside wire inside the chip; "too fast for a program" was wrong for USB; a count of planted bugs that did not add up |
| 4 | an engineer who checks explanations; the owner an hour before a call | 12 and 12 of 12 | the board build did not have the chip's own mix of cores, said too late; how a time limit is written in code; 45 + 59 is not 105; section 10 now begins with one page to speak from, with the decisions the record gives to Ahan |
| 5 | a sceptical judge looking for sentences Ahan could not defend; a fact-checker with the whole repository, who compared every statement with its source | 12 of 12; the checker had no questions | the answers on changing the specification did not support each other; seven statements were wrong (among them: two registers for three, HDCP "failed" its test when it passed and was withdrawn, why 66 groups were not run) and six said more than their source. All corrected; section 10 now tells the three cases in order |
| 6 | a friend who will quiz the author the evening before a call | 11 of 12, one partly | the board history, the recorder and the worked example were walls of text and are now short lists and a table; the weakest of the three cases is now called that; "what is new here?" and "what is proved?" have answers to say aloud |
| 7 | a digital design engineer looking for contradictions from section 1 to 10 | 12 of 12 | the rule for `WAITD` was stated two ways, one cycle apart; whether the demonstration works at 60 MHz; core 2 runs the corrected UART program; the proofs do not cover the exact cycle of the instructions in the page's own examples; the three interview questions added |
