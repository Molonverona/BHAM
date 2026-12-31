"""
BHAM – Diagnosi d'Impianto.

Rilegge ciò che le scansioni hanno già raccolto e segnala i problemi che un
collaudatore esperto cercherebbe a mano: identificativi duplicati, segmenti
sovraccarichi, parametri seriali incoerenti, punti in avaria, zone non coperte.
Regole deterministiche e spiegabili: ogni rilievo porta le prove su cui si basa
e l'azione consigliata. Non trasmette nulla sulla rete.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Callable, Iterator, Optional

from core.bacnet_objects import normalize_objects, parse_status_flags
from core.commissioning_store import CommissioningStore, store as default_store
from data.models import MacClaim, Protocol
from data.state import AppState, state as default_state

SEVERITIES = ("critical", "warning", "info")
_WEIGHT = {"critical": 25, "warning": 8, "info": 1}
#: Più osservazioni informative non devono far sembrare malato un impianto sano.
_INFO_CAP = 5

SLOW_RESPONSE_MS = 300.0
MAX_UNIT_LOADS = 32

def _n(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


Finding = dict[str, Any]
Rule = Callable[[AppState, CommissioningStore], Iterator[Finding]]
_RULES: list[Rule] = []


def rule(fn: Rule) -> Rule:
    _RULES.append(fn)
    return fn


def _finding(code: str, severity: str, category: str, title: str, detail: str,
             action: str, entities: Optional[list[str]] = None) -> Finding:
    entities = entities or []
    return {"code": code, "severity": severity, "category": category, "title": title,
            "detail": detail, "action": action, "entities": entities[:50],
            "entity_count": len(entities)}


# ── Identificativi ────────────────────────────────────────────────────────────

@rule
def _duplicate_bacnet_ids(st: AppState, _: CommissioningStore) -> Iterator[Finding]:
    for device_id, addresses in st.address_conflicts()["bacnet_ids"].items():
        yield _finding(
            "BAC-DUP-ID", "critical", "bacnet",
            f"Device ID BACnet {device_id} rivendicato da {len(addresses)} indirizzi",
            f"Hanno risposto con lo stesso Device ID: {', '.join(addresses)}. Il supervisore ne vedrà "
            "uno solo, a caso, e i comandi possono finire sul controllore sbagliato.",
            "Assegnare un Device ID univoco a ciascun controllore. Se il dispositivo ha cambiato "
            "indirizzo durante il collaudo, azzerare l'inventario e ripetere la scansione.",
            [f"BACnet #{device_id} @ {a}" for a in addresses])


def _describe_claim(ip: str, c: MacClaim) -> str:
    """Quello che distingue una scheda dall'altra: serve a trovarla in campo."""
    parts = [f"{ip} – {c.mac}", c.vendor or "costruttore sconosciuto"]
    if c.hostname:
        parts.append(f"nome {c.hostname}")
    parts.append(f"porte {', '.join(map(str, c.open_ports))}" if c.open_ports else "porte non rilevate")
    seen = f"visto {_n(c.sightings, 'volta', 'volte')}, {c.first_seen.astimezone():%d/%m %H:%M:%S}"
    return "; ".join([*parts, f"{seen} – {c.last_seen.astimezone():%H:%M:%S}"])


@rule
def _duplicate_ips(st: AppState, _: CommissioningStore) -> Iterator[Finding]:
    for ip, macs in st.address_conflicts()["ip_macs"].items():
        host = st.ip_hosts.get(ip)
        claims = sorted(host.mac_claims, key=lambda c: c.first_seen) if host else []
        # Il primo si è rifatto vivo dopo il secondo, o nello stesso istante: sono accesi insieme.
        together = any(a.last_seen >= b.first_seen for a, b in zip(claims, claims[1:]))
        if len(claims) < 2 or together:  # sessioni salvate prima della 1.5: solo l'elenco dei MAC
            severity, title = "critical", f"Conflitto IP su {ip}"
            reading = "Il traffico finisce ora all'uno ora all'altro." if together else ""
        else:
            severity, title = "warning", f"Due MAC in momenti diversi su {ip}"
            reading = ("Il primo non si è più visto dopo il secondo: può essere un apparato sostituito, "
                       "un indirizzo riassegnato o un conflitto. Ripetere l'ascolto ARP con entrambi accesi.")
        yield _finding(
            "IP-CONFLICT", severity, "network", title,
            f"Per lo stesso indirizzo hanno risposto {len(macs)} schede: {', '.join(macs)}. {reading}".strip(),
            "Isolare i nodi uno alla volta e correggere l'indirizzo statico, o escluderlo dal pool DHCP. "
            "Escludere prima ridondanze volute (router o schede di rete in coppia).",
            [_describe_claim(ip, c) for c in claims] if len(claims) > 1 else [f"{ip} ({m})" for m in macs])


