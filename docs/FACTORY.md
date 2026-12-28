# The protocol factory (firmware session, branch `fw`)

How Keyer's protocol count grows with firmware only, on `keyer-s0` (three
cores, 256 words each, 60 MHz). The draw is in `docs/catalogue.md` (F-001),
the results table is `docs/PROTOCOLS.md`, and the rules come from the
firmware session's brief and Ahan's answers. This session's decisions
(F-), bugs (FB-) and worklog are in `docs/FACTORY_LOG.md`. Its external
facts are in `docs/FACTS_PROTOCOLS.md`.

## Fail reasons (F-004; the hardware session reads this on 2026-12-20)

One reason per failed protocol, from the fixed list. Tier 1 is the pool;
tiers 2 and 3 are counted separately.

```
Reason   Meaning                                         Tier 1  Tier 2  Tier 3
memory   does not fit 256 words                               0       0       0
rate     bit time too short for firmware                      0       0       0
crc      needs a CRC the hardware lacks                       0       0       0
coding   line code or clock recovery the hardware lacks       0       0       0
pins     needs pins Keyer does not have                       0       0       0
judge    the decoder cannot judge it                          0       0       0
other    none of these (the row in PROTOCOLS.md says why)     0       1       0
Fails                                                         0       1       0
Passes                                                        45      59       0
```

Passes with a caveat the hardware could remove (counted as passes above):

```
spdif    rate: a cell is round(CLK_HZ / 6.144 MHz) cycles, so the frame rate
         is 46.9 kHz at 60 MHz and 48.8 kHz at 50 MHz (variable-pitch class,
         not the normal +-1000 ppm); a clock that is a multiple of
         6.144 MHz (e.g. 61.44 MHz) makes it exact
```

## Status (kept current; read this first)

