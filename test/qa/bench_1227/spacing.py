import sys,glob,os; sys.path.insert(0,'SCRATCH/bench_check')
W='WORKTREES/fw/'
import subprocess
from lib import *
def q(p):
    meta=None; first=last=None; n=0; up=[];lowm=0; prev=None; fall=[]; hi9=0
    for l in op(p):
        if l[0]=='#':
            if 'Date' in l: meta=l.split(': ',1)[1].strip()
            continue
        if not (l[0].isdigit() or l[0]=='-'): continue
        f=l.rstrip().split(','); t=f[0]; a=f[6]; b=f[7]   # DIO15..: idx1=15 -> 10 is 6, 9 is 7
        if first is None: first=float(t)
        last=float(t); n+=1
        if b=='1': hi9+=1
        if prev is not None and a!=prev: (up if a=='1' else fall).append(float(t))
        prev=a
    return meta,first,last,n,up,fall,hi9
for k in (1,10,100):
    m,f,l,n,u,d,h=q(W+'bench_results/eth_spacing/ethport_spacing_%d.csv.gz'%k)
    print(k,m,n,f,l,'rise',u,'fall',d,'TX- hi',h,'per interval ms',u[0]*1e3/k,'ppm vs 960012/60MHz',((u[0]/k)/(960012/60e6)-1)*1e6)
D=W+'captures/bench_1225/8_17_20261227_191528/captures/wf/'
pe=None; stamps=set(); g=None
for i in range(54):
    m,f,l,n,u,d,h=q(D+'ethquiet_%d.csv'%i); stamps.add(m)
    ov=None if pe is None else round((pe-f)*1e6,2)
    if i in(0,1,2,52,53) or u or d or h: print(i,m,n,f*1e3,l*1e3,'overlap us',ov,'rises',u,'falls',d,'hi9',h)
    if ov is not None and ov<0: print('HOLE',i)
    pe=l
print('stamps',len(stamps))
