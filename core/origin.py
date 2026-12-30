"""
BHAM – Provenienza delle richieste locali.

Dal PC che esegue BHAM si entra senza token. Il browser però gira sullo stesso
PC: senza controllare chi ha originato la richiesta, qualunque sito aperto in
un'altra scheda potrebbe leggere il token e comandare gli impianti.
"""

from __future__ import annotations

import ipaddress
from typing import Mapping
from urllib.parse import urlsplit


def _hostname(netloc: str) -> str:
    try:
        return (urlsplit(f"//{netloc}").hostname or "").lower()
    except ValueError:
        return ""


def is_loopback(host: str) -> bool:
    if host in ("localhost", "testclient"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _reaches_this_pc(client_host: str | None, headers: Mapping[str, str]) -> bool:
    if client_host is None or not is_loopback(client_host):
        return False
    host = headers.get("host", "")
    # Un nome di dominio che risolve su 127.0.0.1 è un DNS rebinding.
    return not host or is_loopback(_hostname(host)) or _is_ip(_hostname(host))


def is_authorised_site(client_host: str | None, headers: Mapping[str, str]) -> bool:
    """True per un sito ammesso dalla Modalità Integrazione, aperto su questo PC."""
    from core.integrations import integrations
    return _reaches_this_pc(client_host, headers) and integrations.allows(headers.get("origin"))


def is_trusted_local(client_host: str | None, headers: Mapping[str, str]) -> bool:
    """
    True se la richiesta parte da questo PC e non per conto di un altro sito.
    Chi non è un browser (curl, script) non manda Origin e resta ammesso.
    """
    if not _reaches_this_pc(client_host, headers):
        return False
    host = headers.get("host", "")
    origin = headers.get("origin")
    if origin:
        return urlsplit(origin).netloc.lower() == host.lower()
    return headers.get("sec-fetch-site", "none") in ("none", "same-origin")
