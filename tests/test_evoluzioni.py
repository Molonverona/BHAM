"""
BHAM – Demo Mode isolata, Modalità Integrazione, componenti esterni, verifica
dei MAC in conflitto e mappe per linea.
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
import io
import json
import sys
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import companions, resource_guard
from core.config import settings
from core.integrations import IntegrationSettings, integrations, normalize_origin
from core.simulator import simulator
from data.maps_manager import maps_manager
from data.models import IPHost, ModbusDevice, Protocol, ScanStatus, SerialParams
from data.state import state
from main import app
from tests.test_commissioning import IsolatedCase, asgi_request

SITE = {"origin": "https://portale.example", "sec-fetch-site": "cross-site"}


class TestDemoIsolation(IsolatedCase):
    async def asyncSetUp(self):
        await simulator.start()
        self.addAsyncCleanup(simulator.stop)
        self.addCleanup(resource_guard.reset)
        # Qualunque porta o trasmissione vera fa fallire la prova.
        refuse = AssertionError("rete o porta vera in Demo Mode")
        for target in ("serial.Serial", "pymodbus.client.ModbusSerialClient", "pymodbus.client.ModbusTcpClient",
                       "asyncio.open_connection", "scapy.sendrecv.srp", "scanners.bacnet_client.bacnet_client",
                       "socket.socket.sendto", "socket.socket.bind"):
            patcher = mock.patch(target, side_effect=refuse)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def finished(self, session_id):
        async with asyncio.timeout(10):
            while state.sessions[session_id].finished_at is None:
                await asyncio.sleep(0.05)
        return state.sessions[session_id]

    async def test_every_scan_stays_inside_the_virtual_plant(self):
        cases = {
            "/scan/modbus/rtu": ({"port": "COM1"}, 2),
            "/scan/modbus/tcp": ({"hosts": ["192.168.1.50"]}, 1),
            "/scan/serial/sniff": ({"port": "COM1", "duration": 0.6}, 2),
            "/scan/bacnet/ip": ({}, 2),
            "/scan/knx/ip": ({}, 2),
            "/scan/arp": ({}, 5),
            "/scan/ip": ({"subnet": "192.168.1.0/24"}, 5),
        }
        state.clear()  # l'operatore ha svuotato l'elenco: le scansioni lo ricostruiscono
        for path, (body, expected) in cases.items():
            with self.subTest(path):
                res = await asgi_request(app, "POST", "/api/v1" + path, body)
                self.assertEqual(res.status_code, 200, res.text)
                session = await self.finished(res.json()["session_id"])
                self.assertEqual((session.status, session.found_devices), (ScanStatus.COMPLETED, expected))
                self.assertTrue(session.parameters["simulated"])
        self.assertEqual((len(state.modbus_devices), len(state.bacnet_devices)), (3, 2))

    async def test_single_device_tools_do_not_leave_the_virtual_plant(self):
        fc43 = await asgi_request(app, "POST", "/api/v1/diag/modbus/fc43", {"port": "COM1", "slave_id": 1})
        self.assertEqual(fc43.json()["vendor_name"], "Climaveneta")
        objects = await asgi_request(app, "GET", "/api/v1/bacnet/devices/1001/objects")
        self.assertEqual(objects.json()["count"], 12)
        monitor = await asgi_request(app, "POST", "/api/v1/knx/monitor/start")
        self.assertTrue(monitor.json()["running"])
        for path in ("tables", "bdt", "fdt"):
            res = await asgi_request(app, "GET", f"/api/v1/bacnet/bbmd/{path}?bbmd_ip=192.0.2.1")
            self.assertEqual(res.status_code, 409)
        self.assertEqual((await asgi_request(app, "POST", "/api/v1/scan/ip/cards", {"ip": "192.0.2.5"})).status_code, 409)

    async def test_continuous_listening_stops_on_request(self):
        res = await asgi_request(app, "POST", "/api/v1/scan/serial/sniff", {"port": "COM1", "duration": 0})
        sid = res.json()["session_id"]
        await asyncio.sleep(0.2)
        await asgi_request(app, "POST", f"/api/v1/scan/abort/{sid}")
        self.assertEqual((await self.finished(sid)).status, ScanStatus.ABORTED)

    async def test_mode_does_not_change_while_the_field_is_in_use(self):
        await asgi_request(app, "POST", "/api/v1/demo/disable")
        resource_guard.acquire("serial:COM7", "prova", "Scansione Modbus RTU")
        res = await asgi_request(app, "POST", "/api/v1/demo/enable")
        self.assertEqual(res.status_code, 409)
        self.assertIn("Scansione Modbus RTU", res.text)
        self.assertFalse(simulator.is_active)


class TestIntegrationMode(IsolatedCase):
    def setUp(self):
        super().setUp()
        for name, value in {"_explicit_path": self.dir / "integrazioni.json", "_loaded": False,
                            "_enabled": False, "_origins": []}.items():
            patcher = mock.patch.object(integrations, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(settings, "lan_auth_required", True)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def status(self, path="/api/v1/state", client="127.0.0.1", headers=SITE, method="GET", body=None):
        return (await asgi_request(app, method, path, body, client=client, headers=headers)).status_code

    async def test_only_listed_sites_get_in_and_only_when_enabled(self):
        self.assertEqual(await self.status(), 401)
        integrations.update(True, ["https://Portale.example/pagina"])
        self.assertEqual(await self.status(), 200)
        self.assertEqual(await self.status(headers={"origin": "https://altro.example"}), 401)
        self.assertEqual(await self.status(headers={"origin": "null"}), 401)
        # Il permesso riguarda il browser di questo PC, non la rete.
        self.assertEqual(await self.status(client="192.168.1.77"), 401)
        # Il token non esce: varrebbe anche dopo aver tolto il sito.
        self.assertEqual(await self.status("/api/v1/network/qr"), 401)
        integrations.update(False, ["https://portale.example"])
        self.assertEqual(await self.status(), 401)

    async def test_asterisk_admits_every_site(self):
        integrations.update(True, ["*"])
        self.assertEqual(await self.status(headers={"origin": "https://qualunque.example"}), 200)

    async def test_an_admitted_site_cannot_extend_its_own_powers(self):
        integrations.update(True, ["*"])
        body = {"enabled": True, "origins": ["*"]}
        self.assertEqual(await self.status("/api/v1/system/integrations", method="PUT", body=body), 403)
        with mock.patch.object(companions, "start_install", side_effect=AssertionError("avviato")):
            self.assertEqual(await self.status("/api/v1/system/companions/npcap/install", method="POST"), 403)
            token = {"x-bham-token": settings.api_token}
            self.assertEqual(await self.status("/api/v1/system/companions/npcap/install", client="192.168.1.77",
                                               headers=token, method="POST"), 403)

    async def test_choice_is_saved_and_audited(self):
        res = await asgi_request(app, "PUT", "/api/v1/system/integrations",
                                 {"enabled": True, "origins": ["portale.example", "https://portale.example:443"]})
        self.assertEqual(res.json(), {"enabled": True, "origins": ["https://portale.example"]})
        self.assertTrue(IntegrationSettings(self.dir / "integrazioni.json").allows("https://portale.example"))
        self.assertIn("integration_mode", [e["action"] for e in self.journal()])
        empty = await asgi_request(app, "PUT", "/api/v1/system/integrations", {"enabled": True, "origins": []})
        self.assertEqual(empty.status_code, 422)

    def test_unreadable_settings_admit_nobody(self):
        path = self.dir / "rotto.json"
        path.write_text('{"enabled": true, "origins": "*"', encoding="utf-8")
        self.assertFalse(IntegrationSettings(path).allows("https://portale.example"))
        for bad in ("javascript:alert(1)", "https://", "ftp://x.example", "https://a:b@x.example"):
            with self.subTest(bad), self.assertRaises(ValueError):
                normalize_origin(bad)


class TestCompanions(unittest.TestCase):
    def serve(self, url, body=b""):
        res = mock.MagicMock()
        stream = io.BytesIO(body)
        res.geturl.return_value, res.read.side_effect = url, stream.read
        res.__enter__.return_value = res
        return mock.patch("urllib.request.urlopen", return_value=res)

    def test_newest_official_installer_is_chosen(self):
        page = b'<a href="dist/npcap-1.9.exe"> <a href="dist/npcap-1.90.exe"> <a href="dist/npcap-1.89.exe">'
        with self.serve("https://npcap.com/", page):
            self.assertEqual(companions.latest_npcap(), ("https://npcap.com/dist/npcap-1.90.exe", "1.90"))

    def test_redirects_outside_the_official_site_are_refused(self):
        for url in ("https://npcap.com.example/x.exe", "http://npcap.com/x.exe", "https://evilnpcap.com/x.exe"):
            with self.subTest(url), self.serve(url), self.assertRaises(companions.InstallError):
                companions._open("https://npcap.com/x.exe", "npcap.com")

    def test_only_the_expected_signature_is_executed(self):
        url = "https://npcap.com/dist/npcap-1.90.exe"
        for signer, runs in (("", False), ("Altra Azienda", False), ("Nmap Software LLC", True)):
            with self.subTest(signer), self.serve(url, b"MZ"), \
                 mock.patch.object(companions, "signer_of", return_value=signer), \
                 mock.patch.object(companions, "run_elevated", return_value=0) as run:
                if runs:
                    self.assertEqual(companions.install_signed(url, "npcap.com", companions.NPCAP_PUBLISHERS, ""), 0)
                else:
                    with self.assertRaises(companions.InstallError):
                        companions.install_signed(url, "npcap.com", companions.NPCAP_PUBLISHERS, "")
                self.assertEqual(run.called, runs)

    @unittest.skipUnless(sys.platform == "win32", "firma Authenticode")
    def test_signature_is_read_from_windows(self):
        self.assertEqual(companions.signer_of(REPO_ROOT / "main.py"), "")
        system = Path(_os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        self.assertEqual(companions.signer_of(system), "Microsoft Corporation")

    def test_powershell_7_environment_is_not_inherited(self):
        done = SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch.dict(_os.environ, {"PSModulePath": "C:/pwsh7"}), \
             mock.patch.object(companions.subprocess, "run", return_value=done) as run:
            companions._powershell("x", "valore")
        env = run.call_args.kwargs["env"]
        self.assertNotIn("PSMODULEPATH", {k.upper() for k in env})
        self.assertEqual(env["BHAM_ARG0"], "valore")

    def component(self, checks, install=lambda: None):
        results = iter(checks)
        return companions.Component("finto", "Finto", "prova", True, "Installa", False,
                                    lambda: companions.Status(next(results), "stato"), install, lambda: True)

    def test_success_is_declared_only_after_a_new_check(self):
        with mock.patch.dict(companions.COMPONENTS, {"finto": self.component([True])}):
            self.assertIn("a posto", companions.install("finto"))
        with mock.patch.dict(companions.COMPONENTS, {"finto": self.component([False])}):
            with self.assertRaises(companions.InstallError):
                companions.install("finto")

    def test_background_install_reports_errors_and_runs_once(self):
        gate = threading.Event()

        def fail():
            gate.wait(5)
            raise companions.InstallError("annullata")
        with mock.patch.dict(companions.COMPONENTS, {"finto": self.component([False] * 50, fail)}, clear=True), \
             mock.patch.dict(companions._jobs, clear=True):
            self.assertTrue(companions.start_install("finto"))
            self.assertFalse(companions.start_install("finto"))
            gate.set()
            for t in threading.enumerate():
                if t.name == "setup-finto":
                    t.join(5)
            self.assertEqual(companions.overview()[0]["job"], {"state": "error", "message": "annullata"})

    def test_command_line_setup(self):
        done = []
        with mock.patch.dict(companions.COMPONENTS,
                             {"finto": self.component([False, True, False], lambda: done.append(1))}, clear=True), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(companions.run_setup(lambda q: True), 0)
            self.assertEqual(companions.run_setup(lambda q: False), 1)
        self.assertEqual(done, [1])

    def test_npcap_open_to_all_users_does_not_need_an_administrator(self):
        from core import priv_check
        for admin_only, expected in ((False, True), (True, False)):
            with self.subTest(admin_only), mock.patch.object(priv_check, "_windows_is_admin", return_value=False), \
                 mock.patch.object(priv_check, "_windows_has_npcap", return_value=True), \
                 mock.patch.object(priv_check, "windows_npcap_admin_only", return_value=admin_only):
                self.assertEqual(priv_check._windows_report().has_cap_net_raw, expected)


class TestCardProbe(IsolatedCase):
    A, B, IP = "00:11:22:33:44:55", "66:77:88:99:aa:bb", "192.0.2.5"

    def wire(self, packets, iface=None, timeout=None, multi=False, verbose=None):
        """Rete finta: A ha Modbus e nome PLC, B solo HTTP. Risponde solo il MAC interpellato."""
        from scapy.layers.inet import IP, TCP, UDP
        from scapy.layers.l2 import ARP, Ether
        from scapy.packet import Raw
        answers = []
        for sent in packets if isinstance(packets, list) else [packets]:
            sent.sent_time = 1.0
            replies = []
            if sent.haslayer(ARP):
                replies = [Ether(src=m, dst="02:00:00:00:00:01") / ARP(op=2, hwsrc=m, psrc=self.IP) for m in (self.A, self.B)]
            elif sent.haslayer(TCP):
                port = sent[TCP].dport
                flags = "SA" if (sent.dst, port) in ((self.A, 502), (self.B, 80)) else "RA"
                replies = [Ether(src=sent.dst, dst="02:00:00:00:00:01") / IP(src=self.IP) / TCP(sport=port, flags=flags)]
            elif sent.dst == self.A:
                names = bytes([1]) + b"PLC".ljust(15) + b"\0\4\0"
                replies = [Ether(src=self.A, dst="02:00:00:00:00:01") / IP(src=self.IP) / UDP(sport=137) / Raw(b"\0" * 56 + names)]
            for reply in replies:
                reply = Ether(bytes(reply)) if not reply.haslayer(UDP) else reply
                reply.time = 1.002
                answers.append((sent, reply))
        return answers, []

    async def probe(self, gateway="0.0.0.0"):
        from scanners.mac_probe import MacProbe
        session = state.new_session(Protocol.UNKNOWN, {})
        with mock.patch("scapy.sendrecv.srp", side_effect=self.wire), \
             mock.patch("scapy.config.conf.route", SimpleNamespace(route=lambda ip: ("eth0", "192.0.2.1", gateway))), \
             mock.patch("scanners.ip_sniffer.npcap_installed", return_value=True), \
             mock.patch("core.priv_check.has_cap_net_raw", return_value=True):
            await MacProbe(session.id).scan(self.IP)
        return session

    async def test_each_card_is_asked_separately(self):
        # Una scansione normale aveva attribuito ad A anche la porta di B.
        state.upsert_ip_host(IPHost(ip=self.IP, mac=self.A, open_ports=[80, 502, 9999]))
        session = await self.probe()
        self.assertEqual((session.status, session.found_devices), (ScanStatus.COMPLETED, 2), session.error_message)
        cards = {c.mac: (c.open_ports, c.hostname) for c in state.ip_hosts[self.IP].mac_claims}
        self.assertEqual(cards, {self.A: ([502, 9999], "PLC"), self.B: ([80], None)})
        from core.plant_doctor import diagnose
        found = next(f for f in diagnose(state, self.store)["findings"] if f["code"] == "IP-CONFLICT")
        self.assertEqual(found["severity"], "critical")

    async def test_addresses_beyond_a_router_are_declared_unverifiable(self):
        session = await self.probe(gateway="192.0.2.254")
        self.assertEqual(session.status, ScanStatus.ERROR)
        self.assertIn("router", session.error_message)


class TestMapsPerLine(IsolatedCase):
    async def test_same_slave_id_on_two_lines_keeps_two_maps(self):
        from core.tag_exporter import export_scada_tags
        from scanners.point_reader import inventory_points
        for port in ("COM3", "COM4"):
            state.upsert_modbus(ModbusDevice(slave_id=1, serial_params=SerialParams(port=port)))
        maps_manager.import_from_json({"devices": [
            {"slave_id": 1, "device_key": "COM3-1", "points": [{"register": 10, "label": "Pompa"}]},
            {"slave_id": 1, "points": [{"register": 20, "label": "Generica"}]}]})
        self.assertEqual({p.port: p.label for p in inventory_points()}, {"COM3": "Pompa", "COM4": "Generica"})
        copy = json.loads(json.dumps(maps_manager.export_to_json()))
        maps_manager.clear()
        maps_manager.import_from_json(copy)
        self.assertEqual([e.label for e in maps_manager.get_map(1, "COM3-1")], ["Pompa"])
        tags = json.loads(export_scada_tags("json")[0])
        self.assertEqual(sorted(t["tag_name"] for t in (tags["points"] if isinstance(tags, dict) else tags)),
                         ["Generica", "Pompa"])
        res = await asgi_request(app, "GET", "/api/v1/maps/1?device_key=COM3-1")
        self.assertEqual(res.json()["points"][0]["label"], "Pompa")


class TestBenchScript(unittest.TestCase):
    def test_verdict(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("prova_banco", REPO_ROOT / "scripts/prova_banco.py")
        bench = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bench)
        point = mock.AsyncMock(return_value=SimpleNamespace(ok=True, value=1.0, elapsed_ms=1.0, error=None))
        with mock.patch.object(bench, "read_point", point), redirect_stdout(io.StringIO()):
            bench.main(["--bacnet", "192.0.2.7", "--device", "1001", "--oggetto", "analog-value:3", "--letture", "1"])
        asked = point.await_args.args[0]
        self.assertEqual((asked.device_address, asked.device_id, asked.object_type, asked.instance),
                         ("192.0.2.7", 1001, "analog-value", 3))
        base = ["--tcp", "192.0.2.9", "--letture", "3"]
        for ok, extra, code in ((True, ["--atteso", "21"], 0), (True, ["--atteso", "22"], 1), (False, [], 1)):
            reading = SimpleNamespace(ok=ok, value=21.0, elapsed_ms=4.0, error=None if ok else "timeout")
            with self.subTest(extra), mock.patch.object(bench, "read_point", mock.AsyncMock(return_value=reading)), \
                 redirect_stdout(io.StringIO()):
                self.assertEqual(bench.main(base + extra), code)


if __name__ == "__main__":
    unittest.main()
