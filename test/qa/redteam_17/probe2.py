import ast, sys, json
def first_fail(make, hi):
    lo_ok = 0
    for n in range(1, hi):
        try:
            ast.parse(make(n), mode="eval")
        except BaseException as e:
            return n, type(e).__name__, str(e)[:80]
    return None
sys.path.insert(0, "/keyer/tools") if sys.platform == "emscripten" else None
import keyerasm
def eval_fail(make, hi, step=1):
    for n in range(1, hi, step):
        try:
            keyerasm.eval_expr(make(n), {})
        except BaseException as e:
            return n, type(e).__name__, str(e)[:80]
    return None
r = dict(py=sys.version.split()[0],
  paren=first_fail(lambda n: "("*n+"1"+")"*n, 400),
  neg=first_fail(lambda n: "-"*n+"1", 6000),
  chain=eval_fail(lambda n: "1"+"+1"*n, 3000),
  inv=eval_fail(lambda n: "~"*n+"1", 3000),
  bigdec=eval_fail(lambda n: "1"+"0"*(4290+n)+"%7", 30),
  bigshift=eval_fail(lambda n: "(1<<20000)%7", 3),
)
json.dumps(r)
