# Round 2: forty protocols nobody had written when the chip was frozen

Pre-registered on 2026-12-28 by a Claude Code session on branch `round2`,
on Ahan's instruction, before the beacon round below existed. Sections 1 to 4
do not change after the commit that adds this file, except by a dated note.
Sections 5 to 8 are filled in afterwards. `tools/round2.py` reads this page
and applies the rule; `tools/test_round2.py` checks it.

**The chip** is `keyer-s5` as frozen on 2026-12-23 (`rtl-freeze`, commit
ff7279b). Nothing in `src/`, the instruction set or `docs/SEMANTICS.md`
changes in this round.

**State when this was pushed:** no task sheet, judge or firmware existed for
any protocol of the pool. What existed was one primary source for each,
fetched to show that there is one.

## 1. How the pool was made

A list of 128 candidates was written first, from memory, over these fields:
vehicle and aircraft buses, industrial and building automation, metering,
encoders, radio control and robotics, model railways, time codes, radio data
formats, telecom and local networks, home computers and their peripherals,
disk and tape recording, audio and video links, PC chipset buses, smart cards
and RFID, single-wire chips, programming and debug ports, and vending and
video equipment. Then a primary source was fetched for each: a standard, the
owner's specification, a manufacturer's data sheet or manual, or a patent.
The list is this session's own, so its choice of fields is a judgement; the
order of work is not.

A candidate is in the pool unless one of these rules took it out:

- **E1.** No primary source that says how it appears on the wire could be
  fetched with a plain request.
- **E2.** It is a variant of a protocol of `docs/catalogue.md`, or of one
  already in `fw/`: the same kind of coding and frame with other parameters or
  content. Every device that is only a register map over I2C, SPI, 1-Wire or a
  UART was left out of the candidates for the same reason.
- **E3.** It has no frame, line code or check of its own: plain UART bytes or
  a plain clocked shift. These would raise the pass count and show little.
- **E4.** Another candidate contains it.

**Being hard or impossible for Keyer took nothing out.** The pool holds
protocols that this session expects the chip cannot do (section 4). It also
holds protocols carried on UART characters, which have packets, checks and
answers of their own. "On the wire" includes the logic signal at a transceiver
or modulator, as it did in the catalogue: levels, currents and carriers are
made outside the chip.

Taken out, 18 of 128:

| Candidate | Rule | Why |
|---|---|---|
| `debugwire` (Atmel debugWIRE) | E1 | Microchip's documents give no frame, bit timing or rate |
| `rcmm` (Philips RC-MM IR) | E1 | the NXP data book gives the carrier and pulse width only; NXP's application note could not be fetched |
| `nrc17` (Nokia NRC17 IR) | E1 | only hobby pages found |
| `interbus` (INTERBUS remote bus) | E1 | none of the three fetched files gives the bit layout of the remote-bus telegram |
| `wwvb` (WWVB time code) | E2 | one pulse-width symbol a second, as `dcf77` |
| `recs80` (Philips RECS80 IR) | E2 | a consumer infrared key code on a 38 kHz carrier, as `ir_nec`, `ir_rc5`, `ir_rc6`, `ir_sirc` |
| `tm1637` (Titan Micro TM1637 two-wire) | E2 | I2C's start, stop and acknowledge without the address |
| `spektrum` (Spektrum remote receiver (DSMX satellite)) | E2 | a fixed UART packet with no check, as `sbus_futaba` |
| `slip` (SLIP) | E3 | two escape characters on a plain UART |
| `s88` (S88 feedback bus) | E3 | a shift register chain |
| `hx711` (HX711 serial) | E3 | a shift register |
| `ds1302` (Dallas DS1302 three-wire) | E3 | a shift register |
| `pdm_mic` (PDM microphone stream) | E3 | a bare bit stream on a clock |
| `hub75` (HUB75 LED matrix panel) | E3 | shift registers with row lines |
| `rc_ppm` (RC composite PPM (CPPM)) | E3 | pulse widths that stand for analogue values |
| `dshot` (DShot ESC protocol) | E4 | its frame is part of `bidir_dshot` |
| `ax25` (AX.25 / HDLC frames in NRZI) | E4 | the frame of `hdlc_sync` with other address fields |
| `iec101` (IEC 60870-5-101 FT1.2) | E4 | the FT1.2 frame, as `mbus` |

## 2. The pool: 110 protocols, numbered in alphabetical order of id

The wording quoted from each source is in `docs/FACTS_PROTOCOLS.md`, "Round 2:
the pool's sources". A source may be joined by others once its protocol is
drawn.

