import sys,re,json; sys.path.insert(0,'repo/tools')
import playground as p
cat=json.load(open('bld3.14/site/playground/catalogue.json'))
print('entries',len(cat),'with push:',[e['id'] for e in cat if re.search(r'^\s*(\w+:)?\s*push\b',re.sub(r';.*','',e['source']),re.M|re.I)])
u=[e for e in cat if e['id']=='uart'][0]; s=u['source']
low=s.replace('ldih  r0, 0xFF ','ldih  r0, 0xFE ',1).replace('ldi   r2, 10 ','ldi   r2, 12 ',1)
k=s.replace("pop   r0 ","pop   r0\n        cmpi  r0, 'K'\n        bne   notk\n        ldi   r0, 'k'\nnotk:   ; ",1)
A=s.replace("pop   r0 ","pop   r0\n        ldi   r0, 'A'\n        ; ",1)
open('uart_lowstop.s','w').write(low); open('uart_k.s','w').write(k); open('uart_A.s','w').write(A)
assert low!=s and k!=s
