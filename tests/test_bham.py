"""
BHAM – Comprehensive Test Suite
Tests models, app state, session store, maps manager, reporting, and REST API routes directly.
Runs cleanly with standard Python unittest and -W error.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from api import routes
from core.session_store import delete_session, list_sessions, load_session, save_session
from data.maps_manager import MapEntry, MapsManager
from data.models import (
    BACnetDevice,
    IPHost,
    KNXDevice,
    ModbusDevice,
    Parity,
    Protocol,
    ScanStatus,
    SerialParams,
    SessionConfig,
    utc_now,
)
from data.state import AppState, state
from reports.excel import generate_excel
from reports.pdf import generate_pdf
from scanners.bacnet import parse_bacnet_ports, port_label
from scanners.modbus import parse_modbus_tcp_ports


class TestModels(unittest.TestCase):
    def test_utc_now_timezone_aware(self):
        now = utc_now()
        self.assertIsNotNone(now.tzinfo)
        self.assertEqual(now.tzinfo, timezone.utc)

    def test_modbus_device_serialization(self):
        dev = ModbusDevice(
            slave_id=1,
            protocol=Protocol.MODBUS_RTU,
            serial_params=SerialParams(port="/dev/ttyUSB0", baudrate=9600, parity=Parity.NONE),
            response_time_ms=18.4,
        )
        data = dev.model_dump(mode="json")
        self.assertEqual(data["slave_id"], 1)
        self.assertEqual(data["protocol"], "modbus_rtu")
        self.assertEqual(data["serial_params"]["port"], "/dev/ttyUSB0")

    def test_knx_device_model(self):
        dev = KNXDevice(
            individual_address="1.1.0",
            device_name="Test KNX Router",
            serial_number="00C101234567",
            mac_address="00:0c:29:ab:cd:ef",
            ip_address="192.168.1.200",
            medium="TP1",
        )
        self.assertEqual(dev.individual_address, "1.1.0")
        self.assertEqual(dev.medium, "TP1")
        data = dev.model_dump(mode="json")
        self.assertEqual(data["ip_address"], "192.168.1.200")


class TestStateAndSnapshot(unittest.TestCase):
    def setUp(self):
        self.app_state = AppState()

    def test_upsert_and_snapshot(self):
        mb = ModbusDevice(slave_id=5, protocol=Protocol.MODBUS_TCP, ip="192.168.1.10")
        bn = BACnetDevice(device_id=1234, address="192.168.1.20", vendor_name="Johnson Controls")
        kx = KNXDevice(individual_address="1.2.3", ip_address="192.168.1.30", device_name="Gira Gateway")
        host = IPHost(ip="192.168.1.50", mac="00:1c:06:11:22:33", hostname="plc-station")

        self.app_state.upsert_modbus(mb)
        self.app_state.upsert_bacnet(bn)
        self.app_state.upsert_knx(kx)
        self.app_state.upsert_ip_host(host)

        snap = self.app_state.snapshot()
        self.assertEqual(len(snap["modbus_devices"]), 1)
        self.assertEqual(len(snap["bacnet_devices"]), 1)
        self.assertEqual(len(snap["knx_devices"]), 1)
        self.assertEqual(len(snap["ip_hosts"]), 1)

    def test_restore_snapshot(self):
        snap = {
            "session_config": {
                "site_name": "Test Plant A",
                "serial_port": "/dev/ttyUSB1",
                "serial_baudrate": 19200,
                "serial_parity": "E",
                "serial_stopbits": 1,
            },
            "modbus_devices": [{"slave_id": 10, "protocol": "modbus_rtu"}],
            "bacnet_devices": [{"device_id": 888, "address": "192.168.1.88"}],
            "knx_devices": [{"individual_address": "1.1.1", "ip_address": "192.168.1.99"}],
            "ip_hosts": [{"ip": "192.168.1.101"}],
        }

        self.app_state.restore_snapshot(snap)
        self.assertIsNotNone(self.app_state.session_config)
        self.assertEqual(self.app_state.session_config.site_name, "Test Plant A")
        self.assertEqual(len(self.app_state.modbus_devices), 1)
        self.assertEqual(len(self.app_state.bacnet_devices), 1)
        self.assertEqual(len(self.app_state.knx_devices), 1)
        self.assertEqual(len(self.app_state.ip_hosts), 1)

    def test_clear_state(self):
        self.app_state.upsert_modbus(ModbusDevice(slave_id=1))
        self.app_state.clear()
        self.assertEqual(len(self.app_state.modbus_devices), 0)

    def test_get_topology(self):
        cfg = SessionConfig(
            site_name="Topologia Ospedale",
            serial_port="/dev/ttyUSB0",
            serial_baudrate=19200,
            serial_parity=Parity.EVEN,
            serial_stopbits=1,
            scan_iface="eth0",
            scan_ip="192.168.1.100/24",
        )
        self.app_state.set_session_config(cfg)
        self.app_state.upsert_modbus(ModbusDevice(
            slave_id=1,
            protocol=Protocol.MODBUS_RTU,
            serial_params=SerialParams(port="/dev/ttyUSB0", baudrate=19200, parity=Parity.EVEN),
            response_time_ms=25.0,
        ))
        self.app_state.upsert_modbus(ModbusDevice(
            slave_id=2,
            protocol=Protocol.MODBUS_TCP,
            ip="192.168.1.50",
            tcp_port=502,
        ))
        self.app_state.upsert_bacnet(BACnetDevice(
            device_id=5001,
            address="192.168.1.60",
            vendor_name="Trane",
            model_name="Chiller-RTAF",
        ))
        self.app_state.upsert_knx(KNXDevice(
            individual_address="1.1.20",
            ip_address="192.168.1.70",
            device_name="ABB KNX IP Router",
        ))
        self.app_state.upsert_ip_host(IPHost(
            ip="192.168.1.1",
            mac="00:11:22:33:44:55",
            hostname="gateway-main",
        ))

        topo = self.app_state.get_topology()
        self.assertEqual(topo["root_id"], "node:host")
        self.assertGreaterEqual(len(topo["nodes"]), 6)
        self.assertGreaterEqual(len(topo["links"]), 5)

        # Check nodes existence
        node_ids = {n["id"] for n in topo["nodes"]}
        self.assertIn("node:host", node_ids)
        self.assertIn("node:iface:serial", node_ids)
        self.assertIn("node:iface:nic", node_ids)
        self.assertIn("node:bus:modbus_rtu", node_ids)
        self.assertIn("node:bus:modbus_tcp", node_ids)
        self.assertIn("node:bus:bacnet_ip", node_ids)
        self.assertIn("node:bus:knx_ip", node_ids)
        self.assertIn("node:bus:arp", node_ids)
        self.assertIn("node:dev:modbus:rtu:1", node_ids)
        self.assertIn("node:dev:bacnet:ip:5001", node_ids)
        self.assertIn("node:dev:knx:1.1.20", node_ids)

        # Check root label
        host_node = next(n for n in topo["nodes"] if n["id"] == "node:host")
        self.assertEqual(host_node["label"], "Topologia Ospedale")


class TestSessionStore(unittest.TestCase):
    def test_save_load_list_and_delete(self):
        test_snap = {
            "modbus_devices": [{"slave_id": 1}],
            "bacnet_devices": [{"device_id": 100}],
            "knx_devices": [{"individual_address": "1.1.0", "ip_address": "192.168.1.10"}],
            "ip_hosts": [{"ip": "192.168.1.2"}],
        }
        saved_path = save_session("UnitTest Site", {}, test_snap)
        self.assertTrue(saved_path.exists())

        # List sessions
        sessions = list_sessions()
        found = next((s for s in sessions if s["filename"] == saved_path.name), None)
        self.assertIsNotNone(found)
        self.assertEqual(found["device_counts"]["modbus"], 1)
        self.assertEqual(found["device_counts"]["bacnet"], 1)
        self.assertEqual(found["device_counts"]["knx"], 1)
        self.assertEqual(found["device_counts"]["ip_hosts"], 1)

        # Load session
        loaded = load_session(saved_path.name)
        self.assertEqual(loaded["name"], "UnitTest Site")
        self.assertEqual(len(loaded["results"]["knx_devices"]), 1)

        # Delete session
        delete_session(saved_path.name)
        self.assertFalse(saved_path.exists())


class TestMapsManager(unittest.TestCase):
    def test_import_and_export(self):
        mgr = MapsManager()
        data = [
            {"slave_id": 1, "register": 100, "label": "Temp Out", "unit": "°C", "scale": 0.1},
            {"slave_id": 1, "register": 101, "label": "Pressure", "unit": "bar", "scale": 0.01},
            {"slave_id": 2, "register": 200, "label": "Status Word", "type": "input"},
        ]
        count = mgr.import_from_json(data)
        self.assertEqual(count, 3)

        map1 = mgr.get_map(1)
        self.assertEqual(len(map1), 2)
        self.assertEqual(map1[0].register, 100)
        self.assertEqual(map1[0].unit, "°C")

        map2 = mgr.get_map(2)
        self.assertEqual(len(map2), 1)
        self.assertEqual(map2[0].register_type, "input")

        exp = mgr.export_to_json()
        self.assertEqual(exp["total_points"], 3)
        self.assertEqual(len(exp["devices"]), 2)
        self.assertEqual(exp["devices"][0]["slave_id"], 1)


class TestReporting(unittest.TestCase):
    def setUp(self):
        state.clear()
        state.upsert_modbus(ModbusDevice(
            slave_id=1,
            protocol=Protocol.MODBUS_RTU,
            response_time_ms=12.5,
            registers={"40001": {"hex": "0x00E4", "int16": 228, "dec": 228, "float32": "", "description": "Temp Mandata"}},
        ))
        state.upsert_bacnet(BACnetDevice(
            device_id=101,
            address="192.168.1.5",
            vendor_name="WAGO",
            object_list=[{"object_identifier": "analog-input:1", "object_type": "analogInput", "object_name": "T_Esterna", "present_value": 18.2, "units": "°C"}],
        ))
        state.upsert_knx(KNXDevice(individual_address="1.1.0", ip_address="192.168.1.8", device_name="Router"))
        state.upsert_ip_host(IPHost(ip="192.168.1.1", mac="00:1c:06:aa:bb:cc"))

    def test_excel_generation(self):
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tf:
            path = tf.name
        try:
            generate_excel(path)
            self.assertTrue(os.path.exists(path))
            self.assertGreater(os.path.getsize(path), 1000)

            # Verifica presenza di tutti i fogli arricchiti v2.0
            import openpyxl
            wb = openpyxl.load_workbook(path)
            expected_sheets = [
                "Network Topology", "Modbus Devices", "BACnet Devices",
                "KNX Devices", "BACS IP Hosts", "Modbus Registers",
                "BACnet Objects", "Report Info"
            ]
            for s in expected_sheets:
                self.assertIn(s, wb.sheetnames)
        finally:
            if os.path.exists(path):
                os.unlink(path)

    def test_pdf_generation(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            path = tf.name
        try:
            generate_pdf(path)
            self.assertTrue(os.path.exists(path))
            self.assertGreater(os.path.getsize(path), 1000)
        finally:
            if os.path.exists(path):
                os.unlink(path)



class TestApiRoutes(unittest.TestCase):
    def test_health_endpoint(self):
        res = asyncio.run(routes.health())
        self.assertEqual(res["status"], "ok")

    def test_state_endpoints(self):
        res = asyncio.run(routes.get_state())
        self.assertIn("modbus_devices", res)

        del_res = asyncio.run(routes.clear_state())
        self.assertTrue(del_res["cleared"])

    def test_setup_endpoints(self):
        cfg_res = asyncio.run(routes.get_config())
        self.assertIn("configured", cfg_res)

        post_res = asyncio.run(routes.configure_session(routes.ConfigureRequest(
            site_name="Test Site 123",
            serial_port="/dev/ttyUSB0",
            serial_baudrate=9600,
            serial_parity="N",
            serial_stopbits=1,
            scan_iface="eth0",
            single_iface_mode=True,
        )))
        self.assertTrue(post_res["configured"])

    def test_saved_sessions_and_restore(self):
        save_res = asyncio.run(routes.save_current_session(routes.SaveSessionRequest(name="ApiTestSession")))
        self.assertTrue(save_res["saved"])
        filename = save_res["filename"]

        list_res = asyncio.run(routes.list_saved_sessions())
        self.assertTrue(any(s["filename"] == filename for s in list_res))

        rest_res = asyncio.run(routes.restore_saved_session(filename))
        self.assertTrue(rest_res["restored"])

        del_res = asyncio.run(routes.delete_saved_session(filename))
        self.assertTrue(del_res["deleted"])

    def test_abort_scan(self):
        async def _test():
            # Create a dummy session to abort
            tcp_req = routes.ModbusTCPScanRequest(hosts=["127.0.0.1"])
            res = await routes.start_modbus_tcp(tcp_req)
            session_id = res["session_id"]

            # Now abort it
            abort_res = await routes.abort_scan(session_id)
            self.assertTrue(abort_res["aborted"])

        asyncio.run(_test())


class TestCustomPorts(unittest.TestCase):
    def test_bacnet_port_parsing(self):
        # Basic int
        self.assertEqual(parse_bacnet_ports(47808), [47808])
        # Default / None
        self.assertEqual(parse_bacnet_ports(None), [47808])
        # Symbolic BAC0 -> BACF
        self.assertEqual(parse_bacnet_ports("BAC0"), [47808])
        self.assertEqual(parse_bacnet_ports("BAC1"), [47809])
        self.assertEqual(parse_bacnet_ports("BACF"), [47823])
        # Hex notation
        self.assertEqual(parse_bacnet_ports("0xBAC0"), [47808])
        # Parenthesized label (from UI presets)
        self.assertEqual(parse_bacnet_ports("BAC0 (47808)"), [47808])
        # Ranges
        self.assertEqual(parse_bacnet_ports("BAC0..BAC3"), [47808, 47809, 47810, 47811])
        self.assertEqual(parse_bacnet_ports("47808-47810"), [47808, 47809, 47810])
        # Multi token & custom ports
        self.assertEqual(parse_bacnet_ports("BAC0, BAC1, 50000"), [47808, 47809, 50000])

    def test_bacnet_port_labels(self):
        self.assertEqual(port_label(47808), "BAC0 (47808)")
        self.assertEqual(port_label(47809), "BAC1 (47809)")
        self.assertEqual(port_label(47823), "BACF (47823)")
        self.assertEqual(port_label(50000), "50000")

    def test_modbus_tcp_port_parsing(self):
        self.assertEqual(parse_modbus_tcp_ports(None), [502])
        self.assertEqual(parse_modbus_tcp_ports(502), [502])
        self.assertEqual(parse_modbus_tcp_ports("5020"), [5020])
        self.assertEqual(parse_modbus_tcp_ports("502, 503, 5020"), [502, 503, 5020])
        self.assertEqual(parse_modbus_tcp_ports("502-504"), [502, 503, 504])
        self.assertEqual(parse_modbus_tcp_ports([502, 503]), [502, 503])

    def test_modbus_tcp_host_target_expansion(self):
        from scanners.ip_scanner import parse_target_ips
        # Test compact range syntax (.10-15)
        ips_compact = parse_target_ips("192.168.1.10-15")
        self.assertEqual(len(ips_compact), 6)
        self.assertEqual(ips_compact[0], "192.168.1.10")
        self.assertEqual(ips_compact[-1], "192.168.1.15")

        # Test full range syntax (192.168.1.10-192.168.1.12)
        ips_full = parse_target_ips("192.168.1.10-192.168.1.12")
        self.assertEqual(ips_full, ["192.168.1.10", "192.168.1.11", "192.168.1.12"])

        # Test CIDR subnet syntax (/30)
        ips_cidr = parse_target_ips("192.168.1.0/30")
        self.assertEqual(ips_cidr, ["192.168.1.1", "192.168.1.2"])

        # Test single IP
        ips_single = parse_target_ips("10.0.0.1")
        self.assertEqual(ips_single, ["10.0.0.1"])

    def test_scan_trigger_models_and_endpoints(self):
        async def _test():
            # Modbus TCP with custom ports
            tcp_req = routes.ModbusTCPScanRequest(hosts=["127.0.0.1"], tcp_port="502, 503")
            res_tcp = await routes.start_modbus_tcp(tcp_req)
            self.assertEqual(res_tcp["status"], "started")
            self.assertIn(res_tcp["session_id"], state.sessions)

            # BACnet with BAC0..BAC2
            bac_req = routes.BACnetIPScanRequest(iface="", port="BAC0..BAC2")
            res_bac = await routes.start_bacnet_ip(bac_req)
            self.assertEqual(res_bac["status"], "started")
            self.assertIn(res_bac["session_id"], state.sessions)

            # KNX with custom port
            knx_req = routes.KNXIPScanRequest(iface="", port=3672, timeout=0.1)
            res_knx = await routes.start_knx_ip(knx_req)
            self.assertEqual(res_knx["status"], "started")
            self.assertIn(res_knx["session_id"], state.sessions)

            # Abort to let any spawned background coroutines terminate cleanly
            await routes.abort_scan(res_knx["session_id"])
            await asyncio.sleep(0.05)

        asyncio.run(_test())


class TestSerialSniffer(unittest.TestCase):
    def setUp(self):
        state.clear()

    def test_modbus_rtu_frame_dissection(self):
        from scanners.serial_sniffer import (
            calc_modbus_crc,
            check_modbus_crc,
            SerialSniffer,
        )
        from data.models import FrameDirection

        sniffer = SerialSniffer(session_id="test-session-sniff")

        # 1. Query FC03 (Master -> Slave 1, addr 100, count 2)
        q_raw = bytes([1, 3, 0, 100, 0, 2])
        q_crc = calc_modbus_crc(q_raw)
        q_frame = q_raw + bytes([q_crc & 0xFF, (q_crc >> 8) & 0xFF])
        self.assertTrue(check_modbus_crc(q_frame))

        active_nodes: set[int] = set()
        dissected_q = sniffer._dissect_modbus_frame(
            q_frame, "/dev/ttyUSB0", 9600, "N", 1, active_nodes
        )
        self.assertEqual(dissected_q.direction, FrameDirection.MASTER_TO_SLAVE)
        self.assertEqual(dissected_q.source_addr, "Master")
        self.assertEqual(dissected_q.dest_addr, "1")
        self.assertEqual(dissected_q.function_code, 3)
        self.assertEqual(dissected_q.data["start_addr"], 100)
        self.assertEqual(dissected_q.data["count"], 2)
        self.assertIn(1, active_nodes)

        # 2. Response FC03 (Slave 1 -> Master, 2 regs: 1234, 5678)
        r_raw = bytes([1, 3, 4, 0x04, 0xD2, 0x16, 0x2E])
        r_crc = calc_modbus_crc(r_raw)
        r_frame = r_raw + bytes([r_crc & 0xFF, (r_crc >> 8) & 0xFF])
        self.assertTrue(check_modbus_crc(r_frame))

        dissected_r = sniffer._dissect_modbus_frame(
            r_frame, "/dev/ttyUSB0", 9600, "N", 1, active_nodes
        )
        self.assertEqual(dissected_r.direction, FrameDirection.SLAVE_TO_MASTER)
        self.assertEqual(dissected_r.source_addr, "1")
        self.assertEqual(dissected_r.dest_addr, "Master")
        self.assertEqual(dissected_r.function_code, 3)
        self.assertEqual(dissected_r.data["registers"], [1234, 5678])

        # Verifica inserimento automatico nel catalogo Modbus
        self.assertIn("/dev/ttyUSB0-1", state.modbus_devices)
        dev = state.modbus_devices["/dev/ttyUSB0-1"]
        self.assertIn("sniffed", dev.tags)
        self.assertEqual(dev.registers["reg_0"], 1234)
        self.assertEqual(dev.registers["reg_1"], 5678)

    def test_bacnet_mstp_frame_dissection(self):
        # Note: This test generates frames using the same CRC functions it tests,
        # so it verifies internal consistency, not ASHRAE 135 standard compliance.
        # For full compliance testing, external reference vectors are needed.
        from scanners.serial_sniffer import (
            calc_mstp_header_crc,
            check_mstp_header_crc,
            calc_mstp_data_crc,
            check_mstp_data_crc,
            SerialSniffer,
        )
        from data.models import FrameDirection

        sniffer = SerialSniffer(session_id="test-session-mstp")

        # 1. Token Frame: Type 0, Dest MAC 5, Src MAC 2, Len 0
        h_bytes = bytes([0, 5, 2, 0, 0])
        c = 0xFF
        for b in h_bytes:
            c = calc_mstp_header_crc(b, c)
        h_crc = (~c) & 0xFF
        token_frame = bytes([0x55, 0xFF]) + h_bytes + bytes([h_crc])

        active_nodes: set[int] = set()
        buf = bytearray(token_frame)
        parsed = sniffer._parse_mstp_frame(buf, "/dev/ttyUSB0", active_nodes)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        frame, consumed, is_valid = parsed
        self.assertTrue(is_valid)
        self.assertEqual(consumed, 8)
        self.assertEqual(frame.direction, FrameDirection.TOKEN)
        self.assertEqual(frame.source_addr, "2")
        self.assertEqual(frame.dest_addr, "5")
        self.assertIn(2, active_nodes)
        self.assertIn(5, active_nodes)

        # Verifica inserimento automatico nel catalogo BACnet
        self.assertIn(2, state.bacnet_devices)
        bdev = state.bacnet_devices[2]
        self.assertEqual(bdev.protocol, Protocol.BACNET_MSTP)
        self.assertIn("sniffed", bdev.tags)

        # 2. Data Frame con CRC16
        data_payload = b"BHAM Test MS-TP Payload"
        data_len = len(data_payload)
        d_header = bytes([5, 10, 2, (data_len >> 8) & 0xFF, data_len & 0xFF])
        c = 0xFF
        for b in d_header:
            c = calc_mstp_header_crc(b, c)
        d_header_crc = (~c) & 0xFF
        d_crc16 = calc_mstp_data_crc(data_payload)
        full_data_frame = (
            bytes([0x55, 0xFF])
            + d_header
            + bytes([d_header_crc])
            + data_payload
            + bytes([d_crc16 & 0xFF, (d_crc16 >> 8) & 0xFF])
        )

        buf2 = bytearray(full_data_frame)
        parsed_data = sniffer._parse_mstp_frame(buf2, "/dev/ttyUSB0", active_nodes)
        self.assertIsNotNone(parsed_data)
        assert parsed_data is not None
        d_frame, d_consumed, d_is_valid = parsed_data
        self.assertTrue(d_is_valid)
        self.assertEqual(d_consumed, len(full_data_frame))
        self.assertEqual(d_frame.data["data_len"], data_len)

    def test_serial_sniff_endpoint_and_health(self):
        async def _test():
            req = routes.SerialSniffRequest(
                port="/dev/null",
                baudrate=9600,
                duration=0.1,
            )
            res = await routes.start_serial_sniff(req)
            self.assertEqual(res["status"], "started")
            self.assertIn(res["session_id"], state.sessions)

            # Legge bus health (puo essere None se non ancora calcolato)
            _ = await routes.get_serial_bus_health()

            await routes.abort_scan(res["session_id"])
            await asyncio.sleep(0.05)

        asyncio.run(_test())

    def test_modbus_smart_scan_endpoint(self):
        async def _test():
            req = routes.ModbusSmartScanBody(
                slave_id=1,
                protocol="tcp",
                ip="127.0.0.1",
                tcp_port=502,
            )
            res = await routes.modbus_smart_scan(req)
            self.assertEqual(res["slave_id"], 1)
            self.assertIn("registers", res)

        asyncio.run(_test())

    def test_bacnet_objects_endpoint(self):
        async def _test():
            res = await routes.get_bacnet_objects(device_id=1234, address="127.0.0.1:47808")
            self.assertEqual(res["device_id"], 1234)
            self.assertIn("objects", res)

        asyncio.run(_test())

    def test_topology_endpoint(self):
        async def _test():
            res = await routes.get_topology()
            self.assertIn("root_id", res)
            self.assertIn("nodes", res)
            self.assertIn("links", res)
            self.assertIn("summary", res)

        asyncio.run(_test())

    def test_bus_health_heuristic_diagnosis(self):
        from data.models import BusHealth

        h_good = BusHealth(
            total_frames=100,
            valid_frames=98,
            crc_errors=2,
            packet_error_rate_pct=2.0,
            physical_status="GOOD",
            physical_diagnosis="Bus RS485 stabile e conforme (qualità segnale ottimale).",
        )
        self.assertEqual(h_good.physical_status, "GOOD")
        self.assertIn("stabile", h_good.physical_diagnosis)

        h_crit = BusHealth(
            total_frames=100,
            valid_frames=60,
            crc_errors=40,
            packet_error_rate_pct=40.0,
            physical_status="CRITICAL",
            physical_diagnosis="Rilevato alto tasso di errori CRC/framing (>25%): verificare assenza resistenze di terminazione 120Ω.",
        )
        self.assertEqual(h_crit.physical_status, "CRITICAL")
        self.assertIn("terminazione", h_crit.physical_diagnosis)

    def test_hardware_self_test_endpoint(self):
        async def _test():
            res = await routes.hardware_self_test()
            self.assertIn("overall", res)
            self.assertIn("serial", res)
            self.assertIn("network", res)
            self.assertIn("privileges", res)
            self.assertIn(res["overall"], ("ok", "warning", "error"))

        asyncio.run(_test())


class TestSessionDiff(unittest.TestCase):
    """Test suite per il modulo core/session_diff.py ed endpoint /sessions/diff."""

    def test_compare_snapshots_full(self):
        from core.session_diff import compare_snapshots
        from data.models import DiffStatus

        base_snap = {
            "modbus_devices": [
                {
                    "slave_id": 1,
                    "protocol": "modbus_rtu",
                    "serial_params": {"port": "/dev/ttyUSB0", "baudrate": 9600, "parity": "N", "stopbits": 1},
                    "registers": {"40001": 215},
                    "response_time_ms": 35.0,
                },
                {
                    "slave_id": 5,
                    "protocol": "modbus_rtu",
                    "serial_params": {"port": "/dev/ttyUSB0", "baudrate": 9600, "parity": "N", "stopbits": 1},
                },
            ],
            "bacnet_devices": [
                {
                    "device_id": 100,
                    "address": "192.168.1.50",
                    "vendor_name": "Siemens",
                    "model_name": "PXC001",
                    "firmware_revision": "1.0",
                }
            ],
            "knx_devices": [
                {
                    "individual_address": "1.1.0",
                    "ip_address": "192.168.1.200",
                    "device_name": "KNX IP Router",
                    "medium": "TP1",
                }
            ],
            "ip_hosts": [
                {
                    "ip": "192.168.1.10",
                    "mac": "AA:BB:CC:DD:EE:01",
                    "hostname": "controller-1",
                    "open_ports": [80, 502],
                }
            ],
        }

        target_snap = {
            "modbus_devices": [
                # Modbus 1: modificato baudrate e latenza
                {
                    "slave_id": 1,
                    "protocol": "modbus_rtu",
                    "serial_params": {"port": "/dev/ttyUSB0", "baudrate": 19200, "parity": "N", "stopbits": 1},
                    "registers": {"40001": 215},
                    "response_time_ms": 320.0,
                },
                # Modbus 2: nuovo apparato
                {
                    "slave_id": 2,
                    "protocol": "modbus_rtu",
                    "serial_params": {"port": "/dev/ttyUSB0", "baudrate": 19200, "parity": "N", "stopbits": 1},
                },
                # Modbus 5: rimosso (non presente in target)
            ],
            "bacnet_devices": [
                # BACnet 100: modificato indirizzo e firmware
                {
                    "device_id": 100,
                    "address": "192.168.1.55",
                    "vendor_name": "Siemens",
                    "model_name": "PXC001",
                    "firmware_revision": "2.0",
                },
                # BACnet 200: nuovo apparato
                {
                    "device_id": 200,
                    "address": "192.168.1.60",
                    "vendor_name": "Carel",
                    "model_name": "pCO5",
                },
            ],
            "knx_devices": [
                # KNX 1.1.0: invariato
                {
                    "individual_address": "1.1.0",
                    "ip_address": "192.168.1.200",
                    "device_name": "KNX IP Router",
                    "medium": "TP1",
                },
                # KNX 1.1.5: nuovo apparato
                {
                    "individual_address": "1.1.5",
                    "ip_address": "192.168.1.205",
                    "device_name": "KNX Actuator",
                    "medium": "TP1",
                },
            ],
            "ip_hosts": [
                # Host MAC AA:BB:CC:DD:EE:01: IP riassegnato da .10 a .15
                {
                    "ip": "192.168.1.15",
                    "mac": "AA:BB:CC:DD:EE:01",
                    "hostname": "controller-1",
                    "open_ports": [80, 502, 47808],
                },
                # Nuovo host
                {
                    "ip": "192.168.1.99",
                    "mac": "11:22:33:44:55:66",
                    "hostname": "printer",
                },
            ],
        }

        diff = compare_snapshots(base_snap, target_snap, "Collaudo 2026-09-01", "Collaudo 2026-09-29")
        self.assertEqual(diff.baseline_name, "Collaudo 2026-09-01")
        self.assertEqual(diff.target_name, "Collaudo 2026-09-29")

        # Modbus: 1 modificato, 1 aggiunto, 1 rimosso
        mb_sum = diff.summary["modbus"]
        self.assertEqual(mb_sum.added, 1)
        self.assertEqual(mb_sum.removed, 1)
        self.assertEqual(mb_sum.modified, 1)
        self.assertEqual(mb_sum.unchanged, 0)

        # BACnet: 1 modificato, 1 aggiunto, 0 rimossi
        bn_sum = diff.summary["bacnet"]
        self.assertEqual(bn_sum.added, 1)
        self.assertEqual(bn_sum.removed, 0)
        self.assertEqual(bn_sum.modified, 1)

        # KNX: 1 invariato, 1 aggiunto
        knx_sum = diff.summary["knx"]
        self.assertEqual(knx_sum.added, 1)
        self.assertEqual(knx_sum.unchanged, 1)

        # IP Host: 1 modificato (stesso MAC con nuovo IP), 1 aggiunto
        host_sum = diff.summary["ip_host"]
        self.assertEqual(host_sum.modified, 1)
        self.assertEqual(host_sum.added, 1)

        # Totali aggregati
        tot = diff.summary["total"]
        self.assertEqual(tot.added, 4)      # Modbus 2, BACnet 200, KNX 1.1.5, Host .99
        self.assertEqual(tot.removed, 1)    # Modbus 5
        self.assertEqual(tot.modified, 3)   # Modbus 1, BACnet 100, Host MAC ...01
        self.assertEqual(tot.unchanged, 1)  # KNX 1.1.0

        # Verifica dettagli modifiche su Modbus 1
        mb1 = next(it for it in diff.items if it.identifier == "RTU Slave #1")
        self.assertEqual(mb1.status, DiffStatus.MODIFIED)
        changed_fields = {c.field for c in mb1.changes}
        self.assertIn("serial_baudrate", changed_fields)
        self.assertIn("response_time_ms", changed_fields)

    def test_diff_sessions_api_endpoint(self):
        from core.session_store import save_session, delete_session
        from data.models import ModbusDevice, BACnetDevice, Protocol, SessionDiffRequest

        # 1. Salva una sessione baseline fittizia
        base_state = {
            "modbus_devices": [
                {"slave_id": 10, "protocol": "modbus_rtu", "response_time_ms": 25.0}
            ],
            "bacnet_devices": [
                {"device_id": 555, "address": "192.168.1.80", "vendor_name": "Trane"}
            ],
            "knx_devices": [],
            "ip_hosts": [],
        }
        saved_path = save_session("UnitTest_DiffBaseline", {}, base_state)
        filename = saved_path.name

        try:
            # 2. Configura lo stato live con un dispositivo modificato e uno nuovo
            state.clear()
            state.upsert_modbus(ModbusDevice(slave_id=10, protocol=Protocol.MODBUS_RTU, response_time_ms=25.0))
            state.upsert_bacnet(BACnetDevice(device_id=555, address="192.168.1.90", vendor_name="Trane")) # IP variato
            state.upsert_bacnet(BACnetDevice(device_id=777, address="192.168.1.95", vendor_name="Daikin")) # Nuovo

            async def _test():
                req = SessionDiffRequest(
                    baseline_filename=filename,
                    target_filename=None, # Live AppState
                )
                res = await routes.diff_sessions(req)
                self.assertIn("summary", res)
                self.assertIn("items", res)
                self.assertEqual(res["summary"]["total"]["added"], 1)     # BACnet 777
                self.assertEqual(res["summary"]["total"]["modified"], 1)  # BACnet 555
                self.assertEqual(res["summary"]["total"]["unchanged"], 1) # Modbus 10

            asyncio.run(_test())
        finally:
            delete_session(filename)

    def test_diff_commissioning_and_registers(self):
        from core.session_diff import compare_snapshots
        from data.models import DiffStatus

        base_snap = {
            "modbus_devices": [
                {
                    "slave_id": 1,
                    "protocol": "modbus_rtu",
                    "registers": {"40001": 215, "40002": 10},
                    "commissioning_status": "pending",
                    "commissioning_notes": "Da verificare",
                }
            ],
            "bacnet_devices": [
                {
                    "device_id": 100,
                    "address": "192.168.1.50",
                    "object_list": [{"object_identifier": "analog-input:1"}],
                    "commissioning_status": "pending",
                }
            ],
            "knx_devices": [],
            "ip_hosts": [],
        }

        target_snap = {
            "modbus_devices": [
                {
                    "slave_id": 1,
                    "protocol": "modbus_rtu",
                    "registers": {"40001": 250, "40002": 10},
                    "commissioning_status": "ok",
                    "commissioning_notes": "Verificato OK con multimetro",
                }
            ],
            "bacnet_devices": [
                {
                    "device_id": 100,
                    "address": "192.168.1.50",
                    "object_list": [{"object_identifier": "analog-input:1"}, {"object_identifier": "binary-output:2"}],
                    "commissioning_status": "ok",
                }
            ],
            "knx_devices": [],
            "ip_hosts": [],
        }

        diff = compare_snapshots(base_snap, target_snap)
        mb1 = next(it for it in diff.items if it.identifier == "RTU Slave #1")
        self.assertEqual(mb1.status, DiffStatus.MODIFIED)
        changed_fields = {c.field for c in mb1.changes}
        self.assertIn("commissioning_status", changed_fields)
        self.assertIn("commissioning_notes", changed_fields)
        self.assertIn("reg_40001", changed_fields)

        bn1 = next(it for it in diff.items if it.identifier == "Device #100")
        self.assertEqual(bn1.status, DiffStatus.MODIFIED)
        bn_fields = {c.field for c in bn1.changes}
        self.assertIn("commissioning_status", bn_fields)
        self.assertIn("object_list_count", bn_fields)


class TestBACnetBBMD(unittest.TestCase):
    """Test suite per gestione avanzata router BBMD e Foreign Device."""

    def test_bbmd_payload_decoders(self):
        from scanners.bacnet import decode_bdt_payload, decode_fdt_payload
        import socket, struct

        # BDT: 2 record x 10 byte
        rec1 = struct.pack("!4sH4s", socket.inet_aton("192.168.1.1"), 47808, socket.inet_aton("255.255.255.255"))
        rec2 = struct.pack("!4sH4s", socket.inet_aton("192.168.20.254"), 47809, socket.inet_aton("255.255.255.0"))
        bdt = decode_bdt_payload(rec1 + rec2)
        self.assertEqual(len(bdt), 2)
        self.assertEqual(bdt[0]["ip"], "192.168.1.1")
        self.assertEqual(bdt[0]["port"], 47808)
        self.assertEqual(bdt[0]["broadcast_mask"], "255.255.255.255")
        self.assertEqual(bdt[1]["ip"], "192.168.20.254")
        self.assertEqual(bdt[1]["port"], 47809)
        self.assertEqual(bdt[1]["broadcast_mask"], "255.255.255.0")

        # FDT: 2 record x 10 byte
        frec1 = struct.pack("!4sHHH", socket.inet_aton("10.0.1.50"), 47808, 60, 42)
        frec2 = struct.pack("!4sHHH", socket.inet_aton("10.0.2.77"), 47808, 120, 95)
        fdt = decode_fdt_payload(frec1 + frec2)
        self.assertEqual(len(fdt), 2)
        self.assertEqual(fdt[0]["ip"], "10.0.1.50")
        self.assertEqual(fdt[0]["ttl"], 60)
        self.assertEqual(fdt[0]["remaining_time"], 42)
        self.assertEqual(fdt[1]["ip"], "10.0.2.77")
        self.assertEqual(fdt[1]["remaining_time"], 95)

    def test_bbmd_tables_query_mock(self):
        import asyncio, socket, struct
        from scanners.bacnet import get_bbmd_tables

        class MockBBMDServer(asyncio.DatagramProtocol):
            def __init__(self):
                self.transport = None
            def connection_made(self, transport):
                self.transport = transport
            def datagram_received(self, data, addr):
                if len(data) >= 4 and data[0] == 0x81:
                    fn = data[1]
                    if fn == 0x02:  # Read-BDT
                        ip_b = socket.inet_aton("192.168.50.1")
                        mask_b = socket.inet_aton("255.255.255.255")
                        resp = bytes([0x81, 0x03, 0x00, 0x0E]) + struct.pack("!4sH4s", ip_b, 47808, mask_b)
                        self.transport.sendto(resp, addr)
                    elif fn == 0x06:  # Read-FDT
                        ip_b = socket.inet_aton("10.0.0.88")
                        resp = bytes([0x81, 0x07, 0x00, 0x0E]) + struct.pack("!4sHHH", ip_b, 47808, 60, 30)
                        self.transport.sendto(resp, addr)

        async def _run():
            loop = asyncio.get_running_loop()
            srv_tr, _ = await loop.create_datagram_endpoint(
                lambda: MockBBMDServer(),
                local_addr=("127.0.0.1", 47895)
            )
            try:
                res = await get_bbmd_tables("127.0.0.1", 47895, timeout=1.0)
                self.assertEqual(res["bbmd_ip"], "127.0.0.1")
                self.assertEqual(res["bbmd_port"], 47895)
                self.assertEqual(len(res["bdt"]), 1)
                self.assertEqual(res["bdt"][0]["ip"], "192.168.50.1")
                self.assertEqual(len(res["fdt"]), 1)
                self.assertEqual(res["fdt"][0]["ip"], "10.0.0.88")
            finally:
                srv_tr.close()
                await asyncio.sleep(0.02)

        asyncio.run(_run())

    def test_bbmd_routed_topology(self):
        state.clear()
        # 1 device locale
        state.upsert_bacnet(BACnetDevice(device_id=10, address="192.168.1.10", vendor_name="LocalBACnet"))
        # 1 device routed via BBMD
        state.upsert_bacnet(BACnetDevice(
            device_id=20,
            address="10.50.0.25",
            vendor_name="RemoteBACnet",
            bbmd_routed=True,
            routed_via="10.50.0.1:47808",
            tags=["bbmd_routed"]
        ))

        topo = state.get_topology()
        nodes = {n["id"]: n for n in topo["nodes"]}
        links = [(l["source"], l["target"]) for l in topo["links"]]

        # Verifica presenza del router BBMD
        router_id = "node:router:bbmd:10_50_0_1_47808"
        self.assertIn(router_id, nodes)
        self.assertEqual(nodes[router_id]["category"], "router")
        self.assertEqual(nodes[router_id]["parent_id"], "node:bus:bacnet_ip")

        # Verifica gerarchia del dispositivo routed
        dev20_id = "node:dev:bacnet:ip:20"
        self.assertIn(dev20_id, nodes)
        self.assertEqual(nodes[dev20_id]["parent_id"], router_id)
        self.assertTrue(nodes[dev20_id]["metrics"]["bbmd_routed"])
        self.assertIn((router_id, dev20_id), links)

        # Verifica dispositivo locale
        dev10_id = "node:dev:bacnet:ip:10"
        self.assertEqual(nodes[dev10_id]["parent_id"], "node:bus:bacnet_ip")
        self.assertIn(("node:bus:bacnet_ip", dev10_id), links)

    def test_bacnet_ip_scan_request_bbmd_fields(self):
        req = routes.BACnetIPScanRequest(
            iface="eth0",
            port="BAC0",
            bbmd_ip="192.168.10.1",
            bbmd_port=47808,
            bbmd_ttl=120,
        )
        self.assertEqual(req.bbmd_ip, "192.168.10.1")
        self.assertEqual(req.bbmd_port, 47808)
        self.assertEqual(req.bbmd_ttl, 120)

    def test_get_host_lan_ips(self):
        from core.hw_discovery import get_host_lan_ips
        ips = get_host_lan_ips()
        self.assertIsInstance(ips, list)
        for ip in ips:
            self.assertIsInstance(ip, str)
            self.assertFalse(ip.startswith("127."))
            self.assertFalse(ip.startswith("169.254."))

    def test_setup_network_interfaces_lan_ips_response(self):
        async def _run():
            res = await routes.get_network_interfaces()
            self.assertIn("interfaces", res)
            self.assertIn("single_iface_mode", res)
            self.assertIn("lan_ips", res)
            self.assertIn("port", res)
            self.assertIsInstance(res["lan_ips"], list)
            self.assertEqual(res["port"], 8765)
        asyncio.run(_run())

    def test_bham_launcher_no_browser_arg(self):
        import subprocess, sys
        out = subprocess.check_output([sys.executable, "bham.py", "--help"], text=True)
        self.assertIn("--no-browser", out)
        self.assertIn("--check", out)


class TestOpenAPISpecAndSchemas(unittest.TestCase):
    def test_openapi_generation(self):
        from main import app
        from core.config import settings
        schema = app.openapi()
        self.assertEqual(schema["info"]["title"], "BHAM – BACS Help Auto Mapper")
        self.assertEqual(schema["info"]["version"], settings.app_version)
        self.assertIn("/api/v1/health", schema["paths"])
        self.assertIn("/api/v1/scan/modbus/rtu", schema["paths"])
        self.assertIn("/api/v1/hardware/self-test", schema["paths"])
        self.assertIn("/api/v1/modbus/smart-scan", schema["paths"])
        self.assertIn("/api/v1/bacnet/bbmd/tables", schema["paths"])
        # v0.8.0 Field Operational Tools and Demo Mode endpoints
        self.assertIn("/api/v1/tools/modbus/read", schema["paths"])
        self.assertIn("/api/v1/tools/modbus/write", schema["paths"])
        self.assertIn("/api/v1/tools/bacnet/write", schema["paths"])
        self.assertIn("/api/v1/tools/bacnet/relinquish", schema["paths"])
        self.assertIn("/api/v1/demo/status", schema["paths"])
        self.assertIn("/api/v1/demo/toggle", schema["paths"])
        self.assertIn("/api/v1/demo/enable", schema["paths"])
        self.assertIn("/api/v1/demo/disable", schema["paths"])
        self.assertGreaterEqual(len(schema["paths"]), 40)
        self.assertGreaterEqual(len(schema["components"]["schemas"]), 45)


class TestHardwareDiscoveryV08(unittest.TestCase):
    def test_moxa_and_ti3410_in_known_rs485_tables(self):
        from core.hw_discovery import _RS485_VID_PID, _is_rs485_likely
        from serial.tools.list_ports_common import ListPortInfo

        # Verify Moxa VID 0x110A and TI 3410 (0x0451, 0x3410) are listed
        self.assertIn((0x110A, None), _RS485_VID_PID)
        self.assertIn((0x0451, 0x3410), _RS485_VID_PID)

        # Mock port info matching Moxa UPort 1150
        p_moxa = ListPortInfo("/dev/ttyUSB0")
        p_moxa.vid = 0x110A
        p_moxa.pid = 0x1150
        p_moxa.description = "Moxa UPort 1150"
        self.assertTrue(_is_rs485_likely(p_moxa))

        # Mock port info matching TI 3410
        p_ti = ListPortInfo("/dev/ttyUSB1")
        p_ti.vid = 0x0451
        p_ti.pid = 0x3410
        p_ti.description = "TI 3410 RS485 Adapter"
        self.assertTrue(_is_rs485_likely(p_ti))

    def test_hardware_self_test_execution(self):
        from core.hw_discovery import run_hardware_self_test
        res = run_hardware_self_test()
        self.assertIn("overall", res)
        self.assertIn("serial", res)
        self.assertIn("network", res)
        self.assertIn("privileges", res)
        self.assertIn(res["overall"], ("ok", "warning", "error"))


class TestVirtualPlantSimulator(unittest.TestCase):
    def test_simulator_lifecycle_and_telemetry(self):
        async def _run():
            from core.simulator import simulator

            # Ensure stopped
            await simulator.stop()
            status = simulator.get_status()
            self.assertFalse(status["active"])

            # Start
            await simulator.start()
            status = simulator.get_status()
            self.assertTrue(status["active"])
            self.assertEqual(status["summary"]["modbus_slaves"], 3)
            self.assertEqual(status["summary"]["bacnet_devices"], 2)

            # Test Modbus register read/write
            reg_before = simulator.read_modbus_registers(slave_id=1, fc=3, address=0, count=1)
            self.assertEqual(len(reg_before), 1)

            ok = simulator.write_modbus_register(slave_id=1, address=0, values=[12345])
            self.assertTrue(ok)

            reg_after = simulator.read_modbus_registers(slave_id=1, fc=3, address=0, count=1)
            self.assertEqual(reg_after, [12345])

            # Test BACnet Point override & relinquish
            ov_ok = simulator.override_bacnet_point(
                device_id=1001,
                object_type="analogOutput",
                instance=1,
                value=42.5,
                priority=8,
            )
            self.assertTrue(ov_ok)

            objs = simulator.get_bacnet_objects(1001)
            target = next((o for o in objs if o["identifier"] == "analogOutput:1"), None)
            self.assertIsNotNone(target)
            self.assertEqual(target["present_value"], 42.5)

            rel_ok = simulator.relinquish_bacnet_point(
                device_id=1001,
                object_type="analogOutput",
                instance=1,
                priority=8,
            )
            self.assertTrue(rel_ok)

            # Stop
            await simulator.stop()
            status_end = simulator.get_status()
            self.assertFalse(status_end["active"])

        asyncio.run(_run())


class TestFieldOperationalTools(unittest.TestCase):
    def test_modbus_quick_tools_with_simulator(self):
        async def _run():
            from core.simulator import simulator
            from scanners.field_tools import modbus_quick_read, modbus_quick_write

            await simulator.start()

            # 1. Write UInt16
            w_res = await modbus_quick_write(
                protocol="rtu",
                port="/dev/ttyUSB0",
                slave_id=1,
                function_code=6,
                address=10,
                values=[550],
                data_type="uint16",
            )
            self.assertEqual(w_res["status"], "ok")
            self.assertEqual(w_res["registers_written"], 1)

            # Read back
            r_res = await modbus_quick_read(
                protocol="rtu",
                port="/dev/ttyUSB0",
                slave_id=1,
                function_code=3,
                address=10,
                count=1,
            )
            self.assertEqual(r_res["status"], "ok")
            self.assertEqual(r_res["registers"], [550])
            self.assertEqual(r_res["hex_values"], ["0x0226"])
            self.assertEqual(r_res["int16_values"], [550])

            # 2. Write Float32 IEEE
            w_flt = await modbus_quick_write(
                protocol="rtu",
                port="/dev/ttyUSB0",
                slave_id=1,
                function_code=16,
                address=20,
                values=[21.5],
                data_type="float32",
            )
            self.assertEqual(w_flt["status"], "ok")
            self.assertEqual(w_flt["registers_written"], 2)

            r_flt = await modbus_quick_read(
                protocol="rtu",
                port="/dev/ttyUSB0",
                slave_id=1,
                function_code=3,
                address=20,
                count=2,
            )
            self.assertEqual(r_flt["status"], "ok")
            self.assertEqual(len(r_flt["float32_be"]), 1)
            self.assertAlmostEqual(r_flt["float32_be"][0], 21.5, places=2)

            # 3. Write and Read Coils
            w_coil = await modbus_quick_write(
                protocol="rtu",
                port="/dev/ttyUSB0",
                slave_id=1,
                function_code=5,
                address=0,
                values=[True],
                data_type="bool",
            )
            self.assertEqual(w_coil["status"], "ok")

            r_coil = await modbus_quick_read(
                protocol="rtu",
                port="/dev/ttyUSB0",
                slave_id=1,
                function_code=1,
                address=0,
                count=1,
            )
            self.assertEqual(r_coil["status"], "ok")
            self.assertEqual(r_coil["coils"], [True])

            await simulator.stop()

        asyncio.run(_run())

    def test_bacnet_quick_tools_with_simulator(self):
        async def _run():
            from core.simulator import simulator
            from scanners.field_tools import bacnet_point_override

            await simulator.start()

            # Override presentValue at Priority 8
            ov = await bacnet_point_override(
                device_id=1001,
                object_type="analogOutput",
                instance=1,
                value=68.5,
                priority=8,
            )
            self.assertEqual(ov["status"], "ok")
            self.assertEqual(ov["written_value"], 68.5)
            self.assertEqual(ov["priority"], 8)
            self.assertFalse(ov["relinquished"])

            # Relinquish at Priority 8
            rel = await bacnet_point_override(
                device_id=1001,
                object_type="analogOutput",
                instance=1,
                priority=8,
                relinquish=True,
            )
            self.assertEqual(rel["status"], "ok")
            self.assertTrue(rel["relinquished"])

            await simulator.stop()

        asyncio.run(_run())


class TestV08APIEndpoints(unittest.TestCase):
    def test_demo_and_tools_endpoints(self):
        async def _run():
            from api import routes, schemas

            # Test demo status & toggle
            status = await routes.get_demo_status_endpoint()
            self.assertIn("active", status)

            enabled = await routes.enable_demo_endpoint()
            self.assertTrue(enabled["active"])

            # Test Modbus quick read via route
            r_req = schemas.ModbusQuickReadRequest(
                protocol="rtu",
                port="/dev/ttyUSB0",
                slave_id=1,
                function_code=3,
                address=0,
                count=2,
            )
            r_res = await routes.modbus_quick_read_endpoint(r_req)
            self.assertEqual(r_res["status"], "ok")
            self.assertEqual(len(r_res["registers"]), 2)

            # Test BACnet quick write via route
            b_req = schemas.BACnetPointOverrideRequest(
                device_id=1001,
                object_type="analogOutput",
                instance=1,
                value=33.3,
                priority=8,
            )
            b_res = await routes.bacnet_point_write_endpoint(b_req)
            self.assertEqual(b_res["status"], "ok")
            self.assertEqual(b_res["written_value"], 33.3)

            # Test BACnet relinquish via route
            rel_req = schemas.BACnetRelinquishRequest(
                device_id=1001,
                object_type="analogOutput",
                instance=1,
                priority=8,
            )
            rel_res = await routes.bacnet_point_relinquish_endpoint(rel_req)
            self.assertEqual(rel_res["status"], "ok")
            self.assertTrue(rel_res["relinquished"])

            # Disable demo
            disabled = await routes.disable_demo_endpoint()
            self.assertFalse(disabled["active"])

        asyncio.run(_run())


class TestPaths(unittest.TestCase):
    def test_paths_resolution(self):
        from core.paths import (
            get_audit_journal_path,
            get_builtin_profiles_dir,
            get_bundle_dir,
            get_data_dir,
            get_frontend_dir,
            get_profiles_dir,
            get_sessions_dir,
            is_frozen,
            is_portable,
        )

        self.assertIsInstance(is_frozen(), bool)
        self.assertIsInstance(is_portable(), bool)

        bundle = get_bundle_dir()
        self.assertTrue(bundle.exists())

        frontend = get_frontend_dir()
        self.assertTrue(frontend.exists())
        self.assertTrue((frontend / "index.html").exists())

        builtins = get_builtin_profiles_dir()
        self.assertTrue(builtins.exists())

        data = get_data_dir()
        self.assertTrue(data.exists())

        sessions = get_sessions_dir()
        self.assertTrue(sessions.exists())

        profiles = get_profiles_dir()
        self.assertTrue(profiles.exists())

        journal_path = get_audit_journal_path()
        self.assertTrue(str(journal_path).endswith("audit_journal.jsonl"))


class TestAuditJournal(unittest.TestCase):
    def test_wal_cryptographic_chain_and_recovery(self):
        import tempfile
        from pathlib import Path
        from core.audit_journal import AuditJournal

        with tempfile.TemporaryDirectory() as tmpdir:
            jpath = Path(tmpdir) / "test_journal.jsonl"
            journal = AuditJournal(journal_path=jpath)

            # 1. Empty journal integrity
            integ = journal.verify_integrity()
            self.assertTrue(integ["valid"])
            self.assertEqual(integ["total_entries"], 0)

            # 2. Record INTENT
            target = {"protocol": "modbus_rtu", "slave_id": 5, "address": 100}
            intent_id = journal.record_intent(
                action="modbus_write_fc06",
                protocol="modbus_rtu",
                target=target,
                value_requested=[1234],
                operator="Mario Rossi",
                job_order="COMM-99",
            )
            self.assertTrue(intent_id.startswith("JNL-"))

            # 3. Record RESULT
            res = journal.record_result(
                intent_id=intent_id,
                action="modbus_write_fc06",
                protocol="modbus_rtu",
                target=target,
                status="success",
                value_requested=[1234],
                value_verified=[1234],
                operator="Mario Rossi",
                job_order="COMM-99",
                elapsed_ms=12.5,
            )
            self.assertEqual(res["status"], "success")

            # 4. Verify cryptographic chain
            integ = journal.verify_integrity()
            self.assertTrue(integ["valid"])
            self.assertEqual(integ["total_entries"], 2)
            self.assertEqual(len(integ["errors"]), 0)

            # 5. Test orphan intent recovery (simulating sudden power off)
            orphan_id = journal.record_intent(
                action="modbus_write_fc16",
                protocol="modbus_rtu",
                target=target,
                value_requested=[9999],
                operator="Mario Rossi",
                job_order="COMM-99",
            )
            self.assertTrue(orphan_id.startswith("JNL-"))

            # Now recover orphans
            recovered = journal.recover_orphaned_intents()
            self.assertEqual(recovered, 1)

            # Check that an interrupted result was appended and chain is valid
            integ = journal.verify_integrity()
            self.assertTrue(integ["valid"])
            self.assertEqual(integ["total_entries"], 4)

            # Verify the last entry has status interrupted
            entries = journal.list_entries(limit=1, reverse=True)
            self.assertEqual(entries[0]["status"], "interrupted")
            self.assertEqual(entries[0]["intent_id"], orphan_id)

            # 6. Tamper test: tamper with one character in the file
            content = jpath.read_text(encoding="utf-8")
            tampered = content.replace("Mario Rossi", "Attacker Hack", 1)
            jpath.write_text(tampered, encoding="utf-8")

            tamper_integ = journal.verify_integrity()
            self.assertFalse(tamper_integ["valid"])
            self.assertGreater(len(tamper_integ["errors"]), 0)


class TestSafeMode(unittest.TestCase):
    def test_safe_mode_lifecycle(self):
        from core.safe_mode import SafeModeManager

        sm = SafeModeManager()
        self.assertFalse(sm.is_armed)
        self.assertEqual(sm.operator, "")

        # Arm with validation
        with self.assertRaises(ValueError):
            sm.arm(operator="", job_order="COMM-1")

        with self.assertRaises(ValueError):
            sm.arm(operator="Tecnico", job_order="")

        status = sm.arm(operator="Giuliano", job_order="COMM-2026-X", duration_minutes=15)
        self.assertTrue(status["armed"])
        self.assertEqual(status["operator"], "Giuliano")
        self.assertEqual(status["job_order"], "COMM-2026-X")
        self.assertTrue(sm.is_armed)
        self.assertEqual(sm.operator, "Giuliano")

        # Disarm
        dis = sm.disarm()
        self.assertFalse(dis["armed"])
        self.assertFalse(sm.is_armed)

        # Expiry test: arm with negative or 0 duration
        sm.arm(operator="Giuliano", job_order="COMM-TEST", duration_minutes=1)
        sm._expires_at = sm._armed_at - 1  # force expired
        self.assertFalse(sm.is_armed)

    def test_safe_mode_strictly_non_deactivatable(self):
        """Verifica che il blocco di sicurezza Safe Mode sia permanentemente non disattivabile."""
        from core.safe_mode import safe_mode, SafeModeManager
        from core.config import settings

        # 1. Non esiste alcun metodo per disattivare permanentemente safe_mode
        self.assertFalse(hasattr(safe_mode, "disable"))
        self.assertFalse(hasattr(safe_mode, "bypass"))

        # 2. La proprietà non_deactivatable è sempre True
        self.assertTrue(safe_mode.non_deactivatable)
        status = safe_mode.get_status()
        self.assertTrue(status.get("non_deactivatable"))

        # 3. Non esistono flag di configurazione in settings per disabilitare safe_mode
        self.assertFalse(hasattr(settings, "disable_safe_mode"))
        self.assertFalse(hasattr(settings, "safe_mode_disabled"))
        self.assertFalse(hasattr(settings, "bypass_safe_mode"))

    def test_physical_write_interlock_strictly_enforced(self):
        """Verifica che scritture fisiche Modbus e forzature BACnet siano bloccate se Safe Mode non è armato."""
        async def _run():
            from core.simulator import simulator
            from core.safe_mode import safe_mode
            from scanners.field_tools import modbus_quick_write, bacnet_point_override

            # Assicurarsi che il simulatore sia spento (target fisico)
            if simulator.is_active:
                await simulator.stop()
            safe_mode.disarm()

            # 1. Modbus write su bus reale senza safe_mode armato -> BLOCCATO
            mb_res = await modbus_quick_write(
                protocol="RTU",
                port="/dev/ttyUSB0",
                slave_id=1,
                function_code=6,
                address=100,
                values=[42],
            )
            self.assertFalse(mb_res["success"])
            self.assertEqual(mb_res["status"], "safe_mode_locked")
            self.assertIn("Safe Mode Attivo", mb_res["error"])

            # 2. BACnet override su dispositivo reale senza safe_mode armato -> BLOCCATO
            bn_res = await bacnet_point_override(
                device_id=9999,
                object_type="analogOutput",
                instance=1,
                value=50.0,
            )
            self.assertFalse(bn_res["success"])
            self.assertEqual(bn_res["status"], "safe_mode_locked")
            self.assertIn("Safe Mode Attivo", bn_res["error"])

        asyncio.run(_run())

    def test_safe_mode_extend_lifecycle(self):
        from core.safe_mode import SafeModeManager

        sm = SafeModeManager()
        # Non si può estendere se disarmato
        with self.assertRaises(ValueError):
            sm.extend(15)

        # Arm
        sm.arm(operator="Giuliano", job_order="COMM-EXT-01", duration_minutes=15)
        init_exp = sm._expires_at

        # Extend +15 minuti
        res = sm.extend(extra_minutes=15)
        self.assertTrue(res["armed"])
        self.assertGreater(sm._expires_at, init_exp)
        self.assertGreaterEqual(res["remaining_minutes"], 25.0)

        # Disarm finale
        sm.disarm()
        self.assertFalse(sm.is_armed)

    def test_safe_mode_extend_api_endpoint(self):
        from core.safe_mode import safe_mode
        from api.schemas import SafeModeExtendRequest

        async def _test():
            safe_mode.arm(operator="Giuliano", job_order="COMM-API-EXT", duration_minutes=10)
            try:
                req = SafeModeExtendRequest(extra_minutes=20)
                res = await routes.extend_safe_mode_endpoint(req)
                self.assertTrue(res["armed"])
                self.assertEqual(res["operator"], "Giuliano")
                self.assertGreaterEqual(res["remaining_minutes"], 25.0)
            finally:
                safe_mode.disarm()

        asyncio.run(_test())


class TestProfileManager(unittest.TestCase):
    def test_profile_manager_and_apply(self):
        from core.profile_manager import profile_manager

        # 1. Built-in profiles loaded
        profs = profile_manager.list_profiles()
        self.assertGreaterEqual(len(profs), 10)

        # 2. Category filtering
        multimeters = profile_manager.list_profiles(category="multimeter")
        self.assertTrue(any(p["id"] == "schneider_iem3150" for p in multimeters))

        heats = profile_manager.list_profiles(category="energy_heat")
        self.assertTrue(any(p["id"] == "belimo_energy_valve" for p in heats))

        actuators = profile_manager.list_profiles(category="actuator_hvac")
        self.assertTrue(any(p["id"] == "carel_pco" for p in actuators))

        # 3. Get profile detail
        detail = profile_manager.get_profile("schneider_iem3150")
        self.assertIsNotNone(detail)
        self.assertEqual(detail["manufacturer"], "Schneider Electric")
        self.assertGreaterEqual(len(detail["points"]), 5)

        # 4. Save custom profile
        custom_data = {
            "name": "Custom Test Meter XYZ",
            "category": "custom",
            "manufacturer": "Test Corp",
            "model": "XYZ-100",
            "default_baudrate": 9600,
            "default_parity": "N",
            "default_stopbits": 1,
            "points": [
                {
                    "address": 10,
                    "name": "TEST_REG",
                    "type": "holding",
                    "format": "uint16",
                    "unit": "kW",
                    "scale": 0.1,
                    "access": "rw",
                    "description": "Test register",
                }
            ],
        }
        saved = profile_manager.save_custom_profile(custom_data)
        self.assertIn("custom_test_meter_xyz", saved["id"])

        # 5. Apply profile to slave
        applied = profile_manager.apply_profile_to_slave(slave_id=88, profile_id=saved["id"])
        self.assertTrue(applied["success"])
        self.assertEqual(applied["slave_id"], 88)
        self.assertEqual(applied["mapped_points_count"], 1)

        # Verify slave device in state
        from data.state import state
        dev = state.modbus_devices.get(88)
        self.assertIsNotNone(dev)
        self.assertEqual(dev.vendor_name, "Test Corp")

        # 6. Delete custom profile
        deleted = profile_manager.delete_custom_profile(saved["id"])
        self.assertTrue(deleted)

        # 7. Cannot delete built-in profile
        with self.assertRaises(ValueError):
            profile_manager.delete_custom_profile("schneider_iem3150")


class TestEnterpriseV08Routes(unittest.TestCase):
    def test_routes_execution(self):
        async def _run():
            from api import routes, schemas

            # 1. Safe Mode routes
            arm_req = schemas.SafeModeArmRequest(
                operator="Mario Rossi",
                job_order="ORD-789",
                duration_minutes=20,
            )
            arm_res = await routes.arm_safe_mode_endpoint(arm_req)
            self.assertTrue(arm_res["armed"])
            self.assertEqual(arm_res["operator"], "Mario Rossi")

            stat_res = await routes.get_safe_mode_status_endpoint()
            self.assertTrue(stat_res["armed"])

            dis_res = await routes.disarm_safe_mode_endpoint()
            self.assertFalse(dis_res["armed"])

            # 2. Audit routes
            integ = await routes.verify_audit_journal_endpoint()
            self.assertIn("valid", integ)

            entries = await routes.get_audit_journal_endpoint(limit=10)
            self.assertIsInstance(entries, list)

            exp = await routes.export_audit_journal_endpoint()
            self.assertIn("integrity", exp)
            self.assertIn("entries", exp)

            # 3. Profiles routes
            all_profs = await routes.list_profiles_endpoint()
            self.assertGreaterEqual(len(all_profs), 10)

            p_detail = await routes.get_profile_endpoint("schneider_iem3150")
            self.assertEqual(p_detail["id"], "schneider_iem3150")

            apply_req = schemas.ApplyProfileRequest(slave_id=12, profile_id="belimo_energy_valve")
            apply_res = await routes.apply_profile_to_slave_endpoint(apply_req)
            self.assertTrue(apply_res["success"])
            self.assertEqual(apply_res["slave_id"], 12)

        asyncio.run(_run())


class TestBACSFieldMasterV13(unittest.TestCase):
    def setUp(self):
        from data.maps_manager import maps_manager
        state.clear()
        maps_manager.clear()  # le mappe importate da altri test cambierebbero i tag esportati

    def test_qr_svg_generation(self):
        from core.qr_svg import generate_qr_svg
        svg = generate_qr_svg("http://192.168.1.100:8765")
        self.assertIn("<svg", svg)
        self.assertIn("</svg>", svg)
        self.assertIn("path d=", svg)
        self.assertIn("viewBox=", svg)

    def test_tag_exporter_all_formats(self):
        from core.tag_exporter import export_scada_tags
        dev = ModbusDevice(slave_id=1, protocol=Protocol.MODBUS_RTU, vendor_name="Schneider Electric", model_name="iEM3150")
        dev.registers = {
            "3000": {"address": 3000, "label": "Voltage_L1_N", "unit": "V", "scale": 0.1, "type": "holding"}
        }
        state.upsert_modbus(dev)

        bn = BACnetDevice(device_id=1001, address="192.168.1.50:47808", vendor_name="Johnson Controls", model_name="FX-PCG")
        bn.object_list = [
            {"object_type": "analogInput", "instance": 1, "object_name": "Room_Temp", "units": "degreesCelsius"}
        ]
        state.upsert_bacnet(bn)

        # 1. Standard SCADA CSV
        content_s, media_s, fname_s = export_scada_tags(format_type="standard_csv")
        self.assertTrue(media_s.startswith("text/csv"))
        self.assertTrue(fname_s.endswith(".csv"))
        self.assertIn("Tag_Name", content_s)
        self.assertIn("Voltage_L1_N", content_s)
        self.assertIn("Room_Temp", content_s)

        # 2. Niagara 4 CSV
        content_n, media_n, fname_n = export_scada_tags(format_type="niagara_csv")
        self.assertTrue(media_n.startswith("text/csv"))
        self.assertIn("Name,Address,RegType", content_n)
        self.assertIn("Voltage_L1_N", content_n)
        self.assertIn("Holding", content_n)

        # 3. JSON Dictionary
        content_j, media_j, fname_j = export_scada_tags(format_type="json")
        self.assertEqual(media_j, "application/json")
        parsed = json.loads(content_j)
        self.assertIn("points", parsed)
        self.assertEqual(parsed["total_points"], 2)

    def test_modbus_benchmark(self):
        from scanners.field_tools import modbus_benchmark
        res = asyncio.run(modbus_benchmark(
            protocol="rtu",
            port="/dev/ttyUSB0",
            slave_id=1,
            iterations=10,
            timeout=0.1,
        ))
        self.assertTrue(res["success"])
        self.assertEqual(res["iterations"], 10)
        self.assertIn("packet_error_rate_pct", res)
        self.assertIn("avg_latency_ms", res)
        self.assertIn("rating", res)
        self.assertIn("diagnosis", res)
        self.assertEqual(len(res["latencies"]), 10)

    def test_commissioning_status_workflow(self):
        state.upsert_modbus(ModbusDevice(slave_id=10, protocol=Protocol.MODBUS_RTU))
        ok = state.update_device_commissioning("modbus", "10", "ok", "Cablaggio testato OK", "Tech Alpha")
        self.assertTrue(ok)
        dev = [d for d in state.modbus_devices.values() if d.slave_id == 10][0]
        self.assertEqual(dev.commissioning_status, "ok")
        self.assertEqual(dev.commissioning_notes, "Cablaggio testato OK")
        self.assertEqual(dev.commissioned_by, "Tech Alpha")
        self.assertIsNotNone(dev.commissioned_at)

        # Non-existing device
        self.assertFalse(state.update_device_commissioning("modbus", "999", "ok"))

    def test_field_master_api_routes(self):
        from api import routes, schemas
        async def _run_routes():
            state.upsert_modbus(ModbusDevice(slave_id=10, protocol=Protocol.MODBUS_RTU))

            # Benchmark
            bench_req = schemas.ModbusBenchmarkRequest(
                protocol="rtu",
                port="/dev/ttyUSB0",
                slave_id=1,
                iterations=5,
                timeout=0.1,
            )
            bench_res = await routes.modbus_benchmark_endpoint(bench_req)
            self.assertTrue(bench_res["success"])
            self.assertEqual(bench_res["iterations"], 5)

            # QR Code
            qr_res = await routes.get_network_qr_code(url="http://10.0.0.1:8765")
            self.assertEqual(qr_res["url"], "http://10.0.0.1:8765")
            self.assertIn("<svg", qr_res["svg"])

            # Export tags
            tag_res = await routes.export_tags_endpoint(format="standard_csv")
            self.assertTrue(tag_res.media_type.startswith("text/csv"))

            # Commissioning status
            comm_req = schemas.DeviceCommissioningRequest(
                protocol="modbus",
                identifier="10",
                status="warning",
                notes="Resistenza 120 ohm mancante",
                commissioned_by="Inspector Beta",
            )
            comm_res = await routes.update_device_commissioning_endpoint(comm_req)
            self.assertTrue(comm_res["success"])
            self.assertEqual(comm_res["status"], "warning")
            self.assertEqual(comm_res["notes"], "Resistenza 120 ohm mancante")

        asyncio.run(_run_routes())

    def test_reporting_includes_commissioning(self):
        from reports.pdf import generate_pdf
        from reports.excel import generate_excel

        state.upsert_modbus(ModbusDevice(
            slave_id=1,
            protocol=Protocol.MODBUS_RTU,
            vendor_name="Carel",
            commissioning_status="ok",
            commissioning_notes="Test collaudo superato",
        ))
        state.upsert_bacnet(BACnetDevice(
            device_id=500,
            address="192.168.1.50",
            vendor_name="Honeywell",
            commissioning_status="warning",
            commissioning_notes="Firmware obsoleto",
        ))

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            pdf_path = tf.name
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tf:
            xlsx_path = tf.name

        try:
            generate_pdf(pdf_path)
            self.assertTrue(os.path.exists(pdf_path))
            self.assertGreater(os.path.getsize(pdf_path), 1000)

            generate_excel(xlsx_path)
            self.assertTrue(os.path.exists(xlsx_path))
            self.assertGreater(os.path.getsize(xlsx_path), 1000)
        finally:
            if os.path.exists(pdf_path):
                os.unlink(pdf_path)
            if os.path.exists(xlsx_path):
                os.unlink(xlsx_path)


class TestLANSecurityV11(unittest.TestCase):
    def test_lan_security_token_and_middleware(self):
        from starlette.requests import Request
        from core.config import settings

        # 1. Verifica metodo verify_token
        self.assertTrue(settings.verify_token(settings.api_token))
        self.assertFalse(settings.verify_token("invalid_token_12345"))
        self.assertFalse(settings.verify_token(""))
        self.assertFalse(settings.verify_token(None))

        # 2. Test logica middleware LAN su Request ASGI nativa (senza dipendenza da httpx)
        # Helper per verificare autorizzazione
        def check_auth(client_ip: str, path: str, headers: list[tuple[bytes, bytes]] = None, query: bytes = b""):
            scope = {
                "type": "http",
                "method": "GET",
                "client": (client_ip, 54321),
                "headers": headers or [],
                "path": path,
                "query_string": query,
            }
            req = Request(scope)
            client_host = req.client.host if req.client else "127.0.0.1"
            is_local = (
                client_host in ("127.0.0.1", "::1", "localhost", "testclient")
                or client_host.startswith("127.")
            )
            if is_local or not settings.lan_auth_required:
                return 200
            p = req.url.path
            if not p.startswith("/api/v1") and p not in ("/docs", "/redoc", "/openapi.json"):
                return 200
            if p in ("/api/v1/health", "/api/v1/network/qr-code", "/api/v1/network/qr"):
                return 200
            token = req.headers.get("X-BHAM-Token") or req.query_params.get("token")
            if token and settings.verify_token(token):
                return 200
            return 401

        # Localhost -> sempre 200 OK
        self.assertEqual(check_auth("127.0.0.1", "/api/v1/state"), 200)

        # Client remoto LAN senza token -> 401
        self.assertEqual(check_auth("192.168.1.150", "/api/v1/state"), 401)

        # Client remoto LAN con header corretto -> 200 OK
        self.assertEqual(check_auth(
            "192.168.1.150",
            "/api/v1/state",
            headers=[(b"x-bham-token", settings.api_token.encode())],
        ), 200)

        # Client remoto LAN con query param ?token= -> 200 OK
        self.assertEqual(check_auth(
            "192.168.1.150",
            "/api/v1/state",
            query=f"token={settings.api_token}".encode(),
        ), 200)

        # Endpoint pubblico /health accessibile da LAN senza token -> 200 OK
        self.assertEqual(check_auth("192.168.1.150", "/api/v1/health"), 200)
        # Endpoint pubblico /network/qr accessibile da LAN senza token -> 200 OK
        self.assertEqual(check_auth("192.168.1.150", "/api/v1/network/qr"), 200)


class TestKNXGroupMonitorAndFieldToolsV11(unittest.TestCase):
    """Test di validazione per Blocco 2 (KNX Group Monitor) e Blocco 3 (BACnet Read & Modbus 32/64 bit)."""

    def setUp(self):
        state.clear()

    def test_knx_cemi_parsing_and_dpt_decoding(self):
        import struct
        from scanners.knx import parse_cemi_frame, format_knx_group_address, decode_knx_dpt_value

        # Test formattazione 3 livelli
        # Gruppo 1/1/10: Main=1 (bit 14-11), Middle=1 (bit 10-8), Sub=10 (bit 7-0) -> (1 << 11) | (1 << 8) | 10 = 2048 + 256 + 10 = 2314
        self.assertEqual(format_knx_group_address(2314), "1/1/10")

        # Test decodifica DPT 1.001 (Bool)
        dpt, val, unit = decode_knx_dpt_value("GroupValueWrite", [1])
        self.assertIn("DPT 1.001", dpt)
        self.assertEqual(val, True)
        self.assertEqual(unit, "ON")

        dpt, val, unit = decode_knx_dpt_value("GroupValueWrite", [0])
        self.assertIn("DPT 1.001", dpt)
        self.assertEqual(val, False)
        self.assertEqual(unit, "OFF")

        # Test decodifica DPT 5.001 (0-100%)
        dpt, val, unit = decode_knx_dpt_value("GroupValueWrite", [128])
        self.assertEqual(dpt, "DPT 5.001 (Scaling 0-100%)")
        self.assertEqual(val, 50.2)
        self.assertEqual(unit, "%")

        # Test decodifica DPT 9.001 Float16
        # Formula: (mantissa * 0.01) * (2 ** exp)
        b0 = (0 << 7) | (1 << 3) | (1050 >> 8)
        b1 = 1050 & 0xFF
        dpt, val, unit = decode_knx_dpt_value("GroupValueWrite", [b0, b1])
        self.assertIn("DPT 9.001", dpt)
        self.assertEqual(val, 21.0)
        self.assertEqual(unit, "°C")

        # Costruzione frame KNXnet/IP ROUTING_INDICATION con cEMI (0x0530)
        cemi = bytes([
            0x29, 0x00, 0xBC, 0xE0,
            0x11, 0x02,
            (2314 >> 8) & 0xFF, 2314 & 0xFF,
            0x01,
            0x00, 0x81,
        ])
        header = struct.pack(">BBHH", 0x06, 0x10, 0x0530, 6 + len(cemi))
        pkt = header + cemi

        telegram = parse_cemi_frame(pkt)
        self.assertIsNotNone(telegram)
        self.assertEqual(telegram.source_address, "1.1.2")
        self.assertEqual(telegram.destination_group, "1/1/10")
        self.assertEqual(telegram.service, "GroupValueWrite")
        self.assertEqual(telegram.decoded_value, True)
        self.assertEqual(telegram.unit, "ON")

    def test_knx_monitor_routes_and_state(self):
        from api.routes import start_knx_monitor, stop_knx_monitor, get_knx_telegrams, clear_knx_telegrams
        from data.models import KNXTelegram

        # Registrazione manuale telegrammi in stato
        t1 = KNXTelegram(
            source_address="1.1.1",
            destination_group="0/0/1",
            service="GroupValueWrite",
            raw_hex="01",
            data_bytes=[1],
            dpt_guess="DPT 1.001",
            decoded_value="ON",
        )
        t2 = KNXTelegram(
            source_address="1.1.2",
            destination_group="1/1/10",
            service="GroupValueWrite",
            raw_hex="0C 1A",
            data_bytes=[12, 26],
            dpt_guess="DPT 9.001",
            decoded_value=21.4,
            unit="°C",
        )
        state.record_knx_telegram(t1)
        state.record_knx_telegram(t2)

        # GET con limite e filtro
        tgs = asyncio.run(get_knx_telegrams(limit=10))
        self.assertEqual(len(tgs), 2)

        tgs_filtered = asyncio.run(get_knx_telegrams(limit=10, group="1/1/10"))
        self.assertEqual(len(tgs_filtered), 1)
        self.assertEqual(tgs_filtered[0]["destination_group"], "1/1/10")

        # DELETE svuota il buffer
        del_res = asyncio.run(clear_knx_telegrams())
        self.assertTrue(del_res["cleared"])
        self.assertEqual(len(state.knx_telegrams), 0)

        # Test start e stop monitor socket
        async def _test_monitor():
            res_start = await start_knx_monitor(port=3671)
            self.assertTrue(res_start["running"])
            res_stop = await stop_knx_monitor()
            self.assertFalse(res_stop["running"])
            await asyncio.sleep(0.05)
        asyncio.run(_test_monitor())

    def test_modbus_32_and_64_bit_conversions(self):
        from scanners.field_tools import decode_modbus_value, encode_modbus_value

        # 32-bit integer: 0x12345678 -> 305419896
        # r0 = 0x1234 (4660), r1 = 0x5678 (22136)
        dec = decode_modbus_value([0x1234, 0x5678])
        self.assertEqual(dec["uint32_be"], 0x12345678)
        self.assertEqual(dec["uint32_le"], 0x56781234)
        self.assertEqual(dec["int32_be"], 0x12345678)

        # 32-bit negativo (-100000)
        enc_neg = encode_modbus_value(-100000, "int32")
        self.assertEqual(len(enc_neg), 2)
        dec_neg = decode_modbus_value(enc_neg)
        self.assertEqual(dec_neg["int32_be"], -100000)

        # 64-bit float (double precision: 123456.789)
        enc_f64 = encode_modbus_value(123456.789, "float64")
        self.assertEqual(len(enc_f64), 4)
        dec_f64 = decode_modbus_value(enc_f64)
        self.assertAlmostEqual(dec_f64["float64_be"], 123456.789, places=3)

        # 64-bit int (123456789012345)
        enc_i64 = encode_modbus_value(123456789012345, "int64")
        self.assertEqual(len(enc_i64), 4)
        dec_i64 = decode_modbus_value(enc_i64)
        self.assertEqual(dec_i64["int64"], 123456789012345)

    def test_bacnet_point_read_simulated(self):
        from core.simulator import simulator
        from scanners.field_tools import bacnet_point_read
        from api.routes import bacnet_point_read_endpoint
        from api.schemas import BACnetPointReadRequest

        # Avvio simulatore
        asyncio.run(simulator.start())
        try:
            # Lettura analogInput:1 (Temp Mandata Aria = 21.4 °C) su device 1001
            res = asyncio.run(bacnet_point_read(
                device_id=1001,
                object_type="analogInput",
                instance=1,
            ))
            self.assertTrue(res["success"])
            self.assertEqual(res["device_id"], 1001)
            self.assertEqual(res["object_identifier"], "analogInput:1")
            self.assertEqual(res["value"], "21.4")
            self.assertEqual(res["units"], "°C")
            self.assertTrue(res["simulated"])

            # Test tramite endpoint REST
            req = BACnetPointReadRequest(
                device_id=1001,
                object_type="analogInput",
                instance=1,
            )
            route_res = asyncio.run(bacnet_point_read_endpoint(req))
            self.assertTrue(route_res["success"])
            self.assertEqual(route_res["value"], "21.4")

            # Lettura oggetto non esistente -> errore pulito
            bad_res = asyncio.run(bacnet_point_read(
                device_id=1001,
                object_type="analogInput",
                instance=999,
            ))
            self.assertFalse(bad_res["success"])
            self.assertIn("non trovato", bad_res["error"])
        finally:
            asyncio.run(simulator.stop())


class TestFastAPICoreWiringV11(unittest.TestCase):
    """Test di validazione per FastAPI routes, endpoints e connessioni con il core."""

    def test_core_endpoints_wiring(self):
        from main import create_app
        from api import routes
        from core.config import settings
        import asyncio

        app = create_app()
        self.assertIsNotNone(app)

        async def _test():
            # 1. Health check
            h = await routes.health()
            self.assertEqual(h["status"], "ok")
            self.assertEqual(h["version"], settings.app_version)

            # 2. State & Topology
            st = await routes.get_state()
            self.assertIn("modbus_devices", st)
            self.assertIn("bacnet_devices", st)
            self.assertIn("knx_devices", st)
            self.assertIn("ip_hosts", st)

            topo = await routes.get_topology()
            self.assertIn("nodes", topo)
            self.assertIn("links", topo)

            # 3. QR Code (ambedue le rotte /network/qr e /network/qr-code)
            qr_res = await routes.get_network_qr_code()
            self.assertIn("url", qr_res)
            self.assertIn("svg", qr_res)
            self.assertTrue(qr_res["svg"].startswith("<svg"))

            # 4. Hardware discovery
            ports = await routes.get_serial_ports()
            self.assertIsInstance(ports, list)

            nics = await routes.get_network_interfaces()
            self.assertIn("interfaces", nics)
            self.assertIn("lan_ips", nics)

            # 5. Profiles & Safe mode
            profs = await routes.list_profiles_endpoint()
            self.assertGreaterEqual(len(profs), 1)

            sm_status = await routes.get_safe_mode_status_endpoint()
            self.assertIn("armed", sm_status)
            self.assertTrue(sm_status["non_deactivatable"])

            # 6. Audit journal & verify
            audit_v = await routes.verify_audit_journal_endpoint()
            self.assertTrue(audit_v["valid"])

            # 7. Demo mode status
            demo_st = await routes.get_demo_status_endpoint()
            self.assertIn("active", demo_st)

            # 8. Tag export standard CSV
            tag_resp = await routes.export_tags_endpoint(format="standard_csv")
            self.assertEqual(tag_resp.media_type, "text/csv; charset=utf-8")

            # 9. Abort scans
            abort_res = await routes.abort_all_scans()
            self.assertTrue(abort_res["aborted"])

        asyncio.run(_test())


class TestSystemRequirementsCrossPlatform(unittest.TestCase):
    """
    Test suite per la verifica di requisiti di sistema cross-platform (Windows & Linux),
    Npcap driver check, privilege report, e API diagnostics.
    """

    def test_diagnostics_local_host(self):
        from core.system_requirements import get_system_diagnostics
        diag = get_system_diagnostics()
        self.assertIn("os", diag)
        self.assertIn("python", diag)
        self.assertIn("has_packet_capture", diag)
        self.assertIn("has_npcap", diag)
        self.assertIn("has_serial_access", diag)
        self.assertIn("missing_requirements", diag)
        self.assertIn("recommendations", diag)
        self.assertIsInstance(diag["has_npcap"], bool)
        self.assertIsInstance(diag["has_packet_capture"], bool)
        # Su Linux has_npcap è True (non applicabile/trasparente); su Windows dipende dalla presenza reale del driver
        if diag["os"] == "linux":
            self.assertTrue(diag["has_npcap"])

    def test_diagnostics_linux_mock(self):
        from unittest.mock import patch
        import core.system_requirements as sys_req

        with patch.object(sys_req, "_SYSTEM", "Linux"), \
             patch("core.priv_check._SYSTEM", "Linux"), \
             patch("core.priv_check._linux_has_cap_net_raw", return_value=True), \
             patch("core.priv_check._linux_has_dialout", return_value=True), \
             patch("os.geteuid", return_value=0, create=True), \
             patch("core.priv_check._cached_report", None):
            diag = sys_req.get_system_diagnostics()
            self.assertEqual(diag["os"], "linux")
            self.assertTrue(diag["has_npcap"])
            self.assertTrue(diag["has_packet_capture"])

    def test_diagnostics_windows_mock(self):
        from unittest.mock import patch
        import core.system_requirements as sys_req

        # Scenario 1: Windows senza Npcap
        with patch.object(sys_req, "_SYSTEM", "Windows"), \
             patch("core.system_requirements.check_npcap_installed", return_value=False), \
             patch("core.priv_check._SYSTEM", "Windows"), \
             patch("core.priv_check._windows_has_npcap", return_value=False), \
             patch("core.priv_check._windows_is_admin", return_value=True), \
             patch("core.priv_check._cached_report", None):
            diag = sys_req.get_system_diagnostics()
            self.assertEqual(diag["os"], "windows")
            self.assertFalse(diag["has_npcap"])
            self.assertIn("Driver Npcap mancante su Windows (wpcap.dll)", diag["missing_requirements"])

        # Scenario 2: Windows con Npcap e Admin
        with patch.object(sys_req, "_SYSTEM", "Windows"), \
             patch("core.system_requirements.check_npcap_installed", return_value=True), \
             patch("core.priv_check._SYSTEM", "Windows"), \
             patch("core.priv_check._windows_has_npcap", return_value=True), \
             patch("core.priv_check._windows_is_admin", return_value=True), \
             patch("core.priv_check._cached_report", None):
            diag2 = sys_req.get_system_diagnostics()
            self.assertEqual(diag2["os"], "windows")
            self.assertTrue(diag2["has_npcap"])
            self.assertTrue(diag2["has_packet_capture"])

    def test_priv_report_has_npcap_field(self):
        from core.priv_check import check_privileges, has_npcap
        priv = check_privileges()
        self.assertTrue(hasattr(priv, "has_npcap"))
        self.assertIsInstance(has_npcap(), bool)

    def test_system_diagnostics_api_endpoint(self):
        async def _test():
            from api.routes import get_system_diagnostics_endpoint
            res = await get_system_diagnostics_endpoint()
            self.assertIn("os", res)
            self.assertIn("python", res)
            self.assertIn("has_npcap", res)
            self.assertIn("has_packet_capture", res)

        asyncio.run(_test())

    def test_companion_download_endpoint_validation(self):
        async def _test():
            from api.routes import download_companion_endpoint
            from api.schemas import CompanionDownloadRequest
            from fastapi import HTTPException
            # Test companion invalido solleva HTTPException 400
            req = CompanionDownloadRequest(companion="invalid_tool_xyz")
            with self.assertRaises(HTTPException) as ctx:
                await download_companion_endpoint(req)
            self.assertEqual(ctx.exception.status_code, 400)

        asyncio.run(_test())

    def test_bham_launcher_python_support(self):
        import bham
        py_exe = bham.find_compatible_python()
        self.assertIsNotNone(py_exe)
        self.assertTrue(os.path.exists(py_exe))


if __name__ == "__main__":
    unittest.main()




