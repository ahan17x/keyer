# How Keyer works, in plain words

Written for Ahan, and for anyone who wants to understand the chip before
reading its specification. It starts with one instruction and ends with
the whole chip, then lists every check and what each one caught. The
exact rules are in [SEMANTICS.md](SEMANTICS.md) and the instruction list
is in [isa.md](isa.md). If this page and SEMANTICS disagree, SEMANTICS is
right. **Short of time before a call?** Read section 10; its first part is one
page.

AI tools (Claude) wrote this page, as they wrote the project's code and its
other documents. Section 5 of [SUBMISSION.md](SUBMISSION.md) says who did what.

## The idea in one paragraph

A wire protocol is an agreed pattern of highs and lows with strict timing, by
which two chips talk. UART, SPI and I2C are the common ones for sensors,
displays and debug ports; CAN is the one in cars. A chip
normally has a fixed circuit for each one: a UART block, an SPI block.
Keyer has none of those, except one small helper
circuit in each core for a few fast ones. It has three small processors
whose instructions take a fixed, known time, so a short program can make
the pattern itself and you can say in advance on which clock cycle an edge falls, counted from the
start of the program. When it answers an edge from outside, the delay is known to
within a few cycles.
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
| pin names | `ui0` to `ui7` are inputs, `uo0` to `uo7` outputs, `uio0` to `uio7` work both ways. |
| frame | One unit of a protocol, with its start and end marks. For UART: one byte, with a start bit (0) before it and a stop bit (1) after it. |
| host | Whatever loads programs and exchanges data with the chip over SPI, for example the microcontroller on the demo board. |
| RTL, Verilog | The source code that describes the chip's circuit, and the language it is written in. |
| Tiny Tapeout | The service that puts many small designs on one chip and has it made. |
| the model | A Python program that behaves like the chip, cycle by cycle (`tools/keyersim.py`). Also called the golden model. |
| QA | A separate AI session whose one job is to find faults. |
| FPGA | A chip whose circuit can be loaded. It lets the design run on real pins before the real chip exists. |
| netlist | The gates that the tools made from the RTL. The chip is built from this. |

## 1. One instruction

Every instruction goes through three steps:

1. **Fetch.** During one cycle, the program memory looks up the next
   instruction word.
2. **Execute.** During the next cycle, the core reads the registers, does
   the work, and works out where the program goes next.
3. **Write.** At the clock edge that ends that cycle, everything changes at
   once: registers, flags, pins, and the program counter.

So a `SET` (make a pin high) that executes in cycle 540 shows on its pin in
cycle 541. Always. The fetch of one
instruction overlaps the execution of another; section 2 shows whose.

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
- **The threads do not take time from each other.** A running thread's
  slots are its own whatever the other does. One can send while the other
  receives. (A slot can be lost only at the
  moment a thread is started; see the recorder in section 4. A thread can
  also stop the other on purpose, and the two share one serializer.)

The price: a thread acts every second cycle, so the finest step it can
place an edge on is two cycles, 33 ns.

**The rule to remember: one instruction, one slot.** The exceptions are
the instructions whose job is to wait: for a pin, for a byte, for the
serializer (section 4), for a deadline (`WAITD`), or for a count (`DELAY`).
A waiting instruction is tried again at each of the thread's slots until it
can finish. `ldw` in the examples below is no exception: it is a
shorthand that the assembler turns into two instructions.

A program need not wait for ever. Each wait for a pin or a byte, and most
waits for the serializer, have a form with a **time limit**: it gives up when the thread's deadline is reached and
sets the carry flag (a one-bit note an instruction leaves for the next
one), which the program must then test. This is how the I2C program
survives a stuck bus:

```
        setd  I2C_TMO_TICKS   ; deadline = now + that many timer ticks
        wt1t  SCL             ; wait until SCL is 1, or until the deadline
        bcs   i2c_timeout     ; carry set: time is up, go and deal with it
```

It is up to the program to use that form. Section 3 explains the timer and the
deadline.

## 3. Keeping time

Counting instructions is enough for a short pattern. For a long one, every
path through the program would have to be the same length. The **deadline
timer** removes that chore.

