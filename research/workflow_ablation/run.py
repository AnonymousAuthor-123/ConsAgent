"""Run a fresh, positive-only DeepSeek session inside the project cgroup."""
import argparse
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import queue
import re
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
sys.path.insert(0, str(RESEARCH / "remote_transport"))
from remote import ROOT, Remote
from transport import CREDENTIALS as _DEFAULT_CREDENTIALS

sys.path.insert(0, str(RESEARCH / "resource_guard"))
from bounded_run import require_containment
from model_feedback import compact_feedback, compact_model_state
CREDENTIALS = Path(os.environ.get("AGENT_CREDENTIALS", str(_DEFAULT_CREDENTIALS)))


def tool(name, description, properties=None, required=()):
    return {"type": "function", "function": {
        "name": name, "description": description, "parameters": {
            "type": "object", "properties": properties or {}, "required": list(required),
            "additionalProperties": False}}}


INTEGER = {"type": "integer"}
IDS = {"type": "array", "items": INTEGER}
STRING = {"type": "string"}
TOOLS = [
    tool("status", "Read verified state and optional wire status.", {"targets": IDS}),
    tool("inspect", "Read the equations, boundaries and original row IDs for a wire.",
         {"target": INTEGER, "offset": INTEGER, "limit": INTEGER}, ["target"]),
    tool("rows", "Read selected original rows. For a long row, pass its ID and the returned next term offset.",
         {"ids": IDS, "term_offset": INTEGER}, ["ids"]),
    tool("try_slice", "Check whether two executions can differ on target using these exact original rows.",
         {"target": INTEGER, "rows": IDS}, ["target", "rows"]),
    tool("try_packing", "Replay a structural range proof from original rows. Use canonical_bits for strict bit decomposition or bounded_split for an affine split into bounded parts.",
         {"target": INTEGER, "rule": {"type": "string", "enum": ["canonical_bits", "bounded_split"]}}, ["target", "rule"]),
    tool("advance", "Propagate verified facts and refresh the remaining output obligations."),
    tool("schema", "Read the native proof action schema."),
    tool("submit", "Check one native proof action against the bound original circuit.",
         {"action": {"type": "object"}, "purpose": STRING, "prediction": STRING}, ["action", "purpose"]),
]
NAMES = {t["function"]["name"] for t in TOOLS}


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def ranges(ids):
    result = []
    for value in sorted(set(ids)):
        if result and value == result[-1][1] + 1:
            result[-1][1] = value
        else:
            result.append([value, value])
    return result


def model_state(state):
    header = state["header"]
    view = {k: state[k] for k in ("status", "known_count", "native_known_count",
            "native_open_output_count", "proof_context", "revision", "unique_proof_source") if k in state}
    view["header"] = {k: v for k, v in header.items() if k not in ("inputs", "outputs")}
    view["declared_input_ranges"] = ranges(header["inputs"])
    view["declared_output_ranges"] = ranges(header["outputs"])
    view["open_output_ranges"] = ranges(state["open_outputs"])
    return view


def receipt_state(value, name):
    """Only state-producing worker operations have an authoritative snapshot."""
    if not isinstance(value, dict):
        return None
    if name == "status":
        candidate = value
    elif name in ("advance", "submit", "try_slice", "try_packing"):
        candidate = value.get("state")
    else:
        return None
    if not isinstance(candidate, dict) or not isinstance(candidate.get("open_outputs"), list):
        return None
    header = candidate.get("header")
    if not isinstance(header, dict) or not {"inputs", "outputs"} <= header.keys():
        return None
    if not {"raw_sha256", "status", "known_count"} <= candidate.keys():
        return None
    return candidate


