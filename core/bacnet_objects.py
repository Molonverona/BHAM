"""
BHAM – Normalizzazione degli oggetti BACnet censiti.

Gli oggetti di `BACnetDevice.object_list` sono dizionari la cui forma dipende da
chi li ha prodotti: lo scanner reale scrive `identifier: "analog-input:1"`, il
simulatore `identifier: "analogInput:1"`, le sessioni importate possono portare
`object_type`/`instance`/`object_name`. Ogni consumatore (export tag, verbali,
Session Diff, diagnosi) aveva la propria idea delle chiavi, quasi sempre diversa
da quella dello scanner: il risultato erano colonne vuote e punti anonimi nei
file consegnati al cliente. Qui la forma canonica è una sola.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

#: Tipi il cui presentValue è comandabile (Priority Array).
COMMANDABLE_TYPES = frozenset({
    "analog-output", "analog-value",
    "binary-output", "binary-value",
    "multi-state-output", "multi-state-value",
})

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def canonical_type(object_type: Any) -> str:
    """`analogInput`, `ANALOG_INPUT`, `analog input` → `analog-input`."""
    # `ObjectType` di bacpypes3 è un intero e analog-input vale 0: niente `or`.
    text = "" if object_type is None else str(object_type).strip()
    if not text:
        return ""
    text = _CAMEL.sub("-", text)
    text = re.sub(r"[\s_]+", "-", text).lower()
    return text.replace("multistate", "multi-state")


def split_identifier(identifier: Any) -> tuple[str, Optional[int]]:
    """`analogInput:1` / `analog-input,1` → (`analog-input`, 1)."""
    if isinstance(identifier, (tuple, list)) and len(identifier) == 2:
        raw_type, raw_inst = identifier
    else:
        parts = re.split(r"[:,]", str(identifier or ""), maxsplit=1)
        raw_type, raw_inst = parts[0], (parts[1] if len(parts) > 1 else None)
    try:
        instance = int(str(raw_inst).strip()) if raw_inst is not None else None
    except ValueError:
        instance = None
    return canonical_type(raw_type), instance


def _first(obj: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = obj.get(key)
        if value is not None and value != "":
            return value
    return None


def normalize_object(obj: Any) -> dict[str, Any]:
    """Riporta un oggetto censito, di qualunque provenienza, alla forma canonica."""
    if not isinstance(obj, dict):
        obj = {"identifier": obj}

    id_type, id_inst = split_identifier(
        _first(obj, "identifier", "object_identifier", "object-identifier", "id")
    )
    obj_type = canonical_type(_first(obj, "type", "object_type", "object-type")) or id_type
    raw_inst = _first(obj, "instance", "object_instance")
    try:
        instance = int(raw_inst) if raw_inst is not None else id_inst
    except (TypeError, ValueError):
        instance = id_inst

    identifier = f"{obj_type}:{instance}" if obj_type and instance is not None else ""
    name = _first(obj, "name", "object_name", "object-name")
    return {
        "identifier": identifier,
        "type": obj_type,
        "instance": instance,
        "name": str(name) if name is not None else identifier,
        "present_value": _first(obj, "present_value", "present-value", "presentValue"),
        "units": str(_first(obj, "units", "unit") or ""),
        "status_flags": _first(obj, "status_flags", "status-flags", "statusFlags") or [],
        "commandable": obj_type in COMMANDABLE_TYPES,
    }


def normalize_objects(objects: Iterable[Any]) -> list[dict[str, Any]]:
    return [normalize_object(o) for o in (objects or [])]


def parse_status_flags(value: Any) -> list[str]:
    """Riporta gli status flags (stringa, lista o bitstring) ai nomi attivi."""
    names = ("in-alarm", "fault", "overridden", "out-of-service")
    if value is None:
        return []
    if isinstance(value, dict):
        # Sessioni importate: contano i valori, non la presenza delle chiavi.
        active = {canonical_type(k) for k, v in value.items() if v is True or str(v).strip().lower() in ("1", "true")}
        return [n for n in names if n in active]
    if isinstance(value, str):
        bits = re.fullmatch(r"[\[({ ]*([01])[,; ]*([01])[,; ]*([01])[,; ]*([01])[\])} ]*", value)
        if bits is None:
            return [n for n in names if n in canonical_type(value.replace(";", " "))]
        value = [bit == "1" for bit in bits.groups()]
    if not isinstance(value, Iterable):
        return []
    items = list(value)
    if items and all(isinstance(i, str) for i in items):
        active = {canonical_type(i) for i in items}
        return [n for n in names if n in active]
    return [n for n, bit in zip(names, items) if bit]
