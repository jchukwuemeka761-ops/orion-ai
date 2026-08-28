import asyncio
import json
import os
import shutil
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from agents import Agent, Runner, WebSearchTool, SQLiteSession, RunHooks
from agents import function_tool

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")
WORKSPACE = Path(os.getenv("ORION_WORKSPACE", str(BASE_DIR / "../workspaces"))).resolve()
WORKSPACE.mkdir(parents=True, exist_ok=True)
MAX_SECONDS = int(os.getenv("ORION_MAX_TOOL_SECONDS", "30"))
MODEL = os.getenv("ORION_MODEL", "gpt-5")

app = FastAPI(title="ORION AI Autonomous Agent", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

TASKS: Dict[str, Dict[str, Any]] = {}

class TaskRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=20000)
    session_id: str = Field(default="default")
    autonomous: bool = True

class TaskResponse(BaseModel):
    task_id: str
    status: str


def safe_path(task_id: str, relative: str = "") -> Path:
    root = (WORKSPACE / task_id).resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = (root / relative).resolve()
    if root not in target.parents and target != root:
        raise ValueError("Path escapes workspace")
    return target

@function_tool
def list_workspace(task_id: str) -> str:
    """List files currently available in the task workspace."""
    root = safe_path(task_id)
    items = []
    for p in sorted(root.rglob("*")):
        if p.is_file():
            items.append(str(p.relative_to(root)))
    return json.dumps(items[:500])

@function_tool
def read_text_file(task_id: str, path: str) -> str:
    """Read a UTF-8 text file from the task workspace."""
    p = safe_path(task_id, path)
    if not p.is_file():
        return "File not found."
    if p.stat().st_size > 2_000_000:
        return "File is too large for this tool."
    return p.read_text(encoding="utf-8", errors="replace")

@function_tool
def write_text_file(task_id: str, path: str, content: str) -> str:
    """Create or replace a UTF-8 text file in the task workspace."""
    p = safe_path(task_id, path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"Wrote {p.relative_to(safe_path(task_id))}"

@function_tool
async def run_python(task_id: str, code: str) -> str:
    """Run Python code inside the task workspace with a short timeout. Use for calculations and data processing."""
    root = safe_path(task_id)
    script = root / ".orion_exec.py"
    script.write_text(code, encoding="utf-8")
    try:
        proc = await asyncio.create_subprocess_exec("python", str(script), cwd=str(root), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), timeout=MAX_SECONDS)
        return json.dumps({"returncode": proc.returncode, "stdout": out.decode(errors="replace")[-12000:], "stderr": err.decode(errors="replace")[-12000:]})
    except asyncio.TimeoutError:
        proc.kill()
        return "Execution timed out."
    finally:
        script.unlink(missing_ok=True)

@function_tool
def create_folder(task_id: str, path: str) -> str:
    """Create a folder in the task workspace."""
    p = safe_path(task_id, path)
    p.mkdir(parents=True, exist_ok=True)
    return f"Created {path}"

class ActivityHooks(RunHooks):
    async def on_agent_start(self, context, agent):
        task_id = getattr(context.context, "task_id", None)
        if task_id and task_id in TASKS:
            TASKS[task_id]["events"].append({"time": now(), "type": "agent_start", "agent": agent.name})
    async def on_agent_end(self, context, agent, output):
        task_id = getattr(context.context, "task_id", None)
        if task_id and task_id in TASKS:
            TASKS[task_id]["events"].append({"time": now(), "type": "agent_end", "agent": agent.name})

class RunContext:
    def __init__(self, task_id: str):
        self.task_id = task_id

def now():
    return datetime.now(timezone.utc).isoformat()

