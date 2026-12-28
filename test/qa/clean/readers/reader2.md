# First-reader report: Keyer (README and the docs it links)

Read: README.md; then, one level down, docs/info.md, docs/EVIDENCE.md, docs/SETUP.md and docs/DAY_ONE.md (in full or nearly), plus the openings and headings of docs/isa.md, docs/SEMANTICS.md, docs/PROTOCOLS.md, docs/PROOFS.md, docs/VERIFICATION.md and docs/SUBMISSION.md. I opened no source code. The only "file I was told to open" was the playground page, which I fetched over HTTP.

## 1. What the chip does

Keyer is a Tiny Tapeout chip on IHP's 130 nm process with three small 16-bit processors (the docs call them "tiles"), each running two hardware threads that take turns on alternate clock cycles at 60 MHz. Because nothing in a core is cached or interrupted, and every instruction except a few explicit waits takes exactly one turn, you can read a program's pin timing straight off its listing, so wire protocols such as UART, SPI, I2C, CAN, JTAG or SWD are written as firmware instead of being built into the hardware. A host computer loads and starts those programs over an SPI port, and it decides which core drives which of the 19 general-purpose pins, so cores can share a bus, talk to each other through internal loopback, or forward a signal from an input to an output while flipping chosen bits to inject faults. Each core can also record a few pins as timestamped edges and play them back, which makes it a small logic analyser or pattern generator, and a hardware serializer handles the bit-level coding and CRCs for low-speed USB and 10BASE-T Ethernet (plus a fast SPI master on core 0). Nothing has been fabricated yet: the claims rest on a cycle-exact Python model written separately from the Verilog, lockstep and gate-level simulation, formal proofs, and an FPGA run of an earlier single-core version.

## 2. The steps

Everything ran from the repository root. `python3` is Apple's `/usr/bin/python3`, version 3.9.6. Icarus Verilog 13.0 and MicroPython 1.29.0 were already on the machine.

| # | README instruction (exactly as written) | What I did | What happened | Did it do what the README said? |
|---|---|---|---|---|
| 1 | `python3 tools/quickstart.py` | Ran it as written. | Exit 0, 5.6 s. It printed `host -> core 0's inbox: 'Hello Keyer!'`, `decoded on the line (uio0): 'Hello Keyer!'`, `core 2 received: 'Hello Keyer!'` and `OK: the line decodes to the text, and core 2 received it unchanged.`, then wrote `keyer_quickstart.vcd`. | Yes. It ran well under a minute on Python 3.9, as promised. |
| 2 | `python3 tools/quickstart.py flip` | Ran it as written. | Exit 0, 13 s. `core 1 flipped: the stop bit of byte 6 ('K')`, an ASCII waveform comparing the clean and flipped copies, `framing error reported at byte 6`, `CAUGHT: core 2's receiver reported the corrupted byte to the host.` It wrote `keyer_quickstart_flip.vcd`. | Yes. |
| 3 | "Each writes a `.vcd` waveform into the current directory." | Listed the files. | `keyer_quickstart.vcd` (2,260 B) and `keyer_quickstart_flip.vcd` (2,274 B) are now in the repository root. | Yes. I had no waveform viewer, so I did not open them. |
| 4 | `python3 tools/playground.py build` | Ran it as written. | Exit 0, 0.9 s, output `27 entries -> site/playground/catalogue.json`. It also wrote `files.json` and copied 12 files into `site/playground/py/`. | Yes. The README does not say what it produces. |
| 5 | `python3 -m http.server -d site` | Started it in the background and checked that the process on port 8000 was mine (its working directory was the repository). | It served on port 8000. | Yes. |
| 6 | open `http://localhost:8000/playground/` | Fetched the page with curl, then every file it loads: `files.json`, `catalogue.json`, `glue.py`, the 12 `py/...` files and `https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.js`. Then I stopped the server. | All returned HTTP 200. The page is byte-for-byte `site/playground/index.html`, and the Pyodide script came back from the CDN (18,726 B). | Partly checked. All the files are there and load. I cannot run JavaScript, so I could not check that Pyodide boots, that "Run" works, or that the page's output matches the command line's. Several links in the page point to `https://github.com/ahan17x/keyer/blob/fw/docs/...` (`isa.md`, `faults.md`). The `blob/fw/` part looks like a wrong branch name; I did not follow those links. |
| 7 | "With the full toolchain … (Python 3.11 or later, Icarus Verilog and cocotb …)" | My `python3` is 3.9.6, below that. I made a venv inside `r2/` from Homebrew's `python3.13`. | — | The README assumes a newer Python than macOS ships and does not say to use a venv. SETUP.md does say it. |
| 8 | `pip install cocotb pytest` | Ran it inside that venv. | Exit 0. cocotb 2.1.0 installed (the version SETUP.md lists as known good). | Yes. |
| 9 | `python3 -m pytest tools/ -q` | Not run here (long). The README says "about 40 min on a GitHub runner". | — | — |
| 10 | `cd test && make` | Not run here (long, by my instructions; the README gives no time). | — | — |
| 11 | `python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing` | Ran it with the listing path changed to my scratch folder (`-l ../uart.lst`), because I may not write to `/tmp`. Everything else was as written. | Exit 0. It printed `uart.s: 4 WAITD checked, 0 faults` and four `ok` lines (for example `line 39 (waitd 1): 1 slot of 260, period 521`). **No listing file was written.** I ran it again with an absolute path and still got no file. Without `--check-timing` the same command writes the listing (5,050 B) and prints `43 words (8% of 512)`. | **No.** The README says "read its listing and its timing check", but with `--check-timing` you get only the timing check. You have to run the command twice to get both. |
| 12 | `python3 tools/dayone/run.py` ("it needs the `micropython` binary") | Ran it. MicroPython was present. | Exit 0 after **204 s**. Steps `boot`, `selftest`, `uart`, `uartcap`, `i2c`, ending `5 steps, 204 s, PASS`. Its first lines (`id 0x4B version 4`, `tiles 3 front end version 2`) match DAY_ONE.md. | Yes, but it took 3.4 minutes and the README gives no time. I did not run `--check-doc`, which the README attributes to the `dayone` workflow. |
| — | docs/DAY_ONE.md (needs a chip on a demo board) | Read it; not runnable. | — | — |

