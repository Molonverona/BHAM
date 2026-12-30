"""
BHAM – Lettura uniforme di un punto d'impianto.

Registratore Trend, prove di collaudo e diagnosi devono poter dire "leggi questo
punto" senza sapere se è un holding register float a word invertite o un
analog-input BACnet. `PointSpec` descrive il punto, `read_points` lo legge e
restituisce sempre un numero oppure un motivo leggibile: mai un'eccezione, mai
un valore inventato.
"""

from __future__ import annotations

import asyncio
import math
import time
from typing import Any, Literal, Optional, Sequence

from pydantic import BaseModel, Field, model_validator

from core.bacnet_objects import canonical_type, normalize_objects
from core.resource_guard import serial_resource

DataType = Literal[
    "uint16", "int16", "uint32", "uint32_le", "int32", "int32_le",
    "float32", "float32_le", "float64", "int64", "bool",
]

#: Tipo dati → (registri da leggere, chiave di `decode_modbus_value`).
_DECODERS: dict[str, tuple[int, str]] = {
    "uint16": (1, "uint16"),
    "int16": (1, "int16"),
    "uint32": (2, "uint32_be"),
    "uint32_le": (2, "uint32_le"),
    "int32": (2, "int32_be"),
    "int32_le": (2, "int32_le"),
    "float32": (2, "float32_be"),
    "float32_le": (2, "float32_le"),
    "float64": (4, "float64_be"),
    "int64": (4, "int64"),
    "bool": (1, "uint16"),
}

_FUNCTION_CODES = {"coil": 1, "discrete": 2, "holding": 3, "input": 4}


class PointSpec(BaseModel):
    """Un punto leggibile, con tutto ciò che serve a raggiungerlo."""

    protocol: Literal["modbus_rtu", "modbus_tcp", "bacnet"] = Field(..., description="Protocollo del punto")
    label: str = Field("", max_length=120, description="Etichetta leggibile")
    unit: str = Field("", max_length=24, description="Unità ingegneristica")

    # Modbus
    port: Optional[str] = Field(None, description="Porta seriale (RTU)")
    baudrate: int = Field(9600, ge=300, le=921600)
    parity: Literal["N", "E", "O"] = "N"
    stopbits: Literal[1, 2] = 1
    ip: Optional[str] = Field(None, description="Indirizzo IP (TCP)")
    tcp_port: int = Field(502, ge=1, le=65535)
    slave_id: int = Field(1, ge=0, le=255)
    register_type: Literal["holding", "input", "coil", "discrete"] = "holding"
    address: int = Field(0, ge=0, le=65535)
    data_type: DataType = "uint16"
    scale: float = Field(1.0, description="Valore ingegneristico = grezzo × scale + offset")
    offset: float = 0.0

    # BACnet
    device_id: Optional[int] = Field(None, ge=0, le=4194303)
    device_address: Optional[str] = Field(None, description="Indirizzo BACnet; se assente si usa quello censito")
    object_type: str = "analog-input"
    instance: int = Field(0, ge=0, le=4194303)

    @model_validator(mode="after")
    def _check_endpoint(self) -> "PointSpec":
        if self.protocol == "modbus_rtu" and not self.port:
            raise ValueError("Un punto Modbus RTU richiede la porta seriale.")
        if self.protocol == "modbus_tcp" and not self.ip:
            raise ValueError("Un punto Modbus TCP richiede l'indirizzo IP.")
        if self.protocol == "bacnet":
            if self.device_id is None:
                raise ValueError("Un punto BACnet richiede il Device ID.")
            self.object_type = canonical_type(self.object_type)
        if not math.isfinite(self.scale) or not math.isfinite(self.offset):
            raise ValueError("Scala e offset devono essere numeri finiti.")
        if not self.label:
            self.label = self.reference
        return self

    @property
    def reference(self) -> str:
        """Riferimento tecnico univoco, indipendente dall'etichetta."""
        if self.protocol == "bacnet":
            return f"BACnet #{self.device_id} {self.object_type}:{self.instance}"
        endpoint = f"{self.ip}:{self.tcp_port}" if self.protocol == "modbus_tcp" else self.port
        return f"Modbus {endpoint} ID {self.slave_id} {self.register_type} {self.address}"

    @property
    def endpoint(self) -> str:
        """Chi risponde: i punti dello stesso endpoint si leggono in sequenza."""
        if self.protocol == "bacnet":
            return f"bacnet:{self.device_id}"
        if self.protocol == "modbus_tcp":
            return f"tcp:{self.ip}:{self.tcp_port}"
        return serial_resource(self.port)


