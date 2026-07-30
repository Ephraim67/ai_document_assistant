import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field

class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = None

class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: EmailStr
    full_name: str | None
    is_active: bool
    created_at: datetime

class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"

class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    filename: str
    mime_type: str
    size_bytes: int
    status: str
    error: str | None
    created_at: datetime

class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    document_id: uuid.UUID | None = None
    # Omit to start a new conversation; pass an existing id to ask a
    # follow-up question with prior turns as context.
    conversation_id: uuid.UUID | None = None

class SourceRead(BaseModel):
    number: int
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    page: int | None
    position: int
    similarity: float
    snippet: str

class AskResponse(BaseModel):
    answer: str
    sources: list[SourceRead]
    # Always returned -- a new conversation's id if none was passed in,
    # so the client can pass it back on the next question in the thread.
    conversation_id: uuid.UUID

class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    role: str
    content: str
    sources: list[dict] | None
    created_at: datetime

class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str | None
    created_at: datetime
    updated_at: datetime

class ConversationDetailRead(ConversationRead):
    messages: list[MessageRead]