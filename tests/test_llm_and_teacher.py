"""The model call's cache and schema check, and the conversion of a trajectory."""
import json

import pytest

from datasyn import llm, teacher

SCHEMA = {"type": "object", "properties": {"n": {"type": "integer"}, "kind": {"type": "string", "enum": ["a", "b"]},
                                           "items": {"type": "array", "items": {"type": "number"}}},
          "required": ["n", "kind"], "additionalProperties": False}


def test_conforms_checks_types_required_fields_and_enums():
    assert llm.conforms({"n": 1, "kind": "a", "items": [1, 2.5]}, SCHEMA)
    assert not llm.conforms({"n": 1}, SCHEMA)                       # a required field is missing
    assert not llm.conforms({"n": 1, "kind": "c"}, SCHEMA)
    assert not llm.conforms({"n": True, "kind": "a"}, SCHEMA)       # a boolean is not an integer
    assert not llm.conforms({"n": 1, "kind": "a", "items": ["x"]}, SCHEMA)


def test_a_call_is_made_once_and_then_served_from_the_cache(monkeypatch, tmp_path):
    calls = []

    def backend(prompt, schema, model, effort):
        calls.append(prompt)
        return {"n": len(calls), "kind": "a"}, {"input_tokens": 1_000_000, "output_tokens": 0}, model

    monkeypatch.setattr(llm, "_call_openai_format", backend)
    first = llm.call_json("p", SCHEMA, model="deepseek-x", effort="high", cache_dir=tmp_path)
    again = llm.call_json("p", SCHEMA, model="deepseek-x", effort="high", cache_dir=tmp_path)
    other = llm.call_json("p", SCHEMA, model="deepseek-x", effort="low", cache_dir=tmp_path)
    assert first == again == {"n": 1, "kind": "a"} and other["n"] == 2 and len(calls) == 2
    stored = json.loads(next(tmp_path.glob("*.json")).read_text())
    assert {"model", "effort", "prompt", "schema", "usage", "output"} <= stored.keys()


def test_no_call_is_made_once_the_spending_limit_is_reached(monkeypatch, tmp_path):
    def backend(prompt, schema, model, effort):
        llm._add_cost({"input_tokens": 1_000_000, "output_tokens": 0}, model)
        return {"n": 1, "kind": "a"}, {}, model

    monkeypatch.setattr(llm, "_call_openai_format", backend)
    cfg = {"llm": {"model": "deepseek-x", "budget_usd": 1.5},
           "prices_per_mtok": {"deepseek-x": {"input": 1, "output": 1, "cache_write": 0, "cache_read": 0}}}
    llm.configure(cfg)
    with llm.tagged("task-1"):
        llm.call_json("one", SCHEMA, model="deepseek-x", effort="high", cache_dir=tmp_path)
    llm.call_json("two", SCHEMA, model="deepseek-x", effort="high", cache_dir=tmp_path)
    assert llm.spent() == 2.0 and llm.spent_by("task-1") == 1.0
    with pytest.raises(llm.BudgetExceeded):
        llm.call_json("three", SCHEMA, model="deepseek-x", effort="high", cache_dir=tmp_path)
    llm.configure(cfg, budget_usd=None)


def test_a_harbor_trajectory_becomes_chat_messages():
    atif = {"steps": [
        {"source": "user", "message": "Do the work."},
        {"source": "agent", "message": "Reading.", "reasoning_content": "start with the 10-K",
         "tool_calls": [{"tool_call_id": "c1", "function_name": "exec_command", "arguments": {"cmd": "ls"}}],
         "observation": {"results": [{"source_call_id": "c1", "content": "10k.htm"}]}},
        {"source": "agent", "message": "Done."}]}
    messages = teacher.to_messages(atif)
    assert [m["role"] for m in messages] == ["user", "assistant", "tool", "assistant"]
    assert messages[1]["tool_calls"][0] == {"id": "c1", "type": "function",
                                            "function": {"name": "exec_command", "arguments": '{"cmd": "ls"}'}}
    assert messages[1]["reasoning_content"] == "start with the 10-K"
    assert messages[2] == {"role": "tool", "tool_call_id": "c1", "content": "10k.htm"}


