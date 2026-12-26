"""F16: evening.py's 8.2 and 8.3 pass whatever the display and the stick do.

    python3 test/qa/bench/rates_cannot_fail.py PATH_TO_A_FW_CHECKOUT

evening.py's run_8_2 and run_8_3 and bench_rates.py's own loops, with the
board replaced by one whose display NACKs every write, then by a viewer
who answers "n" every time. Writes captures/bench/oled_rate.json and
ws_margin.json in that checkout: use a copy.
SPDX-License-Identifier: Apache-2.0
"""
import sys,os; os.chdir(sys.argv[1]); sys.path.insert(0,"tools")
import evening as ev, bench_rates as brt
ev.build=lambda fs="keyer.fs":"x"; ev.board=lambda r:None; ev.port=lambda:"none"
class R:
    notes=[]
    def sh(self,*argv,env=None):
        res=MODE(argv[-1]); brt.save("oled_rate" if argv[-1]=="oled" else "ws_margin",50000000,"x",res); return 0,""
    def step(self,*a):pass
    say=step
brt.OUT_DIR=os.path.join(ev.ROOT,"captures","bench")
import keyerhost as kh
kh.run_sync=lambda c:c
def nack(what):
    brt.oled_once=lambda *a:[1]*10; brt.ws_once=lambda *a:1; brt.kh_run=lambda c:c
    return (brt.run_oled if what=="oled" else brt.run_ws)(None,50000000,lambda q:True,log=lambda t:None)
def no(what):
    brt.oled_once=lambda *a:[0]*10; brt.ws_once=lambda *a:0; brt.kh_run=lambda c:c
    return (brt.run_oled if what=="oled" else brt.run_ws)(None,50000000,lambda q:False,log=lambda t:None)
for nm,MODE in (("the display/stick never answers (NACK every write)",nack),("every step answered n",no)):
    for t,f in (("8.2",ev.run_8_2),("8.3",ev.run_8_3)):
        R.notes=[]; r=R(); print(t,nm,"->",f(r),r.notes)
