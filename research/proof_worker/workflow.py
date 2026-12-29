"""Untrusted generic proof planning; every step is admitted by the native kernel."""
import copy,json,re,time
from pathlib import Path
from structural import propose_chain
from research_state import certified_known

def support(steps):
    out=set()
    for s in steps:
        out.update(s.get('rows',[]));out.update(s.get('boolean_rows',[]))
        if 'row' in s:out.add(s['row'])
    return out

def compose(raw,known,items):
    planned=set(known);steps=[];rows=set();handoffs=0;budgets=0
    for index,item in enumerate(items):
        a=item['action']
        if a['operation']!='derive':raise ValueError('compose_file requires derive actions; use submit_file for slice/integer actions')
        part=copy.deepcopy(a['proof']['steps']);names={s['id']:f'component{index}_{s["id"]}' for s in part if s['kind']=='lemma'}
        for s in part:
            if s['kind']=='lemma':s['id']=names[s['id']]
            if s['kind']=='apply' and s['lemma'] in names:s['lemma']=names[s['lemma']]
        # Preserve each submitted component target obligation explicitly.
        part.append(dict(kind='unique',target=a['target'],rows=a['rows']))
        steps.extend(part);rows.update(a['rows']);rows.update(support(part));budgets+=a['budget_ms']
        for s in part:
            if s['kind'] in ('unique','linear','canonical_root'):planned.add(s['target'])
            elif s['kind']=='bits':planned.update(s['targets'])
        chain=propose_chain(raw,planned)
        steps.extend(chain['steps']);rows.update(support(chain['steps']));handoffs+=len(chain['steps']);planned.update(chain['new_targets'])
    return dict(action=dict(operation='derive',target=items[-1]['action']['target'],rows=sorted(rows),backend=items[-1]['action']['backend'],budget_ms=min(1200000,budgets),proof=dict(steps=steps)),purpose='Compose model-generated components with native-checked structural handoffs',composition=dict(components=len(items),handoffs=handoffs))

class Workflow:
    def __init__(self,worker):self.w=worker;self.path=worker.case/'workflow.jsonl'
    def log(self,kind,**data):
        with self.path.open('a') as f:f.write(json.dumps(dict(kind=kind,time=time.time(),**data))+'\n')
    def advance(self):
        w=self.w;s=w.k.snapshot();results=[]
        while s['status']=='NEEDS_ACTION':
            chain=propose_chain(w.k.identity()['raw'],certified_known(s))
            if not chain['new_targets']:break
            a=dict(operation='derive',target=chain['new_targets'][-1],rows=sorted(support(chain['steps'])),backend='gb',budget_ms=30000,proof=dict(steps=chain['steps']))
            rid='auto-'+s['state_hash'];start=time.monotonic()
            r=w.request(dict(id=rid,name='submit',arguments=dict(action=a,purpose='Automatic structural fixed point; every step checked from original rows')))
            self.log('AUTO',seconds=time.monotonic()-start,result=r);results.append(dict(ok=r['ok'],outcome=r.get('value',{}).get('outcome')))
            if not r['ok'] or r['value']['outcome']!='ACCEPTED':break
            s=w.k.snapshot()
        return dict(automatic=results,state=w.compact())
    def queue(self,q,rid):
        w=self.w;f=w.case/'private'/('queue-'+__import__('hashlib').sha256(rid.encode()).hexdigest()+'.json')
        if not f.exists():
            items=json.loads(w.safe_path(q['path']).read_text())
            if not isinstance(items,list):raise ValueError('expected list of component submissions')
            tmp=f.with_suffix('.tmp');tmp.write_text(json.dumps(items));tmp.replace(f)
        items=json.loads(f.read_text());size=q.get('segment_size',8)
        if type(size)is not int or size<1:raise ValueError('positive segment_size required')
        results=[];i=0
        while i<len(items):
            s=w.k.snapshot()
            if s['status']!='NEEDS_ACTION':break
            known=certified_known(s)
            if items[i]['action']['target'] in known:i+=1;continue
            group=items[i:i+size];p=compose(w.k.identity()['raw'],known,group)
            entry=dict(action=p['action'],purpose=p['purpose'])
            result=w.request(dict(id=rid+':'+str(i),name='submit',arguments=entry))
            brief=dict(start=i,end=i+len(group),composition=p['composition'],result=result);results.append(brief);self.log('SEGMENT',**brief)
            if not result['ok'] or result['value']['outcome']!='ACCEPTED':break
            i+=len(group)
        return dict(queue_file=str(f),next_index=i,total=len(items),segments=results,state=w.compact())
    def diagnose(self):
        w=self.w;s=w.k.snapshot();known=certified_known(s);commits=[e for e in w.k.events() if e['kind']=='COMMIT'];last=commits[-1] if commits else {}
        feedback=last.get('response') or {};failure=str(feedback.get('failure') or '');match=re.search(r'proof(\d+)\.smt2',failure)
        proposal=next((p for p in s['proposals'] if p['candidate']==last.get('candidate')),None)
        obligation=None
        if proposal:
            a=proposal['action'];idx=int(match.group(1)) if match else None
            ss=a.get('proof',{}).get('steps',[])
            obligation=dict(candidate=proposal['candidate'],target=a['target'],step_index=idx,step=ss[idx] if idx is not None and idx<len(ss) else None,evidence=proposal.get('evidence'),feedback=feedback)
            if idx is not None and proposal.get('evidence'):
                query=Path(proposal['evidence']['bundle']).parent/'control'/f'0.proof{idx}.smt2'
                if query.exists():obligation['query_artifact']=str(query)
        # Output-driven dependency slice, not a numbered list of arbitrary unknowns.
        todo=set(w.h['outputs'])-known;seen=set();front=[]
        for depth in range(4):
            nxt=set()
            for target in sorted(todo-seen):
                seen.add(target);ids=[i for i,r in enumerate(w.rows) if any(target in side for side in r)]
                deps={v for i in ids for side in w.rows[i] for v in side}-known-{target}
                front.append(dict(target=target,depth=depth,rows=ids,unproved_dependencies=sorted(deps)))
                nxt.update(deps)
                if len(front)>=24:break
            if len(front)>=24:break
            todo=nxt
        return dict(state=w.compact(s),last_obligation=obligation,output_dependencies=front,dependencies_preview=True,more_context='inspect, rows, and scratch raw export remain available',instruction='Repair the actual obstacle; retain accepted results. Local SAT does not establish circuit nonuniqueness.')