```
Updated:  2026-12-24 (19:51 UTC)
          (F-012 of 12-20, F-013 of 12-21, F-014 to F-018 of 12-22, F-019 and F-020 of 12-23, F-021 of 12-24 in FACTORY_LOG: two agents at a
          time; tier 3 dropped; batched pushes, [skip ci] between; no new protocols; published pages
          describe Keyer on its own terms, with no comparison to other entries, F-017)
Draw:     drand quicknet round 34880212, fetched 18:00:06 UTC; order in catalogue.md 5
First 5:  ir_rc6, flexray, sle44xx, tdm_audio, wiegand: all pass (sim + RTL); FPGA
          runs written in BENCH.md 8.6, pending Ahan at the bench (sle44xx with its reader
          on core 1 through LOOP, F-013 3: fw/sle44xx_reader.s, tools/bench_sle44xx.py)
Tier 1:   45 of 45 judged, 45 pass (43 on the first hand-in; ir_rc5 and seven_segment on
          the second); prediction 34 pass. Fails: none
Tier 2:   60 of 60 judged (T1 to T60), 59 pass (all on the first hand-in), 1 fail (T27 hdcp: other, out of the entry, F-013); prediction 54 of 60 (catalogue.md 6.5). Tier 2 done.
          (one line: commit_proto.py rewrites it. Order: catalogue.md 6.6 = PROTOCOLS.md T rows)
Work:     F-013 order after T60 (done): a. bench marathon (pre-registered, docs/bench_marathon.md,
          60 listed, 59 predicted; runs after the bench evening, BENCH 8.10); b. docs/VIDEO.md (done);
          c. outside cores (docs/outside_cores.md 5: Part A 9 of 10, the miss the core's; Part B
             27 of 27 after two Keyer fixes (24 of 27 first), uart.s framing-error mark and can.s's 11-bit count; done);
          d. upstream top six (done); e. website draft (site/, tools/build_site.py; done as a draft);
          f. after the hardware freeze (2026-12-27, or a day at a time to 12-29 if H3 is late, F-014): every judge case on the gate-level netlist in the
          cloud, sharded; after the repo move: the public round (docs/PUBLIC_ROUND.md).
          Serializer mode 3 rewrites (F-013 4) done, all pass on hand-in 1, RTL too: spiflash_m3
          15 MHz (bit-banged 1 MHz), sdcard_spi_m3 15 MHz data (250 kHz), nrf24l01_m3 7.5 MHz (250 kHz).
Running:  nothing (watchers on the last push only). No agents.
          FACTORY_WORK=/Users/ahanshah/keyer-factory (export it: FB-019)
Now:      F-021 (Ahan 12-24), done, docs/PEERS.md: 1. transmit passes (TShark, FCS good,
          64 to 1474; RTL and gate level); 2. receive passes at nominal and +-100 ppm, bad FCS
          reported, fails at the standard's 13.5 ns jitter (FB-039, frozen receiver; first loss
          10 ns); 3. fw/eth_10bt_arp_ping.s (blind, hand-in 1): Linux arping 3 of 3, ping -s 0
          and -s 8 3 of 3, no 56-byte reply by design (no memory loads; replay outside the CRC);
          4. TinyUSB 0.21.0 over usbhostslave 2.2 enumerates usb_hid_keyboard.s to success and
          reads the key, RTL and gate level; planted faults fail every outside judge (FB-040
          fixed one). Item 3 kept (F-022).
Next:     F-019 (Ahan 12-23), in order (item 2, the bench, first): 1. the gate-level catalogue on the frozen netlist
          done: 109 of 109 (docs/GATELEVEL.md; the RTL catalogue on the frozen tree 109 of
          109); the SDF subset (docs/GL_SDF.md: drawn from round 35071012, 12 judges x 3
          corners): 36 of 36 passed (gl_sdf 51424814245, GL_SDF.md 8); the registered
          10 ns control passed (FB-036, the SRAM's delay is not simulated), replaced by the
          measured 7.5 ns (F-020), which failed on GitHub as required; with the SRAM's delay
          added, 16.667 ns passes and 10 ns fails. Item 1 done.
          2. the bench 12-25/26 with real peers. Run and filmed: the OLED, the stick and the
          buzzer judged by sigrok (8.11), fault injection (8.5), three cores (8.8), five
          protocols (8.6), the sweep of 60 (8.10, the fourth take 60 of 60). NOT RUN (Ahan
          12-26, F-027): the OLED's fastest clock (8.2), the stick's margin (8.3), 8.5's
          LED version. 10BASE-T into a real port: run 12-27 15:58, pass (8.16, F-029): the
          dock's port linked on Keyer's link pulses and tcpdump showed 5 of 5 frames;
          transmit only, through two 100 ohm resistors; receive on a real port not shown.
          The link pulses' interval, measured that evening without the cable (8.17, F-030):
          16.00023 ms from pulse to pulse, nothing else on either line in between.
          The night of 12-26/27 (F-028, not filmed): the USB keyboard into the Mac (8.12),
          fail 00:51 on the harness (FB-064), pass 00:57; the display at I2C Fast-mode,
          378.8 kHz measured (8.14, pass); the board receiving patterns the AD3 plays
          (8.15), 19 of 21 at 01:41 on the harness (FB-066), 21 of 21 at 02:02; the
          60 MHz build on the board, one 10BASE-T frame decoded from TX+ (8.13, pass).
          8.4 (capture and replay), not filmed: 2026-12-26 16:44 fail on the harness (FB-061, FB-062), 18:13 pass. docs/bench_1225.md;
          3. done (F-016 4, LATENCY.md, the MIDI version); 4. site and playground after the
          repo move; 5. the protocol language last, if time remains.
Earlier:  F-015 order (Ahan 12-22). Done: a. bench rehearsal (tools/test_bench_rehearsal.py,
          KEYER_REHEARSAL=1: all of BENCH 8 passes on the model; FB-026, FB-027 fixed; Ahan must save
          tools/wf/keyer_catalogue.dwf3work once, 8.1); c. docs/NEW_PROTOCOL.md; d. website vs QA's
          NUMBERS.md; b. concurrency matrix (docs/concurrency.md 10, round 35041012): 150 drawn,
          84 possible, 84 passed, none changed (prediction 135 possible missed; all pass and none
          change held); FB-028 fixed on the way. Nightly: two possible triples a night on the RTL;
          add each night's result to section 10 "On the RTL".
          e. freeze and repo move items. Standing: after each new tag on master, merge into fw and
          rerun the catalogue on the RTL in the cloud. Ahan's MIDI file (BENCH 8.7) and "I'm at the
          bench" (8.1 W0 on, results in 8.9) whenever they come. Commits batched; [skip ci] between.
Master:   rtl-freeze = keyer-s5 = ff7279b (frozen 12-23, D-101 3), merged into fw (a551a3c);
          master at e1bffc6 (docs and mutation records, no new tag since keyer-s5). Do not move master (F-012 1).
Pushed:   fw (see FACTORY_LOG's last worklog line for the commit and its runs)
Writer:   reads isa.md, SERIALIZER.md, CAPTURE.md (F-002), SPI_MODE3.md (F-013); pins from the bench set (F-007)
Targets:  first five 12-19 (met in sim + RTL); pool attempted 12-30 (met); 70 own
          firmware 01-10 (104 judged passes so far: 45 + 59)
Blockers: none (FPGA runs need Ahan at the bench)
Resume:   "Read CLAUDE.md and docs/FACTORY.md, then continue from the status block":
          sections "Standing rules" and "Resuming" below
```

