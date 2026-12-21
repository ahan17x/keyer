# Day one: the first hour with a Keyer chip on a demo board

For a judge who has the fabricated chip (`tt_um_ahan17x_keyer`) on a Tiny
Tapeout demo board and a PC: what to install, what to type, in order, and
what each command should print. About an hour, no wiring, no parts.

**Where the expected outputs come from.** No Keyer chip exists yet. Every
output below is what `python3 tools/dayone/run.py` printed on 2026-12-21:
the board path of `tools/keyerhost.py` (the code that runs on the board's
RP2350) running in MicroPython 1.29.0, its pins wired to the chip model
(`tools/keyersim_n.py`, three tiles as hardened: tile 0 with 512 program
words, tiles 1 and 2 with 256), and the PC side of `keyerhost.py` running as
it does on your PC, with `mpremote` replaced by a pipe. The
`dayone` workflow runs the same and checks that every console block of this
file still matches what runs (`run.py --check-doc docs/DAY_ONE.md`). What
the emulation cannot show is listed at the end, and anything about the demo
board, its SDK or its clock that is not backed by a verified row of
docs/FACTS.md is marked **unverified**.

## Before the hour

You need:

- The demo board with the chip, and a USB-C cable to the PC.
- A PC with Python 3, `git` and `mpremote` (`pip install --user mpremote`;
  docs/FACTS.md T44).
- This repository: `git clone https://github.com/ahan17x/keyer.git` and `cd
  keyer`. Every command below runs from its top directory.

