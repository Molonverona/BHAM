"""
BHAM – Test della revisione successiva alla v1.5.0.

Ogni test riproduce un difetto confermato sul codice della 1.5.0: su quella
versione fallisce. Gli apparati sono server su loopback o il simulatore; nessun
test apre porte seriali o esce dalla macchina.
"""

from __future__ import annotations

import atexit as _atexit
import os as _os
import shutil as _shutil
import tempfile as _tempfile

# Prima di importare BHAM: registro, archivio e log dei test restano fuori dai dati veri.
if "BHAM_DATA_DIR" not in _os.environ:
    _os.environ["BHAM_DATA_DIR"] = _tempfile.mkdtemp(prefix="bham_test_")
    _atexit.register(_shutil.rmtree, _os.environ["BHAM_DATA_DIR"], ignore_errors=True)

import asyncio
import json
import shutil
import socketserver
import struct
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.safe_mode import safe_mode
from core.simulator import POWER_METER_IP, simulator
from data.models import (
    BACnetDevice, BusHealth, IPHost, ModbusDevice, Protocol, ScanStatus, SerialParams,
)
from data.state import state
from tests.test_commissioning import IsolatedCase, asgi_request

APP_JS = REPO_ROOT / "frontend" / "js" / "app.js"
NODE = shutil.which("node")


