# How Keyer works, in plain words

Written for Ahan, and for anyone who wants to understand the chip before
reading its specification. It starts with one instruction and ends with
the whole chip, then lists every check and what each one caught. The
exact rules are in [SEMANTICS.md](SEMANTICS.md) and the instruction list
is in [isa.md](isa.md). If this page and SEMANTICS disagree, SEMANTICS is
right.

AI tools (Claude) wrote this page, as they wrote the project's code and its
other documents. Section 5 of [SUBMISSION.md](SUBMISSION.md) says who did what.

## The idea in one paragraph

A wire protocol is a pattern of highs and lows with strict timing. A chip
normally has a fixed circuit for each one: a UART block, an SPI block.
Keyer has none of those for most protocols. It has three small processors
whose instructions take a fixed, known time, so a short program can make
the pattern itself and you can say in advance on which clock cycle every
edge falls.
To speak another protocol, load another program. An ordinary processor
can do this too, but interrupts, caches and other work make its timing
wander. Keyer has nothing of the kind.

**Words used here**

| Word | Meaning |
|---|---|
| clock cycle | One tick of the chip's clock. At 60 MHz it lasts 16.7 ns. |
| core, tile | One of the three processors with its memory and pins logic. The other documents often say "tile". It has nothing to do with the "8x4 tiles" of chip area. |
| thread | One of the two programs a core runs side by side. |
| slot | A clock cycle that belongs to one thread. |
| host | Whatever loads programs and exchanges data with the chip over SPI, for example the microcontroller on the demo board. |
| RTL | The Verilog source that describes the chip. |
| the model | A Python program that behaves like the chip, cycle by cycle (`tools/keyersim.py`). Also called the golden model. |
| QA | A separate AI session whose one job is to find faults. |
| netlist | The gates that the tools made from the RTL. The chip is built from this. |

## 1. One instruction

A core repeats one simple step, once every clock cycle:

1. **Fetch.** During one cycle, the program memory looks up the next
   instruction word.
2. **Execute.** During the next cycle, the core reads that word, reads the
   registers, does the work, and works out where the program goes next.
3. **Write.** At the clock edge that ends that cycle, everything changes at
   once: registers, flags, pins, and the program counter.

So a `SET` executed in cycle 540 shows on its pin in cycle 541. Always.

## 2. Two threads, taking turns

A core runs two threads. Thread 0 has the even cycles and thread 1 has the
odd ones. A cycle that belongs to a thread is that thread's **slot**.

```
cycle      0    1    2    3    4    5    6    7
thread 0   run       run       run       run
thread 1        run       run       run       run
```

This buys two things:

- **The fetch is hidden.** While one thread executes, the memory fetches
  for the other. Neither ever waits for its next instruction, and a jump
  costs the same as any other instruction.
- **The threads cannot disturb each other's timing.** A thread's slots are
  its own whatever the other does. One can send while the other receives.

The price: a thread acts every second cycle, so the finest step it can
place an edge on is two cycles, 33 ns.

**The rule to remember: one instruction, one slot.** The exceptions are
the instructions whose job is to wait: for a pin, for a byte, for the
serializer (section 4), for a deadline (`WAITD`), or for a count (`DELAY`).
A waiting instruction is tried again at each of the thread's slots until it
can finish. `ldw` in the examples below is no exception: it is a
shorthand that the assembler turns into two instructions.

A program need not wait for ever. Each wait for a pin or a byte has a form
with a **time limit**: it gives up when the thread's deadline is reached and
says so in the carry flag (a one-bit note an instruction leaves for the
next one). That is how the I2C program survives a stuck bus. It is up to the
program to use that form.

## 3. Keeping time

Counting instructions is enough for a short pattern. For a long one, every
path through the program would have to be the same length. The **deadline
timer** removes that chore.

Each thread has a timer that ticks every so many cycles; for UART, once
per bit. The thread also has a **deadline**, which is one of those ticks.
`WAITD 1` means "move my deadline one tick on, and wait for it"; `WAITD 2`
moves it two. The program does its work, reaches `WAITD 1` early, and
waits. It does not matter whether the work took 4 slots or 40.