def test_a_rate_limited_request_waits_as_asked_and_tries_again(monkeypatch):
    import openai
    waits, tries = [], []

    class Completions:
        def create(self, **request):
            tries.append(request)
            if len(tries) < 3:
                refused = openai.RateLimitError.__new__(openai.RateLimitError)       # as the client raises it
                Exception.__init__(refused, "Error code: 429 - Quota exceeded. Please retry in 52.7s.")
                raise refused
            return "answer"

    client = type("Client", (), {"chat": type("Chat", (), {"completions": Completions()})()})()
    monkeypatch.setattr(llm.time, "sleep", waits.append)
    assert llm._create(client, model="gemini-x") == "answer"
    assert waits == [pytest.approx(53.7), pytest.approx(53.7)] and len(tries) == 3


def test_calls_to_gemini_take_the_keys_in_turn(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "a")
    monkeypatch.setenv("GEMINI_API_KEY1", "b")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "c")
    llm.configure({"llm": {"model": "x"}, "gemini": {"keys": ["GEMINI_API_KEY", "GEMINI_API_KEY1"]}})
    keys = [llm._endpoint("gemini-x")[1] for _ in range(4)]
    assert sorted(keys) == ["a", "a", "b", "b"] and keys[0] != keys[1]
    assert llm._endpoint("deepseek-x")[0].startswith("https://api.deepseek.com")
    llm.configure({"llm": {"model": "x"}})


def fake_teacher(fails: dict, used: list):
    """A stand-in for teacher._run: the model named in `fails` fails the way given there."""
    def run(task_dir, run_name, cfg_, t):
        used.append(t["model"])
        out = task_dir / "runs" / run_name / "harbor_job" / "trial"
        out.mkdir(parents=True, exist_ok=True)
        how = fails.get(t["model"])
        if how == "raise":
            raise RuntimeError("nothing answers at 172.17.0.1:18080")
        message = {"no balance": "unexpected status 403 Forbidden: insufficient balance (billing_error)",
                   "error": "stream disconnected before completion", "partial": "AgentTimeoutError"}.get(how)
        (out / "result.json").write_text(json.dumps({"exception_info": {"exception_message": message} if message else None}))
        return {"error": message, "model": t["model"], "deliverables": ["memo.docx"] if how in (None, "partial") else []}
    return run


CFG = {"teacher": {"model": "sol"}, "teacher_fallback": {"model": "sonnet"}}


@pytest.mark.parametrize("how, expected", [
    ("error", ["sol", "sol", "sonnet"]),          # tried twice, then the fallback
    ("raise", ["sol", "sol", "sonnet"]),
    ("no balance", ["sol", "sonnet"]),            # no second try
    ("partial", ["sol"]),                         # handed something in: it stands
    (None, ["sol"]),
])
def test_when_the_teacher_falls_back(monkeypatch, tmp_path, how, expected):
    used = []
    monkeypatch.setattr(teacher, "_run", fake_teacher({"sol": how}, used))
    teacher._no_balance.clear()
    result = teacher.run(tmp_path, "initial", CFG)
    assert used == expected and result["model"] == expected[-1]
    kept = sorted(p.name for p in (tmp_path / "runs").iterdir())
    assert kept == ["initial"] + [f"initial.failed{k}" for k in range(1, len(expected))]
    teacher._no_balance.clear()


def test_after_no_balance_later_runs_go_to_the_fallback_directly(monkeypatch, tmp_path):
    used = []
    monkeypatch.setattr(teacher, "_run", fake_teacher({"sol": "no balance"}, used))
    teacher._no_balance.clear()
    teacher.run(tmp_path / "a", "initial", CFG)
    teacher.run(tmp_path / "b", "initial", CFG)
    assert used == ["sol", "sonnet", "sonnet"]
    teacher._no_balance.clear()
