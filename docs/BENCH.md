# Bench: Keyer on the Tang Primer 25K, with the AD3

The bring-up and demo bench for the FPGA build of the frozen chip
(`fpga/tangprimer25k`, DECISIONS D-057). Each step gives the exact command
and what you should see. Pins come from Sipeed's Dock schematic
(docs/FACTS.md M1, M2, M14). Firmware pin numbers are the chip's
(docs/isa.md: uio 0-7, ui 8-15, uo 16-23).

Python commands use the repo's venv (`.venv/bin/python`), which has
pyserial. Replace `PORT` with the Dock's serial port from step 1.3.

Clock. The Dock runs the core on its 50 MHz crystal. The chip is hardened
at 60 MHz (DECISIONS D-066), and the firmware and the host tools default
to 60 MHz, so every command here that builds firmware or plans timing
says 50 MHz: `bench.py --clock 50e6`, `melody.py` and `song.py ... --clock
50e6`, `can_host.py --clk 50000000`, `keyerhost.py ... load fw/X.s -D
CLK_HZ=50000000`. The runs recorded below were made before D-066, when 50
MHz was the default.

## 0. Finding a pin on the board

Lay the Dock flat, top side up, with the USB-C debugger port on the
**right** and the USB-A host port on the left.

- The long 2x20 row of male pins along the back edge is J3. Only its
  +5V pin (J3-11) is used here, for the LED stick.
- Along the front edge are three black 2x6 sockets with their holes facing
  you. **J4 is the right one** (next to the USB-C port), J5 the middle one,
  J6 the left one.
- Looking into a socket from the front, the pins zig-zag:
  - top row of holes, left to right: pin 1 (+3V3), 3 (GND), 5, 7, 9, 11
  - bottom row, left to right: pin 2 (+3V3), 4 (GND), 6, 8, 10, 12

  So J4-5 is the right socket, top row, 3rd hole from the left.
- Measured on 2026-12-14: blinky's two outputs were captured with the AD3.
  J4-5 (ball C11) showed up in the top row and J4-6 (C10) in the bottom
  row, as above.

**Careful:** the board also has the FPGA's ball names printed on it
(K1, L2, J4 and so on, under the back header). These are not connector
names. On 2026-12-14 the buzzer went onto the back-header pins labelled
K1, L2 and J4 instead of connector J4, and blinky stayed silent.

## 1. Wiring

Wire with both USB cables unplugged. The Dock's debugger USB-C and the
AD3's USB-C take both of the Mac's USB-C ports. The Dock's USB-A port is
not used.

Each PMOD (J4, J5, J6) has +3V3 on pins 1 and 2 and GND on pins 3 and 4.
On the 2x20 header J3, pin 11 is +5V and pin 12 is GND.

| Dock pin | Keyer pin | Device pin | AD3 | Notes |
|---|---|---|---|---|
| J4-1 (+3V3) | | OLED VCC | | the SSD1306 module runs on 3.3 V |
| J4-3 (GND) | | OLED GND | | |
| J4-7 (B11) | uio2 = pin 2, SCL | OLED SCL | DIO 3 | `fw/i2c_master.s` |
| J4-8 (B10) | uio3 = pin 3, SDA | OLED SDA | DIO 4 | |
| J3-11 (+5V) | | stick 5V / VDC | | see 1.1 for the data level |
| J3-12 (GND) | | stick GND | | |
| J5-5 (L5) | uo2 = pin 18, WS | stick DIN | DIO 2 | `fw/melody.s` |
| J5-6 (K5) | uo3 = pin 19, MIDI | (none) | DIO 0 | MIDI bytes at logic level: the AD3 is the "receiver" |
| J5-7 (K11) | uo4 = pin 20, BUZ | buzzer +, through 470 ohms | DIO 1 | see 1.2 |
| J5-3 (GND) | | buzzer - | | |
| J5-4 (GND) | | | GND (ground, the AD3's black wire) | one ground for everything |
| J5-12 (A10) | heartbeat | | (DIO 5, optional) | about 1.5 Hz square while the clock runs |

The host SPI is not on any pin. It goes through the USB serial port, via
the bridge in the bitstream.

### 1.1 WS2812 data level

The WS2812B datasheet asks for a data high of at least 0.7 x VDD (FACTS
M13). With the stick on 5 V that is 3.5 V, and the FPGA drives 3.3 V,
which is out of spec by 0.2 V. It cannot damage anything, because the
input is rated to VDD + 0.5 V, and it often works anyway. What to do:

1. Tonight: run the stick on +5V (J3-11) at low brightness (the default
   colour is 8 of 255) and run step 2.6.
2. If the colours are wrong, flicker or the far LEDs misbehave, this is
   the likely cause. The in-spec fixes:
   - a 74AHCT125 or 74HCT245 buffer powered from 5 V between J5-5 and
     DIN (its input threshold suits 3.3 V);
   - lowering the stick's supply, so that 0.7 x VDD falls under 3.3 V
     (VDD at most 4.7 V). One silicon diode in series with the 5 V gives
     about 4.3 V. That diode drop is a typical figure, not from a fetched
     document, so measure it with the AD3's scope before relying on it.
   - Do not run the stick from 3.3 V: that is below the datasheet's
     3.5 V minimum supply.

### 1.2 Buzzer

A passive buzzer is driven with a square wave. The FPGA pin is set to
8 mA drive (`DRIVE=8` in the .cst). A bare passive buzzer can draw more
than that, so put 470 ohms in series: 3.3 V / 470 ohms = 7 mA. A louder
tone needs a transistor.

If the buzzer is a 3-pin module (S, +, -) with its own transistor, wire
S to J5-7, + to J4-1 (+3V3) and - to GND, with no resistor.

## 2. Evening 1: bring-up

### 2.1 The board works: blinky (decides whether you keep it)

For this step only, the AD3 watches blinky's two outputs (section 0 for
where they are). With both USB cables out:
- an AD3 ground wire goes to the right socket, bottom row, 2nd hole (J4-4);
- AD3 DIO 0 to the right socket, top row, 3rd hole (J4-5);
- AD3 DIO 1 to the right socket, bottom row, 3rd hole (J4-6).

Then plug in both USB-C cables.

```sh
openFPGALoader -b tangprimer25k --detect
```
You should see a GW5A-25 found on the JTAG chain. If it isn't found,
check that the cable is in the debugger port (not the USB-A host port).
`openFPGALoader --scan-usb` should list an FTDI-like device; the
debugger emulates an FT2232 (FACTS M6).

```sh
bash fpga/tangprimer25k/blinky/build.sh
openFPGALoader -b tangprimer25k fpga/tangprimer25k/blinky/build/blinky.fs
bash tools/wf_capture.sh blinky 3
.venv/bin/python tools/ad3_capture.py decode captures/wf/blinky.csv --freq 0
.venv/bin/python tools/ad3_capture.py decode captures/wf/blinky.csv --freq 1
```
You should see:
- the build ending with `Max frequency ... (PASS at 50.00 MHz)` and a
  `blinky.fs` of about 6 MB;
- the load running to 100% with no error;
- the capture ending with `done`;
- DIO 0 (J4-5) at 1.4901 Hz, which is 50 MHz / 2^25;
- DIO 1 (J4-6) at 2.9802 Hz.

These numbers show that the clock is right and that you have the right
holes. Holding S1 during a capture freezes both outputs.

With a buzzer instead of the AD3 (a 3-pin module: S on J4-5, + on J4-1,
- on J4-3), it clicks on each edge, about three times a second.

If it doesn't load at all after the checks above, that is grounds for the
return (open by 2027-01-31).

**Result, 2026-12-14:**
- The Mac sees the debugger as "SIPEED USB Debugger", 0403:6010, serial
  2025030317.
- `--detect`: Gowin GW5A-25, idcode 0x1281b, irlength 8.
- Blinky loads with no error.
- AD3 capture: J4-5 at 1.4901 Hz and J4-6 at 2.9802 Hz, every single
  period equal. The board is good.
- First try: no sound. The buzzer was on the back header's K1/L2/J4 pins
  (section 0), not on connector J4.
- With the 3-pin buzzer module (S on J4-5 through a breadboard row shared
  with AD3 DIO 0, + on J4-1, - on J4-3): faint clicks, about three a
  second, and holding S1 stops them. With the buzzer on, the AD3 still
  reads 1.4901 Hz, so the module does not load the pin. A passive buzzer
  only clicks on single edges; a tone (2.7) is louder.

### 2.2 Load Keyer

```sh
bash fpga/tangprimer25k/build.sh
openFPGALoader -b tangprimer25k fpga/tangprimer25k/build/keyer.fs
```
The build takes about 40 s and prints
`Timing: ... 80.4 MHz achieved, 50.0 MHz required` and
`Block RAM ... 5 of 56`. The load is lost at power-off. Add `-f` to write
the flash instead.

**Result, 2026-12-14:** built with `LUT4 4782 of 23040`, `BSRAM 5 of 56`,
80.4 MHz achieved; loaded (`DONE`).

### 2.3 Find the serial port and talk to the chip

```sh
ls /dev/cu.usb*
```
If two ports appear for the Dock, try each in the next command; the right
one answers.

```sh
.venv/bin/python tools/keyerhost.py --serial PORT id
```
You should see `id 0x4B version 3`. "bridge: 0 of 3 bytes before the
timeout" means the wrong port or no bitstream; load step 2.2 again.

**Result, 2026-12-14:** two ports, `/dev/cu.usbserial-20250303170` and
`...171`. The first is not the bridge (it answered with junk); the second
(the one ending in 1) gave `id 0x4B version 3`.

### 2.4 Self-test

```sh
.venv/bin/python tools/keyerhost.py --serial PORT selftest
```
You should see `selftest passed, ISA version 3`. This is the first test
of the GW5A block RAMs themselves: all 256 program words are written and
read back, and 40 bytes go through the FIFOs and back.

**Result, 2026-12-14:** first try "bridge: 72 of 513 bytes before the
timeout". The Dock's USB-serial debugger drops bytes when the Mac sends a
long burst in one write (BUGS 82): transactions of up to 64 data bytes came
through and 80 lost 15. The bridge's flags showed no lost answers. Not a
chip fault. `keyerhost.py` now keeps at most 32 bytes in flight. After that
fix: `selftest passed, ISA version 3`, in 0.6 s.

### 2.5 OLED text

```sh
.venv/bin/python tools/bench.py --serial PORT --clock 50e6 oled "HELLO KEYER"
```
You should see `oled: 10 writes ACKed` and HELLO KEYER on the top line
of the display. If you get "no ACK", check SCL and SDA aren't swapped,
check power, then try `--addr 3D`. For a 128x32 module, add `--height 32`.
If every other line shows, the module wants the other COM setting
(FACTS M12): tell me.

**Result, 2026-12-14:** the module's pins read GND, VCC, SCL, SDA from the
left, and its address resistor is on the 0x78 side (0x3C). Wired VCC to
J4-1, GND to J4-3, SCL to J4-7 and SDA to J4-8. `oled: 10 writes ACKed`,
and HELLO KEYER appeared on the top line with the default settings (no
`--addr`, `--height` or COM change).

### 2.6 LEDs

```sh
.venv/bin/python tools/bench.py --serial PORT --clock 50e6 leds
.venv/bin/python tools/bench.py --serial PORT --clock 50e6 leds --count 3 --grb 0 0 8
```
You should see `leds: frame sent (00)`; first all 8 LEDs dim red, then
LEDs 0-2 dim blue and the rest off. Colours are green, red, blue (the
WS2812's order). Wrong colours or flicker: see 1.1.

**Result, 2026-12-14:** the stick is wired with GND on J5-3 and DIN on
J5-5. Its 5V comes from J3-11 through a breadboard row, because the stick's
wires end in male pins. Both frames gave `leds: frame sent (00)`. First all
8 LEDs showed red, already fairly bright at 8 of 255; then LEDs 0-2 showed
blue and the other 5 were off. The colours were right and there was no
flicker, so the 3.3 V data into a 5 V stick (1.1) worked here without a
level shifter.

### 2.7 Buzzer tone

```sh
.venv/bin/python tools/bench.py --serial PORT --clock 50e6 tone
.venv/bin/python tools/bench.py --serial PORT --clock 50e6 tone --hz 523.25 --seconds 1
```
You should see `tone: 440.001 Hz for 2.00 s` and hear A4 for 2 s, then
`tone: 523.253 Hz for 1.00 s` and hear C5. The frequency printed is the
exact one the firmware's timer gives (a whole number of cycles per half
period, so not exactly the one asked for). "the host fell behind (E1)"
means a segment was late; see BUGS 83.

**Result, 2026-12-14:** the 3-pin buzzer module, wired S to J5-7, + to J5-2
and - to J5-4. The first run gave "the host fell behind (E1)" for both
tones: bench.py started the thread before pushing the tone (BUGS 83). Fixed
in bench.py. Then `tone: 440.001 Hz for 2.00 s` and `tone: 523.253 Hz for
1.00 s`, and both tones were heard, clearly louder than blinky's clicks.

### 2.8 One AD3 capture, decoded in WaveForms

This captures the OLED's I2C (the AD3's DIO 3 and 4 are already on SCL
and SDA).

1. Plug in the AD3 and open WaveForms. The device should show as
   Analog Discovery 3. If it doesn't, stop here and tell me what the
   device dialog shows.
2. Open Logic. Add an I2C interpreter: SCL = DIO 3, SDA = DIO 4.
3. Set the trigger to the I2C start (or DIO 3 falling edge), Mode Single,
   Rate 10 MHz, Samples about 1 M (100 ms).
4. Press Single, then run step 2.5 again.

You should see the first write decoded as start, address 3C write, ACK,
then data 00 AE D5 80 A8 3F ... AF, then stop. That is the SSD1306 start-up
sequence (`tools/bench.py`, `oled_init_cmds`).

Save it with File > Export > CSV, with the header option on, as
`captures/oled_i2c.csv` (`captures/` is ignored by git). Send me the
path: it is the first real WaveForms file for the parsers (section 3).

**Result, 2026-12-14:** done from the command line instead of the GUI.
SCL and SDA are shared on breadboard rows 30 and 35 by the board (J4-7,
J4-8), the OLED and AD3 DIO 3 and DIO 4. `bash tools/wf_capture.sh
oled_i2c 8 1000000` ran, and `bench.py oled "HELLO KEYER"` started 3 s
after the script printed "recording". The script writes that line before
WaveForms really starts, so a write sent at once can be missed. The capture
is `captures/wf/oled_i2c.csv`. It was decoded with a short scratch decoder:
10 writes to 0x3C, all ACKed, each ending in a stop. The first write is
`00 AE D5 80 A8 3F D3 00 40 8D 14 20 00 A1 C8 DA 12 81 7F A4 A6 AF`, and all
1061 data bytes equal `oled_stream("HELLO KEYER")`. SCL ran at 76.9 kHz (a
13.0 us period). Two problems along the way: on the first try DIO 4 was not
in row 35 (it read low throughout), and on the second the write came before
the recording started.

## 3. The AD3 on its own

The AD3 works without the Dock. The WaveForms help bundled with 3.24.4 is
the source for every step (FACTS M15 to M17). Do this the first time the
AD3 is plugged in, before it watches the Keyer.

### 3.1 The SDK does not see the device: captures come from the app

The WaveForms SDK finds no device on this Mac (BUGS 80). Run from
`.venv`'s arm64 Python 3.13, dwf 3.24.4 (loaded from inside
WaveForms.app) returns 0 devices with "Adept NOK / dmgrEnumDevicesEx
ERC: 3090". The result is the same in Ahan's own Terminal and in Claude's
shell with its sandbox off. The WaveForms 3.24.4 app connects to the same
AD3 ("Discovery3 C SN:210415BE8BBE", status OK). `tools/ad3_probe.py`
prints all of this:

```sh
.venv/bin/python tools/ad3_probe.py
```

So every capture is made by the WaveForms app. The app can be driven from
the command line with a script (FACTS M18), and `tools/wf_capture.sh`
makes each capture one command. It opens the bench workspace, records in
Record mode with no trigger, exports `captures/wf/NAME.csv`, and closes
the app. This was run on the AD3 on 2026-12-13.

**Once, before the first capture: the bench workspace.** A script cannot
add Logic channels, so they come from a workspace you save from the GUI:

1. Open WaveForms > Logic. Add > Signal for DIO 0, 1, 2, 3, 4, keeping
   the default names (`DIO 0` ...). Add no interpreter: its text column
   would end up in the CSV.
2. File > Save Workspace As `tools/wf/keyer_bench.dwf3work` (in the repo),
   then quit WaveForms.

Then a capture is:

```sh
bash tools/wf_capture.sh NAME SECONDS
```
It prints `device Discovery3 SN:210415BE8BBE connected true`,
`recording ... samples at 500000 Hz`, `captured ...`, `exported
.../captures/wf/NAME.csv` and `done`. It fails (exit status 1) if
WaveForms is already running (it holds the AD3), if the workspace is
missing, if the capture does not complete, or if the export holds no
channel. `tools/ad3_capture.py decode` and `tools/ad3_report.py` read the
CSV. Quit WaveForms before anything that uses the AD3.

`ad3_capture.py record` and section 3.4 apply only if the SDK one day
sees the device.

### 3.2 GUI capture 1: UART at 31,250 baud from Protocol, recorded by Logic

Can the Logic Analyzer watch a pin that another instrument drives? Yes.
The help says that with Protocol's "Debug with Logic Analyzer" option on,
"the Logic Analyzer can be used to investigate the signals", but Protocol
then only sends and no longer receives (FACTS M17). Patterns and Logic
are separate instruments on the same DIO pins: Logic marks a channel
used twice with an asterisk in its Pin column.

The procedure:
1. Welcome page > Protocol > UART. Set TX = DIO 0, Rate = 31250,
   Bits = 8, Parity = None, Stop = 1, Polarity = Standard,
   TXFormat = number, Ending = nothing. Turn on "Debug with Logic
   Analyzer".
2. Welcome page > Logic. Add > Signal DIO 0, then Add > UART interpreter
   with Data = DIO 0, Baud = Manual, Rate = 31250, Bits 8, Parity None.
3. In Logic, set Mode = Record, Rate = 500 kHz, Samples = 2.5M (5 s),
   Trigger = None. Press Run.
4. Within those 5 s, in Protocol, send `0x90 0x3C 0x64`.
5. Logic shows three bytes decoded as 90 3C 64. Each bit is 32 us long
   (16 samples).
6. File > Export: Data, CSV, with comments and headers on. Save as
   `captures/gui_uart.csv`. Use Logic's signal rows only, with no
   interpreter in the export (see 3.1).

```sh
.venv/bin/python tools/ad3_capture.py decode captures/gui_uart.csv --uart 0 --baud 31250
```
You should see three lines: `90`, `3C`, `64`, with no framing errors.

### 3.3 GUI capture 2: a 440 Hz square from Patterns, recorded by Logic

1. Welcome page > Patterns. Add > Signal DIO 1, Type = Clock,
   Frequency = 440 Hz, Duty = 50%, Output = PP. Press Run.
2. In Logic, add DIO 1. Set Mode = Record, Rate = 500 kHz,
   Samples = 500k (1 s), Trigger = None. Press Run.
3. Export as in 3.2, to `captures/gui_440.csv`.

```sh
.venv/bin/python tools/ad3_capture.py decode captures/gui_440.csv --freq 1
```
You should see about 439 periods and a mean of 440.00 Hz. A single
period comes out within a sample (2 us) of 2272.7 us.

Send me both CSV files. The help doesn't show the Logic Analyzer's
column layout (FACTS M15), so the reader in `tools/ad3_capture.py` was
written to accept both layouts it may take. These files are the check
against a real export.

### 3.4 The same captures through the SDK (not usable now: 3.1)

```sh
.venv/bin/python tools/ad3_capture.py record -o captures/sdk_uart.vcd --seconds 0.05 --stim uart:0:31250:90,3C,64
.venv/bin/python tools/ad3_capture.py decode captures/sdk_uart.vcd --uart 0
.venv/bin/python tools/ad3_capture.py record -o captures/sdk_440.vcd --seconds 1 --stim square:1:440
.venv/bin/python tools/ad3_capture.py decode captures/sdk_440.vcd --freq 1
```
`record` reports `lost 0, corrupt 0`. It fails (exit status 1) if any
sample is lost or corrupt, or if fewer samples arrive than asked for. The
first decode shows 90 3C 64. The second shows 440.0000 Hz: the stimulus
is the 100 MHz base clock divided by 113,636, which is 440.0014 Hz.
These commands also check that Digital-In records a pin Digital-Out
drives, with no jumper (FACTS M16). Until the AD3 has been seen on the
SDK, that is from the manual only.

The VCD files open in PulseView or GTKWave, and sigrok can decode them:
`sigrok-cli -i captures/sdk_uart.vcd -P uart:rx=dio0:baudrate=31250`.

### 3.5 Settings for a melody of up to one minute

Record mode at 500 kS/s on DIO 0-7 (8-bit samples), no trigger, started
before the Keyer is told to play:
`bash tools/wf_capture.sh melody 65` (3.1).

- **Mode.** Record, because Single fills the device buffer, which holds
  far less than a minute. Record streams over USB at "about 1M
  samples/sec" (FACTS M15).
- **Rate.** 500 kS/s is half that limit, leaving margin for a busy USB
  bus.
- **What it resolves.** At 500 kS/s:
  - A MIDI bit (32 us) gets 16 samples, against the 1% rate tolerance
    of MIDI (FACTS M10).
  - A buzzer edge lands within 2 us. A 440 Hz period of 2272.7 us is then
    within 0.09%, or 1.5 cents, per period. Averaged over a 200 ms note
    (88 periods), that is under 0.02 cent.
  - The WS2812 bits (about 1.25 us) cannot be resolved. The LED frames
    are checked on the model and in the cocotb tests; on the bench they
    are only seen.
- **Size.** 65 s x 500k = 32.5 M samples = 32.5 MB in memory. The VCD
  keeps only transitions.
- **Proof.** The capture is good only with `lost 0, corrupt 0`. If USB
  loses samples, the fallback is 250 kS/s: 8 samples a MIDI bit, and 3
  cents per buzzer period.

## 4. Evening 2: the melody

Wired as in section 1, with the AD3 on DIO 0 (MIDI, J5-6), DIO 1 (buzzer,
J5-7), DIO 2 (WS, J5-5) and ground. The Dock's pins are 3.3 V. The AD3's
DIO input limits are in its reference manual, not in the WaveForms help,
and that manual hasn't been read here yet (see the end of this section).

The tools, in order:
- `tools/melody.py` compiles a note list into `fw/melody.s`'s two event
  streams, and works out the cycle of every MIDI start bit and every
  buzzer edge.
- `tools/ad3_capture.py` records the pins.
- `tools/ad3_report.py` compares the recording with that plan and writes
  the MIDI it decoded as a .mid file.

`tools/test_melody.py` runs the same chain on the golden model, where
every edge matches the plan to the cycle.

### 4.1 The made-up test sequence

```sh
.venv/bin/python tools/melody.py testnotes -o captures/test.txt
.venv/bin/python tools/melody.py plan captures/test.txt -o captures/test_plan.json --clock 50e6
```
You should see `6 notes, 12 MIDI messages, 8 LED frames`, `MIDI onsets
within 14.9 us of the notes; buzzer onsets within 0.44 us; pitch within
0.0381 cent` and `ends 1.950 s after the run starts`.

### 4.2 Play it and record it

Start the recording first, then play within a couple of seconds. Use two
terminals:

```sh
bash tools/wf_capture.sh test 6
```
```sh
.venv/bin/python tools/melody.py play --serial PORT captures/test.txt --plan-out captures/test_plan.json --clock 50e6
```
You should hear six notes over about 1.5 s. The stick lights a bar for
each note, longer for higher notes, in a colour per pitch class, and goes
dark at the end. `play` prints `flags: thread 0 [0], thread 1 [0]`. An
0xE0 or 0xE1 there means the host fell behind the chip. The capture ends
with `done`.

