from fastapi import APIRouter
from app.schemas.chat import ChatRequest, ChatResponse
from app.core.orchestration import OrchestrationService
from app.core.world_model import WorldModelGateway
from app.services.llm_service import LLMService

router = APIRouter()

# Instantiate once at module load — these are thread-safe singletons
world_model = WorldModelGateway()
llm_service = LLMService()
orchestration_service = OrchestrationService(world_model, llm_service)


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest):
    result = orchestration_service.process(
        user_input=request.message,
        session_id=request.session_id,
    )
    return ChatResponse(
        message=result["message"],
        metadata=result["metadata"],
    )
