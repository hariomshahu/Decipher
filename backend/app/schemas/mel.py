"""Pydantic models for the /api/mel/* router."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ProgramInfo(BaseModel):
    program_name: str = Field(..., min_length=1, max_length=300)
    description: str = Field(..., min_length=1, max_length=4000)
    objectives: list[str] = []
    duration: str | None = None
    location: str | None = None
    target_beneficiaries: str | None = None
    budget: str | None = None
    sectors: list[str] = []
    organizations: list[str] = []


class GenerateRequest(BaseModel):
    program_info: ProgramInfo
    plan_id: str | None = None  # if provided, overwrite that plan


class RegenerateSectionRequest(BaseModel):
    plan_id: str
    section_name: str
    feedback: str | None = None


class FollowupRequest(BaseModel):
    plan_id: str
    message: str = Field(..., min_length=1, max_length=2000)


class FormatRequest(BaseModel):
    mel_plan: dict


class HealthResponse(BaseModel):
    success: bool
    status: str
    service: str
