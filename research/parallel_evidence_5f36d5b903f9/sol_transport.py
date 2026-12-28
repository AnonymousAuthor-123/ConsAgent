"""Anthropic Messages transport for the existing Opus route, model renamed.

Reuses the base_url and api_key from the shared Opus credentials file without
modifying it.  The effective model is always gpt-6.1-sol (launch side and
request body).  A provider safety refusal is routed to deepseek-v4-flash with
the OpenAI-compatible deepseek credentials.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

PRIMARY = Path(os.environ.get(
    "SOL_CREDENTIALS", "config/sol_credentials.json"))
FALLBACK = Path(os.environ.get(
    "DEEPSEEK_CREDENTIALS", "config/deepseek_credentials.json"))
MODEL = "gpt-6.1-sol"


class Refused(RuntimeError):
    pass


class TransportError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _config(path):
    config = json.loads(path.read_text())
    key = config["api_key"]
    base = config["base_url"].rstrip("/")
    if not key or not base.startswith("https://"):
        raise ValueError("invalid provider configuration")
    return key, base


REFUSAL = re.compile(
    r"refus|safety|content[_ ]policy|policy[_ ]violation|flagged|blocked|cybersecurity|cyb|locked|已锁定|锁定",
    re.IGNORECASE)


def _refusal_error(code, body):
    # The gateway can attach the same safety marker to 400, 403, 422 or 502.
    # The status code is not a reliable discriminator.
    return bool(REFUSAL.search(body.decode(errors="replace")[:2000]))


def _convert_messages(messages):
    system, out, results = [], [], []

    def flush_results():
        if results:
            blocks = list(results)
            results.clear()
            if out and out[-1]["role"] == "user":
                out[-1]["content"].extend(blocks)
            else:
                out.append({"role": "user", "content": blocks})

    def add_user(blocks):
        flush_results()
        if out and out[-1]["role"] == "user":
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": "user", "content": blocks})

    for message in messages:
        role = message.get("role")
        content = message.get("content") or ""
        if role == "system":
            system.append(content)
        elif role == "user":
            add_user([{"type": "text", "text": content}])
        elif role == "assistant":
            flush_results()
            blocks = []
            if content:
                blocks.append({"type": "text", "text": content})
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                try:
                    arguments = json.loads(function.get("arguments") or "{}")
                except ValueError:
                    arguments = {}
                blocks.append({"type": "tool_use", "id": call.get("id") or "tool-%d" % len(blocks),
                               "name": function.get("name") or "unknown", "input": arguments})
            if not blocks:
                blocks = [{"type": "text", "text": " "}]
            out.append({"role": "assistant", "content": blocks})
        elif role == "tool":
            results.append({"type": "tool_result", "tool_use_id": message.get("tool_call_id"),
                            "content": content})
    flush_results()
    if not out or out[0]["role"] != "user":
        out.insert(0, {"role": "user", "content": [{"type": "text", "text": "Continue."}]})
    return "\n\n".join(system), out


def _anthropic_body(payload, model):
    system, messages = _convert_messages(payload.get("messages") or [])
    tools = []
    for tool in payload.get("tools") or []:
        function = tool.get("function") or tool
        tools.append({"name": function.get("name"), "description": function.get("description") or "",
                      "input_schema": function.get("parameters") or {"type": "object", "properties": {}}})
    body = {"model": model, "max_tokens": int(payload.get("max_tokens") or 16000),
            "messages": messages, "stream": True}
    if system:
        body["system"] = system
    if tools:
        body["tools"] = tools
        body["tool_choice"] = {"type": "any"}
    return body


def _call_anthropic(body, timeout):
    key, base = _config(PRIMARY)
    request = urllib.request.Request(
        base + "/messages", data=json.dumps(body).encode(),
        headers={"x-api-key": key, "Authorization": "Bearer " + key,
                 "anthropic-version": "2023-06-01", "Content-Type": "application/json"})
    started = time.monotonic()
    message = None
    blocks = {}
    stopped = False
    request_id = None
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            request_id = reply.headers.get("request-id") or reply.headers.get("x-request-id")
            if "text/event-stream" not in reply.headers.get("Content-Type", ""):
                message = json.load(reply)
                stopped = True
            else:
                for raw in reply:
                    if time.monotonic() - started >= timeout:
                        raise TimeoutError("model deadline expired")
                    if not raw.startswith(b"data:"):
                        continue
                    data = raw[5:].strip()
                    if data == b"[DONE]":
                        continue
                    event = json.loads(data)
                    kind = event.get("type")
                    if kind == "error":
                        detail = event.get("error") or {}
                        text = json.dumps(detail)
                        if REFUSAL.search(text):
                            raise Refused("provider refused: " + text[:300])
                        raise TransportError("provider stream error: " + text[:300])
                    if kind == "message_start":
                        message = event["message"]
                    elif kind == "content_block_start":
                        blocks[event["index"]] = event["content_block"]
                    elif kind == "content_block_delta":
                        delta = event["delta"]
                        block = blocks[event["index"]]
                        if delta["type"] == "input_json_delta":
                            block["_json"] = block.get("_json", "") + delta["partial_json"]
                        elif delta["type"] == "text_delta":
                            block["text"] = block.get("text", "") + delta["text"]
                    elif kind == "message_delta":
                        message.update(event.get("delta") or {})
                        message.setdefault("usage", {}).update(event.get("usage") or {})
                    elif kind == "message_stop":
                        stopped = True
                if message:
                    for block in blocks.values():
                        if "_json" in block:
                            try:
                                block["input"] = json.loads(block.pop("_json"))
                            except ValueError:
                                block["input"] = {}
                    message["content"] = [blocks[i] for i in sorted(blocks)]
    except urllib.error.HTTPError as exc:
        body_bytes = exc.read()
        if _refusal_error(exc.code, body_bytes):
            raise Refused("provider refused (HTTP %d)" % exc.code) from None
        detail = body_bytes.decode(errors="replace")[:500].replace(key, "[REDACTED]")
        raise TransportError("gpt-6.1-sol HTTP %d: %s" % (exc.code, detail), exc.code) from None
    if not stopped or not message:
        raise TransportError("incomplete gpt-6.1-sol response")
    return message, request_id


def _fallback_deepseek(payload, timeout):
    key, base = _config(FALLBACK)
    config = json.loads(FALLBACK.read_text())
    body = dict(payload)
    body["model"] = config.get("model") or "deepseek-v4-flash"
    body.pop("stream", None)
    # deepseek thinking mode requires the field on every assistant turn; the
    # primary provider never returns it, so carry an empty value explicitly.
    messages = []
    for message in body.get("messages") or []:
        message = dict(message)
        if message.get("role") == "assistant" and "reasoning_content" not in message:
            message["reasoning_content"] = ""
        messages.append(message)
    body["messages"] = messages
    request = urllib.request.Request(
        base + "/chat/completions", data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            data = json.load(reply)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500].replace(key, "[REDACTED]")
        raise Refused("deepseek fallback also failed (HTTP %d): %s" % (exc.code, detail)) from None
    message = ((data.get("choices") or [{}])[0].get("message") or {})
    if message.get("role") != "assistant":
        raise Refused("deepseek fallback returned no assistant message")
    return data


def complete(payload, timeout):
    """Return an OpenAI-style completion dict; primary refusal uses deepseek."""
    model = os.environ.get("AGENT_MODEL") or MODEL
    allow_fallback = os.environ.get("AGENT_DISABLE_FALLBACK", "0").lower() not in ("1", "true", "yes")
    try:
        message, request_id = _call_anthropic(_anthropic_body(payload, model), timeout)
        stop = message.get("stop_reason")
        if stop == "refusal" or any(block.get("type") == "refusal"
                                    for block in message.get("content") or []):
            raise Refused("provider refusal stop_reason")
        text = "\n".join(block.get("text", "") for block in message.get("content") or []
                         if block.get("type") == "text")
        calls = [{"id": block.get("id") or "tool-%d" % index, "type": "function",
                  "function": {"name": block.get("name") or "unknown",
                               "arguments": json.dumps(block.get("input") or {})}}
                 for index, block in enumerate(message.get("content") or [])
                 if block.get("type") == "tool_use"]
        usage = message.get("usage") or {}
        prompt = (usage.get("input_tokens") or 0) + (usage.get("cache_read_input_tokens") or 0) \
            + (usage.get("cache_creation_input_tokens") or 0)
        return {"model": message.get("model") or model,
                "choices": [{"finish_reason": stop,
                             "message": {"role": "assistant", "content": text,
                                         "tool_calls": calls}}],
                "usage": {"prompt_tokens": prompt, "completion_tokens": usage.get("output_tokens") or 0,
                          "total_tokens": prompt + (usage.get("output_tokens") or 0)},
                "_request_id": request_id, "_provider": model,
                "_returned_model": message.get("model") or model, "_fallback": False,
                "_fallback_reason": None}
    except Refused as exc:
        if not allow_fallback:
            raise
        data = _fallback_deepseek(payload, timeout)
        data["_provider"] = "deepseek"
        data["_returned_model"] = data.get("model")
        data["_fallback"] = True
        data["_fallback_reason"] = str(exc)[:300]
        return data