class PointReading(BaseModel):
    ok: bool
    value: Optional[float] = None
    text: str = ""
    error: Optional[str] = None
    elapsed_ms: float = 0.0


def _numeric(raw: Any) -> float:
    """Converte un presentValue testuale in numero (active/inactive → 1/0)."""
    text = str(raw).strip()
    lowered = text.lower()
    if lowered in ("active", "true"):
        return 1.0
    if lowered in ("inactive", "false"):
        return 0.0
    return float(text)


async def _read_modbus(spec: PointSpec, timeout: float) -> PointReading:
    from scanners.field_tools import modbus_quick_read

    is_bit = spec.register_type in ("coil", "discrete")
    count, key = (1, "") if is_bit else _DECODERS[spec.data_type]
    res = await modbus_quick_read(
        protocol="tcp" if spec.protocol == "modbus_tcp" else "rtu",
        port=spec.port, baudrate=spec.baudrate, parity=spec.parity, stopbits=spec.stopbits,
        ip=spec.ip, tcp_port=spec.tcp_port, slave_id=spec.slave_id,
        function_code=_FUNCTION_CODES[spec.register_type],
        address=spec.address, count=count, timeout=timeout,
    )
    if not res.get("success"):
        return PointReading(ok=False, error=res.get("error") or "Lettura non riuscita")
    raw_values = res.get("raw_values") or []
    if len(raw_values) < count:
        return PointReading(ok=False, error=f"Risposta incompleta: {len(raw_values)} registri su {count}.")
    if is_bit:
        value = float(bool(raw_values[0]))
        return PointReading(ok=True, value=value, text="ON" if value else "OFF")
    raw = (res.get("decoding") or {}).get(key)
    if raw is None:
        return PointReading(ok=False, error=f"Registri non decodificabili come {spec.data_type}.")
    if spec.data_type == "bool":
        return PointReading(ok=True, value=float(bool(raw)), text="ON" if raw else "OFF")
    value = float(raw) * spec.scale + spec.offset
    if not math.isfinite(value):
        return PointReading(ok=False, error=f"Il registro non contiene un {spec.data_type} valido.")
    value = round(value, 6)
    return PointReading(ok=True, value=value, text=f"{value:g}")


async def _read_bacnet(spec: PointSpec, timeout: float) -> PointReading:
    from scanners.field_tools import bacnet_point_read

    res = await bacnet_point_read(
        device_id=spec.device_id, address=spec.device_address,
        object_type=spec.object_type, instance=spec.instance, timeout=timeout,
    )
    if not res.get("success"):
        return PointReading(ok=False, error=res.get("error") or "Lettura non riuscita")
    try:
        value = _numeric(res.get("value"))
    except (TypeError, ValueError):
        return PointReading(ok=False, error=f"Valore non numerico: {res.get('value')!r}")
    if not math.isfinite(value):
        return PointReading(ok=False, error="Il dispositivo riporta un valore non finito (NaN/Inf).")
    value = round(value * spec.scale + spec.offset, 6)
    text = str(res["value"]) if str(res["value"]).lower() in ("active", "inactive") else f"{value:g}"
    return PointReading(ok=True, value=value, text=text)