## Standing rules (they hold for every session on this work)

From the firmware session's brief and Ahan's answers (2026-12-16); the
decisions behind them are F-001 to F-011 in `docs/FACTORY_LOG.md`.

- **Scope.** Close the protocol gap with firmware only, without lowering
  what counts as a pass. Work in the worktree `.claude/worktrees/fw` on
  branch `fw`. Another session owns the hardware: never touch `src/`,
  `info.yaml`, `macro/`, `src/config.json` or `docs/HANDOFF.md`. Do not
  read other entrants' code.
- **Your files.** Decisions `F-NNN` (next F-028), bugs `FB-NNN` (next
  FB-064) and the dated worklog go in `docs/FACTORY_LOG.md`. External
  facts go in `docs/FACTS_PROTOCOLS.md`, which counts as FACTS for
  CLAUDE.md's rule. Also yours: this file, `docs/PROTOCOLS.md`,
  `docs/catalogue.md`, `docs/heldout.md`'s rows, BENCH.md's catalogue
  wiring (F-007), `fw/` catalogue firmware, `tools/judges/`,
  `tools/proto_judge.py`, `tools/protomodels_*.py` of the first five,
  `test/test_catalogue.py`, `scripts/factory_sandbox.sh`,
  `scripts/factory/`, `docs/faults.md`, `docs/upstream/` and the fault
  matrix's tools and firmware. Never append to `DECISIONS.md`, `BUGS.md`,
  `WORKLOG.md` or `FACTS.md`.
- **Blind writing.** One fresh subagent per protocol writes the firmware.
  It reads only its sandbox: `TASK.md`, `isa.md`, `SERIALIZER.md`, `SPI_MODE3.md` (F-013),
  `CAPTURE.md` (the chip's manual, F-002), the assembler and the
  simulator. Never `SEMANTICS.md`, `fw/`, other protocols' work, sigrok,
  decoders, judges or the network. The sandbox logs its simulator runs;
  PROTOCOLS.md records the count.
- **Hidden judge.** Another fresh subagent, the judge writer, writes
  `TASK.md`, the judge and the facts from fetched primary sources; it
  writes no firmware and reads no other judge and no `fw/`. The writer
  never sees the judge. A pass needs all of: sigrok's decoder (every
  layer, for tier 2) decodes exactly what was sent, with no warning; the
  timing the decoder does not check meets TASK.md; a deliberately broken
  copy does not decode the same; the firmware assembles at 60 and 50 MHz
  with `--check-timing` at 0 faults and no LATE, UNBOUNDED or LIMIT line
  (FB-007), in at most 256 words; `tools/test_keytiming.py -k <id>` passes;
  the RTL lockstep run of the judge's `rtl_case` passes. Receivers are
  judged against the judge's own stimulus or a transmitter on another core.
- **Hand-ins.** Up to three. A failing hand-in goes back to the same writer
  with only the failing check's name and message. Before that, rule out the
  judge: a judge or harness fault is an FB bug, fixed and re-judged on the
  same hand-in, and it does not count as a hand-in. After a third fail the
  last hand-in goes in `fw/fail/<id>.s` with its judge marked xfail.
  Record every hand-in, pass or fail, with the reason.
- **Interrupted agents.** A writer or judge writer stopped before it
  answers is not a hand-in and not a fail. Record it in FACTORY_LOG as
  interrupted, keep nothing it wrote, and start a fresh one next session.
- **Fail reasons** (F-004): one per fail, from `memory`, `rate`, `crc`,
  `coding`, `pins`, `judge`, `other`, kept in the tally at the top.
- **Slow protocols** (F-005) may be judged at a lower `CLK_HZ` in
  simulation, with the real wire timing; PROTOCOLS.md says which clock.
- **Sources.** Fetch with plain curl. Accept no terms, create no account,
  skip pages behind a bot check, and never change the user agent or a
  header to get past a refusal; use the Internet Archive's unmodified copy
  or another source. A fact with no fetched source is `unverified` where
  it is used.
- **Pace.** At most two subagents at once: while protocol k's writer
  works, protocol k+1's judge writer runs. Never stop to ask: put a
  question below under "Questions for Ahan" with the default taken, and
  go on. Stop only on a usage limit, with this file current.
