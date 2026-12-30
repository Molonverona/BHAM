"""
BHAM – BACnet Scanner (IP & MS-TP) – Production Engine
=======================================================

Pipeline BACnet/IP
------------------
1. Who-Is broadcast  → raccoglie tutti gli I-Am sulla LAN
2. Per ogni device: Read Property per i campi diagnostici chiave
   (vendor-identifier, vendor-name, model-name, firmware-revision,
    application-software-version, object-list)
3. Tutti i risultati vengono pushati ad AppState in tempo reale

Nota su bacpypes3
-----------------
bacpypes3 è nativo asyncio. L'Application gestisce la ricezione
degli I-Am tramite indication callback. Usiamo un asyncio.Event
per attendere la fine della finestra di discovery.
"""

from __future__ import annotations

import asyncio
import ipaddress
from typing import TYPE_CHECKING, Any, Optional

from core.config import settings
from core.logger import logger
from data.models import BACnetDevice, Protocol, ScanStatus
from data.state import state
from scanners.base import BaseScanner

if TYPE_CHECKING:
    from api.routes import BACnetIPScanRequest

# ── Tunables ──────────────────────────────────────────────────────────────────
WHOIS_WINDOW     = 3.0    # seconds to collect I-Am after Who-Is
READ_PROP_TIMEOUT = 2.0   # seconds per Read Property request
BATCH_SIZE       = 10     # concurrent Read Property requests


# ── Property IDs (BACnet standard) ───────────────────────────────────────────
_PROP_VENDOR_ID    = "vendor-identifier"
_PROP_VENDOR_NAME  = "vendor-name"
_PROP_MODEL_NAME   = "model-name"
_PROP_FW_REV       = "firmware-revision"
_PROP_SW_VER       = "application-software-version"
_PROP_OBJ_LIST     = "object-list"
_PROP_OBJ_NAME     = "object-name"

_DIAGNOSTIC_PROPS = [
    _PROP_VENDOR_ID,
    _PROP_VENDOR_NAME,
    _PROP_MODEL_NAME,
    _PROP_FW_REV,
    _PROP_SW_VER,
]


def parse_bacnet_ports(spec: Any) -> list[int]:
    """
    Parsa una specifica di porte BACnet (int, str o list).
    Supporta:
      - Porte intere dirette: 47808, 47809
      - Notazione BACnet simbolica: "BAC0" -> 47808, "BAC1" -> 47809, ... "BACF" -> 47823
      - Intervalli: "BAC0..BAC3", "BAC0-BAC3", "47808-47812"
      - Liste separate da virgola: "BAC0, BAC1, 47815"
    """
    import re
    if spec is None:
        return [47808]
    if isinstance(spec, int):
        return [spec]
    if isinstance(spec, list):
        out = []
        for item in spec:
            out.extend(parse_bacnet_ports(item))
        return sorted(list(set(out))) if out else [47808]

    spec_str = str(spec).strip().upper()
    if not spec_str:
        return [47808]

    def _token_to_port(tok: str) -> int:
        t = re.sub(r'\(.*?\)', '', tok).strip()
        if t.startswith("0X"):
            return int(t, 16)
        if t.startswith("BAC"):
            hex_part = t[3:]
            return int("BAC" + hex_part, 16)
        return int(t)

    ports: list[int] = []
    tokens = re.split(r'[,;]+', spec_str)
    for tok in tokens:
        tok = tok.strip()
        if not tok:
            continue
        if ".." in tok or "-" in tok:
            delim = ".." if ".." in tok else "-"
            parts = tok.split(delim, 1)
            try:
                p_start = _token_to_port(parts[0])
                p_end = _token_to_port(parts[1])
                if p_start <= p_end:
                    ports.extend(range(p_start, min(p_end + 1, p_start + 64)))
                else:
                    ports.append(p_start)
            except Exception:
                pass
        else:
            try:
                ports.append(_token_to_port(tok))
            except Exception:
                pass
    return sorted(list(set(ports))) if ports else [47808]


