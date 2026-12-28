import sys; sys.path.insert(0,'SCRATCH/bench_check')
from lib import *; import glob
W='WORKTREES/fw/bench_results/'
def crc5(v,n=11):
    c=0x1f
    for i in range(n):
        b=(v>>i)&1; f=b^((c>>4)&1); c=((c<<1)&0x1f)^(0x05 if f else 0)
    c^=0x1f; return int(f'{c:05b}'[::-1],2)
def crc16(bs):
    c=0xffff
    for x in bs:
        c^=x
        for _ in range(8): c=(c>>1)^0xA001 if c&1 else c>>1
    return c^0xffff
N={0x9:'IN',0x1:'OUT',0xd:'SETUP',0x3:'DATA0',0xb:'DATA1',0x2:'ACK',0xa:'NAK',0x5:'SOF'}
BT=1e9/1.5e6
for p in sorted(glob.glob(W+'usb_keyboard.attempt1/*.csv.gz'))+[W+'usb_keyboard/usb_try01.csv.gz']:
    m,c,T,R=load(p); dp=line(c,R,9); dm=line(c,R,10); dt=40
    # state: J (LS idle) dm=1; K dp=1; SE0. drop single-sample SE0/SE1 glitches
    s=['0' if not a and not b else 'K' if a and not b else 'J' if b and not a else '1' for a,b in zip(dp,dm)]
    r=runs(s); 
    pk=[];i=0
    clean=[]
    for st_,l,v in r:
        if l<=3 and v in '01' and clean: continue   # transition skew
        if clean and clean[-1][2]==v: continue
        clean.append([st_,l,v])
    # packets: J idle ->K ... SE0 ->J
    cur=None;out=[]
    for k,(a,l,v) in enumerate(clean):
        if cur is None and v=='K' and k and clean[k-1][2]=='J': cur=[(a,v)]
        elif cur is not None:
            cur.append((a,v))
            if v=='0':
                se=a; jend=clean[k+1][0] if k+1<len(clean) else None
                bits=[];ones=0;L=len(cur)-1
                for q in range(L):
                    d=(cur[q+1][0]-cur[q][0])*dt; n=round(d/BT)
                    bits+=[0]+[1]*(n-1)
                # unstuff
                o=[];one=0;skip=False
                for b in bits:
                    if skip: skip=False; one=0; continue
                    o.append(b); one=one+1 if b else 0
                    if one==6: skip=True
                o=o[8:]; by=[sum(o[j+t]<<t for t in range(8)) for j in range(0,len(o)-7,8)]
                out.append((cur[0][0]*dt,se*dt,jend and jend*dt,by,(se-cur[0][0])*dt)); cur=None
    print('==',p[len(W):-7],m['Date Time'],'n packets',len(out)); prev=None
    for a,se,j,by,len_ in out[:3]:
        if not by: print('  ?'); continue
        pid=by[0]&15; nm=N.get(pid,hex(pid)); x=''
        if nm=='IN': v=by[1]|by[2]<<8; x='addr %d ep %d crc5 %02x ok %s'%(v&127,(v>>7)&15,v>>11,(v>>11)==crc5(v&0x7ff))
        if nm.startswith('DATA'): x=bytes(by[1:-2]).hex(' ')+' crc %04x ok %s'%(by[-2]|by[-1]<<8,crc16(by[1:-2])==(by[-2]|by[-1]<<8))
        nb=round(len_/BT)
        print('  ',nm,x,'gap from prev EOP(J) bits %.2f / (SE0 start) %.2f'%((a-prev[0])/BT,(a-prev[1])/BT) if prev else '','bit ns %.2f n %d'%(len_/nb,nb)); prev=(j,se)
