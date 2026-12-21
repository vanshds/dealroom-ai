"""Schemas for the LLM provider abstraction (M7.1)."""

from pydantic import BaseModel


class LLMResponse(BaseModel):
    text: str
    model: str
    stop_reason: str
