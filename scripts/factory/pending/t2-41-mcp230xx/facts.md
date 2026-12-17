# T2-41 `mcp230xx`: sources and facts

All sources fetched 2026-12-17 with plain curl (no header changes), into
`fetch/`. Quotes are from `pdftotext -layout` of those copies (`fetch/txt/`).

## Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SKT41.1 | Microchip MCP23017/MCP23S17 data sheet, DS20001952C (2005-2016) | <https://ww1.microchip.com/downloads/en/devicedoc/20001952c.pdf> | `14159c6f…` | fetched 2026-12-17 |
| SKT41.2 | Microchip MCP23008/MCP23S08 data sheet, DS21919E (2007) | <https://ww1.microchip.com/downloads/en/DeviceDoc/21919e.pdf> | `573ae399…` | fetched 2026-12-17 |
| SKT41.3 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021 (the repo's FACTS S8, same sha256) | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f…` | fetched 2026-12-17 |

Full hashes: SKT41.1 `14159c6f5655e943e93ed1e34947e46844f114ec893f305a889898828e4055cb`,
SKT41.2 `573ae3991f57d1291ecddab81fcb249ba8f42e538d5a693d9958417525fea5ad`,
SKT41.3 `dc91f00f65584e06ef36e26c93bf9d91a95fb3c8a1830a9223e53caf678b36af`.

## Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT41.1 | START is SDA falling while SCL is high; STOP is SDA rising while SCL is high | TASK Bus; judge `timing_problems`, `ExpanderBus` | SKT41.3 3.1.4 | "A HIGH to LOW transition on the SDA line while SCL is HIGH defines a START" | verified |
| KT41.2 | SDA is stable while SCL is high and changes only while SCL is low | TASK Timing 4; judge `timing_problems` | SKT41.3 3.1.3 | "can only change when the clock signal on the SCL line is LOW" | verified |
| KT41.3 | A byte is 8 bits, most significant bit first, each followed by an acknowledge bit | TASK Bus; judge `ExpanderBus`, `ModelRig` | SKT41.3 3.1.5 | "Each byte must be followed by an Acknowledge bit ... Most Significant Bit (MSB) first" | verified |
| KT41.4 | ACK: the transmitter releases SDA in the 9th pulse and the receiver pulls it low; SDA high is NACK, after which the controller sends STOP or repeated START | TASK Transfers; judge `ExpanderBus` | SKT41.3 3.1.6 | "The controller can then generate either a STOP condition to abort the transfer" | verified |
| KT41.5 | A controller-receiver signals the end of a read with NACK on the last byte | TASK Transfers; judge `expect` (acks), `ExpanderBus.log` | SKT41.3 3.1.6 item 5 | "A controller-receiver must signal the end of the transfer to the target transmitter." | verified |
| KT41.6 | MCP23017 (and MCP23008) control byte: 0 1 0 0 A2 A1 A0 R/W; R/W = 0 write, 1 read | TASK Transfers; judge `CONTROL`, `ExpanderBus` | SKT41.1 3.3.1 fig. 3-4; SKT41.2 fig. 1-2 | "S 0 1 0 0 A2 A1 A0 R/W ACK" | verified |
| KT41.7 | MCP23017 register addresses with IOCON.BANK = 0: 00h IODIRA ... 15h OLATB, A/B pairs, IOCON at 0Ah and 0Bh | TASK Host; judge `REG_NAMES`, `messages` | SKT41.1 table 3-1, table 3-5 | "The mapping for all registers is from 00h -15h." | verified |
| KT41.8 | Write: S, control (W), register address, data bytes, P. Read: S, control (W), register address, Sr, control (R), data out, P | TASK Transfers; judge `ModelRig`, `expect` | SKT41.1 3.2.2.1, 3.2.2.2, figs. 3-1, 3-2 | "Sequential S OP W SR OP R DOUT .... DOUT P" | verified |
| KT41.9 | Sequential mode (IOCON.SEQOP = 0, the default) increments the address pointer after each byte; it rolls over to 00h after the last register | judge `ExpanderBus` (`ptr`), `messages` (stays within 00h-15h) | SKT41.1 3.2.1, 3.2.2.1 | "automatically rolls over to address 00h after accessing the last register" | verified |
| KT41.10 | Standard-mode SCL clock frequency 0 to 100 kHz | TASK Rate, Timing 2; judge `T_PERIOD` | SKT41.3 table 11 | "fSCL SCL clock frequency 0 100" | verified |
| KT41.11 | Standard-mode tLOW at least 4.7 us, tHIGH at least 4.0 us | TASK Timing 2; judge `T_LOW`, `T_HIGH` | SKT41.3 table 11; SKT41.1 table 1-3 params 100, 101 | "tLOW LOW period of the SCL clock 4.7" | verified |
| KT41.12 | tHD;STA at least 4.0 us (after it the first clock pulse is generated) | TASK Timing 3; judge `T_HD_STA` | SKT41.3 table 11; SKT41.1 param 91 | "After this period, the first clock pulse is generated." | verified |
| KT41.13 | tSU;STA (repeated START) at least 4.7 us | TASK Timing 3; judge `T_SU_STA` | SKT41.3 table 11; SKT41.1 param 90 | "tSU;STA set-up time for a repeated START condition 4.7" | verified |
| KT41.14 | tSU;STO at least 4.0 us; tBUF (STOP to START) at least 4.7 us | TASK Timing 3; judge `T_SU_STO`, `T_BUF` | SKT41.3 table 11; SKT41.1 params 92, 110 | "tBUF bus free time between a STOP and START condition 4.7" | verified |
| KT41.15 | tSU;DAT at least 250 ns; tVD;DAT (SCL low to data valid) at most 3.45 us | TASK Timing 4; judge `T_SU_DAT`, `T_VD_DAT` | SKT41.3 table 11 | "tVD;DAT data valid time - 3.45" | verified |
| KT41.16 | MCP23017 output valid from clock (TAA) at most 3.45 us at 100 kHz | TASK Bus (the expander's timing); judge `T_AA`, `ExpanderBus.delay` | SKT41.1 table 1-3 param 109 | "Output Valid From Clock: TAA 100 kHz mode — — 3.45 µs" | verified |
| KT41.17 | Bus outputs are open drain (wired-AND); with a single controller and no clock stretching, SCL may be push-pull | TASK Bus; judge `ExpanderBus` conflict check | SKT41.3 3.1.1 | "the controller's SCL output can be a push-pull driver design" | verified |
| KT41.18 | IODIRA/B reset to FFh, every other register to 00h | judge `Expander` | SKT41.1 table 3-5 | "IODIRA 00 IO7 ... IO0 1111 1111" | verified |
| KT41.19 | GPIO reads the port; a GPIO write modifies OLAT; IPOL inverts input pins; INTF and INTCAP are read-only | judge `Expander` | SKT41.1 3.5.2, 3.5.8 to 3.5.10 | "Writing to this register modifies the Output Latch (OLAT) register." | verified |
| KT41.20 | IOCON bit 7 BANK, bit 5 SEQOP (1 = pointer does not increment), bit 0 unimplemented, reads 0 | judge `messages` (IOCON bytes masked 5Eh), `Expander` | SKT41.1 register 3-6 | "SEQOP: Sequential Operation mode bit" | verified |
| KT41.21 | The MCP23017 I2C interface runs at 100 kHz, 400 kHz and 1.7 MHz | report (rate choice) | SKT41.1 page 1 | "High-Speed I2C Interface (MCP23017): ... 100 kHz" | verified |

No fact is `unverified`.

## The pinned decoder (repository code, not an external fact)

Read from `~/.cache/keyer-sigrok/71f4514/mcp230xx/pd.py` and `i2c/pd.py`;
used in TASK.md and the judge, re-checked by the self-checks:

- `mcp230xx` option `type` = MCP23008 or MCP23017 (default MCP23017). It
  shows a write as "Write <REG>: <hh>" per data byte (first byte after the
  control byte = register address), and a read only in the form
  S, control (W), one register byte, Sr, control (R), data, P, as
  "Read <REG>: <hh>". It increments the register for every byte (it
  assumes SEQOP = 0) and tracks IOCON.BANK from IOCON writes and reads.
- It warns "Address %02X not MCP230XX compatible" outside 0x20-0x27 and
  "Error: Register %d not accessible" past the map; ACK/NACK are ignored.
- A transfer that ends after the control byte (the NACK case) leaves it in
  its data state; the next transfer's START and control byte are then
  skipped, but its register and data bytes still decode (the self-check
  model covers this).
- Its BANK = 1 table puts IODIRB at 0x0B, where the datasheet (table 3-1)
  has 10h. The judge never sets BANK = 1.
