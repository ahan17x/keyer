"""review/p1/flopdiff.py FLAT.json HIER.json
Which flops of the hierarchical netlist (every module synthesised alone) are not flops of
the flat one. A flop of the flat netlist carries, on its Q net, the names of every flop
that the flat optimisation merged into it (opt_merge), so:
  merged   = hierarchical flops that share a Q net with another one
  removed  = hierarchical flops whose name is on no flop's Q net (constant or unread)
Also writes the owner name of each flat flop (FLAT.flops: "name<TAB>merged names")."""
import sys, re, collections
from netlist import *
flat, hier = load(sys.argv[1]), load(sys.argv[2])
top = 'tt_um_ahan17x_keyer'
def walk(mod, prefix, out):
    M = Mod(hier, mod)
    for c in M.flops():
        q = M.cells[c]['connections']['Q'][0]
        out.append([prefix + n for n in M.allnames[q]])
    for c, v in M.cells.items():
        if v['type'] in hier['modules'] and not hier['modules'][v['type']].get('attributes', {}).get('blackbox'):
            walk(v['type'], prefix + c + '.', out)
hq = []; walk(top, '', hq)
hname = {}                                   # any alias -> canonical (first non-port-looking) name
for names in hq:
    canon = sorted(names, key=lambda n: (n.count('$'), len(n)))[0]
    for n in names: hname[n] = canon
F = Mod(flat, top)
owner, seen = {}, collections.defaultdict(list)
for c in F.flops():
    q = F.cells[c]['connections']['Q'][0]
    hs = sorted(set(hname[n] for n in F.allnames[q] if n in hname))
    owner[c] = hs[0] if hs else F.qname(c)
    for h in hs: seen[h].append(c)
canon = sorted(set(hname.values()))
removed = [h for h in canon if h not in seen]
merged = [(owner[c], [h for h in canon if seen.get(h) == [c] and h != owner[c]]) for c in owner]
merged = [(o, l) for o, l in merged if l]
nm = sum(len(l) for _, l in merged)
print('flops: flat %d, hierarchical %d; merged into another %d, removed %d, flat-only %d'
      % (len(owner), len(canon), nm, len(removed), sum(1 for c in owner if owner[c] not in hname.values())))
def grp(names):
    g = collections.Counter(re.sub(r'\[\d+\]$', '', n) for n in names)
    return ', '.join('%s x%d' % kv for kv in sorted(g.items()))
print('merged (kept <- duplicates):')
pairs = collections.Counter()
for o, l in merged:
    for h in l: pairs[(re.sub(r'\[\d+\]$', '', o), re.sub(r'\[\d+\]$', '', h))] += 1
for (o, h), n in sorted(pairs.items()): print('  %-34s <- %-34s %d' % (o, h, n))
print('removed:', grp(removed))
print('flat-only:', grp(owner[c] for c in owner if owner[c] not in hname.values()))
with open(sys.argv[1].replace('.json', '.flops'), 'w') as f:
    for c in sorted(owner, key=lambda c: owner[c]): f.write('%s\t%s\n' % (owner[c], c))
