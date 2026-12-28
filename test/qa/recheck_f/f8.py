import json,subprocess,sys
st=[e for e in json.load(open('bld3.14/site/playground/catalogue.json')) if e['id']=='st7735'][0]
def eq(x): return st['source'].replace('\n','\n        .equ ZZ, %s\n'%x,1)
T={
 'paren199':'('*199+'1'+')'*199, 'paren99':'('*99+'1'+')'*99,
 'neg399':'-'*399+'1','inv399':'~'*399+'1','negsp':'- '*199+'1','not99':'not '*99+'1','add199':'1+'*199+'1',
 'lt199':'1<'*199+'1','brack':'['*199+']'*199,'lambda':'lambda:'*56+'1','call':'f('*130+'1'+')'*130,
 'subs':'a['*130+'1'+']'*130,'ifelse':'1if 1else '*39+'1','dict':'{1:'*99+'1'+'}'*99,
 'shift70':'1<<(1<<70)','shiftneg':'1<<-1','div0':'1/0','mod0':'1%0','big':'1<<99999999','await':'await '*66+'1',
 'mixed':'-(~'*99+'1'+')'*99,'dot':'a'+'.a'*199,'walrus':'(a:='*79+'1'+')'*79,'flt':'1e400','yield':'(yield '*49+'1'+')'*49,
 'shift33':'1<<(1<<33)','shift36':'1<<(1<<36)',
}
reqs=[];names=[]
for n,x in T.items():
    assert len(x)<=400,(n,len(x))
    names.append(n);reqs.append(dict(id='st7735',flip=False,source=eq(x)))
    open('typed_%s.s'%n,'w').write(eq(x))
names.append('AFTER');reqs.append(dict(id='flexray',flip=False))
which=sys.argv[1:] or names
ix=[i for i,n in enumerate(names) if n in which or n=='AFTER']
json.dump([reqs[i] for i in ix],open('req_f8.json','w'))
p=subprocess.run(['deno','run','-A','repo/tools/playground_pyodide.mjs','req_f8.json','bld3.14/site/playground'],capture_output=True,text=True)
if p.returncode: print('DIED',p.stderr[-900:]); sys.exit()
r=json.loads(p.stdout.strip().splitlines()[-1]); print(r['version'],r['python'])
for i,x in zip(ix,r['results']): print('PAGE',names[i], x.get('error','ok cycles=%s'%x.get('cycles'))[:170])