If the work takes too long, the deadline has already passed: `WAITD`
finishes at once, and the deadline after it is still where it always was.
One edge is late and the ones after it are back in place. Nothing records this by itself; a program that cares
can read how late it is (`RDT`) before it waits. A tool,
`keyerasm.py --check-timing`, reads a program and reports paths that could
be late.

**A real example.** This is the loop of [fw/uart.s](../fw/uart.s) that
sends a byte, and what it does on the model at 60 MHz and 115,200 bits a
second. A bit should last 521 cycles. The code before the loop has put ten
bits in line: the start bit, which is always 0, the eight data bits, and
the stop bit, which is always 1.

```
tx_bit:
        wrc   TX          ; put the bit held in the carry flag on the pin
        rcr   r0          ; move the next bit into the carry flag
        waitd 1           ; wait for the timer's next tick
        djnz  r2, tx_bit  ; count down, go round again
```

| Cycle | Instruction | What happens |
|---|---|---|
| 540 | `wrc TX` | the start bit (0) is on the pin from cycle 541 |
| 542 | `rcr r0` | the next bit is ready |
| 544 to 1058 | `waitd 1` | tried 258 times; the tick comes |
| 1060 | `djnz r2, tx_bit` | loop again |
| 1062 | `wrc TX` | the first data bit (1) is on the pin from cycle 1063 |
| 1064 | `rcr r0` | and so on |

The start bit lasted from 541 to 1063: 522 cycles. The next bit lasts 520,
then 522 again. The thread owns only even cycles, so it cannot hit an odd
multiple of 521 exactly; it lands on the next slot. Against the timer's grid the error is never
more than one cycle and does not add up.

**Try it.** Put this in a file called `first.s`:

```
        ldw   r1, 1000
        sett  r1            ; the timer ticks every 1000 cycles
loop:   set   uo5
        waitd 1
        clr   uo5
        waitd 1
        bra   loop
```

Then, with nothing but Python:

```sh
python3 tools/keyersim.py first.s --cycles 5200
```

It prints a line for every pin change: the cycle, then three groups of
eight pins in hex. The last group is the output pins, where `uo5` is worth
20:

```
         7: 00 00 20
      1009: 00 00 00
      2011: 00 00 20
      3009: 00 00 00
      4011: 00 00 20
      5009: 00 00 00
```

Why 7? The thread's first slot is cycle 0. `ldw` is two instructions (0 and
2), `sett` runs in 4 and `set` in 6, so the pin changes at 7. That first
`set` has no `waitd` before it, so it is not on the grid. All later ones
are: the pin rises at 2011, 4011 and every 2,000 cycles after that, and
falls at 1009, 3009, 5009. Now put four `nop` lines before `clr`. The
falling edge comes 8 cycles later, because four more slots run between the
tick and the pin. But the period is still exactly 2,000 cycles: the extra
work does not add up from one round to the next.

## 4. The rest of a core

- **Registers.** Each thread has eight 16-bit registers of its own, and its
  own program counter, flags and timer.
- **Program memory.** Core 0 has 512 words, cores 1 and 2 have 256. The two
  threads share it.
- **Between the threads.** They share no register and there is no data
  memory. One can start and stop the other and see whether it runs. For
  anything more they use output pins that the program has to spare: what one
  thread writes, the other reads back at once. `fw/can.s` uses five.
- **Pins.** Eight pins work both ways, eight are inputs, and six are outputs
  that programs may use. Signals from outside pass through two flip-flops
  before the core sees them, which guards against an edge that arrives at
  an awkward moment. It costs two cycles. The shortest answer to an input edge,
  `WTR` (wait for a rising edge) then `SET`, comes 5 or 6 cycles after the
  cycle in which the edge arrived. The edge itself can fall anywhere in
  that cycle, so from edge to edge it is 4 to 6 cycles, 67 to 100 ns
  ([LATENCY.md](LATENCY.md)). If two writes reach one pin, the later wins.
- **Mailboxes.** Each thread has a 16-byte queue in and a 16-byte queue out,
  shared with the host. A thread that writes to a full queue waits.
