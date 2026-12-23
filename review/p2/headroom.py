#!/usr/bin/env python3
"""Program memory used against the limit, for every fw/*.s at $FW_REV (default origin/fw).

    python3 review/p2/headroom.py          # writes headroom.csv, prints those at 80 % and above

Limit. The chip (keyer-s5, MEM512 = 1, SEMANTICS 19) has 512 words in tile 0
and 256 in tiles 1 and 2. A program's limit is 256 (it then runs in any tile)
unless it needs tile 0: the hand table TILE0 below gives the reason, taken
from the program's own header or from docs/PROTOCOLS.md. `extent` is the
highest address used + 1 (an .org can put code above the word count);
`used` = max(words, extent) is compared with the limit. Each program is
assembled at its own CLK_HZ and with -D CLK_HZ=50000000 (PROTOCOLS.md gives
words at 60 / 50 MHz); a program that refuses 50 MHz (.assert) shows `-`.
"""
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwlib  # noqa: E402

TILE0 = {
    "usb_hid_keyboard.s": "header line 1: tile 0 of keyer-s1 (512 words); 495 words",
    "eth_10bt_echo.s": "header: tile 0 only (SEMANTICS 15.9, the 10BASE-T receiver, is in the 512-word tile)",
    "spi_ser_master.s": "header: the 512-word tile only (serializer mode 3, SEMANTICS 15.8)",
    "spiflash_m3.s": "PROTOCOLS.md 'Serializer mode 3 ... on tile 0' (SEMANTICS 15.8)",
    "sdcard_spi_m3.s": "header: tile 0 only (mode 3 needs a 512-word tile)",
    "nrf24l01_m3.s": "PROTOCOLS.md 'Serializer mode 3 ... on tile 0' (SEMANTICS 15.8)",
}


def main():
    tree = fwlib.tree()
    import keyerasm
    rows = []
    for name, path in fwlib.programs():
        ins, syms, lines = fwlib.assemble(path)
        words = len(ins)
        extent = max(x.addr for x in ins) + 1
        try:
            w50 = len(fwlib.assemble(path, symbols={"CLK_HZ": 50000000})[0])
        except keyerasm.AsmError:
            w50 = "-"
        limit = 512 if name in TILE0 else 256
        used = max(words, extent, w50 if isinstance(w50, int) else 0)
        rows.append([name, words, w50, extent, limit, used, "%.1f" % (100.0 * used / limit), limit - used,
                     TILE0.get(name, "")])
    rows.sort(key=lambda r: -float(r[6]))
    with open(os.path.join(fwlib.HERE, "headroom.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["program", "words", "words_at_50MHz", "extent", "limit", "used", "percent", "words_free", "why_tile0"])
        w.writerows(rows)
    print("commit %s: %d programs, %d words in all" % (fwlib.rev_sha(), len(rows), sum(r[1] for r in rows)))
    print("| program | words (60 / 50 MHz) | extent | limit | used | free |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        if float(r[6]) >= 80:
            print("| %s | %s / %s | %d | %d | %s%% | %d |" % (r[0], r[1], r[2], r[3], r[4], r[6], r[7]))
    for lo, hi in ((90, 101), (80, 90), (50, 80), (0, 50)):
        print("%d%% to %d%%: %d programs" % (lo, hi if hi < 101 else 100, sum(1 for r in rows if lo <= float(r[6]) < hi)))
    over256 = [r[0] for r in rows if r[5] > 256]
    print("more than 256 words (cannot run in tiles 1 or 2):", ", ".join(over256))
    fit128 = sum(1 for r in rows if r[5] <= 128)
    print("fit in 128 words: %d; in 64: %d" % (fit128, sum(1 for r in rows if r[5] <= 64)))


if __name__ == "__main__":
    main()
