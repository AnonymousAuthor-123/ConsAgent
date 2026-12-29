import os
"""Evidence-checked durable reducer; all proof acceptance stays in this host service."""
import argparse,fcntl,json,os,sqlite3,sys,time,uuid
from pathlib import Path
from contextlib import contextmanager
import native,r1cs,ir
from common import canonical,digest,sha,save,boot,remaining,tool_manifest,files_manifest

class Kernel:
    def __init__(self,path):
        self.path=Path(path).resolve();self.path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.path,timeout=10)
        self.db.execute('PRAGMA journal_mode=WAL');self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS identity(id INTEGER PRIMARY KEY CHECK(id=1),body TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,previous TEXT,body TEXT,hash TEXT UNIQUE)');self.db.commit()
    @contextmanager
    def lock(self):
        with Path(str(self.path)+'.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:yield
            finally:fcntl.flock(lock,fcntl.LOCK_UN)
    def identity(self):
        row=self.db.execute('SELECT body FROM identity').fetchone()
        if not row:raise ValueError('host initialization required')
        return json.loads(row[0])
    def events(self):
        previous='0'*64;result=[]
        for seq,prev,body,h in self.db.execute('SELECT seq,previous,body,hash FROM events ORDER BY seq'):
            if seq!=len(result)+1 or prev!=previous or digest({'seq':seq,'previous':prev,'body':json.loads(body)})!=h:raise ValueError('event chain corrupted')
            result.append(dict(seq=seq,hash=h,**json.loads(body)));previous=h
        return result
    def append(self,kind,**fields):
        events=self.events();seq=len(events)+1;prev=events[-1]['hash'] if events else '0'*64
        body=dict(kind=kind,time=time.time(),**fields);h=digest({'seq':seq,'previous':prev,'body':body})
        with self.db:self.db.execute('INSERT INTO events VALUES(?,?,?,?)',(seq,prev,canonical(body),h))
        return seq
    def identity_check(self,identity):
        events=self.events()
        if not events or events[0].get('identity_hash')!=digest(identity):raise ValueError('run identity changed')
        if sha(identity['raw'])!=identity['raw_sha256']:raise ValueError('original input identity changed')
        for key in ('tool','original_tool'):
            if tool_manifest(identity[key])!=identity[key+'_manifest']:raise ValueError('native tool identity changed')
        for path,h in identity['runtime'].items():
            if sha(path)!=h:raise ValueError('runtime/checker identity changed')
    def evidence_check(self,ref):
        path=Path(ref['bundle'])
        if sha(path)!=ref['sha256']:raise ValueError('evidence manifest changed')
        for name,h in json.loads(path.read_text()).items():
            p=(path.parent/name).resolve()
            if not p.is_relative_to(path.parent.resolve()) or sha(p)!=h:raise ValueError('evidence artifact changed')
    def reference(self,job):return dict(bundle=str(job/'bundle.json'),sha256=sha(job/'bundle.json'))
    def rows(self,request):
        s=self.snapshot()
        if set(request)!={'rows'} or not isinstance(request['rows'],list):raise ValueError('invalid row inspection request')
        header,rows=r1cs.read(s['identity']['raw'])
        if any(type(i)is not int or not 0<=i<len(rows) for i in request['rows']):raise ValueError('invalid original row')
        return dict(raw_sha256=s['identity']['raw_sha256'],header=header,state_hash=s['state_hash'],rows=[dict(id=i,A=rows[i][0],B=rows[i][1],C=rows[i][2]) for i in request['rows']])
    def snapshot(self):
        ident=self.identity();self.identity_check(ident);events=self.events();facts=[];proposals={};state=None;terminal=None
        for e in events:
            if 'evidence' in e:self.evidence_check(e['evidence'])
            if e['kind']=='CANDIDATE':proposals[e['candidate']]=dict(e,status='CANDIDATE')
            if e['kind']=='CHECKING':proposals[e['candidate']]['status']='CHECKING'
            if e['kind']=='CANDIDATE_REJECTED':proposals[e['candidate']]['status']='REJECTED'
            if e['kind']=='COMMIT':
                p=proposals[e['candidate']];p['status']=e['outcome'];p['evidence']=e['evidence']
                if e['outcome']=='ACCEPTED':facts.append(dict(id=e['candidate'],target=p['action']['target'],evidence=e['evidence']))
            if e.get('native_state') is not None:state=e['native_state']
            if e.get('closure') is True:terminal='UNIQUE'
            if e['kind']=='COUNTEREXAMPLE':terminal='NONUNIQUE'
        known=set(state['known']) if state else {0,*ident['header']['inputs']}
        known.update(f['target'] for f in facts)
        obligations=[]
        targets=set(ident['header']['outputs'])|{p['action']['target'] for p in proposals.values()}
        for target in sorted(targets):
            proved=(terminal=='UNIQUE' and target in ident['header']['outputs']) or target in known
            obligations.append(ir.Obligation(f'unique:{target}','OUTPUT_UNIQUENESS' if target in ident['header']['outputs'] else 'LOCAL_UNIQUENESS',ident['raw_sha256'],target,'PROVED' if proved else 'OPEN').json())
        head=events[-1]['hash'] if events else '0'*64
        return dict(identity=ident,state_hash=digest({'identity':ident,'head':head}),revision=len(events),status=terminal or ('BUDGET_EXHAUSTED' if remaining(ident)<=0 else 'NEEDS_ACTION'),remaining_seconds=remaining(ident),obligations=obligations,facts=facts,proposals=list(proposals.values()),native_state=state,history=events[-20:])
    def initialize(self,raw,tool,project):
        from process_limits import require_containment
        require_containment()
        with self.lock():
            if self.db.execute('SELECT 1 FROM identity').fetchone():raise ValueError('already initialized; deadline cannot reset')
            raw=Path(raw).resolve();tool=Path(tool).resolve();project=Path(project).resolve();header,_=r1cs.read(raw)
            original=Path(os.environ.get('PICUS_REPO', str(project/'repos/Picus')));racket=Path(os.environ.get('RACKET_BIN', str(project/'tools/racket-root/usr/bin/racket')));solver=Path(os.environ.get('CVC5', 'cvc5'))
            ident=dict(schema='proof-obligation-ir/v1',raw=str(raw),raw_sha256=sha(raw),header=header,tool=str(tool),original_tool=str(original),tool_manifest=tool_manifest(tool),original_tool_manifest=tool_manifest(original),project=str(project),racket=str(racket),solver=str(solver),runtime={str(p):sha(p) for p in [racket,solver,Path(sys.executable).resolve(),*Path(__file__).parent.glob('*.py')]},started=time.time(),deadline=time.time()+1800,boot_id=boot(),monotonic_deadline=time.monotonic()+1800)
            host=Path(__file__).resolve().parent.parent
            ident['runtime'].update({str(p):sha(p) for pattern in ('*.py','*.mjs','PROMPT.txt') for p in host.glob(pattern)})
            with self.db:self.db.execute('INSERT INTO identity VALUES(1,?)',(canonical(ident),))
            self.append('INITIALIZE',identity_hash=digest(ident));return self.snapshot()
    def inspect(self):
        with self.lock():
            s=self.snapshot()
            if s['status'] in ('UNIQUE','NONUNIQUE','BUDGET_EXHAUSTED'):return s
            actions=[p['action'] for p in s['proposals'] if p['status']=='ACCEPTED']
            job=self.path.parent/('inspect-'+uuid.uuid4().hex)
            result=native.run(s['identity'],job,actions)
            if any(r['verdict']!='verified' for r in result['responses']):raise ValueError('historical premise did not revalidate')
            if remaining(s['identity'])<=0:raise TimeoutError('deadline expired')
            self.append('NATIVE_STATE',evidence=self.reference(job),native_state=result['pending'],closure=result['closure']);return self.snapshot()
    def propose(self,request):
        with self.lock():
            s=self.snapshot()
            if s['status']!='NEEDS_ACTION':raise ValueError('case is terminal or expired')
            if set(request)!={'state_hash','hypothesis','prediction','action','dependencies'}:raise ValueError('invalid proposal fields')
            if request['state_hash']!=s['state_hash']:raise ValueError('stale state')
            if not all(isinstance(request[k],str) and request[k].strip() for k in ('hypothesis','prediction')):raise ValueError('missing hypothesis/prediction')
            if request['dependencies']!=[f['id'] for f in s['facts']]:raise ValueError('premise evidence IDs must match currently certified facts')
            a=ir.action(request['action'],s['identity']['header'])
            if s['native_state'] is None or a['target'] in s['native_state']['known']:raise ValueError('target is already known, or native state is missing; inspect/snapshot first; any other valid intermediate wire is allowed')
            key=digest({'action':a,'premises':s['facts'],'tool':s['identity']['tool_manifest']})
            previous=[p['candidate'] for p in s['proposals'] if p['fingerprint']==key]
            # hypothesis is the required short purpose for a reasoned retry.
            if previous:self.append('QUERY_RETRY',previous=previous,purpose=request['hypothesis'],fingerprint=key)
            candidate=uuid.uuid4().hex
            self.append('CANDIDATE',candidate=candidate,action=a,hypothesis=request['hypothesis'],prediction=request['prediction'],dependencies=request['dependencies'],state_hash=s['state_hash'],fingerprint=key)
            return dict(candidate=candidate,status='CANDIDATE',accepted_fact=False)
    def verify(self,candidate,fault=None):
        with self.lock():
            s=self.snapshot()
            p=next((x for x in s['proposals'] if x['candidate']==candidate),None)
            if p is None:raise ValueError('unknown candidate')
            if p['status'] in ('ACCEPTED','REJECTED','INCONCLUSIVE'):return s
            if s['status']!='NEEDS_ACTION':raise ValueError('case terminal or budget exhausted')
            if p['dependencies']!=[f['id'] for f in s['facts']]:raise ValueError('candidate premise revision changed')
            for e in self.events():
                if e['kind']=='CHECKING' and e['candidate']==candidate:
                    from persistent_native import invalidate
                    invalidate(self.path.parent)
                    native.cleanup(e['job'])
                    for record in Path(e['job']).glob('audit/*.process/process.json'):native.cleanup(record.parent)
            actions=[x['action'] for x in s['proposals'] if x['status']=='ACCEPTED']+[p['action']]
            job=self.path.parent/('verify-'+uuid.uuid4().hex)
            self.append('CHECKING',candidate=candidate,job=str(job))
            try:result=native.run(s['identity'],job,actions)
            except Exception as exc:self.append('VERIFIER_ERROR',candidate=candidate,error=str(exc));raise
            evidence=self.reference(job)
            self.append('EVIDENCE_READY',candidate=candidate,evidence=evidence)
            if fault:fault()
            if remaining(s['identity'])<=0:self.append('EXPIRED',candidate=candidate);raise TimeoutError('deadline expired before commit')
            response=result['responses'][-1]
            outcome='ACCEPTED' if response['verdict']=='verified' else 'REJECTED' if response['solver_status'] in ('sat','invalid') else 'INCONCLUSIVE'
            # No tool argument, stdout text supplied by an agent, or imported receipt can set ACCEPTED.
            self.append('COMMIT',candidate=candidate,outcome=outcome,evidence=evidence,native_state=result['pending'],closure=result['closure'],response=response)
            return self.snapshot()
    def recover(self):
        s=self.snapshot()
        pending=[p['candidate'] for p in s['proposals'] if p['status']=='CHECKING']
        for c in pending:self.verify(c)
        return self.snapshot()
    def witness(self,request):
        with self.lock():
            s=self.snapshot()
            if s['status']!='NEEDS_ACTION':raise ValueError('case terminal or expired')
            if set(request)!={'state_hash','left','right'} or request['state_hash']!=s['state_hash']:raise ValueError('invalid or stale witness request')
            checked,values=r1cs.check_pair(s['identity']['raw'],request['left'],request['right'])
            job=self.path.parent/('witness-'+uuid.uuid4().hex)
            native.counterexample(s['identity'],job,values)
            if remaining(s['identity'])<=0:raise TimeoutError('deadline expired before witness commit')
            self.append('COUNTEREXAMPLE',evidence=self.reference(job),checks=checked);return self.snapshot()

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--db',required=True);ap.add_argument('operation',choices=['initialize','snapshot','inspect','propose','verify','recover','witness','rows']);a=ap.parse_args()
    k=Kernel(a.db)
    try:
        req=json.load(sys.stdin)
        if a.operation=='initialize':value=k.initialize(**req)
        elif a.operation in ('snapshot','inspect','recover'):
            if req:raise ValueError('unexpected fields')
            value=getattr(k,a.operation)()
        elif a.operation=='verify':
            if set(req)!={'candidate'}:raise ValueError('invalid verification fields')
            value=k.verify(req['candidate'])
        else:value=getattr(k,a.operation)(req)
        print(json.dumps({'ok':True,'value':value}))
    except Exception as exc:print(json.dumps({'ok':False,'error':type(exc).__name__,'message':str(exc)}));sys.exit(1)
if __name__=='__main__':main()