def port_label(port: int) -> str:
    """Formatta la porta aggiungendo il codice BACx se compreso tra 47808 e 47823."""
    if 47808 <= port <= 47823:
        return f"BAC{port - 47808:X} ({port})"
    return f"{port}"



def _safe_close(app) -> None:
    """Chiude un'Application bacpypes3 (close() è sincrono) ignorando errori."""
    if app is None:
        return
    try:
        app.close()
    except Exception:
        pass


def _prefix_length(ip: str) -> int:
    """
    Prefisso della scheda che ha `ip`. Decide l'indirizzo di broadcast del
    Who-Is: con un /24 fisso, su una rete /22 tre host su quattro restano muti.
    """
    if ip.startswith("127."):
        return 8
    from core.hw_discovery import list_network_interfaces
    try:
        for nic in list_network_interfaces():
            if nic.get("ip") == ip and nic.get("netmask"):
                return ipaddress.ip_network(f"0.0.0.0/{nic['netmask']}").prefixlen
    except (OSError, ValueError) as exc:
        logger.warning("Maschera di %s non determinata, uso /24: %s", ip, exc)
    return 24


class BACnetScanner(BaseScanner):

    def __init__(self, session_id: str) -> None:
        super().__init__(session_id)
        self._log = logger.getChild("bacnet")

    async def scan(self, *args, **kwargs) -> None:
        pass

    # =========================================================================
    # BACnet/IP – main entry
    # =========================================================================

    async def scan_ip(self, req: "BACnetIPScanRequest") -> None:
        log = self._log.getChild("ip")
        state.update_session(self.session_id, status=ScanStatus.RUNNING, progress_pct=0.0)

        target_ports = parse_bacnet_ports(req.ports or req.port)
        port_desc = ", ".join(port_label(p) for p in target_ports)
        log.info("═══ BACnet/IP scan START (iface=%r, ports=%s) ═══", req.iface or "auto", port_desc)

        found_devices: dict[int, BACnetDevice] = {}

        try:
            await self._run_bacnet_discovery(req, target_ports, found_devices)
        except ImportError as exc:
            log.error("bacpypes3 non installato: %s", exc)
            state.finish_session(self.session_id, ScanStatus.ERROR)
            return
        except Exception as exc:
            log.error("BACnet scan error: %s", exc, exc_info=True)
            state.update_session(self.session_id, error_message=str(exc))
            state.finish_session(self.session_id, ScanStatus.ERROR)
            return

        # ── Read properties per ogni device trovato ──────────────────────────
        if found_devices:
            log.info("Reading properties for %d device(s) …", len(found_devices))
            await self._enrich_devices(found_devices)

        count = len(found_devices)
        log.info("═══ BACnet/IP scan DONE – %d device(s) found ═══", count)
        state.update_session(self.session_id, found_devices=count, progress_pct=100.0)
        state.finish_session(self.session_id, ScanStatus.COMPLETED)

    # =========================================================================
    # Who-Is / I-Am Discovery
    # =========================================================================

    async def _run_bacnet_discovery(
        self, req: "BACnetIPScanRequest", target_ports: list[int], found: dict[int, BACnetDevice]
    ) -> None:
        """
        Broadcast Who-Is su ciascuna porta specificata (BAC0..BACF, custom o lista)
        e raccoglie le risposte I-Am.
        """
        from bacpypes3.ipv4.app import NormalApplication
        from bacpypes3.local.device import DeviceObject
        from bacpypes3.pdu import IPv4Address
        from bacpypes3.primitivedata import ObjectIdentifier

        log = self._log.getChild("whois")

        cfg = state.session_config
        host_ip = cfg.scan_ip if cfg and cfg.scan_ip else (req.iface if req.iface and "." in req.iface else "")
        if not host_ip or host_ip == "0.0.0.0":
            import socket
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.connect(("8.8.8.8", 80))
                    host_ip = s.getsockname()[0]
            except Exception:
                host_ip = "127.0.0.1"

        # Se è specificato un router BBMD, effettua registrazione Foreign Device e Who-Is traversale
        if req.bbmd_ip and req.bbmd_ip.strip():
            bbmd_ip = req.bbmd_ip.strip()
            bbmd_ports = parse_bacnet_ports(req.bbmd_port or 47808)
            bbmd_port = bbmd_ports[0] if bbmd_ports else 47808
            ttl = int(req.bbmd_ttl) if req.bbmd_ttl else 60

            log.info("═══ BACnet/IP BBMD Foreign Device Discovery -> %s:%d (TTL=%ds) ═══", bbmd_ip, bbmd_port, ttl)
            state.update_session(self.session_id, progress_pct=15.0)

            from bacpypes3.ipv4.app import ForeignApplication

            local_device = DeviceObject(
                objectIdentifier=ObjectIdentifier("device,9991"),
                objectName="BHAM-bbmd-probe",
                vendorIdentifier=999,
                vendorName="BHAM",
            )
            bind_str = f"{host_ip}:0" if host_ip and host_ip != "0.0.0.0" else "0.0.0.0:0"
            app = None
            try:
                bind_addr = IPv4Address(bind_str)
                app = ForeignApplication(local_device, bind_addr)
                if hasattr(app.server, "_transport_tasks") and app.server._transport_tasks:
                    await asyncio.gather(*app.server._transport_tasks)

                bbmd_addr = IPv4Address(f"{bbmd_ip}:{bbmd_port}")
                app.register(bbmd_addr, ttl)
                log.info("  ✓ Foreign Device registrato presso BBMD %s:%d (attesa I-Am...)", bbmd_ip, bbmd_port)
            except asyncio.CancelledError:
                _safe_close(app)
                raise
            except Exception as reg_err:
                _safe_close(app)
                raise RuntimeError(
                    f"Registrazione presso il BBMD {bbmd_ip}:{bbmd_port} non riuscita: {reg_err}") from reg_err

            try:
                fut = app.who_is(timeout=max(1, int(round(WHOIS_WINDOW))))
                while not fut.done():
                    if self.is_aborted():
                        fut.cancel()
                        break
                    await asyncio.sleep(0.05)

                if fut.done() and not fut.cancelled():
                    i_ams = fut.result()
                    for iam_apdu in (i_ams or []):
                        try:
                            dev_id = int(iam_apdu.iAmDeviceIdentifier[1])
                            address = str(iam_apdu.pduSource)
                            vendor_id = int(getattr(iam_apdu, "vendorID", 0)) or None
                            if dev_id in found:
                                state.record_bacnet_id_claim(dev_id, address)
                                continue
                            device = BACnetDevice(
                                device_id=dev_id,
                                protocol=Protocol.BACNET_IP,
                                address=address,
                                vendor_id=vendor_id,
                                bbmd_routed=True,
                                routed_via=f"{bbmd_ip}:{bbmd_port}",
                                tags=["bbmd_routed"],
                            )
                            found[dev_id] = device
                            state.upsert_bacnet(device)
                            log.info("  ✓ I-Am via BBMD: device_id=%d address=%s", dev_id, address)
                        except Exception as exc:
                            log.debug("I-Am parse error: %s", exc)
            except Exception as whois_err:
                log.warning("Errore durante Who-Is via BBMD %s:%d: %s", bbmd_ip, bbmd_port, whois_err)
            finally:
                try:
                    app.unregister()
                except Exception:
                    pass
                try:
                    app.close()
                    await asyncio.sleep(0.03)
                except Exception:
                    pass
            return

        # Finestra di ascolto per porta (più breve se scansioniamo molte porte)
        bind_errors: list[str] = []
        window = WHOIS_WINDOW if len(target_ports) == 1 else max(1.5, WHOIS_WINDOW / len(target_ports))

        for idx, port in enumerate(target_ports):
            if self.is_aborted():
                log.warning("Scansione BACnet interrotta dall'operatore.")
                break

            pct = (idx / len(target_ports)) * 50.0
            state.update_session(self.session_id, progress_pct=round(pct, 1))
            log.info("Sonda BACnet/IP Who-Is su porta %s...", port_label(port))

            local_device = DeviceObject(
                objectIdentifier=ObjectIdentifier(f"device,{9990 + (port % 10)}"),
                objectName=f"BHAM-probe-{port}",
                vendorIdentifier=999,
                vendorName="BHAM",
            )

            bind_str = f"{host_ip}/{_prefix_length(host_ip)}:{port}" if "/" not in host_ip else f"{host_ip}:{port}"
            app = None
            try:
                bind_addr = IPv4Address(bind_str)
                app = NormalApplication(local_device, bind_addr)
                if hasattr(app.normal.server, "_transport_tasks") and app.normal.server._transport_tasks:
                    await asyncio.gather(*app.normal.server._transport_tasks)
            except asyncio.CancelledError:
                # Task annullato durante il bind: i socket già aperti vanno chiusi
                _safe_close(app)
                raise
            except Exception as bind_err:
                _safe_close(app)
                log.warning("Impossibile effettuare bind su %s: %s (porta in uso?)", bind_str, bind_err)
                bind_errors.append(f"{port_label(port)}: {bind_err}")
                continue

            fut = app.who_is(timeout=max(1, int(round(window))))
            try:
                while not fut.done():
                    if self.is_aborted():
                        fut.cancel()
                        break
                    await asyncio.sleep(0.05)

                if fut.done() and not fut.cancelled():
                    i_ams = fut.result()
                    for iam_apdu in (i_ams or []):
                        try:
                            dev_id = int(iam_apdu.iAmDeviceIdentifier[1])
                            address = str(iam_apdu.pduSource)
                            vendor_id = int(getattr(iam_apdu, "vendorID", 0)) or None
                            if dev_id in found:
                                state.record_bacnet_id_claim(dev_id, address)
                                continue
                            device = BACnetDevice(
                                device_id=dev_id,
                                protocol=Protocol.BACNET_IP,
                                address=address,
                                vendor_id=vendor_id,
                            )
                            found[dev_id] = device
                            state.upsert_bacnet(device)
                            log.info("  ✓ I-Am: device_id=%d address=%s (porta %s)", dev_id, address, port_label(port))
                        except Exception as exc:
                            log.debug("I-Am parse error: %s", exc)
            except Exception as whois_err:
                log.warning("Errore durante Who-Is su porta %s: %s", port_label(port), whois_err)
            finally:
                try:
                    app.close()
                    await asyncio.sleep(0.03)
                except Exception:
                    pass

        # Nessuna porta aperta: «0 dispositivi» sarebbe una risposta falsa.
        if bind_errors and len(bind_errors) == len(target_ports):
            raise RuntimeError(
                f"Nessuna porta BACnet apribile su {host_ip} (in uso da un altro programma?) – " + "; ".join(bind_errors))

    # =========================================================================
    # Read Property (enrich discovered devices)
    # =========================================================================

    async def _enrich_devices(self, devices: dict[int, BACnetDevice]) -> None:
        """Read diagnostic properties for each discovered device (batched)."""
        if not devices:
            return

        sem = asyncio.Semaphore(BATCH_SIZE)
        total = len(devices)

        async def _enrich_one(idx: int, device: BACnetDevice, client) -> None:
            async with sem:
                if self.is_aborted():
                    return
                await self._read_device_properties(device, client)
                state.upsert_bacnet(device)  # push enriched data
                pct = (idx + 1) / total * 100
                state.update_session(
                    self.session_id,
                    progress_pct=round(pct, 1),
                    found_devices=total,
                )

        # Una sola istanza dello stack per tutte le letture (non N bind concorrenti)
        try:
            from scanners.bacnet_client import bacnet_client

            first = next(iter(devices.values()))
            async with bacnet_client(first.address) as client:
                await asyncio.gather(
                    *(_enrich_one(i, d, client) for i, d in enumerate(devices.values())),
                    return_exceptions=True,
                )
        except Exception as exc:
            self._log.warning("Arricchimento metadati BACnet non riuscito: %s", exc)

    async def _read_device_properties(self, device: BACnetDevice, client) -> None:
        """
        Legge le proprietà diagnostiche del Device Object. Una proprietà non
        supportata non ferma le altre; un dispositivo muto sì, per non pagare
        un timeout per ciascuna.
        """
        from scanners.bacnet_client import BACnetError, BACnetTimeout

        log = self._log.getChild("read_prop")
        prop_map = {
            _PROP_VENDOR_ID:   "vendor_id",
            _PROP_VENDOR_NAME: "vendor_name",
            _PROP_MODEL_NAME:  "model_name",
            _PROP_FW_REV:      "firmware_revision",
            _PROP_SW_VER:      "application_software_version",
        }
        for prop_name, attr in prop_map.items():
            try:
                val = await client.read(
                    device.address, "device", device.device_id, prop_name,
                    timeout=READ_PROP_TIMEOUT,
                )
                if val is not None:
                    setattr(device, attr, int(val) if attr == "vendor_id" else str(val))
            except BACnetTimeout:
                log.warning("Device %d (%s) non risponde alla lettura proprietà",
                            device.device_id, device.address)
                return
            except (BACnetError, ValueError) as exc:
                log.debug("  %s non disponibile su device %d: %s", prop_name, device.device_id, exc)