@rule
def _duplicate_knx(st: AppState, _: CommissioningStore) -> Iterator[Finding]:
    owners: dict[str, set[str]] = defaultdict(set)
    for dev in list(st.knx_devices.values()):
        owners[dev.individual_address].add(dev.ip_address)
    for address, ips in owners.items():
        if len(ips) > 1:
            yield _finding(
                "KNX-DUP-IA", "critical", "knx", f"Indirizzo individuale KNX {address} duplicato",
                f"Dichiarato da: {', '.join(sorted(ips))}.",
                "Riprogrammare da ETS l'indirizzo individuale di uno dei dispositivi.",
                [f"KNX {address} @ {ip}" for ip in sorted(ips)])


# ── Bus RS485 ─────────────────────────────────────────────────────────────────

@rule
def _bus_health(st: AppState, _: CommissioningStore) -> Iterator[Finding]:
    health = st.bus_health
    if health is None or health.total_frames < 20:
        return
    if health.packet_error_rate_pct >= 1.0:
        severity = "critical" if health.packet_error_rate_pct > 5.0 else "warning"
        yield _finding(
            "BUS-PER", severity, "rs485", f"Errori di trama al {health.packet_error_rate_pct:.1f}%",
            f"{health.crc_errors} trame errate su {health.total_frames} ascoltate. "
            + (health.physical_diagnosis or ""),
            "Controllare terminazioni da 120 Ω ai due estremi, polarità A/B, schermo a terra in un "
            "solo punto e distanza dai cavi di potenza degli inverter.")
    if health.bus_load_pct > 70.0:
        yield _finding(
            "BUS-LOAD", "warning", "rs485", f"Bus occupato al {health.bus_load_pct:.0f}%",
            f"A {health.baudrate} baud resta poco margine: un nodo lento basta a mandare in timeout gli altri.",
            "Aumentare il baudrate, allungare il ciclo di polling o dividere la linea in due segmenti.")


@rule
def _serial_segments(st: AppState, _: CommissioningStore) -> Iterator[Finding]:
    segments: dict[str, list[Any]] = defaultdict(list)
    for dev in list(st.modbus_devices.values()):
        if dev.serial_params and not dev.ip:
            segments[dev.serial_params.port].append(dev)
    for port, devs in segments.items():
        framings = defaultdict(list)
        for d in devs:
            sp = d.serial_params
            framings[f"{sp.baudrate} {sp.bytesize}{sp.parity.value}{sp.stopbits}"].append(d.slave_id)
        if len(framings) > 1:
            listing = "; ".join(f"{f}: ID {', '.join(map(str, sorted(ids)))}" for f, ids in framings.items())
            yield _finding(
                "RTU-MIXED-FRAMING", "critical", "rs485", f"Parametri seriali diversi sulla linea {port}",
                f"Sullo stesso bus convivono configurazioni incompatibili ({listing}). "
                "Un master ne può interrogare una sola: gli altri nodi risulteranno sempre in errore.",
                "Uniformare baudrate, parità e bit di stop di tutti gli slave della linea.",
                [f"ID {i} ({f})" for f, ids in framings.items() for i in sorted(ids)])
        if len(devs) > MAX_UNIT_LOADS:
            yield _finding(
                "RTU-UNIT-LOAD", "warning", "rs485", f"{len(devs)} nodi sulla linea {port}",
                f"RS485 garantisce {MAX_UNIT_LOADS} carichi unitari per segmento; oltre dipende dai transceiver.",
                "Verificare il carico unitario dichiarato dai costruttori o inserire un ripetitore.")


@rule
def _slow_devices(st: AppState, _: CommissioningStore) -> Iterator[Finding]:
    slow = [d for d in list(st.modbus_devices.values()) if (d.response_time_ms or 0) > SLOW_RESPONSE_MS]
    if slow:
        yield _finding(
            "MB-SLOW", "warning", "modbus", _n(len(slow), "dispositivo Modbus lento", "dispositivi Modbus lenti") + " a rispondere",
            f"Tempo di risposta oltre {SLOW_RESPONSE_MS:.0f} ms: allungano il ciclo di tutta la linea.",
            "Controllare il ritardo di risposta configurato e il carico del dispositivo; "
            "impostare il timeout del supervisore di conseguenza.",
            [f"ID {d.slave_id} – {d.response_time_ms:.0f} ms" for d in slow])


# ── Punti BACnet ──────────────────────────────────────────────────────────────

