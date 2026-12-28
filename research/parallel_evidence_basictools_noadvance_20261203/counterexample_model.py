"""Model-driven NONUNIQUE branch over the original R1CS.

The model sees only the original circuit, its declared boundary, and the full
query status.  It may read rows, run restricted scratch Python, and submit two
complete assignments.  The legacy two-parser checker is the only admission
authority; the model cannot certify itself.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(RESEARCH / "process_guard_v2"))
sys.path.insert(0, str(RESEARCH / "nonunique_closure_v1"))
from bounded_run import require_containment
from checker import verify
from indexed_r1cs import IndexedR1CS
from counterexample import residual, read_header, shared_wires

CREDENTIALS = Path(os.environ.get('AGENT_CREDENTIALS', 'config/deepseek_credentials.json'))
DEFAULT_MODEL = os.environ.get('AGENT_MODEL', 'deepseek-v4-flash')

PROMPT = """You are completing the NONUNIQUE branch of one original BN254 R1CS.
The full two-copy query returned: {status}.  If it returned sat, two executions
with equal declared inputs and a different declared output exist, but no
assignment was given.  If it returned unknown or timeout, there is no conclusion.  If a hypothesis
from the UNIQUE analysis is present, it is a lead, not evidence; verify it from
the original rows.

Work in two phases.

PHASE 1 - DIAGNOSE. Before constructing anything, use info/rows/python to identify
where the circuit loses determination: which declared output, which original rows
or free wires carry the missing constraint, and the mechanism (for example an
unconstrained selector, a non-canonical bit decomposition, a witness-only
intermediate, or a missing range check). Call diagnose with:
  summary: one paragraph naming the mechanism;
  outputs: the declared output wires you expect to differ;
  rows: the original row ids you consider decisive;
  wires: the free/intermediate wires you consider decisive.
This is a hypothesis, not evidence; submit is rejected until diagnose is called.

PHASE 2 - CONSTRUCT. Build two COMPLETE assignments for the original circuit:
- wire 0 is the constant one;
- every original row A*B = C holds in both assignments;
- all declared input wires are equal between the two assignments;
- at least one declared output differs.
Values are integers modulo p; arrays must have exactly {wires} entries.

Tools:
- info: header, declared boundary, query status, scratch files.
- rows: sample original rows by zero-based id (up to 40; use /work/r1cs.py for bulk).
- diagnose: record the attribution hypothesis (not evidence).
- artifact: read a scratch file (path, offset, limit); reuse scripts and candidates across turns.
- python: run Python in an isolated scratch directory (/work). No network.
  A read-only original R1CS is mounted at /circuit.r1cs, and /work/r1cs.py
  provides R1CS('/circuit.r1cs'), header(), rows(), read_row(i) and
  check(assignment) -> first violating (row, residual). Use it to stream all rows.
- submit: check a workspace-relative JSON file containing [assignment_A, assignment_B].
  Rejection includes first_violation (row, residual) or the first input mismatch.
- finish: stop if the report cannot be completed.