def build_agents(task_id: str):
    common_tools = [list_workspace, read_text_file, write_text_file, run_python, create_folder]
    researcher = Agent(
        name="Researcher",
        model=MODEL,
        instructions="You are ORION's research specialist. Research facts carefully, distinguish facts from assumptions, and return concise source-backed findings. Use web search when current information is needed.",
        tools=[WebSearchTool()],
    )
    analyst = Agent(
        name="Data Analyst",
        model=MODEL,
        instructions="You are ORION's data specialist. Inspect available files, calculate accurately, use Python for verification, and produce reproducible results. Never claim a file was modified unless you actually did it.",
        tools=common_tools,
    )
    coder = Agent(
        name="Coder",
        model=MODEL,
        instructions="You are ORION's software engineer. Inspect the workspace, implement requested changes, run tests or checks, and fix errors before reporting completion.",
        tools=common_tools,
    )
    reviewer = Agent(
        name="Reviewer",
        model=MODEL,
        instructions="You are ORION's strict quality reviewer. Inspect the workspace and the claimed result. Identify missing requirements, incorrect calculations, broken code, or unsupported claims. If defects exist, clearly specify what must be fixed. Do not rubber-stamp.",
        tools=common_tools,
    )
    orchestrator = Agent(
        name="ORION Orchestrator",
        model=MODEL,
        instructions=f"""You are ORION, an autonomous general-purpose agent. Task ID: {task_id}.

Your job is to complete the user's goal, not merely explain how to do it. First understand the goal and create an internal execution plan. Then use specialist agents as tools when useful. Inspect files before acting. Use tools to perform real work. Verify important outputs. If the reviewer finds defects, fix them and review again. Do not claim success without evidence.

Autonomy policy: you may perform ordinary reversible work inside this task workspace automatically. Do NOT take external destructive, financial, account-changing, credential, messaging, purchasing, or irreversible actions. If such an action is required, stop and clearly request human approval.

Final response must summarize: what was done, files created/changed, verification performed, any limitations, and the exact next action if human approval is required.""",
        tools=common_tools,
    )
    orchestrator.tools += [
        researcher.as_tool(tool_name="research_specialist", tool_description="Research current or external information using web search."),
        analyst.as_tool(tool_name="data_specialist", tool_description="Analyze datasets, spreadsheets, calculations, and data files in the workspace."),
        coder.as_tool(tool_name="coding_specialist", tool_description="Build, debug, test, and modify software in the workspace."),
        reviewer.as_tool(tool_name="quality_reviewer", tool_description="Audit the work and identify defects or missing requirements."),
    ]
    return orchestrator

async def execute_task(task_id: str, goal: str, session_id: str):
    task = TASKS[task_id]
    task["status"] = "running"
    task["events"].append({"time": now(), "type": "system", "message": "ORION execution started"})
    try:
        agent = build_agents(task_id)
        session = SQLiteSession(f"orion-{session_id}")
        result = await Runner.run(agent, goal, session=session, hooks=ActivityHooks(), context=RunContext(task_id))
        task["status"] = "completed"
        task["result"] = result.final_output
        usage = result.context_wrapper.usage
        task["usage"] = {"requests": usage.requests, "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens, "total_tokens": usage.total_tokens}
        task["events"].append({"time": now(), "type": "system", "message": "ORION execution completed"})
    except Exception as e:
        task["status"] = "failed"
        task["error"] = str(e)
        task["events"].append({"time": now(), "type": "error", "message": str(e)})

@app.get("/api/health")
def health():
    return {"ok": True, "brain": "openai-agents-sdk", "model": MODEL, "api_key_configured": bool(os.getenv("OPENAI_API_KEY"))}

@app.post("/api/tasks", response_model=TaskResponse)
async def create_task(req: TaskRequest):
    if not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(503, "OPENAI_API_KEY is not configured. Copy backend/.env.example to backend/.env and add your key.")
    task_id = uuid.uuid4().hex[:12]
    safe_path(task_id)
    TASKS[task_id] = {"id": task_id, "goal": req.goal, "status": "queued", "events": [], "created_at": now(), "result": None}
    asyncio.create_task(execute_task(task_id, req.goal, req.session_id))
    return TaskResponse(task_id=task_id, status="queued")

@app.get("/api/tasks/{task_id}")
def get_task(task_id: str):
    task = TASKS.get(task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    return task

@app.post("/api/tasks/{task_id}/files")
async def upload_file(task_id: str, file: UploadFile = File(...)):
    if task_id not in TASKS:
        raise HTTPException(404, "Task not found")
    p = safe_path(task_id, Path(file.filename).name)
    with p.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    TASKS[task_id]["events"].append({"time": now(), "type": "file", "message": f"Uploaded {p.name}"})
    return {"ok": True, "path": str(p.relative_to(safe_path(task_id)))}

@app.get("/api/tasks/{task_id}/files/{path:path}")
def download_file(task_id: str, path: str):
    if task_id not in TASKS:
        raise HTTPException(404, "Task not found")
    p = safe_path(task_id, path)
    if not p.is_file():
        raise HTTPException(404, "File not found")
    return FileResponse(p)

@app.get("/api/tasks/{task_id}/workspace")
def workspace(task_id: str):
    root = safe_path(task_id)
    return {"files": [str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()]}