# =========================================================================
# Object Explorer – Interactive Object List Discovery & Inspection
# =========================================================================

#: Tetto agli oggetti letti in una singola esplorazione.
MAX_EXPLORED_OBJECTS = 500

_UNIT_LABELS = {
    "degrees-celsius": "°C",
    "degrees-fahrenheit": "°F",
    "percent": "%",
    "percent-relative-humidity": "%RH",
    "parts-per-million": "ppm",
    "pascals": "Pa",
    "kilopascals": "kPa",
    "bars": "bar",
    "volts": "V",
    "amperes": "A",
    "kilowatt-hours": "kWh",
    "kilowatts": "kW",
    "watts": "W",
    "liters-per-second": "l/s",
    "cubic-meters-per-hour": "m³/h",
    "hertz": "Hz",
    "revolutions-per-minute": "rpm",
    "no-units": "",
}


def unit_label(units: Any) -> str:
    """Unità ingegneristica leggibile da un EngineeringUnits BACnet."""
    text = str(units) if units is not None else ""
    return _UNIT_LABELS.get(text.lower(), text)


async def _list_objects(client, address: str, device_id: int, timeout: float) -> tuple[list[Any], int]:
    """
    Elenco degli oggetti del dispositivo; il secondo valore è il numero
    dichiarato dal dispositivo, 0 se l'elenco è solo un sondaggio.

    I controllori privi di segmentazione rispondono Abort alla lettura integrale
    di object-list appena l'elenco supera una APDU: in quel caso si legge
    l'array elemento per elemento, partendo dalla lunghezza all'indice 0.
    """
    from scanners.bacnet_client import BACnetError, BACnetTimeout

    count = 0
    try:
        val = await client.read(address, "device", device_id, _PROP_OBJ_LIST, timeout=timeout)
        if val:
            return list(val), len(val)
    except BACnetTimeout:
        raise
    except BACnetError as exc:
        logger.debug("object-list non leggibile in blocco su device %d: %s", device_id, exc)

    try:
        count = int(await client.read(address, "device", device_id, _PROP_OBJ_LIST, index=0, timeout=timeout))
    except BACnetTimeout:
        raise
    except (BACnetError, TypeError, ValueError) as exc:
        logger.debug("lunghezza di object-list non leggibile su device %d: %s", device_id, exc)

    items: list[Any] = []
    # Oltre il tetto conta solo il numero dichiarato, non il contenuto.
    for idx in range(1, min(count, MAX_EXPLORED_OBJECTS) + 1):
        try:
            items.append(await client.read(
                address, "device", device_id, _PROP_OBJ_LIST, index=idx, timeout=timeout))
        except BACnetTimeout:
            raise
        except BACnetError as exc:
            # Un indice rifiutato non annulla gli oggetti già letti.
            logger.debug("object-list[%d] non leggibile su device %d: %s", idx, device_id, exc)
    if items:
        return items, count

    # Ultima risorsa: sondaggio delle istanze più comuni.
    return [
        (kind, inst)
        for kind in ("analog-input", "analog-output", "analog-value",
                     "binary-input", "binary-output", "binary-value")
        for inst in range(0, 6)
    ], 0