### 4.3 The report

```sh
.venv/bin/python tools/ad3_report.py captures/wf/test.csv --plan captures/test_plan.json --mid captures/test_out.mid
```
You should see:
- the sample period, 2000 ns;
- `MIDI: 12 messages, bytes as planned, start bits within 2.0 us of the
  plan, 0 framing errors`;
- `buzzer: 6 tones, onsets within 2.0 us, pitch within ... cent of the
  notes`, the cents well under 1;
- one line per tone;
- `result: as planned`, and `wrote captures/test_out.mid (6 notes)`.

A different byte, a missing tone, or an edge count that differs from the
plan is a finding. Keep the files and tell me.

### 4.4 sigrok as the independent reader

```sh
.venv/bin/python -c "import sys; sys.path.insert(0,'tools'); import ad3_capture as a; t,s=a.read_capture('captures/wf/test.csv'); a.write_vcd('captures/wf/test_midi.vcd', t, {0: a.signal(s,'0')})"
sigrok-cli -i captures/wf/test_midi.vcd -P uart:rx=dio0:baudrate=31250,midi -A midi
```
You should see 12 lines alternating
`midi-1: Channel 1: note on (note = 62 'D4', velocity = 100)` and
`... note off (note = 62 'D4', velocity = 64)`, for notes 62 69 69 57 74 65.

### 4.5 Your melody

When your take is ready (from `tapmelody.py record`, giving
`take.txt` and `take.mid`), the same three commands apply, with
`--seconds` at the take's length plus 3 (65 at most, section 3.5):

```sh
.venv/bin/python tools/melody.py plan take.txt -o captures/take_plan.json --clock 50e6
bash tools/wf_capture.sh take 40
.venv/bin/python tools/melody.py play --serial PORT take.txt --plan-out captures/take_plan.json --clock 50e6
.venv/bin/python tools/ad3_report.py captures/wf/take.csv --plan captures/take_plan.json --mid captures/take_out.mid
```
`captures/take_out.mid` is the melody as the chip sent it on the wire.

### 4.6 The full song (D-058)

His song file stays in `captures/song/`, which git ignores. The chip sends
every MIDI message at its planned time (thread 0, `fw/song.s`). The buzzer
plays the top line and the stick follows it (thread 1). The AD3 records
both pins for the whole song. Wiring is as for 4.2: DIO 0 on J5-6 (MIDI),
DIO 1 on J5-7 (buzzer), and ground.

```sh
.venv/bin/python tools/song.py plan captures/song/basic_pitch_transcription.mid --plan-out captures/song/plan.json --clock 50e6
```
You should see `2743 MIDI messages`, `427 tones` and `ends 217.422 s after the run starts`.
You should also see `6 messages held back ... 5.53, 6.56, 7.23, 6.86, 5.20, 6.57 ms after the file`.

Record at 250 kHz, the rate a 220 s test recording used on 2026-12-14
(55M samples, a 1.1 GB CSV, about 5 minutes to export and read). Start
`play` 8 s after starting the capture. Don't wait for its `recording`
line: when the output goes to a file, that line only appears at the end.
Run both from one shell:

```sh
(bash tools/wf_capture.sh song 235 250000 > captures/song/capture.log 2>&1 &); sleep 8; .venv/bin/python tools/song.py play --serial PORT captures/song/basic_pitch_transcription.mid --plan-out captures/song/plan.json --clock 50e6
```

The Keyer bitstream is lost when the Dock loses power. If `id` times
out, load it again (2.2).
`play` prints its progress every 10 % and ends with `flags: none (all on
time)`. An 0xE0 means a MIDI message went out late, whole, one tick
after it arrived. The check shows which one. An 0xE1 means a buzzer
segment was late.

```sh
.venv/bin/python tools/song.py check captures/wf/song.csv --plan captures/song/plan.json -o captures/song/chip.mid --wav captures/song/buzzer.wav
```
The check compares every message's bytes and start bit with the plan and
with the file, and every buzzer edge with the plan. It first fits the
ratio of the board's clock to the AD3's and reports it in ppm. A reset
glitch on the MIDI pin before the run is listed apart (BUGS 87). `chip.mid` is the
song as the chip sent it on the wire. `buzzer.wav` is the buzzer pin as
recorded, starting at the first MIDI message, so the two line up when
both start at 0 in GarageBand.

**Result, 2026-12-15, the chain on a made-up 3.9 s file**
(`captures/songtest/`, 41 messages, chords and a run of single notes). Wiring:
- AD3 DIO 0 into J5-6.
- The buzzer's S wire, a jumper from J5-7 and AD3 DIO 1 all in
  breadboard row 25.
- The OLED, the stick and the AD3's ground as before.

The run:
- Keyer reloaded first (the Dock had been unplugged).
- `play`: no flags.
- Recorded 20 s at 250 kHz.
- The check: board clock vs AD3 +9.4 ppm. 41 of 41 messages with the
  right bytes, start bits within 2.0 us of the plan. 2698 of 2698 buzzer
  edges within 2.5 us. One framing error before the run (the reset).
- `chip.mid` read back: the same 41 messages, 0 to 2.08 ms after the
  file's times (the file's 1.04 ms ticks, and chord notes back to back).

**Result, 2026-12-15, the full song** (Ahan's file; it, the plan and
the outputs stay in `captures/song/`, out of git):
- `play`: no late flags, 217 s.
- The capture: 235 s at 250 kHz, all 58,750,000 samples, a 1.2 GB CSV.
  The check took 2.5 minutes.
- The check: the board's clock vs the AD3's, +5.07 ppm at the start and
  +4.46 ppm at the end (BUGS 88: the fit is now quadratic).
- MIDI: 2743 of 2743 messages with the right bytes, start bits within
  2.9 us of the plan. No framing errors after the reset.
- Buzzer: 93,232 of 93,232 edges within 2.92 us of the plan.
- `chip.mid`: the same 2743 messages in the same order as his file,
  0 to 7.29 ms after the file's times (median 0). The 6 held messages
  account for the most. `buzzer.wav`: 227.9 s at 48 kHz, from the song's
  start.

**Result, 2026-12-15, the new song** (D-059: a MIDI file Ahan bought,
trimmed with `song.py trim`; the files stay in `captures/song/`, out of git):
```sh
.venv/bin/python tools/song.py trim captures/song/new_final.mid -o captures/song/new_trim.mid
.venv/bin/python tools/song.py plan captures/song/new_trim.mid --plan-out captures/song/new_plan.json --clock 50e6
```
- trim: `kept 5708 of 8332 messages`. Ahan listened to `new_trim.mid` in
  GarageBand: "Yes, sounds complete".
- plan: 5708 messages, 813 buzzer tones (drums left out), 815 LED frames,
  ends 289.851 s after the start; 54 setup messages in the lead-in; 598
  held back, 1.04 to 65.70 ms, median 16.96.
- Keyer reloaded (the Dock had been unplugged). `play`: no late flags,
  289 s. Capture 305 s at 250 kHz, all 76,250,000 samples, a 1.6 GB CSV.
- The check: clock ratio +8.65 ppm at the start, +5.95 at the end
  (BUGS 89: the fit is now piecewise). MIDI 5708 of 5708 with the right
  bytes, start bits within 2.6 us of the plan, no framing errors. Buzzer
  199,602 of 199,602 edges within 2.76 us.
- `new_chip.mid`: the trimmed file's messages, setup first; note starts
  vs the file median 1.04 ms, 90 % within 15.6 ms, 99 % within 18.8 ms,
  worst 35.4 ms.

### 4.8 Still to settle

- The AD3's DIO input voltage limits. These come from the Analog
  Discovery 3 reference manual on digilent.com, behind its bot check, so
  I haven't fetched it. Please download it in your browser and send me
  the path. Until then, 3.3 V into the DIO pins is assumed safe, not
  sourced.
- The SDK seeing the AD3 (3.1, BUGS 80): dropped; captures come from the
  app.

## 5. Keyer-N: two cores on the board (D-062, session 11)

This is the branch `multi` design: two copies of the core, a front end that
selects which core the host talks to, and a pin crossbar (SEMANTICS 16).
One wire moves; everything else stays as in section 1.

### 5.1 Build and load

```sh
bash fpga/tangprimer25k/build.sh
openFPGALoader -b tangprimer25k fpga/tangprimer25k/build/keyer.fs
```
The build should end with `Bitstream: fpga/tangprimer25k/build/keyer.fs`
and about 63.9 MHz achieved against 50 MHz (2026-12-15: 9,297 LUT4 of
23,040, 10 of 56 block RAMs).

### 5.2 Both cores answer (steps 2.3 and 2.4, per core)

```sh
.venv/bin/python tools/keyerhost.py --serial PORT mcid
```
You should see `tiles 2 front end version 1`.

```sh
.venv/bin/python tools/keyerhost.py --serial PORT --core 0 id
```
```sh
.venv/bin/python tools/keyerhost.py --serial PORT --core 1 id
```
Each should print `id 0x4B version 3`.

```sh
.venv/bin/python tools/keyerhost.py --serial PORT --core 0 selftest
```
```sh
.venv/bin/python tools/keyerhost.py --serial PORT --core 1 selftest
```
Each should print `selftest passed, ISA version 3`. The second is the
first test of core 1's block RAMs.

### 5.3 Wiring: one AD3 wire moves

With both USB cables unplugged, move the AD3's **DIO 0** wire from J5-6
(MIDI) to **J4-5** (FPGA pin C11, `uio0`, Keyer pin 0). Nothing else
changes. J4-5 has the FPGA's pull-up on (`tangprimer25k.cst`), which is
the CAN wire's recessive level; both cores pull it low through the
crossbar's wired-AND, inside the chip.

| Dock pin | Keyer pin | AD3 | Notes |
|---|---|---|---|
| J4-5 (C11) | uio0 = pin 0, CAN | DIO 0 | `fw/can.s` on both cores, 250 kbit/s |
| J5-4 (GND) | | GND | as before |

Photo before power, as usual.

### 5.4 The concurrent run: CAN between the two cores, recorded

Both cores run `fw/can.s` and start in the same cycle. Core 0 sends 0x244
(three bytes), core 1 sends 0x245 (one byte); 0x244 wins arbitration,
core 1 becomes a receiver, ACKs, and sends again after the intermission;
core 0 ACKs that. Every core records both frames.

Start the recording first (3 s at 500 kHz, 2 samples a bit: Record mode
streams at about 1 M samples/s, FACTS M15, so 3.5's 500 kHz; sigrok
decodes the simulated exchange at 0.5, 1, 2 and 4 MS/s at every sampling
phase, `scripts/sigrok_rate_check.py`, BUGS 101), then run within a
couple of seconds. Two terminals:

```sh
bash tools/wf_capture.sh can_pair 3 500000
```
```sh
.venv/bin/python tools/can_host.py --serial PORT --clk 50000000
```
`can_host.py` should print, for tile 0, `sent 01` and both frames `ok`,
and for tile 1, `sent 02 01` (lost, then sent) and both frames `ok`,
then `pair OK`.

### 5.5 sigrok reads the wire

```sh
.venv/bin/python -c "import sys; sys.path.insert(0,'tools'); import ad3_capture as a; t,s=a.read_capture('captures/wf/can_pair.csv'); a.write_vcd('captures/wf/can_pair.vcd', t, {0: a.signal(s,'0')})"
sigrok-cli -i captures/wf/can_pair.vcd -P can:can_rx=dio0:nominal_bitrate=250000:sample_point=87.5 -A can=id:data:ack-slot:warnings
```
You should see `Identifier: 580 (0x244)`, data bytes 0x01 0x02 0x03 and
`ACK slot: ACK`, then `Identifier: 581 (0x245)`, data 0xAA and `ACK slot:
ACK`, and no warning. The same decode runs in simulation on every
`make` with `KEYER_SIGROK_DIR` (case `can_pair`, 10 of 10 agree).

## 6. Step 7: every core at once, at N = 3 and at N = 2

One host program, `tools/bench_multi.py`, drives all the cores over the
one serial port (the song tools and `can_host.py` each reset or own the
whole chip). Work for the other cores rides inside the song loop's own
round trips. Which of 6.2 and 6.3 runs depends on the chip: the bench
build matches the hardened core count (D-071: N = 3 is the target, N = 2
the fallback). Both are written now so nothing waits.

### 6.1 Wiring and recording: unchanged

The wiring is section 1's table with the one move of 5.3: **DIO 0 on J4-5
(CAN, uio0)**, DIO 1 on the buzzer (J5-7), DIO 2 on the stick (J5-5),
DIO 3 and 4 on the OLED's SCL and SDA (J4-7, J4-8), ground on J5-4. No
wire moves between the runs below. MIDI (J5-6) has no AD3 wire here: the
chip's own late flags cover the MIDI timing, which 4.7 showed on the
wire (5708 of 5708 within 2.6 us).

Every run records at **500 kS/s** (half the Record-mode streaming rate,
FACTS M15), 45 s, started 8 s before the run. That is 2 samples per CAN
bit; sigrok decodes the simulated exchange at that rate at every sampling
phase (`scripts/sigrok_rate_check.py`, BUGS 101). If the real bench
decode proves unreliable: a triggered capture into the AD3's buffer at a
higher rate, or the bench CAN slower (D-071).

The song is the trimmed file of 4.7, its first 30 s (`--seconds 30`).
Use `--clock 50e6` on the Tang Primer build.

### 6.2 N = 3: one run, all three cores at once

Build and load the three-core bitstream (2026-12-16: 13,397 LUT4 of
23,040, 15 of 56 block RAMs, 74.7 MHz against 50):

