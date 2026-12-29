"""Automatic experiment memory. No theorem, candidate or circuit-specific rule."""
import hashlib,json

def certified_known(s):
    known=set((s.get('native_state') or {}).get('known',[]))
    known.update(f['target'] for f in s['facts'])
    if s['status']=='UNIQUE':known.update(s['identity']['header']['outputs'])
    return known

def summarize(proposals,events):
    commits={e['candidate']:e.get('response',{}) for e in events if e['kind']=='COMMIT'}
    attempts=[];families={}
    for p in proposals:
        action=p['action'];shape=dict(action);shape.pop('budget_ms',None)
        # Premises matter: a query after certified progress is a different experiment.
        shape['premise_ids']=p.get('dependencies',[])
        key=hashlib.sha256(json.dumps(shape,sort_keys=True).encode()).hexdigest()
        feedback=commits.get(p['candidate'],{})
        attempts.append(dict(candidate=p['candidate'],action=dict(operation=action['operation'],target=action['target'],backend=action['backend'],budget_ms=action['budget_ms'],row_count=len(action['rows']),proof_step_count=len(action.get('proof',{}).get('steps',[]))),purpose=p['hypothesis'][:600],status=p['status'],feedback=feedback,query_family=key))
        f=families.setdefault(key,dict(query_family=key,target=action['target'],backend=action['backend'],operation=action['operation'],attempts=0,budgets_ms=[],solver_ms=0,statuses=[]))
        f['attempts']+=1;f['budgets_ms'].append(action['budget_ms']);f['solver_ms']+=feedback.get('elapsed_ms',0);f['statuses'].append(p['status'])
    repeated=[dict(**f,diagnostic='Same query and certified premises; only budget or explanation changed. No new proof information from repeating a timeout.') for f in families.values() if f['attempts']>1 and 'ACCEPTED' not in f['statuses']]
    return dict(recent_attempts=attempts[-12:],repeated_queries=repeated[-12:],attempt_count=len(attempts),total_recorded_solver_ms=sum(f['solver_ms'] for f in families.values()))
