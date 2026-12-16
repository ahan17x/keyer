#!/usr/bin/env python3
"""Inputs for LibreLane's own `Magic.DRC` step on a finished run (D-086).
Runs where `librelane` imports (LibreLane's image, or a venv with
librelane==3.1.0rc1), as scripts/pdn_check_step.py does for pass 2.

  magic_step.py RUN_DIR OUT_DIR

reads the run's `*-magic-drc` step config, or `*-magic-streamout`'s when
the run has no Magic DRC step (every run has a Magic stream-out; BUGS 117),
keeps exactly the variables `Magic.DRC` takes (each missing one at its
default), and writes OUT_DIR/config.json and OUT_DIR/state_in.json, the
run's final state (its GDS is the KLayout stream-out the precheck reads).
Then

  python3 -m librelane.steps run --id Magic.DRC \
      -c OUT_DIR/config.json -i OUT_DIR/state_in.json -o OUT_DIR/step

and OUT_DIR/step/reports/drc.magic.rpt goes to scripts/magic_check.py.
It prints `DEF <path>` (the final DEF, for the macro boxes) and, when the
run had its own Magic step (before D-086), `EXPECT <n>`: that step's marker
count, which the new one must equal.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pdn_check_step import step_dirs  # noqa: E402
import magic_check  # noqa: E402


def make(run_dir, out_dir):
    from librelane.steps import Step
    drc = Step.factory.get("Magic.DRC")
    names = {v.name: v for v in drc.get_all_config_variables()}
    # The config comes from a Magic step of the run: an OpenROAD step's
    # config holds MAGICRC, MAGIC_TECH and MAGIC_PDK_SETUP as null, which
    # LibreLane refuses (BUGS 117). Magic.StreamOut runs in every run (with
    # or without RUN_MAGIC_DRC) and takes all three.
    sta = []
    for pattern in ("*-magic-drc", "*-magic-streamout"):
        sta = [d for d in step_dirs(run_dir, pattern) if os.path.exists(os.path.join(d, "config.json"))]
        if sta:
            break
    if not sta:
        raise SystemExit("no *-magic-drc or *-magic-streamout step with a config.json in %s" % run_dir)
    src = json.load(open(os.path.join(sta[-1], "config.json")))
    for key in ("MAGICRC", "MAGIC_TECH", "MAGIC_PDK_SETUP"):
        if not src.get(key):
            raise SystemExit("%s in %s is empty" % (key, sta[-1]))
    cfg = {k: v for k, v in src.items() if k in names}
    for name, var in names.items():
        if name not in cfg:
            cfg[name] = var.default if isinstance(var.default, (type(None), bool, int, float, str, list, dict)) else None
    cfg["meta"] = dict(src.get("meta", {}), step="Magic.DRC")
    last = [d for d in step_dirs(run_dir, "[0-9]*-*") if os.path.exists(os.path.join(d, "state_out.json"))][-1]
    state = json.load(open(os.path.join(last, "state_out.json")))
    for key in ("gds", "def"):
        if not state.get(key) or not os.path.exists(state[key]):
            raise SystemExit("the final state (%s) has no %s file" % (last, key))
    os.makedirs(out_dir, exist_ok=True)
    json.dump(cfg, open(os.path.join(out_dir, "config.json"), "w"), indent=1)
    json.dump(state, open(os.path.join(out_dir, "state_in.json"), "w"), indent=1)
    print("magic_step: %d variables from %s; state from %s; gds %s" % (
        len(cfg) - 1, os.path.basename(sta[-1]), os.path.basename(last), state["gds"]))
    print("DEF %s" % state["def"])
    old = step_dirs(run_dir, "*-magic-drc")
    if old and os.path.exists(os.path.join(old[-1], "reports", "drc.magic.rpt")):
        n = len(magic_check.parse_rpt(open(os.path.join(old[-1], "reports", "drc.magic.rpt")).read()))
        print("EXPECT %d" % n)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    make(*sys.argv[1:])
