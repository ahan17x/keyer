import sys; sys.path.insert(0,'SCRATCH/bench_check')
from i2c import vcd; from rx import spi,D
import gzip,json,re
for sw in('sweep1_0141','sweep2_0202'):
    bad=[]
    for l in open(D+sw+'/results.jsonl'):
        v=json.loads(l); h=gzip.open(D+sw+'/rx_%s.vcd.gz'%v['id'],'rt').read(1500)
        d=re.search(r'Date Time: (\S+ \S+?)"',h).group(1); ok=v['start'].replace('T',' ')<=d[:19]<=v['end'].replace('T',' ')
        if not ok: bad.append((v['id'],d,v['start'],v['end']))
    print(sw,'recordings outside their row window:',bad)
    for m in range(4):
        ev,h=vcd(D+sw+'/rx_spi_slave_mode%d.vcd.gz'%m); print(m,spi(ev,m,13,14,5,15))
