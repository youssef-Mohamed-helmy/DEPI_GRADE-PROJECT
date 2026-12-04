"use client";

import { type FormEvent, type MouseEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

type Platform = "windows" | "linux" | "android";
type ParamType = "path" | "string" | "number" | "bool";
type ParamSpec = {
  key: string;
  type: ParamType;
  required: boolean;
  default?: string | number | boolean;
  choices?: Array<string | number | boolean>;
};
type Manifest = {
  id: string;
  name: string;
  platforms: Platform[];
  params: ParamSpec[];
  outputs: string[];
};
type EventItem = {
  ts: number;
  run_id: string;
  tool_id: string | null;
  type: "log" | "status" | "artifact" | "done" | "error";
  level: "info" | "warning" | "error";
  message: string;
};
type RunSummary = {
  run_id: string;
  platform: Platform;
  status: string;
  created_at: number;
  tools: Array<{ id: string; status: string; exit_code: number | null }>;
};
type Artifact = { tool_id: string; name: string; size: number };
type AgentSummary = { agent_id: string; hostname: string; platforms: Platform[]; tool_count: number; connected: boolean; last_seen: number };

type FieldValue = string | number | boolean;
type Playbook = {
  id: string;
  platform: Platform;
  label: string;
  title: string;
  description: string;
  toolIds: string[];
  evidence: string;
  boundary: string;
};

type IconName = "windows" | "linux" | "android" | "terminal" | "shield" | "activity" | "history" | "download" | "play" | "stop" | "spark" | "folder" | "arrow";

const API_BASE = (process.env.NEXT_PUBLIC_RUNNER_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const WS_BASE = API_BASE.replace(/^http:/, "ws:").replace(/^https:/, "wss:");
const AUTH_REQUIRED = process.env.NEXT_PUBLIC_ORBIT_AUTH === "true";

function authHeaders(token: string | null): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

const PLATFORMS: Array<{ id: Platform; title: string; subtitle: string; count: string; icon: IconName; className: string; detail: string }> = [
  { id: "windows", title: "Windows", subtitle: "Host intelligence", count: "08 MODULES", icon: "windows", className: "windows", detail: "Processes, persistence, system profile and network visibility." },
  { id: "linux", title: "Linux", subtitle: "Local operations", count: "04 MODULES", icon: "linux", className: "linux", detail: "Device inventory, controlled file tests, packaging and loopback signals." },
  { id: "android", title: "Android", subtitle: "App & device forensics", count: "04 MODULES", icon: "android", className: "android", detail: "Static APK inspection, permission analysis and authorized ADB diagnostics." },
];

const PLAYBOOKS: Playbook[] = [
  {
    id: "windows-baseline",
    platform: "windows",
    label: "START HERE · READ-ONLY",
    title: "Windows endpoint baseline",
    description: "Build a quick picture of this PC: system profile, running processes and current network connections.",
    toolIds: ["sysinfo_windows", "process_lister", "network_conn_checker"],
    evidence: "System profile · process inventory · TCP/UDP connections",
    boundary: "Inventory only. It does not decide that a process or connection is malicious.",
  },
  {
    id: "windows-startup-review",
    platform: "windows",
    label: "STARTUP SURFACE · READ-ONLY",
    title: "Windows startup review",
    description: "Review common startup locations alongside the running process list during an authorized support check.",
    toolIds: ["persistence_checker", "process_lister"],
    evidence: "Run/RunOnce keys · Scheduled Tasks · Startup folders · processes",
    boundary: "Findings are leads for human review, not malware verdicts. Nothing is changed or removed.",
  },
  {
    id: "linux-baseline",
    platform: "linux",
    label: "START HERE · LOCAL INVENTORY",
    title: "Linux device snapshot",
    description: "Collect a compact baseline of the local machine to support troubleshooting and before/after comparisons.",
    toolIds: ["device_info_collector"],
    evidence: "OS · CPU · memory · disks · network interfaces",
    boundary: "Local system inventory only; it is not a vulnerability or malware scan.",
  },
  {
    id: "safe-file-lab",
    platform: "linux",
    label: "TRAINING LAB · TEST DATA ONLY",
    title: "Safe file-handling lab",
    description: "Practice encryption-copy and evidence-packaging workflows using disposable files prepared for the lab.",
    toolIds: ["file_encryptor", "zip_packager"],
    evidence: "Encrypted copies · ZIP package · SHA-256 package manifest",
    boundary: "Inputs must remain under sandbox/test_data. Originals are preserved; this is not ransomware protection.",
  },
  {
    id: "android-apk-review",
    platform: "android",
    label: "PRE-INSTALL · STATIC REVIEW",
    title: "Android APK review",
    description: "Inspect an APK's package metadata, signing details and declared permissions before deciding what to do next.",
    toolIds: ["apk_info", "apk_permission_analyzer"],
    evidence: "Package metadata · signature details · declared permissions",
    boundary: "Static analysis only. The APK is not installed or executed, and permission presence is not proof of abuse.",
  },
  {
    id: "android-device-review",
    platform: "android",
    label: "AUTHORIZED DEVICE · READ-ONLY",
    title: "Android device snapshot",
    description: "Capture a device/build snapshot and a bounded logcat sample from an attached, authorized ADB target.",
    toolIds: ["android_device_info", "logcat_collector"],
    evidence: "Device/build profile · CPU/RAM/storage · selected logcat window",
    boundary: "Requires an authorized device. It does not install apps, clear logs or modify device settings.",
  },
];

const TOOL_META: Record<string, { category: string; description: string; icon: string; accent: string }> = {
  sysinfo_windows: { category: "SYSTEM INTELLIGENCE", description: "Collect a read-only baseline of the Windows host.", icon: "SYS", accent: "blue" },
  process_lister: { category: "PROCESS VISIBILITY", description: "Review running processes and optional executable hashes.", icon: "PROC", accent: "violet" },
  persistence_checker: { category: "STARTUP AUDIT", description: "Inspect selected startup locations without changing them.", icon: "AUD", accent: "amber" },
  network_conn_checker: { category: "NETWORK STATE", description: "Inventory local TCP and UDP connection information.", icon: "NET", accent: "cyan" },
  file_encryptor: { category: "SAFE FILE TEST", description: "Create encrypted copies of disposable sandbox files; originals remain unchanged.", icon: "ENC", accent: "violet" },
  python_listener: { category: "LOOPBACK TEST", description: "Listen on 127.0.0.1 only and record local test connections.", icon: "LST", accent: "cyan" },
  device_info_collector: { category: "DEVICE PROFILE", description: "Collect a local OS, CPU, memory, disk and network baseline.", icon: "DEV", accent: "blue" },
  zip_packager: { category: "EVIDENCE PACKAGE", description: "Package sandbox data with a SHA-256 inventory manifest.", icon: "ZIP", accent: "amber" },
  apk_info: { category: "STATIC APK ANALYSIS", description: "Extract package metadata, signing information and declared components.", icon: "APK", accent: "violet" },
  android_device_info: { category: "AUTHORIZED DEVICE", description: "Read device and build details from an authorized ADB target.", icon: "ADB", accent: "green" },
  apk_permission_analyzer: { category: "PERMISSION REVIEW", description: "Inspect APK permissions and explain sensitive capabilities.", icon: "PERM", accent: "amber" },
  logcat_collector: { category: "DEVICE LOGS", description: "Collect a bounded, read-only logcat snapshot from an authorized device.", icon: "LOG", accent: "cyan" },
};

function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  const common = { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.7, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  if (name === "windows") return <svg {...common}><path d="M3 5.2 10.8 4v7H3zM12.1 3.8 21 2.5V11h-8.9zM3 12.9h7.8v7L3 18.7zM12.1 12.9H21v8.6l-8.9-1.3z" /></svg>;
  if (name === "linux") return <svg {...common}><path d="M12 3c-2.5 0-4 2.1-4 5.2 0 1.4-.6 2.3-1.5 3.3-1.2 1.3-1.6 3.2-.5 4.3.7.7 1.8.7 2.6.2.7 1.3 1.9 2 3.4 2s2.7-.7 3.4-2c.8.5 1.9.5 2.6-.2 1.1-1.1.7-3-.5-4.3-.9-1-1.5-1.9-1.5-3.3C16 5.1 14.5 3 12 3Z"/><path d="M9.5 9.3h.1M14.4 9.3h.1M10 13.1c1.2.7 2.8.7 4 0M8.4 16.2l-2 2.1M15.6 16.2l2 2.1"/></svg>;
  if (name === "android") return <svg {...common}><path d="M7 8.5a5 5 0 0 1 10 0v7H7zM5 9v6M19 9v6M9 3.5 7.5 1.8M15 3.5l1.5-1.7M9.5 11.5h.1M14.4 11.5h.1M9 15.5v4M15 15.5v4"/></svg>;
  if (name === "terminal") return <svg {...common}><rect x="3" y="4" width="18" height="16" rx="3"/><path d="m7 9 3 3-3 3M13 15h4"/></svg>;
  if (name === "shield") return <svg {...common}><path d="M12 3 20 6v5c0 5-3.4 8.2-8 10-4.6-1.8-8-5-8-10V6z"/><path d="m9 12 2 2 4-4"/></svg>;
  if (name === "activity") return <svg {...common}><path d="M3 12h4l2.2-6 4.2 12 2.2-6H21"/></svg>;
  if (name === "history") return <svg {...common}><path d="M3 12a9 9 0 1 0 2.6-6.4L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/></svg>;
  if (name === "download") return <svg {...common}><path d="M12 3v12m-5-5 5 5 5-5M4 20h16"/></svg>;
  if (name === "play") return <svg {...common}><path d="m8 5 11 7-11 7z" fill="currentColor" stroke="none"/></svg>;
  if (name === "stop") return <svg {...common}><rect x="5" y="5" width="14" height="14" rx="2" fill="currentColor" stroke="none"/></svg>;
  if (name === "spark") return <svg {...common}><path d="m12 2 1.7 6.3L20 10l-6.3 1.7L12 18l-1.7-6.3L4 10l6.3-1.7zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z"/></svg>;
  if (name === "folder") return <svg {...common}><path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>;
  return <svg {...common}><path d="M5 12h13M13 6l6 6-6 6"/></svg>;
}

function formatTime(timestamp: number) {
  return new Date(timestamp * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function humanSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function statusTone(status: string) {
  if (status === "done") return "success";
  if (status === "error") return "danger";
  if (status === "running") return "live";
  if (status === "stopped") return "muted";
  return "queued";
}

export default function HomePage() {
  const [platform, setPlatform] = useState<Platform | null>(null);
  const [tools, setTools] = useState<Manifest[]>([]);
  const [loadingTools, setLoadingTools] = useState(false);
  const [selectedTools, setSelectedTools] = useState<string[]>([]);
  const [selectedPlaybook, setSelectedPlaybook] = useState<string | null>(null);
  const [params, setParams] = useState<Record<string, Record<string, FieldValue>>>({});
  const [activeView, setActiveView] = useState<"workspace" | "history">("workspace");
  const [runnerOnline, setRunnerOnline] = useState(false);
  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [authToken, setAuthToken] = useState<string | null>(null);
  const [authReady, setAuthReady] = useState(!AUTH_REQUIRED);
  const [loginPassword, setLoginPassword] = useState("");
  const [loginBusy, setLoginBusy] = useState(false);
  const [loginError, setLoginError] = useState("");
  const [history, setHistory] = useState<RunSummary[]>([]);
  const [activeRun, setActiveRun] = useState<RunSummary | null>(null);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [launching, setLaunching] = useState(false);
  const [notice, setNotice] = useState<{ kind: "error" | "success" | "info"; message: string } | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const logRef = useRef<HTMLDivElement | null>(null);
  const theme = platform || "windows";
  const agentCapabilitiesKey = useMemo(
    () => agents
      .filter((agent) => agent.connected)
      .map((agent) => `${agent.agent_id}:${agent.platforms.join("+")}:${agent.tool_count}`)
      .sort()
      .join("|"),
    [agents],
  );

  const refreshHistory = useCallback(async () => {
    try {
      const response = await fetch(`${API_BASE}/runs`, { cache: "no-store", headers: authHeaders(authToken) });
      if (!response.ok) throw new Error(`History request failed (${response.status})`);
      const body = await response.json();
      setHistory(Array.isArray(body.runs) ? body.runs : []);
      setRunnerOnline(true);
    } catch {
      setRunnerOnline(false);
    }
  }, [authToken]);

  const refreshAgents = useCallback(async () => {
    if (!AUTH_REQUIRED) return;
    try {
      const response = await fetch(`${API_BASE}/agents`, { cache: "no-store", headers: authHeaders(authToken) });
      if (!response.ok) throw new Error("Agent status unavailable");
      const data = await response.json();
      setAgents(Array.isArray(data) ? data : []);
    } catch {
      setAgents([]);
    }
  }, [authToken]);

  const checkRunner = useCallback(async () => {
    try {
      const response = await fetch(`${API_BASE}/health`, { cache: "no-store" });
      setRunnerOnline(response.ok);
    } catch {
      setRunnerOnline(false);
    }
  }, []);

  useEffect(() => {
    if (AUTH_REQUIRED) {
      setAuthToken(window.sessionStorage.getItem("orbit_access_token"));
      setAuthReady(true);
    }
  }, []);

  useEffect(() => {
    void checkRunner();
    if (!AUTH_REQUIRED || authToken) {
      void refreshHistory();
      void refreshAgents();
    }
    const timer = window.setInterval(() => {
      void checkRunner();
      if (!AUTH_REQUIRED || authToken) {
        void refreshHistory();
        void refreshAgents();
      }
    }, 12000);
    return () => window.clearInterval(timer);
  }, [checkRunner, refreshHistory, refreshAgents, authToken]);

  useEffect(() => {
    if (!platform) return;
    let cancelled = false;
    setLoadingTools(true);
    setTools([]);
    setSelectedTools([]);
    setSelectedPlaybook(null);
    setParams({});
    fetch(`${API_BASE}/tools?platform=${platform}`, { cache: "no-store", headers: authHeaders(authToken) })
      .then(async (response) => {
        if (!response.ok) throw new Error(`Could not load ${platform} tools (${response.status})`);
        return response.json();
      })
      .then((data: Manifest[]) => {
        if (!cancelled) setTools(data);
      })
      .catch((error: Error) => {
        if (!cancelled) setNotice({ kind: "error", message: error.message });
      })
      .finally(() => {
        if (!cancelled) setLoadingTools(false);
      });
    return () => { cancelled = true; };
  }, [platform, authToken, agentCapabilitiesKey]);

  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [events]);

  useEffect(() => () => { wsRef.current?.close(); }, []);

  const selectedManifest = useMemo(() => tools.filter((tool) => selectedTools.includes(tool.id)), [tools, selectedTools]);
  const isBusy = activeRun?.status === "running" || launching;

  function initialParamsForTool(tool: Manifest): Record<string, FieldValue> {
    const initial: Record<string, FieldValue> = {};
    for (const param of tool.params || []) {
      if (param.key === "key" && tool.id === "file_encryptor") {
        initial[param.key] = "env:PERSON4_ENCRYPTOR_KEY";
      } else if (param.default !== undefined) {
        initial[param.key] = param.default;
      } else if (param.type === "bool") {
        initial[param.key] = false;
      } else {
        initial[param.key] = "";
      }
    }
    return initial;
  }

  function toggleTool(tool: Manifest) {
    setSelectedPlaybook(null);
    setSelectedTools((current) => current.includes(tool.id) ? current.filter((id) => id !== tool.id) : [...current, tool.id]);
    setParams((current) => current[tool.id] ? current : { ...current, [tool.id]: initialParamsForTool(tool) });
  }

  function applyPlaybook(playbook: Playbook) {
    const matchedTools = playbook.toolIds
      .map((toolId) => tools.find((tool) => tool.id === toolId))
      .filter((tool): tool is Manifest => Boolean(tool));
    setSelectedTools(matchedTools.map((tool) => tool.id));
    setParams((current) => {
      const next = { ...current };
      for (const tool of matchedTools) {
        if (!next[tool.id]) next[tool.id] = initialParamsForTool(tool);
      }
      return next;
    });
    setSelectedPlaybook(playbook.id);
    setNotice({ kind: "info", message: `${playbook.title} loaded. Review the selected modules and fill every required input before launching.` });
  }

  function updateParam(toolId: string, key: string, value: FieldValue) {
    setParams((current) => ({ ...current, [toolId]: { ...(current[toolId] || {}), [key]: value } }));
  }

  function connectToRun(runId: string) {
    wsRef.current?.close();
    setEvents([]);
    setArtifacts([]);
    const socket = new WebSocket(`${WS_BASE}/ws/runs/${runId}`);
    wsRef.current = socket;
    socket.onopen = () => {
      if (AUTH_REQUIRED && authToken) socket.send(JSON.stringify({ type: "auth", token: authToken }));
    };
    socket.onmessage = (message) => {
      try {
        const event = JSON.parse(message.data) as EventItem;
        // Preserve repeated identical log lines. Each connection starts with a
        // fresh replay buffer, so client-side content-based de-duplication would
        // incorrectly hide legitimate repeated events emitted in the same second.
        setEvents((current) => [...current, event].slice(-400));
        if (event.type === "status" && event.tool_id) {
          setActiveRun((current) => current ? {
            ...current,
            tools: current.tools.map((tool) => tool.id === event.tool_id
              ? { ...tool, status: event.message }
              : tool),
          } : current);
        }
        if (event.type === "done") {
          setActiveRun((current) => current ? { ...current, status: event.message } : current);
          setNotice({ kind: event.message === "done" ? "success" : event.message === "stopped" ? "info" : "error", message: `Run finished: ${event.message}` });
          window.setTimeout(() => {
            void refreshHistory();
            void loadRunDetails(runId);
          }, 350);
        }
      } catch {
        setNotice({ kind: "error", message: "Received an unreadable event from Runner." });
      }
    };
    socket.onerror = () => setNotice({ kind: "error", message: "Live connection failed. The run may still be available in History." });
    socket.onclose = () => { /* A normal close after the final event is expected by the contract. */ };
  }

  async function loadRunDetails(runId: string) {
    try {
      const [runResponse, artifactResponse] = await Promise.all([
        fetch(`${API_BASE}/runs/${runId}`, { cache: "no-store", headers: authHeaders(authToken) }),
        fetch(`${API_BASE}/runs/${runId}/artifacts`, { cache: "no-store", headers: authHeaders(authToken) }),
      ]);
      if (!runResponse.ok) throw new Error(`Run details unavailable (${runResponse.status})`);
      const run = await runResponse.json();
      setActiveRun(run as RunSummary);
      if (artifactResponse.ok) setArtifacts(await artifactResponse.json());
    } catch (error) {
      setNotice({ kind: "error", message: error instanceof Error ? error.message : "Could not load run details." });
    }
  }

  async function launchRun(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!platform || !selectedManifest.length || launching) return;
    const toolRequests = selectedManifest.map((tool) => {
      const submitted = { ...(params[tool.id] || {}) };
      for (const spec of tool.params || []) {
        const value = submitted[spec.key];
        if (!spec.required && spec.type !== "bool" && value === "" && spec.default === undefined) {
          delete submitted[spec.key];
        }
      }
      return { id: tool.id, params: submitted };
    });
    for (const tool of selectedManifest) {
      for (const spec of tool.params || []) {
        const value = params[tool.id]?.[spec.key];
        if (spec.required && (value === undefined || value === "" || value === null)) {
          setNotice({ kind: "error", message: `Missing required value: ${tool.id}.${spec.key}` });
          return;
        }
        if (spec.choices?.length && value !== undefined && !spec.choices.some((choice) => choice === value)) {
          setNotice({ kind: "error", message: `Invalid choice for ${tool.id}.${spec.key}` });
          return;
        }
      }
    }
    setLaunching(true);
    setNotice(null);
    try {
      const response = await fetch(`${API_BASE}/runs`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders(authToken) },
        body: JSON.stringify({ platform, tools: toolRequests }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || `Run request failed (${response.status})`);
      const initialRun: RunSummary = { run_id: body.run_id, platform, status: "running", created_at: Math.floor(Date.now() / 1000), tools: selectedManifest.map((tool) => ({ id: tool.id, status: "queued", exit_code: null })) };
      setActiveRun(initialRun);
      setActiveView("workspace");
      connectToRun(body.run_id);
      void refreshHistory();
    } catch (error) {
      setNotice({ kind: "error", message: error instanceof Error ? error.message : "Could not start run." });
    } finally {
      setLaunching(false);
    }
  }

  async function stopRun() {
    if (!activeRun) return;
    try {
      const response = await fetch(`${API_BASE}/runs/${activeRun.run_id}/stop`, { method: "POST", headers: authHeaders(authToken) });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "Stop request failed");
      setActiveRun(body as RunSummary);
      setNotice({ kind: "info", message: "Stop requested. Waiting for process cleanup…" });
    } catch (error) {
      setNotice({ kind: "error", message: error instanceof Error ? error.message : "Unable to stop run." });
    }
  }

  async function openHistoryRun(run: RunSummary) {
    setActiveView("workspace");
    setActiveRun(run);
    setEvents([]);
    await loadRunDetails(run.run_id);
    connectToRun(run.run_id);
  }

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoginBusy(true);
    setLoginError("");
    try {
      const response = await fetch(`${API_BASE}/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: loginPassword }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "Login failed.");
      if (typeof body.access_token !== "string") throw new Error("The server did not issue a session.");
      window.sessionStorage.setItem("orbit_access_token", body.access_token);
      setAuthToken(body.access_token);
      setLoginPassword("");
    } catch (error) {
      setLoginError(error instanceof Error ? error.message : "Could not sign in.");
    } finally {
      setLoginBusy(false);
    }
  }

  function logout() {
    window.sessionStorage.removeItem("orbit_access_token");
    setAuthToken(null);
    setAgents([]);
    setHistory([]);
    wsRef.current?.close();
  }

  async function downloadArtifact(artifact: Artifact) {
    if (!activeRun) return;
    try {
      const encodedName = artifact.name.split("/").map(encodeURIComponent).join("/");
      const response = await fetch(`${API_BASE}/runs/${activeRun.run_id}/artifacts/${artifact.tool_id}/${encodedName}`, {
        headers: authHeaders(authToken),
      });
      if (!response.ok) throw new Error(`Download failed (${response.status}).`);
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = artifact.name.split("/").pop() || "orbit-artifact";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(objectUrl);
    } catch (error) {
      setNotice({ kind: "error", message: error instanceof Error ? error.message : "Could not download artifact." });
    }
  }

  function updatePointer(event: MouseEvent<HTMLElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    const pointerX = `${((event.clientX - rect.left) / rect.width) * 100}%`;
    const pointerY = `${((event.clientY - rect.top) / rect.height) * 100}%`;
    event.currentTarget.style.setProperty("--pointer-x", pointerX);
    event.currentTarget.style.setProperty("--pointer-y", pointerY);
    event.currentTarget.style.setProperty("--play-x", pointerX);
    event.currentTarget.style.setProperty("--play-y", pointerY);
  }

  if (AUTH_REQUIRED && !authReady) {
    return <main className="app-shell theme-linux"><section className="login-screen"><div className="login-card"><span className="brand-mark"><span /><span /><span /></span><p className="eyebrow">ORBIT SECURE ACCESS</p><h1>Preparing <em>workspace</em></h1><p>Checking the current session…</p></div></section></main>;
  }

  if (AUTH_REQUIRED && !authToken) {
    return (
      <main className="app-shell theme-linux">
        <section className="login-screen">
          <form className="login-card" onSubmit={login}>
            <div className="brand-lockup"><div className="brand-mark"><span /><span /><span /></div><div><strong>ORBIT<span>.</span></strong><small>TOOL ORCHESTRATOR</small></div></div>
            <p className="eyebrow">SECURE CLOUD WORKSPACE</p>
            <h1>Private <em>access</em></h1>
            <p>Enter the shared workspace password provided by the project owner.</p>
            <label className="login-field"><span>ACCESS PASSWORD</span><input autoComplete="current-password" type="password" value={loginPassword} onChange={(event) => setLoginPassword(event.target.value)} required maxLength={256} placeholder="Enter workspace password" /></label>
            {loginError && <div className="inline-warning">{loginError}</div>}
            <button className="primary-button login-submit" type="submit" disabled={loginBusy || !loginPassword}>{loginBusy ? "Verifying…" : "Continue to ORBIT"}<Icon name="arrow" size={15} /></button>
            <small className="login-footnote">Session tokens are stored in this browser tab and expire automatically.</small>
          </form>
        </section>
      </main>
    );
  }

  return (
    <main className={`app-shell theme-${theme}`}>
      <div className="ambient ambient-one" />
      <div className="ambient ambient-two" />
      <aside className="sidebar">
        <div className="brand-lockup">
          <div className="brand-mark"><span /><span /><span /></div>
          <div><strong>ORBIT<span>.</span></strong><small>TOOL ORCHESTRATOR</small></div>
        </div>
        <div className="side-label">WORKSPACE</div>
        <button className={`nav-item ${activeView === "workspace" ? "active" : ""}`} onClick={() => setActiveView("workspace")}><Icon name="activity" /> <span>Command center</span><i /></button>
        <button className={`nav-item ${activeView === "history" ? "active" : ""}`} onClick={() => setActiveView("history")}><Icon name="history" /> <span>Run history</span><b>{history.length}</b></button>
        <div className="side-divider" />
        <div className="side-label">TARGET PLATFORMS</div>
        {PLATFORMS.map((item) => (
          <button key={item.id} className={`mini-platform ${platform === item.id ? "selected" : ""}`} onClick={() => { setPlatform(item.id); setActiveView("workspace"); }}>
            <span className={`mini-icon ${item.className}`}><Icon name={item.icon} size={17} /></span><span>{item.title}</span>{platform === item.id && <i />}
          </button>
        ))}
        <div className="sidebar-spacer" />
        <div className="local-card">
          <div className="local-card-top"><span className={`pulse-dot ${runnerOnline ? "online" : "offline"}`} /><span>{runnerOnline ? (AUTH_REQUIRED ? "CLOUD CONTROL PLANE ONLINE" : "LOCAL RUNNER ONLINE") : "RUNNER NOT CONNECTED"}</span></div>
          <p>{runnerOnline ? (AUTH_REQUIRED ? `${agents.length} remote Agent(s) visible · ${agents.filter((agent) => agent.connected).length} connected` : "Your local control plane is ready.") : "API is offline or waking from idle."}</p>
          <small>{AUTH_REQUIRED ? "Remote execution · WSS" : "127.0.0.1:8000"}</small>
        </div>
        <div className="sidebar-footer"><span>BUILD 1.2.0</span><span>{AUTH_REQUIRED ? "CLOUD + AGENT" : "LOCAL-FIRST"}</span></div>{AUTH_REQUIRED && <button className="text-button logout-button" onClick={logout}>Sign out <Icon name="arrow" size={13} /></button>}
      </aside>

      <section className="main-area">
        <header className="topbar">
          <div className="breadcrumb"><span>ORBIT</span><b>/</b><strong>{activeView === "history" ? "RUN HISTORY" : "COMMAND CENTER"}</strong></div>
          <div className="topbar-right"><span className="secure-label"><Icon name="shield" size={14} /> SANDBOXED ENVIRONMENT</span><span className={`connection-pill ${runnerOnline ? "connected" : "disconnected"}`}><i />{runnerOnline ? "Connected" : "Offline"}</span><div className="avatar">OR</div></div>
        </header>

        {notice && <div className={`notice ${notice.kind}`}><span>{notice.kind === "error" ? "!" : notice.kind === "success" ? "✓" : "i"}</span><p>{notice.message}</p><button onClick={() => setNotice(null)} aria-label="Dismiss notice">×</button></div>}

        {activeView === "history" ? (
          <div className="content-wrap history-view">
            <div className="page-heading"><div><div className="eyebrow"><span className="eyebrow-line" /> EXECUTION ARCHIVE</div><h1>Run <em>history</em></h1><p>Every run started by this local Runner process, newest first.</p></div><button className="ghost-button" onClick={() => void refreshHistory()}><Icon name="history" size={15} /> Refresh</button></div>
            <div className="history-panel panel">
              <div className="panel-head"><div><span className="panel-kicker">RECENT ACTIVITY</span><h2>Execution records</h2></div><span className="count-chip">{history.length} RUNS</span></div>
              {history.length === 0 ? <div className="empty-state"><div className="empty-orbit"><Icon name="history" size={24} /></div><h3>No runs recorded yet</h3><p>Start a tool from the command center and it will appear here.</p><button className="primary-button small" onClick={() => setActiveView("workspace")}>Open command center <Icon name="arrow" size={14} /></button></div> : (
                <div className="history-list">
                  {history.map((run) => (
                    <button className="history-row" key={run.run_id} onClick={() => void openHistoryRun(run)}>
                      <span className={`history-platform ${run.platform}`}><Icon name={run.platform} size={18} /></span>
                      <span className="history-main"><strong>{run.run_id}</strong><small>{run.platform.toUpperCase()} · {new Date(run.created_at * 1000).toLocaleString()}</small></span>
                      <span className="history-tools">{run.tools.length} MODULE{run.tools.length === 1 ? "" : "S"}</span>
                      <span className={`status-tag ${statusTone(run.status)}`}>{run.status}</span>
                      <Icon name="arrow" size={16} />
                    </button>
                  ))}
                </div>
              )}
              <div className="panel-footnote">History is held in the current Runner process and resets when the Runner restarts.</div>
            </div>
          </div>
        ) : (
          <div className="content-wrap">
            <div className="hero-row">
              <div className="hero-copy"><div className="eyebrow"><span className="eyebrow-line" /> LOCAL INTELLIGENCE WORKSPACE <span className="eyebrow-live"><i /> READY WHEN YOU ARE</span></div><h1>Make your next move<br /><em>with evidence.</em></h1><p>Guided, on-demand diagnostics for Windows and Linux, plus static Android app reviews. ORBIT runs locally, makes each selected action visible and keeps outputs grouped by run.</p><div className="hero-meta"><span><Icon name="shield" size={14} /> NO ALWAYS-ON AGENT</span><span><Icon name="activity" size={14} /> REVIEWABLE RUN OUTPUTS</span></div></div>
              <div className="hero-visual" aria-hidden="true"><div className="orbit orbit-a" /><div className="orbit orbit-b" /><div className="orbit orbit-c" /><div className="orbit-core"><div className="core-inner"><Icon name="spark" size={31} /></div></div><div className="orbit-node node-a" /><div className="orbit-node node-b" /><div className="orbit-node node-c" /><div className="orbit-caption">LOCAL CONTROL<br /><strong>ACTIVE LAYER</strong></div></div>
            </div>

            <section className="value-strip" aria-label="ORBIT approach">
              <div className="value-strip-lead"><div className="eyebrow"><span className="eyebrow-line" /> THE ORBIT APPROACH</div><h2>Small, deliberate checks.<br /><em>Clearer next steps.</em></h2><p>Built for local support, learning labs and first-pass evidence collection — not as a replacement for a full security operations platform.</p></div>
              <div className="value-points">
                <div><span>01</span><strong>Local by default</strong><small>Runs against the selected local host or an authorized ADB device.</small></div>
                <div><span>02</span><strong>Explicit scope</strong><small>Choose the modules and inputs. Nothing launches just because a playbook is selected.</small></div>
                <div><span>03</span><strong>Inspectable outputs</strong><small>Logs, statuses and files are grouped under a run for review and handoff.</small></div>
              </div>
              <div className="scope-note"><strong>Know the boundary</strong><span>ORBIT is not an EDR, antivirus, continuous monitor or vulnerability scanner. Inventory results are evidence to review, not automatic security verdicts.</span></div>
            </section>

            <div className="section-title-row"><div><div className="eyebrow"><span className="eyebrow-line" /> STEP 01</div><h2>Choose your <em>environment</em></h2><p>The workspace reshapes around your target. Same ORBIT DNA, a different operating layer.</p></div><div className="step-indicator"><span className={platform ? "complete" : "current"}>01</span><i /><span className={platform ? "current" : ""}>02</span><i /><span>03</span></div></div>

            <div className="platform-grid">
              {PLATFORMS.map((item, index) => (
                <button key={item.id} className={`platform-card ${item.className} ${platform === item.id ? "chosen" : ""}`} onClick={() => { setPlatform(item.id); setActiveView("workspace"); }} onMouseMove={updatePointer}>
                  <div className="platform-card-glow" /><div className="platform-card-top"><span className="platform-icon"><Icon name={item.icon} size={24} /></span><span className="platform-count">{item.count}</span></div>
                  <div className="platform-card-copy"><small>0{index + 1} / PLATFORM</small><h3>{item.title}</h3><strong>{item.subtitle}</strong><p>{item.detail}</p></div>
                  <div className="platform-card-bottom"><span>{platform === item.id ? "ENVIRONMENT SELECTED" : "EXPLORE ENVIRONMENT"}</span><span className="circle-arrow"><Icon name="arrow" size={16} /></span></div>
                  <div className="platform-watermark">{item.id === "windows" ? "W" : item.id === "linux" ? "L" : "A"}</div>
                </button>
              ))}
            </div>

            {platform && (
              <div className="workspace-section" key={platform}>
                <div className="section-title-row tools-heading"><div><div className="eyebrow"><span className="eyebrow-line" /> STEP 02 · {platform.toUpperCase()} LAYER</div><h2>Available <em>modules</em></h2><p>Select one or more modules. Their parameters will appear in the run configuration.</p></div><button className="text-button" onClick={() => { setPlatform(null); setTools([]); setSelectedTools([]); }}><span>Change environment</span><Icon name="arrow" size={14} /></button></div>
                {loadingTools ? <div className="loading-line"><span className="spinner" /> Synchronizing module registry…</div> : tools.length === 0 ? <div className="empty-state compact"><h3>No connected modules</h3><p>{AUTH_REQUIRED ? "Start the ORBIT Agent on a compatible Windows or Linux computer. Android device tools also require ADB and an authorized device connected to that Agent." : "Check that the Runner is online and the selected platform is supported."}</p></div> : (
                  <>
                    <section className="playbook-section panel" aria-label={`${platform} guided workflows`}>
                      <div className="playbook-heading"><div><div className="panel-kicker">FIELD GUIDES · CURATED WORKFLOWS</div><h3>Start with a <em>mission</em></h3><p>Choose a task to preselect the relevant modules. You stay in control: review every input and press Launch yourself.</p></div><span className="playbook-count">{PLAYBOOKS.filter((item) => item.platform === platform).length} GUIDES</span></div>
                      <div className="playbook-grid">
                        {PLAYBOOKS.filter((item) => item.platform === platform).map((playbook) => (
                          <button type="button" key={playbook.id} className={`playbook-card ${selectedPlaybook === playbook.id ? "selected" : ""}`} onClick={() => applyPlaybook(playbook)}>
                            <div className="playbook-card-top"><span>{playbook.label}</span><b>{playbook.toolIds.length} MODULE{playbook.toolIds.length === 1 ? "" : "S"}</b></div>
                            <h4>{playbook.title}</h4><p>{playbook.description}</p>
                            <div className="playbook-evidence"><small>YOU WILL COLLECT</small><span>{playbook.evidence}</span></div>
                            <div className="playbook-boundary"><Icon name="shield" size={14} /><span>{playbook.boundary}</span></div>
                            <div className="playbook-action">{selectedPlaybook === playbook.id ? "LOADED · REVIEW INPUTS" : "LOAD WORKFLOW"}<Icon name="arrow" size={14} /></div>
                          </button>
                        ))}
                      </div>
                      <div className="playbook-footnote">Selecting a workflow does not run tools, install software or change the device. Required paths and device access are still checked before execution.</div>
                    </section>
                    <div className="tools-grid">
                      {tools.map((tool, index) => {
                        const meta = TOOL_META[tool.id] || { category: "PROJECT MODULE", description: "Manifest-driven local tool.", icon: "MOD", accent: "blue" };
                        const selected = selectedTools.includes(tool.id);
                        return <button key={tool.id} className={`tool-card accent-${meta.accent} ${selected ? "selected" : ""}`} onClick={() => toggleTool(tool)} onMouseMove={updatePointer}>
                          <div className="tool-card-top"><span className="tool-monogram">{meta.icon}</span><span className={`select-mark ${selected ? "on" : ""}`}>{selected ? "✓" : "+"}</span></div>
                          <div className="tool-category">{meta.category}</div><h3>{tool.name}</h3><p>{meta.description}</p>
                          <div className="tool-card-bottom"><span>{tool.params?.length || 0} CONFIGURABLE INPUTS</span><span>{selected ? "ADDED TO RUN" : "ADD MODULE"}</span></div>
                        </button>;
                      })}
                    </div>

                    {selectedManifest.length > 0 && (
                      <form className="config-panel panel" onSubmit={launchRun}>
                        <div className="panel-head config-head"><div><div className="panel-kicker">STEP 03 · RUN CONFIGURATION</div><h2>Prepare your <em>execution</em></h2><p>{selectedManifest.length} module{selectedManifest.length === 1 ? "" : "s"} selected for {platform}.</p></div><span className="config-badge"><Icon name="shield" size={14} /> {AUTH_REQUIRED ? "AGENT SCOPE" : "LOCAL SCOPE"}</span></div>
                        <div className="config-modules">
                          {selectedManifest.map((tool) => (
                            <div className="config-module" key={tool.id}>
                              <div className="config-module-title"><div><span className="module-dot" /><strong>{tool.name}</strong><small>{tool.id}</small></div><button type="button" className="remove-button" onClick={() => toggleTool(tool)}>Remove</button></div>
                              {tool.id === "file_encryptor" && <div className="security-note"><Icon name="shield" size={16} /><span><strong>Secret stays on the Agent.</strong> Configure `PERSON4_ENCRYPTOR_KEY` in the Agent host environment. ORBIT sends only the reference `env:PERSON4_ENCRYPTOR_KEY`; it never asks for or stores the passphrase.</span></div>}
                              {tool.params?.length ? <div className="param-grid">{tool.params.map((spec) => {
                                const value = params[tool.id]?.[spec.key] ?? "";
                                const isSecretReference = tool.id === "file_encryptor" && spec.key === "key";
                                const label = spec.key.replaceAll("_", " ");
                                return <label className={`param-field ${spec.type === "bool" ? "boolean-field" : ""}`} key={spec.key}>
                                  <span className="param-label">{label}<small>{spec.required ? "REQUIRED" : "OPTIONAL"}</small></span>
                                  {spec.type === "bool" ? <span className="toggle-line"><input type="checkbox" checked={Boolean(value)} onChange={(event) => updateParam(tool.id, spec.key, event.target.checked)} /><span className="toggle-ui" /><span className="toggle-description">{Boolean(value) ? "Enabled" : "Disabled"}</span></span> : spec.choices?.length ? <select value={String(value)} onChange={(event) => updateParam(tool.id, spec.key, spec.type === "number" ? Number(event.target.value) : event.target.value)}>{spec.choices.map((choice) => <option key={String(choice)} value={String(choice)}>{String(choice)}</option>)}</select> : <input type={spec.type === "number" ? "number" : "text"} step={spec.type === "number" ? "any" : undefined} value={String(value)} readOnly={isSecretReference} placeholder={spec.type === "path" ? "sandbox-relative path" : spec.required ? `Enter ${label}` : "Optional"} onChange={(event) => updateParam(tool.id, spec.key, spec.type === "number" ? (event.target.value === "" ? "" : Number(event.target.value)) : event.target.value)} />}
                                  {spec.type === "path" && <small className="field-hint">Relative to the connected Agent sandbox/test_data. Absolute paths and traversal are rejected.</small>}
                                  {isSecretReference && <small className="field-hint">Reference only · actual secret is injected into the file_encryptor process.</small>}
                                </label>;
                              })}</div> : <p className="no-params">This module uses its built-in safe defaults.</p>}
                            </div>
                          ))}
                        </div>
                        <div className="config-actions"><div className="run-assurance"><span className="pulse-dot online" /><span>{AUTH_REQUIRED ? "Execution runs on the connected Agent" : "Execution is local · artifacts stay in this run"}</span></div><button className="primary-button" type="submit" disabled={!runnerOnline || launching || isBusy}><Icon name="play" size={15} />{launching ? "Starting…" : "Launch selected modules"}<Icon name="arrow" size={15} /></button></div>
                        {!runnerOnline && <div className="inline-warning">Runner is offline. Wait for the cloud service to wake, or start the local Runner.</div>}
                      </form>
                    )}
                  </>
                )}
              </div>
            )}

            {(activeRun || events.length > 0) && (
              <div className="execution-grid">
                <section className="console-panel panel">
                  <div className="panel-head"><div><div className="panel-kicker">LIVE EXECUTION</div><h2>Run <em>console</em></h2></div><div className="console-head-right"><span className={`status-tag ${statusTone(activeRun?.status || "running")}`}>{activeRun?.status || "running"}</span>{activeRun?.status === "running" && <button className="stop-button" onClick={() => void stopRun()}><Icon name="stop" size={12} /> Stop</button>}</div></div>
                  {activeRun && <div className="run-id-strip"><span>RUN ID</span><code>{activeRun.run_id}</code><span className="run-platform">{activeRun.platform.toUpperCase()}</span></div>}
                  <div className="console-window" ref={logRef}>
                    {events.length === 0 ? <div className="console-empty"><span className="console-cursor" /> Listening for Runner events…</div> : events.map((event, index) => <div className={`log-line log-${event.level}`} key={`${event.ts}-${event.tool_id}-${event.type}-${index}`}><time>{formatTime(event.ts)}</time><span className={`event-type type-${event.type}`}>{event.type}</span><span className="log-tool">{event.tool_id || "RUNNER"}</span><p>{event.message}</p></div>)}
                  </div>
                  <div className="console-footer"><span><i className="live-dot" /> STREAM {events.length ? "ACTIVE / BUFFERED" : "WAITING"}</span><span>{events.length} EVENTS</span></div>
                </section>
                <section className="artifact-panel panel">
                  <div className="panel-head"><div><div className="panel-kicker">OUTPUT DIRECTORY</div><h2>Run <em>artifacts</em></h2></div><span className="count-chip">{artifacts.length} FILES</span></div>
                  {artifacts.length === 0 ? <div className="artifact-empty"><div className="artifact-icon"><Icon name="folder" size={21} /></div><strong>No artifacts yet</strong><p>Files registered by completed modules will appear here.</p></div> : <div className="artifact-list">{artifacts.map((artifact) => <button className="artifact-row" key={`${artifact.tool_id}/${artifact.name}`} onClick={() => void downloadArtifact(artifact)}><span className="file-icon"><Icon name="download" size={16} /></span><span className="artifact-name"><strong>{artifact.name}</strong><small>{artifact.tool_id} · {humanSize(artifact.size)}</small></span><Icon name="arrow" size={15} /></button>)}</div>}
                  {activeRun && <div className="artifact-footer"><button className="text-button" onClick={() => void loadRunDetails(activeRun.run_id)}>Refresh artifacts <Icon name="arrow" size={14} /></button></div>}
                </section>
              </div>
            )}
            <footer className="main-footer"><span>ORBIT / MODULAR TOOL ORCHESTRATOR</span><span>{AUTH_REQUIRED ? "CLOUD CONTROL PLANE · TRUSTED LOCAL AGENTS" : "DESIGNED FOR LOCAL CONTROL · BUILT FOR CLARITY"}</span></footer>
          </div>
        )}
      </section>
    </main>
  );
}
