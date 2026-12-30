"""
BHAM – Prove di accettazione automatiche (piani di collaudo).

Un piano è un elenco di verifiche: "leggi questo punto, deve valere così".
L'esecuzione è di sola lettura, quindi si può lanciare su un impianto in marcia
senza sbloccare il Safe Mode. L'esito è un documento sigillato con SHA-256 e
annotato nel Registro Manovre: ciò che si allega al verbale è ciò che è stato
misurato.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from core.commissioning_store import CommissioningStore, store as default_store
from core.logger import logger
from scanners.point_reader import PointReading, PointSpec, inventory_points, read_points

log = logger.getChild("acceptance")

MAX_CHECKS = 300

Operator = Literal["readable", "approx", "between", "gte", "lte"]


class AcceptanceCheck(BaseModel):
    """Singola verifica: un punto e il criterio che deve rispettare."""

    point: PointSpec
    operator: Operator = Field("readable", description="readable | approx | between | gte | lte")
    expected: Optional[float] = Field(None, description="Valore atteso (approx) o limite (gte/lte)")
    tolerance: float = Field(0.0, ge=0, description="Scarto ammesso, in unità del punto (approx)")
    low: Optional[float] = Field(None, description="Limite inferiore (between)")
    high: Optional[float] = Field(None, description="Limite superiore (between)")
    required: bool = Field(True, description="Se False, un esito negativo produce una riserva e non una bocciatura")
    note: str = Field("", max_length=300)

    @model_validator(mode="after")
    def _check_criterion(self) -> "AcceptanceCheck":
        if self.operator in ("approx", "gte", "lte") and self.expected is None:
            raise ValueError(f"Il criterio '{self.operator}' richiede il valore atteso.")
        if self.operator == "between":
            if self.low is None or self.high is None:
                raise ValueError("Il criterio 'between' richiede entrambi i limiti.")
            if self.low > self.high:
                raise ValueError("Il limite inferiore supera quello superiore.")
        if any(v is not None and not math.isfinite(v) for v in (self.expected, self.low, self.high, self.tolerance)):
            raise ValueError("I limiti devono essere numeri finiti.")
        return self

    @property
    def criterion(self) -> str:
        unit = f" {self.point.unit}" if self.point.unit else ""
        if self.operator == "approx":
            return f"{self.expected:g} ± {self.tolerance:g}{unit}"
        if self.operator == "between":
            return f"{self.low:g} … {self.high:g}{unit}"
        if self.operator == "gte":
            return f"≥ {self.expected:g}{unit}"
        if self.operator == "lte":
            return f"≤ {self.expected:g}{unit}"
        return "leggibile"

    def accepts(self, value: float) -> bool:
        # Margine relativo per l'aritmetica binaria: 20.1 ± 0.1 deve accettare 20.2.
        eps = 1e-9 * max(1.0, abs(value))
        if self.operator == "approx":
            return abs(value - self.expected) <= self.tolerance + eps
        if self.operator == "between":
            return self.low - eps <= value <= self.high + eps
        if self.operator == "gte":
            return value >= self.expected - eps
        if self.operator == "lte":
            return value <= self.expected + eps
        return True


# ── Sigillo ───────────────────────────────────────────────────────────────────

def _canonical(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def present_run(row: dict[str, Any]) -> dict[str, Any]:
    """Documento di prova con impronta e verifica d'integrità ricalcolata."""
    document = json.loads(row["document"])
    return {**document, "digest": row["digest"], "intact": _digest(row["document"]) == row["digest"]}


# ── Esecuzione ────────────────────────────────────────────────────────────────

def _outcome(check: AcceptanceCheck, reading: PointReading) -> dict[str, Any]:
    if not reading.ok:
        status, detail = "error", reading.error or "Lettura non riuscita"
    elif check.accepts(reading.value):
        status, detail = "pass", ""
    else:
        status, detail = "fail", f"Misurato {reading.text}, atteso {check.criterion}"
    return {
        "label": check.point.label,
        "reference": check.point.reference,
        "criterion": check.criterion,
        "measured": reading.value,
        "measured_text": reading.text,
        "unit": check.point.unit,
        "status": status,
        "required": check.required,
        "detail": detail,
        "note": check.note,
        "elapsed_ms": reading.elapsed_ms,
    }


def _verdict(results: list[dict[str, Any]]) -> str:
    bad = [r for r in results if r["status"] != "pass"]
    if not bad:
        return "passed"
    return "failed" if any(r["required"] for r in bad) else "reserve"


def _apply_to_devices(checks: list[AcceptanceCheck], results: list[dict[str, Any]],
                      plan_name: str, operator: str) -> int:
    """Riporta l'esito sullo stato di collaudo dei dispositivi toccati dal piano."""
    from data.state import state

    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for check, result in zip(checks, results):
        p = check.point
        if p.protocol == "bacnet":
            key = ("bacnet", str(p.device_id))
        else:
            endpoint = p.port
            if p.protocol == "modbus_tcp":
                endpoint = p.ip if p.tcp_port == 502 else f"{p.ip}:{p.tcp_port}"
            key = ("modbus", f"{endpoint}-{p.slave_id}")
        groups.setdefault(key, []).append(result)

    updated = 0
    for (protocol, identifier), items in groups.items():
        passed = sum(r["status"] == "pass" for r in items)
        status = {"passed": "ok", "reserve": "warning", "failed": "failed"}[_verdict(items)]
        updated += state.update_device_commissioning(
            protocol, identifier, status,
            notes=f"Prova «{plan_name}»: {passed}/{len(items)} verifiche superate",
            commissioned_by=operator,
        )
    return updated