Each thread has a timer that ticks every so many cycles; for UART, once
per bit. `SETT` starts it, and the first tick comes one full period later. The thread also has a **deadline**, which is one of those ticks.
Right after `SETT` the
deadline counts as reached. `WAITD 1` means "move my deadline one tick on, and
wait for it"; `WAITD 2` moves it two. (`SETD`, from section 2, does the same
move counted from now, without waiting.)

**The rule exactly:** `WAITD` finishes in the thread's first slot *after* the cycle
in which the tick comes. The program does its work, reaches `WAITD 1` early, and
waits. It does not matter whether the work took 4 slots or 40.

If the work takes too long, the deadline has already passed: `WAITD`
finishes at once, and the deadline after it is still where it always was.
That edge is late and the gap after it is shorter; the
program is back on time as soon as it has caught up. Nothing records this by itself; a program that cares
can read how late it is (`RDT`) before it waits. A tool,
`keyerasm.py --check-timing`, reads a program and reports paths that could
be late.

**A real example.** This is the loop of [fw/uart.s](../fw/uart.s) that
sends a byte, and what it does on the model at 60 MHz and 115,200 bits a
second. A bit should last 521 cycles. The code before the loop has put ten
bits in line: the start bit, which is always 0, the eight data bits, and
the stop bit, which is always 1. The byte here is the letter K, 0x4B, whose
lowest bit is 1 and goes first.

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
multiple of 521 exactly; it lands on the next slot. Against the timer's ticks the error is never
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
eight pins in hex: the levels on the `uio` pins, which of them are
driven, and the levels on the `uo` pins. Our pin, `uo5`, shows as 20 in the last
group:

```
         7: 00 00 20
      1009: 00 00 00
      2011: 00 00 20
      3009: 00 00 00
      4011: 00 00 20
      5009: 00 00 00
```

The thread's slots are the even cycles, and a pin changes one cycle after the
slot that writes it:

| Slot | What runs | Pin |
|---|---|---|
| 0, 2 | `ldw`, which is two instructions | |
| 4 | `sett`: the timer starts, and the first tick is due 1,000 cycles later, at the end of cycle 1004 | |
| 6 | `set` | rises at 7 |
| 1006 | `waitd` finishes: the first slot after the tick | |
| 1008 | `clr` | falls at 1009 |
| 2006 | `waitd` finishes | |
| 2008 | `bra`, back to the top | |
| 2010 | `set` | rises at 2011 |

From then on the pin rises every 2,000 cycles exactly. It is high for 998 and
low for 1,002, because `bra` takes a slot between the tick and `set`.

**Try this:** put four `nop` lines before `clr`. The falling edge comes 8 cycles
later, because four more slots run between the tick and the pin. The period is
still exactly 2,000: the extra work does not add up from one round to the next.

## 4. The rest of a core

- **Registers.** Each thread has eight 16-bit registers of its own, and its
  own program counter, flags and timer.
- **Program memory.** Core 0 has 512 words, cores 1 and 2 have 256. The two
  threads share it.
- **Between the threads.** They share no register and there is no data
  memory. One can start and stop the other and see whether it runs. For
  anything more they use output pins that the program has to spare: what one
  thread writes, the other reads back at once. `fw/can.s` uses five.
- **Pins.** Programs have eight pins that work both ways, five inputs and six
  outputs. The other pins belong to the host. Signals from outside pass through two flip-flops
  before the core sees them, which guards against an edge that arrives at
  an awkward moment. It costs two cycles. The shortest
  answer to an input edge, `WTR` (wait for a rising edge) then `SET`,
  takes 67 to 100 ns from edge to edge, 4 to 6 cycles. It varies because
  the edge can come at any moment, and the thread acts only in its slots
  ([LATENCY.md](LATENCY.md)). If two writes reach one pin, the later wins.
- **Mailboxes.** Each thread has a 16-byte queue in and a 16-byte queue out,
  shared with the host. A thread that writes to a full queue waits, and
  so does one that reads from an empty queue.
- **Serializer.** A small circuit for signals that need too much work on every bit for a
  program: low-speed USB and 10-megabit Ethernet coding, with their
  checksums. The program hands it bytes. A core has one, and the thread
  that set it up last owns it. Only core 0's can also receive Ethernet or be
  an SPI master.
- **Capture.** The chip's recorder writes down each change on up to four pins,
  with the number of cycles since the last one. The list is kept in program
  memory, one word an entry, in whatever room the program leaves. When it is
  full, recording ends.
