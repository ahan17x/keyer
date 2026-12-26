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
the pattern itself, with every edge on the clock cycle the program chose.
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
serializer, for a deadline (`WAITD`), or for a count (`DELAY`). A waiting
instruction is tried again at each of the thread's slots until it can
finish. (One corner case: a thread that has just been started can lose
its first slot if the recorder used the memory in that cycle.)

## 3. Keeping time

Counting instructions is enough for a short pattern. For a long one, every
path through the program would have to be the same length. The **deadline
timer** removes that chore.

Each thread has a timer that ticks every so many cycles; for UART, once
per bit. `WAITD 1` means "wait for the next tick". The program does its
work, reaches `WAITD 1` early, and waits. It does not matter whether the
work took 4 slots or 40.

If the work takes too long, `WAITD` is late: it finishes at once, and the
next deadline stays where it was. One edge is late and the ones after it
are back in place. Nothing records this by itself; a program that cares
can read how late it is (`RDT`) before it waits. A tool,
`keyerasm.py --check-timing`, reads a program and reports paths that could
be late.

**A real example.** This is the loop of [fw/uart.s](../fw/uart.s) that
sends a byte, and what it does on the model at 60 MHz and 115,200 baud. A
bit should last 521 cycles.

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
multiple of 521 exactly; it lands on the next slot. The error is never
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

It prints a line for every pin change. The last column is the output pins
in hex, and `uo5` is worth 20:

```
         7: 00 00 20
      1009: 00 00 00
      2011: 00 00 20
      3009: 00 00 00
```

After the first time, which comes before the timer's grid has begun, the
pin goes high every 2,000 cycles exactly. Now put four `nop` lines
before `clr`. The falling edge comes 8 cycles later, because four slots now
run between the tick and the pin. But the period is still exactly 2,000
cycles: the extra work does not add up from one round to the next.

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
  an awkward moment. It costs two cycles. The shortest answer to an input
  edge, `WTR` then `SET`, therefore takes 5 or 6 cycles, 67 to 100 ns.
- **Mailboxes.** Each thread has a 16-byte queue in and a 16-byte queue out,
  shared with the host. A thread that writes to a full queue waits.
- **Serializer.** A small circuit for signals too fast for a program:
  low-speed USB and 10-megabit Ethernet coding, with their checksums. The
  program hands it bytes. On core 0 it can also be an SPI master.
- **Capture and replay.** The capture engine writes down each change on up to
  four pins, with the number of cycles since the last one. Replay plays
  such a list back with the same timing. Both keep their list in program
  memory and use only the slots of a thread that is **not** running. That
  is how they avoid disturbing the thread that is.

## 5. Three cores, one chip

Core 0 is the newest design. Cores 1 and 2 are an earlier version of the
same core with less memory and without core 0's SPI master and
Ethernet-receive features. Area decided it: three of the large one did not
pass layout in the time allowed, so core 0 grew and the other two stayed
the version that was already checked and laid out (D-083, D-085).

Two blocks join the cores to the outside:

**The front end** takes the host's SPI traffic and passes it to the core,
or cores, the host has selected. Writing "run" to all three at once starts
them in the same cycle.

**The crossbar** decides who drives each output pin.

- **OWN**: a pin belongs to one core, or to several. If several share a pin
  it acts like an I2C line: anyone can pull it low, nobody drives it high.
- **PASS**: an input pin is copied to an output pin, two cycles later. The
  core that owns the output can invert the copy for as long as it likes.
- **LOOP**: an output is fed back to the cores as an input, so they can talk
  to each other without a wire.

PASS is what makes the demonstration work. Put Keyer in the middle of a
UART line. Core 0 sends a message. Core 1 waits for the right moment and
inverts the line for one bit. Core 2 receives the damaged copy, and says
so if the damage broke the frame. (If the flipped bit is a data bit, a
plain UART receiver cannot tell: it just gets a wrong letter. That is why
the fault table lists UART as "silent" while the demonstration, which
flips the stop bit, is caught.)

```
  host ==SPI==> front end ==> core 0   core 1   core 2
                                 \        |        /
  input pins ---------------------> crossbar --------> output pins
```

**Why it was built this way.** Each choice is recorded with what was
rejected.

| Choice | Reason | Rejected | Record |
|---|---|---|---|
| 16-bit instructions | memory takes more area than anything else | 32 bits | D-003 |
| Two threads | four would halve the speed of each and make the time step coarser | four | D-019 |
| A deadline timer with a time limit on every wait | the I2C program could hang forever on a stuck bus | the first, simpler timer | D-018 |
| Record and replay as the main feature | it is the half of a logic analyser that the competition's use asks for | more protocols in hardware | D-020 |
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

"Caught" counts real faults, with their row in [BUGS.md](BUGS.md) or in
QA's list (`docs/QA.md` on branch `qa`). A check that caught little is
still worth having if a planted fault makes it fail, so that is listed as
well.

