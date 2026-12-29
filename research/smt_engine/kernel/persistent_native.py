"""Trusted resident native process; immutable per-action evidence; rebuild on loss."""
import os,sys,json,time,uuid,shutil,subprocess
from pathlib import Path
from common import save,digest,remaining,files_manifest

def alive(record):
 import native
 try:
  status=Path('/proc')/str(record['pid'])/'stat'
  return status.read_text().rsplit(')',1)[1].split()[0]!='Z' and native.process_stamp(record['pid'])==record['start_ticks']
 except (OSError,ValueError):return False

def invalidate(private):
 import native
 pointer=Path(private)/'native-resident.json'
 if pointer.exists():
  data=json.loads(pointer.read_text());native.cleanup(Path(private)/data['directory']);pointer.unlink()

def wait_state(identity,directory,sequence):
 import native
 while remaining(identity)>0:
  path=directory/'control'/f'{sequence}.state.json'
  if path.exists():
   state=json.loads(path.read_text())
   if state['outputs']!=identity['header']['outputs']:raise ValueError('resident output boundary mismatch')
   return state,False
  exitfile=directory/'exit.json'
  if exitfile.exists():
   code=json.loads(exitfile.read_text())['exit'];lines=(directory/'native.jsonl').read_text().splitlines() if (directory/'native.jsonl').exists() else []
   closure=code==8 and any(json.loads(x).get('msg')=='The circuit is properly constrained' for x in lines)
   if closure:return None,True
   raise RuntimeError('resident native execution error '+str(code))
  record=directory/'process.json'
  if record.exists():
   x=json.loads(record.read_text())
   if not alive(x):raise RuntimeError('resident native process lost')
  time.sleep(.02)
 raise TimeoutError('case deadline exhausted while awaiting native state')

def spawn(identity,private):
 import native
 directory=private/('resident-'+uuid.uuid4().hex);directory.mkdir();(directory/'control').mkdir();save(directory/'identity.json',identity)
 with (directory/'supervisor.log').open('w') as log:
  proc=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'supervise',str(directory)],stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
 save(directory/'process.json',{'pid':proc.pid,'start_ticks':native.process_stamp(proc.pid)})
 data={'directory':directory.name,'identity':digest(identity),'accepted':[],'sequence':0,'inflight':False,'artifacts':[]}
 save(private/'native-resident.json',data);wait_state(identity,directory,0);return data

def export_action(directory,job,sequence,previous_files,actions):
 ctl=job/'control';ctl.mkdir(exist_ok=True);(job/'audit').mkdir(exist_ok=True)
 for f in (directory/'control').iterdir():
  if f.name in previous_files or not f.is_file():continue
  name=f.name
  if name.startswith(str(sequence)+'.'):name='0'+name[len(str(sequence)):]
  # The next state's file is not part of the action; record it in result.pending.
  if f.name.endswith('.state.json'):continue
  shutil.copy2(f,ctl/name)
 before=directory/'control'/f'{sequence}.state.json'
 if before.exists():shutil.copy2(before,ctl/'0.state.json')
 for name in ['stdout.log','native.jsonl']:
  if (directory/name).exists():shutil.copy2(directory/name,job/name)
 save(job/'actions.json',actions)
 save(job/'resident-origin.json',{'session':directory.name,'native_sequence':sequence,'export_sequence':0})

def audit_action(identity,job,action,response):
 import native
 ctl=job/'control'
 if action['operation']=='derive' and response.get('verdict')=='verified':
  from structural import audit
  audit(identity,ctl/'0.structural.json',action['proof'],ctl/'0.state.json')
 if response['target']!=action['target'] or response['operation']!=action['operation']:raise ValueError('resident receipt binding mismatch')
 if response.get('verdict')=='verified':
  if response.get('solver_status')!='unsat':raise ValueError('resident accepted without UNSAT')
  bounds=list(ctl.glob('0.bound*.smt2'))
  if len(bounds)!=len(action.get('intervals',[])):raise ValueError('resident missing bound queries')
  for n in range(len(bounds)):native.audit_query(identity,ctl/f'0.bound{n}.smt2',action['backend'],job/'audit'/f'0.bound{n}.smt2')
  native.audit_query(identity,ctl/'0.smt2',action['backend'],job/'audit/0.smt2')
  if 'difference' in action:
   native.audit_query(identity,ctl/'0.original.smt2',action['backend'],job/'audit/0.original.smt2')
 auxiliary=[]
 for f in sorted(ctl.glob('*.receipt.json')):
  g=json.loads(f.read_text());query=Path(str(f)[:-len('.receipt.json')])
  if query.suffix!='.smt2':query=Path(str(query)+'.smt2')
  if 'admitted' not in g or not query.exists():raise ValueError('invalid resident auxiliary gate')
  if g['admitted']:
   if g.get('status')!='unsat':raise ValueError('resident auxiliary gate missing UNSAT')
   native.audit_query(identity,query,'gb',job/'audit'/query.name)
  auxiliary.append({'query':query.name,'admitted':g['admitted'],'status':g.get('status')})
 save(job/'auxiliary-audit.json',auxiliary)

