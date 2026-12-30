"""
BHAM – Field Tools & Override Engine ("Banco Prova & Override")
===============================================================
Industrial operational tools for commissioning engineers:
1. Modbus Quick Commander:
   - Read FC01 (Coils), FC02 (Discrete Inputs), FC03 (Holding Registers), FC04 (Input Registers)
   - Force/Write FC05 (Single Coil), FC06 (Single Holding Register),
     FC15 (Multiple Coils), FC16 (Multiple Holding Registers)
   - Automatic decoding/encoding: Dec, Hex, Int16 (signed), UInt16, Float32 (Big-Endian & Word-Swapped)
2. BACnet Point Commander:
   - Override presentValue on output and value objects (analogOutput, binaryOutput, multiState, etc.)
   - Full Priority Array compliance (default Priority 8: Manual Operator)
   - Relinquish capability (writes NULL to release manual operator override)
   - Integrated with Virtual Plant Simulator for testing in Demo Mode
"""

from __future__ import annotations

import asyncio
import math
import struct
import time
import uuid
import weakref
from contextlib import asynccontextmanager, contextmanager
from typing import Any, AsyncIterator, Iterable, Iterator, Optional

from core import resource_guard
from core.audit_journal import audit_journal
from core.bacnet_objects import canonical_type, normalize_object, split_identifier
from core.logger import logger
from core.safe_mode import safe_mode
from core.simulator import simulator
from scanners.bacnet_client import parse_binary

log = logger.getChild("field_tools")


# ── Modbus Conversions & Decoders ─────────────────────────────────────────────

def _finite(value: float, digits: int) -> Optional[float]:
    """
    Valore pronto per la risposta JSON: None per NaN e infinito (il «dato non
    disponibile» di molti contatori) e cifre significative, non decimali, così
    che le misure piccole non diventino zero.
    """
    return float(f"{value:.{digits}g}") if math.isfinite(value) else None


def decode_modbus_value(registers: list[int]) -> dict[str, Any]:
    """
    Decodes a list of 16-bit registers into multiple technical representations:
    Dec, Hex, Int16, UInt16, Float32 (Big-Endian and Word-Swapped CDAB),
    UInt32 (BE & LE), Int32 (BE & LE), Float64 (BE), Int64.
    """
    if not registers:
        return {}

    first = registers[0] & 0xFFFF
    int16_val = first if first < 32768 else first - 65536
    result: dict[str, Any] = {
        "raw_dec": first,
        "raw_hex": f"0x{first:04X}",
        "uint16": first,
        "int16": int16_val,
        "float32_be": None,
        "float32_le": None,
        "uint32_be": None,
        "uint32_le": None,
        "int32_be": None,
        "int32_le": None,
        "float64_be": None,
        "int64": None,
    }

    if len(registers) >= 2:
        r0 = registers[0] & 0xFFFF
        r1 = registers[1] & 0xFFFF
        raw_be = struct.pack(">HH", r0, r1)
        raw_le = struct.pack(">HH", r1, r0)

        try:
            # Big-Endian (ABCD)
            result["float32_be"] = _finite(struct.unpack(">f", raw_be)[0], 7)
        except Exception:
            pass

        try:
            # Word-Swapped (CDAB)
            result["float32_le"] = _finite(struct.unpack(">f", raw_le)[0], 7)
        except Exception:
            pass

        try:
            result["uint32_be"] = struct.unpack(">I", raw_be)[0]
            result["uint32_le"] = struct.unpack(">I", raw_le)[0]
            result["int32_be"] = struct.unpack(">i", raw_be)[0]
            result["int32_le"] = struct.unpack(">i", raw_le)[0]
        except Exception:
            pass

    if len(registers) >= 4:
        r0 = registers[0] & 0xFFFF
        r1 = registers[1] & 0xFFFF
        r2 = registers[2] & 0xFFFF
        r3 = registers[3] & 0xFFFF
        raw_64 = struct.pack(">HHHH", r0, r1, r2, r3)
        try:
            result["float64_be"] = _finite(struct.unpack(">d", raw_64)[0], 15)
        except Exception:
            pass
        try:
            result["int64"] = struct.unpack(">q", raw_64)[0]
        except Exception:
            pass

    return result


#: Interi supportati in scrittura: formato struct, minimo, massimo.
_INT_TYPES = {
    "uint16": (">H", 0, 0xFFFF), "int16": (">h", -0x8000, 0x7FFF),
    "uint32": (">I", 0, 0xFFFFFFFF), "int32": (">i", -0x80000000, 0x7FFFFFFF),
    "int64": (">q", -(1 << 63), (1 << 63) - 1),
}
_FLOAT_TYPES = {"float32": ">f", "float64": ">d"}
_TYPE_ALIASES = {"float": "float32", "double": "float64", "coil": "bool"}


