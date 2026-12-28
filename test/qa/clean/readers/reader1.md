# First-time reader report: Keyer (copy at r1/keyer, no git history)

What I read: README.md, then the docs it links to, one level down: info.md (in full), SETUP.md and EVIDENCE.md (in full), the start of isa.md, PROOFS.md and DAY_ONE.md, and the section headings of SEMANTICS.md, VERIFICATION.md and PROTOCOLS.md. I followed no deeper links. I didn't open any source code. The one exception is the playground page, which a step tells you to open, so I fetched it and the files it loads.

Machine: macOS. `python3` is Apple's 3.9.6. iverilog 13.0 and micropython are already installed in /opt/homebrew/bin, and python3.13 is there too.

## 1. What the chip does (five sentences)

Keyer is a small Tiny Tapeout chip for IHP's 130 nm process, built for a Jane Street competition. It holds three tiny 16-bit processors with two threads each, and their instruction timing is fixed to the clock cycle, so the firmware can produce serial protocols such as UART, SPI, I2C, CAN or JTAG directly on 19 general-purpose pins. A host loads programs over an SPI port and swaps bytes with each thread through small FIFOs. A crossbar decides which core drives which pin, and it can copy an input straight to an output while inverting chosen bits, so the chip can sit between two devices and corrupt traffic on purpose. Each core can also record pin edges with timestamps and play them back, and it has hardware help for low-speed USB, 10BASE-T Ethernet line coding and an SPI master.

## 2. The steps ("How to try it", in order, run from the repository root)

| # | Instruction as written | What I did | What happened | As promised? |
|---|---|---|---|---|
| 1 | `python3 tools/quickstart.py` | Ran it with Python 3.9.6 | Exit 0 in 5.3 s. Key lines: `decoded on the line (uio0):  'Hello Keyer!'` and `OK: the line decodes to the text, and core 2 received it unchanged.` It wrote `keyer_quickstart.vcd` (2,260 bytes, a valid VCD with signals tx / line_flipped / line_clean / flip) | Yes. One core sent a UART line, it was decoded, and a waveform was written. Well under a minute. |
| 2 | `python3 tools/quickstart.py flip` | Ran it | Exit 0 in 10.5 s. `core 1 flipped: the stop bit of byte 6 ('K')`, then an ASCII plot of the clean and flipped copies, then `core 2 received: 'Hello Keyer!'   framing error reported at byte 6` and `CAUGHT: ...`. It wrote `keyer_quickstart_flip.vcd` | Yes, with one note: the flipped bit is the stop bit, so the received text looks unchanged and the "error" is a framing error (see section 3). |
| 3 | "Each writes a `.vcd` waveform into the current directory." | Checked with `ls` | Both files appeared in the repository root | Yes. I didn't open them in a viewer (none was named in the README; the script's own output names GTKWave or Surfer). |
| 4 | `python3 tools/playground.py build` | Ran it | Exit 0. `27 entries -> site/playground/catalogue.json` | Yes. The README doesn't say what to expect here. |
| 5 | `python3 -m http.server -d site` and open `http://localhost:8000/playground/` | Started the server in the background (port 8000 was free). Used curl for `/playground/` and every file the page fetches: `catalogue.json`, `files.json`, `glue.py` and the 12 `py/...` files that `files.json` lists. Sent one HEAD request to the Pyodide CDN script. Then stopped the server. | Every local file returned HTTP 200. The `py/` copies are the same size as the repository's tools. `catalogue.json` is a list of 27 entries. The CDN URL `https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.js` returned HTTP 200. The page text starts with a banner: "Draft: not published." | Partly checked. The page is served and everything it asks for is there. I couldn't run JavaScript, so I couldn't check that Pyodide loads, that a run works, or that the page "gives the command line's output". |
| 6 | `pip install cocotb pytest` | Ran it as written first | `command not found: pip`. This Mac has only `pip3` and `python3 -m pip`, both tied to Apple's Python 3.9, and that is below the README's "Python 3.11 or later" | No, as written. As a workaround I made a venv in r1 with `/opt/homebrew/bin/python3.13 -m venv venv` and installed into it: cocotb 2.1.0, pytest 9.2.0, exit 0 |
| 7 | `python3 -m pytest tools/ -q` | Not run here (long: the README says "about 40 min on a GitHub runner") | — | — |
| 8 | `cd test && make` | Not run here (long). The README gives no time; SETUP gives none for it either | — | — |
| 9 | `python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing` | Ran it, but with the listing path changed to `../run/uart.lst` so nothing was written outside my folder. Then tried an absolute path, then dropped `--check-timing` | With `--check-timing`: exit 0. `uart.s: 4 WAITD checked, 0 faults` and four `ok` lines (for example `line 39 (waitd 1): 1 slot of 260, period 521`). **No listing file was written**, with a relative or an absolute path. Without `--check-timing`: `43 words (8% of 512)` and a 94-line listing was written | **No.** You get the timing check or the listing, never both from this command. The README promises both ("read its listing and its timing check"). |
| 10 | `python3 tools/dayone/run.py` ("needs the `micropython` binary") | Ran it (micropython 1.29.0 was already on the machine) | Exit 0, but it took **173 s**. Its output matches the DAY_ONE / info.md steps: `id 0x4B version 4`, `tiles 3 front end version 2`, selftest passed on all three cores, UART `b'Hello'` and `4B 65 79 65 72`, the I2C decode `START 0x25 W ACK : A5 ACK ...`. The last line is `5 steps, 173 s, PASS` | Yes, although nothing warned me it takes about 3 minutes. |
| 11 | "the `dayone` workflow checks that DAY_ONE.md still matches" | Not applicable (a GitHub workflow, and this copy has no remote) | — | — |

