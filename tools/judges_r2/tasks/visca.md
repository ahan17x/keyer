# R2-16 `visca`: a Sony VISCA camera on the ring

Write `visca.s`: Keyer is one **camera** (peripheral device) on Sony's VISCA line. Ids KR16.n name the facts.

## 1. The line
- RS-232C, **9600 bit/s**, 1 start bit (0), 8 data bits, 1 stop bit (1), no parity; idle is 1 (KR16.1). Each byte goes **least significant bit first** (KR16.2). The pins carry the UART's logic levels; a transceiver outside the chip makes and inverts the RS-232 voltages.
- The cameras form a **one-direction ring** (KR16.9): controller, camera 1, camera 2, ... and back to the controller. So a camera has one input, from the controller's side, and one output, which carries its own answers **and every packet that only passes through it**.

| Pin | Name | Direction | Meaning |
|---|---|---|---|
| 11 (ui3) | RXD | in | from the controller or the camera before this one; idle 1 from the first cycles after reset |
| 21 (uo5) | TXD | out | to the next camera and so to the controller |
| 12 (ui4), 13 (ui5) | DONE1, DONE2 | in | the camera's mechanism: it goes to 1 when the command in socket 1 (2) has been executed |

The judge looks at no other pin. All other output pins (uo2 to uo4, uo6, uo7, uio0 to uio7) are free, for instance to pass bits between the threads.

## 2. Packets
- Header (1 byte), message (1 to 14 bytes, each 00 to 7F), terminator **FF**: 3 to 16 bytes (KR16.4, KR16.5).
- Header: `8x` from the controller to camera x (1 to 7); `z0` from a camera to the controller, **z = address + 8** (90 from camera 1, F0 from camera 7); `88` broadcast (KR16.6, KR16.7).
- There is no checksum.

## 3. What the camera does
1. **Start.** TXD goes to 1 and stays there for at least 10 bit times; then the power-on message `90 38 FF` is sent (KR16.15). The address is 1 until an address set (KR16.16).
2. **Address set** `88 30 0w FF`, w = 1 to 7: take w as the address and send on `88 30 0(w+1) FF` (KR16.11). It may come more than once. The packet the source prints: `88 30 01 FF` comes in, `88 30 02 FF` goes out.
3. **IF_Clear** `88 01 00 01 FF`: empty both sockets, their commands never complete; send the packet on unchanged (KR16.13, KR16.14). No other broadcasts are sent.
4. **A packet for someone else** (any other header: `8y` with y not your address, or `z0` from another camera): send it on unchanged. Your old address is someone else's after a new address set.
5. **A packet for you** (`8x`, x your address): it is not sent on; send one answer (section 4).
6. **DONE.** There are two sockets, 1 and 2 (KR16.18, KR16.20). When DONEy rises, the command in socket y is over and the socket is free: send completion `z0 5y FF` (KR16.19).

Packets on TXD are whole: none is cut into another, lost, doubled or changed, and the passing ones keep their order. A passing packet may arrive while your own is on TXD: hold it until yours is over (the sources do not say how, KR16.35). There is no limit on the idle time between the bytes of a packet on TXD.

## 4. The answer to a packet for you (z = address + 8)
Take the first line that fits. The verdict goes to the host (section 5).

| Message | Answer | Verdict |
|---|---|---|
| wrong format: no message at all (`8x FF`); a byte 80 to FE in it; more than 14 bytes; first byte not `01`, `09` or `20` to `2F`; `01` or `09` alone | syntax error `z0 60 02 FF` | E2 |
| `2y` (cancel), a command is in socket y | command cancelled `z0 60 04 FF`; socket y is free, no completion follows | E4 |
| `2y`, nothing in socket y, or y not 1 or 2 | no socket `z0 60 05 FF` | E5 |
| `09 cc ...` (inquiry) | information `z0 50 d1 ... dn FF` from the host, no ACK, no socket; or `z0 60 41 FF` (not executable) if the host gives n = 0 | D0 |
| `01 cc ...` (command), a socket is free | ACK `z0 4y FF`; the command takes socket y, the **lowest free** one | C1 or C2 |
| `01 cc ...`, both sockets busy | command buffer full `z0 60 03 FF` | E3 |