async def read_point(spec: PointSpec, timeout: float = 1.5) -> PointReading:
    """Legge un punto. Ogni guasto diventa una lettura con `ok=False`."""
    t0 = time.monotonic()
    try:
        reading = await (_read_bacnet if spec.protocol == "bacnet" else _read_modbus)(spec, timeout)
    except Exception as exc:  # il chiamante registra il guasto, non lo subisce
        reading = PointReading(ok=False, error=f"{type(exc).__name__}: {exc}")
    reading.elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
    return reading


async def read_points(specs: Sequence[PointSpec], timeout: float = 1.5) -> list[PointReading]:
    """Legge più punti: in sequenza sullo stesso endpoint, in parallelo fra endpoint."""
    results: list[Optional[PointReading]] = [None] * len(specs)
    groups: dict[str, list[int]] = {}
    for idx, spec in enumerate(specs):
        groups.setdefault(spec.endpoint, []).append(idx)

    async def _run(indexes: list[int]) -> None:
        for idx in indexes:
            results[idx] = await read_point(specs[idx], timeout)

    await asyncio.gather(*(_run(ix) for ix in groups.values()))
    return [r or PointReading(ok=False, error="Punto non letto") for r in results]


# ── Punti disponibili nell'inventario ─────────────────────────────────────────

def _guess_data_type(raw: Any) -> str:
    text = str(raw or "uint16").lower()
    aliases = {
        "float": "float32", "float32_be": "float32", "float32_swapped": "float32_le",
        "float_cdab": "float32_le", "uint32_be": "uint32", "int32_be": "int32",
        "uint32_swapped": "uint32_le", "int32_swapped": "int32_le",
        "double": "float64", "float64_be": "float64", "boolean": "bool",
    }
    text = aliases.get(text, text)
    return text if text in _DECODERS else "uint16"


def inventory_points() -> list[PointSpec]:
    """
    Punti ricavati dall'inventario censito: mappe caricate e registri scansionati
    per il Modbus, oggetti esplorati per il BACnet.
    """
    from data.maps_manager import maps_manager
    from data.models import Protocol
    from data.state import state

    points: list[PointSpec] = []
    for dev in list(state.modbus_devices.values()):
        common: dict[str, Any] = {"slave_id": dev.slave_id}
        if dev.ip:
            common.update(protocol="modbus_tcp", ip=dev.ip, tcp_port=dev.tcp_port)
        elif dev.serial_params:
            sp = dev.serial_params
            common.update(protocol="modbus_rtu", port=sp.port, baudrate=sp.baudrate,
                          parity=sp.parity.value, stopbits=sp.stopbits)
        else:
            continue
        candidates: list[dict[str, Any]] = [
            {"address": e.register, "type": e.register_type, "label": e.label,
             "unit": e.unit, "scale": e.scale, "data_type": e.data_type}
            for e in maps_manager.get_map(dev.slave_id, state.modbus_key(dev))
        ] or [r for r in dev.registers.values() if isinstance(r, dict) and r.get("address") is not None]
        for reg in candidates:
            try:
                points.append(PointSpec(
                    **common,
                    address=int(reg["address"]),
                    register_type=str(reg.get("type") or "holding").lower(),
                    label=str(reg.get("label") or reg.get("name") or "")[:120],
                    unit=str(reg.get("unit") or "")[:24],
                    scale=float(reg.get("scale") or 1.0),
                    data_type=_guess_data_type(reg.get("data_type") or reg.get("format")),
                ))
            except ValueError:
                continue

    for bdev in list(state.bacnet_devices.values()):
        if bdev.protocol != Protocol.BACNET_IP:
            continue
        for obj in normalize_objects(bdev.object_list):
            if not obj["type"].startswith(("analog-", "binary-", "multi-state-", "accumulator")):
                continue
            if obj["instance"] is None:
                continue
            try:
                points.append(PointSpec(
                    protocol="bacnet", device_id=bdev.device_id, device_address=bdev.address,
                    object_type=obj["type"], instance=obj["instance"],
                    label=obj["name"][:120], unit=obj["units"][:24],
                ))
            except ValueError:
                continue
    return points
