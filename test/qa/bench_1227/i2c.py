import sys; sys.path.insert(0,'SCRATCH/bench_check')
from lib import *
def vcd(p):
    """yield (t_ns, {dio:level}) at change times; pair decode by caller"""
    ts=1;ids={};cur={};ev=[];t=0
    U={'s':1e9,'ms':1e6,'us':1e3,'ns':1,'ps':1e-3}
    dump=False;head=''
    for l in op(p):
        l=l.rstrip()
        if l.startswith('$comment') and not head: head=l[:400]
        if l.startswith('$timescale'):
            a=l.replace('$timescale','').replace('$end','').split()
            import re; mm=re.match(r'(\d+)\s*(\w+)',' '.join(a)); ts=int(mm[1])*U[mm[2]]
        elif l.startswith('$var'):
            f=l.split(); ids[f[3]]=int(f[4].replace('dio',''))
        elif l.startswith('#') : t=int(l[1:])*ts; ev.append([t,None])
        elif l and l[0] in '01' and l[1:] in ids and ev:
            cur[ids[l[1:]]]=int(l[0]); ev[-1][1]=dict(cur)
    return [e for e in ev if e[1]],head
def i2c(ev,scl,sda):
    """transfers: list of (tstart,[(byte,ack)],tstop)"""
    out=[];cur=None;bits=[];p=None
    for t,s in ev:
        c,d=s[scl],s[sda]
        if p:
            pc,pd=p
            if pc and c and pd and not d:   # START
                if cur and cur[1]: out.append((cur[0],cur[1],None,'Sr'))
                cur=[t,[]];bits=[]
            elif pc and c and d and not pd and cur is not None:
                out.append((cur[0],cur[1],t,'P')); cur=None;bits=[]
            elif not pc and c and cur is not None:
                bits.append(d)
                if len(bits)==9:
                    cur[1].append((sum(b<<(7-i) for i,b in enumerate(bits[:8])),bits[8]));bits=[]
        p=(c,d)
    return out,cur,bits
if __name__=='__main__':
    D='WORKTREES/fw/captures/bench_1225/'
    X={}
    for n,p in (('fail',D+'8_4_20261226_164443/captures/wf/replay_rec.vcd.gz'),('rec',D+'8_4_20261226_181342/captures/wf/replay_rec.vcd.gz'),('rep',D+'8_4_20261226_181342/captures/wf/replay_rep.vcd.gz')):
        ev,h=vcd(p); tr,cur,b=i2c(ev,3,4); X[n]=tr
        r=[t for (t,s),(t0,s0) in zip(ev[1:],ev) if s[3] and not s0[3]]
        gaps=sorted(((b_-a)/1e6,i) for i,(a,b_) in enumerate(zip(r,r[1:])))[-2:]
        print(n,h.split('Date Time')[-1][:180]); print('  events',len(ev),'transfers',len(tr),'open',cur is not None,'SCL rises',len(r),'span s',(ev[-1][0]-ev[0][0])/1e9,'gaps',gaps)
        nack=[(i,j) for i,x in enumerate(tr) for j,(v,a) in enumerate(x[1]) if a]; print('  nacks',nack[:5],'addr',{x[1][0][0] for x in tr if x[1]},'lens',{len(x[1]) for x in tr})
        if tr: print('  first at s',tr[0][0]/1e9,'last stop',(tr[-1][2] or 0)/1e9)
    print('rec==rep bytes',[x[1] for x in X['rec']]==[x[1] for x in X['rep']])
    print([bytes(v for v,a in x[1]).hex() for x in X['rec'][:4]], [bytes(v for v,a in x[1]).hex() for x in X['fail']])
    data=b''.join(bytes(v for v,a in x[1][2:]) for x in X['rec'] if x[1][1][0]==0x40); print('data bytes',len(data))
    for page in range(len(data)//128):
        row=data[page*128:page*128+128]
        if any(row):
            print('page',page)
            for b in range(8): print(''.join('#' if (v>>b)&1 else ' ' for v in row))
