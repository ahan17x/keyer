import struct,sys,datetime,zlib
W='WORKTREES/fw/bench_results/'
for p in ['eth_port/eth_port.pcap','eth_port/eth60.pcap','eth60/eth60.pcap']:
    d=open(W+p,'rb').read(); mg=d[:4]; en='<' if mg in(b'\xd4\xc3\xb2\xa1',b'\x4d\x3c\xb2\xa1') else '>'
    ns=mg in(b'\x4d\x3c\xb2\xa1',); print('==',p,len(d),mg.hex(),'link',struct.unpack(en+'I',d[20:24])); o=24;prev=None
    while o<len(d):
        s,u,cl,ol=struct.unpack(en+'IIII',d[o:o+16]); f=d[o+16:o+16+cl]; o+=16+cl
        t=s+u/(1e9 if ns else 1e6); print(datetime.datetime.fromtimestamp(t),cl,ol,'d',None if prev is None else round(t-prev,3),f[:14].hex(' '),f[14:30],'zeros',f[30:60]==bytes(30),f[60:].hex(' ')); prev=t
