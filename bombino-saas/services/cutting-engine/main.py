"""
Cutting Engine Service
Exposes the MAXRECTS packing algorithm over HTTP so the API can call it
without any sys.path manipulation or shared-filesystem dependencies.
Runs on port 8001 (see infra/docker-compose.yml).
"""
from fastapi import FastAPI
from pydantic import BaseModel, Field
from typing import List, Literal

from algorithms.maxrects import pack_roll_cuts, Cut as AlgoCut

app = FastAPI(title="Bombino Cutting Engine", version="1.0.0")


# ── Schemas ────────────────────────────────────────────────────────────────

class CutIn(BaseModel):
    cut_y: float = Field(..., description="Length of the cut piece in metres")
    cut_x: float = Field(..., description="Width of the cut piece in metres")
    corner: Literal["TL", "TR", "BL", "BR"] = Field("TL")
    units: int = Field(1, ge=1)


class PreviewIn(BaseModel):
    total_y: float = Field(..., description="Roll total length in metres")
    total_x: float = Field(..., description="Roll total width in metres")
    cuts: List[CutIn]


class PlacedCutOut(BaseModel):
    cut_id: str
    pos_x: float
    pos_y: float
    width: float
    height: float
    fits: bool
    corner: str


class PreviewOut(BaseModel):
    placed: List[PlacedCutOut]
    utilization_pct: float
    waste_area: float


# ── Endpoints ──────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok", "service": "cutting-engine"}


@app.post("/preview", response_model=PreviewOut, summary="Dry-run MAXRECTS packing simulation")
def preview_packing(payload: PreviewIn) -> PreviewOut:
    algo_cuts = [
        AlgoCut(cut_y=c.cut_y, cut_x=c.cut_x, corner=c.corner, units=c.units)
        for c in payload.cuts
    ]
    result = pack_roll_cuts(payload.total_y, payload.total_x, algo_cuts)

    total_area = payload.total_y * payload.total_x
    used_area = sum(
        p.width * p.height for p in result.placed if p.fits
    )
    utilization_pct = round((used_area / total_area * 100) if total_area > 0 else 0.0, 2)
    waste_area = round(total_area - used_area, 6)

    return PreviewOut(
        placed=[
            PlacedCutOut(
                cut_id=p.cut_id,
                pos_x=p.pos_x,
                pos_y=p.pos_y,
                width=p.width,
                height=p.height,
                fits=p.fits,
                corner=p.corner,
            )
            for p in result.placed
        ],
        utilization_pct=utilization_pct,
        waste_area=waste_area,
    )
