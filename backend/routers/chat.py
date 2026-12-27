"""Hybrid SQL + Vector RAG chat router."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.db.database import get_db
from backend.models.schemas import ChatRequest, ChatResponse
from backend.services.chat import HybridChatAgent

router = APIRouter(prefix="/api", tags=["chat"])


def get_chat_agent(settings: Settings = Depends(get_settings)) -> HybridChatAgent:
    return HybridChatAgent(settings=settings)


@router.post("/chat", response_model=ChatResponse)
def chat_with_assistant(
    payload: ChatRequest,
    db: Session = Depends(get_db),
    agent: HybridChatAgent = Depends(get_chat_agent),
) -> ChatResponse:
    """Answer structured and unstructured job-tracking questions with grounded citations."""
    try:
        return agent.chat(
            db=db,
            message=payload.message,
            history=payload.history,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
