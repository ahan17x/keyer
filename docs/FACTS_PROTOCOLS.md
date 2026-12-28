# External facts: the protocol catalogue (firmware session)

The firmware session's own facts file (Ahan, 2026-12-16; F-003 in
`docs/FACTORY_LOG.md`). It counts as `docs/FACTS.md` for CLAUDE.md's rule:
no fact from outside the repository enters a protocol's task sheet, judge,
firmware or doc without a row here that names a primary source fetched in
that session and quotes it. A fact from memory is `unverified` until it
has a fetched source, and the file that uses it says so. The status words
are FACTS.md's: `verified`, `computed`, `unverified`.

The hardware session's `docs/FACTS.md` is not edited by this session, so
ids here never collide with it:

- the draw: sources `SR<n>`, facts `R<n>` (section 1);
- each catalogue protocol: sources `SK<order>.<n>`, facts `K<order>.<n>`,
  where `<order>` is its place in the order of `docs/catalogue.md`
  section 5 (one section "Order k" each, after section 2, added with the
  protocol's commit). The copies the judge writer fetched are not
  committed; each source row gives its URL and sha256.

Quotes are held to the few words that carry the fact; the section number
of the source finds the rest.

## Sources

| # | Source | URL | Fetched |
|---|---|---|---|
| SR1 | drand documentation: "Specification" (`docs/specification/`), "Getting Started - Developers" (`developer/`) and "HTTP API" (`developer/http-api/`) | <https://docs.drand.love/docs/specification/>, <https://docs.drand.love/developer/>, <https://docs.drand.love/developer/http-api/> | fetched 2026-12-16 (firmware session); sha256 `bfe56469…`, `e696906f…`, `cc87c4d0…` |
| SR2 | drand mainnet relays: `GET /chains`, `GET /<quicknet hash>/info`, and `GET /<quicknet hash>/public/34876921` from both `api.drand.sh` and `drand.cloudflare.com` | <https://api.drand.sh/chains>, <https://api.drand.sh/52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971/info> | fetched 2026-12-16 15:15 UTC (firmware session); the two relays returned the same round |
| SR3 | Digilent WaveForms 3.24.4 help, bundled with the application: `doc/start10.html` ("Analog Discovery 3", section 8 "Digital I/O") | `/Applications/WaveForms.app/Contents/Resources/digilent/waveforms/doc/start10.html` | read 2026-12-16 (firmware session); sha256 `1cf00628…93d54c4f` |
| SR4 | Digilent WaveForms 3.24.4 help, bundled with the application: `doc/script.html` (the Script tool's objects) and `doc/logic.html` (the Logic Analyzer) | `/Applications/WaveForms.app/Contents/Resources/digilent/waveforms/doc/` | read 2026-12-25 (firmware session); sha256 `b69a1b41…` (script.html), `0c7b404a…` (logic.html) |

SR1 and SR2 were S90 and S91 in `docs/FACTS.md` on branch `fw` until
2026-12-16 (commit 9fc5365, which `docs/catalogue.md` sections 1 to 4
still cite by those numbers).

## 1. The catalogue draw

| # | Fact | Used at | Source | Source wording | Status |
|---|---|---|---|---|---|
| R1 | drand mainnet's quicknet chain: hash `52db9ba7…c84e971`, period 3 s, genesis time 1692803367, scheme `bls-unchained-g1-rfc9380`, an unchained scheme (signatures on G1) | `docs/catalogue.md` section 2 | SR2 `/info`; SR1 "Getting Started - Developers" | `"period":3,"genesis_time":1692803367`, `"schemeID":"bls-unchained-g1-rfc9380"`, `"beaconID":"quicknet"`; "quicknet which is running the unchained scheme" | verified |
| R2 | Round 1 starts at the genesis time and a round starts every period, so round r starts at genesis + (r - 1) x period; round 34880212 starts at 1797444000 = 2026-12-16 18:00:00 UTC | `docs/catalogue.md` section 2 | SR1 "Specification", `CurrentRound` | "We add +1 because round 1 starts at genesis time." | verified (rule); computed (the time: (1797444000 - 1692803367) / 3 + 1 = 34880212 exactly). Checked against the live chain: at 15:15:28 UTC (Unix 1797434128) the latest round was 34876921, as the rule gives |
| R3 | A round's value: the randomness is SHA-256 of the round's signature; for an unchained scheme the signature is a BLS signature over SHA-256 of the round number as 8 big-endian bytes, without the previous signature; it is verified against the chain's public key, and drand's client libraries verify every value they fetch | `docs/catalogue.md` sections 2 and 3 | SR1 "Specification" (beacon chain, `DigestMessage`); "Getting Started - Developers" | "the randomness is simply the hash of it"; "8 bytes fixed length big-endian serializer"; "perform verification for every value obtained" | verified; checked on round 34876921 (SR2): SHA-256 of the signature equals its `randomness`. SR1 calls SHA-256 "an example"; the catalogue uses the API's `randomness` field and checks it is the SHA-256 of the signature |

## 2. The bench (the catalogue's FPGA runs)

| # | Fact | Used at | Source | Source wording | Status |
|---|---|---|---|---|---|
| B1 | The AD3 has 16 digital I/O, DIO 0 to 15, and 2 trigger I/O, LVCMOS 3.3 V; a pull of about 200 uA common to all DIO, selectable as pull-up, pull-down, keeper or none; input threshold 1.4 V by default; each channel has a 220 ohm series PTC and ESD diodes to GND and 3.3 V, protected from -20 V to +20 V | `docs/BENCH.md` section 7 (the catalogue's wiring on DIO 6 to 15) | SR3, section 8 | "16 Digital I/O (DIO 0-15) and 2 Trigger I/O channels"; "supplied at 3.3 V, LVCMOS3V3 standard"; "protection between -20 V and +20 V" | verified |
| B2 | The Logic Analyzer's buffer holds up to 32 Ki samples a channel (16 Ki by default); the Pattern Generator's custom buffer up to 32 Ki samples a channel | `docs/BENCH.md` section 7 (a protocol too fast for Record mode is captured into the buffer) | SR3, section 8 | "buffer can be up to 32 Ki samples / channel (default is 16 Ki)" | verified |
| B3 | SSD1306 I2C timing (Table 13-6, VDD 1.65 to 3.3 V, 25 C): clock cycle time tcycle at least 2.5 us (so 400 kHz is the fastest the datasheet promises); START hold and setup, STOP setup at least 0.6 us; data setup at least 100 ns; data hold for SDAIN at least 300 ns; rise and fall at most 300 ns; idle before a new transmission at least 1.3 us | `docs/BENCH.md` 8.2 (the OLED's fastest clock is reported against tcycle) | FACTS.md S41 (fetched again 2026-12-18 with plain curl, sha256 `d55f8753...` as on 2026-12-13), Table 13-6 | "tcycle Clock Cycle Time 2.5 - - us"; "tSD Data Setup Time 100 - - ns"; "tIDLE Idle Time before a new transmission can start 1.3 - - us" | verified |
| B4 | The Script tool's `Logic.Time` object has `Position.value` (script.html lists "`.Time` `.Position.value` `.Base.value` `.Samples.value` `.Rate.value`"); the Logic Analyzer's help says "Position: adjusts the horizontal trigger position." Not in the help, measured on the bench 2026-12-25: the value is the time of the middle of the buffer from the trigger, in seconds (0.0013884 s with 32768 samples at 10 MS/s put the first sample 249.9 us before the trigger) | `tools/wf_capture_buf.sh` (`KEYER_WF_PRE_US`) | SR4; `captures/wf/cat_seven_segment.status`, `.csv` of 2026-12-25 23:3x |

## Order 1: `ir_rc6` (IR RC-6)

Every source below was fetched with curl on 2026-12-16 into `fetch/`; the
sha256 prefix is of the file as fetched. Philips's own RC-6 specification
is not public (SK1.1 says so in effect: "its original definition is many
pages long", and only a summary is given); no copy could be fetched, so
the rows below rest on a manufacturer's application note (SK1.2), a
receiver maker's datasheets (SK1.3, SK1.4) and the classic reference page
(SK1.1), which agree with each other.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK1.1 | SB-Projects, "Philips RC-6 Protocol" (last updated 17 July 2025) | https://www.sbprojects.net/knowledge/ir/rc6.php | 8ed9aed80b7a6e33 | fetched 2026-12-16 |
| SK1.2 | Renesas application note R01AN5657EJ0101 Rev. 1.01, "RL78/G23 Remote Control Signal Reception (RC-6 Format)" | https://www.renesas.com/en/document/apn/rl78g23-remote-control-signal-reception-rc-6-format | 80d7e572008e3a63 | fetched 2026-12-16 |
| SK1.3 | Vishay, "Data Formats for IR Remote Control", document 80071 Rev. 2.3 | https://www.vishay.com/docs/80071/dataform.pdf | e98baa276bf55d63 | fetched 2026-12-16 |
| SK1.4 | Vishay, TSOP48.. IR receiver datasheet (document 82459) | https://www.vishay.com/docs/82459/tsop48.pdf | 605ae30145061a18 | fetched 2026-12-16 |
| SK1.5 | sigrok `ir_rc6` decoder at the pinned commit 71f4514 (`pd.py`, local copy, not fetched this session) | ~/.cache/keyer-sigrok/71f4514/ir_rc6/pd.py | 3a01c310980e4f19 | pinned copy (scripts/sigrok_decoders.sh) |

The decoder names no reference of its own; sigrok's wiki page for it
(https://sigrok.org/wiki/Protocol_decoder:Ir_rc6 and two spellings) returned
404 on 2026-12-16.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K1.1 | RC-6 is a Philips protocol, bi-phase (Manchester) coded | TASK.md "Protocol" | SK1.1 | "Bi-phase coding (aka Manchester coding)." | verified |
| K1.2 | The carrier is 36 kHz | TASK.md "Pins", judge `pm.CARRIER_HZ`, carrier checks | SK1.1; SK1.4 (36 kHz receiver marked for RC-6) | "RC-6 signals are modulated on a 36 kHz Infra Red carrier." | verified |
| K1.3 | The unit 1t is 16 carrier periods, 444 us | TASK.md "Rate", judge `T_S`, grid check, model `T_S` | SK1.1; SK1.2 ("1T = 444 μs") | "The main timing unit is 1t, which is 16 times the carrier period" | verified |
| K1.4 | Leader: mark 6t, space 2t | TASK.md "Frame", model `receive`, judge `model_edges` | SK1.1; SK1.2 ("leader symbol (6T+2T)") | "leader pulse, which has a mark time of 6t (2.666ms) and a space time of 2t" | verified |
| K1.5 | A normal bit is 1t + 1t; "1" is mark then space, "0" space then mark | TASK.md "Frame", model `cells_to_frame` | SK1.1 | "If the symbol is a "1" the first half of the bit time is a mark" | verified |
| K1.6 | Header: start bit always 1, then mode bits mb2..mb0 = 000 for mode 0 | TASK.md "Frame", model | SK1.1; SK1.2 ("mode bits (1T+1T) x3 "000" (Mode 0)") | "This leader symbol is followed by a start bit SB which always has the value" | verified |
| K1.7 | The trailer bit is 2t + 2t and is the toggle bit; it starts at 0 and inverts at each new key press | TASK.md "Host interface", judge `frames()` | SK1.1; SK1.2 | SK1.2: "trailer bit (2T+2T) Inverted at each key entry with initial value "0"" | verified |
| K1.8 | Mode 0: 8-bit address (control field) then 8-bit command (information field), msb first | TASK.md "Frame", model | SK1.1; SK1.2 ("First 8 bits: Address", "Second 8 bits: Command") | "The msb is transmitted first." | verified |
| K1.9 | Signal-free time after a frame: 6t | TASK.md "Timing" (the judge asks for more, report.md) | SK1.1 | "The signal free time is set to 6t, which is 2.666ms." | verified |
| K1.10 | Carrier duty cycle 25 % to 50 % | TASK.md "Timing", judge `DUTY` | SK1.1 only | "The duty cycle of this carrier has to be between 25% and 50%." | verified (one secondary source; not in SK1.2 to SK1.4) |
| K1.11 | A receiver accepts 1T from 330 to 540 us (and 2T 710 to 1064, 6T 2131 to 3196) | report.md (why the judge's 1 % is strict, not the protocol's limit) | SK1.2 table of constants | "RC6_1T_MIN 330U Minimum time for decision as pulse width 1T" | verified |
| K1.12 | IR receivers support "RC6 mode 0"; TSOP48 lists RC5/RC6 code as preferred | report.md | SK1.3; SK1.4 | SK1.4: "RC5/RC6 code Yes Preferred" | verified |
| K1.13 | A transmitter's tolerance on t and on the carrier frequency | TASK.md "Timing" (the judge's 1 %) | none fetched | - | unverified: no source gives a transmitter tolerance; 1 % is the judge's choice |
| K1.14 | sigrok `ir_rc6` measures in half-bits of 0.889 ms / 2, finds the leader as deltas [6, 2] and closes a frame after 6 half-bits without an edge | TASK.md "Timing", judge `GAP_MIN_T`, report.md | SK1.5 | "One bit: 0.889ms (one half low, one half high)." | verified (code read) |

## Order 2: `flexray` (FlexRay)

Fetched with curl on 2026-12-16 by the judge writer (the copies are not committed).
Line numbers refer to the `pdftotext -layout` text of each PDF (kept next
to it as `.txt`).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK2.1 | FlexRay Communications System Protocol Specification, Version 2.1 Revision A (FlexRay Consortium, 2005), a registered copy hosted by Universitat Salzburg | https://www.plus.ac.at/wp-content/uploads/2021/02/FlexRayCommunicationSystem.pdf | e92db3e5729a4e8b | fetched 2026-12-16 |
| SK2.2 | NXP TJA1080A FlexRay transceiver, product data sheet Rev. 6, 28 Nov 2012 | https://www.nxp.com/docs/en/data-sheet/TJA1080A.pdf | 4e04a086d9f14869 | fetched 2026-12-16 |
| SK2.3 | NXP AN12233, MPC5744P FlexRay Interface in Pictures, Rev. 0, May 2021 | https://www.nxp.com/docs/en/application-note/AN12233.pdf | 2a1bf95639953589 | fetched 2026-12-16 |
| SK2.4 | Freescale FTF-AUT-F0730, Automotive Networking Protocol Overview (FlexRay V3.0 enhancements), June 2010 | https://www.nxp.com/docs/en/supporting-information/WBNR_FTF10_AUT_F0730_PDF.pdf | 708474010ed26c22 | fetched 2026-12-16 |
| SK2.5 | sigrok wiki, Protocol decoder:Flexray (the decoder's own page; it names the TJA1080 as its reference) | https://sigrok.org/wiki/Protocol_decoder:Flexray | 6f4761aef265793c | fetched 2026-12-16 |
| SK2.6 | sigrok `flexray` decoder `pd.py` at the pinned commit 71f4514 (local copy) | ~/.cache/keyer-sigrok/71f4514/flexray/pd.py | 844f2b80bf7b6678 | copied 2026-12-16 |

Not fetched: the FlexRay Protocol Specification V3.0.1 (the version the
decoder cites, `pd.py` line 23) and ISO 17458-2. No public copy could be
found or resolved (svn.ipd.kit.edu did not resolve; the search found only
2.1 Rev. A). Where V3.0.1 differs from 2.1 Rev. A on a fact used here, the
row says so.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K2.1 | Bits are NRZ: the level is constant for a whole bit time; '1' is TxD HIGH, '0' is TxD LOW | TASK Wire; model `receive` | SK2.1 3.1, 3.3 | "A node shall use a non-return to zero (NRZ) signaling method" | verified |
| K2.2 | TSS: TxD LOW for gdTSSTransmitter bits | TASK Wire; timing T2 | SK2.1 3.2.1.1.1 | "a continuous LOW for a period given by the parameter gdTSSTransmitter" | verified |
| K2.3 | FSS: one HIGH bit right after the TSS | TASK Wire; model | SK2.1 3.2.1.1.2 | "The FSS shall consist of one HIGH gdBit time." | verified |
| K2.4 | BSS: HIGH then LOW before every byte, header, payload and CRC | TASK Wire; model | SK2.1 3.2.1.1.3, 3.2.1.1.6 step 6 | "BSS shall consist of one HIGH gdBit time followed by one LOW gdBit time." | verified |
| K2.5 | FES: LOW then HIGH after the last byte | TASK Wire; model | SK2.1 3.2.1.1.4 | "The FES shall consist of one LOW gdBit time followed by one HIGH" | verified |
| K2.6 | Static frame: TxEN goes HIGH at the end of the FES's second bit | TASK Timing T3 | SK2.1 3.2.1.1.4 | "set the TxEN signal to HIGH at the end of the second bit of the FES" | verified |
| K2.7 | Transmission starts by setting TxEN LOW; TxEN is HIGH when not transmitting | TASK Timing T3 | SK2.1 3.3.3 | "The transmitter shall start transmission of a CE by sending the set TxEN to LOW" | verified |
| K2.8 | gdTSSTransmitter is 3 to 5 bits at 2.5 Mbit/s (6 to 15 at 10 Mbit/s) | TASK Timing T2; `fr.TSS_MIN/MAX` | SK2.1 B.4.9 table | "gdTSSTransmitter Min[gdBit] 3 4 6" | verified (2.1A appendix table) |
| K2.9 | cChannelIdleDelimiter = 11 bits of HIGH before the channel is idle again | TASK Timing T4; `fr.CID` | SK2.1 A.1 | "cChannelIdleDelimiter Duration of the channel idle delimiter. 11 gdBit" | verified |
| K2.10 | Bit rates 2.5, 5 and 10 Mbit/s (added in V3.0) | TASK Rate | SK2.4 p.13 | "Support for 2.5 Mbit/s, 5 Mbit/s, and 10 Mbit/s" | verified from the vendor; the V3.0.1 text itself not fetched |
| K2.11 | gdBit = 400 ns at 2.5 Mbit/s (8 samples of 50 ns) | TASK Rate | SK2.3 Table 1 | "gdBit ns 400 200 100 100" | verified (vendor) |
| K2.12 | 2.1 Rev. A itself defines only 10 Mbit/s; its ranges already cover 2.5 to 10 | report doubts | SK2.1 B.1 | "Currently the only bit rate defined for FlexRay is 10 Mbit/s." | verified |
| K2.13 | Header order: reserved, payload preamble, null frame, sync, startup, ID (11), length (7), header CRC (11), cycle (6) | TASK Host; `fr.header_bytes` | SK2.1 4.2, Definition 4-10 | "Reserved T_Reserved; PPIndicator T_PPIndicator; NFIndicator T_NFIndicator;" | verified |
| K2.14 | Every field is sent most significant bit first; payload bytes MSB first | TASK Wire | SK2.1 4.2.6, 4.3 | "the most significant bit of the frame ID is transmitted first" | verified |
| K2.15 | The transmitting node sets the reserved bit to 0 | TASK Host; model check | SK2.1 4.2.1 | "A transmitting node shall set the reserved bit to logical '0'." | verified |
| K2.16 | Null frame indicator 1 means the payload carries data | judge frames (NF = 1) | SK2.1 4.2.3 | "If the bit is set to one data is present in the payload segment" | verified |
| K2.17 | A startup frame must also be a sync frame | judge frames; model check | SK2.1 4.2.5 | "a frame with the startup frame indicator set to one shall also have the sync" | verified |
| K2.18 | Frame ID 1 to 2047; 0 is invalid | judge frames; model check | SK2.1 4.2.6 | "The frame ID 0 is an invalid frame ID" | verified |
| K2.19 | Payload length is in two-byte words, 0 to 127 | TASK Host | SK2.1 4.2.7, A.1 | "setting it to the number of payload data bytes divided by two" | verified |
| K2.20 | Header CRC: 11 bits over sync, startup, ID, length; polynomial 0x385, init 0x01A | judge host bytes; model | SK2.1 4.2.8, 4.5.2 | "computed over the sync frame indicator, the startup frame indicator, the frame ID" | verified |
| K2.21 | The transmitting controller does not compute the header CRC; it is configured (by the host) | TASK Host (the host supplies it) | SK2.1 4.2.8 | "The CC shall not calculate the header CRC for a transmitted frame." | verified |
| K2.22 | Frame CRC: 24 bits, polynomial 0x5D6DCB, init 0xFEDCBA on channel A, over every header and payload bit from the reserved bit | TASK Wire; model | SK2.1 4.4 | "use the initialization vector 0xFEDCBA for frames sent on channel A" | verified |
| K2.23 | CRC register algorithm: next = bit XOR register MSB; shift left; XOR polynomial if next | model `crc` | SK2.1 4.5.1 | "vCrcNext = vNextBit EXOR vCrcReg(vCrcSize - 1);" | verified |
| K2.24 | Cycle count is 0 to 63 | judge frames | SK2.1 4.2.9, A.1 | "cCycleCountMax Maximum cycle counter value in a cluster. 63" | verified |
| K2.25 | Clock tolerance cClockDeviationMax is 1500 ppm | report (tolerances) | SK2.1 A.1 | "Maximum clock frequency deviation, equivalent to 1500 ppm" | verified |
| K2.26 | TJA1080A TXEN: HIGH disables the transmitter; with TXEN LOW the bus follows TXD | TASK Pins; judge `rxd_edges` | SK2.2 Table 2, Table 8 | "transmitter enable input; when HIGH transmitter disabled" | verified |
| K2.27 | TJA1080A RXD is HIGH while the bus is idle | judge `rxd_edges` | SK2.2 6.1.3 | "pin RXD is switched to HIGH or stays HIGH" | verified |
| K2.28 | The sigrok decoder reads the logic-level RxD of a transceiver such as the TJA1080 | judge (decodes RxD) | SK2.5 | "can decode the FlexRay signal from a TTL level FlexRay transceiver" | verified |
| K2.29 | The decoder takes bitrate 10000000, 5000000 or 2500000 and channel A or B; it samples at 50% of a bit, re-syncs on falling edges, and does not check TSS length, BSS after the first, FES, or idle | judge options; Timing | SK2.6 | "'values': (10000000, 5000000, 2500000)" | verified (read at the pinned commit) |
| K2.30 | Frame length in bits: TSS + FSS + 80 + 20 per payload word + FES | judge `frame_cycles` | SK2.1 B.4.9 [9] | "aFrameLength[gdBit] = gdTSSTransmitter[gdBit] + cdFSS[gdBit] + 80 gdBit +" | verified |
| K2.31 | Channel B uses init 0xABCDEF (not used: the judge is channel A) | - | SK2.1 4.4 | "use the initialization vector 0xABCDEF for frames sent on channel B" | verified |

## Order 3: `sle44xx` (SLE44xx memory card)

Copies are in `fetch/`. Quotes are at most 15 words. Page numbers are the
data sheet's printed page numbers.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK3.1 | Siemens, *ICs for Chip Cards: Intelligent 256-Byte EEPROM SLE 4432/SLE 4442*, Data Sheet 07.95 (35 pages; `fetch/DS_sle4432_42_0795.pdf`, text in `fetch/ds.txt`). The link on the sigrok wiki now serves a parked-domain page; the copy is the Internet Archive's capture of 2009-05-20 of that same URL (the captures listed from 2004 to 2018 all have the same content digest). | http://www.smartcardsupply.com/PDF/DS_sle4432_42_0795.pdf via http://web.archive.org/web/20090520164349id_/http://www.smartcardsupply.com:80/PDF/DS_sle4432_42_0795.pdf | 3a01185d3a113d83 | fetched 2026-12-16 |
| SK3.2 | sigrok wiki, *Protocol decoder:Sle44xx* (revision 15447): names the decoder's references (SK3.1 and SK3.3) and shows example output (`fetch/sigrok_wiki_sle44xx.html`) | https://sigrok.org/wiki/Protocol_decoder:Sle44xx | 156233572f138039 | fetched 2026-12-16 |
| SK3.3 | Hackaday, *How-to: Read a FedEx Kinko's smart card (SLE4442)*, 2008 (the wiki's second reference; secondary, no fact taken from it) (`fetch/hackaday_sle4442.html`) | https://hackaday.com/2008/11/25/how-to-read-a-fedex-kinkos-smart-card-sle4442/ | 6b53bdd07daa0127 | fetched 2026-12-16 |
| SK3.4 | sigrok decoder `sle44xx` at the pinned commit 71f4514, `pd.py` (local copy from scripts/sigrok_decoders.sh, not fetched in this session) | ~/.cache/keyer-sigrok/71f4514/sle44xx/pd.py | 3214d57b7cfa2356 | read 2026-12-16 |

Not fetched: ISO/IEC 7816-3 and 7816-10 (the ATR and the "S = A"
synchronous protocol type the data sheet cites); both are sold, not
published. Nothing here depends on them: every rule used is in SK3.1.

### Facts

| id | fact | used at | source | quote | status |
|---|---|---|---|---|---|
| K3.1 | The card's I/O is a bidirectional open-drain line; the reader supplies the pull-up. RST and CLK are card inputs. | TASK pins; judge `Drive` (never drives high); reader drives I/O open drain | SK3.1 p. 6 pin table, p. 9 note | "The I/O pin is open drain and therefore requires an external pull up resistor" | verified |
| K3.2 | Every change on I/O is started by a falling CLK edge; data is read while CLK is high. | TASK; `timing_faults` (no card change while CLK is high); reader samples at the rising edge | SK3.1 p. 9, fig. 3 | "All data changes on I/O are initiated by the falling edge on CLK." | verified |
| K3.3 | Reset and ATR: RST high with one CLK pulse resets the address counter; when RST falls the card puts bit 0 (LSB) of byte 0 on I/O; 31 more pulses read out bytes 0 to 3, LSB first; the 33rd pulse (counting the one under RST) releases I/O. A reset may come at any time. | TASK host interface and ATR; reader `_reset`; `decode_wire`; judge `Card` | SK3.1 p. 10, fig. 2, fig. 14 | "The 33rd clock pulse switches I/O to high impedance Z" | verified |
| K3.4 | Command: START (I/O falls while CLK is high), 3 bytes control, address, data, each LSB first, then one more clock pulse, then STOP (I/O rises while CLK is high). Figures 3, 5, 7: the reader holds I/O low through the extra pulse and the STOP pulse is clock 0 of the next mode. | TASK; reader `_command`; `decode_wire` | SK3.1 p. 10, p. 12, fig. 3, fig. 15 | "Start condition: Falling edge on I/O during CLK in level H" | verified |
| K3.5 | Outgoing data mode: the first bit is valid after the first falling CLK edge (that of the STOP pulse); after the last bit one more pulse releases I/O. START and STOP are ignored in this mode. | TASK; reader `_outgoing`; `Card` | SK3.1 p. 11, fig. 3, fig. 16 | "The first bit becomes valid on I/O after the first falling edge on CLK." | verified |
| K3.6 | Processing mode: the card pulls I/O low after the first falling CLK edge (that of the STOP pulse) and the reader clocks until I/O is released. Erase and write takes m = 255 pulses, write or erase alone 124 (fig. 7: pulses 0 to 254; fig. 8: 0 to 123). | TASK (m from the host, released after the falling edge of pulse m-1); reader `_processing`; `Card` | SK3.1 p. 11, p. 16, fig. 7, fig. 8, fig. 17 | "The IC has to be clocked continuously until I/O ... is set to high impedance" | verified |
| K3.7 | Break: RST high while CLK is low aborts any operation and releases I/O; RST must stay high at least 5 us (t18). | TASK; reader `_break` (8 us); plan (a break after a partial ATR and one during processing) | SK3.1 p. 23 section 2.6, fig. 18, p. 28 | "If RST is set to high during CLK in state L any operation is aborted" | verified |
| K3.8 | The card's response times, each at most 2.5 us: RST low to I/O valid (t13), CLK low to I/O valid (t17, t7, t8), CLK low to I/O clear (t9); RST high to I/O clear (t19, break) is printed as 2.5 us in the *min* column and is read here as a maximum like the others (fig. 18 draws it as a delay to the release). | TASK tolerances; judge `T_VALID_NS`, `timing_faults` | SK3.1 p. 28 AC table | "CLK Low to I/O Valid time t17 2.5 µs" | verified; t19's column is an interpretation |
| K3.9 | CLK frequency 7 to 50 kHz; CLK high time t15 and low time t16 at least 9 us each. | TASK rate; reader half periods 9.5 to 11.5 us high, 10.5 to 12.5 us low; one stretch 2.5 times slower | SK3.1 p. 28 AC table | "CLK Frequency fCLK 7 50 kHz" | verified |
| K3.10 | Reader timing: I/O high at least 10 us before START (t1); START and STOP edges at least 4 us after CLK rises (t2, t6) and CLK high at least 4 us after START (t3); data set up 1 us before CLK rises (t4) and held 1 us after it falls (t5); RST high 4 us before the reset pulse (t10), held 4 us after it (t11), RST high 20 to 50 us in all (t12); 4 us from RST low to the next pulse (t14). | reader `_reset`, `_command`; TASK (what the reader does) | SK3.1 p. 28 AC table, fig. 14, fig. 15 | "I/O Setup to CLK High time t4 1 µs" | verified |
| K3.11 | Commands: 30h read main memory from address N to the end (m = (256 - N) x 8 + 1 pulses); 34h read protection memory and 31h read security memory, 32 pulses and one more; 38h update main memory, 3Ch write protection memory, 39h update security memory, 33h compare verification data: processing. | TASK command table; plan; `decode_wire`, `Card` | SK3.1 p. 13 tables 1 and 2, p. 14, 15, 19 | "The number of clocks is m = (256 – N) × 8 + 1." | verified |
| K3.12 | ATR of a Structure 1 card: H1 = 1010 0010 (A2h, 2-wire bus protocol, general purpose), H2 = 0001 0011 (13h, 256 units of 8 bits, read to end), H3 = 0001 0000 (10h), H4 = 1001 0001 (91h). | judge `ATR` (A2 13 10 91); TASK example | SK3.1 p. 25 fig. 13 (bit fields read from the figure); SK3.2 example output shows the same bytes at address 00 | "Answer-to-Reset for Synchronous Transmission Coding of Structure 1" | verified (from the figure's bits) |
| K3.13 | Power-on reset time at most 100 us (tPOR): the reader waits that long before the first reset. | reader `lead_ns` = 100 us; TASK | SK3.1 p. 28 AC table | "Power on reset time tPOR 100 µs" | verified |
| K3.14 | The pinned decoder samples I/O at the rising CLK edge (bits LSB first), takes START/STOP only outside outgoing data and processing, ends an outgoing read after 256 - N bytes (30h) or 4 bytes (31h, 34h), ends processing when I/O is high and counts the release as one more clock (m + 1 clocks in its annotation; measured on the judge's own waveform), and flushes a partial ATR, read or processing at the next RST rise. Its row names are `Symbols`, `Fields`, `Operations`. It has no warning or error annotation. | judge `sigrok_problems` expectations | SK3.4 `decode()`, `handle_data_bit()`, `command_check()`; measured 2026-12-16 | "{Pin.RST: 'l', Pin.CLK: 'r'}," | verified (source read, behaviour measured) |

## Order 4: `tdm_audio` (TDM audio)

Every source was fetched with curl into `fetch/` on 2026-12-16 (the PDFs
also as `pdftotext -layout` text next to them). There is no TDM standard:
TDM ("DSP mode") audio is defined by vendors' datasheets, so the sources
are three TI datasheets (a TDM transmitter, a TDM receiver, a TDM DAC) and
the decoder itself.

### Sources

| id | document | URL | sha256 (first 16) | fetched |
|---|---|---|---|---|
| SK4.1 | libsigrokdecode `decoders/tdm_audio/pd.py` at the pinned commit 71f4514 (identical to `~/.cache/keyer-sigrok/71f4514/tdm_audio/pd.py`, checked with `cmp`) | https://github.com/sigrokproject/libsigrokdecode/raw/71f4514/decoders/tdm_audio/pd.py | 0f3432cf88e16c02 | fetched 2026-12-16 |
| SK4.2 | TI TLV320ADC5140 datasheet, SBAS892A (July 2019, rev. October 2019): quad-channel ADC with a TDM/I2S/LJ output | https://www.ti.com/lit/ds/symlink/tlv320adc5140.pdf | 9e96492341cf62de | fetched 2026-12-16 |
| SK4.3 | TI TAS2562 datasheet, SLASEI7A (October 2018, rev. December 2018): amplifier with a TDM input port | https://www.ti.com/lit/ds/symlink/tas2562.pdf | 842030389ccb5879 | fetched 2026-12-16 |
| SK4.4 | TI PCM1690 datasheet, SBAS448B (October 2008, rev. August 2015): 8-channel DAC with DSP and TDM input | https://www.ti.com/lit/ds/symlink/pcm1690.pdf | bfeb92bf38aab7d7 | fetched 2026-12-16 |
| SK4.5 | sigrok wiki, "Protocol decoder:Tdm_audio" (the decoder's only documentation link; the page does not exist: "There is currently no text in this page") | https://sigrok.org/wiki/Protocol_decoder:Tdm_audio | 0246bd359a9c040c | fetched 2026-12-16 |

The decoder (SK4.1) names no references of its own; its wiki page (SK4.5)
is empty.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K4.1 | In TDM mode a rising FSYNC starts the frame; slot 0 first, then the other slots in order | TASK frame layout; receiver model | SK4.2 section 8.3.1.2.1 | "the rising edge of FSYNC starts the data transfer with the slot 0 data first" | verified |
| K4.2 | The slot start may be offset from FSYNC by whole BCLK cycles; offset 1 starts slot 0 one BCLK later | TASK (offset 1); receiver `offset=1` | SK4.2 Table 5; SK4.3 Table 21 (RX_OFFSET, default 1) | "Slot start is offset by one BCLK cycle, as compared to standard protocol timing." | verified |
| K4.3 | FSYNC may be a pulse one BCLK cycle wide | TASK (one-bit FSYNC) | SK4.2 section 8.3.1.2.1 | "The device supports FSYNC as a pulse with a 1-cycle-wide bit clock" | verified |
| K4.4 | A TDM receiver captures FSYNC and data on a chosen BCLK edge, rising by default | TASK (capture on rising); decoder option `edge=rising`; receiver model | SK4.3 section 8.4.1, Table 20 | "Rising edge of SBCLK (default)" | verified |
| K4.5 | The frame start polarity is selectable; low to high is one setting | TASK (FSYNC active high); receiver model | SK4.3 Table 19 | "Low to High on FSYNC" | verified |
| K4.6 | fs = 8 kHz with a BCLK to FSYNC ratio of 64 (BCLK 0.512 MHz) is a supported combination | TASK rate; `FS_HZ`, `RATIO` | SK4.2 Table 6 (row 64, column FSYNC 8 kHz) | "64 0.512 1.024 1.536 2.048 3.072" (row 64 of Table 6) | verified |
| K4.7 | A TDM receiver accepts 4 slots of 16 bits and the ratio 64 | TASK (4 slots of 16 bits); `SLOTS`, `BITS` | SK4.3 section 8.4.1 | "4 or 8 time slots at 16, 24 or 32 bits in width" | verified |
| K4.8 | The TAS2562's BCLK input runs from 0.4704 MHz, so 512 kHz is in range and 128 kHz (the bench case) is not | TASK and report (bench rate is not standard) | SK4.3 section 6.5, "SBCLK Input Frequency" row | "SBCLK Input Frequency ... TDM Operation 0.4704 24.576 MHz" | verified |
| K4.9 | Sample rates start at 8 kHz (7.35 kHz in the 44.1 kHz family); the smallest BCLK in Table 6 is 0.256 MHz | report (no standard rate below 256 kHz BCLK) | SK4.2 features, Table 6; SK4.3 section 6.5 | "ADC sample rate (fS) = 8 kHz to 768 kHz" | verified |
| K4.10 | FSYNC and data setup and hold around the capturing BCLK edge: at least 8 ns (TAS2562), 10 ns (PCM1690); BCLK high and low at least 20 ns (TAS2562) | timing check `SETUP_NS = 10`; TASK | SK4.3 section 6.7; SK4.4 section 6.10 | "DIN1/2/3/4 set-up time to BCK rising edge 10 ns" | verified |
| K4.11 | A TDM receiver tolerates at most 1 ns RMS BCLK jitter below 40 kHz without degradation | report (why the clock must sit on a timer grid) | SK4.3 section 6.5 | "RMS Jitter below 40 kHz that can be tolerated without performance degradation" | verified |
| K4.12 | Audio data are MSB first, two's complement, so digital silence is 0 | TASK (sample bytes, silence = 0x0000) | SK4.4 section 7.1 (Overview) | "Audio data format: MSB first, twos complement" | verified |
| K4.13 | A transmitter launches FSYNC and data on one BCLK edge (the receiver captures on the other); BCLK polarity is selectable | TASK (change while BCLK is low) | SK4.2 section 8.3.1.2.1, BCLK_POL | "FSYNC and each data bit ... is transmitted on the rising edge of BCLK" | verified |
| K4.14 | A TDM receiver treats a halted BCLK or FSYNC as a clock error and shuts down | TASK (the clock never stops; silence frames) | SK4.3 section 8.3.11 (Faults and Status) | "Halting of SBCLK or FSYNC clocks" | verified |
| K4.15 | sigrok's `tdm_audio`: at each chosen clock edge it shifts in DATA; a FSYNC rise seen at an edge resets the slot count and discards that edge's bit, so slot 1's MSB is the next edge (offset 1); after a slot count reaches `bps` it annotates `Channel n: xxxx`; with no new FSYNC it keeps counting slots past the frame; options `bps` (default 16) and `edge`; the `channels` option is never read | TASK (offset 1, exactly 64 BCLKs a frame, decoder options); `sigrok_frames` | SK4.1 `decode()`, `start()`, `reset()` | "if frame != self.lastframe and frame == 1:" | verified |
| K4.16 | The decoder's own documentation page is empty | report | SK4.5 | "There is currently no text in this page." | verified |

### Not from a source (the judge's choices, stated as such in TASK.md)

| what | value | why |
|---|---|---|
| BCLK period tolerance | every period within 1% of 1/(64 fs) | no source gives a tolerance on fs or BCLK; 1% admits a half period rounded to the nearest cycle at 60 and 50 MHz (0.69% and 0.35% off) |
| BCLK duty | high and low each at least 40% of the period | keeps both phases several samples long in the bench's 1 MS/s recording; far above K4.10's 20 ns |
| Bench rate | `FS_HZ=2000` (BCLK 128 kHz) in `rtl_case` only | the AD3 records at 1 MS/s; no standard rate has BCLK at or below 250 kHz (K4.9), so the bench runs a slower, non-standard fs; the decoder takes any clock |
| Message spacing | a message every 4 frame times | gives silence between most messages; the check does not depend on it |

## Order 5: `wiegand` (Wiegand interface)

All files are in `fetch/` (fetched with curl on 2026-12-16 unless stated).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK5.1 | sigrok decoder `wiegand`, `pd.py` at the pinned commit 71f4514 (copy: `fetch/sigrok_wiegand_pd.py`) | `~/.cache/keyer-sigrok/71f4514/wiegand/pd.py` (local pinned checkout) | f12abac5404baeeb | copied 2026-12-16 |
| SK5.2 | Wikipedia, "Wiegand interface" (the decoder's own reference, `__init__.py`) | https://en.wikipedia.org/wiki/Wiegand_interface | 58a6839fa7586bef | fetched 2026-12-16 |
| SK5.3 | HID Global, MaxiProx Installation Guide, Part No. 5375-901 Rev E.1, March 2012 (section 4.1, Wiegand interface) | https://www.dmp.com/assets/MaxiproxInstallGuide.pdf | e3bac23c774604c7 | fetched 2026-12-16 |
| SK5.4 | HID Global, ProxPro Installation Guide, 5355A-900 Rev N.1, 2007 (sections 4.6, 8.5) | https://www.dmp.com/assets/ProxproInstallGuide.pdf | 2902517a2b302966 | fetched 2026-12-16 |
| SK5.5 | Suprema, "[BioStar 2] Configuring Pulse Width and Interval for Wiegand Input" (a panel maker's input spec, quoting SIA) | https://support.supremainc.com/en/support/solutions/articles/24000028006--biostar-2-configuring-pulse-width-and-interval-for-wiegand-input | f184e7b036914eba | fetched 2026-12-16 |
| SK5.6 | DMP, LT-1915 "Card formats compatible with DMP" (public card format table) | https://www.dmp.com/assets/LT-1915.pdf | 0fca87850bc837e1 | fetched 2026-12-16 |
| SK5.7 | SIA AC-01-1996.10, Access Control Standard Protocol for the 26-bit Wiegand Reader Interface | https://www.securityindustry.org/industry-standards/sia-ac-01-1996-10 | - | **not fetched**: 403; sold by SIA/ANSI, no free copy |

Also tried and refused (captcha pages, not bypassed): two Parallax forum
copies of Wiegand application notes; HID "Understanding Card Data Formats"
at an analog.com mirror (403).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K5.1 | With no data, both DATA0 and DATA1 are held high. | TASK (wire), judge `timing_problems`, model | SK5.2 | "When no data is being sent, both DATA0 and DATA1 are pulled up" | verified |
| K5.2 | A 0 is a low pulse on DATA0 (DATA1 stays high); a 1 is a low pulse on DATA1. | TASK, model `Receiver.sample` | SK5.2, SK5.3 | "When a 0 is sent the DATA0 wire is pulled to a low voltage" | verified |
| K5.3 | Pulse width Tpw: 30 us minimum to 50 us maximum (HID MaxiProx output). | TASK, model `TPW_*`, `rtl_case` check | SK5.3 Table 10 | "Tpw Pulse Width Time - 30uS (minimum) to 50uS (maximum)" | verified |
| K5.4 | Pulse interval Tpi: 1.8 ms minimum to 2.2 ms maximum (HID MaxiProx output). The figure does not say whether Tpi runs start to start or end to start. | TASK, model `TPI_*` | SK5.3 Table 10 | "Tpi Pulse Interval Time - 1.8mS (minimum) to 2.2mS (maximum)" | verified (definition ambiguous) |
| K5.5 | HID ProxPro defaults: pulse width 40 us, interval 2 ms. | TASK (nominal timing), judge `TPW_US`, `TPI_US` | SK5.4 section 8.5 | "Wiegand Data Pulse Widths (default) 40uS" ... "Wiegand Data Interval (default) 2mS" | verified |
| K5.6 | Reader data outputs are open collector; the high level comes from a pull-up (the reader's own 1 k to 5 V, or the panel's bias). | TASK (open drain), judge OD check | SK5.3 section 1, SK5.4 section 4.6 | "Configurable open collector data outputs provide the data to the Host" | verified |
| K5.7 | 26-bit format: first bit even parity over the first 12 code bits; last bit odd parity over the last 12 code bits; 8-bit facility code, 16-bit ID. | TASK (example frame), model `make26`, `parity26_ok` | SK5.3 section 4.1.1, SK5.2 | "even parity calculated over the first 12 code bits" | verified |
| K5.8 | Formats vary in length; most are under 37 bits. | TASK (1 to 64 bits), report | SK5.2 | "most Wiegand formats used in physical access control are less than 37 bits" | verified |
| K5.9 | Data output levels: Voh 3.5 to 5.5 V, Vol 0 to 0.5 V. | report (doubts) | SK5.3 Table 9 | "Voh 3.5V 5.5V" | verified |
| K5.10 | SIA AC-01 limits: Tpw 20 to 100 us, Tpi 200 us to 20 ms. | report only | SK5.5 (quotes SIA; SK5.7 not fetched) | "Width: 20us ~ 100us Interval: 200us ~ 20ms (20000us)" | **unverified** for the SIA standard (verified only as Suprema's input range) |
| K5.11 | sigrok's decoder: options `active` (low/high) and `bitwidth_ms` (1, 2, 4, 8, 16, 32). A pulse starting within `bitwidth_ms` of the previous pulse's start continues the frame; once `bitwidth_ms` passes with both lines inactive the frame ends; both lines active is `invalid`. | TASK (interval and gap), judge `STACK` | SK5.1 | "# Set a timeout so that the final bit ends." | verified (and tried on the judge's waveform, see report) |
| K5.12 | sigrok's decoder annotates each frame as "N bits b1b2...", one bit per character, in wire order. | judge `decoded` | SK5.1 | "'%d bits %s' % (len(self._bits), accum_bits)" | verified |
| K5.13 | HID 26-bit format is H10301; site code at bit 1, 8 bits long. | model `make26` (cross-check) | SK5.6 | "H10301 26 BIT 26 1 8" | verified |

## Order 6: `mdio` (MDIO)

Copies in `fetch/` (the `.txt` files are `pdftotext -layout` of the PDFs).
IEEE 802.3 itself (clause 22, where MDIO is defined) was not fetched: IEEE
gives it free only to registered users through its GET program, so curl
cannot get it. Every protocol fact below comes from two PHY datasheets that
state clause-22 compliance and restate the clause's frame and timing.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK6.1 | Microchip LAN8720A/LAN8720AI datasheet, DS00002165B (2016) | https://ww1.microchip.com/downloads/en/DeviceDoc/00002165B.pdf | a7c18ff064f5e520 | fetched 2026-12-16 |
| SK6.2 | TI DP83848C/I/VYB/YB datasheet, SNLS266E (rev. March 2015) | https://www.ti.com/lit/ds/symlink/dp83848c.pdf | 26f73bda03a2f5db | fetched 2026-12-16 |
| SK6.3 | sigrok wiki, "Protocol decoder:Mdio" (the decoder's own page) | https://sigrok.org/wiki/Protocol_decoder:Mdio | c2d74b58c849adb8 | fetched 2026-12-16 |
| SK6.4 | Wikipedia, "Management Data Input/Output" (linked from SK6.3; secondary, used for nothing the datasheets do not state) | https://en.wikipedia.org/wiki/Management_Data_Input/Output | 888e71df6eb7d081 | fetched 2026-12-16 |
| SK6.5 | sigrok decoder `mdio`, `pd.py` at the pinned commit 71f4514 (local copy `~/.cache/keyer-sigrok/71f4514/mdio/pd.py`) | libsigrokdecode `decoders/mdio` | 16fafb149aec94be | read 2026-12-16 |
| SK6.6 | IEEE Std 802.3, clause 22 | https://standards.ieee.org (IEEE GET program, login) | - | not fetched |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K6.1 | A frame starts with a preamble of 32 ones on MDIO | TASK frame; judge `sta_bits` | SK6.2 6.4.3.2; SK6.1 Fig. 3-5 | "sends a sequence of 32 contiguous logic ones on MDIO" | verified |
| K6.2 | Frame after the preamble: ST `01`, OP `10` read / `01` write, 5-bit PHY address, 5-bit register address, 2 turnaround bits, 16 data bits | TASK frame; judge `sta_bits` | SK6.2 Table 6-4 | "Read Operation <idle><01><10><AAAAA><RRRRR><Z0><xxxx xxxx xxxx xxxx><idle>" | verified |
| K6.3 | Every field is sent most significant bit first (A4..A0, R4..R0, D15..D0) | TASK frame; judge `sta_bits` | SK6.1 Fig. 3-5, 3-6 | "A4 A3 A2 A1 A0 R4 R3 R2 R1 R0 ... D15 D14 ... D1 D0" | verified |
| K6.4 | Turnaround: in a read nobody drives the first TA bit and the PHY drives 0 in the second; in a write the STA sends `10` | TASK turnaround; judge windows, `sta_bits` | SK6.2 6.4.3.2 | "no device shall actively drive the MDIO signal during the first bit of Turnaround" | verified |
| K6.5 | MDIO is latched on the rising edge of MDC | TASK; judge timing check | SK6.1 3.5 | "The data on the MDIO line is latched on the rising edge of the MDC." | verified |
| K6.6 | MDC is aperiodic: at least 160 ns between edges, period at least 400 ns, no maximum | TASK rate; judge `MDC_HZ`, `RTL_MDC_HZ` | SK6.1 3.5, Table 5-12 | "The minimum time between edges of the MDC is 160 ns. There is no maximum" | verified |
| K6.7 | PHY output on MDIO is valid at most 300 ns after MDC rises (tval), held at least 0 ns (tohold) | TASK tolerances; judge `T_VAL_NS`, `timing_faults` | SK6.1 Table 5-12 | "MDIO (read from PHY) output valid from rising edge of MDC ... 300 ns" | verified |
| K6.8 | STA data into the PHY: setup 10 ns and hold 10 ns around MDC rising | TASK (the judge's STA changes MDIO at MDC falling, 200 ns either side) | SK6.1 Table 5-12 | "MDIO (write to PHY) setup time to rising edge of MDC 10" | verified |
| K6.9 | MDIO has a pull-up that holds it high in idle and turnaround | TASK pins (open drain on uio4) | SK6.2 6.4.3.2 | "The MDIO pin requires a pullup resistor (1.5 kΩ) which, during IDLE and turnaround" | verified |
| K6.10 | Up to 32 devices share MDIO; a PHY answers only frames carrying its own address | TASK (writes to other addresses ignored); judge clash check | SK6.2 6.4.3.2; SK6.1 3.7.1 | "When a match is recognized, the PHY responds to that particular frame." | verified |
| K6.11 | sigrok's `mdio` samples MDIO at the sample where MDC rises; fewer than 32 preamble ones is a "SHORT PREAMBLE" error; a turnaround bit of the wrong level is a "TA invalid" error and the decode is marked ERROR | TASK what the judge does; judge `decoded` | SK6.5 `decode`, `state_PRE`, `state_TA` | "pins = self.wait({0: 'r'})" | verified (code) |
| K6.12 | The decoder's page: MDC at most 2.5 MHz, can be as slow as wanted, need not be stable | TASK rate (250 kHz in the RTL case) | SK6.3 | "can be as slow as you want and doesn't need to be a stable frequency" | verified (decoder's own reference) |
| K6.13 | The PHY releases MDIO within 300 ns after the MDC rise that samples D0 | TASK tolerances; judge windows | none: the judge applies tval (K6.7) to the release | - | unverified (judge's reading) |
| K6.14 | IEEE 802.3 clause 22 states K6.1 to K6.10 itself | - | SK6.6 | - | unverified (not fetched; the datasheets claim compliance) |

## Order 7: `onewire_link` (1-Wire link layer)

Rows for `docs/FACTS_PROTOCOLS.md`. Copies are in `fetch/` (text extracts
`*.txt` made with `pdftotext -layout` and an HTML tag strip).

### Sources

| Id | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SK7.1 | Maxim DS18B20 data sheet, "Programmable Resolution 1-Wire Digital Thermometer", REV 042208 (Adafruit's copy of the manufacturer's PDF; analog.com timed out from curl, see report.md) | https://cdn-shop.adafruit.com/datasheets/DS18B20.pdf | 39d191cd1fb657e4 | fetched 2026-12-16 |
| SK7.2 | Maxim application note 126, "1-Wire Communication Through Software" (Wayback Machine capture of 2022-01-20 of maximintegrated.com) | https://web.archive.org/web/20220120041217id_/https://www.maximintegrated.com/en/design/technical-documents/app-notes/1/126.html | 4da34f171f0a2bfe | fetched 2026-12-16 |
| SK7.3 | Maxim application note 937, "Book of iButton Standards" (Wayback Machine capture of 2019-02-24 of pdfserv.maximintegrated.com) | https://web.archive.org/web/20190224184136id_/https://pdfserv.maximintegrated.com/en/an/AN937.pdf | 0411151f4c64da0f | fetched 2026-12-16 |
| SK7.4 | sigrok `onewire_link` decoder at the pinned commit 71f4514 (`pd.py`; local cache of `scripts/sigrok_decoders.sh`) | ~/.cache/keyer-sigrok/71f4514/onewire_link/pd.py | 2ee6b9501aeb015e | copied 2026-12-16 |

### Facts

| Id | Fact | Used at | Source | Quote (at most 15 words) | Status |
|---|---|---|---|---|---|
| K7.1 | The bus idles high through a pull-up; each device's port is open drain. | TASK.md (pin, OD mode); judge `Master.drive_high` | SK7.1 p.9 | "the DQ pin) is open drain" / "the idle state for the 1-Wire bus is high" | verified |
| K7.2 | Data and commands are sent least significant bit first. | TASK.md; judge `bits_lsb` | SK7.1 p.9 | "All data and commands are transmitted least significant bit first over the 1-Wire bus." | verified |
| K7.3 | Reset: master low at least 480 us (tRSTL), then receive at least 480 us (tRSTH). | TASK.md; judge `H`, `I + J` | SK7.1 p.15, table p.20 | "transmits (TX) the reset pulse by pulling the 1-Wire bus low for a minimum of 480µs" | verified |
| K7.4 | Presence: device waits 15 to 60 us after the rising edge, then pulls low 60 to 240 us; nominal 30 and 120 us. | TASK.md; judge `PDH_*`, `PDL_*`, `model_edges` | SK7.1 p.15; SK7.3 ch.4 | "waits 15µs to 60µs" / "nominal values are 30 µs for tPDH and 120 µs for tPDL" | verified |
| K7.5 | Slots start at the master's falling edge, last 60 to 120 us, at least 1 us recovery; write-1 low 1 to 15 us, write-0 low 60 to 120 us. | TASK.md; judge master | SK7.1 p.15 and table; SK7.3 fig. 4-1, 4-2 | "All write time slots must be a minimum of 60µs in duration" | verified |
| K7.6 | The device samples a write slot 15 to 60 us after the falling edge, nominally 30 us. | TASK.md (step 2) | SK7.1 p.16; SK7.3 ch.4 | "samples the 1-Wire bus during a window that lasts from 15µs to 60µs" | verified |
| K7.7 | Read slot: master low at least 1 us then releases; a 0 is held low; data valid 15 us after the falling edge (tRDV). | TASK.md; judge `RD0_MIN`, master sample at A + E | SK7.1 p.16-17 | "data from the DS18B20 is valid for 15µs after the falling edge" | verified |
| K7.8 | After tRDV the device releases within tRELEASE 0 to 45 us (nominal 15), by the end of the slot. | TASK.md; judge `RD0_MAX` = 60 us | SK7.3 ch.4 fig. 4-3; SK7.1 p.16 | "tRELEASE may vary from 0 to 45 µs; its nominal value is 15 µs" | verified |
| K7.9 | A low longer than 480 us resets all devices; a slot's active low is limited to 120 us. | TASK.md (reset threshold, stray slot) | SK7.1 p.9; SK7.3 ch.4 | "If the bus is held low for more than 480µs, all components on the bus will be reset." | verified |
| K7.10 | AN126 standard-speed master timing (us): A 6, B 64, C 60, D 10, E 9, F 55, G 0, H 480, I 70, J 410. | TASK.md; judge `A`..`J` (H, J changed per K7.12) | SK7.2 table 2, example 2 | "Drive bus low, delay A Release bus, delay E Sample bus" | verified |
| K7.11 | ROM commands 0x3C (Overdrive Skip ROM) and 0x69 (Overdrive Match ROM) select overdrive. | TASK.md; judge `OVERDRIVE_ROM` | SK7.3 ch.5 | "OVERDRIVE SKIP ROM code 3CH" / "OVERDRIVE MATCH ROM code 69H" | verified |
| K7.12 | The decoder: reset at low >= 480 us; slot low < 15 us is 1, else 0 below 120 us; presence must fall < 60 us after the reset rise (a fall at exactly 60 us gives "Presence: false"); warnings for PDH < 15, PDL outside 60 to 240, slot < 60 us, recovery < 1 us; first byte 0x3C/0x69 switches it to overdrive timing; the first slot must come more than 481 us after the reset rise (AN126's exact 480 loses the first bit, tried 2026-12-16). | TASK.md; judge `H`, `J`, `PDH_MAX` | SK7.4 (`timing` table, `decode()`) and trials on the judge's own waveform | "if self.matched[0] and not self.matched[1]:" | verified (source and trial) |

## Order 8: `swim` (STM8 SWIM)

All fetched 2026-12-16 with curl into `fetch/` (the PDFs, plus `pdftotext -layout` copies).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK8.1 | ST UM0470 "STM8 SWIM communication protocol and debug module", DocID14024 Rev 4 (August 2016), `fetch/um0470.pdf` | https://www.st.com/resource/en/user_manual/um0470-stm8-swim-communication-protocol-and-debug-module-stmicroelectronics.pdf | abe08511d04706e0 | fetched 2026-12-16 |
| SK8.2 | ST DS6120 Rev 15 (September 2024), STM8S103F2/F3/K3 datasheet, `fetch/stm8s103f3.pdf` | https://www.st.com/resource/en/datasheet/stm8s103f3.pdf | a76d5daacf237b29 | fetched 2026-12-16 |
| SK8.3 | sigrok `swim` decoder at the pinned commit 71f4514, `~/.cache/keyer-sigrok/71f4514/swim/pd.py` (its only reference is UM0470) | libsigrokdecode, decoders/swim/pd.py | d5ed64c70e962739 | read 2026-12-16 (pinned copy, not refetched) |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K8.1 | SWIM is one open-drain, bidirectional, asynchronous line | TASK pins; judge `drove_high` | SK8.1 sec. 2 | "asynchronous, high sink (8 mA), open-drain, bidirectional communication" | verified |
| K8.2 | The line has an external pull-up; the pin is pseudo open drain while communicating | TASK pins; Rig pull-up | SK8.1 sec. 3.9 | "the SWIM pin will be in pseudo-open drain configuration" | verified |
| K8.3 | Entry starts with the pin forced low for 16 us | TASK entry; `Host.entry` | SK8.1 sec. 3.2 item 1 | "the SWIM pin must be forced low during a period of 16 µs" | verified |
| K8.4 | Then four pulses at 1 kHz and four at 2 kHz; the ratio is detected; starts and ends at 1 (Figure 5: 1 ms and 500 us periods, rising edge to rising edge) | TASK entry; `Host.entry`, wrong entry in `protocol_script` | SK8.1 sec. 3.2 item 2, Figure 5 | "four pulses at 1 kHz followed by four pulses at 2 kHz" | verified |
| K8.5 | After entry the device sends a synchronization frame: 128 SWIM clocks low | TASK sync; `SYNC`, `timing_problems` | SK8.1 sec. 3.2 item 4 | "a synchronization frame of 128 x SWIM clocks periods with the SWIM line at 0" | verified |
| K8.6 | SWIM clock is HSI/2 = 8 MHz (HSI = 16 MHz), low speed format | TASK rate; `F_SWIM` | SK8.1 sec. 3.2 item 8 | "SWIM clock is at HSI/2 = 8 Mhz" | verified |
| K8.7 | Low speed bit: 22 SWIM clocks; '1' = 2 low + 20 high, '0' = 20 low + 2 high | TASK bits; `BIT`, Host and Target bits | SK8.1 sec. 3.3.2 | "1 bit is generated with twenty-two SWIM clock pulses." | verified |
| K8.8 | Receiver reads '1' when low for at most 8 samples, '0' for 9 or more | TASK bits; `THRESH` | SK8.1 sec. 3.3.2 | "'1' when the number of consecutive samples at '0' is less or equal to 8" | verified |
| K8.9 | Frames: header bit ('0' host, '1' device), MSB first, parity = XOR of the data bits, then the receiver's ack ('1') or NACK ('0') on a parity error or when not ready | TASK frames; Host, Target, `test_swim_protocol` | SK8.1 sec. 3.4, Figures 8-9 | "The receiver must send the not-acknowledge value if it has detected a parity error" | verified |
| K8.10 | Table 3, "Timings for HSI = 10 MHz" (100 ns sampling): low speed tb0 1.6 to 2.4 us, tb1 150 to 250 ns; inter-bit time > 0, inter-frame time >= 0 | TASK target limits; `TB1`, `TB0` | SK8.1 sec. 3.9 Table 3 | "Low speed: Tb1 ... 150 ns 250 ns" | verified; scaling to the SWIM clock (1.5-2.5 and 16-24 clocks) is the judge's inference |
| K8.11 | The line must be released at least 300 ns after the sync before communication starts | TASK sync; `READY_NS` | SK8.1 sec. 3.2 item 5 | "ready for communication (at least 300 ns)" | verified |
| K8.12 | Communication reset: the host holds the line low 128 SWIM clocks; a low longer than 64 clocks resets the SWIM, which answers with a sync frame | TASK reset; `RESET`, `protocol_script` | SK8.1 sec. 3.6 | "If the SWIM logic detects that the SWIM pin is low for more than 64" | verified |
| K8.13 | HSI factory calibrated accuracy: -3.0 to +3.0 % at 2.95-5.5 V, -40 to 125 C | TASK rate; `F_TOL` | SK8.2 Table 34 | "HSI oscillator accuracy (factory calibrated) ... -3.0(3) ... 3.0(3)" | verified |
| K8.14 | HSI wake-up time including calibration at most 1.0 us | report (why a 50 us sync limit is generous) | SK8.2 Table 34 | "HSI oscillator wakeup time including calibration ... 1.0(2) µs" | verified |
| K8.15 | ROTF: after a host NACK of a data byte the device sends the same byte again | TASK frames; `test_swim_protocol` | SK8.1 sec. 3.5.2 | "the device will send the same byte again" | verified |
| K8.16 | Commands: SRST 000, ROTF 001, WOTF 010; 011 and 1xx reserved | TASK commands; `CMD` | SK8.1 sec. 3.5 Table 1 | "SRST 000 ROTF 001 WOTF 010" | verified |
| K8.17 | ROTF and WOTF: command, N (1 to 255), address @E @H @L, then N data bytes | TASK commands; Host, `expected_anns` | SK8.1 sec. 3.5.2, 3.5.3 | "The 8 bits are the number of bytes to read (from 1 to 255)" | verified |
| K8.18 | Decoder: reads bits from low time vs high time, passes a frame up only when acked, recognises a sync as a low of 64/8.8 MHz to 128/3.6 MHz, and an enter sequence by period ratio | TASK judging; `decoded` | SK8.3 `bit`, `bitseq`, `detect_synchronize_frame` | "We only pass data that was ack'd up the stack." | verified (code read) |
| K8.19 | Decoder: within a frame each bit's maximum length is the frame's first bit (falling edge to falling edge); a '0' whose low reaches it is dropped. A target '0' held low 22 clocks (Table 3 allows 24) and an ack starting 19 clocks after the host's parity bit both broke the decode of the judge's model waveform; 20.4 clocks low and 21.2 clocks did not | TASK target limits ('0' at most 20.5 clocks, ack after 21) | SK8.3 `decode` (`bit_maxlen`), runs in this session | "if self.bit_maxlen >= 0" | verified (run) |
| K8.20 | Decoder with sigrok-cli 0.7.2: VCD input fails in `start()` ("no attribute 'samplerate'"); a .sr session converted from the VCD decodes | judge `sigrok()` | SK8.3 `start`, runs in this session | "if not self.samplerate:" | verified (run) |

Judge rules that are not facts (choices of this sheet, no source): the sync starts within
50 us of the end of the entry sequence or reset; the target's ack and data headers start 21
to 66 SWIM clocks after the falling edge of the bit before them; a target bit lasts 21 to 23
clocks; '0' lows at most 20.5 clocks (K8.19); the host's own jitter (lows 1.5-2.5 and 16-20
clocks, bit periods 22-25 clocks, gaps 0-4 clocks).

## Order 9: `tlc5620` (TI TLC5620 DAC)

Copies are in `fetch/`. The writer does not get this file; TASK.md states
each fact it uses next to its id.

### Sources

| Id | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SK9.1 | TI, TLC5620C/TLC5620I Quadruple 8-bit DACs, SLAS081E (Nov 1994, rev. Nov 2001), 10 pages | https://www.ti.com/lit/ds/symlink/tlc5620.pdf | `9ce88ae341de` | fetched 2026-12-16 (`fetch/tlc5620.pdf`, text in `fetch/tlc5620.txt`) |
| SK9.2 | sigrok wiki, "Protocol decoder:tlc5620" (last edited 2 April 2015; its references are the TI product page and the datasheet, SK9.1) | https://sigrok.org/wiki/Protocol_decoder:Tlc5620 | `41a0467d07e9` | fetched 2026-12-16 (`fetch/sigrok_wiki_tlc5620.html`) |
| SK9.3 | libsigrokdecode `decoders/tlc5620/pd.py` at the pinned commit 71f4514 (the judge's decoder) | local copy `~/.cache/keyer-sigrok/71f4514/tlc5620/pd.py` (scripts/sigrok_decoders.sh) | `923f5e442b1e` | read 2026-12-16 (not fetched with curl: the pinned copy is the one that judges) |

### Facts

| Id | Fact | Used at | Source | Quote | Status |
|---|---|---|---|---|---|
| K9.1 | The command word is 11 bits: A1, A0 (DAC select), RNG (range), D7..D0; entered MSB first | TASK.md "Word"; judge `bits()` | SK9.1 p. 3, data interface and Figure 1 | "Data is entered most significant bit (MSB) first." | verified |
| K9.2 | With LOAD high, each DATA bit is shifted in on the falling edge of CLK | TASK.md "Word"; judge timing (no CLK edge while LOAD low) | SK9.1 p. 3 | "data is clocked into the DATA terminal on each falling edge of CLK" (with LOAD high) | verified |
| K9.3 | After the bits, LOAD is pulsed low to transfer the word to the selected DAC | TASK.md "Word"; judge timing | SK9.1 p. 3 | "LOAD is pulsed low to transfer the data from the serial input register" | verified |
| K9.4 | With LDAC high the value is stored; the outputs change only when LDAC goes from high to low (all four together) | TASK.md "Word", U bit; judge `expected()` | SK9.1 p. 2 (LDAC terminal), p. 1 | "The DAC outputs are only updated when LDAC is taken from high to low." | verified |
| K9.5 | A1 A0 = 00, 01, 10, 11 select DACA, DACB, DACC, DACD | TASK.md host header; judge `expected()` | SK9.1 p. 4, Table 2 | "A1 A0 DAC UPDATED / 0 0 DACA ... 1 1 DACD" | verified |
| K9.6 | RNG = 0 gives the range REF to GND, RNG = 1 twice REF (output = REF x CODE/256 x (1 + RNG)) | TASK.md host header; judge `expected()` | SK9.1 p. 3-4 | "when RNG = high, the range is between twice the applied reference voltage" | verified |
| K9.7 | Data setup before CLK falling, tsu(DATA-CLK), at least 50 ns; data valid after CLK falling, tv(DATA-CLK), at least 50 ns | TASK.md timing; judge `timing_problems` | SK9.1 p. 6, recommended operating conditions | "Setup time, data input, tsu(DATA-CLK) ... 50 ns" | verified |
| K9.8 | Eleventh CLK falling edge to LOAD, tsu(CLK-LOAD), at least 50 ns; LOAD rising to CLK falling, tsu(LOAD-CLK), at least 50 ns | TASK.md timing; judge `timing_problems` | SK9.1 p. 6 | "Setup time, CLK eleventh falling edge to LOAD, tsu(CLK-LOAD)" | verified |
| K9.9 | LOAD pulse tw(LOAD) and LDAC pulse tw(LDAC) at least 250 ns each | TASK.md timing; judge `timing_problems` | SK9.1 p. 6 | "Pulse duration, LOAD, tw(LOAD) (see Figure 1) 250 ns" | verified |
| K9.10 | LOAD rising to LDAC falling, tsu(LOAD-LDAC), at least 0 ns | TASK.md timing; judge `timing_problems` | SK9.1 p. 6 | "Setup time, LOAD↑ to LDAC↓, tsu(LOAD-LDAC) (see Figure 2) 0 ns" | verified |
| K9.11 | CLK frequency at most 1 MHz | TASK.md rate; judge `timing_problems` | SK9.1 p. 6 | "CLK frequency 1 MHz" (MAX column) | verified |
| K9.12 | Supply 4.75 to 5.25 V; VIH at least 0.8 VDD (so at least 3.8 V) | report.md (doubts) only | SK9.1 p. 6 | "High-level input voltage, VIH 0.8 VDD V" | verified |
| K9.13 | The decoder samples DATA on CLK falling edges, keeps the last 11 bits at a LOAD falling edge, flags fewer than 11 as "Command too short", reads LDAC's level at the LOAD fall (low: "Setting DACx voltage", high: "Setting DACx register value"), and on an LDAC fall shows all four voltages; LOAD and LDAC are optional channels; vref defaults to 3.3 V per DAC | TASK.md "What the judge does"; judge `expected()`, `decoded()` | SK9.3 | "Only look at the last 11 bits, the rest is ignored by the TLC5620." | verified (pinned source) |
| K9.14 | Keyer's pads swing 0 to 3.3 V | report.md (doubts) only | none fetched this session | — | unverified |

## Order 10: `t55xx` (T55xx RFID downlink)

All sources were fetched with curl on 2026-12-16 into `fetch/` (text
extracted with `pdftotext -layout`). Quotes are at most 15 words.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK10.1 | Microchip, ATA5577C Read/Write LF RFID IDIC 100 to 150 kHz, datasheet DS70005357B (2020) | https://ww1.microchip.com/downloads/en/DeviceDoc/ATA5577C-Read-Write-LF-RFID-IDIC-100-to-150-kHz-Data-Sheet-DS70005357B.pdf | 46faf19f09b1f5e3 | fetched 2026-12-16 |
| SK10.2 | Atmel, ATA5577C datasheet, Atmel-9187 (the earlier Atmel edition, 13 pages in the PDF's page count) | https://ww1.microchip.com/downloads/en/DeviceDoc/Atmel-9187-RFID-ATA5577C_Datasheet.pdf | 03f25b9e590c5394 | fetched 2026-12-16 |
| SK10.3 | sigrok wiki, Protocol decoders (the T55xx row; the decoder has no wiki page of its own, the link is a red link) | https://sigrok.org/wiki/Protocol_decoders | d7c18916e9249525 | fetched 2026-12-16 |
| SK10.4 | sigrok decoder `t55xx` at the pinned commit 71f4514, `pd.py` (`__init__.py`: 2fe279a573ec82b9) | ~/.cache/keyer-sigrok/71f4514/t55xx/pd.py (scripts/sigrok_decoders.sh) | c1e5185cb4310a54 | read 2026-12-16 |

Not fetched: the T5557 datasheet (Atmel doc 4517). Both Microchip URLs tried
(`doc4517.pdf`, `Atmel-4517-RFID-T5557_Datasheet.pdf`) returned 403. The
decoder names the "Atmel e555x downlink/write protocol" but gives no
document or URL.

### Facts

| id | fact | used at | source | quote | status |
|---|---|---|---|---|---|
| K10.1 | RF field 100 to 150 kHz, typ. 125 kHz; times are in field clocks TC = 1/fC = 8 us at 125 kHz | TASK (carrier 125 kHz, FC), judge `FIELD_HZ` | SK10.1 Table 7-1 row 1; Table 4-5 note | "All absolute times assume: TC = 1/fC = 8 μs (fC = 125 kHz)." | verified |
| K10.2 | The downlink is 100 % AM on-off keying of the field, pulse interval encoded | TASK (line), judge (gap = field off, line low) | SK10.1 Introduction | "encoded as 100% amplitude modulated On-Off Keying (OOK) Pulse Interval Encoded (PIE) bit streams" | verified |
| K10.3 | Fixed bit length protocol (the default): the time between two gaps is nominally 24 FC for a 0, 56 FC for a 1 | TASK windows, judge `ZERO`, `ONE` | SK10.1 4.12, 4.12.3; same text in SK10.2 5.12 | "the time between two gaps is nominally 24 field clocks for a 0 and 56" | verified |
| K10.4 | Start gap Sgap 8 to 50 TC, typ. 15 (normal downlink) | TASK, judge `START_GAP` (12 to 20) | SK10.1 Tables 4-4, 4-5; SK10.2 Tables 5-9, 5-10 | "Start gap — Sgap 8 15 50" (Table 4-5 row) | verified |
| K10.5 | Write gap Wgap 8 to 20 TC, typ. 10 (normal downlink) | TASK, judge `WRITE_GAP` (9 to 11), decoder option w_gap=7 | SK10.1 Tables 4-4, 4-5; SK10.2 | "Write gap Normal Downlink mode Wgap 8 20" (Table 4-4 row) | verified |
| K10.6 | Write data coding (gap separation): d0 16 to 32 TC (typ. 24), d1 48 to 64 TC (typ. 56) | TASK, judge `ZERO` (18 to 21), `ONE` (50 to 53) | SK10.1 Table 4-5; SK10.2 Table 5-10 | "Write data coding (gap separation) 0 data d0 16 24 32" | verified; where "gap separation" is measured (field-on time, or gap start to gap start) is not stated in the text and Figure 4-17 has no dimension: **unverified**. The judge's windows satisfy both readings (field on 18 to 21 and 50 to 53; plus a 9 to 11 FC gap: 27 to 32 and 59 to 64) |
| K10.7 | No gap for more than 64 FC after a gap ends the downlink; the tag then executes the command if the bit count is right | TASK (end of a command), judge `EXIT` | SK10.1 4.12, 4.12.3 | "When there is no gap for more than 64 field clocks after a previous gap" | verified |
| K10.8 | After the field comes on the tag initialises for about 3 ms (192 TC + TPOR); a start gap is accepted after that | TASK (field on 6 ms before the first start gap), judge `HOLD` | SK10.1 4.5, 4.12.1 | "A start gap is accepted at any time after the Mode register is loaded (≥ 3 ms)." | verified; that 3 ms is enough in every environment is **unverified** (TPOR "depends on environmental conditions") |
| K10.9 | Typical programming time after a write is 5.6 ms (the reader keeps the field on) | TASK (6 ms between commands), judge `HOLD` | SK10.1 4.13, Figure 4-23 | "Typical programming time is 5.6 ms." | verified as typical; a maximum is not given: 6 ms as enough is **unverified** |
| K10.10 | Opcodes: 10 page 0, 11 page 1, 00 reset, 01 test mode. Formats: standard write = opcode, lock, 32 data, 3 address; protected write = opcode, 32 password, lock, 32 data, 3 address; AOR wake-up = opcode, 32 password; direct access = opcode, [32 password,] 0, 3 address; regular read = opcode | TASK (command examples), judge `commands()` | SK10.1 4.12.2, Figure 4-15 | "Standard write needs the opcode, the lock bit, 32 data bits and the 3-bit address" | verified |
| K10.11 | Valid bit counts, fixed bit length protocol: 38 standard write, 6 direct access, 70 password write, 38 direct access with password, 34 AOR wake-up, 2 reset, 2 regular read | TASK (N), judge `commands()` | SK10.1 Table 5-1 | "Standard write (PWD = 0) 38 bits" (Table 5-1 row) | verified |
| K10.12 | Data bits are read in the order written (the judge sends the host's bits in order, first bit first) | TASK (bit order) | SK10.1 4.12.2 | "The data bits are read in the same order as written." | verified |
| K10.13 | Example field gap 100 us (12.5 TC) | report | SK10.1 4.12 | "The duration of these field gaps is, for example, 100 μs." | verified |
| K10.14 | The decoder reads one line, the coil drive: a gap is an interval with no edge longer than start_gap / w_gap field clocks (defaults 20, 20, strictly longer); a bit is the time from the edge that ends a gap to the edge that starts the next, 0 if 16 < d < 31 FC, 1 if 48 < d < 63 FC (defaults); it ends a command when more than 64 FC pass after a gap; it shows fields only for 2, 38 and 70 bits; FC = samplerate / coilfreq (default 125000) | TASK (decoder options, why), judge `STACK`, `expect()` | SK10.4 `options`, `metadata`, `decode`, `put_fields` | "{'id': 'w_gap', 'desc': 'Write gap min', 'default': 20}" | verified (code read) |
| K10.15 | With its default options the decoder finds no write gap the datasheet allows (Wgap at most 20 TC, decoder needs more than 20): a datasheet-typical waveform (Sgap 15, Wgap 10) decodes to nothing | report, judge `STACK` (start_gap=7, w_gap=7) | SK10.4 with SK10.1 Table 4-4; tried on the judge's waveform 2026-12-16 | — | verified by experiment |
| K10.16 | The decoder's own description: T55xx 100-150 kHz RFID protocol | report | SK10.3 | "T55xx 100-150kHz RFID protocol." | verified |
| K10.17 | ATA5577C fixed bit length protocol is compatible with T5557/ATA5567; T5557's own figures are not checked | report | SK10.1 4.12.3 | "This protocol is compatible with the T5557/ATA5567 transponder." | T5557 datasheet **unverified** (403) |
| K10.18 | Representing the field as a logic-level square wave at fC, low in a gap, is the decoder's convention (one data line, coil frequency option), not a datasheet figure | TASK (line), judge | SK10.4 | "'desc': 'Coil frequency', 'default': 125000" | verified for the decoder; the datasheet says only that the field is interrupted |

## Order 11: `ir_nec` (NEC infrared)

All sources fetched 2026-12-16 with curl into `fetch/`. sha256 is the first
16 hex digits of the file as fetched.

### Sources

| id | document | URL | sha256 prefix | fetched |
|---|---|---|---|---|
| SK11.1 | SB-Projects, "NEC Protocol" (the decoder's own reference, `ir_nec/__init__.py`) | https://www.sbprojects.net/knowledge/ir/nec.php | 5f48353adc79d101 | fetched 2026-12-16 |
| SK11.2 | Vishay, "Data Formats for IR Remote Control", doc 80071 rev 2.3 (26 Jun 2024) | https://www.vishay.com/docs/80071/dataform.pdf | e98baa276bf55d63 | fetched 2026-12-16 |
| SK11.3 | Vishay, TSOP382/TSOP384 IR receiver modules datasheet, doc 82491 rev 2.1 (27 May 2025) | https://www.vishay.com/docs/82491/tsop382.pdf | 5f81c36aa02e9901 | fetched 2026-12-16 |
| SK11.4 | Renesas, AN-1184 "Remote Control IR Receiver / Decoder" (linked from SK11.1) | https://www.renesas.com/us/en/document/apn/1184-remote-control-ir-receiver-decoder | 4fb269d5656ed727 | fetched 2026-12-16 |
| SK11.5 | sigrok `ir_nec` decoder at the pinned commit 71f4514 (`pd.py`) | ~/.cache/keyer-sigrok/71f4514/ir_nec/pd.py (scripts/sigrok_decoders.sh) | 9f1cdedbff726f07 | read 2026-12-16 |

NEC's own transmitter IC datasheet (uPD6121/uPD6122) was not found at a
primary (NEC or Renesas) URL; the facts below rest on SK11.1 to SK11.4.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K11.1 | NEC uses pulse distance coding: equal bursts, the bit value is the time between bursts | TASK.md Protocol; judge `frame_bits`, `timing_problems` | SK11.1 | "The NEC protocol uses pulse distance encoding of the bits." | verified |
| K11.2 | The carrier is 38 kHz; the recommended carrier duty cycle is 1/4 or 1/3 | TASK.md Rate; judge `CARRIER_HZ`, `DUTY` | SK11.1 (also SK11.2, SK11.4) | "Carrier frequency of 38kHz." / "The recommended carrier duty-cycle is 1/4 or 1/3." | verified |
| K11.3 | Each burst is about 560 us of carrier (about 21 cycles); SK11.2 gives 22 pulses of period 26.3 us | TASK.md Protocol; judge `T_BURST`, burst-length limits | SK11.1, SK11.2 | "Each pulse is a 560µs long 38kHz carrier burst (about 21 cycles)." | verified |
| K11.4 | A "1" takes 2.25 ms and a "0" 1.125 ms (burst start to next burst start); LSB first | TASK.md Protocol; judge `T_ONE`, `T_ZERO`, `frame_bits` | SK11.1 | "A logical "1" takes 2.25ms to transmit ... "0" is only ... 1.125ms." | verified |
| K11.5 | A message starts with a 9 ms burst and a 4.5 ms space, then address, ~address, command, ~command | TASK.md Protocol; judge `T_LEADER_MARK`, `T_FRAME_LEAD`, `expected` | SK11.1, SK11.2 | "A message is started by a 9ms AGC burst ... followed by a 4.5ms space" | verified |
| K11.6 | One extra 560 us burst ends the message (it delimits the last bit) | TASK.md Protocol; judge frame = 34 bursts | SK11.1 | "one extra 560µs burst has to follow at the end of the message" | verified |
| K11.7 | The repeat code is a 9 ms burst, a 2.25 ms space and a 560 us burst | TASK.md Protocol; judge `T_REPEAT_LEAD` | SK11.1, SK11.4 | "This repeat code is simply a 9ms AGC pulse followed by a 2.25ms space" | verified |
| K11.8 | Transmissions repeat in a 108 ms time slot (SK11.2, figure 5: 108 ms start to start); SK11.1 and SK11.4 say every 110 ms | TASK.md Protocol (108 ms, +-3 % covers 110); judge `T_SLOT` | SK11.2; SK11.1 | "repeated in each 108 ms time slot for as long as the key is pressed" | verified (the two sources differ by 2 %) |
| K11.9 | A 38 kHz receiver's band-pass is f0/10 wide at -3 dB, i.e. about +-5 % | TASK.md Rate (carrier tolerance); judge `TOL_FREQ` | SK11.3, Fig. 5 | "Δf(3 dB) = f0/10" | verified |
| K11.10 | A receiver needs at least 10 carrier cycles per burst | TASK.md Protocol; judge `MIN_PERIODS` | SK11.3 | "Minimum burst length 10 cycles/burst" | verified |
| K11.11 | Extended NEC: the address is 16 bits (no inverted copy); the command keeps its inverse; an address whose high byte is the inverse of the low byte is a normal NEC address | TASK.md Host; judge `messages(extended=True)` | SK11.1 | "Whenever the low byte is the exact inverse of the high byte it is not a valid extended address." | verified |
| K11.12 | sigrok's `ir_nec` checks each pulse distance (leader 13.5 ms, repeat 11.25 ms, bits 1.125/2.25 ms) to +-8 %, measured from active edge to active edge; it does not check burst lengths, carrier frequency or duty | TASK.md Judge; judge `timing_problems` (the checks it adds) | SK11.5 | "_TIME_TOL  =  8     # tolerance, in percent" | verified (read in the pinned source) |
| K11.13 | With `cd_freq` set, the decoder treats any edge as the active level and falls back to the line level after 1/cd_freq plus one sample with no edge; a burst must therefore have no gap of 1/38 kHz = 26.3 us and must end with the line at its idle level | TASK.md Rate, Pins (LED low when idle); judge decoder options | SK11.5 | "cd_count = int(self.samplerate / self.options['cd_freq']) + 1" | verified (read in the pinned source) |
| K11.14 | The decoder resets to idle after 20 ms with no active edge (its own choice, not the protocol's) | TASK.md Judge (frames 108 ms apart are independent) | SK11.5 | "_TIME_IDLE = 20.0   # inter-frame timeout, in ms" | verified |

### Not from a source (the judge's own choices, stated as such in TASK.md)

- Tolerances: pulse distances and the 108 ms slot +-3 %; burst lengths +-8 %
  (the decoder's own figure); each single carrier period +-10 % (room for
  the 2-cycle slot grid at a 1 MHz judge clock); mean duty 0.20 to 0.40
  around K11.2's 1/4 to 1/3.
- The host message format (4 bytes) and "first leader within 3 ms".
- Driving the LED active high on uo5 (an LED driver transistor on the pin);
  a real board would add the driver. Nothing in the sources fixes the pin
  polarity of a transmitter.

## Order 12: `pjdl` (PJON PJDL)

All sources fetched 2026-12-16 with curl into `fetch/`. pjon.org (the URL the
decoder cites) answered HTTP 502, so the v4.1 page was taken from the
Wayback Machine and from the PJON repository at tag 12.1 (the last release
that ships v4.1); the two texts agree on every fact below.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK12.0 | sigrok `pjdl` decoder, `pd.py`, pinned commit 71f4514 (local copy, not fetched) | `~/.cache/keyer-sigrok/71f4514/pjdl/pd.py` | ec680cb78e62 | pinned copy |
| SK12.1 | PJDL specification v4.1 (PJON repository, tag 12.1) | https://raw.githubusercontent.com/gioblu/PJON/12.1/src/strategies/SoftwareBitBang/specification/PJDL-specification-v4.1.md | 8b45d392151f | fetched 2026-12-16 |
| SK12.2 | PJDL specification v4.1, pjon.org page (Wayback Machine copy) | https://web.archive.org/web/2020/https://www.pjon.org/PJDL-specification-v4.1.php | 5c10a64d9c37 | fetched 2026-12-16 |
| SK12.3 | PJDL specification v5.0 (PJON repository, master) | https://raw.githubusercontent.com/gioblu/PJON/master/src/strategies/SoftwareBitBang/specification/PJDL-specification-v5.0.md | 0eaa9b302f7d | fetched 2026-12-16 |
| SK12.4 | PJON 12.1 SoftwareBitBang.h (reference implementation of v4.1) | https://raw.githubusercontent.com/gioblu/PJON/12.1/src/strategies/SoftwareBitBang/SoftwareBitBang.h | b071de705b4f | fetched 2026-12-16 |
| SK12.5 | PJON 12.1 SoftwareBitBang Timing.h | https://raw.githubusercontent.com/gioblu/PJON/12.1/src/strategies/SoftwareBitBang/Timing.h | 05f3e9855377 | fetched 2026-12-16 |
| SK12.6 | PJON acknowledge specification v1.0 (tag 12.1) | https://raw.githubusercontent.com/gioblu/PJON/12.1/specification/PJON-protocol-acknowledge-specification-v1.0.md | d8f7f7471d70 | fetched 2026-12-16 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K12.1 | Mode 1: data bit 44 us, padding bit 116 us | TASK facts, timing 2; judge `DATA_US`, `PAD_US` | SK12.1, SK12.2 | "\| 1 \| 44 \| 116 \| 2.636 \| 1.95kB/s - 15625Bd \| 2000m \|" | verified |
| K12.2 | A byte is a sync pad (high padding bit, low data bit) and 8 data bits, LSB first | TASK facts; judge `byte_segs` | SK12.1, SK12.4 | "The following 8 data bits contain information in LSB-first (least significant bit first) order." | verified |
| K12.3 | A frame is an initializer of 3 sync pads followed by the data bytes | TASK facts; judge `body_segs` | SK12.1, SK12.4 | "frame transmission starts with an initializer composed by 3 consecutive synchronization pads" | verified |
| K12.4 | Before a frame the medium must be low for one byte plus a small random time | TASK facts, timing 1; judge `IDLE_US` | SK12.1 | "if low for a duration of one byte plus a small random time" | verified |
| K12.5 | While waiting for a response the sender cyclically sends a short high bit of 1/4 data bit and tries to receive | TASK facts, timing 3; judge `SHORT_US`, `KEEP_US` | SK12.1, SK12.4 | "the sender cyclically transmits a short high bit (1/4 data bit duration)" | verified |
| K12.6 | v5.0 mode 1: keep-busy bit 11 us, latency 13 us; the sender listens up to twice the latency after each | TASK facts (11 us); the 33 us listening gap is longer than 26 us | SK12.3 | "\| 1 \| 1.97kB/s - 15808Bd \| 2000m \| 11000µs \| 110µs \| 44µs \| 11µs \| 13µs" | verified |
| K12.7 | The recipient answers on the falling edge of the last short bit, prepending an additional sync pad; the implementation sends pulse(1) then send_byte | TASK facts, timing 3; judge `response_segs`, `Responder` | SK12.1, SK12.3, SK12.4 | "must transmit its response prepended with an additional synchronization pulse" | verified |
| K12.8 | The idle line is low; an 8 kOhm to 5 MOhm pull-down is suggested | TASK pin and facts; judge `Responder` (ext 0) | SK12.1 | "It is suggested to add 8kΩ-5MΩ pull-down resistor" | verified |
| K12.9 | v4.1 leaves the response timeout to the application (measured practically); v5.0 sets 20 us per frame byte plus the latency | TASK facts, timing 4; judge `TIMEOUT_US` (1496 us, this sheet's choice, longer than v5.0's for frames up to 74 bytes) | SK12.1, SK12.3 | "The highest interval between packet transmission and response measured plus a small margin" | verified |
| K12.10 | PJON's synchronous acknowledgement is one byte, decimal 6 | TASK "what the judge does"; judge `plan` | SK12.6 | "is composed by a single byte (decimal 6)" | verified |
| K12.11 | v5.0 changed the pad to 110 us and added a frame preamble; the decoder cites and implements v4.1 (pad 116) | TASK facts | SK12.3, SK12.0 | "17/07/2020 5.0 - Timeout, tolerance and preamble added" | verified |
| K12.12 | The decoder: mode 1 = (44, 116) us; tolerance 10 % or 1.5 us; a short bit is data/4 in the same tolerance (9.5 to 12.5 us); idle after one byte (512 us) plus `idle_add_us` (4 us) of low; needs 1 MS/s or more; sync-loss and carrier annotations switched off | TASK "why some limits are stricter"; judge `decoded`, `decode_problems` | SK12.0 | "time_tol_perc = 10" / "time_tol_abs = 1.5" | verified |
| K12.13 | Real PJON devices send shorter bits than the spec (Arduino mode 1: 40 us bits, 112 us spacer) to absorb pin-change time | report.md doubts | SK12.5 | "master durations defined below are shorter than specified" | verified |
| K12.14 | v5.0 accepts a mode 1 padding bit and data bit nonet from 5 us short to 17 us long (around 110 and 44 us), so a 116 us pad is inside v5.0's window too | report.md doubts | SK12.3 | "\| 1 \| -11000us +0us \| -5us +17us \| -5us +17us \| -5µs +10µs \|" | verified |

## Order 13: `dcf77` (DCF77 time signal)

Copies are in `fetch/` (sha256 of the file as fetched). All fetched 2026-12-16.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK13.1 | PTB, "DCF77 time code" | https://www.ptb.de/cms/en/ptb/fachabteilungen/abt4/fb-44/ag-442/dissemination-of-legal-time/dcf77/dcf77-time-code.html | b25e13c32c71 | fetched 2026-12-16 |
| SK13.2 | PTB, "DCF77 amplitude modulation" | https://www.ptb.de/cms/en/ptb/fachabteilungen/abt4/fb-44/ag-442/dissemination-of-legal-time/dcf77/dcf77-amplitude-modulation/ | 1c9569a5ec51 | fetched 2026-12-16 |
| SK13.3 | PTB, "DCF77 signal generation" | https://www.ptb.de/cms/en/ptb/fachabteilungen/abt4/fb-44/ag-442/dissemination-of-legal-time/dcf77/dcf77-signal-generation/ | 753d8adc877c | fetched 2026-12-16 |
| SK13.4 | PTB, "DCF77" (overview, index of the pages above) | https://www.ptb.de/cms/en/ptb/fachabteilungen/abt4/fb-44/ag-442/dissemination-of-legal-time/dcf77.html | 14683e73412e | fetched 2026-12-16 |
| SK13.5 | Wikipedia, "DCF77" (the reference named in the decoder's `__init__.py`; secondary) | https://en.wikipedia.org/wiki/DCF77 | ece87f0d63f9 | fetched 2026-12-16 |
| SK13.6 | Micro Analog Systems, MAS6180B AM receiver IC datasheet DA6180B.003 (copy on a university course page, not the maker's site) | https://embedded.fel.cvut.cz/sites/default/files/kurzy/lpe/radioclock_dcf77/docs/MAS6180B1.pdf | 2175cfc083f2 | fetched 2026-12-16 |
| SK13.7 | Micro Analog Systems, EB6180B1COB77K5A1 77.5 kHz module datasheet DAEV6180B1COB.005 (same mirror) | https://embedded.fel.cvut.cz/sites/default/files/kurzy/lpe/radioclock_dcf77/docs/Module_EB6180B1COB77K5A1.pdf | 116476c43da1 | fetched 2026-12-16 |
| SK13.8 | sigrok `dcf77` decoder `pd.py` and `common/srdhelper/mod.py`, pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/dcf77/pd.py, .../common/srdhelper/mod.py | ffd09b29e6ae, 602b27901820 | pinned copy, read 2026-12-16 |

### Facts

| id | fact | used at | source | quote | status |
|---|---|---|---|---|---|
| K13.1 | A second mark (carrier reduction) starts at the beginning of every second, except the last second of each minute; the missing mark identifies the next minute. | TASK wire timing; judge `timing_problems` | SK13.2 | "at the beginning of each second - except for the last second of each minute" | verified |
| K13.2 | A 0.1 s mark is binary 0, a 0.2 s mark binary 1. | TASK; judge timing (100/200 ms) | SK13.1 | "a second mark with a duration of 0.1 s correspond to a binary zero" | verified |
| K13.3 | Minute, hour, day, weekday, month and year are sent in BCD. | TASK host bytes B3-B8 | SK13.1 | "transmitted on the basis of a BCD code" | verified |
| K13.4 | Only the units and tens of the year are sent. | TASK B8 | SK13.1 | "only the unit place and the decimal place are transmitted" | verified |
| K13.5 | Each frame carries the time of the following minute (the host's concern, not the firmware's). | TASK host interface | SK13.1 | "Each code emitted contains the information for the following minute." | verified |
| K13.6 | Mark 0 (M) is always 0. | TASK frame; judge `frame_bits` | SK13.1 | "designated as M in the graph, is transmitted as binary zero" | verified |
| K13.7 | Mark 20 (S, start of encoded time) is always 1. PTB's text gives it only in a figure; the decoder warns if it is 0. | TASK frame; judge `frame_bits` | SK13.5 (secondary), SK13.8 | ":20 S Start of encoded time. Always 1." | unverified (secondary only; the decoder requires it) |
| K13.8 | Marks 1-14 carry third-party data (warnings, weather); mark 15 is the call bit. | TASK B0, B1 | SK13.1 | "only the second mark #15 (“call bit“) is used to signalize irregularities" | verified |
| K13.9 | Z1 (mark 17) and Z2 (mark 18): CET is Z1 = 0, Z2 = 1; CEST the reverse. | TASK B2; judge `messages` | SK13.1 | "For the emission of CET, Z1 has the state zero and Z2 the state one." | verified |
| K13.10 | A1 (mark 16) announces a change of time system. | TASK B1 bit 7 | SK13.1 | "The announcement bit A1 (No. 16) indicates an imminent change-over of the time system." | verified |
| K13.11 | A2 (mark 19) announces a leap second. | TASK B2 bit 2 | SK13.1 | "Announcement bit A2 (No. 19) adverts the imminent introduction of a leap second." | verified |
| K13.12 | When a leap second is inserted the minute has a 60th mark sent without carrier reduction. Not emulated. | TASK (out of scope); report | SK13.1 | "the inserted 60 th second mark is emitted without carrier reduction." | verified |
| K13.13 | Weekday is ISO 8601: Monday = 1. | TASK B6; judge `messages` | SK13.1 | "Monday being day one of the week." | verified |
| K13.14 | P1, P2, P3 make the 7 minute bits, the 6 hour bits and the 22 date bits (with weekday) even. | TASK frame; judge `frame_bits` | SK13.1 | "complement the preceding information words ... to an even number of ones" | verified |
| K13.15 | The carrier and time code are generated from three atomic clocks, so the emitted marks have no drift worth modelling; the emulator's timing is its clock's. | TASK tolerances (no drift over minutes) | SK13.3 | "Three atomic clocks provide the standard frequency from which ... the time code are generated." | verified |
| K13.16 | A receiver's demodulated output is high while the carrier is reduced. | TASK pin polarity | SK13.6 | "OUT = VDD when carrier amplitude is reduced (modulated)" | verified (mirror copy of the maker's datasheet) |
| K13.17 | A real receiver gives typically 95 ms and 195 ms pulses; software should accept 40-130 ms and 140-250 ms; the output lags the carrier by 50-100 ms. | report (the emulator is an ideal receiver, ±1 ms) | SK13.6 | "Recommended Software Pulse Width Recognition Limits for Different Time Signals" | verified (mirror copy) |
| K13.18 | sigrok's dcf77 reads a high pulse of 40-160 ms as 0 and 161-260 ms as 1 (ms truncated to an integer), else "Invalid bit timing". | TASK; judge tolerances | SK13.8 | "if len_high_ms in range(40, 160 + 1):" | verified (pinned decoder) |
| K13.19 | sigrok's dcf77 starts a minute (bit 0) at a rising edge 1600-2400 ms after the previous one; before the first, bits are "Unknown bit". | TASK lead-in; judge `decoded` | SK13.8 | "if len_edges_ms in range(1600, 2400 + 1):" | verified (pinned decoder) |
| K13.20 | A 60th pulse in a minute (bit count 59) is a warning "Invalid DCF77 bit: 59", so a pause between frames that ends in a lead-in is flagged. | TASK (gap not judged); report | SK13.8 | "self.putx([19, ['Invalid DCF77 bit: %d' % c," | verified (pinned decoder) |
| K13.21 | The decoder reads BCD as (b & 0x0f) + (b >> 4) * 10 and names weekday d as calendar.day_name[d - 1]. | judge `frame_fields` | SK13.8 | "return (b & 0x0f) + ((b >> 4) * 10)" | verified (pinned decoder) |

## Order 14: `caliper` (digital caliper output)

All fetched 2026-12-16 with curl into `fetch/` (the dumps with the GitHub
raw URL at a fixed commit). sha256 prefixes are of the fetched bytes.

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SK14.1 | ShumaTech, "Chinese Scales" (decoder reference 1) | http://www.shumatech.com/support/chinese_scales.htm | 99e3b4bf6845 | fetched 2026-12-16 |
| SK14.2 | j44industries, "Reading Digital Callipers with an Arduino / USB" (decoder reference 2; the page is rendered by script, so the text is from the site's JSON API) | https://www.instructables.com/json-api/showInstructableModel?urlString=Reading-Digital-Callipers-with-an-Arduino-USB (page shell: https://www.instructables.com/id/Reading-Digital-Callipers-with-an-Arduino-USB/, cb499b67603b) | 23ad6ae2722a | fetched 2026-12-16 |
| SK14.3 | sigrok wiki, "Protocol decoder:Caliper" | https://sigrok.org/wiki/Protocol_decoder:Caliper | 0b992b94b22e | fetched 2026-12-16 |
| SK14.4 | sigrok decoder `caliper` at the pinned commit 71f4514 (`pd.py`; `__init__.py` 19a9487e69f3) | ~/.cache/keyer-sigrok/71f4514/caliper/pd.py (pinned copy) | 85eb62965692 | read 2026-12-16 |
| SK14.5 | sigrok-dumps, the decoder author's caliper captures (1 MHz, probes DATA, CLK) at commit 2c00765e8f39 | https://raw.githubusercontent.com/sigrokproject/sigrok-dumps/2c00765e8f39c031887239476b297dd8cf939157/caliper/ : caliper-123.45mm.sr e0750449ef62, caliper-1mm.sr b052c533586c, caliper0.0005in.sr f2ea10079f90, caliper0mm.sr 1599f6029220, caliper123.45mm.sr 8b42542362aa, caliper5in.sr 461bd51bb7ad | see URL column | fetched 2026-12-16 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K14.1 | Each 24-bit word is sent least significant bit first. | TASK packet format; judge `bit_problems`, `model_edges` | SK14.1 | "Each 24-bit word is sent least significant bit (LSB) first" | verified |
| K14.2 | The scale clocks the data at a nominal 90 kHz; one scale measured about 77 kHz. | TASK rate (bit period 11.0 to 13.0 us); judge `BIT_MIN_US`, `BIT_MAX_US`, `half_cycles` | SK14.1 | "clocked by the scale at a nominal frequency of 90 kHz" / "the clock frequency was about 77 kHz" | verified |
| K14.3 | Data is sent continuously, no handshake, every ~300 ms; in fast reading mode about every 20 ms (50 Hz). | TASK packet spacing (20 ms start to start); judge `SPACING_MIN_US` | SK14.1 | "the scale updates about every 20ms (50 Hz) instead of every 300ms" | verified |
| K14.4 | The number is the distance in mm times 100, least significant bit first; a separate bit is the sign (sign and magnitude, not two's complement). | TASK meaning of the word | SK14.2 | "The binary number is the distance in mm times 100." | verified |
| K14.5 | In inch mode the least significant bit is 1/2000 inch. | TASK meaning of the word | SK14.2 | "least significant bit is used to show 1/2000ths of an inch" | verified |
| K14.6 | The decoder samples DATA at each CLK rising edge; bits 0-15 are the magnitude (LSB first), bit 20 negative, bit 23 inch; mm = n/100, inch = n/2000; after 24 bits it shows "{number}{unit}" and starts again; 10 ms without a rising edge drops a part packet with a "timeout" warning. | TASK pins, polarity, startup rule; judge `ann_text`, `decode_problems` | SK14.4 | "Sample data at the rising clock edge." / "negative = bool(self.flags_bits[4])" | verified (source code) |
| K14.7 | In the decoder author's captures CLK idles high and pulses low (~130 us low, ~53 us high, ~183 us per bit, longer pauses every 4 bits), DATA is stable at the rising edge (changes ~26 us away), packets ~72 ms apart. | TASK polarity (idle high, sampled at the rise); report (rate difference) | SK14.5 | (binary capture; figures measured by tools/ana*.py on the samples) | verified (measured) |
| K14.8 | ShumaTech samples on the falling edge at the scale; the Arduino reader also reads on the falling edge. The decoder's rising edge matches this only if the capture inverted the lines. | report (polarity doubt) | SK14.1, SK14.2 | "The best time to sample the data line ... is on the falling edge" | verified (sources); the inversion is an inference, unverified |
| K14.9 | The scale's outputs swing between the battery terminals, 1.5 to 1.7 V. | report (levels: Keyer drives its I/O voltage, not 1.5 V) | SK14.1 | "this is 1.5 to 1.7 volts for the typical SR44 battery cell" | verified |
| K14.10 | ShumaTech's scales send 48 bits (two 24-bit two's complement words, 20,480 counts per inch); the decoder reads only the 24-bit sign-and-magnitude format. | report (variant not judged) | SK14.1, SK14.4 | "The serial data stream is 48 bits long" | verified |
| K14.11 | The Arduino article marks its first bit as unknown and places the number from bit 1 and the sign at bit 21; the decoder takes the number from bit 0 and the sign at bit 20. | report (layout doubt); TASK follows the decoder | SK14.2, SK14.4 | "? = Not sure" | verified (both read); which caliper is right is unverified |

## Order 15: `em4100` (EM4100 RFID tag)

Written 2026-12-16 from copies fetched that day into `fetch/`. The writer does
not get this file; TASK.md states each fact it uses, with its id.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK15.1 | EM Microelectronic-Marin, EM4100 "Read Only Contactless Identification Device" datasheet (copyright 2004, 6 pages). The manufacturer's live site refused curl (HTTP/2 INTERNAL_ERROR, then a 40 s timeout over HTTP/1.1), so this is the Wayback Machine's capture of the manufacturer's own URL, 2010-03-31 | https://web.archive.org/web/20100331141524id_/http://www.emmicroelectronic.com:80/webfiles/Product/RFID/DS/EM4100_DS.pdf | e9c2c751b5f79ba0 | fetched 2026-12-16 |
| SK15.2 | sigrok `em4100` decoder at the pinned commit 71f4514 (`pd.py`, Benjamin Larsson 2015), local copy | ~/.cache/keyer-sigrok/71f4514/em4100/pd.py | 3f9f89d481dd7a5e | read 2026-12-16 (pinned copy, not re-fetched) |
| SK15.3 | sigrok wiki, "Protocol decoders" list (the decoder's own page, Protocol_decoder:Em4100, does not exist: HTTP 404) | https://sigrok.org/wiki/Protocol_decoders | 307ea971bda51a17 | fetched 2026-12-16 |
| SK15.4 | Priority 1 Design, "EM4100 Protocol description" (secondary; used only as a cross-check of SK15.1) | https://www.priority1design.com.au/em4100_protocol.html | a88fe1b8065f17c2 | fetched 2026-12-16 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K15.1 | The tag sends its data by switching a modulation current on and off | role (Keyer is the tag) | SK15.1 p.1 | "By turning on and off the modulation current, the chip will send back the 64 bits" | verified |
| K15.2 | Carrier (field) frequency is 100 to 150 kHz | rate | SK15.1 p.1 | "Operating frequency 100 - 150 kHz" | verified |
| K15.3 | 125 kHz is the typical carrier; the decoder's default `coilfreq` is 125000 | rate (512 us bits) | SK15.1 p.1 Fig. 1; SK15.2 | "L: typical 21.9mH for fo = 125kHz" | verified |
| K15.4 | A bit lasts 64 or 32 carrier periods (Manchester and biphase), 16 for PSK; timing is counted in RF periods | rate (RF/64), judge's 512/256 us | SK15.1 p.3, p.4 | "Read Bit Period ... depending on option 64, 32, 16 RF periods" | verified |
| K15.5 | 64 bits: 9 header bits all 1, 10 row parity bits, 4 column parity bits, 40 data bits, stop bit 0 | frame layout | SK15.1 p.5 | "9 bits are used for the header, 10 row parity bits (P0-P9), 4 column parity bits" | verified |
| K15.6 | Each of 10 groups of 4 data bits is followed by an even row parity bit | frame layout | SK15.1 p.5 | "10 groups of 4 data bits ... and 1 even row parity bit" | verified |
| K15.7 | The last group is 4 even column parity bits and the stop bit S0 = 0 | frame layout | SK15.1 p.5 | "the last group consists of 4 event column parity bits without row parity bit" | verified |
| K15.8 | The first 8 data bits (rows D0x, D1x) are the version or customer ID, the next 32 the data | host interface byte 0 vs bytes 1-4 | SK15.1 p.5 table | "8 version bits or customer ID" | verified |
| K15.9 | The 64 bits repeat continuously while the tag is powered, so the stop bit 0 always precedes the header | the lead-in 0 | SK15.1 p.4, p.5 | "the output sequence is repeated continuously until power goes off" | verified |
| K15.10 | Manchester: a transition in the middle of every bit | coding, timing check | SK15.1 p.5 | "There is always a transition from ON to OFF or from OFF to ON" | verified |
| K15.11 | In Fig. 6 the modulator control of a 1 is low then high, of a 0 high then low; low means modulation current on | pin polarity, rest high, decoder `polarity=active-low` | SK15.1 p.5 Fig. 6 (read from the figure) | "Modulation control "low" means high current" | verified (figure read by eye) |
| K15.12 | Bit order: header first, each nibble most significant bit first, ID before data (example: ID 06, data 001259E3 gives the frame the judge builds) | frame layout | SK15.4 example, cross-check of SK15.1 table; SK15.2 shifts each bit in at the bottom | "the data $06 (version number), and $001259E3 as a data string" (SK15.4) | verified against SK15.1 table order; example from a secondary source |
| K15.13 | Decoder: bit width = samplerate / coilfreq x datarate; a pulse longer than 0.75 bit is a long one, so it accepts pulse errors up to 25 % | tolerances the judge adds | SK15.2 `metadata` | "self.halfbit_limit = self.bit_width/2 + self.bit_width/4" | verified (code) |
| K15.14 | Decoder: with `active-low` a bit's value is the level before its mid-bit edge read inverted, i.e. low-then-high is 1 | polarity option | SK15.2 `manchester_decode`, probed with the judge's waveform | "bit = self.oldpin ^ self.polarity" | verified (code and probe) |
| K15.15 | Decoder: the first edge after a pulse longer than 0.75 bit is taken as a mid-bit edge; without the lead-in 0 after a high rest it reads the header out of phase and misses the tag | the lead-in 0 | SK15.2, probe (self-check `nolead`) | "if pl > self.halfbit_limit:" | verified (probe) |
| K15.16 | Decoder: a bit is put out only at the next edge after its mid-bit edge, so the line must return high after the stop bit | rest high after each tag | SK15.2, probe (last tag lost with a low rest) | "es = int(self.samplenum)" | verified (probe) |
| K15.17 | Decoder: "Tag: %010X" is annotated only when every row and column parity is right; errors are annotated "Row parity: ERROR", "Column parity n: ERROR" | decode check | SK15.2 `putbit` | "if all_col_parity_ok and self.all_row_parity_ok:" | verified (code) |

### Unverified or the judge's own choice

- No reader tolerance on the tag's bit timing is in SK15.1 (the tag counts
  carrier periods, so it is exact). The judge's limits, each pulse within
  1 % of 256 or 512 us and each transmission within 0.1 % of its length,
  are the judge's choice, not a source's. The sheet says so.
- The lead-in 0 and the rest of at least one bit time are the judge's
  choice, derived from K15.9 (what a reader always sees) and K15.15 (what
  the decoder needs). SK15.1 does not say where the loop starts at power-up.
- Mapping the pin to Fig. 6's modulator control (rest high, decoder
  `active-low`) is the judge's choice; a reader's demodulated output may
  have either polarity.

## Order 16: `spdif` (S/PDIF)

Fetched with curl into `fetch/` on 2026-12-16 (text extracted with
pdftotext into `fetch/*.txt`). IEC 60958-1 and -3 (the S/PDIF standard
itself) and AES3 are sold, not published; they were not fetched. EBU
Tech 3250 is the EBU's free edition of the AES/EBU (AES3) interface;
Cirrus AN22 covers the IEC958 consumer format.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK16.1 | EBU Tech 3250-E, 3rd ed. 2004, Specification of the digital audio interface (AES/EBU) | https://tech.ebu.ch/docs/tech/tech3250.pdf | 36bdc1e8eafb41e2 | fetched 2026-12-16 |
| SK16.2 | Cirrus Logic AN22 REV2 (1998), Overview of digital audio interface data structures | https://statics.cirrus.com/pubs/appNote/an22.pdf | 9bdf6b45702b62df | fetched 2026-12-16 |
| SK16.3 | TI DIR9001 datasheet, 96-kHz digital audio receiver | https://www.ti.com/lit/ds/symlink/dir9001.pdf | 1bc070342ac478b4 | fetched 2026-12-16 |
| SK16.4 | TI DIT4192 datasheet, digital audio transmitter (read; no fact used beyond agreeing with SK16.1 Fig. 1) | https://www.ti.com/lit/ds/symlink/dit4192.pdf | 63a7f522f3202a7a | fetched 2026-12-16 |
| SK16.5 | sigrok wiki, Protocol decoder:spdif (the decoder's own page; its references are Wikipedia, epanorama and minidisc.org, all secondary, not fetched) | https://sigrok.org/wiki/Protocol_decoder:Spdif | d802838ad1edcd9e | fetched 2026-12-16 |
| SK16.6 | sigrok `spdif/pd.py` at the pinned commit 71f4514 (local copy) | ~/.cache/keyer-sigrok/71f4514/spdif/pd.py | f04ff31c9ed05d89 | read 2026-12-16 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K16.1 | A subframe is 32 time slots, 0 to 31; slots 0 to 3 hold the preamble | TASK subframe; judge `parse` | SK16.1 2.2.1 | "Each sub-frame is divided into 32 time slots, numbered from 0 to 31" | verified |
| K16.2 | Slots 4 to 27 carry the sample, two's complement, MSB in slot 27 | TASK subframe; judge `subframe_bits`, `check_stream` | SK16.1 2.2.1 | "The most significant bit (MSB) is carried by time slot 27." | verified |
| K16.3 | Bits a source does not provide (below a 16-bit sample) are 0 | TASK slots 4 to 11 | SK16.1 2.2.1 | "the unused LSB shall be set to logic “0”" | verified |
| K16.4 | Slot 28 V, 29 U, 30 C, 31 P; P makes slots 4 to 31 even parity | TASK subframe; judge parity check | SK16.1 2.2.1 | "time slots 4 to 31 inclusive will carry an even number of ones" | verified |
| K16.5 | Biphase-mark: each slot is two states; the first differs from the previous state, the second equals the first for 0 and differs for 1 | TASK line code; judge `parse`, `model_edges` | SK16.1 2.3 | "The first state of a symbol is always different from the second state" | verified |
| K16.6 | Preambles, preceding state 0: X 11100010, Y 11100100, Z 11101000; inverted after a 1; the first preamble state differs from the parity bit's second state | TASK preambles; judge `PRE` | SK16.1 2.4 | "“Z” 11101000 00010111 Sub-frame 1 + block start" | verified |
| K16.7 | A frame is two subframes; the first has X, or Z once every 192 frames; the second always Y; the frame rate is the sampling frequency | TASK frames; judge `check_stream` | SK16.1 2.2.2 | "the preamble changes to preamble "Z" once every 192 frames" | verified |
| K16.8 | 48 kHz is a consumer sampling frequency; its channel-status code in block bits 24 to 27 is 0100 | TASK rate and channel status; judge `FS`, `CS_ONES` (25) | SK16.2 Table 5, byte 3 | "0 1 0 0 48 kHzr" | verified (AN22 notes its consumer data partly came from IEC958 drafts) |
| K16.9 | V = 0 means the sample is fit for conversion to analogue | TASK idle and data frames | SK16.1 2.5 | "The validity bit shall be logic “0” if the audio sample word is suitable" | verified |
| K16.10 | Consumer channel status: bit 0 = 0 consumer, bit 1 = 0 audio, bit 2 = 1 copy permitted, bits 3 to 5 = 000 no pre-emphasis, bits 6 and 7 = 00 mode 0, category 0000000 general | TASK channel status; judge `CS_ONES` (2) | SK16.2 Table 4 | "1 Copy permitted / copyright not asserted" | verified (as K16.8) |
| K16.11 | Block bits 28 and 29 (byte 3 bits 4, 5) give clock accuracy: 00 Level II (±1000 ppm), 01 Level III variable pitch, 10 Level I (±50 ppm) | TASK channel status; judge `CS_ONES` (29) | SK16.2 Table 5, byte 3 | "0 1 Level III, variable pitch" | verified (as K16.8) |
| K16.12 | Level III sampling-frequency accuracy is ±12.5% | TASK rate; report | SK16.3 section 7 table | "IEC60958 sampling frequency accuracy ... Level III (±12.5%)" | verified (a receiver datasheet, not the standard) |
| K16.13 | Unit interval = the shortest nominal interval of the code (one state, a cell); a transmitter's intrinsic jitter is below 0.025 UI peak | TASK timing tolerance; judge exact grid | SK16.1 2.1.13, 6.2.5.1 | "shall be less then 0,025 UI when measured with the intrinsic-jitter measurement filter" | verified for AES3 (professional); the IEC 60958-3 consumer limit is **unverified** |
| K16.14 | Channel status is a 192-bit block per channel; bit 0 is in the frame with Z | TASK channel status; judge `cs_bit` | SK16.1 4, SK16.2 | "The first bit of each block is carried in the Frame with preamble "Z"." | verified |
| K16.15 | Consumer channel status: reserved areas are sent as 0; byte n bit k is block bit 8n + k | TASK channel status (all other bits 0) | SK16.2 Fig. 6 and text | "All areas listed as "reserved" must be transmitted as a 0." | verified (as K16.8) |
| K16.16 | 128 states (cells) per frame: 2 subframes x 32 slots x 2 states | TASK rate (cell = CLK_HZ / 6,144,000 at 48 kHz); judge `cell` | SK16.1 6.1 (and K16.1, K16.5, K16.7) | "The upper frequency is 128 times the maximum frame rate" | verified (derived) |
| K16.17 | A Level III receiver accepts 28 to 108 kHz continuously | report (46.875 and 48.828 kHz are receivable) | SK16.3 | "decode a biphase input signal through its sampling-frequency range of 28 kHz to 108 kHz" | verified (one receiver) |
| K16.18 | S/PDIF is IEC 60958 (consumer, "type II"); it uses the AES3 subframe, coding, preambles and block | TASK title; applying SK16.1 to S/PDIF | SK16.5, SK16.2 | "S/PDIF is standardised in IEC 60958 as IEC 60958 type II" | **unverified** against IEC 60958 itself (not fetched); SK16.2 treats both alike |
| K16.19 | The decoder names Z "B", X "M", Y "W" (pulse patterns 3-1-1-3, 3-3-1-1, 3-2-1-2 cells) | judge `SIGROK_PRE` | SK16.6 decode_preamble | "elif self.preamble == [2, 1, 1, 2]:" | verified (code) |
| K16.20 | The decoder stops with an error if its shortest pulse is 3 samples or fewer | report (bench at 1 MS/s cannot decode) | SK16.6 find_third_pulse_width | "if self.clocks[0] <= 3:" | verified (code) |
| K16.21 | The decoder's "Audio" value is slots 4 to 27 read LSB first; it does not check parity, block length or channel status | judge `decoded` (sample = Audio >> 8) | SK16.6 decode_stream | "sam_rot = str(a[0]) + sam_rot" | verified (code) |

## Order 17: `usb_power_delivery` (USB Power Delivery)

Copies are in `fetch/` (the zip, the two PDFs extracted from it with their
`pdftotext -layout` text, the library page, the decoder). Every row below
was checked against those copies on 2026-12-16.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK17.1 | USB-IF document library page "USB Power Delivery" (links the zip of SK17.2) | https://www.usb.org/document-library/usb-power-delivery | 06fcb9f925d5fc57 | fetched 2026-12-16 |
| SK17.2 | USB Power Delivery Specification Revision 3.3, Version 1.0, Oct 2026: `USB_PD_R3.3_V1.0_2026_10_16.pdf`, from the zip `USB_PD_R3.3_V1.0.zip` (zip sha256 a7d5f2ddfc8410e6) | https://usb.org/sites/default/files/USB_PD_R3.3_V1.0.zip | b034a7ffe6bf29af (PDF) | fetched 2026-12-16 |
| SK17.3 | USB Power Delivery Specification Revision 2.0, Version 1.3, 2017-01-12 (`companion_specs/` in the same zip) | as SK17.2 | 13ec64f288c9fc66 (PDF) | fetched 2026-12-16 |
| SK17.4 | sigrok decoder `usb_power_delivery/pd.py` at libsigrokdecode commit 71f4514 (byte-identical to the pinned copy in `~/.cache/keyer-sigrok/71f4514/`) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/usb_power_delivery/pd.py | 8b2b2c51e8fd7e18 | fetched 2026-12-16 |

The decoder names no reference of its own; the sigrok wiki has no page for
it (https://sigrok.org/wiki/Protocol_decoder:Usb_power_delivery: HTTP 404 on
2026-12-16).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K17.1 | A packet is preamble, SOP*, header and data objects (4b5b), CRC (4b5b), EOP; the whole packet is BMC coded on CC. | TASK "The frame"; judge `frame_bits`, `parse_run` | SK17.2 5.3.1.1 | "Once 4b/5b encoded, the entire Packet Shall be transmitted using BMC over CC." | verified |
| K17.2 | The preamble is 64 bits alternating, starting with 0 and ending with 1, BMC coded, not 4b5b coded. | TASK; judge `frame_problems` (preamble) | SK17.2 5.3.1.1.1 | "64-bit sequence of alternating 0s and 1s, starting with a "0"" | verified |
| K17.3 | The 4b5b table: 0 11110, 1 01001, 2 10100, 3 10101, 4 01010, 5 01011, 6 01110, 7 01111, 8 10010, 9 10011, A 10110, B 10111, C 11010, D 11011, E 11100, F 11101; Sync-1 11000, Sync-2 10001, Sync-3 00110, RST-1 00111, RST-2 11001, EOP 01101; written b4..b0, b0 is sent first. | TASK; judge `ENC` | SK17.2 Table 5.2, Figure 5.1 | "The 5b code values in Table 5.2 Shall be used for K-codes and 4b data." / "First bit transmitted on the wire" (at b0) | verified |
| K17.4 | SOP is Sync-1, Sync-1, Sync-1, Sync-2. | TASK; judge `SOP` | SK17.2 Table 5.3 | "SOP Sync-1 Sync-1 Sync-1 Sync-2" | verified |
| K17.5 | Bytes go in order (the header low byte first: a GoodCRC header 0241h is sent 41h, 02h); each byte as two symbols, low nibble first. | TASK host interface and frame; judge `message`, `frame_bits` | SK17.2 Figure 5.1 | "Bytes are reformatted into nibble order." / "Byte 1 = 41h Byte 2 = 02h"; nibble row "d3 d2 d1 d0 d7 d6 d5 d4" | verified |
| K17.6 | CRC-32 over header and data objects: polynomial 04C11DB7h, initial FFFFFFFFh, bit 0 of each byte first, complemented, sent least significant byte first; the example 41h 02h gives 46B50D97h (equal to zlib.crc32, checked). | TASK; judge `crc32` | SK17.2 5.3.1.1.4, 5.3.1 | "The CRC-32 polynomial Shall be = 04C1_1DB7h." / "The remainder of CRC-32 Shall be complemented." / "(txCrc = 46B50D97h in this example)" | verified |
| K17.7 | EOP is one EOP K-code, not in the CRC. | TASK; judge `frame_bits` | SK17.2 5.3.1.1.5 | "The EOP Shall be a single EOP K-code" | verified |
| K17.8 | BMC: every bit cell starts with a transition; a 1 also has one in the middle of the cell. | TASK; judge `frame_edges`, `parse_run` | SK17.2 Table 5.9 note 1 | "a data bit cell with value 1 will contain a centrally placed 01 or 10 transition" | verified |
| K17.9 | fBitRate 270 / 300 / 330 kbit/s (min / nom / max); tUnitInterval 3.03 to 3.70 us. Common to transmitter and receiver. | TASK rate; judge `RATE_MIN/MAX`, receive tests at 270 and 330 kbit/s | SK17.2 Table 5.9 | "fBitRate 270 300 330 Kbps Bit Rate" | verified |
| K17.10 | Transmit mask: the eye mask leaves the line free to cross mid-level only within 0.015 UI of a bit boundary (X1Tx = 0.015 UI, X14Tx = 0.985 UI) and, for a 1, of the half-bit (X7Tx 0.485, X8Tx 0.515 UI). The judge reads this as "every edge within 0.015 UI of the bit grid". | TASK tolerances; judge `MASK_UI` | SK17.2 Table 5.6, Figures 5.12, 5.13 | "X1Tx 0.015 UI Left Edge of Mask" | verified values; the edge-window reading of the figure is the judge's |
| K17.11 | pBitRate: the bit rate (average over 32 bits) after the preamble stays within 0.25 % of the average over the preamble's last 32 bits. | TASK; judge `DRIFT` | SK17.2 5.3.4.8, Table 5.10 | "pBitRate 0.25 %" / "the average bit rate of the last 32 bits of the Preamble" | verified |
| K17.12 | A transmitter starts the preamble by driving low. | TASK; judge `frame_problems` (first level) | SK17.2 5.3.4 item 2 | "When sending the Preamble, the transmitter Shall start by transmitting a low level." | verified |
| K17.13 | The final bit ends with a trailing edge. If it leaves CC low: hold low tHoldLowBMC (min 1 us), release by tEndDriveBMC (max 23 us after the end of the last bit). If it leaves CC high: high for 1 UI, then low tHoldLowBMC, then release. | TASK; judge `frame_problems` (tail), `frame_edges` | SK17.2 5.3.4 items 4 to 6, Table 5.10, Figures 5.8 to 5.11 | "The transmitter Shall terminate the final bit of the Frame by a trailing edge" / "continue to drive CC high for 1 UI" | verified |
| K17.14 | tInterFrameGap min 25 us, from the end of the last bit of a frame to the first bit of the next preamble, whichever port sent either. | TASK; judge `GAP_NS` | SK17.2 5.3.4.9, Table 5.10 | "tInterFrameGap 25 µs Time from the end of last bit of a Frame" | verified |
| K17.15 | A receiver answers with a GoodCRC whose preamble starts within tTransmit (max 195 us) of the last EOP bit received; the GoodCRC carries the MessageID of the message it acknowledges. | TASK partner; judge `Partner` (30 to 190 us) | SK17.2 7.31.1, 6.1.2, timer table | "the MessageID field for GoodCRC Message Shall match the MessageID" / "tTransmit 195 μs" | verified |
| K17.16 | tReceive 900 / 1000 / 1100 us: the sender's CRCReceiveTimer starts at the last bit of its EOP, stops at the last EOP bit of the GoodCRC; a missing, garbled or wrong GoodCRC is detected when it expires. | TASK outbox timing; judge `RECEIVE_NS`, `status_problems` | SK17.2 7.31.1, timer table | "started when the last bit of the Message EOP has been transmitted" / "tReceive 900 1000 1100 μs" | verified |
| K17.17 | Message header: bit 15 Extended, 14:12 Number of Data Objects, 11:9 MessageID, 8 Port Power Role (SOP), 7:6 Specification Revision (01b 2.0, 10b 3.x), 5 Port Data Role (SOP), 4:0 Message Type; GoodCRC is control type 00001b; control messages have 0 data objects, data messages 1 to 7. | TASK; judge `header`, `messages` | SK17.2 Table 6.2, Table 6.4, 6.1.1 | "00001b GoodCRC" | verified |
| K17.18 | The Specification Revision of a GoodCRC means nothing and is ignored by its recipient; the Port Power Role is not verified by a receiver. | TASK (which header bits the firmware may ignore) | SK17.2 6.1.3, Table 6.2 | "Shall be ignored by the recipient of the Message" / "Shall Not be verified by the receiver" | verified |
| K17.19 | Under Revision 2.0 the Message Type is bits 3:0 and bit 4 is reserved (0). | judge `messages` (no bit 4 under 2.0) | SK17.3 Table 6-1 | "4 N/A Reserved Shall be set to 0" | verified |
| K17.20 | A sender retries nRetryCount = 2 times when CRCReceiveTimer expires. Keyer leaves retries to the host (the firmware reports 0x01 and the host may send the message again). | TASK outbox; report | SK17.2 7.31.1, counter table | "nRetryCount 2" | verified (the deviation is a design choice) |
| K17.21 | The decoder: half UI 1.667 us (UI_US = 1e6/600000), an interval over 2.5 us is a 0, a gap over 5 us ends a packet, it wakes every 1 ms, ignores bursts under 50 edges, checks the CRC with zlib.crc32 over the header and data objects, reads a 5-bit type only for revision 3.x, and raises KeyError on a control type it does not name (over 21). It needs the trailing edge to see the EOP (tried: without it, "No EOP"). Polarity does not matter to it. | TASK judge notes; judge `decoded`, `messages`, `parse_run`, broken test | SK17.4 | "THRESHOLD_US = (UI_US + 2 * UI_US) / 2" / "if len(self.edges) < 50:" | verified (code), behaviour tried on the judge's waveform |
| K17.22 | The receiver tolerates the loss of the first edge. | report (why idle-high is harmless) | SK17.2 5.3.4 item 3 | "The receiver Shall tolerate the loss of the first edge." | verified |

Not used from the sources: collision avoidance (Rp levels, idle detection),
Hard and Cable Reset, SOP'/SOP'' and Extended messages, the analogue limits
(vSwing, rise and fall times, zDriver); a logic-level bench line has none of
them.

## Order 18: `dali` (DALI)

Fetched 2026-12-16 with curl into `fetch/`. Status words: **decoder** = read
in sigrok's decoder at the pinned commit (the judge itself); **vendor** =
quoted from a fetched manufacturer document that states or cites IEC
62386-101; **unverified** = no fetched source. The standard itself (IEC
62386-101 ed. 1 and ed. 2) could not be fetched: the IEC preview URL now
returns a shop page (SK18.7) and the DALI Alliance specification download
needs a member login (SK18.8). Every vendor fact is therefore one step from
the standard; where the two editions differ, the judge takes the stricter
figure and says which.

### Sources

| id | document | URL | sha256 (16) | fetched |
|---|---|---|---|---|
| SK18.1 | sigrok `dali` decoder, `pd.py` (and `lists.py` d3288cd4d689d49d), pinned commit 71f4514 | `~/.cache/keyer-sigrok/71f4514/dali/pd.py` | a2ea68e098c34264 | read 2026-12-16 (pinned copy) |
| SK18.2 | Microchip AN1465, "Digitally Addressable Lighting Interface (DALI) Communication" (2012) | https://ww1.microchip.com/downloads/en/AppNotes/01465A.pdf | 70971e9eaeb95b3d | fetched 2026-12-16 |
| SK18.3 | TI SLAA422A, "DALI Implementation Using MSP430 Value Line Microcontrollers" | https://www.ti.com/lit/an/slaa422a/slaa422a.pdf | d1b7048c87850e79 | fetched 2026-12-16 |
| SK18.4 | Microchip TB3200, "UART with DALI Protocol", 1.4 Bus Communication | https://onlinedocs.microchip.com/oxy/GUID-0CDBB4BA-5972-4F58-98B2-3F0408F3E10B-en-US-1/GUID-910C4B97-3A38-4F04-A78A-DF74EE1A3612.html | b36bf9da6d010476 | fetched 2026-12-16 |
| SK18.5 | Microchip PIC18-Q24 data sheet, 35.5 DALI Mode | https://onlinedocs.microchip.com/oxy/GUID-4DC0BAFE-442F-44A7-ABE7-E1836077FFA8-en-US-8/GUID-7C1592E7-3440-43E1-A123-F36BAB2718AB.html | a61b374aff288e30 | fetched 2026-12-16 |
| SK18.6 | Renesas R01AN4653EJ0101, "RL78/G13 DALI-2 Communication driver" (2019; quotes IEC 62386-101 ed. 2.0 tables 18 and 19) | https://www.renesas.com/en/document/apn/rl78g13-dali-2-communication-driver-application-notes-rev101 | 5a650b0723c510a5 | fetched 2026-12-16 |
| SK18.7 | IEC webstore preview of IEC 62386-101 ed. 2.0 (failed: an HTML shop page, no standard text) | https://webstore.iec.ch/preview/info_iec62386-101%7Bed2.0%7Db.pdf | c3337c41f57afe1a | fetched 2026-12-16 |
| SK18.8 | DALI Alliance specification download page (failed: member login) | https://www.dali-alliance.org/specifications/download.html | 88f9634aa9387b10 | fetched 2026-12-16 |
| SK18.9 | DALI Alliance technical note "DALI-2" v3 | https://www.dali-alliance.org/data/downloadables/1/2/7/1711_technical-note-dali-2_v3.pdf | d6ae0a873aa22efa | fetched 2026-12-16 |

The sigrok wiki page of the decoder (`Protocol_decoder:DALI`) returned 404
(fetch/Protocol_decoder_DALI, 2f84d2ce76c221e5); the decoder names no other
reference.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K18.1 | Forward frame: start bit, 8 address bits, 8 data bits, 2 stop bits (idle); MSB first | TASK.md frame; judge `frame_bits`, 17-bit check | SK18.2 p.4 | "one Start bit, eight address bits, eight data bits and two Stop bits" | vendor |
| K18.1b | Backward frame: start bit, 8 data bits, 2 stop bits, MSB first | TASK.md reply; `Gear` | SK18.2 p.4 | "one Start bit, eight data bits and two Stop bits" | vendor |
| K18.2 | Manchester: a 1 is a rising edge mid-bit (low then high on the bus), a 0 falling; start bit is a 1; idle is the high level | TASK.md coding; `halves` | SK18.4; SK18.2 p.2 (idle); SK18.1 (bit = second-half level, default polarity active-low, idle 1) | "a logic ' 1 ' represents a rising-edge transition that occurs during a bit period" | vendor + decoder |
| K18.3 | 1200 bit/s; Te (half-bit) = 416.67 us; bit 833.33 us | TASK.md rate; `te()` | SK18.2 p.5; SK18.4 | "'Te' is used to indicate half-bit time, which is 416.67 µs" | vendor |
| K18.4 | Rate tolerance +-10% (DALI 1): half-bit 378.8 to 463.0 us, double 757.6 to 925.9 us (derived: 1/(2 x 1320) to 1/(2 x 1080) s) | TASK.md tolerances; `HALF_MIN/MAX`; gear's reply rates | SK18.2 p.3 | "1200 bps with an acceptable range of ± 10%" | vendor |
| K18.5 | DALI-2 transmitter: half-bit 366.7 to 466.7 us, double 733.3 to 933.3 us; stop condition at least 2450 us | TASK.md tolerances (K18.4 is inside it, so the judge uses K18.4) | SK18.6 Table 4-18 | "Half bit time tHIGH, tLOW 366.7us 416.7us 466.7us" | vendor |
| K18.6 | DALI-2 receiver (IEC 62386-101 ed. 2 tables 18, 19): half-bit 333.3 to 500 us, double 666.7 to 1000 us, stop condition from 2400 us | judge's receiver `parse_frame`, `Gear`, `frames_of` | SK18.6 Tables 4-8, 4-10 | "333.3µs 416.7µs 500µs Half bit" | vendor |
| K18.7 | At least 22 Te (9.17 ms) between consecutive forward frames (DALI 1) | TASK.md settling; `timing_problems` | SK18.2 p.5; SK18.3 4.4 | "The time between two consecutive forward frames is at least 22 Te." | vendor |
| K18.8 | Backward frame starts 7 to 22 Te after the forward frame (DALI 1); 5.5 to 10.5 ms (DALI-2) | TASK.md listening window; `Gear` delays (2.92 to 10.5 ms, the union) | SK18.2 p.5; SK18.4 | "no sooner than 5.5 ms ... and no later than 10.5 ms" | vendor |
| K18.9 | At least 22 Te after a backward frame before the next forward frame (DALI 1); 2.4 ms (DALI-2) | TASK.md settling (22 Te, the stricter) | SK18.2 p.5; SK18.4 | "The time between backward frame and forward frame is at least 22 Te." | vendor |
| K18.10 | Address byte YAAAAAAS: Y=0 short address, 100AAAAS group, 1111111S broadcast; S=0 arc power, S=1 command | TASK.md (meaning of the bytes; the firmware sends them as given) | SK18.2 p.5 | "Address byte for broadcast: 1111 111S" | vendor |
| K18.11 | A reply 0xFF means yes; no reply (idle) means no | TASK.md outbox (0x00 0x00 is a valid answer) | SK18.2 p.5 | "If a response is expected and the line stays Idle, response is considered a 'No'" | vendor |
| K18.12 | DALI-2 adds 24-bit forward frames (between control devices) | report.md (not judged: the decoder cannot read them) | SK18.9; SK18.5 | "24-bit frames defined, and 20 & 32 bit frames reserved" | vendor |
| K18.13 | The decoder takes Te = 833.3 us / 2 from the sample rate, treats 1.5 Te without an edge as a half-bit, and annotates only frames of 17 or 9 bits; it has no error annotation | judge `decoded` (a wrong frame shows as a missing or different raw row) | SK18.1 `metadata`, `decode`, `handle_bits` | "if len(self.bits) == 17 or len(self.bits) == 9:" | decoder |
| K18.14 | DALI-2 settling time between forward frames of 13.5 ms and more by priority (multi-master) | report.md only; not judged | none (memory) | - | unverified |

## Order 19: `ir_rc5` (Philips RC-5)

All fetched 2026-12-16 into `fetch/` with curl. sha256 is the first 16 hex
digits of the file as fetched.

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SK19.1 | Philips Semiconductors, SAA3010 "Infrared remote control transmitter RC-5", product specification, June 1989 (NXP's copy, via the Internet Archive) | https://web.archive.org/web/20150714070639id_/http://www.nxp.com:80/documents/data_sheet/SAA3010_CNV_2.pdf | a20d6fabfc5c5770 | fetched 2026-12-16 |
| SK19.2 | Vishay Semiconductors, "Data Formats for IR Remote Control", document 80071, rev. 2.3, 26 Jun 2024 | https://www.vishay.com/docs/80071/dataform.pdf | e98baa276bf55d63 | fetched 2026-12-16 |
| SK19.3 | Vishay Semiconductors, TSOP382.., TSOP384.. "IR Receiver Modules for Remote Control Systems", document 82491 | https://www.vishay.com/docs/82491/tsop382.pdf | 5f81c36aa02e9901 | fetched 2026-12-16 |
| SK19.4 | Philips Semiconductors, SAA3049A IR remote control decoder datasheet (NXP's copy, via the Internet Archive); fetched for RC-5 receive tolerances, has none; not used | https://web.archive.org/web/20150714070647id_/http://www.nxp.com:80/documents/data_sheet/SAA3049A_2.pdf | e8c32f2202d8c117 | fetched 2026-12-16 |
| SK19.5 | SB-Projects, "Philips RC-5 Protocol" (secondary: a hobbyist reference, not Philips) | https://www.sbprojects.net/knowledge/ir/rc5.php | ec54ed8ed77fc4fd | fetched 2026-12-16 |
| SK19.6 | Wikipedia, "RC-5" (secondary; not used) | https://en.wikipedia.org/wiki/RC-5 | 6034d25e57132212 | fetched 2026-12-16 |
| SK19.7 | sigrok wiki, "Protocol decoder:Ir_rc5": HTTP 404, the page does not exist (the decoder list links it as a red link) | https://sigrok.org/wiki/Protocol_decoder:Ir_rc5 (list: https://sigrok.org/wiki/Protocol_decoders) | 4245b21f2752b566 (404 page), 3e3f733abce4ac82 (list) | fetched 2026-12-16 |
| SK19.8 | libsigrokdecode `ir_rc5` decoder at the pinned commit 71f4514 (`pd.py`; the repository's pinned copy, read in full, not refetched) | ~/.cache/keyer-sigrok/71f4514/ir_rc5/pd.py | ca8c8aa25bf55d7b | pinned copy, read 2026-12-16 |

The decoder source names no reference document and its wiki page does not
exist (SK19.7), so the Philips datasheet (SK19.1) is the primary source.
No Philips RC-5 specification as such is public; the SAA3010 is Philips's
own RC-5 transmitter chip.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K19.1 | A frame: two start bits, both logic 1; one control (toggle) bit; 5 system bits; 6 command bits | TASK.md K19.1; judge `frame_levels` | SK19.1 p. 6 "Outputs" | "Start part −1.5 bits (2 × logic 1)" | verified |
| K19.1a | System and command bits are sent MSB first | TASK.md K19.1; `frame_levels` | SK19.1 Fig. 4 (page 7, read from the rendered figure); SK19.5 agrees | Fig. 4 labels "MSB ... LSB" over the system bits and over the command bits | verified |
| K19.2 | Biphase: on the DATA output, logic 1 is low then high, logic 0 high then low | TASK.md K19.2; `frame_levels` | SK19.1 Fig. 5 (page 7, rendered figure) | "Fig.5 Biphase transmission technique." | verified |
| K19.2a | DATA high is the burst: MDATA is DATA modulated by the carrier; a logical one has its burst in the second half | TASK.md K19.2 | SK19.1 p. 6; SK19.5 (secondary) agrees | "MDATA transmits the generated information modulated by 1/12 of the oscillator frequency" | verified |
| K19.2b | An IR receiver module's output is active low (low during a burst), so the demodulated line idles high | TASK.md role, K19.2; judge polarity and idle checks | SK19.3 Fig. 1 | "Fig. 1 - Output Active Low" | verified |
| K19.3 | Bit time 1.778 ms (typ.), 768 oscillator periods | TASK.md K19.3; judge `HALF_HZ` | SK19.1 Fig. 5 note | "1 bit-time = 3.2^8 × TOSC = 1.778 ms (typ.)" | verified |
| K19.3a | Carrier 36 kHz; each bit is half a bit time idle and half a burst of 32 pulses, so H = 32/36000 s = 1/1125 s = 888.9 us | TASK.md K19.3; judge `HALF_HZ` | SK19.2 p. 2 | "half a bit period with a burst of 32 pulses" | verified (SK19.2's figure labels the half-bit "868 µs (32 cycles of 36 kHz)": 868 is inconsistent with its own 32 cycles and with SK19.1's 1.778 ms; not used) |
| K19.4 | The code repeats every 64 bit times (113.778 ms; SK19.2: 114 ms) | TASK.md K19.4; judge `REPEAT_BITS`, timing check | SK19.1 Fig. 4 note | "repetition time = 4 × 16 bit-times" | verified |
| K19.5 | The toggle bit changes its value at each new key press | TASK.md K19.5 (the host chooses T) | SK19.2 p. 2 | "The toggle bit changes its value at each new key-press." | verified |
| K19.5a | T keeps its value in the repeats of a held key | TASK.md K19.5, marked unverified there; not checked | SK19.5 only (secondary) | "The toggle bit will retain the same logical level during all of these repeated messages." | unverified (secondary only) |
| K19.6 | Extended RC-5: S2 carries command bit 6, inverted (commands 64 to 127) | not used: the judge uses `protocol=standard`; report.md | SK19.5 only (secondary); SK19.8 implements it | "The value of S2 must be inverted to get the 7th command bit" | unverified (secondary only) |
| K19.7 | A receiver module stretches or shortens output pulses by up to 5 carrier periods (about 139 us at 36 kHz) | report.md (the judge's 1% is far stricter than real receivers) | SK19.3 p. 2 | "tpi - 5/fo < tpo < tpi + 5/fo" | verified |
| K19.8 | The decoder: half-bit int(samplerate × 1.78 ms / 2); an edge gap is short in 0.5 to 1.5 half-bits, long in 1.5 to 2.5, anything else resets it silently; its first edge (of the polarity's level) is S1's mid edge; no warning or error annotations; options polarity (default active-low) and protocol (standard, extended) | TASK.md "What the decoder needs"; judge `decoded`, `STACK` | SK19.8 `metadata`, `edge_type`, `decode` | "One bit: 1.78ms (one half low, one half high)." | verified (read; the judge's self-check shows an inverted line decodes the same) |

The 1% timing tolerance of the judge is the judge's choice, not a figure of
any source: SK19.1 gives the bit time as typical only (768 periods of the
chip's oscillator, whose tolerance the datasheet does not state).

## Order 20: `st7735` (Sitronix ST7735)

All sources fetched 2026-12-16 with curl into `fetch/` (PDFs converted with
`pdftotext -layout` for searching; the `.txt` files are derived, not sources).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK20.1 | Sitronix ST7735 datasheet V2.1, 2010-02-01 (the reference the decoder's `__init__.py` names) | http://www.displayfuture.com/Display/datasheet/controller/ST7735.pdf | ff5c5b5189dbcd41 | fetched 2026-12-16 |
| SK20.2 | Sitronix ST7735R datasheet V0.2, 2009-08-05 (cross-check) | https://cdn-shop.adafruit.com/datasheets/ST7735R_V0.2.pdf | 8940ff246d9b1743 | fetched 2026-12-16 |
| SK20.3 | Sitronix ST7735S datasheet V1.1, 2011-11-21 (cross-check) | https://www.waveshare.com/w/upload/e/e2/ST7735S_V1.1_20111121.pdf | 37b93f0ef6d5ac0b | fetched 2026-12-16 |
| SK20.4 | Sitronix ST7735 datasheet V1.9, 2010-01-20 (cross-check, same chapter 9.3 text as SK20.1) | https://cdn-shop.adafruit.com/datasheets/ST7735.pdf | e6ef59b9d5cf41dc | fetched 2026-12-16 |
| SK20.5 | sigrok decoder `st7735`, `pd.py`, libsigrokdecode at the pinned commit 71f4514 (identical to `~/.cache/keyer-sigrok/71f4514/st7735/pd.py`) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/st7735/pd.py | 6c6e5eb782dabff9 | fetched 2026-12-16 |
| SK20.6 | the same decoder's `__init__.py` | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/st7735/__init__.py | f6c2506992b56c80 | fetched 2026-12-16 |

### Facts

Quotes are from SK20.1 unless the source column says otherwise; SK20.2 to
SK20.4 carry the same sentences in their chapter 9.3 except where noted.

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K20.1 | The 4-line serial interface uses CSX, D/CX, SCL and SDA. | TASK pins; judge `PINS` | SK20.1 sec. 9.3 | "4-line serial interface use: CSX (chip enable), D/CX (data/ command flag), SCL" | verified |
| K20.2 | D/CX low marks a command byte, high a parameter or RAM data byte. | TASK host interface; judge `expected` | SK20.1 sec. 9.3.1 | "If D/CX is \"low\", the transmission byte is interpreted as a command byte." | verified |
| K20.3 | Bytes are sent most significant bit first. | TASK; judge model | SK20.1 sec. 9.3.1 | "The MSB is transmitted first." | verified |
| K20.4 | SDA (MOSI) is sampled on the rising edge of SCL. | TASK mode 0; timing rule on MOSI | SK20.1 sec. 9.3.1 | "SDA is sampled at the rising edge of SCL." | verified |
| K20.5 | In 4-line mode D/CX is sampled on the 8th rising edge of SCL. | TASK DC rule (the datasheet's view) | SK20.1 sec. 9.3.1 | "D/CX is sampled when ... 8th rising edge of SCL (4-line serial interface)" | verified |
| K20.6 | CSX high initialises the interface; its falling edge starts a transmission; SCL is ignored while CSX is high. | TASK CS framing | SK20.1 sec. 9.3.1 | "A falling edge on CSX enables the serial interface and indicates the start" | verified |
| K20.7 | If CSX stays low, the next byte follows at the next rising edges (CS may span several bytes). | TASK (one CS window per transaction) | SK20.1 sec. 9.3.1 | "If CSX stays low after the last bit of command/data byte" | verified |
| K20.8 | 4-line write timing minima: serial clock cycle 66 ns; SCL high 30 ns, low 30 ns. | judge `T_SCYCW T_SHW T_SLW`; TASK rate | SK20.1 table 8.3.1 | "TSCYCW Serial clock cycle (Write) 66 ns" | verified (SK20.2, SK20.3 give 15 ns for high and low) |
| K20.9 | CS setup 15 ns and hold 15 ns (write), CS high pulse 40 ns. | judge `T_CSS T_CSH T_CHW` | SK20.1 table 8.3.1 | "TCSS Chip select setup time (write) 15 ns" | verified (SK20.2, SK20.3 4-line tables give 45 ns setup and hold) |
| K20.10 | Data setup 10 ns and hold 10 ns around the SCL rising edge. | judge `T_SDS T_SDH` | SK20.1 table 8.3.1 | "TSDS Data setup time 10 ns" | verified |
| K20.11 | D/CX hold 10 ns. D/CX setup is printed as 0 ns in SK20.1 (in the max column) and 10 ns min in SK20.2 and SK20.3. | judge `T_DCH`; TASK DC rule | SK20.1, SK20.2, SK20.3 table 8.3.1 | "TDCH D/CX hold time 10 ns" | verified (setup: the copies differ; the sheet's rule exceeds both) |
| K20.12 | SCL may be stopped between transfers, so any slower clock is allowed (no minimum rate). | TASK rate (1 MHz, 125 kHz on the bench) | SK20.1 sec. 9.3 | "so it can be stopped when no communication is necessary" | verified |
| K20.13 | The decoder takes MOSI at SCL's rising edge and completes a bit at the falling edge, MSB first; it reads D/C at the 8th falling edge, not the 8th rising edge. | TASK DC rule (stricter than K20.5) | SK20.5 `decode` | "ann = Ann.DATA if dc else Ann.CMD # DC = low for commands." | verified (and shown in `test_st7735_selfcheck_limits`) |
| K20.14 | The decoder ignores (and resets on) any SCL edge seen with CS high, including the 8th falling edge: CS must still be low there. | TASK CS rule | SK20.5 `decode` | "if cs == 1: # Wait for CS = low, ignore the rest." | verified (and shown in `test_st7735_selfcheck_limits`) |
| K20.15 | The decoder puts commands and data in one row "Fields" as two hex digits; the classes are `command` and `data`. | judge `decoded` (one `-A` run per class) | SK20.5 `annotations` | "('fields', 'Fields', (Ann.CMD, Ann.DATA))," | verified |
| K20.16 | The decoder has channels cs, clk, mosi, dc and no options; it reads no MISO. | judge `STACK`; report (reads not judged) | SK20.5 `channels` | "{'id': 'dc', 'name': 'DC', 'desc': 'Data or command'}" | verified |

## Order 21: `seven_segment` (seven-segment display)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK21.1 | Maxim MAX7219/MAX7221 data sheet, "Serially Interfaced, 8-Digit LED Display Drivers", 19-4452 Rev 4, 7/03 (manufacturer's document; analog.com refused the download three times with HTTP/2 INTERNAL_ERROR, so this is the same PDF from Adafruit's datasheet mirror) | https://cdn-shop.adafruit.com/datasheets/MAX7219.pdf | 21b1655275dae6dd | fetched 2026-12-16 |
| SK21.2 | Kingbright SC56-11EWA data sheet, 14.22 mm single digit numeric display, DSAP6671 Rev V.1A, 03/04/2019 | https://www.kingbrightusa.com/images/catalog/SPEC/SC56-11EWA.pdf | 53086ff4ddd26f56 | fetched 2026-12-16 |
| SK21.3 | sigrok libsigrokdecode `decoders/seven_segment/pd.py` at commit 71f451443029322d57376214c330b518efd84f88 (the pinned decoder; byte-identical to ~/.cache/keyer-sigrok/71f4514/seven_segment/pd.py) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/seven_segment/pd.py | 070343a0224bb0ed | fetched 2026-12-16 |

The sigrok wiki page `Protocol_decoder:Seven_segment` was fetched too; it
is empty ("There is currently no text in this page") and is not a source.
The decoder's source names no datasheet or standard.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K21.1 | Code-B font: 0x0-0x9 digits, 0xA '-', 0xB E, 0xC H, 0xD L, 0xE P, 0xF blank, with segments (bit 6 = A ... bit 0 = G) 7E 30 6D 79 33 5B 5F 70 7F 7B 01 4F 37 0E 67 00 (Table 5) | TASK.md font; judge `FONT` | SK21.1 p. 8 | "The decode-mode register sets BCD code B (0-9, E, H, L, P, and -)" | verified |
| K21.2 | In code-B mode only the low nibble selects the character; D7 is the decimal point, outside the decoder | TASK.md host interface (bits 7:4 ignored, no DP) | SK21.1 p. 7 | "looks only at the lower nibble of the data in the digit registers (D3–D0)" | verified |
| K21.3 | Segment layout (A top, B upper right, C lower right, D bottom, E lower left, F upper left, G middle) and no-decode bit order D7..D0 = DP A B C D E F G (Table 6) | TASK.md pins and bit order; judge `FONT`, `KNOWN` | SK21.1 p. 8; SK21.3 comment | "data bits D7–D0 correspond to the segment lines" | verified |
| K21.4 | The driver sources segment current into a common-cathode display: a segment is lit while its line is high | TASK.md polarity; decoder option polarity=common-cathode | SK21.1 p. 1, p. 8; SK21.2 p. 1 | "The peak current sourced from the segment drivers"; "Common Cathode, Rt. Hand Decimal" | verified |
| K21.5 | Display scan rate 500 (min) 800 (typ) 1300 (max) Hz with 8 digits scanned: one digit slot is 1/(8 f) = 96 to 250 us; 160 us (f = 781.25 Hz) is inside | TASK.md rate; judge `SLOT_TICKS`, `TICK_HZ` | SK21.1 p. 2 (electrical characteristics), p. 9 | "typical display scan rate of 800Hz with 8 digits displayed" | verified |
| K21.6 | Interdigit blanking at least 1/32 of the cycle; the brightest setting is 31/32 on (Table 7). Read here as: per digit slot, at most 31/32 lit and at least 1/32 blank | TASK.md 155 us lit + 5 us blank; judge `ON_TICKS`, `OFF_TICKS` | SK21.1 p. 8 | "The minimum interdigit blanking time is set to 1/32 of a cycle." | verified (the reading of "cycle" as one digit slot is this judge's) |
| K21.7 | The display is blank at power-up | TASK.md start-up (blank first, within 2 us); judge `BLANK_BY_NS` | SK21.1 p. 1 | "Display Blanked on Power-Up" | verified |
| K21.8 | The decoder needs channels A to G (DP optional), waits for any change, and annotates the state that just ended when that state is in its table; with show_unknown=no an unknown state gives nothing; polarity common-cathode reads high as lit | TASK.md "what the decoder needs"; judge `STACK`, `decoded` | SK21.3 | "Emit annotation when conversion succeeded." | verified |
| K21.9 | The decoder's table: 62 patterns (listed in TASK.md and in the judge's `KNOWN`); P (67) reads as lower-case 'p' | TASK.md decoder table; judge `KNOWN`, `TEXT` | SK21.3 | "(1, 1, 0, 0, 1, 1, 1): 'p'," | verified |

No source gives a tolerance on a digit's lit or blank time, a limit on
how long a change of character may take, or a start-up time; the
tolerances in TASK.md (+-1 us, 1 us, 2 us, 5 us, 10 us) are this task's own and the
sheet says so.

## Order 22: `aud` (SH Advanced User Debugger)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK22.1 | Renesas, SH-2E SH7058 F-ZTAT Hardware Manual, REJ09B0046-0300H, Rev. 3.00 (2004-09), 1132 PDF pages. The document the decoder cites ("rej09b0046 - SH7058 Hardware manual"). | https://www.renesas.com/en/document/mah/sh-2e-sh7058-f-ztat-tm-hardware-manual | 9c17aecfbe14 | fetched 2026-12-16 |
| SK22.2 | Renesas, SH-2E SH7055S F-ZTAT Hardware Manual, REJ09B0045-0200, Rev. 2.00 (2003-07). Second AUD chip, used only to corroborate SK22.1. | https://www.renesas.com/document/man/sh-2e-sh7055s-hardware-manual | 359963cd6e34 | fetched 2026-12-16 |
| SK22.3 | The decoder's own reference URL (`aud/__init__.py`): now redirects to the Renesas home page, no document. Kept to show it was tried. | http://www.renesas.eu/products/mpumcu/superh/sh7050/sh7058/Documentation.jsp | 44d964176386 | fetched 2026-12-16 |
| SK22.4 | sigrok wiki, Protocol decoder:Aud (names the same manual and its AUD and AC-characteristics chapters). Secondary. | https://sigrok.org/wiki/Protocol_decoder:Aud | 89c617ec2d88 | fetched 2026-12-16 |
| SK22.5 | sigrok decoder `aud` at the pinned commit 71f4514 (`~/.cache/keyer-sigrok/71f4514/aud/pd.py`). What the judge runs; not a source of the protocol. | (local, pinned) | - | read 2026-12-16 |

Copies: `fetch/sh7058_hwm.pdf` (text: `fetch/hwm.txt`), `fetch/sh7055s_hwm.pdf`
(text: `fetch/sh7055s.txt`), `fetch/renesas_eu.html`, `fetch/sigrok_wiki_aud.html`.
Page numbers are the manual's printed ones ("page N of 1086"); figure 27.26
was read from the rendered page (PDF page 1040), figure 20.2 from PDF page 777.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K22.1 | In branch trace mode AUDCK is an output carrying the peripheral clock P-phi; it is the clock AUDATA is synchronised to. | TASK role, pins; judge CK | SK22.1 s.20.2.1 p.732 | "This pin outputs the peripheral module operating frequency (Pφ)." | verified |
| K22.2 | The branch trace clock cycle tBTCYC is exactly one tcyc, and tcyc (the CK / P-phi clock) is 50 to 100 ns, i.e. AUDCK is 10 to 20 MHz. The SH7055S gives the same range (AUDCK = phi/2, tcyc 25 to 50 ns, tBTCYC = 2 tcyc). | TASK rate; judge CK_MIN_NS, CK_MAX_NS; report (rate) | SK22.1 table 27.17 p.996 and table 27.7 p.976; SK22.2 p.634, tables 26.7 p.881 and p.901 | "Branch trace clock cycle tBTCYC 1 1 tcyc" / "Clock cycle time tcyc 50 100 ns" | verified |
| K22.3 | AUDCK duty cycle 40 to 60 %. | TASK rate; judge DUTY_MIN, DUTY_MAX | SK22.1 table 27.17 p.996 | "Branch trace clock duty tBTCKW 40 60 %" | verified |
| K22.4 | AUDATA3-0 and AUDSYNC change after an AUDCK rising edge: delay at most 40 ns from that rise (tBTDD, tBTSD), held at least 0 ns past the next rise (tBTDH, tBTSH). The edge is the rising one in figure 27.26. | TASK timing; judge DELAY_MAX_NS | SK22.1 table 27.17 p.996, figure 27.26 p.997 | "Branch trace data delay time tBTDD — 40 ns" | verified (edge read from the figure) |
| K22.5 | AUDSYNC (active low) is high while no valid data is output and low while an address is output. | TASK frame; judge parse | SK22.1 s.20.2.1 p.732 | "High: Valid data is not being output / Low: An address is being output" | verified |
| K22.6 | While waiting for a branch address, AUDATA constantly outputs 0011, clocked by AUDCK (figure 20.2 shows two 0011 periods before the first frame). | TASK idle; judge IDLE, LEAD_IDLE | SK22.1 s.20.2.1 p.732, s.20.3.2 p.733, fig. 20.2 p.734 | "When waiting for branch destination address output, these pins constantly output 0011." | verified |
| K22.7 | A branch is announced by one AUDCK period of 10xx with AUDSYNC high; then AUDSYNC goes low and the address nibbles follow. AUDATA3 is the most significant bit of the nibble (AUDATA3-2 carry the "10"). | TASK frame; judge stream | SK22.1 s.20.2.1 p.732, s.20.3.2 p.733 | "branch destination address output after 1-clock output of 1000 (in the case of 4-bit output)" | verified |
| K22.8 | The size code xx: 00 when A31-A4 match the previous fully output address (1 nibble), 01 when A31-A8 match (2), 10 when A31-A16 match (4), 11 otherwise (8 nibbles). | TASK frame; judge size_code | SK22.1 s.20.2.1 p.732 | "00 Address bits A31–A4 match; 4 address bits A3–A0 are to be output" | verified |
| K22.9 | Address nibbles are output least significant first: A3-A0, A7-A4, ..., A31-A28. | TASK frame; judge stream | SK22.1 s.20.2.1 p.732 | "The output order is A3–A0, A7–A4, A11–A8, A15–A12, A19–A16" | verified |
| K22.10 | The compared address is the previous fully output address; it starts at 0. | TASK frame; judge size_code (last = 0) | SK22.1 s.20.3.2 p.733 | "The initial value of the compared address is H'00000000." | verified |
| K22.11 | After the last address nibble, AUDSYNC is negated and 0011 is output. | TASK frame; judge parse | SK22.1 s.20.3.2 p.733 | "AUDSYNC is negated and 0011 is output from the AUDATA pins." | verified |
| K22.12 | A later branch during an address output interrupts it (AUDSYNC negated, 10xx again); the interrupted address is not used for the comparison. The judge never asks for this: every frame is completed. | TASK (not used) | SK22.1 s.20.3.2 p.734 | "If another branch occurs during branch destination address output, the later branch has priority" | verified |
| K22.13 | The decoder samples AUDCK rising edges; with nAUDSYNC high it reads a command nibble (8 to B give 1, 2, 4, 8 nibbles), with it low it shifts nibbles in low first, and it annotates the merged 32-bit address as `0x%08X` at the next rise with nAUDSYNC high. It checks no timing. | judge decoded(); TASK | SK22.5 `pd.py` | "pins = self.wait({0: 'r'})" | verified (decoder source) |

## Order 23: `cjtag` (IEEE 1149.7 compact JTAG)

IEEE 1149.7 itself is a paid standard and was not fetched. Every fact below
comes from a vendor manual, a tool's source or the decoder, all fetched
2026-12-16 into `fetch/`. A row is `unverified` when no fetched source
states it. The sheet and the judge say so where they use one.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK23.1 | sigrok `cjtag` decoder, `pd.py` and `__init__.py` at the pinned commit 71f4514 | local `~/.cache/keyer-sigrok/71f4514/cjtag/` | pd.py bed47551103d697d, __init__.py 753098676246e477 | read 2026-12-16 |
| SK23.2 | OpenOCD `src/jtag/drivers/ftdi.c` (OScan1 support, `cjtag_reset_online_activate`) | https://raw.githubusercontent.com/openocd-org/openocd/master/src/jtag/drivers/ftdi.c | 24febede29e9116d | fetched 2026-12-16 |
| SK23.3 | SEGGER Knowledge Base, "J-Link cJTAG specifics" (oldid 22201, edited 2024-11-29) | https://kb.segger.com/J-Link_cJTAG_specifics | d8b9387473507ca7 | fetched 2026-12-16 |
| SK23.4 | Same page on the old SEGGER wiki host (same text) | https://wiki.segger.com/J-Link:cJTAG_specifics | 0687ad50e9c92e02 | fetched 2026-12-16 |
| SK23.5 | TI SWCU185G, CC13x2/CC26x2 Technical Reference Manual, section 6.2 cJTAG (the URL serves revision G, June 2024) | https://www.ti.com/document-viewer/lit/html/SWCU185F/GUID-A9E2E1D6-30A4-4D7F-BCD4-11FBF2AFACD8 | 0a7d5db1a2a75a61 | fetched 2026-12-16 |
| SK23.6 | TI SSYA002C, "IEEE Std 1149.1 (JTAG) Testability Primer" (a reference in the decoder) | https://www.ti.com/lit/an/ssya002c/ssya002c.pdf | e8a4812e8388ae06 | fetched 2026-12-16 |
| SK23.7 | valeriyk, "Разбираем протокол 2-wire JTAG", Habr, 2014-09-23 (the original of the decoder's developers-club reference) | https://habr.com/ru/articles/237885/ | b0ec0aa062041ccc | fetched 2026-12-16 |
| SK23.8 | developers-club.com/posts/237885 (the decoder's reference): the page has no article text now | http://developers-club.com/posts/237885/ | 001b9e0cd2e6b53f | fetched 2026-12-16 |
| SK23.9 | IEEE SA page of IEEE 1149.7-2022 (abstract only; the standard is paid) | https://standards.ieee.org/ieee/1149.7/7703/ | f33dc715edd04142 | fetched 2026-12-16 |
| SK23.10 | Wikipedia, "JTAG" (a reference in the decoder; secondary, no fact taken from it) | https://en.wikipedia.org/wiki/JTAG | 86670be291248a66 | fetched 2026-12-16 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K23.1 | An OScan1 packet is three TCKC bits on TMSC: nTDI, TMS, TDO. | TASK packets; judge `Target`, `dts_events` | SK23.5 Table 6-3; SK23.2; SK23.3 | "OScan1 nTDI TMS TDO nTDI TMS TDO" (SK23.5); "The OScan1 protocol uses 3 TCK cycles" (SK23.2) | verified (vendor) |
| K23.2 | The first bit carries the inverse of TDI. | TASK packets; judge `Target._rise` | SK23.2 | "drive TMSC to the *negation* of the desired TDI value" | verified (vendor) |
| K23.3 | Reset escape: 8 or more TMSC edges while TCKC is high. OpenOCD sends 8. | TASK activation; judge `RESET_EDGES`, `Target._fall` | SK23.3; SK23.2 | "Escape sequence "Reset": >= 8 TMS line state changes while TCK == HIGH" (SK23.3) | verified (vendor) |
| K23.4 | Selection escape: OpenOCD toggles TMSC 6 times while TCKC is high; J-Link toggles 7. The sigrok decoder accepts only exactly 6. That 6 and 7 are both selection in the standard is from memory. | TASK activation; judge `SELECT_EDGES` | SK23.2; SK23.3; SK23.1 | "Drive cJTAG escape sequence for SELECT" (SK23.2, six TMSC edges follow); "if self.escape_edges == 6:" (SK23.1) | verified for 6 (vendor and decoder); the standard's range unverified |
| K23.5 | After the selection escape: OAC 1100, EC 1000, CP 0000, four bits each, bit 0 first (on TMSC at TCKC rising edges: 0,0,1,1, 0,0,0,1, 0,0,0,0). This short form brings a two-pin TAP up in OScan1. | TASK activation; judge `OAC_BITS`, `verdict` | SK23.2; SK23.3 | "OScan1 activation -- OAC = 1100 -> 2 wires" (SK23.2); "Wake-up 2-wire TAP7 only. Boot with OScan format being active" (SK23.3) | verified (vendor) |
| K23.6 | Between the reset escape and the selection escape OpenOCD gives 3 TCKC clocks with TMSC low. | TASK activation; judge `PAD_CLOCKS` | SK23.2 | "3 TCK pulses for padding" | verified (vendor practice); whether the standard requires it is unverified |
| K23.7 | TMSC is low at the rising TCKC edge that starts an escape, and stays put until TCKC is high. | TASK activation; judge W1 | SK23.2 | "rising edge of TCK with TMSC still 0" | verified (vendor) |
| K23.8 | The DTS does not drive TMSC during the TDO bit. | TASK TDO bit; judge W4 | SK23.2 | "drive another TCK without driving TMSC (TDO cycle)" | verified (vendor) |
| K23.9 | The TS releases TMSC at the TCKC rising edge; a keeper holds TMSC at its last driven level. | TASK TDO bit; judge `Target` keeper | SK23.3 | "keeps the TMSC line at the last level that was output" | verified (vendor) |
| K23.10 | IEEE 1149.1 TAP controller: TMS and TDI sampled at the rising TCK edge, TDO changes at the falling edge; the 16-state diagram (Figure 3-3). | TASK scan; judge `NEXT` | SK23.6 | "TMS and TDI are sampled on the rising edge of TCK" | verified |
| K23.11 | In OScan1 the TAP state changes at the third (last) rising edge of the packet. | judge `Target` | SK23.7 | "по третьему (последнему) переднему фронту TCKC в OScan1-пакете" | verified (secondary article) |
| K23.12 | Scan data are shifted least significant bit first. | TASK host interface; judge `bits_to_bytes` | SK23.7 | "задвинуть адрес (0xC) по TDI младшим битом вперед" | verified (secondary article) |
| K23.13 | After the OAC/EC/CP the TAP is taken to be in Test-Logic-Reset (the decoder's assumption, after a Nuclei device; OpenOCD's comment agrees). | TASK first packet; judge `Target` | SK23.1; SK23.2 | "Nuclei cJTAG device asserts a reset during cJTAG online activating" (SK23.1) | decoder behaviour; the standard unverified |
| K23.14 | A 1149.7 TS can be set to sample TMSC on the rising or the falling TCKC edge (SEDGE). | TASK W3 (stable at both edges) | SK23.5 | "SEDGE==0: Sample the TMSC signal with the TCKC signal falling edge" | verified (vendor) |
| K23.15 | In OScan1 the TDO bit is present in non-shift packets as well. | judge `Target` (drives 0 there) | SK23.5 Table 6-3 | "Scan Format Nonshift States ... OScan1 nTDI TMS TDO" | verified; the value outside shift states unverified |
| K23.16 | TCKC rate: no fetched source gives a minimum or maximum. 100 kHz is the judge's choice. J-Link's 500 kHz floor is a workaround for targets without a keeper, not a limit in the standard. | TASK rate | SK23.3 | "requires that cJTAG speeds > 500 kHz are used" | unverified (no limit fetched) |
| K23.17 | Setup, hold and turnaround times of 1149.7: not fetched. The 2 us, T/4 and 1 % margins in TASK are the judge's own, sized for the bench's 1 MS/s analyser. | TASK W2 to W4 | none | | unverified |
| K23.18 | The decoder: takes TMSC at TCKC rising edges; counts TMSC edges between a rising and the next falling TCKC edge; 6 starts the 12-bit OAC, 8 or more means four-wire; in four-wire mode a shift state crashes it. It takes the TDO at the packet's third rising edge, sets Test-Logic-Reset after the 12 bits, and emits a DR bitstring on entering UPDATE-DR, first bit rightmost. | TASK decoder notes; judge `decoded` | SK23.1 | "if self.escape_edges >= 8: self.cjtagstate = CSt.FOUR_WIRE" | verified (decoder source) |
| K23.19 | IEEE 1149.7 two-pin operation serializes IEEE 1149.1 transactions. | report | SK23.9 | "The two-pin operation serializes IEEE 1149.1 transactions" | verified |

## Order 24: `i2s` (Philips I2S)

Copies are in `fetch/`. Fetched with curl on 2026-12-16. nxp.com returned 404
to curl for both the old `acrobat_download` URL (the decoder's own reference)
and UM11732, so both came from the Internet Archive's raw (`id_`) copies of
those same nxp.com URLs.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK24.1 | Philips Semiconductors, "I2S bus specification", February 1986, revised June 5, 1996 (7 pages). The reference named in the decoder's docstring | https://web.archive.org/web/20070927202607id_/http://www.nxp.com/acrobat_download/various/I2SBUS.pdf | 8b745bc8e8a3d8da | fetched 2026-12-16 |
| SK24.2 | NXP UM11732, "I2S bus specification", Rev. 3.0, 17 February 2022 (14 pages). Same text as SK24.1, rebranded, master/slave renamed controller/target | https://web.archive.org/web/20241228132052id_/https://www.nxp.com/docs/en/user-manual/UM11732.pdf | 905d20f3cd7c38f8 | fetched 2026-12-16 |
| SK24.3 | Wikipedia, "I²S" (secondary; cross-check only) | https://en.wikipedia.org/wiki/I%C2%B2S | b69adba679e8c529 | fetched 2026-12-16 |
| SK24.4 | sigrok `i2s` decoder, `pd.py` at the pinned commit 71f4514 (read from the local pinned cache `~/.cache/keyer-sigrok/71f4514/i2s/`, not fetched) | libsigrokdecode `decoders/i2s/pd.py` | c49f3d2090c3359f | read 2026-12-16 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K24.1 | The bus has three lines, SCK, WS and SD; the device that generates SCK and WS is the master (the controller in SK24.2). A transmitter can be the master. | TASK role and pins | SK24.1 3.0, SK24.2 3 | "and the device generating SCK and WS is the master." | verified |
| K24.2 | SCK is a continuous serial clock. | TASK (silence frames, no pause); judge `timing_problems` (clock must not stop) | SK24.1 3.0, SK24.2 3 | "continuous serial clock (SCK);" | verified |
| K24.3 | Serial data is two's complement, MSB first. | TASK byte order; judge `model_edges`, `words_from_edges` | SK24.1 3.1 | "Serial data is transmitted in two's complement with the MSB first." | verified |
| K24.4 | WS = 0 is channel 1 (left), WS = 1 is channel 2 (right). | TASK; judge `frames_of` | SK24.1 3.2 | "WS = 0; channel 1 (left);" | verified |
| K24.5 | WS changes one clock period before the MSB; the MSB of the next word follows one clock period after WS changes (so a word's LSB is sent with WS already showing the next channel). | TASK; judge `words_from_edges`, `model_edges` | SK24.1 3.1 and 3.2 | "The WS line changes one clock period before the MSB is transmitted." | verified |
| K24.6 | The receiver latches data on the leading (rising) edge of SCK; the transmitter may change data on either edge, with restrictions when it uses the leading edge. | TASK; judge hold check and the limits self-check | SK24.1 3.1 | "the serial data must be latched into the receiver on the leading edge" | verified |
| K24.7 | A master generates SCK with HIGH and LOW each at least 0.35 T (fixed mark/space ratio). | TASK tolerance; judge `timing_problems` | SK24.1 Figure 2, Table 1 note 2a | "tLC ≥ 0.35T          tHC ≥ 0.35T" | verified |
| K24.8 | Transmitter: data and WS settle at most 0.8 T after the rising edge (delay tdtr) and do not change before it (hold thtr >= 0). | TASK tolerance; judge `timing_problems` (judge requires a hold of at least 1 cycle) | SK24.1 Figure 2, Table 1 note 4 | "thtr ≥ 0 ... tdtr ≤ 0.8T" | verified |
| K24.9 | The specification's example master transmitter runs at 2.5 MHz +-10 %: T is 360 (min), 400 (typ), 440 (max) ns, HIGH and LOW at least 160 ns. | TASK rate (SCK_HZ = 2.5 MHz, period window 360 to 440 ns); judge `T_MIN_NS`, `T_MAX_NS` | SK24.1 p.3 example table; SK24.2 Table 1 | "Example: Master transmitter with data rate of 2.5MHz (±10%)" | verified |
| K24.10 | Every timing requirement is relative to the clock period, so a slower clock is allowed. | TASK (bench SCK_HZ = 125 kHz); judge `rtl_case` | SK24.1 4.0 | "All timing requirements are specified relative to the clock period" | verified |
| K24.11 | Receiver set-up time tsr is at least 0.2 T (the complement of K24.8). | TASK tolerance (stated as the reason for 0.8 T) | SK24.1 Figure 3, Table 1 | "tsr ≥ 0.2T             thr ≥ 0" | verified |
| K24.12 | Output levels VL < 0.4 V, VH > 2.4 V (TTL). | report.md only (not judged: the chip's pad levels are not in a fetched source) | SK24.1 5.1 | "VL < 0.4V" | verified (the spec); the chip side unverified |
| K24.13 | Bit clock = sample rate x bits per channel x channels, e.g. CD audio 44.1 kHz x 16 x 2 = 1.4112 MHz. The specification itself names no sample rate. | report.md only (why the rate is the spec's 2.5 MHz example, not an audio rate) | SK24.3 (secondary) | "44.1 kHz × 16 × 2 = 1.4112 MHz" | secondary source only |
| K24.14 | The decoder samples SCK, WS, SD at each SCK rising edge, shifts SD in, and ends a word at the rising edge where WS differs from the previous word's WS (that bit is the word's LSB); it reports the word at the next SCK falling edge, as Left if the previous WS was 0. | TASK decoder notes; judge `decoded`, `words_from_edges` | SK24.4 `decode()` | "# This was not the LSB unless WS has flipped." | verified (code) |
| K24.15 | The decoder starts as if WS were 1 and drops the first word it sees ("only submit the sample if we received the beginning"), so a first rising edge with WS = 0 starts it. | TASK (leading clock) | SK24.4 `reset()`, `decode()` | "self.oldws = 1" | verified (code) |
| K24.16 | The decoder warns when a word's bit count differs from the previous word's ("Received N-bit word, expected M-bit word"), and prints values as 8 hex digits, so a constant wrong word length is not flagged. | judge `decoded` (warning row) and `words_from_edges` (16-bit check of its own) | SK24.4 `decode()` | "'Received %d-bit word, expected %d-bit '" | verified (code) |

Nothing that TASK.md states rests on an unverified fact. The judge's own
choices (silence frames of two zero words, 16-bit words, the bench's 125 kHz,
a hold of at least one cycle) are rules of this task, not facts.

## Order 25: `ir_sirc` (Sony SIRC)

All sources were fetched with curl on 2026-12-16 into `fetch/`. Sony has
not published SIRC; there is no standard to fetch. The decoder's own
reference (SB-Projects, SK25.1) is the protocol source, and its author
says the page is compiled from measurements, not from Sony. The Vishay
documents are a receiver maker's primary sources for the receiver side.

### Sources

| Id | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SK25.1 | SB-Projects, "Sony SIRC Protocol" (the reference in the decoder's `__init__.py`), last updated 17 July 2025 | https://www.sbprojects.net/knowledge/ir/sirc.php | 5e8b02222d55def8 | fetched 2026-12-16 |
| SK25.2 | Vishay, "Data Formats for IR Remote Control", doc 80071, rev. 2.3, 26-Jun-2024 | https://www.vishay.com/docs/80071/dataform.pdf | e98baa276bf55d63 | fetched 2026-12-16 |
| SK25.3 | Vishay, "TSOP22.., TSOP24.., TSOP48.., TSOP44.. IR Receiver Modules for Remote Control Systems", doc 82459, rev. 2.4, 23-May-2025 | https://www.vishay.com/docs/82459/tsop48.pdf | 605ae30145061a18 | fetched 2026-12-16 |
| SK25.4 | libsigrokdecode `decoders/ir_sirc/pd.py` at 71f451443029322d57376214c330b518efd84f88 (byte-identical to `~/.cache/keyer-sigrok/71f4514/ir_sirc/pd.py`) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f451443029322d57376214c330b518efd84f88/decoders/ir_sirc/pd.py | 43ee604782c2200f | fetched 2026-12-16 |
| SK25.5 | libsigrokdecode `decoders/common/srdhelper/mod.py` at the same commit (`bitpack_lsb`) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f451443029322d57376214c330b518efd84f88/decoders/common/srdhelper/mod.py | 602b27901820a27a | fetched 2026-12-16 |
| SK25.6 | sigrok wiki, "Protocol decoder:ir_sirc" (oldid 15317) | https://sigrok.org/wiki/Protocol_decoder:Ir_sirc | 501564292e4dd3c9 | fetched 2026-12-16 |

### Facts

| Id | Fact | Used at | Source | Quote (at most 15 words) | Status |
|---|---|---|---|---|---|
| K25.1 | Three versions: 12-bit (7 command, 5 address), 15-bit (7 command, 8 address), 20-bit (7 command, 5 address, 8 extended). | TASK host interface; judge `frame_bits` | SK25.1 | "20-bit version, 7 command bits, 5 address bits, 8 extended bits." | verified (SK25.1; SK25.2 lists "Sony code SIRCS 12 bit", 15 and 20 bit) |
| K25.2 | Carrier frequency 40 kHz. | TASK uo6; judge `CARRIER_HZ` | SK25.1 | "Carrier frequency of 40kHz." | verified (SK25.1; SK25.3 names the 40 kHz TSOP4840 "best choice for" Sony) |
| K25.3 | A 1 is a 1.2 ms burst, a 0 a 0.6 ms burst; bursts are separated by 0.6 ms spaces. | TASK frame; judge `UNIT_US`, `parse_line` | SK25.1 | "All bursts are separated by a 0.6ms long space interval." | verified (SK25.1) |
| K25.4 | Recommended carrier duty cycle 1/4 or 1/3. | TASK uo6 (judge accepts 1/4 to 1/2) | SK25.1 | "The recommended carrier duty-cycle is 1/4 or 1/3." | verified (SK25.1); the 1/2 upper limit is the judge's choice |
| K25.5 | Least significant bit first; command first, then address (then extended). | TASK frame; judge `frame_bits` | SK25.1 | "With this protocol the LSB is transmitted first." | verified (SK25.1; SK25.4 reads bits 0-6 as command, `bitpack_lsb`, SK25.5) |
| K25.6 | The start burst is 2.4 ms, followed by a 0.6 ms space. | TASK frame; judge `parse_line` | SK25.1 | "The start burst is always 2.4ms wide, followed by a standard space of 0.6ms." | verified (SK25.1) |
| K25.7 | Commands repeat every 45 ms, start to start, while the key is held. | TASK repetition; judge `FRAME_US` | SK25.1 | "Commands are repeated every 45ms(measured from start to start)" | verified (SK25.1) |
| K25.8 | After 12 or 15 bits a receiver waits at least 10 ms for more bits. | TASK repetition (why 45 ms leaves room) | SK25.1 | "the receiver must wait at least 10ms to make sure that no more pulses follow." | verified (SK25.1) |
| K25.9 | An IR receiver module's demodulated output is active low and goes straight to a microprocessor. | TASK role, uo5 polarity | SK25.3 | "Fig. 1 - Output Active Low"; "The demodulated output signal can be directly connected to a microprocessor" | verified (SK25.3) |
| K25.10 | A receiver's output pulse is the burst length within plus or minus 4 carrier periods. | report (the judge's 1 % is far tighter than a receiver) | SK25.3 | "tpi - 4/fo < tpo < tpi + 4/fo" | verified (SK25.3) |
| K25.11 | Decoder: every pulse within 30 % of nominal (2400, 1200, 600 us), strictly; a frame ends when a space is not 420 to 780 us; only 12, 15 or 20 bits are accepted; default polarity active-low. | TASK timing, start-up rule; judge `STACK` | SK25.4 | "tolerance = expected * 0.30" | verified (SK25.4, and tried on the judge's waveforms) |
| K25.12 | Decoder: a low of 1.68 to 3.12 ms followed by a high of 0.42 to 0.78 ms is taken as a start, whatever came before it. | TASK start-up rule (1 ms idle) | SK25.4 | "_, agc_ss, agc_es, _ = self.read_pulse(self.active, AGC_USEC)" | verified (SK25.4; a 2 ms low then 0.6 ms high gave "Error: Bit High Timeout", 0.8 ms and 1 ms did not) |

Not from any source (the judge's own choices, said so in TASK.md): the
1 % tolerance on every length, the duty range 1/4 to 1/2, the 5 us
alignment of uo6 with uo5, the 100 us start-up limit, the 1 to 3 ms lead
before the first frame, the 1 ms outbox limit, and the host byte format.
No source gives a transmitter tolerance or a minimum number of repeats;
a minimum of 3 frames a key press, often quoted, is **not used** (no
fetched source states it).

## Order 26: `dsi` (Tridonic Digital Serial Interface)

Every source was fetched 2026-12-16 into `fetch/` (except SK26.2, the pinned
decoder, read in place). sha256 prefixes are of the bytes on disk.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK26.1 | Tridonic, "Schnittstellen-Spezifikation DSI, Digital Serial Interface", J. Reinhold, version 2.0, 20.07.2001, status released (German, 9 pages; `fetch/DSI_Spezifikation_V20_d.pdf`, text in `fetch/dsi_spec.txt`) | https://web.archive.org/web/20170914071416id_/https://www.mikrocontroller.net/attachment/19515/DSI_Spezifikation_V20_d_.pdf (archived copy; the live URL https://www.mikrocontroller.net/attachment/19515/DSI_Spezifikation_V20_d_.pdf answers with a Cloudflare challenge page, not the PDF; the Wayback CDX index gives the same content digest NOAGTFVO... for every 2011 to 2025 capture) | 26a111dccad13824 | fetched 2026-12-16 |
| SK26.2 | sigrok `dsi` decoder, libsigrokdecode at the pinned commit 71f4514 (`dsi/pd.py`, `dsi/__init__.py`), J. Swanson 2015 | ~/.cache/keyer-sigrok/71f4514/dsi/ | pd.py c3dc6e54272d68a9, __init__.py bff7b927c6bce2ce | read 2026-12-16 |
| SK26.3 | Wikipedia, "Digital Serial Interface" (secondary; context only: Tridonic, 1991, precursor of DALI) (`fetch/wikipedia_Digital_Serial_Interface.html`) | https://en.wikipedia.org/wiki/Digital_Serial_Interface | e10bb5103e88587c | fetched 2026-12-16 |

The decoder (SK26.2) cites no document. Its description, "Digital Serial
Interface (DSI) lighting protocol", tags 'Lighting' and the 'Dimmer level'
annotation make it Tridonic's DSI, not MIPI's Display Serial Interface.

### Facts

Quotes from SK26.1 are German; the English is ours.

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K26.1 | A DSI command is one 8-bit dim value, sent serially and asynchronously. | TASK.md "Role"; one inbox byte = one frame | SK26.1 sec. 2 | "Die Steuerbefehle (Dimmkommandos) bestehen aus einer 8-Bit Information" | verified |
| K26.2 | The idle bus level is low; logical 1 is the high voltage (10 to 15 V), logical 0 the low (< 6.5 V). | TASK.md "Line"; pin low at idle, polarity=active-high | SK26.1 sec. 3.1 | "Idle Spannung: Low" | verified |
| K26.3 | A transmission bit lasts 833.3 us +/- 10 %. | TASK.md "Rate", grid check | SK26.1 sec. 3.1 | "Übertragungsbit: 833,3µs ±10%" | verified |
| K26.4 | Manchester code: each information bit is two transmission bits, the second inverted; logical '1' is high then low (falling edge mid-bit), logical '0' low then high (figure). | TASK.md "Frame" | SK26.1 sec. 4.1 (text and figure, page 5) | "jedes Informationsbit besteht aus 2 Übertragungsbits, wobei das zweite Übertragungsbit invertiert ist" | verified (polarity of the figure read from the rendered page) |
| K26.5 | A frame is 1 start bit (logical 1, not coded), 1 data byte (Manchester), 4 stop bits (logical 0, not coded): 21 transmission bits, 17.5 ms. | TASK.md "Frame"; timing check (17 T of edges, then low) | SK26.1 sec. 4.2 | "1 Startbit (logisch 1, nicht kodiert) 1 Datenbyte (manchesterkodiert) 4 Stopbits (logisch 0" | verified |
| K26.6 | Transmission rate 1200 bit/s, information rate 600 bit/s, data MSB first. | TASK.md "Rate", "Frame" | SK26.1 sec. 4.2 | "Übertragungsrate: 1200 bit/s ... Data Word Orientation: MSB (most significant bit first)" | verified |
| K26.7 | Rise and fall times < 100 us (recommended not below 10 us at the bus driver). | report.md only (a digital pin edge is ns; the bus driver, not Keyer, shapes the slope) | SK26.1 sec. 3.1, 5.4.2 | "Anstiegs-/Abfallzeit: < 100 µs" | verified, not checked |
| K26.8 | The minimum time between two frames (settling time) is 5 ms. | TASK.md "Gaps": start-to-start >= 17.5 + 5 = 22.5 ms; first start >= 5 ms after reset | SK26.1 sec. 4.2 | "Die minimale Zeit zwischen zwei Frames (Settling-time) ist 5ms." | verified (the 5 ms before the first frame is our reading: reset is treated like the end of a frame) |
| K26.9 | A wrong start or stop bit, or a Manchester violation, makes a receiver ignore the frame; there is no error correction. | TASK.md "Frame" (why the judge rejects a frame of the wrong shape) | SK26.1 sec. 4.3 | "Im Falle einer fehlerhaften Übertragung wird die empfangene Information ignoriert." | verified |
| K26.10 | Values 1 to 255 follow a logarithmic dimming curve, X(n) = 10^((n-1)/127) % of arc power (1 % at n = 1, 10 % at 128, 100 % at 255); 0 is standby (light off). | report.md only; the judge sends any byte | SK26.1 sec. 5.1 | "Sonderfall n = 0: Standby (Licht aus)" | verified, not checked |
| K26.11 | The decoder's bit is 1666.7 us (its half-bit, 833 us, is one DSI transmission bit); it reads with polarity active-high (default) or active-low. | TASK.md "Judge"; STACK | SK26.2 pd.py | "One bit: 1666.7us (one half low, one half high)." | verified (decoder source) |
| K26.12 | The decoder starts with its line state set to the opposite of a low idle line in active-high mode, so the recording's first low sample counts as an edge; it is then blind for 2.5 half-bits (about 2.1 ms). | TASK.md "Before the first edge" | SK26.2 pd.py `start()`, `decode()`; tried on the judge's model 2026-12-16 (start bit at 2.0 ms lost, at 2.08 ms and later read) | "self.old_dsi = 1 if self.options['polarity'] == 'active-low' else 0" | verified (decoder source and experiment) |
| K26.13 | The decoder annotates 'Data: XX' only for a 9-bit frame (start bit + 8 data bits); it emits no error or warning annotation, and a frame of another length vanishes silently. | judge `decoded()` (counts start bits against data bytes) | SK26.2 pd.py `handle_bits()` | "if length == 9: # BACKWARD Frame" | verified (decoder source) |
| K26.14 | The decoder accepts bits stretched 0.75x to 1.2x and start edges as close as 18.5 transmission bits; it does not check the 5 ms settling time or the +/-10 % bit tolerance. | judge `test_dsi_timing` exists for this | experiment on the judge's model 2026-12-16 | (experiment, no quote) | verified (experiment) |
| K26.15 | DSI was created by Tridonic (1991) and is the basis of DALI; 1200 baud, 1 start bit, 8 data bits, 4 stop bits. | report.md (context) | SK26.3 | "1 start bit, 8 data bits (dimming value), 4 stop bits" | secondary source; agrees with SK26.1 |

Not found in any fetched source: the electrical driver (Anhang A of SK26.1
is a figure only), a tolerance on the 5 ms settling time, and what DSI
requires after power-up. The 5 ms floor before the first frame (K26.8) and
the 25 ms ceiling between frames are the task sheet's rules, not DSI's.

## Order 27: `miller` (ISO 14443 Type A, reader to card)

All fetched 2026-12-16 with curl into `fetch/` (text extracted with pdftotext).
The ISO texts are paid documents; SK27.1 and SK27.2 are full copies of the
2001 first editions hosted by a third party (emutag.com), not by ISO. SK27.3
and SK27.4 are the publisher-side free samples (iTeh), which contain only
some clauses. In SK27.1's extracted text the micro sign comes out as "m"
(it prints "2,0 ms" for 2,0 us; the figure's 0,4 and 1,5 values only make
sense as microseconds at 106 kbit/s).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK27.1 | ISO/IEC 14443-2:2001, first edition (third-party copy) | http://www.emutag.com/iso/14443-2.pdf | 875036cc423b | fetched 2026-12-16 |
| SK27.2 | ISO/IEC 14443-3:2001, first edition (third-party copy) | http://www.emutag.com/iso/14443-3.pdf | e946e3c444eb | fetched 2026-12-16 |
| SK27.3 | ISO/IEC FDIS 14443-2:2020, iTeh sample (clauses 1 to 7 only) | https://cdn.standards.iteh.ai/samples/73597/abf724f0300e49909f6e888f0bbcfdb7/ISO-IEC-FDIS-14443-2.pdf | 20eced9e813e | fetched 2026-12-16 |
| SK27.4 | ISO/IEC 14443-2:2001/Amd 1:2005, iTeh sample | https://cdn.standards.iteh.ai/samples/39297/8697767491dc47269cb39ea2c2fd7f0f/ISO-IEC-14443-2-2001-Amd-1-2005.pdf | 7909003f048f | fetched 2026-12-16 |
| SK27.5 | radio-electronics.com, NFC modulation and RF signal interface (one of the decoder's own references) | https://www.radio-electronics.com/info/wireless/nfc/near-field-communications-modulation-rf-signal-interface.php | 9dfd858e6107 | fetched 2026-12-16 |
| SK27.6 | sigrok `miller` decoder, pinned commit 71f4514 (`pd.py`) | ~/.cache/keyer-sigrok/71f4514/miller/pd.py (local, scripts/sigrok_decoders.sh) | 65f619eb225e | read 2026-12-16 |
| SK27.7 | ISO/IEC 14443-2 ed. 4 (2020), VDE preview (contents pages only; nothing used) | https://www.vde-verlag.de/iec-normen/preview-pdf/info_isoiec14443-2{ed4.0}en.pdf | 678f72e8946b | fetched 2026-12-16 |

Not fetched: the decoder's other three references (gorferay.com: no
response; infosecinstitute.com and researchgate.net: HTTP 403); the
current (2016, 2020) editions of 14443-2 clause 8/9 and its pause table
(paywalled; the iTeh 2020 sample stops at clause 7); the NXP MFRC522
datasheet (404 at the URL tried).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K27.1 | The carrier fc is 13.56 MHz +- 7 kHz | judge `FC`, `FC_TOL`; TASK grid rule T3 | SK27.3 6.2; SK27.1 6.1 | "The frequency, fc, of the RF operating field shall be 13,56 MHz ± 7 kHz." | verified |
| K27.2 | PCD to PICC bit rate during initialisation and anticollision is fc/128 (~106 kbit/s); bit duration tb = 128/fc | judge `BIT_NS`, decoder `baudrate=105938`; TASK rate | SK27.1 8.1.1; SK27.4 table 2 | "shall be fc/128 (~106 kbit/s)" | verified |
| K27.3 | Sequence X: a pause after half the bit duration (tx = 64/fc); Y: no modulation for the whole bit; Z: a pause at the beginning of the bit | judge `pause_slots`, `HALF_NS`; TASK coding | SK27.1 8.1.3; SK27.4 table 2 | "sequence X: after a time of half the bit duration a "Pause" shall occur." | verified |
| K27.4 | At fc/128 the pause length t1 is 2.0 us to 3.0 us (2001 edition) | judge `PAUSE_MIN_NS`, `PAUSE_MAX_NS`; TASK rule T2 | SK27.1 8.1.2, figure 2 | "t1 2,0 µs 3,0 µs" (extracted as "2,0 ms 3,0 ms") | verified (2001 edition); later editions not fetched |
| K27.5 | Logic 1 = X; logic 0 = Y, except Z for a 0 after a 0 and for 0s right after the start; start of communication = Z; end of communication = logic 0 then Y; no information = at least two Y | judge `line_bits`, `pause_slots`; TASK coding | SK27.1 8.1.3 | "end of communication: logic "0" followed by sequence Y." | verified |
| K27.6 | Standard frame: start, n x (8 data bits LSB first + odd parity bit), end; parity makes the count of 1s in b1..b8,P odd | judge `frame_bits`; TASK host interface | SK27.2 6.1.5.2 | "Each byte is followed by an odd parity bit." | verified |
| K27.7 | Short frame: start, 7 data bits LSB first, end; no parity | judge `frame_bits`; TASK host interface | SK27.2 6.1.5.1 | "7 data bits transmitted LSB first" ... "No parity bit is added." | verified |
| K27.8 | REQA is the short frame '26', WUPA '52' | judge `messages`, `rtl_case` | SK27.2 table 2 | "'26' = REQA" | verified |
| K27.9 | The logical modulation signal is 0 during a pause and 1 with the carrier on | judge `DATA` polarity; TASK pins | SK27.4 figure Amd.1-3 | "Logical modulation signal (0=pause, 1=carrier)" | verified |
| K27.10 | Request guard time: at least 7000/fc between the start bits of two consecutive REQA | report only (the judge never sends two REQA in a row) | SK27.2 6.1.4 | "minimum time between the start bits of two consecutive REQA commands" | verified |
| K27.11 | Type A reader to card at 106 kbit/s is modified Miller with 100% ASK | report (role) | SK27.5; SK27.4 figure 1 | "a modified Miller coding scheme is used with 100% modulation" | verified |
| K27.12 | The decoder watches one edge type (default falling); the first such edge is the start bit '0'; edge spacings are rounded to 0.5 bit; a frame ends when no edge comes for 3 bit times (spacing >= 2 after a 0, > 2 after a 1); its bit string includes the start bit and the end's logic 0 | judge `decoded`, `GAP_BITS`; TASK rule T4 | SK27.6 `decode_bits` | "{'skip': int(3 * timeunit)}" | verified (code) |

## Order 28: `sda2506` (Siemens SDA 2506 EEPROM)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK28.1 | Siemens Semiconductor Group, "SDA 2506-5 Nonvolatile Memory 1-Kbit E2PROM", Preliminary Data 06.94, 10 pages (a distributor's copy; no Siemens or Infineon copy found) | https://zagroselec.ir/STFiles/GetAppDocument/1/True/88ab140b-f0a7-4d46-b6f4-c356d3793749.pdf | 5d0c03fcff1fd134 | fetched 2026-12-16 (`fetch/sda2506-5_zagroselec.pdf`; text `fetch/sda2506-5.txt`; figures `fetch/pg-09.png`, `fetch/pg-10.png`) |
| SK28.2 | sigrok `sda2506` decoder, `pd.py`, at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/sda2506/pd.py (libsigrokdecode, decoders/sda2506) | 7c8ce73a530fdc0d | read 2026-12-16 from the pinned copy |
| SK28.3 | sigrok wiki, "Protocol decoder:Sda2506" (the decoder's only documentation page) | https://sigrok.org/wiki/Protocol_decoder:Sda2506 | 00302a23795cc8fa | fetched 2026-12-16 (`fetch/sigrok_wiki_sda2506.html`): the page is empty ("There is currently no text in this page") |

A manualmachine.com copy of the datasheet returned a Cloudflare challenge page, and the
bitsavers 1988 Siemens data book URL returned 404; neither is used.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K28.1 | Three lines: D (bidirectional data), clock, CE. CE = 1: control-word input and chip reset; CE = 0: programming and data output | TASK K28.1; judge PINS, `Eeprom` | SK28.1 p.16, p.18 | "CE = 1 for control-world input" / "CE = 0 for reprogramming and data output" | verified |
| K28.2 | Read control word: A0..A6, A0 first (LSB), then CB = 0 | TASK K28.2; `Eeprom`, `model_edges` | SK28.1 p.16 | "seven address bits A0 through A6 (A0 first as LSB)" | verified |
| K28.3 | Write: 16 bits, D0..D7 (D0 first, LSB), A0..A6 (A0 first), CB = 1. Erase: A0..A6, CB = 1; data entered before an erase stays for a following write | TASK K28.3; `Eeprom._bits`, `model_edges` | SK28.1 p.16, p.17 | "eight bits of new memory information D0 through D7 (D0 first as LSB)" | verified |
| K28.4 | With CB = 1 the level of D at the CE falling edge selects erase (1) or write (0); D held until the start pulse's falling edge | TASK K28.4, timing table; `timing_problems` | SK28.1 p.16, p.17 | "direct control, D = 1 for erase, D = 0 for write" | verified |
| K28.5 | After chip enable a start pulse on the clock line; programming begins at its trailing edge and ends when CE goes low to high | TASK K28.5; `Eeprom`, `timing_problems` | SK28.1 p.17 | "The programming operation begins with the trailing edge of the start pulse" | verified |
| K28.6 | An erase can be followed by a write without new data or address: D low, CE high to low again, start pulse | TASK K28.6; the store sequence | SK28.1 p.17 | "An erase operation can be followed immediately by a write operation" | verified |
| K28.7 | Erase sets every bit of the word to 1; write creates the 0 bits from the shift register | TASK K28.6; `Eeprom` (`&=` on write) | SK28.1 p.17 | "during write, 0 states are created according to the information in the shift register" (14 words) | verified |
| K28.8 | Read: the first clock pulse after CE = 0 loads the word; at its trailing edge D goes low-impedance with D0; each further pulse shifts out another bit; D is high-impedance again when CE rises. The D output is open drain | TASK K28.8; `Eeprom`, pin mode | SK28.1 p.16, p.21 | "With the trailing edge of the first clock pulse the data output goes low-impedance" (14 words) | verified |
| K28.9 | Timing: clock high tH 2.5 to 60 us; clock low tL at least 5 us; CE to D (delta-t) 2.5 us; CE to clock tCE 5 us; data hold around the clock falling edge tHD 2.5 us; data delay after the clock falling edge tDD 2.5 us; erase and write time tER, tWR 10 to 20 ms | TASK timing table; `T_*` constants, `timing_problems` | SK28.1 p.21 and the figures p.23, p.24 | "High duration tH 2.5 60 µs" | verified; the table prints delta-t, tCE, tHD and tDD in the "min." column. tDD is read as "D is valid 2.5 us after the clock falls" (the figures mark it from the falling edge to the data change) |
| K28.10 | The decoder takes a control bit as D at the clock rising edge while CE# = 1, and a read bit as D int(2.5e6 / samplerate) samples after the clock falls while CE# = 0 (its comment says 25 us); 8 read bits per byte, the first is the LSB | TASK K28.10; `RES_NS` = 1000 (2 samples = 2 us at 1 MS/s), `T_EE_DRIVE` = 1 us | SK28.2 lines 97 to 117 | "'skip': int(2.5 * (1e6 / self.samplerate))" ... "# Wait 25 us for data ready." | verified (source code) |
| K28.11 | At a CE# falling edge the decoder decodes the last control bits: CB = 0 read; CB = 1 and D = 0 write; CB = 1 and D = 1 erase; for write and erase it then waits for CE# rising, ignoring the clock. Fewer bits than needed raise an exception that silently resets it | TASK K28.11; `decoded` | SK28.2 lines 118 to 146 | "elif d == 0: # Beginning write command." | verified (source code) |
| K28.12 | Annotation texts: commands row "read", "Write to %02X: %02X", "Erase: %02X"; data row "addr: %02X", "CB: %02X", "read: %02X", "data: %02X" and read bytes "%02X"; a Warnings row exists but nothing is ever put on it | TASK "What the judge does"; `decoded` | SK28.2 lines 44 to 55, 75 to 90, 125 to 143 | "[ann_cmd, ['Erase: %02X' % (val)]]" | verified (source code) |
| K28.13 | 128 x 8-bit organisation (addresses 0 to 127) | TASK host interface; `memory`, `messages` | SK28.1 p.15 | "128 × 8-bit organization" | verified |

## Order 29: `sdcard_sd` (SD card, SD bus mode)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK29.1 | ATP Electronics, "ATP UHS-I microSD Memory Card Specification", AF8GUD3/AF16GUD3/AF32GUD3-WAAIX, Revision 1.6_IT (a card maker's datasheet; it reproduces the SD bus chapters) | https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/2434/ATP%20UHS-I_microSD_spec_AF8GUD3%20-%20AF32GUD3%20WAAIX.pdf | cb104ef9205e | fetched 2026-12-16 (`fetch/atp_AF32GUD3.pdf`; text in `atp_AF32GUD3.txt`; tables 6-2-3 and 6-4-1 to 6-4-6 are images and were read from the rendered pages) |
| SK29.2 | SD Association, download page of "Part 1 Physical Layer Simplified Specification Ver 9.10" | https://www.sdcard.org/downloads/pls/pdf/?p=Part1_Physical_Layer_Simplified_Specification_Ver9.10.jpg&f=Part1PhysicalLayerSimplifiedSpecificationVer9.10Fin_20231201.pdf&e=EN_SS9_1 | ba634330680c | fetched 2026-12-16 (`fetch/pls_part1_page.html`). Only the page: it is a terms-and-conditions click-through, and its text says downloading binds the downloader and their organisation. The PDF was **not** downloaded; that needs Ahan's own agreement. |
| SK29.3 | sigrok `sdcard_sd` decoder at the pinned commit 71f4514 (`pd.py`) | ~/.cache/keyer-sigrok/71f4514/sdcard_sd/pd.py (local copy of the pinned decoder) | eba69a047593 | read 2026-12-16 |

Tried and not used: the SanDisk SD Card Product Manual copies on
forums.parallax.com and manualowl.com (both answered with a bot check, not
followed), a Kingston datasheet on mouser.com (the transfer hung), the
sigrok wiki page for the decoder (empty). Copies of the SDA specification on
third-party sites were not fetched: they are the document behind SK29.2's
terms.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K29.1 | A command is 48 bits: start bit 0, transmission bit 1 (host), 6-bit index, 32-bit argument, CRC7, end bit 1. | TASK.md tokens; judge `command_bits` | SK29.1 6.2.1, table 6-2-1 | "A command always starts with a start bit (always ‘0’)" | verified |
| K29.2 | A response starts with 0 then transmission bit 0 (card). R1, R1b, R3, R6, R7 are 48 bits; R2 is 136 bits: 0, 0, '111111', CID/CSD bits 127:1 with their own CRC7, end bit 1. R3 carries '111111', the OCR and '1111111' and has no CRC. | TASK.md host interface; judge `response_bits` | SK29.1 6.4, tables 6-4-1 to 6-4-6 | "R2 (CID, CSD register) Code length is 136 bits." | verified |
| K29.3 | CRC7 has generator x^7 + x^3 + 1 over the first 40 bits of commands and responses (120 bits of CID/CSD), first bit first. | TASK.md CRC7; judge `crc7` | SK29.1 6.8.2 (p. 81) | "generator polynomial: G(x) = x7 + x3 + 1." | verified |
| K29.4 | On CMD the most significant bit goes first. | TASK.md tokens | SK29.1 6.1 (p. 38) | "In the CMD line the MSB bit is transmitted first" | verified |
| K29.5 | Default bus timing: CLK 0 to 25 MHz in data transfer mode, 0 (or 100) to 400 kHz in identification mode; 0 Hz means the clock is stopped. | TASK.md rate; judge `FOD_MAX_HZ` | SK29.1 table 4-3-2 | "Notes: 0 Hz means to stop the clock." | verified |
| K29.6 | CLK low and high time at least 10 ns each; CMD and DAT set-up and hold around CLK at least 5 ns each (default speed). | TASK.md wire rules 3; judge `T_PHASE_NS`, `T_SETUP_NS` | SK29.1 table 4-3-2 | "Input set-up time tISU 5 ... Input hold time tIH 5" | verified |
| K29.7 | A card's output delay is at most 14 ns in data transfer mode and 50 ns in identification mode (default speed). | report.md (role); the judge's card answers 1 cycle after CLK falls | SK29.1 table 4-3-2 | "Output Delay time during Identification Mode tODLY - 50 ns" | verified (the value; which CLK edge it is measured from is in a figure SK29.1 does not have: unverified) |
| K29.8 | After power-up the host gives at least 74 clocks with CMD high before the first command. | TASK.md wire rule 2; judge `INIT_CLOCKS` | SK29.1 2.1 | "start to supply at least 74 SD clocks to the SD card with keeping CMD line to high" | verified |
| K29.9 | CMD is a push-pull I/O line with a 10 to 100 kOhm pull-up on the bus. | TASK.md pins | SK29.1 table 2-0 and bus line load table | "PP: I/O using push-pull drivers" | verified |
| K29.10 | After power-on or CMD0 the card's CMD line is an input waiting for a start bit. | TASK.md reset note | SK29.1 6.6.1 (p. 65) | "all cards' CMD lines are in input mode, waiting for start bit" | verified |
| K29.11 | Responses: CMD0 none, CMD2 R2, CMD3 R6, CMD4 none, CMD7 R1b, CMD8 R7 (echoes voltage and check pattern), CMD9 R2, CMD10 R2, CMD13 R1, CMD15 none, CMD16 R1, CMD32 R1, CMD33 R1, CMD55 R1, ACMD6 R1, ACMD23 R1, ACMD41 R3, ACMD42 R1. | judge `script`, `response_bits`; TASK.md kinds | SK29.1 tables 6-2-3 (image), 6-2-4 ff. | "ACMD41 bcr R3 SD_SEND_OP_COND" | verified |
| K29.12 | The card's response start bit comes 2 to 64 clock cycles after the command's end bit (Ncr). | TASK.md wire rule 6; judge `NCR_MIN`, `NCR_MAX` | none fetched (SDA specification, section 4.12 timing, from memory) | - | unverified |
| K29.13 | At least 8 clock cycles from a response's end bit to the next command (Nrc) and between two commands (Ncc). | TASK.md wire rule 7; judge `GAP_CLOCKS` | none fetched (as K29.12) | - | unverified |

Decoder behaviour (SK29.3, not an external fact): CMD is sampled at every
CLK rising edge; a token starts at the first rising edge with CMD = 0. After
CMD0 no response is expected; after CMD2, CMD9, CMD10 a 136-bit R2; after
ACMD41 a 48-bit R3; after every other command a 48-bit response (so CMD4
and CMD15, which have none, would be misread). A command's annotation for
CMD0, CMD2, CMD3, CMD7 to CMD10, CMD13, CMD16, CMD55 and the ACMDs with a
handler is only emitted at the rising edge after its end bit. CRC7 is shown,
not checked.

## Order 30: `cec` (HDMI CEC)

The HDMI specification and its CEC supplement are sold to HDMI adopters and
were not fetched. The timing comes from ST's reference manual (whose CEC
peripheral states compliance with HDMI-CEC 1.4) and its application note,
cross-checked against the Linux kernel's software CEC implementation and
the decoder itself. A fact whose only source is an implementation, not the
standard or a vendor manual, says so in its status.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK30.1 | ST RM0091 Rev 10, STM32F0x1/x2/x8 reference manual, chapter 31 "HDMI-CEC controller" | https://www.st.com/resource/en/reference_manual/rm0091-stm32f0x1stm32f0x2stm32f0x8-advanced-armbased-32bit-mcus-stmicroelectronics.pdf | 62e6ccbdcbc1be14 | fetched 2026-12-16 |
| SK30.2 | ST AN3127 (Doc ID 16896 Rev 2), CEC networking using STM32F101xx | https://www.st.com/resource/en/application_note/an3127-cec-networking-using-stm32f101xx-microcontrollers-stmicroelectronics.pdf | 397f5332f67d576e | fetched 2026-12-16 |
| SK30.3 | Linux kernel, drivers/media/cec/core/cec-pin.c (bit-banged CEC, Cisco) | https://raw.githubusercontent.com/torvalds/linux/master/drivers/media/cec/core/cec-pin.c | 8bfa685853922fc3 | fetched 2026-12-16 |
| SK30.4 | Linux kernel, include/media/cec.h | https://raw.githubusercontent.com/torvalds/linux/master/include/media/cec.h | 30084a9a15b02415 | fetched 2026-12-16 |
| SK30.5 | Linux kernel, Documentation/driver-api/media/cec-core.rst | https://raw.githubusercontent.com/torvalds/linux/master/Documentation/driver-api/media/cec-core.rst | 462df6de5a57a056 | fetched 2026-12-16 |
| SK30.6 | sigrok wiki, Protocol decoder:Cec | https://sigrok.org/wiki/Protocol_decoder:Cec | 1324a5cf223e2ed8 | fetched 2026-12-16 |
| SK30.7 | sigrok decoder `cec` at the pinned commit 71f4514 (pd.py, protocoldata.py), copied to fetch/decoder_71f4514 | ~/.cache/keyer-sigrok/71f4514/cec/ | pd.py eb8a6aba37fbf754 | read 2026-12-16 |

Not fetched: the HDMI 1.4 specification, Supplement 1 (CEC), from HDMI
Licensing (adopters only). An NXP TDA9950 datasheet URL returned an HTML
redirect page, not the PDF; it is not used.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K30.1 | One bidirectional line, open drain (wired-AND), 27 kOhm pull-up to 3.3 V; released = high | TASK pins; judge `CEC`, `Drive` (no high drive) | SK30.1 31.3.1 | "The output stage of the device must have an open-drain or open-collector" | verified (vendor) |
| K30.2 | A frame is a start bit, a header block and optional opcode and operand blocks; each block is 8 data bits MSB first, EOM, ACK; EOM set in the last block; EOM in the header alone is a ping | TASK frame; judge `model_edges`, EOM check | SK30.1 31.3.3; SK30.2 1.2 | "8-bit payload - most significant bit is transmitted first - followed by an end of message (EOM)" | verified (vendor) |
| K30.3 | Start bit: low 3.7 ms +/-0.2, total (fall to next fall) 4.5 ms +/-0.2 | TASK timing; judge `START_LOW`, `START_TOTAL` | SK30.1 Figure 332; SK30.3; SK30.7 | "4.5 ms +/-0.2 ms ... 3.7 ms +/-0.2 ms" | verified (vendor; same in SK30.3, SK30.7) |
| K30.4 | Logical 0: low 1.5 ms +/-0.2 | TASK; judge `ZERO_LOW` | SK30.1 Figure 332 | "INITIATOR LOGICAL 0 1.5 ms +/-0.2 ms" | verified (vendor) |
| K30.5 | Logical 1: low 0.6 ms +/-0.2 | TASK; judge `ONE_LOW` | SK30.1 Figure 332 | "INITIATOR LOGICAL 1 0.6 ms +/-0.2 ms" | verified (vendor) |
| K30.6 | Data bit period (fall to next fall) 2.4 ms, 2.05 to 2.75 ms | TASK; judge `BIT_TOTAL` | SK30.1 Figure 332, Table 133 (T5, Tnf, T6) | "DATA BIT 2.4 ms +/-0.35 ms" | verified (vendor) |
| K30.7 | The initiator sends a 1 in every ACK bit; a follower that read its own address pulls it low (acknowledge); in a broadcast (destination 0xF) a follower pulls it low to reject | TASK ACK; judge `Follower`, ACK-bit drive check | SK30.1 31.3.3; SK30.2 1.2 | "The acknowledge bit is always set to high impedance by the initiator" | verified (vendor) |
| K30.8 | The bit is sampled at 1.05 ms nominal; earliest safe sample 0.85 ms; a 1 has risen by 0.8 ms; a follower's 0 lasts at least 1.3 ms | TASK sampling; judge `SAMPLE_US`, `HOLD_US` | SK30.1 Table 133 (Tns, T2, T3); SK30.3 | "Tns x 1.05 Nominal sampling time"; "earliest safe time to sample the bit state" (850 us) | verified (vendor); 0.85 ms implementation (SK30.3) |
| K30.9 | Signal-free time before a frame, in data bit periods counted from the end of the previous frame's final bit: 7 for the same initiator's next frame, 5 for a new initiator, 3 for a retry | TASK idle rule; judge `SFT_US`, `FIRST_MIN_US`, `NEXT_MIN_US` | SK30.4; SK30.5; SK30.1 31.4 | "#define CEC_SIGNAL_FREE_TIME_NEXT_XFER 7"; "defined as the time starting from the final bit" | implementation (SK30.4); the standard's numbers unverified. SK30.1's automatic SFT uses 2.5, 4 and 6 periods, counted from another point |
| K30.10 | A message is at most 16 blocks: header, opcode and 0 to 14 operands | TASK host interface (N = 1 to 16); judge `full_plan` | SK30.1 Figure 330 | "0 to 14 operands" | verified (vendor) |
| K30.11 | A block not acknowledged (direct) or rejected (broadcast) ends the transmission; the message is lost and may be retried | TASK NACK rule; judge `status`, `expected` | SK30.1 31.5.2, TXACKE; SK30.3 | "TXACKE aborts message transmission"; "Most CEC implementations appear to stop immediately" | verified (vendor). Retry is optional ("may"); the task forbids it |
| K30.12 | Header: initiator address in the high nibble, destination in the low nibble; 0xF is broadcast | TASK host interface; judge `broadcast` | SK30.1 Figure 331, 31.3.3 | "the special address 0xF is used for broadcast messages" | verified (vendor) |
| K30.13 | The decoder's windows equal K30.3 to K30.6 (inclusive); it checks only the minimum total of an ACK bit and waits 2 x 2.05 ms after its rise; after a NACK it expects a start bit; it inverts ACK for destination 0xF; it reports a frame as "aa:bb" and "... R: ACK/NACK" | judge `decoded`, `plan_us` tail; TASK decoder notes | SK30.7 pd.py | "bit_time = timing[Pulse.ZERO]['total']['min'] * 2" | verified (read at the pinned commit; tried on the judge's waveform at the window limits) |
| K30.14 | Arbitration runs from the start bit to the end of the initiator address; an initiator reading 0 while releasing has lost | TASK (not required: Keyer is the only initiator) | SK30.1 31.4 | "CEC line arbitration starts with the leading edge of the start bit" | verified (vendor); not judged |

## Order 31: `maple_bus` (SEGA Maple Bus)

Sega published no Maple Bus specification. The closest primary source is
Sega's own patent (SK31.4). The decoder's author, Marcus Comstedt, documented
the wire from reverse engineering (SK31.1 to SK31.3). The timing figures of
dreamcast.wiki (SK31.5) come from logic-analyser captures of a Dreamcast and
its peripherals by Tails86 (OrangeFox86), whose Saleae files (SK31.7) were
listed but not opened. The sigrok wiki page for the decoder is empty (SK31.8).

### Sources

| Id | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SK31.1 | M. Comstedt, "Dreamcast Programming - Maple Bus Wire Protocol" (last modified 2000-09-20) | http://mc.pp.se/dc/maplewire.html | 40607359a9ff | fetched 2026-12-16 |
| SK31.2 | M. Comstedt, the wire page's diagrams: phases.gif, leadin.gif, leadout.gif | http://mc.pp.se/dc/phases.gif (and leadin.gif, leadout.gif) | 7a8ade5a18cc, a07b906528e1, 3a14fcabef49 | fetched 2026-12-16 |
| SK31.3 | M. Comstedt, "Dreamcast Programming - Maple Bus" (frame format, DMA registers; 2001-02-04) | http://mc.pp.se/dc/maplebus.html | 34bb87bac86c | fetched 2026-12-16 |
| SK31.4 | US 6,338,105 B1, Niizuma and Himoto, assignee Sega Enterprises, "Data transmission method and game system constructed by using the method" (2002-01-08); scanned PDF and its OCR text | https://archive.org/download/MaplePatent/MaplePatent.pdf ; https://archive.org/download/MaplePatent/MaplePatent_djvu.txt | c15eda851b44 (PDF), b4abf567d3eb (text) | fetched 2026-12-16 |
| SK31.5 | dreamcast.wiki, "Maple bus" (oldid 3854, edited 2026-06-16) | https://dreamcast.wiki/Maple_bus | cba67d7cc574 | fetched 2026-12-16 |
| SK31.6 | OrangeFox86 (Tails86), DreamcastControllerUsbPico README, section "Maple Bus Implementation" | https://raw.githubusercontent.com/OrangeFox86/DreamcastControllerUsbPico/main/README.md | a0c697c32de6 | fetched 2026-12-16 |
| SK31.7 | Same project, measurements/README.md (the directory holds Saleae .sal captures, not opened) | https://raw.githubusercontent.com/OrangeFox86/DreamPicoPort/main/measurements/README.md | c850b35f6335 | fetched 2026-12-16 |
| SK31.8 | sigrok wiki, "Protocol decoder:Maple bus" (the page has no text) | https://sigrok.org/wiki/Protocol_decoder:Maple_bus | d65ee9d86c36 | fetched 2026-12-16 |
| SK31.9 | libsigrokdecode `maple_bus/pd.py` at the pinned commit 71f4514 (read, not fetched: the local cache of scripts/sigrok_decoders.sh) | ~/.cache/keyer-sigrok/71f4514/maple_bus/pd.py | d62002eee22a | read 2026-12-16 |

### Facts

| Id | Fact | Used at | Source | Quote (at most 15 words) | Status |
|---|---|---|---|---|---|
| K31.1 | The two lines take turns as clock and data; a falling edge on one line clocks the bit on the other. | TASK Wire; judge `parse`, `steps` | SK31.1 | "a negative flank on any of the pins will always mean a valid bit" | verified (reverse engineered; SK31.4 says the same) |
| K31.2 | The first bit of a frame is clocked by SDCKA with SDCKB as data. | TASK Wire; judge `steps` | SK31.4 | "at the start position, SDCKA provides clock information and SDCKB provides data information" | verified (Sega patent) |
| K31.3 | Bits go most significant first within each byte. | TASK Wire; judge `steps`, `parse` | SK31.1 | "In a group of eight bits, the first bit sent is the most signigicant one" | verified |
| K31.4 | The idle bus has both lines high; both lines have weak pull-ups. | TASK Pins, Reset; judge `Dreamcast`, `parse` | SK31.1 (and SK31.5) | "When the bus is idle, both wires contain a high signal." | verified |
| K31.5 | Start pattern: SDCKA falls, SDCKB falls 4 times while SDCKA is low, SDCKA rises (SDCKB high). | TASK Wire; judge `steps`, `parse`; decoder | SK31.4 | "four negative edges of data line SDCKB whilst the data line SDCKA" | verified (Sega patent; SK31.1, SK31.5, SK31.9 agree) |
| K31.6 | End pattern: from SDCKB's fall to its rise, SDCKA falls twice. Sequence: SDCKA high, SDCKB high then low, SDCKA low-high twice, SDCKB high. | TASK Wire; judge `steps`, `parse` | SK31.4 (sequence: SK31.5) | "two negative edges of data line SDCKA whilst the data line SDCKB is at level" | verified (patent); the step order from SK31.5 and SK31.2 |
| K31.7 | A frame is a header word, 0 to 255 data words and a checksum byte; the header holds command, recipient, sender and the number of additional words. | TASK Host interface; judge `frame` | SK31.3 | "contains the command number, sender and recipient information, and the number of additional words" | verified (reverse engineered) |
| K31.8 | Each 32-bit word goes on the wire least significant byte first, so the header's bytes are sent as: word count, sender, recipient, command (the decoder's Size, SrcAP, DstAP, Cmd). | TASK Host interface | SK31.1 | "the byte sent first is actually the last of the four bytes" | verified (SK31.5 table agrees) |
| K31.9 | The checksum is the XOR of every byte of the frame, sent after the data. | TASK Host interface; judge `checksum`; decoder "Cksum error" | SK31.1 | "This checksum is just a bytewise XOR of all the bytes of the packet sent." | verified (SK31.4: 8-bit parity added by hardware) |
| K31.10 | The transfer rate is 2 Mbit/s at most. | TASK Rate; report | SK31.4 | "the transfer rate is, for example, 2 Mbps at maximum" | verified (Sega patent) |
| K31.11 | Comstedt's model: a phase of 0.5 us per bit; the data line stays stable at least 1/4 us after the clock falls. | TASK rule T1; judge EDGE_MIN_NS | SK31.1 (diagram SK31.2) | "The data must now remain stable on pin 5 for at least ¼µs." | verified (reverse engineered). Conflicts with K31.12: the Dreamcast itself holds about 160 ns |
| K31.12 | The Dreamcast sends each phase in about 160 ns (3 phases a bit, about 2 Mbit/s). | TASK Receive; judge DC_PHASE_NS | SK31.5 | "The Dreamcast host transmits each phase at about 160 nanoseconds" | fetched, secondary (from SK31.7's captures, not opened) |
| K31.13 | Peripherals usually send about 250 ns per phase. | TASK Rate; judge KEY_PHASE_NS, BIT_MIN_NS | SK31.5 | "usually transmit a little slower at about 250 nanoseconds per phase" | fetched, secondary |
| K31.14 | A bit is three phases: clock high, data to its value, clock low; only one line changes per phase. | TASK Wire; judge `steps` | SK31.5 | "only one line may change its logic level within each phase" | fetched, secondary (cites SK31.4) |
| K31.15 | Observed minimum spacing: about 125 ns between edges on different lines, about 225 ns on the same line; no maximum time. | TASK rule T1; judge EDGE_MIN_NS | SK31.5 | "edge of one line and an edge of the other is about 125 nanoseconds" | fetched, secondary |
| K31.16 | During a transmission both lines must not be high together for long. | TASK rule T4; judge BOTH_HIGH_MAX_NS (the 1 us bound is the judge's) | SK31.5 | "a device should not drive both lines HIGH for very long" | fetched, secondary |
| K31.17 | The host speaks first; a peripheral sends one packet in reply to each request. | TASK Role | SK31.5 | "will only communicate 1 packet of data in response to a request" | fetched, secondary (SK31.4: "A command is always transmitted initially by the host") |
| K31.18 | Before transmitting, a device checks that the bus has been neutral for a while. | TASK rule T5 | SK31.5 | "it must verify the bus is neutral for a sufficient amount of time" | fetched, secondary; "a while" unquantified |
| K31.19 | Devices start their reply some time after 50 us of neutral bus after the end sequence. | TASK rule T5; judge TURN_MIN_NS | SK31.6 | "starts responding some time after 50 microseconds from the point of the bus going neutral" | fetched, secondary (an implementer's observation) |
| K31.20 | The Dreamcast waits a software-set time for a reply; the value is not in any fetched source. | TASK rule T5 (the 200 us maximum is the judge's) | SK31.3 | "the hardware will wait a configurable amount of time for the response" | verified that it is configurable; the value is unverified |
| K31.21 | Comstedt's start pattern ends with SDCKB pulled low again after SDCKA returns high. | TASK Wire (bit 0's data phase does this when bit 0 is 0) | SK31.1 | "Finally, pin 1 is returned to high, and pin 5 is yet again pulled low." | verified (reverse engineered); SK31.5 and the decoder do not require it |
| K31.22 | The decoder: a start needs exactly 4 SDCKB falls and SDCKB high when SDCKA rises; a frame must hold 4 * (Size + 1) bytes plus the checksum ("Size error"); a wrong XOR gives "Cksum error"; any other order of falls gives "Frame error". | TASK Judge; judge `decoded` | SK31.9 | "if count == 4:" | verified (code read) |

Judge's choices with no source (stated as such in TASK.md): Keyer's phase
250 to 275 ns (from K31.13 with a 10 % band), at most 1 us between edges in
the start and end sequences, both lines high at most 1 us in a frame
(K31.16), a reply at most 200 us after the request (K31.20), the
Dreamcast's first request 20 us after reset, and the Dreamcast model's
phase rounded to whole cycles (167 ns at 60 MHz, 160 ns at 50 MHz).

## Order 32: `avr_pdi` (AVR XMEGA PDI)

All sources fetched with curl into `fetch/` on 2026-12-16 (text by pdftotext -layout).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK32.1 | Atmel XMEGA AU Manual, 8331F-AVR-04/2013, chapter 32 "Program and Debug Interface" | https://ww1.microchip.com/downloads/en/DeviceDoc/Atmel-8331-8-and-16-bit-AVR-Microcontroller-XMEGA-AU_Manual.pdf | adba6ee1b1d988a6 | fetched 2026-12-16 |
| SK32.2 | Atmel XMEGA A Manual (doc8077), PDI chapter (the manual the decoder cites) | https://ww1.microchip.com/downloads/en/DeviceDoc/doc8077.pdf | 7baeb8017da442a9 | fetched 2026-12-16 |
| SK32.3 | Atmel AVR1612 "PDI programming driver", 8282A-AVR-11/10 (the app note the decoder cites) | https://ww1.microchip.com/downloads/en/Appnotes/doc8282.pdf | 7e3bdc52a6aa7ad1 | fetched 2026-12-16 |
| SK32.4 | Atmel ATxmega16A4U to 128A4U datasheet, Atmel-8387H 09/2014 (electrical characteristics) | https://ww1.microchip.com/downloads/en/DeviceDoc/Atmel-8387-8-and16-bit-AVR-Microcontroller-XMEGA-A4U_Datasheet.pdf | 8089d372cdfcb13b | fetched 2026-12-16 |
| SK32.5 | sigrok decoder `avr_pdi` at the pinned commit 71f4514, `pd.py` (local copy, ~/.cache/keyer-sigrok/71f4514/avr_pdi/) | (pinned checkout) | d73ce4934b9db5c7 | read 2026-12-16 |

SK32.2 repeats the SK32.1 text for every fact below that it was checked against
(K32.5, K32.6, K32.8, K32.12, K32.13, K32.10's little-endian rule).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K32.1 | Two pins: PDI_CLK is the target's Reset pin, PDI_DATA a dedicated data pin; half duplex, synchronous | TASK role, pins; judge LineTarget | SK32.1 32.2, 32.3 | "uses the Reset pin for the clock input (PDI_CLK) and one other dedicated pin" | verified |
| K32.2 | A frame is a start bit, 8 data bits, an even parity bit and two stop bits | TASK frames; judge Target, timing (stop bits) | SK32.1 32.3.3 | "one character of eight data bits, with a start bit, a parity bit, and two stop bits" | verified |
| K32.3 | Bit order in the frame: start, data bits 0 to 7 (least significant first), parity, Sp1, Sp2; start low, stops high; IDLE is a high level | TASK frames | SK32.1 Fig. 32-4, 32.3.3 | "(IDLE) St 0 1 2 3 4 5 6 7 P Sp1 Sp2 (St/IDLE)" | verified (figure) |
| K32.4 | Enabling starts with DATA held high longer than the external reset minimum pulse width; for the A4U that row reads 95 and 1000 ns | TASK start-up (2 us before the first rise); judge ENABLE_MIN_NS | SK32.1 32.3.1; SK32.4 Table 36-18 | "forcing the PDI_DATA line high for a period longer than the equivalent external reset" / "tEXT Minimum reset pulse width 95 1000 ns" | verified; the column of each number is unclear in the text, the judge takes the larger |
| K32.5 | Then DATA stays high for 16 PDI_CLK cycles; the first PDI_CLK cycle starts no later than 100 us after the reset function is disabled | TASK start-up; judge IDLE_ENABLE, ENABLE_MAX_NS, LineTarget enable | SK32.1 32.3.1, SK32.2 | "keep the PDI_DATA line high for 16 PDI_CLK cycles" / "must start no later than 100µs after" | verified |
| K32.6 | A PDI_CLK slower than about 10 kHz is inactivity and disables the PDI | TASK clock phases (at most 50 us); judge PHASE_MAX_NS | SK32.1 32.3.2, SK32.2 | "lower than approximately 10kHz, this is regarded as inactivity on the clock line" | verified |
| K32.7 | BREAK is 12 bits of low level, IDLE 12 bits of high level, both extendable | TASK (no BREAK is sent); judge decode (BREAK is a problem) | SK32.1 32.3.3 | "The BREAK character is equal to a 12-bit length of low level." | verified |
| K32.8 | Both sides change DATA on the falling PDI_CLK edge and sample it on the rising edge | TASK bit timing; judge timing_problems (DATA edges in the low phase), LineTarget | SK32.1 32.3.4, SK32.2, SK32.3 2.2 | "set up (changed) on the falling edge of PDI_CLK and sampled on the rising edge" | verified |
| K32.9 | The PDI starts in RX mode waiting for a start bit; a parity or frame error puts it in ERROR until a BREAK | judge LineTarget (reports such errors) | SK32.1 32.3.4, 32.5.4 | "By default, it is in RX mode, waiting for a start bit." | verified |
| K32.10 | Instruction byte: bits 7:5 command (LDS 0, LD 1, STS 2, ST 3, LDCS 4, REPEAT 5, STCS 6, KEY 7), bits 3:2 address size or pointer mode, 1:0 data size (byte, word, 3, 4 bytes); LDCS/STCS bits 3:0 the register; multi-byte values little-endian | TASK (instructions); judge Target, commands() | SK32.1 Fig. 32-14, 32.6.2; SK32.3 Table 2-1 | "Any register update is performed in a little-endian fashion." | verified |
| K32.11 | RX to TX: the target inserts a guard time of IDLE bits, at least 2, default 128; CTRL (CS register 2) GUARDTIME 000..111 = 128, 64, 32, 16, 8, 4, 2, 2 | TASK turnaround; judge Target.guard, LineTarget, timing (gap of 2) | SK32.1 32.3.7, 32.7.3, Table 32-1 | "The minimum transition time between RX and TX mode is two IDLE cycles" | verified |
| K32.12 | The programmer loses control of DATA when the target turns to TX; turning back to TX the programmer inserts at least one IDLE bit; the target inserts no guard time TX to RX | TASK turnaround; judge LineTarget (collision, missing IDLE), timing | SK32.1 32.3.7, 32.7.3; SK32.2 | "a single IDLE bit, at minimum, should be inserted before the start bit" | verified |
| K32.13 | The NVM programming key is 0x1289AB45CDD888FF, sent with KEY (8 bytes) | judge messages(), Target (STATUS.NVMEN) | SK32.1 32.5.3, SK32.2 | "The key that will enable NVM programming is: 0x1289AB45CDD888FF" | verified |
| K32.14 | REPEAT n runs the next instruction n + 1 times; KEY overrides the repeat counter; LDCS/STCS move one byte; STATUS bit 1 NVMEN, RESET signature 0x59 (reads back its lsb), CTRL GUARDTIME | judge Target, commands(), messages() | SK32.1 32.5.6.8, 32.7.1 to 32.7.3 | "the initial repeat counter value plus one gives the total number of times" | verified |
| K32.15 | The maximum PDI frequency (typical characteristics, A4U) lies on a 10 to 34 MHz axis over 1.6 to 3.6 V | report (1 MHz is far below the limit) | SK32.4 Fig. 37-84 | "Figure 37-84. Maximum PDI frequency vs. VCC." | verified (a plot of typical values, no table) |
| K32.16 | PDI_DATA has an internal pull resistor (AU manual); AVR1612 says pulled down; PDI_CLK (Reset) pulled up | report (bench pull-ups) | SK32.1 32.3; SK32.3 Table 3-1 | "PDI_DATA: PDI data input/output (internally pulled-down)" | verified |
| K32.17 | The decoder samples DATA on each rising edge of the `reset` channel, makes a bit slot between falling edges, reads 11-bit frames (one stop bit), ignores high bits while waiting for a start bit, and needs a falling edge before its first slot | TASK (decoder notes); judge bit_slots() | SK32.5 handle_clk_edge, handle_bits | "we can read the data stream with one stop bit" | verified (code) |
| K32.18 | The decoder's rows: "UART fields" (Data: xx, Parity error, Stop bit error, Break condition), "PDI commands" (mnemonic and items, e.g. "LDS 0x5a 0xc3") | judge decoded(), commands() | SK32.5 annotations, handle_byte | "cmd_txt_nice = ' '.join(self.cmd_insn_parts_nice)" | verified (code, and run on the judge's waveform) |

Judge's own choices (no source): the target model changes DATA 100 ns after a
falling edge; each PDI_CLK phase at least a quarter of the nominal period; DATA
edges at least 1 cycle after the fall and 100 ns before the rise; 2 us (not
1 us) before the first rise; the run budget. None is unverified: they are
stated as the judge's in TASK.md.

## Order 33: `rc_encode` (PT2262-style remote encoder)

All sources fetched 2026-12-16 into `fetch/` (except SK33.8, the pinned
decoder already on disk). Quotes are at most 15 words.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK33.1 | Princeton Technology, PT2262 Remote Control Encoder datasheet V4.0, July 2011 (Wayback copy of the maker's file; the live https site fails TLS verification here, its TWCA root is not in the local trust store) | https://web.archive.org/web/20220330075532id_/http://www.princeton.com.tw/Portals/0/Product/PT2262_5.pdf | 5c67588c3ae1 | 2026-12-16 |
| SK33.2 | Princeton Technology, PT2272 Remote Control Decoder datasheet V4.0, February 2015 (Wayback copy) | https://web.archive.org/web/20220922121122id_/http://www.princeton.com.tw/Portals/0/Product/PT2272.pdf | e53af30ef802 | 2026-12-16 |
| SK33.3 | PT2262 short datasheet (pin table, no waveforms), distributor copy | https://mantech.co.za/Datasheets/Products/pt2262_s.pdf | 92a19ffce85a | 2026-12-16 |
| SK33.4 | PT2262 older datasheet (application circuits only), Adafruit copy | https://cdn-shop.adafruit.com/datasheets/PT2262.pdf | 0df05d2dc5d0 | 2026-12-16 |
| SK33.5 | PT2272 datasheet v3.4, August 1999, Adafruit copy | https://cdn-shop.adafruit.com/datasheets/PT2272.pdf | 3f660cd4197a | 2026-12-16 |
| SK33.6 | sigrok wiki, Protocol decoder:Rc_encode (supported ICs, resources) | https://sigrok.org/wiki/Protocol_decoder:Rc_encode | 025f812f8276 | 2026-12-16 |
| SK33.7 | rc-switch wiki, KnowHow_LineCoding (the decoder wiki's first resource) | https://raw.githubusercontent.com/wiki/sui77/rc-switch/KnowHow_LineCoding.md | 79bef91a5676 | 2026-12-16 |
| SK33.8 | libsigrokdecode `decoders/rc_encode/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/rc_encode/pd.py | 85ea792f4551 | on disk |

### Facts

| id | fact | used at | source | quote | status |
|---|---|---|---|---|---|
| K33.1 | An AD bit is 32 alpha: two pulse cycles of 16 alpha. Bit "0" = 4 alpha high, 12 low, 4 high, 12 low; "1" = 12 high, 4 low, 12 high, 4 low; "f" = 4 high, 12 low, 12 high, 4 low (diagram labels "1 bit = 32α", "4α", "12α") | TASK.md pulse table; judge `PATTERN`, `model_edges`, `timing_problems` | SK33.1 p.7 (same in SK33.2 p.8) | "One bit waveform consists of 2 pulse cycles." | verified |
| K33.2 | The sync bit is 128 alpha: 4 alpha high, then 124 alpha low | TASK.md; judge `SYNC_HIGH`, `SYNC_LOW` | SK33.1 p.7 | "The Synchronous Bit Waveform is 4 bits long with 1/8 bit width pulse." | verified |
| K33.3 | A code word is the 12 AD bits A0, A1 ... A5, A6/D5 ... A11/D0, in that order, then one sync bit | TASK.md host interface; judge `pack`, `decoded` | SK33.1 p.7-8 | "A Code Word consists of 12 AD bits followed by one Sync Bit." | verified |
| K33.4 | A code frame is four continuous code words; while /TE stays active the chip sends another frame | TASK.md (four words per code, frames back to back); judge `WORDS_PER_FRAME` | SK33.1 p.8 | "A Code Frame consists of four (4) continuous Code Words." | verified |
| K33.5 | DOUT is low when the encoder is not transmitting | TASK.md (idle low, polarity); judge `timing_problems` | SK33.1 p.6 (also SK33.3) | "When PT2262 is not transmitting, DOUT outputs low (Vss) voltage." | verified |
| K33.6 | alpha is the period of the chip's single-resistor oscillator; the encoder chart shows about 10 kHz for 3.3 MOhm | TASK.md (alpha = 100 us); judge `ALPHA_NS` | SK33.1 p.7-8 | "where: α = Oscillating Clock Period" | verified for the definition; the 10 kHz value is read off a log-scale chart, approximate |
| K33.7 | In common 433 MHz remotes the short pulse (4 alpha) is about 300 to 500 us, so alpha is 75 to 125 us | TASK.md (alpha = 100 us is typical) | SK33.7 | "About 300 to 500 microseconds" | verified from a secondary source (the decoder's own reference), not a datasheet |
| K33.8 | The PT2272 decoder acts only after two consecutive code words with matching address | report.md (why a frame has several words) | SK33.2 p.8 | "If both addresses match for 2 consecutive code words" | verified |
| K33.9 | The PT2272's oscillator must be 2.5 to 8 times the PT2262's; the datasheets give no tolerance on the encoder's pulse widths | report.md (the +-3 % + 2 us tolerance is the judge's choice) | SK33.1 p.8 | "the oscillator frequency of PT2272 must be 2.5 ~ 8 times" | verified |
| K33.10 | Each AD bit is "0", "1" or "f" for an address pin tied low, high or left floating | TASK.md (trit values) | SK33.1 p.7 | "An AD Bit can be designated as Bit “0”, “1” or “f”" | verified |
| K33.11 | sigrok's rc_encode (linecoding SC52x2/HX22x2, the default) reads 4 edge intervals per bit and checks only ratios: long 2 to 5 times the first interval, "equal" 0.5 to 1.5 times; the first edge of the recording starts A0; after 12 bits the next edge ends the sync pulse and the decoder skips 8 times that pulse's length before waiting for the next word; it outputs "0", "1", "f", "U" and "Sync" on the Bits row | TASK.md (what the decoder needs); judge `decoded`, self-checks | SK33.8 | "lmin = 2 # long min multiplier" | verified (source at the pinned commit; behaviour tried on the judge's waveforms) |

## Order 34: `graycode` (quadrature encoder)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK34.1 | Broadcom/Avago HEDS-5500/5540, HEDS-5600/5640, HEDM-5500/5540/5600 two- and three-channel optical incremental encoders, data sheet AV02-1046EN | https://docs.broadcom.com/doc/AV02-1046EN | b2272d5033179041 | fetched 2026-12-16 |
| SK34.2 | Same Sky (CUI Devices) AMT10 series modular incremental encoder data sheet | https://www.sameskydevices.com/product/resource/amt10.pdf | a1363540059d2245 | fetched 2026-12-16 |
| SK34.3 | US patent 2,632,058, F. Gray, "Pulse code communication" (the reflected binary code) | https://patentimages.storage.googleapis.com/pdfs/US2632058.pdf | 93d87a818d6a7def | fetched 2026-12-16 |
| SK34.4 | sigrok wiki, "Protocol decoder:graycode" (oldid 15023) | https://sigrok.org/wiki/Protocol_decoder:Graycode | a35e0fcfd2aef531 | fetched 2026-12-16 |
| SK34.5 | sigrok `graycode` decoder, pd.py at the pinned commit 71f4514 (local copy, ~/.cache/keyer-sigrok/71f4514/graycode/pd.py; not fetched this session) | libsigrokdecode decoders/graycode/pd.py | 882b9e83375930eb | read 2026-12-16 |

Copies are in `fetch/` (PDFs with `pdftotext -layout` text beside them).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K34.1 | In a reflected binary (Gray) code the codes of neighbouring values differ in exactly one digit; two lines A, B in quadrature are the 2-bit case: 00, 10, 11, 01 (A, B). | TASK Facts; judge GRAY table | SK34.3 col. 2 | "the next lower and the next higher number" ... "in only one digit" | verified |
| K34.2 | A and B are in quadrature (90 degrees apart); a cycle has 4 states, each nominally 90 electrical degrees. | TASK Facts, Rate; judge step_cycles | SK34.1 p. 2 | "There are 4 states per cycle, each nominally 90°e." | verified |
| K34.3 | State width is the time between a transition on A and the neighbouring transition on B. | TASK Timing; judge timing_faults (merged A/B edges) | SK34.1 p. 2 | "between a transition in the output of channel A and the neighbouring transition" | verified |
| K34.4 | HEDS-5500 logic state width error at most 45 electrical degrees (of a nominal 90). | TASK Timing (the sheet's 1 % is far inside it) | SK34.1 p. 4 | "Logic State Width Error ∆S 5 45 °e" | verified |
| K34.5 | HEDS-5500 count frequency (cycles per second = rpm x N / 60) at most 100 kHz. Our 10 us state is 25 kHz. | TASK Rate | SK34.1 p. 4 | "Count Frequency f 100 kHz Velocity (rpm) x N/60" | verified |
| K34.6 | Counter-clockwise rotation: A leads B (HEDS-5500, viewed from the encoder end; AMT10, viewed from the front). | TASK Host interface (sign of a move) | SK34.1 p. 2; SK34.2 p. 1 | "A leads B for CCW rotation (viewed from front)" | verified |
| K34.7 | AMT10: state width S = T/4 of a pulse period T; pulse width T/2; counts per revolution = PPR x 4. | TASK Facts (pulse width 2 T follows) | SK34.2 p. 3 | "S A/B state width T/4 mechanical degrees" | verified |
| K34.8 | HEDS-5540 index pulse: one state wide, coincident with the low states of A and B, once per turn. Not emulated (the decoder has no index input). | report.md | SK34.1 p. 2 | "coincident with the low states of channels A and B" | verified |
| K34.9 | Decoder: channels d0..d7 contiguous; phase = Gray decode of the lines with d0 as bit 0; the count changes by the phase step mod 4; a step of 2 (both lines changed between two samples) is annotated "±π" and not counted. With d0 = A, +1 is A leading B. | TASK Facts; judge decoded() | SK34.5 | "elif abs(vold) == self.ENCODER_STEPS // 2: message = '±π'" | verified (pinned code) |
| K34.10 | Decoder: a value (phase, increment, count) is annotated only when it changes, for the value it leaves; the last value is never annotated. Increments are run-length (one annotation per run of equal increments). | TASK Facts; judge SENTINEL | SK34.5 | "if newval != self.value: if self.value is not None: self.onchange(" | verified (pinned code) |
| K34.11 | Decoder options at the pinned commit: `edges` (default 0) and `avg_period` (default 10). The wiki also lists `numchannels`, which the pinned code does not have. | TASK Judge | SK34.5; SK34.4 | "numchannels, edges, avg_period" (wiki) | verified |
| K34.12 | The decoder's first sample sets the start phase; reset levels A = B = 0 are phase 0, count 0. | TASK Reset | SK34.5 | "startbits = self.wait()" | verified (pinned code) |

Nothing on the sheet is unverified. There is no standard step rate for
quadrature encoders: the rate is a sheet choice inside K34.5.

## Order 35: `qi` (Qi in-band communication)

All fetched 2026-12-16 with curl into `fetch/` (this directory). sha256 prefixes are of the
fetched bytes. The decoder at the pinned commit was read from the local cache, not fetched.

### Sources

| id | document | URL | sha256 prefix | fetched |
|---|---|---|---|---|
| SK35.1 | Qi Specification v2.2.1, Communications Physical Layer (PDF, publish date 19 June 2025), inside the public zip of SK35.3 | https://members.wirelesspowerconsortium.com/media/2jcbch1r/qi-v221.zip (zip `eed0573a540de576`) | a6e8d5aab672888a | fetched 2026-12-16 |
| SK35.2 | Qi Specification v2.2.1, Communications Protocol (PDF), same zip | same zip | 76dfcd081df156e4 | fetched 2026-12-16 |
| SK35.3 | WPC "Download the Qi Specifications" page, which links the zip as "the latest publicly available Qi Specifications" (no login, no terms to accept; the zip is served directly) | https://www.wirelesspowerconsortium.com/knowledge-base/qi-specification/download-the-qi-specifications/ | 136eab9bb755d85f | fetched 2026-12-16 |
| SK35.4 | TI BQ51013B datasheet (SLUSB62D, Qi receiver) | https://www.ti.com/lit/ds/symlink/bq51013b.pdf | 386319455323784d | fetched 2026-12-16 |
| SK35.5 | TI bq500212A datasheet (SLUSBD6D, Qi transmitter) | https://www.ti.com/lit/ds/symlink/bq500212a.pdf | 0551a29f767ca913 | fetched 2026-12-16 |
| SK35.6 | sigrok wiki, Protocol decoder:Qi (its spec link, wirelesspowerconsortium.com/developers/specification.html, now answers 404) | https://sigrok.org/wiki/Protocol_decoder:Qi | 8615362095b1cd14 | fetched 2026-12-16 |
| SK35.7 | sigrok-dumps qi/gpmq8005a-nexus5 (README and .sr capture, 1 MHz, a real receiver) | https://raw.githubusercontent.com/sigrokproject/sigrok-dumps/master/qi/gpmq8005a-nexus5/ | README 2866944812520fe3, .sr 066d92c27a36b752 | fetched 2026-12-16 |
| SK35.8 | sigrok-dumps qi/noname-samsung5 (README and .sr capture, 250 kHz) | https://raw.githubusercontent.com/sigrokproject/sigrok-dumps/master/qi/noname-samsung5/ | README 6853da23d1e9e496, .sr 934f788f1b34e333 | fetched 2026-12-16 |
| SK35.9 | sigrok decoder `qi`, pd.py at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/qi/pd.py (local) | f81f1f50822b637f | read 2026-12-16 |
| SK35.10 | TI bq51050B datasheet (fetched, only corroborates SK35.4; not used) | https://www.ti.com/lit/ds/symlink/bq51050b.pdf | 1727e4d15fb5f747 | fetched 2026-12-16 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K35.1 | Each bit is one full period tCLK of a clock fCLK = 2 kHz +-4% | TASK rate, judge F_TOL, HALF_S | SK35.1 sec. 2.2; SK35.4 sec. 8.3.9 agrees (0.5 ms, 2 kHz) | "This internal clock signal shall have a frequency fCLK = (2 ± 4%) kHz." | verified |
| K35.2 | ONE: transitions at the clock's rising and falling edges; ZERO: one transition at the rising edge | TASK, judge model_edges, analyse | SK35.1 sec. 2.2 | "encode a ZERO bit using a single transition in the Power Signal" | verified; the clock's duty cycle is not given, the judge assumes 50% (centre edge at 250 us), as the real captures SK35.7/8 show (halves of 245 to 260 us) |
| K35.3 | 11-bit byte: start ZERO, 8 data bits LSB first, odd parity, stop ONE | TASK, judge bits_of, analyse | SK35.1 sec. 2.3; SK35.4 agrees | "The start bit is a ZERO. The order of the data bits is LSB first." | verified |
| K35.4 | Packet = preamble (11 to 25 ONEs), header, message, checksum | TASK, judge PRE_MIN/PRE_MAX | SK35.1 sec. 2.4; SK35.4, SK35.5 name the four parts | "a minimum of 11 and a maximum of 25 bits, all set to ONE" | verified |
| K35.5 | The transmitter needs at least 4 preamble bits followed by a start bit | TASK K35.15 | SK35.1 sec. 2.4 | "detected at least 4 preamble bits that are followed by a start bit" | verified |
| K35.6 | Message size from the header (Table 9) | TASK, judge msg_size, HEADERS | SK35.1 sec. 2.4.1, Table 9 | "0x20…0x7F 2 + (Header – 32) / 16 6 × 16 messages (size 2…7)" | verified |
| K35.7 | Checksum C = H xor B0 xor ... xor Blast | TASK, judge checksum | SK35.1 sec. 2.4.3 (the formula is an image; read from the page rendered with pdftoppm) | "C := H ⊕ B0 ⊕ B1 ⊕ … ⊕ Blast" | verified (from the rendered page; also the decoder's calc_checksum and Checksum OK on the real captures) |
| K35.8 | Packet end = edge at the centre of the final stop bit; after an odd number of bytes an extra edge from switching the modulator off; the modulator is off before the preamble (Figure 6) | TASK, judge analyse (end reference, line low after) | SK35.1 sec. 2.4.5, Figure 6 and footnote 1 of sec. 2.4 | "the communications signal contains an additional edge" | verified; the time of the off edge is not specified (see K35.14) |
| K35.9 | tsilent: the next preamble starts at tsilent after the previous packet's end, minimum 6 ms, target 7 ms | TASK, judge GAP_MIN_S | SK35.2 sec. 5.2.1, Table 16 (configuration phase; Table 18 reuses it for negotiation) | "start to transmit the preamble of a next data packet at tsilent" | verified for the configuration and negotiation phases; applying it to every packet is the judge's choice |
| K35.10 | Packets go from receiver to transmitter by load (amplitude) modulation; bit rate 2 kbps | report, role | SK35.4 sec. 8.1; SK35.5 sec. 7.3.1.4 | "Differential bi-phase encoding is used for the packets. The bit rate is 2-kbps." | verified |
| K35.14 | The decoder reads a bit when the edge that ends it arrives; a ONE when two intervals sum to 0.75 to 1.25 bit; a ZERO for one interval in that range | TASK, judge (odd packets only; off edge at 250 us) | SK35.9 handle_transition, in_tolerance; tried on the judge's waveform: off edge 150 to 350 us decodes, 100 us and 400 us do not; an even-length packet loses its checksum byte | "return (0.75 * self.bit_width) < l < (1.25 * self.bit_width)" | verified (decoder source and runs) |
| K35.15 | The decoder returns to idle on an interval over 1.25 bit and starts a packet on bits 1,1,1,1,0 | TASK | SK35.9 add_bit, handle_transition; tried: a quiet time of 550 us between packets fails, 750 us passes | "self.bits[-5:] == [1, 1, 1, 1, 0]" | verified (decoder source and runs) |
| K35.16 | Decoder bugs: header 0x06 (put with a stray argument) and 0x81 (list formatted as a tuple) raise exceptions; checksum errors are annotated in the OK class | judge HEADERS (0x06 left out; 0x81 is size 8, not used) | SK35.9 process_packet | "'PCH: %d' % self.packet[1]], 'PCH')" | verified (decoder source) |
| K35.17 | Real receivers switch the modulator off about 245 us after the final stop bit's centre and leave over 1 ms quiet between packets | TASK K35.14 (250 us) | SK35.7, SK35.8 edges | (capture data, no text) | verified (captures decoded by the pinned decoder: Control Error, Received Power, Signal Strength, Identification, Configuration, all Checksum OK) |

## Order 36: `ook` (on-off keying, Oregon Scientific v3.0)

All fetched 2026-12-16 with curl into `fetch/` (text copies made with pdftotext).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK36.0 | sigrok `ook` decoder, `pd.py` at the pinned commit 71f4514 (local copy, read in full) | ~/.cache/keyer-sigrok/71f4514/ook/pd.py | 461c5a248203 | read 2026-12-16 |
| SK36.1 | "Oregon Scientific RF Protocol Description (Versions 1.0, 2.1, 3.0)", June 2011, 23 pp. The sourceforge original answered 403; the archive copy and the osengr.org copy (https://www.osengr.org/WxShield/Downloads/OregonScientific-RF-Protocols.pdf) are byte-identical | https://web.archive.org/web/2020/http://wmrx00.sourceforge.net/Arduino/OregonScientific-RF-Protocols.pdf | b63210c5d3ca | fetched 2026-12-16 |
| SK36.2 | Same document, November 2012 revision ("plus AcuRite 00955 and OS SL-109H"), 28 pp. | https://www.osengr.org/WxShield/Downloads/OregonScientific-RF-Protocols-II.pdf | a1a1b7e49315 | fetched 2026-12-16 |
| SK36.3 | sigrok wiki, "Protocol decoder:Ook" (oldid 13782, last edited 2018-10-13) | https://sigrok.org/wiki/Protocol_decoder:Ook | e4f32929a6c7 | fetched 2026-12-16 |
| SK36.4 | Atmel application note 9164B "Manchester Coding Basics" (a reference of SK36.3; its nesweb.ch link no longer resolves, fetched from Microchip) | https://ww1.microchip.com/downloads/en/AppNotes/Atmel-9164-Manchester-Coding-Basics_Application-Note.pdf | a3291c1b608a | fetched 2026-12-16 |

SK36.1 and SK36.2 are a community reverse-engineering description, not a
manufacturer specification (it says its content was "gathered from various
postings on the internet"). No Oregon Scientific specification could be
found to fetch. The facts below are verified against these copies, which
is as primary as this protocol gets.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K36.1 | Oregon Scientific v2.1/v3.0 sensors send OOK, Manchester coded, on a 433.92 MHz carrier | TASK.md role; report | SK36.1 p.1 (SK36.2 p.1 same) | "on-off-keying (OOK) with Manchester coding on a carrier frequency of 433.92MHz" | verified |
| K36.2 | "Normal" Manchester: a 0 is an off-to-on transition at mid-bit; the bit equals the RF state before that transition (a 1 is on then off) | TASK.md coding; judge `model_edges`, `frame_bits` | SK36.1 p.1 | "the bit value is equal to the RF state before the transition." | verified; the decoder reads it this way (tested, see K36.16) |
| K36.3 | v2.1 and v3.0 bit rate 1024 Hz | TASK.md rate; judge `BIT_HZ` | SK36.1 p.1 | "version 2.1 and 3.0 sensors use a bit rate of 1024Hz" | verified |
| K36.4 | Measured v2.1/v3.0 sensors keep the rate within a few tenths of a hertz | TASK.md tolerance (the sheet's 0.1% is looser, see report); judge `RATE_TOL` | SK36.1 p.1 | "this rate does not vary by more than a few tenths of a Hertz" | verified (a measurement, not a limit) |
| K36.5 | v3.0 preamble is 24 one bits | TASK.md frame; judge `PREAMBLE` | SK36.1 p.3 | "The preamble consists of “1” bits, 24 bits (6 nibbles) for v3.0 sensors" | verified |
| K36.6 | The sync nibble is 0101 in the order of transmission | TASK.md frame; judge `SYNC` | SK36.1 p.3 | "A sync nibble (4-bits) which is “0101” in the order of transmission." | verified |
| K36.7 | Nibbles are sent least significant bit first | TASK.md byte order; judge `frame_bits` | SK36.1 p.3; SK36.2 p.6 ("LSB of each nibble goes out first") | "Since nibbles are sent LSB first" | verified |
| K36.8 | v3.0: bits not doubled, message not repeated (v2.1 doubles and repeats) | TASK.md frame (one copy per message) | SK36.1 p.4 table | "3.0 1024 Normal 24 No No -138 usec" | verified |
| K36.9 | Manchester pulses last exactly half or one clock period; v3.0 sensors shorten RF-on pulses by about 138 us | TASK.md timing (square pulses asked; the shortening is not) | SK36.1 p.2 | "The duration of Manchester-coded RF pulses is exactly either ½ or 1 data clock period" | verified |
| K36.10 | v2.1/v3.0 message layout: preamble, sync, payload (sensor ID, channel, rolling code, flags, data, checksum), post-amble; checksum is the 8-bit sum of nibbles | TASK.md host interface (payload is the host's, sent verbatim) | SK36.1 pp.3, 8 | "The 8-bit sum of nibbles 0..[n-5]" | verified |
| K36.11 | A v2.1 sensor (THGR122NX) leaves about 10.9 ms between its two repetitions | TASK.md gap (scale for the sheet's 10 ms; v3.0 gives no gap figure) | SK36.1 p.2 | "insert a gap (about 10.9 msec for the THGR122NX) between the two repetitions" | verified for v2.1 only; the 10 ms minimum is the sheet's choice |
| K36.12 | The decoder ends a frame after a low of five preamble periods | TASK.md gap, end of recording; judge `run_fw` | SK36.3; SK36.0 `decode` (`skip: 5 * self.sample_first`) | "looking for a low for five times the preamble period" | verified (and tested: gaps of 2 ms and more split frames) |
| K36.13 | The decoder's filter needs 7 pulses in a row within a factor of 5 of each other before it decodes | TASK.md (why nothing may precede the preamble) | SK36.3; SK36.0 `lock_onto_preamble` (`l2s = 5`) | "requires 7 pulses (adjustable from 3 to 10) in a row" | verified |
| K36.14 | Preamble option 1111: a preamble of ones, whose pulses are half a bit; 1010 is the other case | TASK.md decoder options; judge `STACK` | SK36.3 | "In one case the pulse samples represent the clock period, in the other only half." | verified (v3.0's 24 ones are the 1111 case) |
| K36.15 | Decoder output values: '0', '1', 'E' (error) | judge `decoded` (any 'E' is a fault) | SK36.0 header; SK36.3 | "'E': Error (invalid)" | verified |
| K36.16 | The wiki says the decoder's default Manchester is IEEE 802.3; on a test waveform the decoder reads high-then-low as 1, the opposite of SK36.4's convention and the same as K36.2 | report doubts; judge follows the tested behaviour | SK36.3; SK36.4 p.3 | "The default here is IEEE 802.3" | contradicted by test (judge `test_ook_selfcheck_model`) |
| K36.17 | SK36.4's convention: a 1 is a low-to-high mid-bit transition | report doubts only | SK36.4 p.3 | "A logical “1” is defined as a mid-point transition from low to high" | verified; not used for the frame |
| K36.18 | At end of frame the decoder guesses a final half-bit "buried in the timeout pulse" and may add one bit | TASK.md decoder; judge `same` | SK36.0 `decode_manchester_sim` | "Assume final half bit buried in timeout pulse." | verified by test: one extra '1' after frames whose last bit is 0 |

## Order 37: `xy2-100` (XY2-100 galvo interface)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK37.1 | Newson Engineering, "rhothor X7 I/O configuration: XY2-100", technical datasheet, revision 0703 (2 pages; the reference the sigrok decoder's `__init__.py` names) | http://www.newson.be/doc.php?id=XY2-100 | e91ca63f2cce4d7e | fetched 2026-12-16 (`fetch/newson_xy2-100.pdf`) |
| SK37.2 | Novanta, "ScanMaster Controller Hardware Reference Manual", 1040-0011 revision M, appendix F "XY2-100 Protocol Interface" (pp. 85 to 88) | https://novanta.com/precision-manufacturing/wp-content/uploads/sites/28/2026/07/ScanMaster-Controller-Hardware-Reference-Manual.pdf | cb47c703017c655b | fetched 2026-12-16 (`fetch/smc_hw_ref.pdf`) |
| SK37.3 | sigrok libsigrokdecode, decoder `xy2-100` (`pd.py`, `__init__.py`) at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/xy2-100/ (pinned copy, not fetched with curl) | pd.py 595ac537deebae0e | read 2026-12-16 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K37.1 | A frame (word) is 20 bits | TASK frame; judge `BITS` | SK37.1 | "a serial interface using 20-bit words, sent with a speed of 2 Mbit/s" | verified |
| K37.2 | The clock is 2 MHz (nominal); one bit per clock period | TASK rate; judge `XY_HZ` | SK37.1, SK37.2 | "The clock signal runs at a frequency of 2 MHz." / "Its nominal frequency is 2MHz." | verified |
| K37.3 | Word: 3 control bits C2..C0, 16 position bits D15..D0 MSB first, unsigned (offset binary), last bit even parity | TASK frame; judge `word_bits` | SK37.1, SK37.2 | "one 16-bit position word (unsigned, MSB first), and a parity bit (even parity)" | verified |
| K37.4 | Control code 001 means a 16-bit position follows | TASK frame | SK37.1, SK37.2 | "001 16-bit position data follows" | verified |
| K37.5 | SYNC is high for the first 19 bits and low for the parity bit, once per frame | TASK SYNC; judge SYNC check | SK37.1, SK37.2 | "It remains high for 19 bits and goes low when the parity can be sent." | verified |
| K37.6 | Data changes when the clock goes high and is sampled when it goes low; setup 50 ns; hold 100 ns (SK37.1) or 50 ns (SK37.2): the sheet uses 100 | TASK edges; judge `T_SETUP_NS`, `T_HOLD_NS` | SK37.1, SK37.2 | "When it goes high, the data bit changes." / "must observe a 50ns setup and 50ns hold" | verified (the hold differs between sources; the larger is used) |
| K37.7 | The clock runs continuously, 20 cycles per frame | TASK continuity; judge "clock stops" check | SK37.1, SK37.2 | "SENDCK: Continuously running clock" / "20 cycles per frame" | verified |
| K37.8 | The lines are TIA/EIA-422 differential pairs | report (Keyer drives single-ended logic levels) | SK37.2 | "a synchronous TIA/EIA-422-B differential digital interface" | verified |
| K37.9 | The STATUS line is sent by the scan head, not synchronised to the clock | report, TASK role (status not used) | SK37.1 | "it is not synchronised with the SENDCK input" | verified |
| K37.10 | The interface carries up to three position words (X, Y, Z) | report (only X and Y are used) | SK37.2 | "communication of three 16-bit position words and a single 16-bit status word" | verified |
| K37.11 | The decoder samples DATA and SYNC at each falling CLK edge and hands the bit on at the next rising edge; a frame ends at the bit whose SYNC sample is 0; fewer than 20 bits give "Not enough data bits" | TASK first edge, end of a run; judge `decoded` | SK37.3 | "bit_value = data" / "if len(self.bits) < 20:" | verified (code) |
| K37.12 | The decoder starts its first bit at the first rising CLK edge only (no bit before one) | TASK reset and first edge | SK37.3 | "if bit_ss:" | verified (code) |
| K37.13 | The decoder prints a 16-bit position as a two's complement number | judge `signed` | SK37.3 | "pos = pos if pos < 32768 else pos - 65536" | verified (code) |
| K37.14 | Clock tolerance: each period 500 ns +- 10 %, each frame 10 us +- 1 %, each phase at least 150 ns | TASK tolerances; judge `PERIOD_TOL`, `FRAME_TOL`, `PHASE_MIN_NS` | none (neither source gives a tolerance or a duty cycle) | - | unverified (the sheet's own choice) |
| K37.15 | A clock slower than 2 MHz (the bench run's 250 kHz) | rtl_case at 50 MHz only | none | - | unverified (a bench-only deviation, so the 1 MS/s analyser can record it) |

## Order 38: `morse` (International Morse code)

Fetched 2026-12-16 into `fetch/` with curl. The writer does not get this
file; TASK.md states each fact it cites.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK38.1 | Recommendation ITU-R M.1677-1 (10/2009), International Morse code (PDF, 1456560 bytes; text extracted with pdftotext to `fetch/itu.txt`) | https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-M.1677-1-200910-I!!PDF-E.pdf | a3eab8884c24200f | fetched 2026-12-16 |
| SK38.2 | sigrok `morse` decoder, `decoders/morse/pd.py` at the pinned commit 71f4514 (GitHub mirror of libsigrokdecode; byte-identical to `~/.cache/keyer-sigrok/71f4514/morse/pd.py`; sigrok.org's gitweb refused the fetch) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/morse/pd.py | d669f168fcdecb4c | fetched 2026-12-16 |
| SK38.3 | Wikipedia, "Morse code" (the decoder's own reference in `__init__.py`; secondary, not a standard) | https://en.wikipedia.org/wiki/Morse_code | 7cee2fb0629c5032 | fetched 2026-12-16 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K38.1 | The letters a to z and their signals (Annex 1, 1.1.1), as in the table of TASK.md | TASK.md code table; judge `CODE` | SK38.1 p. 2 | "the written characters that may be used and the corresponding Morse code signals" | verified |
| K38.2 | The figures 1 to 0 and their signals (1.1.2) | TASK.md code table; judge `CODE` | SK38.1 p. 2 | "1.1.2 Figures" ... "1 .−−−−" ... "0 −−−−−" | verified |
| K38.3 | Punctuation (1.1.3): . .-.-.-, , --..--, : ---..., ? ..--.., ' .----., - -....-, / -..-., ( -.--., ) -.--.-, " .-..-., = -...-, + .-.-., @ .--.-. | TASK.md code table; judge `CODE` | SK38.1 p. 3 | "Commercial at [@] .– – .– ." | verified |
| K38.4 | A dash is three dots long | TASK.md timing; judge `plan`, `timing_problems` | SK38.1 2.1 | "A dash is equal to three dots." | verified |
| K38.5 | The space between the elements of one character is one dot | TASK.md timing; judge `plan` | SK38.1 2.2 | "The space between the signals forming the same letter is equal to one dot." | verified |
| K38.6 | The space between two characters is three dots | TASK.md timing; judge `plan` | SK38.1 2.3 | "The space between two letters is equal to three dots." | verified |
| K38.7 | The space between two words is seven dots | TASK.md timing; judge `plan` | SK38.1 2.4 | "The space between two words is equal to seven dots." | verified |
| K38.8 | Words per minute by the standard word PARIS: 50 units a word, so a unit is 1200/WPM ms (60 ms at 20 WPM) | TASK.md speed; judge `unit_ns` | SK38.3 (secondary) | "the dit length at 20 WPM is 60 milliseconds" | **unverified** (no primary standard found: SK38.1 defines no speed) |
| K38.9 | Rec. ITU-R M.1677-1 gives the ratios only: no speed, no definition of a word per minute, no tolerance | TASK.md speed and tolerances (the 1 % and 0.5 ms are the judge's) | SK38.1 section 2 (read whole) | "2 Spacing and length of the signals" | verified (by absence) |
| K38.10 | The decoder has one channel `data` and one option `timeunit` (seconds, default 0.1); a high level is a mark (its symbols (1, 1) and (1, 3)) | TASK.md line, judge `decoded` | SK38.2 | "{'id': 'timeunit', 'desc': 'Time unit (guess)', 'default': 0.1}," | verified |
| K38.11 | The decoder starts at the first rising edge; everything before it is ignored | TASK.md reset paragraph | SK38.2 `decode_symbols` | "self.wait({0: 'r'})" | verified |
| K38.12 | Each interval between edges is rounded to whole units; only marks of 1 or 3 and spaces of 1, 3 or 7 are accepted; any other is annotated "!! ... !!" on the Units row and dropped | TASK.md gaps; judge `decoded` (problems) | SK38.2 `symbols`, `decode_symbols` | "self.put(prevtime, curtime, self.out_ann, [1, ['!! {:.1f}*{:.3g} !!'" | verified |
| K38.13 | With no edge for 5 units the decoder closes the current word (a timeout); a word is only shown then | TASK.md end of text; judge `TAIL_UNITS` | SK38.2 `decode_symbols` | "{'skip': int(5 * self.samplerate * timeunit)}" | verified |
| K38.14 | The decoder adapts its unit to the line, 20 % of the error per interval that is near a whole unit | report.md (why the judge's own timing check exists) | SK38.2 | "timeunit += (thisunit - timeunit) * 0.2 * max(0, 1 - 2*error)" | verified |
| K38.15 | The decoder shows letters in lower case, the apostrophe as ’ and the inverted commas as “ ” | TASK.md judge section; judge `SHOWN` | SK38.2 `alphabet` | "'.----.':   '’'," | verified |

### Measured on the judge's own waveform (sigrok-cli with the pinned decoders, 2026-12-16)

Not facts from a source; recorded so the sheet's warnings can be checked.

- With `timeunit` at the nominal unit, a waveform whose unit is 0.97 to 1.2 times nominal decodes cleanly; 0.75 and 1.3 times give "!!" and wrong letters. The judge's 1 % / 0.5 ms limit is far inside this.
- A word gap of 8, 9, 11, 12, 17 or 37 units gives one "!!" (the words still read right); one of exactly 10 units loses the next mark's rising edge (the 5-unit timeout and the edge fall together, and the decoder drops the edge), so "cd" reads "rd".
- A letter gap of 4 units merges the two letters into one unknown sign; 5 or 6 splits the word.
- A one-cycle high pulse at cycle 1 (20 us at 50 kHz) reads as a dot joined to the first character ("paris" read as "..--.aris").
- A long low lead-in before the first mark (3 s) decodes cleanly.
- The last word is shown only if the recording runs more than 5 units past the last falling edge (4.9 units: lost; 5.2: shown).

## Order 39: `stepper_motor` (STEP/DIR driver inputs)

All copies are in `fetch/` (PDFs also as `pdftotext -layout` text).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK39.1 | Allegro A4988 datasheet, A4988-DS Rev. 8, April 5, 2022 | https://www.allegromicro.com/-/media/files/datasheets/a4988-datasheet.pdf | d1dfba3bb7be2cbf | fetched 2026-12-16 |
| SK39.2 | TI DRV8825 datasheet, SLVSA73F (April 2010, revised July 2014) | https://www.ti.com/lit/ds/symlink/drv8825.pdf | 89082db6394fb0bc | fetched 2026-12-16 |
| SK39.3 | sigrok wiki, "Protocol decoder:Stepper_motor" (oldid 10701, edited 2015-04-02) | https://sigrok.org/wiki/Protocol_decoder:Stepper_motor | ce027df1f24f2732 | fetched 2026-12-16 |
| SK39.4 | sigrok decoder `stepper_motor/pd.py` at the pinned commit 71f4514 (the repository's cache, not fetched this session) | ~/.cache/keyer-sigrok/71f4514/stepper_motor/pd.py | a09f5c40cbd9fcc4 | read 2026-12-16 |

The decoder names no reference of its own; the wiki page (SK39.3) cites only
Wikipedia's "Stepper motor" article, which is not a primary source and was
not used. There is no standard for STEP/DIR: the driver datasheets are the
primary sources.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K39.1 | One step per rising (low-to-high) STEP edge; the falling edge does nothing | TASK role, judge `timing_problems` (step count) | SK39.1 p. 7; SK39.2 pin table | A4988: "A low-to-high transition on the STEP input sequences the translator"; DRV8825: "Rising edge causes the indexer to move one step." | verified |
| K39.2 | Step frequency at most 250 kHz (so a period of at least 4 us) | TASK rate, judge `P_MIN_US` | SK39.2 7.6 row 1 | "ƒSTEP Step frequency 250 kHz" (MAX column) | verified |
| K39.3 | STEP high at least 1.9 us (DRV8825); A4988 asks 1 us | TASK limits, judge `HIGH_MIN_NS` | SK39.2 7.6 row 2; SK39.1 Fig. 1 | "tWH(STEP) Pulse duration, STEP high 1.9 μs" (MIN column) | verified |
| K39.4 | STEP low at least 1.9 us (DRV8825); A4988 asks 1 us | TASK limits, judge `LOW_MIN_NS` | SK39.2 7.6 row 3; SK39.1 Fig. 1 | "tWL(STEP) Pulse duration, STEP low 1.9 μs" (MIN column) | verified |
| K39.5 | DIR setup before a rising STEP edge at least 650 ns (DRV8825); A4988 200 ns | TASK limits, judge `DIR_LEAD_NS` (the judge asks 1 us) | SK39.2 7.6 row 4; SK39.1 Fig. 1 | "tSU(STEP) Setup time, command before STEP rising 650 ns" | verified |
| K39.6 | DIR hold after a rising STEP edge at least 650 ns (DRV8825); A4988 200 ns | TASK limits (DIR changes only while STEP is low) | SK39.2 7.6 row 5; SK39.1 Fig. 1 | "tH(STEP) Hold time, command after STEP rising 650 ns" | verified |
| K39.7 | The DIR level sets the direction; a DIR change acts at the next rising STEP edge | TASK role | SK39.2 pin table; SK39.1 p. 7 | A4988: "Changes to this input do not take effect until the next STEP rising edge." | verified |
| K39.8 | STEP and DIR have internal pull-downs: an undriven or reset-low input is low (no step) | TASK reset note | SK39.2 8.3.5 | "The logic inputs DIR, STEP, nRESET, and MODEx have internal pulldown resistors" | verified |
| K39.9 | A4988's figures are labelled "minimum" in the rows, under a column headed "Typ." | report (why DRV8825's stricter numbers are used) | SK39.1 Fig. 1 | "STEP minimum, HIGH pulse width tA 1 μs" (column "Typ.") | verified |
| K39.10 | The decoder counts +1 when DIR is high at the sample of a rising STEP edge, else -1; it annotates each interval between two consecutive steps with the speed (samplerate / interval) and the position before the later step; it checks no timing and has no warning annotation | TASK decoding, judge `expected`, `decode_problems` | SK39.4 | "self.pos += (1 if direction else -1)" | verified (pinned code) |
| K39.11 | Decoder options: unit `steps` (default) or `mm`, steps_per_mm 100.0; the judge uses the defaults | TASK decoding | SK39.4; SK39.3 | "Options unit, steps_per_mm" | verified |
| K39.12 | A driver accepts steps only some time after it wakes (DRV8825 tWAKE 1.7 ms max; A4988 1 ms) | report only (Keyer drives no SLEEP pin; not judged) | SK39.2 7.6 row 7; SK39.1 p. 9 | "provide a delay of 1 ms before issuing a Step command" | verified, not used in TASK |

Choices of the judge (not facts): the 1 us DIR lead (K39.5 asks 650 ns; 1 us
keeps a DIR edge out of the sample of a STEP edge at the bench analyser's
1 MS/s), the period tolerance of 0.5 %, the 20 us bound on the first step,
and the host interface.

## Order 40: `em4305` (EM4205/EM4305 reader commands)

Fetched 2026-12-16. The EM Microelectronic site answered its home page but
timed out on every PDF and product page from this machine (curl, HTTP/1.1
and HTTP/2, IPv4); both EM documents were fetched instead as the Internet
Archive's byte copies of EM's own URLs (`id_` form, unmodified bytes).
Text extractions (`pdftotext -layout`) are beside them in `fetch/`.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK40.1 | EM Microelectronic, EM4205/EM4305 datasheet, 4205-4305-DS-01, Version 6.0, 5-Dec-18 | https://www.emmicroelectronic.com/sites/default/files/products/datasheets/4205-4305-DS-01.pdf (via https://web.archive.org/web/20260219004021id_/ ...) | 52243158121 | fetched 2026-12-16 |
| SK40.2 | EM Microelectronic, Application Note 604010, "EM4095 AFE communication with EM4205/EM4305 basic principles", Version 1.0, 18-Dec-14 | https://www.emmicroelectronic.com/sites/default/files/products/datasheets/an604010.pdf (via https://web.archive.org/web/20250317174808id_/ ...) | 66970b25f93 | fetched 2026-12-16 |
| SK40.3 | sigrok `em4305` decoder, `pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/em4305/pd.py (scripts/sigrok_decoders.sh) | 72dfb2bde1d | read 2026-12-16 (pinned copy) |

The sigrok wiki has no page for the decoder (Protocol_decoder:Em4305
returned 404, 2026-12-16), and `pd.py` names no reference.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K40.1 | The reader talks to the tag by stopping its field (100 % modulation, OOK); a bit lasts 32 RF periods. | TASK roles, line code | SK40.1 p. 8 | "with a bit timing of 32 periods of the RF field" | verified |
| K40.2 | A logic 1: the field stays on for 32 RF periods. | TASK timing, `ONE` | SK40.1 p. 9 | "the reader field shall stay ON for 32 RF periods" | verified |
| K40.3 | A logic 0: field on for 18 RF periods, then off for 14. | TASK timing, `ZERO_ON` | SK40.1 p. 9 | "send a logic "0" by keeping the reader field ON for 18 RF periods" | verified |
| K40.4 | The field stop of a 0 may be lengthened up to 23 RF periods. | TASK timing, `ZERO_GAP` | SK40.1 p. 9 | "Increasing the field stops up to 23 RF periods improves communication robustness." | verified |
| K40.5 | A first field stop of 55 RF periods is detected whatever the tag's Q. | TASK timing, `FFS` | SK40.1 p. 9 | "a first field stop of 55 RF clocks will be detected in all cases" | verified |
| K40.6 | The application note gives the first field stop as 32 to 100 RF cycles, and a 0 as 15 cycles off then 17 on. | TASK timing, `FFS` upper bound, `ZERO_ON` lower bound | SK40.2 p. 1 | "mod pin of EM4095 'high' for 32 to 100 RF cycles" | verified |
| K40.7 | Command decoding starts after the first field stop and a logic 0. | TASK frame, first bit | SK40.1 p. 10 | "Upon successful decoding of first field stop followed by a logic "0" bit" | verified |
| K40.8 | A command starts with 3 command bits cc0 cc1 cc2 and an even parity bit: Login 001 1, Write Word 010 1, Read Word 100 1, Protect 110 0, Disable 101 0. | TASK host bytes, `cmd_bits` | SK40.1 p. 10 (Table 11.a, Figure 11) | "The 3 bit command code is terminated by an even parity bit" | verified |
| K40.9 | The address field: A0 to A3, two 0 bits, an even parity bit. | TASK frame, `cmd_bits` | SK40.1 p. 10 (Table 11.b) | "two bits at 0 reserved for future use and an even parity bit" | verified |
| K40.10 | The data field: 4 rows of 8 bits each with an even parity bit, then 8 column parity bits and a 0. | TASK frame, `cmd_bits` | SK40.1 p. 10 (Table 12) | "data is terminated with 8 column parity bits and a 0" | verified |
| K40.11 | Bits of a word are numbered 0 to 31 and sent least significant first; the data go D0 to D7, P0, D8 ... | TASK host bytes (D0 = bit 0 of the first host byte) | SK40.1 p. 5; SK40.2 p. 1 | "The LSB first principle is always respected." | verified |
| K40.12 | Login carries the 32-bit password in the data structure (45 bits with parity). | TASK commands | SK40.1 p. 10 | "a 32 bit password including parity bits is sent as the command argument" | verified |
| K40.13 | Write Word carries the 4-bit address and then the 32 data bits. | TASK commands | SK40.1 p. 10 | "the 4-bit word address is first sent followed by 32 bit data" | verified |
| K40.14 | Protect carries a 32-bit word in the data structure; Disable carries all ones (parity bits all 0). | TASK commands, `messages()` | SK40.1 p. 11 | "In Disable command, an all-1 data field is sent as the command argument" | verified |
| K40.15 | Power-up initialization: 3.3 ms typical from the field turning on to default read; no minimum or maximum is given. The command is sent while the tag is in default read. | TASK lead-in, `LEAD` | SK40.1 p. 3 (Table 4), p. 8 | "the time from turning on transmitter field to start of the default read mode" | verified (typical value only) |
| K40.16 | After a Write Word the tag needs the power check (tPC, 1.48 ms typ) and the EEPROM write (tWEE, 9.34 ms typ), then sends a preamble 00001010 and returns to default read. | TASK time between commands, `BETWEEN` | SK40.1 p. 3 (Table 4), p. 10 | "a preamble pattern (00001010) is sent and the chip returns to Default Read mode" | verified (typical values only) |
| K40.17 | The tag answers at its configured data rate, RF/8 to RF/64; RF/32 on delivery. | TASK time between commands (8 bits at RF/64 = 4.1 ms) | SK40.1 p. 1, p. 8 | "Multi-purpose data rate: 8, 16, 32, 40 and 64 RF clocks" | verified |
| K40.18 | The tag works from 100 to 150 kHz; its timings are given at a 125 kHz square-wave field. | TASK carrier, `FIELD_HZ` | SK40.1 p. 1, p. 3 | "fCOIL1 = 125kHz square wave" | verified |
| K40.19 | A field stop is detected only after the coil has stopped for at least tMONO (20 to 60 us) after the last extracted clock. | report (why gaps are in whole FC, not shorter) | SK40.1 p. 3 | "The field stop detection time is at least TMONO after the last extracted clock" | verified |
| K40.20 | The decoder reads one channel, `data`, edge by edge: a field stop is a time with no edge. Defaults: coilfreq 125000, first field stop > 40 FC, write gap > 12 FC, one bit = 32 FC, a 0's field time between 15 and 27 FC. | TASK decoder, `decoded()` | SK40.3 `options`, `decode()` | "{'id': 'coilfreq', 'desc': 'Coil frequency', 'default': 125000}" | verified (code) |
| K40.21 | The decoder reads a 0 that follows 1 bits only if the field stop itself lasts between 15 and 27 FC (strictly), measured edge to edge. So the datasheet's 14 FC stop loses that 0. | TASK timing (16 FC gap), `test_em4305_selfcheck_model` | SK40.3 `decode()` | "if (self.samplenum - self.last_samplenum) > self.wzmin" | verified (code and run) |
| K40.22 | The decoder leaves write mode when the field has been on for more than 300 FC without a stop, and only then shows a command's fields. So 9 or more 1 bits in a row cannot be decoded, and a command needs more than 300 FC of field after its last stop. | TASK content rule, `decodable()`, `TAIL`, lead-in | SK40.3 `metadata()`, `decode()` | "self.nogap = 300 * self.field_clock" | verified (code and run) |
| K40.23 | The decoder shows fields only for 50-bit (Login, Protect, Disable) and 57-bit (Write Word) commands; a 12-bit Read Word gets bits but no fields. | TASK commands (Read Word not judged) | SK40.3 `put_fields()` | "if self.bit_nr == 57:" | verified (code) |
| K40.24 | The decoder shows each data row as a hex byte whose first bit sent is the most significant, so D0 (bit 0 of the word) shows as bit 7. | TASK host bytes, `expected()` | SK40.3 `get_8_bits()` | "retval <<= 1" | verified (code and run) |
| K40.25 | The command code read by the decoder is cc0 cc1 cc2 as a binary number, cc0 the most significant: 1 Login, 2 Write word, 5 Disable, 6 Protect. | TASK host bytes | SK40.3 `reset()`, `put_fields()` | "self.cmds = ['Invalid', 'Login', 'Write word', 'Invalid', 'Read word', 'Disable', 'Protect', 'Invalid']" | verified (code) |
| K40.26 | When a 0's field stop is longer than 14 RF periods, the next bit starts when the field returns (the tag's clock comes from the field and stops with it), so a 0 lasts 18 + gap FC, not 32. | TASK timing (a 0 is 34 FC) | SK40.1 p. 3 (clock extracted from the coil), p. 9 | none: a reading of K40.4 and Figure 2, not stated | unverified |
| K40.27 | 500 FC (4 ms) of field before the first command is enough for power-up (K40.15 gives 3.3 ms typical, no maximum). | TASK lead-in | SK40.1 p. 3 | none: no maximum is given | unverified |
| K40.28 | 2000 FC (16 ms) of field after a command is enough for the tag to finish and return to default read (K40.16, K40.17: 1.48 + 9.34 ms typ, plus an 8-bit preamble at up to RF/64, 4.1 ms). | TASK time between commands | SK40.1 p. 3, p. 10 | none: typical values only | unverified |

## Order 41: `lfast` (LFAST low-speed mode)

Fetched 2026-12-16 with curl into `fetch/`. Text extracted with pdftotext
(`fetch/AN5134.txt`, `fetch/lfast_ch.txt` = RM0421 lines 98000 to 102400,
chapters 50 and 51).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK41.1 | NXP (Freescale) AN5134 Rev. 0, May 2015, "Introduction to the Zipwire Interface" (the decoder's own first reference) | https://www.nxp.com/docs/en/application-note/AN5134.pdf | 5a6b0fc57a81 | fetched 2026-12-16 |
| SK41.2 | ST RM0421 Rev 5, SPC58xNx reference manual, chapter 51 "LVDS Fast Asynchronous Serial Transmission - Interprocessor Communications" (pages 1763 to 1839) | https://www.st.com/resource/en/reference_manual/rm0421-spc58xnx-32bit-power-architecture-microcontroller-for-automotive-asild-applications-stmicroelectronics.pdf | 1b80d27a6ef5 | fetched 2026-12-16 |
| SK41.3 | sigrok `lfast` decoder at the pinned commit 71f4514 (`pd.py`, `__init__.py`) | ~/.cache/keyer-sigrok/71f4514/lfast/ | pd.py 5e5ac2c0eba7, __init__.py c656857714b3 | local pinned copy, read 2026-12-16 |

Tried and not fetched: the decoder's second reference, Infineon TC27x D-step
user manual v2.2 at hitex.co.uk (`tc27xD_um_v2.2.pdf`, HTTP 404); NXP
MPC5744P, MPC5748G, MPC5777C reference manuals on nxp.com (404 or "account
required"). No Infineon (AURIX HSCT) document was fetched.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K41.1 | The LFAST low data rate is 5 Mbit/s or 6.5 Mbit/s (lfast_sysclk / 4 or / 2). | TASK rate; judge RATE | SK41.2 sec. 51.3.1 | "6.5 Mbps/5 Mbps (lfast_sysclk ÷ 4 or lfast_sysclk ÷ 2) ... low data rate" | verified |
| K41.2 | With a 10 or 20 MHz reference clock the low-speed rate is 5 MHz and the high-speed rate 320 MHz. | TASK rate; report | SK41.1 Table 8 | "20 MHz 5 MHz 320 MHz 16" (table row) | verified |
| K41.3 | The link starts in low speed and changes to 320 Mbit/s once a connection is up; the normal mode is 320 Mbit/s. | TASK rate; report | SK41.1 sec. 2 | "up at a lower speed until a basic connection is established between the devices" | verified |
| K41.4 | Every frame starts with the 16-bit sync 1010_1000_0100_1011 (A84Bh), then an 8-bit header. | TASK frame; judge SYNC | SK41.2 sec. 51.4 | "synchronization sequence = 1010_1000_0100_1011b = A84Bh" | verified |
| K41.5 | Header bits 7:5 give the payload size: 000 = 8, 001 = 32, 010 = 64, 011 = 96 bits (also 128, 256, 288). | TASK frame; judge SIZES | SK41.2 Table 971 | "Header - 3 MSB (b7 - b5): Defines the payload size" | verified |
| K41.6 | Header bits 4:1 are the logical channel type (0000 interface control, 0100 to 1011 data channels A to H); bit 0 is CTS. | TASK frame; judge messages | SK41.2 Fig. 906, sec. 51.4 | "Header - (b0): CTS on the both LFAST master and slave devices." | verified |
| K41.7 | The bit after the frame selects sleep: 1 = sleep mode, 0 = normal mode. | TASK frame (sleep bit 0) | SK41.2 sec. 51.4 | "This bit determines entry into Sleep mode (1 = Sleep mode, 0 = normal mode)" | verified |
| K41.8 | The line is 0 before the start of frame. | TASK idle level | SK41.2 Fig. 907 | "Always 0 before SOF" | verified |
| K41.9 | Bits go most significant first: s15..s0, h7..h0, then payload pN..p0; the first payload bit is UNTXD8[31]. | TASK bit order | SK41.2 Fig. 907, Table 989 | "The first bit to transmitted as part of the payload will be from UNTXD8[31]" | verified |
| K41.10 | Data frames carry 32 to 288-bit payloads; the 8-bit payload is for interface control (ICLC) and unsolicited frames. | TASK host interface; judge messages | SK41.2 sec. 51.5 | "ICLC frame with 8-bit payload size" | verified |
| K41.11 | Both nodes run from one shared, low-jitter reference clock; the bits inside a frame are synchronous to it and the receiver picks its sampling phase from the sync. | TASK tolerance (exact bit grid) | SK41.2 sec. 50.5; SK41.1 sec. 2 | "from the same, stable, low jitter clock sources" | verified |
| K41.12 | LFAST is differential: txdatap/txdatan; the decoder reads TXP only. | TASK pins | SK41.2 sec. 51.3; SK41.3 | "Differential transmit (Tx) interface pair" | verified |
| K41.13 | AN5134 says a frame ends with a single '1' stop bit. This contradicts K41.7 (RM0421 and the decoder: 0 = normal). The sheet follows K41.7. | report (doubts) | SK41.1 sec. 2 | "The frame ends with a single '1' stop bit." | conflict, not used |
| K41.14 | The decoder takes its bit length from the first sync bit (first edge to second edge) and counts every later run of equal bits by rounding its length to that unit. | TASK tolerance | SK41.3 pd.py decode() | "We use the first bit to deduce the bit length" | verified (decoder) |
| K41.15 | In the header the decoder gives up when no edge comes for 9.4 bit lengths; after the payload it waits up to the payload's remaining bits plus 8, so the next frame must not start within 8 bit times of the payload's end. Measured: frames 7 bit times of low after the sleep bit decode; 6 do not (exp, 300 frames at 60 MHz). | TASK gap; judge GAP_BITS, messages | SK41.3 pd.py handle_header, handle_payload | "self.timeout = int(9.4 * self.bit_len)" | verified (decoder, measured) |
| K41.16 | No minimum gap between frames, and no bit-rate tolerance for the low-speed mode, was found in RM0421 chapter 51. | TASK gap (decoder rule, not the standard's) | SK41.2 (searched) | none | unverified (absence) |
| K41.17 | Infineon AURIX calls the same link HSCT; the decoder's tables follow the TC27x manual (tables 20-10 to 20-12), including "20 MBaud S->M". | report | SK41.3 `__init__.py` only; TC27x manual not fetched | "This interface is also provided by Infineon as HSCT." | unverified |

## Order 42: `sae_j1850_vpw` (SAE J1850 VPW)

SAE J1850 itself (and J2178, the header and message definitions) is sold by
SAE and was not fetched: no click-through terms were accepted and no account
was made. The timing and CRC facts below come from a manufacturer's
implementation of the standard (Motorola's BDLC, which states it is "SAE J1850
Class B ... Compatible"), from AUTOSAR's CRC specification, and from the ELM327
data sheet. "verified" means quoted from a copy fetched in this session; it
does not mean checked against the SAE text.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK42.1 | Motorola, S12BDLC Block Guide V01.03 (Byte Data Link Controller), 2001, 94 pp. A university mirror of the manufacturer's PDF; the nxp.com paths tried gave 404. | https://www.cse.chalmers.se/~svenk/mikrodatorsystem/HC12/reference_manuals/S12BDLCV1.pdf | 2075b0853a8852e5 | fetched 2026-12-16 |
| SK42.2 | AUTOSAR, Specification of CRC Routines (SWS CRCLibrary), CP R22-11 | https://www.autosar.org/fileadmin/standards/R22-11/CP/AUTOSAR_SWS_CRCLibrary.pdf | 662a3da5eb6eb3b8 | fetched 2026-12-16 |
| SK42.3 | ELM Electronics, ELM327 data sheet (OBD to RS232 interpreter), 95 pp. | https://www.elmelectronics.com/wp-content/uploads/2017/01/ELM327DS.pdf | b93012d7f7db6d39 | fetched 2026-12-16 |
| SK42.4 | sigrok decoder `sae_j1850_vpw`, pd.py at the pinned commit 71f4514 (read from the local cache, not fetched) | ~/.cache/keyer-sigrok/71f4514/sae_j1850_vpw/pd.py | ea71fce8259d08ca | read 2026-12-16 |
| SK42.5 | sigrok wiki, Protocol decoder:Sae_j1850_vpw (the decoder's page and reference list) | https://sigrok.org/wiki/Protocol_decoder:Sae_j1850_vpw | 24fce7a0bddb3cb3 | fetched 2026-12-16 |
| SK42.6 | IRJET vol. 4 issue 7, "J1850 VPW" paper listed by the wiki (secondary) | https://www.irjet.net/archives/V4/i7/IRJET-V4I791.pdf | af390557e93b3171 | fetched 2026-12-16 |

Not fetched: http://www.fastfieros.com/tech/vpw_communication_protocol.htm
(the wiki's other reference; the server answered 406).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K42.1 | VPW bits: logic 0 is a passive 64 us or an active 128 us; logic 1 is a passive 128 us or an active 64 us. Active and passive alternate. | TASK.md symbols; judge `parse`, `model_edges` | SK42.1 4.1.2 | "A logic one is defined as ... a passive period 128µs in length" | verified (manufacturer; SAE not fetched) |
| K42.2 | SOF: passive to active, active 200 us; the first data bit after it is passive. | TASK.md; judge | SK42.1 4.1.2 | "SOF symbol is defined as passive to active transition followed by an active period 200µs" | verified (manufacturer) |
| K42.3 | EOD is passive 200 us; EOF is passive 280 us after the last active-to-passive transition. | TASK.md; judge (passive after the last frame) | SK42.1 4.1.2 | "EOF symbol is defined as an active to passive transition followed by a passive period 280µs" | verified (manufacturer) |
| K42.4 | IFS: passive 300 us; nodes wait for IFS before an SOF; the BDLC needs the bus idle for an IFS before transmitting after a reset of its state machine. | TASK.md (300 us before each SOF, counted from reset for the first); judge `parse` | SK42.1 4.1.1, 4.1.2, 3.3 (SMRST) | "requires the bus to be idle for a minimum of an Inter-Frame Separator symbol" | verified (manufacturer) |
| K42.5 | Transmitter timing (integer clock, 1 us units): passive/active short 62-64-66, long 126-128-130, SOF 198-200-202, IFS 298-300-302. | TASK.md tolerance +-2 us; judge TOL_US | SK42.1 Table 4-1 | "Start of Frame (SOF) Ttva3 198 200 202 tbdlc" | verified (manufacturer) |
| K42.6 | Receiver windows (integer clock): short 32-95, long 96-163, SOF 164-239, EOD 164-239, EOF 240-299, IFS from 300 us. | TASK.md (why the decoder is looser); report | SK42.1 Table 4-3 | "End of Frame (EOF) Trv4 240 280 299 tbdlc" | verified (manufacturer) |
| K42.7 | A message is at most 12 bytes (excluding SOF, EOD, NB, EOF); bytes go MSB first; at least one data byte. | TASK.md (4 to 11 bytes plus the CRC) | SK42.1 4.1.1 | "maximum length of 101 bit times or 12 bytes (excluding SOF, EOD, NB and EOF)" | verified (manufacturer, citing SAE J1850) |
| K42.8 | CRC-8: divisor x^8+x^4+x^3+x^2+1, register starts all ones, the one's complement is sent MSB first after the data; AUTOSAR: poly 1Dh, init FFh, XOR FFh, not reflected, check 4Bh; 00 FF 55 11 gives B8h. | TASK.md; judge `crc8` | SK42.1 4.1.1; SK42.2 SWS_Crc_00030, Example 8.1 | "CRC generation uses the divisor polynomial X8+X4+X3+X2+1" | verified (two independent fetched sources agree) |
| K42.9 | The VPW rate is 10.4 kbit/s (1x); a 4x mode at 41.6 kbit/s exists. | TASK.md rate | SK42.1 1.2; SK42.3 protocol list | "10.4 Kbps Variable Pulse Width (VPW) Bit Format" | verified |
| K42.10 | Logic-level polarity: the VPW data signal is active high and low at rest (bus recessive/passive). | TASK.md (uo5 high = active) | SK42.3 pin 11; SK42.6 (secondary: "High bus voltage is dominant") | "active high input for the J1850 VPW data signal ... at a low logic level" | verified (ELM327 logic pin; bus voltages not used) |
| K42.11 | The decoder: high is active; 1x SOF 164-244 us, 4x SOF 41-60 us; short 24-96, long 97-169 us; a frame ends after 240 us without an edge; the first edge is only a starting point; bytes after the fourth are data, the last is shown as `csum` and not verified; a frame with fewer than 5 bytes gets a "Short data phase" warning; mode byte (fourth byte) 0x01 raises a Python exception. | TASK.md decoder notes; judge `messages()` | SK42.4 lines 25-35, 165-200, 225-296; runs of this session | "# TODO Verify checksum's correctness?" | decoder behaviour, confirmed by runs on the judge's model (2026-12-16) |
| K42.12 | Three frames captured on a vehicle and shown on the wiki end in the bytes the K42.8 CRC gives (88 15 10 01 -> c8; 88 1b 10 10 00 00 -> 46; 8a ea 10 20 8a 00 -> 10). | report (cross-check of the CRC) | SK42.5 | "sae_j1850_vpw-1: csum: c8" | verified (computed in this session) |
| K42.13 | Header bytes (priority/type, target, source) and their meaning. | not used: the judge sends random bytes | SAE J1850/J2178 (not fetched); SK42.1 4.1.1 names them only | "message priority/type, message I.D. byte" | unverified (not needed) |

## Order 43: `sdq` (TI SDQ single wire)

All sources fetched 2026-12-16 into `fetch/` (PDFs converted with `pdftotext -layout`).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SK43.1 | TI bq26100 datasheet, SLUS696C (rev. Feb 2019); the decoder's own reference | https://www.ti.com/lit/ds/symlink/bq26100.pdf | 5a0dd7c6c27e133d | fetched 2026-12-16 |
| SK43.2 | TI BQ2022A datasheet, SLUS724F (rev. Jan 2022) | https://www.ti.com/lit/ds/symlink/bq2022a.pdf | 10b5db337979b6dc | fetched 2026-12-16 |
| SK43.3 | TI bq2023 datasheet, SLUS480B (May 2001) | https://www.ti.com/lit/ds/symlink/bq2023.pdf | 29bfbc1668e0961d | fetched 2026-12-16 |
| SK43.4 | sigrok `sdq` decoder, `decoders/sdq/pd.py` at libsigrokdecode 71f4514 (GitHub mirror; identical to the pinned cache) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/sdq/pd.py | 989b34ad38396818 | fetched 2026-12-16 |
| SK43.5 | sigrok `sdq` decoder, `decoders/sdq/__init__.py` at 71f4514 | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/sdq/__init__.py | a2782dae11fd59a8 | fetched 2026-12-16 |
| SK43.6 | sigrok `common/srdhelper/mod.py` at 71f4514 (`bitpack`) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/common/srdhelper/mod.py | 602b27901820a27a | fetched 2026-12-16 |

(sigrok.org's own gitweb refused the fetch: "disabled because of misbehaving AI crawlers"; the GitHub mirror at the same commit was used, and `pd.py` is byte-identical to `~/.cache/keyer-sigrok/71f4514/sdq/pd.py`.)

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| K43.1 | The host starts every bit (write or read) by pulling the line low. | TASK wire; judge `Slave._slot` | SK43.2 7.5.10 | "the host initiates each bit by driving the DATA bus low for the start period" | verified |
| K43.2 | The line is open drain with a pull-up (5 kOhm in the bq2023's test conditions). | TASK wire (OD on uio4) | SK43.1 7.3.3; SK43.3 note 8 | "takes advantage of the pullup on the SDQ line"; "5-kΩ pullup on SDQ pin" | verified |
| K43.3 | Reset low time tRSTL at least 480 us. | TASK; judge `RESET` | SK43.1 6.6 | "tRSTL Reset time – low 480 μs" | verified |
| K43.4 | Reset low plus rise time under 960 us. | TASK; judge `RESET` (max, exclusive) | SK43.3 timing table | "t(RSTL) + t(R) < 960 µs" | verified |
| K43.5 | Reset high time tRSTH at least 480 us (bq26100; bq2023 300 us). | TASK; judge `RSTH` | SK43.1 6.6; SK43.3 | "tRSTH Reset time – high 480" | verified |
| K43.6 | Host write 1: low 1 to 13 us (bq26100; bq2022A and bq2023 allow 15). | TASK; judge `LOW1` | SK43.1 6.6 | "tLOW1 Host sends 1 1 13 μs" | verified |
| K43.7 | Host write 0: low 60 to 120 us; the bq2022A may reset on a low over 120 us. | TASK; judge `LOW0` (110 for the decoder) | SK43.1 6.6; SK43.2 7.5.11 | "tLOW0 Host sends 0 60 120 μs"; "driven low for more than 120 μs, the BQ2022A may be reset" | verified |
| K43.8 | Host read strobe tLOWR 1 to 13 us. | TASK; judge `LOW1` on read 1s | SK43.1 6.6; SK43.2 tRSTRB | "tLOWR Host read bit start 1 13 μs" | verified |
| K43.9 | Bit window tSLOT 60 to 120 us (bq2022A "bit cycle time" tc 60 to 120 us). | TASK slot period; judge `PERIOD` | SK43.1 6.6; SK43.2 6.6 | "tSLOT Host bit window 60 120 μs" | verified |
| K43.10 | Recovery time at least 1 us; 5 us for the bq2022A's memory commands. | TASK; judge `REC` = 5 | SK43.1 6.6; SK43.2 6.6 | "trec Recovery time 1 ... For memory command only 5" | verified |
| K43.11 | Presence: slave waits 15 to 60 us after the reset's release, then low 60 to 240 us. | TASK presence window 60..75 us; judge `PRESENCE`, window models | SK43.1 6.6; SK43.2 tPPD, tPP | "tPDH Presence detect – high 15 60"; "tPDL Presence detect – low 60 240" | verified |
| K43.12 | bq26100 read: data valid exactly 15 us after the host's fall, released 0 to 45 us later. | TASK sample window; judge `READ0` (58 us), `early_release` model | SK43.1 6.6 | "tRDV bq26100 data valid exactly 15 μs"; "tRELEASE ... 0 15 45 μs" | verified |
| K43.13 | bq2022A write: data set up by 15 us, held at least 60 us (slave samples in between). | judge `WRITE_SAMPLE` = 30 us | SK43.2 6.6 | "tWDSU Write data setup tWSTRB 15"; "tWDH Write data hold 60" | verified |
| K43.14 | bq2022A read: output data by 13 us after the fall, held at least 17 us. | TASK sample window 13..15 us; judge `late_drive` model | SK43.2 6.6 | "tODD Output data delay tRSTRB 13"; "tODHO Output data hold 17 60" | verified |
| K43.15 | Bytes go least significant bit first. | TASK; judge model and expected bytes | SK43.1 7.5 (Figure 8 and table notes) | "with least significant bit first" | verified |
| K43.16 | bq2023 read 0 release time at most 30 us. | report.md (decoder limit) | SK43.3 timing table | "t(REL) Read data release time ... 30 µs" | verified |
| K43.17 | bq26100 bus is described as 5 kbit/s. | report.md (rate) | SK43.1 Description | "The 5-kbits/s SDQ bus interface reduces communications overhead" | verified |
| K43.18 | bq2022A power-up best practice: a "hard" reset over 5 ms before the 480 us reset. | report.md (not used: the bq2023 limits reset to 960 us) | SK43.2 9 | "pulling down the SDQ line for >5 ms and then releasing the SDQ bus" | verified |
| K43.19 | The decoder's one option is `bitrate`, default 98425; bit width = samplerate / bitrate. | TASK (`bitrate=10000`); judge `STACK` | SK43.4 | "{'id': 'bitrate', 'desc': 'Bit rate', 'default': 98425}" | verified |
| K43.20 | The decoder reads each low pulse: over 1.2 bit widths a Break, over half a bit a 0, else a 1. | TASK; judge limits (110 us, presence 180 us) | SK43.4 `decode` | "break_threshold = self.bit_width * 1.2"; "elif delta > self.half_bit_width:" | verified (and measured: 49 us = 1, 51 us = 0, 119 us = 0, 121 us = Break) |
| K43.21 | The decoder packs 8 bits LSB first; a Break clears a partial byte. | TASK; judge expected tokens | SK43.4 `handle_bit`, `handle_break`; SK43.6 `bitpack` | "return sum([b << i for i, b in enumerate(bits)])" | verified |
| K43.22 | The decoder waits for the line high, then measures falling-to-rising only; it has no error or warning annotation. | TASK (stray lows); judge (bit count instead of warnings) | SK43.4 | "Wait until the line is high before inspecting input data." | verified |
| K43.23 | The decoder cites the bq26100 datasheet as its reference. | facts (SK43.1 is the decoder's reference) | SK43.5 | "See https://www.ti.com/lit/ds/symlink/bq26100.pdf for details." | verified |

No fact used is unverified.

## Order 44: `microwire` (Microwire, 93LC46A EEPROM)

Rows for `docs/FACTS_PROTOCOLS.md`. Every source was fetched with curl on
2026-12-16 into `fetch/` (the decoder is the pinned copy). Quotes are from
the fetched copy, at most 15 words; the PDF quotes are from `pdftotext -layout`.

### Sources

| Id | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SK44.1 | Microchip DS21749H, "93AA46A/B/C, 93LC46A/B/C, 93C46A/B/C 1K Microwire Compatible Serial EEPROM" (2010) | https://ww1.microchip.com/downloads/en/DeviceDoc/21749H.pdf | 8d358ab574f3ba93 | fetched 2026-12-16 |
| SK44.2 | National Semiconductor AN-452, "MICROWIRE Serial Interface" (A. Aleaf, January 1992; TI literature SNOA743) | https://www.ti.com/lit/an/snoa743/snoa743.pdf | 042b765879e4cb7e | fetched 2026-12-16 |
| SK44.3 | sigrok `microwire` decoder at the pinned commit 71f4514 (`pd.py`; `__init__.py` 0c8aa02b8bad8186) | ~/.cache/keyer-sigrok/71f4514/microwire/ (scripts/sigrok_decoders.sh) | 67c27eb62dce27b2 (pd.py) | pinned copy, read 2026-12-16 |

Not a source: the sigrok wiki page "Protocol decoder:Microwire" was fetched
and is empty ("There is currently no text in this page"), so it was deleted.
onsemi's CAT93C46 URL returned an HTML page, not the PDF; not used.

### Facts

| Id | Fact | Used at | Source | Quote | Status |
|---|---|---|---|---|---|
| K44.1 | The 93XX46A parts are organised 128 x 8 (7 address bits, 8-bit words, no ORG pin) | TASK (device), judge `Eeprom` | SK44.1 p.1 | "128 x 8-bit Organization 'A' Devices (no ORG)" | verified |
| K44.2 | The device sees a start bit when CS and DI are both high at a rising CLK edge, the first time | TASK (packets), judge `Eeprom._clock` | SK44.1 2.1 | "The Start bit is detected by the device if CS and DI are both high" | verified |
| K44.3 | x8 instructions: READ 1 10 A6..A0; WRITE 1 01 A6..A0 D7..D0; EWEN 1 00 11XXXXX; EWDS 1 00 00XXXXX (10 or 18 clocks) | TASK (packets), judge `expected`, `Eeprom` | SK44.1 Table 1-4 | "READ 1 10 A6 A5 A4 A3 A2 A1 A0 — D7 - D0 18" | verified |
| K44.4 | READ: a dummy 0 precedes the 8 data bits; with CS held high the next words follow (sequential read) | TASK (READ), judge `expected`, `Eeprom` | SK44.1 2.7 | "A dummy zero bit precedes the 8-bit"; "Sequential read is possible when CS is held high." | verified |
| K44.5 | Opcode, address and data bits are clocked in on the rising CLK edge; DO bits change on the rising edge, valid TPD later | TASK (bit timing), judge `Eeprom` | SK44.1 3.2, 3.4 | "Opcodes, address and data bits are clocked in on the positive edge of CLK." | verified |
| K44.6 | At 2.5 V to 5.5 V: FCLK at most 2 MHz, TCKH at least 250 ns, TCKL at least 200 ns, TDIS and TDIH at least 100 ns; TCSS at least 100 ns (2.5 V to 4.5 V); TCSL at least 250 ns; TPD at most 250 ns (2.5 V to 4.5 V) | TASK (rate, limits), judge `T_PD_NS`, timing check | SK44.1 Table 1-2 | "A2 TCKH Clock high time 200 — ns ... 250 ns 2.5V VCC 5.5V" | verified |
| K44.7 | Status valid time TSV (from CS rising) at most 300 ns at 2.5 V to 4.5 V | TASK (status check), judge `T_SV_NS` | SK44.1 Table 1-2, Figure 1-1 note | "TSV is relative to CS." | verified |
| K44.8 | Data output disable time TCZ at most 200 ns at 1.8 V to 4.5 V; DO goes high-Z on the falling edge of CS | judge `T_CZ_NS` | SK44.1 Table 1-2, 2.0 | "DO will enter the High-Z state on the falling edge of CS." | verified |
| K44.9 | The write cycle TWC lasts at most 6 ms (AA and LC parts) | TASK (status check), judge `BUSY_NS` | SK44.1 Table 1-2 A12 | "TWC Program cycle time — 6 ms Erase/Write mode (AA and LC" | verified |
| K44.10 | The part powers up write-disabled (EWDS); EWEN must come before a WRITE; EWDS should follow programming | TASK (sequence), judge `Eeprom.ewen` | SK44.1 2.6, 2.3 | "The 93XX46A/B/C powers up in the Erase/Write Disable (EWDS) state." | verified |
| K44.11 | On 93AA/93LC parts the falling edge of CS after the last data bit starts the write cycle; then CS high after at least TCSL shows DO low = busy, high = ready | TASK (status check), judge `Eeprom` | SK44.1 2.8 | "DO at logical '0' indicates that programming is still in progress." | verified |
| K44.12 | CLK may stop anywhere, at either level; there is no minimum clock rate | TASK (rate) | SK44.1 3.2 | "CLK can be stopped anywhere in the transmission sequence (at high or low level)" | verified |
| K44.13 | When CS goes high, CLK or DI must be low | TASK (packets) | SK44.1 2.1 note | "either the CLK or DI signal levels must be at a logic low" | verified |
| K44.14 | The Microwire controller shifts its output out on SK falling edges (stable at rising edges) and reads its input on rising edges | TASK (bit timing) | SK44.2 p.2 | "SO will be shifted out upon the falling edges of SK" | verified |
| K44.15 | Microwire frames are a start bit 1, then instruction/address, then data; leading zeroes before the start bit are ignored by the devices | TASK (start bit on the first clock) | SK44.2 p.4 | "where leading 1 is the start bit and leading zeroes are ignored." | verified |
| K44.16 | Microwire parts run as slow as 0 Hz: the NM93C06A EEPROM's SK range is 0 to 250 kHz | TASK (rate 250 kHz) | SK44.2 p.5-6 | "the SK clock frequency should be in the 0 kHz – 250 kHz range." | verified |
| K44.17 | sigrok `microwire`: channels CS, SK, SI, SO, all required, no options; CS active high, SK idle low; a packet is one CS-high span | TASK (decoder), judge `STACK` | SK44.3 | "CS: chip select, active high" | verified (pinned copy) |
| K44.18 | sigrok reads a CS-high span as a status check (Busy/Ready on SO, no bits) when it has no SK rising edge or SI is 0 at the first one; so leading zeroes before the start bit are not decoded as bits | TASK (start bit on the first clock) | SK44.3 `decode` | "Either there is no clock or no start bit (on first rising edge)." | verified (pinned copy) |
| K44.19 | sigrok samples SI at SK rising edges and SO at SK falling edges; a bit lasts from one rising edge to the next, the last one to CS falling | TASK (bit timing), judge `decoded` | SK44.3 `decode` | "Because the slave changes SO on clock rising edge we sample on the falling edge." | verified (pinned copy) |
| K44.20 | sigrok warns "Clock should be low on start" when SK is high as CS rises, and "Start bit not high" | TASK (packets), judge `decoded` | SK44.3 `decode` | "'Clock should be low on start'" | verified (pinned copy) |
| K44.21 | sigrok drops the last bit of a packet when CS falls in the same sample as SK falls (measured on the judge's waveform at 60 MHz, 1 ns VCD); one cycle later decodes | TASK (CS fall at least 2 us after SK fall) | SK44.3, measured 2026-12-16 | (measurement, no quote) | measured |
| K44.22 | sigrok reads SI at the sample where SK rises, so DI changing in the same cycle as SK rises decodes as the new bit, which a real part (TDIS 100 ns) would not take | TASK (DI setup), judge timing check | SK44.3, measured 2026-12-16 | (measurement, no quote) | measured |

No fact is unverified. The judge's choice of the 2.5 V to 4.5 V rows (a
3.3 V bus) is a modelling choice, not a fact: at 4.5 V to 5.5 V the limits
are looser for the master (TPD 200 ns, TSV 200 ns, TCSS 50 ns).

## Order 45: `am230x` (AM2302/AM2320/DHT22 sensor)

### Sources

| Id | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SK45.1 | Aosong, "Digital relative humidity & temperature sensor AM2302/DHT22" (5 pages; the AM2302 datasheet the sigrok wiki links, served by Adafruit) | https://cdn-shop.adafruit.com/datasheets/Digital+humidity+and+temperature+sensor+AM2302.pdf | e2827d9b41ae5e3d | fetched 2026-12-16 |
| SK45.2 | Aosong, "Digital-output relative humidity & temperature sensor/module DHT22 (DHT22 also named as AM2302)" (10 pages, SparkFun copy) | https://www.sparkfun.com/datasheets/Sensors/Temperature/DHT22.pdf | c91441a385cdf58f | fetched 2026-12-16 |
| SK45.3 | Aosong, "AM2320 Digital Temperature and Humidity Sensor" product manual, English translation, section 8.3 (single bus) and Table 10 (Adafruit copy) | https://cdn-shop.adafruit.com/product-files/3721/AM2320.pdf | a8c353cc940728b9 | fetched 2026-12-16 |
| SK45.4 | sigrok wiki, "Protocol decoder:Am230x" (oldid 10834) | https://sigrok.org/wiki/Protocol_decoder:Am230x | 40204031694fcbcf | fetched 2026-12-16 |
| SK45.5 | sigrok decoder `am230x` at the pinned commit 71f4514: `pd.py` and `__init__.py` (local copy from scripts/sigrok_decoders.sh) | ~/.cache/keyer-sigrok/71f4514/am230x/ | pd.py a33268464d84d6e1, __init__.py 5844ecb4e0ec29dd | read 2026-12-16 |

Not fetched: the AM2301 datasheet the wiki links (meteobox.tk no longer
resolves), a DHT11 datasheet (Mouser timed out twice; Akizuki's link is a
404). Neither is used: the judge reads the AM230x/RHT encoding only.

### Facts

| Id | Fact | Used at | Source | Quote (at most 15 words) | Status |
|---|---|---|---|---|---|
| K45.1 | The bus is one data line, high when idle through a pull-up; host and sensor connect open drain (or tri-state) and release it when not sending. | TASK.md Role, Pins; judge Host model, open-drain check | SK45.3 8.3.2; SK45.1 | "through an open-drain or tree-state port is connected to the data line" | verified |
| K45.2 | The host's start signal is a low of at least 800 us (Tbe min 0.8, typ 1, max 20 ms); DHT22 sheet: at least 1 ms. | TASK.md host pattern, MODE 1; judge readings (0.8 to 20 ms), LIM Tbe_self | SK45.3 Table 10; SK45.2 step 1 | "T be Host starting signal low time 0.8 1 20 ms" | verified |
| K45.3 | After the host releases the line the sensor answers 20 to 40 us later (Table 10 Tgo: 20, 30, 200 us). | TASK.md Tgo; judge LIM Tgo | SK45.1 step 1; SK45.2; SK45.3 Table 10 | "MCU will pulls up and wait 20-40us for AM2302's response" | verified |
| K45.4 | Response: the sensor pulls the line low 80 us, then releases it 80 us (Trel, Treh 75 to 85 us). | TASK.md; judge LIM Trel, Treh | SK45.3 Table 10; SK45.1 | "T rel Response time low 75 80 85" | verified |
| K45.5 | Each bit: low 50 us (Tlow 48 to 55), then high 26 to 28 us for a 0 (Th0 22 to 30) or 70 us for a 1 (Th1 68 to 75). | TASK.md; judge LIM Tlow, Th0, Th1 | SK45.3 Table 10 and 8.3.4; SK45.2 step 3 | "T h0 Signal \"0\" High Time 22 26 30" | verified |
| K45.6 | 40 bits, most significant bit first: humidity high, humidity low, temperature high, temperature low, checksum. | TASK.md; judge bits_of | SK45.3 Table 9; SK45.1 | "16 bits RH data+16 bits Temperature data+8 bits check-sum" | verified |
| K45.7 | The checksum is the low 8 bits of the sum of the four data bytes. | TASK.md; judge checksum; decoder's "Checksum: OK" | SK45.1; SK45.3 | "Check-sum=the last 8 bits of Sum" | verified |
| K45.8 | AM230x encoding: humidity = 16-bit value / 10 %RH; temperature bit 15 is the sign, bits 14 to 0 / 10 deg C. Examples: 0x028C 0x015F 0xEE is 65.2 %RH 35.1 C; 0x8065 is -10.1 C. | TASK.md; judge readings, expected | SK45.1; SK45.3 | "When highest bit of temperature is 1, it means the temperature is below 0" | verified |
| K45.9 | After the 40th bit the sensor holds the line low 50 us (Ten 45 to 55) and then releases it; the pull-up returns it high. | TASK.md; judge LIM Ten | SK45.3 Table 10 and 8.3.4 | "T en Sensor releases the bus time 45 50 55" | verified |
| K45.10 | One start signal gives one answer; without a start signal the sensor does not answer. | TASK.md Role | SK45.1; SK45.2 | "One start signal for one response data from AM2302" | verified |
| K45.11 | A real sensor needs at least 2 s between readings (collecting period); a whole exchange takes about 5 ms. | report.md (not imposed: Keyer emulates, it does not measure) | SK45.3 8.3.1; SK45.2 | "The minimum interval of the read sensor 2S" | verified |
| K45.12 | sigrok's `am230x` accepts start low 750 to 25000 us, start high 10 to 10000 us, response low and high 50 to 90 us, bit low 45 to 90 us, bit 0 high 20 to 35 us, bit 1 high 65 to 80 us; any other time resets it silently. | TASK.md "what the judge does"; judge selfcheck_limits | SK45.5 pd.py `timing` | "'BIT 0 HIGH'    : {'min': 20, 'max': 35}," | verified |
| K45.13 | The decoder's option `device` is `am230x/rht` or `dht11` (dht11 reads only the integer bytes); it shows Start, Response, Bit, Byte, Humidity, Temperature, Checksum OK or not OK, End. | judge STACK, decoded | SK45.5 pd.py | "'values': ('am230x/rht', 'dht11')" | verified |
| K45.14 | The decoder recommends a sample rate of at least 200 kHz (the bench records at 1 MS/s). | report.md bench | SK45.5 __init__.py | "A sample rate of at least 200kHz is recommended" | verified |
| K45.15 | Several names share this bus: AM2301, AM2302 (= DHT22), AM2303, AM2320 single-bus mode, DHT11, RHT03. | report.md | SK45.4; SK45.2 | "These parts are often renamed or rebadged." | verified |

Rules that are the sheet's own (no source; within the sources' limits):
MODE 1 (Keyer makes the start itself): start low 0.9 to 1.1 ms (inside
K45.2's 0.8 to 20 ms, around its typical 1 ms) after 1.0 to 1.5 ms of
released line; the checksum byte in the outbox after each answer; the
judge's host waits 0.5 to 2 ms between readings instead of K45.11's 2 s.

## Brief item 4: `usb_hid_keyboard` (USB low-speed HID boot keyboard)

Copies are in `fetch/` (fetched 2026-12-16 with curl). The USB 2.0
specification was **not** downloaded: its page on usb.org loads a script
(`omnia_file_agreement_popup/js/script.js`) that puts up "LEGAL TERMS AND
DISCLAIMER" with "I agree to the above-stated legal terms and disclaimer on
behalf of myself ..." in front of the download, a click-through. Following
the brief, the USB facts below come from the repository's checked rows
(`docs/FACTS.md` U1 to U24, source S1 there) and are marked so; USB rules
that no repository row covers are `unverified` (from memory of USB 2.0
chapters 8 and 9) and TASK.md says so where it uses them. The HID pages on
usb.org load no such script and were fetched.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKH.1 | USB 2.0 specification, document-library page only (the zip is behind the click-through above) | https://www.usb.org/document-library/usb-20-specification | page `01ecda43b3041e3a` | fetched 2026-12-16 (page); zip not fetched |
| SKH.2 | Device Class Definition for HID 1.11 (`hid1_11.pdf`), and its page | https://www.usb.org/sites/default/files/hid1_11.pdf, page https://www.usb.org/document-library/device-class-definition-hid-111 | pdf `206272dacaf01ff3`, page `f1fd9a5781af1e2c` | fetched 2026-12-16 |
| SKH.3 | HID Usage Tables 1.7 (`hut1_7.pdf`; the 1.6 page URL now redirects to 1.7) | https://usb.org/sites/default/files/hut1_7.pdf, page https://www.usb.org/document-library/hid-usage-tables-17 | pdf `65e85bd8cb146a7e`, page `f76bd6bb08f8c60b` | fetched 2026-12-16 |
| SKH.4 | pid.codes, 1209/0001 Test PID | https://pid.codes/1209/0001/ | `39860d0493a9aa47` | fetched 2026-12-16 |
| SKH.5 | sigrok decoders at the pinned commit 71f4514 (`usb_signalling`, `usb_packet`, `usb_request`), read in full | local `~/.cache/keyer-sigrok/71f4514/` (fetched by `scripts/sigrok_decoders.sh`) | `usb_signalling/pd.py` `cbc8f741c57644eb`, `__init__.py` `12050b5a7ff07490`, `usb_packet/pd.py` `308303361b7f4d69`, `usb_request/pd.py` `d0c5866266d05d85` | local copy, read 2026-12-16 |
| SKH.6 | The repository's `docs/FACTS.md`, rows U1 to U24 and M50 (their source S1 is the USB 2.0 zip `usb_20_20250603.zip`, sha256 `5fe9c53c…b3692`) | repository | - | rows read 2026-12-16; S1 not refetched (click-through) |

### Facts

Status: `verified` = quoted from a copy fetched here; `repo` = taken from
the repository's verified row named (S1, not refetched here because of the
click-through); `unverified` = no fetched primary source.

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KH.1 | Low-speed bit rate 1.5 Mbit/s, a low-speed function's tolerance 1.5 % | TASK.md pins; judge `BIT_RATE`, host model `RATE_TOL` | SKH.6 U1 (S1 7.1.11, Table 7-10) | "(TLDRATE) is 1.50 Mb/s ±1.5% (15,000 ppm)" | repo |
| KH.2 | SYNC is KJKJKJKK; NRZI (0 = change of level); a 0 stuffed after six 1s, also before EOP; LSB first | TASK.md bus; `decode_runs`, `uh.encode` | SKH.6 U2, U4, U5 (S1 7.1.8 to 7.1.10) | "A zero is inserted after every six consecutive ones" | repo |
| KH.3 | EOP is SE0 for two bit times then J for one; a low-speed sender's SE0 is 1.25 to 1.50 us | TASK.md bus and timing; host model `EOP_MIN/MAX` | SKH.6 U6, U7 (S1 7.1.7.4.1, 7.1.13.2.1) | "SE0 for EOP width must be between 1.25 µs and 1.50 µs" | repo |
| KH.4 | A device answers at least 2 bit times after the host's EOP (SE0-to-J to J-to-K) and within 6.5 (detachable cable) or 7.5 (captive cable; low speed has one) | TASK.md timing; host model `RESP_MIN`, `RESP_MAX` = 6.5 | SKH.6 U8, U9 (S1 7.1.18.1, 7.1.6.1) | "(TRSPIPD2) must be less than 7.5 bit times" | repo; the judge keeps 6.5 as margin |
| KH.5 | The host waits at least 18 bit times for an answer; leaves at least 2 bit times between its packets; answers a device within 7.5 | TASK.md host pattern; host model `TIMEOUT`, `gap_bits` | SKH.6 U10, U11, U12 (S1 7.1.18.1, 7.1.19.1) | "host will wait at least 18 bit times" | repo |
| KH.6 | A device may treat SE0 longer than 2.5 us as a reset; a host drives reset for at least 10 ms | TASK.md host pattern (the judge's reset is 100 us); `DevModel` | SKH.6 U13 (S1 7.1.7.5) | "for more than 2.5 µs (TDETRST) may treat that signal as a reset" | repo |
| KH.7 | Low speed: the 1.5 kohm pull-up is on D-; idle J is D- high, D+ low (K the reverse, SE0 both low); a keep-alive is a bare low-speed EOP, at least one per 1 ms frame; sigrok's usb_signalling maps low speed the same way | TASK.md pins; `PULLUPS`, host model levels, `STACK` | SKH.6 U14, M50 (S1 7.1, 7.1.7.6); SKH.5 `usb_signalling/__init__.py` | "Low-speed: The state where DP=1,DM=0 is K, the state DP=0,DM=1 is J." | repo (USB); verified (sigrok) |
| KH.8 | CRC-5 (x^5+x^2+1) on token fields, CRC-16 (x^16+x^15+x^2+1) on data, both seeded with ones and sent inverted | TASK.md bus; `uh.crc5`, `uh.crc16` | SKH.6 U15, U16 (S1 8.3.5) | "seeded with an all-ones pattern" | repo |
| KH.9 | PIDs: low nibble the type, high nibble its complement; DATA0 C3, DATA1 4B, ACK D2, NAK 5A, STALL 1E, SETUP 2D, IN 69, OUT E1 (as bytes on the wire, LSB first) | TASK.md bus | SKH.6 U19 (S1 8.3.1, Table 8-1) | "performing a one's complement of the packet type field" | repo |
| KH.10 | Low speed: control endpoints carry at most 8 bytes; interrupt endpoints 0 to 8 bytes, interval 10 to 255 ms | TASK.md descriptors (EP0 8, EP1 8 bytes 10 ms) | SKH.6 U20 (S1 5.5.3, 5.7.3, 5.7.4) | "for low-speed devices, it is 8 bytes" | repo |
| KH.11 | SET_ADDRESS takes effect after its status stage | TASK.md step 2; `DevModel._in` | SKH.6 U23 (S1 9.4.6) | "does not change its device address until after the Status stage" | repo |
| KH.12 | A low-speed function's source jitter: 95 ns to the next transition (TUDJ1) | TASK.md timing; `JITTER_NS` | SKH.6 U24 (S1 Table 7-10) | Table 7-10 row `TUDJ1` (-95 to 95 ns) | repo |
| KH.13 | VID 0x1209, PID 0x0001 is reserved for private testing and must not be used on anything distributed | TASK.md descriptors; `DEVICE` | SKH.4 | "This PID is reserved for use in private testing." | verified |
| KH.14 | HID class requests: GET_REPORT 0x01, GET_IDLE 0x02, GET_PROTOCOL 0x03, SET_REPORT 0x09, SET_IDLE 0x0A, SET_PROTOCOL 0x0B; GET_REPORT is mandatory; the protocol requests are for boot devices | TASK.md steps 6 to 10; `SET_IDLE` ... `GET_REPORT_IN` | SKH.2 7.2 | "This request is mandatory and must be supported by all devices." | verified |
| KH.15 | Get_ requests have bmRequestType 10100001, Set_ requests 00100001; GET/SET_REPORT's wValue is report type (1 input, 2 output) high, report ID low; wIndex is the interface | TASK.md steps 9, 10 | SKH.2 7.2.1, 7.2.2 | "The wValue field specifies the Report Type in the high byte" | verified |
| KH.16 | SET_IDLE with duration 0 (upper byte of wValue): the endpoint NAKs polls while the report is unchanged and reports only on a change | TASK.md step 6, endpoint 1 | SKH.2 7.2.4 | "NAK any polls on an interrupt in endpoint while its current report remains unchanged" | verified |
| KH.17 | GET_PROTOCOL returns 1 byte, 0 = boot, 1 = report; devices start in report protocol; SET_PROTOCOL's wValue selects (0 = boot) | TASK.md step 8 | SKH.2 7.2.5, 7.2.6 | "When initialized, all devices default to report protocol." | verified |
| KH.18 | Boot keyboard input report: 8 bytes, modifier byte, reserved byte, six keycodes; output report 1 byte, bits 0 to 4 NUM, CAPS, SCROLL LOCK, COMPOSE, KANA | TASK.md host interface; `report_of` | SKH.2 Appendix B.1 | "The following table represents the keyboard input report (8 bytes)." | verified |
| KH.19 | Interface class 3 (HID), subclass 1 (boot interface), protocol 1 (keyboard) | TASK.md configuration | SKH.2 4.2, 4.3, E.3 | "1 Boot Interface Subclass" (subclass codes table) | verified |
| KH.20 | HID descriptor: 9 bytes, type 0x21, bcdHID, country code, number of class descriptors, type 0x22 (report) and its length | TASK.md configuration | SKH.2 6.2.1, 7.1 (class descriptor types), E.4 | "0x21 HID" / "0x22 Report" (class descriptor types table) | verified |
| KH.21 | The keyboard report descriptor of E.6, 63 (0x3F) bytes, with the boot report's layout and the 5 LED outputs | TASK.md report descriptor; `REPORT_DESC` | SKH.2 E.6, E.4 (`wDescriptorLength` 0x3F) | "E.6 Report Descriptor (Keyboard)" (bytes as listed there) | verified (bytes copied from the PDF, length counted) |
| KH.22 | GET_DESCRIPTOR(configuration) returns configuration, interface, HID and endpoint descriptors in that order, not the report descriptor | TASK.md configuration | SKH.2 F.3 | "It shall not return the HID Report descriptor." | verified |
| KH.23 | Layouts: device descriptor 18 bytes (type 0x01, bMaxPacketSize0 at offset 7, VID, PID, ...), configuration 9 (type 0x02, wTotalLength includes the HID descriptor), interface 9 (type 0x04), endpoint 7 (type 0x05, 0x81 = EP1 IN, attributes 3 = interrupt, interval in ms) | TASK.md descriptors | SKH.2 E.1, E.2, E.3, E.5 | "Maximum packet size for endpoint zero (only 8, 16, 32, or 64 are valid)." | verified |
| KH.24 | GET_DESCRIPTOR is request 0x06; for a HID class descriptor bmRequestType is 10000001 and wIndex the interface | TASK.md step 7 | SKH.2 7.1.1 | "GET_DESCRIPTOR (0x06)" | verified |
| KH.25 | A boot keyboard shall support Set_Idle and Set_Protocol; a boot host issues Set_Protocol after configuring the keyboard | TASK.md steps 6, 8 | SKH.2 F.3, F.4 | "The Boot Keyboard shall support the Set_Idle request." | verified |
| KH.26 | Keyboard/Keypad page 0x07: 0x04 is "a and A", 0x65 "Keyboard Application", 0xE0 to 0xE7 the modifiers (LeftControl to Right GUI) | TASK.md judge (random keycodes 04 to 65); `events_of` | SKH.3 section 10 | "04 Keyboard a and A" / "E0 Keyboard LeftControl" | verified |
| KH.27 | sigrok's usb_request prints each control transfer as `SETUP in:`/`SETUP out: [ setup ][ data ] : handshake`, each interrupt transfer as `BULK in: [ data ] : ACK` (NAKed polls before it join it); a STALLed control transfer is printed when the next SETUP comes; out-of-sequence packets go to an `errors` row; usb_packet flags SYNC, CRC5, CRC16 errors and short packets; usb_signalling flags bit-stuff and EOP errors | judge `decoded`, `sigrok_expected` | SKH.5 `usb_request/pd.py`, `usb_packet/pd.py`, `usb_signalling/pd.py` | "Handle protocol STALLs, condition lasts until next SETUP transfer (8.5.3.4)" | verified (read, and run on the judge's own waveform) |
| KH.28 | Configuration `bmAttributes` bit 7 is reserved and set to one (0x80 = bus powered); `bMaxPower` is in 2 mA units (0x32 = 100 mA) | TASK.md configuration | SKH.6 U21 (S1 9.6.3); SKH.2 E.2 | "Expressed in 2 mA units (i.e., 50 = 100 mA)" | repo / verified (E.2 says the same) |
| KH.29 | Control transfers: SETUP's data packet is DATA0; the data stage starts with DATA1 and alternates, a short packet or wLength ends it, and the device returns at most wLength bytes; the status stage is a zero-length DATA1 the other way | TASK.md requests; host model `_control`, judge `_control_out` | USB 2.0 8.5.3, 9.3.5 (not fetched) | - | unverified |
| KH.30 | A device ACKs every good SETUP; an unsupported request is a request error, answered with STALL; a low-/full-speed-only device answers GET_DESCRIPTOR(DEVICE_QUALIFIER, type 6) with a request error | TASK.md step 4 | USB 2.0 8.4.5, 9.2.7, 9.6.2 (not fetched) | - | unverified |
| KH.31 | A device does not answer a packet with a PID check, CRC-5 or CRC-16 error; the host retries | TASK.md bus; `test_usb_hid_keyboard_errors` | USB 2.0 8.7 (not fetched) | - | unverified (the host model already does this) |
| KH.32 | Data toggle: the device flips its PID only when the host ACKs; after a lost ACK it sends the same data with the same PID; SET_CONFIGURATION sets endpoint toggles to DATA0 | TASK.md endpoint 1; `test_usb_hid_keyboard_errors` | USB 2.0 8.6.4, 9.1.1.5 (not fetched); the host model cites 8.6.4 | - | unverified |
| KH.33 | After a bus reset the device is in the Default state and answers at address 0 | TASK.md step 12 | USB 2.0 9.1.1.3, 9.4.6 (not fetched) | - | unverified |
| KH.34 | Standard request codes SET_ADDRESS 5, SET_CONFIGURATION 9; descriptor type DEVICE_QUALIFIER 6; bcdUSB 0x0200 for USB 2.0 | TASK.md steps 2 to 5, device descriptor | USB 2.0 Tables 9-4, 9-5, 9-8 (not fetched); the host model uses 5 and 9 | - | unverified |
| KH.35 | USB gives a device 10 ms after reset (TRSTRCY) and 2 ms after SET_ADDRESS (TDSETADDR) | TASK.md host pattern (the judge gives 200 us and 20 bit times) | USB 2.0 7.1.7.5, 9.2.6.3 (not fetched); the host model's comment says 2 ms | - | unverified |

## Tier 2 order T1: `nes_gamepad` (NES controller over spi)

All files fetched 2026-12-17 with curl into `fetch/`. sha256 is the first 16
hex digits of the file as fetched. No Nintendo document of the controller
protocol is public; the NESdev wiki (community reference, built from
hardware tests and schematics) and the 4021's own datasheet are the
primary sources available. The decoder files fetched from GitHub at the
pinned commit are byte-identical to `~/.cache/keyer-sigrok/71f4514/`.

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SKT1.1 | sigrok `nes_gamepad` decoder, `pd.py` and `__init__.py`, commit 71f4514 | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/nes_gamepad/pd.py (and `__init__.py`) | f6415300d1bbcd42 (pd.py), 4410649ed8e65d1a (__init__.py) | fetched 2026-12-17 |
| SKT1.2 | sigrok `spi` decoder, `pd.py`, commit 71f4514 | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/spi/pd.py | ef9cac5098404dc1 | fetched 2026-12-17 |
| SKT1.3 | NESdev wiki, "Standard controller" | https://www.nesdev.org/wiki/Standard_controller | c9f04c0317833947 | fetched 2026-12-17 |
| SKT1.4 | NESdev wiki, "Controller reading" | https://www.nesdev.org/wiki/Controller_reading | 1d9d8f825f154a5f | fetched 2026-12-17 |
| SKT1.5 | NESdev wiki, "Controller port pinout" | https://www.nesdev.org/wiki/Controller_port_pinout | 574dddce5a093d77 | fetched 2026-12-17 |
| SKT1.6 | TI CD4014B, CD4021B datasheet SCHS024C (Harris data, rev. Oct 2003) | https://www.ti.com/lit/ds/symlink/cd4021b.pdf | 9547691af5cb7b79 | fetched 2026-12-17 |
| SKT1.7 | NESdev wiki, "CPU" | https://www.nesdev.org/wiki/CPU | 3aeef73fbb86c848 | fetched 2026-12-17 |
| SKT1.8 | NESdev wiki, "Controller reading code" | https://www.nesdev.org/wiki/Controller_reading_code | 62fab10ccb22d4de | fetched 2026-12-17 |
| SKT1.9 | NESdev wiki, "Input devices" (fetched, not used) | https://www.nesdev.org/wiki/Input_devices | 79a8695db5480e53 | fetched 2026-12-17 |
| SKT1.10 | NESdev wiki, "Cycle reference chart" (fetched, not used) | https://www.nesdev.org/wiki/Cycle_reference_chart | 3f81cc46b315a68e | fetched 2026-12-17 |

The datasheet's data pages are scanned images; the quotes from SKT1.6 were
read from the page images (pages 3-37 and 3-40 of the PDF), not from text.

### Facts

| id | fact | used at | source | quote | status |
|---|---|---|---|---|---|
| KT1.1 | The decoder needs `spi` with clock polarity 1, clock phase 0, MSB first, 8-bit words, and no chip select | TASK.md "Wire"; judge `STACK` | SKT1.1 (`__init__.py`) | "Chip-select is not used and must not be assigned to any channel." | verified |
| KT1.1a | `nes_gamepad` reads the MISO value of `spi`'s DATA packets (its docstring calls the data line MOSI, the code takes MISO), so the data line goes on `spi`'s `miso` channel | judge `STACK` | SKT1.1 (`pd.py`, `decode`) | "_, _, miso = data" | verified |
| KT1.1b | `spi` in mode 2 (CPOL 1, CPHA 0) samples the data line at each falling clock edge and ignores rising ones; with no CS it counts bits from the start of the recording | TASK.md "Wire", "Before the first latch" | SKT1.2 | "elif mode == 2 and clk == 1: # Sample on falling clock edge" | verified |
| KT1.2 | The decoder shows 0xFF as "No button is pressed", 0x00 as "Gamepad is not connected", other bytes as the names of the 0 bits, MSB first: A, B, Select, Start, North, South, West, East, joined by " + " | TASK.md "Host"; judge `text_of`, problems | SKT1.1 (`pd.py`) | "text = [buttons[i] for i, b in enumerate(bits) if b == '0']" | verified |
| KT1.3 | The controller reports 8 bits in the order A, B, Select, Start, Up, Down, Left, Right; on the wire a pressed button is low (the 4021's input is grounded by the button; the console inverts D0) | TASK.md "Wire", "Host" | SKT1.3, SKT1.5 | "When a button is pressed, it connects the input to ground" (SKT1.3) | verified |
| KT1.4 | The 4021's serial input is grounded, so after the 8 buttons the data line is low (the console reads 1s) | TASK.md "Wire" (after the 8th bit); judge timing | SKT1.3 | "connected to its Serial In input, which will shift a 0 into each empty bit" | verified |
| KT1.5 | 4021 propagation delay at VDD = 5 V: 160 ns typical, 320 ns maximum | TASK.md "Tolerance"; judge `T_RESP_NS` | SKT1.6 p. 3-40, dynamic characteristics | "Propagation Delay Time, tPLH, tPHL ... 5 ... 160 ... 320 ... ns" | verified |
| KT1.6 | While the latch (OUT, the 4021's parallel/serial control) is high the register is loaded from the buttons; the first bit (A) is then on the data line; when it goes low the register shifts | TASK.md "Wire" | SKT1.3; SKT1.6 p. 3-37 | "While S (strobe) is high, the shift registers ... are continuously reloaded" (SKT1.3) | verified |
| KT1.7 | The clock line is normally high, low during a read; on its rising edge the register shifts to the next bit | TASK.md "Wire"; judge console | SKT1.3, SKT1.5 | "This is normally held high, and becomes low during a read" (SKT1.3) | verified |
| KT1.8 | The console latches the data line when the clock goes from high to low | TASK.md "Wire" | SKT1.4, "Clock timing" | "When this transitions from high to low, the buffer inside the NES latches" | verified |
| KT1.9 | The NTSC NES CPU runs at 1.789773 MHz, about 559 ns per cycle | TASK.md "Console"; judge `CPU_NS` | SKT1.7 | "1.789773 MHz (~559 ns per cycle)" | verified |
| KT1.10 | The console's read timing: CLK low for one CPU read cycle; the nesdev basic read routine holds the latch about 9 CPU cycles, reaches the first read 4 cycles after the latch falls and reads every 14 cycles | judge `NESDEV_READ`; TASK.md "Console" | SKT1.4 (CLK is R/W nand address), SKT1.8 (the routine) | "CLK is low only when reading $4016/$4017" (SKT1.4) | unverified: the cycle counts come from 6502 instruction timings from memory, not from a fetched page; the judge uses them only as one of its console timings |
| KT1.11 | The 4021 shifts only on the positive clock transition; a falling clock edge changes nothing | TASK.md "Wire"; judge timing (data held while the clock is low) | SKT1.6 p. 3-37 (text) and p. 3-38 (truth table, "NC") | "serially shifted into the 8-stage register synchronously with the positive transition of the clock line" | verified |
| KT1.12 | 4021 limits on the console side at 5 V: clock pulse width at least 180 ns, P/S pulse width at least 160 ns, P/S removal time 280 ns, clock up to 3 MHz | judge console (all its pulses are 559 ns or longer); report.md | SKT1.6 p. 3-37 and 3-40 | "Clock Pulse Width, tW ... 5 ... 180" | verified |
| KT1.13 | The 4021 is fully static: no minimum clock rate, so a slow console (the RTL and bench case, 4 us pulses) is within the part's use | judge `rtl_case`; TASK.md "Console" | SKT1.6 p. 3-37 | "Fully static operation" | verified |
| KT1.14 | A controller should not change its buttons on every strobe; some games read twice and compare | report.md (doubts about the host's one-byte-per-latch rule) | SKT1.3, "Turbo" | "A controller should not toggle the button states on each strobe pulse." | verified |

## Tier 2 order T2: `ade77xx` (ADE7758 over spi)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT2.1 | Analog Devices, ADE7758 data sheet, "Poly Phase Multifunction Energy Metering IC with Per Phase Information", Rev. E (72 pages; `fetch/ADE7758.pdf`, text in `fetch/ADE7758.txt`). The manufacturer's PDF, taken from the Wayback Machine's raw (`id_`) capture of the analog.com URL of 2026-11-11 12:15:02, because analog.com did not answer curl (HTTP/2: INTERNAL_ERROR; HTTP/1.1: request sent, no response, then connection reset). The capture's SHA-1 (base32 KZKLO3XZ...) is the digest the CDX index lists for most analog.com captures from 2016 to 2026-08-27. The archive served it gzip-encoded; the hash is of the decompressed PDF. | https://www.analog.com/media/en/technical-documentation/data-sheets/ADE7758.pdf (via https://web.archive.org/web/20261111121502id_/https://www.analog.com/media/en/technical-documentation/data-sheets/ADE7758.pdf) | e9056869364b2e8d | fetched 2026-12-17 |
| SKT2.2 | sigrok `ade77xx` decoder at the pinned commit 71f4514: `pd.py`, `lists.py` ("Generated from datasheet rev E"), `__init__.py` ("tested with an ADE7758 so far") | `~/.cache/keyer-sigrok/71f4514/ade77xx/` (scripts/sigrok_decoders.sh) | pd.py 0c95dd043cf301e2, lists.py ed00936cd13e33b0, __init__.py 35722f397fe54eda | read 2026-12-17 |
| SKT2.3 | sigrok `spi` decoder at the pinned commit 71f4514: `pd.py` | `~/.cache/keyer-sigrok/71f4514/spi/` | ef9cac5098404dc1 | read 2026-12-17 |

The sigrok wiki has no page for the decoder (https://sigrok.org/wiki/Protocol_decoder:Ade77xx answered 404).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT2.1 | The serial interface has four signals: SCLK, DIN, DOUT and CS (CS active low). | TASK Facts, pins; judge `PINS` | SKT2.1 p. 56, Serial Interface | "made of four signals: SCLK, DIN, DOUT, and CS" | verified |
| KT2.2 | DIN is sampled on the falling edge of SCLK. | TASK Facts; judge `STACK` (cpha 1), `schedule` (DIN changes on rising edges) | SKT2.1 p. 10, pin 22 | "Data is shifted in at this pin on the falling edge of SCLK" | verified |
| KT2.3 | DOUT is shifted out on the rising edge of SCLK. SCLK idles low between transfers (Figures 3 and 4), so the bus is SPI mode 1 (CPOL 0, CPHA 1), MSB first. | TASK Facts, DOUT rule 2; judge `STACK`, `timing_faults` | SKT2.1 p. 10, pin 24; p. 7, Figures 3, 4 (idle level from the figures, not the text) | "Data is shifted out at this pin on the rising edge of SCLK" | verified |
| KT2.4 | SCLK high and low pulse widths at least 50 ns each (t2, t3): SCLK up to 10 MHz. | TASK Facts (the judge's 500 kHz is within it) | SKT2.1 p. 6, Table 2 | "t2 50 ns (min) SCLK logic high pulse width" | verified |
| KT2.5 | Write timing: CS fall to first SCLK falling edge at least 50 ns (t1); at least 400 ns between byte transfers of a write (t7); CS held at least 100 ns after the last SCLK falling edge (t8); DIN setup 10 ns (t4) and hold 5 ns (t5) around the falling edge. | TASK Facts (master timing); judge `schedule` | SKT2.1 p. 6, Table 2 | "t7 400 ns (min) Minimum time between byte transfers during a serial write" | verified |
| KT2.6 | Read timing: at least 4 us from the read command to the data read (t9; 500 ns for the waveform register); at least 50 ns between data bytes of a multibyte read (t10). | TASK Facts (the 4 us gap); judge `T9_NS`, `schedule` | SKT2.1 p. 6, Table 2 and note 3 | "Minimum time between read command (that is, a write to communication register) and" | verified |
| KT2.7 | A read command should come at least 1.1 us after the end of a write. | TASK Facts (CS high 2 to 6 us); judge `schedule` | SKT2.1 p. 59, Serial Read Operation | "should not happen for at least 1.1 μs after the end of the write" | verified |
| KT2.8 | The communications register (first byte of every transfer): bit 7 W/R (1 write, 0 read), bits 6:0 the register address. | TASK Facts, firmware; judge `schedule`, `frames` | SKT2.1 p. 60, Table 16 | "The MSB determines whether the next data transfer operation is a read or a write" | verified |
| KT2.9 | Register list (Table 17): addresses 0x01 to 0x48, 0x7E CHKSUM, 0x7F Version, with widths 7, 8, 12, 16 or 24 bits, transferred in 1 to 3 bytes, most significant byte first, right-justified. | TASK Facts (width table); judge `REGS` | SKT2.1 pp. 58, 60 to 63 | "The data is always assumed to be right justified" | verified (the decoder's lists.py has the same names, widths and access) |
| KT2.10 | CHKSUM (0x7E, 8 bits, read only) holds the number of 1 bits in the register read last; it is reset before the first bit of a read and counts each bit as it is shifted out; a read of CHKSUM makes a checksum of the checksum itself. | TASK Facts, firmware; judge `expected` | SKT2.1 p. 55, Checksum Register | "equal to the sum of all the 1s in the register previously read" | verified |
| KT2.11 | A falling edge on CS resets the serial interface into communications mode; bringing CS high during a transfer aborts it. | TASK Facts; judge `transactions` (one aborted command) | SKT2.1 p. 56 | "Bringing CS high during a data transfer operation aborts the transfer" | verified |
| KT2.12 | DOUT is high-impedance unless it drives read data; it releases on the falling edge of the last SCLK pulse (t12, 10 to 100 ns) or on CS rising (t13, 10 to 100 ns). | TASK DOUT rules 1 and 3 (DOUT low instead, relaxed to 1 us after CS rises) | SKT2.1 p. 10 pin 24; p. 6 Table 2; p. 59 | "This logic output is normally in a high impedance state" | verified |
| KT2.13 | Data access time after the SCLK rising edge following the command (t11): 30 ns (listed as a minimum). | TASK DOUT rule 2 (relaxed to 500 ns) | SKT2.1 p. 6, Table 2 | "t11 30 ns (min) Data access time after SCLK rising edge" | verified |
| KT2.14 | sigrok `ade77xx` reads `spi`'s DATA packets: the first byte is the command; it waits for ceil(width / 8) more bytes from its register table, then annotates "NAME: %#x" with the MOSI value (row Writes) or the MISO value (row Reads). An address not in its table gives "Unknown register!", and CS rising before the last byte "NAME: SHORT" and "Short transfer!" (row Warnings). | judge `decoded` (texts and problems) | SKT2.2 pd.py | "A transfer is 2-4 bytes, (command + 1..3 byte reg)." | verified |
| KT2.15 | sigrok `spi` in mode 1 samples MOSI and MISO on the falling SCLK edge while CS is asserted, resets its bit count on every CS change, and warns "CS# was deasserted during this data word!" (row Other). | judge `STACK`, `decoded` | SKT2.3 pd.py | "Sample data on rising/falling clock edge (depends on mode)." | verified |

Not facts but the sheet's own choices (TASK.md says so where used): SCLK 500 kHz for
the simulator runs and 100 kHz for the RTL and bench runs, DOUT driven low where
the chip would be high-impedance, the 500 ns access limit (rule 2) and the 1 us
release limit (rule 3), the host interface (inbox answers, outbox command and
write bytes).

## Tier 2 order T4: `nrf24l01` (nRF24L01+ over spi)

All fetched 2026-12-17 with curl into `fetch/`. www.nordicsemi.com and
infocenter.nordicsemi.com answered 403 to curl (a bot check), and
docs.nordicsemi.com sent an HTML page, so the product specification is the
Internet Archive's unmodified copy (`id_` URL) of Nordic's own URL. The same
file (same sha256) is archived under two Nordic URLs.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT4.1 | Nordic Semiconductor, nRF24L01+ Single Chip 2.4GHz Transceiver, Product Specification v1.0 (September 2008), 78 pages | https://infocenter.nordicsemi.com/pdf/nRF24L01P_PS_v1.0.pdf via http://web.archive.org/web/20220122173134id_/https://infocenter.nordicsemi.com/pdf/nRF24L01P_PS_v1.0.pdf (also identical at web.archive.org/web/20210507012745id_/https://www.nordicsemi.com/-/media/DocLib/Other/Product_Spec/nRF24L01PPSv10.pdf) | 4dc3ed775dc49cd3 | fetched 2026-12-17 |
| SKT4.2 | Nordic product page nRF24L01+ (the decoder's reference URL) | http://www.nordicsemi.com/eng/Products/2.4GHz-RF/nRF24L01P via http://web.archive.org/web/20181009040343id_/https://www.nordicsemi.com/eng/Products/2.4GHz-RF/nRF24L01P | 4f0ce32b8da9344c | fetched 2026-12-17 |
| SKT4.3 | Nordic product page nRF24L01 (the decoder's other reference URL) | http://www.nordicsemi.com/eng/Products/2.4GHz-RF/nRF24L01 via http://web.archive.org/web/20180925180516id_/https://www.nordicsemi.com/eng/Products/2.4GHz-RF/nRF24L01 | 3907fdede5b8ad83 | fetched 2026-12-17 |
| SKT4.4 | sigrok decoder `nrf24l01/pd.py`, pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/nrf24l01/pd.py | 6c107e54ab3b6944 | read 2026-12-17 |
| SKT4.5 | sigrok decoder `spi/pd.py`, pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/spi/pd.py | ef9cac5098404dc1 | read 2026-12-17 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT4.1 | The SPI runs at 0 to 10 Mbit/s (Fsck 0 to 10 MHz, Table 22); the sheet's 250 kHz is inside it. | TASK Rate; judge SCK_HALF_NS | SKT4.1 s8.2, Table 22 | "The SPI is a standard SPI with a maximum data rate of 10Mbps." | verified |
| KT4.2 | Every command starts with CSN going from high to low; a transaction is one command. | TASK Wire; RadioPins | SKT4.1 s8.3.1 | "Every new command must be started by a high to low transition on CSN." | verified |
| KT4.3 | STATUS is shifted out on MISO while the command byte is shifted in on MOSI. | TASK Wire; RadioPins, expect() | SKT4.1 s8.3.1 | "The STATUS register is serially shifted out on the MISO pin simultaneously" | verified |
| KT4.4 | Command byte MSBit first; data bytes LSByte to MSByte, MSBit first in each byte; a multi-byte register write may stop early, the unwritten MSBytes stay. | TASK Wire; Radio.end | SKT4.1 s8.3.1, below Table 20 | "<Data bytes: LSByte to MSByte, MSBit in each byte first>" | verified |
| KT4.5 | Command words: R_REGISTER 000A AAAA and W_REGISTER 001A AAAA (1 to 5 data bytes), W_TX_PAYLOAD 1010 0000 (1 to 32), FLUSH_TX 1110 0001 (0), NOP 1111 1111 (0, reads STATUS). | TASK Host interface; expect() | SKT4.1 Table 20 | "No Operation. Might be used to read the STATUS register" | verified |
| KT4.6 | SPI timing (Table 22, Cload 5 pF): Tdc and Tdh 2 ns min, Tch and Tcl 40 ns min, Tcc and Tcch 2 ns min, Tcwh (CSN inactive) 50 ns min, Tcsd 38 ns max, Tcd 55 ns max, Tcdz 38 ns max. | TASK Timing 1 to 4 (the sheet's limits are wider); RadioPins MISO delays | SKT4.1 Table 22 | "Tcwh CSN Inactive time 50 ns" | verified |
| KT4.7 | SPI mode 0: SCK idles low, MOSI must be valid around the SCK rising edge (Tdc before, Tdh after), MISO changes after SCK falls (Tcd). Read from the drawings of Figures 26 to 28 (page 52 rendered and looked at); no sentence names CPOL or CPHA. | TASK Wire; STACK cpol=0 cpha=0 | SKT4.1 Figures 26 to 28 | "Figure 28. SPI NOP timing diagram" | verified (figure) |
| KT4.8 | Operational timing (Table 16): Thce minimum CE high 10 us; Tpece2csn delay from CE rising to CSN low 4 us min; Tstby2a standby to TX/RX 130 us max. | TASK Timing 5; timing_problems; RadioPins | SKT4.1 Table 16 | "Thce Minimum CE high 10µs" | verified |
| KT4.9 | A CE pulse of at least 10 us sends one packet, then the chip returns to standby-I. | TASK Host interface (transmit) | SKT4.1 Table 15 note b | "This operating mode pulses the CE high for at least 10µs." | verified |
| KT4.10 | IRQ is active low, set by TX_DS, RX_DR or MAX_RT, masked by CONFIG bits 6:4, and released when the MCU writes 1 to the flag in STATUS. | TASK Host interface; Radio.irq | SKT4.1 s8.5 | "The IRQ pin resets when MCU writes '1' to the IRQ source bit" | verified |
| KT4.11 | After MAX_RT the payload stays in the TX FIFO, and MAX_RT must be cleared before the radio sends again. | TASK (FLUSH_TX step); Radio.finish_tx, can_tx | SKT4.1 s8.4, Table 28 | "not removed if the MAX_RT IRQ is asserted" | verified |
| KT4.12 | STATUS (0x07): bit 6 RX_DR, 5 TX_DS, 4 MAX_RT (write 1 to clear), 3:1 RX_P_NO (111 = RX FIFO empty), 0 TX_FULL; reset value 0x0E. | TASK; Radio.status | SKT4.1 Table 28 | "Write 1 to clear bit." | verified |
| KT4.13 | Register map addresses and reset values: CONFIG 0x08, EN_AA 0x3F, EN_RXADDR 0x03, SETUP_AW 0x03, SETUP_RETR 0x03, RF_CH 0x02, RF_SETUP 0x0E, OBSERVE_TX 0, RX_ADDR_P0 E7E7E7E7E7, RX_ADDR_P1 C2C2C2C2C2, P2 to P5 C3 to C6, TX_ADDR E7E7E7E7E7, RX_PW_Px 0, FIFO_STATUS 0x11, DYNPD 0, FEATURE 0. | RESET in the judge | SKT4.1 Table 28 | "RF_CH 6:0 0000010 R/W Sets the frequency channel" | verified |
| KT4.14 | CONFIG bit 1 PWR_UP (1 = power up), bit 0 PRIM_RX (0 = PTX), bit 3 EN_CRC, bit 2 CRCO (1 = 2 bytes); 0x0E is powered-up PTX with a 2-byte CRC. | messages(); Radio.can_tx | SKT4.1 Table 28 | "PWR_UP 1 0 R/W 1: POWER UP, 0:POWER DOWN" | verified |
| KT4.15 | The TX FIFO holds three payloads; FIFO_STATUS bit 4 TX_EMPTY, bit 5 TX_FULL, bit 0 RX_EMPTY. | Radio | SKT4.1 s8.4, Table 28 | "TX three level, 32 byte FIFO" | verified |
| KT4.16 | W_REGISTER is executable in power down or standby only (so CE is low during register writes). | TASK Timing 5 (CE low at every CSN fall) | SKT4.1 Table 20 | "Executable in power down or standby modes only." | verified |
| KT4.17 | Power down to standby takes Tpd2stby, 1.5 ms with a crystal of Ls < 30 mH. The judge's radio does not model this wait (it transmits as soon as PWR_UP is set); TASK.md does not ask for it. | report.md | SKT4.1 Table 16 | "There must be a delay of Tpd2stby" | verified, not modelled |
| KT4.18 | The nrf24l01 decoder reads the first MOSI byte after CSN falls as the command and the first MISO byte as STATUS; it merges W_REGISTER with its data, shows multi-byte registers MSByte first, escapes non-printable payload bytes as \xNN, and warns "excess byte", "missing data bytes", "unknown command", "unknown register". | expect(), decoded() | SKT4.4 | "First MISO byte is always the status register." | verified |
| KT4.19 | The spi decoder in mode 0 samples MOSI and MISO on SCK rising edges while CS# is low, resets at every CS# edge and warns "CS# was deasserted during this data word!" in its row Other. | STACK, decoded() | SKT4.5 | "mode == 0 and clk == 0:   # Sample on rising clock edge" | verified |
| KT4.20 | The nRF24L01+ talks to its application controller over SPI. | report.md (role) | SKT4.2 | "supporting a high-speed SPI interface for the application controller" | verified |
| KT4.21 | The judge's radio pulls IRQ low 250 us (ACK) or 1 ms (no ACK) after CE rises. Not a datasheet figure: the real time is Tstby2a plus air time, ACK wait and retransmits, which depend on settings. | TASK (the judge's radio); RadioPins | none (the judge's choice) | - | unverified (a model choice) |

## Tier 2 order T3: `ds28ea00` (DS28EA00 over onewire_network and onewire_link)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT3.1 | Maxim/Analog Devices, DS28EA00 data sheet, 19-7831 Rev 2, 6/19 (29 pages) | https://www.analog.com/media/en/technical-documentation/data-sheets/DS28EA00.pdf. analog.com did not answer curl (HTTP/2 stream error, then a 60 s timeout on HTTP/1.1). The copy is the Internet Archive's unmodified capture of that URL: https://web.archive.org/web/20260611222610id_/https://www.analog.com/media/en/technical-documentation/data-sheets/ds28ea00.pdf | 50e0511fa7ca8c61 | fetched 2026-12-17 |
| SKT3.2 | Maxim/Analog Devices, Application Note 27, "Understanding and Using Cyclic Redundancy Checks with Maxim 1-Wire and iButton Products" (named by SKT3.1 for the CRC) | https://www.analog.com/en/resources/technical-articles/understanding-and-using-cyclic-redundancy-checks-with-maxim-1wire-and-ibutton-products.html, read from the Internet Archive's unmodified capture https://web.archive.org/web/20260517143450id_/... (same URL) | 128eee2df3b537d2 | fetched 2026-12-17 |
| SKT3.3 | sigrok libsigrokdecode decoders `onewire_link`, `onewire_network`, `ds28ea00` at the pinned commit 71f4514 (the judge; local cache `~/.cache/keyer-sigrok/71f4514/`, not fetched in this session) | local | link pd.py 2ee6b9501aeb015e, network pd.py b548b598c0bda4e0, ds28ea00 pd.py 9db3112eef3f781d | read 2026-12-17 |

The copies are in `fetch/` (`DS28EA00.pdf` and its `pdftotext -layout` text, `AN27.html` and its text).

### Facts

Standard speed only (no overdrive). Times in us.

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT3.1 | The DS28EA00 family code is 42h, the least significant byte of the 64-bit ROM. | TASK ROM; judge `FAMILY` | SKT3.1 Fig. 2 | "8-BIT FAMILY CODE (42h)" | verified |
| KT3.2 | ROM = family code, 48-bit serial number, then a CRC of the first 56 bits. | TASK ROM; judge `expand` | SKT3.1 p.5 | "The last 8 bits are a CRC of the first 56 bits" | verified |
| KT3.3 | 1-Wire CRC-8: polynomial X8 + X5 + X4 + 1, shift register starts at 0, data enters least significant bit first; shifting in the CRC leaves 0. | TASK CRC; judge `crc8` | SKT3.1 p.5 | "The polynomial is X8 + X5 + X4 + 1." / "The shift register bits are initialized to 0." | verified |
| KT3.4 | Worked example: family 02h, serial 00000001B81Ch gives CRC A2h (bytes 02 1C B8 01 00 00 00 -> A2). | TASK CRC; judge self-check | SKT3.2 Example 2 | "A2 hex = CRC Value for [00000001B81C (Serial Number) + 02 (Family Code)]" | verified |
| KT3.5 | All data is read and written least significant bit first. | TASK framing | SKT3.1 p.5 | "All data is read and written least significant (LS) bit first." | verified |
| KT3.6 | Read ROM (33h): the device sends family code, serial number, CRC byte, then the control function commands follow. | TASK commands; judge transaction A | SKT3.1 p.18, Fig. 11a | "This command allows the bus master to read the DS28EA00's 8-bit family code" | verified |
| KT3.7 | Match ROM (55h) + 64 bits: only the matching device answers the next function command; the others wait for a reset. | TASK commands; judge transactions B, C | SKT3.1 p.18 | "Only the DS28EA00 that exactly matches the 64-bit ROM sequence responds" / "All other slaves wait for a reset pulse." | verified |
| KT3.8 | Read Scratchpad (BEh): bytes 0 to 7 from byte 0, then a ninth byte, the CRC-8 of the scratchpad (same polynomial). | TASK commands; judge `expand` | SKT3.1 p.10 | "a ninth byte, which is an 8-bit CRC of all the data in the scratchpad" | verified |
| KT3.9 | After the CRC of Read Scratchpad the master reads FFh bytes (the device sends 1s). | TASK; judge transaction A's tenth byte | SKT3.1 p.27 | "RST PD SELECT RSP <8 Bytes> CRC FF Loop" | verified |
| KT3.10 | IO is open drain with an external pull-up; except the presence pulse, the master starts every falling edge. | TASK pins | SKT3.1 p.5, p.22 | "Open-drain pin that requires external pullup resistor." / "the bus master initiates all falling edges" | verified |
| KT3.11 | Reset low time tRSTL 480 to 640 (standard speed). | TASK; judge `RSTL` (490..620) | SKT3.1 p.2 | "Reset Low Time ... Standard speed 480 640" | verified |
| KT3.12 | Presence-detect high time tPDH 15 to 60: after the line rises past VTH, the device waits tPDH, then pulls low for tPDL. | TASK presence; judge `PDH` | SKT3.1 p.3, p.22 | "the DS28EA00 waits for tPDH and then transmits a presence pulse" | verified |
| KT3.13 | Presence-detect low time tPDL 60 to 240. | TASK presence; judge `PDL` | SKT3.1 p.3 | "Presence-Detect Low Time tPDL Standard speed 60 240" | verified |
| KT3.14 | Master samples presence at tMSP, 68.1 to 75 after the reset rise. | judge `MSP` = 70 | SKT3.1 p.3 | "Presence-Detect Sample Time tMSP Standard speed 68.1 75" | verified |
| KT3.15 | Write-one low tW1L 5 to 15; write-zero low tW0L 60 to 120. | TASK write slots; judge `W1L` (5..13), `W0L` (61..110) | SKT3.1 p.3 | "Write-Zero Low Time tW0L ... 60 120" / "Write-One Low Time ... 5 15" | verified |
| KT3.16 | Read low tRL 5 to 15-delta; master samples by tMSR max 15. | judge `TRL` (5..7), `MSR` = 13 | SKT3.1 p.3 | "Read Sample Time tMSR Standard speed tRL + δ 15" | verified |
| KT3.17 | Time slot tSLOT at least 65; recovery tREC at least 5 (standard speed, 2.2 kOhm). | judge `SLOT` 72, `REC` 10 | SKT3.1 p.2 | "Time-Slot Duration tSLOT Standard speed 65" | verified |
| KT3.18 | Device side of a write slot: a 1 is high again before tW1L max (15); a 0 stays low until tW0L min (60). So the device's sample falls between 15 and 60 after the fall. | TASK write slots | SKT3.1 p.24 | "must stay below the VTH threshold until the write-zero low time tW0LMIN is expired" | verified (the 15..60 window is derived from the two limits) |
| KT3.19 | Device side of a read slot: to send a 0 the device starts pulling low during the master's tRL; for a 1 it does not pull at all. | TASK read slots | SKT3.1 p.24 | "During the tRL window, when responding with a 0, the DS28EA00 starts pulling" | verified |
| KT3.20 | The decoders' limits: a low under 15 is a 1, 15 up to 120 a 0, 480 or more a reset; a fall under 60 after a slot's fall is an error; presence fall at 60 or later after the reset rise reads "Presence: false", under 15 warns; presence low under 60 or over 240 warns; the first slot must come 480 or more after the reset rise; `ds28ea00` shows function commands and scratchpad data only after a ROM packet (Read ROM or Match ROM, not Skip ROM). | TASK; judge `PDH` (15..59), `RSTH`, `R0_END` | SKT3.3 onewire_link/pd.py `timing`, ds28ea00/pd.py `decode` | "if time < timing['LOWR']['max'][self.overdrive]:" | verified by reading and by running the decoder (limits probe, 2026-12-17) |

Not used and not needed: the device's own hold time for a 0 bit is not specified in SKT3.1 (only that the master samples by 15). The judge's window of 20 to 60 after the master's fall is the judge's own: 5 us of margin over the decoder's 15 us line (KT3.20) and at least 12 us of high line before the master's next slot (72 us slot, tREC 5). TASK.md says so.

## Tier 2 order T5: `mrf24j40` (MRF24J40 over spi)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT5.1 | Microchip MRF24J40 Data Sheet, DS39776C (2010, 156 pages), "IEEE 802.15.4 2.4 GHz RF Transceiver" | https://ww1.microchip.com/downloads/en/DeviceDoc/39776C.pdf | eeaac4b98f19 | fetched 2026-12-17 (curl, HTTP 200, application/pdf; copy in fetch/mrf24j40_DS39776C.pdf, text in fetch/mrf24j40.txt) |
| SKT5.2 | sigrok decoder `mrf24j40` at the pinned commit 71f4514 (pd.py, lists.py) | ~/.cache/keyer-sigrok/71f4514/mrf24j40/ | pd.py ce76a633a7f6, lists.py 1f5823780813 | pinned copy read 2026-12-17 |
| SKT5.3 | sigrok decoder `spi` at the pinned commit 71f4514 (pd.py) | ~/.cache/keyer-sigrok/71f4514/spi/ | ef9cac509840 | pinned copy read 2026-12-17 |

Neither decoder names a reference document (no URL or datasheet in their
files), so there was nothing further of theirs to fetch. Microchip's newer
document path (`.../aemDocuments/documents/OTH/ProductDocuments/DataSheets/39776C.pdf`)
answered 403; the DeviceDoc URL above served the PDF. The IEEE 802.15.4
standard was not fetched and is not used: the decoder shows FIFO bytes, not
802.15.4 frames.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT5.1 | The radio is an SPI slave on a 4-wire port (CS, SCK, SDI, SDO). | TASK roles, pins | SKT5.1 sec. 2.13 | "communicates with a host micro-controller via a 4-wire SPI port as a slave device" | verified |
| KT5.2 | SPI mode 0,0: SCK idles low. | TASK SPI rules; judge `cpol=0:cpha=0`, SCK-low-while-CS-high check | SKT5.1 sec. 2.13 | "supports SPI (mode 0,0) which requires that SCK idles in a low state" | verified |
| KT5.3 | CS is active low and held low for a whole transaction. | TASK; judge `cs_polarity=active-low`, one CS-low interval per operation | SKT5.1 sec. 2.13 | "The CS pin must be held low while communicating with the MRF24J40." | verified |
| KT5.4 | SDI is sampled on the rising SCK edge; SDO changes on the falling edge. | TASK; Radio model; firmware samples SDO at the rising edge | SKT5.1 sec. 2.13 | "clocked in on the rising edge of SCK" / "clocked out on the falling edge of SCK" | verified |
| KT5.5 | SDO is low while CS is high. | Radio model (SDO 0 outside a read's data byte) | SKT5.1 sec. 2.13 note | "The SDO pin 17 defaults to a low state when CS is high" | verified; SDO during the command bits is not stated (figures leave it blank): the model drives 0, unverified |
| KT5.6 | Short address transaction: bit 1 = '0', then the 6-bit address MSb first, then R/W ('0' read, '1' write); 8 bits. | TASK encoding; judge `sdi_bytes` | SKT5.1 sec. 2.14.1 | "begins with a '0' to indicate a short address transaction" / "The 8th bit indicates if it is a read ('0') or write ('1')" | verified |
| KT5.7 | Short data byte: a write's D7..D0 follow on SDI; a read's D7..D0 come on SDO in the second byte while SDI is X. | TASK; judge (X sent as 0); Radio model | SKT5.1 fig. 2-7, 2-8 | "FIGURE 2-7: SHORT ADDRESS READ" (SDI: 0 A5..A0 0 X; SDO: D7..D0) | verified (bit positions read from the figure) |
| KT5.8 | Long address transaction: '1', 10-bit address MSb first, R/W as the 12th bit. | TASK encoding; judge `sdi_bytes` | SKT5.1 sec. 2.14.2 | "begins with a '1' to indicate a long address transaction" / "The 12th bit indicates if it is a read ('0') or write ('1')" | verified |
| KT5.9 | Long data byte: four X bits after R/W, then D7..D0 as bits 17 to 24 (on SDI for a write, on SDO for a read). | TASK (X sent as 0); judge; Radio model | SKT5.1 fig. 2-9, 2-10; agrees with SKT5.2 `handle_long` (data = third byte) | "FIGURE 2-10: LONG ADDRESS WRITE" (SDI: 1 A9..A0 1 X D7..D0) | verified (bit positions from the figure layout and the decoder) |
| KT5.10 | Address spaces: short 0x00 to 0x3F; long 0x000 to 0x38F; TX Normal FIFO 0x000 to 0x07F; RX FIFO 0x300 to 0x38F. | TASK host interface ranges; judge address pools | SKT5.1 sec. 2.14.1, 2.14.2, fig. 2-6 | "contains control registers with a 6-bit address range of 0x00 to 0x3F" | verified |
| KT5.11 | TX Normal FIFO format: header length (m) at 0x000, frame length (m + n) at 0x001, then header and payload. | judge `messages()` TX frame | SKT5.1 fig. 3-12 | "FIGURE 3-12: TX NORMAL FIFO FORMAT" (Header Length (m), Frame Length (m + n)) | verified |
| KT5.12 | SPI slave timing (Table 5-5, "example SPI slave mode requirements"): 70 CS low to SCK rising >= 50 ns; 71/72 SCK high and low >= 50 ns; 74 SDI hold after SCK edge >= 25 ns; 80 SDO valid after SCK edge 50 ns; 83 CS high after SCK edge >= 50 ns. | TASK timing; judge `judge_timing`; Radio model's SDO delay | SKT5.1 table 5-5 | "70 TSSL2SCH CS ↓ to SCK ↑ Input 50 — ns" | verified for 70, 71, 72, 74, 83. Param 80's 50 ns sits in the Min column of an output delay; the model reads it as "SDO changes 50 ns after the falling edge": interpretation, unverified. The table gives no SDI setup time: the judge's 50 ns setup rule is the judge's own. |
| KT5.13 | TXNCON (0x1B) bit 0 TXNTRIG = 1 transmits the frame in the TX Normal FIFO. | judge TX frame scenario (decoder's TX-frame annotation) | SKT5.1 reg. TXNCON | "TXNTRIG: Transmit Frame in TX Normal FIFO bit" | verified |
| KT5.14 | RXFLUSH (0x0D) bit 0 = 1 resets the RX FIFO address pointer. | judge RX frame scenario (decoder's RX-frame annotation) | SKT5.1 reg. 2-14 | "RXFLUSH: Reset Receive FIFO Address Pointer bit" | verified |
| KT5.15 | The decoder reads 2-byte (first bit 0) and 3-byte (first bit 1) commands, names registers from its tables, and prints a TX frame at a TXNCON write with bit 0 set and an RX frame at an RXFLUSH write with bit 0 set; CS rising after 1 byte (or any count other than 0, 2, 3) is "Misplaced CS!". | judge expected texts and warning check | SKT5.2 pd.py | "if len(self.mosi_bytes) not in (0, 2, 3):" | verified (code) |

Judge choices with no source (stated as such in TASK.md): SCK 250 kHz
(2 us high and low, for the bench analyser's 1 MS/s), CS low at least one
half period (2 us) before the first rising edge, CS high 2 to 10 us between
transactions, CS low at most bits x 4 us + 8 us, the first CS fall within
50 us of reset, SDI setup 50 ns, the host interface.

## Tier 2 order T6: `sipi` (NXP SIPI over lfast)

All fetched 2026-12-17 with curl into `fetch/`. nxp.com answered 404 ("Page
not available") to curl for every document, so the NXP documents are the
Internet Archive's unmodified copies (`id_` URLs) of the nxp.com URLs. The
sha256 prefix is of the file in `fetch/`.

### Sources

| Id | Document | URL | sha256 | Fetched |
|---|---|---|---|---|
| SKT6.1 | NXP (Freescale) AN5134 Rev. 0, May 2015, "Introduction to the Zipwire Interface" (cited by both sigrok decoders) | https://web.archive.org/web/20260824201700id_/https://www.nxp.com/docs/en/application-note/AN5134.pdf | 5a6b0fc57a815a9c | fetched 2026-12-17 |
| SKT6.2 | NXP (Freescale) MPC5746R Reference Manual Rev. 6, 03/2016: ch. 49 Zipwire, ch. 50 SIPI, ch. 51 LFAST | https://web.archive.org/web/20190824051426id_/https://www.nxp.com/docs/en/reference-manual/MPC5746RRM.pdf | 8e7eb195061dcd0c | fetched 2026-12-17 |
| SKT6.3 | NXP MPC5777C Reference Manual (same SIPI and LFAST text; used to corroborate SKT6.2) | https://web.archive.org/web/20190824020904id_/https://www.nxp.com/docs/en/reference-manual/MPC5777CRM.pdf | 1750c0a01dad0458 | fetched 2026-12-17 |
| SKT6.4 | Infineon TC27x D-step User's Manual V2.2, 2014-12: ch. 20 HSSL and the HSCT chapter (the decoders' own second reference; Infineon's HSSL/HSCT is the same protocol, AN5134 says the interface is compatible) | https://web.archive.org/web/20231123135718id_/https://hitex.co.uk/fileadmin/uk-files/downloads/ShieldBuddy/tc27xD_um_v2.2.pdf | 9c4bd044faf3fbb6 | fetched 2026-12-17 |
| SKT6.5 | sigrok decoders `lfast/pd.py` and `sipi/pd.py`, libsigrokdecode 71f4514 (the pinned copy, not fetched) | ~/.cache/keyer-sigrok/71f4514/{lfast,sipi}/pd.py | 5e5ac2c0eba7cd07, 7e366af23c074fa6 | read 2026-12-17 |

Also fetched and not used: MPC5748G RM (no LFAST/SIPI text found; deleted).
MPC5744P, MPC5775K and MPC5777M RM archive copies were truncated at 1 MiB
(deleted).

### Facts

| Id | Fact | Used at | Source | Quote (at most 15 words) | Status |
|---|---|---|---|---|---|
| KT6.1 | SIPI is the application layer, LFAST the physical layer; SIPI frames ride in LFAST payloads | TASK intro | SKT6.1 p.2, SKT6.2 49.6.1 | "The SIPI message is encapsulated in an LFAST frame" | verified |
| KT6.2 | Low data rate is 5 Mbit/s (lfast_sysclk / 2 at 10 MHz) or 6.5 Mbit/s (/4) | TASK Rate; judge BAUD | SKT6.2 51.3.1, SKT6.1 Table 8, SKT6.3 | "data rate 6.5 Mbps/5 Mbps (lfast_sysclk ÷ 4 or lfast_sysclk ÷ 2)" | verified |
| KT6.3 | Fields are sent most significant bit first (header, address, CRC) | TASK Frame; judge Msg.bits | SKT6.2 50.6.2.6, 50.6.2.7; SKT6.4 HSCT | "The address field is 32 bits wide with the MSB transmitted first." | verified |
| KT6.4 | LFAST sync pattern 1010_1000_0100_1011b = A84Bh, 16 bits | TASK Frame 1; judge SYNC | SKT6.2 51.4; SKT6.1 p.3 | "The LFAST 16bit synchronization sequence = 1010_1000_0100_1011b = A84Bh." | verified |
| KT6.5 | LFAST header b7..b5 payload size: 001 = 32, 010 = 64, 011 = 96 bits; b0 CTS, 0 = normal mode | TASK Frame 2; judge CMDS | SKT6.2 Table 51-1, Figure 51-3 | "Header - 3 MSB (b7 - b5): Defines the payload size" | verified |
| KT6.6 | LFAST logical channel 0100b..0111b = Data Channel A..D carry SIPI channels 0..3; SIPI header bits 3..1 use code table II (100b..111b) when SIPI_MCR[CHNSB] = 0 | TASK Frame 2, 3; judge Msg | SKT6.2 Table 50-2, 50-4, MCR | "SIPI channel 0 sends all commands on LFAST channel A" | verified |
| KT6.7 | SIPI header: bits 15..13 transaction ID, 12..8 command; commands 00h-02h Read 8/16/32 (64-bit frame), 04h-06h Write 8/16/32 with ACK (96), 0Ch Trigger with ACK (32), 12h ID register read request (32), 17h Stream (288) | TASK table; judge CMDS | SKT6.2 Figure 50-9, Table 50-1; SKT6.4 Table 20-2 | "Bits 15 - 13 – Transaction ID Bits 12 - 8 – Command" | verified |
| KT6.8 | Read request = header + 32-bit address + CRC (64 bits); write = header + address + data + CRC (96); bits 7..4 of the header 0000b, bit 0 0 | TASK table, Frame 3 | SKT6.2 49.6.1, 49.6.2, Figure 50-10 | "A SIPI Read command consists of: 16-bit header, 32-bit read address, 16-bit CRC" | verified |
| KT6.9 | CRC-16-CCITT x^16 + x^12 + x^5 + 1, seed FFFFh, MSB first, over header and payload, sent MSB first | TASK Frame 3; judge crc16 | SKT6.2 50.6.2.9; SKT6.4 20.2.2.3 | "CRC-16-CCITT syndrome (x16 + x12 + x5 + 1). MSB is sent first" / "seed: 0xFFFF" | verified |
| KT6.10 | Worked CRC examples: 260Ah 1122_3344h CCDD_EEFFh -> BF7Dh; 420Ch 89AB_CDEFh -> 6B80h; 6C0Eh -> B286h (crc_hqx reproduces all three) | TASK Frame 3; judge selfcheck, rtl_case | SKT6.2 50.6.2.9.1, SKT6.3 | "Header = 260Ah • Address = 1122_3344h • Data = CCDD_EEFFh • CRC = BF7Dh" | verified |
| KT6.11 | 8 and 16-bit data are copied to fill the 32-bit data field | TASK Frame 3; judge Msg.data32 | SKT6.4 20.2.2.1, Figure 20-5; SKT6.2 50.7.2 (read answer) | "if the data itself is shorter, it is copied several times to fill" | verified |
| KT6.12 | The bit after the frame selects sleep (1) or normal mode (0); the line is 0 before a start of frame | TASK Frame 4, gap; judge bits, timing | SKT6.2 51.4 Figure 51-3; SKT6.3; SKT6.4 HSCT | "This bit determines entry into Sleep mode (1 = Sleep mode, 0 = normal mode)" | verified; AN5134 (SKT6.1 p.3) says instead "The frame ends with a single '1' stop bit": the reference manuals and the decoder win |
| KT6.13 | A frame starts on a rising edge; at least one 0 between frames | TASK Frame 1 | SKT6.4 HSCT phase selection | "the sync pattern starts with 1, so a new frame always starts on the rising edge" | verified |
| KT6.14 | Data within a frame is synchronous (one bit clock from sync to end) | TASK Rate (exact grid) | SKT6.1 p.3 | "Data within the frame is synchronous." | verified |
| KT6.15 | A Read Answer is header + 32-bit data + CRC (64 bits); sigrok's `sipi` expects 4 address + 4 data bytes for it and fails on a 64-bit frame | report (role) | SKT6.2 49.6.1; SKT6.5 sipi command_codes | "A SIPI Read response consists of: 16-bit header, 32-bit read data, 16-bit CRC" | verified (source and decoder read) |
| KT6.16 | Zipwire is LVDS: one pair for transmit, one for receive, plus a reference clock; sigrok reads TXP alone | TASK Pin | SKT6.1 p.2; SKT6.5 lfast docstring | "uses a single pair of LVDS signals for data transmission" | verified |
| KT6.17 | An initiator sends command frames, a target answers | TASK intro, report | SKT6.2 50.2; SKT6.4 20.2 | "An instance of SIPI can act as initiator, or target or both." | verified |

### Decoder behaviour (SKT6.5, and runs of sigrok-cli 0.7.2 on the judge's waveform)

- `lfast` takes the first interval after the first edge as the bit time and
  rounds every later interval against it (`bit_count = round((es - ss) / bit_len)`);
  a first sync bit one cycle long or short at 50 MHz breaks the frame (tried).
- In its header state it waits at most `int(9.4 * bit_len)` for an edge, then
  resets: a run longer than 9 bits from the LFAST header into the payload
  loses the frame (tried: Read 8 bits, TAG 0, channel 0 gives "Wrong Sync
  Value"). The judge's messages avoid it (`decoder_safe`).
- After the payload it needs up to 8 bit times of 0 before the next rising
  edge (its timeout path); a gap of 7 failed and 8 passed on a frame with CRC
  low byte 00h (tried). TASK.md asks for 16.
- The bit after the payload is shown as "No LVDS sleep mode request" (0) or
  "LVDS sleep mode request" (1); neither is a warning, so the judge counts a
  sleep request as a problem itself.
- `sipi` checks the CRC with `crc_hqx(bytes, 0xFFFF)` and warns on reserved
  header bits, a wrong length ("CRC incomplete or missing") and a mismatch.

## Tier 2 order T7: `sdcard_spi` (SD card in SPI mode over spi)

The SD Association's download page asks the reader to accept terms; that was not done. The judge
writer also fetched the simplified specification (versions 4.10 and 2.00) from the Internet Archive's
copies of the sdcard.org PDF URLs. Under FACTORY.md question 1's default (2026-12-17) those copies are
not cited: they sidestep the page that asks for the terms. Every fact below rests on a card vendor's
manual (SKT7.3), a second vendor's data sheet (SKT7.4) or the pinned decoders (SKT7.5); a part that
rested only on the simplified specification is marked *unverified*. (Re-sourced by the factory session
from the copies of SKT7.3 and SKT7.4 the judge writer fetched.)

### Sources

| Id | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SKT7.3 | SanDisk Secure Digital Card Product Manual, Version 1.9, doc. 80-13-00169 (Dec 2003) | https://web.archive.org/web/20041029000445id_/http://www.sandisk.com:80/pdf/oem/ProdManualSDCardv1.9.pdf (archive SHA-1 FJINBTGK..., matches) | 072d90ad5454306 | fetched 2026-12-17 |
| SKT7.4 | Swissbit S-56u industrial microSD product data sheet, revision 1.14 | https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/6873/1052_S-56u_data_sheet.pdf | 017c083815b652fe | fetched 2026-12-17 |
| SKT7.5 | sigrok decoders at the pinned commit 71f4514: `sdcard_spi/pd.py`, `spi/pd.py`, `common/sdcard/mod.py` | ~/.cache/keyer-sigrok/71f4514/ (the project's pinned copy) | d3aeca898c6f8755, ef9cac5098404dc1, 43672c7be32aea33 | read 2026-12-17 |

### Facts

| Id | Fact | Used at | Source | Quote (at most 15 words) | Status |
|---|---|---|---|---|---|
| KT7.1 | In SPI mode the host (master) controls all communication and starts each transaction by pulling CS low. | role; TASK.md wire 2 | SKT7.3 §5 | "communication between host and cards is controlled by the host (master)." | verified |
| KT7.2 | SPI mode is byte oriented: every command or data block is whole bytes, aligned to CS. | TASK.md wire 2; `timing_problems` whole bytes | SKT7.3 §5 | "are multiples of 8-bit bytes and always byte aligned to the CS signal." | verified |
| KT7.3 | CRC7: G(x) = x^7 + x^3 + 1, CRC = remainder of M(x)·x^7 / G(x), first bit = most significant; 40 bits for a command. | TASK.md wire 3; `crc7`, `remainder` | SKT7.3 §3.5 | "7-bit CRC Calculation: G(x) = x7 + x3 + 1" | verified |
| KT7.4 | A command is 6 bytes: start 0, transmission bit 1, 6-bit index, 32-bit argument, CRC7, end bit 1. CMD0 is 40 00 00 00 00 95; CMD17 argument 0 has CRC7 0101010; the response of CMD17 example has 0110011. | TASK.md wire 3; `token`; `test_sdcard_spi_selfcheck_crc` | SKT7.3 §5 | "appears as 40 00 00 00 00 95 (hexadecimal)."; "commands are 6 bytes long and transmitted MSB first." | verified for the format and CMD0; *unverified*: the CMD17 example CRC7 values (they rested on the simplified specification only; the judge's CRC self-check also checks CMD0's 95h) |
| KT7.5 | The card starts in CRC OFF mode, but CMD0 must carry a valid CRC; CMD59 turns checking on; CMD8 is always checked. The judge's card checks every command, as with CRC on. | Card (R1 bit 3) | SKT7.3 §5 | "Once in SPI mode, CRCs are disabled by default."; "CMD0 must be followed by a valid CRC byte" | verified for CRC off by default and CMD0; *unverified*: CMD8 always checked (the 2003 manual lists CMD8 as reserved; the judge sends no CMD8) |
| KT7.6 | R1 is one byte, bit 7 = 0, the other bits are error flags (bit 0 idle, bit 3 command CRC error); sent after every command except SEND_STATUS. | TASK.md wire 4; Card; outbox | SKT7.3 §5 | "is 1 byte long, the MSB is always set to zero" | verified |
| KT7.7 | A single-block write's data token is the Start Block byte 11111110 (0xFE), the data, then a 16-bit CRC; all data bytes go MSB first. | TASK.md wire 5 and pins | SKT7.3 §5, data token figure | "Every data block has a prefix or 'start block' token (one byte)."; figure: 1 1 1 1 1 1 1 0; "transmitted MSB first" | verified |
| KT7.8 | CRC16: G(x) = x^16 + x^12 + x^5 + 1 (CCITT), remainder of M(x)·x^16 / G(x), first data bit first. | TASK.md wire 5; `crc16` | SKT7.3 §3.5 | "generator polynomial G(x) = x16 + x12 +x5 +1" | verified |
| KT7.9 | Data response token `xxx0sss1`: 010 accepted, 101 rejected for a CRC error, 110 write error. | TASK.md wire 5; Card (0xE5, 0xEB) | SKT7.3 §5 | "'010'—Data accepted." | verified |
| KT7.10 | After the data response the card holds DataOut low (busy bytes 0x00) while programming; a non-zero byte means ready. | TASK.md wire 5; Card busy 1-4 bytes | SKT7.3 §5 | "A zero value indicates card is busy." | verified |
| KT7.11 | SPI clocking: SPI electrical interface identical to SD mode, whose card inputs are timed (set-up and hold) to the clock; the drawing (Figure 3-7) puts them at the rising edge. SPI mode 0 (SCK idle low, card output changing after the falling edge) is this sheet's choice and sigrok's default. | TASK.md pins; CardLine; STACK cpol=0 cpha=0 | SKT7.3 §5.5, Table 3-7, Figure 3-7 | "The SPI Mode electrical interface is identical to that of the SD Card mode." | partly verified: the edge is read from a drawing; mode 0 itself has no fetched text |
| KT7.12 | SPI byte timing in units of 8 clocks: NCR (command to response) 0 to 8; NWR (response to write data) at least 1; NEC, NCS at least 0. | TASK.md wire 4 and 5; Card NCR 1-8; `timing_problems` NWR | SKT7.3 Table 5-5 | "NCR 0 8 8 Clock Cycles" | verified (vendor manual; the simplified spec leaves it blank, KT7.19) |
| KT7.13 | Clock: identification mode fOD 0 or 100 to 400 kHz, data transfer fPP 0 to 25 MHz; 0 Hz stops the clock, the minimum applies only where a continuous clock is required (ACMD41 polling). | rate 250 kHz; gaps allowed | SKT7.3 Table 3-7 | "Issue continuous clock in frequency range of 100KHz-400KHz."; "Variable clock rate 0—25 MHZ." | verified |
| KT7.14 | Power-up: the host gives at least 74 clocks with CS held high before the first command; CMD0 is then the first command in SPI. | TASK.md wire 1; `timing_problems` | SKT7.3 §4; SKT7.4 power up | "at least 74 clock cycles are required prior to starting bus communication." | verified for 74 clocks; *unverified*: CS held high during them (rested on the simplified specification only; the judge still asks for it, which a card accepts either way) |
| KT7.15 | After the last SPI transaction (a command's response, a write's data response) the host gives 8 more clocks; CS may be either level. | TASK.md wire 6; `timing_problems` | SKT7.3 §5.1.8 | "the host is required to provide 8 (eight) clock cycles" | verified |
| KT7.16 | CS stays low for the whole transaction (command, response, data). | TASK.md wire 2 | SKT7.4 SPI Bus Mode Protocol | "The CS signal must be continuously active for the duration of the SPI transaction" | verified |
| KT7.17 | CMD0, CMD1, CMD16, CMD24, CMD32, CMD33, CMD55, CMD59 and ACMD41 exist in SPI mode and answer R1; a standard-capacity card's block can be 1 byte to one write block (CMD16 sets it; partial blocks per the CSD). | session(); TASK.md decoder paragraph | SKT7.3 command table, CSD WRITE_BL_PARTIAL | "WRITE_BL_PARTIAL='1' means that smaller blocks can be used as well. The minimum block size is one byte." | verified; the judge's card allows partial writes |
| KT7.18 | The decoder: consumes the byte after a command token unread (so R1 needs NCR >= 1); knows only ACMD41 after CMD55 (another ACMD raises an exception); never leaves CMD17/CMD24 state after one block; block length = last CMD16 argument, else 512; does not check CRC7 or CRC16; ignores MOSI 0xFF between commands and MISO 0xFF before R1. | judge design; TASK.md decoder paragraph | SKT7.5 sdcard_spi/pd.py | "# TODO: Check CRC7." | verified by reading and by running it on the judge's waveform |
| KT7.19 | The SPI byte timing (NCR, NWR, NEC, NCS) and the trailing 8 clocks are taken from the SanDisk manual's SPI bus timing section; no fetched source that this file cites contradicts them. | why SKT7.3 is used | SKT7.3 §5.5 | (see KT7.12 and KT7.15) | verified |

## Tier 2 order T8: `midi` (MIDI 1.0 over uart)

All fetched with curl on 2026-12-17 into `fetch/`. sha256 prefixes are of the
files as fetched. The MIDI 1.0 Detailed Specification (MIDI Association,
document 96.1 / v4.2.1) was not fetched: midi.org serves it only after a
login ("Login to Download", SKT8.4), and no account was made. The Internet
Archive was "Temporarily Offline" on 2026-12-17, so no archived public copy
could be tried. The facts below rest on the MIDI Association's public pages
and documents instead; the weaker ones are marked.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT8.1 | MIDI Association, "Summary of MIDI 1.0 Messages", Table 1: MIDI 1.0 Specification Message Summary (public web page) | https://midi.org/summary-of-midi-1-0-messages | 399231b0e2f93feb (`summary.html`; text in `summary.txt`) | fetched 2026-12-17 |
| SKT8.2 | MMA Technical Standards Board / AMEI MIDI Committee, CA-033 "MIDI 1.0 Electrical Specification Update [2014]" (replaces the Hardware section of the Detailed Specification); PDF attached on midi.org | https://www.midi.org/wp-content/uploads/wpforo/default_attachments/1709416667-ca33-MIDI-10-Electrical-Specification-Update.pdf | a1670586320e88a6 (`ca33.pdf`) | fetched 2026-12-17 |
| SKT8.3 | AMEI, the same CA-033 in Japanese (cross-check of SKT8.2's numbers) | https://amei.or.jp/midistandardcommittee/Recommended_Practice/ca33-j.pdf | 8766cb83ffc3258c (`ca33-j.pdf`) | fetched 2026-12-17 |
| SKT8.4 | MIDI Association, "MIDI 1.0 Detailed Specification" download page (evidence the spec is behind a login) | https://midi.org/midi-1-0-detailed-specification | f67345146df2b262 (`detailed.html`) | fetched 2026-12-17 |
| SKT8.5 | H. Izuchi, "Systematized Survey of MIDI and Related Technologies" (AMEI author, presentation, machine-translated to English, hosted by the MIDI Association) | https://midi.org/wp-content/uploads/2024/12/Hideki-Izuchi-Presentation-At-The-Japan-National-Museum-of-Science.pdf | 0aae4bd574666d70 (`izuchi.pdf`) | fetched 2026-12-17 |
| SKT8.6 | MIDI.org forum, "Running status?" (reply of 22/05/2020 by Mike Kent, moderator, chair of the MIDI 2.0 Working Group) | https://midi.org/community/midi-hardware/running-status | 75d053d6cd5ffe3b (`midi.org_community_midi-hardware_running-status.html`) | fetched 2026-12-17 |
| SKT8.7 | sigrok `midi` decoder at the pinned commit 71f4514 (`midi/pd.py`, `midi/lists.py`, `midi/__init__.py`) | ~/.cache/keyer-sigrok/71f4514/midi/ (scripts/sigrok_decoders.sh) | pd.py 6ca5d846c497dff4, lists.py a62b2645d784a366, `__init__`.py 9175196e053036d9 | read 2026-12-17 |
| SKT8.8 | sigrok `uart` decoder at the pinned commit 71f4514 (`uart/pd.py`) | ~/.cache/keyer-sigrok/71f4514/uart/ | 67655f53162c531b | read 2026-12-17 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT8.1 | The MIDI interface runs at 31.25 kbaud, +/- 1 %, asynchronous. | TASK rate and tolerance; judge `BAUD`, `TOL` | SKT8.2 (SKT8.3 agrees: 31.25Kbit/秒(±1%)) | "operates at 31.25 (+/- 1%) Kbaud, asynchronous, with a start bit, 8 data" | verified |
| KT8.2 | A frame is a start bit, 8 data bits (D0 to D7) and a stop bit: 10 bits, 320 us per byte. | TASK framing; judge timing (frame, gap) | SKT8.2 | "a total of 10 bits for a period of 320 microseconds per serial byte" | verified |
| KT8.3 | The start bit is logical 0 (current on), the stop bit logical 1 (current off). | TASK polarity | SKT8.2 | "The start bit is a logical 0 (current ON) and the stop bit is a logical 1" | verified |
| KT8.4 | Bytes are sent least significant bit first. | TASK framing; judge model | SKT8.2 (SKT8.3: LSB が最初に送信される) | "Bytes are sent LSB first." | verified |
| KT8.5 | The UART is 8-N-1. | TASK framing | SKT8.2, Figure 1 notes | "The UART is configured with 8 data bits, no parity, and 1 stop bit" | verified |
| KT8.6 | The loop carries current for logical 0. In Figure 1 the UART transmitter output drives pin 5 through RC while pin 4 goes to VTX through RA, so current flows while the UART output is low: at the UART pin the line is idle high, start bit low (the plain UART TX level, sigrok `uart` with `invert_rx=no`). | TASK polarity (uo5 is the UART TX of Figure 1) | SKT8.2 text and Figure 1 | "The MIDI circuit is a 5mA current loop; logical 0 is current ON." | verified (the pin level is read from Figure 1's circuit) |
| KT8.7 | Channel voice messages: 8n kk vv note off, 9n kk vv note on, An kk vv key pressure, Bn cc vv control change (cc 0-119), Cn pp program change, Dn vv channel pressure, En ll mm pitch bend; n is the channel 0-15 (1-16); data bytes have bit 7 clear. | TASK host interface; judge message generator | SKT8.1 | "Channel Voice Messages [nnnn = 0-15 (MIDI Channel Number 1-16)]" | verified |
| KT8.8 | Channel mode messages are Bn with c = 120-127; v = 0 except c = 122 (0 off, 127 on) and c = 126 (M channels, or 0). | judge message generator (only these values are sent) | SKT8.1 | "c = 122, v = 0: Local Control Off" | verified |
| KT8.9 | System exclusive is F0, a 1-byte or 3-byte ID, data bytes, F7 (End of Exclusive); only real-time messages may be interleaved with it. | TASK host interface; judge generator | SKT8.1 | "Only Real-Time messages may be interleaved with a System Exclusive." | verified |
| KT8.10 | System common: F1 0nnndddd (time code quarter frame), F2 ll mm (song position), F3 ss (song select), F4 and F5 undefined, F6 tune request (no data), F7 end of exclusive. | TASK host interface; judge generator | SKT8.1 | "Tune Request. Upon receiving a Tune Request, all analog synthesizers should tune" | verified |
| KT8.11 | System real-time messages are the single bytes F8-FF (F8 timing clock, FA start, FB continue, FC stop, FE active sensing, FF reset; F9 and FD undefined). | TASK host interface; judge generator | SKT8.1 | "Timing Clock. Sent 24 times per quarter note when synchronization is required" | verified |
| KT8.12 | Running status: when a message has the same status byte as the one sent before it, the status byte may be left out and only the data bytes sent; it is used on 5-pin DIN links to save bandwidth. | TASK running-status rule; judge `running_status` | SKT8.5 (machine translation), SKT8.6 (forum, moderator) | "The status byte of the message may be omitted (subsequent" | weak: the Detailed Specification (pages on running status) is behind a login (SKT8.4); only a machine-translated presentation and a forum reply were reachable |
| KT8.13 | Running status covers channel messages (80-EF) only; a system exclusive or system common byte (F0-F7) cancels it; a real-time byte (F8-FF) does not change it. | TASK running-status rule; judge `running_status` | SKT8.7 (`handle_sysex_msg` and `handle_syscommon_msg` call `hard_clear_status_byte()`; `handle_sysrealtime_msg` leaves the state) | "Deliberately not resetting self.cmd or self.state." | unverified in the MIDI specification (behind a login); it is exactly what the judging decoder does, so the rule is decoder-verified |
| KT8.14 | sigrok `midi` stacks on `uart` and uses only its DATA packets, so a frame error never reaches the `midi` layer; it shows only in `uart`'s warnings row. | judge `decoded` (checks the `uart` rows too) | SKT8.7 | "ignore all UART packets except the actual data packets." | verified |
| KT8.15 | sigrok `uart` waits for a falling edge (rising if inverted), samples each bit at 50 % of the bit width from that edge, reports a stop bit at 0 as "Frame error" and a low line for a frame's length as a break. | TASK polarity note; judge `decoded` | SKT8.8 | "Stop bits must be 1. If not, we report an error." | verified |
| KT8.16 | sigrok `midi` names messages from its own tables (note names, controller and instrument names, manufacturer IDs) and puts real-time messages on a row of their own ("SysReal"). | judge `text_of` (uses `lists.py` for the names) | SKT8.7 | "These messages are handled differently from all others" | verified |
| KT8.17 | Rise and fall times should be under 2 us. | not checked: a digital pad's edges are nanoseconds; a VCD has no rise time | SKT8.2 | "Rise and fall times should be less than 2 microseconds." | verified, not used |

## Tier 2 order T10: `dmx512` (DMX512-A over uart)

All fetched 2026-12-17 with curl into `fetch/` (sha256 prefix of the file as
fetched). The standard itself, ANSI E1.11 (DMX512-A), is listed free on
ESTA's TSP page but the download asks for an email sign-in and contact
details (SKT10.7); that was not done. Every protocol fact below therefore
rests on secondary sources (vendor application notes and Wikipedia, which
quote or summarise E1.11) and is `unverified` against the standard. The
decoder facts are read from the pinned decoder and are `verified`.

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SKT10.1 | Microchip AN1076 (DS01076A, 2007), "Using a PIC Microcontroller for DMX512 Communication", Table 2 timing | https://ww1.microchip.com/downloads/en/AppNotes/01076A.pdf | 7fa82944e5dbb1b2 | fetched 2026-12-17 |
| SKT10.2 | TI Analog Applications Journal 3Q 2011, T. Kugelstadt, "Isolated RS-485 transceivers support DMX512 stage lighting and special-effects applications" (TI article, file hosted on TI's e2e site) | https://e2e.ti.com/cfs-file/__key/telligent-evolution-components-attachments/00-138-01-00-01-20-65-60/DMX512-Application.pdf | 05d05994d3e7d060 | fetched 2026-12-17 |
| SKT10.3 | Renesas R01AN7213EJ0100 (2024), "RL78 Family DMX512 Receive Module Software Integration System" | https://www.renesas.com/us/en/document/apn/rl78-family-dmx512-receive-module-software-integration-system-rev100 | 39ec44df4d526acc | fetched 2026-12-17 |
| SKT10.4 | Wikipedia, "DMX512" (the decoder's own reference) | https://en.wikipedia.org/wiki/DMX512 | 613a3f1b30f0cbd7 | fetched 2026-12-17 |
| SKT10.5 | ETC support FAQ, "DMX Speed" | https://support.etcconnect.com/ETC/FAQ/DMX_Speed | dc1e8072896c8f4f | fetched 2026-12-17 |
| SKT10.6 | ESTA TSP published documents page (lists ANSI E1.11-2024, the current edition) | https://tsp.esta.org/freestandards (redirects to /tsp/documents/published_docs.php) | abab0b129578b014 | fetched 2026-12-17 |
| SKT10.7 | ESTA download page for E1.11-2024 (standardid 693): an email sign-in and contact form, not the document; not filled in | https://tsp.esta.org/tsp/documents/downloaddoc.php | ec999a14fbd43851 | fetched 2026-12-17 |
| SKT10.8 | soundlight.de DMX512 article (the decoder's second reference): the URL now serves a product-manual page with no DMX timing; not used | http://www.soundlight.de/techtips/dmx512/dmx2000a.htm | 5dfb97f491e2622a | fetched 2026-12-17 |
| SKT10.9 | sigrok `dmx512` decoder, pinned commit 71f4514 (`dmx512/pd.py`) | ~/.cache/keyer-sigrok/71f4514/dmx512/pd.py | 4a905936753d6270 | local copy of the pinned commit |
| SKT10.10 | sigrok `uart` decoder, pinned commit 71f4514 (`uart/pd.py`) | ~/.cache/keyer-sigrok/71f4514/uart/pd.py | 67655f53162c531b | local copy of the pinned commit |

Refused or failed: Lutron application note 592 (assets.lutron.com: an
Incapsula bot check, skipped), Zilog RD0016 (403 Access Denied), NXP AN3315
(404 at nxp.com; nxp.com.cn has an expired certificate, not forced).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT10.1 | Data rate 250 kbit/s, bit time 4 us | TASK rate; judge BAUD | SKT10.3, SKT10.1 | "250 kbps (each bit: 4 µs)" | unverified (secondary) |
| KT10.2 | Slot: one start bit, eight data bits least significant first, two stop bits, no parity | TASK slot; judge uart options, timing (two stop bits) | SKT10.4, SKT10.3 | "one start bit, eight data bits (least significant first), two stop bits and no parity" | unverified (secondary) |
| KT10.3 | Logic-level polarity: BREAK is logic low, mark (idle, MAB, stop bits) is logic high | TASK pin; judge uart not inverted | SKT10.2 | "starts with a break (logic low) and is followed by a mark (logic high)" | unverified (secondary) |
| KT10.4 | Packet: BREAK, MAB, slot 0 (start code), up to 512 data slots | TASK host interface (N up to 512); judge 512-slot packet | SKT10.2, SKT10.4 | "a maximum of 513 time slots, 512 of which are actual data slots" | unverified (secondary) |
| KT10.5 | Start code 0x00 (NULL) is the default; 0x17 is a text packet | TASK; judge uses 0x00 and one 0x17 | SKT10.4 | "Other start codes are used for Text packets (0x17)" | unverified (secondary) |
| KT10.6 | Transmitted BREAK at least 92 us, typical 176 us; receivers recognise 88 us | TASK BREAK; judge BREAK_MIN | SKT10.1 (Table 2), SKT10.4, SKT10.5 | "Break 92 — 176 μSec" | unverified (secondary) |
| KT10.7 | Transmitted MAB at least 12 us, less than 1 s; receivers recognise 8 us | TASK MAB; judge MAB_MIN | SKT10.1 (Table 2), SKT10.4 | "Mark after Break 12 <1,000,000 — μSec" | unverified (secondary) |
| KT10.8 | Bit time 3.92 us minimum, 4.02 us maximum, 4 us typical | TASK slot; judge BIT_MIN, BIT_MAX | SKT10.1 (Table 2) | "Bit Time 3.92 4.02 4 μSec" | unverified (one secondary source; E1.11's own figure not seen) |
| KT10.9 | Leading edges of two successive BREAKs at least 1204 us apart when transmitted; receivers handle 1196 us | TASK BREAK to BREAK; judge B2B_MIN | SKT10.4, SKT10.1 (Table 2, "DMX512 Packet 1204") | "leading edges of any two sequential BREAKs must be separated by at least 1204 μs" | unverified (secondary) |
| KT10.10 | Mark times (MBB, between slots, MAB) have no maximum below 1 s as long as a packet is sent at least once a second | TASK (no refresh asked; judge caps are the judge's own) | SKT10.4, SKT10.1 | "as long as a packet is sent at least once per second" | unverified (secondary) |
| KT10.11 | The pinned `dmx512` decoder reads `uart` output (inputs = ['uart']); warns on BREAK under 88 us, BREAK to BREAK under 1196 us, RESET to RESET over 1.25 s; errors on a MARK over 1 s; ignores frames before the first BREAK | TASK decoder paragraph; judge STACK and problem filter | SKT10.9 | "inputs = ['uart']" ; "'default': 1196" | verified (pinned decoder) |
| KT10.12 | The pinned `uart` decoder reports a BREAK for a low lasting at least one frame (11 bit times at 8N2, 44 us) and, inside each BREAK, frame-error warnings for the stop bits it samples low | judge problem filter (uart warnings allowed only inside a BREAK) | SKT10.10 | "A period of low signal (at least) that long is a break condition." | verified (pinned decoder; also seen on the judge's waveform) |
| KT10.13 | The current edition is ANSI E1.11-2024; ESTA's download asks for an email sign-in | report | SKT10.6, SKT10.7 | "ESTA standards download sign-in Please sign in with your email address." | verified (fetched pages) |

## Tier 2 order T9: `ook_oregon` (Oregon Scientific v2.1 over ook)

Oregon Scientific never published the radio protocol. The public
descriptions are hobbyist documents (SKT9.1, SKT9.2); SKT9.2 is the one the
decoder's `lists.py` names as its source. Facts that rest only on them are
marked `hobbyist`. For what sigrok expects, the pinned decoder (SKT9.9) is
the primary source, and every `hobbyist` fact the judge relies on was also
checked against the decoder by running sigrok on the judge's model waveform
(`decoder-checked`).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT9.1 | "Oregon Scientific RF Protocol Description (Versions 1.0, 2.1, 3.0)", June 2011, 23 pp. (hobbyist) | http://wmrx00.sourceforge.net/Arduino/OregonScientific-RF-Protocols.pdf | b63210c5d3ca426b | fetched 2026-12-17 |
| SKT9.2 | "434MHz RF Protocol Descriptions for Wireless Weather Sensors", October 2015, 40 pp. (hobbyist; cited by `ook_oregon/lists.py`) | http://www.osengr.org/WxShield/Downloads/Weather-Sensor-RF-Protocols.pdf | f9ced69c7479e158 | fetched 2026-12-17 |
| SKT9.3 | sigrok wiki, "Protocol decoder:ook_oregon" | https://sigrok.org/wiki/Protocol_decoder:Ook_oregon | 24fb1aef9a604885 | fetched 2026-12-17 |
| SKT9.4 | sigrok wiki, "Protocol decoder:ook" | https://sigrok.org/wiki/Protocol_decoder:Ook | f3e28c72e64104ec | fetched 2026-12-17 |
| SKT9.5 | sigrok-test, `decoder/test/ook_oregon/test.conf` | https://raw.githubusercontent.com/sigrokproject/sigrok-test/master/decoder/test/ook_oregon/test.conf | cfe9b7cad435b389 | fetched 2026-12-17 |
| SKT9.6 | sigrok-test, `decoder/test/ook_oregon/oregon_bthr968.output` (expected annotations of a v2.1 BTHR968 trace) | https://raw.githubusercontent.com/sigrokproject/sigrok-test/master/decoder/test/ook_oregon/oregon_bthr968.output | 68477276f4818db6 | fetched 2026-12-17 |
| SKT9.7 | sigrok-test, `decoder/test/ook/oregon_bthr968.bin_pulselen` (pulse lengths of the same trace) | https://raw.githubusercontent.com/sigrokproject/sigrok-test/master/decoder/test/ook/oregon_bthr968.bin_pulselen | 2128bdb6e375ff4f | fetched 2026-12-17 |
| SKT9.8 | sigrok-test, `decoder/test/ook/test.conf` | https://raw.githubusercontent.com/sigrokproject/sigrok-test/master/decoder/test/ook/test.conf | 93bc199fb2b05f26 | fetched 2026-12-17 |
| SKT9.9 | the pinned decoders, libsigrokdecode 71f4514: `ook/pd.py`, `ook_oregon/pd.py`, `ook_oregon/lists.py` | ~/.cache/keyer-sigrok/71f4514/ (pinned copy, not fetched) | 461c5a2482037967, 86e60ff62849ba4e, d6dcafa5fea86a93 | read 2026-12-17 |

Also fetched and not used: sigrok-test `ook_oregon/oregon_12s_d0.output`
(35f2982c), `ook_oregon/oregon_pcr800.output` (64816000), `ook/oregon_12s_d0.bin_pulselen`
(0170afc3); all three are v3 traces. Text extractions of the two PDFs
(pdftotext) are beside them in `fetch/`.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT9.1 | The radio is on-off keyed with Manchester coding; Keyer sends the baseband, high = RF on. | TASK line format; judge `copy_halves` | SKT9.1 p.1 | "The RF transmissions use on-off-keying (OOK) with Manchester coding" | hobbyist, decoder-checked |
| KT9.2 | Polarity: a bit's value is the RF state in the first half of its cell (0 = off-to-on mid-cell). | TASK; `copy_halves` | SKT9.1 p.1; SKT9.9 `ook` (`state` is the level of the pulse that ended) | "the bit value is equal to the RF signal state before the transition" | hobbyist, decoder-checked |
| KT9.3 | v2.1 and v3 bit rate 1024 Hz (half-bit 1/2048 s); measured sensors stay within a few tenths of a hertz. The decoder recovers the clock from the preamble and checks no rate; the 0.5 % tolerance is the judge's. | TASK rate; `HALF_HZ`, `RATE_TOL` | SKT9.1 p.1; SKT9.4 | "version 2.1 and 3.0 sensors use a bit rate of 1024Hz" | hobbyist (rate); tolerance judge's choice |
| KT9.4 | v2.1 sends each data bit twice, inverted copy first: 1 as "01", 0 as "10". | TASK; `copy_halves` | SKT9.1 p.1; SKT9.9 `oregon_v2` keeps bits `[1::2]` | "A one bit is sent as a “01” sequence and a zero bit" | hobbyist, decoder-checked |
| KT9.5 | v2.1 repeats the whole message once; the THGR122NX leaves about 10.9 ms between the copies. The decoder does not check either; the 10.0 to 12.5 ms window is the judge's. | TASK repetition; `COPY_GAP_MS` | SKT9.1 p.1-2 | "insert a gap (about 10.9 msec for the THGR122NX) between the two repetitions" | hobbyist; window judge's choice |
| KT9.6 | v2.1 preamble: 16 "1" bits (32 alternating bits on air). The decoder accepts 9 to 16 and refuses more (its sync search covers the first 40 on-air bits; measured on the model). | TASK preamble; `PREAMBLE`, selfcheck | SKT9.1 p.3; SKT9.9 `oregon()` | "16 bits (4 nibbles) for v2.1 sensors" | hobbyist; decoder window measured |
| KT9.7 | Sync nibble "0101" in order of transmission (hex A); in v2.1 it appears as "10011001". | TASK; `SYNC` | SKT9.1 p.3; SKT9.9 (`'10011001'`) | "A sync nibble (4-bits) which is “0101” in the order of transmission" | hobbyist, decoder-checked |
| KT9.8 | Nibbles are sent in message order, each least significant bit first. | TASK; `frame_bits` | SKT9.1 p.3; SKT9.9 `oregon_nibbles` reverses each nibble | "Since nibbles are sent LSB first" | hobbyist, decoder-checked |
| KT9.9 | Payload layout: sensor ID (4 nibbles), channel (1), rolling code (2), flags (1), data, checksum (2), post-amble. | TASK; `messages`, `compare` | SKT9.1 p.3 fig. 1; SKT9.9 `oregon_v3` | "Sensor ID (4) Channel (1) Rolling Code (2) Flags (1) Data (variable) Checksum (2)" | hobbyist, decoder-checked |
| KT9.10 | Checksum: 8-bit sum of the payload nibbles (sync excluded), sent low nibble first (example 1D20485C480882835: "35" is 0x53). | TASK checksum; `checksum` | SKT9.1 p.8, p.13 | "The 8-bit sum of nibbles 0..[n-5]" | hobbyist; decoder agrees for 1D20, EC40, 5D60 (KT9.11) |
| KT9.11 | The decoder computes the plain sum only for the IDs in `sensor_checksum` (1D20, 5D60, EC40); for other v2.1 IDs it subtracts 10, and it wraps a running sum above 255 by subtracting 255. The judge's checked sensors are those three, with sums below 256. | TASK note; `CHECKED`, `messages` | SKT9.9 `oregon_checksum`, `lists.py` | "checksum -= 10              # Subtract 10 from v2 checksums." | decoder (primary for sigrok); differs from KT9.10 |
| KT9.12 | IDs and lengths: 1D20 THGR122NX/THGN123N 17 nibbles with checksum, EC40 THN132N 14, 5D60 BTHR968 21. | TASK messages; `CHECKED` | SKT9.1 p.10-12; SKT9.9 `lists.py` | "1D20, F824, F8B4 17" | hobbyist, decoder-checked |
| KT9.13 | Channel is coded 1 << (ch - 1) on some sensors; flags bit 0x4 is battery low. | TASK (content only) | SKT9.1 p.8 | "Some sensors use the coding 1 << (ch – 1)" | hobbyist (the judge sends what it likes; not checked) |
| KT9.14 | The v2.1 post-amble (2 nibbles) looks like a CRC-8 with sensor-specific initial values; the decoder does not read it. Keyer sends none. | TASK framing | SKT9.2 p.40 | "Version 2.1 sensors appear to use different initial register values" | hobbyist |
| KT9.15 | Real v2.1 transmitters shorten RF-on pulses by about 96 us; the decoder's own v2.1 test trace has unshortened pulses (1000 to 1040 us and 520 us). Keyer sends unshortened pulses. | TASK; `RATE_TOL` | SKT9.1 p.2, p.4; SKT9.7 | "Pulses are shortened by about 138us for v3.0 sensors and 93us in v2.1" | hobbyist; SKT9.7 primary for the test trace |
| KT9.16 | sigrok decodes Oregon by stacking `ook` then `ook_oregon`, both with default options. | judge `STACK` | SKT9.5, SKT9.8 | "stack ook ook_oregon" | primary (sigrok-test) |
| KT9.17 | `ook` needs at least five preamble periods without an edge after a packet before it hands it on; its garbage filter wants 7 pulses within a factor of 5. | TASK gaps; `run` tail | SKT9.4; SKT9.9 `decode` | "leave at least five times the preamble period on the end of the signal" | primary (decoder), decoder-checked |
| KT9.18 | The decoder's author tested v2.1 only on virtual (generated) traces. | report doubts | SKT9.3 | "has only been tested on virtual v2.1 and real v3" | primary (sigrok wiki) |

## Tier 2 order T11: `max72xx` (MAX7219/MAX7221 over spi)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT11.1 | Maxim (Analog Devices) MAX7219/MAX7221 data sheet, "Serially Interfaced, 8-Digit LED Display Drivers", 19-4452 Rev 6, 8/21. analog.com did not answer curl (HTTP/2 stream INTERNAL_ERROR, then a 60 s timeout over HTTP/1.1), so this is the Internet Archive's unmodified (`id_`) copy of the analog.com URL, snapshot 2026-12-06 07:05:25 UTC. Served gzip-encoded; the hash is of the PDF after gunzip (the gzip as served: e51590f41ba79ad3) | https://www.analog.com/media/en/technical-documentation/data-sheets/max7219-max7221.pdf, via https://web.archive.org/web/20261206070525id_/https://www.analog.com/media/en/technical-documentation/data-sheets/max7219-max7221.pdf | 7585bd4469c4355e | fetched 2026-12-17 |
| SKT11.2 | sigrok `max72xx` decoder, `max72xx/pd.py` at the pinned commit 71f4514 (local copy from scripts/sigrok_decoders.sh) | ~/.cache/keyer-sigrok/71f4514/max72xx/pd.py | bb92c80f8aa10969 | read 2026-12-17 (pinned copy, not fetched this session) |
| SKT11.3 | sigrok `spi` decoder, `spi/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/spi/pd.py | ef9cac5098404dc1 | read 2026-12-17 (pinned copy, not fetched this session) |

Neither decoder names a reference document. SPI has no standard; the
MAX7219/MAX7221 data sheet is the definition of this interface.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT11.1 | DIN is shifted into a 16-bit shift register on each CLK rising edge | TASK.md wire format; judge `chip_words` | SKT11.1 p.5, pin 1 | "Data is loaded into the internal 16-bit shift register on CLK's rising edge." | verified |
| KT11.2 | The last 16 bits are latched on the rising edge of LOAD (MAX7219) / CS (MAX7221) | TASK.md wire format; judge `chip_words` | SKT11.1 p.5, pin 12 | "The last 16 bits of serial data are latched on LOAD's rising edge." | verified |
| KT11.3 | LOAD/CS must rise with or after the 16th CLK rise and before the next CLK rise | TASK.md rule 4; judge `timing_problems` R3/R4 | SKT11.1 p.6, Serial-Addressing Modes | "LOAD/CS must go high concurrently with or after the 16th rising clock edge" | verified |
| KT11.4 | D15 is sent first (MSB first); D11-D8 are the address, D7-D0 the data, D15-D12 don't care | TASK.md wire format | SKT11.1 p.6 and Table 1 | "The first received is D15, the most significant bit (MSB)." | verified |
| KT11.5 | Register addresses: No-op 0xX0, digits 0-7 at 0xX1-0xX8, Decode 0xX9, Intensity 0xXA, Scan limit 0xXB, Shutdown 0xXC, Display test 0xXF | TASK.md host interface; judge `ADDRS` | SKT11.1 Table 2 | "Table 2 lists the 14 addressable digit and control registers." | verified |
| KT11.6 | CLK at most 10 MHz: tCP >= 100 ns, tCH >= 50 ns, tCL >= 50 ns (minimums only; no maximum period is given) | TASK.md rate | SKT11.1 p.3, Timing Characteristics | "Serial-Clock Input. 10MHz maximum rate." | verified |
| KT11.7 | tCSS (CS/LOAD fall to CLK rise) >= 25 ns; tCSH (CLK rise to CS/LOAD rise) >= 0 ns | TASK.md rule 4 (the judge asks 2.5 us) | SKT11.1 p.3 | "CS Fall to SCLK Rise Setup Time tCSS 25 ns" | verified |
| KT11.8 | tDS (DIN setup) >= 25 ns; tDH (DIN hold) >= 0 ns | TASK.md rule 5 (the judge asks 1 us setup) | SKT11.1 p.3 | "DIN Setup Time tDS 25 ns" / "DIN Hold Time tDH 0 ns" | verified |
| KT11.9 | tLDCK (LOAD rise to next CLK rise, MAX7219) >= 50 ns; tCSW (minimum CS/LOAD high pulse) >= 50 ns | TASK.md rules 2, 3 (the judge asks 2.5 us) | SKT11.1 p.3 | "Minimum CS or LOAD Pulse tCSW 50 ns" | verified |
| KT11.10 | MAX7219 shifts on every CLK rise whatever LOAD is; MAX7221 only while CS is low | TASK.md rule 3 (CLK still while LOAD is high, so both parts see the same) | SKT11.1 p.6 | "For the MAX7221, CS must be low to clock data in or out." | verified |
| KT11.11 | DOUT repeats DIN 16.5 clocks later (falling-edge output) for daisy chains | TASK.md role (DOUT not used) | SKT11.1 p.5, pin 24 | "The data into DIN is valid at DOUT 16.5 clock cycles later." | verified |
| KT11.12 | sigrok `max72xx` reads two `spi` bytes per CS-low period (address, then data) with one chip; any other count is a warning; addresses outside 0x00-0x0C and 0x0F (including D15-D12 not 0) are "Unknown register" warnings | TASK.md host interface and judge; judge `ADDRS` | SKT11.2 `decode` | "'Unknown register %02X'" | verified (code) |
| KT11.13 | sigrok `max72xx` texts: "Digit N: XX" with N = the address 1-8 (the datasheet's digit N-1); "No-op"; "Decode: 0b..."; "Intensity: min/max/n" (low nibble); "Scan limit: 1+v"; "Shutdown: off" when v is not 0, else "on"; "Display test: on/off" | judge `expected_text` | SKT11.2 `registers`, `putdigit` | "'Digit %d: %02X' % (digit, value)" | verified (code) |
| KT11.14 | sigrok `spi` with CS samples MOSI only while CS is asserted, on the CLK edge of the mode (mode 0: rising), and restarts its bit count at every CS change; it warns if CS changes inside a word | TASK.md decoder options | SKT11.3 `find_clk_edge`, `handle_bit` | "'CS# was deasserted during this data word!'" | verified (code) |

## Tier 2 order T12: `rfm12` (HopeRF RFM12B over spi)

All copies are in `fetch/` beside this file, fetched 2026-12-17 with curl.
HopeRF's site (hoperf.com) answers but no longer serves the RFM12/RFM12B
pages or PDFs (404); Silicon Labs' current URL for the Si4421 datasheet
answers 403. The copies below are the Internet Archive's unmodified
(`id_`) captures of the vendors' own URLs.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT12.1 | HopeRF, RFM12B Universal ISM Band FSK Transceiver datasheet (41 pp.) | https://web.archive.org/web/20181123120129id_/http://www.hoperf.com:80/upload/rf/rfm12b.pdf | acc4f3c0978e7a55 | fetched 2026-12-17 |
| SKT12.2 | HopeRF, RFM12 datasheet (31 pp., 2011 PDF) | https://web.archive.org/web/20180417062024id_/http://www.hoperf.com:80/upload/rf/RFM12.pdf | 587598fd4cb12f87 | fetched 2026-12-17 |
| SKT12.3 | HopeRF, RF12B programming guide V1.2 (example C code) | https://web.archive.org/web/20180614054508id_/http://www.hoperf.com:80/upload/rf/RF12B_code.pdf | e1f51a917bcc6a3c | fetched 2026-12-17 |
| SKT12.4 | Silicon Labs, Si4421 Universal ISM Band FSK Transceiver datasheet | https://web.archive.org/web/20150501040358id_/http://www.silabs.com:80/Support%20Documents/TechnicalDocs/Si4421.pdf | 822f2d1b7216e064 | fetched 2026-12-17 |
| SKT12.5 | sigrok `rfm12` decoder, pinned commit 71f4514 (`rfm12/pd.py`) | local copy `~/.cache/keyer-sigrok/71f4514/rfm12/pd.py` (the repository's pinned decoders; not fetched by me) | ce4a9d8a02c39a20 | read 2026-12-17 |
| SKT12.6 | sigrok `spi` decoder, pinned commit 71f4514 (`spi/pd.py`) | local copy `~/.cache/keyer-sigrok/71f4514/spi/pd.py` | ef9cac5098404dc1 | read 2026-12-17 |

### Facts

Page numbers are the datasheet's own (SKT12.1). Where SKT12.2 and SKT12.4
were checked they say the same.

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT12.1 | SDI is taken on SCK's rising edge while nSEL is low; nSEL high resets the interface; MSB first; a command is 16 bits | TASK pins/framing; Module.update; spi stack cpol=0 cpha=0 msb-first | SKT12.1 p.13 (same SKT12.2, SKT12.4) | "Data bits on pin SDI are shifted into the device upon the rising edge" | verified |
| KT12.2 | SPI minimum times: tCH 25, tCL 25, tSS 10 (nSEL fall to SCK rise), tSH 10 (SCK fall to nSEL rise), tSHI 25, tDS 5, tDH 5, tOD 10 ns | spi_timing(); TASK timing | SKT12.1 p.13 table (same SKT12.4) | "Select setup time (nSEL falling edge to SCK rising edge) 10" | verified |
| KT12.3 | The status word is clocked out on SDO: first bit at nSEL fall, then one per SCK clock; order RGIT/FFIT, POR, RGUR/FFOV, WKUP, EXT, LBD, FFEM, RSSI/ATS, DQD, CRL, ATGL, OFFS(6), OFFS(3..0) | Module (SDO); TASK | SKT12.1 p.27 figure and p.13 timing diagram | "the status bits will be clocked out on the SDO pin as follows" | verified (bit order read from the figure) |
| KT12.4 | Status Read Command is 0000h; it is the only command starting with 0 | commands(); TASK | SKT12.1 p.27 | "The read command starts with a zero, whereas all other control commands start with a one" | verified |
| KT12.5 | Configuration Setting Command 80xxh: bit 7 el (TX register), bit 6 ef (FIFO), bits 5:4 band (01 = 433 MHz), bits 3:0 load capacitance 8.5 + 0.5 x pF | CFG_IDLE 8017h, CFG_TX 8097h | SKT12.1 p.15 | "Bit el enables the internal data register." | verified |
| KT12.6 | Power Management Command 82xxh, bits 7..0 er ebb et es ex eb ew dc; et starts the transmission if the TX register is enabled | PWR_IDLE 8209h, PWR_TX 8239h | SKT12.1 p.15 | "Switches on the PLL, the power amplifier, and starts the transmission" | verified |
| KT12.7 | Data Rate Command C6xxh: BR = 10000 / 29 / (R+1) / (1 + 7 cs) kbps | bit_ns(); RATE 06h and A3h | SKT12.1 p.17 (same SKT12.4) | "BR = 10000 / 29 / (R+1) / (1+cs · 7) [kbps]" | verified |
| KT12.8 | TX Configuration Control Command 98xxh: mp, m3..m0 (deviation (M+1) x 15 kHz), p2..p0 output power | TXCONF 9850h | SKT12.1 p.23 | "f out = f 0 + (-1)SIGN · (M + 1) · (15 kHz)" | verified |
| KT12.9 | Transmitter Register Write Command B8xxh writes 8 bits to the TX register; el must be set | B8xx writes | SKT12.1 p.24 | "the controller can write 8 bits (t7 to t0) to the transmitter data register" | verified |
| KT12.10 | TX sequence: el=1; TX register preloaded with AAAAh; et=1; when a byte is sent the register is ready (RGIT); write the next; a dummy byte at the end; et=0; el=0 | commands(), Module TX latch, on_air() | SKT12.1 p.30 | "The TX register automatically filled out with 0xAAAA, which can be used to generate preamble." | verified |
| KT12.11 | Transmitter turn-on time with the crystal running: 250 us (typical) | T_TX_ON_NS | SKT12.1 p.11 AC table (same SKT12.4) | "T tx_XTAL_ON Transmitter turn-on time ... 250 µs" | verified (typical, no min or max given) |
| KT12.12 | Default synchron pattern is 2DD4h (receiver FIFO fills after it) | SYNC in frame() | SKT12.1 p.20 (FIFO and Reset Mode, sp=0) and p.14 POR CED4h | "0 2Dh D4h 2DD4h" | verified |
| KT12.13 | Power-on defaults include Frequency A680h, Data Rate C623h, Synchron Pattern CED4h | TASK (no frequency command is sent) | SKT12.1 p.14 | "Frequency Setting Command A680h" | verified |
| KT12.14 | RGIT: TX register ready for the next byte; RGUR: TX register under run or overwrite | Module errors | SKT12.1 p.27 table | "TX register under run, register over write" | verified |
| KT12.15 | The vendor's own TX example writes AA AA AA 2D D4, the data, an 8-bit sum, and a dummy AA | frame() (the judge's framing follows it, with a length byte added) | SKT12.3 pp.13-14 | "WriteFSKbyte( ChkSum ); WriteFSKbyte( 0xAA );" | verified (example code, not a specification) |
| KT12.16 | The vendor example polls RGIT with a 1-clock nSEL low period reading SDO | report.md only (not allowed by the judge: the decoder needs 16-bit commands) | SKT12.3 p.16 | "if(SDO) //Polling SDO" | verified |
| KT12.17 | The RFM12B accepts at most 172 kbps through the TX register | TASK (rates used are far below) | SKT12.1 p.11 | "FSK bit rate Via internal TX data register 172 kbps" | verified |
| KT12.18 | sigrok `rfm12` pairs `spi` DATA bytes into 16-bit commands regardless of CS; the Frequency Setting (Axxx) and Synchron Pattern (CExx) handlers raise Python exceptions at this commit (cmd[2], undefined `pattern`) | TASK (do not send A/CE commands); report.md | SKT12.5 lines 159-161, 263-268, 497-505 | "f = ((cmd[1] & 0xF) << 8) + cmd[2]" | verified by running sigrok-cli (IndexError) |
| KT12.19 | sigrok `rfm12` prints the Transceiver deviation as 15 x M kHz, not (M+1) x 15 | report.md only | SKT12.5 handle_transceiver_control_cmd | "'FSK frequency delta: %dkHz' % (15 * ((cmd[1] & 0xF0) >> 4))" | verified |

## Tier 2 order T13: `onewire_network` (1-Wire network layer over onewire_link)

analog.com did not answer curl in this session (HTTP/2 INTERNAL_ERROR, then a
40 s timeout over HTTP/1.1, 2026-12-17), so the three application notes were
read from the Internet Archive's unmodified (`id_`) captures of their
analog.com URLs. AN937's analog.com file name is `book-of-ibuttonreg-standards.pdf`
(found with the Archive's CDX index); its bytes equal the Maxim-era copy that
order 7 fetched (SK7.3, same sha256 prefix). Text extractions (`pdftotext
-layout`, HTML stripped) are beside the originals in `fetch/`. AN937 page
numbers are the book's own ("081297 NN/151").

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT13.1 | Maxim/Analog Devices Application Note 937, "Book of iButton Standards" (1997, 151 pp.) | https://www.analog.com/media/en/technical-documentation/tech-articles/book-of-ibuttonreg-standards.pdf, read from https://web.archive.org/web/20250515165753id_/ (same URL) | 0411151f4c64da0f | fetched 2026-12-17 |
| SKT13.2 | Application Note 187, "1-Wire Search Algorithm" (Mar 28, 2002), PDF | https://www.analog.com/media/en/technical-documentation/app-notes/1wire-search-algorithm.pdf, read from https://web.archive.org/web/20261013042005id_/ (same URL) | f66906e79bc89cf9 | fetched 2026-12-17 |
| SKT13.3 | Application Note 187, HTML page | https://www.analog.com/en/resources/app-notes/1wire-search-algorithm.html, read from https://web.archive.org/web/20260611194436id_/ (same URL) | d33e0e250affc3d6 | fetched 2026-12-17 |
| SKT13.4 | Application Note 126, "1-Wire Communication Through Software" (May 30, 2002), HTML page (gzip as served) | https://www.analog.com/en/resources/technical-articles/1wire-communication-through-software.html, read from https://web.archive.org/web/20261214043420id_/ (same URL) | 9420930577b6fb57 | fetched 2026-12-17 |
| SKT13.5 | sigrok-test, `decoder/test/onewire_network/test.conf` | https://raw.githubusercontent.com/sigrokproject/sigrok-test/master/decoder/test/onewire_network/test.conf | 47b0c73f2ccaa2ac | fetched 2026-12-17 |
| SKT13.6 | sigrok-test, `onewire_network/2xds18b20.output` (expected annotations: three Search ROM passes, a Match ROM, data) | https://raw.githubusercontent.com/sigrokproject/sigrok-test/master/decoder/test/onewire_network/2xds18b20.output | 1acd862f74466875 | fetched 2026-12-17 |
| SKT13.7 | the pinned decoders, libsigrokdecode 71f4514: `onewire_link/pd.py`, `onewire_network/pd.py` | ~/.cache/keyer-sigrok/71f4514/ (pinned copy, not fetched) | 2ee6b9501aeb015e, b548b598c0bda4e0 | read 2026-12-17 |

Also fetched and not used: sigrok-test `onewire_network/owdir.output`
(bcd2a978140171a4). The sigrok wiki has no page for `onewire_network`
(fetched, empty, deleted).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT13.1 | The port is open drain with a pull-up; the bus idles high and only the master starts a low. | TASK pin, link layer; judge `Bus` (drove-high check) | SKT13.4 Introduction | "its output is open-drain, and there is a weak pullup on the line" | verified |
| KT13.2 | Reset: low at least 480 us; tRSTL + rise time under 960 us. | TASK timing (485 to 955); `RSTL` | SKT13.1 p.38 fig. 4-4 | "tRSTL + tR should always be less than 960 µs" | verified |
| KT13.3 | After the reset, tRSTH of at least 480 us (includes recovery), no other traffic during it. | TASK (490); `RSTH` | SKT13.1 p.38 | "During tRSTH, no other communication on the 1–Wire line is allowed." | verified |
| KT13.4 | Standard write slots: 60 < tSLOT < 120, 1 < tLOW1 < 15, 60 < tLOW0 < tSLOT, 1 us < tREC with no upper bound; the device samples 15 to 60 us after the fall. | TASK timing; `LOW1`, `LOW0`, `SLOT`, `REC`, `READ1`, `READ0` | SKT13.1 p.36-37 figs. 4-1, 4-2 | "60 µs < tSLOT < 120 µs ... 1 µs < tLOW1 < 15 µs" | verified |
| KT13.5 | Read slot: 1 < tLOWR < 15 us; a 0 is valid for tRDV = 15 us (2 us overdrive), released 0 to 45 us later (0 to 4); the master samples as close to 15 us as it can. | TASK link layer; `HOLD0` | SKT13.1 p.37 fig. 4-3 | "the master should sample as close to 15 µs after the synchronization edge" | verified |
| KT13.6 | Presence: 15 < tPDH < 60, 60 < tPDL < 240 us, nominal 30 and 120; the judge's devices use the nominal values. | TASK presence; `PDH`, `PDL` | SKT13.1 p.38 | "The nominal values are 30 µs for tPDH and 120 µs for tPDL." | verified |
| KT13.7 | Overdrive: 6 < tSLOT < 16, 1 < tLOW1 < 2, 6 < tLOW0 < tSLOT, 1 < tLOWR < 2, tRDV 2 us; the time base is 10 times faster, so the sampling window becomes 1.5 to 6 us (the judge takes 2 to 6, tLOW1 max 2). | TASK timing; `LOW1[OD]`, `LOW0[OD]`, `READ0[OD]` | SKT13.1 p.36-39 | "speeds up the internal time base of an iButton by the factor of 10" | verified (window derived) |
| KT13.8 | AN126 recommended master timing (us), standard/overdrive: A 6/1.0, B 64/7.5, C 60/7.5, D 10/2.5, E 9/1.0, F 55/7, H 480/70, I 70/8.5, J 410/40. | TASK AN126 line; judge `NOMINAL` | SKT13.4 table 2 | "Drive bus low, delay A Release bus, delay E Sample bus" | verified |
| KT13.9 | Overdrive Skip ROM 3Ch and Overdrive Match ROM 69h: the command byte is at normal speed, everything after it at overdrive; a regular-length reset returns every device to regular speed. | TASK link and host interface; `Bus` (`od` after 3C/69), `expected` | SKT13.1 p.47, p.55; SKT13.4 `OWOverdriveSkip` | "The first transmission of the ROM command itself takes place at the ”normal” speed" | verified |
| KT13.10 | Bits go least significant first; multi-byte numbers least significant byte first. | TASK; `Device.bits`, `wbyte` | SKT13.1 p.50 | "The least significant bit of a byte or character is always the first" | verified |
| KT13.11 | A ROM is family code (first), 48-bit serial number, CRC byte (last); Read ROM sends it in that order. | TASK network layer; `rom_bytes`, `make_rom` | SKT13.1 p.50, p.127 | "starting with family code, followed by the serial number and the CRC byte" | verified |
| KT13.12 | ROM CRC-8: polynomial X8 + X5 + X4 + 1, register cleared first, LSB first; 02 1C B8 01 00 00 00 gives A2, and shifting in the CRC leaves 0. | TASK CRC; `crc8`, selfcheck_crc | SKT13.1 p.49, p.127-128 | "The shift register circuit is always reset to 0's at the start" | verified |
| KT13.13 | ROM commands: Read ROM 33h, Match ROM 55h, Skip ROM CCh, Search ROM F0h, Conditional Search ECh (alarm). | TASK; `NAMES`, `Device` | SKT13.1 p.47, p.50, p.76; SKT13.2 p.2 | "The alarm or conditional search command (EC hex) performs a search" | verified |
| KT13.14 | Search: per bit the devices send the bit, then its complement (wired AND), then the master writes a direction; a device whose bit differs waits for the next reset. | TASK search; `Device.tx`, `_dev_slot` | SKT13.1 p.51; SKT13.2 table 2 | "Each stage of selection consists of two Read time slots and one Write time slot." | verified |
| KT13.15 | Bit/complement 00 discrepancy, 01 all 0, 10 all 1, 11 no device. | TASK; `py_master` | SKT13.2 table 1 | "There are both 0s and 1s in the current bit position" | verified |
| KT13.16 | AN187: each pass starts with reset and the search command; at a discrepancy take 0 on the first pass; later passes repeat the earlier bit below LastDiscrepancy, take 1 at it, 0 above; LastDiscrepancy = last zero; done when it is 0. | TASK search; `an187`, `py_master` | SKT13.2 p.1-3, table 3, `OWSearch` | "when there is a discrepancy (bit/complement = 0/0), the '0' path is taken" | verified |
| KT13.17 | With several devices on the bus Read ROM gives no valid ROM; the judge runs Read ROM on a one-device bus. | scenario "single"; report | SKT13.1 p.50 | "If several iButtons are connected, no reading will provide a matching CRC–byte." | verified |
| KT13.18 | Match ROM: the master sends the 64 ROM bits after the command; non-matching devices stay idle until a reset. | TASK; `Device` "match" | SKT13.1 p.51 | "requires the ROM contents of the desired device to be sent by the master" | verified |
| KT13.19 | The pinned `onewire_link`: low >= 480 us is a reset (warns over 960); a slot low under 15 us (2 overdrive) is 1, under 120 (16) is 0, else "Erroneous signal"; warnings for low < 1, fall < 60 (6) after a slot's fall, high < 1 before a fall, PDH < 15, PDL outside 60 to 240, a fall within 480 us of the reset release; a first byte 3C/69 after a presence switches it to overdrive, a regular reset back. A slot at exactly 480 us after the release loses its bit (the judge's model at RH = 480 decodes 0x78; 481 decodes); exact 480 us reset low, 60 us write-0, 6 us overdrive spacing tried. | TASK limits (margins); `RSTL`, `RSTH`, `SLOT`, `decoded` | SKT13.7 `onewire_link/pd.py` `timing`, `decode()`; trials 2026-12-17 | "if self.matched[0] and not self.matched[1]:" | verified (source and trial) |
| KT13.20 | The pinned `onewire_network` resets on RESET/PRESENCE, collects 8 bits as the ROM command, then 64 bits (Read/Match/Overdrive Match) or 64 triplets keeping the third bit (Search, Conditional search), and bytes as `Data`; it checks no CRC and does not tell reads from writes. Texts: `Reset/presence: true`, `ROM command: 0x%02x '<name>'`, `ROM: 0x%016x`, `Data: 0x%02x`. | TASK pass condition; `expected`, `decoded` | SKT13.7 `onewire_network/pd.py`; SKT13.6 | "'ROM: 0x%016x' % self.rom" | verified (source; sigrok-test output agrees) |
| KT13.21 | sigrok stacks `onewire_link` (channel owr) then `onewire_network`, default options. | judge `STACK` | SKT13.5 | "stack onewire_link onewire_network" | verified |
| KT13.22 | The judge's devices hold a 0 until 16 us (standard) or 3 us (overdrive) after the master's fall: within tRDV + tRELEASE (KT13.5), and past the decoder's 15 / 2 us. | TASK table; `HOLD0` | KT13.5, KT13.19 | (judge's choice) | judge's choice |

## Tier 2 order T14: `ds243x` (DS2432 over onewire_network and onewire_link)

All fetched 2026-12-17 with curl into `fetch/`. analog.com did not answer
curl (HTTP/2 stream reset, then a 60 s timeout over HTTP/1.1), so the two
analog.com data sheets are the Internet Archive's unmodified (`id_`)
copies of the analog.com URLs. The current analog.com DS2432 data sheet is
the ABRIDGED one: it leaves out the family code, the memory and SHA-1
function commands and the CRC-16 rules ("refer to the full version"). The
full data sheet (Dallas, preliminary, 30 pages) was fetched from the
Internet Archive's 2005 copy of Maxim's own URL (SKT14.3); it is older than
SKT14.1, and where the two differ the newer one is used (KT14.12).

### Sources

| id | document | URL | sha256 (first 16) | fetched |
|---|---|---|---|---|
| SKT14.1 | DS2432 1Kb Protected 1-Wire EEPROM with SHA-1 Engine, ABRIDGED data sheet, 219-0003 Rev 9/12 (17 pages) | https://www.analog.com/media/en/technical-documentation/data-sheets/ds2432.pdf via https://web.archive.org/web/20250410212832id_/ | 0c73243281ec732f | fetched 2026-12-17 |
| SKT14.2 | DS2433 4Kb 1-Wire EEPROM data sheet, 19-5581 10/10 (23 pages, "not recommended for new designs") | https://www.analog.com/media/en/technical-documentation/data-sheets/ds2433.pdf via https://web.archive.org/web/20250715062225id_/ | 4d5ce5d9f63e48c8 | fetched 2026-12-17 |
| SKT14.3 | DS2432 full data sheet, PRELIMINARY (Dallas Semiconductor, 30 pages) | http://pdfserv.maxim-ic.com/en/ds/DS2432.pdf via https://web.archive.org/web/20051214024615id_/ | a0e0e2f76033cf99 | fetched 2026-12-17 |
| SKT14.4 | sigrok decoders at the pinned commit 71f4514: ds243x/pd.py, onewire_network/pd.py, onewire_link/pd.py | ~/.cache/keyer-sigrok/71f4514/ (scripts/sigrok_decoders.sh) | ae6be87982c8ad5d, b548b598c0bda4e0, 2ee6b9501aeb015e | read 2026-12-17 (local pin, not fetched) |

The decoders cite no other reference. Maxim AN27 (CRC) and AN126 (1-Wire in
software) were not needed: the data sheets state the CRCs and the timing.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT14.1 | DS2432 family code 33h; DS2433 23h | TASK host interface; judge FAMILY | SKT14.3 Fig. 3; SKT14.2 | "8-Bit Family Code (33h)"; "an 8-bit Family Code (23h)" | verified |
| KT14.2 | ROM = family code, 48-bit serial, CRC-8 of the first 56 bits, family code sent first | TASK Match ROM; judge plan() | SKT14.1 | "The last eight bits are a CRC of the first 56 bits." | verified |
| KT14.3 | All data, CRCs included, travel least significant bit first; so a 16-bit CRC goes low byte first | TASK framing; judge _rx/_tx, crc16_inv | SKT14.1, SKT14.3 | "All data is read and written least significant bit first." | verified (byte order inferred from it) |
| KT14.4 | CRC-8 X^8+X^5+X^4+1, register cleared, LSB of the family code first, sent true (not inverted) | TASK Match ROM; judge crc8() | SKT14.1 | "The shift register bits are initialized to zero." | verified |
| KT14.5 | ROM commands: Read ROM 33h, Match ROM 55h (64-bit number follows), Skip ROM CCh | TASK host interface | SKT14.1 | "Read ROM [33h]" / "Match ROM [55h]" / "Skip ROM [CCh]" | verified |
| KT14.6 | Open-drain line with pull-up; idle high | TASK pins | SKT14.1 | "The idle state for the 1-Wire bus is high." | verified |
| KT14.7 | Reset: tRSTL 480 us min, should be at most 960 us; tRSTH 480 us min | TASK timing; judge RSTL, RSTH | SKT14.1 table and note 11 | "should be restricted to a maximum of 960µs" | verified |
| KT14.8 | Presence: tPDHIGH 15 to 60 us after the rise, tPDLOW 60 to 240 us | TASK timing (presence sample 60 to 75 us); judge PDH, PDL | SKT14.1 | "waits (tPDH, 15-60 µs at regular speed" | verified |
| KT14.9 | Regular speed: tSLOT 60..120, tLOW1 1..15, tLOW0 60..120, tLOWR 1..15, tRDV 15, tRELEASE 0..45, tREC 5 us min | TASK timing; judge LOW_SHORT, LOW_LONG, SLOT, REC, HOLD | SKT14.1 AC table | "Recovery Time tREC 5" (table row) | verified |
| KT14.10 | The device samples a write slot in a window 15 to 60 us after the falling edge | TASK timing; judge SAMPLE | SKT14.1 Fig. 11 | "DS2432 Sampling Window" (15 µs ... 60 µs) | verified |
| KT14.11 | The master samples a read slot as close as possible to, without exceeding, tRDV (15 us) | TASK timing; judge HOLD 16 us | SKT14.1 note 8 | "as close as possible to the end time of the tRDV period" | verified |
| KT14.12 | tREC min was 1 us in the 2005 sheet and became 5 us in revision 2/10 | TASK timing (5 us) | SKT14.1 revision history; SKT14.3 | "tRECMIN changed from 1µs to 5µs (regular" | verified (newer value used) |
| KT14.13 | A line held low more than 120 us may reset devices | TASK timing (write-0 below 120) | SKT14.1 | "more than 120 µs (regular speed), one or more devices" | verified |
| KT14.14 | Write Scratchpad 0Fh: TA1, TA2, then 8 data bytes; TA1 bits 2:0 forced to 0; target above 90h not executed; with the scratchpad full the master reads the inverted CRC-16 of command, TA1, TA2 and data | TASK commands; judge session() | SKT14.3 | "the master may send 16 read time slots and will receive the CRC" | verified |
| KT14.15 | CRC-16 X^16+X^15+X^2+1, generator cleared first, always sent inverted | TASK commands; judge crc16_inv() | SKT14.3 CRC GENERATION | "the 16-bit CRC is always returned or sent in the complemented (inverted) form." | verified |
| KT14.16 | E/S: bits 2:0 read 1, bits 3, 4, 6 read 1, bit 5 PF, bit 7 AA; a valid write clears PF and AA (E/S = 5Fh) | judge session(), messages() | SKT14.1 Fig. 6 | "Bits 3, 4 and 6 have no function; they always read 1." | verified |
| KT14.17 | Read Scratchpad AAh: TA1, TA2, E/S, 8 data bytes, inverted CRC-16 of command, TA, E/S and data | TASK commands | SKT14.3 | "The master should read through the end of the scratchpad" | verified |
| KT14.18 | Load First Secret 5Ah: TA1 TA2 E/S as authorization (scratchpad written at 0080h); 10 ms max; then alternating 1s and 0s until reset | TASK commands and waits | SKT14.3 | "The device-internal data transfer takes 10 ms maximum" | verified |
| KT14.19 | Compute Next Secret 33h: TA1 TA2 (a page, 0000h to 007Fh); SHA-1 within 2.0 ms, then replacing the secret takes max 10 ms (12 ms used); scratchpad filled with AAh; then alternating pattern | TASK commands and waits | SKT14.3 | "within 2.0 ms compute a new secret" / "Replacing the secret takes maximum 10 ms." | verified (the sum of the two is the judge's reading) |
| KT14.20 | Copy Scratchpad 55h: TA1 TA2 E/S, then the master's 160-bit MAC; master waits 10 ms; alternating pattern on success, all zeros on failure; the MAC needs the secret and SHA-1, possibly from a coprocessor | TASK commands; report (SHA-1) | SKT14.3 | "Now the master waits for 10 ms" / "use a DS1963S as a coprocessor" | verified |
| KT14.21 | Read Authenticated Page A5h: TA1 TA2; data to the end of the page, FFh, inverted CRC-16; master waits 2.0 ms; 20-byte MAC, its inverted CRC-16; then alternating pattern | TASK commands and waits | SKT14.3 | "Immediately after the CRC is received the master waits for 2.0 ms" | verified |
| KT14.22 | Read Memory F0h: TA1 TA2, then data from the target address up to 0097h, then 1s; the secret reads FFh | TASK commands; judge read() | SKT14.3 | "attempts to read the secret will result in FFh-bytes" | verified |
| KT14.23 | Write Scratchpad CRC: one passage says TA1 as sent, another says TA1 with T2:T0 = 0 | TASK (the host sends T2:T0 = 0, so both agree) | SKT14.3 | "the CRC is calculated based on the actual target address sent" | verified (conflict avoided) |
| KT14.24 | The DS2432's MAC algorithm (SHA-1 inputs, Tables 2 to 4) | not used: the judge's MACs are stand-ins | SKT14.3 | - | not used |
| KT14.25 | DS2433 memory commands 0Fh, AAh, 55h, F0h; Write Scratchpad CRC only when the 32-byte scratchpad's ending offset is 1Fh; Read Scratchpad has no CRC | report (why the judge's bus holds a DS2432 only) | SKT14.2 | "if the ending offset is 11111b, the master may send 16 read time slots" | verified |

### Decoder behaviour the sheet relies on (SKT14.4, pinned source)

| id | behaviour | used at |
|---|---|---|
| KT14.D1 | onewire_link: a low of 480 us or more is a reset (more than 960 us: warning); below 120 us a slot, a 1 if shorter than 15 us, a warning if shorter than 1 us; 120 to 480 us is an error | TASK timing |
| KT14.D2 | onewire_link: a presence pulse must start within 60 us of the rise (warning before 15 us) and last 60 to 240 us; no falling edge until 480 us after the reset's rise, and that 480 us point counts as a rise for the 1 us recovery check | TASK timing (485 us) |
| KT14.D3 | onewire_link: a falling edge less than 60 us after the slot's falling edge is a warning ("Slot too short") and the bit is dropped | TASK timing |
| KT14.D4 | onewire_network: after a reset, 8 bits of ROM command; 55h and 33h then take 64 bits of ROM (LSB first), CCh goes straight to bytes | TASK host interface |
| KT14.D5 | ds243x: the ROM's low byte chooses the command names (33h DS2432, 23h DS2433); after Skip ROM the last family stays; fixed byte counts per command (Write Scratchpad 8 data + CRC, Read Authenticated Page 32 data, FFh, CRC, MAC, CRC); it checks the CRC-16s, not the MACs | judge ann_texts(); TASK (page-aligned A5h) |
| KT14.D6 | sigrok-cli reads the VCD at the harness's resolution (10 ns for these runs), so a pulse exactly at a decoder threshold can land on either side | TASK timing (0.1 us and 1 us margins) |

## Tier 2 order T15: `nunchuk` (Wii Nunchuk over i2c)

Nintendo never published the Nunchuk's protocol. The device facts rest on
hobbyist reverse engineering (WiiBrew, todbot) and are marked `hobbyist`:
they are not verified against a primary source, and for what the judge
checks, sigrok's decoder at the pinned commit is the primary source (it
defines what `nunchuk` expects). The bus facts come from NXP's I2C-bus
specification, which is primary.

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SKT15.1 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021 (PDF) | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f…` (byte-identical to repo FACTS S8) | cited as FACTS S8's copy: the judge writer's own fetch on 2026-12-17 got it with a browser user agent after plain curl got a 404, which the factory now forbids (FACTORY template), so that fetch is not relied on |
| SKT15.2 | WiiBrew, "Wiimote/Extension Controllers/Nunchuck" (hobbyist wiki; cited by the decoder) | <http://wiibrew.org/wiki/Wiimote/Extension_Controllers/Nunchuck> | `4fda9ca4…` | fetched 2026-12-17 |
| SKT15.3 | WiiBrew, "Wiimote/Extension Controllers" (hobbyist wiki) | <https://wiibrew.org/wiki/Wiimote/Extension_Controllers> | `47c841ac…` | fetched 2026-12-17 |
| SKT15.4 | todbot blog, "WiiChuck: Wii Nunchuck Adapter Available", 2008-02-18 (hobbyist; cited by the decoder) | <https://todbot.com/blog/2008/02/18/wiichuck-wii-nunchuck-adapter-available/> | `58220c55…` | fetched 2026-12-17 |
| SKT15.5 | SparkFun product 9281 (cited by the decoder) | <https://www.sparkfun.com/products/9281> | `4140371d…` (a 404 page) | fetched 2026-12-17; page gone, not used |
| SKT15.6 | sigrok libsigrokdecode `nunchuk/pd.py` at commit 71f4514 | local `~/.cache/keyer-sigrok/71f4514/nunchuk/pd.py` | `61144916…` | read 2026-12-17 |
| SKT15.7 | sigrok libsigrokdecode `i2c/pd.py` at commit 71f4514 | local `~/.cache/keyer-sigrok/71f4514/i2c/pd.py` | `b6899137…` | read 2026-12-17 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT15.1 | The Nunchuk is an I2C target at 7-bit address 0x52 | TASK role; judge `ADDR` | SKT15.3 | "the 7-bit I2C address is 0x52" | hobbyist |
| KT15.2 | Report: 6 bytes, SX, SY, AX[9:2], AY[9:2], AZ[9:2], then AZ[1:0] AY[1:0] AX[1:0] BC BZ (bits 7..0) | TASK host interface; judge `expect_read` | SKT15.2; SKT15.6 `handle_reg_0x00`..`0x05` | "The Nunchuk reports its information as 6 bytes of data" | hobbyist; layout verified in the decoder |
| KT15.3 | The Wii Remote talks to extensions at 400 kHz Fast-mode I2C | TASK rate; judge `FAST` | SKT15.3 | "The peripheral Protocol is 400kHz \"fast\" I2C, with slave address 0x52" | hobbyist |
| KT15.4 | BC and BZ are 0 when the button is pressed | TASK; judge `expect_read` | SKT15.2; SKT15.6 | "BC and BZ are the state of the C and Z buttons (0=pressed)" | hobbyist; verified in the decoder |
| KT15.5 | sigrok accepts exactly the write 0x40 0x00 as the init; any other write to the target is a warning | TASK traffic; judge `INIT`, decode runs | SKT15.6 `output_init_seq` | "Unknown init sequence (expected: 0x40 0x00)" | verified (decoder) |
| KT15.6 | The old init (0x00 to register 0x40) leaves the report encrypted; the decoder does not decrypt | TASK host interface (bytes sent as given) | SKT15.3; SKT15.6 | "With this method you must decrypt the extension bytes to read them." | hobbyist |
| KT15.7 | The newer init writes 0x55 to register 0xF0, then 0x00 to 0xFB | TASK timing run | SKT15.3; SKT15.2 | "writing 0x55 to 0x(4)A400F0, then writing 0x00 to 0x(4)A400FB" | hobbyist |
| KT15.8 | Hosts write 0x00 before reading 6 bytes; sigrok warns on that one-byte write | TASK traffic (timing run only) | SKT15.2; SKT15.6 | "Init sequence was %d bytes long (2 expected)" | hobbyist; warning verified |
| KT15.9 | The decoder's register counter is not reset at STOP (`reg = 0` then `reg += 1`), so only the first read after the decoder starts is labelled SX..BZ | judge `decode_all` (one decode per transaction); report | SKT15.6 `handle_reg_0x05`, `decode` | "self.reg = 0x00" | verified (decoder, and on the judge's waveform) |
| KT15.10 | The decoder does not check the target address: any read or write enters its state machine | TASK traffic (other addresses only in the timing run) | SKT15.6 `decode` | "elif cmd == 'ADDRESS WRITE':" | verified (decoder) |
| KT15.11 | START: SDA falls while SCL is high; STOP: SDA rises while SCL is high | TASK lower layer; judge `build`, `split` | SKT15.1 3.1.4; SKT15.7 | "A HIGH to LOW transition on the SDA line while SCL is HIGH" | verified |
| KT15.12 | SDA is stable while SCL is high and changes only while SCL is low | TASK timing rule 1 | SKT15.1 3.1.3 | "can only change when the clock signal on the SCL line is LOW" | verified |
| KT15.13 | Bytes are 8 bits, most significant bit first, each followed by an acknowledge bit | TASK lower layer | SKT15.1 3.1.5 | "Data is transferred with the Most Significant Bit (MSB) first" | verified |
| KT15.14 | ACK: the receiver pulls SDA low through the ninth clock; SDA high is NACK; a controller-receiver NACKs the last byte | TASK lower layer | SKT15.1 3.1.6 | "When SDA remains HIGH during this ninth clock pulse" | verified |
| KT15.15 | First byte: 7-bit address then R/W, 0 = write, 1 = read | TASK lower layer | SKT15.1 3.1.10 | "This address is seven bits long followed by an eighth bit" | verified |
| KT15.16 | With no target at the address nobody acknowledges | TASK rule (other addresses) | SKT15.1 3.1.6 | "No receiver is present on the bus with the transmitted address" | verified |
| KT15.17 | Lines are open drain with pull-ups (wired AND), high when the bus is free | TASK pins | SKT15.1 3.1.1 | "must have an open-drain or open-collector to perform the wired-AND function" | verified |
| KT15.18 | Fast-mode minimums: fSCL 0-400 kHz, tLOW 1.3 us, tHIGH 0.6 us, tHD;STA 0.6 us, tSU;STO 0.6 us, tBUF 1.3 us, tSU;DAT 100 ns, tHD;DAT 0 | TASK rate; judge `FAST` | SKT15.1 Table 11 | "tLOW LOW period of the SCL clock 4.7 - 1.3" | verified |
| KT15.19 | Data valid time tVD;DAT and tVD;ACK, SCL low to SDA output: at most 0.9 us (Fast-mode), 3.45 us (Standard-mode) | TASK timing rule 1; judge `timing_faults` | SKT15.1 Table 11 and notes 10, 11 | "time for data signal from SCL LOW to SDA output" | verified |
| KT15.20 | Standard-mode minimums: fSCL 0-100 kHz, tLOW 4.7 us, tHIGH 4.0 us, tHD;STA 4.0 us, tSU;STO 4.0 us, tBUF 4.7 us | TASK RTL/bench run; judge `STD` | SKT15.1 Table 11 | "fSCL SCL clock frequency 0 100" | verified |
| KT15.21 | Any device may run at a lower bus speed; Fast-mode devices work in 0-100 kbit/s systems | TASK (the RTL/bench run at 100 kHz) | SKT15.1 section 5 | "any device may be operated at a lower bus speed" | verified |
| KT15.22 | A target may hold SCL low (clock stretching) | TASK (not used: the judge's controller does not wait) | SKT15.1 3.1.5 | "it can hold the clock line SCL LOW" | verified |
| KT15.23 | sigrok's i2c samples SDA on SCL rising and shows the address shifted ("Address read: 52") | judge `expect_read`, `expect_init` | SKT15.7 `decode`, option `address_format` default `shifted` | "Wait for a data bit: SCL = rising." | verified (decoder) |
| KT15.24 | The Wii Remote's expansion port is an I2C connection | report (context) | SKT15.4 | "the expansion port on the bottom of the Wii remote is an I2C" | hobbyist |

## Tier 2 order T16: `adf435x` (Analog Devices ADF4350/ADF4351 over spi)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT16.1 | Analog Devices, ADF4350 data sheet, Rev. B (5/16), 34 pages | https://www.analog.com/media/en/technical-documentation/data-sheets/ADF4350.pdf (analog.com timed out from curl, HTTP/2 error then no answer over HTTP/1.1; copy taken from the Internet Archive's unmodified capture https://web.archive.org/web/20261005183401id_/https://www.analog.com/media/en/technical-documentation/data-sheets/ADF4350.pdf, served gzip-wrapped and unwrapped here) | `1b84903fa821` (PDF); `22c2ce09bdf3` (as served, gzip) | fetched 2026-12-17 |
| SKT16.2 | Analog Devices, ADF4351 data sheet, Rev. B, 30 pages | https://www.analog.com/media/en/technical-documentation/data-sheets/ADF4351.pdf (same: Internet Archive capture https://web.archive.org/web/20261205224502id_/https://www.analog.com/media/en/technical-documentation/data-sheets/adf4351.pdf) | `32ce8cd172cb` (PDF); `0c1e502cfe2b` (as served, gzip) | fetched 2026-12-17 |
| SKT16.3 | sigrok decoders `adf435x` and `spi` at the pinned commit 71f4514 (`~/.cache/keyer-sigrok/71f4514/`, fetched by `scripts/sigrok_decoders.sh`, not by this session) | adf435x/pd.py, spi/pd.py | adf435x `9ae040d3c385`, spi `ef9cac509840` | read 2026-12-17 (local pinned copy) |

The two data sheet URLs are the ones the decoder's own `__init__.py`
names. Both PDFs and their text (`pdftotext -layout`) are in `fetch/`;
the timing diagram (ADF4350 page 5) and the register summaries (ADF4350
page 14, ADF4351 page 15) were read from rendered pages (`fetch/p-05.png`,
`fetch/p-14.png`, `fetch/q-15.png`).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT16.1 | The chip shifts DATA into a 32-bit shift register on each rising CLK edge (SPI mode 0 for the master: CLK idles low, data valid at the rising edge). | TASK.md Wire; judge STACK cpol=0 cpha=0 | SKT16.1 Table 4 pin 1; SKT16.2 Table 4 | "Data is clocked into the 32-bit shift register on the CLK rising edge." | verified |
| KT16.2 | Data goes MSB first (DB31 first); the three LSBs are the control bits. | TASK.md Wire, Host; judge bitorder=msb-first, to_bytes | SKT16.1 Table 4 pin 2; SKT16.2 Table 4 | "The serial data is loaded MSB first with the three LSBs as the control bits." | verified |
| KT16.3 | The rising edge of LE moves the shift register into the register the control bits select. | TASK.md Wire; judge (LE is spi's CS#, active low: a transfer ends when LE rises) | SKT16.1 Table 4 pin 3, Input Shift Registers; SKT16.2 | "When LE goes high, the data stored in the shift register is loaded" | verified |
| KT16.4 | Control bits C3 C2 C1: 000 = R0, 001 = R1, 010 = R2, 011 = R3, 100 = R4, 101 = R5 (six registers). | TASK.md Host; judge make_word | SKT16.1 Table 5 | "The destination latch is determined by the state of the three control bits" | verified |
| KT16.5 | Figure 2 draws LE two ways: held low through the 32 clocks and pulsed high (width t7) after DB0, or low from t1 before the first CLK to t6 after the last. | TASK.md Wire, Start | SKT16.1 Figure 2 (rendered page 5); SKT16.2 Figure 2 | "Figure 2. Timing Diagram" | verified (read from the figure) |
| KT16.6 | Timing minimums: t1 LE setup 20 ns, t2 DATA to CLK setup 10 ns, t3 hold 10 ns, t4 CLK high 25 ns, t5 CLK low 25 ns, t6 CLK to LE setup 10 ns, t7 LE pulse width 20 ns. Every row is a minimum; there is no maximum. | TASK.md Timing; judge constants | SKT16.1 Table 2; SKT16.2 Table 2 (same values) | "t4 25 ns min CLK high duration" | verified |
| KT16.7 | The chip is write-only on this interface (CLK, DATA, LE are inputs; no read-back of registers on the 3-wire bus). | TASK.md Role | SKT16.1 Table 4 (CLK, DATA "high impedance CMOS input", LE "CMOS Input") | "This input is a high impedance CMOS input." | verified |
| KT16.8 | Register map: R0 INT DB30:15, FRAC DB14:3; R1 phase adjust DB28 (ADF4351), prescaler DB27, phase DB26:15, MOD DB14:3; R2 to R5 as Figure 23; reserved bits 0 except R5 DB20:DB19 = 1 1. | judge FIELDS, FIXED, make_word | SKT16.2 Figure 23 (rendered page 15); SKT16.1 Figure 23 | "Figure 23. Register Summary" (Register 5 row: DB20 DB19 = 1 1) | verified (read from the figure) |
| KT16.9 | Reserved codes: R2 noise mode 01 and 10, MUXOUT 111, R3 clock divider mode 11; R counter runs 1 to 1023. | judge make_word | SKT16.1 Figures 26, 27 | "1 1 1 RESERVED" (MUXOUT table) | verified |
| KT16.10 | INT 23 to 65535 with the 4/5 prescaler, at least 75 with 8/9. (The decoder warns "Not Allowed" below 23.) | judge make_word | SKT16.1 Register 0 | "All integer values from 23 to 65,535 are allowed for 4/5 prescaler." | verified |
| KT16.11 | At power-up the registers are written R5, R4, R3, R2, R1, R0 in that order. | judge messages() (first message) | SKT16.1 Initialization Sequence; SKT16.2 Register Initialization Sequence | "the ADF4351 registers should be started in the following sequence" | verified |
| KT16.12 | Double-buffered settings take effect at the next R0 write, so an update ends with R0. | judge messages() (each update runs down to R0) | SKT16.1 Program Modes | "Second, a new write must be performed on Register R0." | verified |
| KT16.13 | A host may send the 32-bit word as four 8-bit SPI words. | TASK.md Host (4 bytes per word); judge wordsize=8 | SKT16.2 Interfacing | "Set up the word length for eight bits and use four memory locations" | verified |
| KT16.14 | Worked example: 10 MHz reference, PFD 10 MHz, MOD = 25, INT = 422, FRAC = 13. | judge RTL_WORDS | SKT16.2 RF Synthesizer, A Worked Example | "INT = 422. FRAC = 13." | verified |
| KT16.15 | Decoder: `adf435x` reads `spi`'s BITS and acts on each TRANSFER (CS# deasserted); a transfer of other than 32 bits gives "Frame error: Bit count: want 32, got N"; INT below 23 gives a "Not Allowed" warning. Control bits 6 and 7 print only "Register: n". | TASK.md Start, Judge; judge decoded() | SKT16.3 adf435x/pd.py decode_word, regs | "'Frame error: Bit count: want 32, got {}'" | verified (pinned source) |
| KT16.16 | Decoder: `spi` with a CS# channel only samples while CS# is asserted, emits TRANSFER when it deasserts, drops a partial 8-bit word at a CS# change, and decodes from the first sample's CS# level (LE low at reset counts as asserted). | TASK.md Start; judge STACK | SKT16.3 spi/pd.py find_clk_edge | "We only care about samples if CS# is asserted." | verified (pinned source) |

## Tier 2 order T17: `st25r39xx_spi` (STMicroelectronics ST25R3916 over spi)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT17.1 | ST25R3916/ST25R3917 datasheet, DS12484 Rev 8 (May 2023), the decoder's own reference (its `__init__.py` and `lists.py` cite DS12484) | https://www.st.com/resource/en/datasheet/st25r3916.pdf | 1170f4d74ff5 | fetched 2026-12-17, plain curl, 200, 2,241,765 bytes |
| SKT17.2 | ST25R3911B datasheet, DS11793 Rev 9 (July 2026) | https://www.st.com/resource/en/datasheet/st25r3911b.pdf | b2944e88ed5c | fetched 2026-12-17, plain curl, 200, 5,587,996 bytes |
| SKT17.3 | sigrok decoders `st25r39xx_spi` and `spi` at the pinned commit 71f4514 (local cache, not fetched in this session) | ~/.cache/keyer-sigrok/71f4514/ | - | read 2026-12-17 |

Page numbers below are DS12484 Rev 8's.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT17.1 | SPI with CPOL 0, CPHA 1, BSS active low; MOSI sampled on SCLK's falling edge, MISO updated on its rising edge | TASK wire; judge STACK (cpol=0, cpha=1), PinChip, model_edges | SKT17.1 §4.3.3 p.48-49 | "clock polarity of 0, a clock phase of 1, and an active low slave select" | verified |
| KT17.2 | Bytes, most significant bit first | TASK wire; Chip, model_edges | SKT17.1 §4.3.3 p.49 | "Data are transferred byte-wise, most significant bit first." | verified |
| KT17.3 | The first two bits of the first byte after BSS falls give the mode: 00 register write, 01 register read, address A5..A0 follows; reads and writes auto-increment the address | TASK host interface; Chip | SKT17.1 §4.3.3 p.49-50, Table 11 | "define the SPI operation mode" / "All Read and Write modes support address auto incrementing" | verified |
| KT17.4 | Table 11 mode bytes: FIFO load 80h, FIFO read 9Fh, PT_memory load A-config A0h, F-config A8h, TSN data ACh, PT_memory read BFh, direct command 11b + C5..C0 | TASK host interface; Chip, PT_BASE | SKT17.1 Table 11 p.50 | "FIFO read 1 0 0 1 1 1 1 1 One or more bytes of FIFO data" | verified |
| KT17.5 | Space-B access: the register read or write is prefixed with FBh in the same frame; it stays active until BSS rises | TASK host interface; Chip, PREFIX | SKT17.1 §4.3.3 p.52 | "has to be prefixed with the byte FBh" | verified |
| KT17.6 | Test access FCh, then normal register read/write of test registers (chained); test register 01h exists | TASK host interface; Chip, TEST_REGS | SKT17.1 §4.4.17 p.66, Table 13 p.60 | "test registers can be accessed using normal Read/Write register command" | verified |
| KT17.7 | A direct command is one byte; it executes at BSS's rise; commands with an interrupt at termination (C8 C9 D3 D6 D9 DD DE DF) run a process during which no other SPI activity is allowed; DC enters transparent mode; FA is RFU; immediate commands may be chained with another mode in the same frame | TASK host interface; COMMANDS (the judge sends only immediate commands and never chains) | SKT17.1 §4.3.3 p.53-54, Table 13 p.59-60 | "Execution of the direct command starts with the rising edge of BSS" | verified |
| KT17.8 | SPI up to 10 Mbit/s; TSCLK at least 100 ns, SCLK low and high at least 40 ns (5 to 10 MHz), 95 ns at 5 MHz; no maximum SCLK period is listed | TASK rate; F_SCLK (250 kHz chosen) | SKT17.1 p.1, Tables 124, 125 p.143 | "Serial peripheral interface (SPI) up to 10 Mbit/s" | verified (minima); that the chip works at 250 kHz is inferred from the absence of a maximum: unverified |
| KT17.9 | Data out delay TDOD after SCLK rises: max 70 ns (VDD_IO 3.0 to 5.5 V), max 95 ns (1.65 to 3.0 V) | TASK wire; TDOD_NS in PinChip, model_edges | SKT17.1 Table 124 p.143 | "TDOD Data out delay ... - 80 95" (1.65-3.0 V row) | verified |
| KT17.10 | TSSH (BSS high) at least 100 ns; TNCSL (BSS fall to first SCLK rise) and TNCSH (last SCLK fall to BSS rise) at least 25 ns; data in setup and hold TDIS, TDIH at least 10 ns | TASK timing rules 1, 2, 4 (the judge asks for more: H - 4 cycles and H/2, for the bench) | SKT17.1 Tables 124, 125 p.143 | "TSSH SPI reset (BSS high) - 100" | verified |
| KT17.11 | A register read at an address with no register returns 0 | Chip.out (auto-increment past 3Fh) | SKT17.1 §4.3.3 p.51 | "If there is no register at a certain address, then all 0 data is sent" | verified |
| KT17.12 | FIFO of 512 bytes, a FIFO load carries 1 to 512 bytes; PT_memory locations 0 to 47; the loads start at 0, 15 and 36 | Chip (fifo, pt), transactions | SKT17.1 §4.3.3 p.52, Table 7 p.45, Table 11 | "After the FIFO mode byte at least one and up to 512 data bytes" | verified |
| KT17.13 | Space-B registers: 05 06 0B 0C 0D 0F 15 28 29 2A 2B 2C 30 31 32 33 | SPACE_B | SKT17.1 Table 18 p.70 | "Table 18. List of registers - Space B" | verified |
| KT17.14 | MISO is tristate while no output data is available (an optional 10 kOhm pull-down) | TASK wire; PinChip holds MISO at 0 outside read data | SKT17.1 §4.3.3 p.49 | "The MISO output is in tristate as long as no output data are available" | verified |
| KT17.15 | FIFO and PT_memory operations need en (bit 7 of the Operation control register, 02h) set and the oscillator stable | transactions (the first writes 80h to 02h) | SKT17.1 §4.3.3 p.49 | "possible in case en (bit 7 of the Operation control register) is set" | verified (the model does not enforce it) |
| KT17.16 | The ST25R3911B has a 96-byte FIFO (the decoder's tables are the ST25R3916's, not the 3911B's) | report.md only | SKT17.2 p.4 | "The ST25R3911B contains a 96-byte FIFO." | verified |
| KT17.17 | PT_memory read: "A 0 byte is presented to the passive target memory to support reading at all SPI speeds"; whether a dummy byte precedes the data on MISO is not clear | Chip.out (the model sends memory from location 0, no dummy byte) | SKT17.1 Table 11 p.50 | "A 0 byte is presented to the passive target memory" | unverified (meaning); the firmware only forwards what it reads, so it does not change what the firmware must do |

### Decoder behaviour (SKT17.3, checked by running it on the judge's waveform)

- D1. A mode byte E9h to FAh or FDh to FFh, or a byte after FBh/FCh that is not 00h-7Fh, raises a Python NameError in `parse_command` (it calls `self.warn(pos, ...)` with no `pos`): the decoder crashes. The judge never sends those.
- D2. A second byte after a direct command in the same frame is an "Excess byte" warning: the decoder does not follow the datasheet's chaining (KT17.7). The sheet asks for one direct command per frame.
- D3. 81h-9Eh and A1h-BEh other than A8h and ACh are shown as "Cmd Unknown direct command"; the judge never sends them.
- D4. A register in Space B or the test space that is not in the decoder's list is a warning ("Unknown register SpaceB/Test"); the judge uses only listed ones (KT17.13, test register 01h).
- D5. A read or write with no data byte is a "Missing data bytes" warning; the judge sends 1 to 8.
- D6. DATA is ignored until the decoder has seen BSS high once; the recording starts with BSS low (uo pins at reset), so the firmware's first BSS rise is what arms the decoder (shown harmless on the judge's waveform).

## Tier 2 order T19: `cc1101` (Texas Instruments CC1101 over spi)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT19.1 | Texas Instruments, CC1101 Low-Power Sub-1 GHz RF Transceiver, SWRS061I (98 pages); also the decoder's own reference | https://www.ti.com/lit/ds/symlink/cc1101.pdf (plain curl, HTTP 200, application/pdf) | daa14cd9b83adf92 | fetched 2026-12-17, `fetch/cc1101.pdf`, text in `fetch/cc1101.txt` (pdftotext -layout) |
| SKT19.2 | sigrok decoder `cc1101` at the pinned commit 71f4514 (`pd.py`, `lists.py`, `__init__.py`) | ~/.cache/keyer-sigrok/71f4514/cc1101/ | pd.py c36186ae2351e577, lists.py 5e28d47aea164cf4 | read 2026-12-17 (pinned copy, not fetched) |
| SKT19.3 | sigrok decoder `spi` at the pinned commit 71f4514 (`pd.py`) | ~/.cache/keyer-sigrok/71f4514/spi/ | ef9cac5098404dc1 | read 2026-12-17 (pinned copy, not fetched) |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT19.1 | The SPI is 4-wire (SI, SO, SCLK, CSn); the CC1101 is the slave | TASK Facts, role | SKT19.1 sec. 10, p. 29 | "4-wire SPI-compatible interface (SI, SO, SCLK and CSn) where CC1101 is the slave" | verified |
| KT19.2 | Bytes go most significant bit first | TASK Facts; STACK bitorder | SKT19.1 sec. 10, p. 29 | "All transfers on the SPI interface are done most significant bit first." | verified |
| KT19.3 | Header byte: R/W bit, burst bit, 6-bit address; burst runs until CSn goes high | TASK Facts; `kind_of`, `Radio.byte` | SKT19.1 sec. 10 p. 29, sec. 10.2 p. 32 | "a header byte containing a R/W bit, a burst access bit (B), and a 6-bit address" | verified |
| KT19.4 | Data on SI is held after the positive SCLK edge (sampled there); SCLK's first edge after CSn low is positive: SPI mode 0 | TASK Facts, rule 2; STACK cpol=0 cpha=0 | SKT19.1 Table 22 and Fig. 15, p. 30 | "thd: Hold data after positive edge on SCLK" / "tsp: CSn low to positive edge on SCLK" | verified (mode 0 inferred from the figure and table; SWRS061 does not name a mode) |
| KT19.5 | After CSn falls the master waits for SO low (CHIP_RDYn) before the first SCLK rise | TASK Facts, rule 4; `RadioPins`, `timing_problems` | SKT19.1 sec. 10 p. 29, sec. 10.1 p. 31 | "When CSn is pulled low, the MCU must wait until CC1101 SO pin goes low" | verified |
| KT19.6 | Status byte on SO with the header and each write data byte: bit 7 CHIP_RDYn, 6:4 STATE, 3:0 FIFO_BYTES_AVAILABLE; a read's data bytes carry the contents | TASK Facts; `Radio.status`, `Radio.out` | SKT19.1 sec. 10.1 Table 23 p. 31, sec. 10.2 | "the status byte is sent on the SO pin each time a header byte or data byte is transmitted" | verified |
| KT19.7 | fSCLK <= 10 MHz; tch, tcl >= 50 ns; tsp >= 20 ns; thd >= 20 ns; tns >= 20 ns | TASK Facts, Rate; rules 4, 5, 7 (all far above) | SKT19.1 Table 22 p. 30 | "tns: Negative edge on SCLK to CSn high. 20 ns" | verified |
| KT19.8 | In a burst the address counter increments every byte | `Radio.byte` | SKT19.1 sec. 10.2 p. 31 | "This counter is incremented by one each new byte (every 8 clock pulses)." | verified |
| KT19.9 | CSn low to SCLK in power-down: 150 us, the crystal start-up measured on TI's boards | TASK model, WAKE_NS | SKT19.1 Table 22 note p. 30 | "The 150 us in Table 22 is the crystal oscillator start-up time measured" | verified (crystal dependent; the model's wake time) |
| KT19.10 | 0x30-0x3D: strobes with burst = 0, status registers with burst = 1; a strobe is one header byte | TASK Facts; `kind_of` | SKT19.1 sec. 10.2 p. 32, sec. 10.4 | "accessed by transferring a single header byte (no data is being transferred)" | verified |
| KT19.11 | Strobe names and addresses (0x30 SRES ... 0x3D SNOP; no 0x37) | `STROBES` | SKT19.1 Table 42 p. 67 | "0x36 SIDLE Exit RX / TX, turn off frequency synthesizer" | verified |
| KT19.12 | MARCSTATE values: IDLE 0x01, RX 0x0D, FSTXON 0x12, TX 0x13 | `MARC` | SKT19.1 sec. 29.3 p. 93 | "13 (0x0D) RX RX" | verified |
| KT19.13 | PARTNUM reads 0x00, VERSION 0x14 | `Radio.misc`, rtl_case | SKT19.1 sec. 29.3 p. 92 | "VERSION[7:0] 20 (0x14) R Chip version number. Subject to change without notice." | verified |
| KT19.14 | 0x3F is the FIFO: write = TX, read = RX; single or burst; the status byte counts free bytes before the byte in progress | `Radio.byte`, `Radio.status` | SKT19.1 sec. 10.5 p. 32-33 | "the status byte contains the number of bytes free before writing the byte in progress" | verified |
| KT19.15 | 0x3E is the 8-byte PATABLE; its index counter returns to 0 when CSn is high | `Radio.pa_i` | SKT19.1 sec. 10.6 p. 33 | "set to the lowest index when CSn is high" | verified |
| KT19.16 | SPWD, SXOFF (and SWOR) execute when CSn goes high | TASK Facts; `Radio.cs_rise` | SKT19.1 sec. 10.4 p. 32 | "the SPWD, SWOR, and the SXOFF strobes, which are executed when CSn goes high" | verified |
| KT19.17 | SXOFF/SPWD only from IDLE; SFRX/SFTX only in IDLE (or overflow/underflow) | `_make` (SIDLE first) | SKT19.1 sec. 19.2 p. 51, Table 42 | "This can only be done from the IDLE state." | verified |
| KT19.18 | After SRES the master waits for SO low again | TASK Facts, model | SKT19.1 sec. 10.4 p. 32 | "one will have to wait for SO to go low again before the next header byte" | verified; the duration is not given: the model's 50 us is its own choice |
| KT19.19 | Unless the chip was in SLEEP or XOFF, SO goes low at once after CSn falls | TASK Facts, model | SKT19.1 sec. 10 p. 29 | "the SO pin will always go low immediately after taking CSn low" | verified |
| KT19.20 | Both FIFOs are flushed in SLEEP; PATABLE keeps only index 0; TEST registers 0x29-0x2E are not preserved | `Radio.cs_fall` | SKT19.1 sec. 10.5, 10.6 p. 33, Table 43 p. 68 | "Both FIFOs are flushed when going to the SLEEP state." | verified |
| KT19.21 | FIFO_BYTES_AVAILABLE saturates at 15; FIFOs are 64 bytes | `Radio.status` | SKT19.1 sec. 10.1 p. 31, sec. 10.5 | "When FIFO_BYTES_AVAILABLE=15, 15 or more bytes are available/free." | verified |
| KT19.22 | SO is Hi-Z while CSn is high (Fig. 15); SO is shared with GDO1 | model: SO high while CSn high (the model's choice of idle level) | SKT19.1 Fig. 15 p. 30, sec. 11 | "GDO1 is shared with the SO pin in the SPI" | verified; the high idle level is the model's |
| KT19.23 | Decoder: one command per CSn-low window (a byte past a single access or a strobe is "excess byte"); bytes are ignored until CSn has risen once; 0x2F has no name ("unknown register"); 0x37 is a strobe with an empty name; 0x70-0x7D raise a NameError (`pos` undefined in `parse_command`) | TASK rules 1, 3, judge's header set | SKT19.2 pd.py, lists.py | "self.warn(pos, 'excess byte')" | verified (read in the pinned copy) |
| KT19.24 | `spi` samples on the rising edge in mode 0 and warns when CS# changes inside a word | STACK, problems | SKT19.3 pd.py | "'CS# was deasserted during this data word!'" | verified (pinned copy) |

## Tier 2 order T18: `x2444m` (Xicor X2444 over spi)

Every file named here is in `fetch/` beside this file.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT18.1 | Xicor X24C44 data sheet, "256 Bit Serial Nonvolatile Static RAM", 3832-1.5 2/24/99, 15 pages (`x24c44.pdf`, text `x24c44.txt`) | http://www.xicor.com:80/pdf_files/x24c44.pdf, the Internet Archive's unmodified copy http://web.archive.org/web/20040323164910id_/http://www.xicor.com:80/pdf_files/x24c44.pdf | a1d68671716e | fetched 2026-12-17 |
| SKT18.2 | Xicor product selection guide, serial NOVRAMs (`psg_novrams_serial.pdf`) | http://web.archive.org/web/20000523015848id_/http://www.xicor.com:80/pdf_files/psg_novrams_serial.pdf | 0cc7bd1ed778 | fetched 2026-12-17 |
| SKT18.3 | Xicor's obsolete data sheet directory, 2001 (`obsolete_index.html`): lists no X2444 | http://web.archive.org/web/20011209132017id_/http://www.xicor.com:80/pdf_files/obsolete/ | 5a0fd6b15089 | fetched 2026-12-17 |
| SKT18.4 | sigrok decoder `x2444m`, `pd.py` at the pinned commit 71f4514 (`x2444m_pd.py`) | ~/.cache/keyer-sigrok/71f4514/x2444m/pd.py | b6fcec18403d | copied 2026-12-17 |
| SKT18.5 | sigrok decoder `spi`, `pd.py` at 71f4514 (`spi_pd.py`) | ~/.cache/keyer-sigrok/71f4514/spi/pd.py | ef9cac509840 | copied 2026-12-17 |

Not found (2026-12-17): the X2444 (NMOS) data sheet itself. renesas.com
`/en/document/dst/x2444-datasheet`, `/en/products/x2444`, `/en/products/x24c44`
and `/en/document/dst/x24c44-datasheet` answer 404 to a plain curl;
`intersil.com/content/dam/Intersil/documents/x244/x2444.pdf` redirects to the
Renesas home page; `xicor.com/pdf_files/x2444.pdf` answers with 2 bytes. The
Internet Archive has no capture of any xicor.com or intersil.com URL
containing "x2444" (CDX searches of `xicor.com/pdf_files/`, its `obsolete/`
directory, `intersil.com/content/dam/Intersil/documents/x24`,
`intersil.com/data/fn/`, `xicor.com/products/`). The decoder names no
reference, and sigrok's wiki has no page for it (404). The X24C44 sheet
(SKT18.1) is Xicor's own description of the X2444's CMOS successor and is
the primary source used; facts that only the X2444 has are marked.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT18.1 | The X24C44 is the CMOS version of the X2444: 256 bits, 16 words of 16 bits | TASK 1, report | SKT18.1 p1 | "Advanced CMOS Version of Xicor's X2444" | verified (X24C44 sheet) |
| KT18.2 | CE (chip enable) is active high; CE low resets the instruction register | TASK 3, STACK `cs_polarity=active-high`, Chip | SKT18.1 p2 | "The Chip Enable input must be HIGH to enable all read/ write operations." | verified |
| KT18.3 | DI is clocked in on the rising edge of SK, instruction MSB first; the chip waits for a 1 (start bit) after CE rises | TASK 3, `cpol=0:cpha=0`, Chip | SKT18.1 p3 | "with data being clocked in on the rising edge of SK" | verified |
| KT18.4 | Instruction byte 1 A3 A2 A1 A0 I2 I1 I0: WRDS 000, STO 001, 010 reserved, WRITE 011, WREN 100, RCL 101, READ 11X; A is an address or don't care | TASK 4, NovRam, messages | SKT18.1 p3 table 1 | "bits 6 through 3 are either RAM address bits (A) or don't cares" | verified |
| KT18.5 | WRITE is followed at once by the 16-bit word (24 SK clocks); more than 24 clocks overwrite the word | TASK 4, timing (pulses per frame) | SKT18.1 p3 | "The write instruction is immediately followed by the 16-bit word to be written." | verified |
| KT18.6 | DO is high impedance except while a READ shifts data out | TASK 5, Chip (DO idle) | SKT18.1 p2 | "It is in the high impedance state except during data output cycles" | verified |
| KT18.7 | The write enable latch (WREN sets, WRDS resets, reset at power-up and when a store completes) must be set for RAM writes and stores | TASK 4, NovRam | SKT18.1 p3 | "This latch must be set for either writes to the RAM or store operations." | verified |
| KT18.8 | The previous recall latch is set only by a recall (RCL or the RECALL pin), not by the power-up recall, and must be set for writes and stores; power-up recalls the EEPROM into RAM | TASK 4, NovRam | SKT18.1 p3 | "must be intentionally set by the user to enable any write or store operations" | verified |
| KT18.9 | SK at most 1 MHz, high and low at least 400 ns each; SK is static (may stop) | TASK 3 (the sheet's 250 kHz), timing | SKT18.1 p3, p8 | "the SK clock is totally static" | verified |
| KT18.10 | tDS (DI setup to SK rise) 400 ns, tDH (hold) 80 ns, tCES (CE setup) 800 ns, tCEH (CE hold) 350 ns, tCDS (deselect) 800 ns, all minimums | TASK 3, timing | SKT18.1 p8, p9 | "tCES Chip Enable Setup 800 ns" | verified |
| KT18.11 | READ: the first data bit is clocked out by the falling edge of the 8th SK, later bits by SK rises; SK to DO valid at most 375 ns | TASK 5, Chip, model | SKT18.1 p4, p8, p9 | "it is internally clocked by the falling edge of the eighth SK clock" | verified |
| KT18.12 | A recall (EEPROM to RAM) takes at most 2 us | TASK 3 (CE low 2 us) | SKT18.1 p1 | "a recall operation (E2PROM data to RAM) is completed in 2µs or less" | verified |
| KT18.13 | A store takes at most 5 ms (tST); during it every other function is inhibited; it resets the write enable latch | TASK 3, timing, Chip, NovRam | SKT18.1 p3, p11 | "Once the store cycle is initiated, all other device functions are inhibited." | verified |
| KT18.14 | The NMOS X2444 had a SLEEP instruction; the X24C44 dropped it and ignores it. Its code 010 (0x82) and what it does on the X2444 come from the decoder only | TASK 4, NovRam (no effect) | SKT18.1 p4; SKT18.4 | "SLEEP instruction implemented on the first generation NMOS device has been deleted" | code and effect unverified |
| KT18.15 | Power-up: tPUR 200 us to a read, tPUW 5 ms to a write or store, after VCC is stable | TASK 6 (the judge's chip is powered before reset) | SKT18.1 p8 | "Power-up to Write or Store Operation 5 ms" | verified |
| KT18.16 | The sheet names data bits D0 to D15 in transfer order and does not say which is most significant; the decoder shows the first data bit as bit 15 of the word | TASK 4, 5, expected() | SKT18.1 p5; SKT18.4 | "self.read_value = (self.read_value << 8) + miso" | decoder; significance unverified |
| KT18.17 | `x2444m` treats CS high as asserted, takes the first byte after CS rises as the instruction, prints a 1-byte frame as the name and a longer one as `NAME: 0xA => 0xWWWW` at CS fall | TASK 2, 4, decoded() | SKT18.4 | "Only one digit, simple command. Else read/write." | verified (decoder) |
| KT18.18 | `spi` samples MOSI and MISO on the SK edge of the mode (rising in mode 0) only while CS is asserted, and drops a partial word at a CS change without a warning | TASK 2, timing (pulse count) | SKT18.5 | "Reset decoder state when CS# changes (and the CS# pin is used)." | verified (decoder) |
| KT18.19 | The X2444's own (NMOS) timing figures | TASK 3 (X24C44 figures used instead) | none fetched | - | unverified |
| KT18.20 | In the READ figure DO repeats D0 after D15 on the 24th SK | Chip (a 25th clock is refused by the timing check anyway) | SKT18.1 p5 figure 1 | "D15 D0" | verified (figure) |

## Tier 2 order T21: `lm75` (LM75 temperature sensor over i2c)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT21.1 | TI LM75B, LM75C datasheet, SNIS153D (July 2009, revised October 2015); National's LM75 line, now TI | <https://www.ti.com/lit/ds/symlink/lm75b.pdf> | `c7c30af8f5b29a41` | fetched 2026-12-17 (plain curl, 200, 1015005 bytes) |
| SKT21.2 | TI LM75A datasheet, SNOS808P (January 2000, revised December 2014); the National document number (SNOS) of the original LM75 line | <https://www.ti.com/lit/ds/symlink/lm75a.pdf> | `f121fae6dc6336f0` | fetched 2026-12-17 (plain curl, 200, 954296 bytes) |
| SKT21.3 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021: the repository's FACTS S8 | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f65584e06` | not fetched again (brief): FACTS S8's copy; the copy on disk with that same sha256 was read 2026-12-17 |
| SKT21.4 | sigrok decoders `lm75` (pd.py) and `i2c` (pd.py) at the pinned commit 71f4514 | `~/.cache/keyer-sigrok/71f4514/{lm75,i2c}/pd.py` | lm75 `ec2687a07e4af8f5`, i2c `b6899137fb5b5054` | read 2026-12-17 |

`https://www.ti.com/lit/ds/symlink/lm75.pdf` returned 404 to a plain curl;
the decoder names no URL. No original National LM75 datasheet was used:
SKT21.1 and SKT21.2 are TI's current documents for the LM75 line and agree
on every fact below.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT21.1 | The LM75 is an I2C slave; SCL is only an input to it (it generates no clock, so it never stretches SCL); SDA is bidirectional | TASK.md role and pins; judge `Master`, `timing_faults` (SCL never driven) | SKT21.1 7.5.1; SKT21.2 same words | "operates as a slave on the I2C bus, so the SCL line is an input" | verified |
| KT21.2 | The LM75's bus runs up to 400 kHz; minimum SCL period 2.5 us | TASK.md rate; judge `BUS`, `test_lm75_selfcheck_plan` | SKT21.1 section 3 and 6.7 t1 | "interface which operates up to 400kHz"; "t1 SCL (Clock) Period ... 2.5 µs" | verified (SKT21.2's table prints the unit of t1 as ns, a misprint against its 400 kHz text) |
| KT21.3 | 7-bit slave address 1001 A2 A1 A0; A2..A0 = 000 gives 0x48; eight LM75s (0x48..0x4F) can share a bus | TASK.md address; judge `ADDR`, `FOREIGN` | SKT21.1 7.5.1 | "hard wired inside the LM75 and are “1001”" | verified |
| KT21.4 | Temperature register: 16 bits, D15..D7 a 9-bit two's complement temperature, 1 LSB = 0.5 degC; D6..D0 undefined; sent MSB byte first | TASK.md host interface; judge `reading` | SKT21.1 7.6.2; SKT21.2 same | "D0–D6: Undefined. D7–D15: Temperature Data. One LSB = 0.5°C. Two's complement format." | verified |
| KT21.5 | Range and coding examples: 125 degC = 0FAh, 25 degC = 032h, -25 degC = 1CEh, -55 degC = 192h (9-bit values) | judge `readings` (-55.0 to 125.0 degC), `rtl_case` | SKT21.1 7.5.2 table | "125°C ... 0FAh"; "−25°C ... 1CEh" | verified |
| KT21.6 | The pointer is 0 (temperature) at power-up, and a read with the pointer already set is just the address byte followed by the data bytes; the master may end a read with ACK or NACK | TASK.md (reads only, no pointer write); judge `plan` | SKT21.1 7.6 | "At power-up the Pointer is set to “000”; the location for the Temperature Register." ; "can accept either Acknowledge or No Acknowledge from the Master" | verified |
| KT21.7 | I2C timing, Standard-mode / Fast-mode minimums: fSCL 0..100 / 0..400 kHz; tLOW 4.7 / 1.3 us; tHIGH 4.0 / 0.6 us; tHD;STA 4.0 / 0.6 us; tSU;STO 4.0 / 0.6 us; tBUF 4.7 / 1.3 us; tSU;DAT 250 / 100 ns | judge `BUS`, `LEAD_NS`, `GAP_NS`, `test_lm75_selfcheck_plan`; TASK.md timing | SKT21.3 Table 11 | "tLOW LOW period of the SCL clock 4.7 - 1.3" | verified |
| KT21.8 | Data valid time tVD;DAT and acknowledge valid time tVD;ACK, from SCL low to SDA output: at most 3.45 us (Standard-mode), 0.9 us (Fast-mode); data hold tHD;DAT at least 0, measured from the SCL fall | TASK.md tolerance; judge `BUS["tvd"]`, `timing_faults` | SKT21.3 Table 11 and its notes [1], [10] | "tVD;DAT = time for data signal from SCL LOW to SDA output" | verified |
| KT21.9 | LM75: data out stable after SCL low, minimum 0 ns | TASK.md (the change comes after the fall, not with it) | SKT21.1 6.7 t3; SKT21.2 6.7 t3 | "t3 Data Out Stable after SCL Low ... 0" | verified |
| KT21.10 | I2C framing: both lines open-drain with pull-ups, high when the bus is free; START = SDA falls while SCL high, STOP = SDA rises while SCL high; data stable while SCL high; 8 bits MSB first, each byte followed by an acknowledge bit (ninth clock, receiver pulls SDA low) | TASK.md lower layer; judge `plan` | SKT21.3 3.1.1, 3.1.4, 3.1.5 (FACTS P4) | "Data is transferred with the Most Significant Bit (MSB) first" | verified |
| KT21.11 | The pinned `lm75` decoder never changes its register pointer (`self.reg` stays 0x00), so every data byte is decoded as the temperature register; a write shows "Warning: The temperature register is read-only!"; an address outside 0x48..0x4F shows a warning; it prints `'%d.%d' % (first byte, (second byte >> 7) * 5)`, so a negative temperature reads as 128.0 to 255.5 degC; it keeps a half-received pair across a STOP | TASK.md (reads only; what the judge compares); judge `lm75_texts`, `decoded` | SKT21.4 lm75/pd.py `reset`, `decode`, `output_temperature`, `warn_upon_invalid_slave` | "self.reg = 0x00 # Currently selected register" | verified (read in the pinned file) |
| KT21.12 | LM75B only: SDA held low longer than tTIMEOUT (75 to 325 ms) resets its interface | not used: no judged transaction holds SDA low that long | SKT21.1 6.7 | "SDA Time Low for Reset of Serial Interface" | verified, not checked |

## Tier 2 order T20: `pca9571` (NXP PCA9571 over i2c)

### Sources

| Id | Document | URL | sha256 | Fetched |
|---|---|---|---|---|
| SKT20.1 | NXP, "PCA9571: Remote 8-bit general purpose outputs for 1 MHz I2C-bus", Product data sheet Rev. 2, 21 September 2018, 30 pages (`fetch/PCA9571.pdf`) | <https://www.nxp.com/docs/en/data-sheet/PCA9571.pdf> (plain curl, HTTP 200, application/pdf, 1,711,881 bytes) | `1c7190d7…7686` | fetched 2026-12-17 |
| SKT20.2 | sigrok libsigrokdecode decoders `pca9571` and `i2c` at the pinned commit `71f4514` (the copy in `~/.cache/keyer-sigrok/71f4514/`, fetched by `scripts/sigrok_decoders.sh`) | the pinned copy; not fetched in this session | `pca9571/pd.py` `c8884147…36f5`, `i2c/pd.py` `b6899137…a305` | read 2026-12-17 |
| S8 (repo) | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021: the repository's own row in `docs/FACTS.md`, cited through its fact rows P4 and P5 and not fetched again (brief) | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f…` | per docs/FACTS.md |
| SKT20.3 | The installed libsigrokdecode 0.5.3 (Homebrew `0.5.3_2`), header `include/libsigrokdecode/libsigrokdecode.h`, enum of output types | local install, `/opt/homebrew/Cellar/libsigrokdecode/0.5.3_2/` | not hashed | read 2026-12-17 |

Neither pinned decoder names a reference document; the datasheet is the
decoder's own subject.

### Facts

| Id | Fact | Used at | Source | Quote (at most 15 words) | Status |
|---|---|---|---|---|---|
| KT20.1 | The PCA9571's 7-bit address is fixed, 0100101 (0x25); with the write bit the address byte is 0x4A, with the read bit 0x4B | TASK.md "Role"; judge `ADDR` | SKT20.1 section 7.1, Fig. 4 | "The address of the PCA9571 is 4Ah as shown in Figure 4." | verified |
| KT20.2 | Write: the device acknowledges its address and every data byte; each byte is the new P7..P0 output value, any number of bytes, each overwriting the last | TASK.md "Behaviour"; judge `resolve`, `schedule` | SKT20.1 section 8.2 | "The number of data bytes that can be sent successively is not limited." | verified |
| KT20.3 | Read: the device acknowledges its address and sends the port state, most significant bit (P7) first, byte after byte while the master acknowledges; the master ends with a NACK (Fig. 11 "no acknowledge from master") then STOP | TASK.md "Behaviour"; judge `schedule` | SKT20.1 section 8.3, Fig. 11 | "There is no limit to the number of bytes read" | verified |
| KT20.4 | At power-on all ports are high: the register reads 0xFF before any write | TASK.md "Behaviour"; judge `resolve`; the decoder's own `last_write = 0xFF` | SKT20.1 section 8.1; SKT20.2 `pca9571/pd.py` | "At power-on or after reset, all ports are HIGH." | verified |
| KT20.5 | The outputs are push-pull, so the port state read back is the value last written | TASK.md "Behaviour" (read returns the last byte written) | SKT20.1 section 1 | "consists of 8-bit push-pull outputs" | verified |
| KT20.6 | Standard-mode timing (Table 6): fSCL 0 to 100 kHz; tLOW >= 4.7 us; tHIGH >= 4.0 us; tHD;STA >= 4.0 us; tSU;STA >= 4.7 us; tSU;STO >= 4.0 us; tBUF >= 4.7 us; tHD;DAT >= 0; tSU;DAT >= 250 ns; tVD;DAT and tVD;ACK <= 3.45 us (from SCL low to SDA valid) | TASK.md "The bus", "Timing"; judge `T_*`, `timing_problems` | SKT20.1 Table 6 and its notes [2], [3] | "tVD;DAT = minimum time for SDA data out to be valid following SCL LOW." | verified |
| KT20.7 | The acknowledge is SDA low, driven by the receiver in the ninth clock of each byte; SDA high there is a NACK | TASK.md "The bus"; judge `schedule` | SKT20.1 Table 6 note [2]; S8 through FACTS P4 ("nine clocks per byte with the acknowledge as the ninth") | "tVD;ACK = time for Acknowledgement signal from SCL LOW to SDA (out) LOW." | verified |
| KT20.8 | SCL is only an input on the PCA9571: the data sheet gives output currents for SDA and the P port, none for SCL, so the device never holds SCL (no clock stretching) | TASK.md "Pins"; judge `timing_problems` (SCL never driven) | SKT20.1 Table 4 (IOK, IOL rows), Table 5 (IOL row), Fig. 1 | "LOW-level output current continuous; SDA; VO = 0 V to VDD" | verified (inferred from the tables: no SCL output is specified) |
| KT20.9 | SDA is open-drain on the device side: the PCA9571 only sinks SDA; the high level comes from the bus pull-up (UM10204's wired-AND rule, section 3.1.1, is not among the repo's quoted S8 facts and was not re-fetched) | TASK.md "Pins"; judge `timing_problems` (SDA never driven high) | SKT20.1 section 2; S8 section 3.1.1 | "1 MHz I2C-bus interface with 6 mA SDA sink capability" | verified for the device's SDA sink; the bus-wide wired-AND rule from S8 is `unverified` |
| KT20.10 | I2C framing: START is SDA falling while SCL is high, STOP is SDA rising while SCL is high; SDA is stable while SCL is high; nine clocks per byte, acknowledge ninth; most significant bit first | TASK.md "The bus"; judge `schedule`, `content_problems` | S8 sections 3.1.3 to 3.1.6, through docs/FACTS.md P4 | "A HIGH to LOW transition on the SDA line while SCL is HIGH defines a START condition." | verified (repo row P4) |
| KT20.11 | Standard-mode is up to 100 kbit/s; the PCA9571 also runs Fast-mode (400 kHz) and 1 MHz | TASK.md "The bus" (the judge uses Standard-mode) | S8 section 1 through docs/FACTS.md P5; SKT20.1 section 1 | "up to 100 kbit/s in the Standard-mode, up to 400 kbit/s in the Fast-mode" | verified (repo row P5) |
| KT20.12 | A repeated START may follow a byte in place of a STOP; the device then takes the next address byte | TASK.md "Behaviour"; judge `messages` (write then Sr then read, write then Sr then write) | SKT20.1 Table 6 (tSU;STA), section 7.2.1 step 5 | "set-up time for a repeated START condition" | verified |
| KT20.13 | The chip also answers the General Call address 0x00 (software reset with data 06h) and the Device ID address 0x7C (1111 100) | TASK.md "Not judged"; report.md | SKT20.1 section 7.2 | "Two other different addresses can be sent to the device." | verified |
| KT20.14 | sigrok's `pca9571` warns on any slave address but 0x25 and when a read value differs from the last value written (starting from 0xFF); it shows "Outputs set: XX" and "Outputs read: XX"; it does not decode General Call or Device ID (a TODO) | TASK.md "Judging"; judge `decoded` | SKT20.2 `pca9571/pd.py` | "TODO: Other I²C functions: general call / reset address, device ID address." | verified (source read) |
| KT20.15 | `i2c` takes SDA at each SCL rise, START/STOP only while SCL is high, MSB first, and passes ACK/NACK and STOP to `pca9571`, which resets its state on NACK and STOP | judge `decoded`; report.md | SKT20.2 `i2c/pd.py`, `pca9571/pd.py` | "Wait for a START condition (S): SCL = high, SDA = falling." | verified (source read) |
| KT20.16 | The installed libsigrokdecode 0.5.3 has output types ANN, PYTHON, BINARY and META only; the pinned `pca9571` registers `srd.OUTPUT_LOGIC` and so cannot start on it (observed: `AttributeError: module 'sigrokdecode' has no attribute 'OUTPUT_LOGIC'`) | judge `decoder_dir` (the shim); report.md | SKT20.3; run of sigrok-cli 0.7.2, 2026-12-17 | "SRD_OUTPUT_ANN, SRD_OUTPUT_PYTHON, SRD_OUTPUT_BINARY, SRD_OUTPUT_META" | verified (observed locally) |

## Tier 2 order T22: `ad5626` (Analog Devices AD5626 over spi)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT22.1 | Analog Devices, AD5626 data sheet, "5 V, 12-Bit nanoDAC, Serial Interface in MSOP and LFCSP Packages", Rev. A (20 pages). Plain curl of the analog.com URL failed (`curl: (92) HTTP/2 stream 1 was not closed cleanly: INTERNAL_ERROR`), so the Internet Archive's unmodified copy (`id_`) of that URL was fetched: https://web.archive.org/web/20250709133024id_/https://www.analog.com/media/en/technical-documentation/data-sheets/ad5626.pdf | https://www.analog.com/media/en/technical-documentation/data-sheets/AD5626.pdf | 31b57e495bb4 | fetched 2026-12-17 (`fetch/AD5626.pdf`) |
| SKT22.2 | sigrok `ad5626` decoder, `pd.py` and `__init__.py`, at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/ad5626/ (pinned local copy, scripts/sigrok_decoders.sh) | pd.py b219a07beb5d | read 2026-12-17 |
| SKT22.3 | sigrok `spi` decoder, `pd.py`, at the pinned commit 71f4514 (the layer `ad5626` stacks on; `spi` reads logic directly, no further layer) | ~/.cache/keyer-sigrok/71f4514/spi/ | pd.py ef9cac509840 | read 2026-12-17 |

The `ad5626` decoder names no reference document of its own; the data sheet is its subject.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT22.1 | 12-bit natural binary code, most significant bit first | TASK.md (frame), judge `model_edges`, STACK `bitorder=msb-first` | SKT22.1 p. 1 | "Coding for the AD5626 is natural binary with the MSB loaded first." | verified |
| KT22.2 | SDIN is clocked into the shift register on rising SCLK edges | TASK.md rules 3, 4; STACK (mode 3 samples on the rise) | SKT22.1 Table 4 | "clocked into the internal serial register on positive clock edges of the SCLK pin" | verified |
| KT22.3 | Output 0 V to 4.095 V, 1 mV per LSB | TASK.md (what sigrok shows) | SKT22.1 Table 4 | "Fixed output voltage range of 0 V to 4.095 V with 1 mV/LSB." | verified |
| KT22.4 | CS is an active-low chip select | TASK.md pins, STACK `cs_polarity=active-low` | SKT22.1 Table 4 | "Chip Select. Active low input." | verified |
| KT22.5 | CS and SCLK are interchangeable inside the part: CS rising while SCLK is low advances the shift register (a false clock), so SCLK must be high before CS rises; the data sheet's own interface runs the master with CPOL = 1, CPHA = 1 (SCLK idles high), as Figure 2 also draws | TASK.md rules 1, 2, 5; STACK `cpol=1:cpha=1`; judge `timing_problems` | SKT22.1 Table 5 note 2, p. 16, Figure 2 | "SCLK must already be asserted before PC0 is taken high." / "CS and CLK are interchangeable." | verified |
| KT22.6 | tCH and tCL at least 30 ns; tDS and tDH at least 15 ns | TASK.md rules 3, 4; judge `T_CH T_CL T_DS` | SKT22.1 Table 2 | "tCH 30 ns min Clock width high" | verified |
| KT22.7 | tCSS (Select) at least 30 ns, tCSH (Deselect) at least 20 ns; Figure 2 draws tCSS from CS falling to the first SCLK rise and tCSH from the last SCLK rise to CS rising | TASK.md rules 2, 5; judge `T_CSS T_CSH` | SKT22.1 Table 2, Figure 2 | "tCSS 30 ns min Select" | verified (values); the reference edges are read from Figure 2's drawing, and the judge's rule (at least half an SCLK period to the first fall, a full low phase to the first rise) is stricter under either reading |
| KT22.8 | LDAC is an active-low, asynchronous load that copies the shift register into the DAC register; tLDW at least 20 ns, tLD1 (load setup) 15 ns, tLD2 (load hold) 10 ns; Figure 2 draws tLD1 from LDAC rising to the frame's start and tLD2 from the frame's end to LDAC falling | TASK.md rule 6; judge `T_LDW T_LD1 T_LD2` | SKT22.1 Table 4, Table 2, Figure 2 | "Active low input that writes the serial register data into the DAC register." | verified (values); edges as for KT22.7 |
| KT22.9 | Serial data must not be clocked in while LDAC is low (the DAC register is transparent then) | TASK.md rule 6 (LDAC never low while CS is low) | SKT22.1 Table 5 note 4 | "Do not clock in serial data while LD is low." | verified |
| KT22.10 | CLR is an active-low asynchronous clear of the DAC register; not driven here (a board ties it high) | TASK.md pins | SKT22.1 Table 4 | "Active low digital input that clears the DAC register to zero" | verified |
| KT22.11 | The interface runs up to a 20 MHz loading rate (Table 2's 30 ns + 30 ns phases allow about 16.7 MHz); the chosen 1 MHz and 250 kHz are far inside | report.md (rate) | SKT22.1 p. 1 | "3-wire serial interface, 20 MHz data loading rate" | verified |
| KT22.12 | `spi` ignores SCLK while CS is deasserted, samples MOSI on the rising edge in mode 3, resets its bit count at every CS change, and passes bits up (BITS) only after `wordsize` bits | TASK.md (decoder options, exactly 12 clocks), STACK `wordsize=12` | SKT22.3 | "if self.bitcount != ws:" | verified |
| KT22.13 | `ad5626` ORs every MOSI bit of one CS-low window into a number and, when CS rises, shows it divided by 1000 as `%.3fV`; a CS low window with no complete word shows `0.000V` | TASK.md (what sigrok shows, the CS reset glitch); judge `texts_for` | SKT22.2 | "self.put(self.ss, es, self.out_ann, [0, ['%.3fV' % self.data]])" | verified |

## Tier 2 order T23: `sbus_futaba` (Futaba S.BUS over uart)

Futaba publishes no S.BUS specification. Futaba's own documents (SKT23.6
to SKT23.8) say what S.BUS is for and which way it runs, not its wire
format. Every wire-format fact below comes from hobbyist reverse
engineering (SKT23.4, SKT23.5) or from the sigrok decoder and its wiki page
(SKT23.1, SKT23.3), which were themselves written from those hobbyist pages
and synthetic data (the wiki says so). Those facts are `unverified`
(no primary source), and TASK.md says so where it uses them. What the
judge enforces about the decoder's behaviour comes from the pinned decoder
code itself and is `verified` for that purpose.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT23.1 | sigrok `sbus_futaba` decoder, `pd.py` and `__init__.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/sbus_futaba/ (local copy, pinned) | pd.py 52faa6f8ed020c4e | read 2026-12-17 |
| SKT23.2 | sigrok `uart` decoder `pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/uart/ (local copy, pinned) | 67655f53162c531b | read 2026-12-17 |
| SKT23.3 | sigrok wiki, "Protocol decoder:sbus_futaba" (oldid 16336, 2022-09-18) | https://sigrok.org/wiki/Protocol_decoder:Sbus_futaba | 218dbb5eb520666b | fetched 2026-12-17 |
| SKT23.4 | uzh-rpg rpg_quadrotor_control wiki, "SBUS Protocol" (hobbyist/academic reverse engineering; the decoder's first reference) | https://github.com/uzh-rpg/rpg_quadrotor_control/wiki/SBUS-Protocol | 9a9603e9706c42b8 | fetched 2026-12-17 |
| SKT23.5 | U. Gartmann, "Futaba S-BUS controlled by mbed" (2012, with comments; hobbyist reverse engineering; the decoder's second reference). The live page now redirects to a GitHub org (mbed sunset); Internet Archive copy of 2022-12-09 | https://web.archive.org/web/20221209022220id_/https://os.mbed.com/users/Digixx/notebook/futaba-s-bus-controlled-by-mbed/ | 89544048d5005d4e | fetched 2026-12-17 |
| SKT23.6 | Futaba (Hobbico) "Futaba S.Bus System" product page (the decoder's "vendor page(?)"). The live URL did not connect; Internet Archive copy of 2017-10-30 | https://web.archive.org/web/20171030072940id_/http://www.futabarc.com/sbus/index.html | dbfb5da95b34970f | fetched 2026-12-17 |
| SKT23.7 | Futaba R7008SB receiver instruction manual (Futaba's document, hosted on a retailer's CDN) | https://cdn.shopify.com/s/files/1/1052/4162/files/r7008sb-manual.pdf | c3a5d86a4a02770c | fetched 2026-12-17 |
| SKT23.8 | Futaba SBD-1 S.BUS decoder instruction manual (Futaba's document, hosted by a Swedish club site) | https://www.rynos.se/internt/artiklar/FPSBD1/Futaba_SBD-1_Manual.pdf | 379f72eb23d66600 | fetched 2026-12-17 |

Not fetched: the decoder wiki's third reference (a blog.katastros.com post)
did not connect and has no Internet Archive copy (404).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT23.1 | S.BUS carries control data from the receiver to servos, gyros and other S.BUS devices on one line; each device acts on its own set channel. Keyer plays the receiver's S.BUS output. | TASK.md role; report.md role | SKT23.7 | "uses data communication to transmit control signals from a receiver to a servo, gyro" | verified (Futaba manual) |
| KT23.2 | One S.BUS line serves up to 16 (proportional) servo channels. | TASK.md role | SKT23.6 | "use one cable and one receiver to control up to 16 servos" | verified (Futaba page, archived) |
| KT23.3 | The line is a UART at 100000 bit/s. | TASK.md rate; judge `BAUD`, uart option `baudrate=100000` | SKT23.4, SKT23.5 (and SKT23.1 docstring) | "100'000 Baud rate (this is a non standard baud rate!)" | unverified (hobbyist) |
| KT23.4 | Character format 8E2: one start bit, 8 data bits least significant first, an even parity bit, two stop bits. | TASK.md framing; judge uart options `parity=even:stop_bits=2`, model | SKT23.4 (SKT23.5 agrees on 8E2 but says highest bit first, see note) | "1 start bit ... 8 Data bits ... 1 Even parity bit ... 2 Stop bits" | unverified (hobbyist) |
| KT23.5 | The levels are inverted: logic 0 is the high level, so the idle line (logic 1) is low and a start bit is high. | TASK.md polarity; judge `invert_rx=yes`, model | SKT23.4, SKT23.1 docstring | "a 0 ... is encoded with a high voltage with SBUS" | unverified (hobbyist) |
| KT23.6 | A frame is 25 bytes: header 0x0F, 22 bytes holding 16 channels of 11 bits packed least significant bit first from channel 1, a flag byte, footer 0x00. | TASK.md frame; judge `frame_bytes` | SKT23.4; SKT23.1 code (header 0x0f, 16 x 11 bits LSB first, footer 0x00) | "1 Header byte 00001111b (0x0F)" | unverified (hobbyist); the decoder's layout verified from its code |
| KT23.7 | Flag byte: bit 0 channel 17, bit 1 channel 18, bit 2 frame lost, bit 3 failsafe, bits 7:4 zero. | TASK.md host interface and frame; judge `expected` | SKT23.4; SKT23.1 code (`flag_names`, "Unexpected MSB flags" warning) | "flag byte: [0 0 0 0 failsafe frame_lost ch18 ch17]" | unverified (hobbyist); decoder order verified from its code |
| KT23.8 | A frame takes 3 ms to send (25 bytes x 12 bits at 10 us, bytes back to back). | TASK.md timing (bytes back to back) | SKT23.4, SKT23.3 | "is 25 bytes long an therefore ... takes 3ms to be transmitted" | unverified (hobbyist) |
| KT23.9 | Frames repeat every 14 ms (analog mode) or 7 ms (high-speed mode). | TASK.md timing (7 ms) | SKT23.5, SKT23.3 | "send every 14ms (analog mode) or 7ms (highspeed mode)" | unverified (hobbyist) |
| KT23.10 | Observed on a Futaba receiver: about 4 ms of silence before a frame, bytes within a frame never more than 150 us apart. | report.md (supports back-to-back bytes and the 7 ms period) | SKT23.5 (a reader's comment, 2012) | "bytes within a frame shouldn't take anything more than 150us between them" | unverified (hobbyist observation) |
| KT23.11 | Channel values are commonly 192 to 1792 on the wire; implementations differ. Not a judge limit: the decoder's default range 0..2047 is used. | TASK.md host interface (values 0..2047) | SKT23.3, SKT23.4 | "Applications may communicate values between 192 and 1792 on the wire" | unverified (hobbyist) |
| KT23.12 | `sbus_futaba` ends a message only at a uart IDLE or BREAK; any byte after the 25th before that IDLE, or bits left over at it, are a warning; a header other than 0x0f, a footer other than 0x00, flag bits 7:4 not 0, an invalid uart frame (parity, stop bit) are warnings. | TASK.md decode rules; judge `problems_of` | SKT23.1 code | "Either of IDLE or BREAK terminates an SBUS message." | verified (pinned code) |
| KT23.13 | `uart` reports IDLE when the line stays at its idle level for one character time (1 + 8 + 1 + 2 = 12 bit times, 120 us) after a character's last stop bit; a start-level period that long is a BREAK. With `invert_rx=yes` a start bit is a rising edge. | TASK.md (gap between frames, no gap of 120 us inside a frame, line low before the first frame); judge run tail of 0.5 ms | SKT23.2 code | "A period of low signal (at least) that long is a break condition." | verified (pinned code) |
| KT23.14 | S.BUS is Futaba's serial communication system for its R/C systems (Futaba's only definition in its manuals). | report.md | SKT23.8 | "S.BUS: Serial communication system for Futaba R/C system" | verified (Futaba manual) |

Note on bit order (KT23.4, KT23.7): SKT23.5 writes the header as 0xF0, says
the highest bit is sent first, and lists the flags as bit 7 ch17, bit 6 ch18,
bit 5 frame lost, bit 4 failsafe. That is the same wire sequence as
SKT23.4 read in the opposite bit order: 0x0F sent least significant bit
first is 0xF0 sent most significant bit first, and its flag bits 7 to 4
are SKT23.4's bits 0 to 3. The judge follows the decoder (SKT23.1), which
packs least significant bit first, as SKT23.4 does.

## Tier 2 order T24: `adns5020` (Avago ADNS-5020 over spi)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT24.1 | Avago, "ADNS-5020-EN Optical Mouse Sensor, Data Sheet", AV02-0365EN, 24 Oct 2011 (Internet Archive's unmodified copy, `id_`, of 2013-05-30; docs.broadcom.com/docs/AV02-0365EN and avagotech.com/docs/AV02-0365EN answer plain curl with 404) | http://web.archive.org/web/20130530161909id_/http://www.avagotech.com/cs/Satellite?blobcol=urldata&...&blobwhere=1211077020360&ssbinary=true (the target of www.avagotech.com/docs/AV02-0365EN) | 099089d9bed773e9 | fetched 2026-12-17 |
| SKT24.2 | Avago product page "ADNS-5020-EN" (lists the data sheet as /docs/AV02-0365EN), Internet Archive `id_` copy of 2012-11-18 | http://web.archive.org/web/20121118155003id_/http://www.avagotech.com/pages/en/navigation_interface_devices/navigation_sensors/led-based_sensors/adns-5020-en/ | 494bc42a6da8d120 | fetched 2026-12-17 |
| SKT24.3 | Avago redirect page for /docs/AV02-0365EN (names the PDF "AV02-0365EN DS ADNS-5020-EN 24Oct2011.pdf"), Internet Archive `id_` copy of 2012-11-19 | http://web.archive.org/web/20121119024912id_/http://www.avagotech.com/docs/AV02-0365EN | 396bbc1c5a22b916 | fetched 2026-12-17 |
| SKT24.4 | sigrok decoders `adns5020` (pd.py, __init__.py) and `spi` (pd.py) at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/{adns5020,spi}/ | adns5020/pd.py c8722a6708c78648; spi/pd.py ef9cac5098404dc1 | read 2026-12-17 |

Files: `fetch/ADNS-5020-EN_AV02-0365EN.pdf`, `fetch/ds.txt` (its `pdftotext -layout`),
`fetch/av_adns5020_page.html`, `fetch/r2012.html`. Page 12 of the PDF was
also looked at as an image (the write-operation figure).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT24.1 | Three-wire port: SCLK (from the micro-controller), SDIO (data both ways), NCS (chip select, active low). The micro-controller always initiates. | TASK pins, role | SKT24.1 p.12 | "NCS: Chip select input (active low)." | verified |
| KT24.2 | Serial clock at most 1 MHz, 50 % duty cycle. | TASK rate (250 kHz chosen) | SKT24.1 p.9 | "Serial Port Clock Frequency fSCLK ... 1 MHz 50% duty cycle." | verified |
| KT24.3 | A write is two bytes from the micro-controller: address (7 bits) with 1 as its MSB, then data. | TASK framing; expected annotations | SKT24.1 p.12 | "byte contains the address (seven bits) and has a "1" as its MSB" | verified |
| KT24.4 | A read is the address byte with 0 as its MSB from the micro-controller, then a data byte the sensor drives on SDIO. | TASK framing; Sensor model | SKT24.1 p.13 | "The second byte contains the data and is driven by the ADNS-5020-EN" | verified |
| KT24.5 | The sensor samples SDIO on rising SCLK and outputs its bits on falling SCLK; a falling edge starts each bit, so SCLK idles high (SPI mode 3); bits go MSB first (A6..A0, D7..D0 in the figures). | TASK clock mode; decoder options cpol=1 cpha=1 | SKT24.1 p.12-13 | "the falling edge of SCLK is actually the start of the next read or write command" | verified |
| KT24.6 | Transactions should be framed by NCS; NCS raised during a transaction aborts it. | TASK framing | SKT24.1 p.12 | "all serial transactions should be framed by NCS" | verified |
| KT24.7 | SDIO setup 120 ns before rising SCLK; hold 0.5 us minimum. | timing test (setup 120 ns; hold raised to 1 us for the 1 MS/s bench) | SKT24.1 p.10 | "tsetup-SDIO 120 ns From data valid to SCLK rising edge." | verified |
| KT24.8 | Read: at least 4 us from the address byte's last rising SCLK to the data byte's first falling SCLK (tSRAD). | timing test; model | SKT24.1 p.10 | "SPI Read Address-Data Delay tSRAD 4 us" | verified |
| KT24.9 | tSWW 30 us (write's last data rising to next write's last data rising), tSWR 20 us (to next read's last address rising), tSRW/tSRR 500 ns (read's last rising to next command's first falling). | timing test | SKT24.1 p.10 | "SPI Time between Write Commands tSWW 30 us" | verified |
| KT24.10 | tNCS-SCLK 120 ns (NCS falling to first rising SCLK); tSCLK-NCS 120 ns for a read, 20 us for a write (last rising SCLK to NCS rising). | timing test (read raised to 1.96 us for the bench) | SKT24.1 p.10 | "SCLK to NCS Inactive (for write operation) tSCLK-NCS 20 us" | verified |
| KT24.11 | Sensor side: SDIO valid at most 120 ns after falling SCLK (tDLY-SDIO); SDIO high-Z at most 500 ns after NCS rises (tNCS-SDIO). | Sensor model (uses both maxima); TASK contention window | SKT24.1 p.10 | "NCS to SDIO High-Z tNCS-SDIO 500 ns From NCS rising edge" | verified |
| KT24.12 | Registers: 0x00 Product_ID ... 0x0d Mouse Control, 0x3a Chip_Reset, 0x3f Inv_Rev_ID, 0x63 Motion_Burst; 0x0c, 0x0e-0x39, 0x3b-0x3e, 0x40-0x62 reserved. | judge's addresses 0x00-0x63 | SKT24.1 p.16 | "0x63 Motion_Burst R 0x00" | verified |
| KT24.13 | Writing 0x5a to 0x3a resets the chip; bit 1 (PD) of 0x0d powers it down; wake-up takes 50-55 ms (tWAKEUP). | judge never sends these | SKT24.1 p.10, p.24 | "Write 0x5a to initiate chip RESET." | verified |
| KT24.14 | Reading 0x63 starts burst mode; the burst may be ended after Delta_X by raising NCS; NCS high at least 250 ns afterwards (tBEXIT). | a one-byte read of 0x63 is a valid ended burst; NCS high >= 1.96 us | SKT24.1 p.15 | "terminated anywhere in the sequence after the Delta_X value by bringing the NCS pin high" | verified |
| KT24.15 | The decoder `adns5020` stacks on `spi` and reads SDIO from spi's MOSI; it pairs bytes as (command, data): writes "Name: 0x.." (hex), reads "Name: n" (decimal); register > 0x63 is shown as "Unknown"; NCS rising after one byte gives the warning "Misplaced CS#!". | judge stack and expected texts; TASK | SKT24.4 | "Use MOSI for the SDIO shared line." | verified (pinned source) |
| KT24.16 | The data sheet fetched is the ADNS-5020-EN's (it obsoletes AV01-0327EN); that the plain ADNS-5020 the decoder names has the same serial port is not shown by any fetched source. No copy of AV01-0327EN was found on the Archive. | report.md | SKT24.1 last page | "Obsoletes AV01-0327EN" | unverified (same port as ADNS-5020) |

## Tier 2 order T25: `modbus` (Modbus RTU over uart)

modbus.org answered a plain `curl` of both specifications with HTTP 403
("blocked by the Web Application Firewall policy"). Following the brief,
no header was changed: both were taken from the Internet Archive's
unmodified copy (`id_`) of the same modbus.org URL, found through the
archive's availability API. No terms were shown or accepted. Copies and
`pdftotext -layout` extracts are in `fetch/`.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT25.1 | MODBUS Application Protocol Specification V1.1b3 (April 26, 2012), 50 pages | https://web.archive.org/web/20250822202352id_/https://www.modbus.org/docs/Modbus_Application_Protocol_V1_1b3.pdf (original: https://modbus.org/docs/Modbus_Application_Protocol_V1_1b3.pdf, 403 to plain curl) | bafbf4276ff5184e | fetched 2026-12-17 |
| SKT25.2 | MODBUS over Serial Line Specification and Implementation Guide V1.02 (Dec 20, 2006), 44 pages | https://web.archive.org/web/20250910152913id_/https://www.modbus.org/docs/Modbus_over_serial_line_V1_02.pdf (original: https://modbus.org/docs/Modbus_over_serial_line_V1_02.pdf, 403 to plain curl) | 85a91e278b26d68c | fetched 2026-12-17 |
| SKT25.3 | sigrok `modbus` decoder, pinned commit 71f4514 (`modbus/pd.py`, `__init__.py`) | ~/.cache/keyer-sigrok/71f4514/modbus/ | pd.py 4ff7eb94405cd6dd | read 2026-12-17 |
| SKT25.4 | sigrok `uart` decoder, pinned commit 71f4514 (`uart/pd.py`) | ~/.cache/keyer-sigrok/71f4514/uart/ | pd.py 67655f53162c531b | read 2026-12-17 |

The modbus decoder's own docstring names no reference document; its
comments point to "the Modbus specification" (SKT25.2 for the CRC and the
3.5/1.5 character rules).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT25.1 | An RTU frame is slave address, function code, data, CRC (low, high) | TASK frame; judge `adu` | SKT25.2 p.13 fig. 12 | "Slave Address Function Code Data CRC ... CRC Low CRC Hi" | verified |
| KT25.2 | Slave addresses are 1 to 247; 0 is broadcast | TASK; judge `make_plan` (1..247, no broadcast sent) | SKT25.2 p.7 | "Each slave must have an unique address (from 1 to 247)" | verified |
| KT25.3 | RTU character: 1 start, 8 data LSB first, 1 parity, 1 stop (11 bits); even parity is the default | TASK; judge `char_bits`, `CHAR`, uart `parity=even` | SKT25.2 p.12 | "8 data bits, least significant bit sent first" / "The default parity mode must be even parity." | verified |
| KT25.4 | Frames are separated by at least 3.5 character times of silence (t3.5) | TASK timing 3; judge `T35` | SKT25.2 p.13 | "message frames are separated by a silent interval of at least 3.5 character times" | verified |
| KT25.5 | More than 1.5 character times of silence between characters makes a frame incomplete (t1.5) | TASK timing 4; judge `T15` | SKT25.2 p.13 | "If a silent interval of more than 1.5 character times occurs between two characters" | verified |
| KT25.6 | 9600 and 19200 bit/s are required; 19200 is the default | TASK; judge `BAUD` | SKT25.2 p.20 s.3.2 | "9600 bps and 19.2 Kbps are required and 19.2 is the required default" | verified |
| KT25.7 | A transmitter's rate is within 1% (a receiver accepts 2%) | TASK timing 2; judge `RATE_TOL` | SKT25.2 p.20 s.3.2 | "must be respected better than 1% in transmission situation" | verified |
| KT25.8 | At 19200 and below, t1.5 and t3.5 are strict (fixed 750 us / 1.75 ms only above 19200) | TASK; judge uses 16.5 and 38.5 bit times | SKT25.2 p.13 | "these two timers must be strictly respected when the baud rate is equal or lower than 19200" | verified |
| KT25.9 | CRC-16: preset 0xFFFF, XOR each byte into the low byte, 8 right shifts, XOR 0xA001 on a 1 shifted out | TASK; judge `crc16` | SKT25.2 p.39 (6.2.2) | "Exclusive OR the CRC register with the polynomial value 0xA001" | verified |
| KT25.10 | The CRC's low byte is sent first, then the high byte | TASK; judge `adu` | SKT25.2 p.14 | "the low–order byte of the field is appended first, followed by the high–order byte" | verified |
| KT25.11 | Function 03: request start address and quantity (1 to 125); response byte count 2N then registers, high byte first | TASK; judge `make_plan`, `expected_texts` | SKT25.1 p.15 s.6.3 | "For each register, the first byte contains the high order bits" | verified |
| KT25.12 | Function 06: the normal response is an echo of the request | TASK; judge `make_plan` | SKT25.1 p.19 s.6.6 | "The normal response is an echo of the request" | verified |
| KT25.13 | An exception response's function code is the request's + 0x80 | TASK; judge `make_plan` | SKT25.1 p.9 | "the exception function code = the request function code + 0x80" | verified |
| KT25.14 | Exception code 01 is ILLEGAL FUNCTION (function not allowed for the server) | TASK; judge `make_plan` | SKT25.1 p.48 s.7 | "01 ILLEGAL FUNCTION The function code received in the query is not an" | verified |
| KT25.15 | A request with a communication error (parity, CRC) gets no response | TASK; judge (bad-CRC requests) | SKT25.1 p.47 s.7 | "detects a communication error (parity, LRC, CRC, ...), no response is returned" | verified |
| KT25.16 | A frame not addressed to the device is discarded | TASK; judge (request for another address) | SKT25.2 p.14 | "If not the frame is discarded." | verified |
| KT25.17 | Addresses and data are big-endian | TASK | SKT25.1 p.5 s.4.2 | "MODBUS uses a 'big-Endian' representation for addresses and data items" | verified |
| KT25.18 | CRC example: frame 02 07 gives 0x1241 (sent 41 12); 11 03 00 6B 00 03 then 76 87 is the judge's `crc16` applied to the SKT25.1 6.3 example request, not a quoted value | TASK; judge self-check of `crc16` | SKT25.2 p.39, p.41 | "Example of CRC calculation (frame 02 07)" / "if the CRC value is 1241 hex" | verified (02 07); computed (11 03 ...) |
| KT25.19 | A slave transmits only in answer to a request | TASK timing 5 | SKT25.2 p.7 | "The slave nodes will never transmit data without receiving a request" | verified |
| KT25.20 | After power-up a node waits t3.5 before it is idle (ready) | TASK (first request 60 bit times in) | SKT25.2 p.14 | "Transition from "Initial State" to "Idle" state needs t3.5 time-out expiration" | verified |
| KT25.21 | The client's response time-out is left to the application | TASK timing 3 (the judge's 80 bit times) | SKT25.2 p.9 | "Value of the Response time-out is application dependant." | verified |
| KT25.22 | Decoder: options `scchannel` (default RX), `cschannel` (default TX), `framegap` 28 bit times; a gap over framegap starts a new frame; bit length taken from the first start or stop bit | judge `STACK`, TASK | SKT25.3 pd.py `options`, `decode_adu` | "{'id': 'framegap', 'desc': 'Inter-frame bit gap', 'default': 28}" | verified |
| KT25.23 | Decoder: a frame is closed (short-frame and "Frame contains error" marks) only when the next frame on its line starts, so the last frame is never closed | judge (content compared in full, error marks matched to the client's bad requests) | SKT25.3 pd.py `close` | "TODO: Figure out how to make this happen for last message." | verified |
| KT25.24 | Decoder texts: server->client 03, 06 and exception responses, client->server 03, 04, 06, 16 requests ("CRC correct" / "CRC should be a b") | judge `expected_texts` | SKT25.3 pd.py `parse_*`, `check_crc` | "self.puti(byte_to_put, 'crc', 'CRC correct')" | verified (and on the judge's own waveform) |
| KT25.25 | uart decoder: options baudrate, parity (`even`), rx/tx channels; it hunts for a falling edge, so the rise of TX after reset is not a start bit | judge `STACK`; TASK timing 1 | SKT25.4 pd.py `get_wait_cond` | "return {rxtx: 'r' if inv else 'f'}" | verified (self-check with the rise at one bit time) |

Nothing used is unverified. The 80 bit-time response deadline, the 50
bit-time quiet period, the 60 bit-time first request, the 0 to 10 bit
silences inside requests and the 4.8 MHz RTL clock are the judge's own
choices, not facts; TASK.md says so where it uses the deadline.

## Tier 2 order T26: `jtag_ejtag` (MIPS EJTAG over jtag)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT26.1 | MIPS32 M4K Processor Core Software User's Manual, MIPS document MD00249, revision 02.03 (29 Aug 2008); chapter 8 "EJTAG Debug Support" restates the EJTAG TAP, instructions and registers | https://s3-eu-west-1.amazonaws.com/downloads-mips/documents/MD00249-2B-M4K-SUM-02.03.pdf (live: plain curl gets 301 to s3.amazonaws.com, then 403) via the Internet Archive's unmodified copy http://web.archive.org/web/20180823042057id_/... | f66899afe68c5395 | fetched 2026-12-17 |
| SKT26.2 | EJTAG Implementation Application Note, MIPS document MD00071, revision 01.00; its Table 1 reproduces the EJTAG specification's TAP timing | https://s3-eu-west-1.amazonaws.com/downloads-mips/mips-documentation/mips_ejtag_implementation_application_note.pdf (live: 301 then 403) via http://web.archive.org/web/20250813222432id_/... | 728e92f2f2a6d290 | fetched 2026-12-17 |
| SKT26.3 | EJTAG Specification, MIPS document MD00047 (the primary source asked for). **Not obtained.** https://www.mips.com/?do-download=ejtag-specification answers with the mips.com home page (downloads sit behind a registration form, not filled in); every archived mips.com copy (getDownload links of revisions 02.61, 02.62, 03.10; /auth/MD00047-2B-EJTAG-SPC-05.06.pdf) is a redirect to login_form or a 404; no copy under the downloads-mips S3 bucket in the Internet Archive's index. | (see left) | home page 2a7b45bcd30f67a4 | fetched 2026-12-17 |
| SKT26.4 | sigrok decoders at the pinned commit 71f4514: `jtag_ejtag/pd.py` and `jtag/pd.py` | ~/.cache/keyer-sigrok/71f4514/ | f100de98ea369ede (jtag_ejtag), 5fa87fb036899270 (jtag) | read 2026-12-17 |

IEEE 1149.1 (the JTAG standard itself) is behind a paywall and was not
fetched; TAP facts below come from SKT26.1, which restates them. A fourth
MIPS document (MIPS Debug Low-Level Bring-Up Guide 2.6, archived copy) came
back truncated at 1 MiB and was not used.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT26.1 | The EJTAG TAP signals are TCK, TMS, TDI, TDO, and an optional TRST_N. | TASK pins | SKT26.1 Table 8.26 | "5-pin industry standard JTAG Test Access Port (TCK, TMS, TDI, TDO, TRST_N) interface" | verified |
| KT26.2 | TMS and TDI are sampled on the rising edge of TCK; TDO changes on the falling edge. | TASK wire rules; Target model; judge's probe waveform | SKT26.1 8.4.2 | "TMS and TDI are sampled on the rising edge of TCK, while TDO changes" | verified |
| KT26.3 | The TAP state machine: TMS at each rising TCK edge moves Run-Test/Idle, Select-DR/IR-Scan, Capture, Shift, Exit1, Pause, Exit2, Update, Test-Logic-Reset as in the standard diagram (e.g. Capture-DR with TMS low goes to Shift-DR, Shift-DR with TMS high to Exit1-DR). | TASK paths; Target model (`TAP_NEXT`); timing test (`tap_walk`) | SKT26.1 8.4.2.1 to 8.4.2.16 | "the controller transitions to the Shift_DR state" (Capture_DR, TMS sampled LOW) | verified |
| KT26.4 | Test-Logic-Reset is entered by holding TMS high for at least five rising TCK edges. | TASK command 0x40 | SKT26.1 8.4.2.1 | "when the TMS input is held HIGH for at least five rising edges of TCK" | verified |
| KT26.5 | The instruction register is 5 bits; Capture-IR (and Test-Logic-Reset) loads 00001. | TASK IR scan and its reply; Target model | SKT26.1 8.5.1 | "The Instruction register is 5 bits wide." | verified |
| KT26.6 | Instruction codes: IDCODE 0x01, IMPCODE 0x03, ADDRESS 0x08, DATA 0x09, CONTROL 0x0A, ALL 0x0B, EJTAGBOOT 0x0C, NORMALBOOT 0x0D, FASTDATA 0x0E, TCBCONTROLA/B 0x10/0x11, TCBDATA 0x12, BYPASS 0x1F; unused codes act as BYPASS. | TASK; message generator; Target model | SKT26.1 Table 8.27, 8.4.3 | "0x0A CONTROL Select EJTAG Control register" | verified |
| KT26.7 | IDCODE, IMPCODE, ADDRESS, DATA and the EJTAG Control register are each 32 bits. | TASK; data-scan lengths | SKT26.1 8.4.3.2 to 8.4.3.6, 8.5.2 | "The EJTAG Probe shifts 32 bits of TDI data into the EJTAG Control register" | verified |
| KT26.8 | FASTDATA puts the Data register (32 bits) and the 1-bit Fastdata register (SPrAcc) in the path TDI, Data, Fastdata, TDO: 33 bits, SPrAcc shifted first. SPrAcc 0 shifted in requests completion of the pending access. | TASK; Target model | SKT26.1 8.4.3.10, 8.5.4, Figure 8.3 | "The width of the Fastdata register is 1 bit." | verified |
| KT26.9 | EJTAG Control register fields: Rocc 31, Psz 30:29, Doze 22, Halt 21, PerRst 20, PRnW 19, PrAcc 18, PrRst 16, ProbEn 15, ProbTrap 14, EjtagBrk 12, DM 3 (others reserved in the M4K). | TASK; Target model | SKT26.1 Table 8.30 | "PrAcc 18 Processor Access (PA)" | verified |
| KT26.10 | The probe ends a processor access by writing PrAcc = 0; writing 1 is ignored; not accepted while Rocc is set. | Target model | SKT26.1 Table 8.30 | "The probe's software must clear this bit to 0 to indicate the end of the PA." | verified |
| KT26.11 | The Control register is not updated at Update-DR unless Rocc is 0 or written 0. | Target model | SKT26.1 8.5.2.4 | "not updated in the Update-DR state unless the Reset occurred (Rocc) bit 31" | verified |
| KT26.12 | Registers shift least significant bit first (bit 0 is the first bit out). | TASK bit order | SKT26.1 8.4.3.7 (said of ALL; the same order holds for every register: Figure 8.3, Fastdata first) | "The first bit shifted out is bit 0." | verified for ALL and FASTDATA; general rule is IEEE 1149.1, **unverified** |
| KT26.13 | TAP timing: TCK cycle at least 25 ns, high and low at least 10 ns each, TMS/TDI setup 5 ns before and hold 3 ns after rising TCK, TDO valid at most 5 ns after falling TCK. No maximum TCK period is listed. | TASK rate and limits | SKT26.2 Table 1 | "TTCKcyc TCK cycle time 25 ns" | verified (as reproduced in MD00071) |
| KT26.14 | TCK is independent of the processor clock: the probe chooses it. That any TCK slower than the maximum is allowed (a static TAP) is IEEE 1149.1. | TASK rate (250 kHz) | SKT26.1 Table 8.26 | "the EJTAG probe can drive TCK independently of the processor clock frequency" | first part verified; "no minimum rate" **unverified** |
| KT26.15 | Test-Logic-Reset resets the instruction register to IDCODE. (8.4.2.1 of the same manual says BYPASS is forced into the output latches; the model follows the two statements that say IDCODE.) | Target model | SKT26.1 8.4.2, 8.5.1 | "The TAP instruction register is thereby reset to IDCODE." | verified, with the conflict noted |
| KT26.16 | IDCODE bit 0 reads 1. | Target model's IDCODE value | SKT26.1 Table 8.28 | "R 0 reserved R 1" | verified |
| KT26.17 | IMPCODE: EJTAGver at 31:29 (2 = version 2.6), NoDMA at 14. | Target model's IMPCODE value | SKT26.1 Table 8.29 | "EJTAGver 31:29 EJTAG Version." | verified |
| KT26.18 | The Bypass register is one bit. | Target model | SKT26.1 8.5.2.1 | "The Bypass register consists of a single scan register bit." | verified (its capture value 0 is IEEE 1149.1, **unverified**; model only) |
| KT26.19 | TDO is 3-stated when no data is shifted out. | TASK (the judge's target holds TDO high then) | SKT26.1 Table 8.26 | "When no data is shifted out, the TDO is 3-stated." | verified |

### Decoder facts (the pinned code, SKT26.4)

| id | fact | used at |
|---|---|---|
| KT26.20 | `jtag` starts in RUN-TEST/IDLE, acts on rising TCK only, collects TDI/TDO in SHIFT and EXIT1 and drops the last bit at UPDATE: a pass through Exit1, Pause adds a bit to the scan. | TASK (no Pause; reset first) |
| KT26.21 | `jtag` puts 'NEW STATE UPDATE-DR' before the scan's 'DR TDI'/'DR TDO', so `jtag_ejtag` names (and splits into Control fields) the previous DR scan under the instruction current at this Update-DR. | judge prediction (`expected`), report |
| KT26.22 | `jtag_ejtag` reports "Error: length != 32" for a CONTROL Update-DR after a scan that is not 32 bits, and fails with an exception on a FASTDATA scan under 33 bits. | message generator; report |
| KT26.23 | `jtag_ejtag` knows the codes of KT26.6 plus PCSAMPLE 0x14, TCBCONTROLC-E 0x13/0x15/0x16, FDC 0x17, and 'Free' 0x00/0x02/0x1C; other codes are shown as hex. Only IDCODE, IMPCODE, ADDRESS, DATA, CONTROL, FASTDATA select a register it names. | judge prediction |

## Tier 2 order T27: `hdcp` (HDCP register traffic over i2c on the HDMI DDC)

All fetched with plain curl on 2026-12-17 into `fetch/` (no form, no terms
page, no account, default headers). The PDFs carry an "as is" notice and
the HDCP 1.4 one states that implementing HDCP requires a DCP licence
(KT27.29); reading them accepted nothing.

### Sources

| id | document | URL / path | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT27.1 | sigrok `hdcp` decoder, pinned commit 71f4514 (`pd.py`, `__init__.py`) | `~/.cache/keyer-sigrok/71f4514/hdcp/` | pd.py `91a9b1c8b8d4b16d` | pinned copy, read 2026-12-17 |
| SKT27.2 | sigrok `i2c` decoder, pinned commit 71f4514 | `~/.cache/keyer-sigrok/71f4514/i2c/` | pd.py `b6899137fb5b5054` | pinned copy, read 2026-12-17 |
| SKT27.3 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021 (repo FACTS S8, same hash) | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f65584e06` | fetched 2026-12-17 |
| SKT27.4 | DCP LLC, High-bandwidth Digital Content Protection System, Revision 1.4, 8 July 2009 | <https://www.digital-cp.com/sites/default/files/specifications/HDCP%20Specification%20Rev1_4_Secure.pdf> | `493d42d09b487d1a` | fetched 2026-12-17 |
| SKT27.5 | DCP LLC, HDCP Mapping HDCP to HDMI, Revision 2.2 (title page 13 February 2013; the decoder's own reference) | <https://www.digital-cp.com/sites/default/files/specifications/HDCP%20on%20HDMI%20Specification%20Rev2_2_Final1.pdf> | `ca22da360f3dd800` | fetched 2026-12-17 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT27.1 | The HDCP Receiver's I2C address is 0x74 as an 8-bit address with R/W = 0 (7-bit 0x3A); it acts only as a slave | TASK pins/protocol; judge `ADDR7`, `Receiver` | SKT27.4 §2.6; SKT27.5 §2.14 | "for the primary link is 0111010x binary, or 0x74" | verified |
| KT27.2 | Multi-byte port values are little-endian | judge `hdcp_text` (Bstatus, RxStatus) | SKT27.4 §2.6; SKT27.5 §2.14 | "Multi-byte values are stored in little-endian format." | verified |
| KT27.3 | A read is combined format: offset written, repeated START, data read; the master NACKs the last byte, then STOP; multi-byte reads auto-increment | TASK read format; judge `i2c_texts`, `model_bus`, `Port` | SKT27.4 §2.6 Fig. 2-11; SKT27.5 §2.14 Fig. 2.21 | "followed by a repeated start condition (Sr) and the data read" | verified |
| KT27.4 | A write is S, address W, offset, data bytes each acknowledged, P; multi-byte writes auto-increment | TASK write format; judge `i2c_texts`, `Port` | SKT27.4 §2.6 Fig. 2-12; SKT27.5 Fig. 2.22 | "the HDCP port must support multi-byte writes with auto-increment" | verified |
| KT27.5 | HDCP 1.4 port: Bksv 0x00 (5, Rd), Ri' 0x08 (2), Pj' 0x0A (1), Aksv 0x10 (5, Wr), Ainfo 0x15 (1, Wr), An 0x18 (8, Wr), V'.H0 0x20 (4), Bcaps 0x40 (1), Bstatus 0x41 (2), KSV FIFO 0x43 | TASK scenario; judge `scenario` | SKT27.4 Table 2-2 | "0x41 Bstatus 2 Rd Refer to Table 2–4 for definitions." | verified |
| KT27.6 | Bstatus: DEVICE_COUNT bits 6:0, DEPTH bits 10:8, HDMI_MODE bit 12 | judge `scenario`, `hdcp_text` | SKT27.4 Table 2-4 | "DEPTH 10:8 Rd Three-bit repeater cascade depth." | verified |
| KT27.7 | The KSV FIFO holds DEVICE_COUNT x 5 bytes read in one auto-incrementing access; the offset does not move through it | judge `scenario`, `Port` | SKT27.4 Table 2-2, §2.6 | "All bytes (DEVICE_COUNT * 5) must be read in a single, auto-" | verified |
| KT27.8 | A KSV has 20 ones and 20 zeros | judge `ksv` (Bksv, Aksv, FIFO values) | SKT27.4 Table 2-2 | "Valid KSVs contain 20 ones and 20 zeros" | verified |
| KT27.9 | HDCP 2.2: the transmitter's I2C clock is at least 50 kHz | TASK rate; judge `PERIOD_MAX` | SKT27.5 §2.14 | "Minimum frequency to be used by the HDCP Transmitter ... must be 50kHz" | verified (the judge reads it as every clock period, rise to rise, at most 20 us) |
| KT27.10 | Bcaps FAST = 0 means 100 kHz is the maximum rate; 400 kHz only if every device on the bus can | TASK rate (Standard-mode chosen) | SKT27.4 Table 2-2 | "When zero, 100 KHz is the maximum transfer rate supported." | verified |
| KT27.11 | HDCP 2.2 port: HDCP2Version 0x50 (bit 2 = supports HDCP 2.2), Write_Message 0x60, RxStatus 0x70 (2 bytes: REAUTH_REQ bit 11, READY bit 10, Message_Size bits 9:0), Read_Message 0x80; 0x60 and 0x80 do not auto-increment; bytes read past the message are 0 | TASK scenario; judge `scenario`, `Port` | SKT27.5 Table 2.7, Table 2.8 | "Note, there is no auto-increment of the I2C offset address." | verified |
| KT27.12 | Messages: AKE_Init msg_id 2 + rtx 8 + TxCaps 3 (VERSION 0x02); LC_Init msg_id 9 + rn 8; AKE_Send_Pairing_Info msg_id 8 + Ekh_km 16 | judge `scenario` | SKT27.5 §4.2.1, 4.2.6, 4.2.7 | "The HDCP Transmitter must set VERSION to 0x02" | verified |
| KT27.13 | START: SDA falls while SCL high; STOP: SDA rises while SCL high | TASK; judge `timing_problems`, `Receiver` | SKT27.3 §3.1.4 | "A HIGH to LOW transition on the SDA line while SCL is HIGH" | verified |
| KT27.14 | SDA is stable while SCL is high and changes only while SCL is low | TASK; judge `timing_problems` | SKT27.3 §3.1.3 | "The data on the SDA line must be stable during the HIGH period" | verified |
| KT27.15 | Bytes are 8 bits, most significant bit first, each followed by an acknowledge clock | TASK; judge `model_bus`, `Receiver` | SKT27.3 §3.1.5 | "Data is transferred with the Most Significant Bit (MSB) first" | verified |
| KT27.16 | ACK is SDA held low during the ninth clock, NACK is SDA high; the master makes every clock; a master-receiver NACKs to end the transfer | TASK; judge `i2c_texts`, `Receiver` | SKT27.3 §3.1.6 | "A controller-receiver must signal the end of the transfer to the target transmitter." | verified |
| KT27.17 | Lines are pulled up; outputs are open drain (wired AND); a single controller's SCL may be push-pull if nothing stretches the clock | TASK pins; judge `Receiver` contention check | SKT27.3 §3.1.1 | "the controller's SCL output can be a push-pull driver design" | verified |
| KT27.18 | R/W bit: 0 = write, 1 = read, after the 7-bit address | TASK; judge `i2c_texts` | SKT27.3 §3.1.10 | "a 'zero' indicates a transmission (WRITE), a 'one' indicates a request" | verified |
| KT27.19 | Standard-mode fSCL 0 to 100 kHz | TASK rate; judge `PERIOD_MIN` | SKT27.3 Table 11 | "fSCL SCL clock frequency 0 100" | verified |
| KT27.20 | tHD;STA >= 4.0 us (START or Sr to the first clock's fall) | TASK timing; judge `T_HD_STA` | SKT27.3 Table 11 | "tHD;STA hold time (repeated) START ... 4.0" | verified |
| KT27.21 | tLOW >= 4.7 us | TASK; judge `T_LOW` | SKT27.3 Table 11 | "tLOW LOW period of the SCL clock 4.7" | verified |
| KT27.22 | tHIGH >= 4.0 us | TASK; judge `T_HIGH` | SKT27.3 Table 11 | "tHIGH HIGH period of the SCL clock 4.0" | verified |
| KT27.23 | tSU;STA >= 4.7 us (SCL high to the Sr's SDA fall) | TASK; judge `T_SU_STA` | SKT27.3 Table 11 | "tSU;STA set-up time for a repeated START condition 4.7" | verified |
| KT27.24 | tHD;DAT >= 0 for I2C-bus devices, measured from SCL's fall (the judge asks for at least one core cycle) | TASK; judge `timing_problems` (same-cycle check) | SKT27.3 Table 11 and note [1] | "measured from the falling edge of SCL" | verified |
| KT27.25 | tSU;DAT >= 250 ns | TASK; judge `T_SU_DAT` | SKT27.3 Table 11 | "tSU;DAT data set-up time 250" | verified |
| KT27.26 | tSU;STO >= 4.0 us | TASK; judge `T_SU_STO` | SKT27.3 Table 11 | "tSU;STO set-up time for STOP condition 4.0" | verified |
| KT27.27 | tBUF >= 4.7 us between a STOP and the next START | TASK; judge `T_BUF` | SKT27.3 Table 11 | "tBUF bus free time between a STOP and START condition 4.7" | verified |
| KT27.28 | tVD;DAT and tVD;ACK <= 3.45 us (SCL low to SDA valid) | TASK; judge `T_VD_DAT` | SKT27.3 Table 11, notes [10], [11] | "tVD;DAT = time for data signal from SCL LOW to SDA output" | verified |
| KT27.29 | Implementing the HDCP specification requires a licence from DCP LLC | report.md doubts | SKT27.4 front matter | "Implementation of this specification requires a license from the Digital Content Protection LLC." | verified |
| KT27.30 | The `hdcp` decoder follows only address 0x3A (shifted), annotates a read only when the offset write is followed by a repeated START, starts a write's data only at offsets 0x10, 0x15, 0x18, 0x60, ends an annotation at NACK or STOP, and names offsets and msg_ids from its own tables | TASK decoder notes; judge `NAMES`, `MSG`, `hdcp_text` | SKT27.1 `pd.py` | "if databyte in (0x10, 0x15, 0x18, 0x60):" | verified (decoder source) |
| KT27.31 | The `i2c` decoder samples SDA on SCL's rise and finds START/STOP as SDA edges while SCL is high; annotations: Start, Start repeat, Address read/write, Read/Write bit, ACK/NACK, Data read/write, Stop | judge `i2c_texts` | SKT27.2 `pd.py` | "Wait for a START condition (S): SCL = high, SDA = falling." | verified (decoder source) |

## Tier 2 order T29: `avr_isp` (AVR In-System Programming over spi)

Every source below was fetched with plain curl on 2026-12-17 into `fetch/`
(no header changes, no terms accepted). The PDFs were read through
`pdftotext -layout` (the `.txt` files beside them).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT29.1 | Atmel ATtiny25/45/85 datasheet, 2586Q-AVR-08/2013, chapter 20.5 "Serial Downloading", 21.8 "Serial Programming Characteristics" | https://ww1.microchip.com/downloads/en/DeviceDoc/Atmel-2586-AVR-8-bit-Microcontroller-ATtiny25-ATtiny45-ATtiny85_Datasheet.pdf | 0e3fa6a7d608 | fetched 2026-12-17 |
| SKT29.2 | Atmel application note AVR910 "In-System Programming", Atmel-0943F-11/2016 | https://ww1.microchip.com/downloads/en/AppNotes/Atmel-0943-In-System-Programming_ApplicationNote_AVR910.pdf | 546f9ee37d44 | fetched 2026-12-17 |
| SKT29.3 | Atmel ATmega328P automotive datasheet, Atmel-7810 (signature table, serial programming algorithm) | https://ww1.microchip.com/downloads/en/DeviceDoc/Atmel-7810-Automotive-Microcontrollers-ATmega328P_Datasheet.pdf | fb84858d0b12 | fetched 2026-12-17 |
| SKT29.4 | sigrok `avr_isp` decoder at the pinned commit 71f4514: `avr_isp/pd.py`, `avr_isp/parts.py` | ~/.cache/keyer-sigrok/71f4514/avr_isp/ (scripts/sigrok_decoders.sh) | pd.py a66ea0e1ee25, parts.py 061b51fffa5c | read 2026-12-17 |
| SKT29.5 | sigrok `spi` decoder at 71f4514: `spi/pd.py` (the layer `avr_isp` stacks on; it stacks on nothing) | ~/.cache/keyer-sigrok/71f4514/spi/ | ef9cac509840 | read 2026-12-17 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT29.1 | Serial programming is an SPI bus (SCK in, MOSI in, MISO out) used while RESET is low. | TASK roles/pins; judge STACK (RESET as CS#) | SKT29.1 20.5 | "can be programmed using the serial SPI bus while RESET is pulled to GND" | verified |
| KT29.2 | Power-up: RESET and SCK held at 0; otherwise RESET gets a positive pulse after SCK is 0. | judge `programmer` (session 1 at power-up, later sessions after a pulse) | SKT29.1 20.5.1 step 1 | "apply power between VCC and GND while RESET and SCK are set to “0”" | verified |
| KT29.3 | The programmer waits at least 20 ms after RESET low before Programming Enable. The judge's programmer waits 20 us (stricter on the target). | TASK "Wire timing"; T_LEAD | SKT29.1 20.5.1 step 2; SKT29.2 3 | "Wait for at least 20 ms and enable serial programming" | verified (relaxed on the programmer's side) |
| KT29.4 | The target clocks data in on SCK rising and clocks data out on SCK falling. | TASK; timing test; spi mode 0 | SKT29.1 20.5.1; SKT29.3 | "When reading data from the ATtiny25/45/85, data is clocked on the falling edge of SCK." | verified |
| KT29.5 | Instructions are four bytes. Read instructions (data out in byte 4): $30 signature, $50 00 fuse low, $58 08 fuse high, $50 08 extended fuse, $58 00 lock, $A0 EEPROM, $20/$28 flash low/high. Others: $AC 53 Programming Enable, $AC 80 Chip Erase, $40/$48 load page, $4C write page. | TASK instruction list; `READS`; `session()` | SKT29.1 table 20-12; SKT29.2 3.1 | "Read Signature Byte $30 $00 0000 000aa data byte out" | verified |
| KT29.6 | ATtiny85 signature is 0x1E 0x93 0x0B. | rtl_case; FALLBACK_PARTS | SKT29.1 20.3.1 | "ATtiny85 0x1E 0x93 0x0B" | verified |
| KT29.7 | ATmega328P signature is 0x1E 0x95 0x0F. | FALLBACK_PARTS | SKT29.3 | "ATmega328P 0x1E 0x95 0x0F" | verified |
| KT29.8 | SCK low and high periods must exceed 2 target CPU cycles (fck < 12 MHz): 4 us phases (125 kHz) suit a 1 MHz target. | TASK rate; T_PHASE | SKT29.1 20.5 | "Low: > 2 CPU clock cycles for fck < 12 MHz" | verified |
| KT29.9 | SCK low to MISO valid: at most 100 ns on a real ATtiny85. The judge allows 1 us (its programmer samples MISO at the rising edge, 4 us after the fall). | TASK tolerances; T_MISO; timing test | SKT29.1 table 21-11 | "tSLIV SCK Low to MISO Valid 100 ns" | verified (relaxed, see report) |
| KT29.10 | Each byte the target returns is the byte it received in the byte before; byte 4 of a read is the memory byte. | TASK echo rule; `miso_bytes`, `target_model` | SKT29.2 3.1 | "The data returned from the target is usually the data sent in the previous byte." | verified |
| KT29.11 | When in sync the second byte ($53) of Programming Enable echoes while the third byte is sent; out of sync, the programmer pulses RESET high and starts again. | TASK; judge (decoder warning) | SKT29.1 20.5.1 step 3; SKT29.2 2.3 | "If the 0x53 did not echo back, give RESET a positive pulse" | verified |
| KT29.12 | The target is in serial programming mode only while RESET is low; a Chip Erase ends only when RESET is released. | TASK RESET rule; Chip Erase last in a session | SKT29.2 2.2, 3.4.3 | "will enter the Serial Programming mode only when its reset line is active (low)" | verified |
| KT29.13 | Bytes go MSB first on MOSI and MISO. | TASK; spi `bitorder=msb-first` | SKT29.2 3.1 | "sent on MOSI and MISO lines with the most significant bit (MSB) first" | verified |
| KT29.14 | Vendor code $1E means Atmel ($00: locked). | session(); TASK | SKT29.2 table 3-2 | "$1E indicates manufactured by Atmel." | verified |
| KT29.15 | Write delays (tWD_FLASH 4.5 ms, tWD_ERASE 9 ms) are the programmer's to wait; the judge's programmer does not wait them (the emulated target needs none). | report doubts | SKT29.1 table 20-11 | "tWD_FLASH 4.5 ms" | verified (not applied) |
| KT29.16 | `avr_isp` groups every four SPI bytes into one instruction and ignores CS# (RESET) changes. | judge: sessions carry whole instructions | SKT29.4 pd.py `decode` | "# All commands consist of 4 bytes." | verified (source code) |
| KT29.17 | `avr_isp` looks the vendor code up in a two-entry table; any other value raises KeyError (the decoder stops). | judge counts a decoder failure as a failure; TASK | SKT29.4 pd.py | "v = vendor_code[self.vendor_code]" | verified (source code) |
| KT29.18 | `avr_isp` checks the echo: PE reply bytes 2-4 = AC 53 cmd[2]; signature replies byte 2 = $30, byte 3 = cmd[1], byte 1 = the previous signature read's byte 4 sent; Chip Erase reply AC, bit 7, cmd[2]. Signature reads must come as 0, 1, 2 in a row. | TASK; session order | SKT29.4 pd.py handlers | "if ret[1:4] != [0xac, 0x53, cmd[2]]:" | verified (source code) |
| KT29.19 | `avr_isp` decodes $AC with bit 7 of byte 2 set as Chip Erase (so Write Fuse/Lock read as Chip Erase) and calls $F0, $C0, $C1, $C2, $38, $4D unknown (a warning): the judge sends none of these. | `session()`; report | SKT29.4 pd.py `handle_command` | "elif cmd[0] == 0xac and (cmd[1] & (1 << 7)) == (1 << 7):" | verified (source code) |
| KT29.20 | `spi` samples MISO and MOSI on the rising SCK edge in mode 0, only while CS# is asserted, and restarts its bit count on every CS# change. | judge STACK; TASK | SKT29.5 pd.py `find_clk_edge` | "if mode == 0 and clk == 0:   # Sample on rising clock edge" | verified (source code) |
| KT29.21 | Minimum RESET pulse width tRST is 2.5 us (VCC = 3 V); the judge's RESET pulse is 60 us or more. | T_RESET_HIGH | SKT29.1 table 21-4 | "Minimum pulse width on RESET Pin" (tRST, 2.5 µs at VCC = 3 V) | verified |

Nothing used is `unverified`.

## Tier 2 order T28: `lin` (LIN over uart)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT28.1 | LIN Specification Package, Revision 2.2A, LIN Consortium, 2010-12-31 (194 pages). The lin-cia.org URL is the one CiA links; plain curl got 404 there, so this is the Internet Archive's unmodified copy (snapshot 2026-10-16) | https://web.archive.org/web/20261016032300id_/https://www.lin-cia.org/fileadmin/microsites/lin-cia.org/resources/documents/LIN_2.2A.pdf | e5e1a4ad3615 | fetched 2026-12-17 |
| SKT28.2 | CAN in Automation, "LIN Standards" page (LIN history, ISO 17987 successor) | https://www.lin-cia.org/standards/ | 8715dd2c919c | fetched 2026-12-17 |
| SKT28.3 | Texas Instruments TLIN1029-Q1 LIN transceiver datasheet, SLLSEY5F (revised May 2022) | https://www.ti.com/lit/ds/symlink/tlin1029-q1.pdf | a240ef287c3c | fetched 2026-12-17 |
| SKT28.4 | sigrok `lin` decoder at the pinned commit 71f4514, `lin/pd.py` (the judge) | ~/.cache/keyer-sigrok/71f4514/lin/pd.py (local pinned copy) | e0b3eaac36ad | read 2026-12-17 |
| SKT28.5 | sigrok `uart` decoder at the pinned commit 71f4514, `uart/pd.py` (the layer below) | ~/.cache/keyer-sigrok/71f4514/uart/pd.py (local pinned copy) | 67655f53162c | read 2026-12-17 |

Not fetched: ISO 17987 (paywalled, not attempted). The LIN 2.1 link on the
CiA page returned 404. The decoder cites no references of its own.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT28.1 | LIN bit rates are 1 to 20 kbit/s; the judge uses 19200 | TASK rate; judge `BAUD` | SKT28.1 s6.3 p112 | "specified in the range of 1 to 20 kbit/s" | verified |
| KT28.2 | A master node's bit rate is within 0.5 % of nominal | TASK tolerances; judge `TOL` | SKT28.1 Table 6.1 p113 | "Master node (deviation from nominal bit rate) FTOL_RES_MASTER <0.5%" | verified |
| KT28.3 | Byte fields are sent least significant bit first | TASK framing | SKT28.1 s2.3.1 p29 | "The LSB of the data is sent first and the MSB last." | verified |
| KT28.4 | Start bit is 0 (dominant), stop bit 1 (recessive) | TASK framing; judge `fields` | SKT28.1 s2.3.1 p29 | "The start bit is encoded as a bit with value zero (dominant)" | verified |
| KT28.5 | The break is at least 13 nominal bit times dominant | TASK; judge `BREAK_BITS` | SKT28.1 s2.3.1.1 p30 | "at least 13 nominal bit times of dominant value" | verified |
| KT28.6 | The break delimiter is at least one nominal bit time | TASK; `timing_problems` | SKT28.1 s2.3.1.1 p30 | "The break delimiter shall be at least one nominal bit time long" | verified |
| KT28.7 | The sync field is the byte 0x55 | TASK; `expected` | SKT28.1 s2.3.1.2 p30 | "Sync is a byte field with the data value 0x55" | verified |
| KT28.8 | PID bits 0 to 5 are the identifier, bits 6 and 7 the parity | TASK; `pid` | SKT28.1 s2.3.1.3 p31 | "bits 6 and 7 are the parity" | verified |
| KT28.9 | P0 = ID0 xor ID1 xor ID2 xor ID4; P1 = not(ID1 xor ID3 xor ID4 xor ID5) | TASK; `pid` | SKT28.1 eq. (1), (2) p31 (read on the page image: the text layer drops the symbols) | "P0 = ID0 ⊕ ID1 ⊕ ID2 ⊕ ID4", "P1 = ¬(ID1 ⊕ ID3 ⊕ ID4 ⊕ ID5)" | verified |
| KT28.10 | IDs 0-59 carry signals, 60 and 61 diagnostics, 62 and 63 reserved | TASK host interface; `messages` | SKT28.1 s2.3.1.3 p31 | "60 (0x3C) and 61 (0x3D) are used to carry diagnostic and configuration data" | verified |
| KT28.11 | A frame carries 1 to 8 data bytes | TASK; `messages` | SKT28.1 s2.3.1.4 p31 | "A frame carries between one and eight bytes of data." | verified |
| KT28.12 | The checksum is the inverted eight-bit sum with carry | TASK; `checksum` | SKT28.1 s2.3.1.5 p32 | "the inverted eight bit sum with carry over all data bytes" | verified |
| KT28.13 | Sum with carry: subtract 255 whenever the sum reaches 256 | TASK; `checksum` | SKT28.1 s2.3.1.5 p32 | "subtract 255 every time the sum is greater or equal to 256" | verified |
| KT28.14 | Enhanced checksum (data and PID) for LIN 2.x; IDs 60 and 61 always classic (data only) | TASK; `checksum` | SKT28.1 s2.3.1.5 p32 | "Frame identifiers 60 (0x3C) to 61 (0x3D) shall always use classic checksum." | verified |
| KT28.15 | Worked example: 0x4A, 0x55, 0x93, 0xE5 give checksum 0xE6 | TASK; `test_lin_selfcheck_protocol` | SKT28.1 s2.8.3 p55 | "Inversion yields the final result: checksum = 0xE6." | verified |
| KT28.16 | THeader_Nominal = 34 TBit, TResponse_Nominal = 10 (N + 1) TBit, maxima 1.4 times nominal | TASK; `timing_problems`, `run_cycles` | SKT28.1 s2.3.2 eq. (3)-(8) p32-33 | "THeader_Maximum = 1.4 * THeader_Nominal" | verified |
| KT28.17 | Inter-byte and response spaces are non-negative | TASK; `timing_problems` | SKT28.1 s2.3.1 p29 | "Both of them must be non-negative." | verified |
| KT28.18 | Diagnostic frames (60, 61) always carry eight data bytes | TASK; `messages` | SKT28.1 s2.3.3.4 p37 | "they always contain eight data bytes" | verified |
| KT28.19 | A master node holds the master task and a slave task (so it may publish a response) | TASK role; report | SKT28.1 s1.1.5.1 p12 | "A master node contains the master task as well as a slave task." | verified |
| KT28.20 | Tools and tests check TFrame_Maximum | `timing_problems` | SKT28.1 s2.3.2 p33 | "Tools and tests shall check the TFrame_Maximum." | verified |
| KT28.21 | Transceiver TXD low is LIN dominant, TXD high recessive | TASK polarity | SKT28.3 s9.3.2 | "When TXD is low the LIN output is dominant (near ground)." | verified |
| KT28.22 | Transceiver RXD is high for recessive, low for dominant | TASK polarity | SKT28.3 s9.3.3 | "LIN recessive (near VBattery) is represented by a high level on the RXD" | verified |
| KT28.23 | LIN 2.2A (2010) is among the most implemented versions; ISO 17987 succeeds it | report | SKT28.2 | "it is one of the most implemented versions" | verified |
| KT28.24 | `lin` stacks on `uart` (8N1, LSB first); option `version` 1 or 2, default 2; version 2 adds the PID to the checksum except for IDs 60 and 61 | TASK; judge `STACK` | SKT28.4 | "'id': 'version', 'desc': 'Protocol version', 'default': 2, 'values': (1, 2)" | verified (pinned code) |
| KT28.25 | `uart` reports BREAK when the line rises after being low for at least one character time (10 bit times), timed from a falling edge it saw | TASK start-up rule | SKT28.5 `inspect_edge`, `decode` | "A period of low signal (at least) that long is a break condition." | verified (pinned code) |
| KT28.26 | The break's low also reads as a 0x00 character with a low stop bit: `uart` emits one "Frame error" warning per break; `lin` drops that null byte | judge `decoded` | SKT28.5 `get_stop_bits`; SKT28.4 `wipe_break_null_byte` | "Upon a break condition a null byte is received which must be ignored." | verified (pinned code) |
| KT28.27 | `uart` reports IDLE after a character time (10 bit times) of high line; `lin` ends the frame at the second IDLE or at the next break | TASK spaces and run tail; judge `SPACE_MAX`, `TAIL_BITS` | SKT28.5 `inspect_idle`; SKT28.4 `handle_uart_idle` | "if self.fsm.uart_idle_count == 2:" | verified (pinned code) |
| KT28.28 | `lin` texts: "ID: %02X Parity: %d (ok)", "Data: 0x%02X", "Checksum: 0x%02X"; errors "Checksum invalid", "P != %d", "Error" | judge `expected`, `decoded` | SKT28.4 `handle_checksum` | "self.put(checksum[0], checksum[1], self.out_ann, [2, ['Checksum invalid']])" | verified (pinned code) |

Measured on the decoder (not a source fact; the judge's own experiment,
2026-12-17, on the judge's waveform at 60 MHz): a break of 10.2 bit times
decodes and 9.9 does not; every in-frame space of 10.1 bit times breaks the
frame while 9.9 decodes; a single space over 10 bit times is tolerated, two
are not; the last frame is only annotated after about 20 bit times of idle
line; a break that starts with no high level before it (the pin low from
reset) is not seen.

## Tier 2 order T30: `arm_tpiu` (ARM TPIU formatter over uart SWO)

All fetched with plain curl on 2026-12-17 (no terms, form or account: the
documentation-service metadata, saved beside the PDFs as `*_latest.json`,
marks each document Non-Confidential and gives the plain PDF link). Copies
are in `fetch/`; `fetch/text/` holds `pdftotext -layout` extractions.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT30.1 | Arm CoreSight Architecture Specification v3.0, IHI0029G, chapter D4 Trace Formatter | https://documentation-service.arm.com/static/69cd1f783fb3b839f93e313f | 80899cf5c8d2d63c | fetched 2026-12-17 |
| SKT30.2 | ARMv7-M Architecture Reference Manual, DDI0403E.e, section C1.10 Trace Port Interface Unit | https://documentation-service.arm.com/static/606dc36485368c4c2b1bf62f | 76500176d20f897e | fetched 2026-12-17 |
| SKT30.3 | CoreSight Components TRM, DDI0314H, section 11.11 SWO trace port | https://documentation-service.arm.com/static/6101719d9ebe3a7dbd3a81ad | 8a6b92ee8ba0ffb6 | fetched 2026-12-17 |
| SKT30.4 | Cortex-M3 TRM r2p0, DDI0337H, chapter 11 TPIU | https://documentation-service.arm.com/static/5e8e107f88295d1e18d34714 | 27d591dbee0ca98a | fetched 2026-12-17 |
| SKT30.5 | DDI0314H Figure 11-11 "UART encoded data sequence" (SVG) | https://documentation-service.arm.com/static/6101719d9ebe3a7dbd3a8171 | 5ad36294289f08fb | fetched 2026-12-17 |
| SKT30.6 | sigrok `arm_tpiu/pd.py` at the pinned commit 71f4514 (local, ~/.cache/keyer-sigrok) | local pinned copy | 87af3c6797631a95 | read 2026-12-17 |
| SKT30.7 | sigrok `uart/pd.py` at the pinned commit 71f4514 | local pinned copy | 67655f53162c531b | read 2026-12-17 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT30.1 | A frame is 16 bytes: bytes 0, 2 .. 14 hold an ID (bit 0 = 1) or data bits 7:1 (bit 0 = 0); odd bytes 1 .. 13 are whole data bytes; byte 15 bit j is the auxiliary bit of byte 2j (data bit 0 for a data byte) | TASK formatter; judge `format_trace`, `unformat` | SKT30.1 D4.2, Table D4-1 | "The formatter protocol outputs data in 16-byte frames." | verified |
| KT30.2 | Aux bit of an ID byte: 0 = the next byte belongs to the new ID; 1 = it belongs to the old ID, the new ID takes effect from the data byte after it | TASK; judge `format_trace`, `unformat` | SKT30.1 Table D4-1 | "1 = Byte 1 corresponds to the old ID." | verified |
| KT30.3 | An ID in byte 14: aux bit 7 is reserved, must be 0; the new ID applies from the next frame's first data byte | TASK; judge `unformat` | SKT30.1 Table D4-1 | "If byte 14 is a new ID, this bit is reserved. It must be zero" | verified |
| KT30.4 | After a change to a non-special ID, at least one data byte for that ID | TASK; judge `unformat` | SKT30.1 D4.2 | "at least 1 byte of data must be output for that ID." | verified |
| KT30.5 | Frames are output least significant bit first, from bit 0 (byte 0 first) | TASK; judge | SKT30.1 D4.2 | "It is output least significant bit first, starting with bit 0." | verified |
| KT30.6 | Full frame synchronization packet 0x7FFFFFFF, sent LSB first (bytes FF FF FF 7F), periodically between frames; cannot occur elsewhere unless ID 0x7F is used | TASK; judge `SYNC`, `parse_items` | SKT30.1 D4.2.2, Figure D4-3 | "This sequence cannot occur at any other time, if ID 0x7F has not been used." | verified |
| KT30.7 | Halfword sync 0x7FFF (bytes FF 7F) exists only in continuous mode; a TPA must discard it | TASK (forbidden, decoder); judge self-check | SKT30.1 D4.2.3 | "They are only generated in continuous mode." | verified |
| KT30.8 | Special IDs: 0x00 null, 0x70-0x7A reserved, 0x7B flush response, 0x7C reserved, 0x7D trigger, 0x7E reserved, 0x7F never; trace sources use 0x01-0x6F | TASK; judge `unformat`, `make_traces` | SKT30.1 D4.2.4 | "The following IDs are for special purposes and must not be used under normal operation" | verified |
| KT30.9 | At a flush in normal or continuous mode the formatter completes the current frame with the null ID 0x00 | TASK; judge `format_trace`, `structure_problems` | SKT30.1 D4.4.2 | "the formatter must complete the frame currently being output, using the null ID encoding" | verified |
| KT30.10 | A decompressor looks for the first synchronization packet before decompressing | TASK (sync before each trace); judge `parse_items` | SKT30.1 D4.4 note | "Look for the first synchronization packet in the protocol before starting to decompress the trace." | verified |
| KT30.11 | The source ID must be repeated periodically so the source is known when the start is lost (Arm recommends about every ten frames) | TASK (ID in byte 0 of each trace's first frame) | SKT30.1 D4.2.6 | "the ID must be repeated periodically." | verified; the per-trace placement is this task's choice |
| KT30.12 | The Armv7-M TPIU's asynchronous SWO port in NRZ mode is a UART | TASK line; role | SKT30.2 C1.10 | "A low-speed asynchronous port using NRZ encoding. This operates as a traditional UART." | verified |
| KT30.13 | SWO bit clock = asynchronous reference clock / (SWOSCALER + 1): any integer divisor; no fixed standard rate | TASK rate (115200, divisor round(CLK_HZ/115200)); judge `div` | SKT30.2 C1.10.4 | "SWO output clock = Asynchronous_Reference_Clock/(SWOSCALAR +1)" | verified |
| KT30.14 | SWO UART encoding: 10-bit packets, start bit logic 0 (LOW), D0 to D7, stop bit logic 1 (HIGH); idle HIGH | TASK line; judge `uart_edges`, `read_wire` | SKT30.3 11.11.2, Table 11-12; SKT30.5 (labels Start, D0 .. D7, Stop) | "Data is sent out in packets of ten bits, with start and stop bits" | verified |
| KT30.15 | Cortex-M3 TPIU: with the formatter on, null ID and 0x00 data fill a started frame; full syncs follow a completed frame until new data | TASK flush (padding 0x00) | SKT30.4 11.2.2 | "the NULL ID and bytes of 0x00 data can be inserted" | verified |
| KT30.16 | Worked example: sources 0x03 and 0x15, bytes 07 AA A6 A7 2B A8 54 52 52 54 07 CA C6 C7 C8 1C, decoded in Table D4-2 | TASK example; judge self-check | SKT30.1 D4.2.1, Table D4-2 | "0x07, 0xAA, 0xA6, 0xA7, 0x2B, 0xA8, 0x54, 0x52" | verified (sigrok reads it as the table does) |
| KT30.17 | In an SWO mode the TPIU formatter is used unless bypassed (bypass passes only ITM/DWT) | role (formatted SWO is a real configuration) | SKT30.4 11.2.3, 11.3.3 | "you can enable the TPIU to bypass the formatter" | verified |
| KT30.18 | With an ETM, the Armv7-M TPIU formats the combined ETM and ITM/DWT stream | role | SKT30.2 C1.9 | "a Trace Port Interface Unit that can format the combined output packet stream" | verified |

### Decoder facts (pinned files, not external)

| id | fact | used at | source |
|---|---|---|---|
| KT30.D1 | `arm_tpiu` takes uart DATA bytes; after FF FF FF 7F it empties its frame buffer; every 16 buffered bytes are one frame | TASK decoder | SKT30.6 `decode` |
| KT30.D2 | It empties the buffer when the gap before a byte exceeds that byte's length (es - ss, about 8 bit periods): idle between bytes over about 6 bit periods. Trial: 5 bit periods decode, 6 do not | TASK idle limit 4 | SKT30.6; judge trials |
| KT30.D3 | It does not know the halfword sync: FF 7F enters the buffer and misaligns later frames (trial: wrong content, a "Stream 127") unless a pause re-aligns it | TASK forbids halfword syncs | SKT30.6; judge self-check |
| KT30.D4 | One source per instance (option `stream`, data as `0x%02x`); "Stream N" (decimal) spans are put when the ID changes away from a non-zero ID | judge `decoded` | SKT30.6 |
| KT30.D5 | uart: 8N1 default, idle high, LSB first, warns "Frame error" on a low stop bit; break on a low frame-length | judge problems | SKT30.7 |

## Tier 2 order T31: `atsha204a` (Microchip ATSHA204A over i2c)

All fetched with plain curl on 2026-12-17 into `fetch/` (no terms, form, account or bot check on any of
them). Quotes are at most 15 words, copied from the fetched copies (`fetch/*.txt` is `pdftotext -layout`).

### Sources

| Id | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SKT31.1 | Microchip, ATSHA204A CryptoAuthentication Data Sheet, DS40002025A (2018), the full data sheet, a plain public PDF | <https://ww1.microchip.com/downloads/en/DeviceDoc/ATSHA204A-Data-Sheet-40002025A.pdf> | `1eec12ab…` | fetched 2026-12-17 |
| SKT31.2 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021; the same file as the repository's FACTS S8 | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f…` (equals S8) | fetched 2026-12-17 |
| SKT31.3 | Microchip CryptoAuthLib, `lib/calib/calib_command.c` (`atCRC`, `atCalcCrc`), branch `main` at commit `d0b9a77b` (2026-11-05): the manufacturer's own driver | <https://raw.githubusercontent.com/MicrochipTech/cryptoauthlib/main/lib/calib/calib_command.c> | `ad6a412d…` | fetched 2026-12-17 |
| SKT31.4 | The pinned decoders, libsigrokdecode `71f4514` (repository FACTS M53): `atsha204a/pd.py`, `atsha204a/__init__.py`, `i2c/pd.py` | `~/.cache/keyer-sigrok/71f4514/` (made by `scripts/sigrok_decoders.sh`) | `atsha204a/pd.py` `476575ea…`, `i2c/pd.py` `b6899137…` (equals FACTS S71) | read 2026-12-17 |

The decoder cites no reference document of its own.

### Facts

| Id | Fact | Used at | Source | Quote | Status |
|---|---|---|---|---|---|
| KT31.1 | A block is count, data, CRC-16; the command count covers count, opcode, param1, param2, data and CRC | TASK step 3; judge `block`, `Msg` | SKT31.1 Table 8-1, 8.5.1 Table 8-3 | "Packet size: Includes Count, Opcode, Param1, Param2, Data and CRC." | verified |
| KT31.2 | CRC-16, polynomial 0x8005, register starts at 0, each byte fed least significant bit first, result sent low byte first; 04 11 gives 33 43 | TASK "CRC-16"; judge `crc16`, `WAKE_BLOCK`, `test_atsha204a_selfcheck_crc` | SKT31.1 8.5.1 (polynomial), Table 5-3 (the wake block on the wire: Count 0x04, Status 0x11, CRC-16 0x33, 0x43); SKT31.3 `atCRC` (register, bit order, byte order) | "CRC-16. The CRC polynomial is 0x8005."; "uint16_t crc_register = 0;"; "crc_le[0] = (uint8_t)(crc_register & 0x00FFu);" | verified (the data sheet gives only the polynomial; the rest is the manufacturer's library, and it reproduces the data sheet's example) |
| KT31.3 | The word address (I2C command flag) is not in the count or the CRC | TASK step 3; judge `Msg.cmd` | SKT31.1 8.5.1 Table 8-3 | "Not included in Count or CRC field." | verified |
| KT31.4 | Param2 is sent least significant byte first | TASK host interface, step 3 | SKT31.1 4.1 | "2-byte (16-bit) integers, typically Param2 appear on the bus LSB first." | verified |
| KT31.5 | On I2C the ATSHA204A sends and receives MSB first | TASK "Pins" | SKT31.1 4.1 | "On the I2C Interface, data is transferred to/from the ATSHA204A MSb first" | verified |
| KT31.6 | Default I2C address byte 0xC8 (bits 7 to 1 are the address: 0x64; bit 0 is R/W) | TASK step 2; judge `ADDR` | SKT31.1 Table 2-4 (word 0x04, I2C_Address, default "C8 00 55 00"), 2.1.2.2 | "Bits 7 – 1: I2C device address" | verified |
| KT31.7 | Wake: SDA low longer than tWLO = 60 us, then tWHI = 2.5 ms (SDA stable high) before I2C commands; a 0x00 byte at a slow enough clock is a valid wake | TASK steps 1, 2; judge `T_WLO`, `T_WHI`, the model, `timing_problems` | SKT31.1 6.1.1, Table 7-2 | "a data byte of 0x00 is transmitted at a clock rate sufficiently slow"; "SDA should be stable high for this entire duration." | verified |
| KT31.8 | After a wake the device answers the 4-byte block with status 0x11 | TASK step 2; judge `WAKE_BLOCK` | SKT31.1 Table 8-2, 6.4 | "Indication that the ATSHA204A has received a proper Wake token." | verified |
| KT31.9 | A busy device NACKs its address on a read; the host may instead wait the execution time once | TASK step 4; the model (`busy_until`); `timing_problems` (W) | SKT31.1 6.3, 6.2.2 | "If the ATSHA204A is busy, idle, or asleep, it will NACK the device address" | verified |
| KT31.10 | Execution times are milliseconds: the longest maximum in Table 8-4 is 69 ms (HMAC), so W in ms (0 to 255) covers every command | TASK host interface | SKT31.1 Table 8-4 | column "Max. Exec. Time(2), ms"; the HMAC row (0x11) reads 27 typical, 69 maximum | verified |
| KT31.11 | Status codes in 4-byte blocks: 0x00 success, 0x01 CheckMac miscompare, 0x03 parse error, 0x0F execution error, 0x11 after wake, 0xFF CRC or communications error; CRC errors are reported first | judge `STATUS`, the model (a bad command CRC is answered 04 FF ..) | SKT31.1 8.1.1 Table 8-2 | "CRC errors are always returned before any other type of error." | verified |
| KT31.12 | Word addresses: 0x00 reset, 0x01 sleep, 0x02 idle, 0x03 command; sleep and idle are the address, that word address and a Stop | TASK host interface (E), step 5; judge `WADDR`, the model | SKT31.1 6.2.1 Table 6-2, 8.2, 8.3 | "this idle sequence consists of the proper device address followed by the value of 0x02" | verified |
| KT31.13 | The I2C transaction example: wake, read, command, read, idle or sleep | TASK "One message" | SKT31.1 6.6 Tables 6-4, 6-5 | "Idle / Sleep" (the last host row of Table 6-5, after the command and its read) | verified |
| KT31.14 | The ATSHA204A's SCL clock goes up to 1000 kHz, high and low at least 400 ns | TASK "Pins" | SKT31.1 Table 7-4 | "fSCK SCK Clock Frequency 1000 kHz" | verified |
| KT31.15 | The device's data out is valid 50 to 550 ns after SCL goes low (the model uses 300 ns) | judge `T_AA`; TASK "Pins" | SKT31.1 Table 7-4 | "tAA Clock Low to Data Out Valid 50 550 ns" | verified |
| KT31.16 | The I/O buffer holds 84 bytes, so a command count is at most 84 | TASK step 3; judge (CheckMac, count 84), the model | SKT31.1 6.4 | "any attempts to write beyond the end of the I/O buffer (84 bytes)" | verified |
| KT31.17 | Command sizes used by the judge: Nonce 0x16 (mode 0 or 1: 20 bytes in, 32 out), Read 0x02 (4 or 32 out), MAC 0x08 (32-byte challenge, 32 out), DevRev 0x30 (4 out), Write 0x12 (4 or 32 in, status out), CheckMac 0x28 (32 + 32 + 13 in, 1 byte out: 0 match, 1 mismatch) | judge `messages` | SKT31.1 Table 8-4, Tables 8-8, 8-9 (CheckMac), 8-13, 8-14 (DevRev), 8-22, 8-23 (MAC), 8-25, 8-26 (Nonce), 8-33, 8-34 (Read), 8-40, 8-41 (Write) | "Data NumIn 20,32 Input value from system." | verified |
| KT31.18 | A response block is 4 to 35 bytes | TASK step 4 | SKT31.1 6.4 | "read inside a block of 4 to 35 bytes." | verified |
| KT31.19 | The data sheet gives an SCL duty cycle of 30 to 70 % | report.md (not checked) | SKT31.1 Table 7-4 | "SCK Clock Duty Cycle 30 70 %" | verified; not enforced (see report.md) |
| KT31.20 | Standard-mode: fSCL 0 to 100 kHz; tHD;STA >= 4.0 us; tLOW >= 4.7 us; tHIGH >= 4.0 us; tSU;STA >= 4.7 us; tHD;DAT >= 0; tSU;DAT >= 250 ns; tSU;STO >= 4.0 us; tBUF >= 4.7 us | TASK "Timing"; judge `T_*`, `timing_problems`, `LIMITS` | SKT31.2 6.1 Table 11 | "tLOW LOW period of the SCL clock 4.7" | verified |
| KT31.21 | START: SDA falls while SCL is high; STOP: SDA rises while SCL is high | TASK "Pins", "Timing"; judge `_walk`, the model | SKT31.2 3.1.4 | "A HIGH to LOW transition on the SDA line while SCL is HIGH defines a START" | verified |
| KT31.22 | SDA is stable while SCL is high; it changes only while SCL is low | TASK "Timing"; judge `_walk` | SKT31.2 3.1.3 | "The data on the SDA line must be stable during the HIGH period of the clock." | verified |
| KT31.23 | A byte is 8 bits, MSB first, followed by an acknowledge bit | TASK "Pins"; judge, the model | SKT31.2 3.1.5 | "Data is transferred with the Most Significant Bit (MSB) first" | verified |
| KT31.24 | ACK is SDA low in the ninth clock; a controller-receiver NACKs the last byte | TASK steps 2, 4; judge `expected` (A and N per transfer) | SKT31.2 3.1.6 | "A controller-receiver must signal the end of the transfer to the target transmitter." | verified |
| KT31.25 | The address is 7 bits then R/W: 0 write, 1 read | TASK step 2; judge `ADDR` | SKT31.2 3.1.10 | "a ‘zero’ indicates a transmission (WRITE), a ‘one’ indicates a request for data (READ)" | verified |
| KT31.26 | Standard-mode sets no maximum on tLOW (Table 11 has a minimum only), and a byte transfer may pause with SCL low | TASK "Timing" | SKT31.2 Table 11, 3.1.5 | "it can hold the clock line SCL LOW to force the controller into a wait state" | verified (the quote is the target's case; the table's empty maximum is the controller's) |
| KT31.27 | `atsha204a` shows the packet CRC (`CRC: XX YY`) and does not check it | TASK "CRC-16"; judge `decode_problems` (its own CRC check), `test_atsha204a_broken` | SKT31.4 `atsha204a/pd.py` `put_crc` | "self.puty(s, [6, ['CRC: {:02X} {:02X}'.format(s[0][2], s[1][2])]])" | verified (code) |
| KT31.28 | `atsha204a` shows an answer's data only if the write before it had word address 3; a read STOP (even with no bytes) resets that, so a NACK-polled read loses the answer's annotations | TASK step 4 ("Do not poll"); judge `expected` (the wake block shows only its count) | SKT31.4 `atsha204a/pd.py` `decode`, `output_rx_bytes` | "self.waddr = -1" (after every read STOP) | verified (code) |
| KT31.29 | `atsha204a` ignores a write transfer with no data bytes (its comment: wakeup) and raises on an unknown opcode, word address or zone, so the judge sends only table values | judge `messages`, `expected` | SKT31.4 `atsha204a/pd.py` `output_tx_bytes`, `put_param1` | "if len(b) < 1: # Ignore wakeup." | verified (code) |
| KT31.30 | `i2c` waits only for SCL rises while it collects an address byte, so a START or STOP inside it is not seen: a bare SDA-low wake pulse would desynchronise it | TASK step 1 | SKT31.4 `i2c/pd.py` `decode` (repository FACTS M46) | "# Wait for a data bit: SCL = rising." | verified (code) |

## Tier 2 order T32: `mxc6225xu` (MEMSIC MXC6225XU over i2c)

Fetched 2026-12-17 with plain curl into `fetch/`. Quotes are held to the few
words that carry the fact; the section or page finds the rest.

**The MXC6225XU's own datasheet could not be fetched.** memsic.com no longer
lists the part (its thermal-accelerometer pages, SKT32.5, name MXC4005XC,
MXC6232xG, MXC6235xQ, MXC6244AU, MXC6655XA, MXC6855XU), guessed paths under
`/userfiles/files/Datasheets/Accelerometer-Datasheets/` answer 404, and the
Internet Archive's index of memsic.com (prefixes `/userfiles/`,
`/data/products/`, `/data/pdfs/`, `/products/`, `/uploadfiles/`,
`/Public/Uploads/`) holds no URL with "6225XU" in it. The decoder cites no
URL. Two MEMSIC datasheets of the same family were fetched from the
Archive's unmodified (`id_`) copies instead: MXC622xXC (which covers the
MxC6225XC) and MXC6226XU. Every device fact below rests on them or on the
decoder, and is `unverified` for the MXC6225XU itself.

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SKT32.1 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021 (the repository's FACTS S8, same file) | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f…` | 2026-12-17 |
| SKT32.2 | MEMSIC MXC622xXC datasheet, Rev A, 8/19/2011 (covers MXC6220XC to MXC6227XC, the MxC6225XC among them) | <https://web.archive.org/web/20150807052801id_/http://www.memsic.com:80/userfiles/files/Datasheets/Accelerometer-Datasheets/MXC622xXC-Rev-A_Data_Sheet.pdf> | `2a8f3432…` | 2026-12-17 |
| SKT32.3 | MEMSIC MXC6226XU datasheet, rev 1.2 (the "DTOS") | <https://web.archive.org/web/20130612033820id_/http://www.memsic.com/userfiles/files/Datasheets/Accelerometer-Datasheets/mxc6226xu-rev-1_2.pdf> | `9f3598ac…` | 2026-12-17 |
| SKT32.4 | sigrok decoders at the pinned commit 71f4514: `mxc6225xu/__init__.py`, `mxc6225xu/pd.py`, `i2c/pd.py` | `~/.cache/keyer-sigrok/71f4514/` (scripts/sigrok_decoders.sh) | `51ea798b…`, `953c21a4…`, `b6899137…` | read 2026-12-17 |
| SKT32.5 | memsic.com thermal-accelerometer pages (`/thermal-accelerometer`, `-71`, `-77` to `-80`, `-88`): no MXC6225XU | <https://www.memsic.com/thermal-accelerometer> | `1d608bf9…` (index page) | 2026-12-17 |

### Facts

| id | fact | used at | source | quote | status |
|---|---|---|---|---|---|
| KT32.1 | I2C Standard-mode: up to 100 kbit/s, fSCL 0 to 100 kHz | TASK rate; judge `T_HALF` | SKT32.1 §3.1.1, Table 11 | "up to 100 kbit/s in the Standard-mode" | verified |
| KT32.2 | Standard-mode minima: tLOW 4.7 us, tHIGH 4.0 us, tHD;STA 4.0 us, tSU;STA 4.7 us, tSU;STO 4.0 us, tBUF 4.7 us, tSU;DAT 250 ns | TASK master timing; judge `plan()` (every figure at or above) | SKT32.1 Table 11 | "tLOW LOW period of the SCL clock 4.7" | verified |
| KT32.3 | Standard-mode data valid time tVD;DAT and acknowledge valid time tVD;ACK at most 3.45 us, measured from SCL LOW to SDA output; data hold tHD;DAT minimum 0 | TASK timing rule; judge `T_VD`, `timing_faults` | SKT32.1 Table 11 and notes [10], [11] | "time for data signal from SCL LOW to SDA output" | verified |
| KT32.4 | The MXC6225's address is 0x2A in 8-bit form (address byte with R/W = 0), 0x15 as a 7-bit address: the decoder says 0x2a; MEMSIC's table lists "MxC6225XC 2Ah" beside MXC6226XC 2Ch, and the MXC6226XU sheet gives that part's 7-bit address as 0010110b (0x16 = 0x2C / 2) | TASK address; judge `ADDR` | SKT32.4 `__init__.py`; SKT32.2 address table; SKT32.3 | "Its I²C slave address is 0x2a." | unverified for the MXC6225XU (verified for the MxC6225XC, SKT32.2) |
| KT32.5 | I2C framing: START is SDA falling while SCL is high, STOP is SDA rising while SCL is high; SDA stable while SCL high; 8-bit bytes, MSB first, each followed by an acknowledge on a ninth clock (receiver pulls SDA low; SDA high is NACK); address byte = 7-bit address and R/W (0 write, 1 read) | TASK bus; judge `symbols()` | SKT32.1 §3.1.3 to §3.1.6, §3.1.10 | "A HIGH to LOW transition on the SDA line while SCL is HIGH" | verified |
| KT32.6 | The device is a slave only: SCL is always an input (it does not stretch the clock); SDA is an input and an open-drain output | TASK pins (SCL on an input pin, SDA open drain) | SKT32.2 and SKT32.3, I2C Interface | "only operates as a slave device, the SCL pin is always an input" | unverified for the MXC6225XU (verified for the MXC622xXC and MXC6226XU) |
| KT32.7 | Register pointer: the byte after the write address is loaded into the address counter; bytes written go to the register it points to; the counter increments after each byte written or read | TASK registers; judge reads of 1 to 3 bytes | SKT32.2, SKT32.3 I2C Interface | "The address counter is incremented after the transmission of each byte." | unverified for the MXC6225XU |
| KT32.8 | A read: START, address with R/W = 0, register pointer, repeated START, address with R/W = 1, data from the device; the master NACKs the last byte and the slave releases SDA for the STOP | TASK traffic; judge `symbols()` | SKT32.2, SKT32.3 I2C Interface; SKT32.1 §3.1.6 | "the master repeats the START condition and re-transmits the" address | unverified for the MXC6225XU (verified as I2C, SKT32.1) |
| KT32.9 | Registers as the decoder reads them: 0x00 XOUT, 0x01 YOUT, 0x02 STATUS, 0x03 DETECTION (write only). MEMSIC's MXC622xXC and MXC6226XU sheets put DETECTION at $04 and CHIP_ID at $08; the judge follows the decoder | TASK registers; judge `expected()` | SKT32.4 `pd.py` (`handle_reg_0x00` to `handle_reg_0x03`); SKT32.2, SKT32.3 register summary | "Note: This is a write-only register." | unverified for the MXC6225XU (the decoder's map; MEMSIC siblings differ) |
| KT32.10 | STATUS bits: 7 INT, 6:5 SH[1:0], 4 TILT, 3:2 ORI[1:0], 1:0 OR[1:0]. DETECTION bits: 7 PD, 6 SHM, 5:4 SHTH[1:0], 3:2 SHC[1:0], 1:0 ORC[1:0] | judge `mxc_value()` | SKT32.4 `pd.py`; SKT32.2, SKT32.3 register tables | "INT SH[1] SH[0] TILT ORI[1] ORI[0] OR[1] OR[0]" | verified as the decoder's and MEMSIC's layout; unverified for the MXC6225XU |
| KT32.11 | INT (STATUS bit 7) is cleared by a read of STATUS | TASK registers; judge `expected()` | SKT32.2, SKT32.3 STATUS | "The INT bit is cleared by a microprocessor read of the STATUS register." | unverified for the MXC6225XU |
| KT32.12 | PD = 1 powers the device down; the judge writes DETECTION with PD = 0 only | TASK traffic | SKT32.2, SKT32.3 DETECTION | "PD = 1 powers down" | unverified for the MXC6225XU |
| KT32.13 | What `mxc6225xu` decodes: only after START, ADDRESS WRITE, DATA WRITE (the pointer), then DATA WRITEs (a write) or START REPEAT, ADDRESS READ, DATA READs (a read); it ignores the address value and ACK/NACK; a register past 0x03 has no handler (a Python exception); DETECTION's annotation omits PD (the PD line is overwritten); STATUS and DETECTION annotations span several lines | TASK traffic (repeated START only, registers 0x00 to 0x03); judge `decode()` and `expected()` | SKT32.4 `mxc6225xu/pd.py` | "TODO: We should only handle packets to the slave(?)" | verified (read from the pinned source) |
| KT32.14 | What `i2c` decodes: samples SDA at SCL rising; shows the 7-bit address by default (`address_format` shifted); annotation rows Bits, Address/data, Warnings | judge `decoded()` | SKT32.4 `i2c/pd.py` | "'default': 'shifted'" | verified (read from the pinned source) |

## Tier 2 order T33: `enc28j60` (Microchip ENC28J60 over spi)

Fetched with plain curl (no changed headers) on 2026-12-17 into `fetch/`. Text extracted with
`pdftotext -layout` (`fetch/*.txt`); figure 16-1 read from the rendered page 82.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT33.1 | Microchip ENC28J60 Data Sheet, DS39662E (2006-2012); the URL the decoder's `__init__.py` cites | http://ww1.microchip.com/downloads/en/DeviceDoc/39662e.pdf | b52e8531a128c759 | fetched 2026-12-17 |
| SKT33.2 | Microchip ENC28J60 Silicon Errata and Data Sheet Clarification, DS80349C (2010) | https://ww1.microchip.com/downloads/en/DeviceDoc/80349c.pdf | 85596d7b954d554e | fetched 2026-12-17 |
| SKT33.3 | sigrok decoders `enc28j60` (`pd.py`, `lists.py`, `__init__.py`) and `spi` (`pd.py`) at the pinned commit 71f4514 (local copy `~/.cache/keyer-sigrok/71f4514/`, not fetched in this session) | libsigrokdecode, commit 71f4514 | enc28j60/pd.py 5c629fb001d87f35, lists.py 76d035ad4f17eaa6, spi/pd.py ef9cac5098404dc1 | read 2026-12-17 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT33.1 | SPI mode 0,0 only; SCK must idle low | TASK Facts, T2; judge `STACK` (cpol 0, cpha 0), `timing_faults` | SKT33.1 4.1 | "The implementation used on this device supports SPI mode 0,0 only." | verified |
| KT33.2 | SI clocked in on SCK rising edge, SO driven on falling edge, MSb first; CS low for the whole operation; SO high impedance otherwise | TASK Facts, MISO; judge `Enc28j60.rise/fall`, `pin_model` | SKT33.1 4.1, figs 4-1 to 4-3 | "data being clocked in on the rising edge of SCK" | verified |
| KT33.3 | Seven instructions: RCR 000a, RBM 3Ah, WCR 010a + data, WBM 7Ah + data, BFS 100a + data, BFC 101a + data, SRC FFh | TASK Facts, Inbox; judge `inbox_bytes`, `Enc28j60.byte` | SKT33.1 table 4-1 | "A total of seven instructions are implemented on the ENC28J60." | verified |
| KT33.4 | Control registers in four 32-byte banks chosen by ECON1 BSEL<1:0>; 1Bh-1Fh (EIE, EIR, ESTAT, ECON2, ECON1) common to all banks | TASK Facts, Inbox; judge `COMMON`, `Enc28j60.key` | SKT33.1 3.1 | "The last five locations (1Bh to 1Fh) of all banks point to a common set" | verified |
| KT33.5 | ECON1 is at 1Fh, BSEL1:0 its bits 1:0, reset value 00h; a System Reset returns all registers to reset values (bank 0) | TASK Facts, Inbox (SRC row); judge `Enc28j60.reset`, `timing_faults` bank tracking | SKT33.1 table 3-1, register 3-1, table 3-2, 11.2 | "All registers will revert to their Reset default values." | verified |
| KT33.6 | Reading a MAC or MII register shifts a dummy byte out first; MAC names start MA, MII names MI; per table 3-1 those are bank 2 00h-19h and bank 3 00h-05h, 0Ah (implemented, unreserved addresses) | TASK Facts, Inbox; judge `mac_mii`, `Enc28j60.next_out` | SKT33.1 4.2.1, 3.1, table 3-1 | "a dummy byte will first be shifted out on the SO pin" | verified |
| KT33.7 | Register names and addresses of the judge's register pool; 1Ah of each bank reserved | judge `NAMES`, `WRITABLE`, `READ_ONLY` | SKT33.1 table 3-1, 3.1 | "The register at address 1Ah in each bank is reserved" | verified |
| KT33.8 | With ECON2.AUTOINC set (reset 1000 0---), RBM and WBM advance ERDPT and EWRPT after each byte; 1FFFh wraps to 0000h | TASK Facts; judge `Enc28j60.byte`, `RESET` | SKT33.1 4.2.2, 4.2.4, table 3-2 | "it is possible to continuously read sequential bytes from the buffer memory" | verified |
| KT33.9 | CS raised before eight bits are loaded aborts that data byte | TASK T5 | SKT33.1 4.2.3 | "If the CS line is allowed to go high before eight bits are loaded" | verified |
| KT33.10 | BFS and BFC work only on ETH registers, not MAC, MII, PHY or buffer | TASK Facts, Inbox; judge `ETH_BITS` | SKT33.1 4.2.5, 4.2.6 | "this command cannot be used on the MAC registers, MII registers" | verified |
| KT33.11 | SCK clock frequency DC to 20 MHz | TASK Facts, T3; judge `FSCK_MAX_HZ` | SKT33.1 table 16-6 | "Clock Frequency DC 20 MHz" | verified |
| KT33.12 | TCSS >= 50 ns; TCSH >= 10 ns (ETH registers and buffer), >= 210 ns (MAC and MII registers), from the last SCK fall to CS rise (fig 16-1); TCSD >= 50 ns | TASK Facts, T3; judge `TCSS_NS`, `TCSH_*`, `TCSD_NS` | SKT33.1 table 16-6, fig 16-1 | "CS Hold Time 10 ... 210 ns MAC and MII registers" | verified |
| KT33.13 | Data setup TSU >= 10 ns and hold THD >= 10 ns around the SCK rise | TASK Facts, T4; judge `TSU_NS` | SKT33.1 table 16-6 | "Data Setup Time 10" | verified |
| KT33.14 | SO valid at most 10 ns after SCK low (TV); output disable at most 10 ns (TDIS) | TASK MISO; judge `TV_NS`, `pin_model` | SKT33.1 table 16-6 | "Output Valid from Clock Low — 10 ns" | verified |
| KT33.15 | After the SPI Reset command, wait at least 1 ms before using the device (all silicon revisions) | TASK Facts, Inbox, T6; judge `SRC_WAIT_NS` | SKT33.2 issue 2 | "After issuing the Reset command, wait at least 1 ms in firmware" | verified |
| KT33.16 | SPI clocks under 8 MHz make MAC register access unreliable on silicon B1 and B4 only (not B5, B7); the judge's 1 MHz and 100 kHz assume B5/B7 | report.md | SKT33.2 issue 1, table 2 | "less than 8 MHz, reading or writing to the MAC registers may be unreliable" | verified |
| KT33.17 | Reset values used by the model: ERDPT 05FAh, ERXFCON A1h, MAMXFLH 06h, EPAUSH 10h, ECON2 80h, others of the pool 00h | judge `RESET` | SKT33.1 table 3-2 | "ERXFCON ... 1010 0001" | verified |
| KT33.18 | EREVID reads 06h on silicon B7 | judge `RESET` | SKT33.2 table 1 | "B7 ... 0000 0110" | verified |
| KT33.19 | CLKRDY is unaffected by resets other than power-on; MAC/MII access waits for the OST after power-on (300 us). The model is a controller powered long before the run: ESTAT reads 01h | judge `RESET` | SKT33.1 table 3-2 note 1, 2.2 | "CLKRDY resets to '0' on Power-on Reset but is unaffected on all other Resets." | verified |
| KT33.20 | The decoder (pinned): knows the bank only after SRC or a WCR/BFS/BFC on ECON1, else "Register bank not known yet" (so an ECON1 command before the first SRC warns too); RCR must be 2 bytes, or 3 when the name starts with M; RBM/WBM byte 0 must be exactly 3Ah/7Ah; RCR and RBM read MISO, so the MISO channel is required when they occur; command spans run from CS fall to CS rise | TASK "What sigrok must show"; judge `verdict`, `commands_of`, `rtl_case` (no MISO, writes only) | SKT33.3 | "We don't know the bank we're in yet." | verified (code read) |

### Model choices (not facts)

- MISO while the controller is not sending (high impedance, KT33.2) is driven 0 by the model; the bench's ui3
  has a pull-down.
- The model applies TV as one cycle after it sees the SCK fall (10 ns rounded up at 60, 50 and 6 MHz).
- The buffer's contents at the start are seeded random bytes (unknown after power-on, SKT33.1 11.1).
- The model does not enforce KT33.15; the timing check does.

No fact used is unverified.

## Tier 2 order T34: `rtc8564` (Epson RTC-8564 over i2c)

All fetched 2026-12-17 with plain curl into `fetch/` (no changed headers, no
terms accepted). Quotes are from the text `pdftotext -layout` makes of each
PDF.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT34.1 | Epson, Application Manual, Real Time Clock Module RTC-8564JE/NB, ETM11E-05 (marked Preliminary) | <https://download.epsondevice.com/td/pdf/app/RTC-8564JE_en.pdf> | `969f05f5…` | fetched 2026-12-17 |
| SKT34.2 | Epson, RTC-8564JE product brief | <https://download.epsondevice.com/td/pdf/brief/RTC-8564JE_en.pdf> | `8eae4e56…` | fetched 2026-12-17 |
| SKT34.3 | Epson, RTC-8564JE product page (links SKT34.1 and SKT34.2); `www5.epsondevice.com/en/products/rtc/rtc8564je.html` redirects here | <https://www.epsondevice.com/crystal/en/products/rtc/rtc8564je.html> | `3086a522…` | fetched 2026-12-17 |
| SKT34.4 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021: the same file as docs/FACTS.md S8 (same sha256) | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f…` | fetched 2026-12-17 |
| SKT34.5 | sigrok `rtc8564/pd.py` and `i2c/pd.py` at the pinned commit 71f4514 (`~/.cache/keyer-sigrok/71f4514/`). The decoder cites no datasheet URL | local, pinned | `298985e5…` (rtc8564), `b6899137…` (i2c) | read 2026-12-17 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT34.1 | The RTC's 7-bit slave address is 1010001 (0x51): 0xA2 with the write bit, 0xA3 with the read bit | TASK.md role; judge `ADDR` | SKT34.1 13.6.5; SKT34.2 | "This RTC's slave address is [1010001]." | verified |
| KT34.2 | A slave answers only when the received slave address matches its own | TASK.md rule 4; judge `extras()`, `check_drive` | SKT34.1 13.6.5 | "responds to this communication only when the specified slave address it has received matches" | verified |
| KT34.3 | Register write: S, address+W, ACK, register address, ACK, data, ACK (repeated, address auto-incremented), P | TASK.md bus; judge `build` ("w") | SKT34.1 13.6.6 1) | "CPU transfers write data to the address specified at (4) above." | verified |
| KT34.4 | Register read: S, address+W, register address, Sr (no P), address+R, then data from the RTC; the master ACKs each byte, sends "1" (NACK) after the last, then P | TASK.md bus; judge `build` ("r") | SKT34.1 13.6.6 2) | "CPU transfers RESTART condition [Sr] (in which case, CPU does not transfer a STOP" | verified |
| KT34.5 | After the master's NACK the transmitter keeps SDA released and waits for a STOP | TASK.md bus | SKT34.1 13.6.4 2) | "the transmitter continues to release the SDA and awaits a STOP condition" | verified |
| KT34.6 | The register address auto-increments on writes and reads; after 0Fh it goes to 00h | TASK.md outbox; judge `outbox_of`, `extras()` | SKT34.1 13.6.4 1) | "After address Fh, incrementation goes to address 0h." | verified |
| KT34.7 | 16 registers 00h-0Fh: Control 1, Control 2, Seconds (bit 7 VL), Minutes, Hours, Days, Weekdays, Months/Century (bit 7 C), Years, four alarm registers, CLKOUT frequency, Timer control, Timer; time values in BCD | TASK.md; judge `_reg_bits` (as the decoder shows them) | SKT34.1 12.2, 13.1.3 | "The data format is BCD format." | verified |
| KT34.8 | Bits marked x in the register table read back undefined | TASK.md (why Keyer returns the host's bytes unchanged and the judge sends any byte) | SKT34.1 12.2 note 5 | "read-only bits whose value when read is undefined" | verified |
| KT34.9 | SCL is an input of the RTC; SDA is bidirectional and an N-channel open drain when it outputs | TASK.md pins, rule 3 | SKT34.1 3.2 | "Since the SDA pin is an N-ch open drain pin during output" | verified |
| KT34.10 | The RTC-8564's I2C interface runs at up to 400 kHz (fSCL max 400 kHz, no minimum given) | TASK.md rate; report.md | SKT34.1 page 1 and 8.2 | "Interface type : 400kHz two-wire I2C-bus interface" | verified |
| KT34.11 | I2C Standard-mode runs at up to 100 kbit/s (fSCL 0 to 100 kHz) | TASK.md rate; judge `PROFILES` | SKT34.4 section 1, Table 11 | "up to 100 kbit/s in the Standard-mode" | verified |
| KT34.12 | Standard-mode minima: tLOW 4.7 us, tHIGH 4.0 us, tHD;STA 4.0 us, tSU;STA 4.7 us, tSU;STO 4.0 us, tBUF 4.7 us, tSU;DAT 250 ns, tHD;DAT 0 | TASK.md master timing; judge `PROFILES` (profile B is these minima, tHIGH raised to keep 100 kHz) | SKT34.4 Table 11 | "tLOW LOW period of the SCL clock 4.7" | verified |
| KT34.13 | Standard-mode tVD;DAT and tVD;ACK are at most 3.45 us, measured from SCL low to SDA output | TASK.md rule 2; judge `TVD`, `check_drive` | SKT34.4 Table 11 and notes 10, 11 | "tVD;DAT = time for data signal from SCL LOW to SDA output" | verified |
| KT34.14 | SDA may change only while SCL is low; a change while SCL is high is a START or STOP | TASK.md rule 2; judge `check_drive` | SKT34.4 3.1.3; SKT34.1 13.6.4 | "can only change when the clock signal on the SCL line is LOW" | verified |
| KT34.15 | START: SDA falls while SCL is high. STOP: SDA rises while SCL is high. A repeated START is a START before the STOP | TASK.md bus | SKT34.1 13.6.3 | "The SDA level changes from high to low while SCL is at high level." | verified |
| KT34.16 | Acknowledge: after the eighth clock's falling edge the transmitter releases SDA and the receiver pulls it low; it is released at the ninth clock's fall | TASK.md bus; judge `Bus.write_byte`, `Bus.read_byte` | SKT34.1 13.6.4 2) | "the receiver sets the SDA line to low (= acknowledge) level" | verified |
| KT34.17 | The RTC-8564's data hold time tHD;DAT is at least 0 ns | TASK.md rule 2 (Keyer's change comes after the SCL fall) | SKT34.1 8.2 | "Data hold time tHD; DAT 0 ns" | verified |
| KT34.18 | Bytes go most significant bit first, eight bits then the acknowledge | TASK.md bus | SKT34.4 3.1.5 | "Data is transferred with the Most Significant Bit (MSB) first" | verified |
| KT34.19 | A device that does not stretch SCL meets tSU;DAT by meeting tVD | report.md (why the judge measures only tVD) | SKT34.4 Table 11 note 4 | "automatically be the case if the device does not stretch the LOW period" | verified |
| KT34.20 | `rtc8564` decodes a read only as S, address write, register, Sr, address read; it does not check the slave address; it has handlers for registers 0x00 to 0x0F only (a byte at 0x10 raises in the decoder); its date/time line uses the last value seen of each field, -1 before any | TASK.md "what the judge does"; judge `transactions()`, `expected()` | SKT34.5 `rtc8564/pd.py` | "TODO: We should only handle packets to the RTC slave (0xa2/0xa3)." | verified (pinned code) |
| KT34.21 | `i2c` reports ACK and NACK as annotations, not warnings; it warns only on an unhandled address byte | judge `decoded` (the ACK/NACK texts are compared) | SKT34.5 `i2c/pd.py` | "cmd = 'ACK' if value == 0 else 'NACK'" | verified (pinned code) |

Not used: the bus timeout (a transaction longer than 1 s is dropped,
SKT34.1 13.6.3; every judged transaction is under 1 ms), the STOP bit, the
alarm and timer functions, CLKOUT and /INT. Keyer does not keep time: the
host supplies every byte the master reads.

## Tier 2 order T35: `xfp` (XFP module management over i2c)

Every source was fetched with plain curl on 2026-12-17 into `fetch/`. No
terms were accepted and no account was used.

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SKT35.1 | SFF Committee INF-8077i, 10 Gigabit Small Form Factor Pluggable Module (XFP MSA), Rev 4.5, 31 Aug 2005 (`fetch/INF-8077i.pdf`) | <https://members.snia.org/document/dl/26514> (the INF-8077 link on <https://www.snia.org/technology-communities/sff/specifications?combine=8077>) | `17be5d8c…` | fetched 2026-12-17 |
| SKT35.2 | NXP UM10204, I2C-bus specification and user manual, Rev 7.0, 1 Oct 2021 (`fetch/UM10204.pdf`); the same file as the repo's FACTS S8 | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f…` (matches S8) | fetched 2026-12-17 |
| SKT35.3 | sigrok `xfp` decoder at the pinned commit 71f4514: `xfp/pd.py`, `xfp/__init__.py`, and the tables it imports, `common/plugtrx/mod.py` | `~/.cache/keyer-sigrok/71f4514/` | `1bdc38d2…` (pd.py), `a7bed886…` (`__init__.py`), `61a6b5e3…` (mod.py) | read 2026-12-17 |
| SKT35.4 | sigrok `i2c` decoder at 71f4514, `i2c/pd.py` (the layer below `xfp`; it reads the logic channels, nothing below it) | `~/.cache/keyer-sigrok/71f4514/i2c/pd.py` | `b6899137…` | read 2026-12-17 |

The decoder's own reference, `ftp://ftp.seagate.com/sff/INF-8077.PDF`,
timed out (the Seagate SFF FTP site is gone); SKT35.1 is the same
specification from SNIA, which now hosts the SFF documents.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT35.1 | The XFP management interface is a 2-wire serial bus: SCL from the host, SDA bidirectional and open-drain, with host pull-ups | TASK pins; `Bus`, `Master` | SKT35.1 4.1, 4.4 (p. 42, 45) | "This pin is open-drain or open-collector driven" | verified |
| KT35.2 | XFP modules are slaves only; the host is the bus master and starts every transfer | TASK role; `Master` | SKT35.1 4.4 (p. 45) | "XFP transceivers operate only as slave devices." | verified |
| KT35.3 | The module's address is 1010000x (A0h write, A1h read) | TASK; `ADDR7` | SKT35.1 4.2 (p. 43), Table 30 | "The 2-wire serial interface address of the XFP module is 1010000X (A0h)." | verified |
| KT35.4 | The module ACKs its device address and every byte the host writes; the host ACKs each read byte except the last, which it ends with NACK and STOP | TASK rules 1, 4; `expected_i2c`, `Master._read` | SKT35.1 4.4 (p. 45), 4.5.5 (p. 49) | "acknowledged by the host for all but the final byte read" | verified |
| KT35.5 | Table 26: fSCL 0 to 400 kHz; tLOW at least 1.3 us; tHIGH at least 0.6 us; tBUF at least 20 us between STOP and START; tHD,STA, tSU,STA, tSU,STO at least 0.6 us; data-in set-up 0.1 us, hold 0 | TASK rate; `PROFILES["fast"]` | SKT35.1 Table 26 (p. 43) | "Clock Frequency fSCL 0 400 kHz" | verified |
| KT35.6 | SDA may change only while SCL is low; a change while SCL is high is a START (falling) or STOP (rising); words are 8 bits, MSB first | TASK rule 6; `timing_problems` | SKT35.1 4.4 (p. 45) | "Data on the SDA pin may change only during SCL low time periods." | verified |
| KT35.7 | The module may stretch the clock (hold SCL low) for at most 500 us (T_clock_hold) | TASK rule 7; `T_CLOCK_HOLD`, `Master` | SKT35.1 Table 27 (p. 44), 4.4 | "Maximum time the XFP module may hold the SCL line low" | verified |
| KT35.8 | The module keeps an address counter: last address accessed plus one, incremented per byte sent or received, rolling over within the 128-byte page; reading both pages takes two reads, from 0 and from 128 | TASK host pattern; `make_script` | SKT35.1 4.5.2 (p. 46-47) | "one with start address of ZERO and another with start address of 128" | verified |
| KT35.9 | Random read: a dummy write of the device address and the memory address, then a repeated START and the read address; current-address read: only the read address | TASK; `Master._script` | SKT35.1 4.5.3, 4.5.4 (p. 47) | "A random read operation requires a "dummy" write operation" | verified |
| KT35.10 | Byte 0 (and byte 128 of table 01h) is the identifier; an XFP uses 06h | TASK content; `make_image` | SKT35.1 5.2, Table 32 (p. 58) | "The XFP transceiver should use identifier 06h." | verified |
| KT35.11 | Byte 127 is the table select byte, 01h (serial ID) after power-up or reset; table 01h is the serial ID | TASK content; `make_image` | SKT35.1 5.5 (p. 61), Figure 28 | "shall default on power-up or reset to 01h" | verified |
| KT35.12 | CC_BASE, byte 191: the low 8 bits of the sum of bytes 128 to 190 | TASK rule 3; `make_image`, `XfpModel._load` | SKT35.1 5.36 (p. 92), Table 46 | "the low order 8 bits of the sum of the contents" | verified |
| KT35.13 | CC_EXT, byte 223: the low 8 bits of the sum of bytes 192 to 222 | TASK rule 3; `make_image`, `XfpModel._load` | SKT35.1 5.43 (p. 97), Table 46 | "the sum of the contents of all the bytes from byte 192 to byte 222" | verified |
| KT35.14 | Table 01h fields: vendor name 148-163, OUI 165-167, part number 168-183, revision 184-185 (ASCII, left-aligned, space padded), wavelength 186-187 (value/20 nm), max case temperature 190, serial number 196-211, date code 212-219 (YYMMDD in ASCII, then a 2-character lot code) | `make_image` (host content only; the firmware does not interpret it) | SKT35.1 Table 46 (p. 81-82), 5.28, 5.39, Table 55 | "left-aligned and padded on the right with ASCII spaces (20h)" | verified |
| KT35.15 | Packet error checking (CRC-8) is off after power-up or reset until the host enables it; the judge never enables it, so no CRC-8 is sent | TASK; report | SKT35.1 4.5.1 (p. 46) | "will default to being disabled on power-up or reset" | verified |
| KT35.16 | I2C: START is SDA falling while SCL is high, STOP SDA rising while SCL is high; data stable while SCL is high; MSB first; the ninth clock is the acknowledge | TASK; `Master`, `XfpModel` | SKT35.2 3.1.4, 3.1.5, 3.1.6 | "A HIGH to LOW transition on the SDA line while SCL is HIGH defines a START condition." | verified |
| KT35.17 | tSU;DAT (data set-up before SCL rises): at least 250 ns in Standard-mode, 100 ns in Fast-mode | TASK rule 6; `T_SU_DAT` | SKT35.2 Table 11 | "tSU;DAT data set-up time 250 - 100 - 50 - ns" | verified |
| KT35.18 | tVD;DAT and tVD;ACK (SCL low to SDA valid): at most 3.45 us Standard-mode, 0.9 us Fast-mode; the limit holds only when the device does not stretch; a stretching device must have data valid a set-up time before it releases SCL | TASK rule 6; `T_VD_DAT`, `timing_problems` | SKT35.2 Table 11, notes 3, 10, 11 | "If the clock stretches the SCL, the data must be valid by the set-up time" | verified |
| KT35.19 | Standard-mode: fSCL at most 100 kHz, tLOW at least 4.7 us, tHIGH at least 4.0 us, tSU;STA 4.7 us, tHD;STA 4.0 us, tSU;STO 4.0 us, tBUF 4.7 us | TASK rate; `PROFILES["std"]`, `["rtl"]` | SKT35.2 Table 11 | "up to 100 kbit/s in the Standard-mode, up to 400 kbit/s in the Fast-mode" | verified |
| KT35.20 | A target may hold SCL low after a byte to make the controller wait (clock stretching) | TASK rule 7; `Master` waits for SCL high | SKT35.2 3.1.5, 3.1.9 | "it can hold the clock line SCL LOW to force the controller into a wait state" | verified |
| KT35.21 | Mod_DeSel: the module must ignore the bus unless the host holds Mod_DeSel low | report only (not modelled; the module is always selected) | SKT35.1 4.2 (p. 43) | "The module must not respond to or accept 2-wire serial bus instructions unless it is selected." | verified |
| KT35.22 | `xfp` uses only `i2c`'s DATA READ items: it counts them from the start of the recording (no reset, addresses and written offsets ignored), decodes counts 0-127 as the lower page and 128-255 as table 01h only if byte 127 read 01h | TASK "how it is judged"; `messages`, report | SKT35.3 `decode`, `MAP_LOWER_MEMORY`, `MAP_HIGH_TABLE_1` | "if cmd != 'DATA READ': return" | verified (source read) |
| KT35.23 | `xfp` raises a Python exception (so sigrok-cli fails) when a byte of 42-57 (AUX thresholds) is not 0 (`"%d" % name`), when an ASCII field holds a byte above 7Fh, or when the date code is not digits | `make_image` (host content kept clear of them); report | SKT35.3 `alarm_warnings`, `vendor`, `manuf_date` | "self.annotate(name, "%d" % name, value, cnt_idx + idx," | verified (source read) |
| KT35.24 | `i2c` samples SDA at each SCL rising edge, finds START/STOP as SDA edges while SCL is high, and its only warning is "Unhandled address byte" | `decoded`; TASK | SKT35.4 `decode`, `handle_address_or_data` | "Wait for a START condition (S): SCL = high, SDA = falling." | verified (source read) |

Nothing in TASK.md or the judge rests on an unverified fact.

## Tier 2 order T36: `tca6408a` (TI TCA6408A over i2c)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT36.1 | Texas Instruments TCA6408A datasheet, SCPS192E (April 2009, revised January 2023), `fetch/tca6408a.pdf`, text `fetch/tca6408a.txt` | <https://www.ti.com/lit/ds/symlink/tca6408a.pdf> | `1c6030f7…` | fetched 2026-12-17 (plain curl, 200, application/pdf) |
| SKT36.2 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021, `fetch/UM10204.pdf`, text `fetch/UM10204.txt`. Same bytes as the repo's FACTS S8 (`dc91f00f…`) | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f…` | fetched 2026-12-17 (plain curl, 200, application/pdf) |
| SKT36.3 | libsigrokdecode at the pinned commit `71f4514430`: `decoders/tca6408a/pd.py`, `decoders/tca6408a/__init__.py`, `decoders/i2c/pd.py` (the cache `~/.cache/keyer-sigrok/71f4514/`, fetched by `scripts/sigrok_decoders.sh`; repo FACTS S71) | <https://github.com/sigrokproject/libsigrokdecode> | `1d4f5045…` (tca6408a/pd.py), `7cf43140…` (`__init__.py`), `b6899137…` (i2c/pd.py, as S71) | read 2026-12-17 from the pinned copy |

The tca6408a decoder names no reference document of its own (its
docstring names only the TI part), and the i2c decoder names none, so
nothing else was fetched.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT36.1 | START is SDA falling while SCL is high; STOP is SDA rising while SCL is high | TASK.md "I2C"; judge `timing_problems`, `Tca6408a`, `controller_edges` | SKT36.2 3.1.4 | "A HIGH to LOW transition on the SDA line while SCL is HIGH defines a START" | verified |
| KT36.2 | SDA is stable while SCL is high and changes only while SCL is low | TASK.md "I2C"; judge `timing_problems` | SKT36.2 3.1.3 | "can only change when the clock signal on the SCL line is LOW" | verified |
| KT36.3 | Standard-mode carries up to 100 kbit/s; the TCA6408A supports 100 kHz and 400 kHz | TASK.md "Bus"; judge `BUS_HZ` | SKT36.2 3.1.1; SKT36.1 section 3 | "up to 100 kbit/s in the Standard-mode"; "supports both 100-kHz (Standard-mode) and 400-kHz (Fast-mode)" | verified |
| KT36.4 | Standard-mode fSCL is 0 to 100 kHz | TASK.md "Timing"; judge `T_PERIOD` | SKT36.2 Table 11; SKT36.1 6.6 | "fSCL SCL clock frequency 0 100" | verified |
| KT36.5 | Standard-mode tLOW at least 4.7 us, tHIGH at least 4.0 us | TASK.md "Timing"; judge `T_LOW`, `T_HIGH` | SKT36.2 Table 11; SKT36.1 6.6 (tscl 4.7, tsch 4) | "tLOW LOW period of the SCL clock 4.7"; "tHIGH HIGH period of the SCL clock 4.0" | verified |
| KT36.6 | Standard-mode tHD;STA at least 4.0 us, tSU;STA (repeated START) at least 4.7 us | TASK.md "Timing"; judge `T_HD_STA`, `T_SU_STA` | SKT36.2 Table 11; SKT36.1 6.6 | "tHD;STA hold time (repeated) START ... 4.0"; "tSU;STA set-up time for a repeated ... 4.7" | verified |
| KT36.7 | Standard-mode tSU;STO at least 4.0 us, tBUF (STOP to START) at least 4.7 us | TASK.md "Timing"; judge `T_SU_STO`, `T_BUF` | SKT36.2 Table 11; SKT36.1 6.6 | "tSU;STO set-up time for STOP condition 4.0"; "tBUF bus free time between a STOP 4.7" | verified |
| KT36.8 | Standard-mode tSU;DAT at least 250 ns; tHD;DAT at least 0 for I2C-bus devices | TASK.md "Timing"; judge `T_SU_DAT`, `timing_problems` | SKT36.2 Table 11; SKT36.1 6.6 (tsds 250, tsdh 0) | "tSU;DAT data set-up time 250" | verified |
| KT36.9 | A byte is eight bits, most significant bit first, each followed by an acknowledge bit | TASK.md "I2C"; judge `controller_edges`, `Tca6408a` | SKT36.2 3.1.5 | "Data is transferred with the Most Significant Bit (MSB) first" | verified |
| KT36.10 | ACK: the transmitter releases SDA on the ninth clock and the receiver pulls it low; SDA high is NACK | TASK.md "I2C"; judge `Tca6408a`, `expected` | SKT36.2 3.1.6 | "When SDA remains HIGH during this ninth clock pulse, this is defined as the Not" | verified |
| KT36.11 | A controller-receiver NACKs the last byte it reads, before STOP or a repeated START | TASK.md "Host interface"; judge `expected` ("NACK") | SKT36.2 3.1.6 item 5, 3.1.10; SKT36.1 8.5.2.2 | "A controller-receiver must signal the end of the transfer to the target transmitter." | verified |
| KT36.12 | After START: a 7-bit address then the R/W bit, 0 write, 1 read | TASK.md "I2C"; judge `controller_edges`, `Tca6408a` | SKT36.2 3.1.10 | "a ‘zero’ indicates a transmission (WRITE), a ‘one’ indicates a request" | verified |
| KT36.13 | Bus lines are open drain (wired-AND) with pull-ups; both lines are high when the bus is free | TASK.md "Pins and bus"; judge `Tca6408a` (drive-high check), `timing_problems` (idle at reset and end) | SKT36.2 3.1.1 | "When the bus is free, both lines are HIGH."; "must have an open-drain or open-collector" | verified. The same section allows a push-pull SCL for a single controller with no clock-stretching device; the sheet still asks for open drain on both lines |
| KT36.14 | A register read is a write of the register number, a repeated START, the address with R/W = 1, the data byte, NACK, STOP | TASK.md "Host interface"; judge `expected`, `controller_edges` | SKT36.1 8.5.2.2, Figure 8-7; SKT36.2 3.1.10 (combined format) | "the controller will send a START condition again, followed by the target address" | verified |
| KT36.15 | The TCA6408A's address is 010000 then the ADDR pin: 0x20 with ADDR low, 0x21 with ADDR high | TASK.md (intro, "Host interface"); judge `EXT`, `Tca6408a` | SKT36.1 8.6.1, Table 8-3 | "32 (decimal), 20 (hexadecimal)"; "33 (decimal), 21 (hexadecimal)" | verified |
| KT36.16 | Command byte 00 Input Port (read), 01 Output Port, 02 Polarity Inversion, 03 Configuration; power-up defaults xx, FF, 00, FF | TASK.md "TCA6408A registers"; judge `Regs` | SKT36.1 8.6.2, Table 8-4 | "03 Configuration Read/write byte 1111 1111" | verified |
| KT36.17 | The command byte is sent only in a write transmission; a read starts with a write of it | TASK.md "Host interface"; judge `expected` | SKT36.1 8.6.2, 8.6.3 | "The command byte is sent only during a write transmission." | verified |
| KT36.18 | The Input Port reads the pin levels whether a pin is input or output; writes to it have no effect | TASK.md "TCA6408A registers"; judge `Regs.read` | SKT36.1 8.6.3 | "reflects the incoming logic levels of the pins, regardless of whether the pin" | verified |
| KT36.19 | Polarity inversion applies to pins configured as inputs; Configuration bit 1 = input, 0 = output | judge `Regs.read` (the model's input port) | SKT36.1 8.6.3 | "allows polarity inversion of pins defined as inputs by the Configuration Register" | verified |
| KT36.20 | The TCA6408A's SDA output (data and ACK) is valid at most 1 us after SCL falls | judge `RESP_NS` (the model answers 300 ns after SCL falls); TASK.md "Timing" | SKT36.1 6.6 (tvd(data), tvd(ack)) | "Valid data time, SCL low to SDA output valid ... 1" | verified |
| KT36.21 | The TCA6408A does not stretch the clock | TASK.md "Pins and bus"; judge `Tca6408a` (never holds SCL) | none: SKT36.1 has no statement either way (searched for "stretch") | none | unverified: inferred from the datasheet's silence; the sheet says so |
| KT36.22 | sigrok's `tca6408a` warns on a write or read address other than 0x20 or 0x21 after a START; it names a register only from the first data byte written after the address; it shows a read only after a command byte and a repeated START (a STOP between them, or a read with no command byte, shows nothing); a command byte above 3 makes the decoder raise an exception | TASK.md "Host interface", "How you are judged"; judge `decoded`, `expected` | SKT36.3 `tca6408a/pd.py` (`check_correct_chip`, `decode`, `handle_reg_0x%02x`) | "if addr not in (0x20, 0x21):"; "# If we see a Repeated Start here, the master wants to read." | verified (read in the pinned file, and on the judge's waveforms) |
| KT36.23 | sigrok's `i2c` texts: Start, Start repeat, Stop, ACK, NACK, "Address write: 20", "Address read: 20", Write, Read, "Data write: XX", "Data read: XX"; the address shown shifted (7 bits) by default | judge `expected`, `decoded` | SKT36.3 `i2c/pd.py` (`proto`, option `address_format` default `shifted`) | "'ADDRESS WRITE': [7, 'Address write: {b:02X}'" | verified |

## Tier 2 order T37: `usb_packet` (USB low-speed packets over usb_signalling)

All fetched 2026-12-17 with plain `curl` (no terms page, no account, no
changed headers) into `fetch/`. The zip was unpacked in its own directory
(`fetch/usb_20_x/`); `usb_20.pdf` was read through `pdftotext -layout`.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT37.1 | Universal Serial Bus Specification, Revision 2.0 (`usb_20.pdf`, inside the USB-IF's zip) | https://www.usb.org/sites/default/files/usb_20_20250603.zip | zip `5fe9c53c04033818`, pdf `d39698a33486c399` | fetched 2026-12-17 |
| SKT37.2 | USB-IF white paper "Cyclic Redundancy Checks in USB" (`crcdes.pdf`) | https://www.usb.org/sites/default/files/crcdes.pdf | `e96f54d75c273121` | fetched 2026-12-17 |
| SKT37.3 | sigrok `usb_signalling` decoder at the pinned commit 71f4514 (`pd.py`) | `~/.cache/keyer-sigrok/71f4514/usb_signalling/pd.py` (scripts/sigrok_decoders.sh) | `cbc8f741c57644eb` | read 2026-12-17 |
| SKT37.4 | sigrok `usb_packet` decoder at the pinned commit 71f4514 (`pd.py`) | `~/.cache/keyer-sigrok/71f4514/usb_packet/pd.py` | `308303361b7f4d69` | read 2026-12-17 |

The decoders' own references are Wikipedia (not a primary source, not
used) and `http://www.usb.org/developers/docs/`, whose current form is
SKT37.1. The hashes of SKT37.1 and SKT37.2 equal those of the repository's
FACTS S1 and S2.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT37.1 | Low-speed rate 1.5 Mbit/s, a function transmits within +-1.5% | TASK rate; judge `BIT_HZ`, `RATE_TOL` | SKT37.1 7.1.11, Table 7-10 `TLDRATE` | "(TLDRATE) is 1.50 Mb/s ±1.5% (15,000 ppm)" | verified |
| KT37.2 | Low speed: J is differential 0 (D- high, D+ low), K is differential 1 (D+ high, D- low), SE0 both low | TASK pins; judge `LEVELS`, `sym_of` | SKT37.1 Table 7-2 | "Data J state: Low-speed Differential “0”"; "D- > VOH (min) and D+ < VOL (max)" | verified |
| KT37.3 | A low-speed function has its pull-up on D-; the host's port pulls down (15 k); idle is D- high, D+ low | TASK pins; judge `PULLUPS`, `Bus` idle level | SKT37.1 7.1.5.1, Table 7-2 (Idle state) | "Low-speed devices are terminated ... with the pull-up resistor on the D- line" | verified |
| KT37.4 | SYNC is KJKJKJKK (the byte 0x80 sent LSb first, NRZI from J) | TASK framing; judge `token_bits`, `data_bits` | SKT37.1 7.1.10, 8.2 | "3 KJ pairs followed by 2 K’s for a total of eight symbols" | verified |
| KT37.5 | NRZI: a 1 is no change, a 0 is a change | TASK framing; judge `symbols`, `runs_to_bits` | SKT37.1 7.1.8 | "a “1” is represented by no change in level and a “0”" | verified |
| KT37.6 | Bit stuffing: a 0 after six 1s, the SYNC's last 1 counted, also directly before the EOP | TASK framing; judge `symbols`, `runs_to_bits` | SKT37.1 7.1.9 | "A zero is inserted after every six consecutive ones"; "counted as the first one" | verified |
| KT37.7 | EOP: SE0 for about two bit times, then J for one bit time | TASK framing; judge `symbols` | SKT37.1 Table 7-2 | "SE0 for approximately 2 bit times followed by a J for 1 bit time" | verified |
| KT37.8 | Seven 1s in a row are a bit stuffing error; the packet is ignored | TASK (receive); judge `runs_to_bits` | SKT37.1 7.1.9.1 | "seven consecutive ones anywhere in the packet, then a bit stuffing error" | verified |
| KT37.9 | Low-speed source jitter: +-25 ns between consecutive transitions, +-10 ns for paired ones, around N bit times | TASK timing; judge `JIT_NEXT_NS`, `JIT_PAIR_NS` | SKT37.1 7.1.13.1.1 | "within ±25 ns and within ±10 ns for any set of paired" | verified |
| KT37.10 | Differential-to-SE0 transition of a low-speed function's EOP: -40 to +100 ns off the bit grid (`TLDEOP`) | TASK timing; judge `DEOP_NS` | SKT37.1 Table 7-10 | "Upstream facing port source TLDEOP ... -40 100 ns" | verified |
| KT37.11 | A low-speed transmitter's EOP SE0 is 1.25 to 1.50 us wide | TASK timing; judge `SE0_NS` | SKT37.1 7.1.13.2.1, Table 7-10 `TLEOPT` | "the transmitter’s SE0 for EOP width must be between 1.25 µs and 1.50 µs" | verified |
| KT37.12 | Inter-packet delay runs from the EOP's SE0-to-J to the next J-to-K; a function answers after at least 2 and at most 6.5 bit times (7.5 with a captive cable, measured at the plug); the host leaves at least 2 bit times of J and answers within 7.5 | TASK timing; judge `TURN_BITS`, `ACK_DELAY`, `HOST_GAP` | SKT37.1 7.1.18.1 | "A device must provide at least two bit times of inter-packet delay"; "(TRSPIPD1) cable is 6.5 bit times" | verified. The judge holds the function to 6.5 at its own pins (the cable-free figure) |
| KT37.13 | A party expecting a response times out after 16 to 18 bit times; the host waits at least 18 | TASK host; judge `HOST_TIMEOUT` | SKT37.1 7.1.19.1 | "will not time out before 16 bit times but will timeout before 18" | verified |
| KT37.14 | Bits are sent least significant bit first | TASK framing; judge `bits_of` | SKT37.1 8.1 | "Bits are sent out onto the bus least-significant bit (LSb) first" | verified |
| KT37.15 | PID: a 4-bit type then its one's complement; OUT 0001B, IN 1001B, DATA0 0011B, DATA1 1011B, ACK 0010B, NAK 1010B (bytes E1, 69, C3, 4B, D2, 5A) | TASK packets; judge `PID` | SKT37.1 8.3.1, Table 8-1 | "The PID check field is generated by performing a one’s complement" | verified (byte values computed from the table) |
| KT37.16 | Token: PID, ADDR (7 bits), ENDP (4 bits), CRC5; a function decodes both fields and ignores a token that does not match; an IN-only endpoint ignores OUT | TASK packets; judge `token_bits`, distractor traffic | SKT37.1 8.3.2, 8.4.1 Figure 8-5, 8.3.1 | "a mismatch on either field must cause the token to be ignored"; "an IN-only endpoint must ignore an OUT token" | verified |
| KT37.17 | CRC5 covers ADDR and ENDP: x^5 + x^2 + 1, register seeded with ones, the result inverted | TASK packets; judge `crc5` | SKT37.1 8.3.5, 8.3.5.1 | "seeded with an all-ones pattern"; "the CRC in the generator is inverted" | verified |
| KT37.18 | CRC16 covers the data field only: x^16 + x^15 + x^2 + 1, seeded with ones, inverted | TASK packets; judge `crc16` | SKT37.1 8.3.5.2, 8.4.4 | "1000000000000101B"; "computed over only the data field in the packet" | verified |
| KT37.19 | Worked CRC examples (setup addr 15 endp e: 10111; in addr 70 endp 4: 01110; data0 00 01 02 03: 1111011101011110; data1 23 45 67 89: 0111000000111000), bits in the order sent | judge `test_usb_packet_selfcheck_crc` | SKT37.2 "Examples of CRC computation" | "setup addr 15 endp e"; "data1 23 45 67 89" | verified (the judge's functions reproduce all four) |
| KT37.20 | A low-speed data payload is at most 8 bytes | TASK messages (1 to 8 bytes) | SKT37.1 8.4.4 | "The maximum data payload size allowed for low-speed devices is 8 bytes." | verified |
| KT37.21 | A function answers an IN: no response to a corrupted token, NAK when it has no data, else a data packet; the host ACKs good data and stays silent on corrupted data | TASK role; judge `Host`, `transcript_problems` | SKT37.1 8.4.6.1 Table 8-4, 8.4.6.2 Table 8-5 | "Return no response"; "Issue NAK handshake"; "Discard data, return no response" | verified |
| KT37.22 | The transmitter toggles DATA0/DATA1 only on a valid ACK; without one it resends the identical packet with the same PID | TASK toggle rule; judge `transcript_problems` | SKT37.1 8.6, 8.6.3, 8.6.4 | "Transmitter sequence bits toggle only when the data transmitter receives a valid ACK" | verified |
| KT37.23 | An interrupt endpoint may use the alternating toggle with retry (the judge requires it); configuring sets the toggle to DATA0 | TASK toggle rule (first packet DATA0) | SKT37.1 5.7.5, 9.1.1.5 | "either alternating data toggle bits"; "setting the data toggle ... to the value DATA0" | verified |
| KT37.24 | usb_signalling, low-speed option: (D+, D-) = (1, 0) is K, (0, 1) is J; SOP is J to K; samples at mid-bit from 1.5 Mbit/s and nudges its clock on transitions; SE0 then J ends a packet; an SE0 of over 2.5 us is annotated Reset, over 1.2 us outside a packet Keep-alive | TASK (decoder); judge `STACK`, `SIG_OK` | SKT37.3 `symbols`, `bitrates`, `get_bit`, `get_eop`, `handle_idle` | `'low-speed': { ... (1, 0): 'K', (0, 1): 'J'` | verified (read; the ±1.5% rate with 8 bytes of FF, 00 and 7F FE decoded cleanly in the judge writer's own trial) |
| KT37.25 | usb_packet: SYNC must read 00000001; packet texts "IN ADDR a EP e", "DATA0 [ 12 34 ]", "ACK", "NAK"; field errors "CRC5 ERROR", "CRC16 ERROR", "SYNC ERROR" | judge `sigrok_packets`, `transcript_problems` | SKT37.4 `handle_packet` | `if sync != '00000001':` | verified (read) |

## Tier 2 order T38: `cfp` (CFP module management over mdio)

All fetched with plain curl on 2026-12-17 into `fetch/` (no account, no
terms, no header changes). www.cfp-msa.org now serves an unrelated blog
(SKT38.6); the MSA's own documents were taken from the Internet Archive's
unmodified (`id_`) copies of their original URLs. The Archive's CDX index
was offline; the documents page (SKT38.3) gave the URLs.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT38.1 | CFP MSA Management Interface Specification, Version 2.4 r06b, June 8 2015 | https://web.archive.org/web/20161230230740id_/http://www.cfp-msa.org/Documents/CFP_MSA_MIS_V2p4r06b.pdf | db3ba0e04b6a111c | fetched 2026-12-17 |
| SKT38.2 | CFP MSA Hardware Specification, Revision 1.4 | https://web.archive.org/web/20180424202820id_/http://www.cfp-msa.org/Documents/CFP-MSA-HW-Spec-rev1-40.pdf | 98ec15a1cc5ac9d0 | fetched 2026-12-17 |
| SKT38.3 | CFP MSA documents page (archived 2016-12-22), the index of SKT38.1 and SKT38.2 | https://web.archive.org/web/20161222053905id_/http://www.cfp-msa.org/documents.html | c6076b0e52e22f21 | fetched 2026-12-17 |
| SKT38.4 | Microchip LAN8742A/LAN8742Ai datasheet DS00001989A (restates IEEE 802.3 Clause 22 MDIO frame and timing) | https://ww1.microchip.com/downloads/en/DeviceDoc/DS_LAN8742_00001989A.pdf | 6bba9e47b1297f53 | fetched 2026-12-17 |
| SKT38.5 | TI DP83867IR/CR datasheet SNLS484J (MDIO turnaround and pull-up) | https://www.ti.com/lit/ds/symlink/dp83867ir.pdf | f990ea98eb8339ba | fetched 2026-12-17 |
| SKT38.6 | www.cfp-msa.org home page today (not the MSA any more; no fact used) | https://www.cfp-msa.org/ | f15059ad45753e39 | fetched 2026-12-17 |
| SKT38.7 | sigrok decoders `cfp/pd.py` and `mdio/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/{cfp,mdio}/pd.py | cfp ecc56a1241d57e13, mdio 16fafb149aec94be | read 2026-12-17 |

IEEE 802.3 itself (Clause 45 and 22.2.4/22.3.4) was not fetched: it needs
an IEEE account. Facts from it are taken from the restatements above or
marked unverified.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT38.1 | The CFP management interface is MDIO with IEEE 802.3 Clause 45 frames. | TASK role, frame | SKT38.1 2.4 | "uses the communication data frame structure defined in IEEE 802.3 Clause 45" | verified |
| KT38.2 | A frame is 64 bits: a 32-bit preamble of ones, then the command body. | TASK frame; judge `frame_bits` | SKT38.1 2.4; SKT38.4 Fig. 3-5 ("32 1's") | "The total bit length of each frame is 64, consisting of 32 bits preamble" | verified |
| KT38.3 | Body fields in order: ST (2), OP (2), port address (5), device address (5), TA (2), 16-bit address/data. ST is 00. | TASK frame; judge `frame_bits` | SKT38.1 Fig. 2 | "32-bit Preamble ST OP PHYADR DEVADD TA 16-bit ADDRESS/DATA" | verified |
| KT38.4 | OP: 00 address, 01 write, 11 read, 10 post-read-increment-address (a read). | TASK frame, outbox; judge OP_* | SKT38.1 Fig. 2 | "11 Read ... 10 Post Read Inc Add" | verified |
| KT38.5 | Address and data fields are sent most significant bit first (D15 first). | TASK frame | SKT38.4 Fig. 3-5 (Clause 22 frame) | "A4 A3 A2 A1 A0 R4 R3 R2 R1 R0 ... D15 D14 ... D1 D0" | verified for Clause 22; for Clause 45 the decoder (SKT38.7) reads MSB first |
| KT38.6 | MDC is driven by the host; MDIO is bidirectional, driven by host or module by direction. | TASK role | SKT38.1 2.1; SKT38.2 2.5 | "MDC is the MDIO Clock line driven by the Host" | verified |
| KT38.7 | CFP MDC rate: up to 4 MHz, down to 100 kHz. | TASK rate; judge F_MDC, F_MDC_SHORT | SKT38.1 2.2 a; SKT38.2 2.6.3 | "up to 4 MHz while maintaining the downward compatibility to 100 kHz" | verified |
| KT38.8 | Reads and writes both happen on the rising edge of MDC. | TASK sampling | SKT38.1 2.2 b; SKT38.4 3.5 | "Both read and write activities occurring on the rising edge of the MDC clock only." | verified |
| KT38.9 | A CFP module supports MDIO device address 1 only. | TASK DEVAD rule; judge DEVAD | SKT38.1 2.2 c | "Supports MDIO Device Address 1 only, among 32 available addresses." | verified |
| KT38.10 | The port address comes from 5 hardware pins PRTADR4..0 set by the host and must match the frame's port address. | TASK inbox byte 0 (replaces the pins) | SKT38.2 2.6.4, Table 2-4 | "driven by host to set the module Physical Port Address" | verified |
| KT38.11 | The module's MDIO input needs at least 10 ns setup and hold around the MDC rising edge. | TASK host timing (the judge gives far more) | SKT38.2 2.6.3; SKT38.4 Table 5-15 | "shall support a minimal 10 ns setup and hold time" | verified |
| KT38.12 | Data from the PHY/module is valid at most 300 ns after the MDC rising edge, and does not change before it (0 ns min). | TASK timing rule; judge T_VAL_NS, `timing_problems` | SKT38.4 Table 5-15 (IEEE 802.3 22.3.4 restated) | "MDIO (read from PHY) output valid from rising edge of MDC ... 300" | verified for Clause 22; the same limit for Clause 45 modules is unverified (SKT38.2 Fig. 2-5 names t_delay without a value) |
| KT38.13 | MDC is aperiodic: period at least 400 ns, high and low at least 160 ns, no maximum. | TASK host timing | SKT38.4 3.5, Table 5-15 | "There is no maximum time between edges." | verified for Clause 22 |
| KT38.14 | Read turnaround: nobody drives the first TA bit; the addressed device drives 0 in the second, then the data. Writes (and address frames) carry TA = 10 from the host. | TASK read window; judge `timing_problems` window | SKT38.5 7.4.2 | "drives the MDIO with a zero for the second bit of turnaround" | verified for Clause 22; Clause 45 the same is unverified (the mdio decoder checks exactly this) |
| KT38.15 | MDIO has a pull-up that holds it high when idle and in turnaround. | TASK pins (open drain, pull-up) | SKT38.5 7.4.2; SKT38.2 Fig. 2-8 | "during IDLE and turnaround, pulls MDIO high" | verified |
| KT38.16 | CFP register map: 8000-807F CFP NVR 1, 8080-80FF NVR 2, 8100-817F NVR 3, 8180-81FF NVR 4, 8400-84FF vendor NVR 1/2, 8800-88FF user NVR 1/2, 9000-9FFF vendor private, A000-A07F module VR 1, A080-A0FF MLG VR 1. | TASK what cfp shows; judge `script` | SKT38.1 Table 2 | "8000 807F RO 128 8 CFP NVR 1. Basic ID registers." | verified |
| KT38.17 | Register 8000h is the module identifier: 0Eh CFP, 11h CFP2, 12h CFP4, 15h-FFh reserved. | TASK; judge `script` | SKT38.1 Table 23 | "8000 1 RO 7~0 Module Identifier" | verified |
| KT38.18 | NVR registers carry data in the low 8 bits; the upper 8 bits are reserved (read as 0, 3.5). | judge `script` (NVR words < 0x100) | SKT38.1 3.2, 3.5 | "lower 8-bit of space filled with data" | verified |
| KT38.19 | An address frame loads the MMD's address register; read and write frames use it; post-read-increment increments it after the read. | TASK (the module need not track it); judge `expected_decode` | none fetched (IEEE 802.3 45.3); SKT38.1 only names the OP; SKT38.7 implements it with one register for the whole bus | - | unverified |
| KT38.20 | sigrok `mdio` samples MDIO at every MDC rising edge, needs at least 32 preamble ones (fewer is "SHORT PREAMBLE"), flags a TA error if TA bit 2 is not 0 (and TA bit 1 not 1 for address/write), and reports a read only for OP 1x. `cfp` annotates reads only. | TASK decoder; judge `decoded` | SKT38.7 | "if self.preamble_len < 32:" | verified (code read) |

## Tier 2 order T40: `ad79x0` (Analog Devices AD7920 over spi)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT40.1 | Analog Devices, AD7910/AD7920 data sheet, Rev. C (24 pages; the PDF file has 38) | https://www.analog.com/media/en/technical-documentation/data-sheets/ad7910_7920.pdf, fetched as the Internet Archive's unmodified copy https://web.archive.org/web/20250805095513id_/https://www.analog.com/media/en/technical-documentation/data-sheets/ad7910_7920.pdf (plain curl to analog.com: HTTP/2 stream reset, no response) | 4eeb9e00f319b30f | fetched 2026-12-17, `fetch/ad7910_7920.pdf` |
| SKT40.2 | sigrok decoder `ad79x0`, pinned commit 71f4514, `ad79x0/pd.py` | ~/.cache/keyer-sigrok/71f4514/ad79x0/pd.py | b088c9555ebfe357 | read 2026-12-17 (the pinned copy) |
| SKT40.3 | sigrok decoder `spi`, pinned commit 71f4514, `spi/pd.py` | ~/.cache/keyer-sigrok/71f4514/spi/pd.py | ef9cac5098404dc1 | read 2026-12-17 (the pinned copy) |

The decoder names only the AD7910 and AD7920 (its `desc` and `__init__.py`), so the
AD7911/21 and AD7912/22 data sheets were not fetched. The decoder has no other
reference.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT40.1 | The AD7920's SDATA stream is four leading zeros, then the 12-bit result, MSB first | TASK.md (frame), judge `model_edges`, `inbox_bytes` | SKT40.1 p. 9, pin table | "four leading zeros followed by the 12 bits of conversion data" | verified |
| KT40.2 | VDD is 2.35 V to 5.25 V | judge `VREF` (4.095 V) | SKT40.1 p. 1 | "Specified for VDD of 2.35 V to 5.25 V" | verified |
| KT40.3 | The reference is VDD; the input range is 0 to VDD | judge `VREF`, TASK.md | SKT40.1 p. 1 | "The reference for the part is taken internally from VDD." | verified |
| KT40.4 | AD7920: 1 LSB = VDD/4096 (the decoder divides by 4095 instead, KT40.16) | report.md (doubts) | SKT40.1 p. 14, transfer function figure | "1LSB = VDD/4096 (AD7920)" | verified |
| KT40.5 | fSCLK 10 kHz min (the lowest at which specifications are guaranteed) to 5 MHz max | TASK.md (SCLK 1 MHz and 20 kHz), judge `SCLK_HZ`, `SLOW_SCLK_HZ` | SKT40.1 p. 6, Table 3 and note 3 | "Minimum fSCLK at which specifications are guaranteed." | verified |
| KT40.6 | Bits are clocked out on SCLK falling edges; CS falling clocks out the first leading zero | TASK.md, judge `timing_faults` (edges 4 to 16 move SDATA) | SKT40.1 p. 9 and p. 19 | "The bits are clocked out on the falling edge of the SCLK input." | verified |
| KT40.7 | t7, SCLK falling edge to data valid hold time: at least 10 ns (VDD <= 3.3 V), 9.5 ns, 7 ns (VDD > 3.6 V) | TASK.md, judge `DATA_MIN_NS` = 7 ns (VDD 4.095 V) | SKT40.1 p. 6, Table 3 | "SCLK to data valid hold time" | verified |
| KT40.8 | t4, data access time after SCLK falling edge: at most 40 ns | TASK.md (why the judge allows 250 ns instead) | SKT40.1 p. 6, Table 3 | "Data access time after SCLK falling edge" (40 ns max) | verified |
| KT40.9 | With a slow SCLK the master may read on rising edges; if CS falls with SCLK low, the first zero is read on the first rising edge | TASK.md (SPI mode 0), judge `STACK` | SKT40.1 p. 19 | "it is possible to read in data on each SCLK rising edge" | verified |
| KT40.10 | 16 SCLKs complete an AD7920 conversion; SDATA returns to three-state on the 16th falling edge (t8 at most 36 ns) | TASK.md (SDATA back to 0), judge `timing_faults` | SKT40.1 p. 19 and Table 3 | "On the 16th SCLK falling edge, the SDATA line goes back into three-state." | verified |
| KT40.11 | CS falling takes SDATA out of three-state | TASK.md (SDATA 0 while CS high stands in for three-state) | SKT40.1 p. 19 | "takes the bus out of three-state" | verified |
| KT40.12 | Normal mode needs CS low until at least the 10th SCLK falling edge; CS high between the 2nd and 10th powers the part down | TASK.md (the master never does), report.md | SKT40.1 p. 16 | "CS must remain low until at least 10 SCLK falling edges have elapsed" | verified |
| KT40.13 | t1 CS pulse width >= 10 ns, t2 CS to SCLK setup >= 10 ns, tQUIET >= 50 ns | judge `master_events` (T/2, 3 T) | SKT40.1 p. 6, Table 3 | "CS to SCLK setup time" (10 ns min) | verified |
| KT40.14 | Throughput at most 250 kSPS | judge (50 kSPS at 1 MHz, 1 kSPS at 20 kHz) | SKT40.1 p. 1 | "Throughput rate: 250 kSPS" | verified |
| KT40.15 | AD7910: four leading zeros, 10 bits, two trailing zeros | report.md (why Keyer plays the AD7920) | SKT40.1 p. 9 | "followed by the 10 bits of conversion data followed by two trailing zeros" | verified |
| KT40.16 | ad79x0 has one option, `vref` (default 1.5 V), and no chip option; it shows data / 4095 * vref as '%.6fV', where data is every MISO bit of the CS-low time, MSB first | TASK.md, judge `volts`, `STACK` | SKT40.2 | "vin = (self.data / ((2**12) - 1)) * self.options['vref']" | verified (pinned code) |
| KT40.17 | ad79x0 counts bits by time: (CS rise - first sampled bit) // (width of the last bit). 16 gives "Complete conversion", 10 to 15 "Incomplete", under 10 "Power Down Mode"; a result of 0xFFF gives "Power Up Mode" and "Invalid data" | TASK.md (no code 4095; the master's CS timing), judge `master_events`, `PROBLEM` | SKT40.2 | "nb_bits = (ss - self.ss) // self.samples_bit" | verified (pinned code) |
| KT40.18 | spi mode 0 (cpol 0, cpha 0) samples on the rising clock edge; CS changes reset the word | judge `STACK` | SKT40.3 | "if mode == 0 and clk == 0:   # Sample on rising clock edge" | verified (pinned code) |

Nothing used is unverified.

## Tier 2 order T39: `pjon` (PJON packets over pjon_link, PJDL mode 1)

All PJON documents were fetched with plain curl on 2026-12-17 from
raw.githubusercontent.com at gioblu/PJON commit
309a7fdbd2dd1b0ffac6b56cd7efb75eb7b5fad4 (the head of master that day), into
`fetch/` (each file has a `.url` beside it). The pinned decoders were read
from the local cache of the pinned sigrok commit 71f4514.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT39.1 | PJON protocol specification v3.2 (the version the pinned `pjon` decoder cites) | https://raw.githubusercontent.com/gioblu/PJON/309a7fdbd2dd1b0ffac6b56cd7efb75eb7b5fad4/specification/obsolete/PJON-protocol-specification-v3.2.md | e8fa8eca00e7ae0b | fetched 2026-12-17 |
| SKT39.2 | PJON protocol specification v4.0 (current) | https://raw.githubusercontent.com/gioblu/PJON/309a7fdbd2dd1b0ffac6b56cd7efb75eb7b5fad4/specification/PJON-protocol-specification-v4.0.md | fa5c427ce1c8121e | fetched 2026-12-17 |
| SKT39.3 | PJDL specification v4.1 (the version the pinned `pjdl` decoder cites) | https://raw.githubusercontent.com/gioblu/PJON/309a7fdbd2dd1b0ffac6b56cd7efb75eb7b5fad4/src/strategies/SoftwareBitBang/specification/obsolete/PJDL-specification-v4.1.md | 8b45d392151f1e4a | fetched 2026-12-17 |
| SKT39.4 | PJDL specification v5.0 (current) | https://raw.githubusercontent.com/gioblu/PJON/309a7fdbd2dd1b0ffac6b56cd7efb75eb7b5fad4/src/strategies/SoftwareBitBang/specification/PJDL-specification-v5.0.md | 0eaa9b302f7d57e8 | fetched 2026-12-17 |
| SKT39.5 | PJON acknowledge specification v2.0 | https://raw.githubusercontent.com/gioblu/PJON/309a7fdbd2dd1b0ffac6b56cd7efb75eb7b5fad4/specification/obsolete/PJON-protocol-acknowledge-specification-v2.0.md | a14497f8e0ebdb13 | fetched 2026-12-17 |
| SKT39.6 | sigrok decoder `pjdl` (the `pjon_link` producer), pd.py at the pinned commit | ~/.cache/keyer-sigrok/71f4514/pjdl/pd.py | ec680cb78e622138 | read 2026-12-17 (pinned copy) |
| SKT39.7 | sigrok decoder `pjon`, pd.py at the pinned commit | ~/.cache/keyer-sigrok/71f4514/pjon/pd.py | de3da572903f3c1d | read 2026-12-17 (pinned copy) |

The decoders name PJDL v4.1 and PJON v3.2 (pjdl pd.py line 21, pjon pd.py
line 21); both documents are now under `obsolete/` in the PJON repository,
and v5.0 / v4.0 replace them.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT39.1 | A PJDL byte is a sync pad (a high pad bit, then a low data bit) and 8 data bits, LSB first; high is 1. | TASK line format; judge `_byte_segs`, `read_byte` | SKT39.3, SKT39.4 | "The following 8 data bits contain information in LSB-first (least significant bit first) order." | verified |
| KT39.2 | Mode 1: data bit 44 us, pad bit 116 us (v4.1). Mode 1 is the decoder's default. | TASK rate; judge `DATA_US`, `PAD_US` | SKT39.3, SKT39.6 | "\| 1    \| 44                \| 116                  \| 2.636" | verified |
| KT39.3 | v5.0 mode 1: pad 110 us, data 44 us; exclusive tolerances pad -5/+17 us, data bit nonet -5/+17 us, keep-busy bit -5/+10 us. 116 us is inside the v5.0 pad window, so one pad length serves both versions. | TASK tolerances; judge `PAD_WIN`, `NONET_TOL`, `EDGE_WIN` | SKT39.4 | "\| 1    \| -11000us +0us  \| -5us +17us  \| -5us +17us     \| -5µs +10µs" | verified |
| KT39.4 | A receiver synchronises to the pad's falling edge; a frame starts with 3 consecutive sync pads, then the data bytes. A sync pad may follow a 0 of up to the nonet's positive tolerance. | TASK framing; judge `read_frame` | SKT39.4 | "2. Synchronize with its falling edge" | verified |
| KT39.5 | The bus has a suggested 8 kOhm to 5 MOhm pull-down: the idle line is low. | TASK pins; judge `PULLDOWN`, `Receiver` | SKT39.3, SKT39.4 | "It is suggested to add 8kΩ-5MΩ pull-down resistor" | verified |
| KT39.6 | Before a frame the medium must be low for one byte (512 us in mode 1) plus the latency and a random time. The sheet asks 1000 to 1500 us (its own choice inside that rule). | TASK idle; judge `IDLE_US` | SKT39.4 | "if low for a duration of one byte plus the latency and a small random time" | verified (the 1000 to 1500 us window is the sheet's choice) |
| KT39.7 | v5.0 adds a frame preamble; its tolerance -11000/+0 us allows none, and v4.1 (the decoder's version) has none. No preamble is sent. | TASK framing | SKT39.4, SKT39.3 | "\| 1    \| -11000us +0us" | verified (reading of the tolerance table) |
| KT39.8 | Synchronous response: the sender repeats a high 1/4 data bit (11 us in mode 1) and listens for up to twice the maximum expected latency; the receiver synchronises to the last high bit's falling edge and prepends an extra sync pad. | TASK ACK procedure; judge `exchange_segments`, `Receiver` | SKT39.3, SKT39.4 | "the sender cyclically transmits a high 1/4 data bit and consequently attempts to receive" | verified |
| KT39.9 | v5.0 mode 1 row: keep-busy bit 11 us, latency 13 us, timeout 20 us per byte. | TASK `KB_US`, `LISTEN_US` = 2 x 13 us | SKT39.4 | "\| 1    \| 1.97kB/s - 15808Bd \| 2000m \| 11000µs      \| 110µs   \| 44µs     \| 11µs          \| 13µs" | verified |
| KT39.10 | Response timeout = 20 us x frame length + the maximum expected latency. | TASK timeout; judge `Msg.timeout_us` | SKT39.4 | "multiplying 20µs by the length of the frame and then adding the maximum expected latency" | verified |
| KT39.11 | The acknowledgement is the byte 6; a receiver sends nothing if it detects an error. | TASK outbox; judge `ACK`, `Receiver.check` | SKT39.1, SKT39.5 | "does not respond nothing if an error is detected" | verified |
| KT39.12 | Header bits (bit 0 first): MODE (shared), TX INFO, ACK, ACK MODE, PORT, CRC (1 = CRC32), EXT. LENGTH, PACKET ID. | TASK host interface; judge `Msg` | SKT39.1 (v4.0 renames bit 3 MAC) | "`CRC` bit signals which CRC is used, CRC8 (value 0) or CRC32 (value 1)" | verified |
| KT39.13 | The pjdl decoder takes a short (keep-busy) bit as a high of 11 us within max(10 %, 1.5 us): 9.5 to 12.5 us; pads 104.4 to 127.6 us; data bits are sampled at fixed times from the pad's fall. A keep-busy bit only counts after a low (the decoder's WAIT is SHORT then SYNC_PAD). | TASK keep-busy window, the 26 us lead-in | SKT39.6 | "time_tol_perc = 10" / "time_tol_abs = 1.5" | verified (decoder) |
| KT39.14 | After a byte's bit 7 the pjdl decoder waits at most 9 x 1.5 = 13.5 us for a high bit 7 to fall; otherwise it counts the next pad from the byte's nominal end. | TASK edge window +13 us; judge `EDGE_WIN` | SKT39.6 | "self.hold_high_width = 9 * self.time_tol_abs * self.usec_width" | verified (decoder) |
| KT39.15 | CRC8: the spec names polynomial 0x97 ("CRC8 C2", implicit +1 notation). The bit procedure (init 0, for each byte xor it in, 8 times shift right and xor 0x97 when the bit shifted out was 1) is the pinned decoder's; the spec text does not fix bit order or initial value. | TASK CRC8; judge `crc8` | SKT39.1 (polynomial), SKT39.7 (procedure) | "`CRC8 C2`, discovered by Tsonka Baicheva, is used (in implicit +1 notation)" | polynomial verified; procedure from the decoder only, unverified against the spec |
| KT39.16 | CRC32: IEEE 802.3, bit-reversed 0xEDB88320; the decoder uses init 0xFFFFFFFF and a final xor 0xFFFFFFFF, and reads the 4 bytes most significant first. | TASK CRC32; judge `crc32` | SKT39.1 (polynomial), SKT39.7 (init, xor, byte order) | "`CRC32 IEEE 802.3` bit-reversed polynomial implicit +1 notation, or `0xedb88320`" | polynomial verified; init and xor from the decoder |
| KT39.17 | CRC8 ends packets of up to 15 bytes (overhead included); longer packets use CRC32, which shorter ones may also use. | TASK host interface (the judge never asks CRC8 above 15 bytes) | SKT39.1 | "CRC8 is appended at the end of packets of up to 15 bytes length" | verified |
| KT39.18 | v3.2 packet order: id, header, length, CRC8, [receiver bus id], [sender bus id, sender id], [port], data, end CRC. v4.0 inserts a hop count after the bus ids in shared mode; the pinned decoder follows v3.2, so the judge's one shared-mode packet has no hop byte. | judge `Msg`, `messages` | SKT39.1, SKT39.2, SKT39.7 | "\|ID\| HEADER \|LENGTH\|CRC8\|BUS ID\|BUS ID\|ID\|DATA\|CRC8\|" | verified (the conflict is noted in report.md) |
| KT39.19 | The meta CRC8 covers the device id, the header and the length. | TASK CRC8 | SKT39.1 | "appended to the initial meta-data (device id, header and length)" | verified |
| KT39.20 | Multi-byte fields go in network byte order (most significant byte first). | TASK port, CRC32 order | SKT39.1 | "the packet is entirely transmitted in network byte order" | verified |
| KT39.21 | The length field counts every byte of the packet, overhead included (example: id, header, length, CRC8, sender id, data, CRC8 has length 7). | TASK length | SKT39.1 | "\|12\|00000010\|  7   \|    \|11\| 64 \|    \|" | verified |
| KT39.22 | The end CRC covers every byte before it, the meta CRC included. | TASK end CRC | SKT39.7 | "data = self.frame_bytes[:-crc_bytes]" | decoder only; the spec does not say |
| KT39.23 | Device id 0 is broadcast and is never acknowledged; the decoder also warns on an ACK request without the TX INFO bit. | TASK (the judge's ACK packets carry a sender id) | SKT39.1, SKT39.7 | "Acknowledgement is not supported therefore any broadcasted packet that requests" | verified |
| KT39.24 | The pjdl decoder refuses a capture below 1 MS/s (the bench analyser records at 1 MS/s). | report.md bench note | SKT39.6 | "Need a samplerate of at least 1MSa/s" | verified (decoder) |

## Tier 2 order T41: `mcp230xx` (Microchip MCP23017 over i2c)

All sources fetched 2026-12-17 with plain curl (no header changes), into
`fetch/`. Quotes are from `pdftotext -layout` of those copies (`fetch/txt/`).

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SKT41.1 | Microchip MCP23017/MCP23S17 data sheet, DS20001952C (2005-2016) | <https://ww1.microchip.com/downloads/en/devicedoc/20001952c.pdf> | `14159c6f…` | fetched 2026-12-17 |
| SKT41.2 | Microchip MCP23008/MCP23S08 data sheet, DS21919E (2007) | <https://ww1.microchip.com/downloads/en/DeviceDoc/21919e.pdf> | `573ae399…` | fetched 2026-12-17 |
| SKT41.3 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021 (the repo's FACTS S8, same sha256) | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f…` | fetched 2026-12-17 |

Full hashes: SKT41.1 `14159c6f5655e943e93ed1e34947e46844f114ec893f305a889898828e4055cb`,
SKT41.2 `573ae3991f57d1291ecddab81fcb249ba8f42e538d5a693d9958417525fea5ad`,
SKT41.3 `dc91f00f65584e06ef36e26c93bf9d91a95fb3c8a1830a9223e53caf678b36af`.

### Facts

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

### The pinned decoder (repository code, not an external fact)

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

## Tier 2 order T43: `nrf905` (Nordic Semiconductor nRF905 over spi)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT43.1 | Nordic Semiconductor, nRF905 Product Specification, revision 1.5 (April 2008), 41 pages | https://infocenter.nordicsemi.com/pdf/nRF905_PS_v1.5.pdf answers a plain curl with 403; fetched the Internet Archive's unmodified copy http://web.archive.org/web/20230601121120id_/https://infocenter.nordicsemi.com/pdf/nRF905_PS_v1.5.pdf | 462aefe5f8b23ee0 | fetched 2026-12-17 (fetch/nRF905_PS_v1.5.pdf; text in fetch/ps.txt by pdftotext -layout) |
| SKT43.2 | sigrok decoder `nrf905` at the pinned commit 71f4514, pd.py | ~/.cache/keyer-sigrok/71f4514/nrf905/pd.py (pinned copy) | dfc06bb39c03bef0 | read 2026-12-17 |
| SKT43.3 | sigrok decoder `spi` at the pinned commit 71f4514, pd.py | ~/.cache/keyer-sigrok/71f4514/spi/pd.py (pinned copy) | ef9cac5098404dc1 | read 2026-12-17 |

The nrf905 decoder cites no document of its own. `docs.nordicsemi.com`
answered the PDF's bundle URL with an HTML page, not the PDF; not used.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT43.1 | Instruction bytes: W_CONFIG `0000AAAA` (AAAA = first configuration byte), R_CONFIG `0001AAAA`, W_TX_PAYLOAD 0x20, R_TX_PAYLOAD 0x21, W_TX_ADDRESS 0x22, R_TX_ADDRESS 0x23, R_RX_PAYLOAD 0x24, CHANNEL_CONFIG `1000pphc` | TASK (sequence); judge WC/WTP/RRP, expected_anns | SKT43.1 table 13 | "W_TX_PAYLOAD 0010 0000 Write TX-payload: 1 – 32 bytes." | verified |
| KT43.2 | One instruction per CSN-low period: each starts with a CSN fall | TASK; judge transactions, model | SKT43.1 9.2 | "Every new instruction must be started by a high to low transition on CSN." | verified |
| KT43.3 | The status register S[7:0] is shifted out on MISO in the first byte after every CSN fall, during the instruction byte; read data follows from the second byte (figure 6); a write shows only the status (figure 7) | TASK; judge model (Nrf905), model_edges | SKT43.1 table 13, figures 6, 7 | "The content of the status register (S[7:0]) is always read to MISO" | verified |
| KT43.4 | Status register: AM is bit 7, DR is bit 5, the other bits are not used | TASK; judge STATUSES, stat_text | SKT43.1 table 20 | "AM, bit [6] not used, DR, bit [0:4] not used" | verified |
| KT43.5 | Bytes go most significant bit first, lowest byte number first; payload reads and writes start at byte 0 | TASK; judge model, model_edges | SKT43.1 9.2, table 13 | "you read or write the MSB of the byte with the smallest byte number first." | verified |
| KT43.6 | SPI mode 0 (SCK idle low, data sampled on the rising edge); CSN active low | TASK; judge decode options, model | SKT43.1 9.3, pin table | "The interface supports SPI mode 0." / "CSN SPI - enable SPI enable, active low" | verified |
| KT43.7 | SPI timing: SCK DC to 10 MHz, SCK high and low at least 40 ns, MOSI setup (Tdc) and hold (Tdh) 5 ns, CSN-to-SCK (Tcc) and SCK-to-CSN (Tcch) 5 ns, CSN inactive (Tcwh) at least 500 ns, MISO valid at most 45 ns after CSN falls (Tcsd) or SCK falls (Tcd) | TASK rate and limits (the judge's limits are stricter, for the bench); judge MIN_NS, SETUP_NS, T_OUT_NS | SKT43.1 table 14 | "CSN Inactive time Tcwh 500 ns" | verified |
| KT43.8 | Configuration byte 3 holds RX_PW[5:0], byte 4 TX_PW[5:0] (bits 7:6 unused); a width is 1 to 32 bytes | TASK (W_CONFIG 0x03, n, n); judge expected_anns | SKT43.1 tables 15, 16 | "bit[7:6] not used, RX_PW[5:0]" | verified |
| KT43.9 | TX and RX payloads are 1 to 32 bytes | TASK (n = 1..32) | SKT43.1 table 13 | "Read RX-payload: 1 – 32 bytes. A read operation always starts at byte 0." | verified |
| KT43.10 | Once the RX payload has been read, the chip sets DR and AM low | judge model (status 0 after R_RX_PAYLOAD) | SKT43.1 8.5 step 8 | "When all payload data is retrieved, nRF905 sets Data Ready (DR) and Address Match (AM) low" | verified |
| KT43.11 | The configuration register is read or written only in a power-saving mode (TRX_CE low); the radio control lines are not modelled | report (doubts) | SKT43.1 9.3 | "The device must be in one of the power saving modes" | verified |
| KT43.12 | The decoder needs CLK, MOSI, MISO and CS#; it handles a command when CS# rises: the command name from the first MOSI byte, `STAT = AM = a \| DR = d` from the first MISO byte, then per command: W_CONFIG one `CFG_REG[0xA] -> field = value` per data byte, W_TX_PAYLOAD `Write TX payload.: ` and the MOSI data bytes, R_RX_PAYLOAD `Read RX payload: ` and the MISO data bytes | TASK (what is judged); judge expected_anns | SKT43.2 process_cmd, handle_WC, dump_cmd_bytes | `cmd_name, cmd_hnd = 'CMD: R_RX_PAYLOAD (RRP)', self.handle_RRP` | verified (decoder source) |
| KT43.13 | A W_TX_PAYLOAD or R_RX_PAYLOAD with no data byte after the instruction makes the decoder raise IndexError (it reads byte 1) | TASK (n >= 1) | SKT43.2 dump_cmd_bytes; reproduced on a test waveform 2026-12-17 | `ss, es = cmd_bytes[1][1], 0` | verified (decoder source, run) |
| KT43.14 | The spi decoder counts bits on clock edges only while CS# is asserted; a CS# rise in the middle of a word drops that word silently; options cpol, cpha, bitorder, wordsize, cs_polarity | TASK (whole bytes; judge counts SCK pulses itself); judge SPI options | SKT43.3 find_clk_edge, reset_decoder_state | `if self.have_cs and not self.cs_asserted(cs):` | verified (decoder source) |
| KT43.15 | At the start of a recording the spi decoder reports the initial CS# level; CS# low from reset and then raised with no clock edge gives no nrf905 annotation | TASK (reset) | SKT43.2 set_cs_status, decode; SKT43.3 decode; run on the judge's waveform 2026-12-17 | `if len(self.mosi_bytes):` | verified (decoder source, run) |

## Tier 2 order T42: `edid` (a display's DDC EEPROM over i2c)


Every source was fetched with plain curl on 2026-12-17 into `fetch/` (no
changed user agent or headers, no form, no login). sha256 is of the file as
saved.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT42.1 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021 (the repository's FACTS S8, same hash) | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f65584e06` | fetched 2026-12-17 |
| SKT42.2 | Microchip 24LC21A, 1K 2.5V Dual Mode I2C Serial EEPROM (a DDC1/DDC2 monitor-ID EEPROM), DS21160G, 2008 | <https://ww1.microchip.com/downloads/en/DeviceDoc/21160G.pdf> | `4a5566bba6deb204` | fetched 2026-12-17 |
| SKT42.3 | VESA, Enhanced Extended Display Identification Data, Implementation Guide, Version 1.0, June 4, 2001 (a VESA document on EDID structure 1.3; not the E-EDID standard itself). The Internet Archive's unmodified copy (`id_`) of the VESA URL `http://www.vesa.org:80/public/EEDIDguideV1.pdf`, capture 2004-07-23 | <http://web.archive.org/web/20040723044454id_/http://www.vesa.org:80/public/EEDIDguideV1.pdf> | `e5d8230815e31e31` | fetched 2026-12-17 |
| SKT42.4 | Wikipedia, "Extended Display Identification Data" (cited by the decoder's `__init__.py`; secondary, used only where marked unverified) | <https://en.wikipedia.org/wiki/Extended_display_identification_data> | `4050c552b94ed18d` | fetched 2026-12-17 |
| SKT42.5 | Microsoft, Plug and Play ID request page (the decoder's second reference, `msdn.microsoft.com/en-us/windows/hardware/gg463195`, now redirected to learn.microsoft.com); context for the PNP ID list only, no fact taken from it | <http://msdn.microsoft.com/en-us/windows/hardware/gg463195> | `3a908fd83841cb6d` | fetched 2026-12-17 |
| SKT42.6 | The pinned decoders `i2c` and `edid` (with `pnpids.txt`) at sigrok commit 71f4514, `~/.cache/keyer-sigrok/71f4514/` | local | - | read 2026-12-17 |

Not fetched:
- The VESA E-EDID standard (Release A) and the VESA E-DDC standard 1.2.
  vesa.org lists both as free, but the download goes through a form
  (`fs16.formsite.com/VESA/...`) that leads to a site needing a login. The
  Internet Archive's index of vesa.org had no public copy of either (the
  EDID query listed only the Implementation Guide, SKT42.3, and files behind
  401; the DDC query returned 503 and 504 three times). Facts that would
  come only from them are marked unverified below; the DDC slave behaviour
  is taken from a DDC EEPROM datasheet instead (SKT42.2).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT42.1 | Standard-mode I2C limits: fSCL 0 to 100 kHz; tLOW >= 4.7 us; tHIGH >= 4.0 us; tHD;STA >= 4.0 us; tSU;STA >= 4.7 us; tSU;STO >= 4.0 us; tBUF >= 4.7 us; tSU;DAT >= 250 ns | TASK.md "Bus"; judge `T_LOW` to `T_SU_STO`, `schedule()` (the master: 5 us low, 5 us high, 5 us for every START/STOP time, 100 kHz) | SKT42.1 Table 10 | "tLOW LOW period of the SCL clock 4.7"; "fSCL SCL clock frequency 0 100" | verified |
| KT42.2 | I2C bus rules: START is SDA falling while SCL is high, STOP is SDA rising while SCL is high; SDA changes only while SCL is low; bytes are 8 bits, most significant bit first, each followed by an acknowledge clock in which the receiver pulls SDA low (ACK) or leaves it high (NACK); a controller-receiver NACKs the last byte | TASK.md "Bus", "Each read"; judge `read_cells()`, `expected_i2c()` | SKT42.1 3.1.3, 3.1.4, 3.1.5, 3.1.6 | "A HIGH to LOW transition on the SDA line while SCL is HIGH defines"; "A controller-receiver must signal the end of the transfer to the target transmitter." | verified |
| KT42.3 | The DDC monitor-ID EEPROM answers device code 1010000 (7-bit address 0x50): read is control byte 1010 0001, write 1010 0000. A random read writes the word address, then a (repeated) START and the read control byte; a sequential read continues while the master ACKs each byte and ends with a NACK and STOP | TASK.md "Role", "Each read"; judge `ADDR`, `read_cells()` | SKT42.2 3.1.6, 7.2, 7.3 | "device code (1010000) for the 24LC21A"; "the master issues an acknowledge as opposed to a Stop condition" | verified |
| KT42.4 | A transmitting slave changes SDA at least 300 ns after SCL falls (an internal minimum delay bridging the undefined region of the SCL fall) | TASK.md "Timing" (300 ns); judge `HOLD_MIN`, `timing_faults()` | SKT42.2 Table 1-2 Note 2 | "must provide an internal minimum delay time to bridge the undefined region (minimum 300 ns)" | verified (a datasheet figure for the DDC EEPROM, not an I2C-bus figure: UM10204 Rev. 7 gives tHD;DAT >= 0) |
| KT42.5 | A Standard-mode transmitter has its data (and its acknowledge) valid at most 3.45 us after SCL falls (tVD;DAT, tVD;ACK); the 24LC21A's own output valid time TAA is at most 3500 ns | TASK.md "Timing" (3.45 us); judge `VALID_MAX`, `timing_faults()` | SKT42.1 Table 10; SKT42.2 Table 1-2 | "tVD;DAT data valid time - 3.45"; "Output valid from clock TAA — 3500" | verified |
| KT42.6 | The DDC EEPROM's SDA is an open-drain terminal pulled up by a resistor; SDA may change only while SCL is low | TASK.md "Pins" (open drain, never drive high); judge `Master` (`sda_high`) | SKT42.2 8.1 | "This pin is an open drain terminal, therefore the SDA bus requires a pull-up" | verified |
| KT42.7 | The 24LC21A runs Standard-mode 100 kHz at 2.5 V and 400 kHz at 5 V; the judge uses 100 kHz, the rate every Standard-mode device takes | TASK.md "Bus" | SKT42.2 Features | "100 kHz (2.5V) and 400 kHz (5V) Compatibility" | verified (that DDC2B itself runs at 100 kHz would come from E-DDC: not fetched) |
| KT42.8 | EDID header: 00h FFh FFh FFh FFh FFh FFh 00h at offsets 00h to 07h | TASK.md "Block" bytes 0 to 7; judge `HEADER` | SKT42.3 3.1.1 | "Header data must match the pattern defined in the E-EDID standard (00h, FFh," | verified |
| KT42.9 | EDID 1.3 layout: 08h-09h manufacturer ID, 0Ah-0Bh product code (least significant byte first), 0Ch-0Fh 32-bit serial number, 10h week, 11h year; 12h-13h version and revision; 14h-18h basic display parameters; 19h-22h colour characteristics; 23h-25h established timings; 26h-35h standard timings; 36h-7Dh four 18-byte descriptors; 7Eh extension flag; 7Fh checksum | TASK.md "Message", "Block"; judge `edid_block()` | SKT42.3 2.3 Table 2.1, 2.4 Table 2.2 | "08h 10 Bytes Vendor / Product Identification"; "least significant byte (LSB) stored in first location" | verified |
| KT42.10 | Week of manufacture 1 to 54; year of manufacture (stored as year - 1990) greater than 3 and at most the current year minus 1990 (36 in 2026) | judge `messages()` (week 1 to 53, year 10 to 36) | SKT42.3 3.2.4, 3.2.5 | "must be in the range of 1 to 54"; "greater than 3 and less than or equal to the current year minus 1990" | verified |
| KT42.11 | Version 1 revision 3; a digital display sets bit 7 of 14h and clears bits 6 to 1; image size non-zero (except projectors); in 1.3 bit 1 of 18h (preferred timing) must be 1 and the first descriptor is then a detailed timing | TASK.md "Block" bytes 18 to 24 and 54 to 71 | SKT42.3 3.3.1, 3.3.2, 3.4.1, 3.4.2, 3.4.4, 3.7.4 | "If data structure version 1 revision 3 is used then bit 1 ... must be set" | verified |
| KT42.12 | Bit 2 of 18h (sRGB) requires the chromaticity bytes 19h-22h to be EE 91 A3 54 4C 99 26 0F 50 54 | TASK.md "Block" bytes 24 to 34 | SKT42.3 3.4.7 | "Value EEh 91h A3h 54h 4Ch 99h 26h 0Fh 50h 54h" | verified |
| KT42.13 | Unused standard timing pairs (26h-35h) are 01h 01h | TASK.md "Block" bytes 38 to 53 | SKT42.3 3.6.2 | "unused 2-byte pairs must contain the data 01h in each byte" | verified |
| KT42.14 | EDID 1.3 needs a monitor range limits descriptor (tag FDh) and a monitor name descriptor (tag FCh); a non-timing descriptor starts 00h 00h 00h tag 00h; detailed timings come before other descriptors; unused descriptors must not be filler | TASK.md "Block" bytes 72 to 125 | SKT42.3 3.7.1, 3.7.3, 3.7.5, 3.7.6 | "One of the four descriptors must be a monitor name ASCII string descriptor (type FCh)." | verified |
| KT42.15 | ASCII string descriptors (FFh, FEh, FCh) hold at most 13 characters; a shorter string is followed by 0Ah and then 20h to the end of the descriptor | TASK.md "Message" (the name), "Block" bytes 95 to 107 and 113 to 125; judge `edid_block()` | SKT42.3 3.7.7 | "must use the line feed character (0Ah) following the final string character and the space character (20h)" | verified |
| KT42.16 | Extension flag 7Eh = number of extension blocks (0 here); checksum 7Fh makes the one-byte sum of all 128 bytes 00h | TASK.md "Block" bytes 126, 127; judge `edid_block()` | SKT42.3 3.8.1, 3.8.2 | "a one-byte checksum of the entire 128-byte EDID equals 00h" | verified |
| KT42.17 | The manufacturer ID is three letters of 5 bits each ('A' = 1), first letter in bits 14-10, big-endian at 08h-09h | judge `make_message()` only (the firmware relays the two bytes and needs no encoding) | SKT42.4 (secondary); the decoder's `decode_vid` reads it the same way | "a big-endian 16-bit value made up of three 5-bit letters: 00001=A" | unverified (no primary source fetched: the E-EDID standard) |
| KT42.18 | The meaning of the fixed detailed timing and range-limits bytes (65.00 MHz, 1024 x 768, 56-75 Hz, 30-61 kHz, 80 MHz) | TASK.md "Block" comments only; the judge checks the bytes and the decoder's own rendering of them | SKT42.4 (secondary); the decoder's `decode_detailed_timing`, `decode_descriptor` | none | unverified (E-EDID standard not fetched); TASK.md gives the bytes literally, so the firmware needs none of it |

## Tier 2 order T44: `ssi32` (Bosch SSI32 messages over spi)


No public specification of Bosch SSI32 could be found (searches on
2026-12-17 for the protocol name with Bosch, Car Multimedia and the
decoder's author returned nothing; the sigrok wiki has no page for the
decoder, SKT44.4). The only primary source is the decoder itself and the
commit that added it, written by its author at Robert Bosch Car Multimedia.
Every protocol fact below is therefore "what the pinned decoder does":
status `decoder` means checked against the pinned source, which is what is
judged; whether real SSI32 devices agree is `unverified`.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT44.1 | sigrok `ssi32` decoder, pd.py, at the pinned commit (identical to ~/.cache/keyer-sigrok/71f4514/ssi32/pd.py) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/ssi32/pd.py | aae927c795dc | fetched 2026-12-17 (fetch/pinned_ssi32_pd.py) |
| SKT44.2 | sigrok `ssi32` decoder, `__init__.py`, pinned commit | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/ssi32/__init__.py | fa88c80f62d5 | fetched 2026-12-17 (fetch/pinned_ssi32___init__.py) |
| SKT44.3 | sigrok `spi` decoder, pd.py, pinned commit (the layer below) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/spi/pd.py | ef9cac509840 | fetched 2026-12-17 (fetch/pinned_spi_pd.py) |
| SKT44.4 | sigrok wiki, "Protocol decoders" list (SSI32 listed, no page of its own: https://sigrok.org/wiki/Protocol_decoder:Ssi32 answered 404) | https://sigrok.org/wiki/Protocol_decoders | 86f8177f9933 | fetched 2026-12-17 (fetch/Protocol_decoders.html) |
| SKT44.5 | commit 268d62bf30 "Add Bosch SSI32 protocol decoder" (GitHub API JSON: message and first version of the files) | https://api.github.com/repos/sigrokproject/libsigrokdecode/commits/268d62bf30 | 1879f648c5f9 | fetched 2026-12-17 (fetch/ssi32_add_commit.json) |
| SKT44.6 | sigrok `spi` decoder, `__init__.py`, pinned commit | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/spi/__init__.py | 91b207f82c59 | fetched 2026-12-17 (fetch/pinned_spi___init__.py) |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT44.1 | SSI32 is a Bosch protocol carried on SPI; the decoder stacks on `spi` | TASK roles, report | SKT44.2, SKT44.5 | "decodes the Bosch SSI32 protocol" / "Add Bosch SSI32 protocol decoder." | decoder |
| KT44.2 | A message whose first MOSI byte has bit 7 = 0 is a CTRL message of `msgsize` bytes, default 64 | TASK messages, judge MSGSIZE | SKT44.1 | "{'id': 'msgsize', 'desc': 'Message size', 'default': 64}" | decoder; 64 as the protocol's size unverified |
| KT44.3 | A message whose first MOSI byte has bit 7 = 1 is an ACK message of 4 bytes; only byte 0 carries data, bytes 1 to 3 reserved | TASK messages, judge ACKSIZE | SKT44.1 | "Only first byte should have ACK data, other 3 bytes are reserved." | decoder; value of reserved bytes unverified (judge: 0) |
| KT44.4 | CTRL message layout in each direction: CTRL, LUN, SIZE, CRC, then SIZE data bytes; TX row shows MOSI, RX row shows MISO, each with its own SIZE | TASK messages, judge tx_text/rx_text | SKT44.1 | "'> CTRL:0x%02x, LUN:0x%02x, SIZE:0x%02x, CRC:0x%02x%s'" | decoder |
| KT44.5 | SIZE at most 60: the decoder takes the annotation end from `es_array[SIZE + 3]` of a 64-entry list; above 60 it raises | TASK limits, judge MAX_SIZE | SKT44.1 | "self.es_cmd = self.es_array[self.tx_size + 3]" | decoder (derived) |
| KT44.6 | A CS# change discards a partly assembled message; one message per CS# window | TASK framing | SKT44.1 | "if ptype == 'CS-CHANGE': self.reset_data()" | decoder |
| KT44.7 | The decoder needs both MISO and MOSI (it reads SIZE from both directions; a missing channel gives None and an exception) | role (judge plays the slave) | SKT44.1, SKT44.3 | "self.rx_size = self.miso_bytes[2]" | decoder |
| KT44.8 | SPI framing judged: mode 0 (CPOL 0, CPHA 0: sample on the rising edge, clock idle low), MSB first, 8-bit words, CS# active low; these are the `spi` decoder's defaults | TASK lower layer | SKT44.3 | "{'id': 'cpol', 'desc': 'Clock polarity', 'default': 0," | decoder; SSI32's real SPI mode unverified |
| KT44.9 | The CRC byte's algorithm is not defined anywhere fetched; the decoder shows the byte and checks nothing | TASK host interface (host supplies CRC), report | SKT44.1, SKT44.4 | (no text: absence) | unverified |
| KT44.10 | No SCK rate is defined for SSI32; 100 kHz is chosen for the bench's 1 MS/s recording | TASK rate | none | (none) | unverified (a choice) |
| KT44.11 | The `spi` layer warns "CS# was deasserted during this data word!" when CS# is high at a word's first bit | TASK, judge problems | SKT44.3 | "CS# was deasserted during this data word!" | decoder |
| KT44.12 | With CS# used, the `spi` layer ignores SCK edges while CS# is deasserted and resets its bit counter on every CS# change | TASK framing | SKT44.6, SKT44.3 | "If CS# is supplied, data is only decoded when CS# is asserted" | decoder |

## Tier 2 order T45: `arm_itm` (ARM ITM software trace packets over uart)


Fetched with plain curl on 2026-12-17 into `fetch/` (the `.txt` files there
are `pdftotext -layout` extracts of the PDFs, made the same day).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT45.1 | ARM DDI 0403E.b, ARMv7-M Architecture Reference Manual (ID120114), ARM's own static site, Internet Archive's unmodified copy of 2019-10-24 (`fetch/ddi0403e_b_armv7m_arm.pdf`) | http://web.archive.org/web/20191024162659id_/https://static.docs.arm.com/ddi0403/e/DDI0403E_B_armv7m_arm.pdf | 2d4af213859ed465 | fetched 2026-12-17 |
| SKT45.2 | ARM DDI 0403C_errata_v3, ARMv7-M Architecture Reference Manual, the edition the decoder names ("ARMv7-M_ARM.pdf"), a copy on a University of Michigan course page (`fetch/armv7m_arm_umich.pdf`) | https://web.eecs.umich.edu/~prabal/teaching/eecs373-f10/readings/ARMv7-M_ARM.pdf | d236cb7a01932a33 | fetched 2026-12-17 |
| SKT45.3 | ARM DDI 0314H, CoreSight Components Technical Reference Manual, chapter 11 Serial Wire Output, ARM infocenter, Internet Archive's unmodified copy of 2017-02-02 (`fetch/ddi0314h_coresight_components_trm.pdf`) | http://web.archive.org/web/20170202232354id_/http://infocenter.arm.com/help/topic/com.arm.doc.ddi0314h/DDI0314H_coresight_components_trm.pdf | 8a6b92ee8ba0ffb6 | fetched 2026-12-17 |
| SKT45.4 | sigrok wiki, "Protocol decoder:arm_itm" (`fetch/sigrok_wiki_arm_itm.html`) | https://sigrok.org/wiki/Protocol_decoder:Arm_itm | e4aba3f47807af4a | fetched 2026-12-17 |
| SKT45.5 | The decoder `arm_itm/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/arm_itm/pd.py | e921d636bfe8478a | pinned copy, read 2026-12-17 |
| SKT45.6 | The decoder `uart/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/uart/pd.py | 67655f53162c531b | pinned copy, read 2026-12-17 |

The page developer.arm.com/documentation/ddi0403 serves only a script
shell to curl; it was not used. infocenter.arm.com no longer answers; its
archived copy was used instead (SKT45.3).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT45.1 | An Instrumentation (software source) packet has the header 0bAAAAA0SS; A[4:0] is the stimulus port number, 0 to 31. | TASK.md wire format; judge `wire()` | SKT45.1 D4.2.8, Fig. D4-11; SKT45.2 Table E-6 | "A[4:0] The port number, 0-31" | verified |
| KT45.2 | SS = 0b01: 1-byte payload (2-byte packet); 0b10: 2 bytes (3); 0b11: 4 bytes (5); 0b00 invalid. | TASK.md; judge `SS` | SKT45.1 Table D4-4; SKT45.2 Table E-6 | "0b11 Payload[31:0] 5 bytes" | verified |
| KT45.3 | The header byte goes first, then the payload, byte 0 = Payload[7:0] first (least significant byte first). | TASK.md; judge `wire()`, `expected()` | SKT45.1 D4.1.3, Fig. D4-11/D4-12 | "The header byte first, followed by any payload bytes." | verified |
| KT45.4 | Each byte is sent least significant bit first. | TASK.md; judge `model_edges()`, uart option lsb-first | SKT45.1 D4.1.3 | "Each byte of the packet least significant bit (LSB) first." | verified |
| KT45.5 | The low-speed asynchronous SWO uses NRZ encoding and works as a UART. | TASK.md role | SKT45.1 C1.10 | "A low-speed asynchronous port using NRZ encoding. This operates as a traditional UART." | verified |
| KT45.6 | UART/NRZ SWO: ten-bit frames, logic 0 start bit, 8 data bits, logic 1 stop bit; logic 1 is HIGH; the idle state is HIGH. | TASK.md; judge `model_edges()`, `timing_problems()` | SKT45.3 11.11.2, Table 11-12, Fig. 11-11 | "Data is sent out in packets of ten bits, with start and stop bits" | verified |
| KT45.7 | A capture device runs at the SWO rate and synchronises on each start bit (idle between frames is allowed). | TASK.md idle rules | SKT45.3 11.11.2 | "synchronize by waiting for a start bit" | verified |
| KT45.8 | The SWO bit rate is the asynchronous reference clock divided by (prescaler + 1): no fixed standard rate. 115200 baud is this sheet's choice. | TASK.md rate | SKT45.1 C1.10.4 TPIU_ACPR | "SWO output clock = Asynchronous_Reference_Clock/(SWOSCALAR +1)" | verified (the choice of 115200 is ours) |
| KT45.9 | Sync packets are only needed on a synchronous port and should be disabled on asynchronous ports; the firmware sends none. | TASK.md "only these frames" | SKT45.2 E.1.1 and C1.7 | "Synchronization packets should be disabled on asynchronous TPIU ports." | verified |
| KT45.10 | arm_itm joins 1-byte software packets whose byte is in Python's string.printable into one string per port, and puts the string out only when a later software packet that is not such a character completes more than 16 byte times (the last uart byte's data-bit span, 8 bit times) after the string's last byte. A string not followed so is never shown. | TASK.md 128-bit idle before the value; judge `GAP_BITS`, self-check with gap 100 | SKT45.5 `handle_software`, `push_delayed_sw` | "Text has ended if at least 16 byte durations after previous received byte." | verified (decoder) |
| KT45.11 | arm_itm drops a packet in progress when two consecutive bytes are more than 16 byte times apart. | TASK.md 10-bit idle limit inside a message (stricter than the decoder) | SKT45.5 `decode` | "Reset packet if there is a long pause between bytes." | verified (decoder) |
| KT45.12 | arm_itm shows a string as `P: "text"` and a 1, 2 or 4-byte value as `P: 0x` plus the payload in lower-case hex, most significant byte first; a 1-byte printable payload is text, not a value. | TASK.md; judge `expected()`, `NONPRINT` | SKT45.5 `handle_software` | "return [2, ['%d: 0x%02x%02x' % (pid, buf[2], buf[1])]]" | verified (decoder) |
| KT45.13 | arm_itm's options are an objdump path, objdump options and an ELF path; with the ELF path empty (the default) it loads nothing and runs no external program. | report.md; judge uses default options | SKT45.5 `load_objdump` | "if not (self.options['objdump'] and self.options['elffile']): return" | verified (decoder) |
| KT45.14 | arm_itm takes only the uart layer's DATA items (start, stop, parity are ignored); uart reports a stop bit that is not 1 as a frame error and a low line of a frame's length as a break. | judge `decoded()` problems | SKT45.5 `decode`; SKT45.6 `get_stop_bits`, `inspect_edge` | "For now, ignore all UART packets except the actual data packets." | verified (decoder) |
| KT45.15 | The usual convention: 8-bit stimulus writes for text, 16- or 32-bit writes for binary data. | TASK.md message shape (text, then a value) | SKT45.4 | "The usual convention is to use 8-bit writes for text data" | verified |
| KT45.16 | Edge tolerance of 0.04 bit time and the idle limits of 10 bit times (lead, inside a message) are this sheet's choices, not from a source. | TASK.md timing | none | none | unverified (choice) |

## Tier 2 order T47: `rgb_led_spi` (RGB LED string colours over spi, WS2801)

Copies are in `fetch/`. All fetched 2026-12-17 with plain curl.

### Sources

| Id | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SKT47.1 | Worldsemi, "Preliminary WS2801, 3-Channel Constant Current LED Driver With Programmable PWM Outputs", WS-Preliminary-V0.3, Nov. 2008 (Adafruit's copy; the sigrok wiki links it, and its `http://www.adafruit.com/datasheets/WS2801.pdf` link redirects to the same bytes) | https://cdn-shop.adafruit.com/datasheets/WS2801.pdf | 581c6631b3a9fbce | fetched 2026-12-17 |
| SKT47.2 | sigrok wiki, "Protocol decoder:rgb_led_spi" (oldid 10723) | https://sigrok.org/wiki/Protocol_decoder:Rgb_led_spi | ecdf5ca75864564c | fetched 2026-12-17 |
| SKT47.3 | libsigrokdecode `decoders/rgb_led_spi/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/rgb_led_spi/pd.py (pinned copy) | see the pinned tree | read 2026-12-17 |
| SKT47.4 | libsigrokdecode `decoders/spi/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/spi/pd.py (pinned copy) | see the pinned tree | read 2026-12-17 |

Not fetched: Worldsemi's own copy. The wiki's links (`world-semi.com/en/Driver/Lighting/WS2801/`
and a RAR) are dead; the page URL returned 404 to a plain curl on 2026-12-17.
The Adafruit PDF is Worldsemi's document (logo, footer `http://www.world-semi.com`).

### Facts

| Id | Fact | Used at | Source | Quote (at most 15 words) | Status |
|---|---|---|---|---|---|
| KT47.1 | The WS2801 reads SDI into its shift register on the rising edge of CKI. | TASK.md (clock mode); judge `STACK` cpol=0 cpha=0 | SKT47.1 p.1 | "read into the shift registers at the rise edge of the external clock" | verified |
| KT47.2 | CKI held low for more than 500 us resets the chip's status register and latches the shifted data. | TASK.md rules 1, 3, outbox; judge `LATCH_NS` | SKT47.1 p.11 | "CLK pin keeps low more than 500uS will make the WS2801 internal status register reset" | verified |
| KT47.3 | After 24 rising edges a chip relays CKI and SDI to the next chip: each LED takes 24 bits, first LED first. | TASK.md rule 4; judge 24 rises per LED | SKT47.1 p.11 | "receives total 24 clock rising edges, the WS2801 enters relay mode" | verified |
| KT47.4 | The 24 bits are three 8-bit words: red, green, blue, MSB first (R7 first, B0 last; Fig 10 order R7..R0 G7..G0 B7..B0). | TASK.md host interface, decoding | SKT47.1 p.11 and Fig 10 p.12 | "then is the MSB of the ROUT channel" | verified (see doubt D1 in report.md) |
| KT47.5 | Maximum CKI frequency 25 MHz. | TASK.md facts (the chosen 100 kHz is far below) | SKT47.1 p.1 and p.2 | "Maximum input clock frequency 25MHz" | verified |
| KT47.6 | Fig 10: CKI idles low; SDI changes at CKI's falling edges; the line is low for more than 500 us ("prepare for data transport") before the first chip's data. | TASK.md rules 1, 5 | SKT47.1 Fig 10 p.12 | "Prepare for data transport > 500us" | verified (figure) |
| KT47.7 | The datasheet gives no setup time, hold time or minimum CKI high/low time. | TASK.md rules 2, 5 (the 5 us phase and 1 us setup are this sheet's own choices) | SKT47.1 (absent) | (none: the switching tables list only propagation and output times) | unverified: no source gives a figure |
| KT47.8 | rgb_led_spi takes spi's MOSI DATA words, three at a time, and shows `#rrggbb` (first word red); it ignores CS# and every other packet, so it never re-aligns. | TASK.md decoding, rule 4 | SKT47.3 | "Grab the payload of three DATA packets. These hold the RGB values" | verified (pinned code) |
| KT47.9 | spi without a CS# channel counts bits from the first sampled clock edge to the end of the recording; mode 0 samples on the rising edge; options cpol, cpha, bitorder, wordsize. | TASK.md decoding, rule 4; judge `STACK` | SKT47.4 | "Sample on rising clock edge" | verified (pinned code) |
| KT47.10 | rgb_led_spi is meant for WS2801 strings; CLK and MOSI alone suffice. | TASK.md role and pins | SKT47.2 | "it is sufficient to have the CLK and (e.g.) MOSI SPI line available" | verified |
| KT47.11 | A WS2801 string carries data and clock 6 m at 2 MHz. | report.md only (not a rule) | SKT47.1 p.13 | "transmitted up to 6 meters at 2MHz clock frequency" | verified |

## Tier 2 order T46: `eeprom24xx` (24xx I2C EEPROM over i2c)

Fetched with plain curl on 2026-12-17 into `fetch/` (text by `pdftotext -layout`
beside each PDF). The decoder files are the pinned commit 71f4514 in
`~/.cache/keyer-sigrok/71f4514/`, read in place.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT46.1 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021 | https://www.nxp.com/docs/en/user-guide/UM10204.pdf | dc91f00f65584e06 | fetched 2026-12-17 |
| SKT46.2 | Microchip 24AA01/24LC01B, 1K I2C Serial EEPROM, DS21711J (2009) | https://ww1.microchip.com/downloads/en/DeviceDoc/21711J.pdf | 96b0569a51066d9e | fetched 2026-12-17 |
| SKT46.3 | sigrok `eeprom24xx/pd.py` at 71f4514 (the judge's decoder) | pinned copy, `~/.cache/keyer-sigrok/71f4514/eeprom24xx/pd.py` | 7d258bb2002e7dba | pinned, read 2026-12-17 |
| SKT46.4 | sigrok `eeprom24xx/lists.py` at 71f4514 (chip table) | pinned copy, `.../eeprom24xx/lists.py` | f727d559bf6968fc | pinned, read 2026-12-17 |
| SKT46.5 | sigrok `i2c/pd.py` at 71f4514 (the lower layer) | pinned copy, `.../i2c/pd.py` | b6899137fb5b5054 | pinned, read 2026-12-17 |

The eeprom24xx decoder names no reference document of its own (its
`__init__.py` says only "industry standard 24xx series serial EEPROM
protocol"); SKT46.2 is the datasheet of a chip that matches its `generic`
entry (KT46.17) exactly.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT46.1 | SDA and SCL are pulled up; the free bus is both lines high; outputs are open-drain (wired AND) | TASK pins, idle rule; judge `Eeprom`, `timing_problems` (idle at reset) | SKT46.1 3.1.1 | "When the bus is free, both lines are HIGH." | verified |
| KT46.2 | With a single controller and no device that stretches the clock, SCL may be push-pull | TASK pins (SCL OD or push-pull) | SKT46.1 3.1.1 | "SCL output can be a push-pull driver design if there are no devices" | verified |
| KT46.3 | Standard-mode: fSCL 0 to 100 kHz; minimums tHD;STA 4.0 us, tLOW 4.7 us, tHIGH 4.0 us, tSU;STA 4.7 us, tHD;DAT 0, tSU;DAT 250 ns, tSU;STO 4.0 us, tBUF 4.7 us | TASK rate and timing; judge `F_PERIOD`, `T_*`, `timing_problems` | SKT46.1 Table 11 | "fSCL SCL clock frequency 0 100" / "tLOW LOW period of the SCL clock 4.7" | verified |
| KT46.4 | Standard-mode data valid time and acknowledge valid time (SCL low to SDA output) are at most 3.45 us | TASK (when the EEPROM's bits appear); judge `T_VD` | SKT46.1 Table 11 | "tVD;DAT data valid time - 3.45" | verified |
| KT46.5 | SDA is stable while SCL is high; it changes only while SCL is low | TASK timing; judge `timing_problems` | SKT46.1 3.1.3 | "The data on the SDA line must be stable during the HIGH period of the clock." | verified |
| KT46.6 | START: SDA high to low while SCL high; STOP: SDA low to high while SCL high; repeated START (Sr) is a START inside a transfer | TASK framing; judge model and checks | SKT46.1 3.1.4 | "A LOW to HIGH transition on the SDA line while SCL is HIGH defines" (a STOP) | verified |
| KT46.7 | Bytes are 8 bits, most significant bit first, each followed by an acknowledge bit on a ninth clock the controller generates; ACK is SDA low, NACK SDA high | TASK framing; judge model | SKT46.1 3.1.5, 3.1.6 | "Data is transferred with the Most Significant Bit (MSB) first" | verified |
| KT46.8 | A controller-receiver ends a read with a NACK on its last byte | TASK reads | SKT46.1 3.1.6 | "A controller-receiver must signal the end of the transfer to the target transmitter." | verified |
| KT46.9 | The first byte is the 7-bit address then the R/W bit (0 write, 1 read) | TASK control bytes A0/A1 | SKT46.1 3.1.10 | "seven bits long followed by an eighth bit which is a data direction bit" | verified |
| KT46.10 | The 24XX01 holds 128 bytes | TASK addresses 0 to 127; judge `MEM` | SKT46.2 p.1 | "organized as one block of 128 x 8-bit memory" | verified |
| KT46.11 | Control byte: code 1010, three block-select bits that are don't cares on the 24XX01 (A0 to A2 unused), R/W | TASK (the sheet fixes them at 000: A0/A1, address 0x50); judge `Eeprom` ACKs 1010xxx | SKT46.2 5.0 | "this is set as '1010' binary for read and write operations." | verified |
| KT46.12 | Byte write: control byte, word address, one data byte, STOP. Page write: up to 8 data bytes; a write past the page end wraps to the start of the same page, so software must not cross a page boundary | TASK writes and the page split; judge `expect`, `Eeprom` | SKT46.2 6.1, 6.2 | "the master transmits up to 8 data bytes to the 24XX01" | verified |
| KT46.13 | The STOP of a write starts the internal write cycle; during it the chip does not acknowledge | TASK write cycle; judge `Eeprom.busy_until` | SKT46.2 6.1, 7.0 | "during this time, the 24XX01 will not generate Acknowledge signals" | verified |
| KT46.14 | Write cycle time (byte or page) is at most 5 ms | TASK write cycle; judge `T_WC`, `write_cycle_problems` | SKT46.2 AC table, param. 15 | "TWC Write cycle time — — 5 ms" | verified |
| KT46.15 | Random read: write the word address, then a START after its acknowledge, the control byte with R/W = 1, one data byte, no ACK from the controller, STOP. Sequential read: the controller ACKs each byte to get the next address's byte | TASK reads; judge `expect`, `Eeprom` | SKT46.2 8.2, 8.3 | "The master will not acknowledge the transfer, but does generate a Stop condition" | verified |
| KT46.16 | The low-voltage part (24AA01, VCC below 2.5 V) is a 100 kHz part with Standard-mode-like limits (TAA output valid at most 3500 ns) | report (why 100 kHz; the model's 3.45 us is inside this) | SKT46.2 p.1 and AC table | "100 kHz for VCC <2.5V." | verified |
| KT46.17 | sigrok's `generic` chip: 128 bytes, 8-byte pages that wrap, 1 address byte, 3 address pins, 400 kHz | TASK decoder options; judge `STACK` | SKT46.4 | "'size': 128, 'page_size': 8," | verified (pinned source) |
| KT46.18 | eeprom24xx warns on: a NACKed control byte, a page write longer than a page or across a page boundary, a STOP after an ACKed read byte, a repeated START where a STOP was expected after the last read byte | TASK (no ACK polling, the page split, NACK then STOP) | SKT46.3 | "'Warning: No reply from slave!'" | verified (pinned source) |
| KT46.19 | eeprom24xx names a write of one data byte "Byte write", of more "Page write"; a read after a word address of one byte "Random access read", of more "Sequential random read"; text "<name> (addr=XX, N bytes): DD ..." | TASK judge description; judge `expect` | SKT46.3 | "self.put_data_bytes(idx + 1, 13, 'Sequential random read')" | verified (pinned source) |
| KT46.20 | eeprom24xx reads the i2c packets only: it does not check the device address bits | report; the judge's i2c-row check and model enforce 0x50 | SKT46.3 | "The packet after START must be an ADDRESS READ or ADDRESS WRITE." | verified (pinned source) |
| KT46.21 | The i2c decoder finds START as SDA falling while SCL is high, samples SDA on each SCL rise, STOP as SDA rising while SCL is high; addresses shown shifted (0x50) | TASK framing; judge `i2c_expect` | SKT46.5 | "Wait for a START condition (S): SCL = high, SDA = falling." | verified (pinned source) |

No fact used by the sheet or the judge is unverified.

## Tier 2 order T48: `jtag_stm32` (STM32F10x JTAG scan chain over jtag)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT48.1 | ST RM0008 Rev 21, STM32F101xx-F107xx reference manual (chapter 31, Debug support); the decoder's own reference (CD00171190), whose old URL timed out | https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf | 4c1b8ac2729c | fetched 2026-12-17 |
| SKT48.2 | TI SSYA002C, IEEE Std 1149.1 (JTAG) Testability Primer; the `jtag` decoder's own reference | https://www.ti.com/lit/an/ssya002c/ssya002c.pdf | e8a4812e8388 | fetched 2026-12-17 |
| SKT48.3 | Arm IHI 0031C, Arm Debug Interface Architecture Specification ADIv5.0 to ADIv5.2 (Internet Archive copy, 2020-10-09) | http://web.archive.org/web/20201009091259id_/https://static.docs.arm.com/ihi0031/c/IHI0031C_debug_interface_as.pdf | 614846b51a5c | fetched 2026-12-17 |
| SKT48.4 | ST STM32F103x8/xB datasheet (searched for a JTAG timing table; it has none) | https://www.st.com/resource/en/datasheet/stm32f103c8.pdf | 1e54ce18e6c3 | fetched 2026-12-17 |
| SKT48.5 | Archive copy of the decoder's Arm reference (infocenter ddi0413c Chdjibcg); it serves a Cortex-M1 TRM page instead, not used | http://web.archive.org/web/20200619033353id_/http://infocenter.arm.com/help/topic/com.arm.doc.ddi0413c/Chdjibcg.html | d9dbac159f89 | fetched 2026-12-17 |
| SKT48.6 | sigrok decoders `jtag/pd.py` and `jtag_stm32/pd.py` at the pinned commit 71f4514 (local cache) | ~/.cache/keyer-sigrok/71f4514/ | 5fa87fb0368a / 593894c777b2 | read 2026-12-17 |

The IEEE 1149.1 standard itself is sold by IEEE and was not fetched.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT48.1 | TMS and TDI are sampled on the rising edge of TCK; TDO changes on the falling edge | TASK rules 3 and 4; judge `tap_model`, `timing_faults` | SKT48.2 p. 3-5 | "TMS and TDI are sampled on the rising edge of TCK, while TDO changes" | verified |
| KT48.2 | TAP state diagram (16 states); the value beside each transition is TMS at the rising TCK edge | TASK host interface; judge `NEXT` | SKT48.2 Figure 3-3 | "represents the signal present at TMS at the rising edge of TCK." | verified |
| KT48.3 | The STM32F10x has two TAPs in series: boundary scan TAP (IR 5 bits) then the Cortex-M3 TAP (IR 4 bits); JTDI enters the boundary scan TAP, JTDO leaves the Cortex-M3 TAP | TASK chain; judge `Chain` | SKT48.1 31.5, Figure 363 | "two serially connected JTAG TAPs, the boundary scan TAP (IR is 5-bit wide)" | verified |
| KT48.4 | Each IR scan is 9 bits, the unused (boundary scan) TAP gets BYPASS; in BYPASS it adds one bit to each DR scan | TASK IR and DR scans | SKT48.1 31.5 | "for each IR shift, the scan chain contains 9 bits (=5+4)" | verified |
| KT48.5 | Cortex-M3 TAP IR codes and DR lengths: 1111 BYPASS 1 bit, 1110 IDCODE 32, 1010 DPACC 35, 1011 APACC 35, 1000 ABORT 35 | TASK commands; judge `IR_NAME`, `DR_LEN` | SKT48.1 Table 221 | table cells: "1010 DPACC [35 bits] Debug port access register" | verified |
| KT48.6 | DPACC/APACC in: bits 34:3 DATA[31:0], 2:1 A[3:2], bit 0 RnW (1 read); out: bits 34:3 DATA, 2:0 ACK, 010 OK/FAULT, 001 WAIT | TASK message and reply formats; judge `expected` | SKT48.1 Table 221; SKT48.3 Table 3-5 | "Bit 0 = RnW = Read request (1) or write request (0)." | verified |
| KT48.7 | DP registers by A[3:2]: 00 reserved, 01 CTRL/STAT, 10 SELECT, 11 RDBUFF | TASK (what the decoder prints); judge `DP_REG` | SKT48.1 Table 222 | "DP RDBUFF register: Used to allow the debugger to get the final result" | verified |
| KT48.8 | Test-Logic-Reset selects the IDCODE instruction; five TCKs with TMS high reach it from any state | TASK reset rule; judge `Chain` start state, `timing_faults` | SKT48.3 5.3.2 and 3.2.3; SKT48.2 p. 3-6 | "Send at least 5 SWCLKTCK cycles with SWDIOTMS HIGH ... selects the IDCODE instruction." | verified |
| KT48.9 | The JTAG-DP loads 0b0001 into its IR at Capture-IR; scan chains shift least significant bit first, TDI into the MSB, the LSB out on TDO | TASK bit order; judge `Chain` | SKT48.3 3.2.3, 3.3.1 | "When the DBGTAPSM goes through the Capture-IR state, 0b0001 is transferred" | verified |
| KT48.10 | An IR's two least significant captured bits are always 01 (the boundary scan TAP's other three are device-specific; the model uses 000) | judge `Chain` (boundary scan IR capture 00001) | SKT48.2 p. 3-8 | "except for the two least-significant bits, which are always 01" | verified (the 000 is unverified) |
| KT48.11 | The bypass register is one bit and captures 0 at Capture-DR | TASK BYPASS reply; judge `Chain`, `expected` | SKT48.3 3.4.1 | "In the Capture-DR state, a logic 0 is loaded into this register." | verified |
| KT48.12 | DPACC/APACC Capture-DR returns the previous transaction's result with ACK; shifted out LSB first, ACK first | TASK reply; judge `Chain.capture` | SKT48.3 3.4.3 | "the first three bits of data shifted out are ACK[2:0]." | verified |
| KT48.13 | The SWJ-DP accepts a free-running or a gated (stopped) TCK | TASK rate rule (TCK may stop low between scans) | SKT48.3 5.1.2 (SWJ-DP) | "SWJ-DP is compatible with a free-running TCK, or a gated clock" | verified |
| KT48.14 | The STM32 has an internal pull-down on TCK and pull-ups on TMS and TDI | TASK (TCK idles low) | SKT48.1 31.4.3 | "TCK/SWCLK: Internal pull-down" | verified |
| KT48.15 | No maximum or minimum TCK frequency for the STM32F10x is given in RM0008 or the STM32F103x8 datasheet; 100 kHz is the judge's choice | TASK rate | SKT48.1, SKT48.4 (searched) | - | unverified (no source states a TCK limit) |
| KT48.16 | TDO is driven only in Shift-IR and Shift-DR and is high-impedance otherwise | judge `Chain.fall` (TDO reads 1 elsewhere) | IEEE 1149.1, not fetched | - | unverified |
| KT48.17 | The TDO delay of the STM32F10x after a falling TCK edge | judge `tap_model` uses a quarter TCK period | none found (SKT48.4 has no JTAG timing table) | - | unverified |

### What the decoders do (SKT48.6, read from the pinned code)

| id | behaviour | consequence in TASK.md |
|---|---|---|
| KT48.D1 | `jtag` starts in Run-Test/Idle and walks the state diagram on rising TCK edges, reading TMS, TDI and TDO at that sample | changes of TMS/TDI away from the rising edge; reset sequence first |
| KT48.D2 | It collects a bit on every rising edge from Shift-xR and Exit1-xR and drops the last one at Update-xR | scans go Shift, Exit1, Update: no Pause states |
| KT48.D3 | `jtag_stm32` reads the IR as 9 bits: bits 3:0 the M3 TAP, bits 8:4 the boundary scan TAP (`BYPASS` only for 11111); a shorter IR scan raises an exception | IR scans exactly 9 bits, boundary scan bits all 1 |
| KT48.D4 | After an IR scan it decodes one DR scan (BYPASS: TDI bits; IDCODE: TDO, needs 33 bits; DPACC/APACC: TDI then TDO, 36 bits, dropping the last bit) and then ignores DR scans until the next IR scan | one IR scan before every DR scan; DR lengths 33, 36, 8 |
| KT48.D5 | ABORT reads TDO and warns unless TDO bits 31:1 of a 33-bit scan are 0; with the 36-bit scan the chain needs it always warns | ABORT is not used |

## Tier 2 order T49: `ltc26x7` (Linear Technology LTC2607 DAC over i2c)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT49.1 | LTC2607/LTC2617/LTC2627 datasheet, rev A (26071727fa), Linear Technology / Analog Devices | https://www.analog.com/media/en/technical-documentation/data-sheets/26071727fa.pdf (a plain curl of analog.com ended in an HTTP/2 INTERNAL_ERROR, so the Internet Archive's unmodified copy was used: https://web.archive.org/web/20261204083651id_/https://www.analog.com/media/en/technical-documentation/data-sheets/26071727fa.pdf; it came gzip-encoded and was gunzipped, the hash is of the PDF) | b23b1127ff797968 | fetched 2026-12-17 |
| SKT49.2 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021 | https://www.nxp.com/docs/en/user-guide/UM10204.pdf | dc91f00f65584e06 | fetched 2026-12-17 |
| SKT49.3 | sigrok decoder `ltc26x7/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/ltc26x7/pd.py (pinned copy, scripts/sigrok_decoders.sh) | 6af88ec971d3e939 | read 2026-12-17 |
| SKT49.4 | sigrok decoder `i2c/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/i2c/pd.py | b6899137fb5b505433 | read 2026-12-17 |

The ltc26x7 decoder names no reference of its own (its docstring names only
the three chips); SKT49.1 is the chips' datasheet. The i2c decoder stacks on
logic directly; there is no lower layer.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT49.1 | The LTC2607 is a receive-only I2C slave; it does not answer reads. | role (Keyer is the master) | SKT49.1 p.13 | "The LTC2607/LTC2617/LTC2627 are receive-only (slave) devices." | verified |
| KT49.2 | SCL is an input on the LTC2607, so it never stretches the clock. | TASK bus; judge DAC model never drives SCL | SKT49.1 p.10 | "SCL (Pin 4): Serial Clock Input Pin." | verified |
| KT49.3 | Write Word Protocol: START, 7-bit address + W, ACK, three data bytes each ACKed, STOP. | TASK frame; judge PULSES = 36 | SKT49.1 p.14-15 | "The master then transmits three bytes of data." | verified |
| KT49.4 | Slave addresses: Table 1, 27 addresses set by CA2/CA1/CA0 (GND/FLOAT/VCC), and the global address 1110011 (73h). | TASK frame; judge TABLE1, GLOBAL_ADDR, DAC_ADDR 33h | SKT49.1 p.14 Table 1 | "GLOBAL ADDRESS 1 1 1 0 0 1 1" | verified |
| KT49.5 | Commands C3-C0: 0000 write input register, 0001 update, 0011 write and update, 0100 power down, 1111 no operation; DAC address A3-A0: 0000 A, 0001 B, 1111 all; others reserved. | TASK frame; judge COMMANDS, DACS, messages() | SKT49.1 p.15 Table 2 | "Command and address codes not shown are reserved and should not be used." | verified |
| KT49.6 | The first data byte is C3-C0 A3-A0; the next two are the 16-bit code, MSB to LSB (LTC2607: all 16 bits). | TASK frame; judge expected() | SKT49.1 p.14-15 Figure 3 | "the 16-, 14- or 12-bit input code, MSB to LSB" | verified |
| KT49.7 | The LTC2607 ACKs by pulling SDA low at the ninth clock when the address is its own or global, and ACKs each data byte. | TASK judge; judge Ltc2607 model | SKT49.1 p.14 | "low at the 9th clock if the 7-bit slave address matches" | verified |
| KT49.8 | It does not ACK data bytes beyond three. | judge Ltc2607 model (nbyte < 4) | SKT49.1 p.14 | "do not acknowledge the extra bytes of data" | verified |
| KT49.9 | START: SDA high to low while SCL high; STOP: SDA low to high while SCL high; both lines high when the bus is free. | TASK bus; judge timing_faults | SKT49.2 3.1.4, 3.1.1 | "A HIGH to LOW transition on the SDA line while SCL is HIGH" | verified |
| KT49.10 | SDA is stable while SCL is high and changes only while SCL is low. | TASK bus and timing | SKT49.2 3.1.3 | "The data on the SDA line must be stable during the HIGH period" | verified |
| KT49.11 | Bytes are 8 bits, MSB first, each followed by an acknowledge bit. | TASK bus | SKT49.2 3.1.5 | "Data is transferred with the Most Significant Bit (MSB) first" | verified |
| KT49.12 | After START: 7-bit address then the R/W bit, 0 = write. | TASK frame | SKT49.2 3.1.10 | "a 'zero' indicates a transmission (WRITE)" | verified |
| KT49.13 | ACK: the transmitter releases SDA in the ninth clock, the receiver pulls it low; SDA high in that clock is a NACK. | TASK bus, host interface (outbox) | SKT49.2 3.1.6 | "the transmitter releases the SDA line during the acknowledge clock pulse" | verified |
| KT49.14 | After a NACK the controller can generate a STOP or a repeated START (the sheet asks it to send the whole frame instead). | TASK host interface | SKT49.2 3.1.6 | "The controller can then generate either a STOP condition to abort the transfer" | verified |
| KT49.15 | Bus devices have open-drain outputs (wired-AND) with pull-ups; SCL and SDA of the LTC2607 need a pull-up. | TASK pins (OD); judge push-pull check | SKT49.2 3.1.1; SKT49.1 p.10 | "must have an open-drain or open-collector to perform the wired-AND function" | verified |
| KT49.16 | Standard-mode fSCL 0 to 100 kHz. | TASK rate; judge T_PERIOD 10 us | SKT49.2 Table 11 | "fSCL SCL clock frequency 0 100" | verified |
| KT49.17 | Standard-mode tHD;STA >= 4.0 us. | judge T_HD_STA | SKT49.2 Table 11 | "tHD;STA hold time (repeated) START ... 4.0" | verified |
| KT49.18 | Standard-mode tLOW >= 4.7 us. | judge T_LOW | SKT49.2 Table 11 | "tLOW LOW period of the SCL clock 4.7" | verified |
| KT49.19 | Standard-mode tHIGH >= 4.0 us. | judge T_HIGH | SKT49.2 Table 11 | "tHIGH HIGH period of the SCL clock 4.0" | verified |
| KT49.20 | Standard-mode tSU;DAT >= 250 ns; tHD;DAT >= 0 (from the SCL fall). | judge T_SU_DAT | SKT49.2 Table 11 and note [1] | "tSU;DAT data set-up time 250" | verified |
| KT49.21 | Standard-mode tVD;DAT (SCL low to SDA output valid) <= 3.45 us. | judge T_VD_DAT | SKT49.2 Table 11 and note [10] | "tVD;DAT data valid time - 3.45" | verified |
| KT49.22 | Standard-mode tSU;STO >= 4.0 us. | judge T_SU_STO | SKT49.2 Table 11 | "tSU;STO set-up time for STOP condition 4.0" | verified |
| KT49.23 | Standard-mode tBUF >= 4.7 us between a STOP and a START. | judge T_BUF | SKT49.2 Table 11 | "tBUF bus free time between a STOP ... 4.7" | verified |
| KT49.24 | A Fast-mode device on a Standard-mode bus needs tSU;DAT 250 ns. | judge T_SU_DAT | SKT49.2 Table 11 note [4] | "the requirement tSU;DAT 250 ns must then be met" | verified |
| KT49.25 | The LTC2607's own timing is Fast-mode: fSCL 0 to 400 kHz, tLOW >= 1.3 us, tHIGH >= 0.6 us, tSU;DAT >= 100 ns, tHD;DAT 0 to 0.9 us; every Standard-mode minimum above is at least as strict. | report (why Standard-mode) | SKT49.1 p.5 Timing Characteristics | "fSCL SCL Clock Frequency l 0 400 kHz" | verified |
| KT49.26 | The datasheet transfer function divides by 2^N; the pinned decoder divides by 2^N - 1 (FFFFh for the LTC2607) and prints '%.6fV' with vref 1.5 by default. The judge inverts the decoder's own scale. | judge decoded() | SKT49.1 p.13; SKT49.3 | "k is the decimal equivalent of the binary DAC input code, N is the resolution" | verified |
| KT49.27 | The pinned ltc26x7 shows the slave address (CA pins or "Global address"), command, DAC and voltage, and ignores ACK/NACK; for an address byte whose bits 6:4 are 0 its ternary conversion never ends. | TASK note; judge decodes i2c alone first | SKT49.3 handle_slave_addr, convert_ternary_str | "while n: n, r = divmod(n, 3)" | verified (read in the pinned source) |
| KT49.28 | The pinned i2c decoder samples SDA at each SCL rise, finds START/STOP as SDA edges while SCL is high, reports the address shifted (7-bit), and its only warning is "Unhandled address byte" (10-bit). | judge decoded() | SKT49.4 | "Wait for a START condition (S): SCL = high, SDA = falling." | verified (read in the pinned source) |

Nothing used by the sheet or the judge is unverified. The bench facts (pins
of F-007, the analyser's 1 MS/s, the RTL's 3,000 cycles per second) come
from the repository and the brief, not from outside sources.

## Tier 2 order T50: `spiflash` (Macronix MX25L1605D SPI flash over spi)

Fetched with plain curl into `fetch/` on 2026-12-17. Page numbers are PDF
pages (the `pdftotext -layout` copies `fetch/mx.txt` and `fetch/w25.txt`
were made from the PDFs for searching).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT50.1 | Macronix MX25L1605D / MX25L3205D / MX25L6405D datasheet, REV. 1.5, Apr. 29, 2009 (P/N PM1290). The decoder's own reference (`spiflash/__init__.py`: `.../$File/MX25L1605D-3205D-6405D-1.5.pdf`) did not connect (www.macronix.com port 80 refused) and the Internet Archive has no copy of that URL; this is the Archive's unmodified copy (`id_`, 2013-10-12) of the same library's MX25L1605D v1.5 file, whose pages carry all three part numbers and the same revision. | http://web.archive.org/web/20131012153959id_/http://www.macronix.com/QuickPlace/hq/PageLibrary4825740B00298A3B.nsf/h_Index/3F21BAC2E121E17848257639003A3146/$File/MX25L1605D,%203V,%2016Mb,%20v1.5.pdf | 2f3568c123158d4e | fetched 2026-12-17 |
| SKT50.2 | Winbond W25Q80DV/DQ datasheet, revision H (a chip of the decoder's `chips` table, `winbond_w25q80dv`) | https://www.winbond.com/resource-files/w25q80dv%20dl_revh_10022015.pdf | f82eb5b993d59510 | fetched 2026-12-17 |
| SKT50.3 | sigrok decoders `spi` and `spiflash` at the pinned commit 71f4514 (`~/.cache/keyer-sigrok/71f4514/`), read, not fetched: the decoder behaviour (stacking, annotation texts, options) | (pinned, scripts/sigrok_decoders.sh) | - | pinned |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT50.1 | The chip's SPI is mode 0 (CPOL 0, CPHA 0) or mode 3; the task uses mode 0 | TASK.md wire; judge `STACK` (cpol=0, cpha=0) | SKT50.1 p.1 | "Serial Peripheral Interface compatible -- Mode 0 and Mode 3" | verified |
| KT50.2 | The chip latches SI (MOSI) on the SCK rising edge and shifts SO (MISO) out on the falling edge | TASK.md wire; `FlashModel` | SKT50.1 p.17 | "Input data is latched on the rising edge of Serial Clock(SCLK)" | verified |
| KT50.3 | In mode 0 SCK is low at the falling and the rising edge of CS# | TASK.md rule T1; `timing_problems` (SCK high only inside a frame) | SKT50.2 p.11 | "the CLK signal is normally low on the falling and rising edges of /CS" | verified |
| KT50.4 | For WREN, PP and the other write commands CS# must rise at a byte boundary, or the command is rejected | TASK.md rule T2 (whole bytes); `FlashModel`, `timing_problems` | SKT50.1 p.17 | "the CS# must go high exactly at the byte boundary" | verified |
| KT50.5 | WREN is the one byte 06h in a CS# frame of its own; it must precede every PP (it sets WEL; PP completion clears WEL) | TASK.md sequence; `FlashModel`; `mismatch` | SKT50.1 p.9 (table 4), p.18, p.23 | "A Write Enable (WREN) instruction must execute to set the Write Enable Latch" | verified |
| KT50.6 | PP is 02h, a 3-byte address (A23 first), then at least one data byte, then CS# high | TASK.md sequence; `FlashModel`; `mismatch` | SKT50.1 p.9, p.23 | "sending PP instruction code→ 3-byte address on SI→ at least 1-byte" | verified |
| KT50.7 | PP data past the end of a 256-byte page wraps to the start of the same page | `messages()` keeps every message inside one page; `FlashModel` | SKT50.1 p.23 | "programmed from the start address if the same page" | verified |
| KT50.8 | After PP's CS# rise the chip programs for tPP (typ. 1.4 ms, max 5 ms) with WIP = 1, then WIP = 0 and WEL = 0 | TASK.md (poll, do not wait a fixed time); `FlashModel` (shorter busy times, 8 to 120 us) | SKT50.1 p.23, p.32 | "WIP sets 1 during the tPP timing, and sets 0 when Page Program Cycle is completed" | verified |
| KT50.9 | RDSR is 05h; the status byte follows and repeats while SCK runs; it can be read at any time, even while busy; bit 0 WIP, bit 1 WEL | TASK.md sequence; `FlashModel`; `decoded` | SKT50.1 p.9, p.19 | "The Read Status Register can be read at any time" | verified |
| KT50.10 | READ is 03h and a 3-byte address; data bytes follow on SO, the address incrementing, until CS# rises | TASK.md sequence; `FlashModel` | SKT50.1 p.9, p.21 | "sending READ instruction code→ 3-byte address on SI→ data out on SO" | verified |
| KT50.11 | While a program cycle runs the chip ignores every instruction but RDSR | TASK.md sequence; `FlashModel.errors` | SKT50.2 p.13 (SKT50.1 p.17 says memory access is "neglected") | "the device will ignore further instructions except for the Read Status Register" | verified |
| KT50.12 | SCK for READ is 10 kHz to 33 MHz; for WREN, RDSR, PP 10 kHz to 66/86 MHz (MX25L1605D; the W25Q80DV allows D.C.) | TASK.md rate (1 MHz) and rule T4 (period at most 100 us) | SKT50.1 p.31 | "Clock Frequency for READ instructions 10KHz 33 MHz" | verified |
| KT50.13 | SCK high time and low time are each at least 13 ns at fR | TASK.md rule T3 (far above: HALF - 1 cycles) | SKT50.1 p.31 | "fR=33MHz 13 ns" (tCH, tCL rows) | verified |
| KT50.14 | tSLCH (CS# fall to first SCK rise) >= 5 ns; tCHSH (last SCK rise to CS# rise) >= 5 ns; tDVCH (MOSI setup) >= 2 ns; tCHDX (MOSI hold) >= 5 ns; tSHSL (CS# high between commands) >= 40 ns | TASK.md rules T3, T5, T6 (the judge asks for more, in HALF, for the 1 MS/s bench recording) | SKT50.1 p.31 | "tSHSL tCSH CS# Deselect Time 40 ns" | verified |
| KT50.15 | The chip's SO is valid at most 8 ns (16 Mb part) after SCK falls (tCLQV) | report.md: why Keyer is the master, not the chip | SKT50.1 p.31 | "Clock Low to Output Valid ... 8 ns" | verified |
| KT50.16 | Instruction, address and data bits go MSB first | TASK.md wire; judge `STACK` (msb-first) | SKT50.2 p.18 | "sampled on the rising edge of clock with most significant bit (MSB) first" | verified |
| KT50.17 | Erased memory reads 1 (FFh); PP programs bits to 0 | `FlashModel` (memory starts FFh, PP ANDs) | SKT50.1 p.22, p.23 | "The Page Program (PP) instruction is for programming the memory to be "0"" | verified |
| KT50.18 | The MX25L1605D holds 2,097,152 bytes, addresses 000000h to 1FFFFFh | `messages()` addresses; `FlashModel` | SKT50.1 p.2, p.10 | "configured as 2,097,152 x 8 internally" | verified |
| KT50.19 | `spiflash` stacks on `spi` (inputs `spi`); it shows PP as "Page program (addr 0x..., n bytes): ..", READ as "Read data (...)", WREN and RDSR by name, the RDSR status decoded on its Bits row, and puts warnings on its Warnings row; `spi` puts "CS# was deasserted during this data word!" on its Other row | judge `decoded`, `mismatch` | SKT50.3 (`spiflash/pd.py`, `spi/pd.py`) | "self.putc([idx, ['%s (addr 0x%06x, %d bytes): %s'" | pinned decoder |
| KT50.20 | The bench analyser records at 1 MS/s, so the bench SCK is at most 250 kHz | `rtl_case` (SCK_HZ = 250 kHz at 50 MHz) | the task brief (catalogue rule, not an outside fact) | - | brief |

## Tier 2 order T51: `usb_request` (USB low-speed control transfers over usb_packet)

Every source below was fetched with curl on 2026-12-17 into `fetch/`. The
spec PDF was read as text (`pdftotext -layout`, `fetch/usb_20.txt`).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT51.1 | Universal Serial Bus Specification, Revision 2.0 (`usb_20.pdf` inside the USB-IF zip) | https://www.usb.org/sites/default/files/usb_20_20250603.zip | zip `5fe9c53c04033818`, pdf `d39698a33486c399` | fetched 2026-12-17 |
| SKT51.2 | USB-IF white paper "Cyclic Redundancy Checks in USB" (`crcdes.pdf`) | https://www.usb.org/sites/default/files/crcdes.pdf | `e96f54d75c273121` | fetched 2026-12-17 |
| SKT51.3 | libsigrokdecode at `71f4514430`: `decoders/usb_signalling/pd.py`, `usb_packet/pd.py`, `usb_request/pd.py` (byte-identical to the pinned copies in `~/.cache/keyer-sigrok/71f4514/`) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514430/decoders/{usb_signalling,usb_packet,usb_request}/pd.py | `cbc8f741c57644eb`, `308303361b7f4d69`, `d0c5866266d05d85` | fetched 2026-12-17 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT51.1 | Low-speed data rate 1.5 Mbit/s, a device's tolerance +-1.5% (1.4775 to 1.5225 Mbit/s) | TASK.md rate; judge `RATE`, `RATE_TOL`, `timing_problems` | SKT51.1 7.1.11, Table 7-10 `TLDRATE` | "(TLDRATE) is 1.50 Mb/s ±1.5% (15,000 ppm)" | verified |
| KT51.2 | Bits go on the bus least significant first | TASK.md framing; judge `bits_of` | SKT51.1 8.1 | "Bits are sent out onto the bus least-significant bit (LSb) first" | verified |
| KT51.3 | Low speed: J is differential 0 (D- high, D+ low), K differential 1; idle is D- high; the device's 1.5 kOhm pull-up is on D- | TASK.md pins; judge `SYM`, `PULLUPS`, host idle level | SKT51.1 Table 7-2, 7.1 | Table 7-2: "Data J state: Low-speed Differential "0""; 7.1: "a 1.5 kΩ pull-up on the D-" | verified |
| KT51.4 | NRZI: a 1 is no change of level, a 0 a change | TASK.md framing; judge `line`, `unline` | SKT51.1 7.1.8 | "no change in level and a "0" is represented by a change in level" | verified |
| KT51.5 | A 0 is stuffed after six consecutive ones; the SYNC's last one counts; also before the EOP | TASK.md framing; judge `line`, `unline` | SKT51.1 7.1.9 | "A zero is inserted after every six consecutive ones" | verified |
| KT51.6 | SYNC is KJKJKJKK; EOP is SE0 for two bit times, then J for one | TASK.md framing; judge `line` | SKT51.1 7.1.10, 7.1.7.4.1 | "3 KJ pairs followed by 2 K's"; "state for two bit times followed by ... J state for one bit time" | verified |
| KT51.7 | A low-speed transmitter's EOP SE0 lasts 1.25 to 1.50 us | TASK.md timing; judge `EOP_MIN_NS`, `EOP_MAX_NS` | SKT51.1 7.1.13.2.1, Table 7-10 `TLEOPT` | "the transmitter's SE0 for EOP width must be between 1.25 µs and 1.50 µs" | verified |
| KT51.8 | Inter-packet delay runs from the EOP's SE0-to-J edge to the next packet's J-to-K edge | TASK.md timing; judge `timing_problems` | SKT51.1 7.1.18.1 | "measured from the SE0-to-J transition at the end of the EOP to the J-to-K transition" | verified |
| KT51.9 | A low-speed device's source jitter, frequency tolerance included: +-95 ns to the next transition, +-150 ns for paired transitions | TASK.md timing; judge `JIT1_NS`, `JIT2_NS` | SKT51.1 Table 7-10 `TUDJ1`, `TUDJ2` | rows "To Next Transition TUDJ1 -95 95 ns", "For Paired Transitions TUDJ2 -150 150 ns" | verified. The judge measures each transition interval against the nearest whole number of nominal bit times (computed) |
| KT51.10 | A device leaves at least 2 bit times before its answer | TASK.md timing; judge `RESP_MIN` | SKT51.1 7.1.18.1 | "A device must provide at least two bit times of inter-packet delay." | verified |
| KT51.11 | A device with a captive cable answers in less than 7.5 bit times; a low-speed device must have a captive cable | TASK.md timing; judge `RESP_MAX` | SKT51.1 7.1.18.1, 7.1.6.1 | "(TRSPIPD2) must be less than 7.5 bit times"; "A low-speed device is required to have a captive cable." | verified. 6.5 (TRSPIPD1) is the detachable-cable figure and does not apply |
| KT51.12 | The side expecting an answer times out between 16 and 18 bit times after the EOP | TASK.md host; judge `TIMEOUT_BITS` (the host waits 18) | SKT51.1 7.1.19.1 | "will not time out before 16 bit times but will timeout before 18" | verified |
| KT51.13 | The host leaves at least 2 bit times of J between packets, and answers within 7.5 bit times | TASK.md host gaps; judge `Host.run` (2 to 4 and 2 to 7 bit times) | SKT51.1 7.1.18.1 | "at least two bit times of J after the SE0 of an EOP"; "host response is 7.5 bit times" | verified |
| KT51.14 | A SETUP's data is DATA0; the function must accept it and ACK, never NAK or STALL; corrupted data gets no handshake | TASK.md SETUP rule; judge `Host.run` | SKT51.1 8.5.3, 8.4.6.4 | "A SETUP always uses a DATA0 PID"; "may not respond to a SETUP token with either STALL or NAK" | verified |
| KT51.15 | A keep-alive is a bare low-speed EOP; a low-speed device sees at least one per frame; frames are 1.00 ms | TASK.md host; judge `KEEPALIVE_BITS` | SKT51.1 Table 7-2 note 4, 7.1.7.6, 8.4.3 | "The keep-alive is a low-speed EOP."; "at least one keep-alive"; "once every 1.00 ms" | verified |
| KT51.16 | PID codes (PID<3:0>): OUT 0001, IN 1001, SETUP 1101, DATA0 0011, DATA1 1011, ACK 0010, NAK 1010, STALL 1110; the upper nibble is the complement | TASK.md PID table; judge `PID` | SKT51.1 8.3.1, Table 8-1 | "generated by performing a one's complement of the packet type field" | verified |
| KT51.17 | CRC-5 (x^5+x^2+1) over ADDR and ENDP, CRC-16 (x^16+x^15+x^2+1) over the data field; registers seeded with ones, sent complemented; white-paper example: SETUP addr 15h endp Eh has CRC5 10111 | TASK.md CRCs; judge `crc5`, `crc16`, `test_usb_request_selfcheck_crc` | SKT51.1 8.3.5.1, 8.3.5.2; SKT51.2 | "seeded with an all-ones pattern"; "00101B"; "1000000000000101B"; "setup addr 15 endp e" | verified; the judge's coder reproduces the paper's SETUP, IN and both data examples bit for bit (computed) |
| KT51.18 | A setup packet is 8 bytes: bmRequestType, bRequest, wValue, wIndex, wLength (little-endian); bmRequestType D7 = 1 is device-to-host, D6..5 = 2 is vendor | TASK.md requests; judge `setup_read` | SKT51.1 9.3, Table 9-2 | "Every Setup packet has eight bytes."; "D7: Data transfer direction"; "2 = Vendor" | verified |
| KT51.19 | SET_ADDRESS is bmRequestType 00h, bRequest 5, wValue = the address, no data stage; the device changes address only after the status stage | TASK.md requests; judge `setup_address` | SKT51.1 9.4.6, Table 9-4 | "does not change its device address until after the Status stage" | verified |
| KT51.20 | Control read: SETUP (DATA0), IN data stage starting with DATA1, status OUT with DATA1; no-data control: status IN with DATA1 | TASK.md requests; judge `Host.run` | SKT51.1 8.5.3, Figure 8-37 | "always uses a DATA1 PID"; Figure 8-37 "SETUP (0) IN (1) ... OUT (1)" | verified |
| KT51.21 | A function that cannot send data answers an IN with NAK; a corrupted token gets no response | TASK.md NAK rule | SKT51.1 8.4.6.1 | "it issues a STALL or NAK handshake, respectively" | verified |
| KT51.22 | After reset a function's address is 0 | TASK.md requests | SKT51.1 8.3.2.1 | "a function's address defaults to a value of zero" | verified |
| KT51.23 | A low-speed control endpoint carries at most 8 bytes; a control read's data stage ends when wLength bytes have moved or a packet is short | TASK.md message length | SKT51.1 5.5.3 | "for low-speed devices, it is 8 bytes"; "transferred exactly the amount of data specified" | verified |
| KT51.24 | A token's ADDR is 7 bits, its ENDP 4; the function decodes both | TASK.md framing; judge `token` | SKT51.1 8.3.2 | "A function needs to fully decode both address and endpoint fields." | verified |
| KT51.25 | sigrok's usb_signalling at low speed reads D+ = 1, D- = 0 as K and D+ = 0, D- = 1 as J; an SE0 over 2.5 us is annotated Reset, over 1.2 us at low speed Keep-alive | judge `STACK`, `BAD` | SKT51.3 `usb_signalling/pd.py` | `(1, 0): 'K'`, `(0, 1): 'J'`; `if se0_length > 2.5e-6: # 2.5us` | verified (pinned source) |
| KT51.26 | sigrok's usb_request writes one annotation per finished request, `SETUP in/out: [ setup ][ data ] : handshake` or `BULK in: ...`; an IN token with no answer is closed as `timeout` when the next token starts more than half the token's length after it | judge `script` (expected texts), the probe of address 0 | SKT51.3 `usb_request/pd.py` | `'SETUP in: %s' % summary`; `int((self.es_transaction - self.ss_transaction) / 2)` | verified (pinned source); tried on the judge's model waveform |

## Tier 2 order T52: `adxl345` (Analog Devices ADXL345 over spi)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT52.1 | Analog Devices, ADXL345 data sheet, Rev. G (5/2022), 36 pages | https://www.analog.com/media/en/technical-documentation/data-sheets/adxl345.pdf (a plain curl of the analog.com URL failed with an HTTP/2 INTERNAL_ERROR and no body, so the Internet Archive's unmodified copy was used: https://web.archive.org/web/20261206112850id_/https://www.analog.com/media/en/technical-documentation/data-sheets/adxl345.pdf). The archive copy came gzip-compressed; `fetch/ADXL345.pdf.gz` is the file as transferred and `fetch/ADXL345.pdf` is the decompressed PDF | pdf `87ae2212498c35a6`, gz `f58901b25125258` | fetched 2026-12-17 |
| SKT52.2 | sigrok wiki, "Protocol decoder:spi", the `spi` decoder's page. Its only reference is Wikipedia, so it is a secondary source and no fact is taken from it. The `adxl345` decoder has no wiki page: `Protocol_decoder:Adxl345` returned 404 | https://sigrok.org/wiki/Protocol_decoder:Spi | `df2c376a0f1676e1` | fetched 2026-12-17 |
| SKT52.3 | The pinned decoders at 71f4514: `adxl345/pd.py`, `adxl345/lists.py`, `spi/pd.py`. These are local files, not fetched. They are the decoders' own behaviour, not protocol facts | ~/.cache/keyer-sigrok/71f4514/ | pd.py `26f6e0bebe6f0b6b`, lists.py `43b93db4c84cc576`, spi/pd.py `ef9cac5098404dc1` | read 2026-12-17 |

The figures of SKT52.1 (Figures 37 to 39, page 15) are vector drawings with
no text layer. They were read from a rendering of page 15
(`pdftoppm -f 15 -l 15`); the "quote" given for them is their label.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT52.1 | SPI timing is mode 3: CPOL = 1, CPHA = 1 | TASK.md mode; judge `STACK` (`cpol=1:cpha=1`) | SKT52.1 p. 14, Serial Communications, SPI | "the timing scheme follows clock polarity (CPOL) = 1 and clock phase (CPHA) = 1" | verified |
| KT52.2 | SCLK idles high. Data is updated on the falling edge of SCLK and sampled on the rising edge | TASK.md timing rule; judge `schedule` (MOSI changes at SCLK falls), `miso_faults` | SKT52.1 p. 14 | "updated on the falling edge of SCLK and should be sampled on the rising edge" | verified |
| KT52.3 | CS is driven by the master: low at the start of a transmission, high at its end. To address non-sequential registers, CS is deasserted between transmissions | TASK.md framing; judge `schedule` | SKT52.1 p. 14 | "This line must go low at the start of a transmission and high at the end" | verified |
| KT52.4 | The SPI clock is at most 5 MHz (tSCLK at least 200 ns); the SCLK mark-space ratio is 40/60 to 60/40. No minimum clock is given | TASK.md rate; judge `SCLK_HZ` = 1 MHz, `RTL_SCLK_HZ` = 250 kHz, `test_adxl345_selfcheck_master` | SKT52.1 p. 14 and Table 10 (p. 16) | "The maximum SPI clock speed is 5 MHz with 100 pF maximum loading" | verified |
| KT52.5 | The first byte is R/W (1 = read; the write bit is drawn as W with an overbar), then MB, then the address A5 to A0. Data follows D7 to D0, MSB first: on SDI for a write, on SDO for a read | TASK.md framing; judge `mosi_bytes`, `expected` | SKT52.1 Figures 37, 38, 39 (p. 15) and p. 14 | Figure 39 label "R/W" over SDIO bits "R/W MB A5 ... A0 D7 ... D0" | verified (figure) |
| KT52.5a | MB must be set to read or write more than one byte in a transmission; each further 8 clocks moves to the next register, until CS is deasserted | TASK.md content; judge `transaction` (MB = 0 means one data byte), `expected` (register names) | SKT52.1 p. 14 | "causes the ADXL345 to point to the next register for a read or write" | verified |
| KT52.6 | Register map: 0x00 DEVID (read only, 0xE5); 0x01 to 0x1C reserved, do not access; 0x1D to 0x2A, 0x2C to 0x2F, 0x31 and 0x38 read/write; 0x2B, 0x30, 0x32 to 0x37 and 0x39 read only; 0x39 is the last | judge `WRITE_RUNS`, `READ_RUNS`, `DEVID` | SKT52.1 Table 19 (p. 23) and p. 24 | "The DEVID register holds a fixed device ID code of 0xE5" | verified |
| KT52.7 | Scale factors: THRESH_TAP, THRESH_ACT, THRESH_INACT, THRESH_FF 62.5 mg/LSB; OFSX/Y/Z 15.6 mg/LSB; DUR 625 us/LSB; Latent and Window 1.25 ms/LSB; TIME_INACT 1 s/LSB; TIME_FF 5 ms/LSB | judge `SCALE`, `value_of` (the decoder's numeric text is checked against these) | SKT52.1 pp. 24 and 25, register definitions | "The scale factor is 62.5 mg/LSB" (THRESH_ACT; the others use the same sentence) | verified |
| KT52.8 | A value of 0 is undesirable or disables a function in THRESH_TAP, DUR, Latent, Window, THRESH_ACT, THRESH_INACT, THRESH_FF, TIME_FF; TIME_INACT = 0 interrupts at once. (The decoder warns on 0 in exactly these registers.) | judge `NONZERO` (the judge sends no 0 there) | SKT52.1 pp. 24 and 25 | "A value of 0 disables the double tap function." | verified |
| KT52.9 | Table 10: tDELAY (CS fall to SCLK fall) and tQUIET (SCLK rise to CS rise) at least 5 ns; tCS,DIS (CS high between communications) at least 150 ns; tSETUP and tHOLD of SDI 5 ns around the SCLK rise | judge `LEAD_BITS`, `TAIL_BITS`, `GAP_BITS`, `test_adxl345_selfcheck_master`; TASK.md schedule | SKT52.1 Table 10 (p. 16) | "CS deassertion between SPI communications" (tCS,DIS, min 150 ns) | verified |
| KT52.10 | tSDO, SCLK fall to the SDO transition, is at most 40 ns (characterised at 5 MHz, 100 pF) | TASK.md timing rule (why the judge relaxes it); judge `T_SU_NS` | SKT52.1 Table 10 (p. 16) | "SCLK falling edge to SDO/SDIO output transition" (max 40 ns) | verified |
| KT52.11 | tS, the SCLK low pulse width, is at least 0.3 x tSCLK (60 ns at 5 MHz). With KT52.10, a master at 5 MHz sees SDO settle at least 60 - 40 = 20 ns before the SCLK rise | judge `T_SU_NS` = 20 ns; TASK.md timing rule | SKT52.1 Table 10 (p. 16) | "SCLK low pulse width (space)" (min 0.3 x tSCLK) | verified (the 20 ns is derived) |
| KT52.12 | DATA_FORMAT (0x31) bit D6 selects 3-wire SPI when set; clear is 4-wire | judge `value` (D6 kept 0 in the content, so the session stays 4-wire) | SKT52.1 p. 14 | "Clearing the SPI bit (Bit D6) in the DATA_FORMAT register (Address 0x31) selects 4-wire mode" | verified |
| KT52.13 | Data the ADXL345 sends during a write is to be ignored by the master | TASK.md (MISO free in content during writes and the command byte); judge `expected` (no MISO content for writes) | SKT52.1 p. 14 | "data transmitted from the ADXL345 to the master device should be ignored during writes" | verified |
| KT52.14 | SDO is disabled (released) within tDIS = 10 ns of CS rising; it is driven only while CS is low (Figure 38). CS, SCLK, SDI and SDO have no internal pull resistors | report.md (not judged: Keyer's MISO is a uo pin and always driven) | SKT52.1 Table 10 (p. 16), Figure 38 | "CS rising edge to SDO disabled" (max 10 ns) | verified |

### Pinned decoder behaviour (SKT52.3; not protocol facts)

- `spi` with cpol = 1, cpha = 1 (mode 3) takes a bit on each rising SCLK
  edge while CS is low; every CS change resets its word, and each CS rise
  ends a transfer (the `MISO transfers` / `MOSI transfers` rows).
- `adxl345` starts a transaction only on a CS change from 1 to 0, reads the
  op bit (1 = READ), MB and a 6-bit address from the first MOSI byte, then
  takes MOSI (write) or MISO (read) bytes and moves to the next register
  after each byte whatever MB says. It needs both MISO and MOSI. It prints
  nothing for an address past 0x39, names 0x00 to 0x1C by number, warns on
  0 in the registers of KT52.8, and reads OFSX/Y/Z as unsigned although
  the data sheet says twos complement (KT52.7's register text; the judge
  compares the decoder's own unsigned reading).

## Tier 2 order T53: `ltc242x` (Linear Technology LTC2421/LTC2422 over spi)

### Sources

| Id | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SKT53.1 | Linear Technology LTC2421/LTC2422 data sheet, "1-/2-Channel 20-Bit uPower No Latency Delta-Sigma ADCs in MSOP-10", document 24212f (32 pages, PDF dated 2002-03-04, modified 2007-08-10). analog.com did not answer curl (HTTP/2 stream INTERNAL_ERROR on four URLs), so this is the Internet Archive's unmodified (`id_`) capture of the analog.com URL, snapshot 2022-08-12 05:42:58. The CDX index lists the same digest (SHA-1 base32 67VODFHB...) for every capture from 2018 to 2022. `fetch/LTC2421-2422.pdf`, text in `fetch/LTC2421-2422.txt` (pdftotext -layout) | https://www.analog.com/media/en/technical-documentation/data-sheets/24212f.pdf via https://web.archive.org/web/20220812054258id_/https://www.analog.com/media/en/technical-documentation/data-sheets/24212f.pdf | 8735e3a8d52f6734 | fetched 2026-12-17 |
| SKT53.2 | sigrok `ltc242x` decoder, `ltc242x/pd.py` at the pinned libsigrokdecode commit 71f4514 (the repository's pinned copy in ~/.cache/keyer-sigrok/71f4514, not fetched again). It names no reference document. The sigrok wiki has no page for it (https://sigrok.org/wiki/Protocol_decoder:Ltc242x returned 404 on 2026-12-17). | libsigrokdecode 71f4514, decoders/ltc242x/pd.py | a04e82a42d22607d | pinned copy, read 2026-12-17 |
| SKT53.3 | sigrok `spi` decoder, `spi/pd.py` at the same commit (the layer below `ltc242x`; `spi` reads logic directly) | libsigrokdecode 71f4514, decoders/spi/pd.py | ef9cac5098404dc1 | pinned copy, read 2026-12-17 |

There is no protocol standard. The data sheet is the primary source for the
interface.

### Facts

| Id | Fact | Used at | Source | Quote (at most 15 words) | Status |
|---|---|---|---|---|---|
| KT53.1 | The output word is 24 bits: 4 status bits, then the 20-bit result, MSB first | TASK host interface; judge `word` | SKT53.1 p.12 | "The LTC2421/LTC2422 serial output data stream is 24 bits long." | verified |
| KT53.2 | Bit 23 is EOC: high during a conversion, low when it is complete | TASK host interface, T4; judge T4/T7 (SDO low at rise 1) | SKT53.1 p.12 | "This bit is HIGH during the conversion and goes LOW when the conversion is complete." | verified |
| KT53.3 | Bit 22 (LTC2422) is the channel: low for CH0, high for CH1 | TASK host interface; judge `word`, `expect` | SKT53.1 p.12 | "LOW if the last conversion was performed on CH0 and HIGH for CH1" | verified |
| KT53.4 | Bit 21 is SIG, bit 20 is EXR, and bits 19-0 are the result, MSB first | TASK host interface | SKT53.1 p.12 | "Bits 19-0 are the 20-bit conversion result MSB first." | verified |
| KT53.5 | The first conversion after power-up is on CH0, and the channel alternates after that | TASK host interface (channel = k & 1) | SKT53.1 p.28 | "Initially, after power-up, a conversion is performed on CH0." | verified |
| KT53.6 | Data are shifted out on SDO on the falling edge of SCK | TASK T7 | SKT53.1 p.14 | "Each bit of data is shifted out the SDO pin on the falling edge" | verified |
| KT53.7 | Internal SCK: data output runs from the first SCK rising edge to the 24th | TASK role, T6 | SKT53.1 p.19 | "begins on the first rising edge of SCK and ends after the 24th rising edge" | verified |
| KT53.8 | Internal SCK: after the 24th rising edge, SDO goes high (EOC = 1) | TASK T8 | SKT53.1 p.19 | "After the 24th rising edge, SDO goes HIGH (EOC = 1)" | verified |
| KT53.9 | Internal SCK: SCK remains high during the conversion | TASK T3, T8 | SKT53.1 p.19 | "SCK remains HIGH during the conversion." | verified |
| KT53.10 | Autostart: during a conversion, CS is held high by an internal weak pull-up | TASK role, T2, T3 | SKT53.1 p.20 | "the CS pin is held HIGH by an internal weak pull-up" | verified |
| KT53.11 | Autostart: when CS (discharged by 25 nA into CEXT) falls below the threshold of about 1.4 V, the device outputs data | TASK role | SKT53.1 p.20 | "the device automatically begins outputting data" | verified |
| KT53.12 | Autostart: after the 24th rising edge, CS is pulled high and a new conversion starts | TASK T2, T8 | SKT53.1 p.20 | "CS is pulled HIGH and a new conversion is immediately started." | verified |
| KT53.13 | SDO is high impedance while CS is high | TASK T8 (released or driven high both read high on the pulled-up pad) | SKT53.1 p.12 | "Whenever CS is HIGH, SDO remains high impedance" | verified |
| KT53.14 | The external oscillator frequency range is 2.56 to 307.2 kHz | TASK rate; judge F_EOSC | SKT53.1 p.4, timing table | "fEOSC External Oscillator Frequency Range ● 2.56 307.2 kHz" | verified |
| KT53.15 | With an external oscillator, the internal SCK frequency is fEOSC / 8 | TASK rate, T6; judge P_MIN | SKT53.1 p.4, timing table | "Internal SCK Frequency ... External Oscillator (Notes 10, 11) fEOSC/8 kHz" | verified |
| KT53.16 | The internal SCK duty cycle is 45% to 55% | TASK T6; judge DUTY_MIN/MAX | SKT53.1 p.4, timing table | "DISCK Internal SCK Duty Cycle (Note 10) 45 55 %" | verified |
| KT53.17 | With an external oscillator, the conversion time is 20510 / fEOSC ms (fEOSC in kHz) | TASK T2; judge T_CONV (67.5 ms covers fEOSC 304.2 to 307.2 kHz) | SKT53.1 p.4, timing table | "Conversion Time External Oscillator (Note 11) ● 20510/fEOSC (in kHz) ms" | verified |
| KT53.18 | t1: CS falling to SDO low impedance is 0 to 150 ns | TASK T4 | SKT53.1 p.4, timing table | "t1 CS ↓ to SDO Low Z ● 0 150 ns" | verified |
| KT53.19 | t2: CS rising to SDO high impedance is 0 to 150 ns | TASK T8 | SKT53.1 p.4, timing table | "t2 CS ↑ to SDO High Z ● 0 150 ns" | verified |
| KT53.20 | t3: CS falling to SCK falling (internal SCK mode) is 0 to 150 ns | TASK T4 | SKT53.1 p.4, timing table | "t3 CS ↓ to SCK ↓ (Note 10) ● 0 150 ns" | verified |
| KT53.21 | tKQMAX: SCK falling to SDO valid is at most 200 ns | TASK T7 | SKT53.1 p.4, timing table | "tKQMAX SCK ↓ to SDO Valid ● 200 ns" | verified |
| KT53.22 | tKQMIN: SDO holds at least 15 ns after SCK falls (guaranteed by design) | TASK T7 | SKT53.1 p.4, timing table | "tKQMIN SDO Hold After SCK ↓ (Note 5) ● 15 ns" | verified |
| KT53.23 | Internal SCK, 2-wire: after conversion the part sleeps at least half an SCK period, then outputs data | TASK T5; judge HALF_MIN | SKT53.1 p.19 | "remains in the sleep state a minimum amount of time (1/2 the internal SCK period)" | verified |
| KT53.24 | Autostart is the internal SCK 2-wire mode plus the CS capacitor, so KT53.23 applies to it | TASK T5 | SKT53.1 p.20 | "This timing mode is identical to the internal serial clock, 2-wire I/O" | verified |
| KT53.25 | After power-on reset, the converter starts a normal conversion cycle | TASK T2 (first frame from reset) | SKT53.1 p.11 | "Following the POR signal, the LTC2421/LTC2422 start a normal conversion cycle" | verified |
| KT53.26 | Results are clamped to -0.125 VREF .. 1.125 VREF. Table 2 gives codes from (SIG 0, EXR 1, 0xE0000) at -1/8 VREF to (SIG 1, EXR 1, 0x1FFFF) at 9/8 VREF, so the 22-bit codes are 0x1E0000..0x31FFFF (0- is the separate code 0x000000) | TASK host interface; judge CODE_LO/HI, CLASSES | SKT53.1 p.13, Table 2 | "conversion result is generated for any input value from – 0.125 • VREF to 1.125 • VREF" | verified |
| KT53.30 | `ltc242x` takes MISO bits from `spi` and puts one annotation at every CS rise (old level 0, new 1), with all bits since the last rise | TASK T9; judge (reset levels high, T1) | SKT53.2 | "if cs_old is not None and cs_old == 0 and cs_new == 1:" | verified |
| KT53.31 | `ltc242x`: the channel is bit 22 (row "CH0 voltages" or "CH1 voltages"); voltage = -(2^21 - (word & 0x3FFFFF)) / 0xfffff x vref, printed "%.6fV"; vref defaults to 1.5 | judge `expect` | SKT53.2 | "input_voltage = -(2**21 - input_voltage)" | verified |
| KT53.32 | `spi` samples data on the rising SCK edge in modes 0 and 3, ignores SCK while CS is deasserted, and puts a warning row "Other" | judge STACK (cpol=1, cpha=1), `decoded` | SKT53.3 | "elif mode == 3 and clk == 0: # Sample on rising clock edge" | verified |

### Judge choices (not facts)

- Emulating fEOSC = 307.2 kHz (KT53.14's maximum), and the SCK period window
  of 26.042 to 26.300 us: the upper bound leaves room for the timer's
  rounding at any clock from 12 MHz up.
- T8's hold of 13.02 us after the 24th SCK rise. The data sheet gives no
  time there. The decoder reads bit 0 at that rise (KT53.32), and the
  bench analyser samples at 1 MS/s.
- The run length of 70 ms per message, and the RTL clock of 1 MHz.
- The code 0- (SIG 0, EXR 0, 0x00000) is a valid output (KT53.26). The
  decoder prints it as -3.000003V (KT53.31), so the judge does not send it.

## Tier 2 order T54: `ds2408` (Maxim DS2408 over onewire_network)

All sources fetched 2026-12-17 with curl into `fetch/`. A plain curl of
analog.com failed (HTTP/2 stream reset, no content), so each Analog Devices
document is the Internet Archive's unmodified copy (`id_` URL) of the
analog.com URL. The decoders are the pinned copies at commit 71f4514.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT54.1 | Maxim DS2408 data sheet, "1-Wire 8-Channel Addressable Switch" (19-5702), 39 pages | https://web.archive.org/web/20261110012637id_/https://www.analog.com/media/en/technical-documentation/data-sheets/ds2408.pdf | a3ff6f43ff6573a3 (the PDF; the archive served it gzip-encoded, 6ffbab3055eeb5f9 as received) | 2026-12-17 |
| SKT54.2 | Maxim AN126, "1-Wire Communication Through Software" | https://web.archive.org/web/20261214043420id_/https://www.analog.com/en/resources/technical-articles/1wire-communication-through-software.html | 57ed62be22af5f02 | 2026-12-17 |
| SKT54.3 | Maxim AN27, "Understanding and Using Cyclic Redundancy Checks with Maxim 1-Wire and iButton Products" | https://web.archive.org/web/20260517143450id_/https://www.analog.com/en/resources/technical-articles/understanding-and-using-cyclic-redundancy-checks-with-maxim-1wire-and-ibutton-products.html | 128eee2df3b537d2 | 2026-12-17 |
| SKT54.4 | sigrok decoders at 71f4514: `onewire_link/pd.py`, `onewire_network/pd.py`, `ds2408/pd.py` | ~/.cache/keyer-sigrok/71f4514/ | 2ee6b9501aeb015e, b548b598c0bda4e0, fe2d5c5f6bf5c74b | pinned copy, read 2026-12-17 |

Not fetched: the Book of iButton Standards (AN937): no archived copy of
https://www.analog.com/media/en/technical-documentation/tech-articles/book-of-ibutton-standards.pdf
and analog.com refuses a plain curl. Nothing below depends on it.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT54.1 | The DS2408 family code is 0x29 | TASK ROM; judge FAMILY | SKT54.1 p.7, Figure 3 | "8-BIT FAMILY CODE (29h)" | verified |
| KT54.2 | ROM: 8-bit family code, 48-bit serial number, 8-bit CRC of the first 56 bits | TASK ROM; judge rom_bytes | SKT54.1 p.7 | "The next 48 bits are a unique serial number." | verified |
| KT54.3 | ROM CRC-8: X8+X5+X4+1, register cleared, family code's least significant bit first; sent true (not inverted) | TASK ROM; judge crc8 | SKT54.1 p.8 and p.27 | "The shift register bits are initialized to 0." / "received in the true (noninverted) form" | verified |
| KT54.4 | ROM bytes on the wire: family code first, CRC last ("read, LSB first") | TASK ROM; judge rom_int | SKT54.3 | "the 8-byte ROM is read, LSB first." | verified |
| KT54.5 | CRC-8 test vector: family 02, serial 00000001B81C gives CRC A2 | TASK ROM; judge self-check | SKT54.3 Example 2 | "A2 hex = CRC Value for [00000001B81C (Serial Number) + 02 (Family Code)]" | verified |
| KT54.6 | Each byte goes least significant bit first | TASK line; judge bits() | SKT54.2 Example 3 | "Loop to write each bit in the byte, LS-bit first" | verified |
| KT54.7 | ROM function commands: Read ROM 33h, Match ROM 55h, Skip ROM CCh | TASK transactions | SKT54.1 p.7, function table | "Read ROM 33h" "Match ROM 55h" "Skip ROM CCh" | verified |
| KT54.8 | After Match ROM, a device whose ROM differs waits for a reset pulse | TASK transactions | SKT54.1 p.20 | "All slaves that do not match the 64-bit ROM sequence will wait for a reset pulse." | verified |
| KT54.9 | Channel-Access Read F5h: PIO samples in an endless loop, an inverted CRC16 after 32 bytes, ended by a reset at any time | TASK transactions (n <= 8, so no CRC16) | SKT54.1 p.16 | "After 32 bytes of PIO pin status the DS2408 inserts an inverted CRC16" | verified |
| KT54.10 | tRSTL (reset low) 480 to 720 us (VPUP > 4.5 V), 660 to 720 us otherwise | judge T_RSTL = 680 us | SKT54.1 p.3 | "Reset-Low Time ... 480 ... 720" (table row) | verified |
| KT54.11 | tPDH 15 to 60 us; tPDL 60 to 240 us (VPUP > 4.5 V); master samples presence at tMSP 65 to 75 us | TASK presence; judge PDH, PDL, T_PRES_SAMPLE | SKT54.1 p.3 | "Presence-Detect High Time ... 15 ... 60" (table row) | verified |
| KT54.12 | tW0L 60 to 120 us; tW1L 5 to 15 us; the slave samples a write 15 to 60 us after the fall (tSLS) | TASK write slots | SKT54.1 p.3 | "Write Sample Time ... (Slave Sampling) tSLS ... 15 ... 60" (table row) | verified |
| KT54.13 | Read slot: master low tRL 5 to 15 us; a 0 from the slave is low 15 to 60 us (tSPD); master samples by tMSR = 15 us | TASK read slots; judge SPD | SKT54.1 p.3 | "Read-0 Low Time (Data From Slave) tSPD ... 15 ... 60" (table row) | verified |
| KT54.14 | DS2408 tSLOT at least 65 us (incl. tREC); tREC at least 5 us | judge T_SLOT = 70 us | SKT54.1 p.2, p.5 | "tSLOT (incl. tREC) ... 65us" | verified |
| KT54.15 | tRSTH at least tPDHmax + tPDLmax + tRECmin; 480 us in a mixed network | judge T_RSTH = 500 us | SKT54.1 p.24 | "tRSTH should be extended to a minimum of 480µs at standard speed" | verified |
| KT54.16 | Every slot starts with the master pulling the line low; to send 0 the slave starts pulling low during tRL; to send 1 it does not hold the line | TASK read slots | SKT54.1 p.25 and p.26 | "when responding with a 0, the DS2408 starts pulling the data line low" | verified |
| KT54.17 | The bus is open drain, wired-AND | TASK pins | SKT54.1 p.20 | "open drain will produce a wired-AND result" | verified |
| KT54.18 | AN126 standard-speed master: A 6, B 64, C 60, D 10, E 9, F 55, G 0, H 480, I 70, J 410 us | judge master timing | SKT54.2 Table 2 | "A Standard 6 ... B Standard 64 ... C Standard 60" (table) | verified |
| KT54.19 | Slave answers a reset: when the line rises it waits tPDH then pulls low for tPDL | TASK presence | SKT54.1 p.24 | "the DS2408 waits for tPDH and then transmits a Presence Pulse" | verified |
| KT54.20 | Decoder onewire_link: low < 15 us is a 1, < 120 us a 0, >= 480 us a reset, between them an error; next fall >= 60 us after a slot's fall; a fall within 480 us of the reset's release is a warning; presence must fall within 60 us of the release (at exactly 60 us it reads "Presence: false", tried), last 60 to 240 us; under 1 MHz sampling it warns | TASK decoder notes; judge PDH upper bound excluded | SKT54.4 onewire_link/pd.py | "if time < timing['LOWR']['max'][self.overdrive]:" | verified (code read, limits tried on the judge's waveform) |
| KT54.21 | Decoder ds2408: after F5h the first byte gets no annotation; each later byte is "PIO sample: 0xNN" | TASK decoder notes; judge expected() | SKT54.4 ds2408/pd.py | "if 2 == len(self.bytes): self.ss = ss" | verified (code read and tried) |
| KT54.22 | Decoder onewire_network: Read ROM and Match ROM take 64 bits, least significant first, shown as "ROM: 0x%016x"; Skip ROM goes straight to data; every transport byte is "Data: 0xNN" | judge expected() | SKT54.4 onewire_network/pd.py | "0xcc: ['Skip ROM'                  , 'TRANSPORT' ]," | verified |

## Tier 2 order T55: `pan1321` (Panasonic PAN1321 over uart)

Every source below was fetched with a plain curl on 2026-12-17 into `fetch/`.
www.panasonic.com answers a plain curl with 403 for both PDFs the decoder's
wiki page names, so the Internet Archive's unmodified copies (`id_` URLs) were
used. The PAN1321 data sheet (`Panasonic_PAN1321_Datasheet.pdf`) has no PDF
snapshot in the archive (only a "temporarily unavailable" HTML page), so it was
not obtained; the PAN1321 User's Manual (SKT55.2) covers what was needed from it.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT55.1 | Infineon eBMU (PMB 8753/2) SPP-AT User's Manual, Rev. 5.0, 2011-09-05: the PAN13x1 AT command set | https://web.archive.org/web/20130221204720id_/http://panasonic.com/industrial/includes/pdf/Panasonic_PAN13x1_AT_Command_Set.pdf (original: https://www.panasonic.com/industrial/includes/pdf/Panasonic_PAN13x1_AT_Command_Set.pdf, 403) | 2d77ad29d1e35c1c | fetched 2026-12-17 |
| SKT55.2 | Panasonic PAN1321-SPP (ENW89811K4CF) User's Manual, Hardware Description, Rev. 3.1, 2011-01-18 | https://web.archive.org/web/20130221220007id_/http://panasonic.com/industrial/includes/pdf/Users_Manual_PAN1321_V22.xx_Rev3.1.pdf (named in SKT55.4) | 360d69ba2d020c7e | fetched 2026-12-17 |
| SKT55.3 | Bluetooth SIG, Specification of the Bluetooth System v5.0, Vol 4 Part A (UART Transport Layer, "H4") | https://web.archive.org/web/20220618135527id_/https://www.bluetooth.org/DocMan/handlers/DownloadDoc.ashx?doc_id=421043&_g | 7571adf6421f5817 | fetched 2026-12-17 |
| SKT55.4 | sigrok-dumps `uart/panasonic_pan1321/README` (the decoder's reference captures) | https://raw.githubusercontent.com/sigrokproject/sigrok-dumps/master/uart/panasonic_pan1321/README | fb6f1b2caa6954ca | fetched 2026-12-17 |
| SKT55.5 | sigrok wiki, Protocol decoder:pan1321 (oldid 10719) | https://sigrok.org/wiki/Protocol_decoder:Pan1321 | 2689b624079328b2 | fetched 2026-12-17 |
| SKT55.6 | the pinned decoders `pan1321/pd.py` and `uart/pd.py`, libsigrokdecode at 71f4514 (`~/.cache/keyer-sigrok/71f4514/`) | local pinned copy (not fetched) | pan1321 2f622251f9ad7407, uart 67655f53162c531b | read 2026-12-17 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT55.1 | The PAN1321's UART runs at 115200 baud by default. | TASK.md rate; judge `BAUD` | SKT55.2 §3.1.1.1 | "The default baud rate is 115200 Baud." | verified |
| KT55.2 | At the 115200 setting the module's real rate is 115044 baud (-0.14 %). | TASK.md; judge `MODULE_BAUD` (the model's reply rate) | SKT55.2 Table 2 | "115200 115044 -0.14" | verified |
| KT55.3 | The PAN1321 UART is H4 compatible; RTS and CTS are its hardware flow control. | TASK.md pins (flow control not wired); report.md | SKT55.2 §3.1.1 | "compatible with standard UART H4 (4-wire)" | verified |
| KT55.4 | H4 (HCI UART transport): 8 data bits, no parity, 1 stop bit, RTS/CTS. | TASK.md framing; judge timing (stop bit) | SKT55.3 Vol 4 Part A §3, Table 3.1 | "Number of data bits: 8 ... no parity ... 1 stop bit" | verified |
| KT55.5 | The decoder's reference capture of a PAN1321 host is 115200 baud, 8n1. | TASK.md framing | SKT55.4 | "sends the init commands at 115200 baud, with 8n1 settings" | verified |
| KT55.6 | An AT command is `AT+<command>=<parameters separated by ','>` then carriage return, line feed. | TASK.md command; judge `command()` | SKT55.1 §4.1.1 | "AT+<command>=<parameter 1 (if required)>,<parameter 2 (if required)>" | verified |
| KT55.7 | `AT+JSDA=<length>,<data>` sends data; length is 3 decimal characters, 001 to the MTU, e.g. `AT+JSDA=010,1234567890`. | TASK.md command; judge `command()`, `rtl_case` message | SKT55.1 §4.1, §4.2 | "length parameter (3 characters / DEC base)"; "Value range: 001 to max .MTU size" | verified |
| KT55.8 | The module sends `ROK` at start-up (and after AT+JRES). | TASK.md sequence; judge model | SKT55.1 §4.3, §4.2 | "ROK Start up response" | verified |
| KT55.9 | The module answers AT+JSDA with `OK` once the packet is sent; the host waits for it before the next packet. | TASK.md ordering rule; judge `timing_problems` | SKT55.1 §4.7 | "The host shall wait for the acknowledgement before sending a new packet." | verified |
| KT55.10 | The host waits for a command to be terminated before sending a new one. | TASK.md ordering rule | SKT55.1 §4 | "The host shall wait for a command to be terminated before sending a new one." | verified |
| KT55.11 | `ERR=-2` means the command is not allowed now, e.g. send data when not connected. | TASK.md replies; judge `replies()` | SKT55.1 §4.1.2.1.2 | "ERR = -2; Command not allowed at present execution status" | verified |
| KT55.12 | The module does not distinguish upper and lower case (the decoder does: it needs `AT+JSDA`). | TASK.md (upper case required) | SKT55.1 §4.1; SKT55.6 | "eBMU does not distinguish between upper and lower cases." | verified |
| KT55.13 | JSDA data may be any byte value (binary). The decoder's comment says so; the manual says all host data is ASCII. | TASK.md data; judge `messages()` | SKT55.6 pan1321/pd.py (comment); against: SKT55.1 §4.1 | "Data can be ASCII or binary values (l bytes total)." | unverified |
| KT55.14 | The SPP MTU is at least 16 bytes (the judge's longest message). The manual says only that it is negotiated at connection. | TASK.md message length | SKT55.1 §4.2 (no value given) | "Maximum number of bytes for each packet is reported at connection confirmation" | unverified |
| KT55.15 | The decoder reads the host's commands on channel `tx` and the module's replies on `rx`, one line per CR LF; `ROK` is "Init", `OK` is "ACK", `ERR=x` is "ERR = x", JSDA is "Send n = hex bytes"; a ',' in JSDA data makes it raise. | TASK.md judge; judge `expected_texts`, `FORBIDDEN` | SKT55.6 pan1321/pd.py | "l, d = s[s.find('=') + 1:].split(',')" | verified |
| KT55.16 | UART lines idle high; a frame starts with a falling edge (start bit 0), LSB first by default. | TASK.md idle level | SKT55.6 uart/pd.py | "The startbit must be 0." | verified |
| KT55.17 | Commands and responses always end with `\r\n`; default rate 115200. | TASK.md command | SKT55.5 | "Commands and responses always end with \r\n." | verified |

### Judge choices (not facts)

- The model sends ROK 50 us after the run starts (a real module needs longer
  to boot; no figure was found) and each reply 100 to 300 us after the end of
  the command's LF (the real delay is the over-the-air transmission; no figure).
- TX bit edges within max(2 cycles, 1 % of a bit) of the nominal grid: no source
  gives the module's receive tolerance; the module itself is 0.14 % off.
- TX high within 10 us of the start; a command no earlier than 9 bit times
  (115044 baud) after the start edge of the LF that ends the reply before it.
- The third command gets `ERR=-2` (KT55.11) so a reply other than OK is seen.

## Tier 2 order T56: `ds1307` (Dallas DS1307 over i2c)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT56.1 | Maxim DS1307 data sheet, "64 x 8, Serial, I2C Real-Time Clock", 14 pages, last revision 3/15 | https://www.analog.com/media/en/technical-documentation/data-sheets/DS1307.pdf (the live URL gave no answer to a plain curl, an HTTP/2 stream error and then no response for two minutes; fetched as the Internet Archive's unmodified copy https://web.archive.org/web/20261204133314id_/https://www.analog.com/media/en/technical-documentation/data-sheets/ds1307.pdf) | c81233053aa1 | fetched 2026-12-17 |
| SKT56.2 | NXP UM10204, "I2C-bus specification and user manual", Rev. 7.0, 1 October 2021 | https://www.nxp.com/docs/en/user-guide/UM10204.pdf | dc91f00f6558 | fetched 2026-12-17 |
| SKT56.3 | sigrok decoder `i2c`, pd.py at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/i2c/pd.py (scripts/sigrok_decoders.sh) | b6899137fb5b | pinned copy, read 2026-12-17 |
| SKT56.4 | sigrok decoder `ds1307`, pd.py at the pinned commit 71f4514 (its docstring names no external reference) | ~/.cache/keyer-sigrok/71f4514/ds1307/pd.py | 562a3854003e | pinned copy, read 2026-12-17 |

Copies: `fetch/DS1307.pdf`, `fetch/UM10204.pdf` (text: `fetch/ds.txt`, `fetch/um.txt`, pdftotext -layout).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT56.1 | The DS1307's 7-bit address is 1101000 (0x68), followed by R/W: 0 write, 1 read. | TASK roles and rules; judge ADDR, expected() | SKT56.1 p.12 | "7-bit DS1307 address, which is 1101000, followed by the direction bit (R/W)" | verified |
| KT56.2 | The DS1307 runs in Standard mode only: SCL 0 to 100 kHz. | TASK rate; judge LOW_NS, HIGH_NS | SKT56.1 p.10, AC table | "The DS1307 operates in the standard mode (100kHz) only." | verified |
| KT56.3 | A write: address + W, ACK, a word address that sets the register pointer, then data bytes, each acknowledged by the DS1307; the pointer increments after each byte. | TASK shapes; judge schedule() | SKT56.1 p.12, Figure 4 | "the master transmits a word address to the DS1307. This sets the register pointer" | verified |
| KT56.4 | A read with a pointer: S, address + W, A, word address, A, Sr, address + R, A, data bytes, the last one not acknowledged, P. | TASK shapes; judge schedule() | SKT56.1 p.13, Figure 6 | "Figure 6. Data Read (Write Pointer, Then Read)—Slave Receive and Transmit" | verified |
| KT56.5 | The controller acknowledges every byte it reads but the last, which it does not; the target then leaves SDA high so the controller can STOP. | TASK rules (NACK) | SKT56.1 p.10 | "the slave must leave the data line HIGH" | verified |
| KT56.6 | Registers 00h to 07h hold seconds (bit 7 CH), minutes, hours (bit 6 12/24, bit 5 PM), day, date, month, year in BCD, and control; 08h to 3Fh are RAM; a multibyte access wraps from 3Fh to 00h. | TASK content; judge reg_value(), expected() | SKT56.1 p.7-8, Table 2 | "it wraps around to location 00h, the beginning of the clock space" | verified |
| KT56.7 | START: SDA falls while SCL is high. STOP: SDA rises while SCL is high. A repeated START is functionally a START. | TASK rules; judge schedule(), Master | SKT56.2 3.1.4 | "A HIGH to LOW transition on the SDA line while SCL is HIGH" | verified |
| KT56.8 | SDA may change only while SCL is low; it is stable during SCL high. Data are 8 bits, MSB first, each byte followed by an acknowledge clock. | TASK rules; judge check_timing() | SKT56.2 3.1.3, 3.1.5 | "can only change when the clock signal on the SCL line is LOW" | verified |
| KT56.9 | ACK: in the ninth clock the receiver pulls SDA low and holds it low through SCL high; SDA high there is NACK. | TASK rules; judge dev (ack) | SKT56.2 3.1.6 | "the receiver can pull the SDA line LOW and it remains stable LOW" | verified |
| KT56.10 | Bus outputs are open drain (wired AND) with pull-ups; both lines are high when the bus is free. The DS1307's SDA is open drain and its SCL is an input only. | TASK pins; judge Master (forbidden drive) | SKT56.2 3.1.1; SKT56.1 p.6 pin table | "output stages of devices connected to the bus must have an open-drain or open-collector" | verified |
| KT56.11 | DS1307 bus timing (minimum): tLOW 4.7 us, tHIGH 4.0 us, tHD:STA 4.0 us, tSU:STA 4.7 us, tSU:STO 4.7 us, tBUF 4.7 us, tSU:DAT 250 ns, tHD:DAT 0. | TASK controller timing; judge constants | SKT56.1 p.3, AC electrical characteristics | "LOW Period of SCL Clock tLOW 4.7 µs" | verified |
| KT56.12 | Standard mode: data valid time tVD;DAT and acknowledge valid time tVD;ACK, from SCL low to SDA output, at most 3.45 us. | TASK tolerance; judge T_VD_NS, check_timing() | SKT56.2 Table 11 and notes 10, 11 | "tVD;DAT = time for data signal from SCL LOW to SDA output" | verified |
| KT56.13 | sigrok's i2c reads a START on SDA falling with SCL high, samples each bit on SCL rising, and reads STOP on SDA rising with SCL high. | TASK (what the judge decodes); judge STACK | SKT56.3 decode() | "Wait for a START condition (S): SCL = high, SDA = falling." | verified |
| KT56.14 | sigrok's ds1307 decodes only address 0x68 and puts out a warning for any other; it decodes a read only after a write of the pointer and a repeated START; it prints the date and time at each STOP. | TASK (no foreign address in the decode run); judge expected(), with_foreign() kept out of decodes | SKT56.4 decode(), is_correct_chip() | "Ignoring non-DS1307 data (slave 0x%02X)" | verified |

## Tier 2 order T57: `arm_etmv3` (ARM ETMv3 trace over uart)

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT57.1 | ARM IHI 0014Q, Embedded Trace Macrocell Architecture Specification, ETMv1.0 to ETMv3.5 (Sept 2011), chapter 7 "ETMv3 Signal Protocol" | https://documentation-service.arm.com/static/5f90158b4966cd7c95fd5b5e | 8093a1e74509a30f | fetched 2026-12-17 (fetch/ihi0014q_etm_arch.pdf) |
| SKT57.2 | ARM DDI 0314H, CoreSight Components Technical Reference Manual, chapter 11 "Serial Wire Output" | https://documentation-service.arm.com/static/6101719d9ebe3a7dbd3a81ad | 8a6b92ee8ba0ffb6 | fetched 2026-12-18 (fetch/coresight_components_trm.pdf) |
| SKT57.3 | sigrok decoder `arm_etmv3/pd.py` at the pinned commit 71f4514 (its references: "ETMv3 Signal Protocol", ARM IHI0014Q, = SKT57.1) | ~/.cache/keyer-sigrok/71f4514/arm_etmv3/pd.py | f1ca4e46b555bb41 | read 2026-12-17 (pinned copy) |
| SKT57.4 | sigrok decoder `uart/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/uart/pd.py | 67655f53162c531b | read 2026-12-17 (pinned copy) |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT57.1 | SWO UART (NRZ) encoding: idle HIGH, a 10-bit frame of a logic 0 start bit, 8 data bits and a logic 1 stop bit; LOW is logic 0. | TASK.md line format; judge `model_edges`, `check_timing`, uart stack | SKT57.2 11.11.2, Table 11-12 | "Data is sent out in packets of ten bits, with start and stop bits" | verified |
| KT57.2 | Data bit D0 is sent first after the start bit (least significant bit first). | TASK.md; judge `model_edges` | SKT57.2 Figure 11-11 | "Start D0 D1 D2 D3 D4 D5 D6 D7 Stop" | verified |
| KT57.3 | The SWO bit rate is TRACECLKIN divided by (prescaler + 1), a 13-bit prescaler: the rate is not fixed by the standard. 115200 baud is the judge's choice. | TASK.md rate | SKT57.2 11.5.3 | "The actual division value ... is the value of this register plus one." | verified |
| KT57.4 | The SWO has its formatter fixed in bypass: the trace source's raw bytes are on the wire (no TPIU frames). | TASK.md role | SKT57.2 11.9 (FFCR) | "The SWO implements a configuration with the formatter in bypass" | verified |
| KT57.5 | ETMv3 headers: branch bCxxxxxx1, A-sync b00000000, I-sync b00001000, Trigger b00001100, Exception exit b01110110, Exception entry b01111110, P-header b1xxxxxx0. | TASK.md commands 1 to 7; judge `encode` | SKT57.1 Table 7-1 | "Exception entry b01111110 None Instruction" | verified |
| KT57.6 | A-sync: five or more 0x00 bytes followed by 0x80 (the sheet asks for exactly five). | TASK.md command 1 | SKT57.1 7.10.4 | "a sequence of five or more A-sync P-headers, b0000 0000, are output" | verified |
| KT57.7 | Normal I-sync: header 0x08, Context ID bytes (0 here), information byte `0 Reason[1:0] J NS AltISA Hyp 1`, then the 4-byte address, least significant byte first, bit 0 = Thumb bit; the address is never compressed. | TASK.md command 2 | SKT57.1 7.10.5, Figure 7-42 | "The instruction address is always four bytes and is not compressed." | verified |
| KT57.8 | I-sync reason codes: b00 periodic, b01 tracing enabled, b10 restarted after overflow, b11 exit from debug state. | TASK.md command 2 | SKT57.1 Table 7-21 | "b01 Tracing enabled." | verified |
| KT57.9 | Format 1 P-header (non cycle-accurate) b1NEEEE00: 0 to 15 E atoms then 0 or 1 N atom. Any split into P-headers that unpacks to the right atoms is permitted (the sheet fixes one). | TASK.md command 4 | SKT57.1 7.3.1, Table 7-2 | "Any P-headers that unpack to the correct set of P-header atoms is permitted" | verified |
| KT57.10 | Branch addresses are compressed against the last address output in a branch packet or an I-sync packet; only the low-order bits that changed are sent. | TASK.md command 3 | SKT57.1 7.3.5 (original scheme text) and Table 7-5 | "the last branch address that it has output in either a branch packet or an I-Sync packet" | verified |
| KT57.11 | Alternative encoding, Thumb, no exception: 1 byte `0 A[6:1] 1` when A[31:7] unchanged; 2 bytes `1 A[6:1] 1`, `00 A[12:7]` when A[31:13] unchanged; 3 bytes up to `00 A[19:14]` (A[31:20] unchanged); 4 bytes up to `00 A[26:21]` (A[31:27] unchanged); otherwise 5 bytes, the fifth `0 C 0 1 A[31:28]`. Middle bytes are `1 A[...7 bits]`. Compression is always applied when possible. | TASK.md command 3; judge `branch_len`, `branch_bytes` | SKT57.1 Figures 7-12 to 7-16, Table 7-8 | "address compression is always applied when it is possible to do so" | verified |
| KT57.12 | Alternative encoding with exception information: at least 2 address bytes; the final address byte has bits [7:6] = 01 (bit 6 of the fifth byte when 5 bytes); then Exception information byte 0 `C AltISA Can Exception[3:0] NS`, the only one needed when Exception[8:4] = 0. | TASK.md command 3 | SKT57.1 Figures 7-19 to 7-22, 7-25, Table 7-10 | "a final byte with bits [7:6] = b01, where bits [5:0] can hold address information" | verified |
| KT57.13 | ARMv7-M Exception[8:0] 1 to 15: IRQ1 to IRQ7, IRQ0 (8), UsageFault, NMI, SVC (0x00B), Debug Monitor, MemManage, PendSV, SysTick (0x00F). The decoder's names for 1 to 15 match. | TASK.md command 3; judge (names read from the decoder) | SKT57.1 Table 7-11 | "b0 0000 1011 (0x00B) SVC" | verified |
| KT57.14 | Decoder: a one-byte branch packet takes bit 6 from the packet ORed with bit 6 of the previous address (it fills from bit 6, not 7). When A[31:7] is unchanged and bit 6 goes from 1 to 0 the one-byte packet is misread; two bytes are read correctly. Checked with sigrok-cli 0.7.2: 0x080017dc then `3d` reads 0x080017fc. | TASK.md command 3 (the decoder's exception to KT57.11) | SKT57.3 `parse_branch_addr` | "addr \|= ref_addr & (0xFFFFFFFF << addr_bits)" | verified (pinned file, run) |
| KT57.15 | Decoder: a pause of more than 16 byte lengths (about 126 bit times of idle) between two bytes drops the packet in progress. Checked: 120 bit times decode, 140 do not. | TASK.md gap rules (why) | SKT57.3 `decode` | "if ss - self.prevsample > 16 * self.byte_len:" | verified (pinned file, run) |
| KT57.16 | Decoder: Exception[8:4] is read from the wrong bits of information byte 1 (exception 0x18 reads as IRQ0), so the judge sends only exceptions 1 to 15. | TASK.md command 3 (range); report.md | SKT57.3 `parse_exc_info` | "exc = ((excv >> 1) & 0x0F) \| ((excv >> 7) & 0x1F0)" | verified (pinned file, run) |
| KT57.17 | Decoder: a periodic I-sync whose address differs from the PC it has tracked gives a "WARN: Unexpected PC change" annotation; it advances the PC by 2 per atom in Thumb state. The judge's periodic I-syncs carry the tracked PC. | judge `messages` | SKT57.3 `handle_i_sync`, `instructions_executed` | "WARN: Unexpected PC change 0x%08x -> 0x%08x" | verified (pinned file) |
| KT57.18 | Decoder `uart` defaults: 8 data bits, no parity, 1 stop bit, LSB first, not inverted, sample point 50%; a low lasting a whole frame is a break. | judge decode stack | SKT57.4 options, `decode` | "{'id': 'stop_bits', 'desc': 'Stop bits', 'default': 1.0," | verified (pinned file) |

## Tier 2 order T58: `eeprom93xx` (93xx Microwire EEPROM over microwire)

Fetched 2026-12-18 with plain curl into `fetch/` (text extracted with
pdftotext into `fetch/st.txt`, `fetch/mc.txt`, `fetch/ti.txt`).

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT58.1 | STMicroelectronics DS1077 Rev 20 (Sept 2025), M93C86/76/66/56/46 MICROWIRE serial EEPROM datasheet (the decoder's named reference, "M93Cx6") | https://www.st.com/resource/en/datasheet/m93c46-w.pdf | 3432404b3a89 | 2026-12-18 |
| SKT58.2 | Microchip DS21795E, 93AA66A/B/C, 93LC66A/B/C, 93C66A/B/C 4K Microwire compatible serial EEPROM | https://ww1.microchip.com/downloads/en/DeviceDoc/21795E.pdf | 8d1b0da9c040 | 2026-12-18 |
| SKT58.3 | National Semiconductor AN-452, MICROWIRE Serial Interface (TI literature SNOA743) | https://www.ti.com/lit/an/snoa743/snoa743.pdf | 042b765879e4 | 2026-12-18 |
| SKT58.4 | libsigrokdecode `decoders/eeprom93xx/pd.py` at 71f4514 (byte-identical to the pinned copy) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/eeprom93xx/pd.py | 821b8eceeb59 | 2026-12-18 |
| SKT58.5 | libsigrokdecode `decoders/microwire/pd.py` at 71f4514 (byte-identical to the pinned copy) | https://raw.githubusercontent.com/sigrokproject/libsigrokdecode/71f4514/decoders/microwire/pd.py | 67c27eb62dce | 2026-12-18 |

Not fetched: the decoder's second reference, the Atmel AT93C56B/66B
datasheet (Microchip's copy at
ww1.microchip.com/downloads/en/DeviceDoc/Atmel-5193-SEEPROM-AT93C56B-66B-Datasheet.pdf
answers 403 to plain curl; the Internet Archive has no copy). Nothing below
rests on it.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT58.1 | CS high selects the device, CS low deselects it and resets its control logic | TASK role, judge `windows` | SKT58.2 3.1 | "A high level selects the device; a low level deselects the device" | verified |
| KT58.2 | Each instruction begins with a CS rise while SK is held low | TASK master timing, judge `timeline` | SKT58.1 5 | "rising edge on Chip Select Input (S) with Serial Clock (C) being held low" | verified |
| KT58.3 | The start bit is the first 1 on SI at an SK rise | TASK, judge `timeline` | SKT58.1 5 | "the first '1' read on Serial Data Input (D) during the rising edge" | verified |
| KT58.4 | x16 READ on the 93C66: start bit 1, opcode 10, address A7..A0 (8 bits), data D15..D0 out | TASK, judge `ADDR_BITS`, `STACK` | SKT58.2 Table 1-3; SKT58.1 Table 4 | "READ 1 10 A7 A6 A5 A4 A3 A2 A1 A0 — D15 – D0" | verified |
| KT58.5 | Opcode, address and data bits are clocked in on the SK rising edge; data out is clocked out on the rising edge | TASK, judge timing | SKT58.2 3.2 | "Opcodes, address and data bits are clocked in on the positive edge of CLK." | verified |
| KT58.6 | A dummy 0 precedes the word; the word goes out most significant bit first; output changes on the SK rise | TASK, judge `timing_problems` (dummy zero) | SKT58.1 5.1 | "A dummy 0 bit is output first, followed by the 8-bit byte or 16-bit word" | verified |
| KT58.7 | The dummy zero appears after A0 is clocked in (DO leaves High-Z under the A0 clock) | TASK, judge (dummy zero at A0's SK rise) | SKT58.2 Figure 2-7 | figure: DI "An ••• A0", DO "High-Z ... 0 Dx ••• D0" | verified (figure) |
| KT58.8 | Sequential read: while CS stays high further words follow with no dummy zero between them | TASK, judge (1 to 4 words per READ) | SKT58.1 5.1 | "the dummy 0 bit is not output between bytes (or words)" | verified |
| KT58.9 | TPD, SK rise to data out valid: at most 250 ns for 2.5 V <= VCC < 4.5 V (200 ns at 4.5 V and up; ST: 200 ns) | TASK, judge `TPD_NS` | SKT58.2 Table 1-2 A9 | row A9 (TPD, Data output delay time): "250 ns 2.5V VCC < 4.5V, CL = 100 pF" | verified |
| KT58.10 | TCZ, CS low to data out High-Z: at most 200 ns for 1.8 V <= VCC < 4.5 V (100 ns at 4.5 V and up; ST tSLQZ: 100 ns) | TASK, judge `TCZ_NS` | SKT58.2 Table 1-2 A10 | row A10 (TCZ, Data output disable time): "200 ns 1.8V VCC < 4.5V, (Note 1)" | verified |
| KT58.11 | Master limits for 2.5 V <= VCC < 5.5 V: FCLK at most 2 MHz, TCKH at least 250 ns, TCKL at least 200 ns; TCSS at least 100 ns (below 4.5 V); TCSL at least 250 ns; TDIS and TDIH at least 100 ns | TASK master timing, judge `plan` (all met with margin) | SKT58.2 Table 1-2 A1 to A8 | row A1 (FCLK, Clock frequency): "2 MHz 2.5V VCC < 5.5V" | verified |
| KT58.12 | DO is High-Z except while reading data or showing Ready/Busy | TASK (SO released), judge drive and level checks | SKT58.2 2.0 | "The DO pin is normally held in a High-Z state except when reading data" | verified |
| KT58.13 | Microwire: the slave takes SI on the rising edge of SK | TASK | SKT58.3 | "SI will be shifted in upon the rising edge of SK" | verified |
| KT58.14 | sigrok's microwire takes SI at each SK rise and SO at each SK fall; the first SK rise after CS rises must carry SI = 1 (else "Start bit not high" or a status check); the last bit ends only when CS falls with SK low | TASK (what the decoder reads), judge | SKT58.5 | "Because the slave changes SO on clock rising edge we sample on the falling edge." | verified (source) |
| KT58.15 | sigrok's eeprom93xx options addresssize (default 8) and wordsize (default 16); a READ shows "Read word", "Address: 0x....", one "Data: 0x...." per whole word, and "Not enough word bits" for a partial one | TASK, judge `STACK`, `decoded` | SKT58.4 | "{'id': 'addresssize', 'desc': 'Address size', 'default': 8}" | verified (source) |

Choice, not a fact: the judge applies the 2.5 V to 4.5 V columns of SKT58.2
(a 3.3 V system) for TPD and TCZ, the looser of the published limits;
the 4.5 V and ST figures (TPD 200 ns, TCZ 100 ns) are not used.

## Tier 2 order T59: `mlx90614` (Melexis MLX90614 over i2c)

Fetched with curl on 2026-12-18 into `fetch/` (the PDFs, with `pdftotext
-layout` copies beside them). The decoder sources are the pinned files in
`~/.cache/keyer-sigrok/71f4514/`, read the same day.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT59.1 | Melexis MLX90614 datasheet, "Datasheet Rev 021 - 02-Jun-2026", 58 pages | https://www.melexis.com/-/media/files/documents/datasheets/mlx90614-datasheet-melexis.pdf | 5baade0b66aac94e | fetched 2026-12-18 |
| SKT59.2 | System Management Bus (SMBus) Specification Version 3.1, 19 Mar 2018 | http://smbus.org/specs/SMBus_3_1_20180319.pdf | ae22a791184fdd64 | fetched 2026-12-18 |
| SKT59.3 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021 | https://www.nxp.com/docs/en/user-guide/UM10204.pdf | dc91f00f65584e06 | fetched 2026-12-18 |
| SKT59.4 | sigrok decoder `mlx90614/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/mlx90614/pd.py | 324bbedfaf45466f | read 2026-12-18 (pinned copy) |
| SKT59.5 | sigrok decoder `i2c/pd.py` at the pinned commit 71f4514 | ~/.cache/keyer-sigrok/71f4514/i2c/pd.py | b6899137fb5b5054 | read 2026-12-18 (pinned copy) |

The decoder names no reference document. The sigrok wiki page
`https://sigrok.org/wiki/Protocol_decoder:Mlx90614` returned 404 and was
not used.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT59.1 | The MLX90614's SMBus clock is 10 to 100 kHz; the SMBus 100 kHz class allows the same range. | TASK.md T1; judge PERIOD_MIN | SKT59.1 table 5 and 4.1.4.3.12; SKT59.2 table 2 | "SMBus clock frequency FSMBus 10 100 kHz" | verified |
| KT59.2 | In SMBus mode the MLX90614's SDA is an open-drain output; I2C lines have pull-ups, are both high when the bus is free, and every output is open drain (wired-AND). | TASK.md pins, E1; judge Device monitor | SKT59.1 4.1.4; SKT59.3 3.1.1 | "In SMBus mode SDA is forced to open drain NMOS I/O" / "When the bus is free, both lines are HIGH." | verified |
| KT59.3 | The factory default slave address is 0x5A (0xB4 with the write bit). | TASK.md frame; judge ADDR | SKT59.1 table 5, figure 6 | "Slave address SA 5A hex" | verified |
| KT59.4 | Command 0x07 reads RAM address 0x07, TOBJ1 (object temperature 1); RAM commands are 000x xxxx. | TASK.md frame; judge CMD | SKT59.1 table 14, table 15 | "TOBJ1 0x07 Yes" | verified |
| KT59.5 | The datasheet's read word example: B4, 07, Sr, B5, D2, 3A, PEC 30; the device answers after an address byte with the read bit. | TASK.md PEC test vector; rtl_case reading 0x3AD2; report.md | SKT59.1 figure 6 | "read RAM = 0x07, result = 0x3AD2, PEC = 0x30" (figure 6 caption) | verified |
| KT59.6 | The PEC is a CRC-8 with polynomial x^8 + x^2 + x + 1 over every byte (address, command, data) in bit order, MSB first, without the S, Sr, P and acknowledge bits. With initial value 0 and no final inversion it reproduces all three datasheet examples (PEC 0x30, 0x48, 0xE8). | TASK.md frame; judge pec() | SKT59.1 4.1.4.3.1, figures 6 to 8; SKT59.2 6.4.1.3 | "The PEC is a CRC-8 with polynomial X8+X2+X1+1." | verified (the initial value from the three examples, not stated in words) |
| KT59.7 | SMBus 100 kHz class: tBUF >= 4.7 us, tHD:STA >= 4.0 us, tSU:STA >= 4.7 us, tSU:STO >= 4.0 us, tSU:DAT >= 250 ns, tLOW >= 4.7 us, tHIGH 4.0 to 50 us. | TASK.md T2 to T8; judge constants | SKT59.2 table 2 | "tHIGH Clock high period 4.0 50" | verified |
| KT59.8 | SDA changes only while SCL is low, at least 300 ns after SCL falls; data is sampled on SCL's rising edge; bytes go MSB first; the receiver acknowledges by pulling SDA low in the ninth clock. | TASK.md T8, frame; judge T_HD_DAT | SKT59.1 4.1.4.3.4, 4.1.4.3.5; SKT59.3 3.1.3 | "must be changed when SCL is low (min 300ns after the falling edge" | verified |
| KT59.9 | A temperature register holds kelvin in units of 0.02 K; the MSb of a linearised temperature is an error flag. | TASK.md host interface | SKT59.1 4.1.8.1 (Ta formula; To likewise) | "Ta [°K] = Tareg * 0.02 or 0.02°K / LSB" | verified |
| KT59.10 | The `mlx90614` decoder waits for a repeated START, then an ADDRESS WRITE, then takes two DATA WRITE bytes (low first) and on a third DATA WRITE shows `Temperature: %3.2f K` of value*0.02 and `Temperature: %3.2f °C` of that minus 273.15; anything else in between is skipped. | TASK.md frame, "Why this frame"; judge expected() | SKT59.4 decode() | "kelvin = (self.data[0] \| (self.data[1] << 8)) * 0.02" | verified (pinned source) |
| KT59.11 | The `i2c` decoder calls a START after an earlier START with no STOP between a repeated START, takes the R/W bit from the first address byte (1 = read), labels later bytes DATA WRITE or DATA READ by that bit, reads every bit at SCL's rising edge, and the ninth as ACK (0) or NACK (1). START is SDA falling and STOP SDA rising while SCL is high. | TASK.md frame, E2; judge expected() | SKT59.5 handle_start, handle_address_or_data, get_ack, decode | "read_bit = bool(addr_byte & 1)" | verified (pinned source) |
| KT59.12 | The MLX90614 pulls SDA low for its acknowledge within 2.5 us of the eighth SCL fall and releases it within 1.5 us of the ninth. | TASK.md device model; judge Device | SKT59.1 4.1.4.3.12 | "will force PWM / SDA low to acknowledge the last received byte – not more than 2.5μs" | verified |
| KT59.13 | On a NACK the master should stop and repeat the message. | report.md (Keyer does not; the judge's rule E3) | SKT59.1 4.1.4.3.1 | "In case the SD NACKs one of the bytes, the MD should stop" | verified |
| KT59.14 | The I2C data line is stable while the clock is high; it changes only while SCL is low. | TASK.md T8, T9 | SKT59.3 3.1.3 | "The data on the SDA line must be stable during the HIGH period" | verified |

No fact used is unverified.

## Tier 2 order T60: `amulet_ascii` (Amulet LCD ASCII over uart)

All fetched 2026-12-21 with plain curl (no header changed) into `fetch/`. The sha256 prefix is of the
file as fetched.

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SKT60.1 | Amulet Technologies, Easy GUI help, "ASCII Protocol / Easy GUI Communication Protocol" (Amulet HTMLCompiler, (c) 2000-2004 Amulet Technologies, LLC), an unmodified copy hosted by MIT 6.115 | http://ee6115.mit.edu/amulet/Protocol.htm | 0c0fe6ce546fa41a | fetched 2026-12-21 |
| SKT60.2 | Table 1 of SKT60.1 (message formats, an image) | http://ee6115.mit.edu/amulet/Images/Byte1.gif | 681a979d41409912 | fetched 2026-12-21 |
| SKT60.3 | Amulet Technologies, "Amulet FAQs" (their own site) | https://amulettechnologies.com/amulet-faqs/ | 517fc0b3bbd3784a | fetched 2026-12-21 |
| SKT60.4 | Amulet Technologies, Easy GUI help, "Internal RAM" (same copy as SKT60.1) | http://ee6115.mit.edu/amulet/internalRAM.htm | 3cb806cf7f05639f | fetched 2026-12-21 |
| SKT60.5 | Texas Instruments TL16C550C asynchronous communications element, SLLS177I, revised March 2021 | https://www.ti.com/lit/ds/symlink/tl16c550c.pdf | 3ef2d68733a8599c | fetched 2026-12-21 |

Not used: Amulet's application notes on mouser.lt (`tn-001-0115amuletuartoverviewreva.pdf`,
`implementingamuletcommunication.pdf`) closed the connection to plain curl (HTTP/2 INTERNAL_ERROR,
a bot check): skipped. The Internet Archive answered 503 "Temporarily Offline" for every Wayback and
CDX request this session. amulettechnologies.com no longer serves its help pages (404); its FAQ says
the protocol document ships inside GEMstudio. sigrok's wiki has no page for this decoder. The
decoder's files cite no document.

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT60.1 | 9600/19200/57600/115200 baud, no parity, 8 data bits, 1 stop bit; default 115200 | TASK rate, `BAUD`, uart options | SKT60.1 | "The default baud rate is 115,200 bps." | verified |
| KT60.2 | The external processor may send a valid message at any time; the display is then the slave | TASK role | SKT60.1 | "it can send a valid Amulet message to the Amulet Easy GUI at any time" | verified |
| KT60.3 | Half duplex: the slave answers only after the master has finished its message | TASK T4, `timing_problems` T4, `Display` | SKT60.1 | "half-duplex, meaning the slave should not respond until the master is done sending" | verified |
| KT60.4 | To Set commands the display answers with the response byte and an echo; SlaveAckRsp: ACK 0xF0 only | TASK answers, `answer`, `Display` | SKT60.1 | "responds back with the corresponding response byte followed by an echo of all the bytes" | verified |
| KT60.4b | (same row, SlaveAckRsp) | as KT60.4 | SKT60.1 | "it will only respond with an ACK (0xF0)" | verified |
| KT60.5 | Data are sent as ASCII hex, two bytes per data byte, high nibble first | TASK wire, `command` | SKT60.1 | "two bytes must be sent out for every byte of data to be transmitted" | verified |
| KT60.6 | Body characters: '0'-'9' and upper-case 'A'-'F' (0x41-0x46) | TASK hex, `HEX`, `Display` | SKT60.1 | "ASCII 0-9 (0x31-0x39), and A-F (0x41-0x46)" (0x31 is the page's typo for 0x30) | verified |
| KT60.7 | Formats: D5 var hi, var lo, value hi, lo; D6 var hi, lo, MS byte hi, lo, LS byte hi, lo; D7 var hi, lo, ASCII chars, 0x00; answers E5/E6/E7 with the same bytes | TASK host interface, `command`, `answer` | SKT60.2 | "Amulet Set String Variable 0xD7 Variable Hi Nibble Variable Lo Nibble ASCII char ... 0x00" | verified |
| KT60.8 | Response opcodes: D5 to E5, D6 to E6, D7 to E7 | TASK, `answer`, `NAMES` | SKT60.1 (Table 4) | "0xD5 0xE5 Set byte variable" | verified |
| KT60.9 | String characters 0x20-0x7E; 199 string variables (0-198) of 18 characters plus null | TASK strings (1 to 18 chars, variable 0 to 198), `script` | SKT60.1, SKT60.4 | "199 different 18-character null terminated string variables" | verified; SKT60.1 says "199 19-character string variables": the judge uses at most 18 |
| KT60.9b | (characters) | as KT60.9 | SKT60.1 | "More specifically, the lower ASCII range of 0x20-0x7E." | verified |
| KT60.10 | Variable numbers 0 to 0xFF | TASK host interface, `script` | SKT60.1 | "The valid range of variables and Remote Procedure Calls is 0-0xFF." | verified |
| KT60.11 | The display's interbyte delay is usually about 120 us | TASK display gaps 0 to 120 us, `GAP_NS` | SKT60.1 | "the interbyte delay will usually be around 120us" | verified (the 0 to 120 us spread is the judge's choice) |
| KT60.12 | Example: D5 30 30 46 46 answered E5 30 30 46 46 | TASK, `script` (first message) | SKT60.3 | "the default is to echo the data with a reply opcode of 0xE5" | verified |
| KT60.13 | The serial output idles at the marking (high) level | TASK line, T1 | SKT60.5 | "SOUT is set to the marking (high) level as a result of master reset." | verified |
| KT60.14 | Bit 0 (LSB) is sent first | TASK line | SKT60.5 | "It is the first bit serially transmitted or received." | verified |
| KT60.15 | A character is start bit, 8 data bits, stop bit | TASK T3, `timing_problems` | SKT60.5 | "(start bit, 8 data bits, stop bit)" | verified |
| KT60.16 | The stop bit is 1 | TASK T3 | SKT60.5 | "received character didnot have a valid (set) stop bit" | verified |
| KT60.17 | The start bit is 0 | TASK line | none fetched (sigrok `uart` pd.py: "The startbit must be 0.") | - | unverified (TASK.md says so) |
| KT60.18 | The display does not answer an invalid message | TASK display, `Display.byte` | SKT60.1 | "If the message is not a valid Amulet message, the Amulet will not respond." | verified |
| KT60.19 | A command byte always starts a message; it never appears in a body | `Display.byte` (restart on a command byte) | SKT60.1 | "These eight MSOM bytes ALWAYS signify the start of a message" | verified |
| KT60.20 | The display's port is RS-232 | report.md (doubts): Keyer drives logic level, idle high | SKT60.1 | "The external processor must be capable of RS-232 serial communications." | verified; the logic-level line is the judge's choice |

Judge's choices (no source): bit grid tolerance T/50 (T2, T3); DIN high by cycle 64 (T1); the
display's answer 20 to 300 us after the command; ACK on messages 2 and 7; run lengths.

## Tier 2 order T50, mode 3: `spiflash_m3` (SPI flash over the serializer's SPI master, F-013 4)

No new fetch. `fetch/` holds copies (cp, 2026-12-21) of the first version's
fetched datasheet and its text (`/Users/ahanshah/keyer-factory/t2-50-spiflash/judge/fetch/`,
fetched with plain curl on 2026-12-17); the sha256 below was checked on the copy.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT50.1 | Macronix MX25L1605D / MX25L3205D / MX25L6405D datasheet, REV. 1.5, Apr. 29, 2009 (P/N PM1290), the Internet Archive's unmodified copy (see the first version's facts.md for why not the decoder's own URL) | http://web.archive.org/web/20131012153959id_/http://www.macronix.com/QuickPlace/hq/PageLibrary4825740B00298A3B.nsf/h_Index/3F21BAC2E121E17848257639003A3146/$File/MX25L1605D,%203V,%2016Mb,%20v1.5.pdf | 2f3568c123158d4e | fetched 2026-12-17 (first version) |
| SKT50.2 | Winbond W25Q80DV/DQ datasheet, revision H (first version; used here only through KT50.3, KT50.11, KT50.16) | https://www.winbond.com/resource-files/w25q80dv%20dl_revh_10022015.pdf | f82eb5b993d59510 | fetched 2026-12-17 (first version) |
| SKT50.3 | sigrok decoders `spi` and `spiflash` at the pinned commit 71f4514, read, not fetched | (pinned) | - | pinned |
| SKT50.4 | `docs/SPI_MODE3.md` (repository; the writer's manual page for mode 3) | (repository) | - | repository, not an outside source |

### Facts

KT50.1 to KT50.19 are the first version's rows, unchanged (its facts.md has
their quotes); this version uses KT50.1 to KT50.16 and KT50.19 at the same
places, with the pins and the limits changed as TASK.md says. New rows:

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT50.13 (again) | tCH and tCL >= 5.5 ns at fC = 86 MHz, >= 13 ns at fR = 33 MHz | TASK.md S; `sck_report` (13 ns in READ frames, 5.5 ns in the others) | SKT50.1 p.31 | "fc=86MHz 5.5 ... fR=33MHz 13" (tCH, tCL rows) | verified |
| KT50.15 (again) | tCLQV, SO valid after SCK low, is at most 8 ns for the 16 Mb part (3.0-3.6 V) | TASK.md KT50.15/21, T8; `FlashModel` (`TCLQV_NS`, `miso_delay`) | SKT50.1 p.31 | "Clock Low to Output Valid ... 32Mb/ 16Mb 3.0V-3.6V 8 ns" | verified |
| KT50.21 | tCLQX, the output hold after SCK low, is 0 ns minimum: the old bit may go at once | TASK.md KT50.15/21; `FlashModel` (the wrong bit until the new one is valid) | SKT50.1 p.31 | "tCLQX tHO Output Hold Time 0 ns" | verified |
| KT50.22 | fC (FAST_READ, PP, SE, BE, CE, DP, RES, RDP, WREN, WRDI, RDID, RDSR, WRSR) is 10 kHz to 86 MHz at 15 pF, 66 MHz at 30 pF; the judge takes 66 MHz | TASK.md KT50.12/13/22 and S; `sck_report` (`FC_HZ`) | SKT50.1 p.31 | "fSCLK fC FAST_READ, PP, SE, BE, CE, DP, RES,RDP ... WREN, WRDI, RDID, RDSR, WRSR" | verified (the table's layout splits the list over two lines; 66 MHz is the lower of its two figures) |
| KT50.23 | Mode 3 pin set 2 is SCK uio4, MOSI uio5, MISO ui5; SCK = clock / (2 T); the pad round trip is about 10 ns, an estimate | TASK.md pins, rate, KT50.15/21; `PAD_NS`, `miso_delay` | SKT50.4 sections 2, 3 | "less the slave's clock-to-output time and the pad round trip (about 10 ns" | repository estimate (not an outside fact; SPI_MODE3.md calls it an estimate) |
| KT50.24 | The bench analyser records at 1 MS/s, so the RTL and bench case runs SCK at 250 kHz | `rtl_case` | the task brief | - | brief |

## Tier 2 order T7, mode 3: `sdcard_spi_m3` (SD card in SPI mode over the serializer's SPI master, F-013 4)

No source was fetched in this session (brief: the SD Association's site asks for terms, which this project does
not accept; archive copies are not cited). Every protocol fact the sheet uses is an existing row of
`docs/FACTS_PROTOCOLS.md`, section "Tier 2 order T7: `sdcard_spi`", used as it stands, with its status:

| Id | Used here at | Status (as in FACTS_PROTOCOLS) |
|---|---|---|
| KT7.1 | role; TASK.md first line | verified |
| KT7.2 | TASK.md wire 2; `analyse` whole bytes | verified |
| KT7.3 | TASK.md wire 3; `crc7`, `remainder` | verified |
| KT7.4 | TASK.md wire 3; `token`; `selfcheck_crc` | verified for the format and CMD0; the CMD17 example CRC7s *unverified* |
| KT7.5 | `Card` (R1 bit 3) | verified (CMD8 part *unverified*, unused) |
| KT7.6 | TASK.md wire 4; `Card`; outbox; R1 bit 0 = idle | verified |
| KT7.7 | TASK.md wire 5 | verified |
| KT7.8 | TASK.md wire 5; `crc16` | verified |
| KT7.9 | TASK.md wire 5; `Card` 0xE5/0xEB | verified |
| KT7.10 | TASK.md wire 5; `Card` busy 1-4 bytes | verified |
| KT7.11 | SPI mode 0; `STACK` cpol=0 cpha=0; `CardLine` | partly verified (edge read from a drawing) |
| KT7.12 | TASK.md wire 4, 5; `Card` NCR 1-8; `analyse` NWR | verified |
| KT7.13 | TASK.md clocks: fOD 100-400 kHz, fPP 0-25 MHz; `FOD_HZ`, `FPP_HZ` | verified |
| KT7.14 | TASK.md wire 1; `analyse` power-up | verified for 74 clocks; CS high during them *unverified* |
| KT7.15 | TASK.md wire 6 | verified |
| KT7.16 | TASK.md wire 2 | verified |
| KT7.17 | `session` commands | verified |
| KT7.18 | decoder limits (TASK.md "What the judge does") | verified by reading and by running |

### New rows

#### Sources

| Id | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SKT7m3.1 | Keyer's manual page for serializer mode 3, `docs/SPI_MODE3.md` (from SEMANTICS 15.8, version 0.11) | repository file (branch `fw`) | 478f27a3a5d3f741 | read 2026-12-21 (local, not fetched) |
| SKT7m3.2 | Keyer's golden model `tools/keyersim.py`, class `Serializer` and `Machine._ser_spi_miso`/`_ser_spi_tx` (read only for the monitor's state names) | repository file (branch `fw`) | 0afa99ab1b52478b | read 2026-12-21 (local) |
| SKT7.5 | (existing) pinned sigrok decoders `sdcard_spi/pd.py`, `spi/pd.py` | ~/.cache/keyer-sigrok/71f4514/ | d3aeca898c6f8755, ef9cac5098404dc1 | re-read 2026-12-21, hashes match |

#### Facts

| Id | Fact | Used at | Source | Quote (at most 15 words) | Status |
|---|---|---|---|---|---|
| KT7m3.1 | The card's output delay (SCK fall to new DataOut bit): at most 14 ns in data transfer, 50 ns in identification (default speed). | TASK.md MISO timing; `TODLY_PP_NS`, `TODLY_ID_NS`; `CardLine` | none fetched (the SD Physical Layer specification's bus timing table, from memory) | (none) | *unverified*: from memory; no fetched source in the repository gives it (the SanDisk manual SKT7.3 copy was not re-read in this session) |
| KT7m3.2 | MISO's pad round trip is about 10 ns, an estimate. | TASK.md MISO timing; `PAD_NS` | SKT7m3.1 §3 | "less the slave's clock-to-output time and the pad round trip (about 10 ns, an estimate)" | the manual's own estimate (not a measured figure) |
| KT7m3.3 | The rule derived from KT7m3.1, KT7m3.2 and SPI mode 0 (bit valid at the rise, KT7.11): every SCK low phase before a rise inside a transaction >= D = ceil((tODLY + 10 ns) x clk). | TASK.md MISO timing; `analyse`; `probe_run` | derived | - | follows the *unverified* KT7m3.1 |
| KT7m3.4 | Keyer takes a received bit about 2T - 1 cycles after the slave's shift edge reaches it; T >= 2 leaves at least three cycles. | TASK.md MISO timing (remark); report | SKT7m3.1 §3 | "A received bit is taken from MISO about 2 T - 1 cycles after" | verified on the golden model by the judge's probe: at T = 2 an R1 reads right for D <= 3 and wrong for D = 4 |
| KT7m3.5 | Mode 3 configuration and pins: bits 1:0 = 3, bit 2 cpol, bit 3 cpha, bit 5 msb, bits 7:6 k; pin set 2 is SCK uio4, MOSI uio5, MISO ui5; e.g. 0xB3; status bit 1 transmitter busy; only a 512-word tile. | TASK.md pins; `SerMonitor`; `PROBE` | SKT7m3.1 §1, §2, §5 | "Example: SPI mode 0, MSB first, receive on, pin set k = 2:" | verified (manual) and run on the golden model |
| KT7m3.6 | SCK = clock / (2 T), T the owner's `SETT` period; change `SETT` only between frames. | TASK.md rules and clocks; `period` | SKT7m3.1 §3 | "Change `SETT` only between frames (after `SERWT`), never while a byte is moving." | verified (manual) |
| KT7m3.7 | R1 bit 0 is "in idle state"; ACMD41 starts the card's initialisation. The sheet's phase boundary (identification until the first R1 with bit 0 clear) and the card model's leaving idle at the k-th ACMD41 rest on this. | TASK.md clocks; `Card`; `analyse` boundary | SKT7.5 sdcard_spi/pd.py | "Card is %sin idle state"; "activate the card init process" | verified for the bit's meaning (decoder); the card leaving idle after one or more ACMD41 is the judge's model (the SD specification was not fetched) |
| KT7m3.8 | The engine writes MOSI with SCK's trailing edge and the first bit one half period before the first SCK edge (cpha = 0), so MOSI changes only while SCK is low, T before the rise. | TASK.md other timing; `analyse` MOSI | SKT7m3.1 §4 | "With cpha = 0 the first bit appears on MOSI at the tick that starts the frame" | verified (manual and golden model) |

## Tier 2 order T4, mode 3: `nrf24l01_m3` (nRF24L01+ over the serializer's SPI master, F-013 4)

Nothing was fetched for this version (the brief: the nRF24L01+ product specification is already the
verified source SKT4.1). The sheet and the judge use the T4 facts as they stand in
`docs/FACTS_PROTOCOLS.md` ("Tier 2 order T4: `nrf24l01`"): KT4.1 (SCK 0 to 10 MHz), KT4.2, KT4.3,
KT4.4, KT4.5, KT4.6 (Table 22: Tch, Tcl 40 ns; Tdc, Tdh, Tcc, Tcch 2 ns; Tcwh 50 ns; Tcsd 38 ns,
Tcd 55 ns, Tcdz 38 ns), KT4.7 (SPI mode 0), KT4.8, KT4.9, KT4.10, KT4.11, KT4.12, KT4.13, KT4.14,
KT4.15, KT4.16, KT4.18, KT4.19, KT4.20 and KT4.21 (the judge's IRQ delays, a model choice). The rows
below are only what that section lacks; both quote local copies read on 2026-12-21.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKT4m3.1 | Keyer repository, `docs/SPI_MODE3.md` (serializer mode 3, the writers' manual page; written from SEMANTICS 15.8, version 0.11) | REPO/docs/SPI_MODE3.md (branch `fw`) | 478f27a3a5d3f741 | read 2026-12-21 (repository file, not an outside source) |
| SKT4.5 | sigrok decoder `spi/pd.py`, pinned commit 71f4514 (already a T4 source) | ~/.cache/keyer-sigrok/71f4514/spi/pd.py | ef9cac5098404dc1 | read 2026-12-21 |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KT4m3.1 | Keyer's pad round trip (SCK out through its pad, MISO back through its input pad) is about 10 ns; with Tcd 55 ns (KT4.6) the radio's new MISO bit reaches Keyer 65 ns after SCK falls, and its first bit 48 ns after CSN falls (Tcsd 38 ns + 10 ns). | TASK "Speed and the MISO rule", Timing 2 and 3; judge PAD_NS, MISO_NS, LEAD_NS, RadioPins delays | SKT4m3.1 section 3 | "the pad round trip (about 10 ns, an estimate)" | unverified (the repository's own estimate, not a measured or PDK figure) |
| KT4m3.2 | The spi decoder takes MISO and MOSI from the same sample at which it finds SCK's edge, so a MISO change recorded at SCK's rise is read as the new bit, and one recorded a sample later as the old. The judge therefore decodes MISO from the radio model's own record (the cycle the chip sees each change), not from proto_judge.Rig's trace, which writes a model's input one cycle late: at T = 4 that trace makes sigrok read STATUS 07 for 0E. | judge `RadioPins.miso_edges`, `miso_shift_problems`; report.md | SKT4.5 (decode(), find_clk_edge()) | "(clk, miso, mosi, cs) = self.wait(wait_cond)" | verified (read; observed with the judge's own program, 2026-12-21) |
| KT4m3.3 | Serializer mode 3 (Keyer's own spec, not an outside fact): SCK = clock / (2 T), T the owner's SETT period; pin set k = 2 is SCK uio4, MOSI uio5, MISO ui5; SERCFG bits 1:0 mode, 2 cpol, 3 cpha, 4 rxen, 5 msb, 7:6 k; SERST bit 1 transmitter busy; MISO is taken about 2 T - 1 cycles after the slave's shift edge; mode 3 exists only in a 512-word tile (tile 0). | TASK Pins, Speed, Timing 5; judge SER_CFG_WANT, SerTap, MAX_WORDS | SKT4m3.1 sections 1 to 5 | "SCK = clock / (2 T)" | repository spec (SEMANTICS 15.8 wins) |

## Upstream drafts (F-011 d, `docs/upstream/sigrok/`)

Facts the upstream drafts use beyond the rows above. Fetched with plain
curl on 2026-12-18.

| Id | Fact | Used in | Source | Quote | Status |
|---|---|---|---|---|---|
| UP1 | MCP23017 with IOCON.BANK = 1: port A registers at 00h to 0Ah (IOCON 05h), port B at 10h to 1Ah, IODIRB at 10h (IOCON 15h) | docs/upstream/sigrok/mcp230xx.md | SKT41.1 (fetched again 2026-12-18, the same sha256 `14159c6f…`), Table 3-4 | "TABLE 3-4: CONTROL REGISTER SUMMARY (IOCON.BANK = 1)" ... "IODIRB 10" | verified |
| UP2 | A TAP in Exit1-DR, Pause-DR or Exit2-DR does not shift: the selected data registers retain their state (the IR states the same). | `docs/upstream/sigrok/jtag.md` | SKT26.1 (MD00249 rev. 02.03) 8.4.2.7 to 8.4.2.9, the same copy refetched 2026-12-18 (sha256 f66899afe68c5395, as SKT26.1) | "The Pause_DR state allows the controller to temporarily halt the shifting of data through the test data register" | verified |
| UP3 | Address 0000 000 is the general call address, which addresses every device connected to the I2C bus at once | `docs/upstream/sigrok/ltc26x7.md` | NXP UM10204 rev. 7.0 (1 October 2021) 3.1.13, https://www.nxp.com/docs/en/user-guide/UM10204.pdf, the copy the T49 judge writer fetched in this session (sha256 dc91f00f65584e06) | "The general call address is for addressing every device connected to the I2C-bus at the same time." | verified |
| UP4 | The JTAG-DP ABORT scan chain is 35 bits written from TDI: bits 34:3 are ABORT[31:0], bits 2:0 A[3:2] and RnW; DAPABORT is ABORT bit 0 (scan bit 3); in DPv0 the debugger scans 0x000000008 | `docs/upstream/sigrok/jtag_stm32.md` | Arm IHI 0031C (ADIv5) 3.4.4 and Figure 3-8, 2.3 ABORT; SKT48.3, the copy the T48 judge writer fetched in this session (sha256 614846b51a5c) | "the debugger must scan the value 0x000000008 into this scan chain" | verified |
| UP5 | LTC2607/LTC2617/LTC2627 command codes 0000 (write input), 0001 (update), 0011 (write and update), 0100 (power down), 1111 (no operation); address codes 0000 (DAC A), 0001 (DAC B), 1111 (all); other codes are reserved | `docs/upstream/sigrok/ltc26x7.md` | LTC2607/LTC2617/LTC2627 datasheet rev. A, Table 2, the Internet Archive copy the T49 judge writer fetched in this session (sha256 b23b1127ff797968) | "Command and address codes not shown are reserved and should not be used." | verified |
| UP6 | Qi packet types include 06h PCH Power Control Hold-off (message 1 byte), 20h SRQ Specific Request (2 bytes) and 81h XID Extended Identification (8 bytes) | `docs/upstream/sigrok/qi.md` | Qi v2.2.1 Communications Protocol, the table of packet headers (SK35.2), refetched 2026-12-18 from the public zip (zip sha256 eed0573a540de576, PDF 76dfcd081df156e4, both as SK35.2/SK35.1) | "0x81 XID Extended Identification Status update 8" | verified |
| UP7 | ADXL345 registers 32h-37h hold the X, Y, Z output data, DATAx0 the least significant byte and DATAx1 the most significant; a multiple-byte read of all of them is recommended, not required | `docs/upstream/sigrok/adxl345.md` | ADXL345 data sheet Rev. G (5/2022), Register 0x32 to Register 0x37; the Internet Archive copy the T52 judge writer fetched in this session (sha256 87ae2212498c35a6) | "with DATAx0 as the least significant byte and DATAx1 as the most significant byte" | verified |
| UP8 | LTC2421/LTC2422 output at zero input: "0+/0 –" with SIG 1/0, EXR 0 and all code bits 0; the sign bit may read either way at the 0 code | `docs/upstream/sigrok/ltc242x.md` | LTC2421/LTC2422 data sheet (24212f), Table 2 "Output Data Format" and its note; the Internet Archive copy of the analog.com URL the T53 judge writer fetched in this session (sha256 8735e3a8d52f6734) | "The sign bit changes state during the 0 code." | verified |
| UP9 | DS2408 Channel-Access Read (F5h) and Reset Activity Latches (C3h) take no address: the device sends PIO samples, or AAh, right after the command code | `docs/upstream/sigrok/ds2408.md` | DS2408 data sheet, sections Channel-Access Read [F5h] and Reset Activity Latches [C3h]; the Internet Archive copy of the analog.com URL the T54 judge writer fetched in this session (sha256 a3ff6f43ff6573a3) | "The first sampling occurs during the last (most significant) bit of the command code F5h." | verified |
| UP10 | PAN13x1 AT+JSDA=<length>,<data>: length is 3 decimal ASCII characters (001 to the MTU), the data the bytes to send; all host data is ASCII | `docs/upstream/sigrok/pan1321.md` | Panasonic PAN13x1 AT Command Set (Infineon eBMU SPP-AT), section 4.1 and the command list table; the Internet Archive copy the T55 judge writer fetched in this session (sha256 2d77ad29d1e35c1c) | "All data exchanged between the host and eBMU is in ASCII format." | verified |
| UP11 | DS1307 read mode: data starts at the register pointer; a read not preceded by a pointer write starts at the last pointer stored; the pointer increments after each byte | `docs/upstream/sigrok/ds1307.md` | DS1307 data sheet, Slave Transmitter Mode (Read Mode); the Internet Archive copy the T56 judge writer fetched in this session (sha256 c81233053aa1da15) | "If the register pointer is not written to before the initiation of a read mode the first address that is read is the last one stored in the register pointer." | verified |
| UP12 | ETMv3 alternative branch encoding, Thumb: a one-byte packet `0 A[6:1] 1` when A[31:7] is unchanged; exception information byte 1 is `C 0 Hyp Exception[8:4]`, sent only for exception numbers above 15; on ARMv7-M exception 0x018 is IRQ8 | `docs/upstream/sigrok/arm_etmv3.md` | ARM IHI 0014Q, ETMv3 signal protocol (branch packet figures, exception information bytes, Table 7-11); the copy the T57 judge writer fetched from documentation-service.arm.com in this session (sha256 8093a1e74509a30f) | "If the exception number is 15 or less (b1111 or less) then the value in Exception[3:0] is used to identify the exception." | verified |
| UP13 | MLX90614 read word: S, B4 (0x5A write), 07, Sr, B5 (0x5A read), then the device sends the low byte, high byte and PEC; example result 0x3AD2, PEC 0x30 | `docs/upstream/sigrok/mlx90614.md` | MLX90614 data sheet Rev 021, 4.1.4.3.7 Figure 6; the copy the T59 judge writer fetched from melexis.com in this session (sha256 5baade0b66aac94e) | "SMBus read word (default SA = 0x5A, read RAM = 0x07, result = 0x3AD2, PEC = 0x30)" | verified |

## Outside cores (F-013 c, `docs/outside_cores.md`)

The cores Keyer is tested against. Each was fetched with plain `git` over
https on 2026-12-21 (a subagent's survey, then `scripts/outside_cores.sh`,
which checks every pin); the quotes were read from those copies in this
session. Nothing of theirs is in this repository.

| Id | Fact | Used in | Source | Quote | Status |
|---|---|---|---|---|---|
| OC1 | alexforencich/verilog-i2c at a65be4045e898a52e791c6ee71f8f79a7cd2e129 (`i2c_master`, `i2c_slave`) is under the MIT licence | docs/outside_cores.md 1, cores 1 and 2 | https://github.com/alexforencich/verilog-i2c, `COPYING` | "Copyright (c) 2015-2017 Alex Forencich" ... "Permission is hereby granted, free of charge, to any person obtaining a copy" | verified |
| OC2 | freecores/i2c (OpenCores I2C master, R. Herveille) at 3b067f00ccced753b0502024766a51f58f3e04bc may be used and distributed without restriction if the notice is kept | core 3 | https://github.com/freecores/i2c, `rtl/verilog/i2c_master_top.v` header | "This source file may be used and distributed without restriction provided that this copyright statement is not removed from the file" | verified |
| OC3 | freecores/i2cslave (S. Fielding) at ffe84e97cf28f93a82f8d1fc56c48c33921867e3 is under the LGPL 2.1 or later | core 4 | https://github.com/freecores/i2cslave, `rtl/i2cSlave.v` header | "under the terms of the GNU Lesser General Public License as published by the Free Software Foundation; either version 2.1 of the License, or (at your option) any later version" | verified |
| OC4 | nandland/spi-master at 1ab581969f8ea2f794072a144b55cd74e5a54f34 is under the MIT licence | core 5 | https://github.com/nandland/spi-master, `LICENSE` | "MIT License" ... "Copyright (c) 2019 russell-merrick" | verified |
| OC5 | nandland/spi-slave at e12af3489df78d30dd745b00d163a3848bdcea69 is under the MIT licence | core 6 | https://github.com/nandland/spi-slave, `LICENSE` | "MIT License" ... "Copyright (c) 2019 russell-merrick" | verified |
| OC6 | freecores/spi (OpenCores SPI, S. Srot) at 1b8aa4c54bd72cc9668f52aafd35698da3378098 is under the LGPL 2.1 or later | core 7 | https://github.com/freecores/spi, `rtl/verilog/spi_top.v` header | "Copyright (C) 2002 Authors" ... "GNU Lesser General Public License" | verified |
| OC7 | alexforencich/verilog-uart at 1b867e53af738e4a8bc7c839ca2f1c07f40382dc is under the MIT licence | core 8 | https://github.com/alexforencich/verilog-uart, `COPYING` | "Copyright (c) 2014-2017 Alex Forencich" ... "Permission is hereby granted, free of charge" | verified |
| OC8 | olofk/uart16550 (OpenCores 16550, J. Gorban and I. Mohor) at dbc4d72fd5d12423cce84a3520900b3d79bfcd9b is under the LGPL 2.1 or later | core 9 | https://github.com/olofk/uart16550, `rtl/verilog/uart_top.v` header | "Copyright (C) 2000, 2001 Authors" ... "GNU Lesser General Public License" | verified |
| OC9 | freecores/can (OpenCores CAN, I. Mohor) at 470f0e7ab174dfef01a05f5d5ad01f28f6f4dc17 is under the LGPL 2.1 or later; its header adds that implementing the core on silicon needs a CAN protocol licence from Bosch | core 10 | https://github.com/freecores/can, `rtl/verilog/can_top.v` header | "Anybody who wants to implement this CAN IP core on silicon has to obtain a CAN protocol license from Bosch." | verified (the header's statement; not a primary source on CAN licensing) |
| OC10 | POSIX termios with PARMRK set and IGNPAR clear gives a byte with a framing or parity error as 0xff 0x00 X, and a valid 0xff as 0xff 0xff; `fw/uart.s` marks its receive stream the same way (from 2026-12-21, Part B row B2) | `fw/uart.s` header, `tools/keyerhost.py` `uart_unmark` | https://pubs.opengroup.org/onlinepubs/9799919799/basedefs/V1_chap11.html (Base Definitions, General Terminal Interface, Input Modes), fetched with curl 2026-12-21 | "given to the application as the three-byte sequence 0xff 0x00 X" | verified |
| OC11 | A CAN node tolerates up to 7 dominant bits after sending an active error flag (6 bits); from the 14th consecutive dominant bit its error count rises by 8. So `fw/can.s` may lengthen its flag to 13 bits without raising another node's error count; its longest is 10.4 bits at 60 MHz and 12.5 at 50 MHz | `fw/can.s` `err` and its timing waiver, `tools/test_fw_can.py` `test_error_flag_with_the_longest_pad` | FACTS S80 (Bosch CAN Specification 2.0, Part A, 7 "Fault confinement", rule 6), the same copy fetched again with curl 2026-12-22, sha256 a1e74ad6313c673f... as S80 records | "Any node tolerates up to 7 consecutive 'dominant' bits after sending an ACTIVE ERROR FLAG" | verified |

## The playground (F-016 2, `site/playground/`)

The browser playground runs the repository's own Python in Pyodide. These
rows pin the release it loads. Both were fetched with curl on 2026-12-22.

| Id | Fact | Used in | Source | Quote | Status |
|---|---|---|---|---|---|
| PG1 | Pyodide 314.0.8 (npm `pyodide`, published 2026-11-13, then the `latest` tag) is under the Mozilla Public License 2.0. Its browser loader is served at `https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.js` (sha256 d4e1e0f06c29162e...), and it reports version "314.0.8" | `site/playground/index.html`, `tools/playground_pyodide.mjs` (`npm:pyodide@314.0.8`), `tools/test_quickstart.py` (asserts the version) | https://registry.npmjs.org/pyodide/314.0.8 and the jsdelivr URL above, fetched with curl 2026-12-22 | `"version":"314.0.8"` ... `"license":"MPL-2.0"` | verified |

## The bench's USB keyboard (F-019 2a, `docs/BENCH.md` 8.12)

`tools/bench_usb.py` types text on the Mac through `fw/usb_hid_keyboard.s`;
these rows give the key codes it sends. Source: the HID Usage Tables 1.5,
https://usb.org/sites/default/files/hut1_5.pdf (sha256 f4ead217b01134f8...),
fetched with curl on 2026-12-23, read as text with `pdftotext -layout`.
KH.26 (HUT 1.7) already covers 0x04 and the modifiers.

| Id | Fact | Used in | Source | Quote | Status |
|---|---|---|---|---|---|
| BU.1 | Keyboard/Keypad page 0x07: 0x04 to 0x1D are a to z, 0x1E to 0x26 are 1 to 9, 0x27 is 0, 0x28 Return, 0x2C Spacebar, 0x2D "-", 0x37 ".", 0x39 Caps Lock, 0xE1 Left Shift, 0xE5 Right Shift | `tools/bench_usb.py` (`KEYS`, `CAPS`, `LSHIFT`), `tools/protomodels_usb_mac.py` (`char_of`, `SHIFTS`), `tools/test_bench_peers.py` (`test_usb_key_events`) | HUT 1.5 section 10, Keyboard/Keypad Page (0x07) | "04 Keyboard a and A"; "1D Keyboard z and Z"; "1E Keyboard 1 and !"; "27 Keyboard 0 and )"; "28 Keyboard Return (ENTER)"; "2C Keyboard Spacebar"; "2D Keyboard - and (underscore)"; "37 Keyboard . and >"; "39 Keyboard Caps Lock"; "E1 Keyboard LeftShift"; "E5 Keyboard RightShift" | verified |
| BU.2 | The characters these keys give depend on the host's layout; Caps Lock is sent as an ordinary key, not a locking one | `docs/BENCH.md` 8.12 (the U.S. or ABC input source assumed), `tools/bench_usb.py` (Caps Lock pressed and released) | HUT 1.5 section 10, the page's footnotes 2 and 6 | "Typically remapped for other languages in the host system."; "Implemented as a non-locking key; sent as member of an array." | verified (that macOS's U.S. layout maps them as their names say is unverified) |

## The night's bench runs (F-028, `docs/BENCH.md` 8.12 to 8.15)

Sources: the USB 2.0 specification, `docs/FACTS.md` S1 (the local copy of
the zip, `usb_20.pdf` sha256 `d39698a3…`, read as text on 2026-12-26; not
fetched again, the download is behind a click-through); the WaveForms
3.24.4 help bundled with the application, read on 2026-12-26 (SR4 for
`script.html`; `doc/patterns.html`, sha256 `05783b9e…`); and measurements
of this bench, kept under `captures/bench_1225/rx/measure/`.

| Id | Fact | Used in | Source | Quote | Status |
|---|---|---|---|---|---|
| BN.1 | A host's answer within 7.5 bit times is measured at the host's port, not at the device | `tools/bench_usb.py` (`ACK_BY_BITS`, its docstring), `docs/BENCH.md` 8.12, FB-064 | S1 7.1.18.1 | "The maximum inter-packet delay for a host response is 7.5 bit times measured at the host's port pins." | verified |
| BN.2 | A device waiting for the host's answer does not time out before 16 bit times, measured at the device's data pins | `tools/bench_usb.py` (`ACK_BY_BITS = 16.0`), `tools/test_bench_peers.py` (8 and 15 pass, 17 refused) | S1 7.1.19.1 | "will not time out before 16 bit times but will timeout before 18 bit times" | verified |
| BN.3 | A Patterns signal's output is push-pull, open drain (0 and Z), open source or three-state; open-drain signals need an outside pull-up | `tools/bench_rx.py` (`script`: uio lines open drain, ui lines push-pull) | `doc/patterns.html` | "OD – Open Drain: The allowed values are 0 and Z." | verified |
| BN.4 | Idle is the output while the generator is not running, which includes after a run is done | `tools/bench_rx.py` (`script`), FB-066 | `doc/patterns.html` | "selects the output for the idle state when the generator is not running" | verified |
| BN.5 | On this AD3 an open-drain signal with Idle "1" is driven high when its run ends; with Idle "Z" it is released. Keyer in reset, a pattern ending low on DIO 9 and DIO 10, 5 MS/s: inside the pattern DIO 9 rises 41.6 us and DIO 10 40.2 us after falling together (a release of 40 us, the pull-ups' rise after it); at the end, with "1", both rise at the same sample 40.0 us after the fall; with "Z", 41.6 and 40.2 us | `tools/bench_rx.py` (`script`: an open-drain line idles "Z"), `test_an_open_drain_line_idles_released`, FB-066 | measured 2026-12-27 01:56, `captures/bench_1225/rx/measure/end_1.vcd.gz`, `end_Z.vcd.gz` and the scripts beside them | (measured) | measured; the help does not say it |
| BN.6 | The rise of an open-drain line of this bench after the AD3 releases it, at 100 MS/s: DIO 9 (the breadboard row with the cable's jumper) 1.6 us, DIO 10 0.1 us (0.2 us at 5 MS/s) | `tools/bench_rx.py` (`RISE_NS`: 1.7 and 0.1 us in the replays that predict each row) | measured 2026-12-27, `captures/bench_1225/rx/measure/rise.vcd.gz` | (measured) | measured |
| BN.7 | A custom pattern of this workspace holds at most 2048 samples a signal (`Samples.value` reads back 2048 for anything larger); the sample rate reads back rounded to four digits | `tools/bench_rx.py` (`SAMPLES`, the 0.1 % rate check) | read back from the application on 2026-12-26 with `tools/wf/keyer_rx.dwf3work`; the help gives 32 Ki for the device (B2) and does not give this figure | (measured) | measured for this workspace; not a limit of the AD3 (B2) |
| BN.8 | The Script tool reaches a Patterns signal only if the workspace already has it (`Patterns.Channels.<name>`), and a Logic line's trigger as `Logic.Channels.<name>.Trigger.text` ("Ignore", "Rise", "Fall", "Edge", "High", "Low") | `tools/bench_rx.py`, `tools/bench_eth60.py` (`script`: trigger moved to DIO 5 Rise), `tools/wf/keyer_rx.dwf3work` | SR4 (`script.html`) for the object names; the trigger's values read back on 2026-12-26 | "Patterns.Custom.DIO0.custom = [0,1,0,1]" | verified (the example); the trigger texts measured |
| BN.9 | The AD3's sample clock accuracy is not stated in the bundled help, so a rate measured with it (8.13's bit time, 100.0125 ns; 8.14's 378.8 kHz) is against the AD3's clock, of unknown error | `docs/BENCH.md` 8.13, 8.14; `tools/bench_eth60.py` (`BIT_TOL_NS`) | SR3 searched for "ppm", "accuracy", "oscillator" on 2026-12-27: no figure | - | **unverified** (no figure found) |

## 10BASE-T into a real port (F-029, `docs/BENCH.md` 8.16; sources `SBE.<n>`, facts `BE.<n>`)

Written on 2026-12-27 before anything was wired, from copies fetched with
curl that day and read as text (`pdftotext -layout` for the PDFs). IEEE
802.3 itself was not fetched: IEEE's own copy is behind an account. Where
a row restates 802.3 it says through which document, and its status says
so. The dock's own controller (Realtek RTL8153, BE.16) has no fetched
datasheet: what a row says of "a PHY" is TI's, not Realtek's.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SBE.1 | UNH-IOL Ethernet Testing Service, Embedded MAU Test Suite v5.2 (restates IEEE 802.3-2008 clause 14; the file of `docs/FACTS.md` S5, same sha256) | <https://www.iol.unh.edu/sites/default/files/testsuites/ethernet/CL14_MAU/MAU_Test_Suite_v5.2.pdf> | `265bbef93ac59cf2` | 2026-12-27 |
| SBE.2 | Texas Instruments, AN-1519 DP83848 PHYTER Transformerless Ethernet Operation, SNLA088A, revised April 2013 | <https://www.ti.com/lit/an/snla088a/snla088a.pdf> | `b91adfc2dc0de1c2` | 2026-12-27 |
| SBE.3 | Texas Instruments, DP83867IR/CR 10/100/1000 Ethernet Physical Layer Transceiver, SNLS484J, revised June 2026 | <https://www.ti.com/lit/ds/symlink/dp83867ir.pdf> | `f990ea98eb8339ba` | 2026-12-27 |
| SBE.4 | fpga4fun.com, "10BASE-T FPGA interface", parts 0, 1, 3 and 4 (parts 0 and 3 are `docs/FACTS.md` S4's pages, fetched again) | <https://www.fpga4fun.com/10BASE-T0.html> (`-T1`, `-T3`, `-T4`) | part 0 `f5c18d326eb53eac`, 1 `adf3b85dba0753f0`, 3 `d049a05714854ba1`, 4 `9531c99890d081ee` | 2026-12-27 |
| SBE.5 | Wikipedia, "Ethernet over twisted pair" and "Autonegotiation", wikitext (secondary) | <https://en.wikipedia.org/w/index.php?title=Ethernet_over_twisted_pair&action=raw>, `title=Autonegotiation` | `0e10a1dbc2715ad2`, `bdf0bdb8a2374fb4` | 2026-12-27 |
| SBE.6 | Gowin, GW5A series of FPGA Products Data Sheet, DS1103-1.1.1E, 2026-12-07 | <https://cdn.gowinsemi.com.cn/DS1103E.pdf> | `109265254224924a` | 2026-12-27 |
| SBE.7 | This Mac, 2026-12-27: `networksetup -listallhardwareports`, `ifconfig -m en10`, `system_profiler SPEthernetDataType` (a reading of the bench, not a document) | local commands | | 2026-12-27 |

### Facts

| Id | Fact | Used in | Source | Quote | Status |
|---|---|---|---|---|---|
| BE.1 | A 10BASE-T node's transmitter and receiver are DC isolated from the cable by 1:1 transformers; the transformer also biases the PHY's side | `docs/BENCH.md` 8.16 (what the dock's port presents to the pair: a winding, no DC path to the dock's circuits) | SBE.2 section 3 | "The transmitter and the receiver of each node are DC isolated from the network cable by 1:1 transformers." | verified (TI's note; that the dock's port is built this way is assumed, not seen) |
| BE.2 | 802.3 asks that isolation to stand 1500 V at 50 or 60 Hz, or 2250 V DC, for 60 seconds | 8.16 (why a few volts on the pair cannot reach the dock's electronics) | SBE.2 section 3, citing 802.3 14.3.1.1 | "the ability to sustain cable faults to 1500V 50 or 60 Hz or 2250Vdc voltage levels for 60 seconds" | verified against TI's note; 802.3 not fetched |
| BE.3 | A 10BASE-T transmitter's peak differential output is 2.2 to 2.8 V into 100 ohm; a 10BASE-Te transmitter's is 1.54 to 1.96 V | 8.16 (Keyer's level through the resistors is under both: stated, not hidden) | SBE.1 test 14.1.3, citing 802.3-2008 14.3.1.2.1 | "shall be between 2.2 V and 2.8 V for all data sequences when terminated with a 100 [ohm] resistive load. For a 10BASE-Te MAU, the peak differential voltage output on a TD circuit shall be between 1.54 V and 1.96 V" (the ohm sign is lost in the text extraction) | verified against SBE.1; 802.3 not fetched |
| BE.4 | A receiver must accept packets whose differential voltage is between 585 mV and 3.1 V | 8.16 (the level the resistors must leave at the port) | SBE.1 test 14.2.2, discussion | "these packets may have a differential voltage between 585 mV and 3.1 V" | verified against SBE.1; 802.3 not fetched |
| BE.5 | A receiver must accept link test pulses from 585 mV peak and 0.6 bit times wide to 3.1 V and 2.0 bit times wide | 8.16 (Keyer's pulse at 60 MHz is 4 cycles, 66.7 ns = 0.67 bit times); `docs/FACTS.md` E4, whose 2.0 bit-time limit was from memory | SBE.1 test 14.2.4, citing Figure 14-14 of 802.3-2008 | "1. Peak amplitude of 585 mV, a pulse width of 0.60 BT, and maximum undershoot. 2. Maximum allowed amplitude of 3.1V, a pulse width of 2.0 BT, and no undershoot." | verified against SBE.1; 802.3 not fetched |
| BE.6 | Received link pulses count if the time between them is between link_test_min (2 to 7 ms) and link_test_max (25 to 150 ms); 2 to 10 of them (lc_max) bring a port out of Link Test Fail; without pulses or data for link_loss (50 to 150 ms) it goes back | 8.16 (Keyer's pulses are 16 ms apart; the link must come up within 160 ms of pulses once the port listens on this pair, BE.9's time on top) | SBE.1 tests 14.3.1 to 14.3.4 | "The value for \"link_test_min\" shall be between 2 ms and 7 ms. The value for \"link_test_max\" shall be between 25 ms and 150 ms."; "may be between 2 and 10, inclusively"; "to be between 50 ms and 150 ms" | verified against SBE.1; 802.3 not fetched |
| BE.7 | A transmitter sends a link test pulse 16 ms, give or take 8 ms, after the start of idle and after each pulse | `docs/FACTS.md` E3 (which had the suite's sentence only); `fw/eth_10bt_tx.s` (16 ms) | SBE.1 test 14.1.1 | "All repeating link test pulses shall be transmitted every 16 ms [+-] 8 ms." (the sign is lost in the text extraction) | verified against SBE.1; 802.3 not fetched |
| BE.8 | A link is recognised by link test pulses or data on the receive pair | 8.16 (pulses alone are enough for a 10BASE-T link) | SBE.1 test 14.3.5, discussion | "A link is recognized by the reception of link test pulses or data on a station's RD circuit, else the station enters the Link Test Fail state." | verified against SBE.1; 802.3 not fetched |
| BE.9 | A port that auto-negotiates, facing a partner that does not, links by parallel detection: its 10 and 100 Mbit/s receivers watch the pair, and valid link signals of one of them configure that technology; half duplex is assumed. On TI's PHY this takes 2 to 3 seconds | 8.16 (the dock's port is left on autoselect; expected: 10BASE-T, half duplex, some seconds after the plug goes in) | SBE.3 7.4.3.5; SBE.5 "Autonegotiation" | "in the event that the Link Partner does not support Auto-Negotiation, yet is transmitting link signals that the 10BASE-Te or 100BASE-X PMA recognize as valid link signals"; "Parallel detection and Auto-Negotiation typically take 2-3 seconds to complete"; SBE.5: "This procedure cannot determine duplex capability, so half duplex is always assumed." | verified for TI's PHY and the general rule (secondary); the dock's RTL8153: not fetched. Seen in the run (BENCH 8.16, 2026-12-27 15:58): the port linked at 10BASE-T on link pulses alone, and macOS reports `10baseT/UTP <full-duplex>`, not half: the half-duplex part is not what was seen and is not explained |
| BE.10 | A port with automatic MDI/MDI-X swaps its pairs by itself, before auto-negotiation; on TI's PHY, for 10 and 100 Mbit/s, also without auto-negotiation. While it looks for a partner such a port also sends its own link pulses on the pair Keyer is wired to | 8.16 (pins 3 and 6 are used, a host's receive pair, so the run does not depend on the swap; and why the plug goes into the dock only while Keyer's pins are driven) | SBE.3 7.4.3.9 | "Auto-MDIX resolution precedes the actual Auto-Negotiation process"; "For 10/100, Auto-MDIX is independent of Auto-Negotiation." | verified for TI's PHY; the dock's RTL8153 unverified. That a searching port sends on both pairs in turn follows from the swap; no quote |
| BE.11 | A host's port (MDI) transmits on pins 1 and 2 and receives on pins 3 and 6; to reach a PC directly, an FPGA's two outputs go to pins 3 and 6 | 8.16 (which two wires of the cut cable) | SBE.5 "Ethernet over twisted pair"; SBE.4 part 0 | "transmitting on pins 1 and 2 and receiving on pins 3 and 6"; "If the cable's other end connects directly to the PC, use pins 3 and 6." | verified (secondary sources that agree) |
| BE.12 | Wire colours: T568B has pin 3 white/green and pin 6 green; T568A has pin 3 white/orange and pin 6 orange. A straight cable has the same order at both ends | 8.16 (the colours are read off the plug before the cut) | SBE.5 "Ethernet over twisted pair", the two termination tables | "3 ... white/green", "6 ... green" (T568B); "3 ... white/orange", "6 ... orange" (T568A) | verified (secondary) |
| BE.13 | Which wire of the pair is positive usually does not matter: receivers detect the polarity. That pin 3 is the positive one (RD+) is from memory | 8.16 (TX+ goes to pin 3, TX- to pin 6; a swap would not be the first suspect) | SBE.4 part 0 | "the polarity usually doesn't matter, because the signal is differential and Ethernet equipment can detect the polarity from the incoming signal" | secondary; pin 3 = RD+ unverified |
| BE.14 | Two FPGA outputs wired straight to the pair, with no transformer or filter, reach a PC's card in practice and are outside the electrical requirements | 8.16 (what this run is, and is not) | SBE.4 part 0 | "we are not compliant with the Ethernet electrical requirements by just connecting the FPGA to a cable (we would need a filter and a transformer)" | verified (the page) |
| BE.15 | GW5A-25, LVCMOS33: input range -0.3 V to 3.45 V; VOL 0.4 V and VOH VCCIO - 0.4 V at the drive set (2, 4, 6, 8, 12 or 16 mA; the build's J4 pins are DRIVE=8, `tangprimer25k.cst`); the DC current of all IOs of a bank together is at most 8 mA times its number of IOs. No single-pin current limit is given | 8.16 (the resistor value: the current two pins can be made to carry, and the voltage a pin can see) | SBE.6 Table 3-23 and its note 1 | "LVCMOS33 -0.3V 0.8V 2.0V 3.45V 0.4V VCCIO-0.4V"; "the total DC current of all IOs in the same bank shall not be greater than n*8mA" | verified |
| BE.16 | The dock's Ethernet port is `en10` on this Mac ("USB 10/100/1000 LAN", Realtek, USB 0x0bda:0x8153, address 70:b5:e8:1e:b7:c0, driver AppleUserECM); its supported media list has "10baseT/UTP mediaopt full-duplex" beside autoselect; with no cable: "media: autoselect (none)", "status: inactive" | `tools/bench_eth60.py` (`PORT_IF`), 8.16 | SBE.7 | "media 10baseT/UTP mediaopt full-duplex" | read on this Mac, 2026-12-27 |
| BE.17 | The parts between Keyer and the pair: one 100 ohm resistor in each line, nothing else. Computed with a pin's on-resistance of at most 50 ohm (0.4 V at 8 mA, BE.15): peak differential at the port's 100 ohm 3.3 x 100 / (100 + 200 + 0 to 100) = 0.83 to 1.1 V (BE.4 asks 585 mV); current while sending 8 to 11 mA; if a pin pair were ever held high and low for good, 3.3 / (200 + 0 to 100) = 11 to 16.5 mA through a winding that is a short at DC; the port's own pulses (taken as 5 V behind 100 ohm) put at most 12.5 mA through a driven pin, 0.6 V at 50 ohm. With 47 ohm the same figures are 1.3 to 1.7 V and 17 to 35 mA held, which is why 47 is not used first | 8.16 | BE.1, BE.3, BE.4, BE.15 | computed | computed; the port's 5 V behind 100 ohm is an assumption (2.5 V into 100 ohm from a source-terminated driver), not a quoted figure |
| BE.19 | A port's receive pair must withstand a short circuit across it, and while powered presents about 100 ohm to the pair (reflections of a segment of 85 to 111 ohm at least 15 dB down from 5 to 10 MHz) | 8.16 (two 3.3 V pins behind 200 ohm are a milder load on the dock's receive pair than the short it must stand; the 100 ohm of BE.17's division) | SBE.1 tests 14.2.1 and 14.2.3, citing 802.3-2008 14.3.1.3.6 and 14.3.1.3.4 | "The RD circuit shall be able to withstand short circuits."; "having any impedance between 85 and 111 [ohm] must be at least 15 dB below the incident over the frequency range of 5.0 MHz to 10 MHz" | verified against SBE.1; 802.3 not fetched |
| BE.18 | Of `docs/FACTS.md` E1 to E11, read again on 2026-12-27: E3 (BE.7), E4 with both limits (BE.5) and E11 are as SBE.1 restates 802.3-2008; SBE.1 has no figure for E1's 100 ppm, E9's 96 bit times or E10's 250 ns (it names Figure 14-10 without its numbers); E2, E5, E6 are as fpga4fun's pages (E8 is byte for byte). So E1's tolerance, E9 and E10 stay unverified, and 802.3 itself stays unfetched | 8.16 ("what this does not show") | SBE.1, SBE.4 | "The observed TP_IDL pattern shall fit into the template defined in Figure 14-10 of reference [2]" | as stated |

## The I2C controller at 400 and 100 kHz (F-028, `fw/i2c_master.s`; sources `SKI.<n>`, facts `KI.<n>`)

No source was fetched for this judge (the session had no network): every row below restates a row that is
already in `docs/FACTS.md` or `docs/FACTS_PROTOCOLS.md` and names it, with that row's source and quote. The
one document read in this session is the pinned sigrok decoder (SKI.3). The cycle figures of TASK.md are
computed from these rows (KI.18). The machine's own rules that the judge leans on (a thread runs every
second cycle, a pin write shows at the end of its slot, a pin read is two cycles late, FIFOs of 16 bytes)
are `docs/isa.md` section 1, a repository document, and have no row here.

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SKI.1 | NXP UM10204, I2C-bus specification and user manual, Rev. 7.0, 1 October 2021: the repository's FACTS S8 (the same file as SKT15.1, SKT21.3, SKT27.3, SKT35.2, SKT36.2, SKT49.2) | <https://www.nxp.com/docs/en/user-guide/UM10204.pdf> | `dc91f00f…` (as S8) | not fetched again; cited through the rows named in each fact |
| SKI.2 | SFF Committee INF-8077i, 10 Gigabit Small Form Factor Pluggable Module (XFP MSA), Rev 4.5, 31 Aug 2005: SKT35.1 | <https://members.snia.org/document/dl/26514> | `17be5d8c…` (as SKT35.1) | not fetched again; fetched 2026-12-17 for SKT35.1 |
| SKI.3 | sigrok libsigrokdecode `i2c/pd.py` at the pinned commit 71f4514 (the directory `proto_judge.DECODERS` points to) | pinned local copy (`scripts/sigrok_decoders.sh`) | `b6899137fb5b5054` (the same as SKT59.5) | read 2026-12-26 |
| SKI.4 | Jane Street blog, the competition post: the repository's FACTS S18 | <https://blog.janestreet.com/protocol-emulator-asic-competition/> | as S18 | not fetched again (FACTS C17 was written from the copy of 2026-12-15) |

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| KI.1 | START is SDA falling while SCL is high, STOP is SDA rising while SCL is high; data is stable while SCL is high; nine clocks per byte, the ninth the acknowledge; most significant bit first | TASK "Bus and pins", R4, R7; judge `bus_events`, `Bus`, `Controller` | FACTS P4 (S8 3.1.3 to 3.1.6); SKI.1 | "A HIGH to LOW transition on the SDA line while SCL is HIGH defines a START condition." | verified (P4) |
| KI.2 | Bit rates: up to 100 kbit/s in Standard-mode, up to 400 kbit/s in Fast-mode | TASK R1 (the clock never above I2C_HZ); judge `MODES[...]["hz"]`, `timing` R1 | FACTS P5 (S8 section 1); KT15.18, KT15.20 (fSCL 0 to 400 and 0 to 100 kHz); SKI.1 | "up to 100 kbit/s in the Standard-mode, up to 400 kbit/s in the Fast-mode" | verified (P5) |
| KI.3 | The competition names I2C at 100 and 400 kHz among the standard settings that are a good target | TASK first paragraph (why both modes are judged) | FACTS C17 (S18 FAQ "Which protocols, and how fast?"); SKI.4 | "Running protocols concurrently, or supporting both controller and target roles, is a plus but not required." | verified in C17 (fetched 2026-12-15); the post was not fetched again in this session, and no check is built on it |
| KI.4 | The lines are open drain with pull-ups (wired AND), high when the bus is free | TASK "Bus and pins", R6; judge `timing` R6, the `bad` flag of `Bus` | KT15.17 (SKT15.1 3.1.1); SKI.1 | "must have an open-drain or open-collector to perform the wired-AND function" | verified (KT15.17) |
| KI.5 | Fast-mode minimums: tLOW 1.3 us, tHIGH 0.6 us, tHD;STA 0.6 us, tSU;STO 0.6 us, tBUF 1.3 us, tSU;DAT 100 ns, tHD;DAT 0; fSCL 0 to 400 kHz | TASK table, R2, R3, R5; judge `MODES["fast"]` | KT15.18 (SKT15.1 Table 11); also KT21.7; SKI.1 | "tLOW LOW period of the SCL clock 4.7 - 1.3" | verified (KT15.18) |
| KI.6 | Standard-mode minimums: tLOW 4.7 us, tHIGH 4.0 us, tHD;STA 4.0 us, tSU;STO 4.0 us, tBUF 4.7 us; fSCL 0 to 100 kHz | TASK table, R2, R5; judge `MODES["std"]` | KT15.20 (SKT15.1 Table 11); also KT27.20 to KT27.22, KT27.26, KT27.27; SKI.1 | "fSCL SCL clock frequency 0 100" | verified (KT15.20) |
| KI.7 | tSU;DAT (data set-up before SCL rises): at least 250 ns in Standard-mode, 100 ns in Fast-mode | TASK table, R3; judge `MODES[...]["su_dat"]`, `timing` R3 | KT35.17 (SKT35.2 Table 11); also KT21.7, KT27.25; SKI.1 | "tSU;DAT data set-up time 250 - 100 - 50 - ns" | verified (KT35.17) |
| KI.8 | Standard-mode tSU;STA (set-up of a repeated START: SCL high to SDA falling): at least 4.7 us | TASK table, R5; judge `MODES["std"]["su_sta"]` | KT27.23 (SKT27.3 Table 11); also KT35.19; SKI.1 | "tSU;STA set-up time for a repeated START condition 4.7" | verified (KT27.23) |
| KI.9 | Fast-mode tSU;STA: at least 0.6 us | TASK table (marked unverified), R5; judge `MODES["fast"]["su_sta"]`, the note `UNVERIFIED` in its message | KT35.5 (SKT35.1 = SKI.2, INF-8077i Table 26, the I2C timing of an XFP module); no row quotes the Fast-mode column of UM10204 Table 11 for tSU;STA | "Clock Frequency fSCL 0 400 kHz" (the quote of KT35.5; its row lists tSU,STA at least 0.6 us) | verified in INF-8077i only (KT35.5); **unverified** as UM10204's figure, and TASK.md and the judge's message say so |
| KI.10 | tHD;DAT is at least 0 for I2C-bus devices and is measured from SCL's falling edge; the judge asks for at least one core cycle | TASK R4; judge `timing` R4 | KT27.24 (SKT27.3 Table 11 and note [1]); KT21.8; SKI.1 | "measured from the falling edge of SCL" | verified (KT27.24) |
| KI.11 | Data valid time tVD;DAT and tVD;ACK, from SCL low to SDA output: at most 0.9 us in Fast-mode, 3.45 us in Standard-mode; a limit on the device that answers a clock, and one that holds only when it does not stretch | TASK table and R7 (how late the judge's target changes SDA); judge `Bus` (`tvd`); not applied to the firmware | KT15.19 (SKT15.1 Table 11, notes 10, 11); KT21.8; KT35.18; SKI.1 | "time for data signal from SCL LOW to SDA output" | verified (KT15.19) |
| KI.12 | A target may hold SCL low to make the controller wait (clock stretching) | TASK "Bus and pins", R8, R9; judge `Bus` (`stretch`), `judge_stretch`, `judge_timeout` | KT35.20 (SKT35.2 3.1.5, 3.1.9); KT15.22; SKI.1 | "it can hold the clock line SCL LOW to force the controller into a wait state" | verified (KT35.20) |
| KI.13 | A real module is allowed to hold SCL low for up to 500 us (the XFP module's T_clock_hold) | TASK R8 (the longest stretch, 500 us); judge `STRETCH_MAX_US` | KT35.7 (SKT35.1 = SKI.2 Table 27, 4.4) | "Maximum time the XFP module may hold the SCL line low" | verified (KT35.7); an example of a real stretch, not a limit of the I2C-bus specification |
| KI.14 | The first byte after a START is a 7-bit address followed by R/W: 0 = write, 1 = read | TASK "Bus and pins"; judge `Script`, `Bus` (read or write by bit 0) | KT15.15 (SKT15.1 3.1.10); SKI.1 | "This address is seven bits long followed by an eighth bit" | verified (KT15.15) |
| KI.15 | A controller that receives acknowledges every byte but the last, which it does not acknowledge, before STOP or a repeated START | TASK host interface (READ); judge `Script.read`, `Bus` | KT36.11 (SKT36.2 3.1.6 item 5, 3.1.10); SKI.1 | "A controller-receiver must signal the end of the transfer to the target transmitter." | verified (KT36.11) |
| KI.16 | After a NACK the controller can generate a STOP or a repeated START | TASK R10; judge `nack_script` | KT49.14 (SKT49.2 3.1.6); SKI.1 | "The controller can then generate either a STOP condition to abort the transfer" | verified (KT49.14) |
| KI.17 | sigrok's `i2c` decoder at the pinned commit: reads SDA at each SCL rise, the ninth as ACK (0) or NACK (1); START is SDA falling and STOP SDA rising while SCL is high; a START with no STOP before it is "Start repeat"; the first byte gives "Address read/write" with the 7-bit address and the later bytes "Data read/write" by its bit 0; its only warning is "Unhandled address byte". Read here as well: while it collects the address byte it waits for SCL rises only, so a START or STOP before the first whole byte of a transfer is not seen; a first byte of 0xF0 to 0xF7 starts a 10-bit address; a byte's annotation is put out at its eighth clock, before the acknowledge | TASK R7; judge `sigrok_texts`, `event_texts`, `Script` (addresses 0x08 to 0x77, no START or STOP straight after a START), the recording cut in two at a timeout | KT49.28, KT59.11 (SKT59.5); SKI.3 `decode`, `handle_address_or_data`, `get_ack` | "Wait for a START condition (S): SCL = high, SDA = falling." | verified (read in the pinned source, 2026-12-26) |
| KI.18 | The figures in core cycles: T = CLK_HZ / I2C_HZ = 150 and 125 (Fast-mode at 60 and 50 MHz), 600 and 500 (Standard-mode); Pe, the smallest even number of cycles at least T: 150, 126, 600, 500, so 400.000, 396.825, 100.000 and 100.000 kHz; each minimum of KI.5 to KI.9 rounded up to whole cycles (1.3 us = 78 and 65; 0.6 us = 36 and 30; 100 ns = 6 and 5; 4.7 us = 282 and 235; 4.0 us = 240 and 200; 250 ns = 15 and 13); tVD;DAT rounded down (54 and 45; 207 and 172) | TASK table, R1; judge `need`, `even_period`, `Bus` | computed from KI.2, KI.5 to KI.9, KI.11 and `docs/isa.md` section 1 (a thread executes every second cycle; a pin write shows at the end of its slot) | (computed, no quote) | computed |

## The SPI target in clock modes 0 to 3 (F-028, `fw/spi_slave.s`; sources `SKS.<n>`, facts `KS.<n>`)

Written 2026-12-26 with no network. Nothing was fetched in this session: every outside fact below comes
from the pinned copy of sigrok's `spi` decoder, read in this session, or from a row that is already in
`docs/FACTS.md` or `docs/FACTS_PROTOCOLS.md` with its own fetched source. A row that rests only on an
earlier row says so in its status. The limits in core cycles (KS.12) are the project's own interface, not
outside facts.

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SKS.1 | sigrok `spi` decoder at the pinned commit 71f4514, `pd.py` and `__init__.py` | the pinned copy, `proto_judge.DECODERS`/spi/ (the same file as SKT1.2, SKT2.3, SKT22.3) | pd.py `ef9cac5098404dc1`, `__init__.py` `91b207f82c59fe1c` | pinned copy read 2026-12-26 (not fetched; the hash equals SKT1.2's, fetched 2026-12-17) |
| SKS.2 | Rows of `docs/FACTS_PROTOCOLS.md`: KT5.2, KT5.4 (MRF24J40 data sheet, SKT5.1), KT17.1, KT17.2 (ST25R3916 data sheet, SKT17.1), KT2.3 (SKT2.1), KT52.1, KT52.2 (ADXL345 data sheet, SKT52.1), KT24.5 (ADNS-5020-EN data sheet, SKT24.1), KT1.1b, KT2.15, KT22.12 (the decoder) | repository | - | repository rows, read 2026-12-26; their sources were fetched 2026-12-17 by the sessions that wrote them |
| SKS.3 | Rows of `docs/FACTS.md`: P3 (SPI mode 0, unverified there), C17 (the competition FAQ, S18), M47 (the decoder and a partial word, S71) | repository | - | repository rows, read 2026-12-26; S18 was fetched 2026-12-15 and not again here |
| SKS.4 | The mode-0 judge of this firmware: `tools/test_fw_spi_slave.py` and its master `tools/protomodels_spi_slave.py`; `docs/isa.md` section 1 and its instruction tables; `docs/BUGS.md` rows 24 and 25 | repository | - | repository files, read 2026-12-26 |
| SKS.5 | The session's brief for this judge (the interface of the four-mode firmware and its limits in core cycles) | - | - | given 2026-12-26; the project's own design, not an outside source |

### Facts

| # | Fact | Used at | Source | Source wording | Status |
|---|---|---|---|---|---|
| KS.1 | CPOL is the clock's level while inactive: 0 low, 1 high | TASK "clock modes"; judge `Master` (SCK's idle level), `test_spi_slave_selfcheck_master` | SKS.1 `pd.py` line 64; agrees with KT5.2 (mode 0,0 idles low) and KT52.2 (CPOL 1 idles high) | "Clock polarity (CPOL) = 0/1: Clock is low/high when inactive." | verified (decoder source; two device data sheets through SKS.2) |
| KS.2 | CPHA 0: data is valid (sampled) on the leading clock edge; CPHA 1: on the trailing edge | TASK "clock modes"; judge `Master` (`fr.samp`), `sampling_level` | SKS.1 `pd.py` line 65 | "Clock phase (CPHA) = 0/1: Data is valid on the leading/trailing clock edge." | verified (decoder source) |
| KS.3 | The mode number is CPOL * 2 + CPHA: (0,0) 0, (0,1) 1, (1,0) 2, (1,1) 3 | TASK hand-in (`SPI_MODE >> 1`, `SPI_MODE & 1`); judge `STACK` (cpol, cpha options), `Master` | SKS.1 `pd.py` lines 66 to 71 | "(1, 0): 2, # Mode 2" | verified (decoder source) |
| KS.4 | The decoder samples MOSI and MISO at the rising clock edge in modes 0 and 3 and at the falling edge in modes 1 and 2 | TASK mode table; judge `sampling_level`, `decoded`, every decode check | SKS.1 `pd.py` lines 303 to 311; KT1.1b (mode 2), KT2.15 (mode 1), KT22.12 (mode 3) | "elif mode == 1 and clk == 1: # Sample on falling clock edge" | verified (decoder source) |
| KS.5 | Data changes on the edge that is not the sampling edge (the shifting edge): falling in mode 0, rising in mode 1, falling in mode 3; rising in mode 2 | TASK mode table; judge `Master` (MOSI goes on the line at the shifting edge), `timing_faults` (MISO changes only after a shifting edge), `edges_as` and the wrong-mode check (the two kinds of edge change places in the mode of the other CPHA) | mode 0: KT5.4; mode 1: KT17.1, KT2.3; mode 3: KT52.2, KT24.5 (SKS.2). Mode 2: no row and nothing in SKS.1 | "updated on the falling edge of SCLK and should be sampled on the rising edge" (KT52.2, mode 3) | verified for modes 0, 1 and 3 (earlier rows, not fetched again); **unverified for mode 2** (taken by symmetry from KS.4, and it is the brief's rule, SKS.5). The decoder does not check when data changes, only its value at the sampling edge |
| KS.6 | In CPHA 0 modes the first data bit must be on the line before the first clock edge of a frame | TASK "clock modes"; judge `Master` (first MOSI bit at CS_n's fall), `timing_faults` (MISO stable 2 cycles before the first sampling edge) | follows from KS.2: the first edge after idle is the leading edge, which samples | - | computed (from KS.2) |
| KS.7 | The decoder's defaults are most significant bit first and 8-bit words; both are options | TASK "pins, frame"; judge `STACK` (`bitorder=msb-first:wordsize=8`), `to_bytes` | SKS.1 `pd.py` lines 101 to 103. That SPI devices commonly send MSB first: KT17.2, KT24.5; P3 states it from memory | "'default': 'msb-first', 'values': ('msb-first', 'lsb-first')" | verified (decoder option). MSB first is this firmware's own choice (SKS.5), not a rule of SPI |
| KS.8 | With a CS# channel the decoder decodes only while CS# is asserted (active low by default), ignores clock edges while it is deasserted, and starts a new word at every CS# change | TASK "a frame is the time CS_n is low"; judge `STACK` (`cs_polarity=active-low`), traffic for another target, the wrong-idle start of a `proto_judge` recording | SKS.1 `pd.py` lines 291 to 296, `__init__.py`; KT22.12 | "If CS# is supplied, data is only decoded when CS# is asserted" | verified (decoder source) |
| KS.9 | A word cut off by CS# is dropped without a warning; the decoder warns only of a word whose first bit came with CS# deasserted | judge `rtl_case` (the aborted frame's partial byte is in no row), `decoded` (row "Other" must be empty) | SKS.1 `pd.py` lines 210 to 213, 265 to 266; FACTS M47 | "CS# was deasserted during this data word!" | verified (decoder source) |
| KS.10 | For each time CS# is asserted the decoder writes one "MOSI transfers" and one "MISO transfers" annotation with the bytes in hex, separated by spaces (an empty text when there was no whole byte), beside the "MOSI data" and "MISO data" rows | judge `decoded` (frames are compared one by one), `sigrok_faults(whole_only=True)` | SKS.1 `pd.py` lines 281 to 289; seen in this session's runs of sigrok-cli 0.7.2 | "' '.join(format(x.val, '02X') for x in self.mosibytes)" | verified (decoder source and run) |
| KS.11 | The competition names SPI modes 0 to 3 among the standard settings that are a good target, and both roles as a plus | report.md (why the target gets the four modes); no check | FACTS C17 (S18, the FAQ) | "Running protocols concurrently, or supporting both controller and target roles, is a plus but not required." | verified by FACTS C17 on 2026-12-15; not fetched again in this session (no network), so nothing here relies on it |
| KS.12 | The limits in core cycles. Master: SCK half period 10; CS_n low to the first edge 20; last edge to CS_n high 2; CS_n high between frames 32, after an abort 48, in every mode (until 2026-12-27 modes 1 to 3 had 24, 40, 56; the session's change after hand-in 1); SCK idle 2 cycles after CS_n rises. Target: MOSI read 2 to 7 cycles after the sampling edge; MISO changes 5 to 8 cycles after a shifting edge; MISO on 18 cycles after CS_n falls, off 24 cycles after it rises; filler 0xFF; FIFOs of 16 | TASK tables and rules; judge `LIMITS`, `HALVES`, `MOSI_HOLD`, `WIN`, `T_ON`, `T_OFF`, `FILL` | SKS.5 (all four modes); mode 0 also SKS.4: `HALF_MIN, CS_SETUP, CS_HOLD, CS_IDLE, AFTER_ABORT = 10, 20, 2, 32, 48`, `<= 18`, `<= 24`, `5 <= d <= 8`, `setup` 2, `hold` 1 | "HALF_MIN, CS_SETUP, CS_HOLD, CS_IDLE, AFTER_ABORT = 10, 20, 2, 32, 48" | the project's own interface, not an outside fact |
| KS.13 | Numbers of the judge's own, where the brief gives a rule without a number: the first CS_n fall 64 cycles after the thread starts; a reply queued 2 cycles before CS_n falls counts for the frame's first byte; a run lasts 80 cycles after the last CS_n rise; MISO off 30 cycles after a frame broken off with SCK away from idle | TASK; judge `START`, `QUEUE_LEAD`, `TAIL`, `T_OFF_BREAK` | SKS.4: the mode-0 test starts its first frame after 32 cycles, queues a reply in the cycle CS_n falls, runs 60 cycles on, and gives its broken-off frames `t_dis=30` | "mm = master(t_dis=30)" | the judge's choices, each at or looser than what the mode-0 test asks of today's firmware; report.md says why |
| KS.14 | A thread acts every second cycle, reads a pad two cycles late, and its pin write is on the pad in the next cycle: why the master's edges are put on both parities and why MISO cannot follow an edge in fewer than 5 cycles | TASK "times"; judge `parity`, `WIN` | `docs/isa.md` section 1 | "Pin reads return the pad level after a two-flop synchroniser (two core cycles of latency)." | repository (the chip's manual) |
| KS.15 | In a `proto_judge.Rig` recording, and in the RTL run's, a change the master makes for cycle c is recorded at c + 1 and a change the core makes at the cycle it is on the pad. A Rig's first record is taken before the master's first call, with the ui pins at 0: CS_n reads low for one cycle | judge: its timing checks use the judge's own record of the pads, not `rig.edges`; `rtl_case`'s check only decodes and leaves out CS_n-low times with no whole byte | `tools/proto_judge.py` `Rig.__init__`, `Rig.step`; `test/test_catalogue.py` `Recorder.on_cycle` | "self.trace = [(0, m.pad())]" | repository (read in this session; shown by `test_spi_slave_selfcheck_rtl_case`) |
| KS.16 | `BP0`/`BP1` read one pin and branch in one slot; a blocking wait watches one pin (`WT0 WT1 WTR WTF p` and their timeout forms); `INW rd` reads all 16 pins in one slot and does not branch; no instruction waits on two pins. With that and KS.14 a thread can look at CS_n and SCK in turn, one pin every second cycle, and no closer. Such a reader always tells a frame broken off with SCK back 2 cycles after CS_n from one that ended 2 cycles after its trailing edge, and fails to in one alignment of four when SCK is back 1 cycle after CS_n | TASK broken-off rule (CPHA 1: the byte of a broken-off eighth bit may be reported or not when SCK is back exactly 1 cycle after CS_n rose); judge `may_report`, `RETURNS` | `docs/isa.md` section 1 and its instruction tables (SKS.4) | "`BP0`/`BP1` observe the synchronised pin level."; "block until a falling edge at p is observed"; "rd = {level[15:8], level[7:0]} (ui then uio)" | repository (the chip's manual) for the instructions; the conclusion is the session's argument, checked by enumerating such a reader over every alignment (report.md), not shown on any firmware |

## Outside judges: 10BASE-T (F-021 items 1 and 2, `docs/PEERS.md`)


Every source below was fetched with a plain curl on 2026-12-24 into
`fetch/` (or, for SPE.16 and SPE.17, read from the installed program or
package). Quotes are at most 15 words. "verified" means the quoted source
says it; every source here is secondary to IEEE 802.3, which could not be
fetched (PE.20), so no row is verified against the standard itself.

### Fact rows

| # | Fact | Where used | Source | Quote | Status |
|---|---|---|---|---|---|
| PE.1 | 10BASE-T runs at 10 Mbit/s: a bit is 100 ns, a half bit 50 ns (3 cycles at 60 MHz) | `peers_eth.BIT_NS`, `HALF_NS`; the decoder's bit clock | SPE.3 | "A 10BASE-T network works at 10Mbps" | verified (secondary) |
| PE.2 | Manchester doubles the symbol rate: two half-bit levels per bit | `peers_eth.halves()` | SPE.3 | "10BASE-T requires the bits to be "Manchester encoded"" | verified (secondary) |
| PE.3 | The 802.3 convention: a 1 is low then high (rising mid-bit change), a 0 high then low | `halves()`, `_burst()` (rising = 1), `test_manchester_convention` | SPE.3; SPE.8 | SPE.3: "A logical '1' is sent as a low bit followed by a high bit." SPE.8: "lower speed versions of IEEE 802.3 (Ethernet) standards" use low–high for 1 | verified (two secondaries agree) |
| PE.4 | "High" is the positive differential (TX+ above TX-) | `pair()`, `_level()`; the RX comparator mapping | the contract given to this judge; no fetched source states the sign convention of the pair | — | unverified (interpretation; `test_planted_fault_is_caught[invert]` shows the other sign fails) |
| PE.5 | Preamble seven 0x55 bytes, then the SFD 0xD5 | `PREAMBLE`; the SFD search ("first two 1s in a row"); `preamble_bits == 64` | SPE.2 | "Ethernet preamble/SFD (synchronizer): 55 55 55 55 55 55 55 D5" | verified (secondary) |
| PE.6 | Octets are sent least significant bit first | `bits_lsb_first()`, `bytes_lsb_first()` | SPE.7 | "within each octet, however, the least-significant bit is transmitted first." | verified (secondary, citing 802.3-2018 3.3) |
| PE.7 | The FCS is CRC-32/ISO-HDLC: poly 0x04C11DB7 reflected, init and xorout all ones, check 0xCBF43926 | `fcs()` (zlib's `binascii.crc32`), `test_fcs_vectors` | SPE.10 | "poly=0x04c11db7 init=0xffffffff refin=true refout=true xorout=0xffffffff check=0xcbf43926" | verified; computed: zlib gives the check value |
| PE.8 | The right-shifting CRC, appended least significant byte first and sent LSB first, is the 802.3 FCS on the wire; published vector: FCS `B3 31 88 1B` | `fcs()` (`struct.pack("<I", ...)`), `test_fcs_vectors` | SPE.7; SPE.2 | SPE.7: "transmit both data and the CRC least significant bit first, resulting in identical transmissions" | verified; computed: zlib on SPE.2's 60 bytes gives `B3 31 88 1B` |
| PE.9 | **Receive jitter:** a station must accept frames whose zero crossings are each off by up to ±13.5 ns: wide pulses 73 to 127 ns, narrow 23 to 77 ns | `JITTER_LIMIT_NS`; `encode()` refuses more; the jitter tests at the limit; the sweep | SPE.5 test 14.2.2 (and SPE.4), both citing IEEE 802.3-2008 14.3.1.3.1 | "accept packets with a maximum jitter allowance of 13.5 ns" | verified against the UNH-IOL suites (secondary); unverified against 802.3. SPE.4 says this test "is not currently performed" |
| PE.10 | **Clock tolerance:** each station's reference within ±100 ppm of nominal (so up to 200 ppm between two stations) | `PPM_LIMIT`; `encode()` refuses more; `test_rx_ppm_plus/minus`, `test_rx_jitter_ppm`; the TX rate check | SPE.11 (TI LMK61E0M datasheet, 8.4.2.2) | "within ±100 ppm of its nominal frequency" | **unverified** for 10BASE-T: a generic Ethernet statement in a clock vendor's datasheet, not clause 14 (none of the fetched clause 14 restatements gives a bit-rate tolerance; SPE.12, a PHY datasheet, only gives its own 50 ppm part requirement) |
| PE.11 | Inter-frame gap at least 96 bit times (9.6 us at 10 Mbit/s) | TX check `gaps >= 9600 ns`; the echo gap is reported | SPE.9 | "The standard minimum interpacket gap for transmission is 96 bit times" | verified (secondary) |
| PE.12 | A frame ends with the start of TP_IDL: positive for about 3 bit times, then idle | `TAIL_NS = 300` (encoder); TX check `tail_level == +1` (the length is reported, not judged) | SPE.3; SPE.4 test 14.1.7 (only "shall fit into the template defined in Figure 14-10") | SPE.3: "a positive pulse of about 3 bit-times, followed by an idle period" | unverified (the template's numbers are not in any fetched source) |
| PE.13 | Frame length 64 to 1518 bytes, destination to FCS: minimum transmission 64 octets, maximum payload 1500 | `MIN_FRAME`, `MAX_FRAME`; the round trips at 64, 1474, 1518 | SPE.7 | "a requirement for a minimum frame transmission of 64 octets" ; "IEEE standards specify a maximum payload of 1500 octets" | verified (secondary); 1518 = 14 + 1500 + 4, computed |
| PE.14 | Transmit timing: zero crossings at 8.0 and 8.5 BT after a trigger crossing within ±20 ns (without the twisted-pair model; ±11 ns with it) | TX check `max_dev_ns <= 20` (a fitted-grid deviation, not the UNH 8 BT window) | SPE.4 tests 14.1.10, 14.1.11 | "Zero crossings shall occur at 8.0 BT ±20 ns and 8.5 BT ±20 ns" | verified (secondary); the fitted grid is this judge's own stand-in |
| PE.15 | pcap: magic 0xa1b2c3d4, version 2.4, a 4-byte link-layer header type field; LINKTYPE_ETHERNET = 1 | `write_pcap()`, `test_pcap_header` | SPE.13; SPE.14 | SPE.14: "LINKTYPE_ETHERNET 1 DLT_EN10MB IEEE 802.3 Ethernet (10Mb, 100Mb, 1000Mb, and up)" | verified |
| PE.16 | The link-type field's top bits: FCS len (4 bits, in 16-bit words) and P (FCS length present); Ethernet's is 2 | `FCS_FIELD`, `test_pcap_header` | SPE.15 (SPE.13 has the same figure) | "Ethernet, for example, would have an FCS length value of 2" | verified |
| PE.17 | TShark 5.0.1's preferences: `eth.fcs` (heuristic, never, always) and `eth.check_fcs` (validate the FCS); `eth.fcs.status` is the checksum status field | `fcs_prefs()`, `tshark()`, `test_tshark_reports_bad_fcs_as_bad` | SPE.16 (TShark's own `-G defaultprefs`); SPE.6 (field reference: `eth.fcs.status` "2.2.0 to 5.0.1") | SPE.16: "Whether to validate the Frame Check Sequence" ; "One of: heuristic, never, always" | verified (the program itself); older Wireshark's `eth.assume_fcs` is a fallback from memory, unverified |
| PE.18 | `eth.fcs.status` values: 0 bad, 1 good (2 unverified, 3 not present) | `FCS_STATUS` | observed on TShark 5.0.1 (a bad FCS prints "[FCS Status: Bad]" and field value 0) | — | verified by observation for 0 and 1 only; 2, 3, 4 unverified (from memory) |
| PE.19 | Link test pulses every 16 ms ±8 ms while idle | not judged: every test is shorter than 16 ms; pulses are only classified and listed | SPE.4 test 14.1.1 | "All repeating link test pulses shall be transmitted every 16 ms ±8 ms." | verified (secondary); not used for a verdict |
| PE.20 | IEEE 802.3 itself was not fetched | everywhere a clause is cited | no SPE row (not kept): the Internet Archive's copy of `standards.ieee.org/getieee802/download/802.3-2005_section1.pdf` is IEEE's Terms of Use page, which must be accepted | "upon your acceptance of the following Terms of Use" | the terms were not accepted; nothing from the standard is used directly |
| PE.21 | scapy 2.8.0 adds no Ethernet FCS: `Ether()` has no FCS field (`FCSField` is used only by other layers) | `scapy_frame()` + `with_fcs()`: the FCS is zlib's | SPE.18 (the installed package's `scapy/layers/l2.py`, `scapy/fields.py`) | `FCSField("fcs", 0, fmt="!I")` appears only in `MPacketPreamble` in l2.py | verified (read in the installed source) |

### Source rows

| # | Document | URL | sha256 prefix | Fetched |
|---|---|---|---|---|
| SPE.1 | fpga4fun, "10BASE-T FPGA interface" part 1 | https://www.fpga4fun.com/10BASE-T1.html | `adf3b85dba07` | 2026-12-24 |
| SPE.2 | fpga4fun, part 2 (the published frame, preamble/SFD, checksum) | https://www.fpga4fun.com/10BASE-T2.html | `5ec50ec5c48f` | 2026-12-24 |
| SPE.3 | fpga4fun, part 3 (Manchester, link pulse, TP_IDL) | https://www.fpga4fun.com/10BASE-T3.html | `d049a0571485` | 2026-12-24 |
| SPE.4 | UNH-IOL, 10BASE-Te MAU Test Suite v1.1 (restates IEEE 802.3-2008 clause 14) | https://www.iol.unh.edu/sites/default/files/testsuites/ethernet/CL14_MAU/10BASE-Te_MAU_Test_Suite_v1.1.pdf | `eab3b626dd90` | 2026-12-24 |
| SPE.5 | UNH-IOL, Embedded MAU Test Suite v5.2 (the same tests; the ± glyph lost in its text) | https://www.iol.unh.edu/sites/default/files/testsuites/ethernet/CL14_MAU/MAU_Test_Suite_v5.2.pdf | `265bbef93ac5` | 2026-12-24 |
| SPE.6 | Wireshark display filter reference, `eth` | https://www.wireshark.org/docs/dfref/e/eth.html | `98a1dbb6a5e9` | 2026-12-24 |
| SPE.7 | Wikipedia, "Ethernet frame" | https://en.wikipedia.org/wiki/Ethernet_frame | `91aa5a7a8172` | 2026-12-24 |
| SPE.8 | Wikipedia, "Manchester code" | https://en.wikipedia.org/wiki/Manchester_code | `8985abf1ffe7` | 2026-12-24 |
| SPE.9 | Wikipedia, "Interpacket gap" | https://en.wikipedia.org/wiki/Interpacket_gap | `b2efb7fadbab` | 2026-12-24 |
| SPE.10 | RevEng CRC catalogue, 17 bits and up | https://reveng.sourceforge.io/crc-catalogue/17plus.htm | `73de6683711f` | 2026-12-24 |
| SPE.11 | Texas Instruments, LMK61E0M datasheet | https://www.ti.com/lit/ds/symlink/lmk61e0m.pdf | `781d25ead5e7` | 2026-12-24 |
| SPE.12 | Texas Instruments, DP83843 datasheet (a 10/100 PHY: its own 50 ppm clock requirement; not used for a limit) | https://www.ti.com/lit/ds/symlink/dp83843.pdf | `375dfba8351a` | 2026-12-24 |
| SPE.13 | tcpdump.org, pcap-savefile(5) | https://www.tcpdump.org/manpages/pcap-savefile.5.txt | `7820aa9849a9` | 2026-12-24 |
| SPE.14 | tcpdump.org, link-layer header types | https://www.tcpdump.org/linktypes.html | `87c0bfa93fb2` | 2026-12-24 |
| SPE.15 | IETF draft-ietf-opsawg-pcap-04, "PCAP Capture File Format" | https://www.ietf.org/archive/id/draft-ietf-opsawg-pcap-04.txt | `fc16e0758bcc` | 2026-12-24 |
| SPE.16 | TShark 5.0.1 (Git 87e776871a80), `tshark -G defaultprefs` output | `/opt/homebrew/bin/tshark` (saved as `fetch/tshark_5.0.1_defaultprefs.txt`) | `e827f04dd40e` | 2026-12-24 |
| SPE.17 | Wireshark wiki, "Ethernet" (FCS handling; the eth_withfcs dissectors) | https://wiki.wireshark.org/Ethernet | `7557dbcb4842` | 2026-12-24 |
| SPE.18 | scapy 2.8.0, installed package source (`scapy/layers/l2.py`, `scapy/fields.py`) | `/Users/ahanshah/Desktop/loom/.venv/lib/python3.13/site-packages/scapy/` | not hashed (read in place) | 2026-12-24 |

Also fetched and not relied on: the Wireshark user's guide preferences page
(`wireshark_wsug_prefs.html`, `28b65963ad2f`) and the tshark man page
(`tshark_man.html`, `db15fb354c04`).

Refused, not fetched: IEEE 802.3-2005 section 1 through the Internet
Archive (`web.archive.org/web/20160304052421id_/...802.3-2005_section1.pdf`)
served IEEE's Terms of Use acceptance page instead of the PDF; the terms
were not accepted and the copy was deleted (PE.20).

## Outside judges: the USB host (F-021 item 4, `docs/PEERS.md`)


Every row was written from a copy fetched on 2026-12-24 by plain curl (or
`gh api` for repository metadata), kept in
/Users/ahanshah/keyer-factory/peers/usb/fetch/. Quotes are at most 15 words.
"verified" means the quote was read in the fetched copy named in Source.

### Fact rows

| Row | Fact | Where used | Source | Quote | Status |
|---|---|---|---|---|---|
| PU.1 | The host packet layer is usbhostslave, Steve Fielding's USB 1.1 host and function core, an OpenCores project mirrored on GitHub by freecores. | report, scripts/peers_usb_fetch.sh, test/peers_usb_tb.v | SPU.1 (RTL/wrapper/usbHost.v header) | "This file is part of the usbhostslave opencores effort." | verified |
| PU.2 | Its version is 2.2 (register HOST_SLAVE_VERSION_REG reads 0x22; the run read 0x22). | report, test_peers_usb.py | SPU.1 (RTL/include/usbHostSlave_h.v); SPU.2 (commit list) | "`define USBHOSTSLAVE_VERSION_NUM 8'h22" / "usbhostslave Version 2.2 - Fixed bugs in low speed communications via hub." | verified |
| PU.3 | Its license is the GNU LGPL 2.1 or later. | report, fetch script | SPU.1 (every RTL file header) | "either version 2.1 of the License, or (at your option) any later version." (of the "GNU Lesser General Public License") | verified |
| PU.4 | usbhostslave supports low speed as a host, and was tested with a low-speed keyboard. | model choice | SPU.1 (doc/README.txt, version 0.7 note) | "with full speed flash dongle, low speed keyboard, and a PC in full and low speed modes." | verified |
| PU.5 | usbhostslave's host waits 18 bit times for a response, sampling LS at 32 clocks of 48 MHz a bit. | test_peers_usb.py (time-out verdicts) | SPU.1 (RTL/include/usbSerialInterfaceEngine_h.v) | "`define RX_PACKET_TOUT 18" and "`define LS_OVER_SAMPLE_RATE 32" | verified |
| PU.6 | usbhostslave's usbClk is 48 MHz within 0.25 %. | test_peers_usb.py HCLK_PS | SPU.1 (RTL/wrapper/usbHost.v) | "input usbClk;              //usb clock. 48Mhz +/-0.25%" | verified |
| PU.7 | A low-speed device has its pull-up resistor on D-. | peers_usb_tb.v (the board's pull-up) | SPU.5 (usb_20.pdf section 7.1.5.1) | "Low-speed devices are terminated as shown in Figure 7-21 with the pull-up resistor on the D- line." | verified |
| PU.8 | The pull-up is 1.5 kOhm +-5 %, and the host's pull-downs (D+ and D-) 15 kOhm +-5 %. | peers_usb_tb.v (the idle levels) | SPU.5 (Table 7-7 rows RPU, RPD; section 7.1.5) | "On downstream facing ports, RPD resistors (15 kΩ ±5%) must be connected from D+ and D- to ground." | verified |
| PU.9 | At low speed J is differential 0 (D- high, D+ low) and K differential 1; idle is D- high. | peers_usb_tb.v, test_peers_usb.py (LINE_LS) | SPU.5 (Table 7-2) | "Data J state: Low-speed Differential “0”" ; "Differential “0” D- > VOH (min) and D+ < VOL (max)" | verified |
| PU.10 | EOP is SE0 for about 2 bit times, then J for 1 bit time. | the firmware contract (cross-check only) | SPU.5 (Table 7-2) | "SE0 for approximately 2 bit times followed by a J for 1 bit time" | verified |
| PU.11 | The host drives reset for at least 10 ms (TDRST); a root port's reset is at least 50 ms (TDRSTR). | report (the harness's 200 us reset is shorter: stated) | SPU.5 (section 7.1.7.5) | "The reset signaling must be driven for a minimum of 10ms (TDRST)." | verified |
| PU.12 | A device that sees SE0 for more than 2.5 us may take it as a reset (TDETRST). | report (why a 200 us reset is enough for a device) | SPU.5 (section 7.1.7.5) | "sees an SE0 on its upstream facing port for more than 2.5 µs (TDETRST)" | verified |
| PU.13 | A low-speed function transmits at 1.50 Mb/s +-1.5 % (TLDRATE). | report (the chip's 40 clocks a bit at 60 MHz is the nominal rate; the host's clock is 48 MHz -0.0016 %) | SPU.5 (section 7.1.11) | "transmitting (TLDRATE) is 1.50 Mb/s ±1.5% (15,000 ppm)" | verified |
| PU.14 | The host waits at least 18 bit times for a response; a device must answer within 6.5 bit times (detachable cable, TRSPIPD1). | report | SPU.5 (sections 7.1.18.1, 7.1.19.1) | "The host will wait at least 18 bit times for a response to start" | verified |
| PU.15 | The host stack is TinyUSB 0.21.0 (tag 0.21.0 = commit dae3f9a366bf). | report, fetch script | SPU.3 (src/tusb_option.h); SPU.4 (`gh api .../git/ref/tags/0.21.0`) | "#define TUSB_VERSION_MINOR     21" | verified |
| PU.16 | TinyUSB is MIT licensed. | report, fetch script | SPU.3 (LICENSE) | "The MIT License (MIT)" | verified |
| PU.17 | TinyUSB's usbh.c enumerates by itself: 8 bytes of the device descriptor at address 0, SET_ADDRESS, the full descriptor, the string language ID, the configuration (9 bytes, then full), SET_CONFIGURATION. | report, the step table | SPU.3 (src/host/usbh.c, process_enumeration) | "Get first 8 bytes of device descriptor for control endpoint size" | verified |
| PU.18 | TinyUSB's waits: 150 ms debounce, 50 ms root reset, 2 ms after it, 10 ms recovery, 2 ms after SET_ADDRESS. | test_peers_usb.py IDLE_US_PER_MS (compressed) | SPU.3 (src/host/usbh.c, the ENUM_*_DELAY_MS enum) | "ENUM_RESET_ROOT_DELAY_MS           = 50,  // T(DRSTr)  minimum 50 ms for reset from root port" | verified |
| PU.19 | TinyUSB retries a failed control transfer up to 3 times, then fails it; a failed transfer ends the enumeration. | report (the fault verdicts) | SPU.3 (src/host/usbh.c) | "USBH_CONTROL_RETRY_MAX = 3," | verified |
| PU.20 | TinyUSB rejects a device descriptor whose type is not DEVICE or whose bMaxPacketSize0 is below 8. | test_peers_usb.py badlen | SPU.3 (src/host/usbh.c, ENUM_SET_ADDR) | "if (!(desc_device->bDescriptorType == TUSB_DESC_DEVICE && desc_device->bMaxPacketSize0 >= 8))" | verified |
| PU.21 | TinyUSB's HID host sends SET_IDLE, then SET_PROTOCOL (boot by default, on a boot interface), then GET_DESCRIPTOR of the report descriptor. | report, the step table | SPU.3 (src/class/hid/hid_host.c) | "static uint8_t _hidh_default_protocol = HID_PROTOCOL_BOOT;" | verified |
| PU.22 | A boot keyboard report is modifier, reserved, 6 keycodes; keycode 0x04 is 'a'. | test_peers_usb.py (the expected report) | SPU.3 (src/class/hid/hid.h) | "uint8_t keycode[6]; /**< Key codes of the currently pressed keys. */" ; "{'a'   , 'A'    }, /* 0x04 */" | verified |
| PU.23 | TinyUSB's example hid_app.c asks for a report when a HID interface mounts and prints the key. | report | SPU.3 (examples/host/cdc_msc_hid/src/hid_app.c) | "// tuh_hid_report_received_cb() will be invoked when report is available" | verified |
| PU.24 | Rejected: ultraembedded core_usb_host is full speed only; its Linux driver says low speed is unsupported. | report (rejected) | SPU.6 (README.md, linux/ue11-hcd.c) | "Only tested for USB-FS (Full Speed / 12Mbit/s) only." ; "// NOTE: Low speed devices are not supported!" | verified |
| PU.25 | Rejected: Antmicro's cocotb_usb host model is full speed: it drives J as D+ high and is clocked at 48 MHz, four samples a 12 Mb/s bit, written for cocotb 1 (yield, fork). | report (rejected) | SPU.7 (cocotb_usb/host.py) | "# Packet gets multiplied by 4x so we can send using the" | verified |
| PU.26 | Rejected: Linux's USB/IP vhci_hcd answers SET_ADDRESS itself, so the request would not reach the chip; Linux's control-message time-out is 5000 ms of real time. | report (rejected) | SPU.8 (drivers/usb/usbip/vhci_hcd.c, include/linux/usb.h) | "case USB_REQ_SET_ADDRESS:" ... "goto no_need_xmit;" ; "#define USB_CTRL_GET_TIMEOUT	5000" | verified |
| PU.27 | Rejected: SpinalHDL's UsbOhci is an OHCI controller with a low/full-speed hub PHY (lowSpeed signals); it needs an OHCI driver and DMA memory, and SpinalHDL's licence field on GitHub is not a single SPDX id. | report (rejected) | SPU.9 (lib/src/main/scala/spinal/lib/com/usb/phy/UsbHubLsFs.scala; repo metadata) | "val lowSpeed = Bool()" | verified |
| PU.28 | Rejected: Pico-PIO-USB supports a low-speed host, but on the RP2040's PIO. | report (rejected) | SPU.10 (README.md) | "USB host/device implementation using PIO of raspberry pi pico (RP2040)." | verified |
| PU.29 | No cocotb USB host extension was found on PyPI under cocotbext-usb, cocotb-usb or cocotbext-usb2 (HTTP 404). | report (rejected) | SPU.11 (pypi.org JSON API) | (HTTP status 404) | verified |
| PU.30 | Keyer's firmware contract (pins, the descriptors it answers, the key event format) | test_peers_usb.py, report | the task brief from the project owner, 2026-12-24 (inside the repository's process, not an outside fact) | - | not an outside fact |
| PU.31 | A real host sends a low-speed keep-alive (an EOP) every frame (1 ms); the harness sends none, and with the host's clock compressed no device suspend time (3 ms) passes. | report (harness limits) | not fetched in this session | - | unverified |
| PU.32 | A real host controller (OHCI) retries a failed transaction up to three times in hardware before reporting an error. | test/peers_usb/hcd_sim.c header | not fetched in this session | - | unverified |

### Source rows

| Row | Document | URL | sha256 (prefix) | Fetched |
|---|---|---|---|---|
| SPU.1 | freecores/usbhostslave at commit 3508a22f1c3df7cd3c86fd2e6e6a12e025c90305 (codeload tarball) | https://codeload.github.com/freecores/usbhostslave/tar.gz/3508a22f1c3df7cd3c86fd2e6e6a12e025c90305 | 64937e6e8c0da7c4 | 2026-12-24 (fetched twice, same sha256) |
| SPU.2 | freecores/usbhostslave commit list (repo metadata) | `gh api repos/freecores/usbhostslave/commits` | - (API JSON, not kept) | 2026-12-24 |
| SPU.3 | hathach/tinyusb at commit dae3f9a366bfcddbf9dcf1b48d7500286a849539 (codeload tarball; the tree equals the tag 0.21.0 tarball, compared file by file) | https://codeload.github.com/hathach/tinyusb/tar.gz/dae3f9a366bfcddbf9dcf1b48d7500286a849539 | efcaf00d35fc8f0e | 2026-12-24 |
| SPU.4 | hathach/tinyusb tag 0.21.0 ref and release list | `gh api repos/hathach/tinyusb/git/ref/tags/0.21.0`, `.../releases` | - (API JSON) | 2026-12-24 |
| SPU.5 | USB 2.0 Specification, usb_20.pdf inside usb_20_20250603.zip, linked from https://www.usb.org/document-library/usb-20-specification | https://www.usb.org/sites/default/files/usb_20_20250603.zip | zip 5fe9c53c04033818; usb_20.pdf d39698a33486c399 | 2026-12-24 |
| SPU.6 | ultraembedded/core_usb_host at commit 81eb9f131dbb434a9047ae074fea5c31ef46ce5d | https://codeload.github.com/ultraembedded/core_usb_host/tar.gz/81eb9f131dbb434a9047ae074fea5c31ef46ce5d | dc289a1bde038e82 | 2026-12-24 |
| SPU.7 | antmicro/usb-test-suite-cocotb-usb at commit efdd024d6a28ea954d436d0579ccfa0ad44cfe07 | https://codeload.github.com/antmicro/usb-test-suite-cocotb-usb/tar.gz/efdd024d6a28ea954d436d0579ccfa0ad44cfe07 | 4a235e9c46cbeb87 | 2026-12-24 |
| SPU.8 | torvalds/linux at commit 19ccdec18fd37b0d8444f1eccf231f2e344450a2: drivers/usb/usbip/vhci_hcd.c, include/linux/usb.h | https://raw.githubusercontent.com/torvalds/linux/19ccdec18fd37b0d8444f1eccf231f2e344450a2/drivers/usb/usbip/vhci_hcd.c (and .../include/linux/usb.h) | vhci_hcd.c b55ea7dddb6e8d72; usb.h d433448251663738 | 2026-12-24 |
| SPU.9 | SpinalHDL/SpinalHDL at commit 22caf89b18b42261b62742c2303ee9b137076573: UsbHubLsFs.scala; repo metadata | https://raw.githubusercontent.com/SpinalHDL/SpinalHDL/22caf89b18b42261b62742c2303ee9b137076573/lib/src/main/scala/spinal/lib/com/usb/phy/UsbHubLsFs.scala | 815315736e1e5a64 | 2026-12-24 |
| SPU.10 | sekigon-gonnoc/Pico-PIO-USB at commit 619cbf2d22bb07fe57a8c728c0a3d17b055db9d3: README.md | https://raw.githubusercontent.com/sekigon-gonnoc/Pico-PIO-USB/619cbf2d22bb07fe57a8c728c0a3d17b055db9d3/README.md | 3224d41a04d7bfec | 2026-12-24 |
| SPU.11 | PyPI JSON API for cocotbext-usb, cocotb-usb, cocotbext-usb2 (404) and usb-protocol (200, 0.9.2, BSD) | https://pypi.org/pypi/<name>/json | - | 2026-12-24 |
| SPU.12 | usb.org USB 2.0 document page (to find the current zip) | https://www.usb.org/document-library/usb-20-specification | 10ad3f77f6d5f951 | 2026-12-24 |

The zip of SPU.5 also contains an adopters agreement PDF; it was not opened
or accepted. Only usb_20.pdf was read.

## Outside judges: the ARP and ping responder (F-021 item 3, `fw/eth_10bt_arp_ping.s`, `docs/PEERS.md`)


Every source below was fetched with a plain curl on 2026-12-24 into `fetch/`
(no header or user agent changed, no account, no terms). The hash is the
sha256 of the file as saved. The 10BASE-T wire facts are not fetched here:
they come from the parallel 10BASE-T judge's sources (its PE rows) and are
listed as such.

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SPR.1 | RFC 826, An Ethernet Address Resolution Protocol | https://www.rfc-editor.org/rfc/rfc826.txt | 01bc62fe6a37e90f | 2026-12-24 |
| SPR.2 | RFC 791, Internet Protocol | https://www.rfc-editor.org/rfc/rfc791.txt | 6cfb387fcecfc1b7 | 2026-12-24 |
| SPR.3 | RFC 792, Internet Control Message Protocol | https://www.rfc-editor.org/rfc/rfc792.txt | 58714393ded142ba | 2026-12-24 |
| SPR.4 | RFC 1071, Computing the Internet Checksum | https://www.rfc-editor.org/rfc/rfc1071.txt | e10dfd6816447843 | 2026-12-24 |
| SPR.5 | RFC 1624, Computation of the Internet Checksum via Incremental Update | https://www.rfc-editor.org/rfc/rfc1624.txt | 19a315a615937066 | 2026-12-24 |
| SPR.6 | RFC 1918, Address Allocation for Private Internets | https://www.rfc-editor.org/rfc/rfc1918.txt | 56c43465298772bc | 2026-12-24 |
| SPR.7 | RFC 894, IP Datagrams over Ethernet Networks | https://www.rfc-editor.org/rfc/rfc894.txt | be88b9301e53f986 | 2026-12-24 |
| SPR.8 | RFC 5227, IPv4 Address Conflict Detection | https://www.rfc-editor.org/rfc/rfc5227.txt | bfe6de915c68fddf | 2026-12-24 |
| SPR.9 | RFC 1122, Requirements for Internet Hosts: Communication Layers | https://www.rfc-editor.org/rfc/rfc1122.txt | 9f526e6bebc86832 | 2026-12-24 |
| SPR.10 | IANA IEEE 802 Numbers (EtherTypes) | https://www.iana.org/assignments/ieee-802-numbers/ieee-802-numbers.txt | c6019ad481530e36 | 2026-12-24 |
| SPR.11 | IANA ARP Parameters | https://www.iana.org/assignments/arp-parameters/arp-parameters.txt | a45934a454d1a40d | 2026-12-24 |
| SPR.12 | IANA Protocol Numbers | https://www.iana.org/assignments/protocol-numbers/protocol-numbers.txt | 0ead2d95b73b81f5 | 2026-12-24 |
| SPR.13 | iputils ping manual page source, tag 20250605 (latest release) | https://raw.githubusercontent.com/iputils/iputils/20250605/doc/ping.xml | aea641ae60e6eee4 | 2026-12-24 |
| SPR.14 | iputils arping manual page source, tag 20250605 | https://raw.githubusercontent.com/iputils/iputils/20250605/doc/arping.xml | e239072667b8f5b2 | 2026-12-24 |
| SPR.15 | iputils ping/ping.c, tag 20250605 | https://raw.githubusercontent.com/iputils/iputils/20250605/ping/ping.c | cbda22a3d1612ad1 | 2026-12-24 |
| SPR.16 | iputils ping/ping_common.c, tag 20250605 | https://raw.githubusercontent.com/iputils/iputils/20250605/ping/ping_common.c | 6b20a7ca5a76c1b4 | 2026-12-24 |
| SPR.17 | iputils arping.c, tag 20250605 | https://raw.githubusercontent.com/iputils/iputils/20250605/arping.c | 4d4013feb6bdfbf8 | 2026-12-24 |
| SPR.18 | scapy doc/scapy/usage.rst, tag v2.8.0 | https://raw.githubusercontent.com/secdev/scapy/v2.8.0/doc/scapy/usage.rst | 99c35c17de86af18 | 2026-12-24 |
| SPR.19 | scapy scapy/layers/l2.py, tag v2.8.0 (identical, line endings aside, to the installed 2.8.0) | https://raw.githubusercontent.com/secdev/scapy/v2.8.0/scapy/layers/l2.py | f8bc390e9cd3ee0d | 2026-12-24 |
| SPR.20 | scapy scapy/layers/inet.py, tag v2.8.0 (same check) | https://raw.githubusercontent.com/secdev/scapy/v2.8.0/scapy/layers/inet.py | 41eb7b54d61f5e7a | 2026-12-24 |
| SPR.21 | scapy scapy/packet.py, tag v2.8.0 (same check) | https://raw.githubusercontent.com/secdev/scapy/v2.8.0/scapy/packet.py | 1abcfcadb30c92ce | 2026-12-24 |
| SPR.22 | Linux net/ipv4/ip_input.c, tag v6.12 | https://raw.githubusercontent.com/torvalds/linux/v6.12/net/ipv4/ip_input.c | 9edfc278895d99c3 | 2026-12-24 |
| SPR.23 | Linux net/ipv4/icmp.c, tag v6.12 | https://raw.githubusercontent.com/torvalds/linux/v6.12/net/ipv4/icmp.c | 5ffc1e0623934dd4 | 2026-12-24 |
| SPR.24 | Linux net/ipv4/arp.c, tag v6.12 (fetched; no row uses it yet) | https://raw.githubusercontent.com/torvalds/linux/v6.12/net/ipv4/arp.c | dcff0b410298b7fc | 2026-12-24 |

The GitHub runner's kernel and iputils versions are not known yet; SPR.15
to SPR.17 and SPR.22 to SPR.23 are the current upstream code, and phase 2
must record the runner's versions (`uname -r`, `ping -V`).

### Facts

| id | fact | used at | source | quote (at most 15 words) | status |
|---|---|---|---|---|---|
| PR.1 | ARP packet: hrd (16 bits), pro (16), hln (8), pln (8), op (16), sha, spa, tha, tpa, no padding between addresses. | TASK ARP fields; judge ARP builder | SPR.1 | "There are no padding bytes between addresses." | verified |
| PR.2 | hrd, pro and op are sent most significant byte first. | TASK byte order | SPR.1 | "only 3 byte pairs are defined to be words (ar$hrd, ar$pro and ar$op)" | verified |
| PR.3 | op REQUEST = 1, REPLY = 2; hrd Ethernet = 1. | TASK ARP fields | SPR.1, SPR.11 | "ares_op$REQUEST (= 1, high byte transmitted first) and" | verified |
| PR.4 | A request is answered when the receiver is the target protocol address, and discarded otherwise. | TASK what to answer | SPR.1 | "?Am I the target protocol address?" | verified |
| PR.5 | The reply swaps the address fields, puts the local addresses in the sender fields, sets op to REPLY. | TASK ARP reply | SPR.1 | "putting the local hardware and protocol addresses in the sender fields." | verified |
| PR.6 | The reply goes to the new target hardware address (the requester's sha). | TASK ARP reply, Ethernet destination | SPR.1 | "Send the packet to the (new) target hardware address on" | verified |
| PR.7 | The Ethernet broadcast address is all ones. | TASK which frames are accepted | SPR.1 | "all ones in the case of the 10Mbit Ethernet" | verified |
| PR.8 | EtherTypes: 0x0800 IPv4, 0x0806 ARP, 0x86DD IPv6. | TASK dispatch and ignore list | SPR.10 | "0806 - - Address Resolution Protocol (ARP)" | verified |
| PR.9 | ARP hardware type 1 is Ethernet. | TASK ARP fields | SPR.11 | "1     Ethernet (10Mb)" | verified |
| PR.10 | IP over Ethernet: type 0x0800; data field at least 46 octets. | TASK padding to 60 bytes before the FCS | SPR.7 | "data field of a packet sent over an Ethernet is 46 octets" | verified |
| PR.11 | Padding is zero octets and is not counted in the IP total length. | TASK reply padding; ignoring request padding | SPR.7 | "(with octets of zero) to meet the Ethernet minimum frame size." | verified |
| PR.12 | IP version 4; IHL counts 32-bit words, at least 5. | TASK request checks (IHL 5 required) | SPR.2 | "the minimum value for a correct header is 5." | verified |
| PR.13 | Total Length is the datagram's length in octets, header and data. | TASK data length = total length - 28 | SPR.2 | "Total Length is the length of the datagram, measured in octets," | verified |
| PR.14 | Flags: bit 0 reserved, DF, MF; then a 13-bit fragment offset. | TASK fragments ignored | SPR.2 | "Bit 2: (MF) 0 = Last Fragment, 1 = More Fragments." | verified |
| PR.15 | A datagram with TTL 0 must be destroyed. | TASK reply TTL 1 to 255 | SPR.2 | "If this field contains the value zero, then the datagram must be destroyed." | verified |
| PR.16 | Header checksum: ones' complement of the ones' complement sum of the header's 16-bit words, the field taken as zero. | TASK IP checksum | SPR.2 | "one's complement of the one's complement sum of all 16 bit words" | verified |
| PR.17 | IP protocol 1 is ICMP. | TASK request checks | SPR.12 | "1    ICMP               Internet Control Message" | verified |
| PR.18 | Echo message: type 8; echo reply: type 0; code 0; then checksum, identifier, sequence number, data. | TASK ICMP fields | SPR.3 | "0 for echo reply message." | verified |
| PR.19 | A reply reverses the addresses, sets type 0 and recomputes the checksum. | TASK ping reply | SPR.3 | "the source and destination addresses are simply reversed," | verified |
| PR.20 | ICMP checksum covers the ICMP message from the type; an odd length is padded with a zero octet. | TASK ICMP checksum | SPR.3 | "If the total length is odd, the received data is padded with one octet of zeros" | verified |
| PR.21 | The data of the echo must be returned in the reply. | TASK echoed fields | SPR.3 | "The data received in the echo message must be returned in the echo reply message." | verified |
| PR.22 | Every host MUST implement an Echo server; the reply MUST include all the request's data. | report (what this responder does not meet: pings over 8 data bytes are ignored) | SPR.9 3.2.2.6 | "Data received in an ICMP Echo Request MUST be entirely included" | verified |
| PR.23 | An Echo Request to an IP broadcast or multicast address MAY be silently discarded. | TASK ignore list | SPR.9 3.2.2.6 | "destined to an IP broadcast or IP multicast address MAY be silently discarded." | verified |
| PR.24 | The reply's source address is the request's specific destination. | TASK reply source 10.42.0.2 | SPR.9 3.2.2.6 | "The IP source address in an ICMP Echo Reply MUST be the same" | verified |
| PR.25 | A host MUST verify the IP header checksum and silently discard a bad one; version not 4 is discarded. | TASK request checks | SPR.9 3.2.1.1, 3.2.1.2 | "A host MUST verify the IP header checksum on every received" | verified |
| PR.26 | Ones' complement addition uses an end-around carry. | TASK checksum arithmetic | SPR.4 | "computed by means of an "end around carry"" | verified |
| PR.27 | The sum may be taken in any order if byte parity is kept, so swapping the two 4-byte addresses leaves it unchanged. | report (checksum reasoning) | SPR.4 | "As long as the even/odd assignment of bytes is respected" | verified |
| PR.28 | Incremental update: HC' = ~(~HC + ~m + m'). | report (type 8 to 0 needs the old checksum and no data) | SPR.5 Eqn. 3 | "= ~(~HC + ~m + m')" | verified |
| PR.29 | 10.0.0.0/8 is private address space. | TASK addresses | SPR.6 | "10.0.0.0        -   10.255.255.255  (10/8 prefix)" | verified |
| PR.30 | A first MAC octet with bit 1 set is a locally administered address and bit 0 set is a group (multicast) address, so 02:... is a local unicast MAC. | TASK addresses; multicast rule | IEEE 802 (not fetched) | - | unverified |
| PR.31 | An ARP Probe has sender IP all zeroes. | report (probes not tested; answered like any request) | SPR.8 2.1.1 | "'sender IP address' field MUST be set to all zeroes" | verified |
| PR.32 | ping exits with code 1 if it receives no reply at all. | TASK Linux check | SPR.13 | "does not receive any reply packets at all it will exit with code 1." | verified |
| PR.33 | ping's default is 56 data bytes. | TASK and report (default ping is ignored) | SPR.13 | "default is 56, which translates into 64 ICMP data bytes" | verified |
| PR.34 | ping takes a reply when it is of type ECHOREPLY with its own identifier (raw socket; the kernel matches for a datagram socket). | TASK identifier echoed | SPR.15, SPR.16 | "if (!is_ours(rts, sock, icp->un.echo.id))" | verified |
| PR.35 | ping does not count a reply whose ICMP checksum fails, and counts a repeated sequence as a duplicate. | TASK checksum, one reply per request | SPR.16 gather_statistics | "++rts->nrepeats;" | verified |
| PR.36 | ping compares data from byte 16 on (after its timestamp) and times replies when it sends at least 16 data bytes. | report and judge (for 0 to 8 bytes ping checks no data: scapy must) | SPR.15, SPR.16 | "if (rts->datalen >= (int)sizeof(struct timeval))	/* can we time transfer */" | verified |
| PR.37 | arping broadcasts first and sends unicast after a reply. | TASK unicast ARP requests answered | SPR.14 | "Normally arping starts from sending broadcast, and switch to unicast after reply received." | verified |
| PR.38 | arping -w with -c exits 0 if count replies arrive before the deadline. | TASK Linux check | SPR.14 | "exit with status 0 if count replies are received before the deadline expiration" | verified |
| PR.39 | arping accepts a reply when spa is the address asked, tpa its own address, tha its own MAC, pln 4. | TASK ARP reply fields | SPR.17 recv_pack | "if (src_ip.s_addr != ctl->gdst.s_addr)" | verified |
| PR.40 | scapy Ether.answers: same type, then the payloads answer. | judge | SPR.19 | "if self.type == other.type:" | verified |
| PR.41 | scapy ARP.answers: op is the request's op + 1 and psrc matches the request's pdst. | judge | SPR.19 | "if self.op != other.op + 1:" | verified |
| PR.42 | scapy IP.answers (checkIPaddr): reply dst = request src, reply src = request dst, same proto. | judge | SPR.20 | "elif (self.dst != other.src):" | verified |
| PR.43 | scapy ICMP.answers: type pair (8, 0) and equal id and seq; no checksum or data check. | judge (checksums and data checked separately) | SPR.20 | "self.id == other.id and" | verified |
| PR.44 | srp() sends and receives at layer 2. | judge (the local judge uses scapy's matching, not its sockets) | SPR.18 | "The function srp() do the same for layer 2 packets" | verified |
| PR.45 | Linux drops IPv4 with IHL < 5 or version not 4, checks the header checksum, and trims to Total Length. | TASK padding; reply header | SPR.22 ip_rcv_core | "Our transport medium may have padded the buffer out." | verified |
| PR.46 | Linux drops frames addressed to another host's MAC. | TASK reply destination MAC | SPR.22 | "if (skb->pkt_type == PACKET_OTHERHOST) {" | verified |
| PR.47 | Linux validates the ICMP checksum on receive. | TASK ICMP checksum | SPR.23 icmp_rcv | "if (skb_checksum_simple_validate(skb))" | verified |

### Wire facts: from the 10BASE-T judge (PE rows)

Not fetched here; the 10BASE-T judge owns their sources
(/Users/ahanshah/keyer-factory/peers/eth/facts.md). Phase 2 cites the PE id
each row rests on; the status is that PE row's status. The wire code itself
(tools/peers_eth.py) is that judge's, used unchanged.

| id | fact | used at | PE rows |
|---|---|---|---|
| PR.W1 | 10 Mbit/s Manchester, IEEE 802.3 convention (the serializer's "a 1 is low then high"), least significant bit of each byte first. | TASK pins | PE.1, PE.2, PE.3, PE.6 |
| PR.W2 | Preamble 7 octets 0x55, then the SFD 0xD5. | TASK reply framing | PE.5 |
| PR.W3 | FCS: CRC-32 (reflected, init all ones, complemented), over destination MAC to the end of the padding, sent least significant bit first. | TASK FCS | PE.7, PE.8 |
| PR.W4 | Frame 64 to 1518 octets from destination MAC to FCS (60 to 1514 before the FCS). | TASK padding; judge frames | PE.13 |
| PR.W5 | Inter-frame gap 96 bit times (9.6 us). | TASK timing | PE.11 |
| PR.W6 | Link test pulses every 16 ms +- 8 ms while idle, and 16 +- 8 ms from the start of TP_IDL to the first; pulse about 100 ns. | TASK link pulses | PE.19 (pulse width: no PE row; 6 cycles, 4 to 9 accepted, is this judge's choice) |
| PR.W7 | A frame ends with TP_IDL (positive for about 2 to 3 bit times, then idle). | TASK frame end; the serializer's tail | PE.12 |
| PR.W8 | Receive jitter: zero crossings up to +-13.5 ns off; the judge drives 4 ns (the frozen receiver's measured tolerance is lower, FB-039), 8 ns reported. | judge `JITTER_NS`, `test_report_jitter_8ns` | PE.9 |
| PR.W9 | Clock tolerance +-100 ppm; the judge drives +100 and -100 ppm, and checks Keyer's replies within it. | judge `PPM`, `check_reply` | PE.10 |
| PR.W10 | Transmit timing: crossings within 20 ns of the grid. | `check_reply` (`pe.timing`) | PE.14 |
| PR.W11 | pcap files with the FCS; TShark checks the FCS. | judge `save()`, the workflow | PE.15 to PE.18 |
| PR.W12 | scapy adds no FCS: the judge appends it (`pe.with_fcs`). | `wire_bytes()` | PE.21 |

### Facts the TAP mode uses (phase 2): unverified, from memory

None of these was fetched in this session; test/test_peers_net.py and
.github/workflows/peers_net.yaml say so at the point of use. The first
GitHub run is the check: a wrong value fails loudly (attach error, sysctl
error, no pcap).

| id | fact | used at | status |
|---|---|---|---|
| PR.T1 | TUNSETIFF is 0x400454CA; IFF_TAP 0x0002; IFF_NO_PI 0x1000 (linux/if_tun.h). | `TapDevice` | unverified |
| PR.T2 | `ip tuntap add dev tap0 mode tap user U` makes a persistent TAP device that user U can attach to without privileges. | workflow `tap` | unverified |
| PR.T3 | `net.ipv4.neigh.<dev>.retrans_time_ms`, `base_reachable_time_ms`, `delay_first_probe_time` exist and widen the ARP retransmit and probe times; `net.ipv6.conf.<dev>.disable_ipv6=1` stops IPv6 on the device. | workflow `tap` | unverified |
| PR.T4 | Ubuntu's tcpdump opens its -w file before dropping privileges, and its AppArmor profile allows writing files named *.pcap. | workflow `tap` | unverified |
| PR.T5 | A GitHub Actions `run` step with no `shell` runs `bash -e {0}` (no pipefail). | workflow steps that pipe | unverified |
| PR.T6 | The runner's user has passwordless sudo (`sudo -n` works). | `KEYER_PEERS_TAP_SUDO` default | unverified |

### Repository facts (not external; for the record)

| id | fact | source |
|---|---|---|
| HW.1 | Manchester mode receives on pin 11 + k (ui3 for k = 0), with its own previous-level flop; SERIALIZER.md still says the pair. | tools/keyersim.py `_ser_rx` (SEMANTICS 0.12 15.9 (a)); DECISIONS D-092 |
| HW.2 | Capture group 7 stores each received byte as `{8'h00, byte}` instead of handing it to SERRX; replay group 7 loads `{7'b0, mark, byte}` into the holding register, mark = in the CRC. So captured bytes replay outside the CRC. | keyersim `_cap7_byte`, `_cr_cycle`; D-092 (c) |
| HW.3 | The transmitter appends the CRC if any byte of the frame was marked, computed over the marked bytes and no others. | keyersim `_ser_tx` (tx_app, tx_c) |
| HW.4 | Capture and replay use the memory port in slots of a stopped thread, never a running one. | CAPTURE.md 1 |
| HW.5 | No instruction reads or writes program memory; eight registers per thread. | isa.md 1, 4 |

## Round 2: the pool's sources (docs/ROUND2.md section 2)

One primary source for each of the 110 protocols of round 2's pool, fetched
2026-12-28 with plain curl (branch `round2`). SP<n> is pool number n. "Where"
is the page or section that defines the signal on the wire; the wording was
matched by script against the fetched file, and the sha256 is its first 16
digits. The copies are not committed. A protocol's own facts are in its
section "Round 2 order <k>" once it is drawn (sources `SKR<k>.<n>`, facts
`KR<k>.<n>`).

| # | Id | Document, publisher | URL | sha256 | Where | Source wording |
|---|---|---|---|---|---|---|
| SP1 | `ac97` | Audio Codec '97 Component Specification, Revision 2.3 Rev 1.0, April 2002, Intel | <https://web.archive.org/web/2010id_/http://download.intel.com/support/motherboards/desktop/sb/ac97_r23.pdf> | `c9cdf852eaf6e6e7` | p.27-36 sec 4.2-4.4 | "AC-link serial data is transitioned on each rising edge of BIT_CLK." |
| SP2 | `adat` | US 5,297,181 Method and apparatus for providing a digital audio interface protocol, filed 1992-01-17, issued 1994-03-22, Alesis (patent; text at Google Patents) | <https://patents.google.com/patent/US5297181A/en> | `bde20eebf59a4eb4` | description of fig 1 (256-bit frame, sync pattern, clocking ones, NRZI) | "pattern 102 is comprised of 10 consecutive logical zeros" |
| SP3 | `adb` | AN591 Apple Desktop Bus (ADB), rev B, Microchip Technology | <https://ww1.microchip.com/downloads/en/AppNotes/00591b.pdf> | `bcf7d8e96ce86f9c` | p.2-3, figs 1-3 | "low for 35 µs, and high for 65 µs" |
| SP4 | `ais` | Recommendation ITU-R M.1371-5, February 2014, ITU-R | <https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-M.1371-5-201402-S!!PDF-E.pdf> | `51227da7b51e94d3` | PDF p. 17: Annex 2, 2.4-2.6, 3.2.2 | "The NRZI waveform is used for data encoding" |
| SP5 | `arcnet` | COM20020I Rev D 5 Mbps ARCNET (ANSI 878.1) Controller, datasheet, Rev. 12-05-06, SMSC (now Microchip) | <https://ww1.microchip.com/downloads/en/DeviceDoc/20020.pdf> | `ad66f4dee27e55c0` | p.15 sec 4.6; dipulse p.21-22 fig 5.5 | "A transmission starts with an ALERT BURST consisting of 6 unit intervals of mark" |
| SP6 | `arinc429` | ARINC 429 Tutorial, July 2019, AIM GmbH | <https://www.aim-online.com/wp-content/uploads/2019/07/aim-tutorial-oview429-190712-u.pdf> | `34adead31abdf50d` | PDF p. 9: Transmission Characteristics, p. 9 | "Data is transmitted in a bipolar, Return-to-Zero format" |
| SP7 | `asi` | ASI4U / ASI4U-E / ASI4U-F Datasheet, January 26, 2016, IDT / Renesas | <https://www.renesas.com/en/document/dst/asi4u-datasheet> | `3b6b8e43a6bcd28f` | PDF p. 53: 4.12.1 (receiver error checks), 4.x UART | "either a positive or negative pulse must be detected in periods of" |
| SP8 | `at21cs` | AT21CS01 Single-Wire, I/O Powered Serial EEPROM, Atmel-8903A, August 2015, Atmel (Microchip) | <https://ww1.microchip.com/downloads/en/DeviceDoc/Atmel-8903-SEEPROM-AT21CS01-Datasheet.pdf> | `68e66db0fbd951f4` | p.6-10 sec 3.1; timing p.28 table 9-4 | "one data bit is transmitted in every Bit Frame" |
| SP9 | `ata_pio` | T13/1321D rev 3, ATA/ATAPI-5 working draft, 29 February 2000, INCITS T13 | <https://web.archive.org/web/2010id_/http://www.t13.org/Documents/UploadedDocuments/project/d1321r3-ATA-ATAPI-5.pdf> | `a447075473758480` | PDF p.304-307, tables 48 and 49 (PIO timing) | "t0 is the minimum total cycle time, t2 is the minimum DIOR-/DIOW- assertion time" |
| SP10 | `atari_sio` | Atari Home Computer Technical Reference Notes CO16555, 1982 (Operating System User's Manual sec 9; scan), Atari | <https://ftp.mirrorservice.org/sites/www.bitsavers.org/pdf/atari/400_800/CO16555_Atari_Home_Computer_Technical_Reference_Notes_1982.pdf> | `aa6fa84297d59cb6` | OS manual p.145-151 sec 9 (PDF p.130-136); command frame fig 9-5 PDF p.133 | "command frame consisting of five bytes of information sent from the computer" |
| SP11 | `avsbus` | PMBus Specification Part III - AVSBus, Revision 1.4.1, 18 April 2022, System Management Interface Forum | <https://pmbusprod.wpenginepowered.com/wp-content/uploads/2023/07/PMBus-Specification-Rev-1-4-1-Part-III-20220418.pdf> | `1d29f083fdea0949` | p.15-23 (signalling, timing, frame structure) | "A receiver captures data on the falling edge of the clock." |
| SP12 | `bacnet_mstp` | ANSI/ASHRAE Addenda an, at, au, av, aw, ax, az to Standard 135-2012, ASHRAE | <https://bacnet.org/wp-content/uploads/sites/4/2022/08/Add-135-2012-an-at-au-av-aw-ax-az-Final.pdf> | `ba0c8c91210a82cf` | PDF p. 7: Addendum an, clause 9.3 MS/TP Frame Format | "Preamble two octet preamble: X'55', X'FF'" |
| SP13 | `bdm` | MC9S08QG8 and MC9S08QG4 Data Sheet, Rev. 5, Freescale (NXP) | <https://www.nxp.com/docs/en/data-sheet/MC9S08QG8.pdf> | `8263fce7a5d59f36` | PDF p.249-255 sec 17.2.1-17.2.3 | "is transferred MSB first at 16 BDC clock cycles per bit" |
| SP14 | `bidir_dshot` | DSHOT (Betaflight development docs, API), fetched 2026-12-28, Betaflight | <https://betaflight.com/docs/development/API/Dshot> | `d45538e737caf1b7` | Bidirectional DShot; eRPM Telemetry Frame; eRPM Transmission | "This value is then sent uninverted at a bitrate of 5/4 x current DShot" |
| SP15 | `biss_c` | BiSS C Protocol Description, Rev D2, 2023, BiSS Association / iC-Haus | <https://biss-interface.com/wp-content/uploads/2024/07/BiSS_C_protocol_D2en.pdf> | `1878f1a69102a948` | PDF p. 6: BiSS Frame (Figure 6); electrical characteristics table item 01 | "BiSS Frame is initiated by a falling edge followed by a" |
| SP16 | `bsap` | BSAP Communications Application Programmer's Reference D301401X012, January 2021, Emerson / Bristol | <https://www.emerson.com/documents/automation/bsap-communications-application-programmer-s-reference-en-132716.pdf> | `708944b47cc5cb2e` | PDF p. 17: Section 3, 3.1 Protocol Messages | "DLE,STX,ADDR,SER,POLL,PRI,DLE,ETX,CRC" |
| SP17 | `c2` | AN127 Flash Programming via the C2 Interface, Rev. 1.4, Silicon Labs | <https://web.archive.org/web/2020id_/https://www.silabs.com/documents/public/application-notes/an127.pdf> | `76463bc0bad0421a` | p.2-9 (frames, timing) | "All data is transmitted and received LSB first." |
| SP18 | `cbm_iec` | Commodore 64 Programmer's Reference Guide, 1982 (scan), Commodore Business Machines | <https://csclub.uwaterloo.ca/~pbarfuss/C64_Programmers_Reference_Guide.pdf> | `2443142849c62022` | book p.363-365 (PDF p.382-384), serial bus timing | "There are 6 lines used in serial bus operation - 3 input and 3 output." |
| SP19 | `ccid_mdb` | Multi-Drop Bus / Internal Communication Protocol (MDB/ICP), Version 4.3, July 2019, NAMA | <https://namanow.org/wp-content/uploads/Multi-Drop-Bus-and-Internal-Communication-Protocol.pdf> | `70a99267770eb9bf` | PDF p.30-33 sec 2.1-2.2 (byte format, block format) | "The mode bit differentiates between ADDRESS bytes and DATA bytes." |
| SP20 | `ccsds_cltu` | CCSDS 231.0-B-4 TC Synchronization and Channel Coding, July 2021 (e1), CCSDS | <https://ccsds.org/Pubs/231x0b4e1.pdf> | `53088cc7c76f780a` | PDF p. 31: 3, 5.2.2-5.2.4 | "When using BCH coding, the Start Sequence shall consist of the following 16-bit" |
| SP21 | `cctalk` | ccTalk Serial Communication Protocol, Generic Specification, Issue 4.7, Crane Payment Solutions (Money Controls) | <https://web.archive.org/web/20171016101730id_/http://www.cranepi.com/en/files/download/1249> | `037d5a995170e6c6` | p.14-15 sec 3-4 (serial format, open collector); packets p.24 on | "9600 baud, 1 start bit, 8 data bits, no parity bit, 1 stop bit" |
| SP22 | `centronics` | FX Series Printer User's Manual, App. K The Parallel Interface, Epson | <https://files.support.epson.com/pdf/fx80__/fx80__u1.pdf> | `32d9469d3cb85400` | PDF p.87-90, App. K, table K-1, fig K-1 | "width must be more than 0.5 microseconds at the receiving terminal." |
| SP23 | `cospas406` | C/S T.001 Specification for Cospas-Sarsat 406 MHz Distress Beacons, Issue 4 Rev. 7, March 2021, Cospas-Sarsat (copy hosted by the Thai MCC) | <https://sar.mot.go.th/document/THMCC/T001-MAR-26-2021%20SPECIFICATION%20FOR%20COSPAS-SARSAT%20406%20MHz%20DISTRESS%20BEACONS.pdf> | `ebcd5ef7f9980774` | PDF p. 15: 2.2.3-2.2.8, Figure 2.5 | "The data shall be encoded biphase L, as shown in Figure 2.5" |
| SP24 | `crsf` | TBS CRSF specification (crsf.md, main branch), fetched 2026-12-28, Team BlackSheep | <https://raw.githubusercontent.com/tbs-fpv/tbs-crsf-spec/main/crsf.md> | `58293cefb5584257` | Hardware (single-wire and dual-wire UART); Frame construction | "Two devices are connected by regular UART connection" |
| SP25 | `csdb` | DOT/FAA/CT-91/19 Avionic Data Bus Integration Technology, December 1991, FAA Technical Center | <https://rosap.ntl.bts.gov/view/dot/93263/dot_93263_DS1.pdf> | `fa33ac53c1ae95ac` | PDF p. 77: 5.1.3.1.2 | "The typical byte consists of one start bit, eight data bits, a parity bit" |
| SP26 | `dcc` | S-9.1 Electrical Standards for Digital Command Control, Draft, Apr 30, 2025, NMRA | <https://web.archive.org/web/2023id_/https://www.nmra.org/sites/default/files/standards/sandrp/DCC/S/s-9.1_electrical_standards_for_digital_command_control.pdf> | `dabd1d68a59830f2` | PDF p. 2: 2, Table 2.1; packets in dcc_s92.pdf (S-9.2, July 2004) | "first and last part of a bit shall have the same nominal duration" |
| SP27 | `df1` | 1770-6.5.16 DF1 Protocol and Command Set Reference Manual, October 1996, Allen-Bradley / Rockwell Automation | <https://web.archive.org/web/2016id_/http://literature.rockwellautomation.com/idc/groups/literature/documents/rm/1770-rm516_-en-p.pdf> | `b5029ecb37770043` | PDF p. 34: Chapter 2 Character Transmission; Chapter 3 | "The transmission format conforms to ANSI X3.16, CCITT V.4, and ISO 1177 standards" |
| SP28 | `directnet` | DirectNET manual DA-DNET-M, 1st Edition Rev. A, June 1998, AutomationDirect | <https://cdn.automationdirect.com/static/manuals/dadnet/dadnet.pdf> | `e760a98bedecfbe9` | PDF p. 60: Chapter 4 (Baud Rate, Parity); Chapter 6 (ENQ, HDR, LRC) | "Odd parity uses eleven bits total (1 start bit, 8 data bits, 1 stop" |
| SP29 | `dnp3` | A DNP3 Protocol Primer, Revision A, 20 March 2005, DNP Users Group | <https://www.dnp.org/Portals/0/AboutUs/DNP3%20Primer%20Rev%20A.pdf> | `5fddd9bc283082be` | PDF p. 5: DNP3 Frame (header, CRC checks); byte values in dnp3_quickref.pdf | "Every frame begins with two sync bytes" |
| SP30 | `dsmr_p1` | P1 Companion Standard, Dutch Smart Meter Requirements v5.0.2, 26-02-2016, Netbeheer Nederland | <https://web.archive.org/web/2020id_/https://www.netbeheernederland.nl/_upload/Files/Slimme_meter_15_a727fce1f1.pdf> | `864d4c6b31a18cfb` | PDF p. 15: 6.1, 6.2 | "The interface must use a fixed transfer speed of 115200 baud" |
| SP31 | `dvi_tmds` | Digital Visual Interface DVI, Revision 1.0, 02 April 1999, Digital Display Working Group | <https://web.archive.org/web/2010id_/http://www.ddwg.org/lib/dvi_10.pdf> | `bd557c91ebebfe69` | p.24-31 ch. 3 (T.M.D.S. protocol) | "data channel is driven with a continuous stream of 10-bit T.M.D.S. characters." |
| SP32 | `dynamixel2` | DYNAMIXEL Protocol 2.0 (e-Manual), fetched 2026-12-28, ROBOTIS | <https://emanual.robotis.com/docs/en/dxl/protocol2/> | `e0b32dde396a855b` | Instruction Packet; Status Packet; Byte Stuffing | "Byte stuffing is a method of adding additional data to generated instruction packets" |
| SP33 | `e1_hdb3` | ITU-T Recommendation G.703, 04/2016, ITU-T | <https://www.itu.int/rec/dologin_pub.asp?lang=e&id=T-REC-G.703-201604-I!!PDF-E&type=items> | `326a87dd3f089ab7` | PDF p. 57: 11 (E12), Annex A.1; framing in G.704 clause 2.3 (t1_b8zs.pdf) | "The choice of 00V (000V) or B0V (B00V) is made so that" |
| SP34 | `easyscale` | TPS61165 High-Brightness White LED Driver, SLVS790E, November 2007, revised April 2019, Texas Instruments | <https://www.ti.com/lit/ds/symlink/tps61165.pdf> | `6352aa1669528440` | p.14-17 sec 9.2.1.2.4; timing p.6 | "The bit detection starts with a falling edge on the CTRL pin" |
| SP35 | `ebus` | eBUS Specification Physical Layer OSI 1, Data-Link Layer OSI 2, V1.3.1, 03/2007, eBUS Interest Group | <https://web.archive.org/web/2020id_/https://www.mikrocontroller.net/attachment/52240/Spec_Prot_12_V1_3_1_E.pdf> | `c7dbee29aec443bc` | PDF p. 4: 2, 3, 5, 6 | "Fixed Baud rate 2400 Baud" |
| SP36 | `endat22` | Technical Information EnDat 2.2 Bidirectional Interface for Position Encoders, 383942-29, 05/2021, HEIDENHAIN | <https://www.heidenhain.de/fileadmin/pdf/en/01_Products/Technische_Dokumentation/TI_EnDat_2-2_ID383942_en.pdf> | `34bbf22cd1d2cc7b` | PDF p. 5: p. 5 Clock frequency, Position values | "For all other encoders, the maximum clock frequency is 2 MHz" |
| SP37 | `espi` | Enhanced Serial Peripheral Interface (eSPI) Interface Base Specification, Revision 1.0, January 2016 (327432-004), Intel | <https://www.intel.com/content/dam/support/us/en/documents/software/chipset-software/327432-004_espi_base_specification_rev1.0.pdf> | `8a31d5d4fe6be162` | p.24-35 ch. 4; CRC p.98 sec 6.2 | "data is launched on the falling edge of the clock from master" |
| SP38 | `fm_floppy` | ECMA-54 Data Interchange on 200 mm Flexible Disk Cartridges Using Two-Frequency Recording at 13262 ftprad on One Side, 2nd ed., January 1982 (scan), ECMA | <https://ecma-international.org/wp-content/uploads/ECMA-54_2nd_edition_january_1982.pdf> | `cf6e9f9915724dac` | PDF p.24 sec 6.1; track layout after it | "start of every bit cell is a clock flux transition." |
| SP39 | `gen2` | EPC Radio-Frequency Identity Protocols Generation-2 UHF RFID, Version 2.0.1, April 2015, GS1 / EPCglobal | <https://web.archive.org/web/2016id_/http://www.gs1.org/sites/default/files/docs/epc/Gen2_Protocol_Standard.pdf> | `28c1bd3e5904379a` | p.26-29 sec 6.3.1.2, fig 6.1, 6.4 | "Tari is the reference time interval for Interrogator-to-Tag signaling" |
| SP40 | `gpib` | TMS9914A General Purpose Interface Bus (GPIB) Controller Data Manual, December 1982 (scan), Texas Instruments | <https://ftp.mirrorservice.org/sites/www.bitsavers.org/components/ti/TMS9900/TMS9914A_General_Purpose_Interface_Bus_Controller_Data_Manual_Dec82.pdf> | `e920bcf213cbac60` | PDF p.6 (three-line handshake); ch. 3 and figs 4-6, 4-7 (PDF p.44-50) | "Three of the management lines operate as a three-line handshake" |
| SP41 | `hart` | SLAAEH0 A Basic Guide to the HART Protocol, November 2023, Texas Instruments | <https://www.ti.com/lit/pdf/slaaeh0> | `cef8081daefbad5f` | PDF p. 6: 1.5.2-1.5.3 | "Each HART byte is transmitted using this 11-bit format" |
| SP42 | `hcs301` | HCS301 KeeLoq Code Hopping Encoder, DS21143B, 2001, Microchip Technology | <https://ww1.microchip.com/downloads/en/DeviceDoc/21143B.pdf> | `77b5bab033efe853` | p.9, p.20-21 figs 8-3 to 8-5, table 8-4 | "The HCS301 transmits a 66-bit code word when a button is pressed." |
| SP43 | `hd44780` | HD44780U (LCD-II) Dot Matrix Liquid Crystal Display Controller/Driver, ADE-207-272(Z), '99.9, Rev. 0.0, Hitachi | <https://www.sparkfun.com/datasheets/LCD/HD44780.pdf> | `4324d67ec14fc8e7` | p.22 (4-bit transfer, fig 9); p.33; timing p.49-52, figs 25-26 | "the four high order bits (for 8-bit operation, DB4 to DB7) are transferred before" |
| SP44 | `hda_link` | High Definition Audio Specification, Revision 1.0a, June 17, 2010, Intel | <https://www.intel.com/content/dam/www/public/us/en/documents/product-specifications/high-definition-audio-specification.pdf> | `5974a446d914273a` | p.80-90 ch. 5 (link protocol) | "sample data present on SDO with respect to every edge of BCLK." |
| SP45 | `hdlc_sync` | ITU-T Recommendation Q.921, 09/97, ITU-T | <https://www.itu.int/rec/dologin_pub.asp?lang=e&id=T-REC-Q.921-199709-I!!PDF-E&type=items> | `89520c695000c3d6` | PDF p. 18: 2.2 Flag sequence, 2.6 Transparency, 2.7 FCS | "All frames shall start and end with the flag sequence" |
| SP46 | `hiperface` | Specification HIPERFACE Motor feedback protocol 8010701, 2021-12-15, SICK | <https://web.archive.org/web/2023id_/https://cdn.sick.com/media/docs/5/65/865/Operating_instructions_Specification_Hiperface%C2%AE_Motor_feedback_protocol_en_IM0064865.PDF> | `e34759c70652ae02` | PDF p. 9: 2.2.1, Table 4 | "uses an asynchronous half-duplex UART protocol with binary data" |
| SP47 | `hostlink` | SYSMAC WAY Host Link Units for C-series Rack PCs, System Manual, revised August 1996, Omron (copy hosted by Artisan Technology Group) | <https://www.artisantg.com/info/omron_cserieshostlink_manual.pdf> | `30fcf4a1d78526bc` | PDF p. 18: 1-4 Single-character Data Format; Section 3 (FCS 3-4) | "Set the host computer to the following 11-bit data format (7-bit ASCII)" |
| SP48 | `hp_hil` | HP-HIL Technical Reference Manual, 45918A, January 1986 (scan), Hewlett-Packard | <https://ftp.mirrorservice.org/sites/www.bitsavers.org/pdf/hp/hp-hil/45918A-90001_HP-HIL_Technical_Reference_Manual_Jan86.pdf> | `67b9fdd1b2ae03d8` | PDF p.33 (frame, bit time); PDF p.191-193 | "around the Link at the rate of 10 microseconds per bit" |
| SP49 | `hpil` | The HP-IL Interface Specification, 82166-90017, November 1982 (scan), Hewlett-Packard | <https://literature.hpcalc.org/community/hp82166-is-en.pdf> | `c0f73cdf6265c306` | PDF p.13-15 sec 1.3; electrical ch. 3 | "Every message on the loop is sent as a sequence of eleven bits" |
| SP50 | `i3c` | AN5879 Introduction to I3C for STM32 MCUs, Rev 7, STMicroelectronics | <https://www.st.com/resource/en/application_note/an5879-introduction-to-i3c-for-stm32-mcus-stmicroelectronics.pdf> | `4aac1037e366741b` | p.3-6 sec 2 (bus format, T-bit); p.10 timing | "SCL can run at up to 12.5 MHz in push-pull mode" |
| SP51 | `icsp_pic` | PIC12F6XX/16F6XX Memory Programming Specification, DS41204G, 2006, Microchip Technology | <https://ww1.microchip.com/downloads/en/DeviceDoc/41204G.pdf> | `c756dc96f9e623cf` | p.12-16 sec 3.1, table 3-1, figs 3-3 on | "All commands and data words are transmitted LSb first." |
| SP52 | `iebus` | uPD72042B data sheet S13990EJ3V0DS00, NEC (hosted by Renesas) | <https://www.renesas.com/en/document/dst/upd72042b-data-sheet> | `535f9ce5be06ff16` | PDF p. 23: 2.1-2.5, Fig. 2-4 | "For the IEBus, synchronization is established for each bit" |
| SP53 | `iec1107` | EM920 IEC 62056-21 Communications Protocol Reference Guide BG0487 Rev. A2, July 2024, SATEC | <https://satec-global.com/wp-content/uploads/2023/03/EM920-IEC62056-21.pdf> | `62b551779913e0d5` | PDF p. 11: 2.3-2.6; Appendix A Data Exchange Examples | "Characters following ETX represent a block check character (BCC)" |
| SP54 | `iolink` | IO-Link Interface and System Specification V1.1.2, July 2013, IO-Link Community | <https://web.archive.org/web/2016id_/http://www.io-link.com/share/Downloads/Spec-Interface/IOL-Interface-Spec_10002_V112_Jul13.pdf> | `7cea25934fccd997` | PDF p. 46: 5.3.3 (Figure 18), Table 8 | "A UART frame is used for the "data octet"-by-"data octet" coding" |
| SP55 | `irda_sir` | Serial Infrared Physical Layer Link Specification, Version 1.2a.1, July 25, 1997, Infrared Data Association | <https://web.archive.org/web/19971108134308id_/http://www.irda.org:80/irda/irphy12a1.pdf> | `7d876f2561d89401` | p.10-13, table 2 | "the optical pulse duration is nominally 3/16 of a" |
| SP56 | `irig_b` | IRIG Serial Time Code Formats, RCC 200-16, August 2016, Range Commanders Council | <https://web.archive.org/web/2018id_/http://www.wsmr.army.mil/RCCsite/Documents/200-16_IRIG_Serial_Time_Code_Formats/200-16_IRIG_Serial_Time_Code_Formats.pdf> | `1ed96276cab951be` | PDF p. 18: 3.3-3.6, Table 3-1 | "All time code formats are pulse-width coded" |
| SP57 | `isdn_s0` | ITU-T Recommendation I.430, 11/95, ITU-T | <https://www.itu.int/rec/dologin_pub.asp?lang=e&id=T-REC-I.430-199511-I!!PDF-E&type=items> | `a8e3f460512fa460` | PDF p. 14: 5.4, 5.5 (line code), Figures 3-4 | "The nominal transmitted bit rate at the interfaces shall be 192 kbit/s" |
| SP58 | `iso14443a` | ISO/IEC FCD 14443-2 Radio frequency power and signal interface, 1999-03-26 (final committee draft), ISO/IEC JTC1/SC17/WG8 | <https://web.archive.org/web/2012id_/http://www.waazaa.org/download/fcd-14443-2.pdf> | `39d03577f4aa717e` | PDF p.9-11 sec 8.1 (Type A, modified Miller, sequences X, Y, Z) | "at the beginning of the bit duration a “pause” shall occur" |
| SP59 | `iso15693` | M24LR64E-R Dynamic NFC/RFID tag IC, DocID022712 Rev 12, July 2017, STMicroelectronics | <https://www.st.com/resource/en/datasheet/m24lr64e-r.pdf> | `a308ae4b56268851` | p.47-50 sec 9.1-9.5, figs 18-21 | "four successive time periods of 18.88 µs (256/fC) determines the value of the two" |
| SP60 | `iso7816_t0` | ETSI TS 102 221 V15.0.0 (2018-07) UICC-Terminal interface; Physical and logical characteristics, ETSI | <https://www.etsi.org/deliver/etsi_ts/102200_102299/102221/15.00.00_60/ts_102221v150000p.pdf> | `bb69a3a259aae3f4` | p.39 sec 7.2.1 (character frame), p.40-41 sec 7.2.2 (T=0); ATR p.34 on sec 6.3 | "A character that is transmitted over the I/O line is embedded in a character frame." |
| SP61 | `iso7816_t1` | ETSI TS 102 221 V15.0.0 (2018-07) UICC-Terminal interface; Physical and logical characteristics, ETSI | <https://www.etsi.org/deliver/etsi_ts/102200_102299/102221/15.00.00_60/ts_102221v150000p.pdf> | `bb69a3a259aae3f4` | p.42-47 sec 7.2.3 (T=1 block frame), character frame p.39 | "The prologue field and the epilogue field are mandatory." |
| SP62 | `jvs` | JAMMA VIDEO standard, Third Edition (JVST_VER3, in Japanese); English translation by A. Marshall saved as jvs_en.pdf, JAMMA | <http://superusr.free.fr/arcade/JVS/JVST_VER3.pdf> | `e1d4128b21a896c7` | p.15-16 annex 2 (communication protocol) | "SYNC コードを E0 とする。" |
| SP63 | `kcs` | BYTE's Audio Cassette Standards Symposium, BYTE, February 1976 (scan), BYTE Publications (sponsor of the symposium) | <https://archive.org/download/byte-magazine-1976-02/1976_02_BYTE_00-06_Color_Graphics.pdf> | `1507a28bed85b405` | magazine p.72 (PDF p.74) | "mark (logical one) bit consists of eight cycles at a frequency of 2400 Hz." |
| SP64 | `knx_tp` | NCN5120 Transceiver for KNX Twisted Pair Networks, Rev. 8, September 2024, onsemi | <https://www.onsemi.com/pdf/datasheet/ncn5120-d.pdf> | `58af8f8fe6cbcef0` | PDF p. 16: Analog Functional Description, KNX Bus Interfacing | "is encoded as a drop in the bus voltage with respect to the DC" |
| SP65 | `kwp2000` | ISO 9141-2:1994 Road vehicles - Diagnostic systems - Part 2: CARB requirements, ISO, republished by public.resource.org (law.resource.org) as incorporated in US CFR | <https://law.resource.org/pub/us/cfr/ibr/inc/iso/iso.9142-2.1994.pdf> | `a5143fc4504e3f75` | PDF p. 10: clauses 6-8, 9.3, 12 | "ECU shall be capable of supporting the header and subsequent communication at 10,4 kbit/s" |
| SP66 | `l3bus` | UDA1341TS Economy audio CODEC, product specification, 2002 May 16, Philips Semiconductors (NXP) | <https://www.nxp.com/docs/en/data-sheet/UDA1341TS.pdf> | `36d80e6ee7073f03` | p.11-13 sec 7.18-7.20, figs 5-7; timing p.26 | "being LOW and a burst of 8 pulses on L3CLOCK," |
| SP67 | `localtalk` | Inside AppleTalk, Second Edition, 1990 (scan), Apple Computer / Addison-Wesley | <https://www.vintageapple.org/macbooks/pdf/Inside_AppleTalk_Second_Edition_1990.pdf> | `8fe1d75163aa9a6b` | PDF p.70-72 (LLAP frame); PDF p.517-518 App. A (FM-0) | "each bit cell (nominally, 4.34 microseconds) contains a transition at each end" |
| SP68 | `loconet` | LocoNet Personal Use Edition 1.0, October 16, 1997, Digitrax | <https://www.digitrax.com/static/apps/cms/media/documents/loconet/loconetpersonaledition.pdf> | `a72862cd964ff9b6` | PDF p. 3: NETWORK Timing | "The bit times are 60.0 uSecs or 16.66 KBaud" |
| SP69 | `lontalk` | Series 6000 Chip Data Book 005-0230-01D, 2014-2015, Echelon (hosted by Renesas) | <https://www.renesas.com/sg/en/document/oth/series-6000-chip-databook> | `a2960d3fd2894519` | PDF p. 57: Communications port, single-ended mode | "The bit-sync field is a series of Differential Manchester ones" |
| SP70 | `lpc` | Low Pin Count (LPC) Interface Specification, Revision 1.1, August 2002, Intel | <https://www.intel.com/content/dam/www/program/design/us/en/documents/low-pin-count-interface-specification.pdf> | `0db8666e2f0b662d` | p.14-18 sec 4.2 | "The START field is valid on the last clock that LFRAME# is asserted." |
| SP71 | `ltc` | EBU Tech 3097 Time-and-control code for television tape-recordings, 3rd edition, April 1982, EBU | <https://tech.ebu.ch/docs/tech/tech3097.pdf> | `b8623f9a97086004` | PDF p. 5: 2.1, 2.2, 3.2 | "transition occurs at the beginning of every clock period" |
| SP72 | `madi` | Recommendation ITU-R BS.1873 (03/2010) Serial multichannel audio digital interface for broadcasting studios, ITU-R | <https://www.itu.int/dms_pubrec/itu-r/rec/bs/R-REC-BS.1873-0-201003-S!!PDF-E.pdf> | `8a5605c74d9be509` | p.7-9 sec 3.3 (4B5B, NRZI, sync symbol) | "125 Mbit/s by replacing every 4 source bits with a unique 5-bit sequence" |
| SP73 | `mavlink` | MAVLink Guide: Packet Serialization, fetched 2026-12-28, MAVLink project (Dronecode) | <https://mavlink.io/en/guide/serialization.html> | `4f6de481cb32c31a` | Packet Format (MAVLink 2, MAVLink 1) | "Below is the over-the-wire format for a MAVLink 2 packet" |
| SP74 | `mbus` | The M-Bus: A Documentation, Rev. 4.8, M-Bus Usergroup | <https://m-bus.com/assets/downloads/MBDOC48.PDF> | `9acf7d15f3b9ad19` | PDF p. 21: 5.1, 5.2 (Figures 12, 13) | "This protocol uses asynchronous serial bit transmission, in which the synchronization is implemented with" |
| SP75 | `mfm_floppy` | ECMA-70 Data Interchange on 130 mm Flexible Disk Cartridges Using MFM Recording at 7958 ftprad on 40 Tracks on Each Side, 2nd ed., June 1986 (scan), ECMA | <https://ecma-international.org/wp-content/uploads/ECMA-70_2nd_edition_june_1986.pdf> | `21fc6b3bcfd34a65` | PDF p.27-28 sec 6.1-6.4; track layout after it | "flux transition shall be written at the centre of each bit cell containing a ONE." |
| SP76 | `mil1553` | Review and Rationale of MIL-STD-1553 A and B, with the text of MIL-STD-1553B (Notice 2, 8 September 1986), US Department of Defense standard text; the reprint does not name its publisher (hosted by milstd1553.com) | <https://www.milstd1553.com/wp-content/uploads/2012/12/MIL-STD-1553B.pdf> | `dfc80251c031a89e` | PDF p. 5: 4.3.3.1-4.3.3.5 | "rate on the bus shall be 1.0 megabit per second" |
| SP77 | `modes_es` | Techniques for Improved Reception of 1090 MHz ADS-B Signals, MS-13181, DASC 1998 (FAA sponsored), MIT Lincoln Laboratory | <https://archive.ll.mit.edu/mission/aviation/publications/publication-files/ms-papers/Harman_1998_DASC_MS-13181_WW-18698.pdf> | `4253526b0fde7c59` | PDF p. 2: Current Squitter Reception Techniques, Figure 1; 8 us + 112 us timing in modes_icao.pdf (ICAO, 2007) | "waveform encodes data using pulse position modulation (PPM)" |
| SP78 | `nmea0183` | NMEA Reference Manual Rev 2.1, December 2007, SiRF Technology (copy hosted by SparkFun) | <https://www.sparkfun.com/datasheets/GPS/NMEA%20Reference%20Manual-Rev2.1-Dec07.pdf> | `e3faf9a38c9ee4ce` | PDF p. 18: Chapter 2 transport message (start sequence, payload, checksum, end sequence) and serial settings | "Use of checksums is required on all input messages" |
| SP79 | `optomux` | Optomux Protocol Guide, Form 1572-180302, March 2018, Opto 22 | <https://documents.opto22.com/1572_Optomux_Protocol_Guide.pdf> | `e9d1aaf1d053fec6` | PDF p. 25: Chapter 2 (message format, checksum); Baud Rates | "The end of an Optomux message always contains three characters" |
| SP80 | `pelco_d` | Pelco PTZ Protocols, D Protocol, Version 5.0.1, 1 April 2008, Pelco | <https://cs.bit-cctv.com/pelco-ptz-protocols-d-protocol-revision-5.0.1.pdf> | `61d75d1b5f6be454` | p.8-10 sec 1.4-3 (byte format, baud times, frame) | "All units that support D Protocol have the ability to operate at 2400 baud." |
| SP81 | `pocsag` | Recommendation ITU-R M.584-2, Codes and formats for radio paging, 1997, ITU-R | <https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-M.584-2-199711-I!!PDF-E.pdf> | `3f9fb2fd0324ec9e` | PDF p. 1: Annex 1, 1.1-1.4, Fig. 1-2 | "The preamble is a pattern of reversals, 101010... repeated for a period of" |
| SP82 | `ppp_async` | RFC 1662 PPP in HDLC-like Framing, July 1994, IETF | <https://www.rfc-editor.org/rfc/rfc1662.txt> | `97fc11c5117461af` | 4 Octet-stuffed framing | "start bit, eight bits of data, and one stop bit" |
| SP83 | `profibus_dp` | PointMaster 200 PROFIBUS interface description 42/41-25 EN Rev. 0.0, ABB Automation Products | <https://library.e.abb.com/public/c125698f006840e9c1256a3b003489ec/42-41-25-EN-00-02_01.pdf> | `008f4fbb8d137b31` | PDF p. 6: 5 Telegram characters; 6 Telegram SD1/SD2/SD3 | "Every sign (frame) has 11 bits, a startbit (ST) with" |
| SP84 | `psi5` | PSI5 Technical Specification V2.1 Base Standard, 08.10.2012, PSI5 consortium | <https://web.archive.org/web/2016id_/http://psi5.org/fileadmin/user_upload/01_psi5.org/04_Specification/Specifications_PDFs/psi5_spec_v2d1_base.pdf> | `cb18cd20f2c15c03` | PDF p. 18: 3.1-3.2 (Figures 14, 15) | "Manchester coding is used for data transmission. A logic "0" is represented by a" |
| SP85 | `railcom` | RCN-217 RailCom DCC-Rueckmeldeprotokoll, 24.11.2025, RailCommunity | <https://normen.railcommunity.de/RCN-217.pdf> | `c38d98db47d4afe3` | PDF p. 6: 2.4 Timing, Bild 4 | "In einem Cutout können bis zu 8 Byte Daten übertragen werden" |
| SP86 | `rds` | NRSC-4 United States RBDS Standard, April 9, 1998, NRSC (EIA/NAB) | <https://www.nrscstandards.org/standards-and-guidelines/documents/archive/nrsc-4-1998.pdf> | `d3dca4ed8cbe4249` | PDF p. 8: 1.4-1.7, 2.1 | "basic data-rate of the system (see figure 1) is 1187.5 bit/s" |
| SP87 | `s2cwire` | AN-111 A Discussion of the AS2Cwire Single Wire Interface, 2005.11.1.0 (with AN-104 on S2Cwire timing, saved as s2cwire_an104.pdf), AnalogicTech (now Skyworks) | <https://web.archive.org/web/20060312182145id_/http://www.analogictech.com/applications/appnotes/AN111_AS2Cwire.pdf> | `9306daa96630e350` | p.2-4, tables 2-4; AN-104 p.2 fig 2 | "rising edges and, after the line has been held high, the data is latched" |
| SP88 | `sbw` | MSP430 Programming With the JTAG Interface, SLAU320AJ, July 2010, revised May 2021, Texas Instruments | <https://www.ti.com/lit/ug/slau320aj/slau320aj.pdf> | `90e2d7181897e199` | p.9-13 sec 2.2.3, fig 2-8 | "time-division multiplexing and allocates three time slots" |
| SP89 | `sdi12` | SDI-12 Version 1.4, January 30, 2021, SDI-12 Support Group | <https://sdi-12.org/current_specification/SDI-12_version-1_4-Jan-30-2021.pdf> | `5511484c37f4674f` | PDF p. 13: 4.1, Table 2; section 7 timing | "The baud rate for SDI-12 is 1200" |
| SP90 | `sdi_video` | Recommendation ITU-R BT.656-5 (12/2007) Interface for digital component video signals in 525-line and 625-line systems, ITU-R | <https://www.itu.int/dms_pubrec/itu-r/rec/bt/R-REC-BT.656-5-200712-I!!PDF-E.pdf> | `6156d2e0f69e13f1` | p.8-9 Part 2 (bit-serial interface) | "The least significant bit of each 10-bit word shall be transmitted first." |
| SP91 | `selectrix` | NEM 680 Digitales Steuersignal SX 1, Bitdarstellung, Ausgabe 2006, MOROP | <https://www.morop.org/downloads/nem/de/nem680_d.pdf> | `17c393b92e6c96a1` | PDF p. 1: 2.1-2.3, Abb. 1; packet in selectrix_nem681.pdf (NEM 681, 2007) | "Der Taktimpuls mit dem Spannungspegel 0 V trennt ein Bit vom" |
| SP92 | `sent` | AN4852 Using the SENT Transmitter Module in S12ZVC Devices, Rev. 0, Dec 2013, Freescale/NXP | <https://www.nxp.com/docs/en/application-note/AN4852.pdf> | `47e0afb24a185a07` | PDF p. 2: 2.1 SENT Encoding Scheme | "the distance between consecutive falling edges defines the transmitted 4-bit data nibble" |
| SP93 | `sgpio` | SFF-8485 Specification for Serial GPIO (SGPIO) Bus, Revision 0.7, SFF Committee (SNIA) | <https://members.snia.org/document/dl/25923> | `95c36743e537c2fe` | PDF p.11-18 sec 5-7; timing sec 6.3 | "Last clock of a bit stream; begin a new bit stream on the next clock." |
| SP94 | `sht1x` | Datasheet SHT1x (SHT10, SHT11, SHT15), Version 4.0, July 2008, Sensirion | <https://www.sparkfun.com/datasheets/Sensors/SHT1x_datasheet.pdf> | `7ff5b2b96be7bed7` | p.5-8 sec 2-3 (transmission start, command, CRC) | "fully static logic there is no minimum SCK frequency." |
| SP95 | `sitor_b` | Recommendation ITU-R M.625-4, March 2012, ITU-R | <https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-M.625-4-201203-I!!PDF-E.pdf> | `d63e6c1c47034387` | PDF p. 7: Annex 1, 1.1-1.3, 2.2-2.3, 4 (mode B) | "FSK modulation is used on the radio link at 100 Bd" |
| SP96 | `sony9pin` | U-matic Protocol of Remote-1 (9 Pin) Connector, 9-967-242-01, 1st ed., 1989 (scan), Sony | <https://ftp.mirrorservice.org/sites/www.bitsavers.org/pdf/sony/u-matic/9-967-242-01_U-matic_9-Pin_Remote_Protocol_1989.pdf> | `d27e53b57cd1ad6e` | PDF p.3-4 (interface, bit format, command block) | "Standard transmission rate on the interface bus is 38.4 kilobits per second" |
| SP97 | `spacewire` | ECSS-E-ST-50-12C SpaceWire - Links, nodes, routers and networks, 31 July 2008, ECSS / ESA | <https://ecss.nl/wp-content/uploads/standards/ecss-e/ECSS-E-ST-50-12C31July2008.pdf> | `7f165d21a6fe994b` | p.44-46 sec 6.3-6.6; characters p.52 on ch. 7 | "The Strobe signal shall change state whenever the Data does not change" |
| SP98 | `spmi` | TPS6593-Q1 Power Management IC, SLVSE83B, December 2020, revised September 2023, Texas Instruments | <https://www.ti.com/lit/ds/symlink/tps6593-q1.pdf> | `897005b5ce077736` | p.146-147 sec 8.4.2.2, fig 8-46 (SSC, command, address, data frames, bus park) | "Sequence format complies with MIPI SPMI 2.0 specification." |
| SP99 | `swp` | ETSI TS 102 613 V11.0.0 (2012-09) UICC - Contactless Front-end (CLF) Interface, Part 1, ETSI | <https://www.etsi.org/deliver/etsi_ts/102600_102699/102613/11.00.00_60/ts_102613v110000p.pdf> | `106cc7ae26df22c2` | p.20-21 sec 8.1, table 8.1 | "The nominal duration of the state H for a logical 1 is 0,75 x T" |
| SP100 | `t1_b8zs` | ITU-T Recommendation G.704, 10/98, ITU-T | <https://www.itu.int/rec/dologin_pub.asp?lang=e&id=T-REC-G.704-199810-I!!PDF-E&type=items> | `23e92e5313ba68ae` | PDF p. 7: 2.1, Table 1; B8ZS in G.703 clause 7 and Annex A.2 (e1_hdb3.pdf) | "193 bits, numbered 1 to 193. The frame repetition rate is 8000 Hz" |
| SP101 | `tformat` | TIDUE74F Tamagawa T-Format Absolute-Encoder Host Interface Reference Design, March 2026, Texas Instruments | <https://www.ti.com/lit/ug/tidue74d/tidue74d.pdf> | `857d54c747194c4c` | PDF p. 6: 2.x T-Format, Table 2-3 | "Each transaction consists of 10-bit fields" |
| SP102 | `ti_hexbus` | Hex-Bus Specifications: Intelligent Peripheral Bus Structure, Timing and Protocol Specification, rev 3.7, 8/10/83 (scan), Texas Instruments | <https://ftp.whtech.com/hexbus_cc40_ti74/Hex-Bus%20Specifications.pdf> | `b73ce6ab8a638bf5` | PDF p.11-16, sec 3, table 3.1 | "transmission of the data bus is controlled by the handshake line HSK." |
| SP103 | `tmc_uart` | TMC2209 Datasheet Rev. 1.03, 2019-JUN-26, Trinamic | <https://web.archive.org/web/2021id_/https://www.trinamic.com/fileadmin/assets/Products/ICs_Documents/TMC2209_Datasheet_V103.pdf> | `db470428897cee14` | PDF p. 15: 4.1 Datagram Structure | "A sync nibble precedes each transmission to and from the TMC2209" |
| SP104 | `token_ring` | ECMA-89 Local Area Networks, Token Ring Technique, 2nd ed., March 1985 (scan), ECMA | <https://ecma-international.org/wp-content/uploads/ECMA-89_2nd_edition_march_1985.pdf> | `c4913637ae675827` | p.9 sec 1.3.3; p.67-69 sec 6.1-6.3 (PDF pages) | "Differential Manchester encoding is polarity-independent." |
| SP105 | `ubx` | u-blox 8 / u-blox M8 Receiver Description UBX-13003221 R28, 30 January 2023, u-blox | <https://content.u-blox.com/sites/default/files/products/documents/u-blox8-M8_ReceiverDescrProtSpec_UBX-13003221.pdf> | `241b6bce16f27fa7` | PDF p. 184: UART Ports; 32.2 UBX Frame Structure | "Every Frame starts with a 2-byte Preamble consisting of two synchronization characters" |
| SP106 | `uni_o` | 11AA010/11LC010 to 11AA161/11LC161 1K-16K UNI/O Serial EEPROM Family Data Sheet, DS22067J, 2011, Microchip Technology | <https://ww1.microchip.com/downloads/en/DeviceDoc/22067J.pdf> | `705b144baefc8615` | p.6-8 sec 2-3; timing p.4-5 | "Data is embedded into the I/O stream through Manchester encoding." |
| SP107 | `updi` | ATtiny212/214/412/414/416 tinyAVR 1-series Data Sheet, DS40002287A, 2020, Microchip Technology | <https://ww1.microchip.com/downloads/en/DeviceDoc/ATtiny212-214-412-414-416-DataSheet-DS40002287A.pdf> | `fbb3d0e017d73ffc` | p.460-468 ch. 32, fig 32-3, table 32-1 | "Every transmission must start with a SYNCH character" |
| SP108 | `visca` | EVI-D30/D31 Command List, Ver. 1.21, VISCA/RS-232C control protocol, Sony | <https://www.cs.rochester.edu/u/nelson/courses/vision/resources/sony_evi-d31.pdf> | `cf9a47980a7166d4` | p.3-6 (PDF) | "The terminator is fixed to FFH" |
| SP109 | `x10_plc` | Technical Note: X-10 POWERHOUSE Power Line Interface PL513 and Two-Way Power Line Interface TW523, Revision 2.4 (scan), X-10 (USA) | <https://jvde.us/info/x10_protocol.pdf> | `644fd18eeccc4779` | p.2-5, figs 1-4 | "burst of 120 KHz. at the zero crossing" |
| SP110 | `xpressnet` | XpressNet Specification (LI100/LI100F/LI101), English translation, 6/2003, Lenz Elektronik | <https://web.archive.org/web/2016id_/http://www.lenzusa.com/1newsite1/Manuals/xpressnet.pdf> | `fc61fc91c0d4cbde` | PDF p. 6: 1.1 Architecture; 1.2 | "start element (0), 9 data bits, 1 stop bit (1), no parity bit" |

## Round 2 order 1: `ppp_async`

Copies fetched by this session are in `fetch/`; SKR1.1 is the registered copy.

### Sources

| Id | Document | URL | sha256 prefix | Fetched |
|---|---|---|---|---|
| SKR1.1 | RFC 1662, PPP in HDLC-like Framing, W. Simpson (ed.), July 1994, IETF STD 51 | <https://www.rfc-editor.org/rfc/rfc1662.txt> | `97fc11c5117461af` | 2026-12-28 (`sources/A/ppp_async.txt`, checked here) |
| SKR1.2 | RFC 1661, The Point-to-Point Protocol (PPP), July 1994, IETF STD 51 | <https://www.rfc-editor.org/rfc/rfc1661.txt> | `23f061fcdccf43f3` | 2026-12-28 |
| SKR1.3 | ITU-T V.250 (05/99), Serial asynchronous automatic dialling and control | <https://www.itu.int/rec/dologin_pub.asp?lang=e&id=T-REC-V.250-199905-S!!PDF-E&type=items> | `5461cded9ce207cb` | 2026-12-28 |
| SKR1.4 | ITU-T V.14 (03/93), Transmission of start-stop characters over synchronous bearer channels | <https://www.itu.int/rec/dologin_pub.asp?lang=e&id=T-REC-V.14-199303-I!!PDF-E&type=items> | `a119e5a0ceb55927` | 2026-12-28 |

Also in `fetch/`, not used for a fact: RFC 1570 and the first pages of V.250 (07/2003).

### Facts

| Id | Fact | Used at | Source | Quote | Status |
|---|---|---|---|---|---|
| KR1.1 | PPP sets no rate of its own; the DTE/DCE interface does | TASK "Pins and line" | SKR1.1 section 2, page 3 | "PPP does not impose any restrictions regarding transmission rate" | verified |
| KR1.2 | The link must be full duplex; control signals (RTS, CTS, DCD, DTR) are not required | TASK role, pins | SKR1.1 section 2, page 3 | "The only absolute requirement imposed by PPP is the provision of a full-duplex circuit" | verified |
| KR1.3 | Characters: one start bit, 8 data bits least significant first, one stop bit | `wave`, `decode_chars` | SKR1.1 section 4.5.2, page 10 | "least significant bit first, with one start bit, eight bits of data" | verified |
| KR1.4 | Fill between octets is continuous 1 bits; fill between frames may be the same | `decode_chars`, pause test | SKR1.1 section 4.4.2, page 9 | "accomplished by transmitting continuous "1" bits (mark-hold state)" | verified |
| KR1.5 | Flag 7E begins and ends a frame; one is enough between two frames; two in a row are an empty frame, discarded and not an FCS error | `receive`, `tx_problems` | SKR1.1 section 3.1, page 5 | "Only one Flag Sequence is required between two frames." | verified |
| KR1.6 | Address FF, Control 03; frames with others are silently discarded (SHOULD) | code 04 | SKR1.1 section 3.1, pages 5 and 6 | "Frames with unrecognized Addresses SHOULD be silently discarded." | verified |
| KR1.7 | Flag, Control Escape (7D) and every octet in the sending map become 7D and the octet XOR 20, after the FCS is computed. Printed examples: 7E, 7D, 03, 11, 13 (and 91, 93 for modems that drop bit 8) | `escape`, `_selfcheck_vectors` | SKR1.1 section 4.2, pages 8 and 9 | "0x7e is encoded as 0x7d, 0x5e." | verified |
| KR1.8 | Default maps, sending and receiving, are FFFFFFFF: octets 00 to 1F | `must_escape`, `receive` | SKR1.1 section 7.1, page 14 | "the default receiving ACCM is 0xffffffff" | verified |
| KR1.9 | A transmitter may also escape octets 40 to FF except 5E | `may_escape`, the peer | SKR1.1 section 7.1, page 14 | "in the range 0x40 through 0xff (except 0x5e) in Control Escape format" | verified |
| KR1.10 | FCS-16: x^16 + x^12 + x^5 + 1, reflected 8408, over Address, Control, Protocol, Information and Padding | `fcs_run` | SKR1.1 section 3.1, page 6; C.1, page 18 | "The FCS-16 generator polynomial: x**0 + x**5 + x**12 + x**16." | verified; the generated table equals all 256 printed entries |
| KR1.11 | The complement is sent, least significant octet first | `with_fcs` | SKR1.1 section 3.1, page 6; C.2, page 20 | "The FCS is transmitted least significant octet first" | verified |
| KR1.12 | Initial value FFFF; the register over a good frame with its FCS is F0B8 | `INIT`, `RESIDUE` | SKR1.1 C.2, page 20 | "#define PPPGOODFCS16 0xf0b8" | verified |
| KR1.13 | On reception a flagged octet below 20 is removed before the FCS, then 7D is removed and the next octet XORed with 20, unless that is a flag, which aborts | `receive` | SKR1.1 section 4.2, page 8 | "If it is flagged in the receiving ACCM, it is simply removed" | verified. That this holds between 7D and its octet too is this judge's reading of "each octet"; TASK.md states it |
| KR1.14 | Invalid, discarded and not counted as FCS errors: under 4 octets, 7D before the closing flag, a 0 stop bit | code 03 | SKR1.1 section 4.3, page 9 | "are silently discarded, and not counted as a FCS error" | verified. Counting the 4 octets after un-escaping is this judge's reading; TASK.md states it |
| KR1.15 | "Silently discard" means no further processing; logging and counting are recommended, which is why the host gets a code | outbox codes | SKR1.1 section 1.2, page 2 | "discards the packet without further processing" | verified |
| KR1.16 | A frame can start with 7E FF 7D 23 C0 21 or 7E 7D DF 7D 23 C0 21 (LCP) | `_selfcheck_vectors` | SKR1.1 appendix B, page 17 | "7e ff 7d 23 c0 21" | verified |
| KR1.20 | 115200 bit/s is a DTE-DCE rate | `BAUD` | SKR1.3 section 6.2.10, page 30 | "should operate, e.g. "19 200" or "115 200"" | verified (an example of a rate, in a parameter's definition; not a table of standard rates) |
| KR1.21 | Start-stop characters may run from 2.5% below to 1% above the nominal rate | `FAST`, `SLOW` | SKR1.4 section 3 a), page 1 | "basic range: +1% to -2.5%" | verified, but V.14 covers rates up to 19200; at 115200 it is taken over as the only fetched start-stop tolerance. RFC 1662 gives none |
| KR1.22 | Information, with padding, is 0 to 1500 octets unless another MRU is negotiated | packet lengths | SKR1.2 section 2, Information Field | "Receive Unit (MRU), which defaults to 1500 octets" | verified |
| KR1.23 | Protocol is sent most significant octet first; the first octet is even, the second odd; two octets unless compression is negotiated | `rand_payload` | SKR1.2 section 2, Protocol Field | "All Protocols MUST be odd" | verified |

## Round 2 order 2: `sdi_video` (cannot; no judge, no firmware)

Source: SP90 (Rec. ITU-R BT.656-5, 12/2007), read again on 2026-12-28.

| Id | Fact | Used at | Source | Quote | Status |
|---|---|---|---|---|---|
| KR2.1 | The video words are a multiplex of 27 Mword/s; the serial interface sends the same 10-bit words one bit after another on one channel, so 270 Mbit/s. | the proof | SP90 Part 1 and Part 2, 1 | "conveyed as a 27 Mword/s multiplex" | verified; the product 27 M x 10 is ours |
| KR2.2 | The serial form is the only one in this row, it has one rate, and it is scrambled (x^9 + x^4 + 1, then x + 1) and sent in NRZI, so a pin must be able to change at every bit. | the proof | SP90 Part 2, 2 and 4 | "The signal is transmitted in NRZI form, for which the bit polarity is irrelevant." | verified |

The chip: every pin effect is registered on a clock edge (`docs/SEMANTICS.md`,
"at the end of cycle c"), the serializer's symbol is a whole number of cycles
(`docs/SERIALIZER.md`), and the clock is 60 MHz. One pin carries at most 60
million levels a second. The source needs 270 million: 4.5 times too fast, for
the slowest thing the interface sends. A receiver fails the same way, since an
input is sampled once a cycle. Reason: rate.

## Round 2 order 3: `mfm_floppy`

Written 2026-12-28 from copies fetched that day (ECMA-70: the registered copy). The PDFs are
scans without a full text layer; the quotes were read from the page images.

### Sources

| Id | Document | URL | sha256 | Fetched |
|---|---|---|---|---|
| SKR3.1 | ECMA-70, Data Interchange on 130 mm Flexible Disk Cartridges Using MFM Recording at 7958 ftprad on 40 Tracks on Each Side, 2nd ed., June 1986 | https://ecma-international.org/wp-content/uploads/ECMA-70_2nd_edition_june_1986.pdf (copy: sources/B/mfm_floppy.pdf) | `21fc6b3bcfd34a65` | 2026-12-28 |
| SKR3.2 | TEAC FD-55BV-06 Mini Flexible Disk Drive Specification, Rev. C | https://web.archive.org/web/20190123153750id_/http://bitsavers.org/pdf/teac/FD55BV_Spec.pdf (fetch/fd55spec.pdf) | `84687ce46b656d0e` | 2026-12-28 |
| SKR3.3 | NEC uPD765A Single/Double Density Floppy Disk Controller data sheet | http://dunfield.classiccmp.org/r/765.pdf (fetch/765.pdf) | `5d1ca32a6b00db5f` | 2026-12-28 |
| SKR3.4 | Shugart SA455/465 service manual (drive interface, seen for comparison) | http://dunfield.classiccmp.org/r/sa455.pdf (fetch/sa455.pdf) | `bad6de395a0129b3` | 2026-12-28 |

bitsavers.org itself answered 403 to curl; the archive's unmodified copy was used for SKR3.2.

### Facts

| Id | Fact | Used at | Source, place | Quote | Status |
|---|---|---|---|---|---|
| KR3.1 | Two sector formats: 16 sectors of 256 bytes, 9 sectors of 512 | role | SKR3.1 6.8, 6.11, 10.8 | "All tracks are divided into 9 sectors of 512 bytes." | verified |
| KR3.2 | Nominal bit cell 125.7 microradians | CELL | SKR3.1 10.4.1 (6.4.1) | "nominal bit cell length is 125,7 microradians" | verified |
| KR3.3 | 300 rpm, 6 rpm either way; with KR3.2 the cell is 4.0 us | CELL | SKR3.1 sect. 8, 11 | "shall be 300 rpm ± 6 rpm" | verified |
| KR3.4 | Average cell over a sector within 3.5 % of nominal; average of the last 8 cells within 8 % of that | RATE | SKR3.1 10.4.2, 10.4.3 | "within ± 3,5% of the nominal bit cell length" | verified |
| KR3.5 | A ONE is a transition at the cell's centre | encode | SKR3.1 10.1 (6.1.2) | "written at the centre of each bit cell containing a ONE" | verified |
| KR3.6 | Two ZEROs: a transition at the boundary between them | encode | SKR3.1 6.1.2 ii | "boundary between consecutive bit cells containing ZEROs" | verified |
| KR3.7 | Spacing windows 80-120, 130-165, 185-225 % of the short-term average | SHIFT, spacing_problems | SKR3.1 10.5.1 to 10.5.3 | "shall be between 130% and 165% of the short-term average" | verified |
| KR3.8 | B8, the most significant bit, is recorded first | encode | SKR3.1 6.7, 12.2.1 | "with B8 most significant and recorded first" | verified |
| KR3.9 | (A1)* lacks the boundary transition between B3 and B4 | SYNC | SKR3.1 10.12 (6.12) | "the boundary transition between B3 and B4 is missing" | verified |
| KR3.10 | Format 1: identifier 12 (00), 3 (A1)*, (FE), C, Side, S, (01), EDC; Data Block 12 (00), 3 (A1)*, mark, 256 bytes, EDC | sector | SKR3.1 8.2, 8.4 | "This byte shall always be a (01)-byte." | verified |
| KR3.11 | Format 2: the same with 4th byte (02) and 512 bytes | sector | SKR3.1 11.2, 11.4 | "The 4th byte shall always be a (02)-byte." | verified |
| KR3.12 | EDC polynomial x^16+x^12+x^5+1 | edc | SKR3.1 10.13 (6.13) | "through a 16-bit shift register described by the generator polynomial" | verified |
| KR3.13 | Register set to ONEs, not inverted; ZERO after data and EDC | edc | SKR3.1 App. F | "register contents will be all ZERO if the record does not contain errors" | verified |
| KR3.14 | The EDC starts with the first (A1)* and ends with the last byte before it | edc | SKR3.1 11.2.2.4, 11.4.3 | "starting with the first (A1)*-byte of the Data Mark" | verified |
| KR3.15 | Short data are filled with (00) | full, rtl_case | SKR3.1 11.4.2 (9.4.2.4.2) | "the remaining positions shall be filled with (00)-bytes" | verified |
| KR3.16 | Format 1 also has mark (F8); if the field then starts with D its EDC is right | payload | SKR3.1 9.4.2.4.1, 9.4.2.4.3 | "if the 1st character is CAPITAL LETTER D, then the EDC shall be correct" | verified |
| KR3.17 | Gaps: 22 (4E) after the identifier; 54 (format 1) or 80 (format 2) after the Data Block | sector, writes | SKR3.1 8.3, 8.5, 11.3, 11.5 | "This field shall comprise 80 initially recorded (4E)-bytes." | verified |
| KR3.18 | Gap bytes can be spoiled where a later write began or ended | splice | SKR3.1 11.3, 11.5 | "These bytes may have become ill-defined due to overwriting." | verified |
| KR3.19 | Index Gap: 32 (4E), first 16 may be ill-defined (format 1); 32 to 146 bytes without (A1)* (format 2) | start, revolution | SKR3.1 8.1, 11.1 | "at least 32 and at most 146 bytes of unspecified content" | verified |
| KR3.20 | Format 2 sectors may stand in any order | revolution | SKR3.1 11.2.2.2 | "may be recorded in any order of their sector numbers" | verified |
| KR3.21 | WRITE DATA: 4, 6, 8 us within 0.5 %; pulse 0.10 to 2.5 us; leading edge counts | writes | SKR3.2 1-8-3 (6), Fig. 105 | "The pulse width shall be 0.10usec through 2.5usec" | verified |
| KR3.22 | WRITE GATE to first pulse and last pulse to WRITE GATE off: 8 us at most | writes | SKR3.2 Fig. 105 | "8us, Max." | verified |
| KR3.23 | READ DATA pulse 1 us, 0.5 either way; leading edge counts | Drive | SKR3.2 (11), Fig. 107 | "Leading edge of the pulse shall be used as the reference." | verified |
| KR3.24 | READ DATA is off while writing and until 1 ms after | Drive | SKR3.2 (11)(c) iii | "More than 1msec after the WRITE GATE signal becomes FALSE." | verified |
| KR3.25 | INDEX: 2 to 5.5 ms wide, every 200 ms within 3 ms; leading edge counts | Drive, revolution | SKR3.2 (10), Fig. 106 | "there will be one index pulse on this line per one revolution" | verified |
| KR3.26 | Instantaneous speed variation of the drive under 1.5 % | RIPPLE | SKR3.2 1-6 (2) | "Instantaneous speed variation (ISV) : Less than ±1.5%" | verified |
| KR3.27 | A controller gives up when the index has passed twice | revolution | SKR3.3 p. 470 | "detects the Index Hole twice without finding the right sector" | verified |
| KR3.28 | A wrong EDC makes the sector defective | bad_read, bad_write | SKR3.1 11.2.2.4, 11.4.3 | "If the EDC is incorrect, then the sector is defective." | verified |
| KR3.29 | The interface lines are true when low | pins | SKR3.2 1-8-3 | "LOW level of the signals is TRUE." | verified |
| KR3.30 | This drive's bit displacement is within 700 ns of nominal, for a PLL separator | report | SKR3.2 Fig. 107 | "displacement of any bit position does not exceed ±700nsec" | verified |
| KR3.31 | MFM data rate 250 kbit/s | CELL | SKR3.2 1-6 (1) | "Data transfer rate (K bits/sec)" (MFM column: 250) | verified |
| KR3.32 | Track 00, side 0 of format 1 is two-frequency, 128 bytes: not used here | case | SKR3.1 6.1.1, 7.4 | "The mode of recording shall be Two-Frequency" | verified |
| KR3.33 | Half-cell words 4489, 44A9, AAAA, 9254, 5554, 5545 | TASK.md | computed from KR3.5, 6, 8, 9 | none | derived |
| KR3.34 | The EDC examples of TASK.md; the source prints none | TASK.md | computed from KR3.12 to 14; Python's binascii.crc_hqx agrees | none | derived |

## Round 2 order 4: `mavlink`

Every copy is in `judge/fetch/` except SKR4.1, which is
`/Users/ahanshah/keyer-round2-work/sources/A/mavlink.html`. The GitHub files
were taken from each repository's `master` on 2026-12-28: mavlink `99248c8b`,
c_library_v2 `17d42c31`, rust-mavlink `d2d6bbf3`, c_uart_interface_example
`dfd417c8`.

### Sources

| Id | Document | URL | sha256 (first 16) | Fetched |
|---|---|---|---|---|
| SKR4.1 | MAVLink Guide: Packet Serialization (the registered source) | https://mavlink.io/en/guide/serialization.html | `4f6de481cb32c31a` | 2026-12-28 |
| SKR4.2 | MAVLink Guide: Message Signing | https://mavlink.io/en/guide/message_signing.html | `9f5d7084e555bc6c` | 2026-12-28 |
| SKR4.3 | MAVLink Guide: MAVLink 2 | https://mavlink.io/en/guide/mavlink_2.html | `98064d0403405c0a` | 2026-12-28 |
| SKR4.4 | MAVLink Guide: MAVLink Versions | https://mavlink.io/en/guide/mavlink_version.html | `045e363fff6c4bf8` | 2026-12-28 |
| SKR4.5 | MAVLink Guide: Routing | https://mavlink.io/en/guide/routing.html | `b7e9626c8482b224` | 2026-12-28 |
| SKR4.6 | MAVLink Guide: Packet Loss Calculation | https://mavlink.io/en/guide/packet_loss.html | `5f17f8c92f5266b8` | 2026-12-28 |
| SKR4.7 | MAVLink Guide: Command Protocol | https://mavlink.io/en/services/command.html | `3a3d46a0b27955b7` | 2026-12-28 |
| SKR4.8 | mavlink `common.xml` | https://raw.githubusercontent.com/mavlink/mavlink/master/message_definitions/v1.0/common.xml | `28d957c45b9a4759` | 2026-12-28 |
| SKR4.9 | mavlink `minimal.xml` | https://raw.githubusercontent.com/mavlink/mavlink/master/message_definitions/v1.0/minimal.xml | `7b1e79a1cadedb61` | 2026-12-28 |
| SKR4.10 | c_library_v2 `checksum.h` | https://raw.githubusercontent.com/mavlink/c_library_v2/master/checksum.h | `8d6cac8dee37e6d6` | 2026-12-28 |
| SKR4.11 | c_library_v2 `mavlink_helpers.h` | https://raw.githubusercontent.com/mavlink/c_library_v2/master/mavlink_helpers.h | `d0400e7cd9b8e413` | 2026-12-28 |
| SKR4.12 | c_library_v2 `mavlink_types.h` | https://raw.githubusercontent.com/mavlink/c_library_v2/master/mavlink_types.h | `4ed80d00c174ea2b` | 2026-12-28 |
| SKR4.13 | c_library_v2 `common/common.h` | https://raw.githubusercontent.com/mavlink/c_library_v2/master/common/common.h | `98c9195889971d15` | 2026-12-28 |
| SKR4.14 | c_library_v2 `common/mavlink_msg_command_long.h` | https://raw.githubusercontent.com/mavlink/c_library_v2/master/common/mavlink_msg_command_long.h | `da154b6d7d22d2d0` | 2026-12-28 |
| SKR4.15 | c_library_v2 `common/mavlink_msg_command_ack.h` | https://raw.githubusercontent.com/mavlink/c_library_v2/master/common/mavlink_msg_command_ack.h | `7621c6eb1147065c` | 2026-12-28 |
| SKR4.16 | Catalogue of parametrised CRC algorithms, 16 bits | https://reveng.sourceforge.io/crc-catalogue/16.htm | `90016e02a1b605b3` | 2026-12-28 |
| SKR4.17 | c_uart_interface_example `mavlink_control.cpp` | https://raw.githubusercontent.com/mavlink/c_uart_interface_example/master/mavlink_control.cpp | `8d894591cd9e8ef0` | 2026-12-28 |
| SKR4.18 | c_uart_interface_example `README.md` (`serial_port.cpp`, `47698db8ae227a76`, says the same) | https://raw.githubusercontent.com/mavlink/c_uart_interface_example/master/README.md | `c80107ac61e28832` | 2026-12-28 |
| SKR4.19 | TI SPRUGP1, KeyStone UART User Guide, November 2010 | https://www.ti.com/lit/ug/sprugp1/sprugp1.pdf | `263c16b488911a35` | 2026-12-28 |
| SKR4.20 | rust-mavlink `mavlink/tests/test_shared/mod.rs` | https://raw.githubusercontent.com/mavlink/rust-mavlink/master/mavlink/tests/test_shared/mod.rs | `7746b4a3e60aff5a` | 2026-12-28 |
| SKR4.21 | rust-mavlink `mavlink/tests/v2_encode_decode_tests.rs` | https://raw.githubusercontent.com/mavlink/rust-mavlink/master/mavlink/tests/v2_encode_decode_tests.rs | `d15a138c845f77ed` | 2026-12-28 |
| SKR4.22 | rust-mavlink `mavlink/tests/signing.rs` | https://raw.githubusercontent.com/mavlink/rust-mavlink/master/mavlink/tests/signing.rs | `6b4f5124741dd48f` | 2026-12-28 |
| SKR4.23 | rust-mavlink `mavlink/tests/parity/real_mavlink_stream.bin` (its README: `3895e1c54ad6d1bd`) | https://raw.githubusercontent.com/mavlink/rust-mavlink/master/mavlink/tests/parity/real_mavlink_stream.bin | `72b6996da725d3e3` | 2026-12-28 |

### Facts

| Id | Fact | Used at | Source, place | Quote | Status |
|---|---|---|---|---|---|
| KR4.1 | A MAVLink 2 packet: 0xFD, len, incompat_flags, compat_flags, seq, sysid, compid, msgid (3 bytes, low first), payload of len bytes (0 to 255), checksum (low byte first), optional signature. 12 to 280 bytes | TASK 3; `packet`, `Deframer` | SKR4.1, MAVLink 2 Packet Format | "Below is the over-the-wire format for a MAVLink 2 packet" | verified |
| KR4.2 | A MAVLink 1 packet: 0xFE, len, seq, sysid, compid, msgid (1 byte), payload, checksum (low byte first). 8 to 263 bytes | TASK 3; `packet`, `Deframer` | SKR4.1, MAVLink 1 Packet Format | "Below is the over-the-wire format for a MAVLink 1 packet" | verified |
| KR4.3 | A receiver drops a packet that has any incompatibility flag it does not understand | TASK 4; `heard`, errors | SKR4.1, Incompatibility Flags | "must discard a packet if it does not understand any flag" | verified |
| KR4.4 | Compatibility flags may be ignored; the packet is handled as usual | TASK 4; errors | SKR4.1, Compatibility Flags | "can safely ignore flags it doesn't understand in the compat_flags field" | verified |
| KR4.5 | Fields of more than one byte go low byte first | TASK 3 | SKR4.1, Packet Format | "multi-byte fields are serialized in little-endian format" | verified |
| KR4.6 | MAVLink 2 cuts zero bytes off the end of the payload before sending, but never its first byte; MAVLink 1 sends them all | TASK 3, 4, 5; `truncate` | SKR4.1, Empty-Byte Payload Truncation | "The first byte of the payload is never truncated" | verified |
| KR4.7 | The checksum covers the packet without start marker and signature, then the CRC_EXTRA byte | TASK 3; `packet` | SKR4.1, Checksum; CRC_EXTRA Calculation | "The CRC covers the whole message, excluding magic byte and the signature" | verified |
| KR4.8 | Flag 0x01 means 13 signature bytes follow the checksum. A receiver without signing drops such a packet | TASK 4; errors | SKR4.2, Frame Format | "a MAVLink library that does not support signing must drop signed packets" | verified |
| KR4.9 | CRC-16/MCRF4XX: start 0xFFFF; per byte t = byte XOR low half; t ^= t<<4 (8 bits); crc = crc>>8 ^ t<<8 ^ t<<3 ^ t>>4 | TASK 3; `crc16` | SKR4.10, `crc_accumulate`, X25_INIT_CRC | "Accumulate the CRC16_MCRF4XX checksum by adding one char at a time" | verified |
| KR4.10 | The same CRC: polynomial 0x1021 reflected, no final XOR; "123456789" gives 0x6F91 | TASK 3; vectors | SKR4.16, CRC-16/MCRF4XX | "init=0xffff refin=true refout=true xorout=0x0000 check=0x6f91" | verified |
| KR4.11 | A MAVLink 2 packet whose trailing zeros were sent is still valid | TASK 4; lengths | SKR4.1, Empty-Byte Payload Truncation | "must still support decoding of the message (if it is otherwise valid)" | verified |
| KR4.12 | A sender with another definition of a message has another CRC_EXTRA, so its checksum does not match; a library should report the bad CRC | TASK 4; errors | SKR4.1, Payload Format | "should notify a bad CRC during decoding" | verified |
| KR4.13 | CRC_EXTRA: HEARTBEAT (0) 50, COMMAND_LONG (76) 152, COMMAND_ACK (77) 143, ENCAPSULATED_DATA (131) 223, TUNNEL (385) 147 | TASK 3; `EXTRA` | SKR4.13, MAVLINK_MESSAGE_CRCS | "{76, 152, 33, 33, 3, 30, 31}, {77, 143, 3, 10, 3, 8, 9}" | verified |
| KR4.14 | The sequence number goes up by one for each message a component sends on a channel and wraps after 255 | TASK 5; `check_packets` | SKR4.6; SKR4.1 | "an 8 bit field that is incremented each time a message is emitted" | verified |
| KR4.15 | COMMAND_LONG on the wire: param1 to param7 (floats, bytes 0 to 27), command (28, 29), target_system (30), target_component (31), confirmation (32): 33 bytes | TASK 4; `command_long` | SKR4.14, packing (offsets); SKR4.1, Field Reordering | "_mav_put_uint16_t(buf, 28, command);" | verified |
| KR4.16 | COMMAND_ACK on the wire: command (0, 1), result (2), progress (3), result_param2 (4 to 7), target_system (8), target_component (9). The targets name the sender of the command | TASK 5; `command_ack` | SKR4.15, packing; SKR4.8, message 77 | "This is the ID of the system that sent the command" | verified |
| KR4.17 | progress and all after it are extension fields; a MAVLink 1 COMMAND_ACK is the 3 bytes before them | TASK 5; `command_ack` | SKR4.15, lengths; SKR4.11, `mavlink1?min_length`; SKR4.8, `<extensions/>` | "#define MAVLINK_MSG_ID_77_MIN_LEN 3" | verified |
| KR4.18 | A component handles a message when target_system is 0, or is its own and target_component is 0 or its own | TASK 4; `heard` | SKR4.5, Routing Detail | "The target_system matches its system ID and the target_component field is omitted" | verified |
| KR4.19 | Each command is answered with a COMMAND_ACK; without one the sender repeats the command with confirmation raised by one | TASK 4, 6; errors | SKR4.7, introduction and COMMAND_LONG sequence; SKR4.8, message 76 | "If no acknowledgement is received the command must be automatically re-sent" | verified |
| KR4.20 | HEARTBEAT frames, versions 2 and 1 (seq 239, sender 1/2), whole | TASK 7; vectors | SKR4.20, HEARTBEAT_V2, HEARTBEAT_V1 | (bytes) | verified |
| KR4.21 | A MAVLink 2 COMMAND_LONG cut to 30 payload bytes, whole | TASK 7; vectors | SKR4.21, COMMAND_LONG_TRUNCATED_V2 | "A COMMAND_LONG message with a truncated payload (allowed for empty fields)" | verified |
| KR4.22 | A signed HEARTBEAT, whole | vectors | SKR4.22, HEARTBEAT_SIGNED | (bytes) | verified |
| KR4.23 | A serial capture of a Pixhawk 4 Mini: 878 packets. This judge's CRC and the table of KR4.13's source fit every one, with no byte left over | vectors (four of them) | SKR4.23 | "a raw serial capture from a Holybro Pixhawk 4 Mini" | verified |
| KR4.24 | The MAVLink project's own UART example runs at 57,600 baud, 8 data bits, no parity, 1 stop bit unless told otherwise. The serialization page gives no rate | TASK 2; `BAUD` | SKR4.17, `int baudrate = 57600;`; SKR4.18 | "with 57600 baud, 8 data bits, no parity, 1 stop bit (8N1)" | verified |
| KR4.25 | A UART character: a start bit, the data bits with D0 first, the stop bit | TASK 2; `chars` | SKR4.19, 2.4.3 and Figure 2-3 | "1 START bit + data bits (5, 6, 7, 8) + 1 PARITY bit (optional)" | verified |
| KR4.26 | MAV_RESULT: 0 ACCEPTED, 3 UNSUPPORTED | TASK 5 | SKR4.8, enum MAV_RESULT | "Command is not supported (unknown)." | verified |
| KR4.27 | Command 2500 is MAV_CMD_VIDEO_START_CAPTURE; component id 100 is MAV_COMP_ID_CAMERA; ids of senders are 1 to 255 | TASK 1 | SKR4.8; SKR4.9; SKR4.1 | "MAV_CMD_VIDEO_START_CAPTURE" | verified |
| KR4.28 | The MAVLink project's C parser treats a message id outside its table as a bad CRC, after taking the whole packet in | TASK 4; errors | SKR4.11, `mavlink_frame_char_buffer` | "Message not found in CRC_EXTRA table." | verified |
| KR4.29 | A receiver that does not know a version skips its packets, so a version 1 sender could not read a version 2 answer | TASK 5 | SKR4.1, magic; SKR4.4 | "Any system that does not understand protocol version will skip the packet." | verified |
| KR4.30 | The current C library also defines flags 0x02 (32-bit system id) and 0x04 (32-bit target). The serialization page lists 0x01 only, "at time of writing"; a component without them must drop the packet (KR4.3) | TASK 4 | SKR4.12, incompat_flags bits | "source system ID in this message's header is 32 bit" | verified |
| KR4.31 | On an unknown incompatibility flag the C parser lets go at that byte and looks for the next start marker, inside the same packet too | TASK 4 | SKR4.11, GOT_LENGTH | "message includes an incompatible feature flag" | verified |

The limits in TASK.md marked "this sheet's" (edge tolerance, idle times,
answer and report times, TX high after reset) are not MAVLink's: the sources
give none.

## Round 2 order 5: `irig_b`

Written 2026-12-28 from the source below, read in this session. Page numbers are the document's own.

### Sources

| # | Document | URL | sha256 | Fetched |
|---|---|---|---|---|
| SKR5.1 | IRIG Serial Time Code Formats, RCC 200-16, August 2016, Range Commanders Council | <https://web.archive.org/web/2018id_/http://www.wsmr.army.mil/RCCsite/Documents/200-16_IRIG_Serial_Time_Code_Formats/200-16_IRIG_Serial_Time_Code_Formats.pdf> | `1ed96276cab951be` | 2026-12-28 (the registered copy, `sources/A/irig_b.pdf`; hash checked in this session) |

No other source was needed.

### Facts

| # | Fact | Used at | Source | Quote | Status |
|---|---|---|---|---|---|
| KR5.1 | A format B frame is one second and starts with two 8 ms pulses in a row, P0 then Pr. Pr is index count 0; P0 is index count 99 of the frame before | frame start on both lines | SKR5.1 5.3 (p. 5-5), 3.4 (p. 3-1) | "identified by two consecutive 8.0-ms bits, P0 and Pr" | verified |
| KR5.2 | 100 pulses a second, one each 10 ms, measured between leading edges; the leading edge is the on-time point | the 10 ms grid | SKR5.1 3.3, table 3-1 (p. 3-1), table 5-6 (p. 5-9) | "The on-time reference point for all bits is the leading edge of the bit." | verified |
| KR5.3 | B004 is format B, pulse width code, no carrier, with BCD time of year, BCD year, control functions and SBS. Coded expressions 0 to 7 are all permissible for B: 0 TOY CF SBS, 1 TOY CF, 2 TOY, 3 TOY SBS, 4 TOY YEAR CF SBS, 5 TOY YEAR CF, 6 TOY YEAR, 7 TOY YEAR SBS | choice of format; the judge's senders | SKR5.1 figure 4-1 (p. 4-1), table 4-1 (p. 4-2) | "BCDTOY, BCDYEAR, CF, SBS" | verified |
| KR5.4 | A 0 and an index marker are 2 ms long, a 1 is 5 ms | widths | SKR5.1 5.3 (p. 5-5), table 5-6 (p. 5-9) | "duration of 2.0 ms and a binary 1 has duration of 5.0 ms" | verified |
| KR5.5 | Position identifiers P1 to P9 and P0, at index counts 9, 19, ... 99, and Pr are 8 ms long | widths, structure check | SKR5.1 table 5-6 (p. 5-9), 3.5 (p. 3-2) | "Position identifiers: 8 ms" | verified |
| KR5.6 | BCD places, least significant bit first: seconds 1-4, 6-8; minutes 10-13, 15-17; hours 20-23, 25-26; days 30-33, 35-38, 40-41; year 50-53, 55-58 | frame layout | SKR5.1 table 5-4 (p. 5-7), table 3-3 (p. 3-2), figure 5-2 (p. 5-6) | "The LSB occurs first." | verified. Table 5-5 prints weight 20 for counts 57 and 58; table 5-4 and figure 5-2 print 40 and 80, which are used |
| KR5.7 | Control functions 1 to 9 at counts 60-68, 10 to 18 at 70-78; straight binary seconds of the day, 17 bits, 2^0 to 2^8 at 80-88 and 2^9 to 2^16 at 90-97 | frame layout | SKR5.1 table 5-4 (p. 5-7), 3.7 (p. 3-3) | "beginning with the LSB (20) at index count 80" | verified ("20" is 2 to the power 0) |
| KR5.8 | Every count that carries nothing else holds an index marker, 2 ms: 5, 14, 18, 24, 27, 28, 34, 42-48, 54, 98; also the places of a word a format leaves out | layout; formats B000 to B007 read as zeros | SKR5.1 3.9 (p. 3-4), table 5-4 | "Index markers occur at each index count position, which is not assigned" | verified (the list computed from table 5-4) |
| KR5.9 | At 2400 the clock and the SBS read 0 and the day goes on; after day 365, or 366 in a leap year, comes day 001 | the generator's counting | SKR5.1 3.6 (p. 3-2) | "reads day 001 at 2400 of day 365 or day 366 in a leap year" | verified |
| KR5.10 | The year is two BCD digits and counts to 2099. Leap years are the Gregorian ones, 2000 among them, so within 2000 to 2099 every year divisible by 4 | the generator's counting | SKR5.1 3.6 (p. 3-2), A.1 (p. A-1) | "cycles to the next year on January 1st of each year" | verified; the last clause computed |
| KR5.11 | Any control bits may take any value in any frames; their meaning is the user's | random CF bits, updates | SKR5.1 5.3 (p. 5-5) | "can be programmed to read a binary 1 or 0 during any specified" | verified |
| KR5.12 | Level shift jitter of format B, pulse to pulse on the leading edges: at most 200 ns; rise time at most 1 us | the 200 ns limit (rise time is the driver's) | SKR5.1 table C-1 (p. C-1), 3.2 (p. 3-1) | "variation at the 50% amplitude points on the leading edges of successive pulses" | verified |
| KR5.13 | Worked frame: figure 5-2 draws the frame of day 173, 21 h 18 min 42 s, year 03, control bits 0, and names that time. The drawn SBS bits give 76722 = 21 x 3600 + 18 x 60 + 42 | `_selfcheck_vectors`, TASK.md | SKR5.1 figure 5-2 (p. 5-6) | "173 Days, 21 Hours, 18 Minutes, 42.750 Seconds" | verified; widths measured on the page rendered at 600 dpi |
| KR5.14 | A pulse is the high level | polarity | SKR5.1 figures 4-2 (p. 4-6) and 5-2 (p. 5-6), drawn | "ON-TIME 1 PPS" (figure 4-2, over B000's rising edge) | verified (drawing) |
| KR5.15 | The source gives no checksum, no answer to a frame, no receiver tolerance and no tolerance for the pulse widths | TASK.md marks these as its own rules | SKR5.1, whole text | (none: an absence) | verified by reading all chapters |

## Round 2 order 7: `nmea0183`

"PDF p." is the page of the file; the printed page number follows where there is one. SiRF's manual is the
registered source; it covers SiRF's subset of NMEA 0183 and refers to the NMEA standard, which is sold and was not
fetched. Prose quotes are from SKR7.1, but for one in KR7.3; from the other sources the rows give table entries and
numbers as printed, and restate the rest with the place to check.

### Sources

| Id | Document | URL | sha256 prefix | Fetched |
|---|---|---|---|---|
| SKR7.1 | NMEA Reference Manual, Rev 2.1, December 2007, part 1050-0042, SiRF Technology (copy hosted by SparkFun) | <https://www.sparkfun.com/datasheets/GPS/NMEA%20Reference%20Manual-Rev2.1-Dec07.pdf> | `e3faf9a38c9ee4ce` | 2026-12-28 (the round's registered copy) |
| SKR7.2 | GPS 18x Technical Specifications, Garmin | <https://static.garmin.com/pumac/GPS_18x_Tech_Specs.pdf> | `697e5f529f95d7b8` | 2026-12-28 |
| SKR7.3 | u-blox 8 / u-blox M8 Receiver description, UBX-13003221 R28, u-blox | <https://content.u-blox.com/sites/default/files/products/documents/u-blox8-M8_ReceiverDescrProtSpec_UBX-13003221.pdf> | `241b6bce16f27fa7` | 2026-12-28 |
| SKR7.4 | TL16C550C data sheet, SLLS177I, Texas Instruments | <https://www.ti.com/lit/ds/symlink/tl16c550c.pdf> | `3ef2d68733a8599c` | 2026-12-28 |
| SKR7.5 | NMEA 0183 page of the National Marine Electronics Association | <https://www.nmea.org/nmea-0183.html> | `8513c7a1f911e250` | 2026-12-28 |

Not fetched: the NMEA 0183 standard itself (sold by NMEA); an Analog Devices note on UART clock accuracy (the
server closed the connection).

### Facts

| Id | Fact | Used at | Source and place | Quote or table entry | Status |
|---|---|---|---|---|---|
| KR7.1 | The port runs at 1200, 2400, 4800, 9600, 19200, 38400, 57600 or 115200 baud; the examples use 9600 | the rate | SKR7.1 PDF p. 20 (2-3), Table 2-4 | "1200, 2400, 4800, 9600, 19200, 38400, 57600, and 115200" | confirmed |
| KR7.1a | The NMEA standard itself is a 4800 baud bus (38400 for 0183-HS); 9600 is what SKR7.1's examples and u-blox's port table list | the choice of 9600 | SKR7.5; SKR7.2 PDF p. 16, Table 3; SKR7.3 PDF p. 51 | SKR7.5: "4800-baud", "38.4K-baud"; SKR7.2 Table 3: "9600 960"; SKR7.3 table: "9600 8 none 1" | confirmed |
| KR7.2 | 8 data bits, no parity, 1 stop bit | the character | SKR7.1 PDF p. 20, example of message 100; SKR7.3 PDF p. 51, UART table | "Switch to SiRF binary protocol at 9600,8,N,1" | confirmed |
| KR7.3 | On an asynchronous line the least significant bit goes first and the line rests at mark, logic high at a UART's pin; a character is start bit, 8 data bits, stop bit | the character | SKR7.4 PDF p. 23, register table, note 1; p. 5, SOUT; p. 1, description | SKR7.4 p. 23, of bit 0: "It is the first bit serially transmitted or received"; idle level and character form restated from p. 5 and p. 1 | confirmed for a UART; SKR7.1 leaves it to the reader |
| KR7.4 | At 9600 baud 960 characters go in a second, so a character takes 10 bits | the character | SKR7.2 PDF p. 16, Table 3 | Table 3, Baud and Characters per Second: "9600 960" | confirmed |
| KR7.5 | An input message is `$PSRF` + three-digit message id, the data, `*` + checksum, CR LF; ids begin at 100 | framing | SKR7.1 PDF p. 18 (2-1), Table 2-1 and note 1 | "Input messages begin at MID 100" | confirmed |
| KR7.6 | CR LF ends every message, and it is what makes the receiver process the message | when a message counts | SKR7.1 PDF p. 18, note 4 | "must be sent to terminate the message and cause the receiver to process" | confirmed |
| KR7.7 | The checksum is the exclusive OR of the lower 7 bits of each character after `$` and before `*`, as two hexadecimal characters | checksum, both ways | SKR7.1 PDF p. 18, note 3 | "binary exclusive OR the lower 7 bits of each character" | confirmed |
| KR7.7a | The hexadecimal letters are capitals | checksum | SKR7.2 PDF p. 13, 4.1; every example of SKR7.1 | SKR7.1 PDF p. 20: "$PSRF100,0,9600,8,1,0*0C"; the rule itself restated from SKR7.2 | confirmed |
| KR7.8 | An input message must carry a checksum | a message without one is refused | SKR7.1 PDF p. 18, note 3 | "Use of checksums is required on all input messages" | confirmed |
| KR7.9 | A sentence is at most 82 characters, `$` and CR LF counted | lengths | SKR7.2 PDF p. 16, under Table 3 | Table 2, Maximum Characters: "GPGGA 82"; that 82 is the limit for any sentence, and what it counts, restated from under Table 3 | confirmed |
| KR7.10 | A command is refused for a wrong checksum or a parameter out of range | the error response | SKR7.1 PDF p. 23 (2-6), message 105 | "invalid checksum or parameter out of specified range" | confirmed |
| KR7.10a | A refused command gets no reply on the wire | the error response | SKR7.1 PDF p. 23: the only output it names is debug information that message 105 turns on, in no stated format | "Invalid commands generate debug information" | a reading |
| KR7.11 | Message 103 polls a standard sentence once (Mode 1) or sets its rate (Mode 0); fields Msg, Mode, Rate (0 to 255 s), CksumEnable (0 or 1) | the query | SKR7.1 PDF p. 22 (2-5), Table 2-9 | "Query the GGA message with checksum enabled" | confirmed |
| KR7.12 | Msg: 0 GGA, 1 GLL, 2 GSA, 3 GSV, 4 RMC, 5 VTG, 6 MSS (only with an internal beacon receiver), 8 ZDA (only with 1PPS); 7 and 9 not defined | the query | SKR7.1 PDF p. 22, Table 2-10 | "MSS (If internal beacon is supported)" | confirmed |
| KR7.13 | With the checksum disabled the sentence ends in CR LF with neither `*` nor digits | the reply | SKR7.1 PDF p. 22, Table 2-9: the field can be disabled; tables 1-3 to 1-13 list the field with its `*` | "0=Disable Checksum, 1=Enable Checksum" | a reading: the manual shows no such sentence |
| KR7.14 | Printed input messages whose checksum follows KR7.7: 100, 102, 103, 105 (two), 106, 112 | test vectors | SKR7.1 PDF p. 20 to 24, 26 | "$PSRF103,00,01,00,01*25" | confirmed, recomputed |
| KR7.15 | Printed output sentences whose checksum follows KR7.7: GGA, GLL, GSA, GSV (two), RMC, VTG, ZDA. GSA and RMC hold without the blanks that the PDF's text shows in empty fields; VTG holds with its one blank | test vectors | SKR7.1 PDF p. 10 to 14 | "$GPZDA,181813,14,10,2003,00,00*4F" | confirmed, recomputed |
| KR7.16 | Printed with a checksum that KR7.7 does not give: 101 (`1C`, rule `2F`), 104 (`07`, `06`), 150 (`3F` and `3E`, exchanged), GPMSS (`57`, `7B`) and GPMSK (`45`, `69`), the last two right without their final comma | not used as vectors | SKR7.1 PDF p. 20, 23, 15, 12, 26 | "$PSRF150,1*3F" | misprints, recomputed; page images looked at for 101, 104, 150 |
| KR7.17 | A baud-rate tolerance, a turn-around time and a longest pause inside a sentence | the limits | not in SKR7.1 to SKR7.5 as a limit | none | unverified: TASK.md's numbers are the judge's own |

## Round 2 order 6: `iebus`

### Sources

| Id | Document | URL | sha256 | Fetched |
|---|---|---|---|---|
| SKR6.1 | NEC, uPD72042B data sheet S13990EJ3V0DS00, 3rd ed., August 2002 (registered source) | https://www.renesas.com/en/document/dst/upd72042b-data-sheet | `535f9ce5be06ff16` | 2026-12-28 (sources/A/iebus.pdf) |
| SKR6.2 | NEC, V850/SB1, V850/SB2 user's manual, hardware, U13850EJ6V0UD, chapter 19 IEBus controller | https://www.renesas.com/us/en/document/mat/v850sb1tmv850sb2tm-hardware?r=1055511 | `c4741414e81ec565` | 2026-12-28 (fetch/v850sb_u13850ej6.pdf) |
| SKR6.3 | Renesas, V850ES/SJ3 user's manual, hardware, R01UH0248EJ0500, chapter 18 IEBus controller | https://www.renesas.com/en-us/doc/products/mpumcu/doc/v850/r01uh0249ej0500_v850essg3.pdf (redirects to /en/document/mah/v850essj3-users-manual-hardware) | `91bf8eaf89ca49d9` | 2026-12-28 (fetch/v850es_sj3_r01uh0248.pdf) |
| SKR6.4 | sigrok wiki, "Protocol decoder:iebus", four annotated scope captures (secondary: a measurement on one bus) | https://sigrok.org/wiki/Protocol_decoder:Iebus and /wimg/1/13, /0/04, /d/d2, /f/f7 | page `9f78451cf184c04b`, start `464b51a6fb5b2d3b`, bit 0 `52bb8d87e00c8cba`, bit 1 `7c60e53da6603a08`, sync `496c0159a51f5b08` | 2026-12-28 (fetch/) |
| SKR6.5 | J. Flerchinger, An in-depth look at the Toyota audio & video bus, 2006 (secondary: a measurement) | https://elinux.org/images/e/ed/Avc-lan.pdf | `633f06bade550a90` | 2026-12-28 (fetch/elinux_avclan.pdf) |
| SKR6.6 | eLinux wiki, "AVC-LAN", section Waveform (secondary: a measurement) | https://elinux.org/AVC-LAN | `2e4042401d258b19` | 2026-12-28 (fetch/elinux_avclan.html) |

SKR6.4 to SKR6.6 are not primary. The rows that rest on them are `unverified`.
From the files fetched here the quotes are table entries and labelled numbers.

### Facts

| Id | Fact | Used at | Source, page | Quote | Status |
|---|---|---|---|---|---|
| KR6.1 | The bus is wired-AND: logic 0 wins. Logic 0 is a difference of 120 mV or more between BUS+ and BUS-, logic 1 of 20 mV or less | pin, polarity | SKR6.1 2.3 (2) p. 13; 2.5 p. 21 | "The IEBus is organized by wired AND." | verified |
| KR6.2 | Half duplex, multi-master, broadcast and ordinary communication; any unit may be a slave | role | SKR6.1 2.2 p. 9 | "Half duplex asynchronous communication" | verified |
| KR6.3 | Mode 1: at most 32 data bytes a frame, approx. 18 kbps effective at fX = 6.29 MHz, 17 at 6 MHz | rate, slots | SKR6.1 table 2-1 p. 10 | table row, mode "1": "32", "Approx. 17", "Approx. 18" | verified |
| KR6.4 | fX = 6 or 6.29 MHz, +-1.5%; units of one bus use the same one | rate, tolerance | SKR6.1 p. 6 and p. 10 | "Units must use the same oscillator frequency to be able to communicate." | verified |
| KR6.5 | Frame: start bit; broadcast bit (0 broadcast, 1 ordinary); master address 12 + P; slave address 12 + P + A; control 4 + P + A; data length 8 + P + A; data fields 8 + P + A. All most significant bit first | framing | SKR6.1 fig. 2-1 p. 12, 2.3 p. 13 to 15 | "If the broadcast bit is 0, broadcast is indicated." | verified |
| KR6.6 | Even parity over each field's bits | parity | SKR6.1 2.3 (7) p. 16 | "Even parity is used." | verified |
| KR6.7 | A = 0 is acknowledged, A = 1 is not | acknowledge | SKR6.1 2.3 (8) p. 16 | "0: Indicates that transmission data has been recognized. (ACK)" | verified |
| KR6.8 | In a broadcast no slave acknowledges and the master goes on | broadcast | SKR6.1 2.2.4 p. 11, 2.3 (3) p. 13 | "For broadcast, an acknowledge signal is not output by any slave unit." (p. 15) | verified |
| KR6.9 | Broadcast to FFFH reaches all units, any other slave address the group in its high 4 bits | broadcast | SKR6.1 2.3 (3) p. 13 | "When the slave address is FFFH : General broadcast" | verified |
| KR6.10 | Slave address acknowledged only if it matches and both address parities are even; otherwise the frame ends | errors | SKR6.1 2.3 (3) p. 13, (8) 1 p. 16 | "The parity of the master address bits or slave address bits is incorrect." | verified |
| KR6.11 | Control acknowledged only for even parity and a request the unit can do; undefined values (1, 2, 8, 9, C, D) never; 3H, 7H not when the transmission buffer is empty; 4H, 5H not when unlocked; 3, 6, 7, A, B, E, F of another master not when locked | control field | SKR6.1 2.3 (8) 2 p. 16, tables 2-3, 2-4 p. 18; the whole table for 0 to 7 and A to F, 5H unlocked included: SKR6.2 table 19-5 p. 549 | "An undefined control bit setting has been made."; SKR6.2 table 19-5 (b), Lock 0: "4H ×", "5H ×" | verified |
| KR6.12 | Length 01H to FFH is 1 to 255 bytes, 00H is 256; later frames of a message give the bytes that remain; odd parity: no acknowledge, frame ends | length | SKR6.1 2.3 (5) p. 14, 15 | "the data-length bits indicate the remaining communication data length, in bytes." | verified |
| KR6.13 | Data with odd parity is dropped and not acknowledged; the sender repeats the byte until acknowledged or the frame's 32 are used; repeats count | data field | SKR6.1 2.3 (6) p. 15, (8) 4 p. 17 | "the master unit transmits the same data again." | verified |
| KR6.14 | In a master reception the master gives the synchronization of each bit, the slave puts data and parity on it, the master acknowledges | read direction | SKR6.1 2.3 (6) 2 p. 15 | "the master unit outputs a synchronization signal for each bit as it is read" | verified |
| KR6.15 | In a broadcast, a data byte with odd parity ends the reception | errors | SKR6.2 table 19-10 p. 587, Parity Error, Broadcasting communication, Reception; also p. 552, 554 | "Reception stops." | verified |
| KR6.16 | Slave status: b0 transmission buffer not empty, b1 reception buffer not empty, b2 locked, b3 0, b4 slave transmission enabled, b5 0, b7:6 01 = mode 1 | status byte | SKR6.1 table 2-5 p. 19; bits 7:6 = 01 of a mode 1 unit: SKR6.2 p. 555 note 4 | "The slave transmission buffer is not empty."; SKR6.2 p. 555: "0 1 Mode 1" | verified |
| KR6.17 | Lock: control 3, A, B, length acknowledged, frame ends before all bytes: locked to that master. (SKR6.2 also locks after a 6 frame that is never acknowledged; SKR6.1 does not name 6 there. Not judged.) All bytes of a 3, 6, A, B frame passed: unlocked. Not by broadcasts. Lock address read: 4H low 8 bits, 5H high 4 bits, the rest undefined | lock | SKR6.1 2.4 (3), (4) p. 20; conditions table: SKR6.2 p. 557 | "For broadcast, locking or unlocking is not performed."; SKR6.2 table, 3H, 6H, AH, BH, Frame End: "Lock set" | verified |
| KR6.18 | A locked unit does not take broadcasts of other units | lock | SKR6.2 19.1.7 (4) p. 556 | "does not receive broadcasting communication" | verified |
| KR6.19 | Host side of the NEC part: buffer record = master address high 8, low 4 with control, length, data; return codes 0100/0110/0111 slave reception started/done/aborted, 1000/1010/1011 the same for broadcast, 0000/0010/0011 slave data transmission | outbox format | SKR6.1 tables 4-6 to 4-8 p. 50 to 52, RBF p. 57, 58 | "Meaning: Slave reception was terminated normally." | verified |
| KR6.20 | One mode 1 bit at 6.29 MHz is 39 us: 390 us a data field of 10 bits. The registered source's 410 us a byte at 6 MHz gives 39.1 us at 6.29 | bit time | SKR6.3 18.5 p. 720; SKR6.1 fig. 2-1 p. 12 | "Approx. 390 µs (mode 1, at 6.29 MHz)" (SKR6.3); "Approx. 410 × N µs" (SKR6.1) | verified (computed) |
| KR6.21 | The start bit is a long logic 0; a unit detects it about 160 us after its beginning | start bit | SKR6.1 2.3 (1) p. 12; the time: SKR6.3 18.3 p. 685 | "(approx. 160 us (mode 1, at 6.29 MHz) after output)" (SKR6.3) | verified |
| KR6.22 | A bit is a high preparation period, a low synchronization period, a data period (low = 0, high = 1); the last two are almost equal | bit shape | SKR6.1 2.5, fig. 2-4 p. 21 | "The synchronization and data periods are almost equal in duration." | verified |
| KR6.23 | In numbers: a 1 is low for about 20 us (measured 20, 21), a 0 for about 33 us (measured 33, 35), the preparation about 7 us; the whole bit measured 39 us | bit shape | SKR6.4 captures bit 1, bit 0, sync; SKR6.6 Waveform; SKR6.5 p. 3 | "ΔX = 21.00us", "ΔX = 35.00us", "ΔX = 39.00us"; "Prep 7uS Sync 20uS Data 13uS" | **unverified** (no primary source prints the split) |
| KR6.24 | Start bit low for 169 to 174 us, then high about 16 to 21 us to the first bit | start bit | SKR6.4 start and bit 0 captures (cursors) | "ΔX = -174.0us", "X1 = 169.0us"; "X1 = 190.0us" | **unverified** |
| KR6.25 | A unit that finds a period of the wrong length ends the communication and waits for a start bit | broken frames | SKR6.2 table 19-10 p. 586, Timing Error; also 19.1.8 p. 557 | "To start bit waiting status" | verified |
| KR6.26 | Limits per edge (18 to 22, 31 to 35, 30 to 36, 166 to 176, 17 to 21 us; 100 us between frames; 100 us to report) | TASK.md, judge | none: the judge's choice around KR6.23 and KR6.24. The +-1.5% of the period is KR6.4 | - | **unverified** |

## Round 2 order 9: `avsbus`

### Sources

| id | document | URL | sha256 (prefix) | fetched |
|---|---|---|---|---|
| SKR9.1 | PMBus Specification Part III - AVSBus, Revision 1.4.1, 18 April 2022, System Management Interface Forum | <https://pmbusprod.wpenginepowered.com/wp-content/uploads/2023/07/PMBus-Specification-Rev-1-4-1-Part-III-20220418.pdf> | `1d29f083fdea0949` | 2026-12-28 |
| SKR9.2 | Texas Instruments, TPS53676 data sheet, section 7.8.2.2 "Example AVSBus Frames" (`fetch/tps53676_avsbus_frames.html`) | <https://www.ti.com/document-viewer/TPS53676/datasheet/GUID-7FE73254-3630-4E37-9C32-7A70568A36FC> | `457c5ae884071350` | 2026-12-28 |

### Facts

Page numbers are those printed on the page. Quotes from tables give the entry with its label.

| id | fact | used at | source, section, page | quote | status |
|---|---|---|---|---|---|
| KR9.1 | Three wires. The controller drives AVS_Clock and AVS_CData, the target drives AVS_TData; one controller, one target | role, pins | SKR9.1, 5.1, p.12 | "AVS_TData is driven by an AVSBus Target and carries data to the controller" | verified |
| KR9.2 | A frame is 64 bits: a 32-bit controller sub-frame, then a 32-bit target sub-frame | framing | SKR9.1, 5.4, p.14 | "AVSBus frames are 64 bits long." | verified |
| KR9.3 | Fields go in the order drawn, most significant bit first | bit order | SKR9.1, 3.3, p.8 | "the most significant bit (MSB) is sent first" | verified |
| KR9.4 | The active clock's period tp is 20 ns to 10 us | rate | SKR9.1, 5.9.1, Table 3, p.18 | "tp Period for active clock 20 ns 10 µs" | verified |
| KR9.5 | Clock high for at least 40 % of tp | the controller's clock | SKR9.1, 5.9.1, Table 3, p.18 | "thigh Duration of the high-phase of clock 40 % tp" | verified |
| KR9.6 | Clock low for at least 30 % of tp | the controller's clock | SKR9.1, 5.9.1, Table 3, p.18 | "tlow Duration of the low-phase of clock 30 % tp" | verified |
| KR9.7 | The target changes AVS_TData 0 to 15 % of tp after a rising clock edge at its pins | test_avsbus_timing | SKR9.1, 5.9.1, Table 3, p.19 | "tlaunch-Target Time from rising edge of clock at the 0 15 % tp" | verified |
| KR9.8 | AVS_CData is steady for at least 10 % of tp before and after the falling edge at the target | the controller's data (skewed runs) | SKR9.1, 5.9.1, Table 3, p.19 | "thold-Target Time from capture clock edge in Target 10 % tp" | verified |
| KR9.9 | Data are launched on the rising edge and captured on the falling edge | sampling | SKR9.1, 6.1, 6.2, p.20 | "A receiver captures data on the falling edge of the clock." | verified |
| KR9.10 | A suspended clock is low, so its first edge is a rising one | pauses | SKR9.1, 5.8, p.16 | "A suspended or inactive clock will be held in a logic ‘0’ state" | verified |
| KR9.11 | AVS_CData is 1 whenever nothing is sent | idle | SKR9.1, 5.5, p.15 | "AVS_CData must be held high (Logic 1) if the AVSBus Controller is not sending" | verified |
| KR9.12 | AVS_TData is 1 whenever the target sends nothing, except to signal the controller | idle | SKR9.1, 5.2, p.13 | "the target must guarantee that AVS_TData is held at a logic value ‘1’" | verified |
| KR9.13 | 34 clocks with AVS_CData at 1 resynchronise the target: it then waits for a start code | resync | SKR9.1, 5.6, p.15 | "Receiving 34 clock pulses while AVS_CData is held high will cause a target to" | verified |
| KR9.14 | A zero resets the count of ones, and so does a controller sub-frame whose CRC is good | resync | SKR9.1, 5.6, p.15 | "it is imperative that the counter be reset at the successful completion of" | verified |
| KR9.15 | A bad CRC: acknowledge 10b, the command is ignored | test_avsbus_errors | SKR9.1, 6.9, p.23; 6.7, p.21 | "10b: Bad CRC." | verified |
| KR9.16 | Acknowledge codes in order of precedence: 10b bad CRC; 11b cannot be executed (selector, type, data, action); 01b valid but unavailable; 00b done | replies | SKR9.1, 6.7, p.21 | "No action is taken." | verified |
| KR9.17 | To get a frame started the target pulls AVS_TData low on an idle bus and holds it until the controller starts one | alert | SKR9.1, 5.5, p.15; 9, p.32 | "keep the signaling state until the controller initiates a frame" | verified |
| KR9.18 | The first controller sub-frame after an idle bus is met by a Status Response Frame: prefix 2 (11b, or 00b after an alert), 0b, status 5, ones 21, CRC 3 | replies | SKR9.1, 7.4, Figure 14, p.27-28 | "if the target signals an interrupt by lowering AVS_TData prior to the appearance of" | verified |
| KR9.19 | The first 0 on an idle bus begins a sub-frame; the start code is 01b | framing | SKR9.1, 5.5, p.15; Table 5, p.25 | "the first logic 0 encountered while the bus has been in idle condition marks" | verified |
| KR9.20 | Write frame: 01b, Cmd 2, CmdGroup 1, CmdDataType 4, Select 4, CmdData 16, CRC 3; reply: TargetAck 2, 0b, StatusResponse 5, ones 21, CRC 3 | framing | SKR9.1, 7.1, Figure 10, p.24 | "<Reserved_21> (Always all 1’s)" | verified |
| KR9.21 | Read frame: the same with Cmd 11b and 16 ones; reply: TargetAck 2, 0b, StatusResponse 5, CmdData 16, ones 5, CRC 3 | framing | SKR9.1, 7.2, Figure 11, p.25 | "<Reserved_5> (Always all 1’s)" | verified |
| KR9.22 | Reserved bits are sent as ones | framing | SKR9.1, Table 5, p.26 | "Reserved bits must be sent as all 1’s." | verified |
| KR9.23 | Cmd: 11b read, 10b reserved, 01b write and hold, 00b write and commit; CmdGroup 1 is manufacturer-specific | commands | SKR9.1, Table 5, p.25 | "00b: Write data and commit all pending writes." | verified |
| KR9.24 | CRC polynomial x^3 + x + 1 | CRC | SKR9.1, 6.9, p.22 | "CRC(x) = x^0 + x^1 + x^3" | verified |
| KR9.25 | The CRC covers the first 29 bits of a sub-frame, from a register of zero | CRC | SKR9.1, 6.9, p.22-23 | "CRC-3 polynomial on the first 29 bits in a sub-frame" | verified |
| KR9.26 | Worked write: 40001907h sets channel A to 800 mV; the reply is 04FFFFFFh (the page prints one FF too many), VDone 0 because of the new voltage | self-check; TASK.md | SKR9.2, 7.8.2.2 | "The AVS_MDATA frame 40 00 19 07h" | verified |
| KR9.27 | Worked read: 7107FFF9h reads a current; the reply is 141086F8h, status 10100b, data 4230 | self-check | SKR9.2, 7.8.2.2 | "The AVS_MDATA frame 71 07 FF F9h" | verified |
| KR9.28 | Data types: 0000b voltage, 0001b transition rate, 0010b current, 0011b temperature, 0100b voltage reset, 0101b power mode, 0110b to 1101b reserved, 1110b status, 1111b version | commands | SKR9.1, Table 5, p.26 | "0100b: Reset rail voltage to default value (write only)." | verified |
| KR9.29 | Select is the rail; 1111b addresses all rails | commands | SKR9.1, Table 5, p.26 | "The value 1111b is called a “Broadcast Frame”. It applies to all instances." | verified |
| KR9.30 | Status is the only broadcast read | commands | SKR9.1, 8.8, p.31 | "making it the only supported broadcast read." | verified |
| KR9.31 | Voltage: unsigned 16 bits, 1 mV | registers | SKR9.1, 8.1, p.28 | "unsigned integer field with 1 LSB = 1 mV." | verified |
| KR9.32 | Every voltage write is checked against a maximum and a minimum; one outside them may be refused as incorrect data (11b) | limits | SKR9.1, 6.10, p.23; 8.1, p.29 | "Target perform a range check for each voltage write." | verified |
| KR9.33 | Transition rate: 16 bits, rise then fall, 8 bits each, 1 mV/us | registers | SKR9.1, 8.2, p.29 | "composed of two fields: <RiseTransRate> and <FallTransRate>." | verified |
| KR9.34 | Voltage reset: a write with data 0 forces a predetermined voltage | registers | SKR9.1, 8.5, p.29 | "Since there is no associated data for this command, <CmdData> must be set to" | verified |
| KR9.35 | Status is 16 bits: VDone, OCW, UVW, OTW, OPW, 3 reserved, 8 manufacturer bits; a write clears the bits written as 1 | registers | SKR9.1, 8.8, p.30-31 | "type, all status bits written with a 1b are cleared." | verified |
| KR9.36 | VDone falls when a new voltage is committed | registers | SKR9.1, 8.8, p.30 | "again transition to 0b when a new target is committed." | verified |
| KR9.37 | Version reads 0001b, right-aligned in zeroes, with Select all ones | registers | SKR9.1, 8.9, p.31-32 | "<Select> must be set to all 1’s for this command." | verified |
| KR9.38 | A write while AVSBus has no control of the output is answered 01b; reads always work | acknowledge 01b | SKR9.1, 4.2, p.12 | "responding with the <TargetAck> for “Unavailable Resource”." | verified |
| KR9.39 | StatusResponse: VDone, StatusAlert, AVS_Control, two manufacturer bits; AVS_Control is 1 while AVSBus controls an output | replies | SKR9.1, 6.8, Figure 9, p.22 | "When AVSBus is not in control of any output, it returns 0b." | verified |
| KR9.40 | StatusAlert: at least one bit of the status is set, VDone apart | replies, alert | SKR9.1, 6.8, p.22 | "indicates that at least one of the status bits in Section 8.8 is" | verified |
| KR9.41 | Write and Hold is optional | left out | SKR9.1, 6.11.2, p.24 | "is not mandatory, unless clearly stated in this specification" | verified |
| KR9.42 | Voltage writes, status reads, StatusResponse and resynchronisation are required; rate, temperature, current are optional | role | SKR9.1, 4.1, p.12 | "A device must implement the Resynchonization mechanism described in Section 5.6." | verified |
| KR9.43 | Sub-frames may follow each other without a gap: then a start code goes with the acknowledge of the frame before | framing | SKR9.1, 7.3, p.26-27 | "the upcoming frame occurs exactly at the same time as <TargetAck>" | verified |
| KR9.44 | AVS_TData does not change between the 0b and the 1b of a start code | replies | SKR9.1, 5.5, p.15 | "state of AVS_TData does not change between the 0b and the 1b of the" | verified |
| KR9.45 | A target states its own shortest period | rate | SKR9.1, 5.9.1, p.19 | "Target devices must specify their minimum tp in the product literature." | verified |
| KR9.46 | A bus timeout is optional | left out | SKR9.1, 5.7, p.16 | "AVSBus does not require that targets implement bus timeout functions." | verified |
| KR9.47 | The target always drives AVS_TData; weak pull-ups are recommended | pins | SKR9.1, 5.9, p.16 | "and AVS_TData is always driven by the target" | verified |
| KR9.48 | The alert is optional for a target | role | SKR9.1, 9, p.32 | "Implementation of this mechanism is not mandatory" | verified |
| KR9.49 | The three reserved status bits read 000b | registers | SKR9.1, 8.8, p.31 | "Until defined this field should be returned as 000b." | verified |
| KR9.50 | The lines are plain logic at 0.9 to 3.63 V | levels | SKR9.1, 5.9.2, Table 4, p.19 | "AVS Controller bus voltage 0.9 3.63 V" | verified |

## Round 2 order 8: `iso7816_t1`

"Used at": T = TASK.md, J = the judge. Status `verified` = read in the file named, in this session.

### Sources

| Id | Document | URL | sha256 (first 16) | Fetched |
|---|---|---|---|---|
| SKR8.1 | ETSI TS 102 221 V15.0.0 (2018-07), UICC-Terminal interface; Physical and logical characteristics | https://www.etsi.org/deliver/etsi_ts/102200_102299/102221/15.00.00_60/ts_102221v150000p.pdf | bb69a3a259aae3f4 | 2026-12-28 (registered copy, hash checked) |
| SKR8.2 | ETSI TS 102 230-2 V15.0.0 (2023-04), UICC-Terminal interface; test specification, part 2: UICC features | https://www.etsi.org/deliver/etsi_ts/102200_102299/10223002/15.00.00_60/ts_10223002v150000p.pdf | 15e3c38b50a31d23 | 2026-12-28 |
| SKR8.3 | ETSI TS 102 230-1 V15.0.0 (2023-08), the same, part 1: terminal features | https://www.etsi.org/deliver/etsi_ts/102200_102299/10223001/15.00.00_60/ts_10223001v150000p.pdf | c9d0c605843cc8d4 | 2026-12-28 |
| SKR8.4 | USB-IF, Smart Card CCID specification, Rev 1.1 | https://www.usb.org/sites/default/files/DWG_Smart-Card_CCID_Rev110.pdf | bdea660bd0fa36c0 | 2026-12-28 |
| SKR8.5 | STMicroelectronics RM0091 Rev 10, STM32F0x1/F0x2/F0x8 reference manual (USART, Smartcard mode) | https://www.st.com/resource/en/reference_manual/rm0091-stm32f0x1stm32f0x2stm32f0x8-advanced-armbased-32bit-mcus-stmicroelectronics.pdf | 62e6ccbdcbc1be14 | 2026-12-28 |
| SKR8.6 | NXP AN10207 Rev 1.1, Smart Card reader application with TDA8029 | https://www.nxp.com/docs/en/application-note/AN10207.pdf | e2f68c48628c8f54 | 2026-12-28 |
| SKR8.7 | NXP TDA8029 data sheet, Low power single card reader | https://www.nxp.com/docs/en/data-sheet/TDA8029.pdf | 2e64d4d9a26f21f7 | 2026-12-28 |

ISO/IEC 7816-3 itself is sold, not free; it was not fetched. EMV Book 1 is behind a licence and was not fetched either.

### Facts

| Id | Fact | Used at | Source | Quote | Status |
|---|---|---|---|---|---|
| KR8.1 | A character is 10 bits: a start bit L, 8 data bits, an even parity bit | T, J decode | SKR8.1 7.2.1.0, p. 39 | "8 bits, which comprise the data byte;" "1 even parity checking bit" | verified |
| KR8.2 | Every edge of a character lies at (n ± 0.2) etu after the leading edge of its start bit | T, J timing | SKR8.1 7.2.1.0, p. 39 | "to the trailing edge of the nth bit is (n ± 0,2) etu" | verified |
| KR8.3 | Direct convention: least significant bit first, 1 = state H | T, J decode | SKR8.5 27.5.13, p. 733; SKR8.1 7.2.1.0, p. 39 | "LSB first, logical bit value of 1 corresponds to a H state" | verified |
| KR8.4 | The default transmission factors are 372 and 1: 1 etu = 372 CLK cycles | T, J | SKR8.1 6.3.2, p. 34; SKR8.6 9.2.8, p. 35 | "in addition to (372,1), the default values"; "an etu of 372 clock cycles" | verified |
| KR8.5 | Card and terminal also support 512/8 and 512/16: 64 and 32 CLK cycles | T, J | SKR8.1 6.3.2, p. 34; SKR8.6 table 11, p. 35 | "shall at least support (F,D) = (512,8) and (512,16)"; "0x94 64", "0x95* 32" | verified |
| KR8.6 | The terminal supplies CLK at 1 to 5 MHz; the card uses no clock of its own | T, J | SKR8.1 5.1.4, p. 28 | "shall support 1 MHz to 5 MHz"; "no "internal clock" shall be used in the UICC" | verified |
| KR8.7 | I/O is one line with a pull-up at the terminal; both sides leave it H when not sending a 0 | T, J | SKR8.1 5.3.4 note 1, p. 31; 7.2.1.0, p. 39 | "a pull-up resistor is used on the interface device"; "in reception mode (I/O line in state H)" | verified |
| KR8.8 | Characters 11 etu apart are allowed in a T=1 block (10 etu and a guard time of 1) | T, J timing | SKR8.3 7.3.1.4, p. 77; SKR8.7 table 64, p. 38 | "using CWT=11 etu"; "In protocol T = 1: TDA8029HL/C2 operates at 10.8 ETU" | verified as allowed; that 11 is also the least is `unverified` (ISO text) |
| KR8.9 | Character waiting time: at most (11 + 2^CWI) etu between leading edges in a block, and a card stays under it | T, J timing | SKR8.1 7.2.3.1.3, p. 42; SKR8.2 6.5.2.3.1.4, p. 76 | "maximum delay between the leading edges of two consecutive characters"; "characters shall be < CWT" | verified |
| KR8.10 | Block guard time 22 etu, between leading edges of characters in opposite directions | T, J timing | SKR8.1 7.2.3.1.5, p. 43 | "The value of BGT shall be 22 etu"; "BGT < delay < BWT" | verified |
| KR8.11 | BWT = 11 etu + 2^BWI x 960 x 372 / f, last character received to first character sent | T, J timing | SKR8.4 definitions, p. 7 | "BWT = 11 ETU + (2BWI * 960 * 372/Clock Frequency)" | verified |
| KR8.12 | A UICC with BWI = 0 and CWI = 0 is one of the source's examples (TB3 = '00') | T, J | SKR8.1 annex D example 3, p. 162 | "Block Waiting Integer=0", "Character Waiting Integer=0" | verified |
| KR8.13 | IFSC and IFSD are 32 by default; at most 254 bytes in INF; LEN 'FF' is RFU | T, J | SKR8.1 7.2.3.1.1, p. 42; 7.2.3.2.1.3, p. 45 | "default value of the IFSC is 32 bytes"; "the value 'FF' is RFU" | verified |
| KR8.14 | A block is NAD, PCB, LEN, INF (0 to 254 bytes), EDC (1 byte) | T, J | SKR8.1 table 7.3, p. 43 | "NAD PCB LEN INF EDC", "0 byte to 254 bytes" | verified |
| KR8.15 | NAD is 00 | T, J | SKR8.1 7.2.3.2.1.1, p. 44 | "Only the default value SAD = DAD = 0 shall be supported" | verified |
| KR8.16 | The EDC is an LRC: the exclusive-or of all bytes before it | T, J | SKR8.1 7.2.3.1.7, p. 43; checked on SKR8.4 9.5.1, p. 121 | "LRC shall be used (b1 = 0)"; "12 C1 01 FE 2C", "21 E1 01 FE 3F" | verified (the rule from the two printed blocks) |
| KR8.17 | PCB of an I-block: b8 = 0, b7 = N(S), b6 = M | T, J | SKR8.1 table 7.5, p. 44 | cells "Sequence", "number,", "N(S)" (b7); "Chaining,", "more-data", "bit, M" (b6) | verified |
| KR8.18 | PCB of an R-block: 100, b5 = N(R), then 0 error free, 1 EDC or parity error, 2 other errors | T, J | SKR8.1 tables 7.6 and 7.7, p. 44 | "'1' EDC and/or parity error", "'2' Other errors" | verified |
| KR8.19 | PCB of an S-block: 11, b6 = 1 for a response, 0 RESYNCH, 1 IFS, 2 ABORT, 3 WTX | T, J | SKR8.1 tables 7.8 and 7.9, p. 44, 45 | "'0' Resynchronization", "'3' Extension of BWT"; "a request (b6 = 0) or a response (b6 = 1)" | verified |
| KR8.20 | The terminal sends the first block; then the right to send alternates | T, J | SKR8.1 7.2.3.0, p. 42 | "starts with a block sent by the terminal to the UICC"; "keeps alternating" | verified |
| KR8.21 | I(N, 1) is acknowledged with R(N(R)), N(R) not N; I(N, 0) with an I-block | T, J | SKR8.1 7.2.3.3, p. 46 | "it should be acknowledged by the receiver R with R(Nr(R))" | verified |
| KR8.22 | R(N(R)) with N(R) = N(S) of the card's last I-block: the card sends that block again, each time | T, J | SKR8.2 6.5.2.3.4.2.1, p. 81 | "N(R) = N(S) of the last I-block sent by the UICC" | verified |
| KR8.23 | Asked for an I-block it has not sent, the card sends its last R-block again | T, J | follows from SKR8.1 7.2.3.4.2, p. 47 (the terminal's R-block names the I-block it expects) and KR8.21 | "requests with its N(R) for the expected I-block" | `unverified` as a rule (it is a scenario of ISO/IEC 7816-3) |
| KR8.24 | An invalid block is answered with R(N(R)), N(R) = the next expected N(S); code 1 for a wrong EDC or parity | T, J errors | SKR8.2 6.5.2.3.2.5, p. 79 | "R(N), where N is the sequence number of the next expected I-block" | verified |
| KR8.25 | A chaining terminal fills every I-block to IFSC but the last; the card's pieces are at most IFSD | J | SKR8.1 7.2.3.5.1, p. 48 | "shall have LEN = IFSC bytes except for the last" | verified |
| KR8.26 | LEN above IFSC: R-block with code 2 | T, J errors | SKR8.1 7.2.3.5.1, p. 48 | "bits b1 to b4 in the PCB having a value of 2" | verified |
| KR8.27 | What an invalid block is: parity, EDC, PCB, LEN, lost synchronisation; the test specification adds NAD and a wrong sequence number | T, J errors | SKR8.1 7.2.3.4.0, p. 46; SKR8.2 6.5.2.3.2.1, p. 77; SKR8.3 7.3.7.4.2 | "parity errors, EDC error, invalid PCB, invalid length"; "PCB with wrong sequence number" | verified (the last is printed for the terminal as receiver) |
| KR8.28 | S(IFS request) is answered with S(IFS response) and the same INF, also when it comes twice | T, J | SKR8.1 7.2.3.3, p. 46; SKR8.2 p. 81 step 10 | "with an S(IFS response) with the same INF" | verified |
| KR8.29 | S(ABORT) and S(RESYNCH) requests are answered with responses without INF | T, J | SKR8.2 6.5.2.3.2.4, p. 78 | "a RESYNCH response S-block, which shall not contain an INF field" | verified |
| KR8.30 | A card that needs more time sends S(WTX request); anything but the S(WTX response) makes it send the request again | T, J | SKR8.1 7.2.3.3, p. 46; 7.2.3.4.2, p. 47 | "is not an S(… response), the S(… request) shall be resent" | verified |
| KR8.31 | After S(RESYNCH) both sides start again with N(S) = 0 | T, J | SKR8.1 7.2.3.3, p. 46 gives the start value only | "either an I-block with N(S) = 0 or an S-block" | `unverified` for RESYNCH (ISO text) |
| KR8.32 | T=1 starts after the answer to reset or a PPS exchange | T | SKR8.1 7, p. 37 | "starts after either the answer to reset or a successful PPS exchange" | verified |
| KR8.33 | A block's chain on the wire: PCB 20, then R 90, then 40 | J self-check | SKR8.6 9.2.4, p. 33 | "NAD 20 LEN A1 A2", "NAD 90 00 EDC", "NAD 40 LEN" | verified |
| KR8.34 | TS '3B' in direct convention is the line pattern LHHLHHHLLH | J self-check | SKR8.5 27.5.13, p. 733 | "(H) LHHL HHH LLH sets up the direct convention" | verified |

## Round 2 order 10: `iso7816_t0`

ISO/IEC 7816-3 itself is sold, not published. The registered primary source
(SKR10.1) restates the parts used here for the UICC, and four more free
ETSI and USB-IF documents fill in what it leaves to ISO. SKR10.7 is an
unofficial transcription of the 1989 edition on a third party's site: it is
used only as a second witness, never as the only source of something the judge
checks. All files were fetched on 2026-12-28.

### Sources

| id | document | URL | sha256 prefix | fetched |
|---|---|---|---|---|
| SKR10.1 | ETSI TS 102 221 V15.0.0 (2018-07), UICC-Terminal interface; Physical and logical characteristics | https://www.etsi.org/deliver/etsi_ts/102200_102299/102221/15.00.00_60/ts_102221v150000p.pdf | bb69a3a259aae3f4 | 2026-12-28 (given) |
| SKR10.2 | ETSI TS 102 230-1 V15.0.0 (2023-08), UICC-Terminal interface; Test specification; Part 1: Terminal features | https://www.etsi.org/deliver/etsi_ts/102200_102299/10223001/15.00.00_60/ts_10223001v150000p.pdf | c9d0c605843cc8d4 | 2026-12-28 |
| SKR10.3 | ETSI TS 102 230-2 V15.0.0 (2023-04), the same, Part 2: UICC features | https://www.etsi.org/deliver/etsi_ts/102200_102299/10223002/15.00.00_60/ts_10223002v150000p.pdf | 15e3c38b50a31d23 | 2026-12-28 |
| SKR10.4 | ETSI TS 100 977 V8.14.0 (2007-06), 3GPP TS 11.11, SIM-ME interface | https://www.etsi.org/deliver/etsi_ts/100900_100999/100977/08.14.00_60/ts_100977v081400p.pdf | 90fd52f8390eeb3d | 2026-12-28 |
| SKR10.5 | ETSI TS 151 011 V4.15.0, 3GPP TS 51.011, SIM-ME interface | https://www.etsi.org/deliver/etsi_ts/151000_151099/151011/04.15.00_60/ts_151011v041500p.pdf | 41d0d9d6213b539b | 2026-12-28 |
| SKR10.6 | USB-IF, Device Class: Smart Card CCID, Revision 1.1 | https://www.usb.org/sites/default/files/DWG_Smart-Card_CCID_Rev110.pdf | bdea660bd0fa36c0 | 2026-12-28 |
| SKR10.7 | Transcription of ISO 7816-3 (1989 text), cardwerk.com, Internet Archive's unmodified copy of 2016-12-06; secondary | https://web.archive.org/web/20161206191940id_/http://www.cardwerk.com/smartcards/smartcard_standard_ISO7816-3.aspx | 90f7a867e7c96ddc | 2026-12-28 |

### Facts

| id | fact | used at | source, place | quote | status |
|---|---|---|---|---|---|
| KR10.1 | The terminal supplies CLK, 1 to 5 MHz, high 40 to 60 % of the period | TASK rate; Terminal | SKR10.1 5.1.4 | "The terminal shall support 1 MHz to 5 MHz. The terminal shall supply the clock." | sourced |
| KR10.2 | Without other parameters F = 372 and D = 1: an etu is 372 CLK cycles | TASK rate; F | SKR10.1 7.2.2.1 | "the default values 372 and 1 respectively are used" | sourced |
| KR10.3 | The ATR runs at CLK / 372, and so does what follows at the default F and D | TASK rate; F | SKR10.4 5.7 | "The initial baudrate (during ATR) shall be: (clock frequency)/372" | sourced |
| KR10.4 | A character is a low start bit, 8 data bits, an even parity bit; the line is high before it | encode, decode_char | SKR10.1 7.2.1.0 | "A character consists of 10 consecutive bits" | sourced |
| KR10.5 | Direct convention: least significant bit first, high is 1. Inverse: most significant first, low is 1 | encode, decode_char | SKR10.6 definitions, Convention; levels also SKR10.1 7.2.1.0 | "In inverse convention, characters are sent most significant bit first" | sourced |
| KR10.5a | The parity bit makes the number of ones even, counted in the convention's logic | encode | SKR10.1 7.2.1.0 | "even number of bits set to '1' including the parity bit" | sourced |
| KR10.6 | Each bit ends n +- 0.2 etu after the start edge | EDGE; Terminal's jitter | SKR10.1 7.2.1.0 | "to the trailing edge of the nth bit is (n ± 0,2) etu" | sourced |
| KR10.6a | The receiver samples bit n at n + 0.5 +- 0.2 etu | TASK receive | SKR10.1 7.2.1.0 | "received at intervals of (n + 0,5 ± 0,2) etu" | sourced |
| KR10.7 | Start edges are at least 12 etu apart | GAP_MIN; Terminal | SKR10.1 7.2.2.1 | "two consecutive characters shall be at least 12 etu" | sourced |
| KR10.7a | Both sides are ready to receive, and may send, 12 etu after the last start edge | TASK turn-round; Terminal's gap | SKR10.5 5.3 | "ready to receive data no more than 12 etus after the leading edge" | sourced |
| KR10.8 | Work waiting time: at most 960 x WI x Fi / f between characters, WI 10 by default (9600 etu) | TASK, why shorter limits are the judge's own | SKR10.1 7.2.2.1 | "If no TC2 is available, default value of WI is 10." | sourced |
| KR10.9 | A receiver that finds wrong parity pulls I/O low at 10.5 +- 0.2 etu for 1 to 2 etu | ERR_LO, ERR_HI, ERR_LEN | SKR10.1 7.2.2.4 | "state L for a maximum of 2 etu and a minimum of 1 etu" | sourced |
| KR10.10 | The sender looks at 11 +- 0.2 etu and, if low, sends the character again at least 2 etu later | REP_MIN | SKR10.1 7.2.2.4 | "the character shall be sent again after a minimum delay of 2 etu" | sourced |
| KR10.11 | TS is '3B' (direct) or '3F' (inverse); on the wire LHHLHHHLLH or LHHLLLLLLH | convention | SKR10.1 annex D; levels follow from KR10.4, KR10.5 and agree with SKR10.7 "Structure of TS" | "'3B' or '3F' Indicates direct or inverse convention" | sourced (levels computed) |
| KR10.12 | RST is low for at least 400 CLK cycles after CLK starts, also in a warm reset | Terminal | SKR10.2 5.1.2.1.2 and 5.1.4.2 | "RST at state L for at least 400 clock cycles" | sourced |
| KR10.12a | The card's ATR starts 400 to 40 000 CLK cycles after RST rises | ATR_CLK lower limit | SKR10.2 5.1.4.4.2 b-1 (and b-2: 39 990) | "400 clock cycles after RST is set to state H" | sourced |
| KR10.13 | An ATR is at most 33 characters: TS, T0, interface bytes, historical bytes, TCK | AtrReader; random_atr | SKR10.4 5.8.1 | "The answer to reset consists of at most 33 characters." | sourced |
| KR10.13a | TCK is absent if only T = 0 is indicated and present in all other cases, T = 15 included | AtrReader; random_atr | SKR10.4 table 5, row 13 | "not sent if only T=0 is indicated in the ATR" | sourced |
| KR10.13b | TCK is the exclusive or: T0 to TCK give 0 | xor; AtrReader | SKR10.4 table 5, row 13; range by the values of KR10.22 and KR10.23 | "check byte (exclusive -ORing)" | sourced (range computed) |
| KR10.13c | T0 and TDi: bits 8 to 5 announce TD, TC, TB, TA; T0's low four bits count the historical bytes, TDi's name the protocol | AtrReader | SKR10.1 annex D examples 1 and 2 ('97', '80', 'B1', '1F'); TC's bit is the one left | "TA3, TB3 and TD3 are present Protocol T = 1 supported by UICC" | sourced (table read from examples) |
| KR10.14 | The terminal starts every command with CLA INS P1 P2 P3 and waits | transport | SKR10.1 7.2.2.2 | "The command header comprises five consecutive bytes, CLA, INS, P1, P2, and P3." | sourced |
| KR10.15 | Procedure byte INS: all remaining data; INS complemented: the next data byte; '60': nothing, wait on | transport; card_core | SKR10.1 table 7.1 | "Equal to INS byte All remaining data bytes shall be transferred" | sourced |
| KR10.15a | '6X' or '9X' except '60', '61', '6C' is SW1; SW2 follows; '9000' is normal | transport | SKR10.1 tables 7.1, 7.2 | "The terminal shall wait for a further status word (SW2)." | sourced |
| KR10.16 | '61 XX': the terminal sends GET RESPONSE ('C0') for XX bytes | transport | SKR10.1 table 7.1 | "wait for a second procedure byte then send a GET RESPONSE command header" | sourced |
| KR10.16a | '6C XX': the terminal repeats the header with P3 = XX | transport | SKR10.1 table 7.1 | "repeat the previous command header to the UICC using a length of 'XX'" | sourced |
| KR10.17 | P3 is 00 for a command without data | transport | SKR10.1 7.3.1.1.1 | "assigning the value '00' to the body part (P3 = '00')" | sourced |
| KR10.17a | P3 = 00 for data out means 256 bytes; Lc is 1 to 255 | card_core; decode_wire | SKR10.1 10.1.6; 7.3.1.1.3 | "at most the maximum number of bytes, i.e. 256" | sourced |
| KR10.17b | Case 4 with a warning ('62', '63', '9X' not '9000'): GET RESPONSE with P3 = 00 | transport | SKR10.1 7.3.1.1.4, 4 b | "shall send a GET RESPONSE command with Le = '00'" | sourced |
| KR10.18 | CLA and INS values of the UICC's commands | INS_IN, INS_OUT, CLA8 | SKR10.1 table 10.5 | "GET RESPONSE '0X' or '4X' or '6X' 'C0'" | sourced |
| KR10.19 | A card must do error detection and repetition always, the ATR included | TASK errors; test_errors | SKR10.1 6.8 | "procedure is mandatory for all communications using T = 0" | sourced |
| KR10.20 | I/O idles high through a pull-up at the terminal; nobody drives it when idle | TASK pins; Terminal.high | SKR10.1 table 5.4 note 1 | "a pull-up resistor is used in the interface device" | sourced |
| KR10.21 | After a warm reset the card sends the same ATR again | warm | SKR10.1 6.5.2 | "respond with an identical ATR after every warm reset" | sourced |
| KR10.22 | Worked ATR 3B 97 11 80 1F 46 80 31 A0 73 BE 21 00, TCK A2 (and the same with TS 3F) | ATR_A2; vectors | SKR10.2 6.1.1.4.2 b, e | "TCK 'A2' Check byte" | sourced |
| KR10.23 | Worked ATR 3F 97 11 80 B1 FE 00 1F 46 80 31 A0 73 BE 21 00, TCK ED | ATR_ED; vectors | SKR10.2 6.1.1.4.2 h | "TCK 'ED' Check byte" | sourced |
| KR10.24 | Seven worked exchanges, commands of case 1 to 4 with '61', '6C' and a warning | vectors | SKR10.1 annex C.1.1 to C.1.7 | "61 Luicc GET RESPONSE [0X C0 00 00 Luicc]" | sourced |
| KR10.25 | Test data 55 AA 0F 00 F0 FF 00 F0 FF 00 F0 FF | vectors | SKR10.3 6.5.2.2.2 | "'55 AA 0F 00 F0 FF 00 F0 FF 00 F0 FF'" | sourced |
| KR10.26 | PPS is for parameters other than the defaults; without it the protocol starts after the ATR | TASK left out | SKR10.1 6.4; 7.0 | "in order to use transmission parameters other than the default values" | sourced |
| KR10.27 | TC1 = 0 or 255 asks for no more than 12 etu in T = 0 | random_atr | SKR10.4 table 5 row 5 and its note | "N=255 indicates that the minimum delay is 12 etu" | sourced |
| KR10.28 | INS is never '6X' or '9X' | TASK header; INS_IN, INS_OUT (all from KR10.18) | SKR10.7 command header | "the most significant half byte is neither 6 nor 9" | unverified (secondary source) |

SKR10.2 has a slip: its ATRs k and n print TD3 = '0F' with TCK = '7D', but
those bytes give '6D'; '7D' belongs to TD3 = '1F', which the TA4 after it also
needs. The judge does not use them.

## Round 2 order 11: `tmc_uart`

### Sources

| Id | Document | URL | sha256 | Fetched |
|---|---|---|---|---|
| SKR11.1 | TMC2209 Datasheet Rev. 1.03, 2019-JUN-26, Trinamic (the registered source; `keyer-round2-work/sources/A/tmc_uart.pdf`) | https://web.archive.org/web/2021id_/https://www.trinamic.com/fileadmin/assets/Products/ICs_Documents/TMC2209_Datasheet_V103.pdf | `db470428897cee14` | 2026-12-28 |
| SKR11.2 | TMC2209 Datasheet Rev. 1.09, 2023-FEB-16, Trinamic / Analog Devices (`fetch/tmc2209_ds_rev109.pdf`, unpacked from the gzip the Archive serves) | https://web.archive.org/web/20240120064856id_/https://www.analog.com/media/en/technical-documentation/data-sheets/TMC2209_datasheet_rev1.09.pdf | `1d9e8eed9ad2edc1` | 2026-12-28 |
| SKR11.3 | TMC-API, `tmc/ic/TMC2209/TMC2209.c`, branch master, Trinamic / Analog Devices (`fetch/tmcapi_tmc2209.c`) | https://raw.githubusercontent.com/analogdevicesinc/TMC-API/master/tmc/ic/TMC2209/TMC2209.c | `e1bc543929225b10` | 2026-12-28 |

### Facts

Pages are the PDF's, which are the printed ones. "Task" is TASK.md, "judge" the test file.

| Id | Fact | Used at | Source, place | Quote | Status |
|---|---|---|---|---|---|
| KR11.1 | Bytes go least significant bit first; a word's highest byte goes first | Task, judge `_chars`, `listen` | SKR11.1 p. 15, 4.1.1 table head | "each byte is LSB…MSB, highest byte transmitted first" | sourced |
| KR11.2 | 8 data bits, no parity; start bit low, one stop bit high; ten bit times a byte | Task, judge | SKR11.1 p. 18, 4.4 and p. 15 | "Set the UART to 8 bits, no parity." | sourced |
| KR11.3 | Byte 0: bits 0 to 3 are 1 0 1 0 on the wire (low nibble 0x5), bits 4 to 7 reserved, any value, in the CRC | Task, judge `_nib` | SKR11.1 p. 15, table | "Reserved (don't cares but included in CRC)" | sourced |
| KR11.4 | Write: sync, slave address, 1 + 7-bit register (bit 23 = 1), 32 bit data, CRC: 64 bits | Task, judge `write` | SKR11.1 p. 15 table; p. 19 | "Add 0x80 to the address Addr for write accesses!" | sourced |
| KR11.5 | The slave measures the bit time from the start bit's fall to the fall from bit 2 to bit 3: 4 bit times | Task, judge `listen` | SKR11.1 p. 15 | "end of the sync frame (1 to 0 transition from bit 2 to bit 3)" | sourced |
| KR11.6 | 9000 baud lowest; 9600 to 500k the stated range; fCLK/16 highest; no abrupt fall to less than 15 % | Task, judge `rate`, `RATES` | SKR11.1 p. 15; p. 6 | "Baud rates from 9600 Baud to 500k Baud or even higher" | sourced |
| KR11.7 | A pause of more than 63 bit times between the start bits of two successive bytes resets; timed by the last correct datagram | Task, judge `listen`, `cut`, `split` | SKR11.1 p. 15 | "This timing is based on the last correctly received datagram." | sourced |
| KR11.8 | A pulse below 16 clock cycles on the idle line is a glitch and starts the 12-bit timeout | Task, judge `listen`, `glitch` | SKR11.1 p. 15 | "Any pulse on an idle data line below 16 clock cycles" | sourced |
| KR11.9 | After an error (pause, glitch, wrong CRC) the line must be idle for 12 bit times before a new datagram | Task, judge `listen`, `RECOVER` | SKR11.1 p. 15 | "Other errors like wrong CRC are also treated the same way." | sourced |
| KR11.10 | The IC's own clock is 12 MHz, so 16 cycles are 1.33 us | Task, judge `F_IC` | SKR11.1 p. 71 | "internal clock frequency is factory-trimmed to 12MHz by OTP programming" | sourced |
| KR11.11 | SENDDELAY, SLAVECONF (0x03) bits 11..8: 0,1: 8 bit times; 2,3: 3*8; ... 14,15: 15*8. Reset 0 | Task, judge `delay_bits` | SKR11.1 p. 21; p. 16; p. 19 | "SENDDELAY for read access (time until reply is sent)" | sourced |
| KR11.12 | CRC x^8+x^2+x+1, start 0, bytes LSB first, over sync and address too; C routine printed | Task, judge `crc8` | SKR11.1 p. 17, 4.2 | "CRC8-ATM polynomial with an initial value of zero is applied LSB to MSB" | sourced |
| KR11.13 | On a wire with several nodes SENDDELAY is at least 2 (3*8 bit times), or a node not addressed may see an error | judge `other_read`; Task | SKR11.2 p. 19 | "In a multi-node system, set SENDDELAY to min. 2 for all nodes." | sourced |
| KR11.14 | A write at 250 kBaud takes 320 us | judge `selfcheck_vectors` | SKR11.1 p. 18 | "320µs (=8 Bytes * (8+2) bits * 4µs)" | sourced |
| KR11.15 | One pin, input and output, not inverted; idle high; the slave's output drivers go on for the reply and off 4 bit times after the last stop bit; the master's TXD reaches the wire through 1k | Task, judge `check_driver`, `model` | SKR11.1 p. 17, 4.3 and figure 4.1; p. 16 | "switched off four bit times after transfer of the last stop bit" | sourced |
| KR11.16 | Trinamic's published driver uses a reflected table for the same CRC, then reverses the bits | Task, judge `TABLE16` | SKR11.3, `tmcCRCTable_Poly7Reflected` | "0x00, 0x91, 0xE3, 0x72, 0x07, 0x96, 0xE4, 0x75" | sourced |
| KR11.17 | IFCNT (0x02), 8 bits: plus one for each correct write, not for reads, wraps from 255 to 0 | Task, judge `write` | SKR11.1 p. 21; p. 15 | "The counter wraps around from 255 to 0." | sourced |
| KR11.18 | Reply: sync with reserved bits 0, address 0xFF, 0 + register, 32 bit data, CRC | Task, judge `read` | SKR11.1 p. 16 | "The read response is sent to the master using address code %11111111." | sourced |
| KR11.19 | The slave answers only correct datagrams with its own address | Task, judge | SKR11.1 p. 17 | "responds only to correctly transmitted datagrams containing its own slave address" | sourced |
| KR11.20 | Read request: 32 bits, sync, address, 0 + register, CRC; the reply has the request's baud rate | Task, judge `read` | SKR11.1 p. 16 | "responds with the same baud rate as the master uses for the read request" | sourced |
| KR11.21 | Registers with write access 00 01 03 04 07 10 11 13 14 22 40 42 6C 70, with read access 00 01 02 05 06 07 12 41 6A 6B 6C 6F 70 71 72 | judge `W_REGS`, `R_REGS`; Task | SKR11.1 p. 20 to 29, column R/W | "R 0x02 8 IFCNT" | sourced |
| KR11.22 | MS1 is address bit 0, MS2 bit 1; addresses 0 to 3 | Task, judge `MS1`, `MS2` | SKR11.1 p. 15 | "selected by MS1 (bit 0) and MS2 (bit 1)" | sourced |

### Not in any source fetched

| Id | Point | What TASK.md does | Status |
|---|---|---|---|
| KR11.30 | From where the reply delay counts, and how exact it is | from the end of the request's last stop bit, +- (1 + 3 % of D) bit times; "sheet's own" | unverified |
| KR11.31 | The unused upper 24 bits in an IFCNT reply | 0; "sheet's own" | unverified |
| KR11.32 | The shortest pause after a correct datagram | the judge's master leaves 4 bit times or more; "sheet's own" | unverified |
| KR11.33 | Tolerance of the reply's bit times, spacing and of the driver's switch-off | "sheet's own" numbers | unverified |

The one-line "serial calculation" on p. 17, `CRC = (CRC << 1) OR (CRC.7 XOR CRC.1 XOR CRC.0 XOR [new incoming bit])`,
gives other values than the C routine on the same page (05 00 00: 0x26 against 0x48). SKR11.3's table agrees with the
C routine on 1000 random messages, so the C routine is used.

## Round 2 order 12: `sitor_b`

### Sources

| Id | Document | URL | sha256 | Fetched |
|---|---|---|---|---|
| SKR12.1 | Recommendation ITU-R M.625-4, March 2012, "Direct-printing telegraph equipment employing automatic identification in the maritime mobile service" | https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-M.625-4-201203-I!!PDF-E.pdf | `d63e6c1c47034387` | 2026-12-28 (the round's copy) |
| SKR12.2 | Recommendation 540-2 (CCIR, now ITU-R M.540-2), 1990, NAVTEX | https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-M.540-2-199006-I!!PDF-E.pdf | `28e7982d51d062b1` | 2026-12-28 (`fetch/m540.pdf`) |

### Facts

| Id | Fact | Used at | Source, place | Quote | Status |
|---|---|---|---|---|---|
| KR12.1 | 100 Bd, FSK; 10 ms a bit, 70 ms a signal | grid, all timing | SKR12.1 Annex 1, 1.2 and 4.2 | "FSK modulation is used on the radio link at 100 Bd" | verified |
| KR12.2 | the clock is within 30 ppm | TX grid; ui3 is played up to 60 ppm off (30 for each end) | SKR12.1, 1.2 | "should have an accuracy of 30 parts in 10^6 or better" | verified |
| KR12.3 | 7-unit constant ratio code, 4 B and 3 Y; other ratios are mutilated | code check | SKR12.1, 1.1; Table 1 (every entry has three Y); 4.5.2 names the inverse "3B/4Y" | "7-unit constant ratio error-detecting code" | verified |
| KR12.4 | bit 1 first; B = 0, Y = 1 | bit order, polarity of uo5 and ui3 | SKR12.1, Table 1 note 3 | "The bit in bit position 1 is transmitted first; B = 0, Y = 1" | verified |
| KR12.5 | B is the higher emitted frequency, Y the lower | the sheet's note on the modulator | SKR12.1, Table 1 note 2 | "B represents the higher emitted frequency and Y the lower" | verified |
| KR12.6 | Table 1: 32 combinations, ITA2 code and 7-unit signal | tables | SKR12.1, Table 1 (text layer and page image read) | "1 A ZZAAA BBBYYYB"; "27 (Carriage return) AAAZA YYYBBBB"; "28 (Line feed) AZAAA YYBBYBB" | verified |
| KR12.7 | A is start polarity, Z stop polarity | host byte (Z = 1) | SKR12.1, Table 1 note 1 | "A represents start polarity, Z represents stop polarity" | verified; Z = 1 in the host's byte is the sheet's choice |
| KR12.8 | idle beta BBYYBBY; phasing signal 1 = idle alpha BBBBYYY; phasing signal 2 YBBYYBB | service signals | SKR12.1, Table 2 | "BBBBYYY Phasing signal 1, Idle signal α"; "YBBYYBB Phasing signal 2" | verified |
| KR12.9 | each signal is sent twice; the second copy follows after four others | DX/RX order | SKR12.1, 4.2 and Figure 2 | "followed by the transmission of four other signals" | verified |
| KR12.10 | phasing: signal 2 in DX, signal 1 in RX, at least 16 pairs | start of a transmission | SKR12.1, 4.4.2 | "At least sixteen of these signal pairs should be transmitted" | verified |
| KR12.11 | the receiver phases on 1-2 or 2-1 and at least two further phasing signals in place | phasing, uo6 | SKR12.1, 4.4.3 | "and at least two further phasing signals in the appropriate position" | verified |
| KR12.12 | CR, LF go before the first traffic | start of traffic | SKR12.1, 4.6.1 | "Immediately prior to the transmission of the first traffic signals" | verified |
| KR12.13 | in a break, phasing signals 1 in RX and 2 in DX | breaks | SKR12.1, 4.6.2 | "sends, during breaks in the information flow, “phasing signals 1” and “phasing signals 2”" | verified |
| KR12.14 | four pairs for every 100 DX signals of traffic | forced breaks | SKR12.1, 4.6.2 | "four consecutive phasing signal pairs should occur for every 100 signals" | verified |
| KR12.15 | the receiver prints from the first CR or LF | print gate | SKR12.1, 4.6.4 | "the receiving station starts printing the received traffic information signals" | verified |
| KR12.16 | both copies are checked, the unmutilated one is used; different valid copies count as mutilated | combining | SKR12.1, 4.3 | "When both signals appear as unmutilated but different" | verified |
| KR12.17 | both copies bad or different: print a space or a user-defined error character | 0x80 | SKR12.1, 4.6.5 | "or alternatively an “error character” (to be user-defined)" | verified; the value 0x80 is the sheet's |
| KR12.18 | stand-by when the share of mutilated signals in a set time reaches a set value | loss of the signal | SKR12.1, 4.6.6 | "the percentage of mutilated signals received has reached a predetermined value" | verified; 16 signals and 50 % are the sheet's |
| KR12.19 | the end: at least 2 s of alpha right after the last traffic signal, then stand-by | end of a transmission | SKR12.1, 4.6.7.1; Figure 10 counts from the first DX alpha | "at least 2 s of consecutive “idle signals α”" | verified |
| KR12.20 | the receiver goes to stand-by not less than 210 ms after two consecutive DX alphas | uo6 | SKR12.1, 4.6.7.2 | "at least two consecutive “idle signals α” in the DX position" | verified |
| KR12.21 | a selective call is sent inverted, 3B/4Y; stations not called go to stand-by | loss test with a selective call | SKR12.1, 4.5.2 and 4.5.5 | "in a 3B/4Y ratio, i.e. inverted with respect to the information signals" | verified |
| KR12.22 | Figure 10: MESSAGE, break, MESSAGE with four DX and three RX signals lost prints one error symbol | worked example | SKR12.1, Figure 10 (page 26, image read) | "Collective B-mode operation" | verified |
| KR12.23 | NAVTEX is the collective B-mode | choice of the mode | SKR12.2, Annex II, 2 | "should be in conformity with the collective B-mode" | verified |

## Round 2 order 13: `gpib`

IEEE 488.1 itself is a paid standard and was not fetched. Its state diagrams,
command codes and time values are taken from the makers' manuals below, which
restate them. Page numbers are the PDF's, then the printed ones.

### Sources

| Id | Document | URL | sha256 | Fetched |
|---|---|---|---|---|
| SKR13.1 | TMS9914A General Purpose Interface Bus (GPIB) Controller Data Manual, December 1982 (scan), Texas Instruments: the source registered for this protocol | <https://ftp.mirrorservice.org/sites/www.bitsavers.org/components/ti/TMS9900/TMS9914A_General_Purpose_Interface_Bus_Controller_Data_Manual_Dec82.pdf> | `e920bcf213cbac60` | 2026-12-28 |
| SKR13.2 | MC68488 General Purpose Interface Adapter, 1981 Motorola data book pages (scan) | <https://w140.com/tekwiki/images/0/09/MC68488_in_1981_Motorola_data_book.pdf> | `2837caec8d35f835` | 2026-12-28 |
| SKR13.3 | Tutorial Description of the Hewlett-Packard Interface Bus (scan; the text cites documents of 1982), Hewlett-Packard | <https://www.hpmemoryproject.org/an/pdf/hp-ib_tutorial_1980.pdf> | `61e0f744e5c0beda` | 2026-12-28 |
| SKR13.4 | 8291A GPIB Talker/Listener data sheet (scan), Intel | <https://cdn.hackaday.io/files/1949378340184608/Intel_P8291A_datasheet.pdf> | `a8c714616a0dc791` | 2026-12-28 |

Copies of SKR13.2 to SKR13.4: `fetch/`. Two more files there were fetched and
not used: `iec60488_sample.pdf` (the standard's free preview, no protocol
clause in it) and `nttss00057.pdf`.

### Facts

| Id | Fact | Used at | Source | Quote | Status |
|---|---|---|---|---|---|
| KR13.1 | Eight data lines DIO1..8 and eight others: DAV, NRFD, NDAC; ATN, IFC, SRQ, REN, EOI | role, pins | SKR13.3 PDF p.11 (7) | "Sixteen active total; 8 data lines and 8 lines for interface" | read |
| KR13.2 | A line is true when low, false when high (released) | polarity | SKR13.1 PDF p.18 (2-11) | "The FALSE state (0) is represented by a high voltage" | read |
| KR13.3 | DIO8 is the most significant bit, DIO1 the least; the byte 0110 1001 stands on DIO8..DIO1 as high low low high low high high low | bit order, vector | SKR13.1 PDF p.19 (2-12), the drawing | "DIO8(MSB) ... DIO1(LSB)" | read |
| KR13.4 | Interface chips reach the bus through transceivers whose direction an output of the chip sets | TE pin | SKR13.1 PDF p.6 (1-2) | "The direction of data flow is controlled by the TE" | read |
| KR13.5 | With TE high: DIO, DAV (and EOI while ATN is false) go out and NRFD, NDAC come in; with TE low the reverse | TE pin, bus model | SKR13.4 PDF p.4 (3-4), pin T/R1; EOI: SKR13.1 PDF p.21 (2-14) | "output data/signals on the DIO1-DIO8 and DAV lines" | read |
| KR13.6 | TE is true when the device is an active talker or answers a serial poll, and not otherwise (no controller, no parallel poll here) | TE rule | SKR13.1 PDF p.21 (2-14) | "when the device is in TACS, CACS, SPAS, or PPAS" | read |
| KR13.7 | NRFD, NDAC and SRQ are open collector; DAV, EOI and DIO may be | T1, wired-AND bus | SKR13.3 PDF p.31 (27) | "Open Collector Only ... SRQ, NRFD, NDAC" | read |
| KR13.8 | Acceptor: idle releases NRFD and NDAC; not ready holds both; ready releases NRFD only; accepting holds both; accepted releases NDAC only, until DAV goes false; then not ready again. Commands are accepted while ATN is true, data while it is false and the device listens | acceptor order | SKR13.1 PDF p.25-26, fig 3-2, table 3-3 | "AIDS (T) (T); ANRS F F; ACRS (T) F; ACDS1 F F; AWNS F (T)" | read |
| KR13.9 | Source: DAV goes true after the settling time with NRFD false and NDAC true; with both false there is no acceptor and DAV stays false; DAV goes false when NDAC does | source order, `nolisten` | SKR13.1 PDF p.26-27, fig 3-3 | "finds both the NRFD and NDAC lines false at the same time" | read |
| KR13.10 | Talker: my talk address makes it addressed; another talk address, my listen address or IFC ends that; with ATN false it sends data, or its status byte in serial poll mode | addressing | SKR13.1 PDF p.30 (3-8), fig 3-5 | "LAF + OTA.ACDS1" (leaves TADS) | read |
| KR13.11 | Listener: my listen address makes it addressed; UNL, my talk address or IFC ends that | addressing | SKR13.1 PDF p.29 (3-7), fig 3-4 | "TAF + UNL.ACDS1" (leaves LADS) | read |
| KR13.12 | Commands use DIO7..DIO1; DIO8 is ignored | DIO8 random | SKR13.1 PDF p.41 (3-19), table 3-15 | "x don't care (received message)" | read |
| KR13.13 | MLA is X01AAAAA, MTA X10AAAAA, UNL X0111111, UNT X1011111 | codes | SKR13.1 PDF p.41, table 3-15 | "MY LISTEN ADDRESS MLA X01AAAAA" | read |
| KR13.14 | SPE X0011000, SPD X0011001, DCL X0010100, LLO X0010001, PPU X0010101 | codes | SKR13.1 PDF p.41, table 3-15 | "SERIAL POLL ENABLE SPE X0011000" | read |
| KR13.15 | SDC X0000100, GET X0001000, GTL X0000001, PPC X0000101, TCT X0001001. These addressed commands are for a listener only | codes, events | SKR13.1 PDF p.41, table 3-15 and note 2 | "only cause their corresponding interrupt if the device is in LADS" | read |
| KR13.16 | Secondary commands X11XXXXX are not primary commands: a device without secondary addressing takes no notice of them | ignored codes | SKR13.1 PDF p.41, table 3-15 | "PCG: ACG+UCG+LAG+TAG" | read |
| KR13.17 | SRQ goes true with the request and false when the device becomes active in a serial poll | SRQ | SKR13.1 PDF p.17 (2-10) | "SRQ is set false, and the status byte is sent with the RQS message true" | read |
| KR13.18 | RQS is DIO7 of the status byte; the request (rsv2) ends when that byte has been sent, so a second poll reads it with DIO7 = 0; the controller reads one byte a poll | status byte | SKR13.1 PDF p.16-17 (2-9, 2-10), p.33 | "rsv2 is cleared when the serial poll status byte is sent" | read |
| KR13.19 | T1, data settled before DAV, is at least 2 us; shorter values are for three-state drivers only | T1 | SKR13.2 PDF p.5 (4-840), table 1; the same in SKR13.4 PDF p.31 | "Settling Time for Multiple Message SH T1 >= 2 us" | read |
| KR13.20 | Response to ATN: 200 ns at most, for the source, acceptor, talker and listener functions | ATN limit | SKR13.2 PDF p.5, table 1; SKR13.4 PDF p.31 (t2); SKR13.3 PDF p.19: all devices, at all times. SKR13.1's own figure is 195 ns (PDF p.44, td14) | "Response to ATN SH, AH, T, L <= 200 ns" | read |
| KR13.21 | Response to IFC: less than 100 us; IFC lasts longer than 100 us | IFC limit | SKR13.2 PDF p.5, table 1; T8 in SKR13.4 PDF p.31 | "Response to IFC or REN False T, TE, L, LE < 100 us" | read |
| KR13.22 | T7: the controller waits 500 ns or more after ATN goes true | controller model | SKR13.4 PDF p.31, table B-1 | "Controller Delay to Allow Current Talker to see ATN Message" | read |
| KR13.23 | IFC unaddresses talker and listener and ends serial poll mode | `ifc` | SKR13.3 PDF p.28 (24); SKR13.1 fig 3-5 (IFCIN to SPIS) | "unaddress all talkers and listeners and disable Serial Poll" | read |
| KR13.24 | An active talker marks the last byte of a message with EOI true, set with the data | END | SKR13.3 PDF p.30 (26); SKR13.1 PDF p.28 (3-6) | "used by an active talker to indicate the last byte" | read |
| KR13.25 | EOI is false with a status byte | END | SKR13.1 PDF p.32 (3-10), table 3-7 | "SPAS NPRS.SRQS F F SERIAL POLL REG" | read |
| KR13.26 | An interrupted talker keeps the byte it has not sent and sends it when it is active again | `talk`, `poll`, `ifc` | SKR13.1 PDF p.26 (3-4) | "interrupted for a serial poll without risk of a byte being lost" | read |
| KR13.27 | Which interface functions a device has is the designer's choice; codes T6 (talker, serial poll, unaddressed by MLA), L4 (listener, unaddressed by MTA), RL0, PP0, C0 are standard subsets | role | SKR13.3 PDF p.13 (9), p.95 (91) | "The designer is free to choose which are implemented in a device" | read |
| KR13.28 | A listener may hold off the next byte (NRFD true) as long as it needs; there is no upper limit | `slow` | SKR13.1 PDF p.6 (1-2) | "the data rate is suited to the slowest active listener" | read |
| KR13.29 | A listener needs EOI only for the END note to its device and for parallel poll. The source handshake, talker and listener diagrams do not take it as an input; the acceptor diagram uses it only for an optional hold off (hdfe) | why EOI is not received | SKR13.1 PDF p.25-30, fig 3-2 to 3-5 | "enable RFD holdoff after END messages received" | read, a conclusion from the figures |
| KR13.30 | Device addresses are 0 to 30; 31 is untalk and unlisten. Address 25 is listen `9` and talk `Y` | address, vector | SKR13.3 PDF p.20-21 (16, 17) | "31 is not an address but \"untalk\" or \"unlisten.\"" | read |
| KR13.31 | "BUS" is three bytes on the lines, and the handshake runs t-1 (NRFD false), t0 (DAV true), t1 (NRFD true), t2 (NDAC false), t3 (DAV false), t4 (NDAC true) | vector | SKR13.3 PDF p.14, 16 (10, 12) | "NDAC goes high with slowest acceptor to indicate all have accepted the data" | read |

## Round 2 order 14: `jvs`

### Sources

| id | document | URL | sha256 | fetched |
|---|---|---|---|---|
| SKR14.1 | JAMMA VIDEO standard (JVS), third edition, 31 May 2000, in Japanese, with the command format REV 1.3; 32 PDF pages, cited by printed page | http://superusr.free.fr/arcade/JVS/JVST_VER3.pdf | `e1d4128b21a896c7` | 2026-12-28 (registered copy `sources/B/jvs.pdf`) |
| SKR14.2 | JAMMA Video Standard, translated and edited by Alex Marshall, 3 March 2021, 25 pages | not recorded in `sources/all.tsv` (`sources/B/jvs_en.pdf`; `jvs_en.pdf` beside SKR14.1 answered 404) | `76bf75a66add2a86` | 2026-12-28 (registered copy) |

SKR14.1 is the reference and was read in Japanese, the figures of p. 12 to 15 as pictures. SKR14.2 is a
secondary source, used to check the reading and for one rule (KR14.7).

### Facts

| id | fact | used at | source | quote | status |
|---|---|---|---|---|---|
| KR14.1 | 115.2 kbit/s asynchronous, 8 data bits, 1 start bit, 1 stop bit, no parity | TASK Wire | SKR14.1 p. 13 (1) | "115.2Kbps の調歩同期、8bit データ、１スタートビット、１ストップビット" | verified |
| KR14.2 | the start bit is low, D0 comes first, D7 last, the stop bit is high | TASK Wire | SKR14.1 p. 13 figure | "START", "D0", "D7", "STOP" (drawn low, first, last, high) | verified |
| KR14.3 | half-duplex serial bus to EIA-RS485; D and R of the transceiver each have an enable | TASK Pins | SKR14.1 p. 4, 6.1.1; p. 12 figure | "EIA‑RS485 規格に準拠したシリアル・バス形式で接続される（半二重通信）" | verified |
| KR14.4 | one master, at most 31 slaves; the master is node 0; slaves get their numbers at start-up | TASK Address | SKR14.1 p. 13 (2), (3) | "１つのマスターと複数（最大 31)のスレーブ" | verified |
| KR14.5 | a packet: SYNC, node, byte count, status (answers only), data, SUM; an answer goes to node 0 | TASK Packets | SKR14.1 p. 13 (6); p. 19 fig. 2.1 | "No.（０）" | verified |
| KR14.6 | the byte count is the number of bytes after it, SUM included; at most 255; both sides must be able to take 255 | TASK Packets | SKR14.1 p. 13 (9) | "データの最大数は SUM を含めて 255 バイトである" | verified |
| KR14.7 | SUM is the binary sum from the node to the byte before SUM; its low 8 bits | TASK Packets | SKR14.1 p. 13 (9); SKR14.2 3.1.4 | "２進数加算したもの"; "added together, modulo 256" | verified (the modulus only in SKR14.2; one byte leaves no other) |
| KR14.8 | SYNC is E0, the marker D0; E0 and D0 in the data become D0 and the byte less one | TASK Packets | SKR14.1 p. 14 | "SYNC コードを E0 とする。マーカーコードを D0 とする" | verified |
| KR14.9 | count and SUM are worked out before the marker code and are not changed by it | TASK Packets | SKR14.1 p. 14 | "Byte 数や、SUM には関係しない" | verified |
| KR14.10 | example: 10 08 C9 00 E0 12 F3 A9 D0 FF 91 is sent as E0 10 08 C9 00 D0 DF 12 F3 A9 D0 CF FF 91 | TASK Packets, `_selfcheck_vectors` | SKR14.1 p. 14 figure | "10 08 C9 00 D0 DF 12 F3 A9 D0 CF FF 91" | verified |
| KR14.11 | every node finds the start of a packet by watching for SYNC | TASK Packets | SKR14.1 p. 13 (12) | "SYNC コードを監視することで、パケットの先頭を認識する" | verified |
| KR14.12 | a slave reacts only to its own address; otherwise it waits for the next SYNC | TASK Address | SKR14.1 p. 13 (7) | "アドレスが一致した場合のみ通信に反応し" | verified |
| KR14.13 | FF is the broadcast address | TASK Address | SKR14.1 p. 20 | "すべてのスレーブに対しての同報通信用の特殊 address" | verified |
| KR14.14 | status 01 normal, 02 unknown command, 03 SUM error, 04 answer too long; report 01 normal | TASK Answers | SKR14.1 p. 19 table 3.1 | "０３ SUM エラー" | verified |
| KR14.15 | a slave that has taken its address puts 0 V on the sense line within 1 ms | TASK Address | SKR14.1 p. 14 table | "1mS 以内に、sense 線に 0V を出力する" | verified |
| KR14.16 | the master leaves more than 1 ms after an address command | bus model | SKR14.1 p. 14 table | "アドレス設定コマンドを発行して 1mS の間隔をあけ" | verified |
| KR14.17 | the transceiver is turned round within 100 us of the end of sending or receiving | TASK Answers | SKR14.1 p. 14 table | "トライシーバの方向切り替え...は１００μＳ以内に処理する" | verified |
| KR14.18 | at least 100 us between a request and an answer, either way | TASK Answers | SKR14.1 p. 14 table | "パケット間は１００μＳ以上空けて通信する" | verified |
| KR14.19 | the slave starts its answer within 1 ms of the request's last data | TASK Answers | SKR14.1 p. 14 table | "1mS 以内にアクノリッジパケットを送信しだす" | verified |
| KR14.20 | recommended: an answer of N bytes lasts at most N x 200 us | TASK Answers | SKR14.1 p. 14 table | "バイト数（Ｎ）×200 μ S 以内を推奨する" | verified; N read as all bytes of the packet, see report.md |
| KR14.21 | recommended: at most 500 us between the bytes of an answer | TASK Answers | SKR14.1 p. 14 table | "バイト間は 500 μ S 以内を推奨する" | verified |
| KR14.22 | recommended: the slave is ready 1 s after power-up, the master starts after 2 s | TASK Runs (shortened) | SKR14.1 p. 14 table | "電源投入から１Ｓ以内に通信の準備を終了する" | verified |
| KR14.23 | reset is F0 D9 to all; no answer; sent twice | TASK Address | SKR14.1 p. 20 | "確実に実行するため、２度リクエストを行う" | verified |
| KR14.24 | set address is F1, address; the answer carries report 01; a slave that finds an error returns the error | TASK Address | SKR14.1 p. 20 | "スレーブ側でエラーを検出した場合は、所定のエラーリポートを返す" | verified; which code is a reading, see report.md |
| KR14.25 | F2, method: change of method, to all, no answer | TASK Address | SKR14.1 p. 20 | "これも同報通信" | verified |
| KR14.26 | sense levels: 5 V no board further out, 2.5 V that board has no address, 0 V it has one | TASK Address | SKR14.1 p. 12 | "2.5V は先の I/O 基板がアドレス設定以前の状態を示し" | verified |
| KR14.27 | a board without an address takes the command when its sense input is 5 V or 0 V | TASK Address | SKR14.1 p. 15 (2) and figure | "sense が 5V または 0V の I/O" | verified |
| KR14.28 | the sense level used is the one during the request; the output falls while the board drives its answer, both ends included | TASK Address | SKR14.1 p. 15 (5) | "リクエストパケット受信中にサンプリングしたものを使い" | verified |
| KR14.29 | after power-up or reset the sense output is 2.5 V | TASK Address | SKR14.1 p. 15 | "初期状態（電源投入時、またはリセット時）では sense 出力は 2.5V" | verified |
| KR14.30 | revisions: command format 13, JVS 30, communication 10; the commands, function codes and data of the judge's board | judge's host | SKR14.1 p. 17 to 28 | "現在は REV1.3 なので、13 を返す" | verified |
| KR14.31 | 2F asks for the last answer again, whole, and comes alone | TASK Host | SKR14.1 p. 27 | "アクノリッジパケット全部を送り返す" | verified |
| KR14.32 | errors are found by SUM only and are not corrected | TASK Answers | SKR14.1 p. 13 (10) | "SUM でのエラー検出のみで､エラー訂正は行わない" | verified |
| KR14.33 | the tolerance of the bit rate | TASK Wire | none: SKR14.1 gives no number | (none) | unverified; the judge's own limits |

## Round 2 order 15: `x10_plc`

Quotes marked (figure) or (table) are labels and numbers read from the scan.
Micro signs that the 2003 PDF's text layer loses are read from the scan.

### Sources

| Id | Document | URL | sha256 | Fetched |
|---|---|---|---|---|
| SKR15.1 | X-10 (USA), Technical Note, The X-10 POWERHOUSE Power Line Interface Model # PL513 and Two-Way Power Line Interface Model # TW523, Revision 2.4, Dave Rye (scan, 12 pages) | https://jvde.us/info/x10_protocol.pdf | `644fd18eeccc4779` | 2026-12-28 |
| SKR15.2 | X-10, "X-10 Technology Transmission Theory", web page of 1999-05-08 | http://web.archive.org/web/19990508155127id_/http://www.x10.com:80/support/technology1.htm | `c45f7cf79e128474` | 2026-12-28 |
| SKR15.3 | X-10 PRO, Tech Note, X-10 Communications Protocol and Power Line Interface PSC04 & PSC05, Rev 2.4 (the same interfaces under their later names; copy of 2003-06-11) | http://web.archive.org/web/20030611143953id_/http://x10pro.com:80/pro/pdf/technote.pdf | `c228cab43ead0c6d` | 2026-12-28 |

SKR15.2 and SKR15.3 repeat SKR15.1 almost word for word; no number differs.

### Facts

| Id | Fact | Used at | Source | Quote | Status |
|---|---|---|---|---|---|
| KR15.1 | The interface gives the controller a 60 Hz square wave ZC timed to the zero crossings | ZC pin | SKR15.1 p. 2 | "opto-coupled 60Hz. square wave, synchronized to the zero crossing point of the AC line" | sourced |
| KR15.2 | Each ZC edge, rising or falling, is up to 100 us later than the zero crossing | ZC in the line model | SKR15.1 p. 9, AC characteristics | "zero crossing detect output (either transition). 100 µsec." | sourced |
| KR15.3 | An envelope starts within 50 us of the ZC edge | TX start limit | SKR15.1 p. 5 | "should be within 50 µs of this zero crossing detect" | sourced |
| KR15.4 | An envelope is 1 ms wide, -50 +100 us | TX width limit | SKR15.1 p. 5 | "The signal envelope should be 1 ms (-50µs +100µs)" | sourced |
| KR15.5 | A binary 1 is a 1 ms burst at the zero crossing, a binary 0 no burst; the interface makes the 120 kHz | TX | SKR15.1 p. 4 | "only the 1 ms \"envelope\" need be applied to their inputs" | sourced |
| KR15.6 | The envelope input is high for a 1 and low for a 0 | TX polarity | SKR15.1 p. 6 | "High for 1 ms. coincident with zero crossing represents a binary \"1\"" | sourced |
| KR15.7 | Each burst is sent three times, for the three phases | three envelopes a half cycle | SKR15.1 p. 4 | "should actually be transmitted three times to coincide with the zero crossing points" | sourced |
| KR15.8 | The three bursts begin at 0, 2.778 and 5.556 ms after the zero crossing; a half cycle is 8.333 ms | envelope places | SKR15.1 p. 4 fig. 1 | "1 ms 2.778 ms 5.556 ms 8.333 ms" (figure) | sourced |
| KR15.9 | The tolerance of the second and third envelope: the sheet takes the 50 us of KR15.3 for them too | TX start limit | none | - | unverified |
| KR15.10 | A block is 11 line cycles: 2 start code, 4 house code, 5 number or function code | block | SKR15.1 p. 4 | "A complete code transmission encompasses eleven cycles of the power line" | sourced |
| KR15.11 | The start code is 1110, one bit a half cycle | block, RX | SKR15.1 p. 5 | "the only code which does not follow the true-complement relationship on alternate half cycles" | sourced |
| KR15.12 | Every code bit is sent true, then complemented in the next half cycle | block, RX check | SKR15.1 p. 4 | "transmitted in true and complement form on alternate half cycles" | sourced |
| KR15.13 | Order: H1 H2 H4 H8, then D1 D2 D4 D8 D16 | block | SKR15.1 p. 4 fig. 4 | "Start Code H1 H1 H2 H2 H4 H4 H8 H8 D1 D1" (figure) | sourced |
| KR15.14 | Worked example: house code A, key number 2, half cycle by half cycle | vector | SKR15.1 p. 4 fig. 4 | "1 1 1 0 0 1 1 0 1 0 0 1" (figure, first 12 of 22) | sourced |
| KR15.15 | House codes, as printed H1 H2 H4 H8: A 0110, B 1110, C 0010, D 1010, E 0001, F 1001, G 0101, H 1101, I 0111, J 1111, K 0011, L 1011, M 0000, N 1000, O 0100, P 1100 | naming | SKR15.1 p. 5 fig. 5 | "A 0 1 1 0" (table) | sourced |
| KR15.16 | Key codes 1 to 16 are the same four bits as A to P, with D16 = 0 | naming | SKR15.1 p. 5 fig. 5 | "2 1 1 1 0 0" (table) | sourced |
| KR15.17 | Function codes D1..D16: All Units Off 00001, All Lights On 00011, On 00101, Off 00111, Dim 01001, Bright 01011, All Lights Off 01101, Extended Code 01111, Hail Request 10001, Hail Acknowledge 10011, Pre-Set Dim 101X1, Extended Data 11001, Status = on 11011, Status = off 11101, Status Request 11111 | naming, Dim and Bright | SKR15.1 p. 5 fig. 5 | "Dim 0 1 0 0 1 Bright 0 1 0 1 1" (table) | sourced |
| KR15.18 | A block is sent in groups of two without a gap; 3 line cycles between groups | blocks, silence | SKR15.1 p. 4 | "transmitted in groups of 2 with 3 power line cycles between each group" | sourced |
| KR15.19 | The silence is at least 3 cycles | silence | SKR15.1 p. 5 note 1 | "a \"silence\" of at least 3 power line cycles between each pair" | sourced |
| KR15.20 | Dim and Bright are sent without gaps, at least twice | blocks | SKR15.1 p. 4 | "transmitted continuously (at least twice) with NO gaps between codes" | sourced |
| KR15.21 | A gap of 3 cycles also stands between a Dim or Bright run and any other code | silence | SKR15.1 p. 5 note 1 | "A 3 cycle gap is necessary between different codes" | sourced |
| KR15.22 | The TW523 hands on only valid codes, in step with the second block | RX | SKR15.1 p. 3 | "This output is coincident with the second X-10 transmission" | sourced |
| KR15.23 | A 1 on RX is a low pulse, 1.1 ms from about 100 us after the crossing | RX polarity | SKR15.1 p. 3 | "negative going pulse 1.1 ms long, beginning approximately 100 µs after zero crossing" | sourced |
| KR15.24 | RX is low at the latest 200 us after the crossing and at least until 1 ms | RX in the model | SKR15.1 p. 7 fig. 9 | "Zero Crossing point 200 µs Max. 1 ms Min." (figure) | sourced |
| KR15.25 | The controller samples RX 500 to 700 us after the zero crossing | RX sample | SKR15.1 p. 3 | "should sample this data between 500 and 700 µs after zero crossing" | sourced |
| KR15.26 | RX carries only the first of the three bursts | RX | SKR15.1 p. 6 | "Only the envelope corresponding to the first burst of each group of 3" | sourced |
| KR15.27 | Of a Dim or Bright run the output is the first code, then every third | RX of long runs | SKR15.1 p. 5 note 3 | "first dim or bright code received, followed by every third code received" | sourced |
| KR15.28 | Which blocks of the run that output falls in (2nd, 5th, 8th) follows from KR15.22 and KR15.27; it is not printed | RX of long runs | none | - | unverified |
| KR15.29 | The TW523 receives what it transmits; a difference means a collision or noise | the comparison | SKR15.1 p. 3 | "If the code received differs from the code transmitted, the code can be assumed" | sourced |
| KR15.30 | The controller can make sure the line is free before it sends | free-line rule | SKR15.1 p. 3 | "ensure that the power line is free from X-10 signals before starting a transmission" | sourced |
| KR15.31 | How long the line must be quiet before a start: the sheet takes the 3 cycles of KR15.19 | free-line rule | none | - | unverified |
| KR15.32 | A two-way module answers a poll with its status | RR501 in the model | SKR15.1 p. 2 | "The RR501 responds by transmitting a specific code to indicate its status" | sourced |
| KR15.33 | The TW523 cannot receive Extended Code or Extended Data; bytes follow them without a gap | left out | SKR15.1 p. 5 note 2 | "cannot receive Extended Code or Extended Data because these codes have no gaps" | sourced |
| KR15.34 | RX and ZC are open-collector outputs with a pull-up: 1 at rest | RX at rest | SKR15.1 p. 9 | "An output pullup resistor is required to generate a logic level" | sourced |
| KR15.35 | Worked example: address A 1 sent twice, with its bursts and the TW523's output drawn | vector | SKR15.1 p. 7 fig. 8 | "First Transmission Address A 1" (figure) | sourced |
| KR15.36 | Whether a block begins at a rising or a falling zero crossing is not stated in words; figures 4 and 8 draw it at the start of a positive half wave | either edge allowed | none | - | unverified |

## Round 2 order 16: `visca`

### Sources

| Id | Document | URL | SHA-256 (prefix) | Fetched |
|---|---|---|---|---|
| SKR16.1 | Sony, EVI-D30/D31 Command List, Ver. 1.21, 1999 (the registered primary source; copy `sources/B/visca.pdf`) | https://www.cs.rochester.edu/u/nelson/courses/vision/resources/sony_evi-d31.pdf | `cf9a47980a7166d4` | 2026-12-28 |
| SKR16.2 | Sony, EVI-D80N/P/D90N/P Technical Manual, A-E4V-100-11(1), 2011 (`fetch/evid90_manual.pdf`) | https://www.daitron.com/documents/evid90_manual.pdf | `f1bce11d42d760b2` | 2026-12-28 |
| SKR16.3 | Sony, EVI-D100/D100P Technical Manual, A-AYT-100-11(1), 2001 (`fetch/11914-SonyEVID100TechnicalManual.pdf`) | https://www.fullcompass.com/common/files/11914-SonyEVID100TechnicalManual.pdf | `f01f4a29673fe6ba` | 2026-12-28 |
| SKR16.4 | Sony, BRC-300/300P Command List, Version 1.10, A-C1Z-100-12(1), 2004 (`fetch/tc_sony_300_commandlist.pdf`) | https://res.cloudinary.com/avd/image/upload/v132387674/Resources/Vaddio/Cameras/Operation/tc_sony_300_commandlist.pdf | `abf3edb599fafaa6` | 2026-12-28 |
| SKR16.5 | Texas Instruments, TL16C550C data sheet, SLLS177I, revised March 2021 (`fetch/tl16c550c.pdf`) | https://www.ti.com/lit/ds/symlink/tl16c550c.pdf | `3ef2d68733a8599c` | 2026-12-28 |

### Facts

| Id | Fact | Used at | Source, page | Quote | Status |
|---|---|---|---|---|---|
| KR16.1 | 9600 bit/s, 8 data bits, 1 start bit, 1 stop bit, no parity | rate, UART layer | SKR16.1 p. 1 | "RS-232C, 9600 bps, 8 bits data, 1 start bit, 1 stop bit and non parity" | sourced |
| KR16.2 | On the line each byte goes least significant bit first | UART layer | SKR16.2 p. 22, Note and Fig. 3; also SKR16.4 p. 4 | "Data flow will take place with the LSB first." | sourced; SKR16.1 p. 3 and SKR16.3 p. 18 list "MSB first", see KR16.3 |
| KR16.3 | A PC's UART, to which SKR16.1 p. 15 connects the camera directly, also sends bit 0 first, so "MSB first" there cannot be the order on the line; it fits the way its Fig. 3 draws a byte | UART layer | SKR16.5, PDF p. 23, register summary table, note 1 | "It is the first bit serially transmitted or received." | sourced; the reading of "MSB first" is this judge's |
| KR16.4 | A packet is a header, a message of 1 to 14 bytes and the terminator FFh: 3 to 16 bytes | framing, syntax error | SKR16.1 p. 2, 3 | "Header (1 byte), Message (max. 14 bytes) and Terminator (1 byte; fixed FFH)" | sourced |
| KR16.5 | Bit 7 of every message byte is 0 (the source writes "bit 15") | framing, syntax error | SKR16.1 p. 3 | "The bit 15 should be 0 in the message part." | sourced; read as bit 7, the top bit of a byte |
| KR16.6 | Header: bit 7 = 1, sender's address in bits 6:4, bit 3 = 0, receiver's address in bits 2:0. Controller 0, so 8x to camera x and z0, z = x + 8, from it | addressing | SKR16.1 p. 3 Fig. 3, p. 4 | "z = address + 8" | sourced |
| KR16.7 | Broadcast header 88h | addressing | SKR16.1 p. 3, 4 | "In case of broad cast, the header should be 88H." | sourced |
| KR16.8 | Up to seven cameras, addresses 1 to 7, the nearest the lowest | addressing | SKR16.1 p. 1 | "the maximum sets on one network is seven" | sourced |
| KR16.9 | The daisy chain is a one-direction ring: a camera receives from the controller's side and sends to the next camera, the last one's output returns to the controller through the others' connectors | role | SKR16.2 p. 21; SKR16.1 p. 1 Fig. 2 draws the same wiring | "one-direction ring, so that messages return to the controller via the peripheral devices" | sourced |
| KR16.10 | So a camera passes on every packet that is not addressed to it, unchanged | role | SKR16.2 p. 21 (KR16.9) | "messages return to the controller via the peripheral devices" | derived from KR16.9 |
| KR16.11 | Address set 88 30 01 FF: the camera takes the parameter as its address and hands on the packet with the parameter one higher | address set | SKR16.1 p. 4 | "hands over to the next camera by incrementing this parameter" | sourced |
| KR16.12 | The address set comes back as 88 30 0w FF, w = 2 to 8 | address set | SKR16.2 p. 27 | "Returned the device address to +1. (2 to 8)" | sourced |
| KR16.13 | IF_Clear 88 01 00 01 FF empties the command buffers and stops the commands being executed | IF_Clear | SKR16.2 p. 24 | "Clears the command buffers in the EVI-D80N/D80P/D90N/D90P and cancels the command currently being executed." | sourced; the packet is also in SKR16.1 p. 8 |
| KR16.14 | IF_Clear by broadcast is returned as it was sent | IF_Clear | SKR16.2 p. 27 | "Returned the same command." | sourced |
| KR16.15 | At power-on the camera sends z0 38 FF | start | SKR16.1 p. 4 | "Following message is sent from the camera to the host when power ON." | sourced |
| KR16.16 | The address before any address set is 1 | start | SKR16.3 p. 11, table of initial values | "VISCA Address 1" | sourced for the EVI-D100; SKR16.1 does not say |
| KR16.17 | Com-mode 01h is a control command, 09h an inquiry; the next byte is the category | commands | SKR16.1 p. 3 | "Control command : 01H" | sourced |
| KR16.18 | A camera has two sockets (command buffers) | sockets | SKR16.1 p. 2 | "The number of the sockets are two." | sourced |
| KR16.19 | A command is answered at once by ACK z0 4y FF, y the socket, and when executed by completion z0 5y FF | commands | SKR16.1 p. 4 | "Command completion z0 5y FF" | sourced |
| KR16.20 | Sockets are numbered 1 and 2; the first command gets 1, one that comes while it runs gets 2 | sockets | SKR16.1 p. 6 Fig. 8; SKR16.2 p. 29 | "Socket No. (=1 or 2)" | sourced; SKR16.1 p. 8 has "Z is a socket number. 0 or 1", against its own Fig. 8 |
| KR16.21 | With socket 1 free again and 2 busy, the next command gets socket 1 | sockets | - | - | unverified: the sources leave the choice open; TASK.md fixes it |
| KR16.22 | An inquiry is answered at once by z0 50 .... FF, without ACK and without a socket | inquiries | SKR16.1 p. 4 | "Information return z0 50 .... FF" | sourced |
| KR16.23 | Error codes: z0 60 02 syntax, 60 03 command buffer full, 60 04 command cancel, 60 05 no socket, 60 41 not executable | errors | SKR16.1 p. 4 | "syntax error z0 60 02 FF" | sourced; SKR16.2 p. 28 puts the socket in the low digit (z0 6y 04, 6y 05, 6y 41); the primary source is followed |
| KR16.24 | An error message takes the place of the ACK | errors | SKR16.1 p. 4 | "the camera returns error message instead of the acknowledge message" | sourced |
| KR16.25 | Syntax error is for a packet of a wrong format | errors | SKR16.2 p. 28 | "Returned when the command format is different" | sourced |
| KR16.26 | Buffer full: both sockets are executing | errors | SKR16.2 p. 28 | "Indicates that two sockets are already being used (executing two commands)" | sourced |
| KR16.27 | Cancel is 8x 2y FF; the cancelled command gets no completion | cancel | SKR16.1 p. 8 (packet); SKR16.2 p. 27 | "Completion for the command canceled is not returned." | sourced |
| KR16.28 | Cancel of a socket that is finished, empty or does not exist: no socket | cancel | SKR16.2 p. 28 | "or when an invalid socket number is specified" | sourced |
| KR16.29 | A cancel that arrives when its command has just ended: the completion goes out, then the no-socket error | cancel | SKR16.1 p. 7 Fig. 10 | "no socket error message is returned since the socket of the camera is cleared" | sourced (the source's sentence reads "In this case, no socket error message is returned ...") |
| KR16.30 | After an ACK the controller may send other commands while the first is executed; between a command and its ACK, error or information it may not | the controller's side | SKR16.1 p. 5, 6 Fig. 4 to 8 | "Other commands forbidden" | sourced |
| KR16.31 | ACK, completion and information start within one vertical cycle, 16.7 ms (NTSC; 20 ms PAL), after the end of the packet | answer limit | SKR16.2 p. 22, Timing Chart; also SKR16.4 p. 4 | "it takes the maximum 1V cycle time for an ACK/Completion to be returned" | sourced; the shorter NTSC number is used |
| KR16.32 | The controller sends address set and IF_Clear before anything else | the controller's side | SKR16.1 p. 8 | "Send Address_set command and IF_clear command before starting communication." | sourced |
| KR16.33 | Longest reply: 16 bytes, so 1 to 13 bytes of information after 50h | inquiries | SKR16.1 p. 3 (KR16.4); SKR16.2 p. 22 Timing Chart "16 Byte" | "Packet (3 to 16 bytes)" | sourced |
| KR16.34 | How far a bit edge may be off, the time of the power-on message, and how soon a passing packet must leave | timing limits | - | - | unverified: no source gives them; TASK.md states its own (0.10 bit, 20 ms, 16.7 ms) |
| KR16.35 | What a camera does when a passing packet arrives while it sends its own | merging | - | - | unverified: no source says; TASK.md asks only that no packet is lost, changed or cut into another |
| KR16.36 | Worked examples: 81 01 04 38 02 FF gives 90 41 FF and 90 51 FF, or 90 42 FF and 90 52 FF, or 90 60 03 FF; 81 09 04 38 FF gives 90 50 02 FF | self-checks | SKR16.2 p. 27 | "90 41 FF (ACK)+90 51 FF (Completion)" | sourced |
| KR16.37 | CAM_Zoom Tele 8x 01 04 07 02 FF; Pan-tiltDrive Up 8x 01 06 01 VV WW 03 01 FF; Home 8x 01 06 04 FF; CAM_ZoomPosInq 8x 09 04 47 FF, reply 0Z 0Z 0Z 0Z | sessions, RTL case | SKR16.1 p. 8, 9, 11 | "Tele (Standard) 8x 01 04 07 02 FF" | sourced |