- **Commits and merging.** One commit per protocol, no AI attribution,
  never rewrite one. Push `fw` when its tests pass. Merge master into `fw`
  (never rebase `fw`, F-008). Fast-forward master to a `fw` commit
  (`git push origin <sha>:master`) only when every run on that commit is
  green, master has not moved and `fw` contains it; at least daily.
  Cancel any `gds` run a `fw` push starts (FB-004). Read the result of
  every run a push starts.
- **Order of work** (F-011, Ahan 2026-12-18): a. tier 2 to T60; b. the
  fault matrix, `docs/faults.md` pre-registered (rule and prediction
  pushed before any result); c. the bench runs in BENCH.md; d. drafts in
  `docs/upstream/` for defects in outside decoders reproduced on the
  pinned commit (Ahan posts them); e. tier 3 only as filler while a to d
  wait; f. from 2027-01-02 the browser page and `docs/JUDGES.md`
  (drafts; the README's first paragraph is Ahan's).
- **Master and keyer-s3** (F-011). Master is not fast-forwarded until
  the hardware session has tagged `keyer-s3` on master. Then: merge
  master into `fw`, run both suites, fast-forward master; if master moved
  in between, merge again first. From `keyer-s3`, a protocol that uses
  the new SPI mode or a later stage-3 feature runs on tile 0, and its
  PROTOCOLS.md row says so with the hardware tag.
- **Bench** (F-011). When Ahan says he is at the bench, walk him through
  BENCH.md one step at a time: the wiring first (one wire at a time,
  physical hole positions, a photo before power), then each run. Record
  each result with the hardware tag and the FPGA build it ran on.
- **"pause".** Let subagents finish within about 15 minutes or stop them
  (an interrupted blind writer is recorded as interrupted, not a
  hand-in); commit and push only what passes; bring the status block
  fully current; stop watchers; reply starting "Safe to close".
- **End of a session.** `python3 -m pytest tools/ -q` and `cd test && make`
  green, a dated worklog line in FACTORY_LOG, the status block current,
  everything committed and pushed.

## Resuming (the commands, per protocol)

`W` is the worktree, `F` a work folder outside the repo (`export
FACTORY_WORK=$F`), `NN` the tier 2 order and `id` the decoder. First:
`gh run list --branch master --limit 12` and `gh run list --branch fw
--limit 10`; a red run is fixed first.

1. Judge writer: `mkdir -p $F/t2-NN-id/judge && python3
   scripts/factory/brief.py judge NN id 'Name' tier2:LOWER > $F/bTNN.txt`,
   then a background general-purpose agent with the file-pointer prompt
   above.
2. Sandbox: `bash scripts/factory_sandbox.sh $F/t2-NN-id/sandbox
   $F/t2-NN-id/judge/TASK.md`, then a background agent with the writer
   brief.
3. Judge a hand-in: `wc -l < $F/t2-NN-id/sandbox/runs.log` (runs); copy
   `sandbox/work/id.s` to `$F/t2-NN-id/handins/<n>/`; from
   `$F/t2-NN-id/judge`: `KEYER_FW_DIR=$F/t2-NN-id/handins/<n>
   PYTHONPATH=$W/tools $W/.venv/bin/python -m pytest -q -p
   no:cacheprovider -rA`.
