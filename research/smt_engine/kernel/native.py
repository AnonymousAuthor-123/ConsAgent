"""Native AST execution and independent query replay; no imported proof facts."""
import json,os,signal,subprocess,time
from pathlib import Path
from contextlib import contextmanager
from common import save,sha,remaining,files_manifest

def process_stamp(pid):
    try:return Path(f'/proc/{pid}/stat').read_text().split(') ',1)[1].split()[19]
    except FileNotFoundError:return None

def cleanup(job):
    record=Path(job)/'process.json'
    if record.exists():
        p=json.loads(record.read_text())
        if p['start_ticks'] is not None and process_stamp(p['pid'])==p['start_ticks']:
            try:os.killpg(p['pid'],signal.SIGKILL)
            except ProcessLookupError:pass

def command(identity,job,solver=None,original=False):
    from process_limits import require_containment
    require_containment()
    root=Path(identity['project']);rt=root/'tools/racket-root'
    env=os.environ.copy();env.update(PLTCOLLECTS=str(rt/'usr/share/racket/collects'),PLTCONFIGDIR=str(rt/'etc/racket'),SOLVER_PATH=solver or identity['solver'])
    env.pop('PICUS_QUERY_CONTROL',None)
    if not original:env['PICUS_QUERY_CONTROL']=str(job/'control')
    cmd=['timeout','--foreground','-k','2s',f'{max(.01,remaining(identity)):.3f}s',identity['racket'],'-A',os.environ.get('RACKET_USER_COLLECTS', str(Path.home()/'.local/share/racket')),'-G',env['PLTCONFIGDIR'],'picus.rkt','--solver','cvc5','--timeout','3000','--json',str(job/'native.jsonl'),identity['raw']]
    if original:
        cmd[cmd.index('--timeout')+1]='65000'
        cmd[-1:-1]=['--selector','first']
    return cmd,env,identity['original_tool'] if original else identity['tool']

