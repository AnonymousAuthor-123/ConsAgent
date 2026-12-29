"""Linux cgroup-v2 boundary for all consagent research descendants."""
import argparse,json,os,pathlib,signal,subprocess,sys,uuid,time
LIMIT=int(os.environ.get('CONSAGENT_MEMORY_GIB','800'))*1024**3
SLICE=os.environ.get('CONSAGENT_SLICE','consagent-research.slice')
def environment():
 e=os.environ.copy();u=os.getuid();e.update(XDG_RUNTIME_DIR=f'/run/user/{u}',DBUS_SESSION_BUS_ADDRESS=f'unix:path=/run/user/{u}/bus');return e
def ctl(*args):return subprocess.run(['systemctl','--user',*args],env=environment(),capture_output=True,text=True,check=True).stdout
def require_containment():
 rel=pathlib.Path('/proc/self/cgroup').read_text().strip().split('::',1)[1]
 if '/'+SLICE+'/' not in rel:raise RuntimeError('Unbounded execution refused: use research/resource_guard/bounded_run.py')
 p=pathlib.Path('/sys/fs/cgroup'+rel)
 while p.name!=SLICE:p=p.parent
 maximum=(p/'memory.max').read_text().strip();swap=(p/'memory.swap.max').read_text().strip()
 if maximum=='max' or int(maximum)>LIMIT or swap!='0':raise RuntimeError('Project aggregate memory boundary not enforced')
 return dict(cgroup=rel,aggregate_memory_max=int(maximum),aggregate_swap_max=0)
def run(command,seconds,output,memory=LIMIT,unit=None):
 if not command or not 0<memory<=LIMIT or seconds<=0:raise ValueError('invalid bounded launch')
 unit=unit or ('consagent-'+uuid.uuid4().hex)
 # Instantiate the implicit slice if needed; no workload is launched yet.
 subprocess.run(['systemd-run','--user','--quiet','--wait','--collect','--slice='+SLICE,'/usr/bin/true'],env=environment(),check=True)
 ctl('set-property','--runtime',SLICE,f'MemoryMax={LIMIT}','MemorySwapMax=0')
 props=ctl('show',SLICE,'-p','MemoryMax','-p','MemorySwapMax')
 if f'MemoryMax={LIMIT}' not in props or 'MemorySwapMax=0' not in props:raise RuntimeError('Memory boundary verification failed')
 argv=['systemd-run','--user','--unit='+unit,'--slice='+SLICE,'--wait','--pipe',
       '--property=MemoryMax='+str(memory),'--property=MemorySwapMax=0',
       '--property=KillMode=control-group','--property=SendSIGKILL=yes','--property=TimeoutStopSec=2s',
       '--property=RuntimeMaxSec='+str(seconds)+'s','--property=OOMPolicy=kill','--property=TasksMax=512',
       '--working-directory='+os.getcwd(),*command]
 # Transient user services do not inherit the caller's environment by
 # default. Propagate only the workflow controls needed by nested units.
 for key in ('CONSAGENT_MEMORY_GIB','CONSAGENT_SLICE','AGENT_PROVIDER','AGENT_MODEL','AGENT_DISABLE_FALLBACK',
             'AGENT_CREDENTIALS','SOL_CREDENTIALS','DEEPSEEK_CREDENTIALS',
             'AGENT_REFUND_CAP','AGENT_REFUND_429'):
  if key in os.environ:argv.insert(-len(command), '--setenv='+key+'='+os.environ[key])
 cg=ctl('show',SLICE,'-p','ControlGroup','--value').strip()
 jobcg=pathlib.Path('/sys/fs/cgroup'+cg)/(unit+'.service')
 proc=None;peak=0;observed_max=None;observed_swap=None
 def stop(signum,frame):raise KeyboardInterrupt
 old={s:signal.signal(s,stop) for s in (signal.SIGTERM,signal.SIGINT)}
 try:
  proc=subprocess.Popen(argv,env=environment())
  while proc.poll() is None:
   try:
    observed_max=(jobcg/'memory.max').read_text().strip();observed_swap=(jobcg/'memory.swap.max').read_text().strip()
    peak=max(peak,int((jobcg/'memory.current').read_text()))
    if (jobcg/'memory.peak').exists():peak=max(peak,int((jobcg/'memory.peak').read_text()))
   except FileNotFoundError:pass
   time.sleep(.05)
  code=proc.returncode
 except BaseException:
  subprocess.run(['systemctl','--user','stop',unit],env=environment(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  if proc is not None:proc.wait(timeout=10)
  raise
 finally:
  for s,f in old.items():signal.signal(s,f)
  subprocess.run(['systemctl','--user','stop',unit],env=environment(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  props=ctl('show',unit,'-p','Result','-p','ExecMainStatus','-p','MemoryPeak','-p','MemoryMax','-p','ControlGroup','-p','ActiveState')
  receipt=dict(unit=unit,aggregate_limit=LIMIT,unit_limit=memory,seconds=seconds,observed_memory_peak_bytes=peak,observed_memory_max=observed_max,observed_swap_max=observed_swap,exit_code=proc.returncode if proc else None,properties=dict(l.split('=',1) for l in props.splitlines() if '=' in l),note='systemd may unload completed transient units; use observed limits, not unloaded-unit defaults')
  if output:pathlib.Path(output).write_text(json.dumps(receipt,indent=2))
  print(json.dumps(receipt),flush=True)
 return code
if __name__=='__main__':
 a=argparse.ArgumentParser();a.add_argument('--seconds',type=float,required=True);a.add_argument('--receipt');a.add_argument('--memory',type=int,default=LIMIT);a.add_argument('--unit');a.add_argument('command',nargs=argparse.REMAINDER);v=a.parse_args();cmd=v.command[1:] if v.command[:1]==['--'] else v.command
 sys.exit(run(cmd,v.seconds,v.receipt,v.memory,v.unit))