Nothing has to be copied to the board: each `python3 tools/keyerhost.py ...`
mounts the PC's `tools/` directory on the board with `mpremote` and runs the
board's half of `keyerhost.py` there (`mpremote resume mount tools exec
...`). The assembler and the decoders run on the PC.

The board runs MicroPython with the Tiny Tapeout SDK (T7). Boards come with
it installed (T40). If yours is blank or old, flash the newest release of
`TinyTapeout/tt-micropython-firmware` (v3.1.3 on 2026-12-21,
`tt-demo-rp2350-v3.1.3.uf2`): hold BOOT, plug in USB, release, copy the UF2
to the drive that appears; this erases the board's files (T40). The SDK
selects the project by name from a shuttle file; that the SDK on your board
lists `tt_um_ahan17x_keyer` is **unverified** (T49): step 1 checks it.

Three rules for the whole hour:

1. **Always through `python3 tools/keyerhost.py` or `mpremote resume`.** A
   plain `mpremote` command (`mpremote cp`, `mpremote exec`, `mpremote
   repl` without `resume`) soft-resets the board's interpreter first (T44):
   the driver forgets the chip, and the SDK's `tt` object is gone. If that
   happens, run `mpremote reset` (the board reboots and its `main.py` sets
   the SDK up again, T41) and start again at step 2.
2. **Leave the board's prompt before the next PC command.** Some steps type
   lines at the board's MicroPython prompt (`mpremote resume repl`; the
   lines start with `>>>` below). The prompt and the PC commands share the
   board's one USB serial port: leave the prompt with `Ctrl-]` (T44) before
   the next `python3 tools/keyerhost.py`. The board keeps its state.
3. **Numbers are hex, except thread numbers, counts and `--option` values,**
   which are decimal (docs/info.md).

`--port /dev/ttyACM0` (first, before the command) picks the board if
`mpremote` finds more than one (`mpremote connect list` lists them).

## 1. Find the board and the project (5 minutes)

```console
$ mpremote connect list
$ mpremote resume exec "print(tt.shuttle.find('keyer'))"
```

The second should list the Keyer design in the SDK's format, something
like `[<Design NNN: tt_um_ahan17x_keyer>]` (the format is from the SDK's
README, T41; the number is the project's place on the shuttle, not known
yet). An empty list means the SDK on the board has no shuttle file with
Keyer (T49): update the SDK (above), or ask Tiny Tapeout which release
carries the March 2027 CMOS5L shuttle. Not emulated: the emulated SDK has
no `tt.shuttle.find`.

## 2. Identity (5 minutes)

```console
$ python3 tools/keyerhost.py id
id 0x4B version 4
$ python3 tools/keyerhost.py mcid
tiles 3 front end version 2
```

The first command of a session sets the chip up through the SDK
(`BoardTransport.setup()`): it selects `tt_um_ahan17x_keyer`, holds it in
reset, starts the project clock at 60 MHz, and releases the reset with the
SPI pins parked (CS_n high, docs/SEMANTICS.md 10.1). The SDK makes 60 MHz
as 120 MHz divided by 2 and may print log lines such as
`ttboard.demoboard: Clocking at 60000000Hz` (T42, C15); they are the SDK's,
not errors. The emulation does not print them.

`0x4B` is `K`; version 4 is tile 0's instruction set (512 program words).
`mcid` reports the three tiles and the front end with the pin crossbar
(docs/SEMANTICS.md 16 and 18). If `id` prints `0x00`: the project is not
selected or not clocked; see "If something goes wrong".

## 3. Self-test, all three tiles (10 minutes)

```console
$ python3 tools/keyerhost.py selftest
selftest passed, ISA version 4
$ python3 tools/keyerhost.py --core 1 selftest
selftest passed, ISA version 3
$ python3 tools/keyerhost.py --core 2 selftest
selftest passed, ISA version 3
$ python3 tools/keyerhost.py coresel 1
coresel 01
$ python3 tools/keyerhost.py id
id 0x4B version 4
```

Each self-test reads the ID, writes and reads back the tile's whole program
memory (512 words on tile 0, 256 on tiles 1 and 2, whose instruction set is
version 3) and both PCs, runs an echo program through both FIFOs with more
data than they hold, and replays a waveform on `uo[2]`/`uo[3]` while
capturing it. Nothing need be connected to the pins.

`--core K` sends a command to tile K only, by writing the tile select
(CORESEL) before each transaction, and **leaves it there**: commands
without `--core` then go to tile K too. `coresel 1` selects tile 0 again,
and the `id` after it shows version 4, tile 0's (docs/BUGS.md 142).

## 4. UART, both ways, with the board's own UART (10 minutes)

The RP2350's UART1 can drive `ui[3]` (GP20, its TX) and listen on `uo[4]`
(GP37, its RX) (T8, T9), so no wire is needed: `fw/uart.s` is loaded with
its transmitter moved from `uo[2]` to `uo[4]` (pin 20). Thread 0 transmits
what is pushed into its inbox, thread 1 (from `rx_init`, word 0x0F)
receives into its outbox, at 115200 baud (divider 521 at 60 MHz).

```console
$ python3 tools/keyerhost.py load fw/uart.s -D TX=20
loaded 37 words
$ python3 tools/keyerhost.py pc 0 0
pc0 = 0x00
$ python3 tools/keyerhost.py pc 1 0F
pc1 = 0x0F
$ python3 tools/keyerhost.py run 3
running [1, 1]
```

`load` stops both threads and leaves their PCs where they were, so set both
(docs/BUGS.md 141). Then open the board's prompt with `mpremote resume repl`
and type:

```console
>>> from machine import UART, Pin
>>> import keyerhost, time
>>> u = UART(1, baudrate=115200, tx=Pin(20), rx=Pin(37))
>>> keyerhost.main(["push", "0", "48", "65", "6C", "6C", "6F"])
pushed 5
>>> u.read()
b'Hello'
>>> u.write(b"Keyer")
5
>>> keyerhost.main(["pop", "1"])
4B 65 79 65 72
```

The chip sent "Hello" on its pin and the board's UART received it; the
board's UART sent "Keyer" and the chip's receiver put it in its outbox
(`4B 65 79 65 72`). `import keyerhost` finds the module the PC commands
already loaded (same interpreter, `resume`), so it is the same driver and
the same chip state. Typed by hand, there is time for the bytes to go out
before the next line; in a script, wait 1 ms (`time.sleep_ms(1)`) after
each push or write, as the emulation does. Leave the prompt with `Ctrl-]`.

## 5. The chip records its own UART, the PC decodes it (10 minutes)

The capture engine records pin changes into program memory, in the slots of
a thread that is not running, so the receiver (thread 1) is stopped and the
transmitter runs alone. The capture watches group 5 (pins 20 to 23; the
transmitter is bit 0), triggers when the line falls (pattern `0` under mask
`1`) and records 64 entries at word 0x40, above the 37-word firmware.

```console
$ python3 tools/keyerhost.py run 1
running [1, 0]
$ python3 tools/keyerhost.py capture 5 1 0 1 40 40
armed
$ python3 tools/keyerhost.py push 0 4B
pushed 1
$ python3 tools/keyerhost.py capture disarm
disarmed
$ python3 tools/keyerhost.py stop
stopped
$ python3 tools/keyerhost.py capture listing --clock 60000000 --names 0=TX
capture: group 5 (pins 20-23), 64 entries, 234010 cycles = 3900.167 us at 60 MHz
  idx    cycle         us delta  p23 p22 p21 p20=TX  change
    0        0      0.000     0    -   -   -      0  trigger
    1      522      8.700   522    -   -   -      1  TX rise
    2     1564     26.067  1042    -   -   -      0  TX fall
    3     2084     34.733   520    -   -   -      1  TX rise
    4     2606     43.433   522    -   -   -      0  TX fall
    5     3648     60.800  1042    -   -   -      1  TX rise
    6     4168     69.467   520    -   -   -      0  TX fall
    7     4690     78.167   522    -   -   -      1  TX rise
    8     8785    146.417  4095    -   -   -      1  idle
