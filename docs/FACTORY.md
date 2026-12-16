# The protocol factory (firmware session, branch `fw`)

How Keyer's protocol count grows with firmware only, on `keyer-s0` (three
cores, 256 words each, 60 MHz). The draw is in `docs/catalogue.md` (D-081),
the results table is `docs/PROTOCOLS.md`, and the rules come from the
firmware session's brief (WORKLOG 2026-12-16).

## Status (kept current; read this first)

```
Updated:  2026-12-16 15:45 UTC
Draw:     pushed 15:17 UTC (fw, 9fc5365); drand quicknet round 34880212 at 18:00 UTC
Pool:     0 of 45 attempted; prediction 34 pass
Tier 2:   not started (stacked decoders), then outside-sigrok protocols
Harness:  tools/proto_judge.py, scripts/factory_sandbox.sh; judges in tools/judges/
Targets:  first five 12-19; pool attempted 12-30; 70 own firmware 01-10
Blockers: none
```

## The method, per protocol

1. **Task sheet and judge** (one fresh subagent, the *judge writer*). It
   reads sigrok's decoder at the pinned commit (`scripts/sigrok_decoders.sh`),
   fetches the protocol's primary sources and writes:
   - `TASK.md`, the one-page task sheet for the writer. It gives the facts
     with their FACTS ids, the role Keyer plays, the pins, the host
     interface (inbox and outbox bytes), the rate, and the clock rules.
   - The FACTS rows: fact ids `K<order>.<n>`, sources `SK<order>.<n>`.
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
   (`scripts/factory_sandbox.sh`) holds only `isa.md`, the assembler, the
   simulator and `TASK.md`. It sees no `fw/`, no other protocol's work, no
   decoder and no judge. The sandbox's simulator logs every process that
   loads it: that count is "runs" in PROTOCOLS.md.
3. **Hand-in.** The session runs the judge on the hand-in
   (`KEYER_FW_DIR=<sandbox>/work`). Each hand-in is recorded, pass or fail,
   with the reason. A failing hand-in goes back to the same writer with
   the failing check's name and message, never the judge's code. The
   writer gets at most three hand-ins (Questions, below).
4. **Commit**, one per protocol: the firmware (`fw/<id>.s`, or
   `fw/fail/<id>.s` with the judge marked xfail and the reason), the judge,
   the FACTS rows, the PROTOCOLS.md row, a WORKLOG line. The `protocols`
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
> other protocol's judge. Work in `{J}`.
>
> 1. Fetch the protocol's primary sources with curl into `{J}/fetch/`
>    (datasheets, the standard, the decoder's own references). Record each
>    as a FACTS source row `SK{order}.<n>` (document, URL, sha256 prefix,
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
> 3. Write `{J}/TASK.md`, at most 80 lines. It is all the writer gets
>    besides isa.md, the assembler and the simulator. Include the facts with
>    their ids, the role, the pins (isa.md pin indices: uio, ui3 to ui7,
>    uo2 to uo7), the host interface (the bytes the host puts in thread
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
>    - `rtl_case()` (a function, not a test) for the nightly RTL run: a
>      dict with `fw`, `clk_hz` (60 MHz), `inbox` (one short message, at
>      most 16 bytes, in thread 0's inbox before the run), `cycles` (as few
>      as the message needs), `models` (the line models, written against
>      the Rig interface only: `rig.m`, `rig.cycle`, `rig.level`,
>      `rig.set_ext`, `rig.ns`, `rig.cycles`), `pins` ({name: pin}) and
>      `check(rig)`, which asserts that the recording (`rig.edges`,
>      `rig.vcd`) decodes to the message. Show it working on the golden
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
> 5. Write `{J}/report.md`: the role, pins, rate and why; what was fetched;
>    what is unverified; doubts about whether the protocol fits Keyer.
>
> Do not write the firmware. Do not commit. Answer with a summary of
> `report.md`.

The first five add: *"Also write `{J}/protomodels_{pyid}.py`, an independent
model of the protocol's other side, written from the sources: a receiver
that decodes the wire, or a peer that answers. The judge checks the
firmware against it as well as against sigrok."*

### Writer

> You write Keyer firmware for one protocol. Everything you may read is in
> `{S}`: `TASK.md` (the task), `isa.md` (the processor), and `tools/`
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

Each has the default taken, and the session proceeds on the default.

- **Hand-ins per protocol.** Default: a writer gets up to three hand-ins.
  After a failing one it is told the failing check's name and message,
  never the judge's code. Every hand-in counts in PROTOCOLS.md (the
  "hand-ins" column), and a pass on the third is still a pass.
- **What the writer may read.** Default: only isa.md, the assembler, the
  simulator and TASK.md, as the brief says. That leaves out
  `docs/SERIALIZER.md` and `docs/SEMANTICS.md`, so the writer cannot
  configure the serializer: isa.md names `SERCFG` but not its
  configuration byte. Protocols that need the serializer's speed may
  fail. Say if SERIALIZER.md should join the sandbox.
- **Failed protocols.** Default: the last hand-in is committed under
  `fw/fail/`, and its judge is marked xfail with the reason, so the fail
  can be reproduced. It is not counted as a protocol.
