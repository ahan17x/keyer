| # | Command (as the README gives it) | Exit | Seconds | Note |
|---|---|---|---|---|
| 01 | `python3 --version` | - | - | Python 3.9.25 |
| 02 | `python3 tools/quickstart.py` | 0 | 5 | README: one core sends a line of UART |
| 03 | `python3 tools/quickstart.py flip` | 0 | 11 | README: a second core flips one bit |
| 04 | `ls -l *.vcd` | 0 | 0 | README: 'Each writes a .vcd waveform into the current directory' |
| 05 | `python3 tools/playground.py build` | 1 | 0 | README: the same runs in a browser (build) |
| 06 | `python3 /__w/keyer/keyer/qa-tools/tools/qa/clean_fetch.py http://localhost:8000/playground/` | 1 | 0 | README: python3 -m http.server -d site, then open http://localhost:8000/playground/ (fetched by tools/qa/clean_fetch.py: the page and every local file it names) |
| 07 | `python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing` | 0 | 0 | README: assemble a program, listing and timing check |
| 08 | `head -5 /tmp/uart.lst` | 1 | 0 | the listing it wrote |
| 09 | `test -z "$(git status --porcelain)" || { git status --porcelain; exit 1; }` | 0 | 0 | after the one-minute demo the clone is clean (review m12) |
