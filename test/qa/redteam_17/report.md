# Red team 17: does the browser playground ever disagree with the command line?

Tree: master 73966f2 (same as GitHub master on 2026-12-24), copied to
`work/repo` and built there with
`<venv>/bin/python3 tools/playground.py build`
(27 entries). The checkout was not modified.

## What the page claims

- site/playground/index.html:41-44, the banner: "This page runs Keyer's own assembler and golden model ...
  unchanged, in your browser through Pyodide" and "`tools/test_quickstart.py` checks that this page's
  results equal the command line's."
- index.html:50: "The command line does the same: `python3 tools/quickstart.py flip`."
- For the catalogue entries, index.html:137 and 200: core 1 flips the line "where the fault matrix's rule
  puts it", and "This protocol's judge, decoding with sigrok, calls this flip <outcome> in the fault matrix."
- index.html:73: "The edited text replaces the catalogue's firmware on core 0".
- tools/playground.py:15-17 (docstring): each entry's "firmware, clock, symbols and host message from its
  judge's rtl_case() (the case the nightly RTL run and the bench use)".

## How I compared

1. **Command line.** `quickstart.py` and `quickstart.py flip` (with and without `--json`) under
   /usr/bin/python3 (3.9.6) and python3.13, run as `-I -S`. Exit codes were all 0. The two Pythons gave
   identical reports apart from the seconds, and identical JSON. The VCDs are byte-identical across
   versions: run `a707425a…`, flip `431696cc…` (sha256). I also ran
   `playground.py run ID [--flip] [--bit] [--text] [--source] --json` for every request below, under 3.9,
   3.13 and 3.14 (`cli_sweep.py`). Separately, I ran the fault matrix CLI `tools/faults.py` with the
   pytest venv and sigrok.
2. **The page's code path under real Pyodide 314.0.8 (Python 3.14.2, emscripten), in Deno.** `pyo.mjs`
   repeats index.html's `boot()` and `runPython()`: the same files.json copies in /keyer, glue.py, and
   `handle(JSON.stringify(request), catalogueText)`, with the same try/catch.
3. **The real page.** I served `work/repo/site` on 127.0.0.1:8731 and drove it in the desktop app's
   browser pane. That browser is Chromium-based and loads Pyodide from the jsdelivr CDN, as the page does.
   Its status line read "Ready (Python 314.0.8 in the browser)." I used it to confirm findings 1, 2 and 3.

## Differences found

### 1. One typed program kills the page's Python for every later run; the CLI gives a clean assembler error (medium)

- **Input:** in the editor, take st7735's program and add one line after `.equ SCK_HZ, 1000000`:
  `        .equ ZZ, not not … not 1`, with 1500 `not`s (file `work/typed_not1500.s`).
- **CLI, under 3.9, 3.13 and 3.14:**
  `python3 tools/playground.py run st7735 --source typed_not1500.s --json` prints
  `{"error": "assembler: line 45: unsupported expression …"}` and exits 2.
- **Real page:** the status line shows `Error: RangeError: Maximum call stack size exceeded`. Pyodide has
  failed fatally. I then picked `flexray` (unedited catalogue program) and pressed Run. The result was
  `Error: Error: Pyodide already fatally failed and can no longer be used.` Every program fails until
  the page is reloaded.
- **Under Deno:** `out_not.json` and `log_not_*.txt` show the same two errors. The crash comes from
  `ast.parse` in keyerasm.py:95 (`eval_expr`), called from keyerasm.py:226. With the page's real call
  path, 1455 `not`s still give the clean error and 1456 kill Pyodide (`not_one.sh`, binary search).
  A `-` chain crashes at 1458 at a shallow stack. CPython's parser accepts up to 5974 (3.13/3.14) and
  more than 6000 (3.9).
- **Responsible code:**
  - tools/keyerasm.py:91-98 hands any text to `ast.parse`. Its recursion fits the C stack natively but
    not the browser's JS stack.
  - index.html:99-105 (`runPython`) turns the fatal error into an ordinary message. Nothing tells the
    user the page is now dead.
- A clean `.equ ZZ, - - … 1` with 1000 to 1400 minus signs fails in both places, as a RecursionError
  traceback (CLI exit 1, the page a `PythonError` traceback). Same outcome, so not counted.

