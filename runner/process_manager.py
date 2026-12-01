import itertools
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from sandbox import RUNS_DIR, ParamError, build_args

TOOL_TIMEOUT = 300  # seconds per tool
MAX_CONCURRENT = 4  # tool processes at once
KILL_GRACE = 5  # seconds between terminate and kill


def terminate(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()  # polite first
    try:
        proc.wait(KILL_GRACE)
    except subprocess.TimeoutExpired:
        proc.kill()  # then force


class Run:
    def __init__(self, run_id, platform, requests):
        self.run_id = run_id
        self.platform = platform
        self.created_at = int(time.time())
        self.status = "running"
        self.tools = [
            {"id": r.id, "params": r.params, "status": "queued", "exit_code": None}
            for r in requests
        ]
        self.events: list[dict] = []
        self.files: dict[tuple[str, str], Path] = {}
        self.procs: dict[str, subprocess.Popen] = {}
        self.stop_requested = False
        self.pending = len(requests)
        self.finished = threading.Event()
        self.lock = threading.Lock()

    def emit(self, type_, tool_id=None, message="", level="info"):
        event = {
            "ts": int(time.time()),
            "run_id": self.run_id,
            "tool_id": tool_id,
            "type": type_,
            "level": level,
            "message": message,
        }
        with self.lock:
            self.events.append(event)

    def to_dict(self):
        return {
            "run_id": self.run_id,
            "platform": self.platform,
            "status": self.status,
            "created_at": self.created_at,
            "tools": self.tools,
        }


class ProcessManager:
    def __init__(self, tools_dir: Path):
        self.tools_dir = tools_dir
        self.runs: dict[str, Run] = {}
        self._counter = itertools.count(1)
        self._slots = threading.BoundedSemaphore(MAX_CONCURRENT)

    def start_run(self, platform, requests, manifests) -> Run:
        ids = [r.id for r in requests]
        if len(set(ids)) != len(ids):
            raise ParamError("each tool can appear only once per run")
        run_id = f"r_{next(self._counter)}"
        jobs = []
        for req in requests:  # validate everything before launching anything
            out_dir = RUNS_DIR / run_id / req.id
            manifest = manifests[req.id]
            jobs.append((manifest, out_dir, build_args(manifest, req.params, out_dir)))

        run = Run(run_id, platform, requests)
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
        for proc in list(run.procs.values()):
            terminate(proc)
        run.finished.wait(KILL_GRACE + 2)
        return run

    # ---- internals ----
    def _run_tool(self, run, state, manifest, out_dir, args):
        with self._slots:  # caps concurrent processes
            status = self._execute(run, state, manifest, out_dir, args)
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
            run.emit("done", None, run.status)
            run.finished.set()

    def _execute(self, run, state, manifest, out_dir, args) -> str:
        tid = state["id"]
        if run.stop_requested:
            return "stopped"
        entry = (self.tools_dir / tid / manifest["entrypoint"]).resolve()
        if manifest.get("runtime") != "python3" or not entry.is_file():
            run.emit("error", tid, "bad runtime or entrypoint", "error")
            return "error"

        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.Popen(
                [sys.executable, "-u", str(entry), *args],
                cwd=out_dir,
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as exc:
            run.emit("error", tid, f"could not start: {exc}", "error")
            return "error"

        run.procs[tid] = proc
        state["status"] = "running"
        run.emit("status", tid, "running")
        if run.stop_requested:  # stop arrived while we were starting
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
        state["exit_code"] = proc.wait()
        timer.cancel()
        for r in readers:
            r.join()
        run.procs.pop(tid, None)

        for f in sorted(out_dir.rglob("*")):
            if f.is_file():
                name = f.relative_to(out_dir).as_posix()
                run.files[(tid, name)] = f
                run.emit("artifact", tid, name)

        if run.stop_requested:
            return "stopped"
        if timed_out.is_set():
            return "error"
        if state["exit_code"] != 0:
            run.emit("error", tid, f"exited with code {state['exit_code']}", "error")
            return "error"
        return "done"

    @staticmethod
    def _pump(run, tid, stream, level):
        for line in stream:  # every stdout line becomes one log event
            line = line.rstrip()
            if line:
                run.emit("log", tid, line, level)
        stream.close()