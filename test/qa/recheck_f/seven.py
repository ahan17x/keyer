import sys,glob,json; sys.path.insert(0,'repo/tools'); sys.path.insert(0,'repo/tools/judges')
import bench_marathon as bm, bench_catalogue as bc
plan=json.load(open('repo/docs/bench_marathon.json')); rows=plan if isinstance(plan,list) else plan.get('rows',plan)
rows={r['id']:r for r in (rows if isinstance(rows,list) else [dict(v,id=k) for k,v in rows.items() if isinstance(v,dict)])}
D='repo/captures/bench_1225/fix_4_4_20261225/'; r=rows['seven_segment']; case=bm.case_of('seven_segment')
b,rate,mk,settle=bm.row_settings('seven_segment',r); print('rate',rate,'settle',settle)
for f in sorted(glob.glob(D+'seven_*.vcd.gz')):
    out=[]
    for s in (settle,None):
        try: bc.judge_csv(case,f,int(case['clk_hz']),dio=bm.DIO,rate_hz=rate,settle_ns=s); out.append('pass')
        except AssertionError as e: out.append('FAIL '+str(e)[:70].replace('\n',' '))
    print(f.split('/')[-1],'with rule:',out[0],'| without:',out[1])
r=rows['dsi']
try: print('dsi',bm.judge_row('dsi',r,D+'cat_dsi_mark_2337.vcd.gz'),'edges as the model')
except AssertionError as e: print('dsi FAIL',str(e)[:200])
