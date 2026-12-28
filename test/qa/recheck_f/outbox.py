import sys,re,json,time; sys.path.insert(0,'repo/tools'); sys.path.insert(0,'repo/tools/judges')
import playground as p, proto_judge as pj, faults
print('sigrok',pj.sigrok_ready(), 'pytest', p.have_pytest())
cat=json.load(open('bld3.14/site/playground/catalogue.json'))
t=time.time()
for e in cat:
    s=e['source']; code=lambda l: l.split(';')[0]
    if e['id']=='uart' or e['cycles']>30000: continue
    L=s.split('\n'); n=0
    for i,l in enumerate(L):
        if re.search(r'\bpush\b',code(l),re.I): L[i]=re.sub(r'\bpush\s+\w+(\s*,\s*\w+)?','nop',l,count=1,flags=re.I); n+=1
    if not n: continue
    src='\n'.join(L)
    try: r=p.run_entry(e,source=src,flip=True)
    except Exception as x: print(e['id'],'ERR',str(x)[:100]); continue
    j=p.judge_typed(e,src) if r['clean_copy']=='same' else None
    print(e['id'],'pushes removed',n,'clean_copy',r['clean_copy'],'catalogue',e['outcome'],'judge:',j and (j[0],j[1][:160]))
    sys.stdout.flush()
    if time.time()-t>100: break
