| # | Command (as the README gives it) | Exit | Seconds | Note |
|---|---|---|---|---|
| 01 | `python3 --version` | - | - | Python 3.12.3 |
| 02 | `iverilog -V` | - | - | Icarus Verilog version 12.0 (stable) () |
| 03 | `pip install cocotb pytest` | 127 | 0 | README: pip install cocotb pytest |
| 04 | `python3 -m pip install cocotb pytest` | 1 | 0 | finding: retried as 'python3 -m pip' |
| 05 | `python3 -m venv .venv && .venv/bin/pip install -q cocotb pytest && .venv/bin/python -c 'import cocotb, pytest; print(cocotb.__version__, pytest.__version__)'` | 0 | 4 | finding: pip refused or missing; a reader's next try: a venv (python3-venv installed, not stated) |
| 06 | `python3 -m pytest tools/ -q -p no:cacheprovider` | 0 | 2450 | README: assembler, golden model, firmware on the model (about 40 min) |
| 07 | `cd test && make` | 0 | 2299 | README: cocotb, the RTL in lockstep with the golden model |
| 08 | `python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing` | 0 | 0 | README: assemble a program, listing and timing check |