async def run_plan(
    plan_id: str, *, operator: str, job_order: str = "", apply_to_devices: bool = False,
    timeout: float = 1.5, store: CommissioningStore = default_store,
) -> dict[str, Any]:
    """Esegue un piano e ne archivia l'esito. Solleva `KeyError` se non esiste."""
    plan = store.get_plan(plan_id)
    if plan is None:
        raise KeyError(plan_id)
    checks = [AcceptanceCheck.model_validate(c) for c in plan["checks"]]
    if not checks:
        raise ValueError("Il piano non contiene verifiche.")

    from core.simulator import simulator
    from data.state import state
    from scanners.field_tools import hold_ports

    started = time.time()
    simulated = simulator.is_active
    ports = [] if simulated else [c.point.port for c in checks if c.point.protocol == "modbus_rtu"]
    # Porta occupata non significa impianto bocciato: la prova non parte affatto.
    with hold_ports(ports, f"Prova di collaudo «{plan['name']}»"):
        readings = await read_points([c.point for c in checks], timeout=timeout)
    results = [_outcome(c, r) for c, r in zip(checks, readings)]
    finished = time.time()
    counts = {s: sum(r["status"] == s for r in results) for s in ("pass", "fail", "error")}

    document = {
        "id": uuid.uuid4().hex[:12],
        "plan_id": plan_id,
        "plan_name": plan["name"],
        "operator": operator,
        "job_order": job_order,
        "site": state.session_config.site_name if state.session_config else "",
        "started_at": datetime.fromtimestamp(started, timezone.utc).isoformat(timespec="seconds"),
        "finished_at": datetime.fromtimestamp(finished, timezone.utc).isoformat(timespec="seconds"),
        "duration_s": round(finished - started, 2),
        # Una prova sul simulatore non deve poter passare per un collaudo reale.
        "simulated": simulated,
        "verdict": _verdict(results),
        "counts": counts,
        "results": results,
    }
    text = _canonical(document)
    digest = _digest(text)
    store.save_run(document["id"], plan_id, finished, text, digest)

    from core.audit_journal import audit_journal
    await asyncio.to_thread(
        audit_journal.record_event,
        action="acceptance_run", operator=operator, job_order=job_order or "N/A",
        details={"run_id": document["id"], "plan": plan["name"], "verdict": document["verdict"],
                 "counts": counts, "simulated": simulated, "sha256": digest},
    )
    if apply_to_devices:
        _apply_to_devices(checks, results, plan["name"], operator)

    log.info("Prova «%s»: %s (%d ok, %d fuori limite, %d errori)",
             plan["name"], document["verdict"], counts["pass"], counts["fail"], counts["error"])
    return {**document, "digest": digest, "intact": True}


def runs_for_report(store: CommissioningStore = default_store) -> list[dict[str, Any]]:
    """
    Ultima esecuzione di ciascun piano pertinente all'inventario corrente.

    L'archivio attraversa i cantieri: nel verbale entrano solo le prove dello
    stesso sito, eseguite dopo il censimento dei dispositivi che descrive.
    """
    from data.state import state

    found = [d.discovered_at for group in (state.modbus_devices, state.bacnet_devices)
             for d in list(group.values())]
    if not found:
        return []
    since = min(found).timestamp()
    site = state.session_config.site_name if state.session_config else ""
    latest: dict[str, dict[str, Any]] = {}
    for row in store.list_runs(200):
        run = present_run(row)
        if row["finished_at"] >= since and run.get("site", "") == site:
            latest.setdefault(row["plan_id"], run)
    return list(latest.values())


# ── Bozza dall'inventario ─────────────────────────────────────────────────────

#: Campi di plausibilità per unità: larghi di proposito. Intercettano sonde
#: scollegate, scale sbagliate e registri interpretati col tipo errato; i limiti
#: di progetto li mette il collaudatore.
_PLAUSIBLE: dict[str, tuple[float, float]] = {
    "°c": (-30.0, 120.0),
    "%": (0.0, 100.0),
    "%rh": (0.0, 100.0),
    "hz": (0.0, 65.0),
    "bar": (0.0, 45.0),
    "ppm": (0.0, 5000.0),
    "v": (0.0, 480.0),
}


def draft_checks() -> list[AcceptanceCheck]:
    """Bozza di piano dall'inventario: leggibilità e plausibilità di ogni punto."""
    checks = []
    for point in inventory_points()[:MAX_CHECKS]:
        limits = _PLAUSIBLE.get(point.unit.strip().lower())
        checks.append(
            AcceptanceCheck(point=point, operator="between", low=limits[0], high=limits[1])
            if limits else AcceptanceCheck(point=point)
        )
    return checks
