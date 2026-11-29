"""Harbor's Gemini CLI agent for a sandbox image that already has Gemini CLI installed (agents.py).

Harbor's own install step downloads nvm, Node and the npm package inside the container when the run starts. Our
containers reach only the model endpoint at run time, so that download fails; the image installs Gemini CLI while it
is built instead, and this subclass skips the download when `gemini` is already there. It also goes on after an empty
reply to a tool result (see run). Everything else (settings, the trajectory) is Harbor's. Harbor loads this file by
import path, from its own environment, so it imports nothing from datasyn.
"""
import base64

from harbor.agents.installed.gemini_cli import GeminiCli

# Gemini CLI's own message for an empty reply (NO_RESPONSE_TEXT_NUDGE_MESSAGE in Gemini CLI 0.70.0)
NUDGE = ("[System: You previously returned an empty response with no text or thoughts. Please ensure you provide "
         "your final answer or call a tool now.]")
MAX_RESUMES = 3
LOGS = "/logs/agent"

# Run in the container on the session record Harbor copies to /logs/agent: prints "empty after tool" when the last
# reply has no text, no thoughts and no tool call, and the message before it was a tool result. A message is
# recorded again as it grows: the last version of each message id counts, in the order the ids first appear.
ENDED_ON_EMPTY_REPLY = r'''
import json, sys
messages = {}
for line in open(sys.argv[1]):
    try:
        row = json.loads(line)
    except ValueError:
        continue
    if isinstance(row, dict) and row.get("type") in ("gemini", "user") and row.get("id"):
        messages[row["id"]] = row
rows = list(messages.values())
def text(content):
    if isinstance(content, str):
        return content.strip()
    return "".join(str(p.get("text") or "") for p in content or [] if isinstance(p, dict)).strip()
last, before = (rows[-1], rows[-2]) if len(rows) > 1 else (None, None)
empty = bool(last) and last["type"] == "gemini" and not text(last.get("content")) and not last.get("toolCalls") \
    and not last.get("thoughts")
tool_result = bool(before) and before["type"] == "user" and isinstance(before.get("content"), list) \
    and any(isinstance(p, dict) and "functionResponse" in p for p in before["content"])
print("empty after tool" if empty and tool_result else "other")
'''


class GeminiCliPreinstalled(GeminiCli):
    def _build_settings_config(self, model=None, auth_type=None):
        """Harbor's settings with Gemini CLI's web_fetch tool always excluded. In the sandbox its requests fail and it
        retries until the run's time limit, and it reads pages through Google, outside the hosts the sandbox allows;
        an agent that needs a page downloads it with the download tool instead. With web search off, Harbor already
        excludes it together with google_web_search."""
        config, alias = super()._build_settings_config(model, auth_type)
        config = dict(config or {"experimental": {"skills": True}})
        tools = dict(config.get("tools") or {})
        tools["exclude"] = sorted(set(tools.get("exclude") or []) | {"web_fetch"})
        config["tools"] = tools
        return config, alias

    async def install(self, environment) -> None:
        found = await self.exec_as_agent(environment, command="command -v gemini >/dev/null && echo yes || echo no")
        if (found.stdout or "").strip().endswith("yes"):
            return
        await super().install(environment)

    async def run(self, instruction, environment, context) -> None:
        """Harbor's run, continued in the same session (`gemini --resume latest`, with Gemini CLI's own nudge) when
        it ended on an empty reply to a tool result, up to MAX_RESUMES times. Gemini CLI nudges and retries an empty
        reply itself, except when the message before it was a tool result: then it takes the empty reply as the end
        of the work: a run can end right after writing its script, before running it, and hand in nothing. The log
        of each earlier part is kept as gemini-cli.<n>.txt; the session record holds every part."""
        await super().run(instruction, environment, context)
        script = base64.b64encode(ENDED_ON_EMPTY_REPLY.encode()).decode()
        for n in range(1, MAX_RESUMES + 1):
            ended = await self.exec_as_agent(
                environment, command=f"echo {script} | base64 -d > /tmp/ended.py && "
                                     f"python3 /tmp/ended.py {LOGS}/gemini-cli.trajectory.jsonl 2>/dev/null")
            if (ended.stdout or "").strip() != "empty after tool":
                return
            await self.exec_as_agent(environment, command=f"mv {LOGS}/gemini-cli.txt {LOGS}/gemini-cli.{n}.txt")
            self._resume = True
            await super().run(NUDGE, environment, context)
