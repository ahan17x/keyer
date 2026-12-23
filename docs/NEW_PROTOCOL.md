# Adding a protocol Keyer has never seen

How a new protocol goes from nothing to firmware that passes a hidden
judge. The method is the one the catalogue used for 108 protocols
(`docs/FACTORY.md`, "The method, per protocol"). This page walks it through
one real case, **T58 `eeprom93xx`**: Keyer as a Microwire EEPROM (a 93C66
in x16 organisation) answering READ instructions. It ends with the numbers
of every blind writer so far.

Two people (or agents) do the work, and they never see each other's files:

- The **judge writer** reads the protocol's primary sources and sigrok's
  decoder. It writes the task sheet and the hidden judge. It writes no
  firmware.
- The **writer** gets only the chip's manual, the assembler, the simulator
  and the task sheet. It writes the firmware blind: no judge, no decoder,
  no other protocol's code.

The judge is then run on what the writer hands in.

## 1. The task sheet and the judge

```sh
export FACTORY_WORK=$HOME/keyer-factory        # work folder, outside the repo
F=$FACTORY_WORK
mkdir -p $F/t2-58-eeprom93xx/judge
python3 scripts/factory/brief.py judge 58 eeprom93xx '93xx EEPROM' tier2:microwire > $F/bT58.txt
```

`bT58.txt` is the judge writer's brief, made from the template in
`docs/FACTORY.md` ("Briefs given to the subagents"). The judge writer is
started with the brief's text pasted in, not a path to it (FB-021). For
`eeprom93xx` it produced:

- **`TASK.md`**, the one-page sheet the writer gets (80 lines, the
  limit). It covers:
  - the role: Keyer is the EEPROM, the judge plays the master;
  - the pins: CS ui3, SK ui4 and SI ui5 in, SO uio4 out, with a pull-up;
  - the facts, numbered KT58.1 to KT58.15, each from a fetched source (for
    example "TPD, SK rise to SO valid: at most 250 ns");
  - the host interface: the memory's content is a stream of inbox bytes,
    and the outbox gets each READ's address;
  - what the judge's master does and what SO must do, in cycles at both
    clocks;
  - the rules: `.equ CLK_HZ`, 60 and 50 MHz, `--check-timing` at 0
    faults, at most 256 words.
- **`test_judge_eeprom93xx.py`**, the hidden judge (11 tests). It runs the
  firmware on the golden model through `tools/proto_judge.py`, with a
  Microwire master model on the pins. It decodes the recorded pads with
  sigrok's `microwire` stacked with `eeprom93xx`, compares every address
  and word with what was sent, and checks TPD, TCZ and the output enable,
  which the decoder does not check. It also checks that a copy with one SO
  bit flipped decodes to something else. Its `rtl_case()` is the run the
  RTL, the bench and the fault matrix use.
- **`facts.md`**: the rows for `docs/FACTS_PROTOCOLS.md`, quoting its
  three fetched sources, which are kept in `fetch/`:
  - SKT58.1, ST's M93Cx6 datasheet, the decoder's named reference;
  - SKT58.2, Microchip's 93LC66 datasheet, for the AC table;
  - SKT58.3, National's AN-452, for which SK edge SI is taken on.
- **`report.md`**: the judge writer's reasons for each choice. Two
  examples: why the memory is a stream (the chip has no data RAM for 256
  words), and why TPD comes from the 2.5 to 4.5 V column.

The judge must pass its own self-checks before any firmware exists: its
own waveform passes, a broken copy fails, and a firmware that only halts
fails.

## 2. The blind writer

```sh
bash scripts/factory_sandbox.sh $F/t2-58-eeprom93xx/sandbox $F/t2-58-eeprom93xx/judge/TASK.md
```

The sandbox holds:
- `TASK.md`;
- the chip's manual (`isa.md`, `SERIALIZER.md`, `CAPTURE.md`,
  `SPI_MODE3.md`);
- the assembler and the simulator, in `tools/`;
- an empty `work/`.

The sandbox's copy of the simulator appends a line to `runs.log` each
time a Python process loads it. That count is the "runs" column of
`docs/PROTOCOLS.md`.

The writer is started with the writer brief (`docs/FACTORY.md`). For
`eeprom93xx` the log shows nine runs in under two minutes (05:22:53 to
05:24:36 UTC, 2026-12-18) of the writer's own test, `work/test_eeprom.py`.
The writer wrote that test from TASK.md alone. One of the nine runs was at
40 MHz, a clock the task sheet does not ask for. The hand-in is
`work/eeprom93xx.s`.

## 3. Judging the hand-in