async def _read_objects(client, address: str, identifiers: list[Any], probing: bool) -> tuple[list[dict[str, Any]], bool]:
    """
    Legge nome, valore, unità e status flags degli oggetti indicati. Il secondo
    valore è False se il dispositivo ha smesso di rispondere prima della fine.
    """
    from core.bacnet_objects import parse_status_flags, split_identifier
    from scanners.bacnet_client import BACnetError, BACnetTimeout

    objects: list[dict[str, Any]] = []
    silent = 0
    for item in identifiers:
        obj_type, instance = split_identifier(
            item if isinstance(item, (tuple, list)) else str(item))
        if not obj_type or instance is None or obj_type == "device":
            continue
        if silent >= 2:
            logger.warning("%s ha smesso di rispondere: esplorazione interrotta", address)
            return objects, False

        values: dict[str, Any] = {}
        props = ["object-name", "present-value", "status-flags"]
        if "analog" in obj_type or "accumulator" in obj_type:
            props.append("units")
        timed_out = False
        for prop in props:
            try:
                values[prop] = await client.read(address, obj_type, instance, prop, timeout=1.0)
            except BACnetTimeout:
                timed_out = True
                break
            except BACnetError:
                # Proprietà assente: normale per molti tipi di oggetto.
                if probing and prop == "object-name":
                    break
            except Exception as exc:
                logger.debug("Oggetto %s:%s, %s: %s", obj_type, instance, prop, exc)
        # Contano solo i silenzi: un "unknown-object" è una risposta.
        silent = silent + 1 if timed_out else 0
        if not values and (probing or timed_out):
            continue

        pval = values.get("present-value")
        objects.append({
            "identifier": f"{obj_type}:{instance}",
            "type": obj_type,
            "instance": instance,
            "name": str(values.get("object-name") or f"{obj_type}_{instance}"),
            "present_value": str(pval) if pval is not None else "—",
            "units": unit_label(values.get("units")),
            "status_flags": parse_status_flags(values.get("status-flags")),
        })
    return objects, True