```sh
NCORES=3 bash fpga/tangprimer25k/build.sh
```
```sh
openFPGALoader -b tangprimer25k fpga/tangprimer25k/build/keyer.fs
```
```sh
.venv/bin/python tools/keyerhost.py --serial PORT mcid
```
You should see `tiles 3 front end version 1`. Run `--core 2 id` and
`--core 2 selftest` as in 5.2 (core 2's block RAMs).

What runs: tile 0 first writes text on the OLED (the display keeps it),
then tiles 0 and 1 load `fw/can.s` and tile 2 loads `fw/song.s`. OWN gives
the CAN wire (uio0) to tiles 0 and 1 (wired-AND) and the stick, MIDI and
buzzer pins (uo2, uo3, uo4) to tile 2, so the CAN status pins never reach
the pads. All three start in one CTRL write, in the same cycle. While the
song plays, each CAN tile sends one more frame a second.

```sh
(bash tools/wf_capture.sh n3 45 500000 > captures/n3.log 2>&1 &); sleep 8; .venv/bin/python tools/bench_multi.py n3 --serial PORT --clock 50e6 captures/song/new_trim.mid --plan-out captures/song/n3_plan.json --seconds 30
```
It should end with `song flags: none (all on time)`, per CAN tile its
frames sent and every record `ok` (31 frames a tile, 62 in all, the first
pair arbitrated: tile 1 shows `02` then `01`), and `n3 OK`.

The two checks of the recording:

```sh
.venv/bin/python -c "import sys; sys.path.insert(0,'tools'); import ad3_capture as a; t,s=a.read_capture('captures/wf/n3.csv'); a.write_vcd('captures/wf/n3.vcd', t, {0: a.signal(s,'0')})"
sigrok-cli -i captures/wf/n3.vcd -P can:can_rx=dio0:nominal_bitrate=250000:sample_point=87.5 -A can=id:data:ack-slot:warnings
```
You should see 62 frames, identifiers 0x244 and 0x245, each with `ACK
slot: ACK`, and no warning.

```sh
.venv/bin/python tools/song.py check captures/wf/n3.csv --plan captures/song/n3_plan.json --midi-ch none --buz-ch 1
```
Every buzzer edge should be within a few microseconds of the plan, as in
4.7. The OLED shows the text; the stick follows the song.

### 6.3 N = 2: two runs

**(a) CAN between the two cores, decoded by the AD3:** sections 5.1 to
5.5 as written (now recorded at 500 kS/s).

**(b) The song on core 0, the OLED and the LEDs on core 1, at the same
time.** OWN gives MIDI and the buzzer (uo3, uo4) to tile 0 and the OLED
(uio2, uio3) and the stick (uo2) to tile 1. While tile 0 plays, tile 1
writes text on the OLED, is then reloaded with `fw/ws2812.s` and changes
the stick's colour every 2 s. Reloading tile 1 must not disturb tile 0:
the song's flags and the buzzer check show it.

```sh
(bash tools/wf_capture.sh n2 45 500000 > captures/n2.log 2>&1 &); sleep 8; .venv/bin/python tools/bench_multi.py n2 --serial PORT --clock 50e6 captures/song/new_trim.mid --plan-out captures/song/n2_plan.json --seconds 30
```
It should print `song flags: none (all on time)`, `oled (tile 1): 10
writes, status 00 ...`, the reload, the stick frames, and `n2 OK`.

```sh
.venv/bin/python tools/song.py check captures/wf/n2.csv --plan captures/song/n2_plan.json --midi-ch none --buz-ch 1
```
```sh
.venv/bin/python -c "import sys; sys.path.insert(0,'tools'); import ad3_capture as a; t,s=a.read_capture('captures/wf/n2.csv'); a.write_vcd('captures/wf/n2.vcd', t, {3: a.signal(s,'3'), 4: a.signal(s,'4')})"
sigrok-cli -i captures/wf/n2.vcd -P i2c:scl=dio3:sda=dio4 -A i2c=address-write:data-write
```
You should see writes to address 0x3C (the OLED), every byte ACKed.

Limits (from the driver, not yet measured on the board): the stick frame
is 4 LEDs (a frame must fit the 16-byte inbox whole, since the bridge
delivers a byte about every 87 us and `ws2812.s` takes one every 10 us);
the OLED frame takes about 0.5 to 0.9 s of song loops; reloading tile 1
takes 4 to 6 song loops.

### 6.4 After stages 1 and 2 (D-071)

The three bench runs of D-071 replace 6.2 and 6.3 on the FPGA build of
the latest tag: (1) controller, target, and an analyser that injects a
fault (crossbar v2 pass-through, stage 2); (2) the USB keyboard on Ahan's
Mac (stage 1, `usb_hid_keyboard.s`); (3) the melody. `bench_multi.py`
gains them as they land.


## 7. The protocol catalogue (firmware session)

This section belongs to the firmware session: `docs/FACTORY.md`,
`docs/PROTOCOLS.md`, decision F-007 in `docs/FACTORY_LOG.md`.

The catalogue's protocols run on the board one at a time. The AD3 records
them, and each is judged by its own hidden test's check: sigrok's decoder
must read the message from the recording, exactly as on the RTL. Every
catalogue protocol uses pins from one set of ten. Those ten are wired to
the AD3 once (7.1), so no protocol after that needs a new wire.

### 7.1 Wiring, once: ten AD3 wires

Wire with both USB cables unplugged, one wire at a time. Nothing from
sections 1 and 6.1 moves: DIO 0 to 4, the OLED, the stick and the buzzer
stay where they are. If DIO 5 is on the heartbeat (J5-12), it can stay
too. Ground is already shared (J5-4 to the AD3's ground).

Hole positions use section 0's layout: the Dock lies flat with the USB-C
port on the right. In each 2x6 socket, the top row is pins 1, 3, 5, 7, 9,
11 and the bottom row is pins 2, 4, 6, 8, 10, 12, both counted from the
left.

| AD3 wire | Dock pin | The hole | Keyer pin | Kind |
|---|---|---|---|---|
| DIO 6 | J5-8 | middle socket, bottom row, 4th from the left (just below the buzzer's J5-7) | uo5 = pin 21 | output |
| DIO 7 | J5-9 | middle socket, top row, 5th | uo6 = pin 22 | output |
| DIO 8 | J5-10 | middle socket, bottom row, 5th | uo7 = pin 23 | output |
| DIO 9 | J4-9 | right socket, top row, 5th (just right of the OLED's SCL, J4-7) | uio4 = pin 4 | bidirectional, the board's weak pull-up |
| DIO 10 | J4-10 | right socket, bottom row, 5th | uio5 = pin 5 | bidirectional |
| DIO 11 | J4-11 | right socket, top row, 6th (last) | uio6 = pin 6 | bidirectional |
| DIO 12 | J4-12 | right socket, bottom row, 6th (last) | uio7 = pin 7 | bidirectional |
| DIO 13 | J6-5 | left socket, top row, 3rd | ui3 = pin 11 | input, the board's weak pull-down |
| DIO 14 | J6-6 | left socket, bottom row, 3rd | ui4 = pin 12 | input |
| DIO 15 | J6-7 | left socket, top row, 4th | ui5 = pin 13 | input |

Take a photo before power. The AD3's DIO lines are 3.3 V LVCMOS, like the
FPGA's pins, and are protected from -20 V to +20 V (FACTS_PROTOCOLS B1).
While Logic records, the AD3 only listens. Its DIO lines share one pull
setting: pull-up, pull-down, keeper or none (B1). If that pull is set to
pull-up, it can outweigh the board's weak pull-down on the three `ui`
inputs. A protocol that receives on a `ui` pin then needs the pull set to
none or pull-down. The transmitters below do not care.

### 7.2 The catalogue's workspace, once

As in 3.1, with all sixteen channels:

1. Open WaveForms > Logic. Add > Signal for each of DIO 0 to DIO 15,
   keeping the default names. Add no interpreter.
2. File > Save Workspace As `tools/wf/keyer_catalogue.dwf3work` (in the
   repo, next to `keyer_bench.dwf3work`), then quit WaveForms.

The bench workspace of 3.1 stays as it is, for sections 4 to 6.

### 7.3 One protocol

Load the bitstream of section 5.1 or 6.2. Then:

```sh
.venv/bin/python tools/bench_catalogue.py ID --serial PORT
```

`ID` is the protocol's decoder id, as in `docs/PROTOCOLS.md`. The runner
does this:
1. Builds the firmware for 50 MHz.
2. Loads it on core 0. On a Keyer-N build, OWN gives every pin to core 0.
3. Puts the test message in its inbox.
4. Starts a 10 s recording at 1 MS/s (`tools/wf_capture.sh` with the
   workspace of 7.2), waits 8 s, then starts the firmware.
5. Judges the recording.

It ends with `ID PASS: ... decoded by sigrok, as on the RTL` or `ID FAIL
...` with the reason. The recording is kept as `captures/wf/cat_ID.csv`.
`--csv FILE` judges an existing recording again without the board.

Record mode streams at about 1 MS/s (FACTS M15). A protocol whose
shortest pulse is under about 4 us is run slower on the bench where it
allows that (a clocked bus), or it is listed in PROTOCOLS.md as
simulation-only. The AD3's 32 Ki-sample buffer at a higher rate (B2) is
the way to record those later. A protocol where Keyer receives needs the
other side on the wire. The runner refuses such a case until it has a
stimulus (the AD3's pattern generator, or a transmitter on another core).

### 7.4 The first five

The draw (`docs/catalogue.md` section 5, drand round 34880212) put these
first. 7.1's wiring covers all five, because their judges may use only
the bench pins. Each one's exact pins and its expected output are added
here when its judge exists.

| Order | Protocol | Keyer's likely side | Bench recording |
|---|---|---|---|
| 1 | `ir_rc6`, IR RC-6 (the demodulated line) | transmitter, one output | 444 us units: Record mode at 1 MS/s |
| 2 | `flexray`, FlexRay | transmitter, one output | 2.5 Mbit/s, 400 ns bits: too fast for Record mode. It needs the buffer at 25 MS/s or more (32 Ki samples, B2), or it is simulation-only. Section 4 of the catalogue doubted it on rate |
| 3 | `sle44xx`, SLE44xx memory card | reader or card; the other side drives `io` | clocked, slow. Its bench run needs the other side on the wire: the reader runs on a second core (8.6 item 3) |
| 4 | `tdm_audio`, TDM audio | the master: clock, frame and data, three outputs | a bit clock of at most 250 kHz on the bench (4 samples a bit) |
| 5 | `wiegand`, Wiegand | transmitter, `d0` and `d1` outputs | 50 us pulses: Record mode at 1 MS/s |

## 8. The bench evening (firmware session; F-011 c, F-012 3)

**What was run (2026-12-26).** Filmed on 2026-12-25: 8.5 (`lin`, `midi`, the MIDI version and its delay), 8.8, 8.11 and 8.6 as one video of seven tests; 8.10 (the protocol sweep) as a second video, its fourth take on 2026-12-26. Rehearsed, not filmed: 8.7. **Not run: 8.2, 8.3 and 8.5's LED version** (8.12 was in this list until 2026-12-27). 8.4 was run on 2026-12-26, not filmed: a first run at 16:44 failed on the harness (FACTORY_LOG FB-061) and the run at 18:13 passed (the display back from the replay, and sigrok reading the same 106 writes in the recorded and the replayed I2C). The text below is the plan as it was written before the evening; the results are in 8.9 and `docs/bench_1225.md`.

**Added on 2026-12-27 (one night at the bench, nothing filmed; FACTORY_LOG F-028).** 8.12, the USB keyboard on the Mac: a fail at 00:51 on the harness's limit for the host's ACK (FB-064), a pass at 00:57. 8.14, the OLED written at I2C Fast-mode with the rate measured: pass at 01:18, 378.8 kHz measured for the 400 kHz asked. 8.15, the receive sweep with the AD3's pattern generator as the sender: 19 of 21 at 01:41, both fails the harness's (FB-066), and 21 of 21 at 02:02. 8.13: the 60 MHz build loaded and one 10BASE-T frame recorded on TX+ at 02:12, pass; the run into a real network port was made that afternoon (8.16: 15:58, pass). Every run in the ledger, fails included: 8.9 and `docs/bench_1225.md`.

This section belongs to the firmware session (`docs/FACTORY.md`, F-011 and
F-012 in `docs/FACTORY_LOG.md`). It is one evening, 2026-12-25 or 12-26,
in this order, and it is also the video shoot. All the wiring is done
first (8.1), so nothing moves between runs except the OLED's power wire
in 8.4, the stick's DIN wire in 8.5's LED version (out and back), and AD3
DIO 9 and DIO 10 for the USB keyboard in 8.12 (moved to the breadboard,
then back before 8.10). What must be on the desk is listed in 8.0b.
Every run has been run first on the golden model (the tests named in each
step). When you say "I'm at the bench", the session walks you
through it one step at a time and writes each result in 8.9 with the
hardware tag and the FPGA build. The shots and their order for the edit
are in `docs/VIDEO.md`. After the evening the bench stays wired and
powered for the overnight marathon (8.10).

**Filming.** Each run has a **Film** line: what is worth filming, and where
to point the camera. Two recordings run side by side: the phone on a stand
over the Dock (the OLED, the LED stick and the buzzer in view), and a
screen recording of the Mac (QuickTime Player > File > New Screen
Recording) for the terminal. Start both before a run marked for filming
and stop them after its last line. Film nothing that plays the bought song
(D-060): 8.7 and 8.8 use your own melody only.

**The commands (2026-12-25).** Each remaining run has one short command,
`bench RUN`, which Ahan starts himself in the filming terminal. Open that
terminal with `~/keyer/Keyer.command` (double-click it, or
`open ~/keyer/Keyer.command`): large text, the prompt `keyer %`, and no
path to the repo on screen. `bench` alone lists the commands
(`tools/evening.py`). Each one checks what it needs first (the Dock
answering with 3 tiles, `keyer.fs` being the bitstream recorded in 8.9,
the AD3's workspaces, WaveForms closed), runs its section's steps below
with their output, asks you the questions the section asks (y/n, or Enter
after a wire step), keeps everything in
`captures/bench_1225/RUN_TIME.log`, and ends with one line, `8.4 pass` or
`8.4 fail: why`. `bench 8.7` is the GarageBand shot with its own screen
and nothing around it; `bench 8.10` is the marathon with its large
running count. 8.12 has no command until its cut cable is worked out with
the session.

| `bench` | Runs |
|---|---|
| `ready` | 8.0's `openFPGALoader` and `mcid` (tiles 3), then the display's KEYER screen |
| `8.2`, `8.3` | the sweep; then the last step shown and the first not shown |
| `8.4` | steps 1 to 4 with both AD3 recordings; Enter after the power wire; y/n for the display |
| `8.5-lin`, `8.5-midi`, `8.5-live` | 8.5's fault rows, and the 20 runs for the WaveForms window |
| `8.5-led`, `8.5-led-film` | the LED version's steps 2 and 3 (wire L1 before, L2 after) |
| `8.5-song`, `8.5-delay` | the MIDI version's steps 2 and 3, and step 4, with `final2_45.mid` |
| `8.6` | the five rows, each pass or fail, all five run |
| `8.7` | `tools/bench_garageband.py run` |
| `8.8` | the run, then the CAN and song checks of its recording |
| `8.11` | `tools/bench_devices.py` (DIO 2 on the stick's row first) |
| `8.10` | `caffeinate -i ... bench_marathon.py run --resume --board` |

**The order, as changed on the evening (F-023).** W1 to W4 only, then the
filmed runs: 8.2, 8.3, 8.4, 8.5, 8.7, 8.8, 8.11 (AD3 DIO 2 onto the
stick's data line just before), 8.12 (DIO 9 and DIO 10 in its own steps
U1 and U3). Then W5 to W13, 8.6, and 8.10 last. The filmed runs use DIO 0
to 6 only.

| Run | What | About | Film |
|---|---|---|---|
| 8.2 | the OLED's fastest I2C clock | 10 min | short: one step that passes, one that fails |
| 8.3 | the WS2812 stick's timing margin | 15 min | yes: the LEDs as the timing moves |
| 8.4 | capture and replay of the OLED's start-up | 10 min | **yes, the best shot**: the display dark, then back from the replay |
| 8.5 | fault injection: one core sends, one flips a bit, one captures; then the LED version and the MIDI version | 30 min and your melody's length | **yes**: the terminal lines, caught and silent; the LED version is **the first shot of the edit**; the MIDI version's changed note |
| 8.6 | the first five drawn protocols on the FPGA | 20 min | optional: the PASS lines |
| 8.7 | your own melody on the buzzer and the stick | 10 min | **yes**: sound and lights |
| 8.8 | three cores at once: CAN between tiles 0 and 1, your melody on tile 2 | 10 min | **yes**: the OLED text, the stick and the buzzer, all from one chip |
| 8.11 | the real devices from three tiles at once: text on the OLED, a frame on the stick, a tone on the buzzer, each judged by sigrok | 10 min | **yes**: the three at once |
| 8.12 | Keyer as a USB keyboard on the Mac, through a hub; then the wires back | 40 min with the wiring | **yes**: TextEdit filling with text nobody types, Caps Lock both ways |
| 8.10 | overnight: the bench marathon, unattended | 1 to 2 h | no |

**The two videos (2026-12-25, F-024).** The music demo is finished; the
rest is hardware validation, filmed as two time-lapses with no wire moved
during either. The wiring is 8.1's whole set (W1 to W13 and DIO 2 on the
stick's data line), checked on the board with `bench lines`: every AD3
line toggles at its own pin's rate, or the check names the wire.

From 2026-12-25 evening the screen and the OLED call the second run the **protocol sweep** (`bench sweep`; `bench video2` and `bench marathon` still start it; F-025). The first is `bench validate`.

1. Double-click `~/keyer/Keyer.command` (the prompt `keyer %`, large
   text). Both USB cables in, the Dock's propped up.
2. `bench ready` (loads `keyer.fs`, checks 3 tiles, KEYER on the OLED).
3. **Video 1:** start the phone's time-lapse, then `bench video1 film`.
   It checks every wire first (a loose one stops it before it starts and
   says which), then runs 8.2, 8.3, 8.5-lin, 8.5-midi, 8.5-song,
   8.5-delay, 8.8, 8.11 and 8.6. It stops only for 8.2's and 8.3's
   questions: look at the display (8.2) or the stick (8.3) and type `y`
   or `n`. A fail is recorded and the next run goes on. About 25 minutes.
4. **Video 2:** start a new time-lapse, then `bench video2 film`: the
   wire check, then the marathon (60 protocols, about an hour) with its
   running count at the top in large letters.

The top of the screen shows what is tested, the time, the result, the
build and every result so far; between runs the OLED shows the test, its
result and the running tally, and the stick turns dim green (pass) or dim
red (fail). At the end of each video the command writes
`docs/bench_1225.md` (the one-page summary: each test, what judged it,
the result, its log), appends the runs to 8.9 (and video 2's to
`docs/bench_marathon.md` section 5, beside the registered prediction),
commits and pushes, then converts the AD3 recordings to gzipped edge-only
VCDs and pushes them too. Leave the window open until it prints
`all done: you can close this window`.

Each log line carries its wall-clock time; every run's log is in
`captures/bench_1225/` with the files it wrote next to it, and
`captures/bench_1225/results.jsonl` lists every run, practice ones
included.

### 8.0 Before the evening: the build

Build on the Mac before any wiring (the board does not need to be
plugged in to build). Every result is recorded with the hardware tag and
the FPGA build it ran on. Note what the bitstream was built from:

```sh
git describe --tags --always --dirty
```
```sh
NCORES=3 bash fpga/tangprimer25k/build.sh
```
```sh
USB=1 NCORES=3 bash fpga/tangprimer25k/build.sh
```
The second build is for 8.12 only: the same three-core design with the
FPGA's weak pull-ups off on J4-9 and J4-10 (uio4 = D+, uio5 = D-), written
to `fpga/tangprimer25k/build/keyer_usb.fs` next to `keyer.fs`. Its
`Timing:` line must say at least 50 MHz achieved (64.6 MHz when it was
built for commit 328f8e0, about 3.5 minutes).
```sh
openFPGALoader -b tangprimer25k fpga/tangprimer25k/build/keyer.fs
```
```sh
.venv/bin/python tools/keyerhost.py --serial PORT mcid
```
You should see `tiles 3`. Below, `BUILD` is the first command's output
with ` N=3` added, for example `keyer-s3-4-g1a2b3c4 N=3`.

The `openFPGALoader` and `mcid` commands are run after the wiring and its
photo (8.1, last step), when the Dock is plugged in.

### 8.0b Before the evening: what must be on the desk

Tick each box before 8.1. Everything under "already on the bench" is what
8.1's starting point and its W-steps use; only 8.12 (the USB keyboard)
needs anything new. Nothing new is needed for 8.11.

Already on the bench:

- [ ] the Mac, with the repo, its `.venv`, WaveForms and sigrok's
      decoders, as for section 7
- [ ] the Tang Primer 25K Dock and its USB-C cable (the Mac's first port)
- [ ] the AD3, its flywire leads and its USB cable (with whatever adapter
      takes it into the Mac now)
- [ ] the SSD1306 OLED module, on J4 (8.1's starting point)
- [ ] the WS2812 stick, DIN on J5-5, 5 V from J3-11 through a breadboard row
- [ ] the buzzer module, S through breadboard row 25
- [ ] the breadboard (rows 25, 30, 35 and 40 in use after 8.1)
- [ ] the two jumpers of W2 and W4
- [ ] the phone and its stand, for filming

New, for 8.12 only:

- [ ] **a USB hub** with a USB-C plug for the Mac's second port, at least
      one USB-A port for the breakout, and a port the AD3's cable fits
      (the AD3 moves onto the hub for 8.12). Data ports, not charge-only
      ones. Whether the AD3 gets enough power through a hub is not known
      here: if WaveForms does not find it through the hub, say so.
- [ ] **a USB-A male breakout**: a USB-A plug on a small board, its pins
      labelled VBUS (or 5V), D-, D+ and GND. A plug, not a socket: it goes
      into the hub. Without one, an old USB-A cable cut open works only
      once each of its wires has been matched to its contact with a
      multimeter's continuity test: the repo has no fact on the plug's
      contact order or on wire colours, so the session cannot tell you
      which wire is which. The breakout is the safer choice.
- [ ] **one 1.5 kohm resistor**: the low-speed pull-up on D- (FACTS U14).
- [ ] **six jumpers**: three male-to-male (U2, U4 and U5 below: Dock
      socket to breadboard) and three for the breakout's D+, D- and GND
      (U7 to U9): female-to-male if the breakout has header pins. Tell me
      what its pins are before the evening.
- [ ] **a piece of tape** (electrical or masking) to cover the breakout's
      VBUS pin.

### 8.1 The wiring, the whole evening, one wire at a time

Both USB cables unplugged for every step (the Dock's and the AD3's). Hole
positions use section 0: the Dock flat, USB-C debugger port on the right;
in each 2x6 socket the top row is pins 1, 3, 5, 7, 9, 11 and the bottom
row 2, 4, 6, 8, 10, 12, counted from the left. J4 is the right socket, J5
the middle, J6 the left. Do one step, say "done", and wait for the next.
The AD3 only listens; never use its V+ or V- wires.

**Starting point.** The bench as you left it on 2026-12-15 (sections 1,
2.5 to 2.8 and 4.6's result): the OLED on J4-1, J4-3 and, through
breadboard rows 30 and 35, J4-7 and J4-8 with AD3 DIO 3 and DIO 4; the
stick's DIN on J5-5, its GND on J5-3, its 5 V from J3-11 through a
breadboard row; the buzzer module's S through breadboard row 25 with J5-7
and AD3 DIO 1, its + on J5-2 and - on J5-4; AD3 DIO 0 on J5-6; the AD3's
ground on J5-4.

| Step | Wire | From | To | Why |
|---|---|---|---|---|
| W0 | none | | | Send a photo of the bench as it is. The session checks it against the starting point before anything moves. |
| W1 | AD3 DIO 5 | wherever it is (J5-12, the heartbeat, or loose) | J4-5: right socket, top row, 3rd hole from the left | uio0, the flipped copy in 8.5 |
| W2 | a jumper | J5-8: middle socket, bottom row, 4th hole from the left (just below the buzzer's J5-7) | breadboard row 40 (an empty row, away from 25, 30 and 35) | uo5, the line every catalogue transmitter uses |
| W3 | AD3 DIO 6 | | breadboard row 40 | records uo5 itself |
| W4 | a jumper | breadboard row 40 | J6-9: left socket, top row, 5th hole from the left | uo5 into ui7: the crossbar's input for 8.5 |
| W5 | AD3 DIO 7 | | J5-9: middle socket, top row, 5th | uo6 |
| W6 | AD3 DIO 8 | | J5-10: middle socket, bottom row, 5th | uo7 |
| W7 | AD3 DIO 9 | | J4-9: right socket, top row, 5th | uio4 |
| W8 | AD3 DIO 10 | | J4-10: right socket, bottom row, 5th | uio5 |
| W9 | AD3 DIO 11 | | J4-11: right socket, top row, 6th (last) | uio6 |
| W10 | AD3 DIO 12 | | J4-12: right socket, bottom row, 6th (last) | uio7 |
| W11 | AD3 DIO 13 | | J6-5: left socket, top row, 3rd | ui3 |
| W12 | AD3 DIO 14 | | J6-6: left socket, bottom row, 3rd | ui4 |
| W13 | AD3 DIO 15 | | J6-7: left socket, top row, 4th | ui5 |
| W14 | none | | | Photo before power. The session checks every wire in it. |
| W15 | USB | | | Plug in the Dock and the AD3; load and check the build (8.0's `openFPGALoader` and `mcid`: `tiles 3`). |

After W13 all sixteen AD3 lines are in use: DIO 0 MIDI (J5-6), 1 buzzer
(row 25), 2 the stick's DIN if section 4 left it there (8.10 records
uo2 on it), 3 and 4 the OLED's SCL and SDA (rows 30 and 35, J4-7 and
J4-8), 5 uio0 (J4-5), 6 uo5 (row 40), 7 to 15 the bench set of 7.1. The
jumper from uo5 to ui7 stays all evening: nothing else reads ui7, and an
input cannot drive anything. J4-6 (uio1, right socket, bottom row, 3rd)
stays empty: 8.5's LED version puts the stick's DIN there for a few
minutes (L1 and L2). Sections 1 and 7.1 give the same pins as tables.
The AD3's pull setting (7.1) must not be pull-up for the `ui` inputs; the
catalogue's workspace leaves it at none.

**The catalogue's workspace, after W15.** 8.5, 8.6, 8.8 and 8.10 record
all sixteen lines with `tools/wf/keyer_catalogue.dwf3work` (7.2), which is
not in the repo yet (only `keyer_bench.dwf3work`, DIO 0 to 4, is). With
the AD3 plugged in: open WaveForms > Logic, Add > Signal for each of
DIO 0 to DIO 15 with the default names and no interpreter, File > Save
Workspace As `tools/wf/keyer_catalogue.dwf3work`, and quit WaveForms.
Without it the first recording of 8.5 stops with `no workspace`.

### 8.2 Run 1: the OLED's fastest I2C clock

**Status, 2026-12-26: not run.** This run was left out of the filming and has not been run on the board; what follows is the procedure and its prediction, not a result. 8.9 has no result for it.

**Film:** short. The display with one step's text, then the step where it
stops showing it; the terminal's question and your `y` or `n`.

The SSD1306 datasheet promises 400 kHz (tcycle at least 2.5 us,
FACTS_PROTOCOLS B3). This finds what the module on the bench really
accepts, with its own pull-ups. Each step reloads `fw/i2c_master.s` with a
shorter bit (I2C_Q, a third of a bit, in cycles), sends the whole start-up
and a frame that says the step's rate, and asks you whether the display
shows it.

```sh
.venv/bin/python tools/bench_rates.py --serial PORT --clock 50e6 --build "BUILD" oled
```
At each step it prints, for example, `step 4: does the display show
exactly RATE 403 KHZ / STEP 4? [y/n]`. Look at the display and type `y`
only if both lines are there, exactly, and nothing else. The steps go from
94 kHz to 1471 kHz (what each puts on the wire, from the model:
`.venv/bin/python tools/bench_rates.py table`). At the first `n`, or a
write the display does not ACK, it repeats that step and the one before
once more, then stops. It ends with `saved captures/bench/oled_rate.json`.
Tell me the last step that passed and the first that failed.

### 8.3 Run 2: the WS2812 stick's timing margin

**Status, 2026-12-26: not run.** This run was left out of the filming and has not been run on the board; what follows is the procedure and its prediction, not a result. 8.9 has no result for it.

**Film:** yes. The stick close up: dim blue, then dim white, as each step
moves the timing, and the step where the colour goes wrong.

The datasheet's high times are T0H 0.40 us and T1H 0.80 us, each within
150 ns (FACTS O1). This finds where the stick really starts to misread.
Each step reloads `fw/ws2812.s` with one high time moved by 40 ns and
lights the first 4 LEDs:

- first T0H goes up from 400 ns to 720 ns, with the LEDs **dim blue**
  (almost every bit a 0: a 0 read as a 1 lights another colour);
- then T1H goes down from 800 ns to 480 ns, with the LEDs **dim white**
  (half the bits are 1s: a 1 read as a 0 dims or blanks an LED).

```sh
.venv/bin/python tools/bench_rates.py --serial PORT --clock 50e6 --build "BUILD" ws
```
At each step type `y` only if all 4 LEDs show that colour and none
another; the other 4 LEDs keep whatever they showed before. Each sweep
stops at its first `n`, after repeating it and the step before. It ends
with `saved captures/bench/ws_margin.json`. Note: the stick runs at 5 V
with a 3.3 V data line, below the datasheet's 0.7 VDD (1.1, FACTS M13), so
the margin measured is this wiring's.

### 8.4 Run 3: capture and replay, the OLED's start-up with no firmware

**Status: run on 2026-12-26, not filmed.** 16:44 fail (the harness, FACTORY_LOG FB-061), 18:13 pass, with the check of QA F24 (`bench_replay.py compare`: the two recordings hold transfers, are the same, and are the writes of the text written); both are in 8.9. Between the two, the steps were tried on the board outside the ledger: the record ended every write in its STOP, but `compare` had not finished on recordings that long (FB-062: longer recordings, and the idle time cut before sigrok).

**Film:** yes, the best shot of the evening. Keep the display in frame
from step 1 to step 3: the text appears (step 1), you pull the power wire
and the display goes dark (step 2), and it comes back with the same text
from the replay, with no firmware running (step 3).

Tile 0 sends the OLED's start-up (init, window, a full frame with the
text) in short writes; tile 1, running nothing, records each write with
its capture engine. Then every core is stopped, and tile 1 replays the
recordings on the same two pins. The display must come up the same.

1. Record, and let the AD3 record the bus too:
   ```sh
   (bash tools/wf_capture.sh replay_rec 40 1000000 > captures/replay_rec.log 2>&1 &); sleep 8; .venv/bin/python tools/bench_replay.py --serial PORT --clock 50e6 record "REPLAYED BY KEYER"
   ```
   It prints one line a write (`write 12: 14 bytes, 300 entries`), then
   `record: 106 writes, ... saved to captures/replay/oled.json`. The
   display shows REPLAYED BY KEYER. Each write's recording has already
   been decoded and compared with the bytes sent; any mismatch stops it.
2. Unplug the OLED's VCC wire at J4-1, count two, plug it back. The
   display goes dark (it has lost its settings and its picture).
3. Replay, with the AD3 recording again:
   ```sh
   (bash tools/wf_capture.sh replay_rep 40 1000000 > captures/replay_rep.log 2>&1 &); sleep 8; .venv/bin/python tools/bench_replay.py --serial PORT --clock 50e6 replay
   ```
   It ends with `replayed 106 recordings, no underrun`. **Look at the
   display: it should show REPLAYED BY KEYER exactly as after step 1.**
   Tell me what it shows.
4. sigrok reads both recordings:
   ```sh
   .venv/bin/python tools/bench_replay.py compare captures/wf/replay_rec.csv captures/wf/replay_rep.csv
   ```
   It should say `the same`: every transfer, byte and ACK equal.

On the model (`tools/test_bench_replay.py`) the replay's transfers equal
the recording's, the replay never underruns, and a recording without its
STOP is refused.

### 8.5 Run 4: fault injection, one core sends, one flips a bit, one captures

The fault matrix (`docs/faults.md`) on the board. Tile 0 sends a frame of a
catalogue protocol on uo5. The jumper of W4 brings uo5 into ui7, and the
crossbar passes it to uio0 with one bit's XOR, owned by tile 1, and to
uio2 without (`docs/faults.md` section 1). Tile 1 inverts uio0 for one
bit time at the place rule 3 picks; tile 2's capture engine records both
copies. The AD3 records uo5 (DIO 6), the clean copy (DIO 3, on the OLED's
SCL wire; the display ignores it, as no START is sent on SDA) and the
flipped copy (DIO 5). sigrok then reads the clean copy and the flipped
copy with the protocol's own decoder.

Two protocols, both on the same wire:
- `lin`: LIN has a checksum, so the decoder should catch the flipped bit;
- `midi`: MIDI has no check, so the decoder should show a different
  message and say nothing.

Predictions, from the golden model at 50 MHz (`tools/bench_faults.py ID
--model`, 2026-12-21), registered here before any board run:

| Row | The flip (model, 50 MHz) | Prediction |
|---|---|---|
| `lin` | 2604 cycles (52.1 us, one bit) at cycle 106884, 2137.6 us after the line's first edge | caught: `lin-1 Errors: Checksum invalid` |
| `midi` | 1600 cycles (32.0 us, one bit) at cycle 60814, 1216.2 us after the line's first edge | silent: the note-on's velocity 64h becomes E4h, so the decoder shows `UNHANDLED DATA: 0x90 0x3c` and `Channel 5: pitch bend change` in place of the note, with no warning (rule 6's words) |

**Film:** yes. The terminal, from the command to its last line; the
`board:` line is the result (caught, or silent with what the decoder
showed instead).

```sh
.venv/bin/python tools/bench_faults.py lin --serial PORT --build "BUILD"
```
It prints the model's prediction, then (about 15 s: an 8 s lead and a
10 s recording) four lines:
- `tile 2's capture: the copies differ once, for 2604 cycles ...; equal
  to the model's, entry for entry`;
- `AD3: the copies differ once, for 52 us, 2138 us after the line's first
  edge` (within a microsecond or two: the AD3 samples at 1 MS/s);
- `board: caught (lin-1 Errors: Checksum invalid)`;
- `as the model's prediction`, then `saved captures/bench/faults_lin.json`.

Then the same for `midi`:
```sh
.venv/bin/python tools/bench_faults.py midi --serial PORT --build "BUILD"
```
expecting `board: silent (decoded differently, no error annotation: ...)`.

If the capture is not equal to the model's, or the AD3 shows no flip or
more than one, stop and tell me the lines: that is a harness or wiring
fault (rule 7), not a result.

**The trace for the film** (no board): each recording drawn as a picture,
the flipped bit shaded red, to show beside the terminal:
```sh
.venv/bin/python tools/trace_svg.py captures/wf/fault_lin.csv -o captures/bench/fault_lin.svg --ch 6=uo5 --ch 3=clean --ch 5=flipped --from-edge 3 --at-us 2137.6 --span-us 600 --diff 3,5 --title "lin: tile 1 flips one bit"
```
```sh
open captures/bench/fault_lin.svg
```
It prints `1 differing span(s) at 2137... us for 52... us`. For `midi`,
the same with `fault_midi`, `--at-us 1216.2 --span-us 400` and its title.

**The live shot** (VIDEO.md shot 3). The WaveForms app shows the copies
as they happen while the board repeats the `lin` run. Once, in the GUI:
open Logic with DIO 3, 5 and 6; set the mode to Repeated, the rate to
10 MHz and the samples to 32 Ki (3.3 ms); trigger on a falling edge of
DIO 6 with the trigger near the left; leave the app open (it holds the
AD3, so no other run can record meanwhile). Then:
```sh
.venv/bin/python tools/bench_faults.py lin --serial PORT --build "BUILD" --live 20 --every 3
```
Each of its 20 lines, one every 3 s, is tile 2's verdict (`the copies
differ once, for 2604 cycles ...`), and each run redraws the GUI with the
flipped bit about two thirds of the way across. Quit WaveForms afterwards
(later runs script it themselves). On the model: `tools/test_bench_faults.py
test_live_mode_on_the_model`. On the model: `tools/test_bench_faults.py`
(the board's host writes on a three-tile golden model give tile 2's
capture equal to the plan's; a recording made from the model's pads is
judged as the model; with KEYER_FAULTS=1 also `lin`).

**The LED version: a flipped bit you can see** (F-016 3; VIDEO.md shot
4). **Status, 2026-12-26: not run** on the board (left out of the filming); the steps and the prediction below stand as written, with no result. The same three cores, but the line is the
LED stick's data, so the flipped bit is a colour. Tile 0 runs
`fw/ws2812.s` on uo5 (the jumper of W2 and W4 takes it to ui7) and sends
4 LEDs, each dim blue (green 0, red 0, blue 8). The crossbar passes the
line to uio1, where the stick's DIN goes for this run, and to uio0 (AD3
DIO 5), both with tile 1's XOR, and to uio2 without. On every second
frame tile 1 inverts the line for 0.40 us, starting exactly where frame
bit 56 falls: LED 2's red top bit leaves tile 0 as a 0 (high 0.40 us) and
reaches the stick as a 1 (high 0.80 us). LED 2 turns red (red 128); the
other three stay dim blue. Tile 2 records the three copies of every frame.
The tool reads them with the WS2812B model of
`tools/protomodels_ws2812.py` and compares them with the model's capture,
entry for entry. LEDs 4 to 7 get no data and keep what they showed.

Predictions, from the golden model at 50 MHz (`tools/bench_faults.py
--ws2812 --model`, 2026-12-22), registered here before any board run:
the flip starts 3492 cycles (69.8 us) after the frame's first rise and
lasts 20 cycles; on the stick's copy bit 56 is high 40 cycles (0.80 us),
then low 22 (0.44 us), inside the datasheet's windows (FACTS O1, as
`tools/protomodels_ws2812.py` has them); the clean frame
reads 4 x `#000008`, the flipped one `#000008 #000008 #800008 #000008`.
A flip one slot (2 cycles) early or late would read as 97 bits with timing
errors, so a frame equal to the model's also shows the flip landed exactly.

1. **Wire L1.** Quit WaveForms. Both USB cables out. Move the stick's
   DIN wire from J5-5 (middle socket, top row, 3rd hole from the left) to
   J4-6 (right socket, bottom row, 3rd hole from the left, just below
   DIO 5 in J4-5). If AD3 DIO 2 rides on that wire, it goes with it.
   Nothing else moves. Send a photo, then plug both
   cables back in and load and check the build (8.0's `openFPGALoader`
   and `mcid`: `tiles 3`).
2. One clean frame, then one flipped frame, 3 s apart:
   ```sh
   .venv/bin/python tools/bench_faults.py --ws2812 --serial PORT --build "BUILD"
   ```
   It prints the model's prediction, then two lines a frame: tile 2's
   verdict and the colours the stick's copy carried.
   - Frame 1, clean: `the copies are equal; equal to the model's, entry
     for entry (192 entries)`, `every LED as sent`. The stick: four LEDs
     dim blue.
   - Frame 2, flipped: `the copies differ once, for 20 cycles, in frame
     bit 56`, `that bit is high 40 cycles (0.80 us), then low 22 (0.44
     us)`, `equal to the model's, entry for entry (193 entries)` and
     `LED 2 changes from #000008 dim blue to #800008 red`. The stick: LED
     2 (the third from the DIN end) red, the others dim blue.

   It ends with `board: every frame as the model's` and `saved
   captures/bench/ws_flip.json`. Tell me what the stick shows.
3. The film. Clean and flipped frames in turn, one every 2 s, 12 frames:
   LED 2 blinks between dim blue and red six times, about 24 s.
   ```sh
   .venv/bin/python tools/bench_faults.py --ws2812 --serial PORT --build "BUILD" --live 12 --every 2
   ```
   Each frame prints the same two lines as in step 2.
4. **Wire L2.** Both USB cables out. Move the stick's DIN wire back from
   J4-6 to J5-5. Plug both back in, and load and check the build as in
   step 1. 8.7 and 8.8 need the stick on uo2.

If a frame is not as the model's, stop and tell me the lines: that is a
harness or wiring fault (rule 7), not a result. Each command resets the
chip once, at its start: the stick's line then sits high on the FPGA's
pull-up until the crossbar drives it, and the first frame sets the four
LEDs whatever that did. No frame after it resets the chip.

**Film:** yes, the first shot of the edit. The phone close on the stick
(the first 4 LEDs fill the frame) for all of step 3; the screen recording
on the terminal. If the AD3's trace fits beside the terminal: before step
3, open WaveForms > Logic with DIO 3, 5 and 6, mode Repeated, rate
100 MHz, samples 32 Ki (328 us), trigger on a rising edge of DIO 6 near
the left, and zoom to the first 130 us. On every second frame DIO 5 has
one pulse twice as wide as DIO 3's, 69.8 us after the first rise. Quit
WaveForms before step 4.

On the model: `tools/test_bench_faults.py`, the `test_ws2812_` tests (one
LED changes, by one bit; no flip, no change; a flip one slot off is
refused; the `--live` run on a model wired as L1 leaves it).

**The MIDI version: your melody, one note changed in flight** (F-018 2;
VIDEO.md shot 5). The same three cores, with your melody. Tile 0 plays it
with `fw/song.s` as 8.7 does (the buzzer and the stick play its top line),
but sends its MIDI on uo5 in place of uo3 (`MIDI=21`, a symbol override;
the file is unchanged), so the jumper of W2 and W4 takes it to ui7 and AD3
DIO 6 records it. The crossbar passes ui7 to uio0 (DIO 5) with tile 1's
XOR and to uio2 (DIO 3, the OLED's SCL wire; the display ignores it, as no
START is sent on SDA) without. Tile 1 inverts uio0 for exactly one bit
time (32 us), the cell of bit 0 of the key byte of your melody's first
Note-On, so on the flipped copy that note's key is one higher (or one
lower, if the bit was 1) and no other byte changes. Tile 2's capture
engine records both copies from four bit times before that message. **No
wire moves**: the stick's DIN must be back on J5-5 (step 4, L2). DIO 0
(uo3) stays flat for this run.

Why that bit. A MIDI data byte has bit 7 at 0; setting it would make the
byte a status byte, another message, and the messages after it would read
differently too. Bits 0 to 6 give a key from 0 to 127; bit 0 moves it by
one, to the next note up or down, and leaves the channel, the velocity
and the Note-Off as they were (so a synth playing the flipped copy would
hold the changed note: its Note-Off names the original key). Why the
first Note-On: tiles 1 and 2 count from the line's first edge (song.s
raising the MIDI pin as it starts), and fault_at.s's timer reaches 15.3 M
cycles, 0.306 s at 50 MHz. So this run's plan starts your melody at its
first message (any silence before it left out) after a 0.05 s lead-in,
not 8.7's 0.5 s; `--note N` picks a later Note-On if it starts within
that reach.

Why you do not hear the change. The buzzer plays the top line from the
plan on song.s's thread 1, not from the MIDI line, so it plays your
melody as written; the changed note is in the MIDI, which the AD3 records
and sigrok and song.py decode. Hearing it would need firmware the repo
does not have: a MIDI receiver (a 31,250 baud UART reading uio0's pad,
running status, Note-On and Note-Off) that plays the received key on the
buzzer from a table of half-periods, on a tile that owns uo4, with
song.s's thread 1 moved off the buzzer.

Predictions, registered here before any board run. What does not depend
on your file (the golden model at 50 MHz on a made-up melody,
`tools/test_bench_faults.py`, 2026-12-23): tile 1's flip is 1600 cycles
(32.0 us) and covers exactly that bit's cell on uio0, so the copies
differ once, for one bit time; tile 2's capture shows that span and is
equal to the model's, entry for entry (64 entries); sigrok's `midi`
decoder (on `uart` at 31,250 baud) reads every message on the flipped
copy as on the clean copy except that Note-On, whose `note =` is one more
or one less, with the same channel and velocity and no warning; song.py's
decoder reads the whole melody as the plan on DIO 3, and on DIO 5 as the
plan with that one key changed. Your file's own numbers come from the
model: the session runs `tools/bench_faults.py --midi YOURFILE.mid
--model` before the evening (about two minutes; the board command then
reuses it) and writes them here:

| Your file, from `--model` | |
|---|---|
| the file | `captures/song/final2_45.mid`: the first 45 s of Ahan's own final2.0.mid (F-023), 1160 messages; the run starts at its first message after a 0.050 s lead-in |
| the Note-On changed: message number, bytes, sigrok's text | message 2 (Note-On 0), `90 2C 7F`, `Channel 1: note on (note = 44 'G#2', velocity = 127)`; its first start bit 49,984.2 us after uo5's first edge |
| its key and the new key, sigrok's text | key 44 becomes 45: `Channel 1: note on (note = 45 'A2', velocity = 127)`; bit 0 of the key, wire byte 1 of the message, bit time 2 of its 10 |
| the flip: microseconds after uo5's first edge | 50,336.3 us, for 1600 cycles (32.0 us); tile 2's capture 64 entries, the copies differing once at 24,002 cycles into it; every uo5 edge on uio2 and uio0 2 cycles later (94 edges); sigrok reads 4 messages a copy in its window, differing in message 2 only |

Written 2026-12-25 from `tools/bench_faults.py --midi
captures/song/final2_45.mid --model` (its log in
`captures/bench_1225/midi_model.log`, its result
`captures/bench/midi_flip_model.json`), before any board run of this
file.

**The delay through the crossbar.** By SEMANTICS 18.1 and 18.2 a level
that appears on ui7 in cycle e appears on uio0 and uio2 in cycle e + 2.
Here ui7's level is uo5's, which a flop of the chip's own clock drives:
it changes a fixed time after a clock edge, so (if the round trip out of
the FPGA's uo5 pad, through the jumper and in at J6-9 takes less than one
clock, less the first synchroniser flop's setup time) the first flop
takes it at the next edge and every edge of uio2 and uio0 comes exactly
**2 clocks after uo5's: 40 ns at 50 MHz**, plus the difference between
the two output pads' own delays, the same at every edge. (docs/LATENCY.md's
1 to 2 clocks is for an input edge that can fall anywhere in the clock
period; this one always falls at the same point.) A round trip longer
than that gives 3 clocks, 60 ns. Measuring it needs the AD3 at 100 MS/s
(10 ns a sample; Record mode's 1 MS/s, FACTS M15, has 1000 ns steps):
the workspace of 8.6 step 2, 32 Ki samples, trigger on DIO 6 falling, 5
us before the trigger, which holds the first byte on the wire (323 us
after its start bit). The 100 MS/s rate is that workspace's; the AD3's
highest Logic rate and the skew between its DIO inputs are not in
docs/FACTS.md (unverified). Each reading is the delay rounded to the 10
ns grid, and the AD3's clock is not the board's, so the rounding changes
from edge to edge. Prediction: every edge pair reads 30, 40 or 50 ns, all
within one sample (10 ns) of each other and of 40 ns; their mean is the
delay itself, 40 ns plus the pads' difference. The tool pairs every edge
of DIO 6 (uo5, row 40: the jumper, the input pad's node) with the next
edge of DIO 3 (uio2) and of DIO 5 (uio0) in the same direction, within
200 ns, over four buffers, and prints the count, the mean (also in
clocks), the range, every reading, and the rising and falling edges'
means apart.

1. Check that the stick's DIN is back on J5-5 and WaveForms is not
   running. Nothing else to do: no wire moves.
2. The melody, one note changed, recorded whole (Record mode, 250 kHz,
   the catalogue's workspace, the melody's length plus 13 s):
   ```sh
   .venv/bin/python tools/bench_faults.py --midi YOURFILE.mid --serial PORT --build "BUILD"
   ```
   It prints the model's prediction, plays the melody (the buzzer and the
   stick as in 8.7; the OLED stays dark), then:
   - `song flags: none (all on time)`;
   - `tile 2's capture: the copies differ once, for 1600 cycles (32.0
     us), ... equal to the model's, entry for entry (64 entries)`;
   - `AD3: the copies differ once, for 32.0 us, ... us after uo5's first
     edge (model: 32.0 us at ... us)`, within a sample (4 us at 250 kHz);
   - `the whole melody (song.py's decoder): DIO 3 as the plan (N of N
     messages); DIO 5 differs once: message M, ... in place of ..., and
     every other message as the plan`;
   - `sigrok (uart, midi) reads ... messages on each copy; they differ in
     message M and no other` (it reads up to 20 ms past the changed
     message), then `clean copy:` and `flipped copy:` with sigrok's two
     texts of that Note-On, for example `Channel 1: note on
     (note = 72 'C5', velocity = 90)` and `... (note = 73 'C#5', ...)`;
   - `board: one note changed (message M, key K became K'), nothing else;
     as the model's` and `saved captures/bench/midi_flip.json`.

   Tell me the `clean copy` and `flipped copy` lines.
3. Both copies read whole by song.py's check against the plan (as 8.7),
   each written as a .mid. The clean copy ends with `OK`:
   ```sh
   .venv/bin/python tools/song.py check captures/wf/flip_song.csv --plan captures/song/flip_plan.json --midi-ch 3 -o captures/song/flip_clean.mid
   ```
   The flipped copy ends with `NOT OK`, as predicted: its `first
   mismatch` is the changed message (`'want': [144, K, V], 'got': [144,
   K', V]` for a Note-On on channel 1), every message before it as the
   plan:
   ```sh
   .venv/bin/python tools/song.py check captures/wf/flip_song.csv --plan captures/song/flip_plan.json --midi-ch 5 -o captures/song/flip_changed.mid
   ```
4. The delay. Once, in the WaveForms GUI, unless 8.6 step 2's workspace
   is already saved: open Logic with all sixteen DIO signals (as 7.2);
   set the acquisition mode to Repeated, the rate to 100 MHz and the
   samples to 32 Ki; set the trigger to a falling edge on DIO 6, with the
   trigger position set so that 5 us of the buffer come before the
   trigger; save the workspace as `tools/wf/keyer_catalogue_fast.dwf3work`
   and quit WaveForms. Then four buffers, about 20 s each:
   ```sh
   .venv/bin/python tools/bench_faults.py --midi YOURFILE.mid --serial PORT --build "BUILD" --delay 4
   ```
   Each run resets the chip, sets the crossbar with no flip, arms the AD3
   and starts the melody; it prints that buffer's readings (`run 1 of 4
   ...: DIO 6 -> DIO 3: 40 40 50 ...`). Then one line a copy, `uo5 ->
   uio2 (DIO 3, clean): N edges (... rising, ... falling), mean ... ns
   (... clocks), ... to ... ns; ...`, and `as predicted: 2 cycles (40
   ns), within one sample` (or `NOT as predicted`), `saved
   captures/bench/midi_delay.json`. Tell me the two `uo5 ->` lines.

If a line of step 2 is not as the model's, stop and tell me the lines:
that is a harness or wiring fault (rule 7), not a result. A delay of 60
ns at every edge is a result (the round trip takes more than a clock);
readings spread over more than one sample are not as predicted: tell me.

**Film:** yes (VIDEO.md shot 5). The screen recording on the terminal for
step 2, from the command to its `board:` line: the `clean copy` and
`flipped copy` lines are the shot. The phone over the Dock while the
melody plays (the buzzer and the stick; the change is not heard).

On the model: `tools/test_bench_faults.py`, the `test_midi_` tests (one
note changes, by one key; no flip, no change; a flip one slot off is
refused, though the decoders read the same changed note; the recording
and the delay read from the model's pads, and a delay one cycle longer
refused); `tools/test_bench_rehearsal.py` runs the commands above as
written, on a made-up melody.

### 8.6 Run 5: the first five on the FPGA (heldout.md row 5)

**Film:** optional; the terminal's `PASS` lines if anything.

Section 7.4 put these first; heldout.md asks for each an FPGA run decoded
by the AD3. Run them on core 0 with the catalogue's workspace (7.2);
`sle44xx` uses cores 0 and 1 (item 3).

1. **`ir_rc6`, `tdm_audio`, `wiegand`:** as 7.3, one at a time:
   ```sh
   .venv/bin/python tools/bench_catalogue.py ir_rc6 --serial PORT
   ```
   then `tdm_audio`, then `wiegand`. Each should end with `ID PASS: ...
   decoded by sigrok, as on the RTL`.
2. **`flexray`:** 400 ns bits need the AD3's buffer. Once, in the
   WaveForms GUI (already done if 8.5's MIDI version saved it: then go
   on to the command): open Logic with all sixteen DIO signals (as 7.2); set the
   acquisition mode to Repeated, the rate to 100 MHz and the samples to
   32 Ki; set the trigger to a falling edge on DIO 6 (FlexRay TxD, uo5),
   with the trigger position set so that 5 us of the buffer come before
   the trigger (the marathon's prediction assumes it: 8.10); save the
   workspace as `tools/wf/keyer_catalogue_fast.dwf3work` and quit
   WaveForms. (The mode names are the WaveForms help's: Repeated, Record.
   If the GUI shows other labels, tell me what you see.) Then:
   ```sh
   .venv/bin/python tools/bench_catalogue.py flexray --serial PORT --buffered --seconds 20
   ```
   It arms the capture, starts the firmware once the AD3 is armed, and
   judges the buffer.
3. **`sle44xx`:** Keyer is the card on core 0 (`fw/sle44xx.s`, the
   catalogue firmware) and also the card reader, on core 1
   (`fw/sle44xx_reader.s`, F-013 3). Core 1 drives RST on uo6 and CLK on
   uo7; the crossbar loops them back into every core as ui3 and ui4 (LOOP,
   SEMANTICS 18.3), where the card reads them. Both cores own uio4, the
   I/O line, open drain: the pad is low when either pulls it, and the
   FPGA's weak pull-up makes the high. Nothing outside the chip drives a
   line and no wire moves. The AD3 records the three lines on 8.1's wires:

   | Line | Keyer pin | AD3 | Dock hole (8.1) |
   |---|---|---|---|
   | RST | uo6 = pin 22 | DIO 7 | J5-9 (W5) |
   | CLK | uo7 = pin 23 | DIO 8 | J5-10 (W6) |
   | I/O | uio4 = pin 4 | DIO 9 | J4-9 (W7) |

   DIO 13 and 14 (the ui3 and ui4 pads) stay flat: the cores read the
   looped lines, not those pads. The uo5 to ui7 jumper is not used. The
   catalogue workspace's pull setting stays at none (7.1): a pull-down on
   DIO 9 would fight uio4's weak pull-up.
   ```sh
   .venv/bin/python tools/bench_sle44xx.py --serial PORT
   ```
   It builds both programs for 50 MHz, loads them (the card's inbox gets
   the ATR A2 13 10 91 and the 4 bytes `Kyr` 5A, the reader's the command
   30 FC 00 and the count 4), sets OWN and LOOP, starts the 10 s recording
   at 1 MS/s, waits 8 s and starts both cores in the same cycle. The
   exchange itself takes 2.1 ms: a reset with the ATR, then "read main
   memory" at address FC and 4 bytes back, CLK at 50 kHz, the judge's
   `rtl_case` script and timing. The runner then reads both outboxes and
   runs the judge's own check on the recording (its line decoder, then
   sigrok's `sle44xx`). About 30 s in all. A pass ends with:
   ```
   outbox tile 0: 30 fc 00
   outbox tile 1: a2 13 10 91 4b 79 72 5a 00
   sle44xx_loop PASS: REPO/captures/wf/cat_sle44xx_loop.csv decoded by sigrok, as on the RTL; the outboxes are right
   ```
   Core 0's outbox is the command the card received; core 1's is the ATR
   and the 4 bytes the reader read, then a status byte, 00 when I/O was
   released wherever it should be. `--csv captures/wf/cat_sle44xx_loop.csv`
   judges the recording again without the board. Run first on the model
   (`tools/test_sle44xx_loop.py`, which also judges a CSV made from it)
   and on the three-core RTL in lockstep (`test/test_sle44xx_loop.py`).
   If it fails, send the terminal's lines; the most likely cause on the
   board is a slow rise of I/O through the weak pull-up (the STOP needs
   I/O high within 6.5 us of its release, a data bit within 10 us).

### 8.7 Run 6: your own melody (the song demo): the GarageBand shot

Ahan's plan of 2026-12-24 (F-023), which replaces the earlier versions of
this run. The file is `captures/song/final2_45.mid`, the first 45 s of
Ahan's own melody final2.0.mid, cut cleanly (`song.py cut`). One command,
one Enter, nothing touched until the closing line:

```sh
bench 8.7
```
(the same as `.venv/bin/python tools/bench_garageband.py run`).

What it does, and what the video says it does:
1. **Keyer sends the song file from one core to another over a wire.**
   Tile 0 runs `fw/uart.s`'s transmitter on uo5 at 31,250 baud; the
   jumpers of W2 and W4 take uo5 to ui7, where tile 1 runs its receiver;
   the Mac pushes the file's bytes into tile 0 and reads what tile 1
   received. The terminal shows the progress, then bytes sent, bytes
   received, and whether they match exactly. Meanwhile tile 2 draws
   SENDING, the byte count and a bar on the OLED.
2. Only the received bytes are saved, as
   `captures/garageband/received_TIME.mid`. If anything is missing or
   different it says so and stops: GarageBand is never started, and the
   original file is never used in its place. With the W4 jumper out it
   prints `error: nothing received on ui7 (0/4671 bytes)` and `not
   starting garageband`, and the OLED shows NOTHING RECEIVED: that is the
   proof clip.
3. **GarageBand plays the file that arrived**, opened with all three
   tracks, by script (System Events; macOS permissions in
   `tools/bench_garageband.py check`). The OLED moves to tile 0: ALL BYTES
   MATCH.
4. `start: 3 2 1`, then GarageBand and **the buzzer and the LED stick,
   playing live from the chip** (tile 2 runs `fw/song.s`), start
   together. The chip starts 356.8 ms before GarageBand's Play press, as
   measured by the Mac's microphone over six tries (spread 2.4 ms sd,
   7.0 ms max to min; `calibrate`, `captures/garageband/offset.json`). The
   only sound from the original file is the buzzer part, which song.py
   prepares from it (its top line, octave-shifted into the buzzer's range).
5. When the song ends GarageBand stops, the buzzer and LEDs go silent, the
   OLED shows KEYER again, and the terminal prints `done`.

Every run appends one line to `captures/garageband/runs.log`: bytes sent
and received, whether they match, the transfer's seconds, the first
note's time after Enter, and song.s's flags (none means every note on
time). On the evening: the first note 12.4 to 15.1 s after Enter, the
transfer 4.4 to 4.8 s.

**Film:** yes. The phone over the Dock (the OLED, the stick, the buzzer)
and the screen recording (GarageBand on the left, the terminal on the
right, arranged by the run itself), both started before the command and
both from the same run. The take after five clean runs in a row; then the
proof clip with W4 out.

**The recorded check (optional, not filmed).** The run before F-023, kept
as a check that the AD3 can read: song.s plays the melody with its MIDI on
uo3 (DIO 0) and the buzzer (DIO 1), recorded at 250 kHz and checked
against the plan, message by message:

```sh
.venv/bin/python tools/song.py plan YOURFILE.mid --plan-out captures/song/mine_plan.json --clock 50e6
```
```sh
(bash tools/wf_capture.sh mine SECONDS 250000 > captures/song/mine_capture.log 2>&1 &); sleep 8; .venv/bin/python tools/song.py play --serial PORT YOURFILE.mid --plan-out captures/song/mine_plan.json --clock 50e6
```
```sh
.venv/bin/python tools/song.py check captures/wf/mine.csv --plan captures/song/mine_plan.json -o captures/song/mine_chip.mid --wav captures/song/mine_buzzer.wav
```
`YOURFILE.mid` is `captures/song/final2_45.mid`; `SECONDS` is the plan's
length plus 15. `play` ends with `flags: none (all on time)`.

### 8.8 Run 7: three cores at once, with your melody

**As filmed (2026-12-25 18:23; QA F17).** The melody file used, `final2_45.mid`, has no line for the buzzer: its plan has 0 tones, the board played none and DIO 1 stayed flat ("buzzer: 0 of 0 edges"). The run judged the CAN on DIO 5 and the MIDI on DIO 0; the buzzer's line was not judged, in this run or in 8.5's MIDI version. Where the text below speaks of the buzzer, it is the plan for a melody that has one. Since 2026-12-26 the CAN check counts every frame and byte against what the run sent (QA F13).

Section 6.2 on this evening's wiring, with your file in place of the
song. Tile 0 first writes text on the OLED, then tiles 0 and 1 run
`fw/can.s` on uio0 (wired-AND inside the chip, the FPGA's pull-up as the
recessive level) and tile 2 plays your melody on the MIDI pin, the buzzer
and the stick; all three start in the same cycle. Nothing moves: uio0 is
J4-5, which W1 gave to **DIO 5** (6.2 had DIO 0 there), and the MIDI pin
(J5-6) has DIO 0 again, so this time the recording also has the MIDI.
The recording uses the catalogue's workspace (8.1, all sixteen lines):
the bench workspace that `wf_capture.sh` opens by default records DIO 0
to 4 only, and the CAN check reads DIO 5.

```sh
(KEYER_WF_WORKSPACE=$PWD/tools/wf/keyer_catalogue.dwf3work bash tools/wf_capture.sh n3_mine 45 500000 > captures/n3_mine.log 2>&1 &); sleep 8; .venv/bin/python tools/bench_multi.py n3 --serial PORT --clock 50e6 YOURFILE.mid --plan-out captures/song/n3_mine_plan.json --seconds 30
```
It should end with `song flags: none (all on time)`, per CAN tile its
frames and every record `ok`, and `n3 OK`, as in 6.2. The two checks of
the recording, CAN from DIO 5:

```sh
.venv/bin/python -c "import sys; sys.path.insert(0,'tools'); import ad3_capture as a; t,s=a.read_capture('captures/wf/n3_mine.csv'); a.write_vcd('captures/wf/n3_mine.vcd', t, {5: a.signal(s,'5')})"
sigrok-cli -i captures/wf/n3_mine.vcd -P can:can_rx=dio5:nominal_bitrate=250000:sample_point=87.5 -A can=id:data:ack-slot:warnings
```
You should see identifiers 0x244 and 0x245, each frame with `ACK slot:
ACK`, and no warning (31 frames a tile if your first 30 s are as long as
the song's were; the count is the run's own line).

```sh
.venv/bin/python tools/song.py check captures/wf/n3_mine.csv --plan captures/song/n3_mine_plan.json --midi-ch 0 --buz-ch 1
```
Every MIDI message and buzzer edge within a few microseconds of the plan.
If the MIDI check complains and the buzzer's passes, rerun it with
`--midi-ch none` and tell me.

**Film:** yes. The phone over the Dock: the OLED's text, the stick and
the buzzer, all at once; then the terminal's `n3 OK`. About 45 s.

### 8.9 Results

| Run | Date | BUILD | Result | Filmed |
|---|---|---|---|---|
| 8.1 retest of the starting point after the rewiring | 2026-12-24 (evening) | keyer-s5-97-g24b0e02 N=3 | pass. `mcid` tiles 3; selftest passed (ISA version 4); `oled: 10 writes ACKed` and HELLO KEYER on the top line; all 8 LEDs red, then LEDs 0-2 blue and the rest off; 440.001 Hz heard. One AD3 capture (`captures/bench_1225/retest.csv.xz`, 15 s at 1 MHz, the test notes and the OLED text repeated): DIO 0 decodes as MIDI (`90 3E 64`, `80 3E 40`, ...); DIO 1 3,678 edges; DIO 3 and 4 decode as I2C: writes to 0x78, every byte ACKed, the first `78 00 AE D5 80 A8 3F D3 ...` as on 12-14. Found on the way: DIO 4 was off SDA's row at first (it read low throughout; the 12-14 fault again), then the AD3 read every line low until it was reseated; the Dock's USB-C socket is loose and dropped the Dock twice (cable propped up since) | no |
| 8.1 W1 to W4 | 2026-12-24 (evening) | | in: AD3 DIO 5 on J4-5 (W1); a jumper from J5-8 (uo5) to a free breadboard row (W2); AD3 DIO 6 on that row (W3); a jumper from it to J6-9 (ui7) (W4). The jumper path carried 4671 of 4671 bytes in every 8.7 run. W5 to W13 wait until the filming is finished (F-023) | no |
| 8.2 OLED fastest I2C | | | **not run. Ahan, 2026-12-26: left out of the filming and not run; no page claims a result for it** | no |
| 8.3 WS2812 T0H, T1H | | | **not run. Ahan, 2026-12-26: left out of the filming and not run; no page claims a result for it** | no |
| 8.4 capture and replay | | | see the dated rows below: 2026-12-26 16:44 fail (the harness, FACTORY_LOG FB-061), 18:13 pass; not filmed; with the check of QA F24 (the two recordings non-empty, the same, and the text written) | no |
| 8.5 fault `lin` (predicted caught) | | | see the dated rows below (8.5-lin; the filmed run: 2026-12-25 18:15) | |
| 8.5 fault `midi` (predicted silent) | | | see the dated rows below (8.5-midi; the filmed run: 2026-12-25 18:17) | |
| 8.5 LED version (predicted: LED 2 red on every flipped frame, the rest dim blue) | | | **not run. Ahan, 2026-12-26: left out of the filming and not run; no page claims a result for it** | no |
| 8.5 MIDI version (predicted: the first Note-On's key one higher or lower on uio0, nothing else changed) | | | see the dated rows below (8.5-song; the filmed run: 2026-12-25 18:18) | |
| 8.5 MIDI version, the delay uo5 to uio2 and uio0 (predicted: 2 clocks, 40 ns, every edge within one 10 ns sample) | | | see the dated rows below (8.5-delay; the filmed run: 2026-12-25 18:22) | |
| 8.6 ir_rc6 | | | see the dated rows below (8.6; the filmed run: 2026-12-25 18:33) | |
| 8.6 tdm_audio | | | see the dated rows below (8.6) | |
| 8.6 wiegand | | | see the dated rows below (8.6) | |
| 8.6 flexray | | | see the dated rows below (8.6) | |
| 8.6 sle44xx (reader on core 1) | | | see the dated rows below (8.6) | |
| 8.7 the GarageBand shot (rehearsals) | 2026-12-24 (evening) | keyer-s5-97-g24b0e02 N=3 | not yet the filmed take. 18 runs in `captures/garageband/runs.log`, every one 4671 of 4671 bytes received and the same (3.7 to 7.4 s). The first six (210614 to 211605) did not really start GarageBand although they logged an end (FB-043); 214408 and 214651 had thread 0's late flags (FB-042). The ten others clean: no late flag, first note 12.4 to 15.1 s after Enter; the last seven with the OLED screens (KEYER, SENDING with its bar, ALL BYTES MATCH, PLAYING, KEYER). Eight more runs saved a matching received file but logged no end: 212419 stopped at GarageBand's stop (a System Events error, retried since); for 210443, 210547, 215607, 220055, 220308, 221652 and 221809 how they ended is not known. The offset: the chip starts 356.8 ms before GarageBand's Play, 2.4 ms sd over 6 tries. Still to do: five clean runs in a row, the W4-out proof, the take | no |
| 8.8 three cores, your melody | | | see the dated rows below (8.8; the filmed run: 2026-12-25 18:23). The melody has no buzzer line (the plan has 0 tones), so the check judged the CAN and the MIDI; the buzzer's line was not judged (QA F17) | |
| 8.11 OLED, stick and buzzer from three tiles at once (predicted: every I2C byte ACKed by the display; the four colours sent; 440.001 Hz) | | | see the dated rows below (8.11; the filmed run: 2026-12-25 18:31) | |
| 8.12 USB keyboard: listed by macOS, TextEdit, Caps Lock's SET_REPORT, the capture | | | see the dated rows below: 2026-12-27 00:51 fail (the harness's ACK limit, FACTORY_LOG FB-064), 00:57 pass; not filmed. Until then this row read "not run" (Ahan, 2026-12-26) | no |
| 8.13 the 60 MHz build, one 10BASE-T frame on TX+ (not a network card) | | | see the dated row below: 2026-12-27 02:12 pass; not filmed. The run into a real port is 8.16 | no |
| 8.14 the OLED at I2C Fast-mode, the rate measured | | | see the dated row below: 2026-12-27 01:18 pass, 378.8 kHz measured for 400 kHz asked; not filmed | no |
| 8.15 the receive sweep, the AD3 as the sender | | | see the dated rows below: 2026-12-27 01:41 fail, 19 of 21 (both fails the harness's, FB-066), 02:02 pass, 21 of 21; not filmed; `docs/bench_rx.md` | no |
| 8.16 10BASE-T into a real port: the dock's link, tcpdump on the Mac, both lines on the AD3 | | | see the dated row below: 2026-12-27 15:58 pass, first attempt: the link up on link pulses alone, 5 of 5 frames in tcpdump byte for byte; not filmed | no |
| 8.17 10BASE-T link pulses: the interval, and the lines between two pulses (no cable, no port) | | | see the dated row below: 2026-12-27 19:15 pass: 16.00023 ms from pulse to pulse by the AD3's clock, nothing else on TX+ or TX- in between; not filmed | no |
| 8.10 marathon (the protocol sweep) | | | see the dated rows below (sweep; four filmed runs: 2026-12-25 20:55 interrupted, 21:49 and 23:59 fail, 2026-12-26 10:50 pass, 60 of 60) and `docs/bench_marathon.md` | |
| 8.5-lin fault injection: LIN (video 1, practice) | 2026-12-25 15:14 | keyer-s5-97-g24b0e02 N=3 | fail; not as the model's prediction (or a harness fault): send me the lines; cause: AD3 DIO 5 had come loose (bench lines at 15:37 read it flat; pushed back, all 16 lines passed at 15:45); run again at 15:47; log `captures/bench_1225/8_5-lin_20261225_151457_practice.log` | no |
| 8.5-midi fault injection: MIDI (video 1, practice) | 2026-12-25 15:16 | keyer-s5-97-g24b0e02 N=3 | fail; not as the model's prediction (or a harness fault): send me the lines; cause: AD3 DIO 5 had come loose (bench lines at 15:37 read it flat; pushed back, all 16 lines passed at 15:45); run again at 15:48; log `captures/bench_1225/8_5-midi_20261225_151646_practice.log` | no |
| 8.5-song one MIDI note flipped (video 1, practice) | 2026-12-25 15:18 | keyer-s5-97-g24b0e02 N=3 | fail; not as the model's prediction (or a harness fault): send me the lines; cause: AD3 DIO 5 had come loose (bench lines at 15:37 read it flat; pushed back, all 16 lines passed at 15:45); run again at 15:50; log `captures/bench_1225/8_5-song_20261225_151809_practice.log` | no |
| 8.5-delay delay through the crossbar (video 1, practice) | 2026-12-25 15:20 | keyer-s5-97-g24b0e02 N=3 | fail; the delay was not as predicted: send me the two uo5 lines; cause: AD3 DIO 5 had come loose (bench lines at 15:37 read it flat; pushed back, all 16 lines passed at 15:45); run again at 15:54; log `captures/bench_1225/8_5-delay_20261225_152049_practice.log` | no |
| 8.8 three cores at once (video 1, practice) | 2026-12-25 15:21 | keyer-s5-97-g24b0e02 N=3 | pass; NOT VALID: DIO 5 was loose, the CAN check passed on a flat line (FACTORY_LOG FB-045, the check fixed); run again at 15:55 with the fixed check; board run: n3 OK; sigrok CAN: 256410 frames ACKed, identifiers 0x0, 0 warnings; song.py: every message and edge as the plan; log `captures/bench_1225/8_8_20261225_152109_practice.log.gz` | no |
| 8.11 3 devices from 3 tiles (video 1, practice) | 2026-12-25 15:31 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/8_11_20261225_153101_practice.log` | no |
| 8.6 five protocols on the FPGA (video 1, practice) | 2026-12-25 15:32 | keyer-s5-97-g24b0e02 N=3 | pass; ir_rc6     pass; tdm_audio  pass; wiegand    pass; flexray    pass; sle44xx    pass; log `captures/bench_1225/8_6_20261225_153210_practice.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 15:37 | keyer-s5-97-g24b0e02 N=3 | fail; a wire is not on its pin: the FAIL lines say which; DIO 5 flat; log `captures/bench_1225/lines_20261225_153704.log` | no |
| ready load and check the build (single run, not filmed) | 2026-12-25 15:45 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261225_154550.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 15:45 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_154555.log` | no |
| lines every AD3 wire on its pin (video 1, practice) | 2026-12-25 15:46 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_154640_practice.log` | no |
| 8.5-lin fault injection: LIN (video 1, practice) | 2026-12-25 15:47 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/8_5-lin_20261225_154702_practice.log` | no |
| 8.5-midi fault injection: MIDI (video 1, practice) | 2026-12-25 15:48 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/8_5-midi_20261225_154851_practice.log` | no |
| 8.5-song one MIDI note flipped (video 1, practice) | 2026-12-25 15:50 | keyer-s5-97-g24b0e02 N=3 | pass; clean copy (DIO 3): as the plan; flipped copy (DIO 5): one message changed, as predicted; log `captures/bench_1225/8_5-song_20261225_155014_practice.log` | no |
| 8.5-delay delay through the crossbar (video 1, practice) | 2026-12-25 15:54 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/8_5-delay_20261225_155450_practice.log` | no |
| 8.8 three cores at once (video 1, practice) | 2026-12-25 15:55 | keyer-s5-97-g24b0e02 N=3 | pass; board run: n3 OK; sigrok CAN: 62 frames ACKed, identifiers 0x244 0x245 (sent 0x244 and 0x245), 0 warnings or errors; song.py: every message and edge as the plan; log `captures/bench_1225/8_8_20261225_155511_practice.log` | no |
| lines every AD3 wire on its pin (video 2, practice) | 2026-12-25 16:08 | keyer-s5-97-g24b0e02 N=3 | fail; a wire is not on its pin: the FAIL lines say which; DIO 5 flat (15:37); DIO 10 flat (16:08 to 16:12, the jumper reseated and replaced); DIO 8, 10 and 12 flat (16:16): the AD3's flywire connector, reseated; all 16 passed at 16:18; log `captures/bench_1225/lines_20261225_160853_practice.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 16:09 | keyer-s5-97-g24b0e02 N=3 | fail; a wire is not on its pin: the FAIL lines say which; DIO 5 flat (15:37); DIO 10 flat (16:08 to 16:12, the jumper reseated and replaced); DIO 8, 10 and 12 flat (16:16): the AD3's flywire connector, reseated; all 16 passed at 16:18; log `captures/bench_1225/lines_20261225_160927.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 16:09 | keyer-s5-97-g24b0e02 N=3 | fail; a wire is not on its pin: the FAIL lines say which; DIO 5 flat (15:37); DIO 10 flat (16:08 to 16:12, the jumper reseated and replaced); DIO 8, 10 and 12 flat (16:16): the AD3's flywire connector, reseated; all 16 passed at 16:18; log `captures/bench_1225/lines_20261225_160947.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 16:11 | keyer-s5-97-g24b0e02 N=3 | fail; a wire is not on its pin: the FAIL lines say which; DIO 5 flat (15:37); DIO 10 flat (16:08 to 16:12, the jumper reseated and replaced); DIO 8, 10 and 12 flat (16:16): the AD3's flywire connector, reseated; all 16 passed at 16:18; log `captures/bench_1225/lines_20261225_161120.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 16:12 | keyer-s5-97-g24b0e02 N=3 | fail; a wire is not on its pin: the FAIL lines say which; DIO 5 flat (15:37); DIO 10 flat (16:08 to 16:12, the jumper reseated and replaced); DIO 8, 10 and 12 flat (16:16): the AD3's flywire connector, reseated; all 16 passed at 16:18; log `captures/bench_1225/lines_20261225_161254.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 16:16 | keyer-s5-97-g24b0e02 N=3 | fail; a wire is not on its pin: the FAIL lines say which; DIO 5 flat (15:37); DIO 10 flat (16:08 to 16:12, the jumper reseated and replaced); DIO 8, 10 and 12 flat (16:16): the AD3's flywire connector, reseated; all 16 passed at 16:18; log `captures/bench_1225/lines_20261225_161654.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 16:18 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_161848.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 16:21 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_162101.log` | no |
| lines every AD3 wire on its pin (video 2, practice) | 2026-12-25 16:21 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_162129_practice.log` | no |
| video2  (video 2, practice) | 2026-12-25 16:21 | keyer-s5-97-g24b0e02 N=3 | pass; two rows only (arm_itm pass, aud fail: not as predicted, the harness's rounding of the AD3's sample jitter, FACTORY_LOG FB-046); this practice's verdict was the marathon reaching its end; the command now judges each row against its prediction; this run: 1 pass, 1 fail; log `captures/bench_1225/video2_20261225_162149_practice.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 17:06 | keyer-s5-97-g24b0e02 N=3 | fail; a wire is not on its pin: the FAIL lines say which; log `captures/bench_1225/lines_20261225_170646.log` | no |
| ready load and check the build (single run, not filmed) | 2026-12-25 17:13 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261225_171334.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 17:13 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_171339.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 17:15 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_171525.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 17:16 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_171646.log` | no |
| lines every AD3 wire on its pin (video 1, practice) | 2026-12-25 17:25 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_172520_practice.log` | no |
| 8.5-delay delay through the crossbar (video 1, practice) | 2026-12-25 17:25 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/8_5-delay_20261225_172541_practice.log` | no |
| 8.11 3 devices from 3 tiles (video 1, practice) | 2026-12-25 17:26 | keyer-s5-97-g24b0e02 N=3 | fail; not as predicted: send me the lines; log `captures/bench_1225/8_11_20261225_172601_practice.log` | no |
| lines every AD3 wire on its pin (video 1, practice) | 2026-12-25 17:28 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_172816_practice.log` | no |
| 8.11 3 devices from 3 tiles (video 1, practice) | 2026-12-25 17:28 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/8_11_20261225_172840_practice.log` | no |
| 8.6 five protocols on the FPGA (video 1, practice) | 2026-12-25 17:29 | keyer-s5-97-g24b0e02 N=3 | pass; ir_rc6     pass; tdm_audio  pass; wiegand    pass; flexray    pass; sle44xx    pass; log `captures/bench_1225/8_6_20261225_172947_practice.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 17:35 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_173521.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 17:39 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_173957.log` | no |
| lines every AD3 wire on its pin (hardware validation, practice) | 2026-12-25 17:43 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_174338_practice.log` | no |
| 8.5-delay delay through the crossbar (hardware validation, practice) | 2026-12-25 17:43 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/8_5-delay_20261225_174359_practice.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 17:44 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_174445.log` | no |
| ready load and check the build (single run, film) | 2026-12-25 18:14 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261225_181459_film.log` | yes |
| lines every AD3 wire on its pin (hardware validation, film) | 2026-12-25 18:15 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_181504_film.log` | yes |
| 8.5-lin fault injection: LIN (hardware validation, film) | 2026-12-25 18:15 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/8_5-lin_20261225_181525_film.log` | yes |
| 8.5-midi fault injection: MIDI (hardware validation, film) | 2026-12-25 18:17 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/8_5-midi_20261225_181710_film.log` | yes |
| 8.5-song one MIDI note flipped (hardware validation, film) | 2026-12-25 18:18 | keyer-s5-97-g24b0e02 N=3 | pass; clean copy (DIO 3): as the plan; flipped copy (DIO 5): one message changed, as predicted; log `captures/bench_1225/8_5-song_20261225_181831_film.log` | yes |
| 8.5-delay delay through the crossbar (hardware validation, film) | 2026-12-25 18:22 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/8_5-delay_20261225_182259_film.log` | yes |
| 8.8 three cores at once (hardware validation, film) | 2026-12-25 18:23 | keyer-s5-97-g24b0e02 N=3 | pass; board run: n3 OK; sigrok CAN: 62 frames ACKed, identifiers 0x244 0x245 (sent 0x244 and 0x245), 0 warnings or errors; song.py: every message and edge as the plan; log `captures/bench_1225/8_8_20261225_182319_film.log` | yes |
| 8.11 3 devices from 3 tiles (hardware validation, film) | 2026-12-25 18:31 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/8_11_20261225_183158_film.log` | yes |
| 8.6 five protocols on the FPGA (hardware validation, film) | 2026-12-25 18:33 | keyer-s5-97-g24b0e02 N=3 | pass; ir_rc6     pass; tdm_audio  pass; wiegand    pass; flexray    pass; sle44xx    pass; log `captures/bench_1225/8_6_20261225_183304_film.log` | yes |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 19:19 | keyer-s5-97-g24b0e02 N=3 | fail; the Dock is not connected (no /dev/cu.usbserial-...1): plug in its USB-C cable; log `captures/bench_1225/lines_20261225_191944.log` | no |
| ready load and check the build (single run, not filmed) | 2026-12-25 20:08 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261225_200854.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 20:09 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_200900.log` | no |
| marathon  (protocol marathon, practice) | 2026-12-25 20:32 | keyer-s5-97-g24b0e02 N=3 | fail; the Dock is not connected (no /dev/cu.usbserial-...1): plug in its USB-C cable; log `captures/bench_1225/marathon_20261225_203236_practice.log` | no |
| ready load and check the build (single run, not filmed) | 2026-12-25 20:34 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261225_203433.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 20:34 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_203438.log` | no |
| marathon  (protocol marathon, practice) | 2026-12-25 20:35 | keyer-s5-97-g24b0e02 N=3 | pass; this run: 0 pass, 0 fail; 0 rows, 0 as predicted; log `captures/bench_1225/marathon_20261225_203532_practice.log` | no |
| marathon  (single run, practice) | 2026-12-25 20:36 | keyer-s5-97-g24b0e02 N=3 | stopped; stopped by hand during the fourth protocol (ad5626, adf435x, am230x pass; arm_itm recorded, not judged); row written on 2026-12-26 from the log (QA F21): a run stopped by hand writes no row; log `captures/bench_1225/marathon_20261225_203611_practice.log` | no |
| sweep 60 protocols, each against its prediction (protocol sweep, practice) | 2026-12-25 20:45 | keyer-s5-97-g24b0e02 N=3 | fail; nothing run: every protocol already has a result; this run: 0 pass, 0 fail; log `captures/bench_1225/sweep_20261225_204548_practice.log` | no |
| sweep 60 protocols, each against its prediction (protocol sweep, practice) | 2026-12-25 20:46 | keyer-s5-97-g24b0e02 N=3 | pass; this run: 1 pass, 0 fail; 1 rows, 1 as predicted; log `captures/bench_1225/sweep_20261225_204601_practice.log` | no |
| ready load and check the build (single run, film) | 2026-12-25 20:55 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261225_205526_film.log` | yes |
| lines every AD3 wire on its pin (protocol sweep, film) | 2026-12-25 20:55 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_205531_film.log` | yes |
| sweep 60 protocols, each against its prediction (protocol sweep, film) | 2026-12-25 20:55 | keyer-s5-97-g24b0e02 N=3 | fail; interrupted: the Mac hibernated on low battery at 21:30 with 33 of 60 protocols run (31 pass; aud and dsi fail; the 33rd, mlx90614, was recorded at 21:29 and judged at 21:44, after the Mac woke); run again from the first protocol; row written by hand after the run: the run did not reach its end; the 33 results: captures/bench_1225/sweep_20261225_205552_film/results_interrupted.jsonl; dsi: first start edge 6757.316 ms after the recording's first sample, where the judge allows 5 to 10 ms after reset (bench_marathon.md 4.2, FB-051); log `captures/bench_1225/sweep_20261225_205552_film.log` | yes |
| ready load and check the build (single run, not filmed) | 2026-12-25 21:46 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261225_214632.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 21:46 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_214637.log` | no |
| ready load and check the build (single run, film) | 2026-12-25 21:48 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261225_214857_film.log` | yes |
| lines every AD3 wire on its pin (protocol sweep, film) | 2026-12-25 21:49 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_214902_film.log` | yes |
| sweep 60 protocols, each against its prediction (protocol sweep, film) | 2026-12-25 21:49 | keyer-s5-97-g24b0e02 N=3 | fail; not as predicted: aud fail (predicted pass); dsi fail (predicted pass); morse fail (predicted pass); mrf24j40 fail (predicted pass); ook fail (predicted pass); ook_oregon fail (predicted pass); pjdl fail (predicted pass); pjon fail (predicted pass); qi fail (predicted pass); rc_encode fail (predicted pass); rgb_led_spi fail (predicted pass); sae_j1850_vpw fail (predicted pass); sbus_futaba fail (predicted pass); sda2506 fail (predicted pass); sdcard_sd fail (predicted pass); sdq fail (predicted pass); sipi fail (predicted pass); ssi32 fail (predicted pass); st7735 fail (predicted pass); stepper_motor fail (predicted pass); t55xx fail (predicted pass); tdm_audio fail (predicted pass); tlc5620 fail (predicted pass); uart fail (predicted pass); wiegand fail (predicted pass); x2444m fail (predicted pass); jtag_master fail (predicted pass); spi_master fail (predicted pass); this run: 31 pass, 29 fail; all rows: 60 of 60 run, 31 pass, 29 fail; 32 as predicted; 60 rows, 32 as predicted: not as predicted: aud fail (predicted pass); dsi fail (predicted pass); morse fail (predicted pass); mrf24j40 fail (predicted pass); ook fail (predicted pass); ook_oregon fail (predicted pass); pjdl fail (predicted pass); pjon fail (predicted pass); qi fail (predicted pass); rc_encode fail (predicted pass); rgb_led_spi fail (predicted pass); sae_j1850_vpw fail (predicted pass); sbus_futaba fail (predicted pass); sda2506 fail (predicted pass); sdcard_sd fail (predicted pass); sdq fail (predicted pass); sipi fail (predicted pass); ssi32 fail (predicted pass); st7735 fail (predicted pass); stepper_motor fail (predicted pass); t55xx fail (predicted pass); tdm_audio fail (predicted pass); tlc5620 fail (predicted pass); uart fail (predicted pass); wiegand fail (predicted pass); x2444m fail (predicted pass); jtag_master fail (predicted pass); spi_master fail (predicted pass); log `captures/bench_1225/sweep_20261225_214922_film.log` | yes |
| ready load and check the build (single run, not filmed) | 2026-12-25 22:58 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261225_225819.log` | no |
| lines every AD3 wire on its pin (single run, not filmed) | 2026-12-25 22:58 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_225824.log` | no |
| sweep 60 protocols, each against its prediction (protocol sweep, practice) | 2026-12-25 22:59 | keyer-s5-97-g24b0e02 N=3 | fail; WaveForms is open: quit it first (the recordings use the AD3 themselves); log `captures/bench_1225/sweep_20261225_225928_practice.log` | no |
| sweep 60 protocols, each against its prediction (protocol sweep, practice) | 2026-12-25 23:02 | keyer-s5-97-g24b0e02 N=3 | fail; stopped before the last protocol; log `captures/bench_1225/sweep_20261225_230225_practice.log` | no |
| sweep 60 protocols, each against its prediction (protocol sweep, practice) | 2026-12-25 23:37 | keyer-s5-97-g24b0e02 N=3 | fail; not as expected: seven_segment fail (expected pass); this run: 14 pass, 1 fail; 15 rows, 14 as expected: not as expected: seven_segment fail (expected pass); log `captures/bench_1225/sweep_20261225_233702_practice.log` | no |
| ready load and check the build (single run, film) | 2026-12-25 23:58 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261225_235843_film.log` | yes |
| lines every AD3 wire on its pin (protocol sweep, film) | 2026-12-25 23:58 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261225_235848_film.log` | yes |
| sweep 60 protocols, each against its prediction (protocol sweep, film) | 2026-12-25 23:59 | keyer-s5-97-g24b0e02 N=3 | fail; not as expected: flexray fail (expected pass); this run: 59 pass, 1 fail; all rows: 60 of 60 run, 59 pass, 1 fail; 58 as predicted; 60 rows, 59 as expected: not as expected: flexray fail (expected pass); log `captures/bench_1225/sweep_20261225_235917_film.log` | yes |
| ready load and check the build (single run, practice) | 2026-12-26 10:28 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261226_102821_practice.log` | no |
| lines every AD3 wire on its pin (single run, practice) | 2026-12-26 10:28 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261226_102827_practice.log` | no |
| ready load and check the build (single run, film) | 2026-12-26 10:49 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/ready_20261226_104947_film.log` | yes |
| lines every AD3 wire on its pin (protocol sweep, film) | 2026-12-26 10:49 | keyer-s5-97-g24b0e02 N=3 | pass; log `captures/bench_1225/lines_20261226_104952_film.log` | yes |
| sweep 60 protocols, each against its prediction (protocol sweep, film) | 2026-12-26 10:50 | keyer-s5-97-g24b0e02 N=3 | pass; this run: 60 pass, 0 fail; all rows: 60 of 60 run, 60 pass, 0 fail; 59 as predicted; 60 rows, 60 as expected; log `captures/bench_1225/sweep_20261226_105022_film.log` | yes |
| 8.4 capture and replay (single run, not filmed) | 2026-12-26 16:44 | keyer-s5-97-g24b0e02 N=3 | fail; record stopped; note added after the run: the harness sent the first write's 17-byte message to tile 0's 16-byte inbox in two parts, 22 ms apart on the serial link; the bus waited with SCL low and tile 1's capture filled with idle entries before the STOP (the AD3 shows the write whole on the wire, 127 clock pulses and the STOP). (22 ms is 271 idle entries of 82 us; the buffer holds 511). FACTORY_LOG FB-061; fixed in the harness, and the run of 18:13 passed; log `captures/bench_1225/8_4_20261226_164443.log` | no |
| 8.4 capture and replay (single run, not filmed) | 2026-12-26 18:13 | keyer-s5-97-g24b0e02 N=3 | pass; display after the replay: as recorded; sigrok: the two recordings are the same, and the writes of the text written; log `captures/bench_1225/8_4_20261226_181342.log` | no |
| 8.12 USB keyboard on the Mac (single run, not filmed) | 2026-12-27 00:51 | 328f8e0 N=3 USB=1 | fail; see the lines above; listed by macOS: yes; TextEdit as predicted: yes; the AD3's recording holds IN, DATA and ACK: NO; note added after the run: the harness's limit, not the bus: all ten buffers hold the IN, Keyer's DATA with good CRCs and the host side's ACK, the ACK 7.92 to 7.98 bit times after Keyer's packet at Keyer's pins; the check refused anything over 7.5, which USB 2.0 7.1.18.1 measures at the host's port pins, not through a hub and a cable at the device (a device waits 16, 7.1.19.1). FACTORY_LOG FB-064. With the limit at 16 the ten kept buffers judge 10 of 10 pass (bench_results/usb_keyboard.attempt1/). The run stays a fail.; log `captures/bench_1225/8_12_20261227_005102.log` | no |
| 8.12 USB keyboard on the Mac (single run, not filmed) | 2026-12-27 00:57 | 328f8e0 N=3 USB=1 | pass; listed by macOS: yes; TextEdit as predicted: yes; the AD3's recording holds IN, DATA and ACK: yes; note added after the run: TextEdit: Ahan answered y to 'exactly'; his photo of the screen (not in the repo) shows 'Keyer types this KEYER done', the first letter a capital. Keyer sends a lower-case k (no Shift in that report); this Mac capitalises the first letter of a sentence (its NSAutomaticCapitalizationEnabled reads 1). That is the likely cause, not shown by a run with the setting off. Every other character is as sent. The Mac is the host through the Dell dock's hub; the cable is a cut Apple USB-A cable, D+, D- and ground only, its 5 V wire taped back and connected to nothing; the pull-up on D- is 1 kohm + 510 ohm to the Dock's 3.3 V (no 1.5 kohm was on the desk); log `captures/bench_1225/8_12_20261227_005739.log` | no |
| 8.14 the display at I2C Fast-mode, rate measured (single run, not filmed) | 2026-12-27 01:18 | keyer-s5-97-g24b0e02 N=3 | pass; the display's 10 writes at Fast-mode: every one status 0: each byte ACKed; sigrok (i2c on DIO 3, 4): the buffer holds the START, the address 3C and the first 12 data bytes sent, in order, each followed by the display's ACK (13 ACKs), no NACK, no warning; SCL measured over 116 periods inside bytes, at 40 ns a sample: median period 2640 ns = 378.8 kHz; shortest high 920 ns, shortest low 1720 ns; the golden model of this build: period 2520 ns = 396.8 kHz, high 960 ns, low 1560 ns; measured minus model: +120 ns (the pull-ups' rise, which the firmware waits out); display: as written (Ahan's answer); note added after the run: the measured 378.8 kHz is under the 400 kHz asked: at 50 MHz the firmware's period is 126 clocks (396.8 kHz on the model) and it counts SCL's high time from when it reads the line high, so the pull-ups' rise (120 ns here) is added to every period. Three trials of mine before this run, each answered n at the display question so none could be a pass, are kept in captures/bench_1225/i2c400_trials/: 01:12 (folder trial2) read no transfer, the display's START was before the buffer (FACTORY_LOG FB-067, fixed); 01:13 and 01:14 read the same bytes and the same 378.8 kHz as this run; log `captures/bench_1225/8_14_20261227_011837.log` | no |
| 8.15 receive sweep, the AD3 as the sender (single run, not filmed) | 2026-12-27 01:41 | keyer-s5-97-g24b0e02 N=3 | fail; see the rows above; 19 of 21 pass, 2 fail; 7/21 ds2408 fail the check on the recording: ds2408: 5 annotations, 5 expected; first difference at 4: got 'PIO sample: 0x8f', expected 'PIO sample: 0x0f' onewire_network: 7 annotations, 7 expected; first difference at 6: got 'Data: 0x8f', expected 'Data: 0x0f'; 15/21 rtc8564 fail the check on the recording: i2c row: 30 texts, expected 30; first difference at 16: sigrok ['NACK', 'Data write: 03', 'NACK'], expected ['ACK', 'Data write: 03', 'ACK']; note added after the run: both fails are the harness's (FACTORY_LOG FB-066), found on the two recordings and then measured: ds2408, the pattern ended 12 us into the last read slot and the AD3, its idle set to 1, drove the open-drain line high while Keyer held it low, so sigrok read the last bit as 1; rtc8564, the 530 ns samples put an SDA change of the judge's master (0.3 us after SCL falls in the model) in the same sample as SCL's fall nine times, and the board did not ACK the second address, most likely taking an SDA fall in SCL's sample as a START (not shown directly at 1 MS/s; the row passes once the two are a sample apart). Keyer's outbox was the model's in both rows. The recordings are kept in captures/bench_1225/rx/sweep1_0141/. The run stays 19 of 21; log `captures/bench_1225/8_15_20261227_014139.log` | no |
| 8.15 receive sweep, the AD3 as the sender (single run, not filmed) | 2026-12-27 02:02 | keyer-s5-97-g24b0e02 N=3 | pass; 21 of 21 pass, 0 fail; note added after the run: the same 21 rows after FB-066's two fixes (an open-drain line idles released; changes the model makes at different times never share a sample): 21 of 21. Only rtc8564's pattern differs from the first sweep's (9 changes one sample later). Rows and recordings: docs/bench_rx.md, captures/bench_1225/rx/sweep2_0202/; log `captures/bench_1225/8_15_20261227_020200.log` | no |
| 8.13 60 MHz build: one 10BASE-T frame, recorded on TX+ (single run, not filmed) | 2026-12-27 02:12 | keyer-s5-178-g271035c N=3 MHZ=60 | pass; build loaded for this run: keyer-s5-178-g271035c N=3 MHZ=60 (sha256 f32508ba462a...); the bridge answers with the core at 60 MHz: tiles 3, front end version 2; outbox after the frame: 0F (the firmware reports the block's first byte, 0F); frame: 64 bytes after the SFD (destination to FCS), 576 bits on TX+; bytes as sent: preamble 7 x 55, SFD D5, destination ff:ff:ff:ff:ff:ff, source 02:4b:45:59:45:52, EtherType 88B5, payload 0F "KEYER AT 60 MHZ" and 30 zeros, FCS B1 85 74 1B (CRC-32 recomputed: right); bit time 100.0125 ns over 576 bits (-125 ppm against the AD3's clock): the core clock is 59.9925 MHz; the 50 MHz crystal alone would give 120 ns; largest deviation of a bit's middle edge from the fitted grid: 10.7 ns (10 ns samples); start of idle: TX+ high for 310 ns after its last rise; TShark on eth60.pcap: 1 frame, 64 bytes, type 0x88b5, source 02:4b:45:59:45:52, FCS good; keyer.fs loaded again afterwards: MCID reads tiles 3; note added after the run: not a network card: TX+ alone, recorded by the AD3 at 100 MS/s on J4-5; nothing is between the pins and a twisted pair. The -125 ppm is against the AD3's clock, whose tolerance is not in FACTS; log `captures/bench_1225/8_13_20261227_021246.log` | no |
| 8.16 10BASE-T into a real port: the dock's link and tcpdump on the Mac (single run, not filmed) | 2026-12-27 15:58 | keyer-s5-178-g271035c N=3 MHZ=60 | pass; build loaded for this run: keyer-s5-178-g271035c N=3 MHZ=60 (sha256 f32508ba462a...); en10 before the run: autoselect (none), no link; the bridge answers with the core at 60 MHz: tiles 3; fw/eth_10bt_tx.s loaded (88 words), nothing staged; link pulse on TX+: high for 70 ns (4 clocks at 60 MHz are 66.7 ns; 10 ns samples), nothing else on TX+ in the 0.33 ms buffer; TX- low throughout: the pulse is positive, TX+ above TX-; en10 reports a link 0 s after Enter: media autoselect (10baseT/UTP <full-duplex>), status active; 5 frames sent, a second apart; outbox 0F 0F 0F 0F 0F (0F for each block sent); AD3, frame 1: frame: 64 bytes after the SFD (destination to FCS), 576 bits on TX+; AD3, frame 1: bytes as sent: preamble 7 x 55, SFD D5, destination ff:ff:ff:ff:ff:ff, source 02:4b:45:59:45:52, EtherType 88B5, payload 0F "KEYER TO PORT 1" and 30 zeros, FCS 69 52 F1 24 (CRC-32 recomputed: right); AD3, frame 1: bit time 100.0000 ns over 576 bits (+0 ppm against the AD3's clock): the core clock is 60.0000 MHz; the 50 MHz crystal alone would give 120 ns; AD3, frame 1: largest deviation of a bit's middle edge from the fitted grid: 0.0 ns (10 ns samples); AD3, frame 1: start of idle: TX+ high for 300 ns after its last rise; AD3, frame 1: TShark on eth60.pcap: 1 frame, 64 bytes, type 0x88b5, source 02:4b:45:59:45:52, FCS good; AD3, frame 1: TX- against TX+ inside the frame (57.5 us): equal for 0 ns beyond 20 ns of an edge; en10 counters over the frames: 5 packets in, 0 input errors, 29 packets out, 0 collisions; link still up (autoselect (10baseT/UTP <full-duplex>)); tcpdump frame 1: 60 bytes, destination ff:ff:ff:ff:ff:ff, source 02:4b:45:59:45:52, EtherType 88b5, payload 0F "KEYER TO PORT 1" and 30 zeros: every byte as staged (the port delivers no FCS); tcpdump frame 2: 60 bytes, destination ff:ff:ff:ff:ff:ff, source 02:4b:45:59:45:52, EtherType 88b5, payload 0F "KEYER TO PORT 2" and 30 zeros: every byte as staged (the port delivers no FCS); tcpdump frame 3: 60 bytes, destination ff:ff:ff:ff:ff:ff, source 02:4b:45:59:45:52, EtherType 88b5, payload 0F "KEYER TO PORT 3" and 30 zeros: every byte as staged (the port delivers no FCS); tcpdump frame 4: 60 bytes, destination ff:ff:ff:ff:ff:ff, source 02:4b:45:59:45:52, EtherType 88b5, payload 0F "KEYER TO PORT 4" and 30 zeros: every byte as staged (the port delivers no FCS); tcpdump frame 5: 60 bytes, destination ff:ff:ff:ff:ff:ff, source 02:4b:45:59:45:52, EtherType 88b5, payload 0F "KEYER TO PORT 5" and 30 zeros: every byte as staged (the port delivers no FCS); tcpdump on en10: 5 of the 5 frames sent, each byte for byte as staged; en10 after the plug came out: autoselect (none), no link; keyer.fs loaded again afterwards: MCID reads tiles 3; note added after the run: into the Dell dock's Ethernet port (en10, a Realtek RTL8153 by its USB ids), through one 100 ohm resistor in each line and nothing else, and about half a metre of a cut patch cable: TX+ to the cable's pin 3, TX- to pin 6. First attempt. The link was already up when Enter was pressed, 3 min 26 s after the prompt: how long it took to come up was not measured. No frame had been sent by then, so it came up on the link pulses alone. The Mac says full-duplex, where a port that falls back on link pulses is expected to choose half duplex (FACTS_PROTOCOLS BE.9): not explained; Keyer only sends. By tcpdump's times frame 2 left 11.0 s after frame 1 (the AD3's recording is saved in between) and frames 2 to 5 are 1.25 s apart, so the note's 'a second apart' is loose. The port delivers a frame only if its FCS is right and strips the FCS; the FCS bytes are the AD3's. The 29 packets out are the Mac's own, onto the pair that is taped back. The AD3's leads are on the pin side of the resistors: logic levels, not the voltage at the port. The link pulses' spacing was not measured (0.33 ms buffer); log `captures/bench_1225/8_16_20261227_155807.log` | no |
| 8.17 10BASE-T link pulses: the interval, and the lines between two pulses (single run, not filmed) | 2026-12-27 19:15 | keyer-s5-178-g271035c N=3 MHZ=60 | pass; build loaded for this run: keyer-s5-178-g271035c N=3 MHZ=60 (sha256 f32508ba462a...); en10 before the run: autoselect (none), no link: the plug is out; the bridge answers with the core at 60 MHz: tiles 3; fw/eth_10bt_tx.s loaded (88 words) and running, nothing staged; the pulse 1 interval after the trigger's rises 16.000230 ms after it by the AD3's clock, 70 ns wide; 1 x 960,012 clocks at 60 MHz are 16.000200 ms: +30 ns (+1.87 ppm); the pulse 10 intervals after the trigger's rises 160.002320 ms after it by the AD3's clock, 70 ns wide; 10 x 960,012 clocks at 60 MHz are 160.002000 ms: +320 ns (+2.00 ppm); the pulse 100 intervals after the trigger's rises 1600.023160 ms after it by the AD3's clock, 70 ns wide; 100 x 960,012 clocks at 60 MHz are 1600.020000 ms: +3160 ns (+1.97 ppm); link pulse to link pulse: 16.0002316 ms by the AD3's clock, over 100 intervals (a transmitter's is 16 ms, give or take 8: BE.7); between two pulses: 54 buffers at 100 MS/s, each triggered by a link pulse and moved 300 us later than the one before, cover -0.163830 to 16.063850 ms after it without a hole. TX+ has the trigger's pulse, the next one 16.000230 ms later and no other change; TX- is low in every buffer (the buffers are of 54 different intervals, not of one); keyer.fs loaded again afterwards: MCID reads tiles 3; note added after the run: started from the laptop by the session, with Ahan away from the bench and the bench still wired as for 8.16 (Ahan that evening: 'run everything u need to now'); not filmed. The Ethernet cable's plug was out of the dock: a trial at 19:05 ran the link pulses for 20 s and en10 reported no link. Trials of the same measurement outside the ledger between 19:05 and 19:13 gave +2.28, +2.01 and +1.92 ppm over 100 intervals. The 2 ppm over the model's 960,012 clocks is the same share at 16 ms, 160 ms and 1.6 s, as two clocks that differ by 2 ppm give; the run measures the interval in the AD3's seconds and does not count the board's clocks, so 960,012 is the model's figure, and one clock more or fewer in an interval would read as 1 ppm. Neither clock's accuracy is in FACTS. An awk pass over the 57 raw buffers gives the same three pulse times, high samples on TX+ only in the first and the last buffer of the sweep, none on TX-, and 54 different time stamps. The sweep's buffers are of 54 different intervals; a change shorter than 10 ns, or one that is not in every interval, can be missed; log `captures/bench_1225/8_17_20261227_191528.log` | no |

### 8.10 Overnight: the bench marathon (F-013 a)

Every transmit protocol in PROTOCOLS.md that this wiring can record, one
after another, unattended: loaded on core 0, its judge's `rtl_case()`
message pushed, recorded by the AD3, judged by the judge's own check, as
8.6 does for one. The list and the prediction were registered in
`docs/bench_marathon.md` before any run. Nothing on the bench moves:
8.1's wiring as it is after 8.8 (and after 8.12's V-steps, which put it
back), `keyer.fs` loaded, both USB cables in, the Dock and the AD3
powered all night.

**Before you leave it** (about 10 minutes, with the session):
1. The photo of W0 showed the AD3's DIO 2 on the stick's DIN (J5-5),
   DIO 0 on J5-6 and DIO 1 on the buzzer's row 25: the marathon records
   uo2, uo3 and uo4 on those three (four protocols use them; the stick
   may flash and the buzzer click while they run).
2. 8.6 step 2's workspace, `tools/wf/keyer_catalogue_fast.dwf3work`
   (100 MHz, 32 Ki, trigger DIO 6 falling, 5 us before the trigger).
3. A second one the same way, at **10 MHz** with **100 us** of the
   buffer before the trigger, saved as
   `tools/wf/keyer_marathon_10m.dwf3work`; quit WaveForms.
4. Start it, the Mac kept awake by `caffeinate`:
   ```sh
   caffeinate -i .venv/bin/python tools/bench_marathon.py run --serial PORT --build "BUILD" --resume
   ```
   It prints one line a protocol (`[3/60] ir_rc6 pass record`) and
   appends each result to `captures/bench/marathon.jsonl` as it comes;
   each recording stays as `captures/wf/cat_ID.csv`. A Record-mode row
   takes its run time plus about 15 s, a buffered row about 25 s:
   docs/bench_marathon.md gives the total. Leave the lid open.
5. If it stops (a cable, the Mac sleeping), the same command goes on
   from the first protocol with no result.

**In the morning:** tell me, and the session reads `marathon.jsonl`,
compares it with the prediction and writes the results into
`docs/bench_marathon.md` and 8.9. A fail is listed with its recording;
nothing is run again until the prediction's comparison is written.

### 8.11 Run 8: the real devices from three tiles at once (F-019 2b)

On the evening this comes after 8.8 and before 8.12; 8.10 starts after
both. The bench's three outside devices, each driven by its own tile of
the three-core build, all at once, each judged from an AD3 recording by
sigrok. Nothing moves: 8.1's wiring, `keyer.fs` loaded. The firmware is
the repo's, unchanged, and each passes `keyerasm --check-timing` at 50 MHz:

| Tile | Firmware | Device | Pin | AD3 |
|---|---|---|---|---|
| 0 | `fw/i2c_master.s` | the OLED: four lines of text (`bench.py`'s start-up, window and frame) | uio2 SCL, uio3 SDA | DIO 3, DIO 4 |
| 1 | `fw/ws2812.s` | the stick: one frame, dim red, dim green, dim blue, dim white | uo2 | DIO 2 |
| 2 | `fw/melody.s`, thread 1 | the buzzer: 440 Hz (440.001 at 50 MHz) for 1.5 s | uo4 | DIO 1 |

1. Once, in the WaveForms GUI: open Logic with all sixteen DIO signals
   (as 7.2); set the acquisition mode to Repeated, the rate to 25 MHz and
   the samples to 32 Ki; set the trigger to a rising edge on DIO 2 (the
   stick's DIN, uo2), with the trigger position set so that 10 us of the
   buffer come before the trigger; Save Workspace As
   `tools/wf/keyer_stick.dwf3work` and quit WaveForms. If 25 MHz is not
   offered, take the nearest rate above it and tell me (the judge needs at
   least 10 MS/s).
2. Then:
   ```sh
   .venv/bin/python tools/bench_devices.py --serial PORT --build "BUILD"
   ```
   It runs twice, about 30 s each, because the AD3 records one way at a
   time. Each run resets the chip, gives uio2 and uio3 to tile 0, uo2 to
   tile 1 and uo4 to tile 2, loads the three programs, fills the stick's
   and the tone's inboxes, starts all three tiles in one round trip and
   feeds the OLED's bytes as tile 0 takes them. Run 1 is a Record-mode
   recording at 1 MS/s with the catalogue's workspace (8.1); run 2 is the
   buffer of step 1, triggered by the stick's first bit. You should see
   the text `KEYER X3 / OLED TILE 0 / STICK TILE 1 / BUZZER TILE 2` on the
   OLED, the stick light red, green, blue and white, and hear the tone,
   once a run. The lines:
   ```
   tile 0 (OLED): 10 writes, status 00 00 00 00 00 00 00 00 00 00
   tile 1 (stick): one frame of 4 LEDs, status 00
   tile 2 (buzzer): 440.001 Hz for 1.50 s, status 00
   i2c (sigrok on DIO 3, 4): 10 transfers, ... data bytes to 3C, as sent; every address and byte ACKed (... ACKs, by the display), no NACK, no warning
   buzzer (sigrok pwm on DIO 1): ... periods (the tone has 660), mean 2272.72 us = 440.0.. Hz (sent 440.001 Hz, ...), each within ... us of 2272.72 us
   at once: I2C active ... ms, the stick's frame ... ms, the buzzer ... ms (from the first edge of the three): the frame and the tone each overlap the I2C traffic
   stick (sigrok rgb_led_ws281x on DIO 2, 25 MS/s buffer): #080000 #000800 #000008 #040404; sent #080000 #000800 #000008 #040404: as sent, no warning
   devices OK
   saved bench_results/devices/ (commit it: git add bench_results)
   ```
   **Predictions** (written 2026-12-23, before the run): every I2C
   address and data byte ACKed, and the ACK is the display's own: the
   firmware releases SDA for the ACK bit, so with no display there the
   pull-ups read NACK; the stick's four colours as sent; the tone's
   frequency within 0.1 % of 440.001 Hz, each period within two samples
   (2 us); the stick's frame and the tone each overlapping the I2C
   traffic in time. The stick's frame (about 0.12 ms) ends before the
   tone's first edge, half a period after tile 2 starts, so those two do
   not overlap each other.

   Neither the stick nor the buzzer answers on a wire. The recordings show
   what Keyer sent them; that the real stick lit those colours and the
   real buzzer sounded is on the video, not in a recording. The OLED's
   ACKs are the one electrical answer from a real device here.

   `--judge bench_results/devices` judges the committed files again
   without the board. If a line is not as predicted, stop and send the
   lines.
3. The session commits the run's files in `bench_results/devices/`
   (the terminal's log, the verdict, sigrok's annotations, the Record
   recording as an edge-only VCD, which holds every sample, and the buffer
   as a gzipped CSV). A run made again moves the earlier one to
   `bench_results/devices.attempt1` (and on), and every attempt is
   committed:
   ```sh
   git add bench_results
   ```

**Film:** yes (VIDEO.md shot 8). The phone over the Dock for run 1: the
OLED filling, the stick's four colours and the buzzer's tone at once;
the screen recording on the terminal until `devices OK`.

On the model: `tools/test_bench_peers.py` (each judge on a recording
made from a model, and refusing a NACK, a wrong colour and a wrong
frequency); `tools/test_bench_rehearsal.py`'s `test_8_11_real_devices`
runs the command as written with `--height 32 --tone-seconds 0.02`.

### 8.12 Run 9: Keyer as a USB keyboard on the Mac (F-019 2a)

**Status, 2026-12-27: run twice, not filmed.** 00:51 fail, on the
harness's limit for the host's ACK (FACTORY_LOG FB-064); 00:57 pass
(8.9). Until then this run was recorded as not run (2026-12-26). The
text from "After 8.11" on is the plan as it was written before the run.
What was different on the night:

- **The cable, not a breakout.** A cut Apple USB-A cable. Inside it are
  a red, a white and a green wire and the bare strands of the shield. By
  Ahan's multimeter with the plug powered, the red wire is at 5 V and
  the other two at 0 V. **The red wire is folded back, taped, and
  connected to nothing**, as the breakout's VBUS pin in the plan. Green
  (D+), white (D-) and the shield (ground) are soldered to jumpers.
- **The rows.** D+ is breadboard row 2: the jumper from J4-9, AD3 DIO 9
  and the green wire's jumper. D- is row 12: the jumper from J4-10, AD3
  DIO 10, the white wire's jumper and the pull-up. The 3.3 V jumper from
  J4-2 is in row 29. The cable's ground is in a ground hole of the left
  socket (J6), because the AD3's ground wire is in J4-4.
- **The pull-up** is 1 kohm (row 29 to row 20) in series with 510 ohm
  (row 20 to row 12), 1.51 kohm: the resistor kit has no 1.5 kohm.
- **The host** is the Mac through the hub in the Dell dock: the cable's
  plug went into the dock, where the Tang Dock's own cable also is; the
  AD3 is in the Mac's lowest USB-C port.
- **The capture's limit for the host's ACK** (step 5 below) was 7.5 bit
  times, which USB 2.0 7.1.18.1 gives "measured at the host's port
  pins". At Keyer's pins, behind the dock's hub and the cable, the ACK
  came 7.92 to 7.98 bit times after Keyer's packet in all ten buffers of
  the 00:51 run, and the check failed each one on that alone. The check
  now accepts the ACK up to 16 bit times, the earliest a device may give
  up (7.1.19.1, "measured at the data pins of the device", FACTS U11).
  The ten kept buffers of the failed run judge 10 of 10 pass with it
  (`bench_results/usb_keyboard.attempt1/`); that run stays a fail in
  8.9.
- **The 00:57 run** (`bench_results/usb_keyboard/`): macOS lists the
  device with idVendor 4617 and idProduct 1 at USB Address 10; the
  outbox is 02 after the first Caps Lock and 00 after the second; the
  capture's first try holds IN to address 10 endpoint 1 (CRC5 0x0D),
  Keyer's DATA1 `02 00 00 00 00 00 00 00` (CRC16 0x2D3E) and the host
  side's ACK, Keyer answering 4.26 bit times after the IN and the ACK
  7.98 after Keyer.
- **TextEdit: the first letter.** Ahan answered y to "exactly `keyer
  types this KEYER done`". His photo of the screen (not in the repo)
  shows `Keyer types this KEYER done`: a capital K at the start. Keyer
  sends a lower-case k; this Mac capitalises the first letter of a
  sentence (its `NSAutomaticCapitalizationEnabled` reads 1). That is
  the likely cause; no run was made with the setting off. Every other
  character is as sent.
- **Afterwards.** The cable's plug came out of the dock at once (V0).
  **V2 to V10 are not done** as of 2026-12-27 02:30: the three jumpers,
  the two resistors and the AD3's two leads are still on rows 2, 12, 20
  and 29, and 8.15 was run with them there (its open-drain rows on uio5
  have the 1.51 kohm as their pull-up). They go back before any run of
  8.10.

After 8.11 (and after 8.6 and 8.8, which use J4-9 directly), before 8.10.
Tile 0 runs `fw/usb_hid_keyboard.s`, unchanged, built for 50 MHz: a bit
is 33 cycles, 1.5152 Mbit/s, 1.01 % fast, inside the 1.5 % of FACTS U1
(`--check-timing` at 50 MHz passes, with the file's one waiver, the JMPR
at line 372). The Mac is the USB host, through a hub. D+ is uio4 (J4-9),
D- is uio5 (J4-10); AD3 DIO 9 and DIO 10 record them from the breadboard.

**Never connect the USB 5 V (VBUS) to anything.** The Dock has its own
USB-C cable for power. Only D+, D- and GND go from the breakout to the
bench; the breakout's VBUS pin is covered with tape and touches nothing.
The 1.5 kohm pull-up on D- goes to the Dock's 3.3 V (J4-2), never to 5 V.
That 3.3 V suits the pull-up, and that the FPGA's 3.3 V outputs suit the
Mac's low-speed receiver, are not in FACTS (unverified): the run is the
test.

**Wiring.** Everything unplugged: the Dock's cable, the AD3's cable, and
the breakout in nothing. One step at a time, "done" after each.

| Step | Wire | From | To | Why |
|---|---|---|---|---|
| U1 | AD3 DIO 9 | J4-9 (W7) | breadboard row 45 (an empty row) | records D+ |
| U2 | a male-to-male jumper | J4-9: right socket, top row, 5th hole from the left | breadboard row 45 | uio4 = D+ |
| U3 | AD3 DIO 10 | J4-10 (W8) | breadboard row 50 | records D- |
| U4 | a male-to-male jumper | J4-10: right socket, bottom row, 5th hole | breadboard row 50 | uio5 = D- |
| U5 | a male-to-male jumper | J4-2: right socket, bottom row, 1st hole (+3V3) | breadboard row 55 | the pull-up's supply |
| U6 | the 1.5 kohm resistor | breadboard row 55 | breadboard row 50 | the pull-up on D- (FACTS U14) |
| U7 | a jumper | the breakout's D+ pin | breadboard row 45 | D+ |
| U8 | a jumper | the breakout's D- pin | breadboard row 50 | D- |
| U9 | a jumper | the breakout's GND pin | J4-4: right socket, bottom row, 2nd hole (GND); if a wire is already in it, stop and tell me | the common ground |
| U10 | tape | over the breakout's VBUS pin | | nothing connects to it |
| U11 | none | | | Photo before power. The session checks every wire, and that nothing touches VBUS. |
| U12 | USB | | | The Dock's cable into the Mac's first port; the hub into the second; the AD3's cable into the hub. The breakout stays out. |

Then load the USB build (into the FPGA's memory: lost at power-off, so
after the wiring):

```sh
openFPGALoader -b tangprimer25k fpga/tangprimer25k/build/keyer_usb.fs
```

Once, in the WaveForms GUI (the AD3 now on the hub): open Logic with all
sixteen DIO signals (as 7.2), the pull setting at none (a pull on DIO 9
or 10 would load D+ or D-); set the acquisition mode to Repeated, the
rate to 25 MHz and the samples to 32 Ki (1.31 ms); set the trigger to a
rising edge on DIO 9 (D+), with the trigger position set so that 10 us of
the buffer come before the trigger; Save Workspace As
`tools/wf/keyer_usb.dwf3work` and quit WaveForms. If WaveForms does not
find the AD3 through the hub, stop and tell me.

**The run.** One command; it asks for each step and waits for Enter:

```sh
.venv/bin/python tools/bench_usb.py --serial PORT --build "BUILD"
```

1. It resets the chip, checks `MCID` (3 tiles), gives every pin to tile
   0, loads the firmware and starts it: `tile 0 runs
   fw/usb_hid_keyboard.s at 50 MHz: ... words, BITP 33 cycles = 1.5152
   Mbit/s (+1.01 %; FACTS U1 allows 1.5 %)`.
2. `Now plug the USB breakout into the hub`: plug it in, press Enter. It
   reads `ioreg -p IOUSB -l -w0` once a second for up to 20 s. Predicted:
   `macOS lists Keyer after N s: idVendor 4617, idProduct 1, USB Address
   N`. Only that device's block of `ioreg` is kept (`ioreg.txt`). The
   property names it looks for (`idVendor`, `idProduct`, `USB Address`)
   are from memory, not FACTS: if it says it is not listed and the
   System Information app shows a device with vendor ID 0x1209, tell me.
3. macOS may open a "Keyboard Setup Assistant" window for a new keyboard
   (unverified): close it. Open TextEdit with a new, empty document.
   Press Enter in the terminal, then click into the TextEdit window
   within 5 s and leave the keyboard and mouse alone. Keyer types `keyer
   types this `, presses Caps Lock, types `keyer`, presses Caps Lock
   again, types ` done` and Return. Predicted in TextEdit: `keyer types
   this KEYER done` and a new line (a U.S. or ABC input source assumed:
   the HID tables say the keys are "typically remapped for other
   languages in the host system", FACTS_PROTOCOLS BU.2). Predicted in the
   terminal (unverified: that macOS sends a boot keyboard its Caps Lock
   light is not in FACTS): `Caps Lock 1: outbox 02: bit 1 set, as
   predicted` and `Caps Lock 2: outbox 00: bit 1 clear, as predicted`
   (the LED byte of SET_REPORT, bit 1 Caps Lock, FACTS_PROTOCOLS KH.18).
4. It asks whether TextEdit shows exactly that text: click back into the
   terminal and answer y or n.
5. The capture. Press Enter and keep your hands off the keyboard; each
   try takes about 25 s (WaveForms starting). The trigger is the first
   rising D+ after the AD3 is armed, which is the Mac's next poll of
   Keyer's endpoint; Keyer only answers a poll with data when a report
   is waiting, so during each try it holds Left Shift (a report of `02
   00 00 00 00 00 00 00`, nothing typed) and releases it after. A try
   passes when sigrok (`usb_signalling` low speed, `usb_packet`,
   `usb_request`) reads, at the trigger: the Mac's `IN` to Keyer's
   address, endpoint 1, with a good CRC5; Keyer's `DATA0` or `DATA1`
   carrying that report, with a good CRC16; the Mac's `ACK`; Keyer's
   answer 2 to 7.5 bit times after the IN (FACTS U8, U9) and the Mac's
   ACK within 7.5 (U10); the address the same as `ioreg`'s. Up to ten
   tries, each reported (`try 1: PASS IN ADDR ... EP 1 (CRC5: ...),
   Keyer's DATA0 [ 02 00 00 00 00 00 00 00 ] (CRC16: ...), the Mac's
   ACK; ...`); a failed try says why (`NAK`, no ACK, another report) and
   another is made.
6. It ends `usb OK: listed yes; TextEdit as predicted; Caps Lock as
   predicted; capture try 1` and `saved bench_results/usb_keyboard/`,
   then `V0: unplug the USB breakout from the hub now`. Do that first.

`--judge bench_results/usb_keyboard` judges the committed buffers again
without the board. The session commits the run's files in
`bench_results/usb_keyboard/` (the terminal's log, the verdict with the
predictions beside the results, `ioreg.txt`, and each try's buffer,
status and sigrok annotations), and any earlier attempt's, moved to
`usb_keyboard.attempt1` and on:

```sh
git add bench_results
```

**Back to 8.1's wiring.** 8.10 needs AD3 DIO 9 and DIO 10 on J4-9 and
J4-10 directly: 21 of its 60 rows use uio4 or uio5 (ad5626, am230x, aud,
avr_pdi, caliper, cec, dali, enc28j60, ltc242x, ltc26x7, mlx90614,
mrf24j40, pjdl, pjon, sda2506, sdcard_sd, sdq, seven_segment, st7735,
tlc5620, wiegand), and the FPGA's pull-ups on J4-9 and J4-10, which
`keyer_usb.fs` turns off, are back only with `keyer.fs`. One step at a
time, everything unplugged:

| Step | What |
|---|---|
| V0 | The breakout out of the hub (the run's last line) |
| V1 | Unplug the Dock's cable and the hub from the Mac |
| V2 | The breakout's GND jumper out of J4-4 (U9) |
| V3 | The breakout's D- jumper out of row 50 (U8) |
| V4 | The breakout's D+ jumper out of row 45 (U7) |
| V5 | The resistor out of rows 55 and 50 (U6) |
| V6 | The jumper from J4-2 to row 55 out (U5) |
| V7 | The jumper from J4-10 to row 50 out (U4) |
| V8 | AD3 DIO 10 from row 50 back into J4-10: right socket, bottom row, 5th hole (W8) |
| V9 | The jumper from J4-9 to row 45 out (U2) |
| V10 | AD3 DIO 9 from row 45 back into J4-9: right socket, top row, 5th hole (W7) |
| V11 | Photo before power: the bench as W14's photo |
| V12 | The Dock's cable into the Mac's first port, the AD3's cable back as before (into the Mac's second port), then load `keyer.fs`: |

```sh
openFPGALoader -b tangprimer25k fpga/tangprimer25k/build/keyer.fs
```

**Film:** yes (VIDEO.md shot 9). The screen recording on TextEdit and
the terminal from step 3 to the second Caps Lock line: text appearing
that nobody types, `KEYER` in capitals, then lower case again; the phone
on the Dock and the breakout in the hub, the Mac's keyboard untouched in
the frame.

On the model: `tools/test_bench_peers.py` (the capture's judge on
buffers made from the usb_hid_keyboard judge's host and device models:
IN, DATA and ACK pass; a NAK, a missing ACK, another report, another
address, too slow a rate and one inverted bit time are refused; the
Mac's stand-in types and answers Caps Lock against the judge's device
model); `tools/test_bench_rehearsal.py`'s `test_8_12_usb_keyboard` runs
the command as written on the golden model, the Mac a stand-in
(`tools/protomodels_usb_mac.py`, the judge's host with polling, typing
and SET_REPORT), the texts shortened.

### 8.13 10BASE-T to a real network card: not by the 26th

**Status, 2026-12-27 afternoon: the run into a real port was made at
15:58 and passed. It is 8.16, with the facts, the parts and the cable
this section says were missing (F-029).** The rest of this section is
as it stood that morning.

**Status, 2026-12-27 morning: the run into a real port has not been made, and
Ahan has not decided whether to try it (F-028).** What changed since the
list below was written: the Dell dock has an Ethernet port, so reason 4
is gone; the 60 MHz build exists, closes timing and runs on the board,
so reasons 1 and 2 are gone (below). Reasons 3 and 5 stand, the analogue
parts between the pins and a socket are still not on the desk or in
FACTS, and there is no Ethernet cable Ahan can cut.

**What was run instead, 02:12, pass (8.9): the 60 MHz build, and one
frame recorded on TX+.** One command, no wire moved:

```sh
bench 8.13
```

- **The build.** `MHZ=60 NCORES=3 bash fpga/tangprimer25k/build.sh`
  gives `build/keyer_60.fs` (sha256 `f32508ba...`, built 2026-12-26 from
  keyer-s5-178-g271035c): the Dock's 50 MHz through the FPGA's PLL, x 24
  / 20 (`keyer_tangprimer25k_pll60.v`, the board wrapper unchanged
  behind it, in reset until the PLL's lock). nextpnr: 77.4 MHz achieved
  for the 60 MHz required. The PLL's formula and VCO range are Apicula
  0.36's, not checked against Gowin's documents (unverified); on the
  board the PLL locks, since the chip leaves reset and answers.
- **The run** (`tools/evening.py` `run_8_13`, `tools/bench_eth60.py`)
  loads that bitstream, reads MCID through the bridge (521 clocks a
  bit): `tiles 3`. Tile 0 runs `fw/eth_10bt_tx.s`, built for 60 MHz,
  with one block staged (`0F` and the 15 bytes `KEYER AT 60 MHZ`). The
  AD3 records TX+ (uio0, J4-5, DIO 5) at 100 MS/s, 32 Ki samples,
  triggered by TX+'s first rise. Then `keyer.fs` is loaded again and
  MCID read (`tiles 3`): the bench is left on the 50 MHz build.
- **The frame, decoded from the recording:** 7 x 55 and D5, destination
  ff:ff:ff:ff:ff:ff, source 02:4b:45:59:45:52, EtherType 88B5, the
  payload staged padded with zeros to 46 bytes, FCS `B1 85 74 1B`, which
  is the CRC-32 of the frame: 64 bytes, every byte as staged. TShark
  reads the same bytes from `bench_results/eth60/eth60.pcap` with its
  FCS check on: one frame, type 0x88b5, FCS good. The outbox holds 0F,
  the firmware's report of the block sent.
- **The clock.** The bit time over the frame's 576 bits is 100.0125 ns,
  which would read as a core clock of 59.9925 MHz (125 ppm slow); but
  one 10 ns sample over this frame is 174 ppm, so the recording cannot
  show a difference that small (8.17, over 100 link pulses of the same
  build, finds 2 ppm). The 50 MHz crystal without the PLL would give 120 ns. The
  largest distance of a bit's middle edge from the fitted grid is
  10.7 ns with samples 10 ns apart: the recording's resolution, not a
  jitter measurement. The start of idle holds TX+ high for 310 ns.
- **What this does not show.** That a network card accepts the frame.
  Nothing is between the pins and a twisted pair; TX- (uio1, J4-6) has
  no AD3 line, so one side of the pair is recorded; the link pulse
  (16 ms after a frame) is outside the 0.33 ms buffer and was not
  recorded. The AD3's clock tolerance is not in FACTS, so the 125 ppm
  cannot be set against the 100 ppm 802.3 asks (FACTS E1, unverified):
  it is neither shown inside nor outside.
- On the model: `tools/test_bench_eth60.py` (the model's frame at 60 MHz
  through the same check at three sample phases; the same cycles at
  50 MHz, one flipped payload bit with and without a refitted FCS, and a
  short start of idle are refused).

**What a run into the dock's port would still need:** the analogue parts
between two 3.3 V pins and the port's transformer, and what a port
expects of the signal there (no FACTS rows: nothing is to be bought or
wired until they are written from fetched sources); an Ethernet cable to
cut or a socket to wire to; whether the dock's port takes 10BASE-T at
all, and what it needs before it reports a link (not known; the
firmware's link pulse is 67 ns at 60 MHz, FACTS E4 unverified); the
802.3 figures of reason 5 verified; and `tcpdump` on the dock's
interface, which Ahan runs (it asks for his password). Transmit only:
receive needs the comparator of reason 3.

The list as written on 2026-12-23. Not possible on this bench by
2026-12-26, for reasons the repo already holds:

1. The Dock runs from its 50 MHz clock, and 10BASE-T cannot be sent at
   50 MHz: a half-bit is 50 ns, 2.5 cycles (`fw/eth_10bt_tx.s`'s header;
   `tools/test_keytiming.py` lists `eth_10bt_tx.s` at 50 MHz as CANNOT;
   FACTS E14: 20, 40 or 60 MHz).
2. A 40 or 60 MHz clock on the Dock needs the FPGA's PLL in
   `fpga/tangprimer25k/`, which has never been built, timed or run.
3. Receiving needs a comparator on the receive pair
   (`fw/eth_10bt_echo.s`: RX is ui3, "the output of an external
   comparator"); the bench has none.
4. The Mac has only USB-C ports, so the network card would be a USB
   Ethernet adapter, which is not on the desk.
5. The 802.3 figures the firmware and its model use are unverified
   (FACTS E1 to E7, E9 to E11): nothing is wired to a real card until
   they are.

What it would take later, each part with FACTS rows written from a
fetched source before it is bought: a clock the firmware can use (the
PLL in the build, then built, timed and run on the bench); the analogue
parts between the FPGA's pins and an RJ45 socket, transmit and receive
(the repo has no facts on them yet), and the receive comparator; a USB
Ethernet adapter for the Mac; and the 802.3 figures above verified.

### 8.14 Run 10: the OLED written at I2C Fast-mode, the rate measured (F-028)

**Status, 2026-12-27: run, not filmed; pass at 01:18 (8.9).** No wire
moves from 8.11. One command:

```sh
bench 8.14
```

The brief's FAQ names I2C at 100 and 400 kHz as standard targets (FACTS
C17). Until 2026-12-26 `fw/i2c_master.s` asked for 400 kHz gave about
300 kHz; the reworked firmware (`-D I2C_HZ=400000`, F-028) is the one
run here, at the Dock's 50 MHz.

- **The run** (`tools/bench_i2c400.py`). Tile 0 runs the I2C controller
  at Fast-mode and writes three lines to the OLED, `I2C FAST MODE`,
  `400 KHZ ASKED`, `MEASURED BY AD3`, in 10 writes. Tile 1 lights the
  stick first: its first rising edge triggers the AD3's buffer (25 MS/s,
  32 Ki samples, 1.31 ms, `tools/wf/keyer_stick.dwf3work`), and tile 0
  is started after it in the same bridge transfer, so the display's
  START falls inside the buffer.
- **Judged by:** every one of the 10 writes ends with status 0 (each
  byte ACKed by the display); sigrok's `i2c` decoder on the buffer reads
  the START, the address 3C and at least 8 data bytes in the order sent,
  each followed by the display's ACK, with no NACK and no warning (the
  first write is longer than the buffer, so its STOP is after it); SCL's
  period inside bytes is at least 2500 ns (400 kHz, and the SSD1306's
  shortest clock cycle, FACTS_PROTOCOLS B3) and at most the golden
  model's plus 250 ns for the pull-ups' rise; SCL high at least 600 ns
  and low at least 1300 ns (Fast-mode, FACTS_PROTOCOLS KT15.18); and
  Ahan's y/n on the display's text.
- **Result, 01:18:** all 10 writes status 0; sigrok reads the START, 3C
  and the first 12 data bytes, 13 ACKs, no NACK, no warning; SCL over
  116 periods at 40 ns a sample: **median period 2640 ns, 378.8 kHz**,
  shortest high 920 ns, shortest low 1720 ns; the display as written
  (Ahan). `bench_results/i2c400/`.
- **Which build.** The log does not show it: its `build:` line is a fixed
  label, and the last load logged before the run is `keyer_usb.fs`. `src/`
  is the same in both builds.
- **Why 378.8 and not 400.** On the golden model this build's period is
  126 clocks, 2520 ns, 396.8 kHz (high 960 ns, low 1560 ns): 2500 ns is
  125 clocks and a thread runs every second clock. On the bus the
  period is 120 ns longer, because the firmware counts SCL's high time
  from when it reads the line high, and the line takes that long to
  rise through the pull-ups. So the rate is never above the 400 kHz
  asked, and on a real bus it is under it by the rise time. At 60 MHz
  the model's period is 150 clocks, 2500 ns exactly; that build has not
  driven the display.
- **Trials before the run** (mine, each answered n at the display
  question, so none could be a pass; `captures/bench_1225/i2c400_trials/`):
  01:12 read no transfer, because tile 0 had started before the stick
  and the display's START was before the buffer (FB-067, fixed by the
  start order above); 01:13 and 01:14 read the same bytes and the same
  378.8 kHz as the run.
- On the model: `tools/test_bench_i2c400.py`; the firmware's judge is
  `tools/judges/test_fwjudge_i2c_master.py`.

### 8.15 Run 11: the receive sweep, the AD3's pattern generator as the sender (F-028)

**Status, 2026-12-27: run twice, not filmed. 01:41: 19 of 21, both
fails the harness's (FACTORY_LOG FB-066). 02:02, with those two faults
fixed: 21 of 21 (8.9).** Row by row, with the rows not played and why:
`docs/bench_rx.md`. No wire moves from where 8.12 left the bench. One
command, about 11 minutes, unattended:

```sh
bench 8.15
```

Every earlier run in this section has Keyer sending and the AD3
listening. Here the AD3 sends, so the receive side of a protocol is
shown on the board: Keyer as an I2C or SPI target, a 1-Wire or
smart-card device, a UART receiver.

**This is the one run where the AD3 drives pins.** Five lines, set in
`tools/wf/keyer_rx.dwf3work`: DIO 13, 14 and 15 push-pull at 3.3 V into
ui3, ui4 and ui5, which are inputs of the chip and have nothing else on
them; DIO 9 and 10 open drain on uio4 and uio5 (rows 2 and 12), released
at idle. Never give the AD3 a push-pull output on a uio pin, and never
use its V+ or V-.

- **The pattern** (`tools/bench_rx.py`). For a row, the judge's model of
  the other device is run with Keyer's firmware on the golden model, and
  everything the model puts on Keyer's input pads is recorded. That is
  cut into at most 2048 samples of a whole number of 10 ns, the AD3's
  custom pattern buffer as this workspace has it. Two changes the model
  makes at different times never share a sample (the later moves to the
  next); a row with changes closer than that for more than one sample is
  not played.
- **The plan** is made before the board runs (`bench_rx.py survey`,
  `docs/bench_rx.json`). The survey, the sweep and `bench_rx.py judge`
  need sigrok-cli and the pinned decoders and refuse to start without
  them: a row's check returns before it reads the wire where they are
  missing (FB-071). Candidates: the 47 catalogue rows whose judge
  has a model on the wire, and the SPI target in modes 0 to 3 (F-028),
  51 in all. Each pattern is replayed on the golden model at five
  settings of lateness and rate, a released uio line rising as late as
  measured on this bench (uio4 1.7 us with the FPGA's pull-up alone,
  uio5 0.1 us with 8.12's 1.51 kohm). A row is played only if every
  replay gives the judge's outbox and passes the row's check at 1 MS/s.
  21 are; 30 are not, mostly because the sender must wait for Keyer's
  answer, which a fixed pattern cannot.
- **A row on the board:** the chip is reset, the firmware loaded on tile
  0 and its inbox filled; WaveForms arms the Logic analyzer (all sixteen
  lines, 1 MS/s, 3 s) and plays the pattern once; then the outbox is
  read. **It passes if the outbox bytes are the golden model's and the
  row's own check passes on the recording** (the judge's hidden-test
  check: sigrok's decoder where the row has one), which reads Keyer's
  answers on the wire as well as the sender's side.
- **01:41, 19 of 21.** `ds2408`: sigrok read the last PIO bit as 1 for
  0. The pattern ended 12 us into the last read slot, and the AD3 drove
  the line high from that moment while Keyer held it low: its idle was
  set to "1", which on an open-drain channel is driven, not released
  (measured afterwards with Keyer driving nothing: at the end of a
  pattern both lines rise together with idle "1", and 1.6 us and 0.2 us
  late, as a release, with idle "Z"). For at most 17 us the AD3 and the
  FPGA drove one line against each other; six later rows of that sweep
  on the same line passed. `rtc8564`: Keyer did not ACK the second
  address. The judge's I2C master changes SDA 0.3 us after SCL falls; at
  530 ns a sample the two changes shared a sample nine times, one of
  them SDA falling in the address byte, which the board most likely saw
  before SCL's fall: a START (not shown directly at 1 MS/s; the row
  passes once the two are a sample apart). Keyer's outbox was the
  model's in both rows. Both are the harness's: FB-066.
  That sweep's recordings: `captures/bench_1225/rx/sweep1_0141/`.
- **02:02, 21 of 21**, after the two fixes: an open-drain line idles at
  "Z", and each of the model's changes has its own sample. Only
  `rtc8564`'s pattern differs from the first sweep's (nine changes one
  sample later); the other twenty are the same samples.
  `captures/bench_1225/rx/sweep2_0202/`.
- **The four SPI target rows** play the same three frames in modes 0, 1,
  2 and 3 with SCK at 100 kHz; in each, the outbox holds the seven MOSI
  bytes and sigrok reads Keyer's MISO bytes on uio0 for that mode. On the
  model, the mode 1 and mode 3 rows pass only with the target built for
  that mode. The mode 0 row also passes with the mode 3 build and the
  mode 2 row with the mode 1 build (the same clock edges; only the
  clock's level between frames differs), so those two rows show a target
  that works with such a master, not which build was loaded (found by
  the hardware session; `tools/test_bench_rx.py` pins it).
- **Before the first sweep** four rows were tried one at a time
  (`nes_gamepad`, `lm75`, `spi_slave_mode3`, `ds1307`): each passed.
  They are not in the ledger and the sweep's recordings replaced theirs.
- **What this does and does not show.** The receive side of 21 rows
  works on the FPGA build with a sender that is not Keyer. The sender's
  timing is the judge model's, cut to the sample step; it does not
  react, so nothing that needs a handshake is here, and no real device
  was on the other end. The 30 rows not played are not shown either way.
- **Why the app and not the SDK:** the WaveForms SDK finds no device on
  this Mac (BUGS 80), so the pattern goes through the WaveForms app's
  script. A script cannot add pattern channels: they are in the saved
  workspace (FACTS_PROTOCOLS, WaveForms rows).
- On the model: `tools/test_bench_rx.py`.

### 8.16 Run 12: 10BASE-T into a real port, the dock's (F-029)

**Status, 2026-12-27: run once at 15:58, not filmed: pass, on the
first attempt into the port (8.9; the link pulse and one frame had been
tried on the board without the cable, outside the ledger).** The Mac reported a link on the dock's Ethernet port
while Keyer sent only link pulses, and `tcpdump` on that port then
showed the five frames Keyer sent, each byte as staged. One command,
with a second one Ahan types in another window when it asks:

```sh
bench 8.16
```

```sh
sudo tcpdump -i en10 -c 5 -e -xx -w ~/keyer/eth_port.pcap --print ether src 02:4b:45:59:45:52
```

Transmit only. Keyer is `fw/eth_10bt_tx.s` on tile 0 of the 60 MHz
build (8.13), unchanged: 88 words, TX+ on uio0, TX- on uio1, both low
between frames, a 4-clock link pulse on TX+ every 16 ms.

**What must never be connected.** The cable's plug goes into the dock's
Ethernet port and nowhere else: never a wall socket, a switch or a
router. It is in the dock only while tile 0 drives the two pins: the
command says when to push it in and when to pull it out, and it is out
while a bitstream loads (an undriven pin has the FPGA's pull-up, and a
port that is looking for a partner sends its own pulses on either pair).
The cable's other six wires touch nothing and each other. No other
bench command is run while this wiring is on. As before: no 5 V on any
socket hole, the AD3's V+ and V- unused.

**The facts first.** `docs/FACTS_PROTOCOLS.md` BE.1 to BE.19, each from
a document fetched that day: how a port couples to the pair (a
transformer on each pair), the levels, the link pulse a port must
accept, what brings a link up, the fall-back of a port that
auto-negotiates, the FPGA pin's limits, and the dock's interface on this
Mac. 802.3 itself could not be fetched (it asks for an account); its
figures are quoted from the UNH-IOL conformance test suite.

**Between the pins and the pair: one 100 ohm resistor in each line,
nothing else** (BE.17). With a pin's on-resistance at most 50 ohm, the
port's 100 ohm termination sees 0.83 to 1.1 V peak, above the 585 mV a
receiver must accept (BE.4) and below the 2.2 to 2.8 V of a compliant
transmitter (BE.3): the signal is not a compliant 10BASE-T signal, in
level or in shape (square edges, no filter, no transformer on Keyer's
side). A pin carries 8 to 11 mA while sending and at most 16.5 mA if a
level were ever held across the port's winding. The port's receive pair
is behind its own transformer and has to stand a short (BE.19). 47 ohm
would give more signal and up to 35 mA held; it was kept for a second
attempt and not needed.

**The wiring** (2026-12-27, 14:47 to 15:04 and 15:34 to 15:57; the
parts of 8.12 came off first, the 3.3 V jumper before anything else):

| Line | From | Through | To |
|---|---|---|---|
| TX+ (uio0) | J4-5: right socket, top row, 3rd hole | breadboard row 12, where AD3 DIO 10 is; 100 ohm, row 12 to row 23 | the white wire with the green stripe: the cable's pin 3 |
| TX- (uio1) | J4-6: right socket, bottom row, 3rd hole | breadboard row 2, where AD3 DIO 9 is; 100 ohm, row 2 to row 10 | the green wire: the cable's pin 6 |

The cable is a patch cable wired T568B, cut about half a metre from the
plug that goes into the dock; its conductors are stranded, so the two
wires are soldered to jumpers. The orange, blue and brown pairs are
folded back and taped. Pins 3 and 6 are the pair a host's port receives
on (BE.11). AD3 DIO 5, which was on J4-5, is out and touches nothing.
The AD3's two leads are on the pin side of the resistors, so they see
logic levels, not the voltage at the port. Ground is shared between the
board and the AD3 only; the cable carries no ground.

**The run** (`tools/evening.py` `run_8_16`, `tools/bench_ethport.py`),
in this order, stopping at the first step that fails:

1. The plug out (asked, and `en10` must say `status: inactive`). The
   60 MHz bitstream loaded; MCID reads `tiles 3`; the firmware loaded
   and run with nothing staged.
2. **One link pulse recorded** on both lines at 100 MS/s: TX+ high for
   70 ns (4 clocks at 60 MHz are 66.7 ns; the samples are 10 ns apart),
   TX- low throughout. A port must accept a pulse of 0.6 to 2.0 bit
   times, 60 to 200 ns (BE.5): Keyer's is inside by 7 ns of width, so
   the firmware was left as it is. Only then is the plug pushed in.
3. **The link.** `ifconfig en10` said `media: autoselect (10baseT/UTP
   <full-duplex>)`, `status: active`. It was already so when Ahan
   pressed Enter, 3 min 26 s after the prompt, so the time it took was
   not measured. No frame had been sent: the link came up on the link
   pulses alone.
4. **Five frames**, each a block of `0F` and the 15 bytes `KEYER TO
   PORT n`, n = 1 to 5, with `tcpdump` listening on `en10` for Keyer's
   source address. The AD3 records the first on both lines, triggered
   by TX-'s first rise (TX- is high only inside a frame). The outbox
   holds `0F` five times.
5. **tcpdump's file** (`bench_results/eth_port/eth_port.pcap`): five
   frames of 60 bytes, destination ff:ff:ff:ff:ff:ff, source
   02:4b:45:59:45:52, EtherType 88B5, the payload staged and 30 zeros,
   each byte for byte the frame staged. The port hands over a frame
   only if its FCS is right, and without the FCS: `en10` counted 5
   packets in and 0 input errors over the frames.
6. **The first frame on the AD3:** 64 bytes after the SFD, FCS
   `69 52 F1 24`, which is the CRC-32 of the frame; TShark reads the
   same bytes from `bench_results/eth_port/eth60.pcap` with its FCS
   check on: FCS good. Bit time 100.0000 ns over 576 bits, every edge on
   the 10 ns grid (the recording's resolution, not a jitter figure);
   start of idle 300 ns; TX- the complement of TX+ throughout the frame.
7. The plug pulled out (`en10` inactive again), then `keyer.fs` loaded
   and MCID read: the bench is left on the 50 MHz build.

**What this shows, and what it does not.**

- It shows that a real 10/100/1000 port takes Keyer's link pulses as a
  10BASE-T partner and receives its frames with a good FCS, through two
  resistors. One port, one cable, one afternoon, five frames.
- **The Mac says full-duplex.** A port that falls back on link pulses is
  expected to choose half duplex (BE.9, verified for a TI part and as
  the general rule, not for this Realtek part). Not explained. Keyer
  only sends, so nothing in this run depends on it.
- **Not measured:** the voltage at the port (the leads are on the pin
  side); the link pulses' spacing (the buffer is 0.33 ms; the model
  gives 16.0005 ms to the first pulse; measured that evening without
  the cable, 8.17: 16.00023 ms from pulse to pulse); how long the link
  took; how far the bit rate is
  from 10 Mbit/s (the AD3's clock tolerance is not in FACTS, FACTS E1's
  100 ppm is unverified).
- **Not shown:** receive. `fw/eth_10bt_echo.s` and
  `fw/eth_10bt_arp_ping.s` take RX from a comparator on the receive
  pair, which the bench does not have; the dock's transmit pair is
  taped back. A ping from the Mac has not been answered by the board.
- By tcpdump's times frame 2 left 11.0 s after frame 1 (the AD3's
  recording is saved in between) and frames 2 to 5 are 1.25 s apart.
  The 29 packets `en10` counted out are the Mac's own.
- About 49 minutes at the bench in two parts, against the 45 asked for.
- On the model: `tools/test_bench_ethport.py` (the model's frame on both
  lines and its link pulse pass the run's checks; a TX- that is stuck
  or follows TX+, another block's frame, pulses half or three times as
  wide, two pulses, and capture files with a wrong byte, a wrong FCS, a
  frame twice or another link type are refused).

### 8.17 Run 13: the link pulses' interval, and the lines between two pulses (F-030)

**Status, 2026-12-27: run once at 19:15, not filmed: pass (8.9).** On
the 60 MHz build Keyer's link pulses come 16.00023 ms apart by the
AD3's clock, and between two pulses neither line changes. No cable and
no port: the Ethernet plug was out of the dock. One command, unattended,
56 s; it was started from the laptop with Ahan away from the bench:

```sh
bench 8.17
```

**Why.** 8.16 recorded one link pulse in a 0.33 ms buffer and left the
interval unmeasured. A transmitter sends a link pulse 16 ms, give or
take 8, after the one before (BE.7), and a port counts pulses only if
they come between 2 to 7 ms and 25 to 150 ms apart (BE.6). The dock
linking in 8.16 showed that its port accepted the interval; this run
measures it.

**The wiring** is 8.16's, untouched: AD3 DIO 10 on TX+ (uio0) and DIO 9
on TX- (uio1), both on the pin side of the resistors. **What must never
be connected** is as in 8.16, and the plug stays out of the dock for the
whole run: the command refuses to start if `en10` reports a link,
because it stops the thread and loads `keyer.fs` at its end.

**How** (`tools/evening.py` `run_8_17`, `tools/bench_ethport.py
spacing`). `fw/eth_10bt_tx.s` runs on tile 0 with nothing staged. The
AD3's buffer is 32,768 samples at 100 MS/s, 327.68 us: too short to hold
two pulses. It is triggered by one link pulse's rise on TX+, and its
position, the time of its middle after the trigger (WaveForms'
`Logic.Time.Position`), is moved. Every buffer's own time column must
place it where it was asked for.

1. **The pulses 1, 10 and 100 intervals after the trigger's**, with the
   buffer at 16, 160 and 1600 ms:

   | Pulse | Rises after the trigger's, by the AD3's clock | The model: n x 960,012 clocks at 60 MHz | Difference |
   |---|---|---|---|
   | 1 interval on | 16.000230 ms | 16.000200 ms | +30 ns (+1.87 ppm) |
   | 10 intervals on | 160.002320 ms | 160.002000 ms | +320 ns (+2.00 ppm) |
   | 100 intervals on | 1600.023160 ms | 1600.020000 ms | +3160 ns (+1.97 ppm) |

   Each is 70 ns wide on TX+ (4 clocks are 66.7 ns; 10 ns samples) with
   TX- low throughout its buffer. **Link pulse to link pulse:
   16.0002316 ms** by the AD3's clock, over 100 intervals.
2. **Between two pulses.** 54 buffers, each triggered by a link pulse
   and moved 300 us later than the one before, so that neighbours
   overlap by 27 us: together they cover -0.164 to 16.064 ms after the
   trigger without a hole. TX+ has the trigger's own pulse, the next one
   16.000230 ms later and no other change; TX- is low in every buffer.
3. `keyer.fs` loaded again and MCID read: `tiles 3`.

**What this shows, and what it does not.**

- The interval is 16.0002 ms: inside the 8 to 24 ms of a transmitter
  (BE.7) and inside what a port counts (BE.6). Between pulses both pins
  stay low, which is zero volts between the two wires.
- **The board's clocks are not counted.** The run measures the interval
  in the AD3's seconds. The 2 ppm over the model's count is the same
  share at 16 ms, 160 ms and 1.6 s, which is what two clocks that
  differ by 2 ppm give. One clock more or fewer in an interval would
  read as 1 ppm, and this run cannot tell that from a clock difference:
  960,012 is the model's figure (`tools/test_bench_ethport.py` holds
  the model to it). Neither the board's clock accuracy nor the AD3's is
  in FACTS. The check allows 100 ppm and two samples, this run's own
  allowance for two crystals, not a figure from a standard.
- **The sweep's buffers are of 54 different intervals**, not of one: a
  change that is not in every interval can be missed, and so can one
  shorter than a 10 ns sample.
- The leads are on the pin side of the resistors: logic levels, not the
  voltage at a port. Nothing was connected to a port in this run.
- Still not measured: how long a port takes to report a link (it needs
  the plug in, and so a person at the bench), and the level at the port.
- Trials of the same measurement outside the ledger, 19:05 to 19:13,
  gave +2.28, +2.01 and +1.92 ppm over 100 intervals; the first of them
  also ran the pulses for 20 s with `en10` watched, which reported no
  link: the plug was out.
- Checked again afterwards: `tools/bench_ethport.py judge-spacing` on
  the saved files (`bench_results/eth_spacing/`: the three recordings,
  and the sweep's changes and time stamps in `verdict.json`) gives the
  same result; an awk pass over the 57 raw buffers gives the same three
  pulse times, high samples on TX+ only in the first and the last
  buffer of the sweep and none on TX-.
- On the model: `tools/test_bench_ethport.py` (the model's interval is
  960,012 clocks; its pulses pass the spacing check and its idle lines
  pass the sweep; clocks 200 ppm apart, a missing, second or wide
  pulse, a TX- that moves, a 30 ms interval, a hole in the sweep, a
  sweep without its first or last buffer, a buffer saved twice and a
  buffer from another position are refused).
