"""
BHAM – Modbus Scanner (RTU & TCP) – Production Engine
======================================================

RTU Pipeline
------------
1. Phase Zero  – Silent listen + CRC-validated frame detection (auto-baud).
2. Early Exit  – Probe "spy IDs" {1, 2, 10} at each param combo; on first HIT
                 → LOCK params, drop timeout to FAST_TIMEOUT, skip remaining combos.
3. Full Sweep  – Scan full ID range at locked params via asyncio thread-pool,
                 N_WORKERS concurrent probes. Progress pushed to AppState.

TCP Pipeline
------------
- Concurrent host sweep via asyncio.gather with semaphore.
- Per-host: try each unit_id until first valid holding-register response.
"""

from __future__ import annotations

import asyncio
import struct
import time
from typing import TYPE_CHECKING, Any, Optional

from core.config import DEFAULT_SERIAL_PORT, settings
from core.logger import logger
from data.models import ModbusDevice, Parity, Protocol, ScanStatus, SerialParams
from data.state import state
from scanners.base import BaseScanner

if TYPE_CHECKING:
    from api.routes import ModbusRTUScanRequest, ModbusTCPScanRequest

# ── Tunables ──────────────────────────────────────────────────────────────────
SLOW_TIMEOUT   = 0.50   # seconds – probe before LOCK
FAST_TIMEOUT   = 0.12   # seconds – sweep after LOCK
N_RTU_WORKERS  = 1      # serial bus is half-duplex → 1 worker
N_TCP_WORKERS  = 20     # TCP is full-duplex → many concurrent
PHASE_ZERO_PER_BAUD = 1.5  # seconds to listen per baud rate

# ── CRC helper ────────────────────────────────────────────────────────────────

