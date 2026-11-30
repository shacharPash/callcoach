"""Subscription runtimes. Credentials stay in each official CLI's private profile."""
from __future__ import annotations

import base64
from contextlib import nullcontext
import json
import os
import platform
from pathlib import Path
import queue
import shutil
import signal
import subprocess
import tempfile
import threading
import time

from callcoach.providers import NoteBuffer, ProviderAuth, ProviderUnavailable, Result, Usage


def executable(provider: str) -> Path:
    name = {"codex": "codex", "gemini": "agy"}[provider]
    home = Path.home()
    candidates = [home / ".callcoach/bin" / name, home / ".local/bin" / name,
                  Path("/opt/homebrew/bin") / name, Path("/usr/local/bin") / name]
    found = shutil.which(name)
    if found:
        candidates.insert(0, Path(found))
    candidates.extend(sorted(home.glob(f".nvm/versions/node/*/bin/{name}"), reverse=True))
    if provider == "gemini":
        runtime = home / ".t3/tools/antigravity-acp" / f"{platform.system().lower()}-{platform.machine()}"
        try:
            release = json.loads((runtime / "active.json").read_text())["releaseId"]
            if isinstance(release, str) and release and all(c in "0123456789abcdef" for c in release):
                candidates.append(runtime / "versions" / release / "antigravity")
        except (OSError, ValueError, KeyError, TypeError):
            pass
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise ProviderAuth(f"Install {'Codex CLI' if provider == 'codex' else 'Antigravity CLI (agy)'} first, then sign in again")


def environment(provider: str, folder: Path, cli: Path) -> dict:
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "LANG", "TMPDIR") if k in os.environ}
    env["PATH"] = f"{cli.parent}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    if provider == "codex":
        env["CODEX_HOME"] = str(folder)
    else:
        env.update(GEMINI_HOME=str(folder), AGY_ACP_FORCE_FILE_STORAGE="1",
                   SSH_CONNECTION="127.0.0.1 0 127.0.0.1 0", AGY_CLI_DISABLE_AUTO_UPDATE="true",
                   BROWSER="/usr/bin/false")
    return env


