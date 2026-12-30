"""
BHAM – Excel Report Generator (Enhanced v2.0)
Fogli:
- Network Topology: Albero gerarchico d'impianto (Host -> Interfaccia -> Bus -> Nodi)
- Modbus Devices: Censimento slave Modbus RTU e TCP
- BACnet Devices: Censimento controllori BACnet/IP e MS-TP
- KNX Devices: Censimento gateway e nodi KNXnet/IP
- IP Hosts: Host di rete rilevati tramite sniffing ARP L2
- Modbus Registers: Censimento registri scansionati (Smart Scan / Mappe BACS Help)
- BACnet Objects: Esplorazione analitica oggetti (AI, AO, AV, BI, BO, BV, MSI, MSO)
- Diagnosi Impianto: Rilievi automatici con prove e azioni consigliate
- Prove di Collaudo: Esiti delle prove di accettazione, con impronta SHA-256
- Report Info: Metadati di collaudo e sommario statistico
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from core.bacnet_objects import normalize_objects, parse_status_flags
from core.acceptance import runs_for_report
from core.config import settings
from core.plant_doctor import diagnose
from data.state import state
from reports.common import (
    RESULT_LABELS, SEVERITY_LABELS, cell_safe, format_services, host_identities, register_fields, verdict_label,
)


# ── Palette Tipografica Industriale ──────────────────────────────────────────
_HDR_SLATE   = PatternFill("solid", fgColor="334155")   # Topology header
_HDR_CYAN    = PatternFill("solid", fgColor="0E7490")   # Modbus header
_HDR_PURPLE  = PatternFill("solid", fgColor="6D28D9")   # BACnet header
_HDR_ORANGE  = PatternFill("solid", fgColor="C2410C")   # KNX header
_HDR_GREEN   = PatternFill("solid", fgColor="065F46")   # Hosts header
_HDR_AMBER   = PatternFill("solid", fgColor="B45309")   # Modbus Registers header
_HDR_INDIGO  = PatternFill("solid", fgColor="4338CA")   # BACnet Objects header
_HDR_FONT    = Font(color="FFFFFF", bold=True)
_ALT_FILL    = PatternFill("solid", fgColor="F8FAFC")   # Alternate row zebra fill


def _write_sheet(
    wb: openpyxl.Workbook,
    title: str,
    headers: list[str],
    rows: list[list[Any]],
    fill: PatternFill,
) -> None:
    ws = wb.create_sheet(title)

    # Intestazioni colonna
    ws.append(headers)
    for col_idx, cell in enumerate(ws[1], start=1):
        cell.fill = fill
        cell.font = _HDR_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # Righe di dati
    for r_idx, row in enumerate(rows, start=2):
        ws.append([cell_safe(v) for v in row])
        if r_idx % 2 == 0:
            for cell in ws[r_idx]:
                cell.fill = _ALT_FILL

    # Auto-width e allineamento
    for col_idx, col_cells in enumerate(ws.columns, start=1):
        max_len = max((len(str(c.value or "")) for c in col_cells), default=8)
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 4, 60)

    # Freeze riga di intestazione + filtri automatici
    ws.freeze_panes = ws["A2"]
    ws.auto_filter.ref = ws.dimensions


def generate_excel(filepath: str) -> str:
    """Genera report Excel arricchito (v2.0). Ritorna il filepath."""
    wb = openpyxl.Workbook()
    # Rimuove il foglio di default
    wb.remove(wb.active)

    # ── Sheet 1: Network Topology ────────────────────────────────────────────
    topo = state.get_topology()
    topo_headers = [
        "Node ID", "Livello", "Categoria", "Protocollo",
        "Nome / Etichetta", "Dettaglio Canale", "Parent Node ID", "Stato Operativo"
    ]
    topo_rows = []
    level_map = {"host": 1, "interface": 2, "bus": 3, "device": 4}
    for n in topo.get("nodes", []):
        cat = n.get("category", "device")
        lvl = level_map.get(cat, 4)
        topo_rows.append([
            n.get("id", ""),
            lvl,
            cat.upper(),
            n.get("protocol", "").upper(),
            n.get("label", ""),
            n.get("sublabel", ""),
            n.get("parent_id") or "—",
            n.get("status", "unknown").upper(),
        ])
    _write_sheet(wb, "Network Topology", topo_headers, topo_rows, _HDR_SLATE)

    # ── Sheet 2: Modbus Devices ──────────────────────────────────────────────
    mb_headers = [
        "Slave ID", "Protocol", "IP", "TCP Port",
        "Serial Port", "Baudrate", "Response ms", "Stato Collaudo", "Note Tecnico", "Discovered At"
    ]
    mb_rows = []
    for d in list(state.modbus_devices.values()):
        mb_rows.append([
            d.slave_id,
            d.protocol.value,
            d.ip or "",
            d.tcp_port if d.ip else "",
            d.serial_params.port if d.serial_params else "",
            d.serial_params.baudrate if d.serial_params else "",
            round(d.response_time_ms, 2) if d.response_time_ms else "",
            (d.commissioning_status or "non_testato").upper(),
            d.commissioning_notes or "",
            str(d.discovered_at)[:19],
        ])
    _write_sheet(wb, "Modbus Devices", mb_headers, mb_rows, _HDR_CYAN)

    # ── Sheet 3: BACnet Devices ──────────────────────────────────────────────
    bn_headers = [
        "Device ID", "Address", "Vendor ID", "Vendor Name",
        "Model Name", "FW Revision", "SW Version", "Stato Collaudo", "Note Tecnico", "Discovered At"
    ]
    bn_rows = []
    for d in list(state.bacnet_devices.values()):
        bn_rows.append([
            d.device_id,
            d.address,
            d.vendor_id or "",
            d.vendor_name or "",
            d.model_name or "",
            d.firmware_revision or "",
            d.application_software_version or "",
            (d.commissioning_status or "non_testato").upper(),
            d.commissioning_notes or "",
            str(d.discovered_at)[:19],
        ])
    _write_sheet(wb, "BACnet Devices", bn_headers, bn_rows, _HDR_PURPLE)

    # ── Sheet 4: KNX Devices ─────────────────────────────────────────────────
    knx_headers = [
        "Individual Address", "IP Address", "Port", "Device Name",
        "Serial Number", "MAC", "Medium", "Stato Collaudo", "Note Tecnico", "Discovered At"
    ]
    knx_rows = []
    for k in list(state.knx_devices.values()):
        knx_rows.append([
            k.individual_address,
            k.ip_address,
            k.port,
            k.device_name or "",
            k.serial_number or "",
            k.mac_address or "",
            k.medium,
            (k.commissioning_status or "non_testato").upper(),
            k.commissioning_notes or "",
            str(k.discovered_at)[:19],
        ])
    _write_sheet(wb, "KNX Devices", knx_headers, knx_rows, _HDR_ORANGE)

    # ── Sheet 5: BACS IP Hosts & OUI ─────────────────────────────────────────
    ip_headers = [
        "IP Address", "MAC", "Costruttore (OUI)", "Hostname / NetBIOS", "Sorgente Hostname",
        "Servizi BACS & Porte", "Porte Aperte", "Latenza (ms)", "Protocol Hints", "First Seen", "Last Seen", "Conflitto IP"
    ]
    ip_rows = []
    for h in sorted(list(state.ip_hosts.values()), key=lambda x: [int(p) for p in x.ip.split(".") if p.isdigit()] if "." in x.ip else [0]):
        identities = host_identities(h)
        for card in identities:
            ip_rows.append([
                h.ip,
                card.mac or "",
                card.vendor or "",
                card.hostname or "",
                card.hostname_source or "",
                format_services(card.services),
                ", ".join(str(p) for p in card.open_ports),
                round(card.response_time_ms, 2) if card.response_time_ms else "",
                ", ".join(p.value for p in h.protocol_hints),
                str(card.first_seen)[:19],
                str(card.last_seen)[:19],
                f"SÌ – {len(identities)} MAC sullo stesso IP" if len(identities) > 1 else "",
            ])
    _write_sheet(wb, "BACS IP Hosts", ip_headers, ip_rows, _HDR_GREEN)

    # ── Sheet 6: Modbus Smart Registers ──────────────────────────────────────
    reg_headers = [
        "Slave ID", "Protocol", "Endpoint Canale", "Indirizzo Registro",
        "Hex Raw", "Dec Int16", "Float32 IEEE 754", "Descrizione / Tag"
    ]
    reg_rows = []
    for d in sorted(list(state.modbus_devices.values()), key=lambda x: x.slave_id):
        endpoint = d.ip if d.ip else (d.serial_params.port if d.serial_params else "RS485")
        if d.ip and d.tcp_port:
            endpoint = f"{d.ip}:{d.tcp_port}"
        if d.registers:
            for reg_addr, rdata in sorted(d.registers.items(), key=lambda x: str(x[0])):
                if isinstance(rdata, dict):
                    reg = register_fields(rdata)
                    reg_addr = reg["address"] if reg["address"] is not None else reg_addr
                    hex_val, dec_val = reg["hex"], reg["int16"]
                    float_val, desc = reg["float32"], reg["description"]
                else:
                    hex_val = hex(rdata) if isinstance(rdata, int) else ""
                    dec_val = str(rdata)
                    float_val = ""
                    desc = ""
                reg_rows.append([
                    d.slave_id,
                    d.protocol.value,
                    endpoint,
                    str(reg_addr),
                    hex_val,
                    dec_val,
                    float_val,
                    desc,
                ])
    _write_sheet(wb, "Modbus Registers", reg_headers, reg_rows, _HDR_AMBER)

    # ── Sheet 7: BACnet Objects Explorer ─────────────────────────────────────
    obj_headers = [
        "Device ID", "Costruttore", "Modello", "Object Identifier",
        "Tipo Oggetto", "Nome Oggetto", "Present Value", "Unità", "Status Flags"
    ]
    obj_rows = []
    for d in sorted(list(state.bacnet_devices.values()), key=lambda x: x.device_id):
        if d.object_list:
            for obj in normalize_objects(d.object_list):
                obj_id, obj_type, obj_name = obj["identifier"], obj["type"], obj["name"]
                pval = obj["present_value"]
                pval_str = str(pval) if pval is not None else ""
                units = obj.get("units", "")
                flags = ", ".join(parse_status_flags(obj["status_flags"]))
                obj_rows.append([
                    d.device_id,
                    d.vendor_name or "",
                    d.model_name or "",
                    obj_id,
                    obj_type,
                    obj_name,
                    pval_str,
                    units,
                    flags,
                ])
    _write_sheet(wb, "BACnet Objects", obj_headers, obj_rows, _HDR_INDIGO)

    # ── Sheet 8: Diagnosi Impianto ───────────────────────────────────────────
    diagnosis = diagnose()
    _write_sheet(
        wb, "Diagnosi Impianto",
        ["Gravità", "Codice", "Rilievo", "Dettaglio", "Azione Consigliata", "Elementi Coinvolti"],
        [[SEVERITY_LABELS[f["severity"]], f["code"], f["title"], f["detail"], f["action"],
          "; ".join(f["entities"])] for f in diagnosis["findings"]],
        _HDR_SLATE,
    )

    # ── Sheet 9: Prove di Collaudo ───────────────────────────────────────────
    runs = runs_for_report()
    _write_sheet(
        wb, "Prove di Collaudo",
        ["Piano", "Esito Piano", "Punto", "Riferimento", "Criterio", "Misurato", "Unità", "Esito",
         "Obbligatoria", "Dettaglio", "Collaudatore", "Commessa", "Eseguita (UTC)", "SHA-256"],
        [[run["plan_name"], verdict_label(run), r["label"], r["reference"], r["criterion"],
          r["measured_text"], r["unit"], RESULT_LABELS[r["status"]], "Sì" if r["required"] else "No",
          r["detail"], run["operator"], run["job_order"], run["finished_at"][:19].replace("T", " "), run["digest"]]
         for run in runs for r in run["results"]],
        _HDR_GREEN,
    )

    # ── Sheet 10: Report Info / Metadata ──────────────────────────────────────
    ws_meta = wb.create_sheet("Report Info")
    ws_meta.append(["Parametro", "Valore"])
    ws_meta["A1"].font = Font(bold=True, color="FFFFFF")
    ws_meta["A1"].fill = _HDR_SLATE
    ws_meta["B1"].font = Font(bold=True, color="FFFFFF")
    ws_meta["B1"].fill = _HDR_SLATE

    ws_meta.append(["Generated by", f"BHAM – BACS Help Auto Mapper v{settings.app_version}"])
    ws_meta.append(["Generated at", str(datetime.now(timezone.utc))[:19] + " UTC"])
    cfg = state.session_config
    if cfg:
        ws_meta.append(["Sito / Impianto", cell_safe(cfg.site_name or "—")])
        ws_meta.append(["Porta Seriale RS485", cell_safe(f"{cfg.serial_port or '—'} @ {cfg.serial_baudrate}bps")])
        ws_meta.append(["NIC Rete Scansione", cell_safe(f"{cfg.scan_iface or '—'} ({cfg.scan_ip or '—'})")])
    ws_meta.append(["Nodi Topologia Totali", len(topo_rows)])
    ws_meta.append(["Dispositivi Modbus censiti", len(mb_rows)])
    ws_meta.append(["Controllori BACnet censiti", len(bn_rows)])
    ws_meta.append(["Nodi KNXnet/IP censiti", len(knx_rows)])
    ws_meta.append(["Host di Rete (ARP) censiti", len(ip_rows)])
    ws_meta.append(["Registri Modbus Mappati/Scansionati", len(reg_rows)])
    ws_meta.append(["Oggetti BACnet Censiti", len(obj_rows)])
    ws_meta.append(["Indice Diagnosi Impianto",
                    f"{diagnosis['score']}/100" if diagnosis["score"] is not None else "—"])
    ws_meta.append(["Prove di Collaudo allegate", len(runs)])

    ws_meta.column_dimensions["A"].width = 35
    ws_meta.column_dimensions["B"].width = 50

    wb.save(filepath)
    return filepath