- **Serializer.** A small circuit for signals too fast for a program:
  low-speed USB and 10-megabit Ethernet coding, with their checksums. The
  program hands it bytes. On core 0 it can also be an SPI master.
- **Capture and replay.** The capture engine, the chip's recorder, writes down each change on up to
  four pins, with the number of cycles since the last one. Replay plays
  such a list back with the same timing. Both keep their list in program
  memory and use only the slots of a thread that is **not** running. That
  is how they avoid disturbing the thread that is. With both threads
  running there is no free slot: the recorder stops after two entries and
  sets a flag that says so. (One small trace of it: a thread that is started
  while the recorder is using the memory can lose its very first slot.)

## 5. Three cores, one chip

Core 0 is the newest design. Cores 1 and 2 are an earlier version of the
same core with less memory and without core 0's SPI master and
Ethernet-receive features. Three of the large one did not get
through layout in the time there was, so core 0 grew and the other two
stayed the version that was already checked and laid out. (D-083 and
D-085; such numbers are entries in [DECISIONS.md](DECISIONS.md).)

Two blocks join the cores to the outside:

**The front end** takes the host's SPI traffic and passes it to the core,
or cores, the host has selected. To run a program the host picks a core,
stops it, writes the words into its memory, sets where each thread starts,
and sets the run bits; after that it only fills and empties the mailboxes.
`tools/keyerhost.py` does all of this. Writing "run" to all three at once starts
them in the same cycle.

**The crossbar** decides who drives each output pin.

- **OWN**: a pin belongs to one core, or to several. If several share a pin
  it acts like an I2C line: anyone can pull it low, nobody drives it high.
- **PASS**: an input pin is copied to an output pin, two cycles later. The
  core that owns the output can invert the copy for as long as it likes.
- **LOOP**: an output is fed back to the cores as an input, so they can talk
  to each other without a wire.

PASS is what makes the demonstration work. Core 0 sends a message on
output `uo2`. **A wire brings it back in** on input `ui7`; that wire is the
"line" under test, and in real use it would come from someone else's
device. The crossbar copies `ui7` to a pin that core 1 owns. Core 1 waits for
the right moment and inverts the copy for one bit. Core 2 listens to the
copy and reports what it got.

```
              +--------------------- crossbar ---------------------+
  core 0 ---> uo2 ---wire---> ui7 --> PASS --> (invert) --> uio0 ---> core 2
                                                  ^
                                               core 1
```

Core 2 can say so only if the damage broke the frame, as it does when the
stop bit is flipped. If a data bit is flipped, a plain UART receiver cannot
tell: it gets a wrong letter. The project flipped one bit in each of its
protocols and wrote down which receivers noticed
([faults.md](faults.md)). That table lists UART as "silent", because there
the flipped bit is a data bit; the demonstration flips the stop bit.

**Why it was built this way.** Each choice is recorded with what was
rejected.

| Choice | Reason | Rejected | Record |
|---|---|---|---|
| 16-bit instructions | memory takes more area than anything else | 32 bits | D-003 |
| Two threads | four would halve the speed of each and make the time step coarser | four | D-019 |
| A deadline timer, and waits with a time limit | the I2C program could hang forever on a stuck bus | the first, simpler timer | D-018 |
| Record and replay as the main feature | a protocol emulator should also be able to watch a line and repeat it | more protocols in hardware | D-020 |
| One serializer for both threads of a core | a second one would slow the path that was already tightest | one for each thread | D-036 |
| Two kinds of core | three of the large one did not pass layout in time | three large cores | D-083, D-085 |

## 6. From the specification to the chip

1. **SEMANTICS** says in words what every cycle must do.
2. **The golden model** (`tools/keyersim.py`, Python) and **the RTL**
   (`src/`, Verilog) are both written from it, by AI sessions that were
   not allowed to read each other's code.
3. Tools turn the RTL into a **netlist**, and the netlist into a
   **layout**, on GitHub's machines.
4. The layout is frozen at tag `keyer-s5`. It goes to Tiny Tapeout for
   manufacture.

