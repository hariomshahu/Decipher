from __future__ import annotations

from pydantic import BaseModel


class UploadedFileRef(BaseModel):
    id: str
    filename: str
    user_id: str = "anonymous"


class ChatStreamRequest(BaseModel):
    query: str
    history: list[dict] = []
    uploaded_files: list[UploadedFileRef] = []
    conversation_id: str | None = None
    extended_thinking: bool = False


class FileInfo(BaseModel):
    id: str
    filename: str
    size: int
    num_pages: int | None = None
    full_text_length: int
    user_id: str


class UploadResponse(BaseModel):
    success: bool
    file: FileInfo | None = None
    error: str | None = None


class HealthResponse(BaseModel):
    success: bool
    status: str
    service: str