4. On a pass: copy the firmware to `fw/` and the judge to `tools/judges/`;
   `.venv/bin/python -m pytest tools/test_keytiming.py -k id`; RTL: `cd
   test && source ../.venv/bin/activate && KEYER_CATALOGUE=id make
   SIM_BUILD=sim_build/catalogue
   COCOTB_RESULTS_FILE=sim_build/catalogue/results_id.xml
   COCOTB_TEST_MODULES=test_catalogue` and look for `test_rtl_id PASS`.
   Append the judge's `facts.md` (its first line dropped, `## ` headings
   made `### `) to `docs/FACTS_PROTOCOLS.md` under a heading of the form
   "## Tier 2 order TNN: `id` (what it is over which layer)". Then `python3 scripts/factory/commit_proto.py
   '<json>'` with keys `tier` (2), `order`, `id`, `status`, `judge`,
   `clock`, `words`, `rate`, `runs`, `handins`, `tag` ("keyer-s2 RTL; ISS
   as keyer-s0"), `pool_line` (the status block's Tier 2 line) and `log`
   (the worklog line); it fills PROTOCOLS.md, the tally, the Tier 2 line
   and the worklog. Commit the firmware, the judge and the four docs.
5. On a fail: as step 4 with `status` "fail" and a `reason`, the firmware in
   `fw/fail/`, the judge xfail.

## The method, per protocol

1. **Task sheet and judge** (one fresh subagent, the *judge writer*). It
   reads sigrok's decoder at the pinned commit (`scripts/sigrok_decoders.sh`),
   fetches the protocol's primary sources and writes:
   - `TASK.md`, the one-page task sheet for the writer. It gives the facts
     with their fact ids, the role Keyer plays, the pins, the host
     interface (inbox and outbox bytes), the rate, and the clock rules.
   - The facts rows for `docs/FACTS_PROTOCOLS.md`: fact ids `K<order>.<n>`,
     sources `SK<order>.<n>`.
   - The hidden judge, `tools/judges/test_judge_<id>.py`. It runs the
     firmware on the golden model through `tools/proto_judge.py` at 60 MHz,
     sends the recorded pads to sigrok's decoder, and compares the decoded
     content with what was sent. It checks the timing the decoder does not
     check against the task sheet. It edits the recording into a broken
     frame, which must not decode to the same content. It checks that
     the firmware assembles at 60 and 50 MHz with `--check-timing` at 0
     faults, in 256 words.
   - Self-checks that need no firmware: the judge's own waveform passes,
     a broken copy fails, and a firmware that only halts fails.
   - For the first five of the draw, an independent protocol model in
     `tools/protomodels_<id>.py` (heldout.md section 3, rule 2).

   Receivers are judged against the judge's own stimulus, or against a
   transmitter on another core.
2. **Firmware** (one fresh subagent, the *writer*, blind). Its sandbox
   (`scripts/factory_sandbox.sh`) holds only the chip's manual (`isa.md`,
   and the programmer guides `SERIALIZER.md` and `CAPTURE.md`, F-002), the
   assembler, the simulator and `TASK.md`. It does not hold SEMANTICS.md. It sees no `fw/`, no other protocol's work, no
   decoder and no judge. The sandbox's simulator logs every process that
   loads it: that count is "runs" in PROTOCOLS.md.
3. **Hand-in.** The session runs the judge on the hand-in
   (`KEYER_FW_DIR=<sandbox>/work`). Each hand-in is recorded, pass or fail,
   with the reason. A failing hand-in goes back to the same writer with
   the failing check's name and message, never the judge's code. The
   writer gets at most three hand-ins (Questions, below).
4. **Commit**, one per protocol: the firmware (`fw/<id>.s`, or
   `fw/fail/<id>.s` with the judge marked xfail and the reason), the judge,
   the facts rows (FACTS_PROTOCOLS.md), the PROTOCOLS.md row (with the
   reason for a fail, F-004, and the clock it was judged at, F-005), a line
   in FACTORY_LOG.md's worklog and the tally above. The `protocols`
   workflow runs every judge on push. Each protocol's RTL cocotb run is
   in a nightly job.
5. **The first five** also get heldout.md section 3: the protocol model,
   an RTL cocotb run, and an FPGA run decoded from the AD3 (once
   `tools/bench_multi.py` and the capture scripts are on master).

At most two subagents run at a time. While the writer of protocol k works,
the judge writer of protocol k + 1 runs.

## Briefs given to the subagents (verbatim templates)

### Judge writer

