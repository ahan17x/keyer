import sys; sys.path.insert(0,'SCRATCH/bench_check')
from i2c import vcd,i2c; import json
D='WORKTREES/fw/captures/bench_1225/rx/'
def spi(ev,mode,sck,mosi,miso,cs):
    cpol,cpha=mode>>1,mode&1; out=[];cur=None;p=None
    lead_rise=(cpol==0); samp_rise=(cpol==cpha)
    for t,s in ev:
        if p:
            if p[cs] and not s[cs]: cur=[[],[]]
            elif not p[cs] and s[cs] and cur: out.append(cur);cur=None
            elif cur is not None and p[sck]!=s[sck] and (s[sck]==1)==samp_rise: cur[0].append(p[mosi]);cur[1].append(p[miso])
        p=s
    f=lambda b:' '.join('%02X'%sum(x<<(7-i) for i,x in enumerate(b[j:j+8])) for j in range(0,len(b)-7,8))
    return [(f(a),f(b),len(a)) for a,b in out]
for sw in('sweep1_0141','sweep2_0202'):
    print('=====',sw); rows={}
    for l in open(D+sw+'/results.jsonl'):
        r=json.loads(l); rows[r['id']]=r
    print(len(rows),{k:v['result'] for k,v in rows.items() if v['result']!='pass'},'outbox!=model',[k for k,v in rows.items() if v['outbox']!=v['outbox_model']],'builds',{v['build'] for v in rows.values()})
    import re
    for k,v in rows.items():
        ev,h=vcd(D+sw+'/rx_%s.vcd.gz'%k)
        d=re.search(r'Date Time: (\S+ \S+)',h).group(1) if 'Date Time' in h else '?'
        inside=v['start'].replace('T',' ')<=d[:19]<=v['end'].replace('T',' ')
        if not inside: print('  OUTSIDE',k,d,v['start'],v['end'])
    for m in range(4):
        ev,h=vcd(D+sw+'/rx_spi_slave_mode%d.vcd.gz'%m)
        # find roles: which of 13,14,15 is SCK (most edges)
        cnt={d:sum(1 for (t,a),(u,b) in zip(ev,ev[1:]) if a[d]!=b[d]) for d in range(16)}
        act={d:c for d,c in cnt.items() if c}
        sck=max((13,14,15),key=lambda d:cnt[d]); cs=min((13,14,15),key=lambda d:cnt[d]); mosi=({13,14,15}-{sck,cs}).pop()
        r=[t for (t0,a),(t,b) in zip(ev,ev[1:]) if b[sck]!=a[sck] and b[sck]]; per=sorted(y-x for x,y in zip(r,r[1:]))[len(r)//2]
        print(' mode',m,'edges',act,'sck idle',ev[0][1][sck],'sck',sck,'cs',cs,'period',per,'ns', spi(ev,m,sck,mosi,0,cs),'outbox',rows['spi_slave_mode%d'%m]['outbox'])
    for k in('lm75','rtc8564','ds1307','pca9571','xfp'):
        ev,h=vcd(D+sw+'/rx_%s.vcd.gz'%k)
        a=i2c(ev,9,10)[0]; b=i2c(ev,10,9)[0]; t=max(a,b,key=lambda z:sum(len(x[1]) for x in z))
        print(' ',k,'scl9' if t is a else 'scl10',[' '.join('%02X%s'%(v,'n' if n else 'a') for v,n in x[1]) for x in t])
    ev,h=vcd(D+sw+'/rx_ds2408.vcd.gz'); e=[(t/1000,s[9]) for (t0,s0),(t,s) in zip(ev,ev[1:]) if s[9]!=s0[9]]
    lows=[(a,b-a) for (a,x),(b,y) in zip(e,e[1:]) if x==0]; print('  ds2408 lows us',len(lows),lows[-9:], 'pattern end est', lows[0][0]+0)