def encode_modbus_value(val: Any, data_type: str = "uint16") -> list[int]:
    """
    Encodes a user value (int, float, bool) into a list of 16-bit register values.
    Supported types: 'uint16', 'int16', 'uint32', 'int32', 'int64', 'float32',
    'float64', 'bool'; suffix '_be' (default) or '_le' / '_swapped' / '_cdab' for
    word-swapped 32-bit values.

    Solleva `ValueError` se il valore non è rappresentabile: troncarlo
    scriverebbe in campo un numero diverso da quello chiesto dall'operatore.
    """
    name = (data_type or "uint16").strip().lower()
    base, _, order = name.partition("_")
    base = _TYPE_ALIASES.get(base, base)
    swapped = order in ("le", "swapped", "cdab")
    if order and not swapped and order != "be" or swapped and not base.endswith("32"):
        raise ValueError(f"Tipo dato non supportato: {data_type!r}.")

    if base == "bool":
        return [int(parse_binary(val))]

    if base in _FLOAT_TYPES:
        try:
            number = float(val)
            packed = struct.pack(_FLOAT_TYPES[base], number)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{val!r} non è un valore {base} valido.") from None
        if not math.isfinite(number):
            raise ValueError(f"{val!r} non è un valore {base} valido.")
    elif base in _INT_TYPES:
        fmt, low, high = _INT_TYPES[base]
        try:
            integer = int(val)
            exact = isinstance(val, str) or integer == val
        except (TypeError, ValueError, OverflowError):
            exact = False
        if not exact:
            raise ValueError(f"{val!r} non è un numero intero.")
        if not low <= integer <= high:
            raise ValueError(f"{integer} è fuori dal campo {base} ({low}..{high}).")
        packed = struct.pack(fmt, integer)
    else:
        raise ValueError(f"Tipo dato non supportato: {data_type!r}.")

    words = list(struct.unpack(f">{len(packed) // 2}H", packed))
    return words[::-1] if swapped else words


def _plan_modbus_write(function_code: int, values: Optional[list[Any]], data_type: str) -> tuple[int, list[Any]]:
    """
    Function code e dati da trasmettere. Tutto ciò che è ambiguo o non
    rappresentabile viene rifiutato qui, prima di toccare registro manovre e bus.
    """
    if not values:
        raise ValueError("Specificare almeno un valore da scrivere.")
    if function_code in (5, 15):
        if function_code == 5 and len(values) > 1:
            raise ValueError("FC05 scrive una sola bobina: usare FC15 per più valori.")
        return function_code, [parse_binary(v) for v in values]
    if function_code in (6, 16):
        if function_code == 6 and len(values) > 1:
            raise ValueError("FC06 scrive un solo registro: usare FC16 per più valori.")
        registers = [word for v in values for word in encode_modbus_value(v, data_type)]
        return (16 if len(registers) > 1 else function_code), registers
    raise ValueError(f"Function code Modbus non supportato per scrittura: FC{function_code}.")


def _read_back(client: Any, function_code: int, address: int, count: int, slave_id: int) -> Optional[list[Any]]:
    """Rilegge quanto appena scritto; None se il dispositivo non lo consente."""
    read = client.read_coils if function_code in (5, 15) else client.read_holding_registers
    try:
        rr = read(address=address, count=count, device_id=slave_id)
        if rr.isError():
            return None
        return [bool(b) for b in rr.bits[:count]] if function_code in (5, 15) else list(rr.registers)
    except Exception as exc:
        log.debug("Rilettura dopo scrittura non riuscita: %s", exc)
        return None


# ── Accesso serializzato al bus ───────────────────────────────────────────────

SHARED_READER_PREFIX = resource_guard.SHARED_READER_PREFIX

_endpoint_locks: "weakref.WeakKeyDictionary[Any, dict[str, asyncio.Lock]]" = weakref.WeakKeyDictionary()


def _endpoint_lock(protocol: str, port: Optional[str], ip: Optional[str], tcp_port: int) -> asyncio.Lock:
    """Un solo dialogo alla volta per porta seriale o gateway TCP."""
    key = f"tcp:{ip}:{tcp_port}" if protocol.lower() == "tcp" and ip else resource_guard.serial_resource(port)
    locks = _endpoint_locks.setdefault(asyncio.get_running_loop(), {})
    return locks.setdefault(key, asyncio.Lock())


def _serial_port_busy(protocol: str, port: Optional[str]) -> Optional[str]:
    """Messaggio d'errore se una scansione detiene la porta seriale richiesta."""
    if protocol.lower() == "tcp" or not port:
        return None
    holder = resource_guard.claim_for(resource_guard.serial_resource(port))
    if holder is None or holder.session_id.startswith(SHARED_READER_PREFIX):
        return None
    return (f"Porta {port} in uso da «{holder.label}»: due master sullo stesso bus "
            "falserebbero entrambe le letture. Attendi il termine o arresta l'operazione.")


@asynccontextmanager
async def bus_access(protocol: str, port: Optional[str], ip: Optional[str] = None,
                     tcp_port: int = 502) -> AsyncIterator[Optional[str]]:
    """
    Riserva l'endpoint per un dialogo. Restituisce il motivo se la porta è di
    una scansione; altrimenti la rivendica, così che nel frattempo una scansione
    non possa partire sullo stesso bus.
    """
    port = (port or "").strip() or None
    async with _endpoint_lock(protocol, port, ip, tcp_port):
        # Controllo dopo l'attesa: nel frattempo può essere partita una scansione.
        busy = _serial_port_busy(protocol, port)
        if busy or protocol.lower() == "tcp" or not port:
            yield busy
            return
        resource = resource_guard.serial_resource(port)
        owner = f"{SHARED_READER_PREFIX}punto:{uuid.uuid4().hex}"
        # Se la porta è già di un registratore trend, resta sua.
        mine = resource_guard.claim_for(resource) is None
        if mine:
            resource_guard.acquire(resource, owner, "Lettura o comando puntuale")
        try:
            yield None
        finally:
            if mine:
                resource_guard.release_if_owner(resource, owner)


@contextmanager
def hold_ports(ports: Iterable[str], label: str) -> Iterator[None]:
    """
    Riserva le porte seriali per una serie di letture. Solleva
    `ResourceBusyError` se una è di una scansione; un lettore già attivo la condivide.
    """
    owner = f"{SHARED_READER_PREFIX}{uuid.uuid4().hex}"
    try:
        for resource in {resource_guard.serial_resource(p) for p in ports}:
            holder = resource_guard.claim_for(resource)
            if holder is None or not holder.session_id.startswith(SHARED_READER_PREFIX):
                resource_guard.acquire(resource, owner, label)
        yield
    finally:
        resource_guard.release_session(owner)