...
   63   234010   3900.167  4095    -   -   -      1  idle
$ python3 tools/keyerhost.py capture decode uart --bit 0 --period 521 --clock 60000000
uart (line bit 0 = pin 20; 521 cycles per bit, 8N1): 1 bytes, 0 errors
  @0 (0.000 us) 4B 'K'
```

The listing has the start bit (entry 0, the trigger), the edges of `0x4B`
sent least significant bit first, and the stop bit (entry 7), with their
times at 60 MHz: one bit is 520 or 522 cycles, the divider's 521 on
average. The line then stays high; the engine writes an `idle` entry every
4095 cycles until its 64 entries are full (3.9 ms), which happens long
before you type `capture disarm`, so all 64 are there. The decoder runs on
the PC, on the entries the board read back; `capture read --save F` keeps
them.

## 6. I2C: a controller and a target on one bus, two tiles (15 minutes)

Tile 0 runs the I2C controller `fw/i2c_master.s` and tile 1 an NXP PCA9571
output expander, `fw/pca9571.s` (address 0x25, one register), moved to the
controller's pins (SCL `uio[2]`, SDA `uio[3]`). Both tiles own both pins,
so each pin is the wired AND of the two open-drain drivers
(docs/SEMANTICS.md 16.3): the bus is inside the chip, and only its pull-ups
are outside. The RP2350's internal pull-ups on GP27 and GP28 (`uio[2]` and
`uio[3]`, T8) serve; that they are strong enough at the controller's
~97 kHz is **unverified** (T48): if `pop` below shows `01` or `FF`, fit
4.7 kOhm resistors from `uio[2]` and `uio[3]` to 3.3 V.

At the board's prompt (`mpremote resume repl`), then `Ctrl-]`:

```console
>>> from machine import Pin
>>> scl = Pin(27, Pin.IN, Pin.PULL_UP); sda = Pin(28, Pin.IN, Pin.PULL_UP)
```

Then on the PC:

```console
$ python3 tools/keyerhost.py --core 0 load fw/i2c_master.s
loaded 139 words
$ python3 tools/keyerhost.py --core 1 load fw/pca9571.s -D SCL=2 -D SDA=3
loaded 56 words
$ python3 tools/keyerhost.py --core 0 pc 0 0
pc0 = 0x00
$ python3 tools/keyerhost.py --core 1 pc 0 0
pc0 = 0x00
$ python3 tools/keyerhost.py own 01 01 03 03 01 01 01 01 01 01 01 01 01 01
own 01 01 03 03 01 01 01 01 01 01 01 01 01 01
$ python3 tools/keyerhost.py --core 1 run 1
running [1, 0]
$ python3 tools/keyerhost.py --core 0 capture 0 C 4 C 8B 75
armed
$ python3 tools/keyerhost.py --core 0 run 1
running [1, 0]
$ python3 tools/keyerhost.py --core 0 push 0 01 03 02 4A A5 02 01 03 01 4B 04 01 02 03 00
pushed 15
$ python3 tools/keyerhost.py --core 0 pop 0
00 00 A5 00
$ python3 tools/keyerhost.py --core 1 pop 0
A5
$ python3 tools/keyerhost.py --core 0 capture disarm
disarmed
$ python3 tools/keyerhost.py --core 0 stop
stopped
$ python3 tools/keyerhost.py --core 0 capture decode i2c --clock 60000000
i2c (scl bit 2 = pin 2, sda bit 3 = pin 3): 2 transfers, 0 errors
  @0 (0.000 us)          START   0x25 W ACK : A5 ACK
  @12336 (205.600 us)    STOP
  @12972 (216.200 us)    START   0x25 R ACK : A5 NACK
  @25342 (422.367 us)    STOP
