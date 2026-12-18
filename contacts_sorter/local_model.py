"""Optional local AI model through Ollama (https://ollama.com), running on this computer.

Off unless you tick it for a run (dashboard) or pass --local-model (command line). It gets
exactly what Claude would get (minimize.payload, checked by assert_safe), but the request
goes to Ollama on 127.0.0.1, so no contact leaves the machine. Any other address is refused,
and system proxy settings are bypassed so a proxy cannot carry the request off the machine.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from urllib.parse import urlparse

from .classify import SCHEMA, ClaudeError, Runner

HOST = os.environ.get("CS_OLLAMA_HOST", "http://127.0.0.1:11434")
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
# no ProxyHandler entries: never route through HTTP(S)_PROXY, even for localhost
_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


class LocalModelError(ClaudeError):
    pass


def _base(host: str | None = None) -> str:
    host = (host or HOST).rstrip("/")
    if urlparse(host).hostname not in LOOPBACK:
        raise LocalModelError(f"The local model must run on this computer (127.0.0.1); refusing {host}")
    return host


def models(host: str | None = None, timeout: float = 1.0) -> list[str]:
    """Names of the models installed in Ollama, or [] when Ollama is not running."""
    try:
        with _open(_base(host) + "/api/tags", timeout=timeout) as r:
            data = json.loads(r.read())
        return sorted(m["name"] for m in data.get("models", []) if m.get("name"))
    except (OSError, ValueError, LocalModelError, KeyError, TypeError):
        return []


def runner(model: str, host: str | None = None, timeout: int = 900) -> Runner:
    base = _base(host)
    installed = models(host)
    # Ollama lists "llama3.2" as "llama3.2:latest" and accepts either name, so take either
    if model not in installed and f"{model}:latest" in installed:
        model = f"{model}:latest"
    if model not in installed:
        raise LocalModelError(f"Ollama has no model named {model!r}. In PowerShell run: ollama pull {model}")

    def run(prompt: str) -> str:
        body = json.dumps({"model": model, "stream": False, "format": SCHEMA, "keep_alive": "10m",
                           "options": {"temperature": 0},
                           "messages": [{"role": "user", "content": prompt}]}).encode()
        req = urllib.request.Request(base + "/api/chat", data=body, headers={"Content-Type": "application/json"})
        try:
            with _open(req, timeout=timeout) as r:
                data = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise LocalModelError(f"Ollama answered {e.code}: {e.read()[:200]!r}") from None
        except (OSError, ValueError) as e:
            raise LocalModelError(f"Could not reach Ollama at {base}: {e}") from None
        return json.dumps({"result": (data.get("message") or {}).get("content", "")})
    return run