### 2. The page's no-flip verdict says the text arrived unchanged when it did not (medium)

- **Input:** uart entry, Flip off, text "Hello Keyer!". In the editor, add `        ldi   r0, 'A'` after
  `pop   r0` in `tx_loop`.
- **Real page:**
  - The verdict reads **"The line decodes to the text, and core 2 received it unchanged."**
  - The byte rows show `Clean copy: AAAAAAAAAAAA`, `Core 2 received: AAAAAAAAAAAA`, with nothing
    highlighted.
  - The page's own "command line's report" box has no OK line.
- **Command line** (`playground.py run uart --text 'Hello Keyer!' --source <file>`, 3.9/3.13/3.14): the
  JSON is identical to the page's (`compare.py`). But `quickstart.report()` prints `OK: …` only when
  `received == sent` (quickstart.py:425-426), so the CLI report claims nothing.
- A program that sends nothing (`tx_init: bra tx_init`) gives the same false verdict over an empty line.
- **Responsible code:**
  - index.html:189: the `else` branch prints the OK verdict whenever the flip is off, without looking at
    the result.
  - index.html:186-187: with the flip on, anything not `caught` is labelled "Silent: the byte changed".
    The CLI also has a MASKED branch (quickstart.py:423-424). I found no concrete input that reaches
    MASKED, so I am not counting that part as a finding.
  - byteRow (index.html:162-167) compares against the clean copy, not the text sent, so the wrong bytes
    are not highlighted either.

### 3. For a typed program the page reports the catalogue's recorded outcome as the judge's verdict on this run (low/medium)

- **Input:** flexray, Flip on, with the CRC start value edited: `ldw r1, 0xFEDC` becomes
  `ldw r1, 0xFEDD` (`work/flexray_crcinit.s`).
- **Real page:** "Core 1 flipped txd (uo5) for 24 cycles at cycle 2,708. This protocol's judge, decoding
  with sigrok, calls this flip *caught* in the fault matrix."
- **Judge CLI on the same program:**
  `KEYER_FW_DIR=<fw with that file> python3 tools/faults.py flexray` prints
  `flexray n/a flip (2708, 24) … the clean copy does not pass the judge: … frame CRC 0xF0AA92, expected 0x17C861`.
  The control run with unchanged fw prints `caught` (`faults_flexray_crcinit.txt`).
