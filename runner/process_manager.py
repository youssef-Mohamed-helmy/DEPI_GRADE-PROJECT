"""Subprocess lifecycle, event capture, and per-run artifact management."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from sandbox import RUNS_DIR, ParamError, build_args

TOOL_TIMEOUT = 300  # seconds per tool
MAX_CONCURRENT = 4  # tool processes at once
KILL_GRACE = 5  # seconds between terminate and kill
SENSITIVE_PARTS = ("key", "password", "passwd", "token", "secret", "credential")


def _redact(value: Any, key: str = "") -> Any:
    if any(part in key.lower() for part in SENSITIVE_PARTS):
        return "<REDACTED>"
    if isinstance(value, dict):
        return {str(k): _redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def terminate(proc: subprocess.Popen) -> None:
    """Terminate a tool and its child processes, escalating after a grace period."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        # Several Windows tools may launch helpers such as ADB. Stop the whole
        # process tree so a stopped/timed-out run does not leave helpers behind.
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=KILL_GRACE,
            )
        except (OSError, subprocess.SubprocessError):
            try:
                proc.terminate()
            except OSError:
                return
        try:
            proc.wait(KILL_GRACE)
        except subprocess.TimeoutExpired:
            proc.kill()
        return

    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.terminate()
        except OSError:
            return
    try:
        proc.wait(KILL_GRACE)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            proc.kill()


class Run:
    def __init__(self, run_id: str, platform: str, requests: list[Any]):
        self.run_id = run_id
        self.platform = platform
        self.created_at = int(time.time())
        self.status = "running"
        self.tools = [
            {"id": request.id, "params": request.params, "status": "queued", "exit_code": None}
            for request in requests
        ]
        self.events: list[dict[str, Any]] = []
        self.files: dict[tuple[str, str], Path] = {}
        self.procs: dict[str, subprocess.Popen] = {}
        self.stop_requested = False
        self.pending = len(requests)
        self.finished = threading.Event()
        self.lock = threading.RLock()
        for tool in self.tools:
            self.emit("status", tool["id"], "queued")

    def emit(self, event_type: str, tool_id: str | None = None, message: str = "", level: str = "info") -> None:
        event = {
            "ts": int(time.time()),
            "run_id": self.run_id,
            "tool_id": tool_id,
            "type": event_type,
            "level": level,
            "message": message,
        }
        with self.lock:
            self.events.append(event)

    def to_dict(self) -> dict[str, Any]:
        with self.lock:
            return {
                "run_id": self.run_id,
                "platform": self.platform,
                "status": self.status,
                "created_at": self.created_at,
                "tools": [
                    {
                        "id": tool["id"],
                        "params": _redact(tool.get("params", {})),
                        "status": tool["status"],
                        "exit_code": tool["exit_code"],
                    }
                    for tool in self.tools
                ],
            }

    def to_history_dict(self) -> dict[str, Any]:
        with self.lock:
            return {
                "run_id": self.run_id,
                "platform": self.platform,
                "status": self.status,
                "created_at": self.created_at,
                "tools": [
                    {"id": tool["id"], "status": tool["status"], "exit_code": tool["exit_code"]}
                    for tool in self.tools
                ],
            }


