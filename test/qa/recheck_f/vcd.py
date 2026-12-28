import gzip,sys,re
def read(f):
    op=gzip.open if f.endswith('.gz') else open
    names={};ev={};t=0;scale=1.0
    for ln in op(f,'rt'):
        ln=ln.strip()
        if ln.startswith('$timescale'): m=re.search(r'(\d+)\s*(\w+)',ln); scale=int(m[1])*dict(ps=1e-3,ns=1,us=1e3)[m[2]]
        elif ln.startswith('$var'): p=ln.split(); names[p[3]]=p[4]; ev[p[4]]=[]
        elif ln.startswith('#'): t=int(ln[1:])*scale
        elif ln and ln[0] in '01' and ln[1:] in names: ev[names[ln[1:]]].append((t,int(ln[0])))
    return ev,scale