## 3. Where I got stuck or was unsure

**Steps that went differently from what the README promised**

- **`--check-timing` suppresses the listing.** "Assemble a program and read its listing and its timing check: `python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing`". In practice the exit status is 0 and the timing report appears, but no `.lst` file is created, so a reader who then opens `/tmp/uart.lst` finds nothing. The `--help` text does not mention this either.
- **The README never says how long the day-one emulation takes.** "`python3 tools/dayone/run.py` runs the same steps against the chip model" took 204 s here, with no output for long stretches.
- **The README's Python version only covers the quick path.** "Python 3.9 or later" is right for the quickstart. But "Python 3.11 or later" for the full toolchain, followed by a bare `pip install cocotb pytest`, fails on a stock Mac, where `python3` is 3.9.6. The README mentions no venv. Only SETUP.md explains the `.venv` built from Homebrew's python@3.13, and that `test/Makefile` looks for `.venv/bin`. A reader who follows the README literally installs into the wrong Python, or into a venv the Makefile will not find.
- **The documents disagree on how long checks take.**
  - The README: `pytest tools/` takes "about 40 min on a GitHub runner".
  - The README: "`bash scripts/check_all.sh` runs every check except mutation testing".
  - SETUP.md: `bash scripts/check_all.sh  # every check, about two minutes`.
  - VERIFICATION.md: check_all.sh takes "about four hours on a GitHub runner".

  The pytest step alone cannot take 40 minutes inside a check that takes two.
- **The playground links look broken.** They point to `github.com/ahan17x/keyer/blob/fw/docs/...`; `fw` looks like a directory name used as a branch.
- **The README's relative links break outside GitHub.** The four badges (`../../workflows/gds/badge.svg` and so on) and the `gds` workflow link (`../../actions/workflows/gds.yaml`) only resolve on github.com, so they are broken in a local copy.
- **The quickstart and playground write into the repository.** They put `.vcd` files in the root and regenerate files under `site/playground/`, and the README does not say whether those are meant to be committed.

**Placeholders and claims a reader cannot check**

- **The README still has placeholders.** "**[First paragraph: Ahan writes this.]**" sits where the introduction should be. "**[How the project was made, including AI use: Ahan writes this.]**" is under "How it was made", and the competition table points to that section for "How AI tools were used". `<!-- AHAN: ... -->` comments remain in the source. A first reader gets the numbers before being told what the thing is or why it exists.
- **"This repository is a cleaned-up release of a private development repository."** SETUP.md says the process files (a `CLAUDE.md`, a handoff file) "are not part of this release", yet `CLAUDE.md`, `WORKLOG.md` and `PLAN.md` are in the root of this copy. `docs/HANDOFF.md` and `docs/DECISIONS.md` are present too; I saw that by listing, not by reading.
- **The fuzzing claim cannot be checked from this release.** EVIDENCE.md says the 9.17 billion cycles are reproduced by the QA session's files "on branch `qa`", and points to `docs/QA.md on branch qa`. VERIFICATION.md cites `docs/NUMBERS.md (branch qa)`. This release has no git history and no `docs/QA.md`.
- **The freeze tag has two names.** EVIDENCE.md says the frozen chip is "git tag `rtl-freeze`". VERIFICATION.md says "git tag `keyer-s5`". Neither can be checked without history.