# ── Modbus Quick Commander Execution ──────────────────────────────────────────

async def modbus_quick_read(
    protocol: str = "rtu",
    port: Optional[str] = None,
    baudrate: int = 9600,
    parity: str = "N",
    stopbits: int = 1,
    ip: Optional[str] = None,
    tcp_port: int = 502,
    slave_id: int = 1,
    function_code: int = 3,
    address: int = 0,
    count: int = 1,
    timeout: float = 0.8,
) -> dict[str, Any]:
    """
    Reads registers or coils from a Modbus device (physical or simulated).
    FC 1: Read Coils
    FC 2: Read Discrete Inputs
    FC 3: Read Holding Registers
    FC 4: Read Input Registers
    """
    t0 = time.monotonic()
    count = max(1, min(count, 125))

    # Se il simulatore è attivo e l'indirizzo/porta corrisponde a un device virtuale
    if simulator.is_active:
        sim_slave = simulator.resolve_slave(slave_id, ip if protocol.lower() == "tcp" else None)
        values: list[Any] = []
        if function_code in (1, 2):
            for i in range(count):
                values.append(simulator.read_modbus_coil(sim_slave, address + i))
        else:
            for i in range(count):
                values.append(simulator.read_modbus_register(sim_slave, address + i))

        decoding = decode_modbus_value(values) if function_code in (3, 4) else {}
        elapsed = round((time.monotonic() - t0) * 1000, 1)
        regs = values if function_code in (3, 4) else []
        coils = values if function_code in (1, 2) else []
        return {
            "success": True,
            "status": "ok",
            "slave_id": slave_id,
            "function_code": function_code,
            "address": address,
            "count": count,
            "raw_values": values,
            "registers": regs,
            "coils": coils,
            "hex_values": [f"0x{v:04X}" for v in regs],
            "int16_values": [(v if v < 32768 else v - 65536) for v in regs],
            "float32_be": [decoding["float32_be"]] if decoding.get("float32_be") is not None else [],
            "float32_le": [decoding["float32_le"]] if decoding.get("float32_le") is not None else [],
            "decoding": decoding,
            "simulated": True,
            "elapsed_ms": elapsed,
            "error": None,
        }

    # pymodbus sincrono: eseguito sull'event loop fermava WebSocket e API per
    # tutta la durata del timeout, a ogni lettura.
    async with bus_access(protocol, port, ip, tcp_port) as busy:
        if busy:
            return {"success": False, "status": "busy", "error": busy, "elapsed_ms": 0.0}
        return await asyncio.to_thread(
            _modbus_read_blocking, protocol, port, baudrate, parity, stopbits,
            ip, tcp_port, slave_id, function_code, address, count, timeout,
        )


def _modbus_read_blocking(
    protocol: str, port: Optional[str], baudrate: int, parity: str, stopbits: int,
    ip: Optional[str], tcp_port: int, slave_id: int, function_code: int,
    address: int, count: int, timeout: float,
) -> dict[str, Any]:
    """Lettura Modbus su hardware reale. Bloccante: invocare da un thread."""
    t0 = time.monotonic()
    # Interrogazione hardware reale via pymodbus
    try:
        from pymodbus.client import ModbusSerialClient, ModbusTcpClient
    except ImportError:
        return {
            "success": False,
            "status": "error",
            "error": "Libreria pymodbus non installata.",
            "elapsed_ms": 0.0,
        }

    client = None
    try:
        if protocol.lower() == "tcp" and ip:
            client = ModbusTcpClient(host=ip, port=tcp_port, timeout=timeout)
        elif port:
            client = ModbusSerialClient(
                port=port,
                baudrate=baudrate,
                parity=parity.upper() if parity else "N",
                stopbits=stopbits,
                timeout=timeout,
            )
        else:
            return {
                "success": False,
                "status": "error",
                "error": "Specificare porta seriale (RTU) o indirizzo IP (TCP).",
                "elapsed_ms": 0.0,
            }

        if not client.connect():
            return {
                "success": False,
                "status": "error",
                "error": f"Impossibile stabilire la connessione con l'endpoint {port or ip}.",
                "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
            }

        rr = None
        if function_code == 1:
            rr = client.read_coils(address=address, count=count, device_id=slave_id)
        elif function_code == 2:
            rr = client.read_discrete_inputs(address=address, count=count, device_id=slave_id)
        elif function_code == 3:
            rr = client.read_holding_registers(address=address, count=count, device_id=slave_id)
        elif function_code == 4:
            rr = client.read_input_registers(address=address, count=count, device_id=slave_id)
        else:
            return {
                "success": False,
                "status": "error",
                "error": f"Function code Modbus non supportato per lettura: FC{function_code}.",
                "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
            }

        if rr.isError():
            return {
                "success": False,
                "status": "error",
                "error": f"Risposta di eccezione Modbus: {rr}",
                "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
            }

        # Il tipo di dato va scelto dal function code, non annusando gli
        # attributi della risposta: da pymodbus 3.16 ogni PDU di risposta
        # espone `bits` (vuoto per le risposte a registri), quindi il vecchio
        # `hasattr(rr, "bits")` restituiva silenziosamente una lista vuota per
        # tutte le letture di registri, dichiarando però l'operazione riuscita.
        if function_code in (1, 2):
            raw_vals = list(rr.bits)[:count]
        else:
            raw_vals = list(rr.registers)
        decoding = decode_modbus_value(raw_vals) if function_code in (3, 4) else {}
        regs = raw_vals if function_code in (3, 4) else []
        coils = raw_vals if function_code in (1, 2) else []

        return {
            "success": True,
            "status": "ok",
            "slave_id": slave_id,
            "function_code": function_code,
            "address": address,
            "count": count,
            "raw_values": raw_vals,
            "registers": regs,
            "coils": coils,
            "hex_values": [f"0x{v:04X}" for v in regs],
            "int16_values": [(v if v < 32768 else v - 65536) for v in regs],
            "float32_be": [decoding["float32_be"]] if decoding.get("float32_be") is not None else [],
            "float32_le": [decoding["float32_le"]] if decoding.get("float32_le") is not None else [],
            "decoding": decoding,
            "simulated": False,
            "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
            "error": None,
        }

    except Exception as exc:
        log.error("Errore durante la lettura Modbus Quick Commander: %s", exc)
        return {
            "success": False,
            "status": "error",
            "error": str(exc),
            "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
        }
    finally:
        if client:
            try:
                client.close()
            except Exception:
                pass


