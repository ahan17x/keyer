import sys,csv,glob
for f in sorted(sys.argv[1:]):
    rows=[r for r in csv.reader(open(f)) if r and not r[0].startswith('#')]
    print(f.split('/')[-1],rows[0][:6],len(rows))