Files my runs created inside the repository: `keyer_quickstart.vcd`, `keyer_quickstart_flip.vcd` and the built `site/playground/` files. Everything else went into `r1/run/` and `r1/venv/`.

## 3. Where I got stuck or was unsure

**Steps that failed or didn't match the README**
- **The listing step drops the listing.** The README says: "Assemble a program and read its listing and its timing check: `python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing`". With `--check-timing` no listing file is written at all, so a reader can't do what the sentence describes. This looks like a bug in the assembler or in the README.
- **`pip install cocotb pytest`** fails on a stock Mac because there is no `pip` command. The README asks for "Python 3.11 or later", but the default `python3` here is 3.9, and the README never says which Python to use or to make a virtual environment. SETUP.md does say how (a `.venv` built from Homebrew python@3.13), but only for macOS.
- **No time given for `python3 tools/dayone/run.py`.** It took 173 s here. The README times the quickstart ("one minute") and the pytest run, but not this one or `cd test && make`.
- **The two total times disagree.** The README says `pytest tools/` takes "about 40 min on a GitHub runner", but SETUP.md says `bash scripts/check_all.sh` is "every check, about two minutes", and the README says check_all runs "every check except mutation testing". Both can't be right.
- **Playground:** the page shows "Draft: not published." The README links no hosted version of it, and I couldn't run its JavaScript.

