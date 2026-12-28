# Re-check of F1-F11, F20-F22 on master 620cba2 / qa 44c200d (clone: f_check/repo)

CLOSED: F1 F2 F3 F4 F5 F6 F7 F8 F9 F11 F21 F22. STILL OPEN: F10 (uart entry), F20 (one leftover count).

- F1: QA's run.sh; f1b.sh repeats it with 81h, 35h, 7Fh in modes 0-3 (as published late by a bit in modes 0-2, right in 3; counter fix alone right in 0-2; MISO edge fix alone still late in 0 and 2). Source lines 154, 158, 192, 60 read. Site sentence is corrected.
- F2: venvs v3.9, v3.13, v3.14 without pytest; `build --learn none` in all, the README's plain `build` in v3.9 (4 min 35 s, exit clean), run, run --source, quickstart in 3.13 and 3.14.
- F3: grep of all pages for blob/tree/raw links to side branches: none left outside QA's own files.
- F4: lat/lat_tb.v is QA's bench plus MODE=3 (random trains, ps widths); lat/rnd.sh; outputs lat/r0.txt, lat/r1.txt.
- F5, F6: text read; the 8.5 delays recomputed from the four .vcd.gz of the filmed run (vcd.py): 24 of 24 are 40 ns.
- F7: CI run 52200693497 (branch fwmerge2) built with -Ptb.NCORES=3 -Ptb.MEM512=1, 4 of 4; own run with 250 runs a path, lat_make.log, 4 of 4.
- F8: f8.py: 25 nested or failing expressions of at most 400 characters, 1<<(1<<33), 1<<(1<<36), six 1 GB symbols, all in real Pyodide 314.0.8; an unedited flexray run after each batch works.
- F9: page show() under Deno on three edited programs, flip off: "Not the text" each time.
- F10: outbox.py (6 programs with a push removed: judge agrees with the claim), flexray with 0xFEDC+1. The uart entry: uart_k.s, uart_lowstop.s, req_u*.json, u_res*.json, show.mjs.
- F11: f11.py: 34 distinct rig entries' flips (of 54) equal faults.md 6.3 (runs over 60,000 cycles skipped, and a time limit stopped some lists early); literals on 3.9, 3.13, 3.14.
- F20: results_interrupted.jsonl recounted: 33 rows, 31 pass, 2 fail. BENCH.md:1873 still says "the 32 results".
- F21: f21.py and a page/ledger comparison: 91 log links, 0 dead; 91 of 91 results equal in page and ledger.
- F22: seven.py: 8 of 8 pass, runs 5 and 8 fail without the rule; dsi first edge 5,833 us after the mark.
Not run: the full 10,000-run latency test, full test suites, a real browser (the page's script ran under Deno with a stand-in document).

## Open and new, with reproductions (from f_check/)
- F10, uart entry: `v3.14/bin/python bld3.14/tools/playground.py run uart --source uart_k.s --flip --bit 5` ends "MASKED: the flip changed nothing the receiver kept." (clean copy "Hello keyer!", received "Hello Keyer!"); the same with uart_lowstop.s ends "CAUGHT" though its unflipped run already has framing errors on bytes 0-10. The page prints the same two verdicts.
- F20: `sed -n 1873p repo/docs/BENCH.md | grep -o 'the 32 results'`.
- NEW, low: BENCH.md:1814 names 8_8_20261225_152109_practice.log; git has only .log.gz.
- NEW, low: 12 bench checks of 14:45 to 15:10 on 12-25 (6 failed) are only in the fw worktree and on neither page, while bench_1225.md says "practice runs, repeats and fails included".
- NEW, low: `.equ ZZ, 1/0` gives a traceback and exit 1 on the command line (typed_div0.s), a clean error in the page.