def entry_messages(prompt, state, recent):
    payload = {"task": "Prove uniqueness of every declared output. Choose the next specific wire and original rows.",
               "state": compact_model_state(model_state(state))}
    if recent:
        payload["recent_actions"] = recent[-16:]
    return [{"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]


class ProviderError(Exception):
    def __init__(self, category, detail):
        super().__init__(detail)
        self.category = category


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_sol(body, remaining, retry_log):
    import sol_transport

    for attempt in range(1, 4):
        seconds = min(600.0, remaining())
        try:
            data = sol_transport.complete(body, seconds)
            choice = data["choices"][0]
            msg = choice["message"]
            if msg.get("role") != "assistant" or not isinstance(msg.get("tool_calls") or [], list):
                raise ValueError
            return msg, {"returned_model": data.get("model"), "usage": data.get("usage") or {},
                         "finish_reason": choice.get("finish_reason"),
                         "request_id": data.get("_request_id")}
        except sol_transport.Refused as exc:
            raise ProviderError("API_REJECTED", str(exc)[:1600]) from None
        except sol_transport.TransportError as exc:
            retryable = exc.code is None or exc.code in (408, 429, 500, 502, 503, 504)
            category = "API_UNAVAILABLE" if retryable else "API_REJECTED"
            error = str(exc)[:1600]
        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            reason = getattr(exc, "reason", exc)
            category = "API_TIMEOUT" if isinstance(reason, TimeoutError) else "API_TRANSPORT_ERROR"
            error, retryable = type(exc).__name__ + ": " + str(reason)[:600], True
        except (ValueError, UnicodeError):
            raise ProviderError("API_PROTOCOL_ERROR", "gpt-6.1-sol returned an invalid assistant choice") from None
        if not retryable or attempt == 3:
            raise ProviderError(category, error)
        retry_log("API_RETRY", attempt=attempt, category=category, message=error)
        time.sleep(min(2 ** (attempt - 1), max(0.0, remaining())))


def request_model(body, remaining, retry_log):
    if os.environ.get("AGENT_PROVIDER") == "anthropic-sol":
        return request_sol(body, remaining, retry_log)
    try:
        config = json.loads(CREDENTIALS.read_text(encoding="utf-8"))
        key, base = config["api_key"], config["base_url"].rstrip("/")
        parsed = urllib.parse.urlsplit(base)
        if not key or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.query or parsed.fragment:
            raise ValueError
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ProviderError("CONFIG_ERROR", "DeepSeek service configuration invalid or inaccessible ("+
                            type(exc).__name__+")") from None
    req = urllib.request.Request(base + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    opener = urllib.request.build_opener(NoRedirect)

    def redact(value):
        value = str(value).replace(key, "[REDACTED]")
        value = re.sub(r"(?i)bearer\s+[^\s,;\x22]+", "Bearer [REDACTED]", value)
        for msg in body["messages"]:
            reasoning = msg.get("reasoning_content") or ""
            if reasoning and (reasoning in value or any(reasoning[i:i+40] in value
                    for i in range(0, max(0, len(reasoning)-39), 40))):
                return "[provider diagnostic quoted private reasoning]"
        return value[:1600]

    def alarm(signum, frame):
        raise TimeoutError("DeepSeek request exceeded its wall-clock deadline")

    for attempt in range(1, 4):
        seconds = min(600.0, remaining())
        previous = signal.signal(signal.SIGALRM, alarm)
        signal.setitimer(signal.ITIMER_REAL, seconds)
        try:
            with opener.open(req, timeout=seconds) as response:
                data = json.load(response)
                request_id = response.headers.get("x-request-id")
            try:
                choice = data["choices"][0]
                msg = choice["message"]
                if msg.get("role") != "assistant" or not isinstance(msg.get("tool_calls") or [], list):
                    raise ValueError
            except (KeyError, IndexError, TypeError, ValueError, AttributeError):
                raise ProviderError("API_PROTOCOL_ERROR", "DeepSeek returned an invalid assistant choice") from None
            return msg, {"returned_model": data.get("model"), "usage": data.get("usage") or {},
                         "finish_reason": choice.get("finish_reason"), "request_id": request_id}
        except urllib.error.HTTPError as exc:
            category, retryable = "API_REJECTED", exc.code in (408, 429, 500, 502, 503, 504)
            try:
                data = json.loads(exc.read(16384))
                detail = data.get("error", {}).get("message", exc.reason)
            except (ValueError, AttributeError, OSError, http.client.HTTPException):
                detail = exc.reason
            error = f"DeepSeek HTTP {exc.code}: {redact(detail)}"
            if retryable:
                category = "API_UNAVAILABLE"
        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            reason = getattr(exc, "reason", exc)
            category = "API_TIMEOUT" if isinstance(reason, TimeoutError) else "API_TRANSPORT_ERROR"
            error, retryable = type(exc).__name__ + ": " + redact(reason), True
        except (ValueError, UnicodeError):
            raise ProviderError("API_PROTOCOL_ERROR", "DeepSeek returned invalid JSON") from None
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)
        if not retryable or attempt == 3:
            raise ProviderError(category, error)
        retry_log("API_RETRY", attempt=attempt, category=category, message=error)
        time.sleep(min(2 ** (attempt - 1), remaining()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=1800)
    parser.add_argument("--deadline-monotonic", type=float,
                        help="Absolute deadline from the parent controller's host monotonic clock")
    parser.add_argument("--worker-memory-gib", type=int, default=8)
    parser.add_argument("--worker-unit", help="Name of the per-attempt worker service without the .service suffix")
    parser.add_argument("--expected-raw-sha256", help="Bind the run to the original circuit in the frozen manifest")
    parser.add_argument("--publish-decisions", action="store_true",
                        help="Publish the first local SAT and verified all-output closure for a concurrent controller")
    parser.add_argument("--indexed-recovery", action="store_true", help="Read original rows by offset after a primary initialization timeout")
    parser.add_argument("--model", default=os.environ.get("AGENT_MODEL", "deepseek-v4-flash"))
    scheduling = parser.add_mutually_exclusive_group()
    scheduling.add_argument("--prepare-only", action="store_true")
    scheduling.add_argument("--fixed-packing", action="store_true", help="Try both packing rules on open outputs without a model")
    scheduling.add_argument("--model-first-packing", action="store_true", help="Ablation: let the model choose before replaying suggested packing rules")
    scheduling.add_argument("--model-driven", action="store_true", help="Ablation: no automatic rules or advance; the model drives every action")
    args = parser.parse_args()
    if args.worker_unit is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,230}", args.worker_unit):
        parser.error("invalid worker service name")
    if args.expected_raw_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", args.expected_raw_sha256):
        parser.error("expected a lowercase SHA-256 digest")
    if args.deadline_monotonic is not None and (not math.isfinite(args.deadline_monotonic)
                                                or args.deadline_monotonic <= 0):
        parser.error("invalid monotonic deadline")
    if not 1 <= args.worker_memory_gib <= 200:
        parser.error("worker memory limit must be between 1 and 200 GiB")
    if args.seconds <= 0 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.case):
        parser.error("expected a strict-input case ID and a positive time budget")
    if os.name != "posix" or not Path(ROOT).is_dir():
        parser.error("run on the project Linux server via resource_guard/bounded_run.py")
    containment = require_containment()
    folder = args.run.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    deadline = started + args.seconds
    if args.deadline_monotonic is not None:
        deadline = min(deadline, args.deadline_monotonic)
    raw = RESEARCH / "dataset/circom" / (args.case + ".r1cs")
    remote = None
    state, initial_state, raw_hash = None, None, None
    status, stop, error = "UNKNOWN", None, None
    turns = calls = responses = 0
    fixed_calls = 0
    model_entry = None
    models, usage = set(), {}

    def log(kind, **data):
        with (folder / "events.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps(dict(kind=kind, time=time.time(), **data), ensure_ascii=False) + "\n")

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError("case time budget exhausted")
        return seconds

    def publish_once(filename, ref, **fields):
        path = folder / filename
        # Each run directory is new and this controller is the sole signal writer.
        if args.publish_decisions and not path.exists():
            save(path, dict(case=args.case, raw_sha256=raw_hash, ref=ref + ".json",
                            observed_monotonic=time.monotonic(), **fields))

    def observe(value, name, ref):
        candidate = receipt_state(value, name)
        if candidate is None:
            return False
        if candidate["raw_sha256"] != raw_hash:
            raise RuntimeError("worker state does not match the bound original circuit")
        if candidate["status"] == "UNIQUE" and candidate["open_outputs"]:
            raise RuntimeError("worker closure disagrees with remaining declared outputs")
        nonlocal state
        state = candidate
        if state["status"] == "UNIQUE":
            publish_once("unique-proof.json", ref, status="UNIQUE", stop_reason="verified_all_declared_outputs",
                         final_open_outputs=[])
        return True

    try:
        digest = hashlib.sha256()
        with raw.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
                remaining()
        raw_hash = digest.hexdigest()
        if args.expected_raw_sha256 and args.expected_raw_sha256 != raw_hash:
            raise ValueError("original circuit differs from the frozen manifest")
        prompt_file = "INDEXED_PROMPT.txt" if args.indexed_recovery else "BASIC_PROMPT.txt" if args.model_driven else "PROMPT.txt"
        worker_file = "indexed_worker.py" if args.indexed_recovery else "basic_worker.py" if args.model_driven else "worker.py"
        prompt = (HERE / prompt_file).read_text(encoding="utf-8")
        tools_visible = [t for t in TOOLS if (not args.indexed_recovery or
                         t["function"]["name"] in {"status", "inspect", "rows", "try_slice"})
                         and (not args.model_driven or t["function"]["name"] in {"status", "inspect", "rows", "try_slice"})]
        allowed_names = {t["function"]["name"] for t in tools_visible}
        modules = (["indexed_worker.py", "indexed_r1cs.py"] if args.indexed_recovery else
                   ["worker.py", "canonical_pack.py", "bounded_split.py", "basic_worker.py"])
        save(folder / "run.json", dict(case=args.case, raw_sha256=raw_hash, model=args.model,
             seconds=args.seconds, worker_memory_gib=args.worker_memory_gib, prepare_only=args.prepare_only, fixed_packing=args.fixed_packing,
             scheduler=("indexed_recovery" if args.indexed_recovery else "fixed" if args.fixed_packing else
                        "model_first" if args.model_first_packing else "verified_rules_first"),
             containment=containment, worker_unit=args.worker_unit, publish_decisions=args.publish_decisions,
             code={name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()
                   for name in ["run.py", "slice_proof.py", "model_feedback.py", prompt_file, *modules]}))
        worker_args = dict(memory_bytes=args.worker_memory_gib * 1024**3, worker_path=str(HERE / worker_file))
        transport = Remote
        if args.worker_unit is not None:
            from portfolio_remote import PortfolioRemote
            transport = PortfolioRemote
            worker_args["worker_unit"] = args.worker_unit
        remote = transport(str(folder / "worker"), str(raw), remaining(), folder, **worker_args)
        initial = remote.call("status" if args.model_driven else "advance", {}, remaining(), "initial-native-status" if args.model_driven else "initial-advance")
        save(folder / "initial.json", initial)
        if not initial.get("ok"):
            raise RuntimeError("initial propagation failed: " + str(initial.get("message")))
        observe(initial["value"], "status" if args.model_driven else "advance", "initial")
        if not state:
            raise RuntimeError("initial propagation did not return a verified state")
        initial_state = state
        if not args.model_first_packing and not args.model_driven:
            seen = set()
            while state["status"] == "NEEDS_ACTION":
                # Verified facts grow monotonically. A prior rule may be useful
                # again after the shared set grows.
                if args.fixed_packing:
                    choices = ((w, rule, state["known_count"]) for w in state["open_outputs"]
                               for rule in ("canonical_bits", "bounded_split"))
                else:
                    suggested = state.get("proof_context", {}).get("suggested_actions", [])
                    choices = ((s["arguments"]["target"], s["arguments"]["rule"], state["known_count"])
                               for s in suggested if s["tool"] == "try_packing")
                choice = next((c for c in choices if c not in seen), None)
                if choice is None:
                    break
                seen.add(choice)
                target, rule, _ = choice
                calls += 1
                fixed_calls += 1
                ref = f"fixed-{fixed_calls}"
                arguments = dict(target=target, rule=rule)
                result = remote.call("try_packing", arguments, remaining(), ref)
                save(folder / (ref + ".json"), dict(name="try_packing", arguments=arguments, result=result))
                if not result.get("ok") or not observe(result.get("value"), "try_packing", ref):
                    raise RuntimeError("fixed rule failed: " + str(result.get("message")))
                log("FIXED_TOOL", ref=ref, rule=rule, outcome=result["value"]["outcome"],
                    known_count=state["known_count"], open_count=len(state["open_outputs"]))
                if result["value"]["outcome"] == "ACCEPTED" and state["status"] == "NEEDS_ACTION":
                    automatic = remote.call("advance", {}, remaining(), ref + "-advance")
                    save(folder / (ref + "-advance.json"), automatic)
                    if not automatic.get("ok") or not observe(automatic.get("value"), "advance", ref + "-advance"):
                        raise RuntimeError("propagation failed after a verified fixed rule")
                    log("AUTOMATIC", trigger=ref, known_count=state["known_count"], open_count=len(state["open_outputs"]))
            if args.fixed_packing:
                stop = "fixed_rules_exhausted"
        if state["status"] == "NEEDS_ACTION" and not stop:
            model_entry = state
        recent = []
        messages = entry_messages(prompt, state, recent)
        while state["status"] == "NEEDS_ACTION" and not stop:
            remaining()
            if len(json.dumps(messages, ensure_ascii=False)) > 80000:
                # Restart only between complete turns. Pair every response with
                # its original tool calls throughout each provider conversation.
                messages = entry_messages(prompt, state, recent)
                log("CONTEXT_REFRESH", preceding_requests=turns)
            body = dict(model=args.model, messages=messages, tools=tools_visible, tool_choice="auto",
                        max_tokens=16000, stream=False)
            if turns == 0:
                save(folder / "model-input.json", body)
            if args.prepare_only:
                status, stop = "PREPARED", "prepare_only"
                break
            turns += 1
            log("MODEL_REQUEST", turn=turns, requested_model=args.model)
            message, receipt = request_model(body, remaining, log)
            responses += 1
            log("MODEL", turn=turns, **receipt)
            if receipt["returned_model"]:
                models.add(receipt["returned_model"])
            for key, value in receipt["usage"].items():
                if type(value) is int:
                    usage[key] = usage.get(key, 0) + value
            # Provider requires the assistant's complete reasoning and tool-call
            # envelope on the next turn. It lives only in this in-memory history.
            messages.append({k: message[k] for k in ("role", "content", "reasoning_content", "tool_calls")
                             if k in message})
            pending = message.get("tool_calls") or []
            if not pending:
                messages.append({"role": "user", "content":
                                 "Continue the UNIQUE obligation. The independent counterexample branch runs in parallel; there is no report or stop tool."})
                continue
            for index, item in enumerate(pending, 1):
                ref = f"turn-{turns}-tool-{index}"
                if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                    raise ProviderError("API_PROTOCOL_ERROR", "DeepSeek tool call is missing its ID")
                function = item.get("function") or {}
                name = function.get("name")
                calls += 1
                args_for_call = None
                try:
                    if stop or state["status"] != "NEEDS_ACTION":
                        result = {"ok": False, "message": "Research already stopped", "skipped": True}
                    else:
                        if name not in allowed_names:
                            raise ValueError("unsupported unique-proof tool")
                        args_for_call = json.loads(function["arguments"])
                        if not isinstance(args_for_call, dict):
                            raise ValueError("function arguments must be a JSON object")
                        else:
                            worker_args = ({"ids": args_for_call["ids"]} if name == "rows" else args_for_call)
                            result = remote.call(name, worker_args, remaining(), ref)
                except (ValueError, TypeError, KeyError) as exc:
                    result = {"ok": False, "message": str(exc)}
                entry = dict(call_id=item["id"], name=name, arguments=args_for_call, result=result)
                save(folder / (ref + ".json"), entry)
                value = result.get("value") or {}
                observed = result.get("ok") and observe(value, name, ref)
                if (observed and name == "try_slice" and value.get("outcome") == "OPEN"
                        and value.get("solver_status") == "sat" and type(value.get("target")) is int
                        and value["target"] == args_for_call["target"]):
                    publish_once("first-sat.json", ref, status="OPEN", target=value["target"], solver_status="sat")
                if result.get("ok") and name in ("advance", "status", "submit", "try_slice", "try_packing") and not observed:
                    current = remote.call("status", {}, remaining(), ref + "-status")
                    save(folder / (ref + "-status.json"), current)
                    if not current.get("ok") or not observe(current.get("value"), "status", ref + "-status"):
                        raise RuntimeError("worker omitted its verified state after " + name)
                log("TOOL", turn=turns, ref=ref, name=name, ok=result.get("ok"),
                    outcome=value.get("outcome"), known_count=state["known_count"],
                    open_count=len(state["open_outputs"]))
                if (not args.model_driven and name in ("try_slice", "try_packing", "submit") and result.get("ok") and state["status"] == "NEEDS_ACTION"
                        and value.get("outcome") == "ACCEPTED"):
                    automatic = remote.call("advance", {}, remaining(), ref + "-advance")
                    save(folder / (ref + "-advance.json"), automatic)
                    if not automatic.get("ok"):
                        raise RuntimeError("propagation after accepted action failed: " + str(automatic.get("message")))
                    if not observe(automatic["value"], "advance", ref + "-advance"):
                        raise RuntimeError("propagation omitted its verified state")
                    result = dict(result, value=dict(value, state=state))
                    log("AUTOMATIC", trigger=ref, known_count=state["known_count"], open_count=len(state["open_outputs"]))
                messages.append({"role": "tool", "tool_call_id": item["id"],
                                 "content": compact_feedback(result, name, model_state, receipt_state, args_for_call)})
                summary = {"tool": name, "ok": bool(result.get("ok"))}
                for k in ("outcome","solver_status","added_count"):
                    if k in value:
                        summary[k] = value[k]
                if isinstance(args_for_call, dict):
                    if type(args_for_call.get("target")) is int:
                        summary["target"] = args_for_call["target"]
                    ids = args_for_call.get("rows", args_for_call.get("ids"))
                    if isinstance(ids, list):
                        summary["first_rows"] = [i for i in ids[:8] if type(i) is int]
                        summary["row_count"] = len(ids)
                recent = (recent + [summary])[-16:]
        if state["status"] == "UNIQUE":
            status, stop = "UNIQUE", "verified_all_declared_outputs"
        elif not stop:
            stop = "native_" + state["status"].lower()
    except ProviderError as exc:
        stop, error = exc.category, str(exc)
    except (TimeoutError, queue.Empty) as exc:
        stop, error = "TIMEOUT", str(exc) or "worker response exceeded the case deadline"
    except Exception as exc:
        stop, error = "WORKFLOW_ERROR", type(exc).__name__ + ": " + str(exc)
    finally:
        if remote is not None:
            try:
                remote.close()
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                log("WORKER_CLOSE_ERROR", message=str(exc))
        final = dict(case=args.case, status=status, stop_reason=stop, error=error, requested_model=args.model,
                     returned_models=sorted(models), model_requests=turns, model_responses=responses,
                     tool_calls=calls, fixed_tool_calls=fixed_calls, model_tool_calls=calls-fixed_calls,
                     model_entry_open_outputs=(model_entry or {}).get("open_outputs"),
                     usage=usage, wall_seconds=time.monotonic()-started,
                     raw_sha256=raw_hash, initial_open_outputs=(initial_state or {}).get("open_outputs"),
                     final_open_outputs=(state or {}).get("open_outputs"),
                     verified_known_initial=(initial_state or {}).get("known_count"),
                     verified_known_final=(state or {}).get("known_count"),
                     proof_source=(state or {}).get("unique_proof_source"))
        save(folder / "final-state.json", state)
        save(folder / "result.json", final)
        log("END", status=status, stop_reason=stop, error=error)
        print(json.dumps({k: final[k] for k in ("case", "status", "stop_reason", "model_responses", "tool_calls")}), flush=True)
    return 1 if error and stop != "TIMEOUT" else 0


if __name__ == "__main__":
    sys.exit(main())
