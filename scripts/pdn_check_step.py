#!/usr/bin/env python3
"""Pass 2's inputs for LibreLane's own `OpenROAD.IRDropReport` step
(scripts/pdn_check.py, D-067). Runs where `librelane` imports (LibreLane's
image, or a venv with librelane==3.1.0rc1).

  pdn_check_step.py RUN_DIR ODB OUT_DIR

reads the run's `*-openroad-stapostpnr` step (the last full OpenROAD step
the run always has), keeps exactly the variables `OpenROAD.IRDropReport`
takes (with each missing one at its default), and writes OUT_DIR/config.json
and OUT_DIR/state_in.json: the final state of the run with its ODB replaced
by ODB. Then

  python3 -m librelane.steps run --id OpenROAD.IRDropReport \
      -c OUT_DIR/config.json -i OUT_DIR/state_in.json -o OUT_DIR/step
"""
import glob
import json
import os
import sys


def step_dirs(run_dir, pattern):
    return sorted(glob.glob(os.path.join(run_dir, pattern)),
                  key=lambda p: int(os.path.basename(p).split("-")[0]))


def make(run_dir, odb, out_dir):
    from librelane.steps import Step
    ir = Step.factory.get("OpenROAD.IRDropReport")
    names = {v.name: v for v in ir.get_all_config_variables()}
    sta = step_dirs(run_dir, "*-openroad-stapostpnr")
    if not sta:
        raise SystemExit("no *-openroad-stapostpnr step in %s" % run_dir)
    src = json.load(open(os.path.join(sta[-1], "config.json")))
    cfg = {k: v for k, v in src.items() if k in names}
    for name, var in names.items():
        if name not in cfg:
            cfg[name] = var.default if isinstance(var.default, (type(None), bool, int, float, str, list, dict)) else None
    cfg["meta"] = dict(src.get("meta", {}), step="OpenROAD.IRDropReport")
    # the final state: the state_out of the last step that wrote one
    last = [d for d in step_dirs(run_dir, "[0-9]*-*") if os.path.exists(os.path.join(d, "state_out.json"))][-1]
    state = json.load(open(os.path.join(last, "state_out.json")))
    for key in ("odb", "spef"):
        if not state.get(key):
            raise SystemExit("the final state (%s) has no %s" % (last, key))
    state["odb"] = os.path.abspath(odb)
    os.makedirs(out_dir, exist_ok=True)
    json.dump(cfg, open(os.path.join(out_dir, "config.json"), "w"), indent=1)
    json.dump(state, open(os.path.join(out_dir, "state_in.json"), "w"), indent=1)
    print("pdn_check_step: %d variables from %s; state from %s; odb %s" % (len(cfg) - 1, os.path.basename(sta[-1]),
                                                                          os.path.basename(last), state["odb"]))
    return cfg, state


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    make(*sys.argv[1:])
