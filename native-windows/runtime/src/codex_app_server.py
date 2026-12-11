from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional


APP_NAME = "School Schedule AI"
APP_CODEX_HOME_NAME = "CodexHome"
REQUEST_TIMEOUT_SECONDS = 30
TURN_TIMEOUT_SECONDS = 900


class CodexAppServerError(RuntimeError):
    pass


@dataclass(frozen=True)
class CodexBinary:
    path: str
    version: str


def _is_command_script(path: str) -> bool:
    return os.name == "nt" and Path(path).suffix.lower() in {".cmd", ".bat"}


def _codex_command(path: str, args: list[str]) -> list[str]:
    if not _is_command_script(path):
        return [path, *args]
    comspec = os.environ.get("COMSPEC") or "cmd.exe"
    return [comspec, "/d", "/s", "/c", subprocess.list2cmdline([path, *args])]


def _terminate_process_tree(proc: subprocess.Popen[Any]) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            proc.send_signal(signal.CTRL_BREAK_EVENT)
            proc.wait(timeout=2)
            return
        except (AttributeError, OSError, subprocess.TimeoutExpired):
            pass
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        if proc.poll() is None:
            proc.kill()
        return
    if hasattr(os, "killpg"):
        os.killpg(proc.pid, signal.SIGTERM)
    else:
        proc.terminate()