- **Whose slots it uses.** A stopped thread's, so the thread that runs is never
  slowed. If both threads run there are no free slots: the recorder has room for
  two entries of its own, then stops and sets a flag that says so. (This is the
  exception promised in section 2: a thread that is started while the recorder
  is using its slot begins one slot late.)
- **Replay** plays such a list back with the same timing. It fetches two words ahead
  in free slots, and its own counter writes the pins, not a thread. So it can place
  an edge on any cycle, where a program has only every second one.

## 5. Three cores, one chip

Core 0 is the newest design. Cores 1 and 2 are an earlier version of the
same core with less memory and without core 0's SPI master and
Ethernet-receive features. The plan was three cores of
the new design. That chip did not get through layout (the step that places
the gates and wires on the silicon) in the time there was. So core 0 is
the new design, and the other two are the version that had already been
checked and laid out. (D-083 and
D-085; such numbers are entries in [DECISIONS.md](DECISIONS.md).)

Two blocks join the cores to the outside:

**The front end** takes the host's SPI traffic and passes it to the core,
or cores, the host has selected. To run a program the host picks a core,
stops it, writes the words into its memory, sets where each thread starts,
and sets the run bits; after that it only fills and empties the mailboxes.
`tools/keyerhost.py` does all of this. Writing "run" to all three at once starts
them in the same cycle.

**The crossbar** decides who drives each output pin.

- **OWN**: a pin belongs to one core, or to several. If several share a
  `uio` pin it acts like an I2C line: any of them can pull it low, none
  drives it high, and a resistor outside brings it back up.
- **PASS**: an input pin is copied to an output pin, two cycles later. The
  core that owns the output can invert the copy: while it writes a 1 to that
  pin, the copy is upside down.
- **LOOP**: a `uo` pin is fed back to the cores as an input. Every core can
  read the `uio` pins, but not what another core puts on a `uo` pin; LOOP
  makes that possible without a wire.

### The demonstration, step by step

One core talks, one damages a single bit in passing, one listens and
notices. PASS makes it possible.

```
             +--------------------- the chip ----------------------+
             |  core 0 ---> uo2                                    |
             |               |                                     |
  outside:   +---------------|-------------------------------------+
   a wire                    +-----------+
             +---------------------------|-------------------------+
             |                          ui7                        |
             |                           |                         |
             |                         PASS --+--> uio2  (clean)   |
             |                                |                    |
             |  core 1 --- invert ----------> +--> uio0 ---> core 2|
             +-----------------------------------------------------+
```

Core 0's message leaves the chip on `uo2`, and **a wire brings it back in** on
`ui7`. That wire is the line under test; in real use it would come from
someone else's device. PASS copies `ui7` to `uio0` and `uio2`. Core 1 reads
`ui7` too, to see the first edge. It owns both copies, and touches only `uio0`; the other is there for comparison. Core 2
reads `uio0`.

How does core 1 know which bit to flip? It does not read the message. The
host works out beforehand how long after the first edge the bit will come,
and gives core 1 that delay, less the few cycles that core 1's own
instructions take. This is the heart of core 1's program,
[fw/fault_at.s](../fw/fault_at.s), shortened:

```
        wtf   ui7         ; wait for the line to fall
        sett  r5          ; set the timer to the delay the host sent
        waitd 1           ; wait that long
        outb  r7          ; write 1: start inverting
        sett  r6          ; now one bit time
        waitd 1
        outb  r0          ; write 0: stop
```

So for another message, or another bit, the host must send another delay. If
the line were already quiet at that moment, core 1 would still invert it, and
core 2 would take that for the start of a byte.

This is `python3 tools/quickstart.py flip --text K` on the model, at the
script's 12 MHz, where a bit lasts 104 cycles. (Cycles are counted from the moment
core 0 starts, not from reset, so they are even here where section 3's were odd.)

| Cycle | What happens |
|---|---|
| 126 | `uo2` falls: the start bit of the letter K |
| 128 | the two copies, `uio0` and `uio2`, fall two cycles later. Core 1 has its first edge and starts to count |
| 1062 | `uo2` rises: the stop bit, which must be 1 |
| 1064 | `uio2` rises. Core 1 inverts at this same cycle, so `uio0` stays 0 |
| about 1116 | core 2 looks at the middle of the stop bit and finds 0 |
| 1133 | core 2's report is in its mailbox to the host: a byte with a bad stop bit |
| 1168 | core 1 stops inverting, and `uio0` rises, one bit late |

