# ORBIT Frontend

Next.js frontend for the local Modular Tool Orchestrator.

## Requirements

- Node.js 20 or later
- The FastAPI Runner running at `http://127.0.0.1:8000`

## Setup

```bash
npm install
```

Copy `.env.example` to `.env.local` only if the Runner uses a non-default URL. The default is already `http://127.0.0.1:8000`.

```bash
npm run dev
```

Open `http://127.0.0.1:3000`.

## Checks

```bash
npm run typecheck
npm run lint
npm run build
```

The platform and tool cards are driven by the Runner's manifest API. The frontend does not embed actual secrets. For `file_encryptor`, configure `PERSON4_ENCRYPTOR_KEY` in the Runner process environment; the browser submits only `env:PERSON4_ENCRYPTOR_KEY`.

## Guided workflows

After choosing Windows, Linux, or Android, select one of the curated workflows to preselect its modules. Loading a workflow never starts execution; review required sandbox-relative paths and device authorization, then explicitly launch the run. The workflow cards describe both the expected output and the limits of what the selected tools can conclude.
