"""review/p3/e_top2/statline.py STAT MODULE VARIANT: one line from a yosys `stat -liberty`
report: cells, flops (sg13cmos5l_dfrbp* / sdfrbp* / sdfbbp*), area in um^2."""
import re, sys
txt = open(sys.argv[1]).read()
cells = int(re.findall(r'^\s*(\d+)\s+[\d.E+]+\s+cells\s*$|Number of cells:\s+(\d+)', txt, re.M)[-1][0] or
            re.findall(r'Number of cells:\s+(\d+)', txt)[-1])
area = float(re.findall(r'Chip area for (?:top )?module.*?:\s*([\d.]+)', txt)[-1])
flops = 0
for n, t in re.findall(r'^\s*(\d+)\s+[\d.E+]*\s*(sg13cmos5l_\w+)\s*$', txt, re.M):
    if re.search(r'_s?df', t): flops += int(n)
print('%-14s %-7s cells %6d  flops %5d  area %11.2f um^2' % (sys.argv[2], sys.argv[3], cells, flops, area))
