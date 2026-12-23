#!/usr/bin/env python3
"""review/p3/d_direct_pass/lib_io.py RUN
From the block timing models the layout run wrote (step 58, one .lib per
corner): clock-to-output delay of every uo_out / uio_out pin (first table
entry: 1 fF load; the SDC's load is 6 fF) and setup/hold of every input pin
against clk. Prints min..max over the pass-capable pins per corner."""
import re
import sys

run = sys.argv[1]
for c in ["nom_fast_1p32V_m40C", "nom_typ_1p20V_25C", "nom_slow_1p08V_125C"]:
    t = open("%s/58-openroad-stapostpnr/%s/tt_um_ahan17x_keyer__%s.lib" % (run, c, c)).read()
    pins = re.split(r'\n\s*pin\("', t)[1:]
    co, su, ho = {}, {}, {}
    for p in pins:
        name = p[:p.index('"')]
        for m in re.finditer(r'timing\(\)\s*\{(.*?)\n      \}', p, re.S):
            b = m.group(1)
            vals = [float(v.split(",")[0]) for v in re.findall(r'values\("([^"]*)"\)', b)]
            if "rising_edge" in b and re.match(r"(uo_out|uio_out)", name):
                co[name] = (min(vals[0::2] or vals), max(vals[0::2] or vals))
            elif "setup_rising" in b:
                su[name] = max(vals)
            elif "hold_rising" in b:
                ho[name] = max(vals)
    outs = [n for n in co if re.match(r"uo_out\[[2-7]\]|uio_out", n)]
    ins = [n for n in su if re.match(r"ui_in|uio_in", n)]
    print("%-22s clk->pad (uo[2..7], uio[0..7]) %.3f..%.3f ns; input setup %.3f..%.3f ns, hold %.3f..%.3f ns" % (
        c, min(co[n][0] for n in outs), max(co[n][1] for n in outs),
        min(su[n] for n in ins), max(su[n] for n in ins), min(ho[n] for n in ins), max(ho[n] for n in ins)))
