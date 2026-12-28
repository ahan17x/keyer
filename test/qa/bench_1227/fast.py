import sys; sys.path.insert(0,'SCRATCH/bench_check')
from lib import *; from i2c import i2c
F='WORKTREES/fw/'
for p in ['bench_results/i2c400/i2c400_buf.csv.gz']+['captures/bench_1225/i2c400_trials/trial%d/i2c400_buf.csv.gz'%k for k in(2,1,3)]:
    m,c,T,R=load(F+p); scl=line(c,R,3); sda=line(c,R,4); dt=40
    ev=[(i*dt,{3:a,4:b}) for i,(a,b) in enumerate(zip(scl,sda)) if i==0 or (a,b)!=(scl[i-1],sda[i-1])]
    tr,cur,b=i2c(ev,3,4); rs=[i for i,v in edges(scl) if v]; per=[(q-p_)*dt for p_,q in zip(rs,rs[1:])]
    hi=[l*dt for s,l,v in runs(scl)[1:-1] if v]; lo=[l*dt for s,l,v in runs(scl)[1:-1] if not v]
    sh=[x for x in per if x<4000]
    from collections import Counter
    print(p.split('/')[-2],m['Date Time'],'uio4,uio5(DIO9,10) levels',set(line(c,R,9)),set(line(c,R,10)),'n per',len(per),'median',st.median(sh),'kHz',1e6/st.median(sh),'mean',st.mean(sh),Counter(sh).most_common(6),'min hi',min(hi),'min lo',min(lo),'long',[x for x in per if x>=4000][:3])
    print('   transfers',[(x[0],[hex(v) for v,a in x[1]]) for x in tr],'open',cur and [('%02x'%v,a) for v,a in cur[1]])