```sh
mkdir -p $F/t2-58-eeprom93xx/handins/1
cp $F/t2-58-eeprom93xx/sandbox/work/eeprom93xx.s $F/t2-58-eeprom93xx/handins/1/
cd $F/t2-58-eeprom93xx/judge
KEYER_FW_DIR=$F/t2-58-eeprom93xx/handins/1 PYTHONPATH=$W/tools $W/.venv/bin/python -m pytest -q -p no:cacheprovider -rA
```

`eeprom93xx` passed 11 of 11 on hand-in 1. A failing hand-in goes back to
the same writer, with only the failing check's name and message. The
writer gets three hand-ins at most.

## 4. Into the repository

On a pass:
- the firmware goes to `fw/eeprom93xx.s`;
- the judge goes to `tools/judges/`;
- the facts are appended to `docs/FACTS_PROTOCOLS.md`;
- `scripts/factory/commit_proto.py` fills the PROTOCOLS.md row, the tally
  and the worklog line.

Then the same firmware runs on the RTL:

```sh
.venv/bin/python -m pytest tools/test_keytiming.py -k eeprom93xx
cd test && KEYER_CATALOGUE=eeprom93xx make SIM_BUILD=sim_build/catalogue \
    COCOTB_RESULTS_FILE=sim_build/catalogue/results_eeprom93xx.xml COCOTB_TEST_MODULES=test_catalogue
```

From then on, every push re-runs the judge (the `protocols` workflow), and
the RTL run is nightly. The protocol also has these:
- a row in the fault matrix, `docs/faults.md`: a bit flipped in-line by
  another tile, predicted before the run. For `eeprom93xx` the row was
  *silent*: 0x7965 read as 0x7964 with no warning, as predicted;
- a place in the concurrency matrix's pool (`docs/concurrency.md`);
- the bench marathon's list, if its pins fit the bench wiring
  (`docs/bench_marathon.md`).

The record for `eeprom93xx` is in two places:
- `docs/PROTOCOLS.md`: pass; 80 words at 60 and 50 MHz; 9 runs; 1 hand-in;
  RTL at 60 MHz.
- `docs/FACTORY_LOG.md`: the worklog line of 2026-12-21.

## 5. What the blind writers needed

From `docs/PROTOCOLS.md`: every protocol row whose status is `pass`, at
the commit that adds this page. The statistics are computed from the table
itself. "Runs" is simulator processes the writer started (median and
range). "Words" is the program size at 60 MHz.

| Set | Passed | Passed on hand-in 1 / 2 / 3 | Runs, median (range) | Words, median (range) |
|---|---|---|---|---|
| Tier 1: the drawn pool | 45 | 43 / 2 / 0 | 4 (1 to 62) | 73 (26 to 254) |
| Brief item 4: USB HID keyboard (512-word tile) | 1 | 1 / 0 / 0 | 14 | 495 |
| Tier 2: sigrok's stacked decoders | 59 | 59 / 0 / 0 | 4 (1 to 27) | 75 (15 to 198) |
| Serializer mode 3 (F-013 4) | 3 | 3 / 0 / 0 | 5 (2 to 5) | 86 (65 to 100) |
| **All** | **108** | **106 / 2 / 0** | **4 (1 to 62); quartiles 3 and 7** | **75.5 (15 to 495)** |

Tier 2's 60th row, `hdcp`, also passed on hand-in 1. It is out of the
entry, because its specification requires a licence to implement it
(F-013), and it is not counted above. No protocol in these sets failed
all three hand-ins. The reasons a protocol could fail are listed in F-004
(`docs/FACTORY_LOG.md`).

## 6. What makes a new protocol a good fit

These follow from the judges, not from any rule in the chip.

- **Rate.** The limit is cycles per bit, not bits per second. A two-slot
  wait loop reacts in about 4 cycles: TASK.md for `eeprom93xx` says so,
  and the judge writer measured up to 8. A protocol needing an answer
  faster than that, or edges closer than a few cycles, wants serializer
  mode 3 (`docs/SPI_MODE3.md`) or does not fit.
- **Memory.** A tile has eight registers and 16-byte FIFOs, and no data
  RAM. Content larger than that comes from the host as a stream, as
  `eeprom93xx`'s memory does.
- **Pins.** There are 19 free pins: 8 uio, 5 ui and 6 uo. A protocol with
  more lines than that, or with an analogue level, does not fit.
- **The judge.** The protocol needs a decoder (sigrok's, or an
  independent model) and primary sources that can be fetched without an
  account or accepting terms. Without both there is nothing honest to
  judge against.