| Check | What it compares | What it caught | Known to fail when it should? | What it cannot see |
|---|---|---|---|---|
| Reading the spec closely, beside the RTL | the words and the Verilog | five RTL bugs: a write one word late (9), queues not cleared by a soft reset (12), registers that read 0 (13), a write to pins that do not exist reaching real ones (15), two registers written whole instead of byte by byte (105) | no | what the reader misses |
| Lockstep | the RTL and the golden model, every cycle | one cycle of delay missing in the **model** (8). A check beside it caught programs over 127 words loading wrongly in the RTL (14) | yes, by the mutation test | a mistake both sides share |
| Fuzzing (QA) | the same two, on random programs and random host traffic: 9.17 billion cycles on the frozen design by 2026-12-24 | one place where the spec and the RTL disagreed (132); on the frozen design, no difference | yes: it found 56 of 60 planted faults, half of them within 597,000 cycles | the same |
| Red teams (QA): a fresh AI session told to break one thing | anything, against the spec | the one real bug found in the finished RTL: a host write racing `START` (136, 154), fixed before the freeze; eight places where the spec was silent or contradicted itself (134, 135, 137 to 139, 146 to 148). Then holes in the project's own checks: the timing proofs (191), the netlist comparison (193), the gate-level runs (196) | not applicable | what nobody thought to try |
| Protocol models | each program and a model of the device at the other end | faults in programs: UART sending zeros (1), a short SPI clock (4), a wrong SWD parity bit (22) and more | partly: each new protocol's test had to fail first on a broken program | a rule the model's author misread |
| Other people's cores | Keyer's UART, SPI, I2C and CAN programs against ten open-source cores, with errors injected | two program bugs: UART did not report a bad stop bit, CAN missed a retransmission | yes, errors are injected | only those four protocols |
| Three at once | three protocol programs on the three cores together, against the same programs alone; 150 groups of three drawn by a public random number | nothing: 84 groups could share the pins and the clock, and all 84 passed with no result changed ([concurrency.md](concurrency.md)) | not tried; each program's own test is the one that fails on broken programs | the 66 groups that could not share a chip |
| sigrok | recorded pins, read by a separate open-source decoder | nothing in Keyer; five mistakes in the check's own set-up (66 to 70) | yes, on altered recordings | timing finer than the decoder needs |
| Timing check of programs | every path to every `WAITD` | a late CAN error flag (93). Asking why one wait it could not bound was safe showed that it was not (78) | yes; QA's fuzzing found two holes in it (162, 163), now closed | 77 waits it cannot bound; those carry a written reason |
| Formal proofs of the blocks | the queues, pins, timers, recorder, serializer and crossbar, for every possible input | a condition the spec had not stated (41) and a replay that could be late without saying so (question Q16) | yes: faults are planted | whether the property says the right thing |
| The timing theorem | one instruction one slot, for every program | nothing in the RTL | yes: 21 planted bugs. The first version let 10 of 18 through and was extended | what values are computed; the crossbar; the last step is an argument on paper |
| Core against older core | a changed core and the one it replaces | two faults the proofs of that time would have missed; both became new properties | yes | a fault that both have |
| Mutation test | not the chip, but the **tests**: 3,478 small faults put into the RTL, one at a time | gaps in the tests, filled until none was left unexplained: 3,340 caught, 3 did not compile, 63 proved harmless, 72 judged harmless with a written reason. Proving one of them harmless failed, and showed a corner where the RTL loses a byte (56); the spec now rules that corner out | this is that question | the 72 rest on judgement |
| Netlist against RTL | the gates and the Verilog | no difference | yes, after a red team built seven wrong designs that passed; the check now refuses them | the memory's insides, timing |
| Gate-level runs | the same tests, on the gates, also with the layout's real delays | no fault in the design; several in the runs themselves | yes, since its own red team | what the tests do not do |
| Layout checks | the drawing against the foundry's rules, the netlist and the clock | trouble with the power grid over the memories (62) and with a wrong cell choice (112), during development; the frozen layout is clean | the power check is tested with a cut rail | how real silicon differs from its models |
| The bench (FPGA) | real pins, real cables | faults in the host tools (82, 83, 87 to 89), none in the RTL | not applicable | an FPGA is not the chip |

**What to take from the table.** Four things found nearly everything
that mattered in the RTL: careful reading, lockstep, random traffic, and a
fresh pair of eyes with permission to break things. The proofs found
almost nothing in the RTL. What they give is the statement that a whole
class of timing fault is absent for every program, which no amount of
testing can give.

## 8. What is still open

- **No chip exists yet.** Everything here is simulation, proof, layout
  analysis, or an FPGA. (The bench runs of a three-core build are
  recorded on branch `fw`, `docs/BENCH.md` 8.9. All three cores of that build
  are core 0's design; the chip's cores 1 and 2 are the older one.)
- **Shared mistakes.** The model, the RTL, the tests and the QA all come from
  sessions of the same AI tool reading the same specification. If it is
  misread the same way twice, lockstep agrees with itself. The guards are
  the things made by others: sigrok, the ten open-source cores, and
  published test vectors.
- **Most protocols are tested against a model** of the other device, not the
  device.
