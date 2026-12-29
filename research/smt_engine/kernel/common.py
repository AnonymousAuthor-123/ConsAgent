import hashlib,json,time,os
from pathlib import Path
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False)
def digest(x):return hashlib.sha256(canonical(x).encode()).hexdigest()
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):
    path=Path(path);tmp=path.with_suffix(path.suffix+'.tmp')
    with tmp.open('w') as f:f.write(canonical(value));f.flush();os.fsync(f.fileno())
    tmp.replace(path)
    fd=os.open(path.parent,os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)
def boot():return Path('/proc/sys/kernel/random/boot_id').read_text().strip()
def remaining(identity):
    return max(0,min(identity['deadline']-time.time(),identity['monotonic_deadline']-time.monotonic())) if identity['boot_id']==boot() else 0
def tool_manifest(path):
    path=Path(path)
    return {str(p.relative_to(path)):sha(p) for p in sorted(path.rglob('*.rkt')) if 'compiled' not in p.parts}
def files_manifest(path):
    path=Path(path)
    # Make artifacts durable before SQLite may commit a reference to the bundle.
    for p in path.rglob('*'):
        if p.is_file():
            with p.open('rb') as f:os.fsync(f.fileno())
        elif p.is_dir():
            fd=os.open(p,os.O_RDONLY)
            try:os.fsync(fd)
            finally:os.close(fd)
    return {str(p.relative_to(path)):sha(p) for p in sorted(path.rglob('*')) if p.is_file() and p.name!='bundle.json'}
