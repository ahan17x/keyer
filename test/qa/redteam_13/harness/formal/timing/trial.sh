#!/bin/bash
# The per-program trial of docs/PROOFS.md (last section): two control
# programs and three programs of the catalogue, "no WAITD is reached late"
# on the frozen core. Programs are read from FWREF (default HEAD: fw/ of
# this checkout; the trial was first run on c622f4d, the same three files).
#   bash formal/timing/trial.sh            # k-induction only (about 2 min)
#   ONLY=kind,pdr,bmc TMO=300 bash formal/timing/trial.sh    # all three engines
#   PLAIN=1 bash formal/timing/trial.sh    # without the hand-written invariants
set -e
cd "$(dirname "$0")/../.."
FWREF=${FWREF:-HEAD}
ONLY=${ONLY:-kind}
T=$(mktemp -d)
for p in midi tca6408a microwire; do git show "$FWREF:fw/$p.s" > "$T/$p.s"; done
P="python3 formal/timing/prog.py"
inset() { v=$1; shift; e=""; for x in "$@"; do e="$e${e:+ || }$v == 9'd$x"; done; echo "$e"; }

# controls: period 4, WAITD 1 has 2 slots; the loop takes 2 (on time) or 3 (late)
$P formal/timing/ctl_ontime.s --periods 4 --k 24 --only kind
$P formal/timing/ctl_late.s --periods 4 --k 24 --only kind

# midi (29 words): the period is loaded next to its SETT; nothing else needed
$P "$T/midi.s" --periods 1920 --k 40 --only "$ONLY"

if [ -n "$PLAIN" ]; then
    $P "$T/tca6408a.s" --periods 150 --k 60 --only "$ONLY"
    $P "$T/microwire.s" --periods 60 --k 60 --only "$ONLY"
    exit 0
fi

# tca6408a (83 words): r7 holds the period from word 4 to the end of the
# code (loaded at words 2-3, used by the SETT at 0x13); thread 1 never runs
$P "$T/tca6408a.s" --periods 150 --k 40 --only "$ONLY" \
    --inv '!running[1]' \
    --inv "pc[0] < 9'd4 || pc[0] > 9'h052 || regs[7] == 16'd150"

# microwire (199 words): thread 1 never runs; LR is 0 or a return address;
# inside shift8 (0xA6-0xC6) and build (0x57-0x6C) it is one of their own
$P "$T/microwire.s" --periods 60 --k 40 --only "$ONLY" \
    --inv '!running[1]' \
    --inv "$(inset 'lr[0]' 0 9 16 21 22 26 27 40 41 69 72 80 85)" \
    --inv "pc[0] < 9'h0A6 || pc[0] > 9'h0C6 || $(inset 'lr[0]' 9 16 22 41 80 85)" \
    --inv "pc[0] < 9'h057 || pc[0] > 9'h06C || $(inset 'lr[0]' 21 40)"
