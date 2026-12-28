import sys; sys.path.insert(0,'SCRATCH/bench_check')
from lib import *
W='WORKTREES/fw/bench_results/'
m,c,T,R=load(W+'eth60/eth60_buf.csv.gz'); x=line(c,R,5); e=[i for i,v in edges(x)]
mids=[e[1]]
for i in e[2:]:
    if 7.5<=i-mids[-1]<=12.5: mids.append(i)
from collections import Counter
print(Counter(b-a for a,b in zip(mids,mids[1:])),[ (k,b-a) for k,(a,b) in enumerate(zip(mids,mids[1:])) if b-a!=10][:20]); off=[i-mids[0]-10*k for k,i in enumerate(mids)]; print(Counter(off)); print([ (k,o) for k,o in enumerate(off) if k and o!=off[k-1]][:40])