class FakeModbus:
    """
    Server Modbus TCP minimo con memoria di registri e bobine e risposta decisa
    per unità: serve per le eccezioni, che il server di pymodbus non permette di
    assegnare a singoli Unit ID.
    """

    def __init__(self, exceptions: dict[int, int] | None = None, clamp: int | None = None,
                 holes: tuple[int, ...] = ()):
        self.exceptions = exceptions or {}
        self.clamp = clamp
        self.holes = set(holes)
        self.registers: dict[int, int] = {}
        self.coils: dict[int, bool] = {}
        self.writes = 0
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def _exact(self, size: int) -> bytes:
                data = b""
                while len(data) < size:
                    chunk = self.request.recv(size - len(data))
                    if not chunk:
                        raise ConnectionError
                    data += chunk
                return data

            def handle(self):
                try:
                    while True:
                        tid, _, length, unit = struct.unpack(">HHHB", self._exact(7))
                        reply = outer.reply(unit, self._exact(length - 1))
                        self.request.sendall(struct.pack(">HHHB", tid, 0, len(reply) + 1, unit) + reply)
                except OSError:
                    pass

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reply(self, unit: int, pdu: bytes) -> bytes:
        fc = pdu[0]
        if unit in self.exceptions:
            return bytes([fc | 0x80, self.exceptions[unit]])
        address, arg = struct.unpack(">HH", pdu[1:5])
        if fc == 3 and self.holes.intersection(range(address, address + arg)):
            return bytes([fc | 0x80, 2])
        if fc == 3:
            regs = [self.registers.get(address + i, 0) for i in range(arg)]
            return bytes([fc, 2 * arg]) + struct.pack(f">{arg}H", *regs)
        if fc == 1:
            bits = sum(1 << i for i in range(arg) if self.coils.get(address + i))
            return bytes([fc, (arg + 7) // 8]) + bits.to_bytes((arg + 7) // 8, "little")
        self.writes += 1
        if fc == 5:
            self.coils[address] = arg == 0xFF00
        elif fc == 6:
            self.registers[address] = arg if self.clamp is None else min(arg, self.clamp)
        elif fc == 15:
            bits = int.from_bytes(pdu[6:], "little")
            self.coils.update({address + i: bool(bits >> i & 1) for i in range(arg)})
        elif fc == 16:
            self.registers.update({address + i: v for i, v in enumerate(struct.unpack(f">{arg}H", pdu[6:]))})
        return pdu[:5]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class RealBusCase(IsolatedCase):
    def fake(self, **kw) -> FakeModbus:
        server = FakeModbus(**kw)
        self.addCleanup(server.close)
        return server

    def arm(self):
        safe_mode.arm(operator="Prova", job_order="T-1", duration_minutes=15)
        self.addCleanup(safe_mode.disarm)

    async def write(self, server: FakeModbus, values, data_type="uint16", fc=6, address=10) -> dict:
        from scanners.field_tools import modbus_quick_write
        return await modbus_quick_write(
            protocol="tcp", ip="127.0.0.1", tcp_port=server.port, slave_id=1,
            function_code=fc, address=address, values=values, data_type=data_type)


# ── Scritture Modbus ──────────────────────────────────────────────────────────

class TestModbusWrites(RealBusCase):
    def setUp(self):
        super().setUp()
        self.arm()
        self.bus = self.fake()

    async def test_unrepresentable_values_never_reach_the_bus(self):
        """70000 diventava 4464 e 21.5 diventava 21, con esito «riuscito»."""
        for values, data_type, fc in (
            ([70000], "uint16", 6), ([-1], "uint16", 6), ([40000], "int16", 6), ([21.5], "uint16", 6),
            (["abc"], "uint16", 6), ([float("nan")], "float32", 16), ([], "uint16", 6),
            ([1, 2], "uint16", 6), ([1, 0], "bool", 5), (["forse"], "bool", 5), ([1], "sconosciuto", 6),
        ):
            with self.subTest(values=values, data_type=data_type):
                res = await self.write(self.bus, values, data_type, fc)
                self.assertFalse(res["success"])
                self.assertTrue(res["error"])
        self.assertEqual(self.bus.writes, 0)
        self.assertEqual([e for e in self.journal() if e["phase"] != "EVENT"], [])

    async def test_every_value_is_encoded_with_its_type(self):
        """Con più di un float si scrivevano le parti intere in registri singoli."""
        res = await self.write(self.bus, [1.5, 2.5], "float32", 16)
        self.assertTrue(res["success"], res)
        self.assertEqual([self.bus.registers.get(10 + i) for i in range(4)], [0x3FC0, 0, 0x4020, 0])

    async def test_32_bit_integers_use_two_registers(self):
        res = await self.write(self.bus, [70000], "uint32")
        self.assertTrue(res["success"], res)
        self.assertEqual((self.bus.registers.get(10), self.bus.registers.get(11)), (1, 4464))

    async def test_textual_off_switches_the_coil_off(self):
        self.bus.coils[10] = True
        for text in ("off", "0", "false"):
            self.bus.coils[10] = True
            res = await self.write(self.bus, [text], "bool", 5)
            self.assertTrue(res["success"], res)
            self.assertIs(self.bus.coils[10], False, text)

    async def test_audit_certifies_what_was_read_back(self):
        """Un regolatore che satura a 500 non può risultare verificato a 900."""
        bus = self.fake(clamp=500)
        res = await self.write(bus, [900])
        result = self.journal()[-1]
        self.assertEqual(result["value_requested"], [900])
        self.assertEqual(result["value_verified"], [500])
        self.assertIn("500", res["message"])

    async def test_simulated_tcp_meter_does_not_change_the_chiller(self):
        from scanners.field_tools import modbus_quick_write
        chiller, meter = simulator._modbus_registers[1], simulator._modbus_registers[3]
        with mock.patch.dict(chiller), mock.patch.dict(meter), mock.patch.object(simulator, "_active", True):
            before = chiller[0]
            await modbus_quick_write(protocol="tcp", ip=POWER_METER_IP, slave_id=1, address=0, values=[7])
            self.assertEqual((chiller[0], meter[0]), (before, 7))


class TestCommandResponses(IsolatedCase):
    """`response_model` scartava `status` e i valori: l'interfaccia dava per fallito ciò che era riuscito."""

    async def asyncSetUp(self):
        await simulator.start()
        self.addAsyncCleanup(simulator.stop)

    async def call(self, path, **body) -> dict:
        from main import app
        res = await asgi_request(app, "POST", f"/api/v1/tools/{path}", body)
        self.assertEqual(res.status_code, 200, res.text[:300])
        return res.json()

    async def test_reads_and_writes_carry_what_the_interface_shows(self):
        read = await self.call("modbus/read", slave_id=1, function_code=3, address=0, count=2)
        self.assertEqual((read["status"], len(read["registers"]), len(read["hex_values"])), ("ok", 2, 2))
        coils = await self.call("modbus/read", slave_id=1, function_code=1, address=0, count=2)
        self.assertEqual(len(coils["coils"]), 2)
        kept = dict(simulator._modbus_registers[1])
        try:
            write = await self.call("modbus/write", slave_id=1, function_code=6, address=4, values=[71])
        finally:
            simulator._modbus_registers[1] = kept
        self.assertEqual((write["status"], write["written_values"]), ("ok", [71]))
        for path, extra, expected in (("write", {"value": 55}, 55), ("relinquish", {}, None)):
            res = await self.call(f"bacnet/{path}", device_id=1001, object_type="analogOutput", instance=1, **extra)
            self.assertEqual((res["status"], res["object_type"], res["instance"], res["written_value"]),
                             ("ok", "analogOutput", 1, expected))

    async def test_safe_mode_refusal_reaches_the_interface(self):
        """La risposta senza device_id faceva fallire la validazione: HTTP 500 al posto del motivo."""
        await simulator.stop()
        safe_mode.disarm()
        for path, body in (("modbus/write", {"values": [1], "ip": "127.0.0.1", "protocol": "tcp"}),
                           ("bacnet/write", {"device_id": 1, "object_type": "analogOutput", "instance": 1, "value": 1})):
            self.assertEqual((await self.call(path, **body))["status"], "safe_mode_locked")


# ── Scansioni ─────────────────────────────────────────────────────────────────

class TestScans(RealBusCase):
    async def _scan_tcp(self, server, unit_ids):
        from api.schemas import ModbusTCPScanRequest
        from scanners.modbus import ModbusScanner
        session = state.new_session(Protocol.MODBUS_TCP, {})
        await ModbusScanner(session.id).scan_tcp(ModbusTCPScanRequest(
            hosts=["127.0.0.1"], tcp_ports=[server.port], unit_ids=unit_ids))
        return sorted(d.slave_id for d in state.modbus_devices.values())

    async def test_exception_reply_proves_the_device_exists(self):
        """Chi non ha l'holding 0 risponde «indirizzo illegale»: è presente."""
        self.assertEqual(await self._scan_tcp(self.fake(exceptions={1: 2}), [1]), [1])

    async def test_gateway_exceptions_mean_nobody_answered(self):
        self.assertEqual(await self._scan_tcp(self.fake(exceptions={1: 0x0B, 2: 0x0A}), [1, 2]), [])

    async def test_every_requested_unit_behind_a_gateway_is_listed(self):
        self.assertEqual(await self._scan_tcp(self.fake(exceptions={2: 0x0B}), [1, 2, 3]), [1, 3])

    async def test_unopenable_serial_port_is_an_error_not_an_empty_bus(self):
        import serial
        from api.schemas import ModbusRTUScanRequest
        from scanners.modbus import ModbusScanner
        session = state.new_session(Protocol.MODBUS_RTU, {})
        with mock.patch("serial.Serial", side_effect=serial.SerialException("Accesso negato")):
            await ModbusScanner(session.id).scan_rtu(ModbusRTUScanRequest(port="COM_PROVA"))
        done = state.sessions[session.id]
        self.assertEqual(done.status, ScanStatus.ERROR)
        self.assertIn("COM_PROVA", done.error_message or "")

    async def test_scan_ends_even_after_a_profile_was_applied(self):
        """Il segnaposto del profilo aveva chiave intera: il conteggio finale andava in errore."""
        from api.schemas import ModbusRTUScanRequest
        from core.profile_manager import profile_manager
        from scanners.modbus import ModbusScanner
        profile_manager.apply_profile_to_slave(42, profile_manager.list_profiles()[0]["id"])
        session = state.new_session(Protocol.MODBUS_RTU, {})
        scanner = ModbusScanner(session.id)
        params = {"baudrate": 9600, "parity": "N", "stopbits": 1}
        with mock.patch("serial.Serial"), \
                mock.patch.object(scanner, "_phase_zero", mock.AsyncMock(return_value=params)), \
                mock.patch.object(scanner, "_full_sweep_rtu", mock.AsyncMock(return_value=True)):
            await scanner.scan_rtu(ModbusRTUScanRequest(port="COM_PROVA"))
        self.assertEqual(state.sessions[session.id].status, ScanStatus.COMPLETED)

    async def test_bacnet_scan_without_any_socket_is_an_error(self):
        from api.schemas import BACnetIPScanRequest
        from scanners.bacnet import BACnetScanner
        session = state.new_session(Protocol.BACNET_IP, {})
        with mock.patch("bacpypes3.ipv4.app.NormalApplication", side_effect=OSError("porta in uso")):
            await BACnetScanner(session.id).scan_ip(BACnetIPScanRequest(iface="127.0.0.1"))
        done = state.sessions[session.id]
        self.assertEqual(done.status, ScanStatus.ERROR)
        self.assertIn("47808", done.error_message or "")

    async def test_bacnet_broadcast_uses_the_real_netmask(self):
        """Con /24 fisso, su una rete /22 il Who-Is non raggiungeva 3 host su 4."""
        from api.schemas import BACnetIPScanRequest
        from scanners.bacnet import BACnetScanner
        bound = []

        def _capture(device, address):
            bound.append(address)
            raise OSError("solo prova")

        nic = [{"name": "eth", "ip": "10.1.2.3", "netmask": "255.255.252.0"}]
        session = state.new_session(Protocol.BACNET_IP, {})
        with mock.patch("bacpypes3.ipv4.app.NormalApplication", side_effect=_capture), \
                mock.patch("core.hw_discovery.list_network_interfaces", return_value=nic):
            await BACnetScanner(session.id).scan_ip(BACnetIPScanRequest(iface="10.1.2.3"))
        self.assertEqual(str(bound[0].addrBroadcastTuple[0]), "10.1.3.255")


class TestSharedBus(RealBusCase):
    """Porta seriale contesa, arresti, errori imprevisti."""

    async def test_register_scan_survives_gaps_and_updates_the_right_device(self):
        from scanners.modbus import smart_register_scan
        server = self.fake(holes=(2, 3, 4, 17))
        state.upsert_modbus(ModbusDevice(slave_id=1, serial_params=SerialParams(port="COM3")))
        state.upsert_modbus(ModbusDevice(slave_id=1, protocol=Protocol.MODBUS_TCP, ip="127.0.0.1", tcp_port=server.port))
        res = await smart_register_scan(slave_id=1, ip="127.0.0.1", tcp_port=server.port, scan_ranges=[(0, 19)])
        found = {r["address"] for r in res["registers"] if r["type"] == "holding"}
        self.assertEqual(found, set(range(20)) - {2, 3, 4, 17})
        serial, tcp = sorted(state.modbus_devices.values(), key=lambda d: d.protocol != Protocol.MODBUS_RTU)
        self.assertFalse(serial.registers)
        self.assertTrue(tcp.registers)

    async def test_nothing_else_talks_on_a_port_being_scanned(self):
        from core import resource_guard
        from main import app
        self.addCleanup(resource_guard.reset)
        resource_guard.acquire(resource_guard.serial_resource("COM_PROVA"), "s1", "Sniffer")
        with mock.patch("serial.Serial") as port:
            for path, body in (("/api/v1/diag/modbus/fc43", {"port": "COM_PROVA", "slave_id": 1}),
                               ("/api/v1/modbus/smart-scan", {"port": "COM_PROVA", "slave_id": 1})):
                self.assertEqual((await asgi_request(app, "POST", path, body)).status_code, 409, path)
            res = await asgi_request(app, "GET", "/api/v1/hardware/self-test?port=COM_PROVA")
            self.assertIn("in uso", res.json()["serial"]["message"])
        port.assert_not_called()

    async def test_a_scan_cannot_start_during_a_reading(self):
        from core import resource_guard
        from scanners import field_tools
        self.addCleanup(resource_guard.reset)
        seen = []

        def reading(*_a):
            seen.append(resource_guard.claim_for(resource_guard.serial_resource("COM_PROVA")))
            return {"success": True}

        with mock.patch.object(field_tools, "_modbus_read_blocking", reading):
            await field_tools.modbus_quick_read(protocol="rtu", port="COM_PROVA")
        self.assertIsNotNone(seen[0])
        self.assertIsNone(resource_guard.claim_for(resource_guard.serial_resource("COM_PROVA")))

    async def test_aborted_scan_is_not_reported_as_complete(self):
        from scanners.base import abort_session, release_session
        session = state.new_session(Protocol.MODBUS_TCP, {})
        self.addCleanup(release_session, session.id)
        abort_session(session.id)
        state.finish_session(session.id)
        self.assertEqual(state.sessions[session.id].status, ScanStatus.ABORTED)

    async def test_unexpected_failure_closes_the_session(self):
        from api.routes import _launch_scan

        async def broken():
            raise RuntimeError("guasto di prova")

        session = state.new_session(Protocol.MODBUS_TCP, {})
        _launch_scan(broken, session_id=session.id, resource=None, label="prova")
        await asyncio.sleep(0.05)
        done = state.sessions[session.id]
        self.assertEqual(done.status, ScanStatus.ERROR)
        self.assertIn("guasto di prova", done.error_message or "")

    async def test_emergency_stop_also_stops_the_knx_monitor(self):
        from api import routes
        from core import resource_guard
        from scanners.knx import knx_group_monitor
        self.addCleanup(resource_guard.reset)
        for stop in (routes.abort_all_scans, lambda: routes.abort_scan(routes.KNX_MONITOR_SESSION)):
            resource_guard.acquire(resource_guard.KNX_IP, routes.KNX_MONITOR_SESSION, "KNX Group Monitor")
            knx_group_monitor._running = True
            await stop()
            self.assertFalse(knx_group_monitor.is_running)
            self.assertIsNone(resource_guard.claim_for(resource_guard.KNX_IP))


class TestSniffers(IsolatedCase):
    @staticmethod
    def frame(*data: int) -> bytes:
        from scanners.serial_sniffer import calc_modbus_crc
        crc = calc_modbus_crc(bytes(data))
        return bytes(data) + bytes([crc & 0xFF, crc >> 8])

    def feed(self, *chunks: bytes, proto="auto") -> tuple[list, set]:
        """Fa passare i byte dal ciclo di cattura reale, con una seriale finta."""
        from api.schemas import SerialSniffRequest
        from scanners.base import abort_session, release_session
        from scanners.serial_sniffer import SerialSniffer
        session = state.new_session(Protocol.MODBUS_RTU, {})
        self.addCleanup(release_session, session.id)
        sniffer = SerialSniffer(session.id)
        pending = [part for chunk in chunks for part in (chunk, b"")]

        def read(_size):
            if pending:
                return pending.pop(0)
            abort_session(session.id)
            return b""

        captured: list = []
        state.record_serial_frame = captured.append
        self.addCleanup(state.__dict__.pop, "record_serial_frame", None)
        nodes: set[int] = set()
        process = sniffer._process_buffer

        def spy(*args):
            nodes.update(args[6])
            out = process(*args)
            nodes.update(args[6])
            return out

        with mock.patch("serial.Serial") as port, mock.patch.object(sniffer, "_process_buffer", spy), \
                mock.patch("scanners.serial_sniffer.time.sleep"):
            port.return_value.read.side_effect = read
            sniffer._run_capture_loop(SerialSniffRequest(
                port="COM_PROVA", baudrate=9600, parity="N", duration=0, protocol_filter=proto))
        return list(captured), nodes

    def test_corrupted_frames_are_counted(self):
        good = self.frame(1, 3, 0, 0, 0, 2)
        bad = good[:-1] + bytes([good[-1] ^ 0xFF])
        frames, _ = self.feed(good, bad, good, bad)
        self.assertEqual(sorted(f.crc_ok for f in frames), [False, False, True, True])

    def test_mstp_preamble_inside_a_modbus_value(self):
        frames, _ = self.feed(self.frame(1, 3, 4, 0, 16, 0x55, 0xFF))
        self.assertEqual([(f.protocol, f.crc_ok) for f in frames], [(Protocol.MODBUS_RTU, True)])

    def test_passive_reading_keeps_address_and_previous_data(self):
        known = ModbusDevice(slave_id=1, serial_params=SerialParams(port="COM_PROVA"), vendor_name="ACME",
                             registers={"reg_7": {"address": 7, "raw_dec": 1}})
        state.upsert_modbus(known)
        self.feed(self.frame(1, 3, 0, 100, 0, 2), self.frame(1, 3, 4, 0, 5, 0, 6))
        dev = next(iter(state.modbus_devices.values()))
        self.assertEqual((dev.registers["reg_100"]["raw_dec"], dev.registers["reg_101"]["raw_dec"]), (5, 6))
        self.assertIn("reg_7", dev.registers)
        self.assertEqual(dev.vendor_name, "ACME")

    def test_coil_reply_of_three_bytes_is_not_a_master_query(self):
        frames, _ = self.feed(self.frame(1, 1, 0, 0, 0, 24), self.frame(1, 1, 3, 1, 2, 3))
        self.assertEqual([str(f.direction.value) for f in frames], ["master_to_slave", "slave_to_master"])

    def mstp(self, kind: int, dest: int, src: int) -> bytes:
        from scanners.serial_sniffer import check_mstp_header_crc
        head = bytes([kind, dest, src, 0, 0])
        crc = next(c for c in range(256) if check_mstp_header_crc(head + bytes([c])))
        return b"\x55\xFF" + head + bytes([crc])

    def test_mstp_mac_is_not_a_device_id_nor_a_polled_mac_a_node(self):
        real = BACnetDevice(device_id=1, protocol=Protocol.BACNET_IP, address="192.0.2.10", vendor_name="ACME")
        state.upsert_bacnet(real)
        _, nodes = self.feed(self.mstp(1, 77, 1), self.mstp(1, 78, 1))
        self.assertEqual(state.bacnet_devices[1].address, "192.0.2.10")
        self.assertEqual(nodes, {1})

    async def test_knx_multibyte_values_are_complete(self):
        from scanners.knx import parse_cemi_frame

        def telegram(*payload: int):
            cemi = bytes([0x29, 0, 0xBC, 0xE0, 0x11, 2, 9, 10, 1 + len(payload), 0, 0x80, *payload])
            return parse_cemi_frame(struct.pack(">BBHH", 6, 0x10, 0x0530, 6 + len(cemi)) + cemi)

        self.assertEqual((telegram(0x0C, 0x33).decoded_value, telegram(0x0C, 0x33).unit), (21.5, "°C"))
        self.assertEqual(telegram(0xFF).decoded_value, 100.0)
        self.assertAlmostEqual(telegram(*struct.pack(">f", 12.5)).decoded_value, 12.5)

    async def test_knx_monitor_does_not_pretend_to_listen(self):
        from scanners.knx import KNXGroupMonitor
        with mock.patch("scanners.knx.socket.socket") as sock:
            sock.return_value.bind.side_effect = OSError("in uso")
            self.assertFalse(await KNXGroupMonitor().start())

    async def test_arp_sniffer_sees_duplicates_and_stops_when_asked(self):
        from types import SimpleNamespace

        from scanners.base import abort_session, release_session
        from scanners.ip_sniffer import IPSniffer
        try:
            from scapy.layers.l2 import ARP
        except ImportError:
            self.skipTest("scapy assente")
        session = state.new_session(Protocol.UNKNOWN if hasattr(Protocol, "UNKNOWN") else Protocol.BACNET_IP, {})
        self.addCleanup(release_session, session.id)
        state.upsert_ip_host(IPHost(ip="192.0.2.5", mac="00:11:22:33:44:55", open_ports=[502], hostname="PLC"))
        windows = []

        def sniff(prn, timeout, **_kw):
            windows.append(timeout)
            prn(ARP(psrc="192.0.2.5", hwsrc="00:11:22:33:44:55"))
            prn(ARP(psrc="192.0.2.5", hwsrc="66:77:88:99:aa:bb"))
            abort_session(session.id)

        with mock.patch("scanners.ip_sniffer.has_cap_net_raw", return_value=True), \
                mock.patch("scanners.ip_sniffer.npcap_installed", return_value=True), \
                mock.patch("scapy.all.sniff", sniff):
            await IPSniffer(session.id).sniff(SimpleNamespace(iface=None, duration=120))
        host = state.ip_hosts["192.0.2.5"]
        self.assertEqual((host.open_ports, host.hostname), ([502], "PLC"))
        first, second = host.mac_claims
        # Le porte trovate restano alla scheda che le ha mostrate.
        self.assertEqual((first.mac, first.open_ports, first.hostname), ("00:11:22:33:44:55", [502], "PLC"))
        self.assertEqual((second.mac, second.open_ports, second.hostname), ("66:77:88:99:aa:bb", [], None))
        self.assertEqual((len(windows), max(windows) <= 1), (1, True))
        self.assertEqual(state.sessions[session.id].status, ScanStatus.ABORTED)

    async def test_ip_scan_reads_the_arp_table_off_the_event_loop(self):
        from api.schemas import IPScanRequest
        from scanners import ip_scanner
        threads = []

        def arp():
            threads.append(threading.current_thread())
            return {}

        session = state.new_session(Protocol.BACNET_IP, {})
        with mock.patch.object(ip_scanner, "read_os_arp_table", arp):
            await ip_scanner.IPScanner(session.id).scan(IPScanRequest(
                subnet="127.0.0.1", ports=[9], ping_timeout_ms=100, port_timeout_ms=100, resolve_names=False))
        self.assertTrue(threads)
        self.assertNotIn(threading.main_thread(), threads)

    def test_huge_subnet_is_not_expanded_in_memory(self):
        import tracemalloc

        from scanners.ip_scanner import parse_target_ips
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(len(parse_target_ips("10.0.0.0/14")), 1024)
        self.assertLess(tracemalloc.get_traced_memory()[1], 2_000_000)


class TestBACnetDiagnosis(IsolatedCase):
    async def test_silent_bbmd_is_not_an_empty_table(self):
        import socket

        from scanners.bacnet import get_bbmd_tables
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as mute:
            mute.bind(("127.0.0.1", 0))
            res = await get_bbmd_tables("127.0.0.1", mute.getsockname()[1], timeout=0.2)
        self.assertIn("nessuna risposta", res["error"] or "")

    def test_commands_that_would_be_altered_are_refused(self):
        from scanners.bacnet_client import encode_present_value
        for kind, value in (("analog-output", "nan"), ("analog-output", "inf"),
                            ("multi-state-output", "2.9"), ("multi-state-output", True)):
            with self.subTest(kind=kind, value=value), self.assertRaises(ValueError):
                encode_present_value(kind, value)

    async def test_one_refused_index_does_not_discard_the_object_list(self):
        from scanners.bacnet import _list_objects
        from scanners.bacnet_client import BACnetError, BACnetTimeout

        class Client:
            def __init__(self, bad):
                self.bad = bad

            async def read(self, _a, _t, _i, _p, *, index=None, timeout=1):
                if index is None:
                    raise BACnetError("segmentazione non supportata")
                if index == 0:
                    return 4_000_000_000 if self.bad is BACnetTimeout else 4
                if index == 3:
                    raise self.bad("indice 3")
                return ("analog-input", index)

        items, declared = await _list_objects(Client(BACnetError), "x", 1, 1)
        self.assertEqual(([i for _, i in items], declared), ([1, 2, 4], 4))
        with self.assertRaises(BACnetTimeout):
            await _list_objects(Client(BACnetTimeout), "x", 1, 1)

    async def test_simulated_override_really_acts_or_says_no(self):
        from scanners.field_tools import bacnet_point_override, bacnet_point_read
        await simulator.start()
        self.addAsyncCleanup(simulator.stop)
        kind = next(o["identifier"] for o in simulator.get_bacnet_objects(1001) if "utput" in o["identifier"])
        name, instance = kind.split(":")
        name = name.replace("Output", "-output")
        target = "active" if "binary" in name else 77.0
        self.assertTrue((await bacnet_point_override(1001, None, name, int(instance), target))["success"])
        read = await bacnet_point_read(device_id=1001, object_type=name, instance=int(instance))
        self.assertEqual(str(read["value"]), str(target))
        self.assertFalse((await bacnet_point_override(1001, None, name, 999, target))["success"])


class TestAccess(IsolatedCase):
    """Dal PC locale si entra senza token, ma non per conto di un altro sito."""

    async def status(self, headers=(), path="/api/v1/network/qr-code", method="GET", body=None):
        from main import app
        return (await asgi_request(app, method, path, body, headers=headers)).status_code

    async def test_foreign_sites_cannot_use_the_local_exemption(self):
        host = ("host", "127.0.0.1:8765")
        for extra in (("origin", "https://sito.example"), ("origin", "null"), ("sec-fetch-site", "cross-site")):
            with self.subTest(extra=extra):
                self.assertEqual(await self.status([host, extra]), 401)
        self.assertEqual(await self.status([("host", "sito.example:8765")]), 401)
        with mock.patch("main.settings.lan_auth_required", False):
            self.assertEqual(await self.status([host, ("origin", "https://sito.example")]), 401)

    async def test_the_interface_and_scripts_still_enter(self):
        for headers in ([("host", "localhost:8765")], [("host", "127.0.0.1:8765"), ("origin", "http://127.0.0.1:8765")],
                        [("host", "192.0.2.4:8765"), ("sec-fetch-site", "same-origin")]):
            with self.subTest(headers=headers):
                self.assertEqual(await self.status(headers), 200)

    async def test_websocket_refuses_foreign_sites(self):
        from types import SimpleNamespace

        from api import routes
        ws = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), query_params={}, close=mock.AsyncMock(),
                             headers={"host": "127.0.0.1:8765", "origin": "https://sito.example"})
        with mock.patch.object(routes.manager, "connect", mock.AsyncMock(side_effect=AssertionError("ammesso"))):
            await routes.websocket_endpoint(ws)
        ws.close.assert_awaited_once()

    async def test_a_stuck_client_does_not_silence_the_others(self):
        from api import websockets
        received = []

        class Stuck:
            async def send_text(self, _text):
                await asyncio.sleep(3600)

        class Alive:
            async def send_text(self, text):
                received.append(text)

        manager = websockets.ConnectionManager()
        manager._active = [Stuck(), Alive()]
        with mock.patch.object(websockets, "SEND_TIMEOUT_S", 0.05, create=True):
            try:
                await asyncio.wait_for(manager.broadcast({"event": "x"}), 1)
            except asyncio.TimeoutError:
                pass
        self.assertEqual((len(received), manager.active_connections_count()), (1, 1))


