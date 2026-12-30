"""
BHAM – Verifica dei MAC che rispondono per un IP.

Una connessione normale finisce a una sola delle schede in conflitto, quella
scelta dalla tabella ARP del PC. Qui i pacchetti sono indirizzati a ogni MAC, così
porte e nome sono attribuiti alla scheda che li ha davvero. Sola lettura: ARP,
apertura di connessione (SYN) e richiesta del nome NetBIOS.
"""

from __future__ import annotations

import asyncio
import random
from typing import Any, Callable, Optional

from core.logger import logger
from core.oui_lookup import get_vendor_by_mac
from data.models import IPHost, ScanStatus
from data.state import state
from scanners.base import BaseScanner
from scanners.ip_scanner import BACS_PORT_SERVICES

log = logger.getChild("mac_probe")

PROBE_PORTS = (502, 80, 443, 1911, 8080, 8443, 1883)
_ROUNDS = 2


def _parse_netbios_name(data: bytes) -> Optional[str]:
    """Primo nome univoco di una risposta NBSTAT."""
    if len(data) < 57:
        return None
    for i in range(data[56]):
        entry = data[57 + 18 * i:75 + 18 * i]
        if len(entry) == 18 and entry[15] in (0x00, 0x20) and not entry[16] & 0x80:
            return entry[:15].decode("ascii", "replace").strip() or None
    return None


def _nbstat_request(transaction: int) -> bytes:
    return transaction.to_bytes(2, "big") + b"\0\0\0\1\0\0\0\0\0\0" + b"\x20CK" + b"A" * 30 + b"\0\0\x21\0\1"


def probe_ip(ip: str, aborted: Callable[[], bool] = lambda: False, timeout: float = 1.0) -> list[dict[str, Any]]:
    """Interroga ogni scheda che risponde per `ip`. Bloccante: va eseguita in un thread."""
    from scapy.config import conf
    from scapy.layers.inet import IP, TCP, UDP
    from scapy.layers.l2 import ARP, Ether
    from scapy.packet import Raw
    from scapy.sendrecv import srp

    iface, _source, gateway = conf.route.route(ip)
    if gateway != "0.0.0.0":
        raise ValueError(f"{ip} è oltre un router: il MAC si vede solo dalla stessa rete.")

    # A tutti: rispondono tutte le schede che si credono proprietarie dell'IP.
    latency: dict[str, float] = {}
    for _ in range(_ROUNDS):
        if aborted():
            return []
        answers, _ = srp(Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=ip), iface=iface, timeout=timeout,
                         multi=True, verbose=0)
        for sent, reply in answers:
            if reply.haslayer(ARP) and reply[ARP].op == 2 and reply[ARP].psrc == ip:
                mac = reply[ARP].hwsrc.lower()
                latency.setdefault(mac, round(max(0.0, float(reply.time - sent.sent_time)) * 1000, 1))

    cards = []
    for mac, rtt in latency.items():
        if aborted():
            break
        syns = [Ether(dst=mac) / IP(dst=ip) / TCP(sport=random.randint(49152, 65000), dport=port, flags="S",
                                                  seq=random.getrandbits(32)) for port in PROBE_PORTS]
        answers, _ = srp(syns, iface=iface, timeout=timeout, verbose=0)
        # 0x12 = SYN+ACK. Il mittente si ricontrolla: conta chi ha risposto.
        open_ports = sorted({sent[TCP].dport for sent, reply in answers
                             if reply.src.lower() == mac and reply.haslayer(TCP) and reply[TCP].flags & 0x12 == 0x12})
        query = _nbstat_request(random.getrandbits(16))
        answers, _ = srp(Ether(dst=mac) / IP(dst=ip) / UDP(sport=random.randint(49152, 65000), dport=137) / Raw(query),
                         iface=iface, timeout=timeout, verbose=0)
        name = next((n for _, reply in answers if reply.src.lower() == mac and reply.haslayer(UDP)
                     and (n := _parse_netbios_name(bytes(reply[UDP].payload)))), None)
        cards.append({"mac": mac, "open_ports": open_ports, "hostname": name, "response_time_ms": rtt})
    return cards


class MacProbe(BaseScanner):
    async def scan(self, ip: str) -> None:  # type: ignore[override]
        from core.priv_check import has_cap_net_raw
        from scanners import ip_sniffer
        state.update_session(self.session_id, status=ScanStatus.RUNNING)
        error = None
        cards: list[dict[str, Any]] = []
        if ip_sniffer._SYSTEM == "Windows" and not ip_sniffer.npcap_installed():
            error = "Serve Npcap: installarlo da Impostazioni › Diagnostica › Componenti esterni."
        elif not has_cap_net_raw():
            error = "Permessi insufficienti per interrogare i singoli MAC: avviare BHAM come amministratore."
        else:
            try:
                cards = await asyncio.to_thread(probe_ip, ip, self.is_aborted)
                if not cards and not self.is_aborted():
                    error = f"Nessuna scheda ha risposto per {ip}."
            except Exception as exc:
                log.error("Verifica dei MAC di %s non riuscita: %s", ip, exc)
                error = f"Verifica non riuscita: {exc}"
        # Prima tutte le presenze, poi i dati: così risultano accese insieme.
        for card in cards:
            state.record_arp(ip, card["mac"], get_vendor_by_mac(card["mac"]))
        for card in cards:
            state.record_card(IPHost(
                ip=ip, vendor=get_vendor_by_mac(card["mac"]),
                hostname_source="netbios" if card["hostname"] else None,
                services={p: BACS_PORT_SERVICES.get(p, (f"TCP/{p}", None))[0] for p in card["open_ports"]},
                **card), tested_ports=PROBE_PORTS)
        state.update_session(self.session_id, found_devices=len(cards), error_message=error)
        state.finish_session(self.session_id, ScanStatus.ERROR if error else ScanStatus.COMPLETED)
        log.info("IP %s: %d schede hanno risposto", ip, len(cards))