@rule
def _bacnet_flags(st: AppState, _: CommissioningStore) -> Iterator[Finding]:
    texts = {
        "fault": ("BAC-FAULT", "critical", "in avaria",
                  "Il valore riportato non è affidabile: sonda interrotta, in corto o fuori scala.",
                  "Controllare il cablaggio della sonda e il tipo di ingresso configurato."),
        "in-alarm": ("BAC-ALARM", "warning", "in allarme",
                     "Il controllore segnala una condizione di allarme attiva.",
                     "Verificare la causa sul campo prima di chiudere il collaudo."),
        "out-of-service": ("BAC-OOS", "warning", "fuori servizio",
                           "Il punto è scollegato dal processo: il valore è congelato o simulato.",
                           "Riportare Out_Of_Service a FALSE prima della consegna."),
        "overridden": ("BAC-OVERRIDE", "warning", "con forzatura locale",
                       "Un selettore manuale o una forzatura locale esclude la regolazione automatica.",
                       "Riportare in automatico i selettori sul quadro."),
    }
    hits: dict[str, list[str]] = defaultdict(list)
    for dev in list(st.bacnet_devices.values()):
        for obj in normalize_objects(dev.object_list):
            for flag in parse_status_flags(obj["status_flags"]):
                hits[flag].append(f"#{dev.device_id} {obj['identifier']} – {obj['name']}")
    for flag, (code, severity, label, detail, action) in texts.items():
        if hits[flag]:
            yield _finding(code, severity, "bacnet", _n(len(hits[flag]), "punto BACnet", "punti BACnet") + f" {label}",
                           detail, action, hits[flag])


# ── Copertura e rete ──────────────────────────────────────────────────────────

@rule
def _coverage(st: AppState, _: CommissioningStore) -> Iterator[Finding]:
    modbus_ips = {d.ip for d in list(st.modbus_devices.values()) if d.ip}
    bacnet_ips = {d.address.split(":")[0] for d in list(st.bacnet_devices.values())}
    hosts = list(st.ip_hosts.values())
    for port, known, proto in ((502, modbus_ips, "Modbus TCP"), (47808, bacnet_ips, "BACnet/IP")):
        missed = [h.ip for h in hosts if port in h.open_ports and h.ip not in known]
        if missed:
            yield _finding(
                "COV-UNSCANNED", "warning", "coverage", _n(len(missed), f"host {proto} non censito", f"host {proto} non censiti"),
                f"Espongono la porta {port} ma non compaiono nell'inventario {proto}: l'as-built sarebbe incompleto.",
                f"Eseguire una scansione {proto} su questi indirizzi.", missed)


@rule
def _empty_devices(st: AppState, _: CommissioningStore) -> Iterator[Finding]:
    empty = [f"BACnet #{d.device_id}" for d in list(st.bacnet_devices.values())
             if not d.object_list and d.protocol == Protocol.BACNET_IP]
    if empty:
        yield _finding(
            "COV-NO-OBJECTS", "info", "coverage", _n(len(empty), "controllore BACnet", "controllori BACnet") + " senza elenco oggetti",
            "Il dispositivo è stato trovato ma i suoi punti non sono stati esplorati: "
            "mancheranno da verbale ed esportazione tag.",
            "Aprire l'Object Explorer su ciascun controllore.", empty)


@rule
def _cleartext_services(st: AppState, _: CommissioningStore) -> Iterator[Finding]:
    risky = {21: "FTP", 23: "Telnet", 1883: "MQTT senza TLS", 1911: "Niagara Fox senza TLS"}
    hits = [f"{h.ip} – {risky[p]} [{p}]" for h in list(st.ip_hosts.values()) for p in h.open_ports if p in risky]
    if hits:
        yield _finding(
            "SEC-CLEARTEXT", "warning", "security", _n(len(hits), "servizio", "servizi") + " con credenziali in chiaro",
            "Chiunque sia sulla stessa rete può leggere utenti e password.",
            "Disabilitare il servizio o passare alla variante cifrata (SFTP/SSH, MQTTS 8883, Foxs 4911).", hits)


# ── Trend e collaudo ──────────────────────────────────────────────────────────

