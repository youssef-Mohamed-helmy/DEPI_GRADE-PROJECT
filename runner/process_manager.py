import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from sandbox import RUNS_DIR, ParamError, build_args

TOOL_TIMEOUT = 300  # seconds per tool
MAX_CONCURRENT = 4  # tool processes at once
KILL_GRACE = 5  # seconds between terminate and kill

_SENSITIVE_MARKERS = ("key", "password", "token", "secret")


def _is_sensitive_key(name: str) -> bool:
    lowered = name.lower()
    return any(marker in lowered for marker in _SENSITIVE_MARKERS)


def redact_params(params: dict | None) -> dict:
    if not params:
        return {}
    return {
        k: ("<REDACTED>" if _is_sensitive_key(str(k)) else v)
        for k, v in params.items()
    }


def _sanitize_text(text: str, secrets: list[str]) -> str:
    cleaned = text
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "<REDACTED>")
    return cleaned


def terminate(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name != "nt" and proc.pid:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        else:
            proc.terminate()
    except ProcessLookupError:
        return
    except OSError:
        proc.terminate()

    try:
        proc.wait(KILL_GRACE)
    except subprocess.TimeoutExpired:
        try:
            if os.name != "nt" and proc.pid:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            else:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    capture_output=True,
                    check=False,
                )
                proc.kill()
        except ProcessLookupError:
            pass
        except OSError:
            proc.kill()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass


class Run:
    def __init__(self, run_id: str, platform: str, requests, secrets: list[str] | None = None):
        self.run_id = run_id
        self.platform = platform
        self.created_at = int(time.time())
        self.status = "running"
        self.secrets = [s for s in (secrets or []) if s]
        self.tools = [
            {
                "id": r.id,
                "params": redact_params(r.params),
                "status": "queued",
                "exit_code": None,
            }
            for r in requests
        ]
        self.events: list[dict] = []
        self.files: dict[tuple[str, str], Path] = {}
        self.procs: dict[str, subprocess.Popen] = {}
        self.stop_requested = False
        self.pending = len(requests)
        self.finished = threading.Event()
        self.lock = threading.Lock()

    def emit(self, type_: str, tool_id: str | None = None, message: str = "", level: str = "info") -> None:
        safe_message = _sanitize_text(message, self.secrets)
        event = {
            "ts": int(time.time()),
            "run_id": self.run_id,
            "tool_id": tool_id,
            "type": type_,
            "level": level,
            "message": safe_message,
        }
        with self.lock:
            self.events.append(event)

    def get_events_since(self, index: int) -> list[dict]:
        with self.lock:
            return list(self.events[index:])

    def to_dict(self) -> dict:
        with self.lock:
            tools_snapshot = [
                {
                    "id": t["id"],
                    "params": redact_params(t.get("params")),
                    "status": t["status"],
                    "exit_code": t["exit_code"],
                }
                for t in self.tools
            ]
            status = self.status
        return {
            "run_id": self.run_id,
            "platform": self.platform,
            "status": status,
            "created_at": self.created_at,
            "tools": tools_snapshot,
        }

    def to_summary_dict(self) -> dict:
        with self.lock:
            tools_summary = [
                {
                    "id": t["id"],
                    "status": t["status"],
                    "exit_code": t["exit_code"],
                }
                for t in self.tools
            ]
            status = self.status
        return {
            "run_id": self.run_id,
            "platform": self.platform,
            "status": status,
            "created_at": self.created_at,
            "tools": tools_summary,
        }


