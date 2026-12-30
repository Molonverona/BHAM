"""
BHAM – BMS & SCADA Tag Exporter
===============================
Esporta le liste punti e tag ingegnerizzati d'impianto (Modbus RTU/TCP, BACnet/IP)
nei formati standard compatibili con i principali supervisori di mercato:
1. Standard SCADA CSV (Ignition, Desigo CC, EcoStruxure, Movicon, WinCC)
2. Tridium Niagara 4 CSV (Modbus Async Network / Point Discovery CSV)
3. JSON Tag Dictionary (Node-RED, Edge Gateway, REST/MQTT bridges)
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from typing import Any

from core.bacnet_objects import normalize_objects
from core.config import settings
from data.maps_manager import maps_manager, register_count
from data.state import state


def _normalize_reg_type(rtype: str) -> tuple[str, str, str]:
    """
    Ritorna (niagara_reg_type, niagara_data_type, read_write)
    per Niagara 4 e SCADA.
    """
    r = (rtype or "holding").lower()
    if r in ("holding", "holding_register", "hr"):
        return "Holding", "Numeric", "RW"
    if r in ("input", "input_register", "ir"):
        return "Input", "Numeric", "RO"
    if r in ("coil", "coils", "c"):
        return "Coil", "Boolean", "RW"
    if r in ("discrete", "discrete_input", "di"):
        return "DiscreteInput", "Boolean", "RO"
    return "Holding", "Numeric", "RO"


def export_scada_tags(format_type: str = "standard_csv") -> tuple[str, str, str]:
    """
    Genera il file dei tag d'impianto.
    Restituisce: (content_string, media_type, filename)
    Formati supportati: 'standard_csv', 'niagara_csv', 'json'.
    """
    fmt = (format_type or "standard_csv").lower()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    # 1. Raccoglie i punti Modbus
    points: list[dict[str, Any]] = []
    all_maps = maps_manager.get_all_maps()

    # Una mappa senza linea vale per il primo dispositivo con quell'ID che non ne
    # abbia una propria. Gli omonimi su altri canali restano da esportare a parte.
    mapped: set[str] = set()
    devices = list(state.modbus_devices.items())

    # Mappe registrate in MapsManager
    for map_key, entries in all_maps.items():
        if not entries:
            continue
        slave_id = entries[0].slave_id
        dev_label = f"Slave_{slave_id}"
        dev_desc = ""
        # Cerca nei dispositivi scoperti per arricchire il nome
        for k, dev in devices:
            if k == map_key or (map_key == slave_id and dev.slave_id == slave_id and k not in all_maps):
                mapped.add(k)
                if dev.product_name or dev.vendor_name:
                    dev_label = f"{dev.vendor_name or ''} {dev.product_name or ''} (ID {slave_id})".strip()
                dev_desc = dev.device_description or ""
                break

        for e in entries:
            tag_name = e.label or f"DEV{slave_id}_R{e.register}"
            niag_reg, niag_type, rw = _normalize_reg_type(e.register_type)
            if e.access in ("ro", "rw"):
                rw = e.access.upper()
            points.append({
                "tag_name": tag_name,
                "protocol": "MODBUS",
                "device_id": str(slave_id),
                "device_label": dev_label,
                "address": e.register,
                "object_type": e.register_type.upper(),
                "data_type": niag_type,
                "scale": e.scale,
                "unit": e.unit,
                "access": rw,
                "description": e.description or dev_desc,
                "niagara_reg": niag_reg,
                "register_format": e.data_type,
                "length": register_count(e.data_type),
            })

    # Punti da dispositivi scoperti senza mappa formale ma con registri
    for k, dev in devices:
        if k in mapped:
            continue
        dev_label = f"{dev.vendor_name or 'Modbus'} {dev.product_name or ''} (ID {dev.slave_id})".strip()
        for reg_addr, reg_val in dev.registers.items():
            reg_dict = reg_val if isinstance(reg_val, dict) else {}
            # Lo Smart Scan indicizza i registri come "reg_12": l'indirizzo vero
            # sta nel campo `address`. Un indirizzo illeggibile esclude il punto,
            # perché esportarlo a 0 collegherebbe lo SCADA al registro sbagliato.
            try:
                addr_int = int(str(reg_dict.get("address", reg_addr)), 0)
            except ValueError:
                continue
            tag_name = reg_dict.get("label") or reg_dict.get("name") or f"DEV{dev.slave_id}_REG{addr_int}"
            reg_type = str(reg_dict.get("type") or reg_dict.get("register_type") or "holding").lower()
            niag_reg, niag_type, rw = _normalize_reg_type(reg_type)
            unit = str(reg_dict.get("unit") or "")
            scale = float(reg_dict.get("scale") or 1.0)
            desc = reg_dict.get("description") or f"Registro scansionato {addr_int}"

            points.append({
                "tag_name": tag_name,
                "protocol": "MODBUS",
                "device_id": str(dev.slave_id),
                "device_label": dev_label,
                "address": addr_int,
                "object_type": reg_type.upper(),
                "data_type": niag_type,
                "scale": scale,
                "unit": unit,
                "access": rw,
                "description": desc,
                "niagara_reg": niag_reg,
            })

    # 2. Raccoglie i punti BACnet
    for dev_id, bdev in list(state.bacnet_devices.items()):
        dev_label = f"{bdev.vendor_name or 'BACnet'} {bdev.model_name or ''} ({dev_id})".strip()
        for obj in normalize_objects(bdev.object_list):
            if not obj["identifier"]:
                continue
            obj_type = obj["type"].upper().replace("-", "_")
            points.append({
                "tag_name": obj["name"].replace(" ", "_"),
                "protocol": "BACNET",
                "device_id": str(dev_id),
                "device_label": dev_label,
                "address": obj["identifier"],
                "object_type": obj_type,
                "data_type": "Boolean" if obj_type.startswith("BINARY_") else "Numeric",
                "scale": 1.0,
                "unit": obj["units"],
                "access": "RW" if obj["commandable"] else "RO",
                "description": f"BACnet object {obj['identifier']}",
                "niagara_reg": obj_type,
            })

    # 3. Generazione formato richiesto
    if fmt == "niagara_csv":
        out = io.StringIO()
        writer = csv.writer(out, delimiter=",", lineterminator="\r\n")
        # Header standard per importazione punti Modbus Async in Niagara 4
        writer.writerow(["Name", "Address", "RegType", "Length", "DataType", "Scale", "Units", "ReadWrite", "Device"])
        for p in points:
            writer.writerow([
                p["tag_name"],
                p["address"],
                p["niagara_reg"],
                p.get("length", 1),
                p["data_type"],
                p["scale"],
                p["unit"],
                p["access"],
                p["device_label"],
            ])
        return out.getvalue(), "text/csv; charset=utf-8", f"BHAM_Niagara_Tags_{timestamp}.csv"

    if fmt == "json":
        data = {
            "application": "BHAM (BACS Help Auto Mapper)",
            "version": settings.app_version,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "total_points": len(points),
            "points": points,
        }
        return json.dumps(data, indent=2, ensure_ascii=False), "application/json", f"BHAM_Tags_{timestamp}.json"

    # Default: Standard SCADA CSV
    out = io.StringIO()
    writer = csv.writer(out, delimiter=",", lineterminator="\r\n")
    writer.writerow([
        "Tag_Name",
        "Protocol",
        "Device_ID",
        "Device_Label",
        "Address",
        "Object_Type",
        "Data_Type",
        "Scale",
        "Unit",
        "Access_Mode",
        "Description",
    ])
    for p in points:
        writer.writerow([
            p["tag_name"],
            p["protocol"],
            p["device_id"],
            p["device_label"],
            p["address"],
            p["object_type"],
            p["data_type"],
            p["scale"],
            p["unit"],
            p["access"],
            p["description"],
        ])
    return out.getvalue(), "text/csv; charset=utf-8", f"BHAM_SCADA_Tags_{timestamp}.csv"
