"""
BHAM – API del Centro Collaudo: diagnosi, registratore trend, piani di prova.
"""

from __future__ import annotations

import asyncio
import csv
import io
import uuid
from datetime import datetime, timezone
from typing import Any, Iterator, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator

from core.acceptance import MAX_CHECKS, AcceptanceCheck, draft_checks, present_run, run_plan
from core.commissioning_store import store
from core.plant_doctor import diagnose
from core.resource_guard import ResourceBusyError
from core.trend_recorder import MAX_POINTS, MIN_INTERVAL_S, TrendPoint, trend_recorder
from scanners.point_reader import PointSpec, inventory_points

router = APIRouter(prefix="/commissioning", tags=["commissioning"])


# ── Schemi ────────────────────────────────────────────────────────────────────

class Finding(BaseModel):
    code: str
    severity: Literal["critical", "warning", "info"]
    category: str
    title: str
    detail: str
    action: str
    entities: list[str]
    entity_count: int


class DiagnosisResponse(BaseModel):
    generated_at: str
    devices: int
    score: Optional[int] = Field(None, description="0-100; null se l'inventario è vuoto")
    counts: dict[str, int]
    rules_evaluated: int
    rules_failed: list[str]
    findings: list[Finding]


class TrendPointRequest(BaseModel):
    point: PointSpec
    low: Optional[float] = Field(None, description="Soglia di allarme inferiore")
    high: Optional[float] = Field(None, description="Soglia di allarme superiore")

    @model_validator(mode="after")
    def _check(self) -> "TrendPointRequest":
        if self.low is not None and self.high is not None and self.low > self.high:
            raise ValueError("La soglia inferiore supera quella superiore.")
        return self


class TrendStartRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    points: list[TrendPointRequest] = Field(..., min_length=1, max_length=MAX_POINTS)
    interval_s: float = Field(10.0, ge=MIN_INTERVAL_S, le=3600)
    duration_s: Optional[float] = Field(None, gt=0, le=31 * 86400, description="Omesso: fino ad arresto manuale")


class TrendCampaign(BaseModel):
    id: str
    name: str
    interval_s: float
    duration_s: Optional[float] = None
    status: Literal["running", "completed", "interrupted", "error"]
    created_at: float
    ended_at: Optional[float] = None
    overruns: int = Field(0, description="Cicli saltati perché le letture superavano l'intervallo")
    point_count: int = 0
    event_count: int = 0


class TrendPointDetail(BaseModel):
    id: int
    spec: PointSpec
    low: Optional[float] = None
    high: Optional[float] = None
    stats: dict[str, Optional[float]]
    series: list[dict[str, Optional[float]]] = Field(..., description="Serie decimata con min/avg/max per intervallo")


class TrendDetail(TrendCampaign):
    points: list[TrendPointDetail]
    events: list[dict[str, Any]]


class PlanRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    checks: list[AcceptanceCheck] = Field(..., min_length=1, max_length=MAX_CHECKS)


class PlanResponse(BaseModel):
    id: str
    name: str
    checks: list[AcceptanceCheck]
    updated_at: float


class RunRequest(BaseModel):
    operator: str = Field(..., min_length=1, max_length=120)
    job_order: str = Field("", max_length=120)
    apply_to_devices: bool = Field(False, description="Riporta l'esito sullo stato di collaudo dei dispositivi")


class RunResponse(BaseModel):
    id: str
    plan_id: str
    plan_name: str
    operator: str
    job_order: str
    site: str = ""
    started_at: str
    finished_at: str
    duration_s: float
    simulated: bool
    verdict: Literal["passed", "reserve", "failed"]
    counts: dict[str, int]
    results: list[dict[str, Any]]
    digest: str
    intact: bool = Field(..., description="False se il documento archiviato non corrisponde più all'impronta")


class DeletedResponse(BaseModel):
    deleted: bool


# ── Diagnosi e punti ──────────────────────────────────────────────────────────

@router.get("/diagnosis", response_model=DiagnosisResponse, summary="Diagnosi d'impianto sui dati già raccolti")
async def get_diagnosis() -> dict:
    return await asyncio.to_thread(diagnose)


@router.get("/points", response_model=list[PointSpec], summary="Punti dell'inventario registrabili e collaudabili")
async def get_points() -> list[PointSpec]:
    return inventory_points()


# ── Trend ─────────────────────────────────────────────────────────────────────

def _campaign_or_404(campaign_id: str) -> dict:
    campaign = store.get_campaign(campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campagna trend non trovata.")
    return campaign


@router.get("/trends", response_model=list[TrendCampaign], summary="Elenco delle campagne di trend")
async def list_trends() -> list[dict]:
    return await asyncio.to_thread(store.list_campaigns)


@router.post("/trends", response_model=TrendCampaign, summary="Avvia una campagna di trend")
async def start_trend(req: TrendStartRequest) -> dict:
    try:
        campaign_id = await trend_recorder.start(
            req.name.strip() or "Trend",
            [TrendPoint(spec=p.point, low=p.low, high=p.high) for p in req.points],
            req.interval_s, req.duration_s,
        )
    except ResourceBusyError as busy:
        raise HTTPException(status_code=409, detail=busy.as_detail()) from busy
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**await asyncio.to_thread(_campaign_or_404, campaign_id), "point_count": len(req.points)}


