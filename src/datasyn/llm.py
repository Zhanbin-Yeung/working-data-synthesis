"""A single model call that returns JSON of a given schema, cached on disk.

The same (model, effort, prompt, schema) is answered from the cache the second time, at no cost. The cache is
data/cache/llm/, one JSON file per call, which also holds the prompt and the usage.

The backend goes by the model's name (ENDPOINTS): deepseek* to DeepSeek, gemini* to Google's OpenAI-format endpoint,
gpt-* to the OpenAI-format endpoint in OPENAI_BASE_URL, all three through strict function calling; claude* to
Anthropic. Keys are read from the environment (DEEPSEEK_API_KEY, GEMINI_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY),
which config.py fills from .env.

Spending limit: after configure(), every call adds its cost at the settings' prices, and a call made once the limit
is reached raises BudgetExceeded. The agents' runs are not counted here (agents.py prices those).
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from .config import CACHE, price

LLM_CACHE = CACHE / "llm"

_budget = {"limit": None, "cfg": None, "spent": 0.0}
_lock = threading.Lock()
_tag: contextvars.ContextVar = contextvars.ContextVar("llm_tag", default=None)
_spent_by_tag: dict[str, float] = {}
_gemini_keys = ["GEMINI_API_KEY"]
_turn = iter(range(10**12))


class BudgetExceeded(RuntimeError):
    pass


class Refused(RuntimeError):
    """The model refused. A caller can skip this one item instead of stopping the whole batch."""


def configure(cfg: dict, budget_usd: float | None = None) -> None:
    """Take the prices and the spending limit from the settings (llm.budget_usd unless another limit is given), and
    the Gemini keys (gemini.keys), which calls to a Gemini model take in turn."""
    _budget.update(limit=budget_usd if budget_usd is not None else cfg["llm"].get("budget_usd"), cfg=cfg, spent=0.0)
    _gemini_keys[:] = list((cfg.get("gemini") or {}).get("keys") or ["GEMINI_API_KEY"])


def spent() -> float:
    return _budget["spent"]


@contextmanager
def tagged(tag: str):
    """Calls made inside are also counted under `tag` (a batch uses this to know what each task cost)."""
    token = _tag.set(tag)
    try:
        yield
    finally:
        _tag.reset(token)


def spent_by(tag: str) -> float:
    return _spent_by_tag.get(tag, 0.0)


def call_json(prompt: str, schema: dict, *, model: str, effort: str, cache_dir: Path = LLM_CACHE) -> dict:
    payload = {"model": model, "effort": effort, "prompt": prompt, "schema": schema}      # all that decides the answer
    key = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    path = cache_dir / f"{key}.json"
    if path.exists():
        cached = json.loads(path.read_text())["output"]
        if conforms(cached, schema):       # an old answer that does not fit the schema is not used
            return cached

    with _lock:
        if _budget["limit"] is not None and _budget["spent"] >= _budget["limit"]:
            raise BudgetExceeded(f"${_budget['spent']:.2f} spent, the limit is ${_budget['limit']} (llm.budget_usd)")

    call = _call_anthropic if model.startswith("claude") else _call_openai_format
    output, usage, served_by = call(prompt, schema, model, effort)
    cache_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**payload, "served_by": served_by, "usage": usage, "output": output},
                               ensure_ascii=False, indent=1))
    return output


def conforms(value, schema: dict) -> bool:
    """Whether a value fits the parts of JSON schema used here: types, required fields, enums, array items.
    Strict mode occasionally drops a required field (DeepSeek, one criterion in a rubric of 30), so every answer is
    checked again here."""
    kind = schema.get("type")
    if kind == "object":
        return (isinstance(value, dict) and all(k in value for k in schema.get("required", []))
                and all(conforms(value[k], sub) for k, sub in schema.get("properties", {}).items() if k in value))
    if kind == "array":
        return isinstance(value, list) and all(conforms(v, schema.get("items", {})) for v in value)
    if kind == "string":
        return isinstance(value, str) and ("enum" not in schema or value in schema["enum"])
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "boolean":
        return isinstance(value, bool)
    return True


def _add_cost(usage: dict, model: str) -> None:
    if _budget["cfg"] is None:
        return
    p = price(_budget["cfg"], model)
    cost = (usage["input_tokens"] * p["input"] + usage["output_tokens"] * p["output"]
            + usage.get("cache_write_tokens", 0) * p["cache_write"]
            + usage.get("cache_read_tokens", 0) * p["cache_read"]) / 1e6
    tag = _tag.get()
    with _lock:
        _budget["spent"] += cost
        if tag is not None:
            _spent_by_tag[tag] = _spent_by_tag.get(tag, 0.0) + cost


def _call_anthropic(prompt: str, schema: dict, model: str, effort: str):
    import anthropic
    client = anthropic.Anthropic()
    # streamed: with a long output (a rubric of dozens of criteria) a request that is not streamed times out
    with client.beta.messages.stream(
        model=model,
        max_tokens=64000,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        # on a refusal by the safety classifier the server retries with another model
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        resp = stream.get_final_message()
    u = resp.usage
    usage = {"input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
             "cache_write_tokens": getattr(u, "cache_creation_input_tokens", None) or 0,
             "cache_read_tokens": getattr(u, "cache_read_input_tokens", None) or 0}
    _add_cost(usage, model)
    if resp.stop_reason == "refusal":
        raise Refused(f"model refused ({getattr(resp.stop_details, 'category', None)})")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("output truncated at max_tokens")
    return json.loads(next(b.text for b in resp.content if b.type == "text")), usage, resp.model


SUBMIT = "Return your answer by calling the submit function."
# Start of the model name -> (endpoint, name of the key in the environment). An endpoint that starts with $ is read
# from the environment. DeepSeek serves strict function calling only at its beta address.
# The most a model may write in one answer, thinking included (each provider's model list). It is asked for
# explicitly: a provider's default can be lower, and a rubric with long thinking passed DeepSeek's.
MAX_OUTPUT = {"deepseek": 393_216, "gemini": 65_536}
ENDPOINTS = {"deepseek": ("https://api.deepseek.com/beta", "DEEPSEEK_API_KEY"),
             "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
             "gpt-": ("$OPENAI_BASE_URL", "OPENAI_API_KEY")}


def _endpoint(model: str) -> tuple[str, str]:
    for start, (url, key) in ENDPOINTS.items():
        if model.startswith(start):
            if start == "gemini":
                with _lock:
                    key = _gemini_keys[next(_turn) % len(_gemini_keys)]
            return (os.environ[url[1:]] if url.startswith("$") else url), os.environ[key]
    raise ValueError(f"no endpoint for model {model!r} (see llm.ENDPOINTS)")


def _call_openai_format(prompt: str, schema: dict, model: str, effort: str):
    """An OpenAI-format chat endpoint, with strict function calling to hold the output to the schema. A thinking
    model cannot be forced to call the function (tool_choice can only be auto), so a reply without the call, or
    with arguments that are not valid JSON or do not fit the schema, is asked for again, up to 3 times. The effort
    is passed as reasoning_effort."""
    import openai
    base_url, key = _endpoint(model)
    client = openai.OpenAI(api_key=key, base_url=base_url, timeout=1800)
    messages = [{"role": "user", "content": f"{prompt}\n\n{SUBMIT}"}]
    tool = {"type": "function", "function": {"name": "submit", "description": "Submit the answer.",
                                             "strict": True, "parameters": schema}}
    for _ in range(3):
        limit = next((n for start, n in MAX_OUTPUT.items() if model.startswith(start)), None)
        resp = _create(client, model=model, messages=messages, tools=[tool], tool_choice="auto", reasoning_effort=effort,
                       **({"max_tokens": limit} if limit else {}))
        u = resp.usage
        details = getattr(u, "prompt_tokens_details", None)
        cached = getattr(u, "prompt_cache_hit_tokens", None) or getattr(details, "cached_tokens", None) or 0
        # Gemini leaves its thinking out of completion_tokens but bills it as output; it is in total_tokens
        output_tokens = max(u.completion_tokens, (u.total_tokens or 0) - u.prompt_tokens)
        usage = {"input_tokens": getattr(u, "prompt_cache_miss_tokens", None) or u.prompt_tokens - cached,
                 "output_tokens": output_tokens, "cache_write_tokens": 0, "cache_read_tokens": cached}
        _add_cost(usage, model)
        choice = resp.choices[0]
        if choice.finish_reason == "content_filter":
            raise Refused("model refused (content_filter)")
        if choice.finish_reason == "length":
            raise RuntimeError("output truncated at max_tokens")
        if choice.finish_reason == "error":    # the endpoint broke off mid-answer; a retry mostly ends the same way
            raise RuntimeError(f"the endpoint stopped the response (finish_reason=error) after "
                               f"{u.completion_tokens} output tokens")
        calls = [c for c in choice.message.tool_calls or [] if c.function.name == "submit"]
        if calls:
            try:
                output = json.loads(calls[0].function.arguments)
            except (json.JSONDecodeError, TypeError):
                continue
            if conforms(output, schema):
                return output, usage, resp.model
    raise RuntimeError("model did not submit valid JSON in 3 tries")


RATE_LIMIT_WAITS = 10          # how many times a request refused for the provider's rate limit is tried again
MAX_WAIT_SEC = 180             # the longest wait accepted before trying again


def _create(client, **request):
    """A chat request that waits as long as the provider asks when it is refused for its rate limit. The client
    itself retries twice within seconds; Google's per-minute token limit asks for about a minute (in the message,
    "Please retry in 52.7s", not in a Retry-After header), shared with every Gemini agent running at the time."""
    import openai
    for attempt in range(RATE_LIMIT_WAITS + 1):
        try:
            return client.chat.completions.create(**request)
        except openai.RateLimitError as e:
            if attempt == RATE_LIMIT_WAITS:
                raise
            asked = re.search(r"retry in ([\d.]+)\s*s", str(e), re.I) or re.search(r'"retryDelay":\s*"([\d.]+)s"', str(e))
            time.sleep(min(float(asked.group(1)) + 1 if asked else 60.0, MAX_WAIT_SEC))


def pmap(fn, items: list, workers: int) -> list:
    """Run fn over the items in parallel, keeping their order. The first item runs alone: calls of one step start
    with the same text, and the provider's prompt cache serves the others once the first has put it there."""
    if not items:
        return []
    first = fn(items[0])
    # each parallel call carries a copy of this thread's context, so a tag set by tagged() holds in the workers too
    jobs = [(contextvars.copy_context(), item) for item in items[1:]]
    with ThreadPoolExecutor(workers) as ex:
        return [first, *ex.map(lambda job: job[0].run(fn, job[1]), jobs)]
