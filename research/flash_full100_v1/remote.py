import os,queue,shlex,subprocess,threading,time,json,uuid
from pathlib import Path
import sys
ROOT=str(Path(__file__).resolve().parents[2])
REMOTE=ROOT+'/research/sol_continuous_v1'

class Remote:
    def __init__(self,case,raw,seconds,local,memory_bytes=8*1024**3,worker_path=None):
        self.stderr=(local/'ssh.log').open('a');self.q=queue.Queue()
        command=['python3',ROOT+'/research/process_guard_v2/bounded_run.py','--seconds',str(seconds),'--memory',str(memory_bytes),'--receipt',case+'/containment-'+uuid.uuid4().hex+'.json','--',sys.executable,worker_path or REMOTE+'/worker.py','--case',case,'--raw',raw]
        shell='cd '+shlex.quote(ROOT)+' && mkdir -p '+shlex.quote(case)+' && '+shlex.join(command)
        argv=command  # local execution only in the public release
        if argv is command:Path(case).mkdir(parents=True,exist_ok=True)
        self.p=subprocess.Popen(argv,cwd=ROOT if argv is command else None,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.stderr,text=True,encoding='utf-8')
        def read():
            for line in self.p.stdout:self.q.put(line)
            self.q.put(None)
        threading.Thread(target=read,daemon=True).start()
    def call(self,name,args,timeout,rid=None):
        rid=rid or uuid.uuid4().hex
        self.p.stdin.write(json.dumps(dict(id=rid,name=name,arguments=args))+'\n');self.p.stdin.flush()
        end=time.monotonic()+timeout
        while True:
            line=self.q.get(timeout=max(.1,end-time.monotonic()))
            if line is None:raise RuntimeError('remote worker ended; inspect ssh.log and containment receipt')
            try:r=json.loads(line)
            except json.JSONDecodeError:continue
            if r.get('id')==rid:return r
    def close(self):
        if self.p.stdin:
            try:self.p.stdin.close()
            except (BrokenPipeError,OSError):pass
        try:self.p.wait(timeout=15)
        except subprocess.TimeoutExpired:self.p.terminate();self.p.wait(timeout=10)
        self.stderr.close()