class ProcessManager:
    def __init__(self, tools_dir: Path):
        self.tools_dir = tools_dir
        self.runs: dict[str, Run] = {}
        self._slots = threading.BoundedSemaphore(MAX_CONCURRENT)
        self._runs_lock = threading.RLock()

    def start_run(
        self,
        platform: str,
        requests: list[Any],
        manifests: dict[str, dict],
        run_id: str | None = None,
    ) -> Run:
        ids = [request.id for request in requests]
        if len(set(ids)) != len(ids):
            raise ParamError("each tool can appear only once per run")
        if "file_encryptor" in ids and not os.environ.get("PERSON4_ENCRYPTOR_KEY"):
            raise ParamError("PERSON4_ENCRYPTOR_KEY must be configured in the local Runner environment before file_encryptor runs")
        run_id = run_id or f"r_{uuid.uuid4().hex}"
        if not re.fullmatch(r"r_[a-f0-9]{32}", run_id):
            raise ParamError("invalid run_id")
        jobs = []
        for request in requests:  # validate everything before launching anything
            manifest = manifests[request.id]
            out_dir = RUNS_DIR / run_id / request.id
            jobs.append((manifest, out_dir, build_args(manifest, request.params, out_dir)))

        run = Run(run_id, platform, requests)
        with self._runs_lock:
            self.runs[run_id] = run
        for state, (manifest, out_dir, args) in zip(run.tools, jobs):
            threading.Thread(
                target=self._run_tool,
                args=(run, state, manifest, out_dir, args),
                daemon=True,
                name=f"tool-{run_id}-{state['id']}",
            ).start()
        return run

    def list_runs(self) -> list[dict[str, Any]]:
        with self._runs_lock:
            runs = list(self.runs.values())
        runs.reverse()  # dictionaries preserve insertion order; newest run is the last inserted
        return [run.to_history_dict() for run in runs]

    def stop_run(self, run_id: str) -> Run | None:
        with self._runs_lock:
            run = self.runs.get(run_id)
        if run is None:
            return None
        with run.lock:
            if run.finished.is_set():
                return run
            run.stop_requested = True
            processes = list(run.procs.values())
        for proc in processes:
            terminate(proc)
        run.finished.wait(KILL_GRACE + 2)
        return run

    def _run_tool(self, run: Run, state: dict, manifest: dict, out_dir: Path, args: list[str]) -> None:
        try:
            with self._slots:
                status = self._execute(run, state, manifest, out_dir, args)
        except Exception as exc:  # noqa: BLE001 - isolate unexpected tool failures and always finalize the run.
            run.emit("error", state["id"], f"internal Runner error: {type(exc).__name__}", "error")
            status = "error"
        with run.lock:
            state["status"] = status
            run.emit("status", state["id"], status)
            run.pending -= 1
            last = run.pending == 0
            if last:
                if run.stop_requested:
                    run.status = "stopped"
                elif any(tool["status"] == "error" for tool in run.tools):
                    run.status = "error"
                else:
                    run.status = "done"
                run.emit("done", None, run.status)
                run.finished.set()

    def _execute(self, run: Run, state: dict, manifest: dict, out_dir: Path, args: list[str]) -> str:
        tool_id = state["id"]
        with run.lock:
            if run.stop_requested:
                return "stopped"
        entry = (self.tools_dir / tool_id / manifest["entrypoint"]).resolve()
        tool_root = (self.tools_dir / tool_id).resolve()
        if manifest.get("runtime") != "python3" or not entry.is_file() or not entry.is_relative_to(tool_root):
            run.emit("error", tool_id, "invalid runtime or entrypoint", "error")
            return "error"

        run_root = RUNS_DIR / run.run_id
        try:
            # Validate the existing roots first, then create each concrete directory
            # before resolving it. On Windows, resolving several not-yet-created
            # sibling paths concurrently can yield inconsistent canonical prefixes
            # (notably when the workspace is under OneDrive), causing valid tool
            # directories to be mistaken for paths outside sandbox/runs.
            if RUNS_DIR.is_symlink() or run_root.is_symlink() or out_dir.is_symlink():
                raise ValueError("run artifact directories cannot be symlinks")

            sandbox_root = RUNS_DIR.parent.resolve(strict=True)
            runs_root = RUNS_DIR.resolve(strict=True)
            if runs_root.parent != sandbox_root:
                raise ValueError("sandbox/runs is not a direct child of sandbox")

            if run_root.parent != RUNS_DIR or out_dir.parent != run_root:
                raise ValueError("invalid run artifact directory layout")

            run_root.mkdir(parents=False, exist_ok=True)
            if run_root.is_symlink():
                raise ValueError("run directory cannot be a symlink")
            resolved_run_root = run_root.resolve(strict=True)
            if resolved_run_root.parent != runs_root:
                raise ValueError("run directory escaped sandbox/runs")

            out_dir.mkdir(parents=False, exist_ok=True)
            if out_dir.is_symlink():
                raise ValueError("tool artifact directory cannot be a symlink")
            resolved_out_dir = out_dir.resolve(strict=True)
            if resolved_out_dir.parent != resolved_run_root:
                raise ValueError("tool artifact directory escaped its run directory")
        except (OSError, RuntimeError, ValueError) as exc:
            run.emit("error", tool_id, f"invalid run artifact directory: {exc}", "error")
            return "error"
        child_env = os.environ.copy()
        encryption_secret = child_env.pop("PERSON4_ENCRYPTOR_KEY", None)
        # Cloud credentials belong only to the trusted Agent/broker process.
        # Tool subprocesses receive the minimal Runner contract, never the Agent
        # bearer token, session secret, access password, or cloud endpoint.
        for name in tuple(child_env):
            if name.startswith("ORBIT_"):
                child_env.pop(name, None)
        child_env.update(
            {
                "PYTHONUNBUFFERED": "1",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUTF8": "1",
                "ORCHESTRATOR_ARTIFACTS_DIR": str(out_dir.resolve()),
            }
        )
        if tool_id == "file_encryptor" and encryption_secret is not None:
            child_env["PERSON4_ENCRYPTOR_KEY"] = encryption_secret

        try:
            proc = subprocess.Popen(
                [sys.executable, "-u", str(entry), *args],
                cwd=out_dir,
                env=child_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                start_new_session=(os.name != "nt"),
            )
        except OSError as exc:
            run.emit("error", tool_id, f"could not start: {exc}", "error")
            return "error"

        with run.lock:
            run.procs[tool_id] = proc
            state["status"] = "running"
            should_stop = run.stop_requested
        run.emit("status", tool_id, "running")
        if should_stop:
            terminate(proc)

        secret_value = child_env.get("PERSON4_ENCRYPTOR_KEY", "") if tool_id == "file_encryptor" else ""
        readers = [
            threading.Thread(target=self._pump, args=(run, tool_id, proc.stdout, "info", secret_value), daemon=True),
            threading.Thread(target=self._pump, args=(run, tool_id, proc.stderr, "warning", secret_value), daemon=True),
        ]
        for reader in readers:
            reader.start()

        timed_out = threading.Event()

        def on_timeout() -> None:
            timed_out.set()
            run.emit("error", tool_id, f"tool timed out after {TOOL_TIMEOUT} seconds", "error")
            terminate(proc)

        timer = threading.Timer(TOOL_TIMEOUT, on_timeout)
        timer.daemon = True
        timer.start()
        state["exit_code"] = proc.wait()
        timer.cancel()
        for reader in readers:
            reader.join()
        with run.lock:
            run.procs.pop(tool_id, None)

        for file_path in sorted(out_dir.rglob("*")):
            if file_path.is_symlink() or not file_path.is_file():
                continue
            resolved = file_path.resolve()
            if not resolved.is_relative_to(out_dir.resolve()):
                continue
            name = file_path.relative_to(out_dir).as_posix()
            with run.lock:
                run.files[(tool_id, name)] = resolved
            run.emit("artifact", tool_id, name)

        with run.lock:
            if run.stop_requested:
                return "stopped"
        if timed_out.is_set() or state["exit_code"] != 0:
            if not timed_out.is_set():
                run.emit("error", tool_id, f"exited with code {state['exit_code']}", "error")
            return "error"
        return "done"

    @staticmethod
    def _pump(run: Run, tool_id: str, stream, level: str, secret_value: str = "") -> None:
        if stream is None:
            return
        try:
            for line in stream:
                line = line.rstrip()
                if line:
                    if secret_value:
                        line = line.replace(secret_value, "<REDACTED>")
                    run.emit("log", tool_id, line, level)
        finally:
            stream.close()
