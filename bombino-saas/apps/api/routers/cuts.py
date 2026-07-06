from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import List, Literal, Optional
import httpx

from config import settings

router = APIRouter()


# ── Schemas ────────────────────────────────────────────────────────────────

class CutRequest(BaseModel):
    cut_y: float = Field(..., description="Length of cut piece in metres")
    cut_x: float = Field(..., description="Width of cut piece in metres")
    corner: Literal["TL", "TR", "BL", "BR"] = Field("TL", description="Preferred placement corner")
    units: int = Field(1, ge=1, description="Number of units to cut")


class PreviewRequest(BaseModel):
    total_y: float = Field(..., description="Roll total length in metres")
    total_x: float = Field(..., description="Roll total width in metres")
    cuts: List[CutRequest]


# ── Endpoint ───────────────────────────────────────────────────────────────

@router.post("/preview", summary="Dry-run packing simulation")
async def preview_packing(payload: PreviewRequest):
    """
    Proxies to the cutting-engine microservice (MAXRECTS algorithm).
    Does NOT write to the database.
    """
    engine_url = settings.CUTTING_ENGINE_URL.rstrip("/") + "/preview"

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(engine_url, json=payload.model_dump())
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail=f"Cutting engine service is unavailable at {settings.CUTTING_ENGINE_URL}"
        )
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Cutting engine service timed out")

    if response.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"Cutting engine returned {response.status_code}: {response.text}"
        )

    return response.json()