class TestCommissioningTruth(IsolatedCase):
    async def test_busy_port_is_not_a_failed_plant(self):
        from core import acceptance, resource_guard
        self.addCleanup(resource_guard.reset)
        self.store.save_plan("p1", "Prova", [{"point": {"protocol": "modbus_rtu", "port": "COM3", "slave_id": 1, "address": 0},
                                              "kind": "range", "low": 0, "high": 10}])
        resource_guard.acquire(resource_guard.serial_resource("COM3"), "s1", "Scansione")
        with self.assertRaises(resource_guard.ResourceBusyError):
            await acceptance.run_plan("p1", operator="Prova", store=self.store)
        self.assertEqual(self.store.list_runs(10), [])

    def test_one_windows_port_has_one_name(self):
        from core.resource_guard import serial_resource
        self.assertEqual({serial_resource(p) for p in ("COM3", "com3", r"\\.\COM3", " COM3 ")}, {"serial:COM3"})
        self.assertEqual(serial_resource("/dev/ttyUSB0"), "serial:/dev/ttyUSB0")

    def test_status_flags_from_every_source(self):
        from core.bacnet_objects import parse_status_flags
        self.assertEqual(parse_status_flags({"in-alarm": False, "fault": False}), [])
        self.assertEqual(parse_status_flags({"in-alarm": False, "fault": True}), ["fault"])
        self.assertEqual(parse_status_flags("0,1,0,0"), ["fault"])
        self.assertEqual(parse_status_flags(4), [])

    def test_previous_site_does_not_lower_this_site_score(self):
        from core.plant_doctor import diagnose
        spec = {"protocol": "bacnet", "device_id": 7, "object_type": "analog-input", "instance": 1, "label": "Sonda",
                "ip": None, "port": None, "slave_id": None}
        pid = self.store.create_campaign("c1", "Cantiere A", 1, None, [{"spec": spec}])[0]
        for n in range(20):
            self.store.add_cycle("c1", float(n), [(pid, None, "timeout")], [])
        codes = lambda: {f["code"] for f in diagnose(state, self.store)["findings"]}
        self.assertNotIn("TRD-AVAILABILITY", codes())
        state.upsert_bacnet(BACnetDevice(device_id=7, address="192.0.2.7"))
        self.assertIn("TRD-AVAILABILITY", codes())

    def test_open_reservations_are_listed(self):
        from core.plant_doctor import diagnose
        state.upsert_modbus(ModbusDevice(slave_id=1, commissioning_status="warning"))
        self.assertIn("COM-RESERVE", {f["code"] for f in diagnose(state, self.store)["findings"]})

    def test_one_bad_object_does_not_hide_the_inventory(self):
        from scanners.point_reader import inventory_points
        state.upsert_bacnet(BACnetDevice(device_id=1, address="192.0.2.1", object_list=[
            {"identifier": "analog-input:-1"}, {"identifier": "analog-input:2", "name": "Buono"}]))
        self.assertEqual([p.label for p in inventory_points()], ["Buono"])

    async def test_stopped_campaign_keeps_its_counters(self):
        self.store.create_campaign("c1", "Prova", 1, None, [{"spec": {}}, {"spec": {}}])
        self.assertEqual(self.store.get_campaign("c1").get("point_count"), 2)


