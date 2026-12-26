"""
BHAM – Utilità condivise fra i generatori di verbale (Excel e PDF).
"""

from __future__ import annotations

from typing import Any
from xml.sax.saxutils import escape

SEVERITY_LABELS = {"critical": "CRITICO", "warning": "ATTENZIONE", "info": "NOTA"}
RESULT_LABELS = {"pass": "SUPERATA", "fail": "FUORI LIMITE", "error": "NON LEGGIBILE"}
_VERDICT_LABELS = {"passed": "SUPERATO", "reserve": "CON RISERVA", "failed": "NON SUPERATO"}


def verdict_label(run: dict[str, Any]) -> str:
    """Esito del piano; una prova sul simulatore lo dichiara sempre."""
    label = _VERDICT_LABELS[run["verdict"]]
    return f"{label} (SIMULAZIONE)" if run["simulated"] else label


def pdf_text(value: Any) -> str:
    """Testo di campo pronto per un Paragraph: markup neutralizzato, glifi presenti in Helvetica."""
    text = str(value if value is not None else "")
    for src, dst in (("≥", ">="), ("≤", "<="), ("Ω", "ohm"), ("₂", "2")):
        text = text.replace(src, dst)
    return escape(text)


def cell_safe(value: Any) -> Any:
    """Impedisce che un nome letto da un dispositivo venga eseguito come formula in Excel."""
    return "'" + value if isinstance(value, str) and value[:1] in ("=", "+", "@") else value


def format_services(services: Any) -> str:
    """
    Elenco leggibile dei servizi di un host. `IPHost.services` è un dizionario
    porta → nome: iterarlo produceva interi, e ogni verbale con almeno un host
    con porte aperte falliva con TypeError.
    """
    if not services:
        return ""
    if isinstance(services, dict):
        return ", ".join(f"{name} [{port}]" for port, name in sorted(services.items(), key=lambda kv: int(kv[0])))
    return ", ".join(str(s) for s in services)


def register_fields(reg: dict[str, Any]) -> dict[str, Any]:
    """
    Campi di un registro Modbus censito. Gli scanner scrivono `raw_dec`/`raw_hex`,
    le mappe importate possono portare `dec`/`hex`.
    """
    raw = reg.get("raw_dec", reg.get("dec"))
    int16 = reg.get("int16")
    if int16 is None and isinstance(raw, int):
        int16 = raw - 65536 if raw > 32767 else raw
    float32 = reg.get("float32")
    return {
        "address": reg.get("address"),
        "hex": reg.get("raw_hex") or reg.get("hex") or "",
        "int16": "" if int16 is None else int16,
        "float32": "" if float32 is None else float32,
        "description": reg.get("description") or reg.get("label") or "",
    }
