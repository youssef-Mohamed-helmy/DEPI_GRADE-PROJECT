# ORBIT — Product Purpose and Positioning

## What ORBIT is

ORBIT is a local-first, on-demand diagnostics and evidence-collection workspace. It brings a small, explicit set of Windows, Linux, and Android tools behind one local Runner and one guided interface. A user chooses a platform, selects a workflow or individual module, reviews the inputs, launches the run, watches the events, and inspects the resulting files.

ORBIT is designed for **first-pass visibility and repeatable support work**, not automated security verdicts.

## The problems it addresses

- Small IT teams and technicians often need a repeatable way to collect a host snapshot, process inventory, network-connection view, or startup-location inventory without assembling commands and output folders by hand each time.
- Students and training labs need to see how system inventory, local telemetry, APK metadata, Android permissions, and evidence packaging work in a controlled environment.
- A support or assessment handoff benefits from a run ID, per-tool status, logs, and clearly grouped artifacts instead of screenshots and ad-hoc files scattered across a machine.
- Some inspections are best run on demand on the machine being examined, with a clear operator-selected scope rather than an always-on collection service.

## Who it can help

1. **Students and instructors:** demonstrate host inventory, Android static analysis, local networking concepts, and evidence-handling workflows.
2. **Independent IT technicians and small support teams:** produce consistent first-pass snapshots when diagnosing a workstation or preparing a support handoff.
3. **Small organizations with limited tooling:** run a bounded local inventory or APK review before escalating a question to a specialist.
4. **Developers and tool authors:** add a tool through a manifest and run it through a consistent process, event, and artifact contract.

Use only on systems and devices the operator owns or is explicitly authorized to inspect.

## What makes the approach different

ORBIT's distinction is the **combination and workflow**, not a claim that any individual collector is unique:

- **On-demand and local-first:** the current MVP starts a local Runner and launches selected local subprocesses. It is not built around a permanently installed fleet agent or a cloud control plane.
- **Explicitly scoped:** the operator chooses the platform, modules, and sandbox-relative inputs. Guided playbooks only preselect modules; they never launch a run automatically.
- **Visible execution:** run IDs, per-tool statuses, logs, and per-run artifact folders make it easier to inspect what was requested and what was produced.
- **Cross-environment learning workflow:** the same workspace concept covers Windows and Linux inventory, Android static APK inspection, and authorized ADB read-only collection.
- **Safety-oriented defaults:** test inputs are sandboxed, original test files are preserved, Windows persistence inspection is read-only, Android APK tools do not install or execute APKs, and the Runner must bind to loopback.

These properties are useful for bounded support and education workflows. They do not make ORBIT a unique or complete cybersecurity platform by themselves.

## Guided workflows in the interface

The UI includes curated starting points. Each workflow preselects existing modules and explains the expected evidence and limitations. The operator must still review parameters and press Launch. Current workflows are:

- Windows endpoint baseline: system profile, process inventory, and current network connections.
- Windows startup review: common startup locations and process inventory.
- Linux device snapshot: local OS, CPU, memory, disk, and network-interface information.
- Safe file-handling lab: encrypted copies of disposable files and a ZIP package with a SHA-256 manifest.
- Android APK review: static package/signature metadata and declared permissions, without installation or execution.
- Android device snapshot: authorized ADB device/build information and a bounded logcat sample.

## What ORBIT does not claim to do

The current toolset is **not**:

- an EDR, antivirus, malware detector, or real-time threat-monitoring service;
- a vulnerability scanner or an automated compliance assessor;
- a remote fleet-management or multi-tenant SOC platform;
- an automated remediation or incident-containment product;
- a substitute for a qualified incident responder or a full forensic acquisition process.

For example, a process list is inventory, not a malware verdict; a startup entry is an item to review, not proof of persistence abuse; an APK permission is a declared capability, not proof that the app misuses it. ORBIT currently does not correlate these outputs with a maintained threat-intelligence or vulnerability database.

## Competitive context

Established tools address broader and deeper problems:

- **Wazuh** describes itself as an open-source XDR/SIEM platform with endpoint agents and central server, indexer, and dashboard components. It offers detection, log analysis, file-integrity monitoring, vulnerability detection, and configuration assessment. ORBIT should not claim to replace it.
- **Velociraptor** is an open-source endpoint-monitoring and digital-forensics/incident-response platform. Its documentation describes client/server deployment, hunting at scale, detailed triage, and offline collectors. ORBIT is much narrower and simpler; its potential niche is an operator-driven local workspace for a small set of bounded tasks, not enterprise DFIR.
- **Tenable One Vulnerability Management** emphasizes continuous asset scanning, vulnerability discovery, risk prioritization, and remediation workflows. ORBIT does not currently perform vulnerability scanning or risk-based exposure management.

ORBIT can complement these systems by preparing a local first-pass snapshot or a training artifact, but interoperability and validated import/export workflows would need to be built before claiming a formal integration.

## Is it commercially promising?

There is a plausible niche, but commercial demand is **not yet validated**. The most credible early offers would be:

- a packaged training/lab edition for universities and bootcamps;
- a technician edition for repeatable local support snapshots and client handoffs;
- a customizable, offline-capable module runner for organizations that need a small approved tool catalog.

Before charging customers, ORBIT needs at least: signed and reproducible releases, a tested installer/update path, a durable and tamper-evident case report, stable versioned module contracts, documented privacy/data-retention behavior, accessibility/usability testing, Windows and Android hardware CI, security review, and pilot feedback from real technicians or instructors. The current MVP does not yet establish production readiness or willingness to pay.

## Product promise

**ORBIT turns a handful of local diagnostic commands into a guided, visible, and reviewable workflow — without pretending that a small toolkit is a full security operations platform.**
