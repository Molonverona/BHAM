"""
BHAM – Modalità Integrazione Avanzata.

Permette a siti web scelti dall'operatore (dashboard, portali di manutenzione)
di leggere e comandare BHAM dal browser di questo PC senza token. È spenta
finché l'operatore non la attiva; «*» ammette qualunque sito.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from core.logger import logger

ANY_SITE = "*"


def normalize_origin(value: str) -> str:
    """«https://Sito.it/pagina» → «https://sito.it». ValueError se non è un sito."""
    text = value.strip()
    if text == ANY_SITE:
        return ANY_SITE
    try:
        parts = urlsplit(text if "://" in text else f"https://{text}")
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"Indirizzo non valido: {value!r}") from exc
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
        raise ValueError(f"Indirizzo non valido: {value!r}")
    default = {"http": 80, "https": 443}[parts.scheme]
    return f"{parts.scheme}://{parts.hostname}" + (f":{port}" if port and port != default else "")


class IntegrationSettings:
    def __init__(self, path: Path | None = None) -> None:
        self._explicit_path = path
        self._lock = threading.Lock()
        self._loaded = False
        self._enabled = False
        self._origins: list[str] = []

    def _path(self) -> Path:
        from core.paths import get_data_dir
        return self._explicit_path or get_data_dir() / "integrazioni.json"

    def _load_locked(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            data = json.loads(self._path().read_text(encoding="utf-8"))
            self._origins = [normalize_origin(str(o)) for o in data["origins"]]
            self._enabled = data["enabled"] is True
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as exc:
            # Un file illeggibile non deve aprire l'accesso a nessuno.
            self._enabled, self._origins = False, []
            logger.error("Modalità Integrazione disattivata, impostazioni illeggibili: %s", exc)

    def as_dict(self) -> dict[str, Any]:
        with self._lock:
            self._load_locked()
            return {"enabled": self._enabled, "origins": list(self._origins)}

    def update(self, enabled: bool, origins: list[str]) -> dict[str, Any]:
        clean = list(dict.fromkeys(normalize_origin(o) for o in origins if o.strip()))
        if enabled and not clean:
            raise ValueError("Indicare almeno un sito, oppure * per ammetterli tutti.")
        with self._lock:
            path = self._path()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"enabled": enabled, "origins": clean}, indent=2), encoding="utf-8")
            os.replace(tmp, path)
            self._loaded, self._enabled, self._origins = True, enabled, clean
        return self.as_dict()

    def allows(self, origin: str | None) -> bool:
        if not origin:
            return False
        current = self.as_dict()
        if not current["enabled"]:
            return False
        if ANY_SITE in current["origins"]:
            return True
        try:
            return normalize_origin(origin) in current["origins"]
        except ValueError:  # «null»: pagina locale o in sandbox, senza identità
            return False


integrations = IntegrationSettings()
