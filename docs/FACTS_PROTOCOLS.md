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
