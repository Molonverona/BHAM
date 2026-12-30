"""
BHAM – Client BACnet/IP per letture e scritture puntuali.

Unico punto in cui l'applicazione apre uno stack bacpypes3 per interrogare un
dispositivo già noto. Tre regole, ognuna nata da un difetto reale:

1. **Il bind segue la rotta verso il dispositivo.** Un socket legato a
   127.0.0.1 non può raggiungere la LAN: funziona solo nei test.
2. **Porta sorgente effimera.** Le richieste confermate sono unicast e la
   risposta torna alla porta sorgente, quindi non serve contendere la 47808 al
   discovery o a un altro BMS sulla stessa macchina.
3. **Un errore BACnet è un'eccezione.** bacpypes3 *restituisce* gli Error /
   Reject / Abort invece di sollevarli: trattarli come valori significa
   mostrare "unknown-object" come misura, o certificare come riuscita una
   scrittura che il dispositivo ha rifiutato.
"""

from __future__ import annotations

import asyncio
import math
import re
import socket
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Optional

from core.bacnet_objects import canonical_type
from data.state import state

_IPV4 = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})")

#: Istanza dichiarata dal client BHAM, nella fascia già usata dalle sonde.
CLIENT_INSTANCE = 9995


class BACnetError(RuntimeError):
    """Il dispositivo ha risposto con Error, Reject o Abort."""


class BACnetTimeout(BACnetError):
    """Il dispositivo non ha risposto entro il tempo concesso."""


def local_ip_for(target: Optional[str]) -> str:
    """Indirizzo locale da cui si raggiunge `target` (o l'IP di scansione)."""
    match = _IPV4.search(target or "")
    if match:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                # connect() su UDP non trasmette nulla: interroga la rotta.
                probe.connect((match.group(1), 47808))
                return probe.getsockname()[0]
        except OSError:
            pass
    cfg = state.session_config
    if cfg and cfg.scan_ip and cfg.scan_ip != "0.0.0.0":
        return cfg.scan_ip
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))
            return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class BACnetClient:
    """Letture e scritture su uno stack già aperto. Usare `bacnet_client()`."""

    def __init__(self, app: Any) -> None:
        self._app = app

    async def read(
        self, address: str, object_type: str, instance: int, prop: str,
        *, index: Optional[int] = None, timeout: float = 2.0,
    ) -> Any:
        """Legge una proprietà. Solleva `BACnetError` se il dispositivo rifiuta."""
        from bacpypes3.apdu import ErrorRejectAbortNack
        from bacpypes3.pdu import Address
        from bacpypes3.primitivedata import ObjectIdentifier

        obj_id = ObjectIdentifier(f"{canonical_type(object_type)},{int(instance)}")
        try:
            value = await asyncio.wait_for(
                self._app.read_property(Address(address), obj_id, prop, index),
                timeout=timeout,
            )
        except asyncio.TimeoutError as exc:
            raise BACnetTimeout(f"Nessuna risposta da {address} entro {timeout:g}s.") from exc
        except ErrorRejectAbortNack as exc:
            raise BACnetError(f"{address} {obj_id} {prop}: {exc}") from exc
        if isinstance(value, ErrorRejectAbortNack):
            raise BACnetError(f"{address} {obj_id} {prop}: {value}")
        if isinstance(value, str) and value in ("-no object class-", "-no property type-"):
            raise BACnetError(f"{address} {obj_id} {prop}: proprietà non interpretabile.")
        return value

    async def read_present_value(
        self, address: str, object_type: str, instance: int, *, timeout: float = 2.0,
    ) -> Any:
        return await self.read(address, object_type, instance, "present-value", timeout=timeout)

    async def write_present_value(
        self, address: str, object_type: str, instance: int, value: Any,
        *, priority: int = 8, timeout: float = 2.0,
    ) -> None:
        """
        Scrive il presentValue alla priorità indicata; `value=None` rilascia.
        Solleva `BACnetError` se il dispositivo rifiuta la scrittura.
        """
        from bacpypes3.apdu import ErrorRejectAbortNack
        from bacpypes3.pdu import Address
        from bacpypes3.primitivedata import Null, ObjectIdentifier

        if not 1 <= int(priority) <= 16:
            raise ValueError(f"Priorità BACnet non valida: {priority} (1..16).")
        otype = canonical_type(object_type)
        obj_id = ObjectIdentifier(f"{otype},{int(instance)}")
        typed = Null(()) if value is None else encode_present_value(otype, value)
        try:
            result = await asyncio.wait_for(
                self._app.write_property(
                    Address(address), obj_id, "present-value", typed, priority=priority,
                ),
                timeout=timeout,
            )
        except asyncio.TimeoutError as exc:
            raise BACnetTimeout(f"Nessuna conferma da {address} entro {timeout:g}s.") from exc
        except ErrorRejectAbortNack as exc:
            raise BACnetError(f"Scrittura rifiutata da {address}: {exc}") from exc
        if isinstance(result, ErrorRejectAbortNack):
            raise BACnetError(f"Scrittura rifiutata da {address}: {result}")