def _calc_crc(data: bytes) -> int:
    """Standard Modbus CRC-16."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc


def _crc_valid(frame: bytes) -> bool:
    """Return True if the last two bytes of *frame* are a valid CRC."""
    if len(frame) < 4:
        return False
    calc = _calc_crc(frame[:-2])
    recv = struct.unpack_from("<H", frame, len(frame) - 2)[0]
    return calc == recv


def _frame_lengths(data: bytes) -> set[int]:
    """
    Lunghezze (CRC incluso) che un frame Modbus RTU può avere, visti i suoi primi
    byte. Vuoto se indirizzo o function code non sono plausibili.
    """
    if len(data) < 4 or not 1 <= data[0] <= 247:
        return set()
    fc = data[1]
    if fc >= 0x80:
        known = fc - 0x80 in (1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 15, 16, 17, 20, 21, 22, 23, 24, 43)
        return {5} if known and 1 <= data[2] <= 0x0B else set()
    counted = 5 + data[2]
    if fc in (1, 2):
        return {8, counted}
    if fc in (3, 4):
        return {8, counted} if data[2] and data[2] % 2 == 0 else {8}
    if fc in (5, 6, 8):
        return {8}
    if fc == 7:
        return {4, 5}
    if fc == 11:
        return {4, 8}
    if fc in (12, 17):
        return {4, counted}
    if fc in (15, 16):
        lengths = {8}
        if len(data) > 6:
            quantity = data[4] << 8 | data[5]
            if data[6] == (2 * quantity if fc == 16 else (quantity + 7) // 8):
                lengths.add(9 + data[6])
        return lengths
    if fc in (20, 21):
        return {counted}
    if fc == 22:
        return {10}
    if fc == 23:
        return {counted, 13 + data[10]} if len(data) > 10 else {counted}
    if fc == 24:
        return {6, 6 + (data[2] << 8 | data[3])}
    if fc == 43 and data[2] == 0x0E:
        lengths = {7}
        if len(data) > 7:
            end = 8
            for _ in range(data[7]):
                if end + 1 >= len(data):
                    return lengths
                end += 2 + data[end + 1]
            lengths.add(end + 2)
        return lengths
    return set()


def find_modbus_frame(data: bytes, max_start: Optional[int] = None) -> Optional[tuple[int, int]]:
    """
    Primo intervallo [inizio:fine] che è un frame Modbus RTU: struttura coerente
    e CRC valido. Il solo CRC non basta: su 512 byte ci sono circa 98 000
    sotto-intervalli e uno su 65 536 combacia per caso.
    """
    starts = len(data) - 3 if max_start is None else min(len(data) - 3, max_start)
    for start in range(starts):
        window = bytes(data[start:start + 256])
        for length in sorted(_frame_lengths(window)):
            if 4 <= length <= len(window) and _crc_valid(window[:length]):
                return start, start + length
    return None


def _looks_like_modbus_rtu(data: bytes) -> bool:
    """True se il buffer contiene almeno un frame Modbus RTU completo."""
    return find_modbus_frame(data) is not None


def _device_answered(rr: Any) -> bool:
    """
    Anche un'eccezione prova che il dispositivo c'è: chi non espone l'holding 0
    risponde «indirizzo illegale». Fanno eccezione 0x0A e 0x0B, con cui è il
    gateway a dire che dietro di sé non ha risposto nessuno.
    """
    from pymodbus.pdu import ExceptionResponse

    if rr is None:
        return False
    if isinstance(rr, ExceptionResponse):
        return rr.exception_code not in (0x0A, 0x0B)
    return not rr.isError()


def _serial_open_error(port: str) -> Optional[str]:
    """Motivo per cui la porta non si apre, o None. Bloccante."""
    try:
        import serial
        serial.Serial(port=port, timeout=0.1).close()
    except ImportError:
        return "Libreria pyserial non installata."
    except (OSError, ValueError) as exc:  # SerialException deriva da OSError
        return f"Porta seriale {port} non utilizzabile: {exc}"
    return None


def parse_modbus_tcp_ports(spec: Any) -> list[int]:
    """
    Parsa una specifica di porte Modbus TCP (int, str, list).
    Supporta:
      - Interi singoli: 502, 503, 5020, 8502
      - Liste separate da virgole/spazi: "502, 503, 5020"
      - Intervalli: "502-505"
    """
    import re
    if spec is None:
        return [502]
    if isinstance(spec, int):
        return [spec]
    if isinstance(spec, list):
        out = []
        for item in spec:
            out.extend(parse_modbus_tcp_ports(item))
        return sorted(list(set(out))) if out else [502]

    spec_str = str(spec).strip()
    if not spec_str:
        return [502]

    ports: list[int] = []
    tokens = re.split(r'[,;\s]+', spec_str)
    for tok in tokens:
        tok = tok.strip()
        if not tok:
            continue
        if "-" in tok or ".." in tok:
            delim = ".." if ".." in tok else "-"
            parts = tok.split(delim, 1)
            try:
                p_start = int(parts[0].strip())
                p_end = int(parts[1].strip())
                if p_start <= p_end:
                    ports.extend(range(p_start, min(p_end + 1, p_start + 64)))
                else:
                    ports.append(p_start)
            except Exception:
                pass
        else:
            try:
                ports.append(int(tok))
            except Exception:
                pass
    return sorted(list(set(ports))) if ports else [502]


# ── Modbus Scanner ─────────────────────────────────────────────────────────────

class ModbusScanner(BaseScanner):

    def __init__(self, session_id: str) -> None:
        super().__init__(session_id)
        self._log = logger.getChild("modbus")

    async def scan(self, *args, **kwargs) -> None:
        pass  # satisfies ABC

    def _fail(self, message: str) -> None:
        self._log.error(message)
        state.update_session(self.session_id, error_message=message)
        state.finish_session(self.session_id, ScanStatus.ERROR)

    # =========================================================================
    # RTU
    # =========================================================================

    async def scan_rtu(self, req: "ModbusRTUScanRequest") -> None:
        log = self._log.getChild("rtu")
        state.update_session(self.session_id, status=ScanStatus.RUNNING, progress_pct=0.0)
        log.info("═══ Modbus RTU scan START – port=%s ═══", req.port)

        # Una porta che non si apre non è un bus vuoto.
        problem = await asyncio.to_thread(_serial_open_error, req.port)
        if problem:
            self._fail(problem)
            return

        # ── Step 1: Phase Zero ───────────────────────────────────────────────
        locked: Optional[dict] = await self._phase_zero(req.port, req.baudrates)

        if locked:
            log.info("Phase Zero LOCK → baud=%d parity=%s stopbits=%d",
                     locked["baudrate"], locked["parity"], locked["stopbits"])
            combos = [locked]
        else:
            log.info("Phase Zero: bus silent – entering brute-force mode")
            combos = [
                {"baudrate": b, "parity": p, "stopbits": s}
                for b in req.baudrates
                for p in req.parities
                for s in req.stopbits
            ]

        # ── Step 2: Early Exit (spy IDs) ─────────────────────────────────────
        if not locked:
            locked = await self._early_exit(req.port, combos, req.spy_ids)

        if not locked:
            log.warning("No response on any parameter combination – 0 devices found.")
            state.finish_session(self.session_id, ScanStatus.COMPLETED)
            return

        log.info("Parameters LOCKED → baud=%d parity=%s stopbits=%d – starting full sweep",
                 locked["baudrate"], locked["parity"], locked["stopbits"])

        # ── Step 3: Full Sweep ───────────────────────────────────────────────
        serial_params = SerialParams(
            port=req.port,
            baudrate=locked["baudrate"],
            parity=Parity(locked["parity"]),
            stopbits=locked["stopbits"],
        )
        found = await self._full_sweep_rtu(req.port, locked, serial_params, req.id_range)
        if found is None:
            self._fail(f"Porta seriale {req.port} non più disponibile durante la scansione.")
            return

        log.info("═══ RTU scan DONE – %d device(s) found ═══", found)
        state.finish_session(self.session_id, ScanStatus.COMPLETED)

    # ── Phase Zero ────────────────────────────────────────────────────────────

    async def _phase_zero(self, port: str, baudrates: list[int]) -> Optional[dict]:
        """
        Listen silently on each baud rate for CRC-valid Modbus RTU traffic.
        Returns locked param dict on first confirmed hit, or None if bus is quiet.
        """
        log = self._log.getChild("phase_zero")
        log.info("Phase Zero: listening on %s (%.1fs per baud rate) …", port, PHASE_ZERO_PER_BAUD)

        loop = asyncio.get_event_loop()
        for baud in baudrates:
            result = await loop.run_in_executor(
                None, self._listen_for_traffic, port, baud, PHASE_ZERO_PER_BAUD
            )
            if result:
                log.info("Phase Zero HIT at %d baud", baud)
                return {"baudrate": baud, "parity": "N", "stopbits": 1}
            if self.is_aborted():
                break
        return None

    def _listen_for_traffic(self, port: str, baudrate: int, duration: float) -> bool:
        """Blocking: open serial port, collect bytes, look for CRC-valid frame."""
        try:
            import serial
        except ImportError:
            self._log.warning("pyserial not available – Phase Zero skipped")
            return False

        try:
            ser = serial.Serial(
                port=port, baudrate=baudrate, bytesize=8,
                parity="N", stopbits=1, timeout=0.1
            )
        except serial.SerialException as exc:
            self._log.debug("Phase Zero cannot open %s at %d: %s", port, baudrate, exc)
            return False

        buf = bytearray()
        deadline = time.monotonic() + duration
        try:
            while time.monotonic() < deadline and not self.is_aborted():
                chunk = ser.read(256)
                if chunk:
                    buf.extend(chunk)
                    # Keep buffer bounded to last 512 bytes
                    if len(buf) > 512:
                        buf = buf[-512:]
                    if len(buf) >= 4 and _looks_like_modbus_rtu(bytes(buf)):
                        return True
        finally:
            ser.close()
        return False

    # ── Early Exit ────────────────────────────────────────────────────────────

    async def _early_exit(
        self, port: str, combos: list[dict], spy_ids: list[int]
    ) -> Optional[dict]:
        """
        Test each parameter combo against spy IDs with a slow timeout.
        Returns the first combo that gets a valid response, or None.
        """
        log = self._log.getChild("early_exit")
        loop = asyncio.get_event_loop()

        for params in combos:
            if self.is_aborted():
                break
            log.debug("Probing spy IDs with %s …", params)
            hit_id = await loop.run_in_executor(
                None, self._probe_spy_ids, port, params, spy_ids
            )
            if hit_id is not None:
                log.info("Early Exit HIT: slave_id=%d → LOCK %s", hit_id, params)
                return params
        return None

    def _probe_spy_ids(self, port: str, params: dict, spy_ids: list[int]) -> Optional[int]:
        """Blocking: try holding-register read on each spy ID. Returns first responding ID."""
        try:
            from pymodbus.client import ModbusSerialClient
        except ImportError:
            self._log.error("pymodbus not installed")
            return None

        client = ModbusSerialClient(
            port=port,
            baudrate=params["baudrate"],
            parity=params.get("parity", "N"),
            stopbits=params.get("stopbits", 1),
            timeout=SLOW_TIMEOUT,
        )
        if not client.connect():
            self._log.debug("Cannot open %s", port)
            return None

        try:
            for sid in spy_ids:
                if self.is_aborted():
                    break
                try:
                    rr = client.read_holding_registers(0, count=1, device_id=sid)
                    if _device_answered(rr):
                        return sid
                except Exception:
                    continue
        finally:
            client.close()
        return None

    # ── Full Sweep ────────────────────────────────────────────────────────────

    async def _full_sweep_rtu(
        self,
        port: str,
        params: dict,
        serial_params: SerialParams,
        id_range: list[int],
    ) -> Optional[int]:
        """
        Sweep *id_range* sequentially (RTU bus is half-duplex).
        Reports progress to state after each probe. Ritorna i dispositivi trovati, None se la porta non si apre.
        """
        log = self._log.getChild("sweep")
        loop = asyncio.get_event_loop()
        total = len(id_range)
        found_count = 0

        # Open a persistent client for the sweep (avoid reconnect overhead)
        from pymodbus.client import ModbusSerialClient

        client = ModbusSerialClient(
            port=port,
            baudrate=params["baudrate"],
            parity=params.get("parity", "N"),
            stopbits=params.get("stopbits", 1),
            timeout=FAST_TIMEOUT,
        )
        connected = await loop.run_in_executor(None, client.connect)
        if not connected:
            log.error("Cannot open serial port for full sweep: %s", port)
            return None

        try:
            for idx, sid in enumerate(id_range):
                if self.is_aborted():
                    log.info("Sweep aborted at slave_id=%d", sid)
                    break

                device = await loop.run_in_executor(
                    None, self._probe_slave_shared, client, sid, serial_params
                )

                if device:
                    state.upsert_modbus(device)
                    found_count += 1
                    log.info("  ✓ Slave ID %3d  [%.1f ms]", sid, device.response_time_ms or 0)

                pct = (idx + 1) / total * 100
                state.update_session(
                    self.session_id,
                    progress_pct=round(pct, 1),
                    found_devices=found_count,
                )
        finally:
            await loop.run_in_executor(None, client.close)
        return found_count

    def _probe_slave_shared(
        self,
        client,          # shared ModbusSerialClient (already connected)
        slave_id: int,
        serial_params: SerialParams,
    ) -> Optional[ModbusDevice]:
        """
        Attempt to read holding register 0 from *slave_id*.
        An exception reply counts as presence (see `_device_answered`).
        """
        try:
            t0 = time.monotonic()
            rr = client.read_holding_registers(0, count=1, device_id=slave_id)
            elapsed_ms = (time.monotonic() - t0) * 1000

            if _device_answered(rr):
                return ModbusDevice(
                    slave_id=slave_id,
                    protocol=Protocol.MODBUS_RTU,
                    serial_params=serial_params,
                    response_time_ms=round(elapsed_ms, 2),
                )
        except Exception:
            pass
        return None

    # =========================================================================
    # TCP
    # =========================================================================

    async def scan_tcp(self, req: "ModbusTCPScanRequest") -> None:
        log = self._log.getChild("tcp")
        state.update_session(self.session_id, status=ScanStatus.RUNNING, progress_pct=0.0)

        # Espandi CIDR subnet, range (es. 192.168.1.10-50) e singoli IP
        from scanners.ip_scanner import parse_target_ips
        expanded_hosts: list[str] = []
        for host_spec in req.hosts:
            h_clean = host_spec.strip()
            if not h_clean:
                continue
            ips = parse_target_ips(h_clean)
            if ips:
                expanded_hosts.extend(ips)
            else:
                expanded_hosts.append(h_clean)

        # Deduplica preservando l'ordine
        seen = set()
        deduped_hosts: list[str] = []
        for h in expanded_hosts:
            if h not in seen:
                seen.add(h)
                deduped_hosts.append(h)
        expanded_hosts = deduped_hosts

        target_ports = parse_modbus_tcp_ports(req.tcp_ports or getattr(req, "tcp_port", 502))
        port_desc = ", ".join(str(p) for p in target_ports)
        targets = [(h, p) for h in expanded_hosts for p in target_ports]
        total = len(targets)
        if total == 0:
            log.warning("Nessun host valido specificato per la scansione Modbus TCP.")
            state.finish_session(self.session_id, ScanStatus.COMPLETED)
            return
        log.info("═══ Modbus TCP scan START – %d target(s) across %d host(s) on port(s) %s ═══",
                 total, len(req.hosts), port_desc)

        sem = asyncio.Semaphore(N_TCP_WORKERS)
        found_count = 0
        done_count = 0

        async def _scan_one(host: str, port: int) -> list[ModbusDevice]:
            async with sem:
                loop = asyncio.get_event_loop()
                return await loop.run_in_executor(
                    None, self._probe_tcp_host, host, port, req.unit_ids
                )

        tasks = [asyncio.create_task(_scan_one(h, p)) for h, p in targets]
        pending = set(tasks)

        while pending:
            if self.is_aborted():
                for t in pending:
                    t.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                break

            done, pending = await asyncio.wait(
                pending, timeout=0.2, return_when=asyncio.FIRST_COMPLETED
            )
            for t in done:
                try:
                    devices = t.result()
                except Exception:
                    devices = []
                done_count += 1

                for device in devices:
                    state.upsert_modbus(device)
                    found_count += 1
                    log.info("  ✓ %s:%d  unit=%d  [%.1f ms]",
                             device.ip, device.tcp_port,
                             device.slave_id, device.response_time_ms or 0)

                state.update_session(
                    self.session_id,
                    progress_pct=round(done_count / total * 100, 1) if total > 0 else 100.0,
                    found_devices=found_count,
                )

        log.info("═══ TCP scan DONE – %d device(s) found ═══", found_count)
        state.finish_session(self.session_id, ScanStatus.COMPLETED)

    def _probe_tcp_host(
        self, host: str, port: int, unit_ids: list[int]
    ) -> list[ModbusDevice]:
        """Tutti gli Unit ID che rispondono: dietro un gateway sono apparati distinti."""
        found: list[ModbusDevice] = []
        try:
            from pymodbus.client import ModbusTcpClient
        except ImportError:
            return found

        client = ModbusTcpClient(host, port=port, timeout=settings.modbus_tcp_timeout)
        if not client.connect():
            return found

        try:
            for uid in unit_ids:
                if self.is_aborted():
                    break
                t0 = time.monotonic()
                try:
                    rr = client.read_holding_registers(0, count=1, device_id=uid)
                except Exception:
                    continue
                if _device_answered(rr):
                    found.append(ModbusDevice(
                        slave_id=uid,
                        protocol=Protocol.MODBUS_TCP,
                        ip=host,
                        tcp_port=port,
                        response_time_ms=round((time.monotonic() - t0) * 1000, 2),
                    ))
        finally:
            client.close()
        return found


# =========================================================================
# FC43 – Device Identification (MEI Read Device Identification)
# =========================================================================

async def read_device_identification(
    port: str,
    params: dict,
    slave_id: int,
) -> dict:
    """
    Standalone coroutine: send Modbus FC43/ME 0x0E (Read Device Identification)
    to a specific slave and return a dict with vendor/product/version strings.

    Supported read_device_id codes (MEI type 0x0E):
      01 = Basic    (VendorName, ProductCode, MajorMinorRevision)
      02 = Regular  (+ VendorURL, ProductName, ModelName)
      03 = Extended (+ all objects in stream)

    Falls back gracefully if the slave doesn't support FC43.
    """
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None, _fc43_blocking, port, params, slave_id
    )


def _fc43_blocking(port: str, params: dict, slave_id: int) -> dict:
    """Blocking FC43 probe – run in thread pool."""
    result: dict = {"slave_id": slave_id, "supported": False}
    try:
        from pymodbus.client import ModbusSerialClient
        from pymodbus.pdu.mei_message import ReadDeviceInformationRequest

        client = ModbusSerialClient(
            port=port,
            baudrate=params["baudrate"],
            parity=params.get("parity", "N"),
            stopbits=params.get("stopbits", 1),
            timeout=SLOW_TIMEOUT,
        )
        if not client.connect():
            return result
        try:
            # Try Basic level first (read_code=1)
            req = ReadDeviceInformationRequest(read_code=1, object_id=0, dev_id=slave_id)
            rr = client.execute(False, req)
            if rr and not rr.isError():
                result["supported"] = True
                info = rr.information  # dict {obj_id: bytes}
                _OBJ = {
                    0x00: "vendor_name",
                    0x01: "product_code",
                    0x02: "revision",
                    0x03: "vendor_url",
                    0x04: "product_name",
                    0x05: "model_name",
                    0x06: "user_application_name",
                }
                for obj_id, key in _OBJ.items():
                    if obj_id in info:
                        try:
                            result[key] = info[obj_id].decode("ascii", errors="replace").strip()
                        except Exception:
                            pass
        finally:
            client.close()
    except Exception as exc:
        result["error"] = str(exc)
    return result


# =========================================================================
# Smart Register Scan (Euristico Rapido)
# =========================================================================

async def smart_register_scan(
    slave_id: int,
    port: Optional[str] = None,
    baudrate: int = 9600,
    parity: str = "N",
    stopbits: int = 1,
    ip: Optional[str] = None,
    tcp_port: int = 502,
    scan_ranges: Optional[list[tuple[int, int]]] = None,
) -> dict[str, Any]:
    """
    Scansione euristica rapida dei registri Modbus (Holding FC03 e Input FC04).
    Isola i blocchi con registri attivi da quelli con eccezione 0x02 (Illegal Data Address).
    Restituisce i registri con valori dec, hex, int16 signed e float32.
    """
    from core.simulator import simulator
    if simulator.is_active:
        # In Demo Mode nessuna porta vera, come per letture e scritture rapide.
        registers = simulator.scan_modbus_registers(simulator.resolve_slave(slave_id, ip))
        return {
            "slave_id": slave_id,
            "endpoint": ip or port,
            "elapsed_ms": 0.0,
            "found_count": len(registers),
            "registers": registers,
        }

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None,
        _smart_register_scan_sync,
        slave_id,
        port,
        baudrate,
        parity,
        stopbits,
        ip,
        tcp_port,
        scan_ranges,
    )


def _smart_register_scan_sync(
    slave_id: int,
    port: Optional[str],
    baudrate: int,
    parity: str,
    stopbits: int,
    ip: Optional[str],
    tcp_port: int,
    scan_ranges: Optional[list[tuple[int, int]]],
) -> dict[str, Any]:
    import struct
    import time

    # Range tipici da ispezionare se non specificati
    ranges_to_test = scan_ranges or [(0, 50), (100, 140), (1000, 1030)]

    is_tcp = bool(ip)
    client = None
    try:
        if is_tcp:
            from pymodbus.client import ModbusTcpClient
            client = ModbusTcpClient(host=ip, port=tcp_port, timeout=0.35)
        else:
            from pymodbus.client import ModbusSerialClient
            client = ModbusSerialClient(
                port=port or DEFAULT_SERIAL_PORT,
                baudrate=baudrate,
                parity=parity,
                stopbits=stopbits,
                timeout=0.25,
            )

        if not client.connect():
            return {
                "slave_id": slave_id,
                "error": f"Impossibile connettersi all'endpoint ({ip or port})",
                "registers": [],
            }

        found_registers: list[dict[str, Any]] = []
        t0 = time.monotonic()

        # 1. Holding Registers (FC03)
        for start_addr, end_addr in ranges_to_test:
            block_size = 10
            curr = start_addr
            while curr <= end_addr:
                count = min(block_size, end_addr - curr + 1)
                try:
                    rr = client.read_holding_registers(curr, count=count, device_id=slave_id)
                    if rr and not rr.isError() and hasattr(rr, "registers"):
                        reg_vals = rr.registers
                        for i, val in enumerate(reg_vals):
                            addr = curr + i
                            s16 = struct.unpack(">h", struct.pack(">H", val))[0]
                            f32 = None
                            if i + 1 < len(reg_vals):
                                try:
                                    f32_val = struct.unpack(">f", struct.pack(">HH", val, reg_vals[i+1]))[0]
                                    if abs(f32_val) < 1e7 and abs(f32_val) > 1e-4:
                                        f32 = round(f32_val, 2)
                                    elif f32_val == 0.0:
                                        f32 = 0.0
                                except Exception:
                                    pass
                            found_registers.append({
                                "address": addr,
                                "type": "holding",
                                "raw_dec": val,
                                "raw_hex": f"0x{val:04X}",
                                "int16": s16,
                                "float32": f32,
                            })
                    else:
                        # Un'eccezione dice che almeno un registro del blocco non
                        # esiste, non che manchino tutti: si provano uno a uno. Se
                        # invece non risponde nessuno, insistere costa solo timeout.
                        if _device_answered(rr):
                            for single_addr in range(curr, curr + count):
                                try:
                                    srr = client.read_holding_registers(single_addr, count=1, device_id=slave_id)
                                    if srr and not srr.isError() and hasattr(srr, "registers"):
                                        val = srr.registers[0]
                                        s16 = struct.unpack(">h", struct.pack(">H", val))[0]
                                        found_registers.append({
                                            "address": single_addr,
                                            "type": "holding",
                                            "raw_dec": val,
                                            "raw_hex": f"0x{val:04X}",
                                            "int16": s16,
                                            "float32": None,
                                        })
                                except Exception:
                                    pass
                except Exception:
                    pass
                curr += count

        # 2. Input Registers (FC04) su range 0..30
        for single_addr in range(0, 20):
            try:
                rr = client.read_input_registers(single_addr, count=1, device_id=slave_id)
                if rr and not rr.isError() and hasattr(rr, "registers"):
                    val = rr.registers[0]
                    s16 = struct.unpack(">h", struct.pack(">H", val))[0]
                    found_registers.append({
                        "address": single_addr,
                        "type": "input",
                        "raw_dec": val,
                        "raw_hex": f"0x{val:04X}",
                        "int16": s16,
                        "float32": None,
                    })
            except Exception:
                pass

        elapsed = round((time.monotonic() - t0) * 1000, 1)

        # Aggiorna il dispositivo in AppState se presente
        with state._state_lock:
            for dev in state.modbus_devices.values():
                if is_tcp:
                    same = dev.ip == ip and dev.tcp_port == tcp_port
                else:
                    same = dev.serial_params is not None and dev.serial_params.port == (port or DEFAULT_SERIAL_PORT)
                if same and dev.slave_id == slave_id:
                    dev.registers = {("reg_" if r["type"] == "holding" else "input_") + str(r["address"]): r
                                     for r in found_registers}
                    break

        return {
            "slave_id": slave_id,
            "endpoint": ip if is_tcp else (port or DEFAULT_SERIAL_PORT),
            "elapsed_ms": elapsed,
            "found_count": len(found_registers),
            "registers": found_registers,
        }
    except Exception as exc:
        return {
            "slave_id": slave_id,
            "error": str(exc),
            "registers": [],
        }
    finally:
        if client:
            try:
                client.close()
            except Exception:
                pass