**Numbers that seem to disagree, or were hard to reconcile**
- **Gate-level test counts.** "In numbers" says "109 of the 111 tests run on the hardened netlist". Results says "35 tests run through the pads alone, 71 skipped, 0 failed, of the 106 that run had". Limitations says "Before the freeze the gate-level job ran 35 of the 106 tests". So is the suite 106 or 111 tests? I only worked out that these were different jobs at different times by reading EVIDENCE.md.
- **"Tiny Tapeout's precheck passes all ten checks"** sits uneasily with Limitations: "The power grid over the SRAM macros needs one waiver of a Tiny Tapeout check."
- **Two meanings of "tile".** The chip is "8x4 Tiny Tapeout tiles", but "The documents call a core a *tile*; that is not Tiny Tapeout's unit of area." So "8x4 tiles" and "three tiles" use the same word for different things, and the theorem's "both tile kinds" comes before that explanation.
- **12 MHz versus 60 MHz.** The quickstart is "clocked at 12 MHz to keep the run short", while "60 MHz is the default clock of every firmware source". I could follow it, but it raised the question of whether the quickstart exercises the real configuration.
- **Two names for the frozen design.** EVIDENCE.md calls it git tag `rtl-freeze`; PROOFS.md says the proofs read "tag `keyer-s5`" with `git show keyer-s5:src/...`. Two names for what seems to be one thing, and this copy has no git history, so `python3 formal/timing/run.py`, which the README offers as the way to check the theorem, may not work from a copy like this. I didn't run it: it isn't in "How to try it" and it needs yosys/z3.
- **"Cores 1 and 2 ... are the core of the chip's first three-core design with one fix."** Hard to parse, and it leaves unclear whether "98 instructions" also holds for the older ISA version 3 on cores 1 and 2.
- **"19 pins for firmware"** versus info.md's pin space of 24 pins ("set and clear the 14 output pins, and read ... any of the 24"). The 19 is 8+5+6, but the other numbers appear without a reconciliation.
- **The flip demo.** "a second core flips one bit as it passes through; a third core receives it and reports the error". The bit flipped is the stop bit, so the output shows `core 2 received: 'Hello Keyer!'`, which is the unchanged text, plus a framing error. At first glance it looks as if nothing was corrupted.
- **Pin names.** The quickstart prints the line as `uio0`, but info.md lists uart.s TX on `uo[2]`. Presumably the quickstart moves it, but the README doesn't say.

**Terms used before they are explained (or never explained in the README)**
- `WAITD`, `STOP` and "slot" appear in "The timing theorem" before any instruction is introduced. "Slot" is explained only in the next section, and `WAITD` only in info.md.
- "the frozen chip", "golden model", "lockstep", "hidden tests", "tier 1 / tier 2" (defined only in Results, after "In numbers" uses them), "precheck", "LVS", "antenna", "PDR", "mutation testing", "cocotb", "sigrok", "IHP CMOS5L", "corners (fast/typical/slow)".
- "a separate QA session" and "a session that writes no firmware". "Session" is never explained in the README. It only makes sense after SETUP.md mentions Claude Code sessions.
- The fuzz claim cites "the QA session's files, on branch `qa`" and "`docs/QA.md` on branch `qa`". That file isn't in this copy, so a reader can't check the 9.17 billion figure.

**Unfinished or inconsistent release**
- Two placeholders are still in the README: "**[First paragraph: Ahan writes this.]**" and "**[How the project was made, including AI use: Ahan writes this.]**". The second is also where the competition table points for "How AI tools were used".
- The badge images use relative paths (`../../workflows/gds/badge.svg`) that only resolve on GitHub. Locally they are broken.
- SETUP.md says the `CLAUDE.md` and handoff files "are process files and are not part of this release". This copy has `CLAUDE.md`, `docs/HANDOFF.md` and `.claude/` at the top, which contradicts it, or else this isn't the cleaned release the README says it is.
- SETUP.md, the README's install guide, is written for the author: it includes `gh auth login`, installing Claude Code, `git clone <your GitHub repo>`, "Create the GitHub repo ... and enable Actions and Pages", and Mac pitfalls from the author's own move of the folder. It covers macOS only.

## 4. What I expected in the README and didn't find

- A plain opening paragraph on what the chip is and why it exists (it is a placeholder).
- The repository URL. It appears only inside DAY_ONE.md (`github.com/ahan17x/keyer`) and the playground page; the playground links use a `blob/fw/` path, which looks like a branch other than master.
- A link to a hosted playground (GitHub Pages?), so a reader doesn't have to build and serve it.
- A sample of the quickstart's output, or a picture of the waveform, so a reader knows what success looks like.
- A block diagram, or a picture of the layout or GDS.
- A one-line pin map. It is in info.md, but the README only gives counts.
- A tiny example of the assembly language.
- Linux/Windows notes, a `requirements.txt`, and where to get `micropython`.
- Run times for `cd test && make` and `tools/dayone/run.py`.
- The author or team, and the tapeout status: which shuttle, and when chips are expected.
- The account of how AI tools were used, which the competition asks for (it is a placeholder).
