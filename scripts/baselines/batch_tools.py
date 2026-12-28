import pathlib, subprocess, time, json, datetime, collections, os, sys
base=pathlib.Path(os.environ.get('CONSAGENT_ROOT', str(pathlib.Path(__file__).resolve().parents[2])))
tool=sys.argv[1]
repo=base/'repos'/('Picus' if tool=='picus' else 'zkFuzz')
data=base/'repos/ConsCS'
out=base/'results'/(tool+'-full-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
out.mkdir()
files=sorted((data/'benchmarks').rglob('*.r1cs'))
env=os.environ.copy()
r=base/'tools/racket-root'
env['PLTCOLLECTS']=str(r/'usr/share/racket/collects')
env['PLTCONFIGDIR']=str(r/'etc/racket')
(out/'config.json').write_text(json.dumps(dict(tool=tool,timeout=60,address_space_bytes=8589934592,cpu_seconds=55,seed=42,files=[str(p.relative_to(data)) for p in files]),indent=2))
settings=out/'mutation.json'
settings.write_text(json.dumps({'seed':42}))
rows=[]
for i,p in enumerate(files):
    stem=str(p.relative_to(data/'benchmarks')).replace('/','__')
    log=out/(stem+'.stdout')
    prefix=['timeout','-k','5s','60s','prlimit','--as=8589934592','--cpu=55','--','taskset','-c','1' if tool=='picus' else '2','nice','-n','10']
    if tool=='picus':
        cmd=prefix+[str(r/'usr/bin/racket'),'-G',env['PLTCONFIGDIR'],'picus.rkt','--solver','cvc5','--timeout','5000',str(p)]
    else:
        cmd=prefix+[str(repo/'target/release/zkfuzz'),str(p.with_suffix('.circom')),'--path_to_mutation_setting',str(settings)]
    start=time.monotonic()
    with log.open('w') as f: proc=subprocess.run(cmd,cwd=repo,env=env,stdout=f,stderr=subprocess.STDOUT)
    txt=log.read_text(errors='replace')
    status='UNCLASSIFIED'
    if proc.returncode==124: status='WALL_TIMEOUT'
    elif tool=='picus': status={8:'SAFE',9:'UNSAFE',0:'UNKNOWN'}.get(proc.returncode,'ERROR')
    elif proc.returncode!=0: status='ERROR'
    elif 'NOT SAFE' in txt: status='COUNTEREXAMPLE_REPORTED'
    elif 'No Counter Example Found' in txt: status='NO_COUNTEREXAMPLE_FOUND'
    row=dict(file=str(p.relative_to(data)),status=status,exit=proc.returncode,wall_seconds=round(time.monotonic()-start,3))
    rows.append(row)
    with (out/'results.jsonl').open('a') as f: f.write(json.dumps(row)+'\n')
    (out/'summary.json').write_text(json.dumps(dict(done=len(rows),total=len(files),counts=dict(collections.Counter(r['status'] for r in rows))),indent=2))
    print(i+1,len(files),row,flush=True)
(out/'COMPLETE').write_text('finished\n')