class TestTwoCardsOneIP(IsolatedCase):
    A, B = "00:11:22:33:44:55", "66:77:88:99:aa:bb"

    def finding(self):
        from core.plant_doctor import diagnose
        return next(f for f in diagnose(state, self.store)["findings"] if f["code"] == "IP-CONFLICT")

    def test_each_card_keeps_its_own_data(self):
        events = []
        state._notify, notify = lambda e: events.append(e["event"]), state._notify
        self.addCleanup(setattr, state, "_notify", notify)
        state.upsert_ip_host(IPHost(ip="192.0.2.5", mac=self.A, hostname="PLC", open_ports=[502]))
        state.upsert_ip_host(IPHost(ip="192.0.2.5", mac=self.B.upper().replace(":", "-"), hostname="NVR", open_ports=[80]))
        state.upsert_ip_host(IPHost(ip="192.0.2.5", mac=self.A, hostname="PLC", open_ports=[502]))
        claims = {c.mac: (c.hostname, c.open_ports, c.sightings) for c in state.ip_hosts["192.0.2.5"].mac_claims}
        self.assertEqual(claims, {self.A: ("PLC", [502], 2), self.B: ("NVR", [80], 1)})
        self.assertEqual(events.count("ip_conflict"), 1)
        found = self.finding()
        self.assertEqual((found["severity"], len(found["entities"])), ("critical", 2))
        for entity, name, port in zip(found["entities"], ("PLC", "NVR"), ("502", "80")):
            self.assertIn(name, entity)
            self.assertIn(port, entity)

    def test_replaced_card_is_reported_but_not_as_certain_conflict(self):
        state.record_arp("192.0.2.5", self.A)
        time.sleep(0.05)  # oltre la risoluzione dell'orologio di Windows
        state.record_arp("192.0.2.5", self.B)
        self.assertEqual(self.finding()["severity"], "warning")

    def test_both_cards_survive_save_and_reach_the_workbook(self):
        import openpyxl

        from reports.excel import generate_excel
        state.upsert_ip_host(IPHost(ip="192.0.2.5", mac=self.A, hostname="PLC", open_ports=[502]))
        state.record_arp("192.0.2.5", self.B)
        snap = json.loads(json.dumps(state.snapshot(), default=str))
        state.clear_devices() if hasattr(state, "clear_devices") else state.ip_hosts.clear()
        state.restore_snapshot(snap)
        book = openpyxl.load_workbook(generate_excel(str(self.dir / "c.xlsx")))
        rows = [[c.value for c in r] for r in book["BACS IP Hosts"].iter_rows(min_row=2)]
        self.assertEqual({(r[1], r[3]) for r in rows}, {(self.A, "PLC"), (self.B, None)})