_TRUE = frozenset({"1", "true", "active", "on", "yes", "attivo"})
_FALSE = frozenset({"0", "false", "inactive", "off", "no", "inattivo"})


def parse_binary(value: Any) -> bool:
    """
    Interpreta un comando binario. Un testo non riconosciuto è un errore, mai un
    default: `bool("inactive")` vale True e avrebbe acceso ciò che l'operatore
    chiedeva di spegnere.
    """
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE or text == "1.0":
        return True
    if text in _FALSE or text == "0.0":
        return False
    raise ValueError(f"Valore binario non riconosciuto: {value!r} (usare active/inactive).")


def encode_present_value(object_type: str, value: Any) -> Any:
    """Converte il valore dell'operatore nel tipo primitivo atteso dall'oggetto."""
    from bacpypes3.basetypes import BinaryPV
    from bacpypes3.primitivedata import CharacterString, Real, Unsigned

    otype = canonical_type(object_type)
    if otype.startswith("binary-"):
        return BinaryPV("active" if parse_binary(value) else "inactive")
    if otype.startswith("analog-"):
        number = float(value)
        if isinstance(value, bool) or not math.isfinite(number):
            raise ValueError(f"Valore analogico non valido: {value!r}.")
        return Real(number)
    if otype.startswith("multi-state-"):
        number = float(value)
        # Troncare 2,9 a 2 comanderebbe una modalità diversa da quella chiesta.
        if isinstance(value, bool) or not number.is_integer() or number < 1:
            raise ValueError(f"Stato multi-state non valido: {value!r} (interi da 1).")
        return Unsigned(int(number))
    return CharacterString(str(value))


@asynccontextmanager
async def bacnet_client(target: Optional[str] = None) -> AsyncIterator[BACnetClient]:
    """Apre uno stack BACnet/IP verso `target` e lo chiude all'uscita."""
    from bacpypes3.ipv4.app import NormalApplication
    from bacpypes3.local.device import DeviceObject
    from bacpypes3.pdu import IPv4Address
    from bacpypes3.primitivedata import ObjectIdentifier

    host = local_ip_for(target)
    prefix = 8 if host.startswith("127.") else 24
    app = None
    try:
        app = NormalApplication(
            DeviceObject(
                objectIdentifier=ObjectIdentifier(f"device,{CLIENT_INSTANCE}"),
                objectName="BHAM-client",
                vendorIdentifier=999,
            ),
            IPv4Address(f"{host}/{prefix}:0"),
        )
        tasks = getattr(app.normal.server, "_transport_tasks", None)
        if tasks:
            await asyncio.gather(*tasks)
        yield BACnetClient(app)
    finally:
        if app is not None:
            try:
                app.close()
                # La chiusura del transport è completata al giro successivo.
                await asyncio.sleep(0)
            except Exception:
                pass