- `playground.py run --source` prints the same unchecked claim ("the fault matrix's outcome for this flip
  (its judge, with sigrok): caught"), so page and playground CLI agree. Both disagree with the judge.
- **Responsible code:** playground.py:294 (`outcome=e["outcome"]`, the catalogue's, whatever `source`
  is); index.html:200-202.

### 4. max72xx runs at a different clock and flips at a different place from the fault matrix it cites (low)

- **Input:** max72xx, Flip on.
- **Page (Pyodide) and `playground.py run max72xx --flip`:** "54000 cycles at 60 MHz … tile 1 flipped din
  (uo6) for 600 cycles at cycle 24962".
- **Fault matrix CLI** (`tools/faults.py max72xx`): `silent flip (5042, 120) ui 120`, at the judge's
  `RTL_CLK_HZ` of 12 MHz. This is also what docs/faults.md section 6.3 records: "5042 + 120".
- The outcome is still `silent` at 60 MHz: `faults.run_one('max72xx', clk_hz=60e6)` gives
  `silent (24962, 600)`. So the verdict holds, but it is not the fault-matrix run the page links to. It
  is also not the nightly RTL run's clock, which the docstring claims.
- **Responsible code:** playground.py:155 `c = mod.rtl_case()` uses the default clock (60 MHz).
  faults.py:134 uses `getattr(mod, "RTL_CLK_HZ", …)`.
- All 25 other flips match section 6.3 exactly, start, width and outcome (`flips_vs_faults.py`). dsi,
  ir_rc5 and ook also have `RTL_CLK_HZ`, but it equals their default.

### 5. A typed program the README's minimum Python (3.9) assembles is rejected by the page (low, version-dependent)

- **Input:** st7735 (or uart) program plus `        .equ ZZ, 1000…0 % 7`, with a 4401-digit literal.
- `/usr/bin/python3` (3.9.6) `playground.py run st7735 --source …` gives ok, exit 0, the same result as
  the unedited program.
- The page, and 3.13 and 3.14, give `assembler: line 45: cannot parse expression '1000…'` (exit 2).
- The cause is the 4300-digit `int_max_str_digits` limit, applied since 3.11 when `ast.parse`
  (keyerasm.py:95) reads decimal literals.
- README "How to try it" says "Python 3.9 or later". This Mac's `python3` is 3.9, so the page and this
  machine's CLI disagree here.

### 6. Links and labels on the page that do not match what runs (low)

- **ISA link:** "the instruction set" (index.html:72) links to `github.com/ahan17x/keyer/blob/fw/docs/isa.md`.
  On GitHub, the `fw` branch (e786171) is a side branch 91 commits behind master. Its isa.md begins
  "# Keyer ISA, version 0.3 (draft, not yet frozen)". Master's, which describes the assembler the page
  runs, begins "ISA version 4 (tile 0) and 3 (tiles 1 and 2)" and documents per-tile differences
  (256-word tiles 1 and 2 and so on) that the fw copy lacks.
- **Fault matrix links:** index.html:137 and 197 also point at `blob/fw/docs/faults.md`. Today that file
  is identical to master's, but it will drift.
- **Python version label:** index.html:95 prints `py.version`, which is Pyodide's version, so the page
  says "Ready (Python 314.0.8 in the browser)". The Python is 3.14.2.

## Compared and found identical

Pyodide 314.0.8 under Deno against the CLI `playground.py run … --json`, on everything except `seconds`
(`compare.py`):

- **All 26 rig entries, flip off and on:** 52 of 52 identical with the 3.13 CLI. The flips also match
  faults.md 6.3 (except max72xx, finding 4). The SPI decoded bytes are equal.
- **uart, catalogue program:**
  - every bit choice (stop, start, 0-7) on "Hello Keyer!"
  - texts "A", 16 characters, "café ÿ\xa0", "tab\there", "\x7f\x80\x1b", flip on and off
  - error cases "€ uro" (not Latin-1), "" and 17 characters, with identical error messages
  - result: 27 of 27 identical with both the 3.9 and 3.13 CLIs.
- **The quickstart:**
  - The page's uart report string equals `quickstart.py` / `quickstart.py flip` stdout, minus the
    Waveform line.
  - received, errors, flip, cycles and runs are equal, and all four waves are equal.
  - A VCD rebuilt from the page's waves with `qs.write_vcd` hashes the same as the CLI's
    (`431696cc…`, `a707425a…`).
- **Typed programs, identical under Pyodide and CLI 3.9/3.14:** uart all-'A', uart silent, flexray
  CRC-edit, st7735 with `- `×300, `(1<<20000)%7`, and `not`×300/1000/1400 (same error).
- **Served files:** the 12 `py/` copies are byte-identical to the repository's. All 27 catalogue sources
  equal `fw/<fw>`. `files.json` is FILES + `fw/uart.s`. These are build outputs, so they are not stale
  at build time.
- **Text and newlines:** no firmware contains `\r`, so the textarea's newline normalisation does not turn
  a catalogue program into a "typed" one. `maxlength=16` counts UTF-16 units, which equals Python's
  `len` for every Latin-1 text.

## What I could not run or did not cover

- The real page ran only in the desktop app's Chromium-based pane. I did not try Safari or Firefox, whose
  JS stack sizes may move the crash threshold in finding 1.
- I ran only one real-page run per finding. The full sweeps ran under Pyodide in Deno, not in the page.
- I did not run `test_quickstart.py` itself, and did not test the page's rendering of waveforms or the
  "Around the flip" view.

Scripts are in `work/`: `pyo.mjs`, `cli_sweep.py`, `compare.py`, `flips_vs_faults.py`,
`typed_run.sh`, `typed_report.py`, `not_one.sh`, `neg_one.sh`, `cli_qs.sh`. Outputs are `out_*.json`,
`cli*_*.json`, `faults_*.txt` and `cli_*/`.
