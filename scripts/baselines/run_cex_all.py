"""Run only the independent counterexample model branch over a frozen case list.

Non-blocking scheduler: one bounded Popen per case, polled by the main loop.
Provider/fallback events are written by counterexample_model.py to
<case>/model/provider-events.jsonl.
"""
import argparse
import json
import os
import pathlib
import subprocess
import time
import uuid

ROOT = pathlib.Path(os.environ.get('CONSAGENT_ROOT', str(pathlib.Path(__file__).resolve().parents[2])))
PY = ROOT / 'venv/bin/python'
GUARD = ROOT / 'research/process_guard_v2/bounded_run.py'
RAW = ROOT / 'research/github_circom_top200_v1/keyword_top200/strict-inputs'


def save(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, indent=2))
    tmp.replace(path)


def read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--release', required=True)
    ap.add_argument('--cases', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--seconds', type=int, default=1800)
    ap.add_argument('--jobs', type=int, default=90)
    ap.add_argument('--memory-gib', type=int, default=8)
    args = ap.parse_args()
    release = pathlib.Path(args.release)
    cases = json.loads(pathlib.Path(args.cases).read_text())
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=False)
    results = []
    running = {}
    pending = list(cases)
    stamp = uuid.uuid4().hex[:10]

    def launch(case, sha):
        folder = out / case
        (folder / 'inbox').mkdir(parents=True, exist_ok=True)
        entry = dict(case=case, raw_sha256=sha, trigger='parallel_start',
                     sources=['parallel_start'], opened_monotonic=time.monotonic(),
                     target=None, rows=[], source_receipt=None,
                     slice_solver_status=None, target_is_declared_output=False,
                     hypothesis=None)
        entry_path = folder / 'entry.json'
        save(entry_path, entry)
        deadline = time.monotonic() + args.seconds
        refund = int(os.environ.get('AGENT_REFUND_CAP', '0')) if os.environ.get('AGENT_REFUND_429') == '1' else 0
        unit = 'zkconstraint-cex-' + stamp + '-' + case
        command = [str(PY), str(GUARD), '--seconds', str(args.seconds + 10 + refund),
                   '--memory', str(args.memory_gib * 1024**3), '--unit', unit,
                   '--receipt', str(folder / 'containment.json'), '--',
                   str(PY), str(release / 'counterexample_model.py'),
                   '--raw', str(RAW / (case + '.r1cs')), '--entry', str(entry_path),
                   '--inbox', str(folder / 'inbox'), '--run', str(folder / 'model'),
                   '--deadline-monotonic', str(deadline)]
        log = (folder / 'model.log').open('w')
        proc = subprocess.Popen(command, cwd=str(ROOT), stdout=log,
                                stderr=subprocess.STDOUT)
        return dict(case=case, folder=folder, proc=proc, log=log,
                    started=time.monotonic())

    def finish(entry):
        entry['log'].close()
        folder = entry['folder']
        result = read(folder / 'model' / 'result.json') or {}
        record = dict(case=entry['case'], exit=entry['proc'].returncode,
                      wall=round(time.monotonic() - entry['started'], 1),
                      status=result.get('status'), turns=result.get('turns'),
                      submissions=result.get('submissions'),
                      usage=result.get('usage'), error=result.get('error'),
                      evidence=result.get('evidence'),
                      events=sum(1 for _ in (folder / 'model' / 'provider-events.jsonl').open())
                      if (folder / 'model' / 'provider-events.jsonl').exists() else 0)
        results.append(record)
        save(out / 'results.json', results)
        print(json.dumps(record), flush=True)

    while pending or running:
        while pending and len(running) < args.jobs:
            case, sha = pending.pop(0)
            running[case] = launch(case, sha)
        for case, entry in list(running.items()):
            if entry['proc'].poll() is not None:
                finish(entry)
                del running[case]
        if not running and pending:
            time.sleep(0.5)
        else:
            time.sleep(0.2)
    save(out / 'complete.json', dict(results=results, count=len(results)))


if __name__ == '__main__':
    main()
