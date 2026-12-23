"""review/p1/statsum.py STAT: cells, flops and area from a yosys `stat -liberty` report
(the whole design; with a kept hierarchy also one line per module)."""
import re, sys
txt = open(sys.argv[1]).read()
blocks = re.split(r'\n=== (.*?) ===\n', txt)
def summ(body):
    cells = re.search(r'^\s*(\d+)\s+[\d.E+]+\s+cells$', body, re.M)
    flops = sum(int(n) for n in re.findall(r'^\s*(\d+)\s+[\d.E+]+\s+sg13cmos5l_s?df\w+$', body, re.M))
    macros = sum(int(n) for n in re.findall(r'^\s*(\d+)\s+-\s+RM_IHP\w+$', body, re.M))
    scope = sum(int(n) for n in re.findall(r'^\s*(\d+)\s+-\s+\$scopeinfo$', body, re.M))
    area = re.search(r"Chip area for (?:top )?module '.*?': ([\d.]+)", body)
    return (int(cells.group(1)) - macros - scope if cells else 0, flops, float(area.group(1)) if area else 0.0)
names, bodies = blocks[1::2], blocks[2::2]
d = dict(zip(names, bodies))
if 'design hierarchy' in d:
    for n in names:
        if n == 'design hierarchy': continue
        c, f, a = summ(d[n]); print('  %-34s %6d cells %5d flops %10.1f um^2' % (re.sub(r'\\NCORES.*', '', n.replace('$paramod\\', '')), c, f, a))
    c, f, a = summ(d['design hierarchy'])
else:
    c, f, a = summ(bodies[-1])
print('standard cells %d, flops %d, area %.1f um^2 (SRAM macros not counted)' % (c, f, a))
