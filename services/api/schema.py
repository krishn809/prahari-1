from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class ReportIn(BaseModel):
    text: str = Field(..., min_length=2, max_length=2000)
    kind: str = "field"
    source: Optional[str] = None


class ApproveIn(BaseModel):
    role: str = "commander"
    actor: str = "NDMA-IC-01"


class RejectIn(BaseModel):
    reason: str = Field(..., min_length=2, max_length=500)
    role: str = "commander"
    actor: str = "NDMA-IC-01"


class EstopIn(BaseModel):
    on: bool = True
    actor: str = "NDMA-IC-01"


class PolicyIn(BaseModel):
    fairness: Optional[int] = Field(None, ge=0, le=500)
    value: Optional[Dict[str, int]] = None
    severity: Optional[Dict[str, int]] = None
    actor: str = "NDMA-IC-01"


class ModeIn(BaseModel):
    offline: bool
    link_ok: Optional[bool] = None
    actor: str = "NDMA-IC-01"


class WhatIfIn(BaseModel):
    block: List[str] = Field(default_factory=list)
    fairness: Optional[int] = Field(None, ge=0, le=500)
    value: Optional[Dict[str, int]] = None
    severity: Optional[Dict[str, int]] = None


class IncActIn(BaseModel):
    actor: str = "NDMA-IC-01"


class RescueIn(BaseModel):
    zone: str
    note: str = "human-approved rescue"
    actor: str = "NDMA-IC-01"


class EmergencyGuideIn(BaseModel):
    state: str = "Maharashtra"
    district: str = "Palghar"
    taluka: str = "Palghar"
    city: str = "Palghar"
    emergency_type: str = "Flood / Waterlogging"
    people_affected: int = Field(1, ge=1, le=500000)
    danger_level: str = "Unsure / escalating"
    description: str = Field(..., min_length=4, max_length=2000)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lon: Optional[float] = Field(None, ge=-180, le=180)


class SosIn(BaseModel):
    state: str = "Maharashtra"
    district: str = ""
    taluka: str = ""
    city: str = ""
    emergency_type: str = "Flood / Waterlogging"
    people_affected: int = Field(1, ge=1, le=500000)
    danger_level: str = "Yes — immediate danger"
    description: str = Field(..., min_length=2, max_length=2000)
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lon: Optional[float] = Field(None, ge=-180, le=180)
    actor: str = "CITIZEN-SOS"

