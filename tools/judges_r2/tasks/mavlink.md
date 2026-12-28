# Task R2-4: `mavlink.s`, a MAVLink component on a serial port

## 1. Role

Keyer is one MAVLink 2 component (a camera, system 1, component 100) on a
full-duplex UART to a ground station. It does three things:
- **receives** MAVLink 2 and MAVLink 1 packets, checks each, and reports it to the host;
- **answers** each COMMAND_LONG meant for it with a COMMAND_ACK, by itself;
- **sends** the messages the host hands over, each in a MAVLink 2 packet.

Reception and host messages overlap: the other side sends while Keyer is sending.

Constants the source must define with `.equ` under these names (the judge also overrides them with `-D`):

    .equ CLK_HZ, 60000000
    .equ SYSID, 1           ; own system id, 1..255
    .equ COMPID, 100        ; own component id, 1..255
    .equ CMD_OK, 2500       ; the one command this component supports, 0..65535 (KR4.27)

## 2. Pins and line

| Pin | Use |
|---|---|
| ui3 (11) | RX, from the ground station |
| uo5 (21) | TX, to the ground station |
| uio0-7, uo2-4, uo6, uo7 | not connected; free as scratch (the threads share no memory, but both can write and read these pins) |

UART at 57,600 baud, 8N1 (KR4.24): idle high, start bit 0, eight data bits least significant first, stop bit 1 (KR4.25).
The pins carry logic levels; a transceiver outside the chip makes any others.
- TX is 0 at reset. Drive it high within 0.1 ms, then leave it high for at least one character time (10 bits) before the first start bit.
- On TX every edge inside a character lies within 5% of a bit of the 57,600 baud grid counted from the falling edge of
  its start bit. A stop bit is at least 0.95 bit. Between two characters of one packet at most 1 ms of idle. (This sheet's limits.)
- RX is high from reset; its first start bit comes 1 ms or more after reset. The other side's bit rate is within 1% of
  57,600. Its characters and packets may follow each other with no idle time at all. No character has a framing error.

## 3. Packets

MAVLink 2 (KR4.1): `FD len incompat compat seq sysid compid id0 id1 id2 payload[len] ck0 ck1`.
MAVLink 1 (KR4.2): `FE len seq sysid compid id0 payload[len] ck0 ck1`.
len is 0 to 255; ids, checksum and all fields are low byte first (KR4.5); sysid and compid are the sender's.

Checksum (KR4.7, KR4.9, KR4.10): CRC-16/MCRF4XX, start 0xFFFF, reflected polynomial 0x8408, no final XOR, over every byte from
len to the end of the payload, then over one more byte that is not sent, the message's CRC_EXTRA. Bitwise: for each bit, least
significant first, `x = crc bit 0 XOR bit; crc >>= 1; if x, crc ^= 0x8408`. "123456789" gives 0x6F91.

| Message | id | CRC_EXTRA (KR4.13) |
|---|---|---|
| HEARTBEAT | 0 | 50 |
| COMMAND_LONG | 76 | 152 |
| COMMAND_ACK (sent only) | 77 | 143 |
| ENCAPSULATED_DATA | 131 | 223 |
| TUNNEL | 385 (0x000181) | 147 |

## 4. Receiving

1. Outside a packet, ignore every byte but FD and FE. Inside one, FD and FE are data.
2. MAVLink 2 with `incompat` not 0 (0x01, signed, 13 more bytes after the checksum; or any other bit): drop it, with no report and
   no answer (KR4.3, KR4.8). You may look for the next start marker at once or skip the packet: no byte after its flags is FD or FE.
   `compat` changes nothing (KR4.4).
3. Report every other packet to the host, in the outbox of either thread (all reports in the same one, nothing else in either):
   `magic len seq sysid compid id0 id1 id2 payload[len] status`. magic is FD or FE; for MAVLink 1 id1 and id2 are 0; the rest are the
   bytes as received. status is 0 when the id is one of the four received ones of section 3 and the checksum is right; else 1 (KR4.12,
   KR4.28). All 24 bits of the id count. Bytes may be pushed as they arrive. The status is out within 2 ms of the packet's last stop bit.
4. After a packet with status 1 or a dropped one, the next good packet must be received, even if it follows at once. A length damaged
   on the line is only ever smaller than the true one, and then no byte left over is FD or FE. So too when the start marker is hit.

COMMAND_LONG payload (KR4.15), 33 bytes: params 0-27, command 28-29, target_system 30, target_component 31, confirmation 32. In MAVLink 2
trailing zero bytes may be missing (KR4.6): bytes past len count as 0. The judge sends len 29 to 33, with or without the zeros (KR4.11).
It is **meant for you** if target_system is 0, or if it is SYSID and target_component is 0 or COMPID (KR4.18).

## 5. Sending

**COMMAND_ACK**: one for each COMMAND_LONG with status 0 that is meant for you, whatever its confirmation; none otherwise (KR4.19). It
goes in the version the command came in (KR4.29). `result` is 0 if command = CMD_OK, else 3 (KR4.26). `src` is the command's sender.
- MAVLink 2: id 77, len 10: `cmd0 cmd1 result 00 00 00 00 00 src_sysid src_compid` (KR4.16).
- MAVLink 1: id 77, len 3: `cmd0 cmd1 result` (KR4.17).

It starts at most 3 ms after the command's last stop bit, or after the end of the packet that TX was busy with. At most two host packets
may start between the command's end and its COMMAND_ACK. (This sheet's limits.)

