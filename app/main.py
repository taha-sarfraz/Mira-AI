import logging
import sys

from dotenv import load_dotenv
load_dotenv()  # Must execute before any service import reads env vars

from fastapi import FastAPI
from app.api.chat import router as chat_router
from app.api.info import router as info_router

# ── Logging Configuration ─────────────────────────────────────────────────── #
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("mira.main")

# ── App ───────────────────────────────────────────────────────────────────── #
app = FastAPI(
    title="MIRA Cognitive Orchestration Backend",
    description=(
        "Structured cognitive orchestration engine. "
        "All LLM reasoning is governed by World Model constraints, "
        "behavioral logic, and reasoning templates. "
        "The LLM does not freestyle — it executes structured cognitive paths."
    ),
    version="1.0.0",
)

app.include_router(chat_router)
app.include_router(info_router)

logger.info("MIRA Orchestration Backend starting up")


@app.get("/")
def root():
    return {
        "status":  "MIRA Orchestration Running",
        "version": "1.0.0",
        "engine":  "cognitive_orchestration",
        "docs":    "/docs",
    }


@app.get("/health")
def health():
    return {"status": "ok"}
