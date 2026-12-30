"""
BHAM – Registratore Trend.

La Watch List campiona dal browser: se il portatile va in sospensione o la
scheda si chiude, la registrazione finisce. Qui il campionamento vive nel demone
e finisce su disco, così una campagna notturna su una centrale termica resta
completa anche se nessuno la guarda.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from core import resource_guard
from core.commissioning_store import CommissioningStore, store as default_store
from core.logger import logger
from scanners.field_tools import SHARED_READER_PREFIX
from scanners.point_reader import PointReading, PointSpec, read_points

log = logger.getChild("trend")

MAX_POINTS = 64
MIN_INTERVAL_S = 1.0
#: Letture fallite consecutive prima di dichiarare persa la comunicazione.
COMM_LOST_AFTER = 3


@dataclass
class TrendPoint:
    spec: PointSpec
    low: Optional[float] = None
    high: Optional[float] = None
    id: int = 0
    alarm: str = ""            # "" | "high" | "low"
    failures: int = 0
    comm_lost: bool = False

    def evaluate(self, reading: PointReading) -> list[dict[str, Any]]:
        """Eventi generati da questa lettura. Solo sulle transizioni, mai a ogni campione."""
        events: list[dict[str, Any]] = []

        def emit(kind: str, message: str) -> None:
            events.append({"point_id": self.id, "kind": kind, "value": reading.value,
                           "message": f"{self.spec.label}: {message}"})

        if not reading.ok:
            self.failures += 1
            if self.failures == COMM_LOST_AFTER:
                self.comm_lost = True
                emit("comm_lost", f"comunicazione persa ({reading.error})")
            return events

        self.failures = 0
        if self.comm_lost:
            self.comm_lost = False
            emit("clear", "comunicazione ripristinata")

        value, unit = reading.value, self.spec.unit
        now = ""
        if self.high is not None and value > self.high:
            now = "high"
        elif self.low is not None and value < self.low:
            now = "low"
        if now != self.alarm:
            if now:
                limit = self.high if now == "high" else self.low
                emit(now, f"{value:g} {unit} {'sopra' if now == 'high' else 'sotto'} la soglia {limit:g} {unit}".strip())
            else:
                emit("clear", f"rientrato nei limiti ({value:g} {unit})".replace(" )", ")"))
            self.alarm = now
        return events


@dataclass
class Campaign:
    id: str
    name: str
    interval_s: float
    duration_s: Optional[float]
    points: list[TrendPoint]
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)
    task: Optional[asyncio.Task] = None
    final_status: str = "completed"
    cycles: int = 0
    overruns: int = 0


class TrendRecorder:
    def __init__(self, store: CommissioningStore = default_store) -> None:
        self.store = store
        self._active: dict[str, Campaign] = {}

    @property
    def active_ids(self) -> list[str]:
        return list(self._active)

    def is_active(self, campaign_id: str) -> bool:
        return campaign_id in self._active

    async def start(
        self, name: str, points: list[TrendPoint], interval_s: float,
        duration_s: Optional[float] = None,
    ) -> str:
        """
        Avvia una campagna. Solleva `ResourceBusyError` se una porta seriale è
        già in uso: due master sullo stesso bus falserebbero entrambe le letture.
        """
        if not points:
            raise ValueError("Selezionare almeno un punto da registrare.")
        if len(points) > MAX_POINTS:
            raise ValueError(f"Massimo {MAX_POINTS} punti per campagna.")
        if interval_s < MIN_INTERVAL_S:
            raise ValueError(f"Intervallo minimo {MIN_INTERVAL_S:g} s.")

        campaign_id = uuid.uuid4().hex[:12]
        owner = SHARED_READER_PREFIX + campaign_id
        ports = sorted({p.spec.port for p in points if p.spec.protocol == "modbus_rtu"})
        try:
            for port in ports:
                resource_guard.acquire(resource_guard.serial_resource(port), owner, f"Registratore Trend «{name}»")
            ids = self.store.create_campaign(
                campaign_id, name, interval_s, duration_s,
                [{"spec": p.spec.model_dump(), "low": p.low, "high": p.high} for p in points],
            )
        except Exception:
            resource_guard.release_session(owner)
            raise
        for point, pid in zip(points, ids):
            point.id = pid

        campaign = Campaign(campaign_id, name, interval_s, duration_s, points)
        self._active[campaign_id] = campaign
        campaign.task = asyncio.create_task(self._run(campaign, owner), name=f"trend-{campaign_id}")
        log.info("Campagna trend «%s» avviata: %d punti ogni %gs", name, len(points), interval_s)
        return campaign_id

    async def stop(self, campaign_id: str, status: str = "completed") -> bool:
        campaign = self._active.get(campaign_id)
        if campaign is None:
            return False
        campaign.final_status = status
        # Si attende la fine del ciclo invece di cancellarlo: una lettura
        # seriale già partita terrebbe la porta occupata dopo il rilascio.
        campaign.stop_event.set()
        if campaign.task:
            await campaign.task
        return True

    async def shutdown(self) -> None:
        for campaign_id in self.active_ids:
            await self.stop(campaign_id, status="interrupted")

    async def _run(self, campaign: Campaign, owner: str) -> None:
        started = time.monotonic()
        tick = 0
        try:
            while not campaign.stop_event.is_set():
                await self._cycle(campaign)
                elapsed = time.monotonic() - started
                if campaign.duration_s and elapsed >= campaign.duration_s:
                    break
                # Cadenza fissa sull'origine: la durata delle letture non si
                # accumula come deriva. I cicli mancati si contano, non si rincorrono.
                # Il timer può svegliarsi qualche millisecondo prima della
                # scadenza: senza `tick + 1` lo stesso ciclo verrebbe ripetuto.
                due = max(tick + 1, int(elapsed // campaign.interval_s) + 1)
                campaign.overruns += max(0, due - tick - 1)
                tick = due
                delay = started + tick * campaign.interval_s - time.monotonic()
                if campaign.duration_s:
                    delay = min(delay, started + campaign.duration_s - time.monotonic())
                try:
                    await asyncio.wait_for(campaign.stop_event.wait(), timeout=max(0.0, delay))
                except asyncio.TimeoutError:
                    pass
        except Exception as exc:
            campaign.final_status = "error"
            log.error("Campagna trend «%s» interrotta da un errore: %s", campaign.name, exc)
        finally:
            self._active.pop(campaign.id, None)
            resource_guard.release_session(owner)
            try:
                self.store.finish_campaign(campaign.id, campaign.final_status, campaign.overruns)
            except Exception as exc:
                log.error("Chiusura campagna %s non registrata: %s", campaign.id, exc)
            self._broadcast({"event": "trend_finished", "campaign_id": campaign.id,
                             "status": campaign.final_status, "name": campaign.name})
            log.info("Campagna trend «%s» conclusa (%s, %d cicli)",
                     campaign.name, campaign.final_status, campaign.cycles)

    async def _cycle(self, campaign: Campaign) -> None:
        ts = time.time()
        timeout = min(2.0, max(0.5, campaign.interval_s))
        readings = await read_points([p.spec for p in campaign.points], timeout=timeout)
        samples, events = [], []
        for point, reading in zip(campaign.points, readings):
            samples.append((point.id, reading.value if reading.ok else None, reading.error))
            events.extend(point.evaluate(reading))
        await asyncio.to_thread(self.store.add_cycle, campaign.id, ts, samples, events)
        campaign.cycles += 1

        self._broadcast({"event": "trend_sample", "campaign_id": campaign.id, "ts": ts,
                         "values": {str(pid): value for pid, value, _ in samples}})
        for event in events:
            (log.info if event["kind"] == "clear" else log.warning)("Trend – %s", event["message"])
            self._broadcast({"event": "trend_event", "campaign_id": campaign.id, "ts": ts, **event})

    @staticmethod
    def _broadcast(payload: dict[str, Any]) -> None:
        # La telemetria è accessoria: un suo guasto non deve fermare la registrazione.
        try:
            from api.websockets import manager
            manager.broadcast_sync(payload)
        except Exception as exc:
            log.debug("Evento trend non inoltrato ai client: %s", exc)


trend_recorder = TrendRecorder()
