from pydantic import BaseModel, Field, field_validator
from typing import Any


class ChatRequest(BaseModel):
    session_id: str = Field(
        min_length=1,
        max_length=64,
        description="Session identifier. Alphanumeric, hyphens, and underscores only.",
    )
    message: str = Field(
        min_length=1,
        max_length=8000,
        description="User message. Must not be empty or whitespace-only.",
    )

    @field_validator("message", mode="before")
    @classmethod
    def message_not_whitespace(cls, v: str) -> str:
        if isinstance(v, str) and not v.strip():
            raise ValueError("message must not be empty or whitespace-only")
        return v.strip()

    @field_validator("session_id", mode="before")
    @classmethod
    def session_id_safe(cls, v: str) -> str:
        if isinstance(v, str):
            safe = "".join(c for c in v if c.isalnum() or c in "-_")
            if not safe:
                raise ValueError(
                    "session_id must contain at least one alphanumeric character"
                )
            return safe
        return v


class ChatResponse(BaseModel):
    message: str
    metadata: dict[str, Any]
