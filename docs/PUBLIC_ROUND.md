# The public round (plan; F-012 8)

A plan, written 2026-12-21. Nothing here runs until the repository has
moved to the new public repo (the hardware session's `docs/HANDOFF.md`
describes the move). The first commit of the round, in the new repo, is
this file turned into rules: its open choices settled, its pool listed and
its prediction written, pushed before the beacon round it names.

## 1. What it shows

The catalogue's draw (`docs/catalogue.md`) used sigrok's decoders, so its
pool was public long before the draw and the judges came from one
project's code. This round answers two doubts a reader may have:

- that the protocols were picked to suit Keyer: the pool is fixed by a
  rule before the order exists, and the order comes from a beacon round
  in the future when the rules are pushed;
- that the judges were tuned to the firmware, or the decoders to the
  chip: the protocols are ones **sigrok has no decoder for**, so every
  judge is written for this round, from the protocol's primary source,
  before the firmware exists.

## 2. The steps, in order

1. **Rules commit** (in the new repo): this file's choices settled, the
   pool listed with each entry's primary source fetched (FACTS rows), the
   prediction (section 6), and the beacon round (section 4). Pushed at
   least 24 hours before the round's time. The push time is the workflow
   runs it starts, recorded in the worklog.
2. **The draw**: at the round's time, the value fetched from two relays,
   checked, and the order computed and committed (section 4).
3. **Per protocol, in the drawn order**, the catalogue's method
   (`docs/FACTORY.md`, "The method") with the judge of section 5: judges
   first, then one blind writer, up to three hand-ins, every hand-in
   recorded, pass or fail with one reason from F-004's list. Then the RTL
   run of its case, and a fault-matrix row registered before it runs
   (`docs/faults.md` rule 1).
4. **Report**: passes and fails against the prediction, in one table, in
   the order drawn. No protocol is skipped or reordered once drawn; one
   that cannot be judged is a fail with reason `judge`.

## 3. The pool

**Default rule** (to be confirmed in the rules commit): every entry of a
named public list, at a recorded revision, that passes all of these
filters, numbered in alphabetical order:

1. a digital protocol on wires (not radio, optical or analogue levels as
   the content);
2. a primary source (a standard, a data sheet or the owner's
   specification) that a plain curl can fetch without terms or an
   account;
3. no decoder in sigrok's `decoders/` at the commit the rules name (the
   catalogue's pinned `71f4514`, or the newest at the time, said which);
4. one end fits Keyer's bench pins (F-007: three outputs, four
   bidirectional, three inputs).

**Default list**: Wikipedia's "List of network buses", at the revision id
recorded in the rules commit (fetched with plain curl from
`en.wikipedia.org`; not fetched yet, so this is *unverified*). Each
excluded entry is listed with the filter that excluded it, so the pool can
be checked by anyone.

**Size**: the first 10 of the drawn order are attempted (with one
subagent at a time, about three agents a protocol). If the pool has fewer
than 10, all of it.

## 4. The beacon and the order

As the catalogue (sections 2 and 3 of `docs/catalogue.md`): drand
quicknet, chain hash
`52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971`, a
round whose start is at least 24 hours after the rules push, fetched from
`api.drand.sh` and `drand.cloudflare.com` (both must agree, and SHA-256 of
the signature must equal the randomness). The order is the pool numbers
sorted by SHA-256 of `keyer-public|R|n`, smallest first. The rules commit
names the round number and its UTC time; if the network has not produced
it at that time, the session waits.

## 5. The judge, without sigrok

Each protocol gets two hidden judges, written by two fresh judge writers
who never see each other's work, `fw/`, or any other protocol's judge.
Each writes, from the fetched primary sources, its own decoder of the wire
(as Python against `proto_judge`'s recording) and its own task-sheet facts;
the first also writes `TASK.md`. Before the writer starts:

- both decoders must read the other's model waveform as sent, and reject
  the other's broken copy;
- where the source prints worked examples (a frame, a CRC test vector, a
  timing figure), both must reproduce them;
- a disagreement between the two is resolved from the source's text,
  recorded as an FB entry, and fixed before any firmware is judged.

A pass needs everything a catalogue pass needs, with "sigrok's decoder"
read as "both judges' decoders": exact content, no error, the timing the
sheet states, the broken copy refused, 60 and 50 MHz at 0 timing faults in
256 words, the RTL run of the case.

## 6. Prediction

Written in the rules commit, per protocol of the pool: pass or fail, and
for a fail the expected reason. The catalogue predicted 34 of 45 (tier 1; 45 passed) and 54 of
60 (tier 2, `docs/catalogue.md` 6.5); the rules commit says what it
learns from those gaps.

## 7. Open choices (each with the default the rules commit takes)

1. **The list that defines the pool.** Default: Wikipedia's "List of
   network buses" at a recorded revision (section 3). An alternative is
   a vendor's list of logic-analyser protocol analysers, less neutral.
2. **Two judges or one.** Default: two (section 5). One judge would halve
   the agent time but leave a single reading of each source.
3. **Lead time before the beacon round.** Default: 24 hours (the
   catalogue used 2.5 hours).
4. **Size.** Default: the first 10 drawn.