def app_support_dir() -> Path:
    override = os.getenv("SCHOOL_SCHEDULE_CODEX_SESSION_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    desktop_bridge_dir = os.getenv("SCHOOL_SCHEDULE_DESKTOP_BRIDGE_DIR", "").strip()
    if desktop_bridge_dir:
        return Path(desktop_bridge_dir).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return base / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / APP_NAME


def app_codex_home() -> Path:
    override = os.getenv("SCHOOL_SCHEDULE_CODEX_HOME", "").strip()
    if override:
        return Path(override).expanduser()
    return app_support_dir() / APP_CODEX_HOME_NAME


def app_codex_workspace() -> Path:
    path = app_support_dir() / "CodexRuntimeWorkspace"
    path.mkdir(parents=True, exist_ok=True)
    return path


def resolve_codex_binary() -> CodexBinary:
    candidates: list[str] = []
    env_path = os.getenv("SCHOOL_SCHEDULE_CODEX_BINARY", "").strip()
    if env_path:
        candidates.append(env_path)

    if os.name == "nt":
        local_app_data = Path(os.environ.get("LOCALAPPDATA") or "")
        program_files = [Path(os.environ.get("ProgramFiles") or ""), Path(os.environ.get("ProgramFiles(x86)") or "")]
        candidates.extend(
            str(candidate)
            for candidate in [
                local_app_data / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe",
                Path.home() / ".local" / "bin" / "codex.exe",
                local_app_data / "Programs" / "Codex" / "codex.exe",
                local_app_data / "Programs" / "ChatGPT" / "resources" / "codex-cli" / "codex.exe",
                local_app_data / "Programs" / "ChatGPT" / "resources" / "codex-cli" / "codex.cmd",
                *(root / "Codex" / "codex.exe" for root in program_files if str(root)),
                *(root / "ChatGPT" / "resources" / "codex-cli" / "codex.exe" for root in program_files if str(root)),
            ]
        )
    else:
        candidates.extend(
            [
                "/Applications/Codex.app/Contents/Resources/codex",
                "/Applications/Codex.app/Contents/MacOS/codex",
                "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
                "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
                "/Applications/ChatGPT.app/Contents/Resources/codex-cli/codex",
            ]
        )

    path_from_shell = shutil.which("codex")
    if path_from_shell:
        candidates.append(path_from_shell)

    seen: set[str] = set()
    failures: list[str] = []
    for candidate in candidates:
        path = str(Path(candidate).expanduser())
        if path in seen:
            continue
        seen.add(path)
        if not os.path.isfile(path) or (os.name != "nt" and not os.access(path, os.X_OK)):
            continue
        try:
            result = subprocess.run(
                _codex_command(path, ["--version"]),
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
        except Exception as exc:
            failures.append(f"{path}: {exc}")
            continue
        if result.returncode == 0:
            version = (result.stdout or result.stderr).strip().splitlines()[0].strip()
            return CodexBinary(path=path, version=version or "codex")
        failures.append(f"{path}: {(result.stderr or result.stdout).strip()}")

    detail = "; ".join(failures[-3:]) if failures else "Δεν βρέθηκε εκτελέσιμο Codex CLI."
    platform_name = "Windows" if os.name == "nt" else "Mac"
    raise CodexAppServerError(
        f"Δεν βρέθηκε λειτουργικό official Codex runtime στο {platform_name}. "
        "Άνοιξε/ενημέρωσε το ChatGPT ή εγκατέστησε Codex, και δοκίμασε ξανά. "
        f"Λεπτομέρειες: {detail}"
    )


def codex_environment() -> dict[str, str]:
    env = os.environ.copy()
    home = app_codex_home()
    home.mkdir(parents=True, exist_ok=True)
    env["CODEX_HOME"] = str(home)
    for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID"):
        env.pop(key, None)
    env.setdefault("NO_COLOR", "1")
    return env


def _friendly_error(message: str) -> str:
    text = str(message or "").strip()
    lower = text.lower()
    if not text:
        return "Η σύνδεση Codex απέτυχε χωρίς αναλυτικό μήνυμα."
    if "nodename nor servname" in lower or "failed to resolve" in lower or "dns" in lower:
        return "Δεν μπόρεσα να βρω τον server σύνδεσης της OpenAI. Έλεγξε internet/DNS και δοκίμασε ξανά."
    if "timed out" in lower or "timeout" in lower:
        return "Η σύνδεση με OpenAI/Codex άργησε υπερβολικά. Έλεγξε το internet και δοκίμασε ξανά."
    if "unauthorized" in lower or "401" in lower:
        return "Η σύνδεση OpenAI/Codex δεν είναι πλέον έγκυρη. Κάνε ξανά σύνδεση από τις Ρυθμίσεις."
    if "enoent" in lower:
        return "Το εγκατεστημένο Codex runtime δεν είναι πλήρες. Ενημέρωσε το ChatGPT/Codex και δοκίμασε ξανά."
    return text


class CodexAppServerClient(AbstractContextManager["CodexAppServerClient"]):
    def __init__(self) -> None:
        binary = resolve_codex_binary()
        self.binary = binary
        command_args = [
            "app-server",
            "--listen",
            "stdio://",
            "-c",
            'cli_auth_credentials_store="keyring"',
            "-c",
            "analytics.enabled=false",
            "-c",
            "features.fast_mode=true",
            "-c", 'forced_login_method="chatgpt"',
            "-c", "features.shell_tool=false",
            "-c", "features.unified_exec=false",
            "-c", "features.apply_patch_freeform=false",
            "-c", "features.code_mode.enabled=false",
            "-c", "features.js_repl=false",
            "-c", "features.multi_agent=false",
            "-c", "features.apps=false",
            "-c", "features.plugins=false",
            "-c", "project_doc_max_bytes=0",
            "-c", 'history.persistence="none"',
            "-c", 'web_search="disabled"',
        ]
        command = _codex_command(binary.path, command_args)
        popen_kwargs: dict[str, Any] = {"start_new_session": True}
        if os.name == "nt":
            popen_kwargs = {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
        self.proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=codex_environment(),
            cwd=app_codex_workspace(),
            **popen_kwargs,
        )
        self._next_id = 1
        self._stderr_lines: list[str] = []
        self._pending_by_id: dict[Any, dict[str, Any]] = {}
        self._pending_notifications: list[dict[str, Any]] = []
        self._messages: queue.Queue[Optional[dict[str, Any]]] = queue.Queue()
        self._completed_text: list[str] = []
        self._stdout_thread = threading.Thread(target=self._drain_stdout, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_thread.start()
        try:
            self.request("initialize", {
                "clientInfo": {
                    "name": "school-schedule-ai",
                    "title": APP_NAME,
                    "version": "1.0",
                },
                "capabilities": {
                    "experimentalApi": True,
                    "optOutNotificationMethods": [],
                },
            })
            self._write({"method": "initialized", "params": {}})
        except Exception:
            self.close()
            raise

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        proc = getattr(self, "proc", None)
        if not proc:
            return
        if proc.poll() is None:
            _terminate_process_tree(proc)
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                if os.name != "nt" and hasattr(os, "killpg"):
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
                proc.wait(timeout=2)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()

    def _drain_stdout(self) -> None:
        assert self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(message, dict):
                    self._messages.put(message)
        finally:
            self._messages.put(None)

    def _drain_stderr(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            line = line.strip()
            if line:
                self._stderr_lines.append(line)
                del self._stderr_lines[:-20]

    def request(self, method: str, params: Any = None, *, timeout: float = REQUEST_TIMEOUT_SECONDS) -> Any:
        request_id = self._next_id
        self._next_id += 1
        payload: dict[str, Any] = {"id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        self._write(payload)
        deadline = time.time() + timeout
        while time.time() < deadline:
            pending = self._pending_by_id.pop(request_id, None)
            if pending is not None:
                if "error" in pending:
                    raise CodexAppServerError(_friendly_error(json.dumps(pending["error"], ensure_ascii=False)))
                return pending.get("result")
            message = self._read_message(deadline)
            if message is None:
                continue
            if message.get("id") != request_id:
                self._stash_message(message)
                continue
            if "error" in message:
                raise CodexAppServerError(_friendly_error(json.dumps(message["error"], ensure_ascii=False)))
            return message.get("result")
        raise CodexAppServerError(_friendly_error("timeout"))

    def read_until_notification(self, method: str, *, timeout: float) -> Optional[dict[str, Any]]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            for index, pending in enumerate(self._pending_notifications):
                if pending.get("method") == method:
                    self._pending_notifications.pop(index)
                    params = pending.get("params")
                    return params if isinstance(params, dict) else {}
            message = self._read_message(deadline)
            if not message:
                continue
            if message.get("method") == method:
                params = message.get("params")
                return params if isinstance(params, dict) else {}
            self._stash_message(message)
        return None

    def collect_turn_text(self, thread_id: str, turn_id: Optional[str]) -> str:
        return "\n\n".join(self._completed_text)

    def _write(self, payload: dict[str, Any]) -> None:
        if self.proc.poll() is not None:
            raise CodexAppServerError(_friendly_error("Το Codex app-server έκλεισε απρόσμενα."))
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def _read_message(self, deadline: float) -> Optional[dict[str, Any]]:
        try:
            message = self._messages.get(timeout=max(0, deadline - time.time()))
        except queue.Empty:
            return None
        if message is None:
            raise CodexAppServerError("Το Codex σταμάτησε πριν ολοκληρωθεί η επικοινωνία. Δοκίμασε ξανά.")
        return message

    def _stash_message(self, message: dict[str, Any]) -> None:
        if "id" in message and "method" in message:
            self._write({"id": message["id"], "error": {"code": -32601, "message": "This client does not grant tool access."}})
            return
        if "id" in message:
            self._pending_by_id[message["id"]] = message
            return
        if "method" in message:
            if message["method"] == "item/completed":
                item = (message.get("params") or {}).get("item") or {}
                if item.get("type") == "agentMessage" and item.get("phase") in (None, "final_answer"):
                    text = str(item.get("text") or "").strip()
                    if text:
                        self._completed_text.append(text)
            self._pending_notifications.append(message)
            del self._pending_notifications[:-50]


def account_status() -> dict[str, Any]:
    try:
        with CodexAppServerClient() as client:
            account = client.request("account/read", {"refreshToken": True})
            details = account.get("account") if isinstance(account, dict) else None
            authenticated = isinstance(details, dict) and details.get("type") == "chatgpt"
            if authenticated:
                client.request("account/rateLimits/read", {})
            message = "Η σύνδεση OpenAI/Codex είναι ενεργή." if authenticated else "Χρειάζεται σύνδεση OpenAI/Codex."
            return {
                "configured": authenticated,
                "available": True,
                "authenticated": authenticated,
                "mode": "chatgpt",
                "auth_source": "codex_app_server",
                "info": message,
                "account": details,
                "codex_binary": client.binary.path,
                "codex_version": client.binary.version,
                "codex_home": str(app_codex_home()),
            }
    except CodexAppServerError as exc:
        return {
            "status": "error",
            "configured": False,
            "available": False,
            "authenticated": False,
            "mode": "chatgpt",
            "auth_source": "codex_app_server",
            "info": _friendly_error(str(exc)),
            "error": _friendly_error(str(exc)),
            "codex_home": str(app_codex_home()),
        }


def start_login(wait_for_completion: bool = True) -> dict[str, Any]:
    try:
        with CodexAppServerClient() as client:
            response = client.request(
                "account/login/start",
                {
                    "type": "chatgpt",
                    "appBrand": "chatgpt",
                    "codexStreamlinedLogin": True,
                    "useHostedLoginSuccessPage": True,
                },
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            auth_url = str((response or {}).get("authUrl") or "")
            if auth_url and not _open_auth_url(auth_url):
                return {"status": "error", "message": "Δεν μπόρεσα να ανοίξω τον browser για σύνδεση OpenAI."}
            completed = client.read_until_notification("account/login/completed", timeout=300)
            if completed is None:
                return {
                    "status": "error",
                    "authenticated": False,
                    "message": "Δεν ολοκληρώθηκε η σύνδεση OpenAI/Codex μέσα στον διαθέσιμο χρόνο.",
                }
            if not completed.get("success"):
                return {"status": "error", "authenticated": False, "message": _friendly_error(completed.get("error") or "Η σύνδεση ακυρώθηκε.")}
            status = account_status()
            if status.get("authenticated"):
                return {
                    "status": "success",
                    "authenticated": True,
                    "message": "Η σύνδεση OpenAI/Codex ολοκληρώθηκε.",
                    "account": status.get("account"),
                }
            return {"status": "error", "authenticated": False, "message": status.get("info") or "Η σύνδεση δεν ολοκληρώθηκε."}
    except CodexAppServerError as exc:
        return {"status": "error", "authenticated": False, "message": _friendly_error(str(exc))}


def logout() -> dict[str, Any]:
    try:
        with CodexAppServerClient() as client:
            client.request("account/logout", None)
        return {"status": "success", "authenticated": False, "message": "Έγινε αποσύνδεση OpenAI/Codex για αυτή την εφαρμογή."}
    except CodexAppServerError as exc:
        return {"status": "error", "authenticated": False, "message": _friendly_error(str(exc))}


def list_models() -> dict[str, Any]:
    status = account_status()
    if not status.get("authenticated"):
        return {
            "status": "error",
            "authenticated": False,
            "models": [],
            "message": status.get("info") or "Χρειάζεται σύνδεση OpenAI/Codex.",
        }
    try:
        with CodexAppServerClient() as client:
            models: list[dict[str, Any]] = []
            cursor: Optional[str] = None
            seen_cursors: set[str] = set()
            seen_models: set[str] = set()
            while True:
                response = client.request(
                    "model/list",
                    {"cursor": cursor, "limit": 100, "includeHidden": False},
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )
                for item in (response or {}).get("data") or []:
                    if isinstance(item, dict) and not item.get("hidden"):
                        normalized = normalize_model(item)
                        if normalized["id"] and normalized["id"] not in seen_models:
                            models.append(normalized)
                            seen_models.add(normalized["id"])
                cursor = (response or {}).get("nextCursor")
                if not cursor:
                    break
                if cursor in seen_cursors:
                    raise CodexAppServerError("Η υπηρεσία επέστρεψε μη έγκυρη σελιδοποίηση μοντέλων. Δοκίμασε ανανέωση.")
                seen_cursors.add(cursor)
            return {
                "status": "success",
                "authenticated": True,
                "models": models,
                "fetched_at": int(time.time()),
                "source": "codex_app_server_model_list",
                "codex_home": str(app_codex_home()),
            }
    except CodexAppServerError as exc:
        return {
            "status": "error",
            "authenticated": True,
            "models": [],
            "message": _friendly_error(str(exc)),
            "source": "codex_app_server_model_list",
        }


def normalize_model(item: dict[str, Any]) -> dict[str, Any]:
    service_tiers = []
    for tier in item.get("serviceTiers") or item.get("additionalSpeedTiers") or []:
        if isinstance(tier, dict):
            tier_id = str(tier.get("id") or "").strip()
            if tier_id:
                service_tiers.append(
                    {
                        "id": tier_id,
                        "name": str(tier.get("name") or tier_id),
                        "description": str(tier.get("description") or ""),
                    }
                )
        else:
            tier_id = str(tier or "").strip()
            if tier_id:
                service_tiers.append({"id": tier_id, "name": tier_id, "description": ""})

    efforts = []
    for effort in item.get("supportedReasoningEfforts") or []:
        if isinstance(effort, dict):
            effort_id = str(effort.get("reasoningEffort") or "").strip()
        else:
            effort_id = str(effort or "").strip()
        if effort_id:
            efforts.append(effort_id)

    model_id = str(item.get("id") or item.get("model") or "").strip()
    return {
        "id": model_id,
        "model": str(item.get("model") or model_id),
        "display_name": str(item.get("displayName") or model_id),
        "description": str(item.get("description") or ""),
        "is_default": bool(item.get("isDefault")),
        "supported_reasoning_efforts": efforts,
        "default_reasoning_effort": str(item.get("defaultReasoningEffort") or ""),
        "service_tiers": service_tiers,
        "default_service_tier": item.get("defaultServiceTier"),
        "input_modalities": item.get("inputModalities") or [],
    }


def validate_model_choice(model_id: str, reasoning_effort: str, service_tier: str) -> tuple[Optional[str], Optional[str], str]:
    model = model_id.strip()
    effort = reasoning_effort.strip()
    tier = service_tier.strip()
    catalog = list_models()
    if catalog.get("status") != "success":
        raise CodexAppServerError(catalog.get("message") or "Δεν μπόρεσα να επιβεβαιώσω τα διαθέσιμα μοντέλα.")
    models = catalog.get("models") or []
    selected = None
    if model:
        selected = next((item for item in models if item.get("id") == model or item.get("model") == model), None)
        if not selected:
            raise CodexAppServerError(f"Το μοντέλο {model} δεν είναι διαθέσιμο για αυτόν τον λογαριασμό.")
    else:
        selected = next((item for item in models if item.get("is_default")), models[0] if models else None)
    if not selected:
        raise CodexAppServerError("Δεν υπάρχουν διαθέσιμα μοντέλα για αυτόν τον λογαριασμό.")

    if effort and selected:
        supported = set(selected.get("supported_reasoning_efforts") or [])
        if effort not in supported:
            raise CodexAppServerError(f"Το reasoning effort {effort} δεν υποστηρίζεται από το επιλεγμένο μοντέλο.")
    if tier and tier not in {"default", "standard"} and selected:
        supported_tiers = {item.get("id") for item in selected.get("service_tiers") or []}
        if tier not in supported_tiers:
            raise CodexAppServerError(f"Η ταχύτητα {tier} δεν υποστηρίζεται από το επιλεγμένο μοντέλο.")

    return selected.get("model") or selected["id"], effort or selected.get("default_reasoning_effort") or None, "default" if tier in {"", "standard"} else tier


def _open_auth_url(url: str) -> bool:
    if webbrowser.open(url):
        return True
    if sys.platform == "darwin":
        result = subprocess.run(["/usr/bin/open", url], capture_output=True, text=True, timeout=8, check=False)
        return result.returncode == 0
    if os.name == "nt":
        try:
            os.startfile(url)  # type: ignore[attr-defined]
            return True
        except OSError:
            return False
    return False


def extract_final_text_from_thread_items(response: Any) -> str:
    items = (response or {}).get("data") if isinstance(response, dict) else []
    texts: list[str] = []
    for entry in items or []:
        item = entry.get("item") if isinstance(entry, dict) else entry
        texts.extend(_extract_assistant_text(item))
    return "\n\n".join(part for part in texts if part).strip()


def _extract_assistant_text(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        role = str(value.get("role") or value.get("authorRole") or value.get("author") or "").lower()
        item_type = str(value.get("type") or "").lower()
        if role == "assistant" or "assistant" in item_type:
            for key in ("message", "text", "content", "output", "finalMessage"):
                found.extend(_text_values(value.get(key)))
        for child in value.values():
            found.extend(_extract_assistant_text(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_extract_assistant_text(child))
    return _dedupe(found)


def _text_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, dict):
        out: list[str] = []
        for key in ("text", "content", "message", "output"):
            out.extend(_text_values(value.get(key)))
        return out
    if isinstance(value, list):
        out: list[str] = []
        for child in value:
            out.extend(_text_values(child))
        return out
    return []


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result