```

`own` gives pins 2 and 3 to tiles 0 and 1 (mask `03`) and every other pin
to tile 0, in the order of pins 0 to 7 and 18 to 23. The 15 bytes pushed
are the controller's bytecode (header of `fw/i2c_master.s`): START, write
`4A A5` (address 0x25 write, then the register value), STOP, START, write
`4B` (address 0x25 read), read one byte, STOP, and a write of no bytes
whose status tells the host the STOP is done. The controller's outbox
holds the two write statuses (0: every byte ACKed), the byte read back
(`A5`) and that last status; the target's outbox holds the value written
to its register (`A5`). Tile 0's capture (group 0, SCL bit 2 and SDA bit 3
under mask `C`, triggered by a START, 117 entries above the 139-word
firmware) decodes to the same two transfers. The `@` times are the chip's
own; on the board a slow rise of the pull-ups can move them by a few
cycles (unverified, T48).

Finally, a hard reset, which also gives every pin back to tile 0:

```console
$ python3 tools/keyerhost.py reset
reset
$ python3 tools/keyerhost.py own
own 01 01 01 01 01 01 01 01 01 01 01 01 01 01
```

From here, docs/info.md "How to test" and the firmware headers in `fw/`
take over (docs/PROTOCOLS.md lists every protocol); a logic analyser on
the pins shows the same edges as the captures.

## If something goes wrong

| What you see | Likely cause | What to do |
|---|---|---|
| `mpremote not found` | not installed | `pip install --user mpremote` |
| `MemoryError` when `keyerhost` is imported | the board compiles `tools/keyerhost.py` (77 KB) itself; that the board's free heap is enough is **unverified** (T50: the 64-bit unix port needs between 256 and 320 KB to compile it, the precompiled `.mpy` 96 KB) | `mpy-cross tools/keyerhost.py -o keyerhost.mpy`, `mpremote cp keyerhost.mpy :`, `mpremote reset`, then `mpremote resume exec "import keyerhost"` before step 2: later commands find the module already loaded. `mpy-cross` from the same MicroPython version as the board (T46; unverified which) |
| `AttributeError: tt_um_ahan17x_keyer` on the first command | the SDK's shuttle file has no Keyer (T49) | update the SDK, step 1 |
| `id 0x00 version 0` or `id 0xFF version 255` | MISO stuck: the project is not selected or not clocked, or a plain `mpremote` command soft-reset the interpreter (rule 1) | `mpremote reset`, then step 2 again |
| `selftest` fails on one tile only | that tile | report the output; the other tiles still work (`--core K`) |
| A command answers for the wrong tile | an earlier `--core K` left the tile select on K | `python3 tools/keyerhost.py coresel 1` |
| `u.read()` prints nothing (it returned `None`) | the chip's threads were not running, or `TX=20` was left out | step 4 again from `load` |
| I2C `--core 0 pop 0` shows `FF` | SCL never rose within 25 ms (the controller's clock-stretch timeout): no pull-ups | the two `Pin(..., Pin.PULL_UP)` lines, or 4.7 kOhm resistors to 3.3 V |
| I2C `--core 0 pop 0` shows `01 01 FF 00` | the address was not acknowledged: tile 1 not running, `own` not set, or a PC left where an earlier program stopped | step 6 again from the `load` lines |

## What the emulation does not show

- **Speed.** MicroPython on the RP2350 bit-bangs the SPI far slower than
  the emulation, which gives each half SCK period 8 chip clocks (the chip
  needs 4; the workflow also runs at 4). How long each command takes on the
  board is not measured; expect seconds for a self-test.
- **The SDK itself**: its log lines, `tt.shuttle.find`, its pin set-up and
  the shuttle file. The emulated SDK (`tools/dayone/board/ttboard/`) makes
  the calls `BoardTransport.setup()` makes, in the order the SDK's own
  `enable()` makes its own (T41, T42), and nothing else.
- **Electrical behaviour**: pull-up strength and rise times (T48), and a
  pad that nothing drives reads 0 in the emulation.
- **The board's MicroPython and heap**: the emulation runs MicroPython 1.29.0
  on a 64-bit PC with a large heap; the board's is a build of MicroPython's
  development branch (T46) on a 32-bit RP2350 (T50).
- **mpremote**: the PC commands go through `keyerhost._pc_main()` exactly as
  on a PC, but its `mpremote resume mount tools exec ...` is replaced by a
  pipe to the MicroPython process, which keeps one interpreter session as
  `resume` does.

To run the emulation: `brew install micropython` (or build the unix port,
`.github/workflows/dayone.yaml`), then `python3 tools/dayone/run.py`
(about two minutes; `--transcript FILE` writes what the judge sees, `--only
uart` runs one step after `boot`, `--op-cycles 2` runs the SPI at the chip's
limit, `--heap 320k` limits the MicroPython heap).