**Host messages**: thread 0's inbox holds requests, one after another: `len id0 id1 id2 crc_extra payload[len]`. Send each as a MAVLink 2
packet, in order: len 0 to 255, any id but 77, any CRC_EXTRA. The host has already cut trailing zeros (KR4.6): send the payload as given.
The bytes of a request come one per 64 cycles while the inbox has room. With requests waiting, at most 3 ms between packets.

Every packet sent has sysid = SYSID, compid = COMPID, incompat = compat = 0, and seq one more than the packet before it on TX, modulo
256, COMMAND_ACKs and host messages in one count (KR4.14). The first seq is free. Nothing but whole packets goes out on TX.

## 6. The other side

A ground station. After a command that you must answer it is silent until one character time after the last stop bit of your COMMAND_ACK.
After any other packet it goes on, often with no idle time. When it damaged a command, or sent it with a flag you must refuse, it sees no
COMMAND_ACK: after 20 ms it repeats the command with confirmation 1 (KR4.19), and now you must answer; or it goes on with another packet.

## 7. Examples (hex)
- HEARTBEAT, MAVLink 2 (KR4.20): `fd 09 00 00 ef 01 02 00 00 00 05 00 00 00 02 03 59 03 03 2e 73`. Report: `fd 09 ef 01 02 00 00 00 05 00 00 00 02 03 59 03 03 00`.
- HEARTBEAT, MAVLink 1 (KR4.20): `fe 09 ef 01 02 00 05 00 00 00 02 03 59 03 03 1f 50`. Report: `fe 09 ef 01 02 00 00 00 05 00 00 00 02 03 59 03 03 00`.
- COMMAND_LONG 511 to everyone, len 30 (KR4.21): `fd 1e 00 00 00 00 32 4c 00 00 00 00 e6 42 00 40 9c 45`, 20 times `00`, `ff 01 bc c3`.
  Answer with seq 0 (computed here): `fd 0a 00 00 00 01 64 4d 00 00 ff 01 03 00 00 00 00 00 00 32 c9 e3`.
- MAVLink 1 answer, command 511, seq 1 (computed here): `fe 03 01 01 64 4d ff 01 03 a7 65`.

## 8. Rules and what the judge does
- One file, `mavlink.s`, all timing derived from `CLK_HZ`. It assembles with `keyerasm -D CLK_HZ=60000000`, `=50000000` and `=10000000`.
  `--check-timing` (no -D, and at 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line, not even a waived one; waived WAITS lines are allowed.
- One tile, both threads allowed; the host starts thread 0 only. At most 256 words if it fits, up to 512 allowed (tile 0 only).
- The judge records TX and both outboxes from reset. It decodes TX itself and compares content, order, seq and checksums, and measures every
  limit above. The host empties the outboxes at once. Runs are at 60 and 50 MHz, and the long ones (lengths, other ids, over 256 packets, damaged
  packets) at 10 MHz, always at 57,600 baud on the wire. A run ends 4 ms after all expected bytes have come, and nothing more may come
  in that time; it gives up after the time on the wire plus 6 ms for each packet you send. Runs last 0.03 to 0.6 s. The RTL run is
  at 10 MHz: one command and one 11-byte host message, 158,000 cycles.