class TestDemoMode(IsolatedCase):
    async def test_register_scan_reads_the_virtual_plant(self):
        """Apriva la porta seriale vera anche con il simulatore attivo."""
        from scanners.modbus import smart_register_scan
        await simulator.start()
        self.addAsyncCleanup(simulator.stop)
        with mock.patch("pymodbus.client.ModbusSerialClient", side_effect=AssertionError("porta reale")):
            res = await smart_register_scan(slave_id=1, port="/dev/ttyUSB0")
        self.assertGreater(len(res["registers"]), 0)
        self.assertNotIn("error", res)


class TestSessionsAndTags(IsolatedCase):
    @staticmethod
    def modbus(port, value, **regs):
        return {"slave_id": 1, "protocol": "modbus_rtu", "serial_params": {"port": port},
                "registers": regs or {"reg_0": {"address": 0, "raw_dec": value}}}

    def test_two_buses_with_the_same_id_stay_apart(self):
        from core.session_diff import _compare_modbus
        both = [self.modbus("COM3", 1), self.modbus("COM4", 1)]
        self.assertEqual(len(_compare_modbus(both, both)), 2)
        self.assertEqual(len(_compare_modbus([both[0]], [both[1]])), 1)

    def test_changed_readings_are_reported(self):
        from core.session_diff import _compare_modbus
        same = _compare_modbus([self.modbus("COM3", 1)], [self.modbus("COM3", 1)])[0]
        for other in (self.modbus("COM3", 42), self.modbus("COM3", 0, reg_9={"address": 9, "raw_dec": 1})):
            self.assertNotEqual(_compare_modbus([self.modbus("COM3", 1)], [other])[0].status, same.status)

    def test_tags_keep_access_and_every_device(self):
        from core.tag_exporter import export_scada_tags
        from data.maps_manager import maps_manager
        state.upsert_modbus(ModbusDevice(slave_id=1, serial_params=SerialParams(port="COM3")))
        state.upsert_modbus(ModbusDevice(slave_id=1, protocol=Protocol.MODBUS_TCP, ip="192.0.2.9",
                                         registers={"reg_77": {"address": 77, "type": "holding", "raw_dec": 1}}))
        maps_manager.import_from_json([{"slave_id": 1, "address": 5, "name": "Energia", "type": "holding", "access": "ro"}])
        text = export_scada_tags("json")[0]
        tags = json.loads(text)
        tags = tags if isinstance(tags, list) else next(v for v in tags.values() if isinstance(v, list))
        self.assertEqual({t["address"]: t["access"] for t in tags}, {5: "RO", 77: "RW"})