Do not use historical answers, labels, or previous witnesses. Only the original
rows are evidence. A verbal argument is not a certificate; only submit can return
NONUNIQUE_VERIFIED, and it does so by running the independent checker.
"""

TOOLS = [
    {"type": "function", "function": {
        "name": "info", "description": "Header, declared boundary, query status and scratch files.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "rows", "description": "Read original rows by zero-based id.",
        "parameters": {"type": "object", "properties": {
            "ids": {"type": "array", "items": {"type": "integer"}}},
            "required": ["ids"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "diagnose", "description": "Record the attribution hypothesis before constructing a pair.",
        "parameters": {"type": "object", "properties": {
            "summary": {"type": "string"},
            "outputs": {"type": "array", "items": {"type": "integer"}},
            "rows": {"type": "array", "items": {"type": "integer"}},
            "wires": {"type": "array", "items": {"type": "integer"}}},
            "required": ["summary", "outputs"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "artifact", "description": "Read a scratch file by relative path.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "offset": {"type": "integer"},
            "limit": {"type": "integer"}},
            "required": ["path"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "python", "description": "Run Python in an isolated scratch directory.",
        "parameters": {"type": "object", "properties": {
            "code": {"type": "string"}, "seconds": {"type": "integer"}},
            "required": ["code"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "submit", "description": "Check two complete assignments with the legacy checker.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                       "required": ["path"], "additionalProperties": False}}},
    {"type": "function", "function": {
        "name": "finish", "description": "Stop this branch with the remaining obstacle.",
        "parameters": {"type": "object", "properties": {"reason": {"type": "string"}},
                       "required": ["reason"], "additionalProperties": False}}},
]


def save(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, indent=2), encoding='utf-8')
    tmp.replace(path)


def api_transport(payload, timeout, attempts=3):
    if os.environ.get('AGENT_PROVIDER') == 'anthropic-sol':
        import sol_transport
        for attempt in range(1, attempts + 1):
            try:
                return sol_transport.complete(payload, timeout)
            except sol_transport.Refused as exc:
                raise RuntimeError(str(exc)[:800]) from None
            except sol_transport.TransportError as exc:
                if (exc.code is None or exc.code in (408, 429, 500, 502, 503, 504)) and attempt < attempts:
                    time.sleep(min(2 ** (attempt - 1), 4))
                    continue
                raise RuntimeError(str(exc)[:800]) from None
            except (urllib.error.URLError, OSError) as exc:
                if attempt < attempts:
                    time.sleep(min(2 ** (attempt - 1), 4))
                    continue
                raise RuntimeError(f'{type(exc).__name__}: {exc}') from None
    config = json.loads(CREDENTIALS.read_text())
    key = config['api_key']
    base = config['base_url'].rstrip('/')
    req = urllib.request.Request(base + '/chat/completions', data=json.dumps(payload).encode(),
                                 headers={'Authorization': 'Bearer ' + key,
                                          'Content-Type': 'application/json'})
    # A 429/5xx response was not processed, so retrying cannot double-bill a
    # completion.  Transient transport timeouts are left alone: the remaining
    # case budget is the deadline, not a per-request retry allowance.
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=max(1, timeout)) as reply:
                return json.load(reply)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors='replace')[:500].replace(key, '[REDACTED]')
            if exc.code in (408, 429, 500, 502, 503, 504) and attempt < attempts:
                time.sleep(min(2 ** (attempt - 1), 4))
                continue
            raise RuntimeError(f'DeepSeek HTTP {exc.code}: {body}') from None


class Agent:
    def __init__(self, raw, entry, folder, deadline, model=DEFAULT_MODEL, transport=None):
        self.raw = Path(raw)
        self.entry = entry
        self.folder = Path(folder)
        self.deadline = deadline
        self.model = model
        self.transport = transport or api_transport
        self.folder.mkdir(parents=True, exist_ok=True)
        self.scratch = self.folder / 'scratch'
        (self.scratch / 'input').mkdir(parents=True, exist_ok=True)
        (self.scratch / 'r1cs.py').write_text(
            (HERE / 'r1cs_helper.py').read_text(encoding='utf-8'), encoding='utf-8')
        self.header = read_header(self.raw)
        self.sha = entry['raw_sha256']
        self.turns = 0
        self.usage = {}
        self.submissions = 0
        self.diagnosis = None
        self.hypothesis = None
        try:
            self.hypothesis = json.loads((self.folder.parent / 'hypothesis.json').read_text())
        except (OSError, ValueError):
            self.hypothesis = None
        self.verified = None
        self.finished = None
        self.error = None
        self._rows_json = False
        self._circuit = None

    def circuit(self):
        if self._circuit is None:
            self._circuit = IndexedR1CS(self.raw)
        return self._circuit

    def close(self):
        if self._circuit is not None:
            self._circuit.close()
            self._circuit = None

    def info(self):
        wires, outs, public, private, rows = self.header
        full = {}
        try:
            full = json.loads((self.folder.parent / 'full-result.json').read_text())
        except (OSError, ValueError):
            pass
        model_status = (full.get('model') or {}).get('status')
        if self.hypothesis is None:
            try:
                self.hypothesis = json.loads((self.folder.parent / 'hypothesis.json').read_text())
            except (OSError, ValueError):
                pass
        hypothesis = None
        if self.hypothesis is not None:
            hypothesis = {k: self.hypothesis.get(k) for k in
                          ('source', 'report_id', 'reason', 'rows', 'affected_outputs')}
        return dict(wires=wires, outputs=list(range(1, 1 + outs)),
                    inputs=sorted(shared_wires(self.header)), rows=rows,
                    r1cs_path='/circuit.r1cs', helper='/work/r1cs.py',
                    full_status=full.get('status'), full_model_status=model_status,
                    hypothesis=hypothesis,
                    target=self.entry.get('target'),
                    target_is_declared_output=self.entry.get('target_is_declared_output'),
                    files=[str(p.relative_to(self.scratch)) for p in self.scratch.rglob('*')
                           if p.is_file()])

    def rows(self, ids):
        if (not isinstance(ids, list) or not ids or len(ids) > 40
                or any(type(i) is not int or not 0 <= i < self.header[4] for i in ids)):
            raise ValueError('ids must be a nonempty list of up to 40 original row ids')
        circuit = self.circuit()
        return [dict(id=i, row=list(circuit.read(i))) for i in ids]

    def artifact(self, path, offset=0, limit=16000):
        relative = Path(path)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('artifact path must stay inside the scratch workspace')
        target = (self.scratch / relative).resolve()
        if not target.is_relative_to(self.scratch.resolve()) or not target.is_file():
            raise ValueError('artifact must be a scratch file')
        text = target.read_text(errors='replace')
        offset = max(0, int(offset or 0))
        limit = max(1, min(int(limit or 16000), 64000))
        return dict(text=text[offset:offset + limit], total=len(text))

    def python(self, code, seconds):
        if not isinstance(code, str) or not code:
            raise ValueError('code must be a nonempty string')
        seconds = min(max(1, int(seconds or 60)), max(1, int(self.deadline - time.monotonic() - 2)))
        stem = 'script-%03d' % (self.turns + 1)
        script = self.scratch / (stem + '.py')
        script.write_text(code)
        out = self.scratch / (stem + '.stdout')
        err = self.scratch / (stem + '.stderr')
        cmd = ['bwrap', '--unshare-all', '--die-with-parent', '--new-session',
               '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp']
        for path in ('/usr', '/lib', '/lib64', '/bin'):
            if Path(path).exists():
                cmd += ['--ro-bind', path, path]
        cmd += ['--ro-bind', str(self.raw), '/circuit.r1cs']
        cmd += ['--bind', str(self.scratch), '/work', '--chdir', '/work',
                '--clearenv', '--setenv', 'PATH', '/usr/bin:/bin',
                '/usr/bin/python3', '-I', '/work/' + script.name]
        with out.open('w') as stdout, err.open('w') as stderr:
            proc = subprocess.Popen(cmd, stdout=stdout, stderr=stderr, start_new_session=True)
            try:
                code_value = proc.wait(timeout=seconds)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                code_value = 124
        return dict(exit=code_value, stdout=out.read_text(errors='replace')[-16000:],
                    stderr=err.read_text(errors='replace')[-4000:])

    def diagnose(self, arguments):
        outputs = arguments.get('outputs')
        rows = arguments.get('rows', [])
        wires = arguments.get('wires', [])
        if not isinstance(outputs, list) or not outputs or any(type(x) is not int for x in outputs):
            raise ValueError('diagnose.outputs must be a nonempty list of wire ids')
        if (not isinstance(rows, list) or any(type(x) is not int or not 0 <= x < self.header[4] for x in rows)
                or not isinstance(wires, list) or any(type(x) is not int or not 0 < x < self.header[0] for x in wires)):
            raise ValueError('diagnose.rows/wires must be valid original ids')
        if not isinstance(arguments.get('summary'), str) or not arguments['summary'].strip():
            raise ValueError('diagnose.summary must be a nonempty string')
        self.diagnosis = dict(summary=arguments['summary'][:4000], outputs=outputs,
                              rows=rows[:64], wires=wires[:64])
        save(self.folder / 'diagnosis.json', self.diagnosis)
        return dict(recorded=True)

    def pair_diagnostic(self, pair):
        wires, outs, public, private, _ = self.header
        shared = shared_wires(self.header)
        detail = dict(first_violation=None, input_mismatch=None, changed_outputs=[])
        if not isinstance(pair, list) or len(pair) != 2 or any(not isinstance(v, list) for v in pair):
            detail['shape'] = 'expected a JSON array of two assignment arrays'
            return detail
        for index, vector in enumerate(pair):
            if len(vector) != wires:
                detail['first_violation'] = dict(assignment=index, row='length',
                                                 detail=[len(vector), wires])
                return detail
            if vector[0] != 1:
                detail['first_violation'] = dict(assignment=index, row='wire0', detail=vector[0])
                return detail
        for index, vector in enumerate(pair):
            circuit = self.circuit()
            for row_id in range(len(circuit)):
                if residual(circuit.read(row_id), vector):
                    detail['first_violation'] = dict(assignment=index, row=row_id,
                                                     residual=residual(circuit.read(row_id), vector))
                    return detail
        for wire in shared:
            if pair[0][wire] != pair[1][wire]:
                detail['input_mismatch'] = dict(wire=wire, a=pair[0][wire], b=pair[1][wire])
                return detail
        detail['changed_outputs'] = [wire for wire in range(1, 1 + outs)
                                     if pair[0][wire] != pair[1][wire]]
        return detail

    def submit(self, path):
        if self.diagnosis is None:
            raise ValueError('call diagnose before submit')
        relative = Path(path)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('submit path must stay inside the scratch workspace')
        candidate = (self.scratch / relative).resolve()
        if not candidate.is_relative_to(self.scratch.resolve()) or not candidate.is_file():
            raise ValueError('candidate must be a scratch file')
        pair = json.loads(candidate.read_text())
        detail = self.pair_diagnostic(pair)
        self.submissions += 1
        out = self.folder / ('verify-%03d' % self.submissions)
        result = verify(self.raw, pair, self.sha, out)
        result.update(detail)
        if result.get('status') == 'NONUNIQUE_VERIFIED':
            self.verified = result
            tag = 'model-%s-%03d' % (self.sha[:12], self.submissions)
            inbox = Path(self.entry.get('inbox') or (self.folder / 'candidates'))
            self.publish(pair, tag)
        return result

    def publish(self, pair, tag):
        inbox = Path(self.entry.get('inbox') or (self.folder / 'candidates'))
        inbox.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', dir=inbox, prefix='.model-', suffix='.json',
                                         delete=False) as stream:
            json.dump(pair, stream)
            stream.flush()
            os.fsync(stream.fileno())
            temporary = Path(stream.name)
        os.replace(temporary, inbox / (tag + '.json'))

    def provider_event(self, **record):
        record['time'] = time.time()
        with (self.folder / 'provider-events.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(record, ensure_ascii=True) + '\n')

    def dispatch(self, name, arguments):
        if name == 'info':
            return self.info()
        if name == 'rows':
            return self.rows(arguments.get('ids'))
        if name == 'diagnose':
            return self.diagnose(arguments)
        if name == 'artifact':
            return self.artifact(arguments.get('path'), arguments.get('offset', 0),
                                 arguments.get('limit', 16000))
        if name == 'python':
            return self.python(arguments.get('code'), arguments.get('seconds', 60))
        if name == 'submit':
            return self.submit(arguments.get('path'))
        if name == 'finish':
            self.finished = str(arguments.get('reason') or 'model finished')
            return dict(stopped=True)
        raise ValueError('unsupported tool')

    def run(self):
        try:
            return self._run()
        except KeyboardInterrupt:
            self.error = 'cancelled'
            return self._finish()

    def _finish(self):
        result = dict(status=('NONUNIQUE_VERIFIED' if self.verified else
                              ('STOPPED' if self.finished else 'DEADLINE')),
                      turns=self.turns, usage=self.usage, error=self.error,
                      submissions=self.submissions, raw_sha256=self.sha,
                      evidence=(self.verified or {}).get('evidence'),
                      stop_reason=(self.verified or {}).get('status') if self.verified else self.finished,
                      finished_monotonic=time.monotonic())
        self.close()
        save(self.folder / 'result.json', result)
        return result

    def _run(self):
        messages = [
            {'role': 'system', 'content': PROMPT.format(
                status=self.entry.get('full_status') or 'unknown',
                wires=self.header[0])},
            {'role': 'user', 'content': json.dumps(dict(
                task='First call diagnose with the attribution hypothesis, then construct and submit the two complete assignments.',
                boundary=dict(outputs=self.info()['outputs'], inputs=self.info()['inputs'],
                              rows=self.header[4]),
                full_status=self.entry.get('full_status'),
                hypothesis=(None if self.hypothesis is None else {
                    k: self.hypothesis.get(k) for k in
                    ('source', 'report_id', 'reason', 'rows', 'affected_outputs')}),
                target=self.entry.get('target'),
                target_is_declared_output=self.entry.get('target_is_declared_output')))},
        ]
        while time.monotonic() < self.deadline and not self.verified and not self.finished:
            timeout = min(600.0, max(1.0, self.deadline - time.monotonic()))
            body = dict(model=self.model, messages=messages, tools=TOOLS,
                        tool_choice='auto', max_tokens=16000, stream=False)
            try:
                response = self.transport(body, timeout)
            except Exception as exc:  # noqa: BLE001
                self.error = f'{type(exc).__name__}: {exc}'
                self.provider_event(turn=self.turns + 1, requested_model=self.model,
                                    error=self.error[:500])
                break
            self.turns += 1
            usage = response.get('usage') or {}
            for key, value in usage.items():
                if type(value) is int:
                    self.usage[key] = self.usage.get(key, 0) + value
            message = (response.get('choices') or [{}])[0].get('message') or {}
            calls = message.get('tool_calls') or []
            self.provider_event(turn=self.turns, requested_model=self.model,
                                returned_model=response.get('_returned_model') or response.get('model'),
                                provider=response.get('_provider'),
                                fallback=bool(response.get('_fallback')),
                                fallback_reason=response.get('_fallback_reason'),
                                finish_reason=(response.get('choices') or [{}])[0].get('finish_reason'),
                                usage=usage, tool_calls=len(calls),
                                request_id=response.get('_request_id'))
            assistant = {'role': 'assistant', 'content': message.get('content') or ''}
            if calls:
                assistant['tool_calls'] = calls
            messages.append(assistant)
            if not calls:
                messages.append({'role': 'user', 'content':
                                 'Call submit with two complete assignments; prose is not a certificate.'})
                continue
            for call in calls:
                function = call.get('function') or {}
                name = function.get('name')
                try:
                    arguments = json.loads(function.get('arguments') or '{}')
                    result = self.dispatch(name, arguments)
                    payload = dict(ok=True, value=result)
                except Exception as exc:  # noqa: BLE001
                    payload = dict(ok=False, message=f'{type(exc).__name__}: {exc}')
                messages.append({'role': 'tool', 'tool_call_id': call.get('id'),
                                 'content': json.dumps(payload, ensure_ascii=True)[:24000]})
                if self.verified or self.finished:
                    break
        return self._finish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw', required=True)
    parser.add_argument('--entry', type=Path, required=True)
    parser.add_argument('--inbox', required=True)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--deadline-monotonic', type=float, required=True)
    parser.add_argument('--model', default=DEFAULT_MODEL)
    args = parser.parse_args()
    require_containment()

    def stop(signum, frame):
        raise KeyboardInterrupt

    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, stop)
    entry = json.loads(args.entry.read_text())
    entry['inbox'] = args.inbox
    entry.setdefault('full_status', None)
    agent = Agent(args.raw, entry, args.run, args.deadline_monotonic, args.model)
    result = agent.run()
    print(json.dumps(result))
    return 0 if result['status'] == 'NONUNIQUE_VERIFIED' else 1


if __name__ == '__main__':
    sys.exit(main())
