# every entry's flip against docs/faults.md 6.3 (the fix's test runs two)
import sys,json; sys.path.insert(0,'repo/tools')
import playground as p, faults, os
cat=json.load(open('bld3.14/site/playground/catalogue.json'))
exec(open('repo/tools/test_quickstart.py').read().split('def faults_md_flips')[1].join(['def faults_md_flips','']).split('\ndef test_')[0], dict(re=__import__('re'),os=os,REPO='repo'),globals()) if 0 else None
sec=open('repo/docs/faults.md').read().split('\n### 6.3 ',1)[1].split('\n### ',1)[0]
rec={}
for ln in sec.splitlines():
    c=[x.strip() for x in ln.strip().strip('|').split('|')]
    if len(c)>=5 and c[0].startswith('`'): rec[c[0].strip('`')]=(c[2].strip('*'),c[4])
part,n=int(sys.argv[1]),int(sys.argv[2]); ok=bad=0
import time; t=time.time()
for e in [x for x in cat if x["id"] > "miller"][part::n]:
    if e['id']=='uart': continue
    if e['cycles']>60000: continue
    r=p.run_entry(e,flip=True); got=(e['outcome'],'%d + %d'%(r['flip']['start'],r['flip']['width']))
    if got==rec.get(e['id']): ok+=1
    else: bad+=1; print('DIFF',e['id'],e['clk_hz'],got,rec.get(e['id']))
    if time.time()-t>50: print('stopped at',e['id']); break
print('part',part,'ok',ok,'bad',bad)
