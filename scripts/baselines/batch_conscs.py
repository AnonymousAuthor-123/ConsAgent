import os
import pathlib, subprocess, time, json, datetime, collections
base=pathlib.Path(os.environ.get('CONSAGENT_ROOT', str(pathlib.Path(__file__).resolve().parents[2])))
repo=base/'repos/ConsCS'
out=base/'results'/('full-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
out.mkdir()
files=sorted((repo/'benchmarks').rglob('*.r1cs'))
(out/'manifest.json').write_text(json.dumps([str(p.relative_to(repo)) for p in files],indent=2))
rows=[]
for i,p in enumerate(files):
    stem=str(p.relative_to(repo/'benchmarks')).replace('/','__')
    log=out/(stem+'.result.log')
    cmd=['timeout','-k','5s','60s','prlimit','--as=8589934592','--cpu=55','--','taskset','-c','0','nice','-n','10',str(base/'venv/bin/python'),'analyze_circuit.py',str(p),str(log),str(out/(stem+'.contributions.log')),'111','4']
    start=time.monotonic()
    with (out/(stem+'.stdout')).open('w') as f:
        proc=subprocess.run(cmd,cwd=repo,stdout=f,stderr=subprocess.STDOUT)
    status='ERROR'
    if proc.returncode==124: status='WALL_TIMEOUT'
    elif log.exists():
        for line in log.read_text().splitlines():
            if line.startswith('** result:'): status=line.split(':',1)[1].strip()
    row=dict(file=str(p.relative_to(repo)),status=status,exit=proc.returncode,wall_seconds=round(time.monotonic()-start,3))
    rows.append(row)
    with (out/'results.jsonl').open('a') as f: f.write(json.dumps(row)+'\n')
    (out/'summary.json').write_text(json.dumps(dict(done=len(rows),total=len(files),counts=dict(collections.Counter(r['status'] for r in rows))),indent=2))
    print(i+1,len(files),row,flush=True)
(out/'COMPLETE').write_text('finished\n')