async def explore_bacnet_objects(
    device_id: int,
    address: Optional[str] = None,
    timeout: float = 3.0,
) -> dict[str, Any]:
    """
    Enumerate and read all BACnet objects (Analog Input/Output, Binary, etc.)
    and their presentValue, objectName, units, and outOfService status.
    """
    dev = state.bacnet_devices.get(device_id)
    from core.simulator import simulator
    if simulator.is_active:
        objects = simulator.get_bacnet_objects(device_id)
        return {
            "device_id": device_id, "address": dev.address if dev else address,
            "count": len(objects), "total_objects": len(objects), "truncated": False,
            "error": None if objects else "Dispositivo assente dall'impianto simulato.", "objects": objects,
        }
    target_addr_str = address or (dev.address if dev else None)
    if not target_addr_str:
        return {
            "device_id": device_id,
            "error": f"Nessun indirizzo noto per il dispositivo BACnet #{device_id}",
            "objects": dev.object_list if dev else [],
        }

    from scanners.bacnet_client import bacnet_client

    try:
        async with bacnet_client(target_addr_str) as client:
            identifiers, declared = await _list_objects(client, target_addr_str, device_id, timeout)
            discovered_objects, finished = await _read_objects(
                client, target_addr_str, identifiers[:MAX_EXPLORED_OBJECTS], probing=not declared,
            )
    except Exception as exc:
        return {
            "device_id": device_id,
            "error": f"Esplorazione oggetti BACnet fallita: {exc}",
            "objects": dev.object_list if dev else [],
        }

    total = declared or len(discovered_objects)
    if total > MAX_EXPLORED_OBJECTS:
        logger.warning(
            "Device BACnet %d: %d oggetti dichiarati, esplorati i primi %d",
            device_id, total, MAX_EXPLORED_OBJECTS,
        )

    # Aggiorna lo stato se il dispositivo è censito
    # (riletto ora: durante l'I/O può essere stato rimosso o collaudato).
    dev = state.bacnet_devices.get(device_id)
    if dev and discovered_objects and (finished or not dev.object_list):
        dev.object_list = discovered_objects
        state.upsert_bacnet(dev)

    return {
        "device_id": device_id,
        "address": target_addr_str,
        "count": len(discovered_objects),
        "total_objects": total,
        "truncated": total > MAX_EXPLORED_OBJECTS or not finished,
        "error": None if finished else "Il dispositivo ha smesso di rispondere: elenco parziale.",
        "objects": discovered_objects,
    }