@rule
def _trend_quality(st: AppState, store: CommissioningStore) -> Iterator[Finding]:
    campaigns = store.list_campaigns()
    if not campaigns:
        return
    latest = campaigns[0]
    # L'archivio attraversa i cantieri: contano solo i dispositivi di questo.
    here = {("bacnet", str(d.device_id)) for d in list(st.bacnet_devices.values())} | {
        (str(d.ip or (d.serial_params.port if d.serial_params else "")), str(d.slave_id))
        for d in list(st.modbus_devices.values())}

    def known(spec: dict) -> bool:
        if spec["protocol"] == "bacnet":
            return ("bacnet", str(spec["device_id"])) in here
        return (str(spec["ip"] if spec["protocol"] == "modbus_tcp" else spec["port"]), str(spec["slave_id"])) in here

    points = {p["id"]: p for p in store.get_points(latest["id"]) if known(p["spec"])}
    if not points:
        return
    stats = {pid: s for pid, s in store.point_stats(latest["id"]).items() if pid in points}
    poor = [f"{points[pid]['spec']['label']} – {s['availability_pct']:.1f}%"
            for pid, s in stats.items() if s["total"] >= 10 and s["availability_pct"] < 98.0]
    if poor:
        yield _finding(
            "TRD-AVAILABILITY", "warning", "trend", _n(len(poor), "punto", "punti") + " con comunicazione intermittente",
            f"Nella campagna «{latest['name']}» più del 2% delle letture è fallito.",
            "Cercare falsi contatti, duplicati di indirizzo o disturbi legati all'avvio dei carichi.", poor)
    # Una sonda analogica viva ha sempre un minimo di rumore.
    frozen = [points[pid]["spec"]["label"] for pid, s in stats.items()
              if s["good"] >= 60 and s["min"] == s["max"]
              and points[pid]["spec"]["protocol"] == "bacnet"
              and points[pid]["spec"]["object_type"] == "analog-input"]
    if frozen:
        yield _finding(
            "TRD-FROZEN", "warning", "trend", _n(len(frozen), "sonda", "sonde") + " con valore immobile",
            f"Nella campagna «{latest['name']}» il valore non è mai cambiato in almeno 60 letture.",
            "Verificare che la sonda sia collegata e che il punto non sia fuori servizio.", frozen)


@rule
def _commissioning_progress(st: AppState, _: CommissioningStore) -> Iterator[Finding]:
    devices = (
        [(f"Modbus ID {d.slave_id}", d) for d in list(st.modbus_devices.values())]
        + [(f"BACnet #{d.device_id}", d) for d in list(st.bacnet_devices.values())]
        + [(f"KNX {d.individual_address}", d) for d in list(st.knx_devices.values())]
    )
    hosts = [(f"Host {h.ip}", h) for h in list(st.ip_hosts.values())]
    reserve = [name for name, d in devices + hosts if d.commissioning_status == "warning"]
    failed = [name for name, d in devices + hosts if d.commissioning_status == "failed"]
    pending = [name for name, d in devices if d.commissioning_status in (None, "", "pending")]
    if failed:
        yield _finding(
            "COM-FAILED", "critical", "commissioning", _n(len(failed), "dispositivo non conforme", "dispositivi non conformi"),
            "Hanno un esito di collaudo negativo.", "Risolvere la non conformità e ripetere la prova.", failed)
    if reserve:
        yield _finding(
            "COM-RESERVE", "warning", "commissioning", _n(len(reserve), "dispositivo", "dispositivi") + " con riserva",
            "Il collaudo è passato con osservazioni ancora aperte.", "Sciogliere la riserva e aggiornare l'esito.", reserve)
    if pending:
        yield _finding(
            "COM-PENDING", "info", "commissioning", _n(len(pending), "dispositivo", "dispositivi") + " ancora da collaudare",
            "Nel verbale compariranno come NON TESTATO.", "Eseguire un piano di collaudo o registrare l'esito a mano.",
            pending)


# ── Diagnosi ──────────────────────────────────────────────────────────────────

def diagnose(st: AppState = default_state, store: CommissioningStore = default_store) -> dict[str, Any]:
    """Esegue tutte le regole. Una regola che fallisce non ferma le altre."""
    from core.logger import logger

    devices = len(st.modbus_devices) + len(st.bacnet_devices) + len(st.knx_devices) + len(st.ip_hosts)
    findings: list[Finding] = []
    failed_rules: list[str] = []
    for fn in _RULES:
        try:
            findings.extend(fn(st, store))
        except Exception as exc:
            failed_rules.append(fn.__name__.strip("_"))
            logger.error("Diagnosi: regola %s non valutata: %s", fn.__name__, exc)
    findings.sort(key=lambda f: SEVERITIES.index(f["severity"]))
    counts = {s: sum(f["severity"] == s for f in findings) for s in SEVERITIES}
    penalty = (counts["critical"] * _WEIGHT["critical"] + counts["warning"] * _WEIGHT["warning"]
               + min(_INFO_CAP, counts["info"] * _WEIGHT["info"]))
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "devices": devices,
        # Senza dispositivi non c'è nulla da giudicare: 100/100 sarebbe una bugia.
        "score": max(0, 100 - penalty) if devices else None,
        "counts": counts,
        "rules_evaluated": len(_RULES) - len(failed_rules),
        "rules_failed": failed_rules,
        "findings": findings,
    }
