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
  section 5 (one section each, added with the protocol's commit).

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