async def modbus_quick_write(
    protocol: str = "rtu",
    port: Optional[str] = None,
    baudrate: int = 9600,
    parity: str = "N",
    stopbits: int = 1,
    ip: Optional[str] = None,
    tcp_port: int = 502,
    slave_id: int = 1,
    function_code: int = 6,
    address: int = 0,
    values: Optional[list[Any]] = None,
    data_type: str = "uint16",
    timeout: float = 0.8,
) -> dict[str, Any]:
    """
    Scrive registri o coil (FC05/06/15/16) serializzando l'accesso all'endpoint
    con le letture in corso (Registratore Trend, prove di collaudo, Watch List).
    """
    args = (protocol, port, baudrate, parity, stopbits, ip, tcp_port, slave_id,
            function_code, address, values, data_type, timeout)
    if simulator.is_active:
        return _modbus_quick_write_unlocked(*args)
    async with bus_access(protocol, port, ip, tcp_port) as busy:
        if busy:
            return {"success": False, "status": "busy", "error": busy, "elapsed_ms": 0.0}
        # Come le letture: pymodbus sincrono non deve fermare l'event loop.
        return await asyncio.to_thread(_modbus_quick_write_unlocked, *args)


def _modbus_quick_write_unlocked(
    protocol: str = "rtu",
    port: Optional[str] = None,
    baudrate: int = 9600,
    parity: str = "N",
    stopbits: int = 1,
    ip: Optional[str] = None,
    tcp_port: int = 502,
    slave_id: int = 1,
    function_code: int = 6,
    address: int = 0,
    values: Optional[list[Any]] = None,
    data_type: str = "uint16",
    timeout: float = 0.8,
) -> dict[str, Any]:
    """
    Writes registers or coils to a Modbus device (physical or simulated).
    FC 5: Write Single Coil
    FC 6: Write Single Register
    FC 15: Write Multiple Coils
    FC 16: Write Multiple Holding Registers
    """
    t0 = time.monotonic()
    try:
        function_code, values = _plan_modbus_write(function_code, values, data_type)
    except ValueError as exc:
        return {"success": False, "status": "error", "error": str(exc), "elapsed_ms": 0.0}

    # Safe Mode Interlock
    # Un'unica istantanea: la finestra può scadere fra il controllo e la firma.
    interlock = safe_mode.get_status()
    if not simulator.is_active and not interlock["armed"]:
        return {
            "success": False,
            "status": "safe_mode_locked",
            "error": "Safe Mode Attivo: le manovre di forzatura su bus di campo sono bloccate. Sbloccare Safe Mode specificando Operatore e Commessa.",
            "elapsed_ms": 0.0,
        }

    operator = interlock["operator"] or ("simulator" if simulator.is_active else "field_technician")
    job_order = interlock["job_order"] or "N/A"
    target = {
        "protocol": protocol,
        "port": port,
        "ip": ip,
        "slave_id": slave_id,
        "function_code": function_code,
        "address": address,
        "count": len(values),
    }

    # Write-Ahead Log: registrazione INTENT prima della trasmissione fisica
    intent_id = audit_journal.record_intent(
        action=f"modbus_write_fc{function_code:02d}",
        protocol=f"modbus_{protocol.lower()}",
        target=target,
        value_requested=values,
        operator=operator,
        job_order=job_order,
    )

    # Se il simulatore è attivo
    if simulator.is_active:
        sim_slave = simulator.resolve_slave(slave_id, ip if protocol.lower() == "tcp" else None)
        if function_code == 5:
            simulator.write_modbus_coil(sim_slave, address, bool(values[0]))
        elif function_code == 15:
            for i, val in enumerate(values):
                simulator.write_modbus_coil(sim_slave, address + i, bool(val))
        elif function_code == 6:
            simulator.write_modbus_register(sim_slave, address, int(values[0]))
        elif function_code == 16:
            for i, val in enumerate(values):
                simulator.write_modbus_register(sim_slave, address + i, int(val))

        elapsed = round((time.monotonic() - t0) * 1000, 1)
        audit_journal.record_result(
            intent_id=intent_id,
            action=f"modbus_write_fc{function_code:02d}",
            protocol=f"modbus_{protocol.lower()}",
            target=target,
            status="success",
            value_requested=values,
            value_verified=values,
            operator=operator,
            job_order=job_order,
            elapsed_ms=elapsed,
        )
        return {
            "success": True,
            "status": "ok",
            "audit_id": intent_id,
            "slave_id": slave_id,
            "function_code": function_code,
            "address": address,
            "written_values": values,
            "registers_written": len(values),
            "simulated": True,
            "elapsed_ms": elapsed,
            "message": f"Scrittura FC{function_code:02d} completata su slave #{slave_id} (Simulatore).",
            "error": None,
        }

    # Interrogazione hardware reale via pymodbus
    try:
        from pymodbus.client import ModbusSerialClient, ModbusTcpClient
    except ImportError:
        err_msg = "Libreria pymodbus non installata."
        audit_journal.record_result(
            intent_id=intent_id,
            action=f"modbus_write_fc{function_code:02d}",
            protocol=f"modbus_{protocol.lower()}",
            target=target,
            status="error",
            value_requested=values,
            operator=operator,
            job_order=job_order,
            error=err_msg,
        )
        return {
            "success": False,
            "status": "error",
            "audit_id": intent_id,
            "error": err_msg,
            "elapsed_ms": 0.0,
        }

    client = None
    try:
        if protocol.lower() == "tcp" and ip:
            client = ModbusTcpClient(host=ip, port=tcp_port, timeout=timeout)
        elif port:
            client = ModbusSerialClient(
                port=port,
                baudrate=baudrate,
                parity=parity.upper() if parity else "N",
                stopbits=stopbits,
                timeout=timeout,
            )
        else:
            err_msg = "Specificare porta seriale (RTU) o indirizzo IP (TCP)."
            audit_journal.record_result(
                intent_id=intent_id,
                action=f"modbus_write_fc{function_code:02d}",
                protocol=f"modbus_{protocol.lower()}",
                target=target,
                status="error",
                value_requested=values,
                operator=operator,
                job_order=job_order,
                error=err_msg,
            )
            return {
                "success": False,
                "status": "error",
                "audit_id": intent_id,
                "error": err_msg,
                "elapsed_ms": 0.0,
            }

        if not client.connect():
            err_msg = f"Impossibile connettersi all'endpoint {port or ip}."
            audit_journal.record_result(
                intent_id=intent_id,
                action=f"modbus_write_fc{function_code:02d}",
                protocol=f"modbus_{protocol.lower()}",
                target=target,
                status="error",
                value_requested=values,
                operator=operator,
                job_order=job_order,
                elapsed_ms=round((time.monotonic() - t0) * 1000, 1),
                error=err_msg,
            )
            return {
                "success": False,
                "status": "error",
                "audit_id": intent_id,
                "error": err_msg,
                "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
            }

        if function_code == 5:
            wr = client.write_coil(address=address, value=values[0], device_id=slave_id)
        elif function_code == 6:
            wr = client.write_register(address=address, value=values[0], device_id=slave_id)
        elif function_code == 15:
            wr = client.write_coils(address=address, values=values, device_id=slave_id)
        else:
            wr = client.write_registers(address=address, values=values, device_id=slave_id)

        if wr.isError():
            err_msg = f"Eccezione Modbus durante la forzatura: {wr}"
            audit_journal.record_result(
                intent_id=intent_id,
                action=f"modbus_write_fc{function_code:02d}",
                protocol=f"modbus_{protocol.lower()}",
                target=target,
                status="error",
                value_requested=values,
                operator=operator,
                job_order=job_order,
                elapsed_ms=round((time.monotonic() - t0) * 1000, 1),
                error=err_msg,
            )
            return {
                "success": False,
                "status": "error",
                "audit_id": intent_id,
                "error": err_msg,
                "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
            }

        # Il Registro Manovre certifica il valore riletto dal dispositivo, non
        # quello richiesto: un regolatore può accettare la scrittura e limitarla.
        verified = _read_back(client, function_code, address, len(values), slave_id)
        if verified is None:
            outcome = "accettata; rilettura non disponibile"
        elif verified == values:
            outcome = "completata e verificata in rilettura"
        else:
            outcome = f"accettata, ma in rilettura il valore è {verified}"

        elapsed = round((time.monotonic() - t0) * 1000, 1)
        audit_journal.record_result(
            intent_id=intent_id,
            action=f"modbus_write_fc{function_code:02d}",
            protocol=f"modbus_{protocol.lower()}",
            target=target,
            status="success",
            value_requested=values,
            value_verified=verified,
            operator=operator,
            job_order=job_order,
            elapsed_ms=elapsed,
        )
        return {
            "success": True,
            "status": "ok",
            "audit_id": intent_id,
            "slave_id": slave_id,
            "function_code": function_code,
            "address": address,
            "written_values": values,
            "verified_values": verified,
            "registers_written": len(values),
            "simulated": False,
            "elapsed_ms": elapsed,
            "message": f"Forzatura FC{function_code:02d} su slave #{slave_id} {outcome}.",
            "error": None,
        }

    except Exception as exc:
        err_msg = str(exc)
        log.error("Errore durante la scrittura Modbus: %s", exc)
        audit_journal.record_result(
            intent_id=intent_id,
            action=f"modbus_write_fc{function_code:02d}",
            protocol=f"modbus_{protocol.lower()}",
            target=target,
            status="error",
            value_requested=values,
            operator=operator,
            job_order=job_order,
            elapsed_ms=round((time.monotonic() - t0) * 1000, 1),
            error=err_msg,
        )
        return {
            "success": False,
            "status": "error",
            "audit_id": intent_id,
            "error": err_msg,
            "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
        }
    finally:
        if client:
            try:
                client.close()
            except Exception:
                pass