Most checks compare two neighbours in that list. No single one covers the
way from the words to the silicon.

## 7. Every check, and what it caught

**In short.** [BUGS.md](BUGS.md) has 183 rows. Most are faults in tests,
tools, programs, the model or the specification. Ten are faults in the
chip's own Verilog:

| Found by | How many | Rows |
|---|---|---|
| Reading the specification again beside the Verilog | 5 | 9, 12, 13, 15, 105 |
| Tests on the Verilog | 2 (one of them visible in one simulator only) | 14, 104 |
| A count of the flip-flops (four had no reset; no effect at the pins) | 1 | 107 |
| A proof, run to judge one planted fault | 1 | 56 |
| A red team | 1, the last | 154 |

All ten were fixed before the freeze. So reading found the most, and found
it early. The large automatic checks found few faults in the Verilog. Their
work is to show that nothing broke afterwards, and that the few faults they
would miss are known. The proofs add what no amount of testing can: a
statement about every program at once.

**What each check is, and its best catch.** "Cannot see" is the column a judge
will ask about.

| Check | What it does | What it caught | Cannot see |
|---|---|---|---|
| Reading | the words beside the Verilog | the five above | what the reader misses |
| Lockstep | runs the Verilog and the model side by side and compares them every cycle | a missing cycle of delay in the **model** | a mistake both share |
| Fuzzing | lockstep on random programs and random host traffic, 9.17 billion cycles on the frozen design by 2026-12-24 | one place where the specification and the Verilog disagreed (the specification was changed); on the frozen design, no difference | a mistake both share |
| Red teams | a fresh AI session is told to break one thing | the last bug in the Verilog: a program could start at the wrong place if the host wrote its start address in the very cycle it was started. Also eight places where the specification was silent or contradicted itself, and holes in three of the project's own checks | what nobody thought to try |
| Protocol tests | a program against a model of the device at the other end | faults in programs, such as a UART that sent zeros | a rule the model's author misread |
| Other people's cores | the UART, SPI, I2C and CAN programs against ten open-source cores, with errors injected | two faults in programs: UART did not report a bad stop bit; CAN missed a repeat | other protocols |
| Three at once | three programs on the three cores, against the same programs alone; 150 random groups | nothing: 84 groups could share the pins and the clock, and all 84 passed ([concurrency.md](concurrency.md)) | the 66 groups that could not share a chip |
| sigrok | recorded pins read by an open-source decoder written by others | nothing in Keyer; five mistakes in the check's own set-up | timing finer than the decoder needs |
| Timing check of programs | every path to every `WAITD` | a late CAN error flag, and one wait that was believed safe and was not | 77 waits it cannot bound; each has a written reason |
| Proofs of the blocks | a solver tries every possible input to one block and shows that a stated rule always holds | a condition that the specification had left out | whether the rule says the right thing |
| The timing proof | the same, for the rule "one instruction, one slot", for every program | nothing in the Verilog | the values computed, and the crossbar. Each part is proved by machine; that the parts add up to the whole is an argument a person must read ([PROOFS.md](PROOFS.md)) |
| Old core against new | a changed core and the one it replaces | two faults that the proofs of that time would have missed | a fault both have |
| Mutation test | puts 3,478 small faults into the Verilog, one at a time, and asks whether the **tests** notice | gaps in the tests, since filled, and row 56: a byte lost when the host ends a transfer one cycle too early | whether the 72 faults judged harmless by argument really are |
| Netlist against Verilog | a proof that the gates do what the Verilog says | no difference | the insides of the memories; timing |
| Gate-level runs | the same tests on the gates, some with the layout's real delays | nothing in the design; several faults in the runs themselves | what the tests do not do |
| Layout checks | the drawing against the factory's rules, the netlist and the clock | trouble with the power grid over the memories and one wrong choice of cell, both during development | how real silicon differs from its models |
| The bench | an FPGA, real pins, real cables | faults in the host tools, none in the Verilog | an FPGA is not the chip |

**Has the check itself been tested?** A check that has never failed proves
little, so most were given faults on purpose.