# =========================================================================
# BBMD Table Inspection (Annex J BVLL Read-BDT & Read-FDT)
# =========================================================================

class _BVLLResponseProtocol(asyncio.DatagramProtocol):
    """Protocollo Datagram asyncio per transazioni BVLL request-response."""

    def __init__(self) -> None:
        self.fut = asyncio.get_running_loop().create_future()
        self.transport: Optional[asyncio.DatagramTransport] = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if not self.fut.done():
            self.fut.set_result((data, addr))

    def error_received(self, exc: Exception) -> None:
        if not self.fut.done():
            self.fut.set_exception(exc)

    def connection_lost(self, exc: Optional[Exception]) -> None:
        if not self.fut.done():
            self.fut.set_exception(exc or asyncio.CancelledError())


def decode_bdt_payload(payload: bytes) -> list[dict[str, Any]]:
    """
    Decodifica il payload di un Read-BDT-Ack (ASHRAE 135 Annex J.4.2).
    Ogni entry è di 10 byte:
      - 4 byte: IPv4 Address
      - 2 byte: UDP Port
      - 4 byte: Broadcast Distribution Mask
    """
    import socket
    import struct
    records = []
    for i in range(0, len(payload), 10):
        chunk = payload[i:i + 10]
        if len(chunk) == 10:
            ip_b, port, mask_b = struct.unpack("!4sH4s", chunk)
            records.append({
                "ip": socket.inet_ntoa(ip_b),
                "port": port,
                "broadcast_mask": socket.inet_ntoa(mask_b),
            })
    return records


