"""
Info routes — read-only inspection endpoints for debugging and the Streamlit UI.

GET /sessions         — list all active session IDs
GET /sessions/{id}    — return full chat history for a session
GET /templates        — list all available reasoning templates
GET /templates/{name} — return full template data by name
GET /pipeline         — describe the 9-step pipeline stages
"""

from fastapi import APIRouter, HTTPException
from app.services.session_memory import SessionMemory
from app.services.template_router import TemplateRouter
from app.core.reasoning_engine import ReasoningEngine

router = APIRouter(prefix="/info", tags=["info"])

_memory   = SessionMemory()
_router   = TemplateRouter()
_engine   = ReasoningEngine()

PIPELINE_STAGES = [
    {"step": 1, "name": "Request Interception",   "description": "Receive and wrap the user input in OrchestrationContext."},
    {"step": 2, "name": "World Model Gate",        "description": "Apply identity, ontology, and boundary constraints. Block if violations found."},
    {"step": 3, "name": "Template Routing",        "description": "Keyword-match user input to reasoning template using priority + override rules."},
    {"step": 4, "name": "Reasoning Engine",        "description": "Load or advance per-session reasoning state; expose active stage metadata."},
    {"step": 5, "name": "Session Memory Load",     "description": "Retrieve last 10 turns of chat history for context injection."},
    {"step": 6, "name": "Prompt Construction",     "description": "Build structured cognitive envelope: identity + template + world model + grammar."},
    {"step": 7, "name": "LLM Invocation",          "description": "Call the LLM with the pre-built message list. Temperature 0.3, no free reasoning."},
    {"step": 8, "name": "Response Validation",     "description": "Check grammar, identity alignment, structural sections. Regenerate once if hard-fail."},
    {"step": 9, "name": "Memory Persistence",      "description": "Persist exchange to session file and advance the reasoning stage pointer."},
]


@router.get("/sessions")
def list_sessions():
    sessions = _memory.list_sessions()
    return {"sessions": sessions, "count": len(sessions)}


@router.get("/sessions/{session_id}")
def get_session(session_id: str):
    history = _memory.load(session_id)
    # load() returns [] when no file exists — treat as 404 for clarity
    if not history:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found or is empty.")
    return {
        "session_id": session_id,
        "turn_count": len(history) // 2,
        "messages":   history,
    }


@router.delete("/sessions/{session_id}")
def clear_session(session_id: str):
    _memory.clear(session_id)
    _engine.reset(session_id)
    return {"status": "cleared", "session_id": session_id}


@router.get("/templates")
def list_templates():
    names = _router.list_templates()
    routing_map = _router.get_routing_map()
    return {
        "templates":        names,
        "count":            len(names),
        "routing_priority": routing_map.get("routing_priority", []),
        "guardrails":       routing_map.get("guardrails", []),
    }


@router.get("/templates/{template_name}")
def get_template(template_name: str):
    data = _router.get_template(template_name)
    if not data:
        raise HTTPException(status_code=404, detail=f"Template '{template_name}' not found.")
    return data


@router.get("/pipeline")
def get_pipeline():
    return {
        "pipeline_name": "MIRA Cognitive Orchestration Pipeline",
        "version":       "1.0.0",
        "stages":        PIPELINE_STAGES,
        "total_stages":  len(PIPELINE_STAGES),
    }