| No. | Id | Protocol | Primary source | Rate it gives |
|---|---|---|---|---|
| 1 | `ac97` | AC'97 AC-link | [Audio Codec '97 Component Specification, Revision 2.3 Rev 1.0, April 2002](https://web.archive.org/web/2010id_/http://download.intel.com/support/motherboards/desktop/sb/ac97_r23.pdf), Intel; sha256 `c9cdf852eaf6e6e7` | 12.288 Mbit/s (BIT_CLK), 48 kHz frame |
| 2 | `adat` | ADAT optical | [US 5,297,181 Method and apparatus for providing a digital audio interface protocol, filed 1992-01-17, issued 1994-03-22](https://patents.google.com/patent/US5297181A/en), Alesis (patent; text at Google Patents); sha256 `bde20eebf59a4eb4` | 8.192 Mbit/s at 32 kHz (computed); 12.288 Mbit/s at 48 kHz |
| 3 | `adb` | Apple Desktop Bus | [AN591 Apple Desktop Bus (ADB), rev B](https://ww1.microchip.com/downloads/en/AppNotes/00591b.pdf), Microchip Technology; sha256 `bcf7d8e96ce86f9c` | about 10 kbit/s (100 us bit cell) |
| 4 | `ais` | AIS burst (NRZI, HDLC frame) | [Recommendation ITU-R M.1371-5, February 2014](https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-M.1371-5-201402-S!!PDF-E.pdf), ITU-R; sha256 `51227da7b51e94d3` | 9600 bit/s |
| 5 | `arcnet` | ARCNET | [COM20020I Rev D 5 Mbps ARCNET (ANSI 878.1) Controller, datasheet, Rev. 12-05-06](https://ww1.microchip.com/downloads/en/DeviceDoc/20020.pdf), SMSC (now Microchip); sha256 `ad66f4dee27e55c0` | 156.25 kbit/s lowest; 2.5 Mbit/s with the 200 ns dipulse, 5 Mbit/s max |
| 6 | `arinc429` | ARINC 429 | [ARINC 429 Tutorial, July 2019](https://www.aim-online.com/wp-content/uploads/2019/07/aim-tutorial-oview429-190712-u.pdf), AIM GmbH; sha256 `34adead31abdf50d` | 12.5 kbit/s low, 100 kbit/s high |
| 7 | `asi` | AS-Interface | [ASI4U / ASI4U-E / ASI4U-F Datasheet, January 26, 2016](https://www.renesas.com/en/document/dst/asi4u-datasheet), IDT / Renesas; sha256 `3b6b8e43a6bcd28f` | 6 us bit period (about 167 kbit/s) |
| 8 | `at21cs` | Microchip/Atmel AT21CS single-wire | [AT21CS01 Single-Wire, I/O Powered Serial EEPROM, Atmel-8903A, August 2015](https://ww1.microchip.com/downloads/en/DeviceDoc/Atmel-8903-SEEPROM-AT21CS01-Datasheet.pdf), Atmel (Microchip); sha256 `68e66db0fbd951f4` | 15.4 kbit/s max standard speed (10 kbit/s at the 100 us longest bit); 125 kbit/s max high speed |
| 9 | `ata_pio` | ATA PIO | [T13/1321D rev 3, ATA/ATAPI-5 working draft, 29 February 2000](https://web.archive.org/web/2010id_/http://www.t13.org/Documents/UploadedDocuments/project/d1321r3-ATA-ATAPI-5.pdf), INCITS T13; sha256 `a447075473758480` | mode 0: 600 ns cycle (3.3 Mbyte/s); mode 4: 120 ns (16.7 Mbyte/s) |
| 10 | `atari_sio` | Atari SIO | [Atari Home Computer Technical Reference Notes CO16555, 1982 (Operating System User's Manual sec 9; scan)](https://ftp.mirrorservice.org/sites/www.bitsavers.org/pdf/atari/400_800/CO16555_Atari_Home_Computer_Technical_Reference_Notes_1982.pdf), Atari; sha256 `aa6fa84297d59cb6` | 19200 baud |
| 11 | `avsbus` | AVSBus | [PMBus Specification Part III - AVSBus, Revision 1.4.1, 18 April 2022](https://pmbusprod.wpenginepowered.com/wp-content/uploads/2023/07/PMBus-Specification-Rev-1-4-1-Part-III-20220418.pdf), System Management Interface Forum; sha256 `1d29f083fdea0949` | 100 kHz lowest (10 us period), 50 MHz max (20 ns period) |
| 12 | `bacnet_mstp` | BACnet MS/TP | [ANSI/ASHRAE Addenda an, at, au, av, aw, ax, az to Standard 135-2012](https://bacnet.org/wp-content/uploads/sites/4/2022/08/Add-135-2012-an-at-au-av-aw-ax-az-Final.pdf), ASHRAE; sha256 `ba0c8c91210a82cf` | not in the addendum; 115.2 kbit/s in RFC 8163 (bacnet_mstp_rfc8163.txt) |
| 13 | `bdm` | Freescale/NXP single-wire BDM | [MC9S08QG8 and MC9S08QG4 Data Sheet, Rev. 5](https://www.nxp.com/docs/en/data-sheet/MC9S08QG8.pdf), Freescale (NXP); sha256 `8263fce7a5d59f36` | BDC clock/16; not stated as a number in this section |
| 14 | `bidir_dshot` | Bidirectional DShot (command and GCR telemetry reply) | [DSHOT (Betaflight development docs, API), fetched 2026-12-28](https://betaflight.com/docs/development/API/Dshot), Betaflight; sha256 `d45538e737caf1b7` | reply at 5/4 of the DShot rate (750 kbit/s for DShot600, calculated) |
| 15 | `biss_c` | BiSS-C encoder | [BiSS C Protocol Description, Rev D2, 2023](https://biss-interface.com/wp-content/uploads/2024/07/BiSS_C_protocol_D2en.pdf), BiSS Association / iC-Haus; sha256 `1878f1a69102a948` | 80 kHz to 10 MHz clock; 250 kHz to 1 MHz required |
| 16 | `bsap` | Bristol BSAP | [BSAP Communications Application Programmer's Reference D301401X012, January 2021](https://www.emerson.com/documents/automation/bsap-communications-application-programmer-s-reference-en-132716.pdf), Emerson / Bristol; sha256 `708944b47cc5cb2e` | not given in this document |
| 17 | `c2` | Silicon Labs C2 | [AN127 Flash Programming via the C2 Interface, Rev. 1.4](https://web.archive.org/web/2020id_/https://www.silabs.com/documents/public/application-notes/an127.pdf), Silicon Labs; sha256 `76463bc0bad0421a` | no lowest clock, but C2CK low 20 ns to 5 us per bit |
| 18 | `cbm_iec` | Commodore IEC serial bus | [Commodore 64 Programmer's Reference Guide, 1982 (scan)](https://csclub.uwaterloo.ca/~pbarfuss/C64_Programmers_Reference_Guide.pdf), Commodore Business Machines; sha256 `2443142849c62022` | not stated as a rate; bit set-up typ 70 us, data valid min 20 us |
| 19 | `ccid_mdb` | MDB/ICP vending machine bus | [Multi-Drop Bus / Internal Communication Protocol (MDB/ICP), Version 4.3, July 2019](https://namanow.org/wp-content/uploads/Multi-Drop-Bus-and-Internal-Communication-Protocol.pdf), NAMA; sha256 `70a99267770eb9bf` | 9600 baud, 9 data bits |
| 20 | `ccsds_cltu` | CCSDS telecommand CLTU | [CCSDS 231.0-B-4 TC Synchronization and Channel Coding, July 2021 (e1)](https://ccsds.org/Pubs/231x0b4e1.pdf), CCSDS; sha256 `53088cc7c76f780a` | not given |
| 21 | `cctalk` | ccTalk coin mechanism | [ccTalk Serial Communication Protocol, Generic Specification, Issue 4.7](https://web.archive.org/web/20171016101730id_/http://www.cranepi.com/en/files/download/1249), Crane Payment Solutions (Money Controls); sha256 `037d5a995170e6c6` | 9600 baud |
| 22 | `centronics` | Centronics parallel printer | [FX Series Printer User's Manual, App. K The Parallel Interface](https://files.support.epson.com/pdf/fx80__/fx80__u1.pdf), Epson; sha256 `32d9469d3cb85400` | no fixed rate; paced by BUSY/ACKNLG (ACKNLG about 12 us) |
| 23 | `cospas406` | Cospas-Sarsat 406 MHz beacon message (biphase L) | [C/S T.001 Specification for Cospas-Sarsat 406 MHz Distress Beacons, Issue 4 Rev. 7, March 2021](https://sar.mot.go.th/document/THMCC/T001-MAR-26-2021%20SPECIFICATION%20FOR%20COSPAS-SARSAT%20406%20MHz%20DISTRESS%20BEACONS.pdf), Cospas-Sarsat (copy hosted by the Thai MCC); sha256 `ebcd5ef7f9980774` | 400 bps |
| 24 | `crsf` | TBS Crossfire serial protocol | [TBS CRSF specification (crsf.md, main branch), fetched 2026-12-28](https://raw.githubusercontent.com/tbs-fpv/tbs-crsf-spec/main/crsf.md), Team BlackSheep; sha256 `58293cefb5584257` | 115.2 kbaud, 400 kbaud, 416666 baud usual |
| 25 | `csdb` | Commercial Standard Digital Bus | [DOT/FAA/CT-91/19 Avionic Data Bus Integration Technology, December 1991](https://rosap.ntl.bts.gov/view/dot/93263/dot_93263_DS1.pdf), FAA Technical Center; sha256 `fa33ac53c1ae95ac` | 12.5 kbit/s low, 50 kbit/s high |
| 26 | `dcc` | NMRA DCC | [S-9.1 Electrical Standards for Digital Command Control, Draft, Apr 30, 2025](https://web.archive.org/web/2023id_/https://www.nmra.org/sites/default/files/standards/sandrp/DCC/S/s-9.1_electrical_standards_for_digital_command_control.pdf), NMRA; sha256 `dabd1d68a59830f2` | "1" half bit 58 us, "0" half bit 100 us (about 5 to 8.6 kbit/s) |
| 27 | `df1` | Allen-Bradley DF1 full duplex | [1770-6.5.16 DF1 Protocol and Command Set Reference Manual, October 1996](https://web.archive.org/web/2016id_/http://literature.rockwellautomation.com/idc/groups/literature/documents/rm/1770-rm516_-en-p.pdf), Allen-Bradley / Rockwell Automation; sha256 `b5029ecb37770043` | set by module; 9600 and 19200 bps listed |
| 28 | `directnet` | Koyo DirectNET | [DirectNET manual DA-DNET-M, 1st Edition Rev. A, June 1998](https://cdn.automationdirect.com/static/manuals/dadnet/dadnet.pdf), AutomationDirect; sha256 `e760a98bedecfbe9` | 300 bps to 38.4 kbps; 19.2 kbaud on built-in ports |
| 29 | `dnp3` | DNP3 data link frame over serial | [A DNP3 Protocol Primer, Revision A, 20 March 2005](https://www.dnp.org/Portals/0/AboutUs/DNP3%20Primer%20Rev%20A.pdf), DNP Users Group; sha256 `5fddd9bc283082be` | not given |
| 30 | `dsmr_p1` | DSMR P1 smart meter telegram | [P1 Companion Standard, Dutch Smart Meter Requirements v5.0.2, 26-02-2016](https://web.archive.org/web/2020id_/https://www.netbeheernederland.nl/_upload/Files/Slimme_meter_15_a727fce1f1.pdf), Netbeheer Nederland; sha256 `864d4c6b31a18cfb` | 115200 baud |
| 31 | `dvi_tmds` | DVI TMDS | [Digital Visual Interface DVI, Revision 1.0, 02 April 1999](https://web.archive.org/web/2010id_/http://www.ddwg.org/lib/dvi_10.pdf), Digital Display Working Group; sha256 `bd557c91ebebfe69` | 250 Mbit/s per channel at the 25 MHz lowest clock; 1.65 Gbit/s at 165 MHz |
| 32 | `dynamixel2` | Robotis Dynamixel Protocol 2.0 | [DYNAMIXEL Protocol 2.0 (e-Manual), fetched 2026-12-28](https://emanual.robotis.com/docs/en/dxl/protocol2/), ROBOTIS; sha256 `e0b32dde396a855b` | not given on this page |
| 33 | `e1_hdb3` | E1 HDB3 framing | [ITU-T Recommendation G.703, 04/2016](https://www.itu.int/rec/dologin_pub.asp?lang=e&id=T-REC-G.703-201604-I!!PDF-E&type=items), ITU-T; sha256 `326a87dd3f089ab7` | 2048 kbit/s |
| 34 | `easyscale` | TI EasyScale | [TPS61165 High-Brightness White LED Driver, SLVS790E, November 2007, revised April 2019](https://www.ti.com/lit/ds/symlink/tps61165.pdf), Texas Instruments; sha256 `6352aa1669528440` | 1.7 kbit/s lowest, 160 kbit/s max |
| 35 | `ebus` | eBUS (heating, 2400 baud with SYN arbitration) | [eBUS Specification Physical Layer OSI 1, Data-Link Layer OSI 2, V1.3.1, 03/2007](https://web.archive.org/web/2020id_/https://www.mikrocontroller.net/attachment/52240/Spec_Prot_12_V1_3_1_E.pdf), eBUS Interest Group; sha256 `c7dbee29aec443bc` | 2400 baud |
| 36 | `endat22` | EnDat 2.2 | [Technical Information EnDat 2.2 Bidirectional Interface for Position Encoders, 383942-29, 05/2021](https://www.heidenhain.de/fileadmin/pdf/en/01_Products/Technische_Dokumentation/TI_EnDat_2-2_ID383942_en.pdf), HEIDENHAIN; sha256 `34bbf22cd1d2cc7b` | 100 kHz to 2 MHz; up to 16 MHz with delay compensation |
| 37 | `espi` | Intel eSPI | [Enhanced Serial Peripheral Interface (eSPI) Interface Base Specification, Revision 1.0, January 2016 (327432-004)](https://www.intel.com/content/dam/support/us/en/documents/software/chipset-software/327432-004_espi_base_specification_rev1.0.pdf), Intel; sha256 `8a31d5d4fe6be162` | 20 MHz after reset, up to 66 MHz; 1, 2 or 4 bits wide |
| 38 | `fm_floppy` | FM floppy sector (IBM 3740) | [ECMA-54 Data Interchange on 200 mm Flexible Disk Cartridges Using Two-Frequency Recording at 13262 ftprad on One Side, 2nd ed., January 1982 (scan)](https://ecma-international.org/wp-content/uploads/ECMA-54_2nd_edition_january_1982.pdf), ECMA; sha256 `cf6e9f9915724dac` | not stated; computed 250 kbit/s (151 urad bit cell at 360 rpm) |
| 39 | `gen2` | EPC Gen2 reader PIE commands | [EPC Radio-Frequency Identity Protocols Generation-2 UHF RFID, Version 2.0.1, April 2015](https://web.archive.org/web/2016id_/http://www.gs1.org/sites/default/files/docs/epc/Gen2_Protocol_Standard.pdf), GS1 / EPCglobal; sha256 `28c1bd3e5904379a` | 26.7 to 128 kbit/s reader to tag |
| 40 | `gpib` | IEEE 488 (GPIB) | [TMS9914A General Purpose Interface Bus (GPIB) Controller Data Manual, December 1982 (scan)](https://ftp.mirrorservice.org/sites/www.bitsavers.org/components/ti/TMS9900/TMS9914A_General_Purpose_Interface_Bus_Controller_Data_Manual_Dec82.pdf), Texas Instruments; sha256 `e920bcf213cbac60` | no fixed rate; paced by the slowest listener |
| 41 | `hart` | HART data link frame (UART side of the modem) | [SLAAEH0 A Basic Guide to the HART Protocol, November 2023](https://www.ti.com/lit/pdf/slaaeh0), Texas Instruments; sha256 `cef8081daefbad5f` | 1200 bps |
| 42 | `hcs301` | KeeLoq HCS301 code hopping transmission | [HCS301 KeeLoq Code Hopping Encoder, DS21143B, 2001](https://ww1.microchip.com/downloads/en/DeviceDoc/21143B.pdf), Microchip Technology; sha256 `77b5bab033efe853` | 505 bit/s lowest, 833 bit/s typical, 3333 bit/s typical fastest setting |
| 43 | `hd44780` | HD44780 4-bit LCD bus | [HD44780U (LCD-II) Dot Matrix Liquid Crystal Display Controller/Driver, ADE-207-272(Z), '99.9, Rev. 0.0](https://www.sparkfun.com/datasheets/LCD/HD44780.pdf), Hitachi; sha256 `4324d67ec14fc8e7` | no minimum; enable cycle 1000 ns min (500 ns at 5 V), 40 us typical per instruction |
| 44 | `hda_link` | Intel High Definition Audio link | [High Definition Audio Specification, Revision 1.0a, June 17, 2010](https://www.intel.com/content/dam/www/public/us/en/documents/product-specifications/high-definition-audio-specification.pdf), Intel; sha256 `5974a446d914273a` | BCLK 24 MHz; SDO 48 Mbit/s, SDI 24 Mbit/s |
| 45 | `hdlc_sync` | HDLC, LAPD data link frames (Q.921) | [ITU-T Recommendation Q.921, 09/97](https://www.itu.int/rec/dologin_pub.asp?lang=e&id=T-REC-Q.921-199709-I!!PDF-E&type=items), ITU-T; sha256 `89520c695000c3d6` | not given (set by the layer 1 clock) |
| 46 | `hiperface` | HIPERFACE | [Specification HIPERFACE Motor feedback protocol 8010701, 2021-12-15](https://web.archive.org/web/2023id_/https://cdn.sick.com/media/docs/5/65/865/Operating_instructions_Specification_Hiperface%C2%AE_Motor_feedback_protocol_en_IM0064865.PDF), SICK; sha256 `e34759c70652ae02` | 600 to 38400 baud, 9600 default |
| 47 | `hostlink` | Omron Host Link | [SYSMAC WAY Host Link Units for C-series Rack PCs, System Manual, revised August 1996](https://www.artisantg.com/info/omron_cserieshostlink_manual.pdf), Omron (copy hosted by Artisan Technology Group); sha256 `30fcf4a1d78526bc` | 300 to 19200 bps; 9600 typical |
| 48 | `hp_hil` | HP-HIL | [HP-HIL Technical Reference Manual, 45918A, January 1986 (scan)](https://ftp.mirrorservice.org/sites/www.bitsavers.org/pdf/hp/hp-hil/45918A-90001_HP-HIL_Technical_Reference_Manual_Jan86.pdf), Hewlett-Packard; sha256 `67b9fdd1b2ae03d8` | 100 kbit/s (10 us per bit, 15-bit frame) |
| 49 | `hpil` | HP-IL | [The HP-IL Interface Specification, 82166-90017, November 1982 (scan)](https://literature.hpcalc.org/community/hp82166-is-en.pdf), Hewlett-Packard; sha256 `c0f73cdf6265c306` | no fixed bit rate; frame min 46 us, about 20 kbyte/s max, 3-5 kbyte/s usual |
| 50 | `i3c` | MIPI I3C, SDR mode | [AN5879 Introduction to I3C for STM32 MCUs, Rev 7](https://www.st.com/resource/en/application_note/an5879-introduction-to-i3c-for-stm32-mcus-stmicroelectronics.pdf), STMicroelectronics; sha256 `4aac1037e366741b` | 10 kHz lowest, 12.5 MHz push-pull, 4 MHz open drain |
| 51 | `icsp_pic` | Microchip PIC ICSP | [PIC12F6XX/16F6XX Memory Programming Specification, DS41204G, 2006](https://ww1.microchip.com/downloads/en/DeviceDoc/41204G.pdf), Microchip Technology; sha256 `c756dc96f9e623cf` | not stated as a rate; min 1 us between command and data word |
| 52 | `iebus` | IEBus | [uPD72042B data sheet S13990EJ3V0DS00](https://www.renesas.com/en/document/dst/upd72042b-data-sheet), NEC (hosted by Renesas); sha256 `535f9ce5be06ff16` | approx. 3.9 kbps (mode 0), 17 kbps (mode 1) |
| 53 | `iec1107` | IEC 62056-21 (IEC 61107) meter readout, mode C | [EM920 IEC 62056-21 Communications Protocol Reference Guide BG0487 Rev. A2, July 2024](https://satec-global.com/wp-content/uploads/2023/03/EM920-IEC62056-21.pdf), SATEC; sha256 `62b551779913e0d5` | 300 Bd lowest, 19200 Bd default, to 115200 Bd |
| 54 | `iolink` | IO-Link (SDCI) | [IO-Link Interface and System Specification V1.1.2, July 2013](https://web.archive.org/web/2016id_/http://www.io-link.com/share/Downloads/Spec-Interface/IOL-Interface-Spec_10002_V112_Jul13.pdf), IO-Link Community; sha256 `7cea25934fccd997` | 4.8 (COM1), 38.4 (COM2), 230.4 kbit/s (COM3) |
| 55 | `irda_sir` | IrDA SIR / IrLAP | [Serial Infrared Physical Layer Link Specification, Version 1.2a.1, July 25, 1997](https://web.archive.org/web/19971108134308id_/http://www.irda.org:80/irda/irphy12a1.pdf), Infrared Data Association; sha256 `7d876f2561d89401` | 2.4 kbit/s lowest, 9.6 kbit/s mandatory, 115.2 kbit/s max |
| 56 | `irig_b` | IRIG-B time code | [IRIG Serial Time Code Formats, RCC 200-16, August 2016](https://web.archive.org/web/2018id_/http://www.wsmr.army.mil/RCCsite/Documents/200-16_IRIG_Serial_Time_Code_Formats/200-16_IRIG_Serial_Time_Code_Formats.pdf), Range Commanders Council; sha256 `1ed96276cab951be` | 100 pps (10 ms index count) |
| 57 | `isdn_s0` | ISDN S/T interface (I.430) | [ITU-T Recommendation I.430, 11/95](https://www.itu.int/rec/dologin_pub.asp?lang=e&id=T-REC-I.430-199511-I!!PDF-E&type=items), ITU-T; sha256 `a8e3f460512fa460` | 192 kbit/s |
| 58 | `iso14443a` | ISO 14443A PCD to PICC baseband | [ISO/IEC FCD 14443-2 Radio frequency power and signal interface, 1999-03-26 (final committee draft)](https://web.archive.org/web/2012id_/http://www.waazaa.org/download/fcd-14443-2.pdf), ISO/IEC JTC1/SC17/WG8; sha256 `39d03577f4aa717e` | 106 kbit/s (fc/128) |
| 59 | `iso15693` | ISO 15693 VCD to VICC 1-of-4 | [M24LR64E-R Dynamic NFC/RFID tag IC, DocID022712 Rev 12, July 2017](https://www.st.com/resource/en/datasheet/m24lr64e-r.pdf), STMicroelectronics; sha256 `a308ae4b56268851` | 1.65 kbit/s in 1 out of 256; 26.48 kbit/s in 1 out of 4 |
| 60 | `iso7816_t0` | ISO 7816-3 ATR and T=0 | [ETSI TS 102 221 V15.0.0 (2018-07) UICC-Terminal interface; Physical and logical characteristics](https://www.etsi.org/deliver/etsi_ts/102200_102299/102221/15.00.00_60/ts_102221v150000p.pdf), ETSI; sha256 `bb69a3a259aae3f4` | clock/372: 2688 bit/s at 1 MHz, 9600 bit/s at 3.57 MHz (computed) |
| 61 | `iso7816_t1` | ISO 7816-3 T=1 block protocol | [ETSI TS 102 221 V15.0.0 (2018-07) UICC-Terminal interface; Physical and logical characteristics](https://www.etsi.org/deliver/etsi_ts/102200_102299/102221/15.00.00_60/ts_102221v150000p.pdf), ETSI; sha256 `bb69a3a259aae3f4` | clock/372: 2688 bit/s at 1 MHz, 9600 bit/s at 3.57 MHz (computed) |
| 62 | `jvs` | JVS (JAMMA Video Standard) | [JAMMA VIDEO standard, Third Edition (JVST_VER3, in Japanese); English translation by A. Marshall saved as jvs_en.pdf](http://superusr.free.fr/arcade/JVS/JVST_VER3.pdf), JAMMA; sha256 `e1d4128b21a896c7` | 115.2 kbit/s |
| 63 | `kcs` | Kansas City Standard cassette | [BYTE's Audio Cassette Standards Symposium, BYTE, February 1976 (scan)](https://archive.org/download/byte-magazine-1976-02/1976_02_BYTE_00-06_Color_Graphics.pdf), BYTE Publications (sponsor of the symposium); sha256 `1507a28bed85b405` | 300 baud |
| 64 | `knx_tp` | KNX TP1 | [NCN5120 Transceiver for KNX Twisted Pair Networks, Rev. 8, September 2024](https://www.onsemi.com/pdf/datasheet/ncn5120-d.pdf), onsemi; sha256 `58af8f8fe6cbcef0` | 9600 baud (104 us bit) |
| 65 | `kwp2000` | ISO 9141-2 K-line diagnostics (5-baud init) | [ISO 9141-2:1994 Road vehicles - Diagnostic systems - Part 2: CARB requirements](https://law.resource.org/pub/us/cfr/ibr/inc/iso/iso.9142-2.1994.pdf), ISO, republished by public.resource.org (law.resource.org) as incorporated in US CFR; sha256 `a5143fc4504e3f75` | 5 bit/s init, 10.4 kbit/s |
| 66 | `l3bus` | Philips L3 bus | [UDA1341TS Economy audio CODEC, product specification, 2002 May 16](https://www.nxp.com/docs/en/data-sheet/UDA1341TS.pdf), Philips Semiconductors (NXP); sha256 `36d80e6ee7073f03` | up to 2 Mbit/s (500 ns min clock cycle), and at most 64fs |
| 67 | `localtalk` | LocalTalk LLAP (FM0, SDLC) | [Inside AppleTalk, Second Edition, 1990 (scan)](https://www.vintageapple.org/macbooks/pdf/Inside_AppleTalk_Second_Edition_1990.pdf), Apple Computer / Addison-Wesley; sha256 `8fe1d75163aa9a6b` | 230.4 kbit/s only |
| 68 | `loconet` | Digitrax LocoNet | [LocoNet Personal Use Edition 1.0, October 16, 1997](https://www.digitrax.com/static/apps/cms/media/documents/loconet/loconetpersonaledition.pdf), Digitrax; sha256 `a72862cd964ff9b6` | 16.66 kbaud |
| 69 | `lontalk` | LonTalk (ISO 14908) on TP/FT-10 | [Series 6000 Chip Data Book 005-0230-01D, 2014-2015](https://www.renesas.com/sg/en/document/oth/series-6000-chip-databook), Echelon (hosted by Renesas); sha256 `a2960d3fd2894519` | 78.13 kbps for TP/FT-10 (lontalk_ftt10a.pdf) |
| 70 | `lpc` | Intel LPC | [Low Pin Count (LPC) Interface Specification, Revision 1.1, August 2002](https://www.intel.com/content/dam/www/program/design/us/en/documents/low-pin-count-interface-specification.pdf), Intel; sha256 `0db8666e2f0b662d` | 33 MHz clock, 4 bits per clock (133 Mbit/s raw) |
| 71 | `ltc` | SMPTE/EBU longitudinal time code | [EBU Tech 3097 Time-and-control code for television tape-recordings, 3rd edition, April 1982](https://tech.ebu.ch/docs/tech/tech3097.pdf), EBU; sha256 `b8623f9a97086004` | 2000 bit/s (80 bits per picture) |
| 72 | `madi` | MADI | [Recommendation ITU-R BS.1873 (03/2010) Serial multichannel audio digital interface for broadcasting studios](https://www.itu.int/dms_pubrec/itu-r/rec/bs/R-REC-BS.1873-0-201003-S!!PDF-E.pdf), ITU-R; sha256 `8a5605c74d9be509` | 125 Mbit/s line rate (100 Mbit/s data) |
| 73 | `mavlink` | MAVLink serial framing | [MAVLink Guide: Packet Serialization, fetched 2026-12-28](https://mavlink.io/en/guide/serialization.html), MAVLink project (Dronecode); sha256 `4f6de481cb32c31a` | not given |
| 74 | `mbus` | M-Bus (EN 13757) | [The M-Bus: A Documentation, Rev. 4.8](https://m-bus.com/assets/downloads/MBDOC48.PDF), M-Bus Usergroup; sha256 `9acf7d15f3b9ad19` | 300 to 9600 baud |
| 75 | `mfm_floppy` | MFM floppy sector (IBM System 34) | [ECMA-70 Data Interchange on 130 mm Flexible Disk Cartridges Using MFM Recording at 7958 ftprad on 40 Tracks on Each Side, 2nd ed., June 1986 (scan)](https://ecma-international.org/wp-content/uploads/ECMA-70_2nd_edition_june_1986.pdf), ECMA; sha256 `21fc6b3bcfd34a65` | not stated; computed 250 kbit/s (125.7 urad bit cell at 300 rpm) |
| 76 | `mil1553` | MIL-STD-1553B | [Review and Rationale of MIL-STD-1553 A and B, with the text of MIL-STD-1553B (Notice 2, 8 September 1986)](https://www.milstd1553.com/wp-content/uploads/2012/12/MIL-STD-1553B.pdf), US Department of Defense standard text; the reprint does not name its publisher (hosted by milstd1553.com); sha256 `dfc80251c031a89e` | 1 Mbit/s |
| 77 | `modes_es` | Mode S extended squitter (1090 MHz, PPM envelope) | [Techniques for Improved Reception of 1090 MHz ADS-B Signals, MS-13181, DASC 1998 (FAA sponsored)](https://archive.ll.mit.edu/mission/aviation/publications/publication-files/ms-papers/Harman_1998_DASC_MS-13181_WW-18698.pdf), MIT Lincoln Laboratory; sha256 `4253526b0fde7c59` | 1 Mbit/s (112 bits in 112 us) |
| 78 | `nmea0183` | NMEA 0183 sentences | [NMEA Reference Manual Rev 2.1, December 2007](https://www.sparkfun.com/datasheets/GPS/NMEA%20Reference%20Manual-Rev2.1-Dec07.pdf), SiRF Technology (copy hosted by SparkFun); sha256 `e3faf9a38c9ee4ce` | 1200 to 115200 baud (9600 in the examples) |
| 79 | `optomux` | Opto 22 Optomux | [Optomux Protocol Guide, Form 1572-180302, March 2018](https://documents.opto22.com/1572_Optomux_Protocol_Guide.pdf), Opto 22; sha256 `e9d1aaf1d053fec6` | 300 to 38400 baud (115200 on B3000) |
| 80 | `pelco_d` | Pelco-D | [Pelco PTZ Protocols, D Protocol, Version 5.0.1, 1 April 2008](https://cs.bit-cctv.com/pelco-ptz-protocols-d-protocol-revision-5.0.1.pdf), Pelco; sha256 `61d75d1b5f6be454` | 2400 baud lowest and universal; 4800, 9600 |
| 81 | `pocsag` | POCSAG | [Recommendation ITU-R M.584-2, Codes and formats for radio paging, 1997](https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-M.584-2-199711-I!!PDF-E.pdf), ITU-R; sha256 `3f9fb2fd0324ec9e` | not given for POCSAG in this document |
| 82 | `ppp_async` | PPP async HDLC-like framing | [RFC 1662 PPP in HDLC-like Framing, July 1994](https://www.rfc-editor.org/rfc/rfc1662.txt), IETF; sha256 `97fc11c5117461af` | not given |
| 83 | `profibus_dp` | PROFIBUS DP / FDL telegrams | [PointMaster 200 PROFIBUS interface description 42/41-25 EN Rev. 0.0](https://library.e.abb.com/public/c125698f006840e9c1256a3b003489ec/42-41-25-EN-00-02_01.pdf), ABB Automation Products; sha256 `008f4fbb8d137b31` | 600 to 19200 baud in this device; 9.6 kbaud to 12 Mbaud in profibus_dp_spc3.pdf |
| 84 | `psi5` | PSI5 peripheral sensor interface | [PSI5 Technical Specification V2.1 Base Standard, 08.10.2012](https://web.archive.org/web/2016id_/http://psi5.org/fileadmin/user_upload/01_psi5.org/04_Specification/Specifications_PDFs/psi5_spec_v2d1_base.pdf), PSI5 consortium; sha256 `cb18cd20f2c15c03` | 125 kbps usual, 189 kbps optional |
| 85 | `railcom` | RailCom | [RCN-217 RailCom DCC-Rueckmeldeprotokoll, 24.11.2025](https://normen.railcommunity.de/RCN-217.pdf), RailCommunity; sha256 `c38d98db47d4afe3` | 250 kbit/s |
| 86 | `rds` | RDS (radio data system) baseband | [NRSC-4 United States RBDS Standard, April 9, 1998](https://www.nrscstandards.org/standards-and-guidelines/documents/archive/nrsc-4-1998.pdf), NRSC (EIA/NAB); sha256 `d3dca4ed8cbe4249` | 1187.5 bit/s |
| 87 | `s2cwire` | AnalogicTech/Skyworks S2Cwire/AS2Cwire | [AN-111 A Discussion of the AS2Cwire Single Wire Interface, 2005.11.1.0 (with AN-104 on S2Cwire timing, saved as s2cwire_an104.pdf)](https://web.archive.org/web/20060312182145id_/http://www.analogictech.com/applications/appnotes/AN111_AS2Cwire.pdf), AnalogicTech (now Skyworks); sha256 `9306daa96630e350` | pulse count: low 0.3 to 75 us, high 50 ns to 75 us per edge; latch 500 us |
| 88 | `sbw` | TI Spy-Bi-Wire | [MSP430 Programming With the JTAG Interface, SLAU320AJ, July 2010, revised May 2021](https://www.ti.com/lit/ug/slau320aj/slau320aj.pdf), Texas Instruments; sha256 `90e2d7181897e199` | not stated as a rate in this section; clock low phase under 7 us |
| 89 | `sdi12` | SDI-12 | [SDI-12 Version 1.4, January 30, 2021](https://sdi-12.org/current_specification/SDI-12_version-1_4-Jan-30-2021.pdf), SDI-12 Support Group; sha256 `5511484c37f4674f` | 1200 baud |
| 90 | `sdi_video` | Serial digital video, ITU-R BT.656 (270 Mbit/s) | [Recommendation ITU-R BT.656-5 (12/2007) Interface for digital component video signals in 525-line and 625-line systems](https://www.itu.int/dms_pubrec/itu-r/rec/bt/R-REC-BT.656-5-200712-I!!PDF-E.pdf), ITU-R; sha256 `6156d2e0f69e13f1` | 27 Mword/s of 10 bits, that is 270 Mbit/s |
| 91 | `selectrix` | Selectrix SX 1 track signal | [NEM 680 Digitales Steuersignal SX 1, Bitdarstellung, Ausgabe 2006](https://www.morop.org/downloads/nem/de/nem680_d.pdf), MOROP; sha256 `17c393b92e6c96a1` | 10 us clock pulse + 40 us data pulse (about 20 kbit/s) |
| 92 | `sent` | SENT (SAE J2716) | [AN4852 Using the SENT Transmitter Module in S12ZVC Devices, Rev. 0, Dec 2013](https://www.nxp.com/docs/en/application-note/AN4852.pdf), Freescale/NXP; sha256 `47e0afb24a185a07` | unit time 3 to 10 us, 3 us nominal; nibble 12-27 unit times |
| 93 | `sgpio` | SFF-8485 SGPIO | [SFF-8485 Specification for Serial GPIO (SGPIO) Bus, Revision 0.7](https://members.snia.org/document/dl/25923), SFF Committee (SNIA); sha256 `95c36743e537c2fe` | 32 Hz lowest, 100 kHz max |
| 94 | `sht1x` | Sensirion SHT1x two-wire | [Datasheet SHT1x (SHT10, SHT11, SHT15), Version 4.0, July 2008](https://www.sparkfun.com/datasheets/Sensors/SHT1x_datasheet.pdf), Sensirion; sha256 `7ff5b2b96be7bed7` | no minimum; 0.1 MHz typical, 5 MHz max above 4.5 V (1 MHz below) |
| 95 | `sitor_b` | SITOR-B / NAVTEX | [Recommendation ITU-R M.625-4, March 2012](https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-M.625-4-201203-I!!PDF-E.pdf), ITU-R; sha256 `d63e6c1c47034387` | 100 baud |
| 96 | `sony9pin` | Sony 9-pin (P2) VTR | [U-matic Protocol of Remote-1 (9 Pin) Connector, 9-967-242-01, 1st ed., 1989 (scan)](https://ftp.mirrorservice.org/sites/www.bitsavers.org/pdf/sony/u-matic/9-967-242-01_U-matic_9-Pin_Remote_Protocol_1989.pdf), Sony; sha256 `d27e53b57cd1ad6e` | 38.4 kbit/s, 8 data bits, odd parity |
| 97 | `spacewire` | SpaceWire | [ECSS-E-ST-50-12C SpaceWire - Links, nodes, routers and networks, 31 July 2008](https://ecss.nl/wp-content/uploads/standards/ecss-e/ECSS-E-ST-50-12C31July2008.pdf), ECSS / ESA; sha256 `7f165d21a6fe994b` | 2 Mbit/s lowest, 10 Mbit/s at link start, up to 400 Mbit/s |
| 98 | `spmi` | MIPI SPMI | [TPS6593-Q1 Power Management IC, SLVSE83B, December 2020, revised September 2023](https://www.ti.com/lit/ds/symlink/tps6593-q1.pdf), Texas Instruments; sha256 `897005b5ce077736` | not stated in the source |
| 99 | `swp` | ETSI Single Wire Protocol | [ETSI TS 102 613 V11.0.0 (2012-09) UICC - Contactless Front-end (CLF) Interface, Part 1](https://www.etsi.org/deliver/etsi_ts/102600_102699/102613/11.00.00_60/ts_102613v110000p.pdf), ETSI; sha256 `106cc7ae26df22c2` | 200 kbit/s to 1 Mbit/s default (5 to 1 us); extended 100 kbit/s to 1.69 Mbit/s |
| 100 | `t1_b8zs` | T1 B8ZS framing | [ITU-T Recommendation G.704, 10/98](https://www.itu.int/rec/dologin_pub.asp?lang=e&id=T-REC-G.704-199810-I!!PDF-E&type=items), ITU-T; sha256 `23e92e5313ba68ae` | 1544 kbit/s |
| 101 | `tformat` | Tamagawa T-format encoder | [TIDUE74F Tamagawa T-Format Absolute-Encoder Host Interface Reference Design, March 2026](https://www.ti.com/lit/ug/tidue74d/tidue74d.pdf), Texas Instruments; sha256 `857d54c747194c4c` | 2.5 Mbps |
| 102 | `ti_hexbus` | TI Hex-Bus | [Hex-Bus Specifications: Intelligent Peripheral Bus Structure, Timing and Protocol Specification, rev 3.7, 8/10/83 (scan)](https://ftp.whtech.com/hexbus_cc40_ti74/Hex-Bus%20Specifications.pdf), Texas Instruments; sha256 `b73ce6ab8a638bf5` | not stated; 4-bit nibbles, HSK low at least 8 us, handshake paced |
| 103 | `tmc_uart` | Trinamic single-wire UART | [TMC2209 Datasheet Rev. 1.03, 2019-JUN-26](https://web.archive.org/web/2021id_/https://www.trinamic.com/fileadmin/assets/Products/ICs_Documents/TMC2209_Datasheet_V103.pdf), Trinamic; sha256 `db470428897cee14` | 9000 baud minimum; 9600 to 500k baud |
| 104 | `token_ring` | Token Ring 4 Mbit/s | [ECMA-89 Local Area Networks, Token Ring Technique, 2nd ed., March 1985 (scan)](https://ecma-international.org/wp-content/uploads/ECMA-89_2nd_edition_march_1985.pdf), ECMA; sha256 `c4913637ae675827` | 1 Mbit/s lowest; 4 Mbit/s |
| 105 | `ubx` | u-blox UBX | [u-blox 8 / u-blox M8 Receiver Description UBX-13003221 R28, 30 January 2023](https://content.u-blox.com/sites/default/files/products/documents/u-blox8-M8_ReceiverDescrProtSpec_UBX-13003221.pdf), u-blox; sha256 `241b6bce16f27fa7` | 4800 to 460800 baud, 9600 usual |
| 106 | `uni_o` | Microchip UNI/O | [11AA010/11LC010 to 11AA161/11LC161 1K-16K UNI/O Serial EEPROM Family Data Sheet, DS22067J, 2011](https://ww1.microchip.com/downloads/en/DeviceDoc/22067J.pdf), Microchip Technology; sha256 `705b144baefc8615` | 10 kbit/s lowest, 100 kbit/s max |
| 107 | `updi` | Microchip UPDI | [ATtiny212/214/412/414/416 tinyAVR 1-series Data Sheet, DS40002287A, 2020](https://ww1.microchip.com/downloads/en/DeviceDoc/ATtiny212-214-412-414-416-DataSheet-DS40002287A.pdf), Microchip Technology; sha256 `fbb3d0e017d73ffc` | 75 bit/s lowest, 225 kbit/s max at the default clock, 0.9 Mbit/s max |
| 108 | `visca` | Sony VISCA | [EVI-D30/D31 Command List, Ver. 1.21, VISCA/RS-232C control protocol](https://www.cs.rochester.edu/u/nelson/courses/vision/resources/sony_evi-d31.pdf), Sony; sha256 `cf9a47980a7166d4` | 9600 bit/s |
| 109 | `x10_plc` | X10 powerline via PL513 | [Technical Note: X-10 POWERHOUSE Power Line Interface PL513 and Two-Way Power Line Interface TW523, Revision 2.4 (scan)](https://jvde.us/info/x10_protocol.pdf), X-10 (USA); sha256 `644fd18eeccc4779` | 60 bit/s (each bit sent true then complement, one power line cycle) |
| 110 | `xpressnet` | Lenz XpressNet | [XpressNet Specification (LI100/LI100F/LI101), English translation, 6/2003](https://web.archive.org/web/2016id_/http://www.lenzusa.com/1newsite1/Manuals/xpressnet.pdf), Lenz Elektronik; sha256 `fc61fc91c0d4cbde` | 62.5 kbit/s |

## 3. The draw

The beacon is drand's quicknet chain, as in `docs/catalogue.md` section 2
(FACTS_PROTOCOLS R1 to R3): chain hash
`52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971`,
genesis 1692803367, period 3 s.

| | |
|---|---|
| **Round** | **35213812** |
| Round start | 1692803367 + (35213812 - 1) x 3 = 1798444800 = **2026-12-28 08:00:00 UTC** |

The commit that adds this file is pushed to the public repository
<https://github.com/ahan17x/keyer>, branch `round2`, at least one hour before
that time. GitHub records the push by the workflow runs it starts.

`R` is the round's `randomness`, 64 lowercase hexadecimal characters, the
same from `api.drand.sh` and `drand.cloudflare.com` and equal to SHA-256 of
the round's signature. The order is the pool numbers sorted by SHA-256 of the
ASCII string `keyer-round2|R|n`, smallest first, `n` in decimal:

```python
import hashlib
R = "..."   # the round's randomness
key = lambda n: hashlib.sha256(f"keyer-round2|{R}|{n}".encode("ascii")).hexdigest()
order = sorted(range(1, 111), key=key)[:40]
```

Example with `R` = 64 zeros (not the draw): the order begins
`[65, 36, 83, 18, 97]`.

**The first 40 are the round.** They are worked in that order. None is
skipped, swapped or replaced, whatever its result, and there is no 41st.

## 4. What counts as a pass, and the prediction

### 4.1 The two writers

For each protocol one fresh agent, the judge writer, reads the sources and
writes the facts, the task sheet and the hidden judge. It never sees the
firmware. A second fresh agent, the writer, gets a folder with the chip's
manual (`isa.md`, `SERIALIZER.md`, `SPI_MODE3.md`, `CAPTURE.md`), the
assembler, the simulator and the task sheet, and nothing else. It never sees
the judge. Their briefs are `scripts/round2/judge_brief.md` and
`writer_brief.md`. The writer's tool calls are read afterwards by
`scripts/round2/audit.py` for any path outside its folder. This separation is
by instruction and audit, not by a locked machine. The SHA-256 of the judge
and the task sheet is recorded before the writer starts.

sigrok has no decoder for most of these, so the judge holds its own decoder,
written from the primary source, and reproduces the source's worked examples
where it prints any. Where sigrok reads a layer below (a UART, SPI or I2C
layer), sigrok decodes that layer too. A judge written from one reading of a
source is weaker evidence than an outside decoder; that is this round's main
limit against the catalogue.

### 4.2 A pass

All of these, on one firmware file:

1. the judge's decoder reads exactly what was sent, with no error, both ways
   where the role receives, at 60 MHz and at 50 MHz (a slow protocol may be
   judged at a lower clock with the wire timing real, as F-005);
2. the source's timing limits, as stated in the task sheet, hold on the edges;
3. a corrupted message gets the response the source requires, where it
   requires one;
4. a deliberately broken copy of the recording does not decode the same;
5. it assembles at 60 and 50 MHz with `--check-timing` at 0 faults and no
   LATE, UNBOUNDED or LIMIT line;
6. it fits one tile: 512 words at most. Over 256 words it runs on tile 0 only,
   and the table shows the count;
7. the judge's `rtl_case` passes on the RTL in lockstep with the golden model.

The gate-level netlist (zero delay) and the layout's delays at three corners
are run afterwards for every passing protocol, through `gl_catalogue` and
`gl_sdf_ext`, and reported in their own columns, pass or fail. No FPGA run is
part of this round.

### 4.3 First try and fixes

- **First try, as it landed.** The writer hands in once without having been
  told anything about the judge. The result against the judge as it stood is
  recorded at once: any failing test makes it a fail. This is the number the
  prediction is about.
- **A faulty judge.** If a first try fails and the fault is shown to be the
  judge's or the harness's (against the source and the task sheet), the judge
  is fixed, the fault is logged, and the same hand-in is judged again. The
  landed result stays a fail; the second result is shown beside it.
- **Fixes.** After a fail the same writer gets the failing check's name and
  message, never the judge's code, and may hand in again, at most three times
  (four hand-ins in all). Each is recorded.
- **Cannot.** If the source's own numbers and the chip's show that no firmware
  can do it, the protocol is recorded as `cannot`, with both numbers, and no
  firmware is written. It counts as not passed in every count. Doubt is not
  enough for this: a doubtful protocol gets a writer.
- Every protocol that does not pass has one reason from the factory's list:
  memory, rate, crc, coding, pins, judge, other.

### 4.4 Prediction, made before the draw

**27 of the 40 pass on the first try, as it landed. 34 of the 40 pass after
fixes.**

- Ten of the pool's 110 look impossible on this chip, by rate or by pins:
  `ac97`, `adat`, `ata_pio`, `dvi_tmds`, `gpib`, `hda_link`, `lpc`, `madi`,
  `sdi_video`, `spacewire`. A draw of 40 should hold three or four.
- Doubtful, for receive timing or program size: `arcnet`, `e1_hdb3`, `espi`,
  `i3c`, `iso14443a`, `lontalk`, `mil1553`, `swp`, `t1_b8zs`, `tformat`,
  `token_ring`.
- In the catalogue 102 of 105 passed on the first hand-in, against decoders
  that others had written. Here every judge is new and most roles answer a
  peer, so more first tries should fail, some of them through the judge.

## 5. The round's value and the order

Round 35213812 was fetched on 2026-12-28 at 08:00:27 UTC, 27 seconds after it
began, with plain curl from `api.drand.sh` and `drand.cloudflare.com`. Both
gave the same values, and `R` is SHA-256 of the signature
(`tools/round2.py fetch` checks both). The first fetch, at 08:00:06, stopped
on a 403 that one relay gives Python's urllib; the tool now uses curl.

| | |
|---|---|
| Signature | `8fb797f694efae165ef7d54258314086bddb49e8534b7bcee658cb19c3cb5b40b1317a868a6358806d7247d1b8b3dd02` |
| Randomness `R` | `14016dc61aa832b85d33a60c1c394c48e8d4250d39a6d3523063f7c8708268bc` |

<!-- order -->
| Order | No. | Id | Protocol |
|---|---|---|---|
| 1 | 82 | `ppp_async` | PPP async HDLC-like framing |
| 2 | 90 | `sdi_video` | Serial digital video, ITU-R BT.656 (270 Mbit/s) |
| 3 | 75 | `mfm_floppy` | MFM floppy sector (IBM System 34) |
| 4 | 73 | `mavlink` | MAVLink serial framing |
| 5 | 56 | `irig_b` | IRIG-B time code |
| 6 | 52 | `iebus` | IEBus |
| 7 | 78 | `nmea0183` | NMEA 0183 sentences |
| 8 | 61 | `iso7816_t1` | ISO 7816-3 T=1 block protocol |
| 9 | 11 | `avsbus` | AVSBus |
| 10 | 60 | `iso7816_t0` | ISO 7816-3 ATR and T=0 |
| 11 | 103 | `tmc_uart` | Trinamic single-wire UART |
| 12 | 95 | `sitor_b` | SITOR-B / NAVTEX |
| 13 | 40 | `gpib` | IEEE 488 (GPIB) |
| 14 | 62 | `jvs` | JVS (JAMMA Video Standard) |
| 15 | 109 | `x10_plc` | X10 powerline via PL513 |
| 16 | 108 | `visca` | Sony VISCA |
| 17 | 70 | `lpc` | Intel LPC |
| 18 | 86 | `rds` | RDS (radio data system) baseband |
| 19 | 7 | `asi` | AS-Interface |
| 20 | 49 | `hpil` | HP-IL |
| 21 | 33 | `e1_hdb3` | E1 HDB3 framing |
| 22 | 58 | `iso14443a` | ISO 14443A PCD to PICC baseband |
| 23 | 67 | `localtalk` | LocalTalk LLAP (FM0, SDLC) |
| 24 | 66 | `l3bus` | Philips L3 bus |
| 25 | 53 | `iec1107` | IEC 62056-21 (IEC 61107) meter readout, mode C |
| 26 | 110 | `xpressnet` | Lenz XpressNet |
| 27 | 93 | `sgpio` | SFF-8485 SGPIO |
| 28 | 24 | `crsf` | TBS Crossfire serial protocol |
| 29 | 8 | `at21cs` | Microchip/Atmel AT21CS single-wire |
| 30 | 106 | `uni_o` | Microchip UNI/O |
| 31 | 84 | `psi5` | PSI5 peripheral sensor interface |
| 32 | 4 | `ais` | AIS burst (NRZI, HDLC frame) |
| 33 | 28 | `directnet` | Koyo DirectNET |
| 34 | 81 | `pocsag` | POCSAG |
| 35 | 42 | `hcs301` | KeeLoq HCS301 code hopping transmission |
| 36 | 38 | `fm_floppy` | FM floppy sector (IBM 3740) |
| 37 | 71 | `ltc` | SMPTE/EBU longitudinal time code |
| 38 | 89 | `sdi12` | SDI-12 |
| 39 | 64 | `knx_tp` | KNX TP1 |
| 40 | 2 | `adat` | ADAT optical |
<!-- /order -->

## 6. The count

<!-- counts -->
| Count | |
|---|---|
| Protocols worked | 40 of 40 |
| Passed on the first try, as it landed | 37 |
| First hand-in passes once a faulty judge is corrected | 39 |
| Passed after fixes | 39 |
| Not passed, by reason | rate 1 |
<!-- /counts -->

**Against the prediction** (4.4: 27 on the first try as landed, 34 after
fixes): 37 and 39. Both were too low.

- Of the four drawn protocols that 4.4 called impossible, one was
  (`sdi_video`). `gpib` passed, and `lpc` and `adat` passed at the slow end
  of what their sources allow.
- 4.4 expected more first tries to fail because every judge was new. Two did
  fail that way (`mavlink`, FB-072; `gpib`, FB-075), and each passed with the
  same firmware once its judge was right. No firmware had to be changed, so
  the rounds of fixes were never used.
- **A stricter count: 35 on the first try, 37 in the end.** It takes `lpc`
  (no 33 MHz clock, no 11 ns output) and `adat` (32 kHz and one channel
  only) as `cannot`, for rate. Both notes under the table were written
  before the firmware was.

## 7. The table

"First try" is the landed result. "Hand-ins" counts all of them. Every
writer's tool calls were read by `scripts/round2/audit.py`; what it found is
in the notes under the table.

<!-- table -->
| Order | No. | Protocol | First try | After fixes | Hand-ins | Reason | Words 60 / 50 | RTL | Gate level | SDF, 3 corners |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 82 | `ppp_async` | pass | pass | 1 |  | 179 / 179 | pass | pass | pass |
| 2 | 90 | `sdi_video` | cannot | cannot | 0 | rate |  |  |  |  |
| 3 | 75 | `mfm_floppy` | pass | pass | 1 |  | 243 / 243 | pass | pass | pass |
| 4 | 73 | `mavlink` | fail (judge at fault; the same hand-in then: pass) | pass | 1 |  | 253 / 253 | pass | pass | pass |
| 5 | 56 | `irig_b` | pass | pass | 1 |  | 254 / 254 | pass | pass | pass |
| 6 | 52 | `iebus` | pass | pass | 1 |  | 256 / 256 | pass | pass | pass |
| 7 | 78 | `nmea0183` | pass | pass | 1 |  | 256 / 256 | pass | pass | pass |
| 8 | 61 | `iso7816_t1` | pass | pass | 1 |  | 256 / 256 | pass | pass | pass |
| 9 | 11 | `avsbus` | pass | pass | 1 |  | 238 / 238 | pass | pass | pass |
| 10 | 60 | `iso7816_t0` | pass | pass | 1 |  | 135 / 135 | pass | pass | pass |
| 11 | 103 | `tmc_uart` | pass | pass | 1 |  | 212 / 212 | pass | pass | pass |
| 12 | 95 | `sitor_b` | pass | pass | 1 |  | 240 / 240 | pass | pass | pass |
| 13 | 40 | `gpib` | fail (judge at fault; the same hand-in then: pass) | pass | 1 |  | 188 / 188 | pass | pass | pass |
| 14 | 62 | `jvs` | pass | pass | 1 |  | 149 / 149 | pass | pass | pass |
| 15 | 109 | `x10_plc` | pass | pass | 1 |  | 176 / 176 | pass | pass | pass |
| 16 | 108 | `visca` | pass | pass | 1 |  | 254 / 254 | pass | pass | pass |
| 17 | 70 | `lpc` | pass | pass | 1 |  | 192 / 192 | pass | pass | pass |
| 18 | 86 | `rds` | pass | pass | 1 |  | 222 / 222 | pass | pass | pass |
| 19 | 7 | `asi` | pass | pass | 1 |  | 212 / 212 | pass | pass | pass |
| 20 | 49 | `hpil` | pass | pass | 1 |  | 237 / 237 | pass | pass | pass |
| 21 | 33 | `e1_hdb3` | pass | pass | 1 |  | 436 / 436 | pass | pass | pass |
| 22 | 58 | `iso14443a` | pass | pass | 1 |  | 256 / 256 | pass | pass | pass |
| 23 | 67 | `localtalk` | pass | pass | 1 |  | 329 / 329 | pass | pass | pass |
| 24 | 66 | `l3bus` | pass | pass | 1 |  | 52 / 52 | pass | pass | pass |
| 25 | 53 | `iec1107` | pass | pass | 1 |  | 241 / 241 | pass | pass | pass |
| 26 | 110 | `xpressnet` | pass | pass | 1 |  | 103 / 103 | pass | pass | pass |
| 27 | 93 | `sgpio` | pass | pass | 1 |  | 138 / 138 | pass | pass | pass |
| 28 | 24 | `crsf` | pass | pass | 1 |  | 254 / 254 | pass | pass | pass |
| 29 | 8 | `at21cs` | pass | pass | 1 |  | 167 / 167 | pass | pass | pass |
| 30 | 106 | `uni_o` | pass | pass | 1 |  | 217 / 217 | pass | pass | pass |
| 31 | 84 | `psi5` | pass | pass | 1 |  | 264 / 264 | pass | pass | pass |
| 32 | 4 | `ais` | pass | pass | 1 |  | 256 / 256 | pass | pass | pass |
| 33 | 28 | `directnet` | pass | pass | 1 |  | 212 / 212 | pass | pass | pass |
| 34 | 81 | `pocsag` | pass | pass | 1 |  | 256 / 256 | pass | pass | pass |
| 35 | 42 | `hcs301` | pass | pass | 1 |  | 226 / 226 | pass | pass | pass |
| 36 | 38 | `fm_floppy` | pass | pass | 1 |  | 185 / 185 | pass | pass | pass |
| 37 | 71 | `ltc` | pass | pass | 1 |  | 211 / 211 | pass | pass | pass |
| 38 | 89 | `sdi12` | pass | pass | 1 |  | 181 / 181 | pass | pass | pass |
| 39 | 64 | `knx_tp` | pass | pass | 1 |  | 250 / 250 | pass | pass | pass |
| 40 | 2 | `adat` | pass | pass | 1 |  | 199 / 199 | pass | pass | pass |
<!-- /table -->

Notes on the writers' audits: the writers of orders 6, 8 and 10 ran `git
status` in their own sandbox folder, which is no repository. The writer of
order 11 ran `git status --short` once on the main checkout, after its last
test; it printed nothing, so it saw no file name and no content. The writer
of order 18 ran `git --version` once and said so. No writer opened a
project file, a judge or another protocol's file outside its folder.

A note on a judge writer: the one of order 32, `ais`, printed the first part
of order 30's fact list to copy its table layout, and said so. It saw
sources and data sheet facts, no judge, no task sheet and no firmware. Its
brief forbids it all the same.

The judge writer of order 39, `knx_tp`, stopped a test run of its own with
`pkill -f`, by a pattern that would have matched any agent's self-check run.
The transcripts show none running at that moment (02:57:49 UTC on
2026-12-29; the last other one began at 02:49). The brief now forbids it.

Notes on the gate-level and SDF columns: `scripts/round2/runs.py` fills
them from the runs' own result files. `gl_catalogue` 52275063692 was the
first run; `mavlink` and `nmea0183` failed in it, by a fault of the pads
bench (FB-074), and passed in 52277962045 with the bench corrected and the
same firmware and judges.

Note on `lpc`, order 17, written when its judge was sealed and before any
firmware existed. Whatever its result, it covers less than the bus's name
says: a host that makes its own clock, at 1 to 15 MHz (12.5 MHz at a 50 MHz
core).

- 33 MHz is out of reach: a clock there is 30 ns and a thread has a slot every
  33.3 ns.
- PCI's table asks for a clock-to-output of 2 to 11 ns and does not relax it
  at a slower clock. The chip's pins move on a grid of 16.7 or 20 ns, so it
  cannot meet the 11 ns in any role. The judge checks what the receiving
  side needs instead, 7 ns of setup with 2 ns of skew, and the 2 ns minimum.
- It is not recorded as `cannot` because 4.3 asks for proof and there is
  doubt: PCI requires every part to work at any clock from nominal DC to 33
  MHz, and LPC 1.1 (10.1) takes its AC and DC figures from PCI's section
  4.2.2, the signalling environment, while the 11 ns is in 4.2.3.
- A reader who holds the 11 ns binding should count `lpc` as `cannot`, for
  rate, and take one off the counts if it passes.

Notes on two roles, written when their judges were sealed. `e1_hdb3`, order
21: G.704's optional CRC-4 in bit 1 is not part of the task; a line without
it is complete. `iso14443a`, order 22: the pool names the reader-to-card
("PCD to PICC") baseband. Keyer is the card: it receives that signal and
answers it, with the card's states, anticollision, parity, CRC and answer
time. The catalogue's `miller` already sends the same line code.

Note on `l3bus`, order 24: the UDA1341TS data sheet prints no limit for how
soon the device's bit must follow the clock. The judge's 180 ns is read off
its figure 6, which is not to scale, and is marked unverified. The firmware
takes 8 cycles (133 ns at 60 MHz, 160 ns at 50 MHz, by its writer's
measurement). A later Philips chip gives 50 ns, which this firmware misses.

Note on `adat`, order 40, written when its judge was sealed and before any
firmware existed. The first reading of the pool expected a `cannot`; the
judge's writer found that the receiver may just fit, so 4.3 gives it a
firmware writer. Whatever the result, it covers less than the name says:

- 32 kHz only, the lowest standard rate of the source: 8.192 Mbit/s, 7.32
  cycles a bit at 60 MHz and 6.10 at 50 MHz. The rates audio equipment mostly
  uses leave 5.31 cycles (44.1 kHz) and 4.88 (48 kHz) at 60 MHz, 4.43 and
  4.07 at 50 MHz. In the judge writer's sampling model 50 MHz failed at both,
  and 60 MHz read 44.1 kHz in 12 of 12 runs and 48 kHz in 5 of 12.
- One of the eight channels at a time, with the user bits, and no transmitter.
- A reader who holds that an ADAT receiver must take 48 kHz or all eight
  channels should count `adat` as `cannot`, for rate, and take one off the
  counts if it passes.

## 8. What the failures say about the chip

One protocol of the 40 did not pass, so most of this comes from the ones that
passed with little to spare or with a part left out.

- **Order 2, `sdi_video`: cannot, rate.** The serial form of BT.656 sends 27
  million 10-bit words a second, one bit at a time: 270 Mbit/s. A pin changes
  at most once a clock, so 60 million times a second at 60 MHz. No firmware
  closes a factor of 4.5 (FACTS_PROTOCOLS KR2.1, KR2.2).

**Rate is the first limit.** A thread runs one instruction every two clocks.

- `adat` shows where receiving in software ends: 6.10 clocks a bit at 50 MHz,
  about three instructions, with 0.2 of a clock to spare in the worst case by
  its writer's count. A sender with more than about a clock of jitter could
  break it. At 48 kHz there are 4.88 clocks a bit at 60 MHz, and the judge
  writer's sampling model failed in 7 of 12 runs.
- `lpc` shows the other side: the chip can be the host of a bus whose clock it
  makes itself, up to 15 MHz, but not at that bus's usual 33 MHz.

**The pins move on the clock's grid.** An output changes 16.7 ns (60 MHz) or
20 ns (50 MHz) apart at best, and an answer to an outside edge takes several
clocks. So PCI's 11 ns in `lpc` is out of reach, and `l3bus` takes 133 to 160
ns where a later chip of the same family gives 50. `fm_floppy`'s 10 ns write
tolerance is met only because its bit time is a whole number of clocks.

**There is no data memory, and this shapes the host's work.** It made no
protocol of the 40 fail, but a tile does not do these alone:

- A long message cannot be held back until its check is known. `localtalk`,
  `ais`, `xpressnet`, `directnet` and others pass the bytes on and then say
  whether they were good; the host must throw the bad ones away.
- The host holds the contents: the memory behind `at21cs` and `uni_o`, the
  key and counter of `hcs301`, the answers of `sdi12` and `iec1107`, the
  blocks of `directnet`, the repeats of `knx_tp`.
- A host that lets the outbox fill up stops the receiver. Several writers
  measured this (`xpressnet`, `ais`, `crsf`). The task sheets say how fast
  the judge's host reads; a slower one can lose data.

**Program size is close but was enough.** The programs have 52 to 436 words,
226 at the median. Fourteen of the 39 lie between 240 and 256 words. Three
need tile 0: `psi5` (264), `localtalk` (329) and `e1_hdb3` (436).

**Two threads talk through pins.** They share no register, so firmware such
as `crsf` and `psi5` uses spare output pins to pass values. Those pins then
cannot be used on the board.

**Every pass holds on the netlist.** All 39 programs passed their short case
on the RTL, on the gate-level netlist with zero delay, and with the layout's
delays at the fast, typical and slow corners, `adat` among them.

### What this round does not show

- **Each judge is one reading of a source, by the same kind of agent that
  wrote the firmware.** They worked apart, but they could share a
  misunderstanding. sigrok decodes few of these protocols itself. Nothing
  here has met a real device or an FPGA.
- **The judge's writer chose the role, the clock and what to leave out, and
  knew the chip.** Its brief forbids an easier role than the protocol needs,
  but "passes" means the role in the task sheet, not the whole standard. The
  facts of each protocol say what was left out.
- **Limits the source does not print are the sheet's own** and are marked so.
- **Slow protocols ran mostly at a lower chip clock** with real wire timing,
  with short runs at 60 and 50 MHz. The RTL, netlist and SDF columns are one
  short case for each protocol, not the whole judge.
- **The judges had faults too:** two failed a right firmware and two task
  sheets held a number that does not hold (FB-076, FB-077). They were found
  because a right firmware failed or a writer or a check spoke up. A judge
  that is too lenient would not show itself that way; the broken copies are
  the only guard against it.