# ── BACnet Point Commander Execution ──────────────────────────────────────────

async def bacnet_point_override(
    device_id: int,
    address: Optional[str] = None,
    object_type: str = "analogOutput",
    instance: int = 1,
    value: Any = None,
    priority: int = 8,
    relinquish: bool = False,
    timeout: float = 2.0,
) -> dict[str, Any]:
    """
    Overrides presentValue on a BACnet object with Priority Array support (default Priority 8).
    Supports Relinquish (relinquish=True or value=None) to release the override.
    """
    t0 = time.monotonic()
    priority = max(1, min(16, priority))
    is_relinquish = relinquish or (value is None)
    is_sim = simulator.is_active and (device_id in (1001, 1002))

    # Safe Mode Interlock
    interlock = safe_mode.get_status()
    if not is_sim and not interlock["armed"]:
        return {
            "success": False,
            "status": "safe_mode_locked",
            "error": "Safe Mode Attivo: le forzature BACnet su bus di campo sono bloccate. Sbloccare Safe Mode specificando Operatore e Commessa.",
            "elapsed_ms": 0.0,
        }

    operator = interlock["operator"] or ("simulator" if is_sim else "field_technician")
    job_order = interlock["job_order"] or "N/A"
    action_name = "bacnet_relinquish" if is_relinquish else "bacnet_override"
    target = {
        "device_id": device_id,
        "address": address or "auto",
        "object": f"{object_type}:{instance}",
        "priority": priority,
    }

    # Write-Ahead Log: registrazione INTENT prima della trasmissione
    intent_id = audit_journal.record_intent(
        action=action_name,
        protocol="bacnet_ip",
        target=target,
        value_requested=None if is_relinquish else value,
        operator=operator,
        job_order=job_order,
    )

    # Gestione device simulato in Demo Mode
    if is_sim:
        target_val = None if is_relinquish else value
        known = next((o for o in simulator.get_bacnet_objects(device_id)
                      if split_identifier(o["identifier"]) == (canonical_type(object_type), instance)), None)
        if known is None:
            err_msg = f"Oggetto {object_type}:{instance} non trovato su dispositivo simulato #{device_id}."
            audit_journal.record_result(
                intent_id=intent_id, action=action_name, protocol="bacnet_ip", target=target, status="error",
                value_requested=target_val, operator=operator, job_order=job_order, error=err_msg,
            )
            return {"success": False, "status": "error", "audit_id": intent_id, "device_id": device_id,
                    "error": err_msg, "simulated": True, "elapsed_ms": 0.0}
        simulator.override_bacnet_point(device_id, known["identifier"].split(":")[0], instance, target_val, priority)
        elapsed = round((time.monotonic() - t0) * 1000, 1)
        action_desc = f"Relinquish (rilascio priorità {priority})" if is_relinquish else f"Forzatura a {value} (priorità {priority})"
        audit_journal.record_result(
            intent_id=intent_id,
            action=action_name,
            protocol="bacnet_ip",
            target=target,
            status="success",
            value_requested=None if is_relinquish else value,
            value_verified=target_val,
            operator=operator,
            job_order=job_order,
            elapsed_ms=elapsed,
        )
        return {
            "success": True,
            "status": "ok",
            "audit_id": intent_id,
            "device_id": device_id,
            "object_identifier": f"{object_type}:{instance}",
            "object_type": object_type,
            "instance": instance,
            "value": str(target_val) if target_val is not None else None,
            "written_value": target_val,
            "priority": priority,
            "relinquish": is_relinquish,
            "relinquished": is_relinquish,
            "simulated": True,
            "elapsed_ms": elapsed,
            "message": f"BACnet {action_desc} completata su {object_type}:{instance} (Simulatore).",
            "error": None,
        }

    # Interrogazione su rete BACnet/IP reale
    try:
        import bacpypes3  # noqa: F401
        from scanners.bacnet_client import bacnet_client
    except ImportError:
        err_msg = "Libreria bacpypes3 non installata."
        audit_journal.record_result(
            intent_id=intent_id,
            action=action_name,
            protocol="bacnet_ip",
            target=target,
            status="error",
            value_requested=None if is_relinquish else value,
            operator=operator,
            job_order=job_order,
            error=err_msg,
        )
        return {
            "success": False,
            "status": "error",
            "audit_id": intent_id,
            "error": err_msg,
            "elapsed_ms": 0.0,
        }

    # Recupera indirizzo se non fornito
    target_addr = address
    if not target_addr:
        from data.state import state
        dev = state.bacnet_devices.get(device_id)
        if dev and dev.address:
            target_addr = dev.address

    if not target_addr:
        err_msg = f"Indirizzo di rete non disponibile per il device {device_id}."
        audit_journal.record_result(
            intent_id=intent_id,
            action=action_name,
            protocol="bacnet_ip",
            target=target,
            status="error",
            value_requested=None if is_relinquish else value,
            operator=operator,
            job_order=job_order,
            error=err_msg,
        )
        return {
            "success": False,
            "status": "error",
            "audit_id": intent_id,
            "error": err_msg,
            "elapsed_ms": 0.0,
        }

    try:
        # Un rifiuto del dispositivo solleva BACnetError e finisce nel ramo
        # d'errore: il Registro Manovre non deve certificare come riuscita una
        # forzatura mai avvenuta.
        async with bacnet_client(target_addr) as client:
            await client.write_present_value(
                target_addr, object_type, instance,
                None if is_relinquish else value,
                priority=priority, timeout=timeout,
            )
            # Con una priorità superiore attiva la scrittura è accettata ma il
            # punto non si muove: si registra ciò che il dispositivo dichiara.
            try:
                verified = await client.read_present_value(target_addr, object_type, instance, timeout=timeout)
                if not isinstance(verified, (bool, int, float, str)):
                    verified = str(verified)
            except Exception as exc:
                log.debug("Rilettura dopo forzatura non riuscita: %s", exc)
                verified = None

        elapsed = round((time.monotonic() - t0) * 1000, 1)
        action_desc = f"Relinquish priorità {priority}" if is_relinquish else f"Forzatura a '{value}' (priorità {priority})"
        audit_journal.record_result(
            intent_id=intent_id,
            action=action_name,
            protocol="bacnet_ip",
            target=target,
            status="success",
            value_requested=None if is_relinquish else value,
            value_verified=verified,
            operator=operator,
            job_order=job_order,
            elapsed_ms=elapsed,
        )
        return {
            "success": True,
            "status": "ok",
            "audit_id": intent_id,
            "device_id": device_id,
            "object_identifier": f"{object_type}:{instance}",
            "object_type": object_type,
            "instance": instance,
            "value": None if is_relinquish else str(value),
            "written_value": None if is_relinquish else value,
            "priority": priority,
            "relinquish": is_relinquish,
            "relinquished": is_relinquish,
            "simulated": False,
            "elapsed_ms": elapsed,
            "verified_value": verified,
            "message": f"Comando BACnet {action_desc} accettato da {target_addr}; "
                       + (f"valore attuale: {verified}." if verified is not None else "rilettura non disponibile."),
            "error": None,
        }

    except Exception as exc:
        err_msg = str(exc)
        log.error("Errore durante l'override BACnet: %s", exc)
        audit_journal.record_result(
            intent_id=intent_id,
            action=action_name,
            protocol="bacnet_ip",
            target=target,
            status="error",
            value_requested=None if is_relinquish else value,
            operator=operator,
            job_order=job_order,
            elapsed_ms=round((time.monotonic() - t0) * 1000, 1),
            error=err_msg,
        )
        return {
            "success": False,
            "status": "error",
            "audit_id": intent_id,
            "error": err_msg,
            "elapsed_ms": round((time.monotonic() - t0) * 1000, 1),
        }


