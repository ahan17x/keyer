#!/bin/bash
# review/p1/idea_mod.sh IDEA
# Module-level effect of one idea: the chip synthesised with the hierarchy kept (every
# module mapped alone, baseline recipe), frozen and with review/p1/rtl/IDEA/ laid over;
# prints the modules whose cells, flops or area changed.
. "$(dirname "$0")/common.sh"
IDEA=$1; D=$P1/rtl/$IDEA
O="$P1TMP/ovm_$IDEA"; rm -rf "$O"; mkdir -p "$O"; cp "$(frozen)"/* "$O"/; cp "$D"/*.v "$O"/
[ -s "$P1TMP/base_hier.stat" ] || "$P1/synth_chip.sh" hier "$(frozen)" "$P1TMP/base_hier" > /dev/null
"$P1/synth_chip.sh" hier "$O" "$P1TMP/${IDEA}_hier" > /dev/null
python3 "$P1/statsum.py" "$P1TMP/base_hier.stat" > "$P1TMP/base_hier.sum"
python3 "$P1/statsum.py" "$P1TMP/${IDEA}_hier.stat" > "$P1TMP/${IDEA}_hier.sum"
python3 - "$P1TMP/base_hier.sum" "$P1TMP/${IDEA}_hier.sum" "$IDEA" <<'PY'
import re, sys
def rd(p):
    d = {}
    for l in open(p):
        m = re.match(r'\s+(\S+)\s+(\d+) cells\s+(\d+) flops\s+([\d.]+)', l)
        if m: d[m.group(1)] = (int(m.group(2)), int(m.group(3)), float(m.group(4)))
    return d
b, a = rd(sys.argv[1]), rd(sys.argv[2])
for k in b:
    if k in a and a[k] != b[k]:
        print('  %s, module %s alone: cells %d -> %d (%+d), flops %d -> %d, area %.0f -> %.0f um^2 (%+.0f, %+.1f%%)' % (
            sys.argv[3], k, b[k][0], a[k][0], a[k][0] - b[k][0], b[k][1], a[k][1], b[k][2], a[k][2], a[k][2] - b[k][2], 100 * (a[k][2] - b[k][2]) / b[k][2]))
PY
