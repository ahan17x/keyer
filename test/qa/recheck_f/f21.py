import re,collections,subprocess
b=open('docs/bench_1225.md').read(); B=open('docs/BENCH.md').read()
logs=sorted(set(re.findall(r'captures/bench_1225/([\w.-]+?\.log(?:\.gz)?)',b)))
inB=collections.Counter(re.findall(r'log `captures/bench_1225/([\w.-]+?\.log(?:\.gz)?)`',B))
anyB=set(re.findall(r'bench_1225/([\w.-]+?\.log(?:\.gz)?)',B))
git=set(x.split('/')[-1] for x in subprocess.check_output(['git','ls-files','captures/bench_1225'],text=True).split() if x.count('/')==2 and '.log' in x)
print('page logs',len(logs),'missing in BENCH',[l for l in logs if l not in anyB]); print('dups in BENCH',{k:v for k,v in inB.items() if v>1})
print('logs in git without page row',sorted(git-set(logs))); print('dead',sorted(set(logs)-git)); print('BENCH logs not in git',sorted(anyB-git))
