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
other    none of these (the row in PROTOCOLS.md says why)     0       0       0
Fails                                                         0       0       0
Passes                                                        45      39       0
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
Updated:  2026-12-17 13:10 UTC
Draw:     drand quicknet round 34880212, fetched 18:00:06 UTC; order in catalogue.md 5
First 5:  ir_rc6, flexray, sle44xx, tdm_audio, wiegand: all pass (sim + RTL); FPGA
          runs pending the bench wiring (BENCH.md 7)
Pool:     45 of 45 judged, 45 pass (43 on the first hand-in; ir_rc5 and seven_segment on the second); prediction 34 pass
Now:      tier 2 in order: T34 rtc8564 and T35 xfp writing; FB-010 to FB-016 harness fixes
Master:   0dab90f (13:04 UTC): tier 1 complete, usb_hid_keyboard, tier 2 T1 to T17, FB-010 to
          FB-014; T18 on and FB-015, FB-016 are on fw for the next merge
Tier 2:   39 of 60 judged (T39 pjon writing, T41 mcp230xx judge writing), 39 pass; prediction 54 pass
          then outside-sigrok protocols
Writer:   reads isa.md, SERIALIZER.md, CAPTURE.md (F-002); pins from the bench set (F-007)
Targets:  first five 12-19; pool attempted 12-30; 70 own firmware 01-10
Blockers: none (FPGA runs need Ahan at the bench: BENCH.md 7)
```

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
> `docs/isa.md`, `docs/SERIALIZER.md` and `docs/CAPTURE.md` (the chip's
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
> `{S}`: `TASK.md` (the task), `isa.md` (the processor), `SERIALIZER.md`
> and `CAPTURE.md` (the programmer guides to its serializer and capture
> engine; where they cite other files, those are not given), and `tools/`
> (the assembler `keyerasm.py` with its `--check-timing`, and the
> cycle-exact simulator `keyersim.py`, class `Machine`). Read no other file
> on this machine, use no network, and do not use sigrok. Do not look for
> other firmware or decoders. Work in `{S}/work/`; the hand-in is
> `{S}/work/{fw}`.
>
> Test your firmware on the simulator with Python scripts of your own in
> `work/`. Check it against TASK.md, including timing in cycles, at 60 MHz
> and 50 MHz. Run `python3 tools/keyerasm.py work/{fw} -D CLK_HZ=60000000
> --check-timing` (and 50000000): both must report 0 faults. Begin the
> file with a comment that gives what it does, its pins, its host
> interface, its limits and the TASK.md fact ids it relies on.
>
> When you believe it meets TASK.md, stop and answer: what it does, the
> words used at 60 and 50 MHz, how you tested it, and anything in TASK.md
> you could not meet or found unclear. A hidden test judges it. If it
> fails, you will be told which check failed and may hand in again (three
> hand-ins in all).

## Questions for Ahan

Open (each gets the default taken; the session goes on with it until
Ahan answers):

1. **SD Association terms (2026-12-17).** The SD Physical Layer
   Simplified Specification is free but behind a terms click-through
   whose text says downloading binds the downloader and their
   organisation. A session does not accept terms for Ahan, so `sdcard_sd`
   was judged from ATP's microSD datasheet, and two timings stay
   *unverified*: the card's response 2 to 64 clocks after a command
   (Ncr) and at least 8 clocks between tokens (Nrc, Ncc). Will Ahan
   download Part 1 himself (or say the session may accept the terms)?
   **Default:** no; both stay unverified in FACTS_PROTOCOLS.md and the
   judge keeps them as written. If Ahan supplies the PDF, a session
   checks the two rows against its timing section and reruns the judge.
   *Added 2026-12-17 07:30 UTC:* tier 2's `sdcard_spi` judge writer
   fetched versions 4.10 and 2.00 of the simplified specification from
   the Internet Archive's copies of the sdcard.org PDF links. No terms
   were clicked, but those copies sidestep the page that asks for them.
   **Default:** treat that the same as accepting: the archive copies are
   not cited; every `sdcard_spi` fact that rests only on them is
   re-sourced from the SanDisk SD Card Product Manual (also used) or
   marked *unverified* before the commit. If Ahan says the archive copies
   are fine, a session cites them.
2. **HDCP licence (2026-12-17).** Tier 2's `hdcp` (T27) has Keyer play
   an HDCP transmitter's register traffic on the HDMI DDC bus: I2C
   reads and writes of Bksv, An, Ri', AKE_Init and the rest, with every
   value supplied by the host or the judge's receiver. No HDCP
   cryptography runs on Keyer. The HDCP 1.4 specification (fetched from
   digital-cp.com without terms) says in its front matter that
   implementing it requires a licence from Digital Content Protection
   LLC. Does shipping this firmware in the competition entry need
   checking? **Default:** it is kept and counted, because the firmware
   only moves host-supplied bytes over I2C in the register order the
   decoder shows, and PROTOCOLS.md says so in T27's row. If Ahan says no,
   `fw/hdcp.s` and its judge move out of the entry and T27 is listed
   as "other".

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
