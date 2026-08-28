# ORION AI — Autonomous Agent Platform

ORION is a Web + Windows agent workspace powered by the OpenAI Agents SDK. It can plan work, delegate to specialist agents, search the web, inspect and edit files in an isolated per-task workspace, run Python for data processing, and review its own output.

## Architecture
- `backend/`: FastAPI + OpenAI Agents SDK orchestrator
- `frontend/`: React/Vite mission-control UI
- `desktop/`: Electron Windows shell around the web UI
- `workspaces/`: isolated task workspaces

## 1. Configure the AI brain

Windows PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
notepad .env
```

Put your API key in `.env`:

```text
OPENAI_API_KEY=your_key
ORION_MODEL=gpt-5
```

## 2. Run the backend

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --port 8000
```

## 3. Run the web app

In another terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open the Vite URL shown in the terminal.

## 4. Run the Windows shell

With the web app running:

```powershell
cd desktop
npm install
npm start
```

## 5. Build Windows installer

```powershell
cd desktop
npm install
npm run dist
```

The installer is produced under `desktop/dist/`.

## Safety model

ORION is autonomous inside its isolated task workspace, but the starter runtime deliberately does not provide unrestricted destructive shell/computer control. External account changes, purchases, financial actions, credential handling, messaging, and other consequential actions should be placed behind explicit approval gates before production deployment.

## Production upgrades

Add authentication, PostgreSQL/Redis, object storage, HTTPS, background workers, durable task state, audit logs, stronger sandboxing, approval UI, and deployment secrets management before exposing the service publicly.