async def bacnet_point_read(
    device_id: int,
    address: Optional[str] = None,
    object_type: str = "analogInput",
    instance: int = 1,
    timeout: float = 2.0,
) -> dict[str, Any]:
    """
    Reads presentValue and units from a BACnet object.
    Supports Virtual Plant Simulator in Demo Mode and real BACnet/IP devices via bacpypes3.
    """
    t0 = time.monotonic()
    is_sim = simulator.is_active and (device_id in (1001, 1002))

    if is_sim:
        objs = simulator.get_bacnet_objects(device_id)
        target_obj = None
        for o in objs:
            norm = normalize_object(o)
            if norm["type"] == canonical_type(object_type) and norm["instance"] == instance:
                target_obj = o
                break

        elapsed = round((time.monotonic() - t0) * 1000, 1)
        if target_obj:
            return {
                "success": True,
                "status": "ok",
                "device_id": device_id,
                "object_identifier": f"{object_type}:{instance}",
                "object_type": object_type,
                "instance": instance,
                "value": str(target_obj.get("present_value", "")),
                "units": target_obj.get("units", ""),
                "simulated": True,
                "elapsed_ms": elapsed,
                "error": None,
            }
        else:
            return {
                "success": False,
                "status": "error",
                "device_id": device_id,
                "object_identifier": f"{object_type}:{instance}",
                "object_type": object_type,
                "instance": instance,
                "value": None,
                "units": "",
                "simulated": True,
                "elapsed_ms": elapsed,
                "error": f"Oggetto {object_type}:{instance} non trovato su dispositivo simulato #{device_id}.",
            }

    # Reale BACnet/IP
    try:
        import bacpypes3  # noqa: F401
        from scanners.bacnet import unit_label
        from scanners.bacnet_client import BACnetError, bacnet_client
    except ImportError:
        return {
            "success": False,
            "status": "error",
            "device_id": device_id,
            "object_identifier": f"{object_type}:{instance}",
            "object_type": object_type,
            "instance": instance,
            "value": None,
            "units": "",
            "simulated": False,
            "elapsed_ms": 0.0,
            "error": "Libreria bacpypes3 non installata.",
        }

    target_addr = address
    if not target_addr:
        from data.state import state
        dev = state.bacnet_devices.get(device_id)
        if dev and dev.address:
            target_addr = dev.address

    if not target_addr:
        return {
            "success": False,
            "status": "error",
            "device_id": device_id,
            "object_identifier": f"{object_type}:{instance}",
            "object_type": object_type,
            "instance": instance,
            "value": None,
            "units": "",
            "simulated": False,
            "elapsed_ms": 0.0,
            "error": f"Indirizzo di rete non disponibile per il device {device_id}.",
        }

    try:
        async with bacnet_client(target_addr) as client:
            val = await client.read_present_value(target_addr, object_type, instance, timeout=timeout)
            units = ""
            if "analog" in object_type.lower():
                try:
                    units = unit_label(await client.read(
                        target_addr, object_type, instance, "units", timeout=min(0.5, timeout)))
                except BACnetError:
                    pass

        elapsed = round((time.monotonic() - t0) * 1000, 1)
        return {
            "success": True,
            "status": "ok",
            "device_id": device_id,
            "object_identifier": f"{object_type}:{instance}",
            "object_type": object_type,
            "instance": instance,
            "value": str(val) if val is not None else None,
            "units": units,
            "simulated": False,
            "elapsed_ms": elapsed,
            "error": None,
        }
    except Exception as exc:
        elapsed = round((time.monotonic() - t0) * 1000, 1)
        return {
            "success": False,
            "status": "error",
            "device_id": device_id,
            "object_identifier": f"{object_type}:{instance}",
            "object_type": object_type,
            "instance": instance,
            "value": None,
            "units": "",
            "simulated": False,
            "elapsed_ms": elapsed,
            "error": str(exc),
        }


