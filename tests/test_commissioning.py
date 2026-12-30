"""
BHAM – Test del Centro Collaudo e del percorso BACnet reale.

Il dispositivo BACnet di prova è un vero server bacpypes3 su loopback: con il
simulatore disattivato, letture, forzature e arricchimento percorrono la libreria
come in impianto. Fino alla v1.3.0 nessuna di queste operazioni funzionava e
nessun test se ne accorgeva.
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
import csv
import io
import json
import re
import socket
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pydantic import ValidationError

from core import acceptance, resource_guard
from core.acceptance import AcceptanceCheck
from core.audit_journal import audit_journal
from core.commissioning_store import CommissioningStore
from core.plant_doctor import diagnose
from core.safe_mode import safe_mode
from core.simulator import simulator
from core.trend_recorder import TrendPoint, TrendRecorder
from data.maps_manager import maps_manager
from data.models import BACnetDevice, IPHost, KNXDevice, ModbusDevice, Protocol, SerialParams
from data.state import state
from scanners.point_reader import PointReading, PointSpec


def _tcp_point(**kw) -> PointSpec:
    return PointSpec(**{"label": "T", "protocol": "modbus_tcp", "ip": "10.0.0.1", "unit": "°C", **kw})


class IsolatedCase(unittest.IsolatedAsyncioTestCase):
    """Archivio, registro manovre e stato globale separati da quelli dell'utente."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.store = CommissioningStore(self.dir / "collaudo.db")
        self.addCleanup(self.store.close)
        patcher = mock.patch.object(audit_journal, "_path", self.dir / "journal.jsonl")
        patcher.start()
        self.addCleanup(patcher.stop)
        state.clear()
        maps_manager.clear()
        self.addCleanup(state.clear)
        self.addCleanup(maps_manager.clear)

    def journal(self) -> list[dict]:
        path = self.dir / "journal.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# ── BACnet reale su loopback ──────────────────────────────────────────────────

class TestRealBACnet(IsolatedCase):
    DEVICE = 4321

    async def asyncSetUp(self):
        from bacpypes3.ipv4.app import NormalApplication
        from bacpypes3.local.analog import AnalogInputObject, AnalogOutputObject
        from bacpypes3.local.binary import BinaryOutputObject
        from bacpypes3.local.device import DeviceObject
        from bacpypes3.pdu import IPv4Address

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.address = f"127.0.0.1:{port}"
        self.app = NormalApplication(
            DeviceObject(objectIdentifier=("device", self.DEVICE), objectName="Prova", vendorIdentifier=999,
                         vendorName="ACME", modelName="M1", firmwareRevision="9.9", applicationSoftwareVersion="1"),
            IPv4Address(f"127.0.0.1/8:{port}"))
        await asyncio.gather(*self.app.normal.server._transport_tasks)
        self.ai = AnalogInputObject(objectIdentifier=("analog-input", 1), objectName="Temp",
                                    presentValue=21.5, units="degrees-celsius")
        self.ao = AnalogOutputObject(objectIdentifier=("analog-output", 1), objectName="Valvola",
                                     presentValue=5.0, relinquishDefault=5.0, units="percent")
        self.bo = BinaryOutputObject(objectIdentifier=("binary-output", 1), objectName="Ventilatore",
                                     presentValue="active", relinquishDefault="active")
        for obj in (self.ai, self.ao, self.bo):
            self.app.add_object(obj)
        safe_mode.arm(operator="Prova", job_order="T-1", duration_minutes=15)

    async def asyncTearDown(self):
        safe_mode.disarm()
        self.app.close()
        await asyncio.sleep(0)

    async def _override(self, object_type, instance, value, relinquish=False):
        from scanners.field_tools import bacnet_point_override
        return await bacnet_point_override(self.DEVICE, self.address, object_type, instance, value, 8, relinquish)

    async def test_audit_records_the_value_the_device_declares(self):
        """Forzatura accettata ma senza effetto, perché una priorità superiore prevale."""
        from scanners.field_tools import bacnet_point_override
        self.assertTrue((await self._override("analogOutput", 1, 80.0))["success"])
        res = await bacnet_point_override(device_id=self.DEVICE, address=self.address, object_type="analogOutput",
                                          instance=1, value=10.0, priority=12)
        self.assertTrue(res["success"], res)
        self.assertEqual(self.journal()[-1]["value_verified"], 80.0)
        self.assertIn("80", res["message"])

    async def test_read_present_value(self):
        from scanners.field_tools import bacnet_point_read
        res = await bacnet_point_read(self.DEVICE, self.address, "analogInput", 1)
        self.assertTrue(res["success"], res)
        self.assertAlmostEqual(float(res["value"]), 21.5)

    async def test_missing_object_is_an_error_not_a_value(self):
        from scanners.field_tools import bacnet_point_read
        res = await bacnet_point_read(self.DEVICE, self.address, "analogInput", 99)
        self.assertFalse(res["success"])

    async def test_override_and_relinquish(self):
        res = await self._override("analogOutput", 1, 42.0)
        self.assertTrue(res["success"], res)
        self.assertAlmostEqual(float(self.ao.presentValue), 42.0)
        res = await self._override("analogOutput", 1, None, relinquish=True)
        self.assertTrue(res["success"], res)
        self.assertAlmostEqual(float(self.ao.presentValue), 5.0)

    async def test_inactive_really_switches_off(self):
        res = await self._override("binaryOutput", 1, "inactive")
        self.assertTrue(res["success"], res)
        self.assertEqual(str(self.bo.presentValue), "inactive")

    async def test_refused_write_is_journaled_as_failure(self):
        res = await self._override("analogOutput", 77, 3)
        self.assertFalse(res["success"])
        outcomes = [e.get("status") for e in self.journal() if e.get("action") == "bacnet_override"]
        self.assertEqual(outcomes, ["pending", "error"])

    async def test_enrichment(self):
        from scanners.bacnet import BACnetScanner
        dev = BACnetDevice(device_id=self.DEVICE, address=self.address)
        await BACnetScanner("prova")._enrich_devices({self.DEVICE: dev})
        self.assertEqual((dev.vendor_name, dev.model_name, dev.vendor_id), ("ACME", "M1", 999))

    async def test_object_explorer_lists_every_object(self):
        from scanners.bacnet import explore_bacnet_objects
        found = await explore_bacnet_objects(self.DEVICE, self.address)
        objects = found if isinstance(found, list) else found["objects"]
        self.assertLessEqual({"Temp", "Valvola", "Ventilatore"}, {o["name"] for o in objects})


