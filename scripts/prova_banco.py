#!/usr/bin/env python3
"""
BHAM – Prova su banco con dispositivi reali, in sola lettura.

Da eseguire prima di una release, con BHAM chiuso e valori noti sul banco:

    python scripts/prova_banco.py --rtu COM3 --baud 19200 --parity E --slave 1 --registro 100 --atteso 215
    python scripts/prova_banco.py --tcp 192.168.1.50 --slave 1 --registro 0 --tipo float32
    python scripts/prova_banco.py --bacnet 192.168.1.100 --device 1001 --oggetto analog-input:1

Ripete la lettura e controlla errori, latenza e valore atteso. Interroga solo il
dispositivo indicato e non scrive mai. Esce con 0 se la prova è superata.
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scanners.point_reader import PointSpec, read_point  # noqa: E402


def build_spec(args: argparse.Namespace) -> PointSpec:
    if args.bacnet:
        kind, _, instance = args.oggetto.partition(":")
        return PointSpec(label="banco", protocol="bacnet", device_address=args.bacnet, device_id=args.device,
                         object_type=kind, instance=int(instance))
    common = {"label": "banco", "slave_id": args.slave, "address": args.registro,
              "register_type": args.area, "data_type": args.tipo}
    if args.tcp:
        return PointSpec(protocol="modbus_tcp", ip=args.tcp, tcp_port=args.porta_tcp, **common)
    return PointSpec(protocol="modbus_rtu", port=args.rtu, baudrate=args.baud, parity=args.parity,
                     stopbits=args.stop, **common)


async def run(args: argparse.Namespace) -> int:
    spec = build_spec(args)
    values, times, errors = [], [], []
    for _ in range(args.letture):
        reading = await read_point(spec, timeout=args.timeout)
        if reading.ok:
            values.append(reading.value)
            times.append(reading.elapsed_ms)
        else:
            errors.append(reading.error or "errore senza dettaglio")
    print(f"{spec.endpoint} – {spec.reference}")
    print(f"  letture riuscite: {len(values)}/{args.letture}")
    if values:
        print(f"  valori: da {min(values)} a {max(values)}")
        print(f"  latenza: mediana {statistics.median(times):.0f} ms, massima {max(times):.0f} ms")
    for error in dict.fromkeys(errors):
        print(f"  errore ({errors.count(error)}x): {error}")
    wrong = args.atteso is not None and any(abs(v - args.atteso) > args.tolleranza for v in values)
    if wrong:
        print(f"  valore diverso da quello atteso ({args.atteso} ± {args.tolleranza})")
    passed = not errors and not wrong
    print("ESITO: " + ("SUPERATA" if passed else "NON SUPERATA"))
    return 0 if passed else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Prova su banco con dispositivi reali, in sola lettura.")
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--rtu", metavar="PORTA", help="porta seriale, es. COM3")
    target.add_argument("--tcp", metavar="IP", help="dispositivo o gateway Modbus TCP")
    target.add_argument("--bacnet", metavar="IP", help="dispositivo BACnet/IP")
    p.add_argument("--baud", type=int, default=9600)
    p.add_argument("--parity", choices=("N", "E", "O"), default="N")
    p.add_argument("--stop", type=int, choices=(1, 2), default=1)
    p.add_argument("--porta-tcp", type=int, default=502)
    p.add_argument("--slave", type=int, default=1)
    p.add_argument("--registro", type=int, default=0)
    p.add_argument("--area", choices=("holding", "input", "coil", "discrete"), default="holding")
    p.add_argument("--tipo", default="uint16", help="uint16, int16, float32, …")
    p.add_argument("--device", type=int, help="Device ID BACnet")
    p.add_argument("--oggetto", default="analog-input:1", help="tipo:istanza BACnet")
    p.add_argument("--letture", type=int, default=50)
    p.add_argument("--timeout", type=float, default=1.5)
    p.add_argument("--atteso", type=float, help="valore noto impostato sul banco")
    p.add_argument("--tolleranza", type=float, default=0.0)
    return asyncio.run(run(p.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
