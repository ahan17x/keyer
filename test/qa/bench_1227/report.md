# Bench record check, runs of 2026-12-26 and 2026-12-27 (BENCH 8.4, 8.12 to 8.17)

Sources: fw 965e43a; qa 44c200d (master 620cba2 merged); origin/fwmerge2 6f207f8. CB = captures/bench_1225, BR = bench_results.
Own scripts here: lib.py, i2c.py, fast.py, usb.py, eth.py, pcap.py, spacing.py, rx.py, rx2.py, slip.py. No project judge tool was used.
(rx.py prints "OUTSIDE ... ?" for every row and MISO as 00: both are faults of that script, fixed in rx2.py. Use rx2.py for dates and MISO.)

## Claims checked (grouped; a group is one number or statement)

8.4 (16: 13 right, 3 wrong). Right: 16:44 fail; 18:13 pass; build; not filmed; failed recording has 1 write, 14 bytes, 127 SCL pulses, STOP; one 22.207 ms gap after pulse 117; 106 writes; 106 transfers in each recording; bytes equal; no NACK; the framebuffer rebuilt from the bytes reads REPLAYED BY KEYER; no underrun (log); display as recorded (log, y). Wrong: BENCH:1234, bench_1225:93, the 89 writes of BENCH:1251/1260.
8.12 (17: 17 right). Both runs, builds, listing, address 10, outbox 02/00, 11 buffers decoded: IN addr 10 ep 1 CRC5 0D, DATA 02 00.. CRC16 2D3E, ACK. Keyer's answer 3.84 to 4.68 bits, ACK 7.92 to 7.98 in the ten, 4.26 and 7.98 in the pass. All under 16.
8.13 (17: 15 right, 2 wrong). sha256, commit, 77.39 MHz (build/60/pnr.log), 64 bytes, FCS B1 85 74 1B recomputed, 576 bits, LSQ 100.01246 ns, max deviation 10.66 ns, idle 310 ns. Wrong: core clock 59.9925 MHz; BENCH:940.
8.14 (13: 12 right, 1 not supported by the log: the build). 116 periods all 2640 ns, 378.79 kHz, min high 920, min low 1720, 13 bytes ACKed. Trials: 99 / 116 / 116 periods, median 2640.
8.15 (18: 18 right). 19 of 21 and 21 of 21; outbox = model on all 42 rows; rtc8564 second address NACK then ACK; ds2408 last low 12 us then 32 us; four SPI rows MOSI 9F 01 / 03 A5 5A / 12 34, MISO 81 5A / 00 FF C3 / 7E 99, 100 kHz, both sweeps; all 42 recordings inside their row's window; pattern scripts differ in Idle on the uio rows; of all 21 rows only the samples of rtc8564 differ.
8.16 (22: 21 right, 1 wrong). tcpdump file: 5 frames, 60 bytes, as staged, gaps 11.003, 1.254, 1.248, 1.248 s; AD3 frame 1: 64 bytes, FCS 69 52 F1 24, 100.0000 ns, TX- equal to TX+ in 0 samples; pulse 70 ns; idle 300 ns; 3 min 26 s. Wrong: "one computer's" port.
8.17 (16: 15 right, 1 inconsistent). 16.000230, 160.002320, 1600.023160 ms; 1.87, 2.00, 1.97 ppm; 54 raw buffers, 54 stamps, 27.67 us overlap, no hole, pulses only in the first and last, TX- never high.

src/ tree 11695fed is the same at rtl-freeze, 24b0e02, 328f8e0 and 271035c.

## Findings: listed in the final message to the QA session

## 8.13's clock figure
Middle edges sit on the 10 ns grid with offsets 0 (166 of 576) and +1 sample (410). One sample over 57.5 us is 174 ppm, so 125 ppm is inside what the sampling can produce. 8.17, the same bitstream over 1.6 s, gives 2 ppm; 8.16 gives 0 ppm by the 8.13 method. That the 125 ppm is a sampling artefact is an inference.

## 8.14's build
Last load before 01:18 in a kept log: keyer_usb.fs at 00:57:39. run_8_14/run_8_15 call board(), which reads MCID (3 tiles on either build) and does not load. No kept log loads keyer.fs before 02:13:04. rx/measure/rise (01:32:13) shows uio4 rising 1.6 us after release, i.e. with a pull-up the USB build does not have, so keyer.fs was very likely loaded by then. In 8.14's buffer DIO 9 is high throughout, which fits keyer.fs but does not prove it. src/ is the same in both builds.
