"""Direct DeepSeek chat adapter for the existing proof controller."""
import json, os, pathlib, time, urllib.error, urllib.request

CREDENTIALS=pathlib.Path(os.environ.get('DEEPSEEK_CREDENTIALS', 'config/deepseek_credentials.json'))

def _messages(history, instructions):
    out=[{'role':'system','content':instructions}]
    for item in history:
        if item.get('role')=='user':out.append({'role':'user','content':item['content']})
        elif item.get('type')=='message':
            msg={'role':'assistant','content':item.get('content') or ''}
            calls=item.get('tool_calls') or []
            if calls:msg['tool_calls']=calls
            out.append(msg)
        elif item.get('type')=='function_call_output':
            out.append({'role':'tool','tool_call_id':item['call_id'],'content':item['output']})
    return out

def request_body(payload):
    tools=[{'type':'function','function':{'name':t['name'],'description':t['description'],'parameters':t['parameters']}} for t in payload['tools']]
    return {'model':payload['model'],'messages':_messages(payload['input'],payload['instructions']),
            'tools':tools,'tool_choice':'auto','max_tokens':16000,'stream':False}

def call(path,payload,timeout):
    assert path=='/responses'
    body=request_body(payload)
    cred=json.loads(CREDENTIALS.read_text())
    key=cred['api_key'];base=cred['base_url'].rstrip('/')
    deadline=time.monotonic()+timeout;attempt=0
    while True:
        req=urllib.request.Request(base+'/chat/completions',data=json.dumps(body).encode(),
          headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req,timeout=max(1,deadline-time.monotonic())) as response:
                result=json.load(response);request_id=response.headers.get('x-request-id')
            break
        except urllib.error.HTTPError as exc:
            raw=exc.read().decode(errors='replace')
            try:message=json.loads(raw).get('error',{}).get('message',raw)
            except ValueError:message=raw
            message=str(message).replace(key,'[REDACTED]')[:800]
            if exc.code in (429,500,502,503,504) and time.monotonic()+2<deadline:
                attempt+=1;time.sleep(min(30,2**min(attempt,5)));continue
            raise RuntimeError(f'DeepSeek HTTP {exc.code}: {message}') from None
    msg=result['choices'][0]['message'];calls=msg.get('tool_calls') or []
    output=[{'type':'message','content':msg.get('content') or '', 'tool_calls':calls}]
    output.extend({'type':'function_call','name':c['function']['name'],
                   'arguments':c['function']['arguments'],'call_id':c['id']} for c in calls)
    return {'model':result.get('model'),'usage':result.get('usage'),'output':output,
            'finish_reason':result['choices'][0].get('finish_reason')},request_id
