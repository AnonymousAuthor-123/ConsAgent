"""Persistent guarded worker; provider credentials are never exposed to tools."""
import argparse,contextlib,hashlib,json,os,signal,sqlite3,subprocess,sys,time,uuid
from pathlib import Path

PROJECT=Path(os.environ.get('CONSAGENT_ROOT', str(Path(__file__).resolve().parents[2])))
ENGINE=PROJECT/'research/smt_workspace_engine_v1'
sys.path.insert(0,str(ENGINE/'kernel'))
from kernel import Kernel
from r1cs import read
from structural import polynomial
from persistent_native import invalidate
from process_limits import require_containment
from research_state import summarize,certified_known

def hashed(v):return hashlib.sha256(json.dumps(v,sort_keys=True).encode()).hexdigest()

class Worker:
    def __init__(self,case,raw):
        require_containment();self.case=Path(case).resolve();self.case.mkdir(parents=True,exist_ok=True)
        binding=self.case/'worker-identity.json'
        identity=dict(worker_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),raw_sha256=hashlib.sha256(Path(raw).read_bytes()).hexdigest(),engine=str(ENGINE))
        for module in ('opus_transport.py','research_state.py','workflow.py'):
            adapter=Path(__file__).parent/module
            if adapter.exists():identity[module+'_sha256']=hashlib.sha256(adapter.read_bytes()).hexdigest()
        if binding.exists():
            if json.loads(binding.read_text())!=identity:raise ValueError('worker or raw changed; resume refused')
        else:binding.write_text(json.dumps(identity,indent=2))
        self.scratch=self.case/'scratch';self.scratch.mkdir(exist_ok=True)
        self.k=Kernel(self.case/'private/state.sqlite')
        if not self.k.db.execute('SELECT 1 FROM identity').fetchone():self.k.initialize(raw,ENGINE/'native',PROJECT)
        elif self.k.identity()['raw_sha256']!=hashlib.sha256(Path(raw).read_bytes()).hexdigest():raise ValueError('resume raw identity mismatch')
        self.h,self.rows=read(self.k.identity()['raw'])
        self.journal=sqlite3.connect(self.case/'requests.sqlite')
        self.journal.execute('CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY,hash TEXT,candidate TEXT,response TEXT)');self.journal.commit()
        from workflow import Workflow
        self.workflow=Workflow(self)
        self.k.recover()
        if self.k.snapshot()['native_state'] is None:self.k.inspect()
    def compact(self,s=None):
        s=s or self.k.snapshot();known=certified_known(s)
        frontier=sorted({w for r in self.rows for side in r for w in side if w not in known})
        return dict(status=s['status'],state_hash=s['state_hash'],raw_sha256=s['identity']['raw_sha256'],header=self.h,deadline=s['identity']['deadline'],remaining_seconds=s['remaining_seconds'],revision=s['revision'],known_count=len(known),known_count_is_lower_bound=True,frontier=frontier[:80],frontier_total=len(frontier),open_outputs=[w for w in self.h['outputs'] if w not in known],facts=s['facts'],**summarize(s['proposals'],self.k.events()))
    def submit(self,q,rid):
        if set(q)-{'action','purpose','prediction'} or not q.get('purpose'):raise ValueError('action and purpose required')
        record=self.journal.execute('SELECT candidate FROM requests WHERE id=?',(rid,)).fetchone()
        c=record[0] if record else None
        s=self.k.snapshot()
        # Recover a proposal committed before the request journal recorded its ID.
        if c is None:
            matches=[p for p in s['proposals'] if p['hypothesis'].startswith('[request '+rid+'] ')]
            if matches:c=matches[0]['candidate']
        if c is None:
            if q['action']['target'] in certified_known(s):raise ValueError('target already certified; inspect other output dependencies')
            c=self.k.propose(dict(state_hash=s['state_hash'],dependencies=[f['id'] for f in s['facts']],hypothesis='[request '+rid+'] '+q['purpose'],prediction=q.get('prediction','Check original rows and propagate actual outputs'),action=q['action']))['candidate']
            with self.journal:self.journal.execute('UPDATE requests SET candidate=? WHERE id=?',(c,rid))
        s=self.k.verify(c)
        if s['status']=='NEEDS_ACTION' and next(p for p in s['proposals'] if p['candidate']==c)['status']=='ACCEPTED':s=self.k.inspect()
        p=next(p for p in s['proposals'] if p['candidate']==c)
        commits=[e for e in self.k.events() if e['kind']=='COMMIT' and e['candidate']==c]
        return dict(candidate=c,outcome=p['status'],evidence=p.get('evidence'),feedback=commits[-1].get('response') if commits else None,state=self.compact(s))
    def safe_path(self,name):
        p=Path(name)
        if str(p).startswith('/work/'):p=self.scratch/str(p)[6:]
        elif not p.is_absolute():p=self.scratch/p
        p=p.resolve()
        allowed=p.is_relative_to(self.scratch)
        if not allowed:
            for f in (self.case/'private').glob('*/bundle.json'):
                files=json.loads(f.read_text())
                if p==f or any(p==(f.parent/n).resolve() for n in files):allowed=True;break
        if not allowed:raise ValueError('only scratch and this run evidence are readable')
        return p
    def execute(self,name,q,rid):
        if name=='__controller_opus':
            from opus_transport import invoke
            return invoke(q['payload'],min(q['timeout'],max(1,self.k.snapshot()['remaining_seconds'])))
        if name=='advance':return self.workflow.advance()
        if name=='diagnose':return self.workflow.diagnose()
        if name=='compose_file':return self.workflow.queue(q,rid)
        if name=='status':
            s=self.k.snapshot();v=self.compact(s);known=certified_known(s)
            v['target_status']={str(w):('PROVED' if w in known else 'OPEN') for w in q.get('targets',[])}
            return v
        if name=='submit':return self.submit(q,rid)
        if name=='rows':return self.k.rows({'rows':q['ids']})
        if name=='inspect':
            target=q['target'];off=q.get('offset',0);limit=q.get('limit',20)
            if type(target)is not int or not 0<target<self.h['wires'] or off<0 or not 1<=limit<=100:raise ValueError('invalid inspection')
            s=self.k.snapshot();known=certified_known(s);ids=[i for i,r in enumerate(self.rows) if any(target in side for side in r)]
            return dict(target=target,target_known=target in known,support_rows=ids,total=len(ids),rows=[dict(id=i,A=self.rows[i][0],B=self.rows[i][1],C=self.rows[i][2],unknown=sorted({w for side in self.rows[i] for w in side}-known),polynomial=[dict(wires=m,coefficient=str(c)) for m,c in polynomial(self.rows[i]).items()]) for i in ids[off:off+limit]],attempts=[p for p in s['proposals'] if p['action']['target']==target])
        if name=='schema':
            text=(ENGINE/'kernel/structural.py').read_text();a=text.index('def validate_plan');b=text.index('\ndef check(',a)
            return dict(derive_validator=text[a:b],action_validator=(ENGINE/'kernel/ir.py').read_text(),trust='Native encoder, structural checker, solver and propagation are trusted implementations. No Lean certification.')
        if name=='artifact':
            p=self.safe_path(q['path']);off=q.get('offset',0);lim=q.get('limit',16000)
            if off<0 or not 1<=lim<=32000:raise ValueError('invalid page')
            data=p.read_text();return dict(path=str(p),text=data[off:off+lim],total=len(data),sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        if name=='submit_file':
            frozen=self.case/'private'/('batch-'+hashed(rid)+'.json')
            if not frozen.exists():
                content=self.safe_path(q['path']).read_text();json.loads(content)
                tmp=frozen.with_suffix('.tmp');tmp.write_text(content);tmp.replace(frozen)
            actions=json.loads(frozen.read_text())
            if not isinstance(actions,list):raise ValueError('candidate array required')
            if len(actions)>1 and all(x['action']['operation']=='derive' for x in actions):
                return self.workflow.queue(dict(path=q['path'],segment_size=8),rid+'-composed')
            results=[]
            for i,a in enumerate(actions):
                s=self.k.snapshot()
                if s['status']!='NEEDS_ACTION':break
                if a['action']['target'] in certified_known(s):
                    results.append(dict(index=i,skipped='already native known'));continue
                result=self.request(dict(id=rid+':'+str(i),name='submit',arguments=a))
                results.append(dict(index=i,**result))
                if not result['ok'] or result['value']['outcome']!='ACCEPTED':break
            return dict(results=results,state=self.compact())
        if name=='python':
            seconds=q.get('seconds',30)
            if seconds<=0:raise ValueError('positive seconds required')
            inp=self.case/'scratch_input';inp.mkdir(exist_ok=True)
            (inp/'rows.json').write_text(json.dumps(dict(header=self.h,rows=self.rows)))
            snapshot=self.k.snapshot()
            (inp/'state.json').write_text(json.dumps(dict(**snapshot['native_state'],certified_known=sorted(certified_known(snapshot)))))
            script=self.scratch/('script-'+uuid.uuid4().hex+'.py');script.write_text(q['code'])
            cmd=['bwrap','--unshare-all','--die-with-parent','--new-session','--proc','/proc','--dev','/dev','--tmpfs','/tmp']
            for p in ['/usr','/lib','/lib64','/bin']:
                if Path(p).exists():cmd+=['--ro-bind',p,p]
            cmd+=['--ro-bind',str(inp),'/input','--bind',str(self.scratch),'/work','--chdir','/work','--clearenv','--setenv','PATH','/usr/bin:/bin:/usr/local/bin','/usr/bin/python3','/work/'+script.name]
            out=self.scratch/(script.stem+'.stdout');err=self.scratch/(script.stem+'.stderr');start=time.monotonic()
            with out.open('w') as o,err.open('w') as e:
                p=subprocess.Popen(cmd,stdout=o,stderr=e,start_new_session=True)
                try:code=p.wait(timeout=min(seconds,max(1,self.k.snapshot()['remaining_seconds'])))
                except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait();code=124
                finally:
                    try:os.killpg(p.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
            return dict(exit_code=code,seconds=time.monotonic()-start,stdout=out.read_text()[-12000:],stderr=err.read_text()[-4000:],script=str(script),stdout_path=str(out),certified=False)
        raise ValueError('unsupported tool; only UNIQUE proof research is exposed')
    def request(self,req):
        rid=req['id'];fingerprint=hashed([req['name'],req['arguments']]);old=self.journal.execute('SELECT hash,response FROM requests WHERE id=?',(rid,)).fetchone()
        if old:
            if old[0]!=fingerprint:raise ValueError('request ID reused with different payload')
            if old[1]:return json.loads(old[1])
        else:
            with self.journal:self.journal.execute('INSERT INTO requests VALUES(?,?,NULL,NULL)',(rid,fingerprint))
        start=time.monotonic()
        try:result=dict(ok=True,value=self.execute(req['name'],req['arguments'],rid))
        except Exception as e:result=dict(ok=False,error=type(e).__name__,message=str(e))
        result['wall_seconds']=time.monotonic()-start
        with self.journal:self.journal.execute('UPDATE requests SET response=? WHERE id=?',(json.dumps(result),rid))
        return result

def main():
    a=argparse.ArgumentParser();a.add_argument('--case',required=True);a.add_argument('--raw',required=True);v=a.parse_args()
    case=Path(v.case);case.mkdir(parents=True,exist_ok=True)
    stdout=sys.stdout
    with (case/'worker.log').open('a',buffering=1) as log,contextlib.redirect_stdout(log):
        w=Worker(case,v.raw)
        try:
            for line in sys.stdin:
                try:
                    req=json.loads(line);result=w.request(req);result['id']=req['id']
                except Exception as e:result=dict(ok=False,error=type(e).__name__,message=str(e))
                print(json.dumps(result),file=stdout,flush=True)
        finally:invalidate(case/'private')

if __name__=='__main__':main()