**Has this run on real pins?** The same arrangement has, on the FPGA board at
50 MHz, through a real wire, on 2026-12-25: one bit flipped in LIN and in MIDI,
and one note of a song. (MIDI is UART at 31,250 bits a second.) There core 2
recorded the line instead of receiving it. This exact version, a stop bit
flipped and core 2 noticing, is not in the bench record. And all three cores
of that build were core 0's design, so the chip's own mix of cores has not
run on a board.

**At 60 MHz the demonstration still works, but the script reports an error.** A bit
is 521 cycles there, an odd number, and core 1 can act only on every second cycle.
So the flip comes one cycle late, and lasts 522. Core 2 still
reports the bad byte (run on the model on 2026-12-26 with the script's check
loosened by one cycle); the script insists on the exact cycle. Leave it at its own
clock.

Core 2 notices because the damage broke the frame. (Its program is the present
`fw/uart.s`, which marks a byte with a bad stop bit. An earlier version did not;
see other people's designs, section 7.) If a data bit is
flipped, a plain UART receiver cannot tell: it gets a wrong letter. The
project flipped one bit in most of its protocols and wrote down which receivers
noticed. (Not in all: where two devices pull on one wire, as in I2C, the crossbar
cannot sit in between.) The list, [faults.md](faults.md), has UART as
"silent", which means unnoticed, because there the flipped bit is a data
bit.

**Why it was built this way.** Each choice is recorded with what was
rejected.

| Choice | Reason | Rejected | Record |
|---|---|---|---|
| 16-bit instructions | memory takes more area than anything else | 32 bits | D-003 |
| Two threads that take turns | four would halve the speed of each and make the time step coarser | four | D-019 |
| A deadline timer, and waits with a time limit | the I2C program could hang forever on a stuck bus | the first, simpler timer | D-018 |
| Record and replay as the main feature | a protocol emulator should also be able to watch a line and repeat it | moving the design to another language; a longer feature list with less checking | D-020 |
| One serializer for both threads of a core | a second one would slow the path that was already tightest | one for each thread | D-036 |
| Two kinds of core | three of the new design did not get through layout in time | three cores of the new design | D-083, D-085 |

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
chip's own Verilog. The table names some checks that are explained below it;
"reading"
means that a session noticed it while reading or writing, before any test failed.

| Row | What was wrong | Found by |
|---|---|---|
| 9 | a program word would be stored one place too late | reading |
| 12 | resetting a thread did not empty its queues | reading |
| 13 | three registers could not be read back | reading |
| 14 | programs over 127 words were not loaded whole | protocol tests: the I2C program failed. Comparing chip and model cycle by cycle (lockstep) saw nothing, because the test copied each memory write from the chip into the model, so the missing words were missing in both |
| 15 | a pin number that does not exist moved another pin | reading |
| 56 | a byte was lost if the host ended a transfer one cycle too early | a proof, made to judge one fault of the mutation test |
| 104 | a register read back wrongly, in one simulator only | old core against new, in simulation |
| 105 | a one-byte write to a recorder setting was ignored | reading |
| 107 | four flip-flops that nothing uses were left over, without a reset | counting the flip-flops |
| 154 | a thread could start at its old place if the host moved it in that very cycle | a red team: an AI session of the QA side, told to break the chip |

All ten were fixed before the design was frozen on 2026-12-22. Other
differences were settled the other way, by changing the specification (section
10). Reading found five. The large automatic
checks found few. Their work is to show that nothing broke afterwards. The
proofs add what no amount of testing can: a statement about every program
at once, for each part that was proved.

**What each check is, and its best catch.** "Cannot see" is the column
a sceptic will ask about. Lockstep, fuzzing, the netlist
proof and the gate-level runs cover the whole chip, with both kinds of core, the
crossbar and the front end. The timing proof covers both kinds of core.

| Check | What it does | What it caught | Cannot see |
|---|---|---|---|
| Reading | noticing it on the page, before a test fails | the five above | what the reader misses |
| Lockstep | runs the Verilog and the model side by side and compares them every cycle | a missing cycle of delay in the **model** | a mistake both share, and what the test copies from the chip into the model instead of working it out twice (row 14) |
| Fuzzing | lockstep on random programs and random host traffic, 9.17 billion cycles on the frozen design by 2026-12-23, and the runs go on | one place where the Verilog acted one cycle earlier than the specification said; the specification was changed, and D-096 says why. On the frozen design, no difference | a mistake both share |
| Red teams | a fresh AI session is told to break one thing | the last bug in the Verilog: a program could start at the wrong place if the host wrote its start address in the very cycle it was started. Also eight places where the specification was silent or contradicted itself, and holes in three of the project's own checks | what nobody thought to try |
| Protocol tests | a program against a model of the device at the other end | row 14, and faults in programs, such as a UART that sent zeros | a rule the model's author misread |
| Other people's designs | the UART, SPI, I2C and CAN programs against ten open-source circuits for the same protocols (also called cores), with errors injected | two faults in programs: UART did not report a bad stop bit (a known gap, predicted); CAN missed a repeat (a surprise). Both are fixed | other protocols |
| Three at once | three programs on the three cores, against the same programs alone; 150 random groups | nothing. 84 groups could run together, and all 84 passed. It ran on the model. The other 66 groups were not run: 31 because of pins, 17 because the case takes too long to simulate, 18 because its test exists at one slow clock only ([concurrency.md](concurrency.md)) | groups nobody drew |
| sigrok | recorded pins read by an open-source decoder written by others | nothing in Keyer; five mistakes in the check's own set-up | timing finer than the decoder needs |
| Timing check of programs | whether each `WAITD` can be reached late | a late CAN error flag, and a wait in a tune player that was believed safe and was not | 77 waits it cannot bound; each has a written reason |
| Proofs of the blocks | a solver tries every possible input to one block and shows that a stated rule always holds | a condition that the specification had left out | whether the rule says the right thing. Some proofs are of a smaller case (a queue of 4 entries, a message of one byte), and the host's side has none |
| The timing proof | the same, for the rule "one instruction, one slot", for every program | nothing in the Verilog | the values computed; the crossbar; the program memory; the exact cycle of pin writes other than `SET` and `CLR`; whether a wait ever ends. Each part is proved by machine; that the parts add up to the whole is an argument a person must read ([PROOFS.md](PROOFS.md)) |
| Old core against new | a proof that a changed core does the same as the one it replaces, and the same comparison in simulation | row 104; and two kinds of fault that the proofs of that time would have let through, so two rules were added | a fault both have |
| Mutation test | puts 3,478 small faults into the Verilog, one at a time, and asks whether the tests or the proofs notice | gaps in the tests, since filled; and it led to row 56 | whether the 72 faults judged harmless by argument really are. In cores 1 and 2, only the core's own file was given faults, not the parts around it |
| Netlist against Verilog | a proof that the gates do what the Verilog says | no difference | the insides of the memories; timing |
| Gate-level runs | the same tests on the gates, some with the layout's real delays | nothing in the design; several faults in the runs themselves | what the tests do not do |
| Layout checks, with the power check | the drawing against the factory's rules, the netlist and the clock | trouble with the power grid over the memories and one wrong choice of cell, both during development | how real silicon differs from its models |
| Counting flip-flops | the number in each block against the number expected | row 107 | anything else |
| The bench | an FPGA, real pins, real cables | faults in the host tools, none in the Verilog | an FPGA is not the chip, and no build so far had the chip's own mix of cores |

**Has the check itself been tested?** A check that has never failed proves
little, so most were given faults on purpose. That
shows which of the **planted** faults a check misses; it cannot show what else
it would miss.

| Check | Planted faults |
|---|---|
| The tests and proofs together | the mutation test: of 3,478 faults, 3,340 caught, 3 did not compile, 63 proved harmless, 72 judged harmless with a written reason, none left over. Harmless means that no input can show it: for example, a changed value on a wire that is ignored whenever that value is there |
| Fuzzing | 56 of 60 caught. Of the other four, two are caught since the random programs were widened, and two make no difference at the pins |
| The timing proof | the project's own 11 are caught. A red team then planted 18 of its own: 8 were caught and 10 got through. Rules were added, and those 10 are caught now |
| Netlist against Verilog | seven wrong designs by a red team passed an earlier version. All seven are refused now |
| Gate-level runs | faults in the gates and in the delays, caught, after a red team showed runs that would have stayed green |
| Proofs of the blocks | the serializer and the crossbar, yes; the others only through the mutation test |
| Old core against new, sigrok, the power check | yes, each with its own planted faults |
| Other people's designs | it found two real faults, which shows that it can |
| Three at once | not on its own; each program's own test had to fail on a broken program first |
| Timing check of programs | QA found two programs it wrongly passed; both are refused now |
| The other layout checks | not by this project; they are the factory's and Tiny Tapeout's own tools |
| Reading, red teams, the bench | not tried |

## 8. What is still open

- **No chip exists yet.** Everything here is simulation, proof, layout
  analysis, or an FPGA.
- **On a board, 2026-12-14 and 12-15:** the single-core chip of that week. A
  display, LEDs, a buzzer and a whole song. Its core is the one that cores 1 and
  2 were later copied from, before their one fix.
- **On a board, on 2026-12-25 and the night after:** a build with three cores, all of core
  0's design, so not the chip's own mix. Faults put into LIN and MIDI lines
  (LIN is a slow one-wire bus in cars), one note of a song flipped in passing,
  three devices driven at once, and sixty programs that only send, of which 59
  passed. The one that failed, FlexRay (another bus in cars), failed because the
  test set-up began to record too early; the same recording passes when read
  from the right moment. It has not been run again. All this is on branch `fw`
  (`docs/BENCH.md` 8.9 and `docs/bench_marathon.md`), not yet on the public
  pages.
- **Shared mistakes.** The model, the RTL, the tests and the QA all come from
  sessions of the same AI tool reading the same specification. If it is
  misread the same way twice, lockstep agrees with itself. The guards are
  the things made by others: sigrok, the ten open-source cores, and
  published test vectors.
- **Most protocols are tested against a model** of the other device, not the
  device.

## 9. Numbers to have ready

**The protocols people ask about first** ([info.md](info.md); another 105 are in
[PROTOCOLS.md](PROTOCOLS.md)):

| Protocol | Rate at 60 MHz | Tried against other people's cores |
|---|---|---|
| UART | 115,200 bits a second; at most 5 million (12 cycles a bit) | yes, two |
| SPI, by program | 2 MHz, up to 3 | yes, three. With one of them the master cannot read; the fault is traced to that core |
| SPI master, by core 0's serializer | up to 15 MHz | yes, one of those |
| I2C | 100 kHz; faster runs exist but no test checks the 400 kHz rules | yes, four |
| CAN | 250 kbit/s, short identifiers only. **Not for a live vehicle bus**: it breaks frames with long identifiers | yes, one |
| JTAG, SWD | 500 kHz, 1 MHz | no |
| USB low speed, as a device | 1.5 Mbit/s | no, only a model |
| 10-megabit Ethernet coding | 10 Mbit/s | no, only a model |

**Size and margin** ([EVIDENCE.md](EVIDENCE.md)): 8x4 Tiny Tapeout tiles, 76 %
full. A signal must arrive before the next clock edge: in the slowest
conditions checked, the slowest path has 2.079 ns to spare out of 16.7. It
must also not arrive too soon (this is called hold): in the fastest
conditions the closest path has 0.053 ns to spare. That is small, but any
number above zero passes, and hold does not depend on the clock speed.

## 10. For Ahan: before a call with judges

### One page

**The chip in four sentences.** Keyer speaks wire protocols by running small
programs whose timing you can count from the listing, cycle by cycle. It has three cores, and each
runs two programs that take turns, one on even cycles and one on odd. An
instruction takes one turn unless its job is to wait. A crossbar lets one
core sit in someone else's signal and flip a chosen bit.

**The demonstration.** Core 0 sends the letter K. The signal leaves the
chip, runs through a wire, and comes back in. The chip copies it to another
pin, two cycles later. The host has told core 1
how long after the first edge the stop bit comes; core 1 waits that long and
inverts the copy for one bit. A stop bit must be 1. Core 2 looks at the middle of
that bit, finds 0, and reports a bad byte. Had core 1 hit a data bit, core 2
would have taken a wrong letter without noticing.

**What found the chip's own faults.** Ten, all fixed before the freeze. Reading
found five; the last came from a red team told to break the chip.

**What has not been shown.** There is no chip yet. This exact demonstration
has run on the model, not on a board. The chip's own mix of cores
has not run on a board. The model, the Verilog and the tests come from one AI
tool, so a shared misreading is possible. Most protocols were tested against models, not devices.

**Decisions the record gives to you.** Each is headed with your name in
[DECISIONS.md](DECISIONS.md). This table is a reminder of what was written
down, not a script. Leave out any that you do not remember making.

| Decision | The choice | What it cost, or what was turned down |
|---|---|---|
| D-019 | two threads for each core | four: half the speed for each, twice the jitter, and no program needed them yet |
| D-018 | the deadline timer, the second of two proposals | about 32 more flip-flops a thread and two adders; the I2C program had hung for ever on a stuck bus |
| D-040 | no to a bigger memory, for that time | it would have used up nearly all the timing margin. Core 0 got it later (D-083, D-086) |
| D-057 | run it on a real board after all | it reversed your own D-035, for the demonstration only |
| D-083, D-086 | area decides: if three cores of the new design do not fit, one new and two old | the cores are not the same |
| D-100 | **fix the last fault in the chip, not in the rules** | the AI session had settled it in the rules (D-097). Yours cost a new layout and a new round of checks |

The last row is where the record shows you overruling the AI.

### Questions and where the answers are

**"When the chip and the specification disagreed, did you just change the
specification?"** Often, and the reason is written down each time. Three
cases, in order:

1. *2026-11-12, a lost byte (D-047).* If the host ended a transfer exactly one
   chip cycle after the last edge of its own SPI clock, half of the last program
   word was lost. The specification did not say whether a host may do that. Both
   changed: the specification now forbids it, and the chip writes the word
   anyway.
2. *2026-12-21, one pin, one cycle early (D-096).* The chip has a pin that tells
   the host "something happened" (its interrupt pin). When the host switches that on or
   off, it acts one cycle earlier than the specification said. Only the
   specification changed: no documented use can tell, and a change would have made
   cores 1 and 2 differ from the design already checked and laid out. **This is the weakest of the three.** The difference can be measured on the pin, so whether it
   meets the rule below can be argued, and the next day all three cores were changed anyway, for the third case. The record says
   that Ahan accepted leaving this one, and does not say more (D-100, point 2).
3. *2026-12-22, a thread starting at its old place (D-100).* An AI session had
   settled this one in the specification too. Ahan reversed it: the chip ran a
   wrong instruction, so the chip was changed, in all three cores.

D-100 also set the rule for later findings: change the chip when it does something
its user would call wrong; change the specification when it was silent,
contradicted itself, or the difference cannot be seen by a program or a host. The
rule was written down with the third case, not before the first. Of QA's
thirteen findings, twelve were settled in the specification and one in the chip.

**"Why three cores?"** One can talk, one can interfere, one can listen, and
none slows another.

**"What is new here, next to the programmable pins of a microcontroller?"** The
likeliest question, and no public page answers it. What the record offers:

- The best known are the PIO blocks of the RP2040 and RP2350 (the demo board's own
  helper chip is an RP2350). [PLAN.md](../PLAN.md) puts the difference like this: PIO is
  exact to the cycle, but its programs are at most 32 instructions, shared by four
  engines that cannot calculate. Keyer's are 256 or 512, on a real processor. PLAN
  writes of the RP2040 only and gives no source; check the figures in the data sheets
  of both chips first.
- Expect the reply that PIO can move a pin on every cycle of a faster clock, where a
  Keyer program has a step of two cycles, 33 ns. Look that up too, and grant it.
- Three things to show: one core flips a chosen bit in someone else's signal; the
  chip records and replays; and "one instruction, one slot" is proved by machine,
  part by part, for every program.
- What not to claim: that threads taking turns, or waits for a deadline, are new. A
  reader who designs processors said that both are known from others. The repository
  has no source for that either way.

**Five questions a reader from a trading firm wrote for a call with you**, after
reading only the public pages. The answers are yours; this is where to
look.

1. *Which design decision was yours, against the AI's advice or instead of it?
   What did it cost?* The table above.
2. *The same AI wrote the specification, the model, the Verilog and the tests.
   Other people's cores then found bugs in your UART and CAN programs. Why had
   your own tests missed them?* The UART one was a known gap: the program's own comment called that
   branch a placeholder, and the prediction written before the test said it
   would fail. It gave the host a byte with a bad stop bit without a mark.
   The CAN one was a surprise: after an error it began to count 2.7 bits too
   late and missed the other side's first repeat. Lockstep cannot find such
   faults. It compares the Verilog with the model, not a program with its
   protocol ([outside_cores.md](outside_cores.md)).
3. *From a `WAITD 1` to an edge on the pin: what is proved, what is only
   tested, and what if the loop is late?* Proved, for
   every program: `WAITD` finishes in the first slot after its tick, and
   a `SET` or `CLR` changes its pin at the end of its own slot, if nothing else
   writes that pin in the same cycle (proved for the outputs and the push-pull pins). Not in
   that proof: the exact cycle of the other instructions that write pins, among them the two
   in this page's examples, `wrc` and `outb` (tested, cycle by cycle, against the model), and the crossbar (a proof of its own). If the
   loop is late, `WAITD` finishes at once, that edge is late, and the later
   deadlines do not move. ([PROOFS.md](PROOFS.md) has the full list.)
4. *How many of the 105 protocols passed the hidden test at the first try, and
   what did the writer see after a failure?* (Hidden: one AI session wrote the
   test, and the session that wrote the program never saw it.) Of the 45 in
   the first list, 43 at the first try and two at the second
   ([heldout.md](heldout.md)). All 60 in the second list, which sit on top
   of UART, SPI, I2C and others, at the first ([FACTORY.md](FACTORY.md)). One of these, HDCP, was
   then taken out, because building it needs a licence. 45 and 59, and the USB
   keyboard, which also passed at the first, make 105. A writer had at most three tries, and
   after a
   failure saw only the name and message of the check that failed.
5. *If the first chips fail, what will it be, and how would you find out in
   the first hour?* A slower clock helps if signals arrive too late, but not
   if they arrive too soon. A
   guess by the AI session that wrote this page, not something the record says: the
   memories and their power connection. They are IHP's parts, and the checks do
   not see inside them. The first test is the self-test
   of each core ([DAY_ONE.md](DAY_ONE.md)).

**Three questions a verification lead would ask in an interview**, after the same
reading. "I am testing whether he understands and owns the judgement calls."

1. *Of thirteen findings, twelve changed the specification. Pick one, and convince me
   that the specification was wrong and not the chip.* One that is easy to defend: a
   core that is not selected by the host reads the select pin as 1. One line of the
   specification said so, the next line said it reads the real pin. The two could not
   both be right, and the chip did the first (S3 in the table of
   [VERIFICATION.md](VERIFICATION.md), "QA findings"). The one that is hard to defend
   is case 2 above. A bad answer: "they were all just ambiguities."
2. *Your website says the tests reach 82.8 % of the lines. Your README says that no
   planted fault survives. What catches a fault in a line that no test reaches?* Start
   with the rest of that line on the website: the tests and the fuzzer together reach
   1,132 of 1,142 lines (99.1 %). Of the ten left, eight cannot be reached, which is
   proved, and two were reached by a run made for them. Then say where the tests alone
   fall short: of the 196 lines they missed, 191 are in the older design that cores 1
   and 2 use. For its core, the planted faults found the same hole, and new tests
   closed it on 2026-12-22, a day after the coverage was measured. Its other files
   (serializer, recorder, host link, pins) were never given planted faults. "None
   survives" does not speak for them. They rest on the proof that they equal the
   earlier chip, and on the fuzzer. (Figures: `docs/QA.md` on branch `qa`,
   "Coverage"; [VERIFICATION.md](VERIFICATION.md).) If asked how many faults only a
   proof caught: a proof was the first to catch 19 of 3,340, but the quickest check
   runs first and the rest are then skipped, so that is not the number that only a
   proof can catch.
3. *A core with every pin one cycle late passed your timing proofs. What did the proofs
   say, and what could still be late?* They said when an instruction acts inside the
   core, and that no pin changes unless something writes it (a program, the
   serializer, a replay or the host). They did not say how long the way to the
   pin is, so an extra register on that way passed all 14 tasks. Six tasks were added.
   Still open: the list under question 3 above
   ([PROOFS.md](PROOFS.md)).