**Words used before they are explained**

- **"Tile."** The README uses "tile" in two senses before it explains them:
  - "8x4 Tiny Tapeout tiles" means area.
  - "on both tile kinds" in the timing theorem means a core.

  The clarification ("The documents call a core a *tile*; that is not Tiny Tapeout's unit of area") comes only in the next section. "Both tile kinds" is never defined in the README; from isa.md I took it to mean the 512-word and 256-word cores.
- **The timing theorem paragraph comes before any explanation.** It uses "slot", "thread", "`WAITD`", "deadline", "`STOP`" and "the loss of the first slot after a start" before the README explains any of them. It is one very long sentence. PROOFS.md's "plain words" section is much clearer and could be quoted or linked at that point.
- **Other terms the README uses without explaining them:**
  - "golden model" and "lockstep"
  - "a separate QA session" and "a separate session that writes no firmware" (a session of what? A person? An AI? With the "How it was made" section empty, this is opaque)
  - "hidden tests"
  - "tier 1" and "tier 2"
  - "precheck"
  - "corners"
  - "LVS"
  - "wired-AND bus"
  - "the frozen chip" and "the freeze"
  - "the template"
- **Tool output uses pin names the README never introduces.** "uio0", "uio2" and "inbox" appear in the quickstart's output. The README never names the `ui`, `uo` and `uio` pins; info.md does.
- **"Cores 1 and 2 … are the core of the chip's first three-core design with one fix."** This is hard to parse. It seems to mean: cores 1 and 2 are a copy of an earlier core design, with one bug fixed.

**Numbers that seem to disagree**

- **Test counts.**
  - "111 cocotb tests" and "109 of the 111 tests run on the hardened netlist".
  - The same README's Results: "35 tests run through the pads alone, 71 skipped, 0 failed, of the 106 that run had".
  - Limitations: "Before the freeze the gate-level job ran 35 of the 106 tests".

  The README never says why it is 106 in one place and 111 in another. EVIDENCE.md also says that on the chip's own build "110 and 1" pass and skip, so "111 cocotb tests run the RTL in lockstep … on all three cores" slightly overstates it.
- **Waits versus blocking instructions.** The README speaks of "a short list of waits"; isa.md says there are "24 **blocking** instructions" plus `DELAY`. That is fine, but the README could give the number.
- **"98 instructions" is stated for every core.** Cores 1 and 2 run instruction set version 3 and core 0 runs version 4, and the README does not say whether the count of 98 applies to both.
- **Repetition.** The setup and hold slack figures, the 75.9 % utilisation and the 105 protocols each appear two or three times (In numbers, Keyer in one minute, Results). That is not a contradiction, but it is long, and it makes you check whether the copies agree. They do.
- **The ten-protocol "before this catalogue" group is not counted.** PROTOCOLS.md lists UART, SPI, I2C, CAN, JTAG, SWD and others "not counted in" the 105. So the headline "105 protocols" excludes the best-known ones, which a reader would not guess from the README.

**Small inconsistencies**

- **mpremote install commands differ.** DAY_ONE.md says `pip install --user mpremote`; info.md says `pip install mpremote`.
- **The I2C fault example is easy to misread.** "holding SDA low through an address bit gives a NACK for addresses from 0x40 up" only makes sense after info.md explains that it is the *first* address bit.

## 4. What I expected in the README and did not find

- **An opening paragraph** saying what Keyer is and why it exists. It is a placeholder.
- **How to get the code.** No `git clone` URL; DAY_ONE.md has one.
- **A block diagram or pinout picture,** or even a short pin table. The pin map is only in info.md.
- **A tiny example of Keyer assembly** (five lines of `fw/uart.s`) to show what "timing read off the listing" looks like.
- **How long `cd test && make` and the day-one emulation take,** and whether a venv is needed.
- **How to view the `.vcd` files.** The tool output names GTKWave and Surfer; the README does not.
- **What the playground page actually does** once loaded, and that you can edit the program there.
- **Where the chip stands in the submission process** (submitted? on the shuttle?), and a link to the Tiny Tapeout project page or a render of the GDS.
- **A glossary,** or at least links on first use, for the terms listed above.
- **The "How it was made" / AI-use account.** The README's own table promises it. A finished version is in docs/SUBMISSION.md section 5 (Claude Code sessions wrote all code and documents; the golden model and the RTL were written by separate subagents that could not read each other's side). The README should carry or link that text instead of a placeholder.
