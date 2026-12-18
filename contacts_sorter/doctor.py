"""Setup check: can this computer run the contacts sorter? Reads and probes, writes nothing.

  python -m contacts_sorter doctor        (start.sh --check / start.bat --check run the same)

Each line is OK, WARN (works, with a caveat) or FAIL (will not work). Exit code 1 on any FAIL.
It never opens your exports or data folder contents and sends nothing anywhere: the only
network probe is Ollama on 127.0.0.1.
"""
from __future__ import annotations

import importlib
import os
import platform
import shutil
import socket
import sys
import tempfile

MIN_PY = (3, 9)
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _py(ver=None) -> tuple[str, str]:
    v = ver or sys.version_info[:3]
    s = ".".join(map(str, v))
    if tuple(v[:2]) < MIN_PY:
        return "FAIL", f"Python {s}: 3.9 or newer is needed"
    return "OK", f"Python {s} ({sys.executable})"


def _venv() -> tuple[str, str]:
    if sys.prefix != getattr(sys, "base_prefix", sys.prefix):
        return "OK", "running inside a virtual environment"
    return "WARN", "not in the .venv the start script makes; packages may be missing (use start.sh or start.bat)"


def _packages() -> tuple[str, str]:
    req = os.path.join(REPO, "requirements.txt")
    names = []
    if os.path.exists(req):
        for line in open(req, encoding="utf-8"):
            line = line.split("#")[0].strip()
            if line:
                names.append(line.split("=")[0].split(">")[0].split("<")[0].strip())
    missing = []
    for n in names:
        try:
            importlib.import_module(n.replace("-", "_"))
        except ImportError:
            missing.append(n)
    if missing:
        return "FAIL", f"missing packages: {', '.join(missing)} (run: python -m pip install -r requirements.txt)"
    return "OK", f"packages installed ({', '.join(names) or 'none needed'})"


def _files() -> tuple[str, str]:
    need = ["categories.json", os.path.join("contacts_sorter", "dashboard", "index.html")]
    gone = [f for f in need if not os.path.exists(os.path.join(REPO, f))]
    if gone:
        return "FAIL", f"incomplete download, missing {', '.join(gone)}: download the code again"
    return "OK", f"program files present in {REPO}"


def _writable(folder: str) -> tuple[str, str]:
    try:
        os.makedirs(folder, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".doctor-", delete=True):
            pass
    except OSError as e:
        return "FAIL", f"cannot write results to {folder}: {e.strerror or e}"
    return "OK", f"results folder is writable ({folder})"


def _port(port: int) -> tuple[str, str]:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt":
        s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", 0) or socket.SO_REUSEADDR, 1)
    try:
        s.bind(("127.0.0.1", port))
    except OSError:
        return "WARN", f"port {port} is in use (another copy running?). Close it or add --port {port + 1}"
    finally:
        s.close()
    return "OK", f"port {port} is free"


def _ollama() -> tuple[str, str]:
    import json
    import urllib.request
    try:     # 127.0.0.1 only, proxies bypassed, like local_model.py
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("http://127.0.0.1:11434/api/tags", timeout=0.7) as r:
            ms = [m.get("name", "") for m in json.load(r).get("models", [])]
    except (OSError, ValueError):
        ms = []
    if ms:
        return "OK", f"optional local AI: Ollama is running with {', '.join(ms[:5])}"
    return "INFO", "optional local AI: Ollama not running or no models (not needed)"


def _claude_allowed(folders: list[str]) -> bool:
    """Same rule as classify.claude_allowed, without importing packages that may be missing."""
    import json
    for f in folders:
        p = os.path.join(f, "settings.json")
        if os.path.exists(p):           # the first settings.json found decides, as in classify.py
            try:
                with open(p, encoding="utf-8") as fh:
                    return json.load(fh).get("allow_claude") is True
            except (OSError, ValueError, AttributeError):
                return False
    return False


def _claude(root: str) -> tuple[str, str]:
    if not _claude_allowed([root, REPO]):
        return "INFO", "Claude is off (no settings.json allowing it). Nothing is sent to Claude."
    if not shutil.which("claude"):
        return "WARN", "settings.json allows Claude but the `claude` command is not installed or not on PATH"
    return "OK", "Claude is allowed by settings.json and the `claude` command is installed"


def _os() -> tuple[str, str]:
    sysname = platform.system()
    if sysname == "Darwin":
        v = platform.mac_ver()[0] or "unknown"
        return "OK", f"macOS {v} ({platform.machine()}). Not tested by the authors on a Mac; please report problems."
    if sysname == "Windows":
        return "OK", f"Windows {platform.release()} ({platform.version()})"
    return "OK", f"{sysname} {platform.release()}"


def checks(port: int = 8766, root: str | None = None) -> list[tuple[str, str, str]]:
    root = root or os.getcwd()
    out = []
    for name, fn in [("system", _os), ("python", _py), ("venv", _venv), ("packages", _packages), ("files", _files),
                     ("data", lambda: _writable(os.path.join(root, "data"))), ("port", lambda: _port(port)),
                     ("local AI", _ollama), ("Claude", lambda: _claude(root))]:
        try:
            st, msg = fn()
        except Exception as e:  # a check must never crash the report
            st, msg = "WARN", f"check failed: {type(e).__name__}: {e}"
        out.append((st, name, msg))
    return out


def main(port: int = 8766, root: str | None = None) -> int:
    rows = checks(port, root)
    for st, name, msg in rows:
        print(f"{st:5} {name:9} {msg}")
    bad = sum(st == "FAIL" for st, _, _ in rows)
    print("\nReady: run start.sh (Mac/Linux) or start.bat (Windows)." if not bad else
          f"\n{bad} problem(s) to fix before the sorter will run.")
    return 1 if bad else 0


if __name__ == "__main__":      # runs before packages are installed: python -m contacts_sorter.doctor
    sys.exit(main())