class TestReports(IsolatedCase):
    def plant(self):
        from data.models import KNXDevice, SessionConfig
        state.set_session_config(SessionConfig(site_name="=1+1", scan_iface="Ethernet & <VPN>", serial_port="COM3"))
        state.upsert_knx(KNXDevice(individual_address="1.1.1", ip_address="192.0.2.3", device_name="R&D <b>Gateway"))
        state.upsert_modbus(ModbusDevice(slave_id=1, vendor_name="Siemens\x00\x00", registers={
            "reg_0": {"address": 0, "type": "holding", "raw_dec": 1, "name": "Mandata"},
            "input_0": {"address": 0, "type": "input", "raw_dec": 2}, "reg_1": "S&P <x"}))
        self.addCleanup(setattr, state, "session_config", None)

    def test_field_text_does_not_break_or_run_in_the_workbook(self):
        import openpyxl

        from reports.excel import generate_excel
        self.plant()
        path = generate_excel(str(self.dir / "r.xlsx"))
        book = openpyxl.load_workbook(path)
        self.assertFalse([c.coordinate for ws in book for row in ws for c in row if c.data_type == "f"])
        rows = [[c.value for c in row] for row in book["Modbus Registers"].iter_rows(min_row=2)]
        self.assertEqual({r[3] for r in rows if r[3] != "reg_1"}, {"0", "input 0"})
        self.assertIn("Mandata", [r[7] for r in rows])

    def test_field_text_does_not_break_the_pdf(self):
        from reports.pdf import generate_pdf
        self.plant()
        generate_pdf(str(self.dir / "r.pdf"))
        self.assertGreater((self.dir / "r.pdf").stat().st_size, 1000)

    def test_altered_run_is_declared(self):
        from reports.common import verdict_label
        self.assertIn("ALTERATO", verdict_label({"verdict": "passed", "simulated": False, "intact": False}))