# ── Trend ─────────────────────────────────────────────────────────────────────

class TestTrendPoint(unittest.TestCase):
    def feed(self, point, *values):
        out = []
        for v in values:
            reading = PointReading(ok=False, error="timeout") if v is None else PointReading(ok=True, value=v)
            out += [e["kind"] for e in point.evaluate(reading)]
        return out

    def test_alarms_fire_on_transitions_only(self):
        point = TrendPoint(_tcp_point(), low=5, high=10)
        self.assertEqual(self.feed(point, 7, 11, 12, 8, 4, 3, 6), ["high", "clear", "low", "clear"])

    def test_isolated_failure_is_not_comm_lost(self):
        self.assertEqual(self.feed(TrendPoint(_tcp_point()), None, None, 1, None, None), [])

    def test_comm_lost_once_then_restored(self):
        self.assertEqual(self.feed(TrendPoint(_tcp_point()), *[None] * 6, 1), ["comm_lost", "clear"])


class TestTrendRecorder(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.recorder = TrendRecorder(self.store)

    async def _record(self, readings, point=None, cycles=2, **limits):
        feed = iter(readings)
        reader = mock.AsyncMock(side_effect=lambda specs, timeout: [next(feed) for _ in specs])
        with mock.patch("core.trend_recorder.read_points", reader):
            cid = await self.recorder.start("t", [TrendPoint(point or _tcp_point(), **limits)], 1.0)
            async with asyncio.timeout(10):
                while reader.await_count < cycles:
                    await asyncio.sleep(0.02)
            await self.recorder.stop(cid)
        return cid

    async def test_samples_and_failures_are_stored(self):
        cid = await self._record([PointReading(ok=True, value=20), PointReading(ok=False, error="timeout")])
        pid = self.store.get_points(cid)[0]["id"]
        stats = self.store.point_stats(cid)[pid]
        self.assertEqual((stats["total"], stats["good"], stats["avg"]), (2, 1, 20))
        self.assertEqual(self.store.get_campaign(cid)["status"], "completed")

    async def test_serial_port_is_exclusive_and_released(self):
        spec = PointSpec(label="R", protocol="modbus_rtu", port="COM9")
        reader = mock.AsyncMock(return_value=[PointReading(ok=True, value=1)])
        with mock.patch("core.trend_recorder.read_points", reader):
            cid = await self.recorder.start("a", [TrendPoint(spec)], 1.0)
            with self.assertRaises(resource_guard.ResourceBusyError):
                await self.recorder.start("b", [TrendPoint(spec)], 1.0)
            await self.recorder.stop(cid)
            again = await self.recorder.start("c", [TrendPoint(spec)], 1.0)
            await self.recorder.stop(again)

    async def test_duration_ends_the_campaign(self):
        reader = mock.AsyncMock(return_value=[PointReading(ok=True, value=1)])
        with mock.patch("core.trend_recorder.read_points", reader):
            cid = await self.recorder.start("d", [TrendPoint(_tcp_point())], 1.0, duration_s=0.05)
            for _ in range(200):
                if not self.recorder.is_active(cid):
                    break
                await asyncio.sleep(0.02)
        self.assertEqual(self.store.get_campaign(cid)["status"], "completed")

    async def test_crash_leaves_campaign_interrupted(self):
        self.store.create_campaign("orfana", "x", 1, None, [{"spec": {}, "low": None, "high": None}])
        self.assertEqual(self.store.mark_interrupted(), 1)
        self.assertEqual(self.store.get_campaign("orfana")["status"], "interrupted")

    async def test_emergency_stop_reaches_trends(self):
        from api import routes
        reader = mock.AsyncMock(return_value=[PointReading(ok=True, value=1)])
        with mock.patch("core.trend_recorder.read_points", reader), \
                mock.patch("core.trend_recorder.trend_recorder", self.recorder):
            cid = await self.recorder.start("e", [TrendPoint(_tcp_point())], 1.0)
            res = await routes.abort_all_scans()
        self.assertIn(f"trend:{cid}", res["sessions"])
        self.assertFalse(self.recorder.is_active(cid))


# ── Prove di accettazione ─────────────────────────────────────────────────────

class TestAcceptance(IsolatedCase):
    def test_criteria(self):
        p = _tcp_point()
        approx = AcceptanceCheck(point=p, operator="approx", expected=20.1, tolerance=0.1)
        self.assertTrue(approx.accepts(20.2))      # 20.2 - 20.1 > 0.1 in virgola mobile
        self.assertFalse(approx.accepts(20.21))
        between = AcceptanceCheck(point=p, operator="between", low=1, high=2)
        self.assertEqual([between.accepts(v) for v in (0.99, 1, 2, 2.01)], [False, True, True, False])
        self.assertFalse(AcceptanceCheck(point=p, operator="gte", expected=3).accepts(2.9))
        self.assertFalse(AcceptanceCheck(point=p, operator="lte", expected=3).accepts(3.1))

    def test_incomplete_criteria_are_rejected(self):
        for kw in ({"operator": "approx"}, {"operator": "between", "low": 1},
                   {"operator": "between", "low": 2, "high": 1}, {"operator": "gte", "expected": float("nan")}):
            with self.subTest(kw), self.assertRaises(ValidationError):
                AcceptanceCheck(point=_tcp_point(), **kw)

    async def _run(self, reading, **check):
        dev = ModbusDevice(slave_id=1, protocol=Protocol.MODBUS_TCP, ip="10.0.0.1")
        state.upsert_modbus(dev)
        model = AcceptanceCheck(point=_tcp_point(), **check)
        self.store.save_plan("p", "Piano", [model.model_dump()])
        with mock.patch.object(acceptance, "read_points", mock.AsyncMock(return_value=[reading])):
            run = await acceptance.run_plan("p", operator="Prova", apply_to_devices=True, store=self.store)
        return run, dev

    async def test_pass_updates_device_and_journal(self):
        run, dev = await self._run(PointReading(ok=True, value=20, text="20"))
        self.assertEqual((run["verdict"], dev.commissioning_status), ("passed", "ok"))
        entry = next(e for e in self.journal() if e.get("action") == "acceptance_run")
        self.assertIn(run["digest"], json.dumps(entry))

    async def test_unreadable_required_point_fails(self):
        run, dev = await self._run(PointReading(ok=False, error="timeout"))
        self.assertEqual((run["verdict"], run["counts"]["error"], dev.commissioning_status), ("failed", 1, "failed"))

    async def test_optional_failure_is_a_reserve(self):
        run, _ = await self._run(PointReading(ok=True, value=9, text="9"), operator="lte", expected=5, required=False)
        self.assertEqual(run["verdict"], "reserve")

    async def test_tampering_is_detected(self):
        run, _ = await self._run(PointReading(ok=True, value=9, text="9"), operator="lte", expected=5)
        self.assertTrue(acceptance.present_run(self.store.get_run(run["id"]))["intact"])
        self.store.close()
        with sqlite3.connect(self.store.path) as db:
            db.execute("UPDATE runs SET document = replace(document, '\"failed\"', '\"passed\"')")
        db.close()
        self.assertFalse(acceptance.present_run(self.store.get_run(run["id"]))["intact"])

    async def test_report_excludes_other_sites(self):
        run, dev = await self._run(PointReading(ok=True, value=1, text="1"))
        self.assertEqual([r["id"] for r in acceptance.runs_for_report(self.store)], [run["id"]])
        with mock.patch.object(state, "session_config", mock.Mock(site_name="Altro cantiere")):
            self.assertEqual(acceptance.runs_for_report(self.store), [])


# ── Diagnosi ──────────────────────────────────────────────────────────────────

class TestPlantDoctor(IsolatedCase):
    def codes(self):
        report = diagnose(state, self.store)
        self.assertEqual(report["rules_failed"], [])
        return {f["code"]: f for f in report["findings"]}, report

    def test_empty_inventory_has_no_score(self):
        self.assertIsNone(self.codes()[1]["score"])

    def test_duplicate_bacnet_id_is_critical(self):
        state.upsert_bacnet(BACnetDevice(device_id=7, address="10.0.0.7"))
        self.assertNotIn("BAC-DUP-ID", self.codes()[0])
        for address in ("10.0.0.7", "10.0.0.8"):
            state.record_bacnet_id_claim(7, address)
        found, report = self.codes()
        self.assertEqual(found["BAC-DUP-ID"]["severity"], "critical")
        self.assertLessEqual(report["score"], 75)

    def test_ip_conflict(self):
        for mac in ("aa:aa:aa:aa:aa:aa", "bb:bb:bb:bb:bb:bb"):
            state.upsert_ip_host(IPHost(ip="10.0.0.9", mac=mac))
        self.assertIn("IP-CONFLICT", self.codes()[0])

    def test_duplicate_knx_address(self):
        for ip in ("10.0.0.1", "10.0.0.2"):
            state.upsert_knx(KNXDevice(individual_address="1.1.1", ip_address=ip))
        self.assertIn("KNX-DUP-IA", self.codes()[0])

    def test_mixed_serial_framing(self):
        for sid, baud in ((1, 9600), (2, 19200)):
            state.upsert_modbus(ModbusDevice(slave_id=sid, protocol=Protocol.MODBUS_RTU, serial_params=SerialParams(port="COM3", baudrate=baud)))
        self.assertIn("RTU-MIXED-FRAMING", self.codes()[0])


# ── Esportazioni sulle forme reali dei dati ───────────────────────────────────

class TestExportsOnRealShapes(IsolatedCase):
    def setUp(self):
        super().setUp()
        dev = ModbusDevice(slave_id=3, protocol=Protocol.MODBUS_TCP, ip="10.0.0.3")
        dev.registers = {"reg_12": {"address": 12, "value": 255, "type": "holding"}}
        state.upsert_modbus(dev)
        bac = BACnetDevice(device_id=55, address="10.0.0.5", vendor_name="A & B <Ltd>")
        bac.object_list = [{"identifier": "analog-output,4", "type": "analog-output", "instance": 4, "name": "Valvola"}]
        state.upsert_bacnet(bac)
        state.upsert_ip_host(IPHost(ip="10.0.0.6", services={80: "HTTP", 502: "Modbus"}))

    def test_tags_keep_address_name_and_type(self):
        from core.tag_exporter import export_scada_tags
        text = export_scada_tags("standard_csv")[0]
        rows = list(csv.reader(io.StringIO(text)))
        self.assertTrue(any("12" in row for row in rows), text)
        self.assertRegex(text, r"(?i)analog.?output")
        self.assertIn("Valvola", text)

    def test_reports_with_host_services(self):
        from openpyxl import load_workbook
        from reports.excel import generate_excel
        from reports.pdf import generate_pdf
        generate_excel(str(self.dir / "r.xlsx"))
        generate_pdf(str(self.dir / "r.pdf"))
        self.assertTrue((self.dir / "r.pdf").read_bytes().startswith(b"%PDF-"))
        book = load_workbook(self.dir / "r.xlsx")
        self.addCleanup(book.close)
        self.assertIn("Prove di Collaudo", book.sheetnames)
        cells = [str(c.value) for ws in book for row in ws.iter_rows() for c in row if c.value is not None]
        self.assertTrue(any("HTTP" in c and "Modbus" in c for c in cells))


# ── Contratto API e interfaccia ───────────────────────────────────────────────

class AsgiResponse:
    def __init__(self, messages):
        self.status_code = messages[0]["status"]
        self.headers = {k.decode().lower(): v.decode() for k, v in messages[0]["headers"]}
        self.text = b"".join(m.get("body", b"") for m in messages[1:]).decode("utf-8")

    def json(self):
        return json.loads(self.text)


async def asgi_request(app, method, path, body=None, client="127.0.0.1", headers=()) -> AsgiResponse:
    """Richiesta HTTP all'app senza client esterni: httpx non è una dipendenza di BHAM."""
    path, _, query = path.partition("?")
    payload = b"" if body is None else json.dumps(body).encode()
    pending = [{"type": "http.request", "body": payload, "more_body": False}]
    sent = []

    async def receive():
        if pending:
            return pending.pop()
        await asyncio.Event().wait()

    async def send(message):
        sent.append(message)

    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
               "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": query.encode(),
               "root_path": "", "headers": [
                   (k.encode(), v.encode()) for k, v in
                   {"host": "127.0.0.1", "content-type": "application/json", **dict(headers)}.items()],
               "client": (client, 5000), "server": ("127.0.0.1", 80)}, receive, send)
    return AsgiResponse(sent)