# ── Modbus Stress Test & Bus Latency Benchmark ────────────────────────────────

async def modbus_benchmark(
    protocol: str = "rtu",
    port: Optional[str] = None,
    baudrate: int = 9600,
    parity: str = "N",
    stopbits: int = 1,
    ip: Optional[str] = None,
    tcp_port: int = 502,
    slave_id: int = 1,
    address: int = 0,
    count: int = 1,
    iterations: int = 20,
    timeout: float = 0.5,
) -> dict[str, Any]:
    """
    Esegue un benchmark e stress-test di comunicazione su un nodo Modbus (RTU o TCP).
    Invia 'iterations' frame di lettura consecutivi (FC03/FC04), misura latenza al ms di ciascun pacchetto,
    calcola Min, Max, Media, Jitter (deviazione standard) e Frame Error Rate (FER %).
    Formula un verdetto ingegneristico sulla qualità fisica della linea/bus.
    """
    iterations = max(5, min(int(iterations or 20), 100))
    latencies: list[float] = []
    errors: list[str] = []
    success_count = 0
    fail_count = 0
    blocked = ""

    t_start = time.monotonic()

    for i in range(iterations):
        res = await modbus_quick_read(
            protocol=protocol,
            port=port,
            baudrate=baudrate,
            parity=parity,
            stopbits=stopbits,
            ip=ip,
            tcp_port=tcp_port,
            slave_id=slave_id,
            function_code=3,
            address=address,
            count=count,
            timeout=timeout,
        )
        if res.get("success"):
            success_count += 1
            latencies.append(float(res.get("elapsed_ms", 0.0)))
        else:
            if res.get("status") == "busy":
                blocked = res["error"]
                break
            fail_count += 1
            err = res.get("error") or "Timeout / Eccezione"
            if err not in errors:
                errors.append(err)
        # Breve pausa per evitare saturazione buffer su RTU lenta
        await asyncio.sleep(0.01)

    total_elapsed = round((time.monotonic() - t_start) * 1000, 1)

    # Calcolo metriche statistiche
    fer_pct = round((fail_count / iterations) * 100.0, 1)

    if latencies:
        min_lat = round(min(latencies), 1)
        max_lat = round(max(latencies), 1)
        avg_lat = round(sum(latencies) / len(latencies), 1)
        variance = sum((x - avg_lat) ** 2 for x in latencies) / len(latencies)
        jitter = round(variance ** 0.5, 1)
    else:
        min_lat = max_lat = avg_lat = jitter = 0.0

    # Un'eccezione Modbus è una risposta: il cavo funziona, è la richiesta a non
    # piacere al dispositivo. Lo stesso vale per una porta che non si apre.
    refused = next((e for e in errors if e.startswith(("Risposta di eccezione Modbus: ExceptionResponse",
                                                       "Impossibile stabilire", "Specificare", "Libreria"))), "")
    if not success_count and (blocked or refused):
        errors = errors or [blocked]
        return {
            "success": False, "protocol": protocol.lower(),
            "target": {"port": port, "ip": ip, "slave_id": slave_id, "baudrate": baudrate, "iterations": iterations},
            "iterations": iterations, "success_count": 0, "fail_count": fail_count, "packet_error_rate_pct": 0.0,
            "min_latency_ms": 0.0, "max_latency_ms": 0.0, "avg_latency_ms": 0.0, "jitter_ms": 0.0,
            "rating": "NOT_EXECUTED", "rating_label": "NON ESEGUITO",
            "diagnosis": f"Nessun giudizio sulla linea: {blocked or refused}",
            "latencies": [], "errors": errors, "total_elapsed_ms": total_elapsed,
        }

    # Diagnosi e Verdetto Ingegneristico
    if fer_pct == 0.0:
        if avg_lat < 80.0 and jitter < 15.0:
            rating = "EXCELLENT"
            rating_it = "ECCELLENTE"
            diagnosis = "Bus ottimale: nessuna perdita di frame, latenza minima e jitter trascurabile."
        elif avg_lat < 180.0:
            rating = "GOOD"
            rating_it = "BUONO"
            diagnosis = "Comunicazione stabile e affidabile con tempi di risposta nella norma industriale."
        else:
            rating = "DEGRADED"
            rating_it = "DEGRADATO"
            diagnosis = "Nessun errore di frame ma latenza media elevata (>180ms): verificare lunghezza cavo o carico dello slave."
    elif fer_pct <= 5.0:
        rating = "DEGRADED"
        rating_it = "DEGRADATO"
        diagnosis = f"Perdita sporadica di pacchetti (FER {fer_pct}%): possibili disturbi EMI, terminazione 120Ω mancante o timeout troppo stretto."
    else:
        rating = "CRITICAL"
        rating_it = "CRITICO"
        diagnosis = f"Qualità del bus critica (FER {fer_pct}%): frequenti timeout o scarti CRC. Verificare cablaggio A/B, schermatura, o conflitto indirizzi ID {slave_id}."

    return {
        "success": True,
        "protocol": protocol.lower(),
        "target": {
            "port": port,
            "ip": ip,
            "slave_id": slave_id,
            "baudrate": baudrate,
            "iterations": iterations,
        },
        "iterations": iterations,
        "success_count": success_count,
        "fail_count": fail_count,
        "packet_error_rate_pct": fer_pct,
        "min_latency_ms": min_lat,
        "max_latency_ms": max_lat,
        "avg_latency_ms": avg_lat,
        "jitter_ms": jitter,
        "rating": rating,
        "rating_label": rating_it,
        "diagnosis": diagnosis,
        "latencies": latencies,
        "errors": errors,
        "total_elapsed_ms": total_elapsed,
    }