class TestFilesAndCertificates(IsolatedCase):
    def test_profile_id_cannot_leave_its_folder(self):
        from core.profile_manager import ProfileManager
        manager = ProfileManager()
        folder = self.dir / "profili" / "custom"
        with mock.patch.object(manager, "_custom_dir", folder):
            manager.save_custom_profile({"id": "../../fuori", "name": "x"})
        self.assertFalse((self.dir / "fuori.json").exists())
        self.assertEqual([p.parent for p in self.dir.rglob("*.json")], [folder])

    def test_profile_names_the_registers_already_read(self):
        from core.profile_manager import profile_manager
        profile = next(p for p in map(profile_manager.get_profile, (x["id"] for x in profile_manager.list_profiles()))
                       if any(pt.get("type", "holding") == "holding" for pt in p["points"]))
        point = next(pt for pt in profile["points"] if pt.get("type", "holding") == "holding")
        key = f"reg_{point['address']}"
        state.upsert_modbus(ModbusDevice(slave_id=5, registers={key: {"address": point["address"], "raw_dec": 1}}))
        profile_manager.apply_profile_to_slave(5, profile["id"])
        self.assertEqual(next(iter(state.modbus_devices.values())).registers[key].get("name"), point["name"])

    async def test_certified_export_is_complete(self):
        from api import routes
        from core.audit_journal import audit_journal
        line = json.dumps({"entry_id": "JNL-000001"}) + "\n"
        audit_journal.path.write_text(line * 10_050, encoding="utf-8")
        dump = await routes.export_audit_journal_endpoint()
        self.assertEqual(len(dump["entries"]), dump["integrity"]["total_entries"])

    async def test_failed_report_leaves_no_temporary_file(self):
        from api import routes
        with mock.patch("tempfile.tempdir", str(self.dir)), \
                mock.patch("reports.excel.generate_excel", side_effect=RuntimeError("prova")):
            with self.assertRaises(RuntimeError):
                await routes.export_excel()
        self.assertEqual(list(self.dir.glob("bham_report_*")), [])


class TestRtuFrameDetection(unittest.TestCase):
    def test_random_bytes_are_not_modbus_traffic(self):
        """Il solo CRC su ogni sotto-intervallo trova «trame» nel rumore."""
        import random
        from scanners.modbus import _looks_like_modbus_rtu
        from scanners.serial_sniffer import SerialSniffer
        rng = random.Random(15)
        sniffer = SerialSniffer.__new__(SerialSniffer)
        noise = [bytes(rng.randrange(256) for _ in range(512)) for _ in range(12)]
        self.assertEqual(sum(_looks_like_modbus_rtu(n) for n in noise), 0)
        self.assertEqual(sum(sniffer._find_modbus_frame(n) is not None for n in noise), 0)

    def test_real_frames_are_still_found(self):
        from scanners.modbus import _calc_crc, _looks_like_modbus_rtu
        for body in ("010300000002", "01030400010002", "0183" "02", "11050 0ACFF00".replace(" ", ""),
                     "0110000A0002", "0110000A0002" "04" "00010002", "012B0E0100"):
            frame = bytes.fromhex(body)
            frame += struct.pack("<H", _calc_crc(frame))
            self.assertTrue(_looks_like_modbus_rtu(b"\xfe\x00" + frame + b"\x7f"), body)


# ── Stato dell'impianto ───────────────────────────────────────────────────────

class TestState(IsolatedCase):
    async def test_rescan_keeps_the_commissioning_outcome(self):
        """Ripetere la scansione cancellava esito e note del tecnico."""
        serial = SerialParams(port="COM3", baudrate=9600)
        cases = (
            ("modbus", 5, state.upsert_modbus, state.modbus_devices,
             lambda: ModbusDevice(slave_id=5, protocol=Protocol.MODBUS_RTU, serial_params=serial)),
            ("bacnet", 77, state.upsert_bacnet, state.bacnet_devices,
             lambda: BACnetDevice(device_id=77, address="10.0.0.7")),
            ("ip", "10.0.0.9", state.upsert_ip_host, state.ip_hosts, lambda: IPHost(ip="10.0.0.9")),
        )
        for proto, ident, upsert, devices, make in cases:
            with self.subTest(proto=proto):
                upsert(make())
                state.update_device_commissioning(proto, ident, "warning", "Morsetto lento", "Rossi")
                upsert(make())
                dev = next(iter(devices.values()))
                self.assertEqual((dev.commissioning_status, dev.commissioning_notes, dev.commissioned_by),
                                 ("warning", "Morsetto lento", "Rossi"))

    async def test_same_unit_on_two_gateway_ports_is_two_devices(self):
        for port in (502, 503):
            state.upsert_modbus(ModbusDevice(slave_id=1, protocol=Protocol.MODBUS_TCP, ip="10.0.0.1", tcp_port=port))
        self.assertEqual(sorted(state.modbus_devices), ["10.0.0.1-1", "10.0.0.1:503-1"])
        state.restore_snapshot(state.snapshot())
        self.assertEqual(len(state.modbus_devices), 2)

    async def test_a_different_bacnet_node_does_not_inherit_the_outcome(self):
        state.upsert_bacnet(BACnetDevice(device_id=77, address="10.0.0.7"))
        state.update_device_commissioning("bacnet", 77, "ok")
        state.upsert_bacnet(BACnetDevice(device_id=77, address="10.0.0.8"))
        self.assertIsNone(state.bacnet_devices[77].commissioning_status)

    async def test_demo_leaves_no_false_address_conflicts(self):
        await simulator.start()
        await simulator.stop()
        state.upsert_ip_host(IPHost(ip="192.168.1.1", mac="AA:BB:CC:00:11:22"))
        state.upsert_bacnet(BACnetDevice(device_id=1001, address="10.0.0.50"))
        self.assertEqual(state.address_conflicts(), {"bacnet_ids": {}, "ip_macs": {}})

    async def test_restored_session_does_not_keep_the_previous_bus_health(self):
        empty = state.snapshot()
        state.update_bus_health(BusHealth(crc_errors=9))
        state.restore_snapshot(empty)
        self.assertIsNone(state.bus_health)


# ── Trend e letture ───────────────────────────────────────────────────────────

class TestReadings(IsolatedCase):
    async def test_event_count_is_not_capped_by_the_page(self):
        from api import commissioning
        events = [{"point_id": None, "kind": "high", "message": "x", "value": 1.0}] * 250
        with mock.patch.object(commissioning, "store", self.store):
            self.store.create_campaign("c1", "Prova", 1.0, None, [])
            self.store.add_cycle("c1", 1.0, [], events)
            listed = next(c for c in self.store.list_campaigns() if c["id"] == "c1")
            detail = await commissioning.get_trend("c1", 300)
        self.assertEqual(detail["event_count"], 250)
        self.assertEqual(detail["event_count"], listed["event_count"])

    async def test_early_timer_wakeup_does_not_duplicate_samples(self):
        """L'orologio di Windows ha passi di 15 ms: il timer può scattare in anticipo."""
        from core.trend_recorder import Campaign, TrendRecorder
        campaign = Campaign("c1", "Prova", 0.1, None, [])
        recorder = TrendRecorder(self.store)
        started = asyncio.get_running_loop().time()
        times = []

        async def _cycle(_):
            times.append(asyncio.get_running_loop().time() - started)
            if len(times) == 5:
                campaign.stop_event.set()

        real_wait = asyncio.wait_for

        async def _early(awaitable, timeout):
            return await real_wait(awaitable, max(0.0, timeout - 0.03))

        with mock.patch.object(recorder, "_cycle", _cycle), mock.patch.object(self.store, "finish_campaign"), \
                mock.patch("core.trend_recorder.asyncio.wait_for", _early):
            await recorder._run(campaign, "trend:c1")
        self.assertGreater(min(b - a for a, b in zip(times, times[1:])), 0.05, times)

    def test_nan_registers_produce_valid_json(self):
        """0x7FC0 0x0000 è il «valore non disponibile» di molti contatori."""
        from scanners.field_tools import decode_modbus_value
        decoded = decode_modbus_value([0x7FC0, 0])
        json.dumps(decoded, allow_nan=False)
        self.assertIsNone(decoded["float32_be"])

    def test_small_floats_are_not_rounded_to_zero(self):
        from scanners.field_tools import decode_modbus_value, encode_modbus_value
        self.assertAlmostEqual(decode_modbus_value(encode_modbus_value(0.00002, "float32"))["float32_be"], 0.00002)