- The answer to a bad packet comes after its FF, not before. No table of commands is needed: any `cc` and any bytes 00 to 7F are good (which commands exist is the camera model's business). Not sent by the judge: first byte `00` or `30` to `3F`, a category `cc` = 00, more bytes after `2y`.
- The codes are those of the EVI-D30/D31 list (KR16.23), KR16.21 fixes the socket. If DONEy rose before the end of a cancel for y, the completion goes out first, then `z0 60 05 FF` (KR16.29).
- Examples (Sony, address 1, KR16.36): `81 01 04 38 02 FF` gives `90 41 FF` and later `90 51 FF`; with socket 1 busy `90 42 FF`, `90 52 FF`; with both busy `90 60 03 FF`. `81 09 04 38 FF` gives `90 50 02 FF` (host: 01 02).

## 5. The host
- **Outbox of thread 0**, for every packet for you and every broadcast: its message bytes (without header and FF), then one verdict byte (80 or more). Address set to w: `30 0w`, then A0 + w. IF_Clear: `01 00 01`, then A8. Others: the table. Before an E2 at most 16 bytes, any below 80, which the judge does not compare. Nothing for passing packets, DONE or the power-on message.
- **Inbox of thread 0**, for each inquiry: n (0 to 13), then n bytes 00 to 7F. They may already wait there before the inquiry comes (up to 16 bytes, for several inquiries, the rest follows as there is room), or come only after D0 is in the outbox, all of them within 1 ms. So push D0 before you wait for n, and take nothing from the inbox except for a good inquiry.

## 6. What the judge does
- It plays the controller, the other cameras and the mechanism. It first waits for the power-on message, then sends an address set. Its rate is off by up to 2 %. Bytes and packets may follow each other without a pause or with idle time between them. It gives up, and the run fails, when a packet it waits for has not come 60 ms after the last thing that happened.
- It sends a packet for you or a broadcast only when your answers to all earlier ones have left TXD, and a command or a broadcast only when all due completions have left too.
- Passing packets (3 to 16 bytes, always of good format) may come at any time, also straight after a packet for you, **except** from the end of an inquiry until its answer has left. While answers or completions of yours are due, at most two come.
- DONEy rises only while a command is in socket y, at least 2 ms after its ACK has left, and at least 2 ms from any other DONE and from the end of any packet for you or broadcast. It may rise while a packet comes in, passes or goes out, also during an inquiry's answer. It stays 1 until its completion has left and about 0.5 ms more.
- Checked: TXD (decoded from its edges, also by sigrok's `uart`), the outbox, section 7, and that broken copies of the recording fail.

## 7. Timing, on the pins

| What | Limit | From |
|---|---|---|
| TXD goes to 1 | at most 1 ms after reset | this sheet |
| first start bit | at least 10 bit times after that, at most 20 ms after reset | this sheet |
| every edge inside a character, from the falling edge of its start bit | within 0.10 bit (10.4 us) of its place at 9600 bit/s; stop bit at least 0.90 bit | this sheet (KR16.34) |
| an answer, completion or passing packet starts | at most 16.7 ms after the later of: the end of what causes it (stop bit of the packet's FF, or DONE's rise), and the end of the packet sent before it on TXD | KR16.31, one vertical cycle; for passing packets this sheet |
| an answer starts | not before the stop bit of the packet's FF | this sheet |

A passing packet may start on TXD as soon as you know it is one, before it has all arrived.

## 8. The file, the runs
- `visca.s`; `.equ CLK_HZ, 60000000` and all timing derived from `CLK_HZ`; it must assemble with `keyerasm -D CLK_HZ=60000000`, `=50000000` and `=2400000`.
- `--check-timing` (no -D for 60 MHz, and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line, even a waived one; waived WAITS lines are allowed.
- One tile; both threads may be used, the host starts thread 0. At most 512 words (tile 0 only); at most 256 if it fits (any tile).
- A recording starts at reset, when `uo` pins are 0 and `uio` pins are inputs with pull-ups.
- Runs at 60 and 50 MHz last about 0.1 to 0.3 s. The long runs (up to about 1.3 s) are at **2.4 MHz, the wire timing unchanged**: 250 cycles a bit, 125 instructions a bit for each thread.
- The RTL run is at 2.4 MHz and about 140,000 cycles (58 ms) long: power-on message, address set, a command whose ACK meets a passing packet, DONE1, an inquiry. The whole exchange has to fit, and it does if the power-on message and every answer start within 3 ms. The host empties the outbox during the run.
