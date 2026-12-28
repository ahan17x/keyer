import sys; sys.path.insert(0,'SCRATCH/bench_check')
from lib import *
W='WORKTREES/fw/bench_results/'
def frame(p,dp,dm=None):
    m,c,T,R=load(p); x=line(c,R,dp); dt=(T[-1]-T[0])/(len(T)-1)*1e9
    print('==',p[len(W):],m['Date Time'],len(x),'samples dt',round(dt,4),'ns')
    r=runs(x); print(' TXP runs',len(r),'first',r[:3],'last',r[-2:])
    # manchester: start at first rise; preamble begins with '1' bit?  bit = half before/after mid edge
    e=[i for i,v in edges(x)]
    # find frame: first rise to last fall
    # mid-bit edges: greedy from the first edge pair; try both phases
    best=None
    for start in (0,1):
        mids=[e[start]]; ok=True
        for i in e[start+1:]:
            d=(i-mids[-1])*dt
            if 75<=d<=125: mids.append(i)
            elif d>125: ok=False; break
        bits=[1 if x[i]==1 else 0 for i in mids]
        s=''.join(map(str,bits)); k=s.find('10101011')
        print(' phase',start,'mids',len(mids),'broke',not ok,'sfd at',k)
        if k>=0:
            d=bits[k+8:]; by=[sum(d[j+b]<<b for b in range(8)) for j in range(0,len(d)-7,8)]
            if len(by)>=60 and (best is None): best=(by,mids,k,bits)
    by,mids,k,bits=best
    print(' bytes after SFD',len(by),'leftover bits',(len(bits)-k-8)%8,'bits before SFD end',k+8,'total mids',len(mids))
    F=bytes(by[:64]); print(' ',F.hex(' ')); print('  payload',F[14:30]); 
    crc=zlib.crc32(F[:60]).to_bytes(4,'little'); print('  FCS on wire',F[60:64].hex(' '),'crc32',crc.hex(' '),crc==F[60:64])
    # least squares bit time
    n=len(mids); X=range(n); mx=(n-1)/2; my=sum(mids)/n
    b=sum((i-mx)*(m_-my) for i,m_ in zip(X,mids))/sum((i-mx)**2 for i in X); a=my-b*mx
    print('  LSQ bit time ns',b*dt,'max dev ns',max(abs(m_-(a+b*i)) for i,m_ in zip(X,mids))*dt,'end-to-end',(mids[-1]-mids[0])/(n-1)*dt)
    # start of idle
    lastrise=[i for i,v in edges(x) if v==1][-1]; lastfall=[i for i,v in edges(x) if v==0][-1]
    print('  last rise->fall ns',(lastfall-lastrise)*dt,'last mid',mids[-1],'last rise',lastrise)
    if dm is not None:
        y=line(c,R,dm); ry=runs(y); fr=[i for i,v in edges(y)]
        s,en=fr[0],fr[-1]
        same=sum(1 for i in range(s,en) if x[i]==y[i]); print('  TX- edges',len(fr),'frame span us',(en-s)*dt/1000,'samples equal inside',same,'TX- span',fr[0],fr[-1],'TX+ first/last edge',e[0],e[-1])
frame(W+'eth60/eth60_buf.csv.gz',5)
frame(W+'eth_port/ethport_frame.csv.gz',10,9)
for p in ['eth_port/ethport_pulse.csv.gz']:
    m,c,T,R=load(W+p); print('==',p,m['Date Time'],[(s,l*10,'ns') for s,l,v in runs(line(c,R,10)) if v],'TX- highs',sum(line(c,R,9)))