class TestApi(IsolatedCase):
    async def test_flow_over_http(self):
        """Percorso completo sulle route vere, response_model compresi."""
        from api import commissioning
        from main import app
        recorder = TrendRecorder(self.store)

        def run_plan(*args, **kw):
            return acceptance.run_plan(*args, **{**kw, "store": self.store})

        async def call(method, path, code=(200, 201), body=None):
            res = await asgi_request(app, method, f"/api/v1/commissioning{path}", body)
            self.assertIn(res.status_code, code, f"{method} {path}: {res.text[:300]}")
            return res

        await simulator.start()
        try:
            with mock.patch.object(commissioning, "store", self.store), \
                    mock.patch.object(commissioning, "trend_recorder", recorder), \
                    mock.patch.object(commissioning, "run_plan", run_plan):
                self.assertIsNotNone((await call("GET", "/diagnosis")).json()["score"])
                points = (await call("GET", "/points")).json()
                self.assertGreater(len(points), 10)

                body = {"name": "t", "interval_s": 1, "points": [{"point": points[0]}]}
                tid = (await call("POST", "/trends", body=body)).json()["id"]
                await call("DELETE", f"/trends/{tid}", (409,))
                await call("POST", f"/trends/{tid}/stop")
                self.assertEqual((await call("GET", f"/trends/{tid}")).json()["status"], "completed")
                export = await call("GET", f"/trends/{tid}/csv")
                self.assertIn("text/csv", export.headers["content-type"])
                await call("DELETE", f"/trends/{tid}")
                await call("GET", f"/trends/{tid}", (404,))

                checks = (await call("GET", "/plans/draft")).json()
                plan = (await call("POST", "/plans", body={"name": "p", "checks": checks})).json()
                run = (await call("POST", f"/plans/{plan['id']}/run", body={"operator": "Prova"})).json()
                self.assertTrue(run["simulated"])
                self.assertEqual(len((await call("GET", "/runs")).json()), 1)
        finally:
            await simulator.stop()


class TestFrontend(unittest.TestCase):
    JS = REPO_ROOT / "frontend" / "js"

    def test_translations_are_complete(self):
        text = (self.JS / "i18n.js").read_text(encoding="utf-8")
        source = (self.JS / "commissioning.js").read_text(encoding="utf-8")
        defined = re.findall(r"^\s+(cc_\w+):", text, re.M)
        self.assertEqual({k: defined.count(k) for k in set(defined)}, {k: 3 for k in set(defined)})
        used = set(re.findall(r'"(cc_\w+)"', source))
        self.assertEqual(used - set(defined), set())

    def test_live_log_escapes_field_text(self):
        source = (self.JS / "app.js").read_text(encoding="utf-8")
        body = source[source.index("function log(rawMsg"):source.index("function filterConsoleLogs")]
        self.assertIn("escapeHtml(clean)", body)


if __name__ == "__main__":
    unittest.main()