| Check | Planted faults |
|---|---|
| Lockstep and the other tests | the mutation test: of 3,478 faults, 3,340 caught, 3 did not compile, 63 proved harmless, 72 judged harmless with a written reason, none left over |
| Fuzzing | 56 of 60 caught. Of the other four, two are caught since the random programs were widened, and two make no difference at the pins |
| The timing proof | all 21 caught. A red team had found that an earlier version let 10 of its 18 through; the rules those needed were added |
| Netlist against Verilog | seven wrong designs by a red team passed an earlier version. All seven are refused now |
| Gate-level runs | faults in the gates and in the delays, caught, after a red team showed runs that would have stayed green |
| Proofs of the blocks, old core against new, sigrok, the power check | yes, each with its own planted faults |
| Other people's cores | it found two real faults, which shows that it can |
| Three at once | not on its own; each program's own test had to fail on a broken program first |
| Timing check of programs | QA found two programs it wrongly passed; both are refused now |
| Reading, red teams, the bench | not possible |

## 8. What is still open

- **No chip exists yet.** Everything here is simulation, proof, layout
  analysis, or an FPGA.
- **What has run on a board.** On 2026-12-14 and 12-15, the single-core chip of
  that week: a display, LEDs, a buzzer and a whole song. On 2026-12-25,
  recorded on branch `fw` (`docs/BENCH.md` 8.9) and not yet on the public
  pages: a three-core build with faults injected into LIN and MIDI lines,
  three devices driven at once, and a sweep of 60 protocols, of which 59
  passed in the last run. In that build all three cores are core 0's
  design; the chip's cores 1 and 2 are the older one.
- **Shared mistakes.** The model, the RTL, the tests and the QA all come from
  sessions of the same AI tool reading the same specification. If it is
  misread the same way twice, lockstep agrees with itself. The guards are
  the things made by others: sigrok, the ten open-source cores, and
  published test vectors.
- **Most protocols are tested against a model** of the other device, not the
  device.

## 9. Numbers and answers to have ready

**The protocols people ask about first** ([info.md](info.md) has all programs;
[PROTOCOLS.md](PROTOCOLS.md) has the other 105):

| Protocol | Rate at 60 MHz | Tried against other people's cores |
|---|---|---|
| UART | 115,200 bits a second; any rate down to 12 cycles a bit | yes, two |
| SPI, by program | 2 MHz, up to 3 | yes, three. With one of them the master cannot read; the fault is traced to that core |
| SPI master, by core 0's serializer | up to 15 MHz | yes, one of those |
| I2C | 100 kHz; faster runs exist but no test checks the 400 kHz rules | yes, four |
| CAN | 250 kbit/s, short identifiers only. **Not for a live vehicle bus**: it breaks frames with long identifiers | yes, one |
| JTAG, SWD | 500 kHz, 1 MHz | no |
| USB low speed, as a device | 1.5 Mbit/s | no, only a model |
| 10-megabit Ethernet coding | 10 Mbit/s | no, only a model |

**Size and margin** ([EVIDENCE.md](EVIDENCE.md)): 8x4 Tiny Tapeout tiles, 76 %
full. At 60 MHz the slowest path has 2.079 ns to spare out of 16.7 in the
slow case. The smallest hold margin is 0.053 ns, in the fast case.

**"You found that the chip can lose a byte. Did you change the rules instead
of the chip?"** Both. If the host ended a transfer exactly one cycle after
the last clock edge, the last program word lost half its bits. The
specification had not forbidden that; it does now, and the Verilog was
changed as well, so the word is written whole (D-047).

**"Why three cores?"** One can talk, one can interfere, one can listen, and
none slows another.

**"What is new here, next to the programmable pins of a microcontroller?"** No
page answers this yet. What Keyer has to point to: the crossbar that flips a
chosen bit in passing, record and replay in the same chip, and instruction
timing that is proved. Look up the other chips' facts before comparing.

**"What did you do, and how do you know it is right?"** Only you can answer
that. DECISIONS.md is the raw material: two threads (D-019), no board, then a
board after all (D-035, D-057), area decides what goes in (D-083), and the
last bug fixed in the chip instead of the rules (D-100).