> You write the task sheet and the hidden judge for one protocol of Keyer's
> catalogue: **{order}. `{id}`** ({name}). Keyer is a 16-bit, two-thread,
> pin-oriented processor (read `docs/isa.md` sections 1, 5 and 6 in
> {repo}). Its firmware is judged by sigrok's decoder `{id}` at the pinned
> commit, in `{decoders}/{id}/` (read all of it). The harness is
> `{repo}/tools/proto_judge.py` (read all of it; an example judge is
> `{repo}/tools/judges/test_judge_uart.py`, the reference judge for the existing UART transmitter). Do not read `{repo}/fw/` or any
> other protocol's judge. Work in `{J}`. The firmware writer will have
> `docs/isa.md`, `docs/SERIALIZER.md`, `docs/SPI_MODE3.md` and `docs/CAPTURE.md` (the chip's
> manual: read them for what the hardware can do), the assembler, the
> simulator and your TASK.md, nothing else.
>
> 1. Fetch the protocol's primary sources with curl into `{J}/fetch/`
>    (datasheets, the standard, the decoder's own references). Record each
>    as a source row `SK{order}.<n>` (document, URL, sha256 prefix,
>    "fetched 2026-12-xx") and each fact used as a row `K{order}.<n>` (fact,
>    used at, source, a short quote of at most 15 words, status) in
>    `{J}/facts.md`. A fact with no primary source you could fetch is
>    `unverified`, and the sheet says so where it is used.
> 2. Decide the role Keyer plays. Prefer the side a protocol emulator plays
>    (the device, the sensor, the transmitter whose content the decoder
>    shows). Where the decoder reads both sides, your judge plays the other
>    side with a Python model on the pins, so the firmware must also
>    receive. Choose a rate the standard allows that is likely to fit at
>    60 and 50 MHz (a thread runs one instruction every 2 cycles; a pin
>    edge per `WAITD` tick). If no standard rate fits, say so: the protocol
>    is then judged at its standard rate and fails.
>    Pins come only from the catalogue's bench set (wired once to the
>    logic analyser, F-007): outputs uo5, uo6, uo7 (pins 21, 22, 23);
>    bidirectional uio4 to uio7 (pins 4 to 7; push-pull or open drain,
>    with pull-ups); inputs ui3, ui4, ui5 (pins 11, 12, 13). A protocol
>    that needs more pins than that says so in report.md.
> 2a. A protocol too slow to simulate at 60 MHz in a few minutes (one
>    frame lasting seconds or more) may be judged at a lower `CLK_HZ`
>    (for example 1 MHz): the firmware derives every delay from `CLK_HZ`,
>    so the wire timing stays the protocol's real timing. Say which clock
>    in TASK.md and report.md; `_fits` still checks 60 and 50 MHz.
> 3. Write `{J}/TASK.md`, at most 80 lines. It is all the writer gets
>    besides the manual, the assembler and the simulator. Include the facts
>    with their ids, the role, the pins, the host interface (the bytes the host puts in thread
>    0's inbox and what the firmware puts in its outbox), the rate, and
>    the tolerances. State the rules: firmware file `{fw}`, `.equ CLK_HZ,
>    60000000` with every timing derived from `CLK_HZ`, assembles with
>    `keyerasm -D CLK_HZ=60000000` and `=50000000` with `--check-timing`
>    at 0 faults, at most 256 words. Say what the judge does, in general
>    terms: "frames of 1 to 8 random bytes", "decoded by sigrok's `{id}`
>    with options ...". Give no test code.
> 4. Write the judge `{J}/test_judge_{pyid}.py` with `proto_judge`. The
>    firmware path is `proto_judge.fw_path("{fw}")`. Tests:
>    - `test_{pyid}_fits`: 60 and 50 MHz, words <= 256, check_timing passes.
>    - `test_{pyid}_decodes`: at 60 MHz at least (50 MHz too where it
>      runs in under a minute). Several messages, random content with a
>      fixed seed. sigrok's annotations must equal what was sent, with no
>      error or warning annotations.
>    - `test_{pyid}_timing`: limits from the sources that the decoder does
>      not check, measured on the edges in cycles.
>    - `test_{pyid}_broken`: an edited copy of the recording (`invert`)
>      must not decode to the same content.
>    - Self-checks that need no firmware: `test_{pyid}_selfcheck_model`
>      (the judge's own Python waveform of the same messages passes the
>      decode and timing checks, and a broken copy fails) and
>      `test_{pyid}_selfcheck_null` (a firmware that is only `halt`
>      fails the decode check).
>    - `rtl_case(clk_hz=60_000_000)` (a function, not a test) for the
>      nightly RTL run and the FPGA bench run (`tools/bench_catalogue.py`
>      calls it with the board's 50 MHz and judges the AD3's recording
>      with the same `check`): a dict with `fw`, `clk_hz`, `inbox` (one short message, at
>      most 16 bytes, in thread 0's inbox before the run), `cycles` (as few
>      as the message needs), `models` (the line models, written against
>      the Rig interface only: `rig.m`, `rig.cycle`, `rig.level`,
>      `rig.set_ext`, `rig.ns`, `rig.cycles`), `pins` ({name: pin}) and
>      `check(rig)`, which asserts that the recording (`rig.edges`,
>      `rig.vcd`) decodes to the message. `check` reads nothing else of
>      the rig except `rig.ns`, `rig.cycles` and `rig.clk_hz`, so that it
>      also runs on a bench recording. Use only the bench pins (above). Show it working on the golden
>      model in a test `test_{pyid}_rtl_case` (it fails until `{fw}`
>      exists).
>    Mark every sigrok test with `proto_judge.need_sigrok()`. Keep the
>    whole file under three minutes. Import `proto_judge` the way the
>    reference judge does (the file moves to `{repo}/tools/judges/`
>    later), and run it from `{J}` with `PYTHONPATH={repo}/tools
>    {repo}/.venv/bin/python -m pytest -q`. The self-checks must pass, and
>    the firmware tests must fail with a clear message because `{fw}` does
>    not exist yet.
> {model}
> 5. Write `{J}/report.md`: the role, pins, rate, the clock the judge runs
>    at, and why; what was fetched; what is unverified; doubts about
>    whether the protocol fits Keyer. If you expect it cannot pass on this
>    chip, give the one reason from this list: memory (does not fit 256
>    words), rate (bit time too short for firmware), crc (needs a CRC the
>    hardware lacks), coding (line code or clock recovery the hardware
>    lacks), pins, judge (the decoder cannot judge it), other.
>
> Keep `rtl_case` short (well under 200,000 cycles): the RTL lockstep runs
> about 3,000 cycles a second. A judge may define a module constant
> `RTL_CLK_HZ`, a lower clock for the RTL run, passed to `rtl_case`
> (F-005: the wire timing stays real). For the FPGA bench the analyser
> records at 1 MS/s, so `rtl_case(50_000_000)` uses a clock of at most
> 250 kHz where the protocol allows a slower one.
>
> A check that measures from "the last edge" must say in TASK.md what
> happens before the first edge; reset is not an edge (cjtag, FB-006).
>
> A recording starts at reset, when the uo pins are 0. At a slow RTL or
> bench clock the firmware's first write (cycle 1 or later) is a visible
> edge, microseconds long; at 60 MHz it is not. If the decoder can mistake
> that edge for data, say so in TASK.md in plain words, with the margin the
> firmware needs (ir_rc5, hand-in 1).
>
> TASK.md must tell the writer that `--check-timing` output (with no
> -D, and at 60 and 50 MHz) may contain no LATE, UNBOUNDED or LIMIT
> line, even a waived one: the repository's CI refuses them; waived WAITS
> lines are allowed (seven_segment, FB-007). `_fits` refuses them too.
>
> Every rule TASK.md states must be one the judge checks, and one a
> correct firmware can meet under the judge's own host pattern (for
> example, no per-message deadline from a message's first inbox byte when
> the judge queues several messages; sdq, FB-008). The other way round
> too: the judge imposes no limit TASK.md does not state. A run length
> (`cycles` in `rtl_case` and the decode runs) is such a limit: leave
> room for the firmware to start (taking its message from the inbox
> before the first edge) and say in TASK.md how long each run lasts
> (ook_oregon, FB-011).
>
> Notes from earlier protocols: the writer does not get facts.md, so
> TASK.md cites fact ids but must state each fact itself. Try sigrok's
> decoder on your own waveform at the limits you give the writer (gaps,
> rates, polarity): a decoder can be stricter than the standard, and the
> sheet must then ask for what the decoder needs and say why. If a tool
> refuses to write report.md, write it with the shell.
>
> Do not write the firmware. Do not commit. Do not edit anything in the
> repository; write only under your work directory. Do not read other
> competition entrants' code; fetch only primary sources and the decoder
> at the pinned commit. Accept no terms and create no account; skip a page
> behind a Cloudflare or bot check, and do not change the user agent or
> any other header to get past a refusal (403, 404 or a challenge page)
> that a plain curl gets: use the Internet Archive's unmodified copy of
> that URL instead, or another source (2026-12-17, T15).
> Do not read other protocols' judges in `tools/judges/` (T16 did, for a
> test's format). A judge that reads the pinned decoder's own files (name
> tables) does so through `pj.decoder_source(name, file)`, which skips
> the test when the decoders are absent, as in the `check` job (FB-014). Answer with a summary of `report.md`.

