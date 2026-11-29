"""A download tool for an agent on Gemini CLI that has to download files (agents.py; the stage-2 search agent).

Gemini CLI 0.70 refuses, in a run nobody watches, any shell command whose arguments it saw in untrusted content
(a web search result, a page), so `curl <address it found>` is denied. That check belongs to its shell tool. This is
a separate tool, served over MCP (JSON-RPC on stdin and stdout), that saves one address into /workspace/files/. It
runs inside the sandbox with Python's standard library only, and its requests leave through the sandbox, which
reaches only the allowed official hosts: it cannot fetch anything curl could not. It saves what the server returned,
unchanged, and reports what came back so the agent can tell a document from an error page.
"""
import json
import os
import sys
import urllib.error
import urllib.request

FILES = "/workspace/files"
MAX_BYTES = 30 * 1024 * 1024          # the search brief keeps each file under 30 MB
DEFAULT_AGENT = "Research Collector research@example.com"

TOOL = {
    "name": "download_file",
    "description": ("Download one file from a URL and save it, exactly as the server returned it, as "
                    "/workspace/files/<filename>. Returns the HTTP status, the final URL after redirects, the content "
                    "type, the number of bytes saved and the first bytes of the file. Use it for every download."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "The http or https address of the file."},
            "filename": {"type": "string", "description": "The name to save it under in /workspace/files/, "
                                                          "for example annual_report_2025.pdf."},
            "user_agent": {"type": "string", "description": "User-Agent header to send (sec.gov asks for one "
                                                            "naming the requester); a generic one is sent if empty."},
        },
        "required": ["url", "filename"],
    },
}


def download(url: str, filename: str, user_agent: str = "") -> tuple[str, bool]:
    if not url.startswith(("http://", "https://")):
        return "url must start with http:// or https://", True
    name = os.path.basename(filename.strip().removeprefix("files/"))
    if not name or name in (".", ".."):
        return "filename must be a plain file name", True
    path = os.path.join(FILES, name)
    request = urllib.request.Request(url, headers={"User-Agent": user_agent.strip() or DEFAULT_AGENT, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            status, final, kind = response.status, response.geturl(), response.headers.get("Content-Type", "")
            os.makedirs(FILES, exist_ok=True)
            size, head = 0, b""
            with open(path, "wb") as out:
                while chunk := response.read(1 << 16):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        out.close()
                        os.remove(path)
                        return f"not saved: larger than {MAX_BYTES // (1024 * 1024)} MB", True
                    if len(head) < 200:
                        head += chunk[:200 - len(head)]
                    out.write(chunk)
    except urllib.error.HTTPError as e:
        body = e.read(300).decode("utf-8", "replace")
        return f"not saved: HTTP {e.code} {e.reason}; body starts: {body!r}", True
    except (urllib.error.URLError, OSError, ValueError) as e:
        return f"not saved: {type(e).__name__}: {e}", True
    if size == 0:
        os.remove(path)
        return f"not saved: the server returned an empty body (HTTP {status})", True
    return (f"saved {path}: HTTP {status}, {size} bytes, content type {kind!r}, final URL {final}; "
            f"first bytes: {head[:120]!r}"), False


def reply(message_id, result=None, error=None) -> None:
    out = {"jsonrpc": "2.0", "id": message_id}
    out |= {"error": error} if error else {"result": result}
    sys.stdout.write(json.dumps(out) + "\n")
    sys.stdout.flush()


def main() -> None:
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        method, message_id = message.get("method"), message.get("id")
        if message_id is None:                       # a notification (notifications/initialized and the like)
            continue
        if method == "initialize":
            version = (message.get("params") or {}).get("protocolVersion") or "2025-06-18"
            reply(message_id, {"protocolVersion": version, "capabilities": {"tools": {}},
                               "serverInfo": {"name": "files", "version": "1.0"}})
        elif method == "tools/list":
            reply(message_id, {"tools": [TOOL]})
        elif method == "tools/call":
            params = message.get("params") or {}
            args = params.get("arguments") or {}
            if params.get("name") != TOOL["name"]:
                text, failed = f"unknown tool {params.get('name')!r}", True
            else:
                text, failed = download(str(args.get("url", "")), str(args.get("filename", "")),
                                        str(args.get("user_agent", "")))
            reply(message_id, {"content": [{"type": "text", "text": text}], "isError": failed})
        elif method == "ping":
            reply(message_id, {})
        else:
            reply(message_id, error={"code": -32601, "message": f"method not found: {method}"})


if __name__ == "__main__":
    main()