def prepare_profile(provider: str, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    if provider == "codex":
        config = folder / "config.toml"
        if not config.exists():
            config.write_text('cli_auth_credentials_store = "file"\n')
            config.chmod(0o600)
    else:
        config_dir = folder / "antigravity-acp"
        config_dir.mkdir(exist_ok=True, mode=0o700)
        config = config_dir / "settings.json"
        if not config.exists():
            config.write_text(json.dumps({"auth": {"type": "oauth-personal"}}))
            config.chmod(0o600)


def acp_args(cli: Path, folder: Path) -> list[str]:
    return [str(cli), "acp", "--gemini-dir", str(folder), "--app-data-dir", "antigravity-acp"]


class Rpc:
    """One caller per connection. Reader thread makes all waits bounded."""
    def __init__(self, argv: list[str], env: dict, cwd: str):
        self.proc = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                     start_new_session=True)
        self.messages = queue.Queue()
        self.sequence = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                try:
                    self.messages.put(json.loads(line))
                except ValueError:
                    continue
        finally:
            self.messages.put(None)

    def send(self, message):
        try:
            self.proc.stdin.write(json.dumps(message) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError) as exc:
            raise ProviderUnavailable("The subscription runtime disconnected") from exc

    def receive(self, deadline):
        try:
            message = self.messages.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            raise ProviderUnavailable("The subscription runtime timed out") from None
        if message is None:
            raise ProviderUnavailable("The subscription runtime exited; check its installation and sign-in")
        if "method" in message and "id" in message:
            if message["method"] == "session/request_permission":
                self.send({"jsonrpc": "2.0", "id": message["id"], "result": {"outcome": {"outcome": "cancelled"}}})
            else:
                self.send({"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "Tools are disabled in CallCoach"}})
        return message

    def request(self, method, params, deadline, on_event=lambda event: None):
        self.sequence += 1
        request_id = self.sequence
        self.send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        while True:
            message = self.receive(deadline)
            if message.get("id") == request_id and "method" not in message:
                if "error" in message:
                    # Do not log arbitrary provider payloads, which can contain personal information.
                    code = message["error"].get("code")
                    if code == -32002 or "auth" in str(message["error"]).lower():
                        raise ProviderAuth("Sign in to this subscription account again")
                    raise ProviderUnavailable(f"The subscription runtime rejected {method} (code {code})")
                return message.get("result", {})
            on_event(message)

    def close(self):
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.proc.wait(timeout=2)
        for stream in (self.proc.stdin, self.proc.stdout):
            stream.close()


class SubscriptionProvider:
    # CLI startup and account initialization are part of every request.
    manual_reply_window_s = 120.0

    def __init__(self, provider: str, folder: Path, *, mode="fast", reuse=False):
        self.name = provider
        self.mode, self.reuse = mode, reuse
        self._request_lock = threading.Lock()
        self._cached = None
        self._workspace = tempfile.TemporaryDirectory(prefix="callcoach-connection-") if reuse else None
        self._connection_requests = 0
        self.folder = folder
        self.cli = executable(provider)
        self.notes = NoteBuffer()
        self.system = ""
        self.schema = None
        self.history: list[dict] = []
        self._lock = threading.Lock()
        self._active: set[Rpc] = set()
        self._closed = False

    def open_call(self, system, schema):
        self.system, self.schema, self.history = system, schema, []

    def _ask(self, system, message, schema=None, image=None, media_type=None, timeout=90):
        with self._request_lock:
            return self._ask_serial(system, message, schema, image, media_type, timeout)

    def _ask_serial(self, system, message, schema=None, image=None, media_type=None, timeout=90):
        with self._lock:
            if self._closed:
                raise ProviderUnavailable("The account was closed")
        started = time.monotonic()
        deadline = started + timeout
        if self._cached and self._connection_requests >= 40:
            self._cached.close()
            with self._lock:
                self._active.discard(self._cached)
            self._cached = None
        reused = self._cached is not None
        success = False
        context = nullcontext(self._workspace.name) if self.reuse else tempfile.TemporaryDirectory(prefix="callcoach-agent-")
        with context as cwd:
            argv = ([str(self.cli), "app-server"] if self.name == "codex" else acp_args(self.cli, self.folder))
            rpc = self._cached or Rpc(argv, environment(self.name, self.folder, self.cli), cwd)
            if self.reuse:
                self._cached = rpc
            if not reused:
                self._connection_requests = 0
            with self._lock:
                if self._closed:
                    rpc.close()
                    raise ProviderUnavailable("The account was closed")
                self._active.add(rpc)
            try:
                prompt = system + "\n\n" + message
                if schema:
                    prompt += "\nReturn only JSON matching this schema:\n" + json.dumps(schema)
                if self.name == "gemini":
                    if not reused:
                        rpc.request("initialize", {"protocolVersion": 1, "clientCapabilities": {},
                                    "clientInfo": {"name": "callcoach", "version": "0.1.0"}}, deadline)
                        rpc.request("authenticate", {"methodId": "oauth-personal"}, deadline)
                    session = rpc.request("session/new", {"cwd": cwd, "mcpServers": []}, deadline)
                    model = self._gemini_model(session)
                    if model:
                        rpc.request("session/set_model", {"sessionId": session["sessionId"], "modelId": model}, deadline)
                    ready = time.monotonic()
                    content = [{"type": "text", "text": prompt}]
                    if image:
                        content.append({"type": "image", "data": base64.b64encode(image).decode(), "mimeType": media_type})
                    chunks = []
                    def event(m):
                        update = m.get("params", {}).get("update", {})
                        if update.get("sessionUpdate") == "agent_message_chunk":
                            block = update.get("content", {})
                            if block.get("type") == "text":
                                chunks.append(block.get("text", ""))
                    result = rpc.request("session/prompt", {"sessionId": session["sessionId"], "prompt": content}, deadline, event)
                    if result.get("stopReason") != "end_turn":
                        raise ProviderUnavailable("Gemini did not finish its answer")
                    answer, usage, model = "".join(chunks), Usage(requests=1), model or "gemini-account-default"
                else:
                    if not reused:
                        rpc.request("initialize", {"clientInfo": {"name": "callcoach", "version": "0.1.0"}}, deadline)
                        rpc.send({"method": "initialized", "params": {}})
                        account = rpc.request("account/read", {"refreshToken": False}, deadline)
                        if not account.get("account") or account["account"].get("type") != "chatgpt":
                            raise ProviderAuth("Sign in with ChatGPT in this CallCoach account")
                    catalog = rpc.request("model/list", {"includeHidden": False}, deadline)
                    selected, effort = self._codex_model(catalog)
                    model_options = {"model": selected} if selected else {}
                    thread = rpc.request("thread/start", {"cwd": cwd, **model_options, "approvalPolicy": "never", "sandbox": "read-only",
                        "ephemeral": True, "developerInstructions": system, "config": {"features.shell_tool": False, "features.unified_exec": False,
                            "web_search": "disabled"}}, deadline)
                    inputs = [{"type": "text", "text": prompt}]
                    if image:
                        inputs.append({"type": "image", "url": "data:" + media_type + ";base64," + base64.b64encode(image).decode()})
                    pending = []
                    ready = time.monotonic()
                    rpc.request("turn/start", {"threadId": thread["thread"]["id"], "input": inputs, **({"effort": effort} if effort else {})}, deadline, pending.append)
                    answer = ""
                    while True:
                        m = pending.pop(0) if pending else rpc.receive(deadline)
                        p = m.get("params", {})
                        if m.get("method") == "item/completed" and p.get("item", {}).get("type") == "agentMessage":
                            answer = p["item"].get("text", "")
                        if m.get("method") == "turn/completed":
                            if p.get("turn", {}).get("status") != "completed":
                                raise ProviderUnavailable("Codex did not finish its answer; check the account and usage limit")
                            break
                    usage, model = Usage(requests=1), thread.get("model", "codex-account-default")
                if not answer.strip():
                    raise ProviderUnavailable("The subscription returned an empty answer")
                success = True
                self._connection_requests += 1
                self.last_timing = {"at": time.monotonic(), "setup_s": round(ready - started, 3),
                                    "response_s": round(time.monotonic() - ready, 3)}
                self.notes.add("provider_timing", provider=self.name, mode=self.mode, model=model,
                               reused=reused, setup_s=round(ready - started, 3),
                               response_s=round(time.monotonic() - ready, 3),
                               total_s=round(time.monotonic() - started, 3))
                return Result(answer, usage, model)
            finally:
                if not self.reuse or not success or self._closed:
                    rpc.close()
                    self._cached = None
                    with self._lock:
                        self._active.discard(rpc)

    def _gemini_model(self, session):
        models = session.get("models", {})
        choices = [m["modelId"] for m in models.get("availableModels", []) if "modelId" in m]
        if self.mode == "fast":
            preferred = [m for m in choices if "gemini" in m and "flash" in m and m.endswith("-low")]
            preferred += [m for m in choices if "gemini" in m and m.endswith("-low")]
        else:
            current = models.get("currentModelId", "")
            preferred = [current] if current in choices and "gemini" in current and current.endswith(("-high", "-xhigh")) else []
            preferred += [m for m in choices if "gemini" in m and "flash" not in m and m.endswith("-high")]
        chosen = next(iter(preferred), None)
        if not chosen:
            self.notes.add("response_mode_fallback", provider=self.name, mode=self.mode)
        return chosen

    def _codex_model(self, catalog):
        models = catalog.get("data", [])
        if not models:
            self.notes.add("response_mode_fallback", provider=self.name, mode=self.mode)
            return None, None
        default = next((m for m in models if m.get("isDefault")), models[0])
        selected = default
        if self.mode == "fast":
            selected = next((m for m in models if any(w in m.get("model", "") for w in ("mini", "spark"))), default)
        efforts = [e.get("reasoningEffort") for e in selected.get("supportedReasoningEfforts", [])]
        preferred = ("low", "minimal", "none", "medium") if self.mode == "fast" else ("high", "xhigh", "medium")
        effort = next((e for e in preferred if e in efforts), None)
        return selected.get("model"), effort

    def step(self, message):
        context = json.dumps(self.history[-20:], ensure_ascii=False)
        result = self._ask(self.system, "Previous exchanges:\n" + context + "\nCurrent input:\n" + message, self.schema)
        self.history.extend([{"role": "user", "content": message}, {"role": "assistant", "content": result.data}])
        self.history = self.history[-20:]
        return result

    def prepare(self, system, message, schema):
        return self._ask(system, message, schema, timeout=180)

    def summarize(self, system, message):
        return self._ask(system, message, timeout=180)

    explain = summarize
    spot = summarize
    translate = summarize
    recap = summarize
    brief = summarize
    followup = summarize

    def research(self, system, message):
        raise ProviderUnavailable("Web research is not yet supported for this subscription; use a Claude account to research a brief")

    def look(self, system, message, image, media_type):
        return self._ask(system, message, image=image, media_type=media_type)

    def check(self):
        return self._ask("Reply with exactly OK. Do not use tools.", "ping")

    def take_notes(self):
        return self.notes.take()

    def close(self):
        with self._lock:
            self._closed = True
            active = list(self._active)
        for rpc in active:
            rpc.close()
        if self._workspace:
            self._workspace.cleanup()


def account_action(action: str, provider: str, folder: Path) -> dict | None:
    cli = executable(provider)
    prepare_profile(provider, folder)
    env = environment(provider, folder, cli)
    if action == "login":
        argv = [str(cli), "login"] if provider == "codex" else acp_args(cli, folder) + ["--login"]
        os.execve(argv[0], argv, env)
    if provider == "codex":
        argv = [str(cli), "logout"] if action == "logout" else [str(cli), "login", "status"]
        proc = subprocess.run(argv, env=env, capture_output=True, timeout=30)
        ok = proc.returncode == 0
    else:
        with tempfile.TemporaryDirectory(prefix="callcoach-account-") as cwd:
            rpc = Rpc(acp_args(cli, folder), env, cwd)
            try:
                deadline = time.monotonic() + 30
                rpc.request("initialize", {"protocolVersion": 1, "clientCapabilities": {},
                            "clientInfo": {"name": "callcoach", "version": "0.1.0"}}, deadline)
                if action != "logout":
                    rpc.request("authenticate", {"methodId": "oauth-personal"}, deadline)
                rpc.request("logout" if action == "logout" else "session/new",
                            {} if action == "logout" else {"cwd": cwd, "mcpServers": []}, deadline)
                ok = True
            finally:
                rpc.close()
    return {"name": folder.name, "logged_out" if action == "logout" else "logged_in": ok,
            "message": "" if ok else "Sign in to this account"}
