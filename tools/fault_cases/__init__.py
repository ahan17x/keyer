"""Fault-matrix cases for the firmware written before the catalogue
(docs/faults.md section 5). Each module `case_ID` offers what a catalogue
judge offers to tools/faults.py: `rtl_case(clk_hz)` and `RTL_CLK_HZ`. The
check decodes the line with the pinned sigrok decoder and compares it with
what the inbox asked for; any warning or error annotation fails it.

SPDX-License-Identifier: Apache-2.0
"""