def step(identity,private,data,action,job):
 import native
 directory=private/data['directory'];seq=data['sequence'];before={f.name for f in (directory/'control').iterdir()};state,closure=wait_state(identity,directory,seq)
 if closure or action['target'] in state['known']:raise ValueError('resident target not outstanding')
 data['inflight']=True;save(private/'native-resident.json',data)
 request=dict(action);request['budget_ms']=min(action['budget_ms'],max(1,int(remaining(identity)*1000)-100));save(directory/'control'/f'{seq}.request.json',request)
 try:
  pending,closure=wait_state(identity,directory,seq+1)
  export_action(directory,job,seq,before,[action])
  receipt=job/'control/0.response.json'
  if not receipt.exists():raise ValueError('native action has no receipt')
  response=json.loads(receipt.read_text());audit_action(identity,job,action,response)
  data['sequence']=seq+1;data['inflight']=False
  if response['verdict']=='verified':data['accepted'].append(digest(action))
  save(private/'native-resident.json',data)
  result={'exit':8 if closure else 0,'closure':closure,'responses':[response],'pending':pending,'stopped':False,'raw_sha256':identity['raw_sha256'],'output_wires':identity['header']['outputs'],'resident_session':directory.name,'native_sequence':seq}
  save(job/'result.json',result);save(job/'bundle.json',files_manifest(job));return result
 except BaseException:
  export_action(directory,job,seq,before,[action]);invalidate(private);raise

def run(identity,job,actions):
 import native
 job=Path(job);job.mkdir();private=job.parent;pointer=private/'native-resident.json'
 try:
  data=json.loads(pointer.read_text()) if pointer.exists() else None
  if data:
   directory=private/data['directory'];rec=json.loads((directory/'process.json').read_text());expected=[digest(a) for a in actions]
   if data['identity']!=digest(identity) or data['inflight'] or not alive(rec) or data['accepted']!=expected[:len(data['accepted'])] or len(actions)-len(data['accepted'])>1:
    invalidate(private);data=None
  if data is None:
   data=spawn(identity,private)
   # On restart reconstruct only already committed premises, checking them again.
   prefix=actions[:-1] if job.name.startswith('verify-') else actions
   for i,a in enumerate(prefix):
    rebuild=job/f'rebuild-{i}';rebuild.mkdir();res=step(identity,private,data,a,rebuild)
    if res['responses'][0]['verdict']!='verified':raise ValueError('resident premise rebuild failed')
  if len(actions)>len(data['accepted']):
   result=step(identity,private,data,actions[-1],job)
  else:
   pending,closure=wait_state(identity,private/data['directory'],data['sequence'])
   (job/'control').mkdir(exist_ok=True);(job/'audit').mkdir(exist_ok=True);save(job/'actions.json',[])
   result={'exit':8 if closure else 0,'closure':closure,'responses':[],'pending':pending,'stopped':False,'raw_sha256':identity['raw_sha256'],'output_wires':identity['header']['outputs'],'resident_session':data['directory']}
  if result['closure']:
   # Final verdict still requires one clean, from-scratch native run and replay.
   final=native.reference_run(identity,job/'final-recheck',actions)
   if not final['closure']:raise ValueError('independent final native run did not close outputs')
   result['final_recheck']='final-recheck/bundle.json';invalidate(private)
  save(job/'result.json',result);save(job/'bundle.json',files_manifest(job));return result
 except BaseException:invalidate(private);raise

def supervise(directory):
 import native
 directory=Path(directory);identity=json.loads((directory/'identity.json').read_text());cmd,env,cwd=native.command(identity,directory)
 # Keep timeout and native descendants in the supervisor's cleanup group.
 if Path(cmd[0]).name=='timeout' and '--foreground' not in cmd:cmd.insert(1,'--foreground')
 with (directory/'stdout.log').open('w') as log:
  child=subprocess.Popen(cmd,cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT)
  code=child.wait()
 save(directory/'exit.json',{'exit':code})
if __name__=='__main__':supervise(sys.argv[2])