def launch(identity,job,cmd,env,cwd,log):
    p=subprocess.Popen(cmd,cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    try:save(job/'process.json',{'pid':p.pid,'start_ticks':process_stamp(p.pid),'command':cmd,'cwd':cwd})
    except BaseException:
        os.killpg(p.pid,signal.SIGKILL);p.wait();raise
    return p

@contextmanager
def guarded_process(identity,job,cmd,env,cwd,log):
    # Block cancellation across spawn/receipt/handler installation; otherwise a
    # TERM immediately after Popen can orphan the new native process group.
    oldmask=signal.pthread_sigmask(signal.SIG_BLOCK,{signal.SIGTERM})
    previous=signal.getsignal(signal.SIGTERM);p=None
    def terminate(signum,frame):raise SystemExit(143)
    try:
        signal.signal(signal.SIGTERM,terminate)
        p=launch(identity,job,cmd,env,cwd,log)
        signal.pthread_sigmask(signal.SIG_SETMASK,oldmask)
        yield p
    finally:
        if p is not None:
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            p.wait(timeout=3)
        signal.signal(signal.SIGTERM,previous)
        signal.pthread_sigmask(signal.SIG_SETMASK,oldmask)

def audit_query(identity,query,backend,destination):
    audit_started=time.monotonic()
    text=query.read_text()
    if text.count('(check-sat)')!=1:raise ValueError('unsupported query replay structure')
    destination.write_text(text.replace('(get-model)',''))
    budget=min(30,remaining(identity))
    if budget<=0:raise TimeoutError('case deadline exhausted during audit')
    audit=destination.parent/(destination.name+'.process');audit.mkdir()
    cmd=[identity['solver'],f'--ff-solver={backend}',f'--tlimit={max(1,int(budget*1000))}',str(destination)]
    with (audit/'stdout.log').open('w') as log:
        with guarded_process(identity,audit,cmd,os.environ.copy(),str(audit),log) as p:
            code=p.wait(timeout=budget+1)
    stdout=(audit/'stdout.log').read_text()
    save(Path(str(destination)+'.receipt.json'),{'query_sha256':sha(query),'replay_sha256':sha(destination),'exit':code,'stdout':stdout,'stderr_merged':True,'audit_seconds':time.monotonic()-audit_started})
    if code!=0 or stdout.strip()!='unsat':raise ValueError('independent UNSAT replay failed')

def reference_run(identity,job,actions):
    job=Path(job);job.mkdir();ctl=job/'control';ctl.mkdir();(job/'audit').mkdir()
    save(job/'actions.json',actions);cmd,env,cwd=command(identity,job)
    sent=[];pending=None;idx=0;stopped=False
    with (job/'stdout.log').open('w') as log:
        with guarded_process(identity,job,cmd,env,cwd,log) as p:
            while p.poll() is None:
                if remaining(identity)<=0:cleanup(job);break
                for sf in sorted(ctl.glob('*.state.json'),key=lambda x:int(x.name.split('.')[0])):
                    req=sf.with_name(sf.name.replace('.state.','.request.'))
                    if req.exists():continue
                    st=json.loads(sf.read_text());pending=st
                    if st['outputs']!=identity['header']['outputs']:raise ValueError('native actual output boundary mismatch')
                    if idx<len(actions):
                        a=dict(actions[idx]);idx+=1
                        if a['target'] in st['known']:raise ValueError('replayed target not an outstanding native obligation')
                        a['budget_ms']=min(a['budget_ms'],max(1,int(remaining(identity)*1000)-100))
                        save(req,a);sent.append((sf,a))
                    else:save(req,{'operation':'stop'});stopped=True
                time.sleep(.02)
            code=p.wait(timeout=3)
    responses=[]
    for sf,a in sent:
        rp=sf.with_name(sf.name.replace('.state.','.response.'))
        if not rp.exists():raise ValueError('native action has no receipt')
        r=json.loads(rp.read_text());responses.append(r)
        if r.get('target')!=a['target'] or r.get('operation')!=a['operation']:raise ValueError('native receipt binding mismatch')
        if r.get('verdict')=='verified':
            if r.get('solver_status')!='unsat':raise ValueError('native accepted without UNSAT')
            sequence=sf.name.split('.')[0]
            if a['operation']=='derive':
                from structural import audit
                audit(identity,ctl/(sequence+'.structural.json'),a['proof'],sf)
            bounds=list(ctl.glob(sequence+'.bound*.smt2'))
            if len(bounds)!=len(a.get('intervals',[])):raise ValueError('missing native interval gate query')
            for n in range(len(a.get('intervals',[]))):
                bound=ctl/(sequence+f'.bound{n}.smt2')
                audit_query(identity,bound,a['backend'],job/'audit'/bound.name)
            query=sf.with_name(sf.name.replace('.state.json','.smt2'))
            audit_query(identity,query,a['backend'],job/'audit'/query.name)
            original=query.with_name(query.stem+'.original.smt2')
            if original.exists():audit_query(identity,original,a['backend'],job/'audit'/original.name)
    # Revalidate every auxiliary fact the native implementation actually admitted.
    # Failed gates use native fallback, and are not treated as accepted premises.
    auxiliary=[]
    for receipt in sorted(ctl.glob('*.receipt.json')):
        gate=json.loads(receipt.read_text())
        if 'admitted' not in gate:raise ValueError('unknown auxiliary receipt schema')
        query=Path(str(receipt)[:-len('.receipt.json')])
        if query.suffix!='.smt2':query=Path(str(query)+'.smt2')
        if not query.is_file():raise ValueError('missing auxiliary gate query')
        if gate['admitted']:
            if gate.get('status')!='unsat':raise ValueError('auxiliary fact admitted without UNSAT')
            audit_query(identity,query,'gb',job/'audit'/query.name)
        auxiliary.append(dict(query=query.name,receipt=receipt.name,admitted=gate['admitted'],status=gate.get('status')))
    save(job/'auxiliary-audit.json',auxiliary)
    # Prior actions must be reconstructed by the native gate, never imported.
    if any(r.get('verdict')!='verified' for r in responses[:-1]):raise ValueError('historical premise did not revalidate')
    loglines=[json.loads(x) for x in (job/'native.jsonl').read_text().splitlines()] if (job/'native.jsonl').exists() else []
    closure=code==8 and any(x.get('msg')=='The circuit is properly constrained' for x in loglines)
    if code not in (0,8,9):raise RuntimeError(f'native execution error {code}')
    if idx!=len(actions):raise ValueError('not all requested proof actions executed')
    result=dict(exit=code,closure=closure,responses=responses,pending=pending,stopped=stopped,raw_sha256=identity['raw_sha256'],output_wires=identity['header']['outputs'])
    save(job/'result.json',result);save(job/'bundle.json',files_manifest(job))
    return result

def counterexample(identity,job,witnesses):
    """Bind complete candidates to ORIGINAL Picus queries, return SAT only."""
    job=Path(job);job.mkdir();save(job/'witnesses.json',witnesses)
    settings={'solver':identity['solver'],'prime':identity['header']['prime'],'deadline':identity['deadline'],'outputs':identity['header']['outputs']}
    save(job/'settings.json',settings)
    wrapper=job/'candidate_solver.py'
    wrapper.write_text('''#!/usr/bin/env python3
import sys,json,subprocess,hashlib,time
from pathlib import Path
R=Path(__file__).resolve().parent;s=json.loads((R/'settings.json').read_text());text=Path(sys.argv[1]).read_text();p=int(s['prime'])
if not any('(assert (not (= x%d y%d)))'%(w,w) in text for w in s['outputs']):print('unknown');sys.exit(0)
key=hashlib.sha256(text.encode()).hexdigest();(R/(key+'.original.smt2')).write_text(text)
bindings=[]
for prefix,values in zip(('x','y'),json.loads((R/'witnesses.json').read_text())):
 for i,v in enumerate(values):bindings.append('(assert (= %s%d #f%dm%d))'%(prefix,i,int(v),p))
assert text.count('(check-sat)')==1
query=text.replace('(check-sat)','\\n'.join(bindings)+'\\n(check-sat)');q=R/(key+'.candidate.smt2');q.write_text(query)
budget=max(1,min(60000,int((s['deadline']-time.time())*1000)))
r=subprocess.run([s['solver'],'--produce-models','--check-models','--ff-solver=split','--no-ff-elim-disjunctive-bit','--tlimit='+str(budget),str(q)],capture_output=True,text=True,timeout=budget/1000+1)
ok=r.returncode==0 and r.stdout.startswith('sat\\n')
(R/(key+'.receipt.json')).write_text(json.dumps({'sat':ok,'exit':r.returncode,'original_sha256':key,'candidate_sha256':hashlib.sha256(query.encode()).hexdigest(),'stderr':r.stderr,'model_check':True}))
if ok:(R/(key+'.model.txt')).write_text(r.stdout);print(r.stdout,end='')
else:print('unknown')
''');wrapper.chmod(0o755)
    cmd,env,cwd=command(identity,job,str(wrapper),True)
    with (job/'stdout.log').open('w') as log:
        with guarded_process(identity,job,cmd,env,cwd,log) as p:
            code=p.wait(timeout=max(.01,remaining(identity))+3)
    receipts=[json.loads(x.read_text()) for x in job.glob('*.receipt.json')]
    result={'exit':code,'checked_sat':any(x['sat'] and x['exit']==0 for x in receipts),'raw_sha256':identity['raw_sha256']}
    if code!=9 or not result['checked_sat']:raise ValueError('original native full counterexample not accepted')
    save(job/'result.json',result);save(job/'bundle.json',files_manifest(job));return result

def run(identity,job,actions):
    from persistent_native import run as resident_run
    return resident_run(identity,job,actions)
