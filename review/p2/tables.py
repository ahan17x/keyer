#!/usr/bin/env python3
"""Constant data written as code, in fw/*.s at $FW_REV (default origin/fw).

    python3 review/p2/tables.py            # writes tables.csv, prints the runs and the totals

The core has no data memory and no instruction that reads program memory
(isa.md 4; fw/i2c_slave.s line 18 says so), so a table of constants is a
run of instructions that carry one byte each in their immediate field and
hand it to a send routine or to the serializer:

    LDI r,# ; CALL send              one byte, 2 words
    LDI r,# ; LDIH r,# ; CALL send   two bytes, 3 words   (edid.s, usb_hid_keyboard.s)
    SERI n | SERIC n                 one byte, 1 word     (eth_10bt_tx.s)
    SERIC n ; CALL chk               one byte, 2 words    (usb_ls_device.s)

A run is MINRUN or more consecutive words, each one of LDI LDIH CALL SERI
SERIC, with at least 4 immediates. `bytes` is the number of immediate
words in it (an LDI that loads a count for the routine is counted as data
too, so this is an upper estimate of the data). Estimate with a
program-memory read (`LDM rd, rs`: rd = IMEM[rs], SECTION.md 2.6): the
data takes ceil(bytes / 2) words and the run becomes one loop of LOOP
words (pointer and count set-up, read, two sends, DJNZ).
saved = words now - data words - LOOP, floored at 0. LOOP = 8 is an
assumption, not a measurement.
"""
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwlib  # noqa: E402

LOOP = 8
MINRUN = 8


SET = {"LDI", "LDIH", "CALL", "SERI", "SERIC"}


def main():
    rows = []
    for name, path in fwlib.programs():
        ins, syms, lines = fwlib.assemble(path)
        i = 0
        while i < len(ins):
            j = i
            while j < len(ins) and ins[j].name in SET and (j == i or ins[j].addr == ins[j - 1].addr + 1):
                j += 1
            n = j - i
            nbytes = sum(1 for x in ins[i:j] if x.name != "CALL")
            if n >= MINRUN and nbytes >= 4:
                calls = n - nbytes
                data = (nbytes + 1) // 2
                rows.append([name, ins[i].line, ins[j - 1].line, calls, nbytes, n, data, max(0, n - data - LOOP)])
            i = max(j, i + 1)
    with open(os.path.join(fwlib.HERE, "tables.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["program", "first_line", "last_line", "calls", "bytes", "words_now", "data_words", "saved_with_LDM"])
        w.writerows(rows)
    print("commit %s" % fwlib.rev_sha())
    per = {}
    for r in rows:
        p = per.setdefault(r[0], [0, 0, 0, 0])
        p[0] += 1
        p[1] += r[4]
        p[2] += r[5]
        p[3] += r[7]
    print("| program | runs | bytes | words now | saved with a table read |")
    print("|---|---|---|---|---|")
    for k, p in sorted(per.items(), key=lambda kv: -kv[1][3]):
        print("| %s | %d | %d | %d | %d |" % (k, p[0], p[1], p[2], p[3]))
    print("| total: %d programs | %d | %d | %d | %d |" % (len(per), sum(p[0] for p in per.values()),
          sum(p[1] for p in per.values()), sum(p[2] for p in per.values()), sum(p[3] for p in per.values())))


if __name__ == "__main__":
    main()
