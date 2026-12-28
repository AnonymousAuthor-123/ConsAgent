"""Keep a chat request under a provider token-per-minute ceiling."""
import json


class TooLarge(RuntimeError):
    pass


def _chars(messages):
    return sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)


def _first_user(messages):
    return next((i for i, m in enumerate(messages) if m.get("role") == "user"), None)


def _one_pass(messages, skip_first_user):
    first = _first_user(messages)
    for index, message in enumerate(list(messages)):
        role = message.get("role")
        if role == "system":
            continue
        if role == "assistant" and message.get("tool_calls"):
            end = index + 1
            while end < len(messages) and messages[end].get("role") == "tool":
                end += 1
            del messages[index:end]
            return True
        if role == "assistant":
            del messages[index]
            return True
        if role == "user" and skip_first_user and index == first:
            continue
        content = str(message.get("content") or "")
        if len(content) > 1200:
            message["content"] = content[:1200] + "\n...[truncated to fit the provider token ceiling]"
            return True
    return False


def compact(messages, max_tokens, limit):
    """Trim context in place while preserving a valid chat message sequence.

    User messages are never removed (the provider requires a user query); the
    first user message (the task statement) is only truncated as a last resort.
    Assistant tool-call blocks are removed together with their tool results.
    """
    if limit <= 0:
        return max_tokens, False
    reserve = max(1024, min(int(max_tokens), limit // 2))
    changed = False

    def fits():
        return _chars(messages) // 3 + reserve <= limit

    while not fits():
        if _one_pass(messages, True):
            changed = True
            continue
        if _one_pass(messages, False):
            changed = True
            continue
        break

    if not fits():
        raise TooLarge("request cannot be compacted below the token ceiling")
    prompt = _chars(messages) // 3
    return max(512, min(int(max_tokens), limit - prompt)), changed