class ProcessManager:
    def __init__(self, tools_dir: Path):
        self.tools_dir = tools_dir
        self.runs: dict[str, Run] = {}
        self._slots = threading.BoundedSemaphore(MAX_CONCURRENT)

    def list_runs_newest_first(self) -> list[dict]:
        runs_list = list(self.runs.values())
        runs_list.reverse()
        return [r.to_summary_dict() for r in runs_list]

    def start_run(self, platform: str, requests, manifests: dict) -> Run:
        ids = [r.id for r in requests]
        if len(set(ids)) != len(ids):
            raise ParamError("each tool can appear only once per run")

        run_id = uuid.uuid4().hex
        collected_secrets: list[str] = []
        encryptor_secret = os.environ.get("PERSON4_ENCRYPTOR_KEY")
        if encryptor_secret:
            collected_secrets.append(encryptor_secret)

        jobs = []
        for req in requests:
            for k, v in (req.params or {}).items():
                if _is_sensitive_key(str(k)) and isinstance(v, str) and v and not v.startswith("env:"):
                    collected_secrets.append(v)
            out_dir = (RUNS_DIR / run_id / req.id).resolve()
            manifest = manifests[req.id]
            jobs.append((manifest, out_dir, build_args(manifest, req.params or {}, out_dir)))

        run = Run(run_id, platform, requests, secrets=collected_secrets)
        self.runs[run_id] = run
        for state, (manifest, out_dir, args) in zip(run.tools, jobs):
            threading.Thread(
                target=self._run_tool,
                args=(run, state, manifest, out_dir, args),
                daemon=True,
            ).start()
        return run

    def stop_run(self, run_id: str) -> Run | None:
        run = self.runs.get(run_id)
        if run is None:
            return None
        run.stop_requested = True
        with run.lock:
            procs = list(run.procs.values())
        for proc in procs:
            terminate(proc)
        run.finished.wait(KILL_GRACE + 2)
        return run

    def _build_child_env(self, tool_id: str, out_dir: Path) -> dict[str, str]:
        env = dict(os.environ)
        env.pop("PERSON4_ENCRYPTOR_KEY", None)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["ORCHESTRATOR_ARTIFACTS_DIR"] = str(out_dir.resolve())
        if tool_id == "file_encryptor" and os.environ.get("PERSON4_ENCRYPTOR_KEY"):
            env["PERSON4_ENCRYPTOR_KEY"] = os.environ["PERSON4_ENCRYPTOR_KEY"]
        return env

    def _run_tool(self, run: Run, state: dict, manifest: dict, out_dir: Path, args: list[str]) -> None:
        with self._slots:
            status = self._execute(run, state, manifest, out_dir, args)
        with run.lock:
            state["status"] = status
        run.emit("status", state["id"], status)
        with run.lock:
            run.pending -= 1
            last = run.pending == 0
            if last:
                if run.stop_requested:
                    run.status = "stopped"
                elif any(t["status"] == "error" for t in run.tools):
                    run.status = "error"
                else:
                    run.status = "done"
                final_status = run.status
        if last:
            run.emit("done", None, final_status)
            run.finished.set()

    def _execute(self, run: Run, state: dict, manifest: dict, out_dir: Path, args: list[str]) -> str:
        tid = state["id"]
        if run.stop_requested:
            return "stopped"
        entry = (self.tools_dir / tid / manifest["entrypoint"]).resolve()
        if manifest.get("runtime") != "python3" or not entry.is_file():
            run.emit("error", tid, "bad runtime or entrypoint", "error")
            return "error"

        out_dir.mkdir(parents=True, exist_ok=True)
        child_env = self._build_child_env(tid, out_dir)
        popen_kwargs: dict = {
            "cwd": str(out_dir),
            "env": child_env,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True

        try:
            proc = subprocess.Popen(
                [sys.executable, "-u", str(entry), *args],
                **popen_kwargs,
            )
        except OSError as exc:
            run.emit("error", tid, f"could not start: {exc}", "error")
            return "error"

        with run.lock:
            run.procs[tid] = proc
            state["status"] = "running"
        run.emit("status", tid, "running")
        if run.stop_requested:
            terminate(proc)

        readers = [
            threading.Thread(target=self._pump, args=(run, tid, proc.stdout, "info"), daemon=True),
            threading.Thread(target=self._pump, args=(run, tid, proc.stderr, "warning"), daemon=True),
        ]
        for r in readers:
            r.start()

        timed_out = threading.Event()

        def on_timeout():
            timed_out.set()
            run.emit("log", tid, f"timeout after {TOOL_TIMEOUT}s, terminating", "error")
            terminate(proc)

        timer = threading.Timer(TOOL_TIMEOUT, on_timeout)
        timer.start()
        exit_code = proc.wait()
        timer.cancel()
        with run.lock:
            state["exit_code"] = exit_code
        for r in readers:
            r.join()
        with run.lock:
            run.procs.pop(tid, None)

        for f in sorted(out_dir.rglob("*")):
            if f.is_file():
                resolved_file = f.resolve()
                if resolved_file.is_relative_to(out_dir.resolve()):
                    name = resolved_file.relative_to(out_dir.resolve()).as_posix()
                    with run.lock:
                        run.files[(tid, name)] = resolved_file
                    run.emit("artifact", tid, name)

        if run.stop_requested:
            return "stopped"
        if timed_out.is_set():
            return "error"
        if exit_code != 0:
            run.emit("error", tid, f"exited with code {exit_code}", "error")
            return "error"
        return "done"

    @staticmethod
    def _pump(run: Run, tid: str, stream, level: str) -> None:
        for line in stream:
            line = line.rstrip("\r\n")
            if line:
                run.emit("log", tid, line, level)
        stream.close()