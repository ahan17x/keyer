import gzip,zlib,csv,statistics as st
def op(p): return gzip.open(p,'rt') if p.endswith('.gz') else open(p)
def load(p):
    """returns meta, header, times, rows(list of tuple of int)"""
    meta={};T=[];R=[];hdr=None
    for l in op(p):
        l=l.strip()
        if not l: continue
        if l[0]=='#':
            k,_,v=l[1:].partition(':'); meta[k]=v.strip(); continue
        f=l.split(',')
        if hdr is None: hdr=[x.strip().replace('  ',' ') for x in f]; continue
        T.append(float(f[0])); R.append(f[1:])
    col={h:i for i,h in enumerate(hdr[1:])}
    return meta,col,T,R
def line(col,R,n): i=col['DIO %d'%n]; return [int(r[i]) for r in R]
def runs(x):
    out=[];s=0
    for i in range(1,len(x)+1):
        if i==len(x) or x[i]!=x[s]: out.append((s,i-s,x[s])); s=i
    return out
def edges(x): return [(i,x[i]) for i in range(1,len(x)) if x[i]!=x[i-1]]