The first five add: *"Also write `{J}/protomodels_{pyid}.py`, an independent
model of the protocol's other side, written from the sources: a receiver
that decodes the wire, or a peer that answers. The judge checks the
firmware against it as well as against sigrok."*

Tier 2 (catalogue.md section 6) adds: *"The decoder `{id}` is stacked:
it reads the output of `{lower}`, so read that decoder too, in
`{decoders}/{lower}/` (and the one below it where it stacks again). The
judge decodes the recording through every layer (for example
`["{lower}:...", "{id}"]` in `proto_judge`); the content to match is the
stacked decoder's, and no layer may show a warning or error annotation.
The writer writes the lower layer too (it does not see fw/), so TASK.md
states the lower layer's facts as well (rate, framing, polarity, clock
mode). Choose the role whose traffic `{id}` shows: usually Keyer as the
master sending the device's commands, or as the device answering a
master your judge models. Any checksum or CRC the protocol carries is
computed by the firmware. Count it as tier 2 in report.md."*

### Writer

> You write Keyer firmware for one protocol. Everything you may read is in
> `{S}`: `TASK.md` (the task), `isa.md` (the processor), `SERIALIZER.md`,
> `SPI_MODE3.md` and `CAPTURE.md` (the programmer guides to its serializer,
> the serializer's SPI master mode and the capture engine; where they cite
> other files, those are not given), and `tools/`
> (the assembler `keyerasm.py` with its `--check-timing`, and the
> cycle-exact simulator `keyersim.py`, class `Machine`). Read no other file
> on this machine, use no network, and do not use sigrok. Do not look for
> other firmware or decoders. Work in `{S}/work/`; the hand-in is
> `{S}/work/{fw}`.
>
> Test your firmware on the simulator with Python scripts of your own in
> `work/`. Check it against TASK.md, including timing in cycles, at 60 MHz
> and 50 MHz and at every other clock TASK.md names. TASK.md describes the
> other side of the bus ({other side}); model it in your own test script
> from TASK.md's description. Run `python3 tools/keyerasm.py work/{fw}
> --check-timing` with no -D, and with `-D CLK_HZ=60000000` and
> `-D CLK_HZ=50000000` (and `-D CLK_HZ=<n>` for any lower clock TASK.md
> names): each must exit 0 and its output must contain no line with LATE,
> UNBOUNDED or LIMIT in it, even one marked waived (waived WAITS lines are
> allowed). Begin the file with a comment that gives what it does, its
> pins, its host interface, its limits and the TASK.md fact ids it relies
> on.
>
> When you believe it meets TASK.md, stop and answer: what it does, the
> words used at 60 and 50 MHz, how you tested it, and anything in TASK.md
> you could not meet or found unclear. A hidden test judges it. If it
> fails, you will be told which check failed and may hand in again (three
> hand-ins in all).
>
> (Run commands from inside the sandbox directory, e.g. `cd {S} && python3
> tools/keyerasm.py ...`. Do not modify anything in `tools/`. Do not leave
> background jobs running when you answer. The judge's facts file is not
> given to you; TASK.md states the facts it relies on.)

`python3 scripts/factory/brief.py writer NN id 'Name' tier2:LOWER` prints
this brief with `{S}` and `{fw}` filled; the session fills `{other side}`
from TASK.md (for example "the I2C master", "the USB host"). The judge-writer brief goes to the
agent as a file: "Your full brief is the file `<F>/bT<NN>.txt`. Read it
first and follow it exactly", followed by one paragraph naming the
decoder, the primary sources to fetch, the role question, the harness
notes (FB-010 quotes, FB-012 edge order, FB-014 `decoder_source`, FB-015
shim, FB-016 newlines), the rules (no terms, accounts, bot checks or
header changes; no other judges, no fw/) and the work folder.

## Questions for Ahan

Open: none.

Answered 2026-12-24 (F-022 in FACTORY_LOG.md):
1. F-021 item 3 while item 2 fails at the jitter limit: keep it, as the
   default took it. The responder stays, judged at 4 ns of jitter (the
   receiver's limit is 8 ns on each edge: corrected 2026-12-27 from 9 ns,
   PEERS.md section 2), and PEERS.md states item 2's
   failure beside it and claims no conformance.

Answered 2026-12-22 (F-015 in FACTORY_LOG.md):
1. CAN and Bosch's licence: the default. CAN stays, described as "CAN in
   firmware", with no claim about licensing.

Answered 2026-12-21 (F-013 in FACTORY_LOG.md):
1. SD Association terms: the default stands. Ncr, Nrc and Ncc stay
   *unverified*; the Internet Archive copies of the simplified
   specification are not cited.
2. HDCP: out of the entry. `fw/hdcp.s` and its judge are removed (kept
   outside the repository); T27 is listed as "other" (the specification
   says implementing it needs a licence), and every count says so.
3. `sle44xx` on the bench: the default. The reader's side is played from
   tiles 1 and 2 through crossbar v2's loopback on the three-core build.
4. Serializer mode 3: shown. A manual page of the session's own, from
   SEMANTICS 15.8, joins the writers' read list; three SPI-master
   protocols get a second, mode-3 version on tile 0 from fresh blind
   writers, judged as usual, with the fastest SCK beside the bit-banged
   rate.
5. Upstream reports: nothing is posted; Ahan chooses where and whether.

Answered 2026-12-16 (FACTORY_LOG.md F-002 to F-006):
- What the writer may read: isa.md, SERIALIZER.md and CAPTURE.md (the
  manual). SEMANTICS.md and fw/ stay out.
- Hand-ins: up to three. Failed protocols: the last hand-in goes in
  `fw/fail/` with an xfail judge.
- Numbering: the session's own files and series (F-, FB-,
  FACTS_PROTOCOLS.md).
- Fail reasons from a fixed list, tallied above.
- Slow protocols may be judged at a lower CLK_HZ, with real wire timing.
- The first five need FPGA runs. Their wiring is in BENCH.md once the
  five are known.