@router.get("/trends/{campaign_id}", response_model=TrendDetail, summary="Dettaglio, statistiche e serie decimate")
async def get_trend(campaign_id: str, buckets: int = Query(300, ge=20, le=2000)) -> dict:
    def _load() -> dict:
        campaign = _campaign_or_404(campaign_id)
        stats = store.point_stats(campaign_id)
        keep = ("total", "good", "min", "max", "avg", "last", "last_ts", "availability_pct")
        points = [
            {**p, "stats": {k: stats[p["id"]][k] for k in keep}, "series": store.series(p["id"], buckets)}
            for p in store.get_points(campaign_id)
        ]
        events = store.events(campaign_id)
        return {**campaign, "points": points, "events": events, "point_count": len(points),
                "event_count": store.event_count(campaign_id)}

    return await asyncio.to_thread(_load)


@router.post("/trends/{campaign_id}/stop", response_model=TrendCampaign, summary="Arresta una campagna in corso")
async def stop_trend(campaign_id: str) -> dict:
    await asyncio.to_thread(_campaign_or_404, campaign_id)
    if not await trend_recorder.stop(campaign_id):
        raise HTTPException(status_code=409, detail="La campagna non è in corso.")
    return await asyncio.to_thread(_campaign_or_404, campaign_id)


@router.delete("/trends/{campaign_id}", response_model=DeletedResponse, summary="Elimina una campagna conclusa")
async def delete_trend(campaign_id: str) -> dict:
    await asyncio.to_thread(_campaign_or_404, campaign_id)
    if trend_recorder.is_active(campaign_id):
        raise HTTPException(status_code=409, detail="Arrestare la campagna prima di eliminarla.")
    return {"deleted": await asyncio.to_thread(store.delete_campaign, campaign_id)}


def _csv_safe(text: str) -> str:
    """Neutralizza le formule: le etichette arrivano dai dispositivi in campo."""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/trends/{campaign_id}/csv", summary="Esporta tutti i campioni in CSV", response_class=StreamingResponse)
async def export_trend(campaign_id: str) -> StreamingResponse:
    await asyncio.to_thread(_campaign_or_404, campaign_id)
    points = {p["id"]: PointSpec.model_validate(p["spec"]) for p in await asyncio.to_thread(store.get_points, campaign_id)}

    def _rows() -> Iterator[str]:
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
        yield "\ufeff"
        writer.writerow(["Timestamp UTC", "Punto", "Riferimento", "Valore", "Unità", "Errore"])
        for n, s in enumerate(store.raw_samples(campaign_id), start=1):
            spec = points[s["point_id"]]
            writer.writerow([
                datetime.fromtimestamp(s["ts"], timezone.utc).isoformat(timespec="milliseconds"),
                _csv_safe(spec.label), spec.reference,
                "" if s["value"] is None else s["value"], _csv_safe(spec.unit), _csv_safe(s["error"] or ""),
            ])
            if n % 500 == 0:
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate()
        yield buffer.getvalue()

    return StreamingResponse(
        _rows(), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="BHAM_Trend_{campaign_id}.csv"'})


# ── Piani di collaudo ─────────────────────────────────────────────────────────

@router.get("/plans", response_model=list[PlanResponse], summary="Piani di collaudo salvati")
async def list_plans() -> list[dict]:
    return await asyncio.to_thread(store.list_plans)


@router.get("/plans/draft", response_model=list[AcceptanceCheck], summary="Bozza di verifiche dall'inventario")
async def get_draft() -> list[AcceptanceCheck]:
    return draft_checks()


def _save_plan(plan_id: str, req: PlanRequest) -> dict:
    store.save_plan(plan_id, req.name, [c.model_dump() for c in req.checks])
    return store.get_plan(plan_id)


@router.post("/plans", response_model=PlanResponse, summary="Crea un piano di collaudo")
async def create_plan(req: PlanRequest) -> dict:
    return await asyncio.to_thread(_save_plan, uuid.uuid4().hex[:12], req)


@router.put("/plans/{plan_id}", response_model=PlanResponse, summary="Aggiorna un piano di collaudo")
async def update_plan(plan_id: str, req: PlanRequest) -> dict:
    if await asyncio.to_thread(store.get_plan, plan_id) is None:
        raise HTTPException(status_code=404, detail="Piano di collaudo non trovato.")
    return await asyncio.to_thread(_save_plan, plan_id, req)


@router.delete("/plans/{plan_id}", response_model=DeletedResponse,
               summary="Elimina un piano (le esecuzioni archiviate restano)")
async def delete_plan(plan_id: str) -> dict:
    if not await asyncio.to_thread(store.delete_plan, plan_id):
        raise HTTPException(status_code=404, detail="Piano di collaudo non trovato.")
    return {"deleted": True}


@router.post("/plans/{plan_id}/run", response_model=RunResponse, summary="Esegue il piano (sola lettura)")
async def execute_plan(plan_id: str, req: RunRequest) -> dict:
    operator = req.operator.strip()
    if not operator:
        raise HTTPException(status_code=400, detail="Indicare il nome del collaudatore.")
    try:
        return await run_plan(plan_id, operator=operator, job_order=req.job_order.strip(),
                              apply_to_devices=req.apply_to_devices)
    except KeyError:
        raise HTTPException(status_code=404, detail="Piano di collaudo non trovato.") from None
    except ResourceBusyError as busy:
        raise HTTPException(status_code=409, detail=busy.as_detail()) from busy
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/runs", response_model=list[RunResponse], summary="Esecuzioni archiviate, con verifica d'integrità")
async def list_runs(limit: int = Query(50, ge=1, le=500)) -> list[dict]:
    rows = await asyncio.to_thread(store.list_runs, limit)
    return [present_run(r) for r in rows]


@router.get("/runs/{run_id}", response_model=RunResponse, summary="Una singola esecuzione")
async def get_run(run_id: str) -> dict:
    row = await asyncio.to_thread(store.get_run, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Esecuzione non trovata.")
    return present_run(row)
