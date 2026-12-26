| # | Command (as the README gives it) | Exit | Seconds | Note |
|---|---|---|---|---|
| 01 | `python3 --version` | - | - | Python 3.12.3 |
| 02 | `iverilog -V` | - | - | Icarus Verilog version 12.0 (stable) () |
| 03 | `DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv > /dev/null && echo installed` | 0 | 2 | README: on Ubuntu, install python3-venv first |
| 04 | `python3 -m venv .venv && . .venv/bin/activate && pip install cocotb pytest` | 0 | 3 | README: the venv and pip lines |
| 05 | `python3 -m pytest tools/ -q -p no:cacheprovider` | 0 | 2056 | README: assembler, golden model, firmware on the model (about 40 min) |
| 06 | `cd test && make` | 127 | 0 | README: cocotb, the RTL in lockstep with the golden model |
| 07 | `cd test && make` | 2 | 0 | finding: make is not a stated prerequisite; installed, retried |
| 08 | `cd test && make` | 0 | 1749 | finding: cocotb needs Python's shared library, not a stated prerequisite; python3-dev installed, retried |
| 09 | `python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing` | 0 | 1 | README: assemble a program, listing and timing check |