def decode_fdt_payload(payload: bytes) -> list[dict[str, Any]]:
    """
    Decodifica il payload di un Read-FDT-Ack (ASHRAE 135 Annex J.4.4).
    Ogni entry è di 10 byte:
      - 4 byte: IPv4 Address
      - 2 byte: UDP Port
      - 2 byte: Time-to-Live (TTL)
      - 2 byte: Remaining Time-to-Live
    """
    import socket
    import struct
    records = []
    for i in range(0, len(payload), 10):
        chunk = payload[i:i + 10]
        if len(chunk) == 10:
            ip_b, port, ttl, remaining = struct.unpack("!4sHHH", chunk)
            records.append({
                "ip": socket.inet_ntoa(ip_b),
                "port": port,
                "ttl": ttl,
                "remaining_time": remaining,
            })
    return records


async def read_bdt(bbmd_ip: str, bbmd_port: int = 47808, timeout: float = 3.0) -> list[dict[str, Any]]:
    """
    Legge la Broadcast Distribution Table (BDT) da un BBMD BACnet/IP
    inviando un messaggio BVLL Read-Broadcast-Distribution-Table (0x81 0x02 0x00 0x04).
    Solleva un'eccezione se il BBMD non risponde o rifiuta.
    """
    import struct
    loop = asyncio.get_running_loop()
    transport: Optional[asyncio.DatagramTransport] = None
    try:
        transport_raw, protocol = await loop.create_datagram_endpoint(
            lambda: _BVLLResponseProtocol(),
            local_addr=("0.0.0.0", 0)
        )
        transport = transport_raw  # type: ignore[assignment]
        # Pacchetto BVLL Read-BDT: Type=0x81, Func=0x02, Len=0x0004
        req = bytes([0x81, 0x02, 0x00, 0x04])
        transport.sendto(req, (bbmd_ip, bbmd_port))
        data, _ = await asyncio.wait_for(protocol.fut, timeout=timeout)
        if len(data) >= 4 and data[0] == 0x81:
            func = data[1]
            length = struct.unpack("!H", data[2:4])[0]
            if func == 0x03:  # Read-BDT-Ack
                payload = data[4:length]
                return decode_bdt_payload(payload)
            elif func == 0x00:  # BVLL-Result
                res_code = struct.unpack("!H", data[4:6])[0] if len(data) >= 6 else -1
                raise ConnectionError(f"richiesta rifiutata dal dispositivo (BVLL-Result 0x{res_code & 0xFFFF:04X})")
        raise ConnectionError("risposta non riconosciuta")
    except asyncio.TimeoutError:
        raise ConnectionError(f"nessuna risposta da {bbmd_ip}:{bbmd_port}") from None
    finally:
        if transport and not transport.is_closing():
            transport.close()


