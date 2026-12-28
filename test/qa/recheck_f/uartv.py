# F9/F10 for the uart entry: edited programs with the flip on, page verdict against the truth
import sys; sys.path.insert(0,'repo/tools')
import playground as p, re
u=p.entry('uart'); s=u['source']
A=s.replace("pop   r0 ","pop   r0\n        ldi   r0, 'A'\n        ; ",1)
def show(n,r): print('%-34s verdict=%-8s sent=%r clean=%r flippedline=%r recv=%r err=%s report=%s'%(n,r.get('verdict'),bytes(r['sent']),bytes(r['decoded_clean']),bytes(r['decoded_flipped']),bytes(r['received']),r['received_errors'],r['report'].splitlines()[-1][:70] if 1 else ''))
def go(n,**k):
    try: show(n,p.run_entry(u,**k))
    except Exception as e: print(n,'ERR',type(e).__name__,str(e)[:150])
go('allA noflip',source=A)
go('allA flip bit5',source=A,flip=True,flip_bit='5')
go('allA flip stop',source=A,flip=True,flip_bit='stop')
go('unedited start flip',flip=True,flip_bit='start')
go('unedited 0xFF start flip',flip=True,flip_bit='start',text='\xff\xff\xff')
go('allA start flip',source=A,flip=True,flip_bit='start')
print(s[:6000])