# ── Interfaccia ───────────────────────────────────────────────────────────────

@unittest.skipUnless(NODE, "node non disponibile")
class TestFrontend(unittest.TestCase):
    """Esegue le funzioni reali di app.js, estratte per nome, dentro Node."""

    def run_js(self, names: list[str], script: str):
        source = APP_JS.read_text(encoding="utf-8")
        parts = []
        for name in names:
            start = source.index(f"function {name}(")
            parts.append(source[start:source.index("\n}\n", start) + 3])
        out = subprocess.run([NODE, "-"], input="\n".join(parts) + script, capture_output=True,
                             text=True, encoding="utf-8", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_mistyped_values_are_refused_not_sent_as_zero(self):
        cases = [["abc", "uint16", 6], ["21.5", "uint16", 6], ["12abc", "uint16", 6], ["boh", "bool", 5],
                 ["x", "float32", 16], ["21,5", "float32", 16], ["0x1F", "uint16", 6], ["1, 2", "uint16", 16],
                 ["off", "bool", 5], ["-5", "int16", 6]]
        got = self.run_js(["parseModbusValuesInput"], f"""
          console.log(JSON.stringify({json.dumps(cases)}.map(c => parseModbusValuesInput(...c))));""")
        self.assertEqual(got, [[], [], [], [], [], [21.5], [31], [1, 2], [False], [-5]])

    def test_device_text_cannot_become_markup_or_code(self):
        """I nomi arrivano dagli apparati: vanno mostrati, non interpretati."""
        evil = "<img src=x onerror=alert(1)>"
        got = self.run_js(["escapeHtml", "jsArg", "modbusKey", "deviceRef", "renderCommissioningPill", "renderBACnetTable", "renderKNXTable",
                           "renderModbusTable"], f"""
          const window = {{}}, matchesSearch = () => true, els = {{}};
          const document = {{ getElementById: id => els[id] ||= {{}} }};
          const evil = {json.dumps(evil)};
          const store = {{
            bacnet: [{{device_id: 1, address: evil, vendor_name: evil, model_name: evil, firmware_revision: evil}}],
            knx: [{{individual_address: "1.1.1", ip_address: "10.0.0.1", port: 3671, device_name: evil, serial_number: evil}}],
            modbus: [{{slave_id: 1, ip: "10.0.0.1", vendor_name: evil, model_name: evil}}],
          }};
          renderBACnetTable(); renderKNXTable(); renderModbusTable();
          console.log(JSON.stringify(Object.values(els).map(e => e.innerHTML)));""")
        self.assertEqual(len(got), 3)
        for html in got:
            self.assertNotIn("<img", html)

    def test_same_slave_id_on_two_lines_are_two_devices(self):
        """Con la sola chiave slave il comando andava al primo della lista."""
        got = self.run_js(["modbusKey", "deviceRef", "findDevice", "modbusTarget"], """
          const store = { config: { serial_port: "COM9" }, modbus: [
            { slave_id: 1, serial_params: { port: "COM3", baudrate: 19200, parity: "E", stopbits: 1 } },
            { slave_id: 1, ip: "10.0.0.5", tcp_port: 502 }, { slave_id: 1, ip: "10.0.0.5", tcp_port: 503 }] };
          const keys = store.modbus.map(modbusKey);
          console.log(JSON.stringify([keys, keys.map(k => modbusTarget(findDevice("modbus", k)))]));""")
        devices = [ModbusDevice(slave_id=1, serial_params=SerialParams(port="COM3")),
                   *(ModbusDevice(slave_id=1, protocol=Protocol.MODBUS_TCP, ip="10.0.0.5", tcp_port=p) for p in (502, 503))]
        self.assertEqual(got[0], [state.modbus_key(d) for d in devices])
        self.assertEqual((got[1][0]["port"], got[1][0]["baudrate"], got[1][2]["tcp_port"]), ("COM3", 19200, 503))

    def test_watch_list_decodes_the_declared_format(self):
        got = self.run_js(["watchNumber", "watchRegisterCount", "decodeWatchValue"], """
          const r = (...registers) => ({ success: true, registers });
          console.log(JSON.stringify([decodeWatchValue(r(65486), "int16"), decodeWatchValue(r(0x41AC, 0), "float32"),
            decodeWatchValue(r(0, 0x41AC), "float32_swapped"), decodeWatchValue(r(1), "float32"),
            decodeWatchValue({ success: true, coils: [true] }, "bool"), decodeWatchValue({ success: false }, "uint16"),
            watchNumber("inactive"), watchNumber("boh")]));""")
        self.assertEqual(got, [-50, 21.5, 21.5, None, 1, None, 0, None])

    def test_id_ranges(self):
        got = self.run_js(["parseIdRange"], """
          console.log(JSON.stringify(["5", "1 - 3", "1-2, 9", "0-5", "x", "9-3"].map(parseIdRange)));""")
        self.assertEqual(got, [[5], [1, 2, 3], [1, 2, 9], [], [], []])

    def test_csv_cells_are_data(self):
        got = self.run_js(["csvCell"], """
          console.log(JSON.stringify(['=1+1', 'Sala "A"', -5, null, "#3"].map(csvCell)));""")
        self.assertEqual(got, ['"\'=1+1"', '"Sala ""A"""', '"-5"', '""', '"#3"'])

    def test_apostrophes_do_not_break_the_buttons(self):
        """«Sala d'attesa» chiudeva la stringa JavaScript e il pulsante non agiva."""
        import html
        import re
        name = "Sala d'attesa \"1\"\\"
        markup = self.run_js(["escapeHtml", "jsArg", "renderBACnetObjectsTable"], f"""
          const els = {{}};
          const document = {{ getElementById: id => els[id] ||= {{}} }};
          renderBACnetObjectsTable([{{identifier: "analogInput:1", type: "analogInput", instance: 1,
                                      name: {json.dumps(name)}, present_value: 1, units: "°C"}}]);
          console.log(JSON.stringify(els["bacnet-modal-objects-tbody"].innerHTML));""")
        handlers = [html.unescape(h) for h in re.findall(r'onclick="([^"]*)"', markup)]
        self.assertEqual(len(handlers), 2)
        seen = self.run_js([], f"""
          const seen = [], currentBACnetDeviceId = 7;
          const openBACnetOverrideModal = (...a) => seen.push(a[3]);
          const WatchListManager = {{ addBACnetPoint: (...a) => seen.push(a[4]) }};
          for (const h of {json.dumps(handlers)}) eval(h);
          console.log(JSON.stringify(seen));""")
        self.assertEqual(seen, [name, name])


if __name__ == "__main__":
    unittest.main()