async def read_fdt(bbmd_ip: str, bbmd_port: int = 47808, timeout: float = 3.0) -> list[dict[str, Any]]:
    """
    Legge la Foreign Device Table (FDT) da un BBMD BACnet/IP
    inviando un messaggio BVLL Read-Foreign-Device-Table (0x81 0x06 0x00 0x04).
    Solleva un'eccezione se il BBMD non risponde o rifiuta.
    """
    import struct
    loop = asyncio.get_running_loop()
    transport: Optional[asyncio.DatagramTransport] = None
    try:
        transport_raw, protocol = await loop.create_datagram_endpoint(
            lambda: _BVLLResponseProtocol(),
            local_addr=("0.0.0.0", 0)
        )
        transport = transport_raw  # type: ignore[assignment]
        # Pacchetto BVLL Read-FDT: Type=0x81, Func=0x06, Len=0x0004
        req = bytes([0x81, 0x06, 0x00, 0x04])
        transport.sendto(req, (bbmd_ip, bbmd_port))
        data, _ = await asyncio.wait_for(protocol.fut, timeout=timeout)
        if len(data) >= 4 and data[0] == 0x81:
            func = data[1]
            length = struct.unpack("!H", data[2:4])[0]
            if func == 0x07:  # Read-FDT-Ack
                payload = data[4:length]
                return decode_fdt_payload(payload)
            elif func == 0x00:  # BVLL-Result
                res_code = struct.unpack("!H", data[4:6])[0] if len(data) >= 6 else -1
                raise ConnectionError(f"richiesta rifiutata dal dispositivo (BVLL-Result 0x{res_code & 0xFFFF:04X})")
        raise ConnectionError("risposta non riconosciuta")
    except asyncio.TimeoutError:
        raise ConnectionError(f"nessuna risposta da {bbmd_ip}:{bbmd_port}") from None
    finally:
        if transport and not transport.is_closing():
            transport.close()


async def get_bbmd_tables(bbmd_ip: str, bbmd_port: int = 47808, timeout: float = 3.0) -> dict[str, Any]:
    """
    Interroga un router BBMD estraendo sia la tabella BDT che la tabella FDT in parallelo.
    """
    bdt_res, fdt_res = await asyncio.gather(
        read_bdt(bbmd_ip, bbmd_port, timeout=timeout),
        read_fdt(bbmd_ip, bbmd_port, timeout=timeout),
        return_exceptions=True,
    )
    bdt = bdt_res if isinstance(bdt_res, list) else []
    fdt = fdt_res if isinstance(fdt_res, list) else []
    # Una tabella vuota e un BBMD muto non sono la stessa diagnosi.
    failed = [f"{name}: {res}" for name, res in (("BDT", bdt_res), ("FDT", fdt_res)) if isinstance(res, Exception)]
    err = "; ".join(failed) or None

    return {
        "bbmd_ip": bbmd_ip,
        "bbmd_port": bbmd_port,
        "bdt": bdt,
        "fdt": fdt,
        "error": err,
    }

