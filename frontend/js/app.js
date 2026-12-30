
// ── Rapid Scan Modal & Protocol Channel Drawers ──────────────────────────────
function openRapidScanModal() {
  const modal = document.getElementById("modal-rapid-scan");
  if (!modal) return;
  modal.classList.remove("hidden");
  // Sync active Modbus TCP hosts and port into rapid modal
  const curHosts = document.getElementById("tcp-hosts")?.value ||
                   document.getElementById("cfg-tcp-hosts")?.value ||
                   "192.168.1.0/24";
  const curPort = document.getElementById("tcp-port")?.value ||
                  document.getElementById("cfg-modbus-tcp-port")?.value ||
                  "502";
  const rHosts = document.getElementById("rapid-tcp-hosts");
  if (rHosts) rHosts.value = curHosts;
  const rPort = document.getElementById("rapid-tcp-port");
  if (rPort) rPort.value = curPort;
  updateTcpTargetPreview(curHosts, curPort);
  toggleRapidTcpSection();
}

function closeRapidScanModal() {
  document.getElementById("modal-rapid-scan")?.classList.add("hidden");
}

function toggleRapidTcpSection() {
  const chk = document.getElementById("scan-inc-tcp");
  const box = document.getElementById("rapid-tcp-config-box");
  if (box && chk) {
    box.style.opacity = chk.checked ? "1" : "0.45";
    box.style.pointerEvents = chk.checked ? "auto" : "none";
  }
}

function executeRapidScanFromModal() {
  const incRtu = document.getElementById("scan-inc-rtu")?.checked ?? true;
  const incTcp = document.getElementById("scan-inc-tcp")?.checked ?? true;
  const incBacnet = document.getElementById("scan-inc-bacnet")?.checked ?? true;
  const incKnx = document.getElementById("scan-inc-knx")?.checked ?? true;
  const incArp = document.getElementById("scan-inc-arp")?.checked ?? true;

  // Sync rapid modal tcp-hosts back to sidebar and settings
  const rapidHosts = document.getElementById("rapid-tcp-hosts")?.value.trim();
  if (rapidHosts) {
    syncTcpHostsFromInput(rapidHosts);
  }
  const rapidPort = document.getElementById("rapid-tcp-port")?.value.trim();
  if (rapidPort) {
    syncTcpPortFromInput(rapidPort);
  }

  closeRapidScanModal();

  const selectedList = [];
  if (incRtu) selectedList.push("Modbus RTU");
  if (incTcp) selectedList.push("Modbus TCP");
  if (incBacnet) selectedList.push("BACnet/IP");
  if (incKnx) selectedList.push("KNXnet/IP");
  if (incArp) selectedList.push("ARP/IP LAN");

  if (!selectedList.length) {
    showToast("Seleziona almeno un protocollo da scansionare.", "warning");
    return;
  }

  log("================================================================");
  log(`[NET] AVVIO SCANSIONE CONGIUNTA: ${selectedList.join(" + ")}`);
  log("================================================================");

  let delay = 0;
  if (incRtu) {
    setTimeout(startRTU, delay);
    delay += 800;
  }
  if (incTcp) {
    setTimeout(startTCP, delay);
    delay += 800;
  }
  if (incBacnet) {
    setTimeout(startBACnet, delay);
    delay += 800;
  }
  if (incKnx) {
    setTimeout(startKNX, delay);
    delay += 800;
  }
  if (incArp) {
    setTimeout(startARP, delay);
  }
}

function toggleChannelDrawer(proto) {
  const drawer = document.getElementById(`drawer-channel-${proto}`);
  if (drawer) {
    drawer.classList.toggle("hidden");
  }
}

// ── IP Calculation & Host Parsing Helpers ─────────────────────────────────────
function parseHostsList(raw) {
  if (!raw) return [];
  return raw
    .split(/[\n,;]+/)
    .map(h => h.trim())
    .filter(Boolean);
}

function calculateEstimatedIpCount(rawStr) {
  if (!rawStr) return 0;
  const items = rawStr.split(/[\n,;]+/).map(s => s.trim()).filter(Boolean);
  let total = 0;
  for (const item of items) {
    if (item.includes("/")) {
      const parts = item.split("/");
      const prefix = parseInt(parts[1], 10);
      if (!isNaN(prefix) && prefix >= 0 && prefix <= 32) {
        total += Math.min(Math.max(Math.pow(2, 32 - prefix) - 2, 1), 1024);
      } else {
        total += 1;
      }
    } else if (item.includes("-")) {
      const parts = item.split("-");
      const startStr = parts[0].trim();
      const endStr = parts[1].trim();
      const startParts = startStr.split(".");
      if (startParts.length === 4) {
        const startLast = parseInt(startParts[3], 10);
        let endLast = parseInt(endStr, 10);
        if (endStr.includes(".")) {
          endLast = parseInt(endStr.split(".")[3], 10);
        }
        if (!isNaN(startLast) && !isNaN(endLast) && endLast >= startLast) {
          total += (endLast - startLast + 1);
        } else {
          total += 1;
        }
      } else {
        total += 1;
      }
    } else {
      total += 1;
    }
  }
  return total;
}

function updateTcpTargetPreview(rawHosts, portVal) {
  const hosts = rawHosts || document.getElementById("tcp-hosts")?.value || document.getElementById("cfg-tcp-hosts")?.value || "192.168.1.0/24";
  const port = portVal || document.getElementById("tcp-port")?.value || document.getElementById("cfg-modbus-tcp-port")?.value || "502";
  const count = calculateEstimatedIpCount(hosts);
  const countStr = count === 1 ? "1 IP" : `${count} IP`;

  const previewVal = document.getElementById("tcp-target-preview-val");
  if (previewVal) {
    const specs = hosts.split(/[\n,;]+/).map(s => s.trim()).filter(Boolean);
    if (specs.length > 1) {
      previewVal.textContent = `${specs[0]} (+${specs.length - 1})`;
    } else {
      previewVal.textContent = specs[0] || "192.168.1.0/24";
    }
  }

  const portValEl = document.getElementById("tcp-port-preview-val");
  if (portValEl) portValEl.textContent = `:${port}`;

  const b1 = document.getElementById("tcp-hosts-count-badge");
  if (b1) b1.textContent = countStr;
  const b2 = document.getElementById("rapid-tcp-count-badge");
  if (b2) b2.textContent = `${countStr} stimati`;
  const b3 = document.getElementById("cfg-tcp-hosts-count");
  if (b3) b3.textContent = countStr;
}

function syncTcpHostsFromInput(val) {
  const clean = (val || "").trim();
  const inp1 = document.getElementById("tcp-hosts");
  if (inp1 && inp1.value !== val) inp1.value = val;
  const inp2 = document.getElementById("cfg-tcp-hosts");
  if (inp2 && inp2.value !== val) inp2.value = val;
  const inp3 = document.getElementById("rapid-tcp-hosts");
  if (inp3 && inp3.value !== val) inp3.value = val;

  updateTcpTargetPreview(val, document.getElementById("tcp-port")?.value);
  updateChipActive("chips-tcp-hosts", clean);
  localStorage.setItem("bham-tcp-hosts", val);
}

function syncTcpPortFromInput(val) {
  const clean = (val || "").trim();
  const p1 = document.getElementById("tcp-port");
  if (p1 && p1.value !== val) p1.value = val;
  const p2 = document.getElementById("cfg-modbus-tcp-port");
  if (p2 && p2.value !== val) p2.value = val;
  const p3 = document.getElementById("rapid-tcp-port");
  if (p3 && p3.value !== val) p3.value = val;

  updateTcpTargetPreview(document.getElementById("tcp-hosts")?.value, clean);
  updateChipActive("chips-tcp-port", clean);
  localStorage.setItem("bham-tcp-port", val);
}
/**
 * BHAM Frontend – Industrial Telemetry Controller v0.3
 * Features:
 * - Multi-language support (IT, EN, ES) with instant dynamic re-translation
 * - Unified Settings Center with 5 tabs (Hardware, Scan Tunables, UI/Lang, Sessions, Maps)
 * - Interactive Field Manual & Documentation reader
 * - Full Saved Sessions lifecycle: save, inspect, download, restore, delete
 * - BACS Help register maps viewer and live Slave Inspector modal
 * - WebSocket real-time telemetry streaming and high-speed data tables
 */

"use strict";

const API     = "/api/v1";
const wsProto = location.protocol === "https:" ? "wss:" : "ws:";
const WS_URL  = `${wsProto}//${location.host}/api/v1/ws`;

// ── LAN Authentication Token (Zero-Config QR Pairing) ────────────────────────
try {
  const _urlParams = new URLSearchParams(window.location.search);
  if (_urlParams.has("token")) {
    const _t = _urlParams.get("token");
    if (_t) localStorage.setItem("bham-lan-token", _t);
  }
} catch (_) {}

function getLanToken() {
  return localStorage.getItem("bham-lan-token") || "";
}

// Intercept fetch to automatically append X-BHAM-Token header for LAN clients
const _nativeFetch = window.fetch;
window.fetch = function(url, options = {}) {
  const token = getLanToken();
  if (token && typeof url === "string" && (url.startsWith("/api/") || url.includes("/api/"))) {
    options.headers = options.headers || {};
    if (options.headers instanceof Headers) {
      if (!options.headers.has("X-BHAM-Token")) {
        options.headers.set("X-BHAM-Token", token);
      }
    } else if (Array.isArray(options.headers)) {
      options.headers.push(["X-BHAM-Token", token]);
    } else {
      options.headers["X-BHAM-Token"] = token;
    }
  }
  return _nativeFetch(url, options);
};

let ws = null;
let currentFilter = "all";
let currentSearch = "";
let scanStartTime = null;
let scanTimerInterval = null;

// In-memory data store for live rendering and CSV export
const store = {
  modbus: [],
  bacnet: [],
  knx:    [],
  hosts:  [],
  config: null,
};

// ── Internationalization (i18n) Helper ─────────────────────────────────────────

function setAppLanguage(lang) {
  if (window.I18N) {
    window.I18N.setLanguage(lang);
    updateCounts();
    log(`[NET] Lingua interfaccia impostata: ${lang.toUpperCase()}`);
    const sel = document.getElementById("setup-lang");
    if (sel) sel.value = lang;
  }
}

// ── Theme Switcher ─────────────────────────────────────────────────────────────

function setThemeMode(theme) {
  if (theme !== "dark") theme = "light";
  document.documentElement.setAttribute("data-theme", theme);
  const toggleBtn = document.getElementById("theme-toggle-btn");
  const themeText = document.getElementById("theme-text");
  const themeIcon = document.getElementById("theme-icon-dark");

  if (theme === "light") {
    if (themeText) themeText.textContent = window.t ? window.t("theme_light") : "Chiaro";
    if (toggleBtn) toggleBtn.setAttribute("title", "Attiva modalità Scura");
    if (themeIcon) {
      themeIcon.innerHTML = `<circle cx="12" cy="12" r="5"></circle><line x1="12" y1="1" x2="12" y2="3"></line><line x1="12" y1="21" x2="12" y2="23"></line><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"></line><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"></line><line x1="1" y1="12" x2="3" y2="12"></line><line x1="21" y1="12" x2="23" y2="12"></line><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"></line><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"></line>`;
    }
  } else {
    if (themeText) themeText.textContent = window.t ? window.t("theme_dark") : "Scuro";
    if (toggleBtn) toggleBtn.setAttribute("title", "Attiva modalità Chiara");
    if (themeIcon) {
      themeIcon.innerHTML = `<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"></path>`;
    }
  }
  localStorage.setItem("bham-theme-mode", theme);
  const sel = document.getElementById("setup-theme");
  if (sel) sel.value = theme;
}

function toggleTheme() {
  const current = document.documentElement.getAttribute("data-theme") || "light";
  const target = current === "dark" ? "light" : "dark";
  setThemeMode(target);
}

// FORCE RESET legacy dark mode preference
try {
  localStorage.removeItem("bham-theme");
} catch (_) {}
// Default strictly to light mode
setThemeMode(localStorage.getItem("bham-theme-mode") || "light");

// ── WebSocket & Status ─────────────────────────────────────────────────────────

function connectWS() {
  const pingStart = performance.now();
  const token = getLanToken();
  const wsTarget = token ? `${WS_URL}?token=${encodeURIComponent(token)}` : WS_URL;
  ws = new WebSocket(wsTarget);

  ws.onopen = () => {
    const latency = Math.round(performance.now() - pingStart);
    setWsStatus(true, latency || 12);
    log("[NET] Connessione WebSocket attiva con il daemon BHAM.");
    loadInitialState();
  };

  ws.onclose = () => {
    setWsStatus(false);
    log("[WARN] Connessione WebSocket interrotta. Riconnessione tra 3s...");
    setTimeout(connectWS, 3000);
  };

  ws.onerror = () => {
    setWsStatus(false);
  };

  ws.onmessage = (evt) => {
    try {
      handleEvent(JSON.parse(evt.data));
    } catch (e) {
      log("[ERROR] Errore decodifica evento WebSocket: " + e.message);
    }
  };
}

function setWsStatus(connected, latency = 12) {
  const pill = document.getElementById("ws-pill");
  const text = document.getElementById("ws-pill-text");
  if (!pill || !text) return;

  if (connected) {
    pill.className = "bham-ws-pill";
    text.textContent = `Connected | ${latency}ms`;
  } else {
    pill.className = "bham-ws-pill disconnected";
    text.textContent = "Disconnected";
  }
}

// ── WebSocket Event Dispatcher ────────────────────────────────────────────────

function handleEvent(msg) {
  switch (msg.event) {
    case "log":
      log(msg.message, msg.level || "INFO", msg.logger || "");
      break;
    case "snapshot":
      applySnapshot(msg.data);
      break;
    case "config_updated":
      if (msg.config) applyConfig(msg.config);
      break;
    case "device_found":
      if (msg.protocol === "modbus") {
        upsertModbusDevice(msg.device);
      } else if (msg.protocol === "bacnet") {
        upsertBACnetDevice(msg.device);
      } else if (msg.protocol === "knx") {
        upsertKNXDevice(msg.device);
      }
      if (window.BhamAudio) BhamAudio.playDeviceFound();
      break;
    case "host_found":
      upsertHostDevice(msg.host);
      if (window.BhamAudio) BhamAudio.playDeviceFound();
      break;
    case "ip_conflict": {
      if (window.BhamAudio) BhamAudio.playWarning();
      const macs = msg.claims.map(c => `${c.mac} (${c.vendor || "costruttore sconosciuto"})`).join(" e ");
      showToast(`${msg.ip}: rispondono ${msg.claims.length} MAC diversi`, "error", 10000);
      log(`[WARN] [ARP] Possibile conflitto IP su ${msg.ip}: ${macs}. Dati di ogni scheda in Device Lens e in Diagnosi.`, "WARNING");
      break;
    }
    case "device_commissioning_updated":
      if (typeof handleCommissioningUpdated === "function") {
        handleCommissioningUpdated(msg);
      }
      break;
    case "session_update":
      updateTelemetryProgress(msg.session);
      break;
    case "serial_frame":
      if (msg.frame) handleSerialFrame(msg.frame);
      break;
    case "knx_telegram":
      if (msg.telegram) handleKNXTelegram(msg.telegram);
      break;
    case "knx_telegrams_cleared":
      handleKNXTelegramsCleared();
      break;
    case "serial_bus_health":
      if (msg.health) handleBusHealth(msg.health);
      break;
    case "hardware_disconnect":
      if (window.BhamAudio) BhamAudio.playWarning();
      showToast(window.t ? window.t("hw_disconnect_alert") : `Disconnessione hardware rilevata su ${msg.port || 'porta seriale'}`, "error");
      log(`[WARN] [SERIAL] Disconnessione hardware su ${msg.port || 'porta seriale'}: ${msg.error || 'Dispositivo rimosso'}`, "WARNING");
      break;
    case "hardware_reconnect":
      showToast(window.t ? window.t("hw_reconnect_alert") : `Hardware riconnesso con successo su ${msg.port || 'porta seriale'}`, "success");
      log(`[OK] [SERIAL] Hardware riconnesso e riaperto su ${msg.port || 'porta seriale'}`, "INFO");
      break;
    case "demo_status_changed":
      updateDemoModeUI(msg.active !== undefined ? msg.active : msg.enabled);
      break;
    case "state_cleared":
      clearAllTables();
      break;
    case "trend_event":
    case "trend_finished":
      if (window.CommissioningCenter) CommissioningCenter.onEvent(msg);
      break;
  }
}

// ── Initial State Loading ─────────────────────────────────────────────────────

async function loadInitialState() {
  try {
    const [cfgRes, stateRes, demoRes] = await Promise.all([
      fetch(`${API}/setup/config`).then(r => r.json()).catch(() => null),
      fetch(`${API}/state`).then(r => r.json()).catch(() => null),
      fetch(`${API}/demo/status`).then(r => r.json()).catch(() => null),
    ]);

    if (!cfgRes?.configured) {
      openSettingsModal("hw");
      log("[NET] Configurazione assente: apertura guidata impostazioni.");
    } else if (cfgRes.config) {
      applyConfig(cfgRes.config);
    }

    if (stateRes) {
      applySnapshot(stateRes);
    }

    if (demoRes && demoRes.active !== undefined) {
      updateDemoModeUI(demoRes.active);
    }

    refreshMapsStatus();
  } catch (e) {
    console.error("Initial load error:", e);
  }
}

// ── Toast Notifications ───────────────────────────────────────────────────────

function showToast(msg, type = "info", duration = 4000) {
  const container = document.getElementById("bham-toast-container");
  if (!container) return;
  const toast = document.createElement("div");
  toast.className = `bham-toast bham-toast-${type}`;
  let icon = "ℹ️";
  if (type === "success") icon = "✅";
  else if (type === "warn" || type === "warning") icon = "⚠️";
  else if (type === "error") icon = "❌";
  toast.innerHTML = `<span>${icon}</span><span style="flex:1">${escapeHtml(msg)}</span><button class="bham-toast-close" style="background:none;border:none;color:inherit;cursor:pointer;opacity:0.7;padding:0 4px">✕</button>`;
  const closeBtn = toast.querySelector(".bham-toast-close");
  if (closeBtn) closeBtn.onclick = () => toast.remove();
  container.appendChild(toast);
  setTimeout(() => {
    if (toast.parentNode) {
      toast.style.opacity = "0";
      toast.style.transition = "opacity 0.25s ease";
      setTimeout(() => toast.remove(), 250);
    }
  }, duration);
}

// ── Virtual Plant Simulator (Demo Mode) UI Controller ─────────────────────────

function updateDemoModeUI(active) {
  const btn = document.getElementById("btn-demo-mode");
  const txt = document.getElementById("demo-mode-text");
  if (!btn) return;
  if (active) {
    btn.classList.add("active");
    if (txt) txt.textContent = window.t ? window.t("demo_mode_on") : "DEMO: ON";
  } else {
    btn.classList.remove("active");
    if (txt) txt.textContent = window.t ? window.t("demo_mode_off") : "DEMO: OFF";
  }
}

async function toggleDemoMode() {
  const btn = document.getElementById("btn-demo-mode");
  if (btn) btn.disabled = true;
  try {
    const res = await postAPI("/demo/toggle", {});
    if (res) {
      updateDemoModeUI(res.active);
      const toastMsg = res.active 
        ? (window.t ? window.t("demo_mode_enabled_toast") : "Modalità Demo Attivata: caricati dispositivi virtuali BACS.")
        : (window.t ? window.t("demo_mode_disabled_toast") : "Modalità Demo Disattivata.");
      showToast(toastMsg, res.active ? "success" : "info");
      // Sincronizza lo snapshot con i dispositivi attuali
      const stateRes = await fetch(`${API}/state`).then(r => r.json()).catch(() => null);
      if (stateRes) applySnapshot(stateRes);
    }
  } catch (err) {
    showToast("Errore cambio modalità demo: " + err.message, "error");
  } finally {
    if (btn) btn.disabled = false;
  }
}

function applyConfig(cfg) {
  store.config = cfg;

  const site = cfg.site_name || "Cliente Rossi (Imp. 3)";
  const port = cfg.serial_port ? `${cfg.serial_port} (${cfg.serial_baudrate} ${cfg.serial_parity}81)` : "/dev/ttyUSB0 (9600 8N1)";
  const nic  = cfg.scan_iface ? `${cfg.scan_iface} (${cfg.scan_ip || "192.168.1.50/24"})` : "eth0 (192.168.1.50/24)";

  // Update top active banner
  const actSite = document.getElementById("active-site");
  const actPort = document.getElementById("active-rs485");
  const actNic  = document.getElementById("active-nic");
  if (actSite) actSite.textContent = site;
  if (actPort) actPort.textContent = port;
  if (actNic)  actNic.textContent  = nic;

  // Update sidebar summary card
  const sideSite = document.getElementById("side-site-val");
  const sidePort = document.getElementById("side-rs485-val");
  const sideNic  = document.getElementById("side-nic-val");
  if (sideSite) sideSite.textContent = site;
  if (sidePort) sidePort.textContent = port;
  if (sideNic)  sideNic.textContent  = nic;

  // Update inputs if available
  if (cfg.serial_port) {
    const pInput = document.getElementById("setup-port");
    if (pInput) pInput.value = cfg.serial_port;
    const rtuQuick = document.getElementById("rtu-quick-port");
    if (rtuQuick) rtuQuick.textContent = cfg.serial_port.replace('/dev/', '');
    const fc43Port = document.getElementById("fc43-port");
    if (fc43Port) fc43Port.value = cfg.serial_port;
  }
  if (cfg.scan_iface) {
    const bnIface = document.getElementById("bacnet-iface");
    const knxIface = document.getElementById("knx-iface");
    const arpIface = document.getElementById("arp-iface");
    if (bnIface) bnIface.value = cfg.scan_iface;
    if (knxIface) knxIface.value = cfg.scan_iface;
    if (arpIface) arpIface.value = cfg.scan_iface;
  }
}

// ── Telemetry & Progress Strip ────────────────────────────────────────────────

const sessionStatus = {}; // id sessione → ultimo stato ricevuto

/** Attende la fine reale di una scansione; null se non arriva entro il limite. */
async function waitForSession(id, limitMs = 15 * 60000) {
  const end = Date.now() + limitMs;
  while (Date.now() < end) {
    if (["completed", "aborted", "error"].includes(sessionStatus[id])) return sessionStatus[id];
    await new Promise(r => setTimeout(r, 300));
  }
  return null;
}

function updateTelemetryProgress(session) {
  if (session.id) sessionStatus[session.id] = session.status;
  const pct = Math.round(session.progress_pct ?? 0);
  const found = session.found_devices ?? (store.modbus.length + store.bacnet.length + store.knx.length + store.hosts.length);
  const status = session.status ?? "idle";

  const pBar = document.getElementById("progress-bar");
  const pPct = document.getElementById("telemetry-pct");
  const pSum = document.getElementById("telemetry-summary");
  const pDur = document.getElementById("telemetry-duration");

  if (pBar) pBar.style.width = `${pct}%`;
  if (pPct) pPct.textContent = `${pct}%`;

  const t = window.t || ((k, p) => k);

  if (status === "running") {
    if (!scanStartTime) {
      scanStartTime = Date.now();
      clearInterval(scanTimerInterval);
      scanTimerInterval = setInterval(() => {
        if (pDur && scanStartTime) {
          pDur.textContent = ((Date.now() - scanStartTime) / 1000).toFixed(1) + "s";
        }
      }, 200);
    }
    const protoName = session.protocol?.replace('_', ' ').toUpperCase() || "MULTI";
    if (pSum) pSum.textContent = t("status_running", { proto: protoName, n: found });
    if (session.protocol) {
      const pKey = session.protocol.replace("modbus_", "");
      setRackLed(pKey, "scanning");
    }
  } else if (status === "completed") {
    clearInterval(scanTimerInterval);
    const wasRunning = scanStartTime !== null;
    scanStartTime = null;
    if (pSum) pSum.textContent = t("status_completed", { n: found, pct: pct });
    resetAllRackLeds();
    if (wasRunning && window.BhamAudio) {
      BhamAudio.playScanComplete();
    }
  } else if (status === "error") {
    clearInterval(scanTimerInterval);
    scanStartTime = null;
    const why = session.error_message || session.errors?.[0] || "scansione interrotta da un errore";
    if (pSum) pSum.textContent = `Errore: ${why}`;
    showToast(`Scansione non riuscita: ${why}`, "error", 8000);
    resetAllRackLeds();
  } else if (status === "aborted") {
    clearInterval(scanTimerInterval);
    scanStartTime = null;
    if (pSum) pSum.textContent = t("status_aborted");
    resetAllRackLeds();
  }
}

// ── Rack Unit LED Status & Console Toggle ──────────────────────────────────────

function setRackLed(proto, state) {
  const led = document.getElementById(`led-${proto}`);
  if (!led) return;
  led.className = "bham-led " + (
    state === "scanning" ? "led-scanning" :
    state === "ok" ? "led-ok" : "led-idle"
  );
}

function resetAllRackLeds() {
  ["rtu", "tcp", "bacnet", "knx", "arp", "sniff", "fc43"].forEach(p => {
    const badge = document.getElementById(`rack-count-${p}`);
    const hasDev = badge && badge.classList.contains("has-devices");
    setRackLed(p, hasDev ? "ok" : "idle");
  });
}

function expandConsole() {
  const col = document.getElementById("console-col");
  if (!col) return;
  col.classList.remove("collapsed");
  const btn = document.getElementById("btn-console-toggle");
  if (btn) {
    btn.innerHTML = `<svg class="bham-svg-sm" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"></polyline></svg> <span data-i18n="console_reduce">Riduci</span>`;
  }
  try {
    localStorage.setItem("bham-console-collapsed", "0");
  } catch (_) {}
}

function collapseConsole() {
  const col = document.getElementById("console-col");
  if (!col) return;
  col.classList.add("collapsed");
  const btn = document.getElementById("btn-console-toggle");
  if (btn) {
    btn.innerHTML = `<svg class="bham-svg-sm" viewBox="0 0 24 24"><polyline points="18 15 12 9 6 15"></polyline></svg> <span data-i18n="console_expand">Console</span>`;
  }
  try {
    localStorage.setItem("bham-console-collapsed", "1");
  } catch (_) {}
}

function toggleConsole() {
  const col = document.getElementById("console-col");
  if (!col) return;
  if (col.classList.contains("collapsed")) {
    expandConsole();
  } else {
    collapseConsole();
  }
}

function handleDockHeaderClick(e) {
  if (e.target.closest("button, input, label, a, select")) return;
  toggleConsole();
}

function openConsoleTab(tab) {
  expandConsole();
  switchConsoleTab(tab);
}

// ── In-Memory Data Upserts ─────────────────────────────────────────────────────

function upsertModbusDevice(d) {
  const idx = store.modbus.findIndex(x => modbusKey(x) === modbusKey(d));
  if (idx >= 0) store.modbus[idx] = d;
  else store.modbus.push(d);

  renderModbusTable();
  updateCounts();
  log(`[FOUND] [MODBUS] Slave ${d.slave_id} (${d.protocol}) su ${d.ip || d.serial_params?.port || "bus"} in ${d.response_time_ms ? d.response_time_ms.toFixed(1) + "ms" : "—"}`);
}

function upsertBACnetDevice(d) {
  const idx = store.bacnet.findIndex(x => x.device_id === d.device_id);
  if (idx >= 0) store.bacnet[idx] = d;
  else store.bacnet.push(d);

  renderBACnetTable();
  updateCounts();
  log(`[FOUND] [BACNET] I-Am da DevID ${d.device_id} (${d.vendor_name || "BACnet"}) @ ${d.address}`);
}

function upsertKNXDevice(k) {
  const idx = store.knx.findIndex(x => x.individual_address === k.individual_address && x.ip_address === k.ip_address);
  if (idx >= 0) store.knx[idx] = k;
  else store.knx.push(k);

  renderKNXTable();
  updateCounts();
  log(`[FOUND] [KNX] Gateway ${k.individual_address} (${k.device_name || "KNX Router"}) @ ${k.ip_address}:${k.port} SN: ${k.serial_number || "—"}`);
}

function upsertHostDevice(h) {
  const idx = store.hosts.findIndex(x => x.ip === h.ip);
  if (idx >= 0) store.hosts[idx] = h;
  else store.hosts.push(h);

  renderHostsTable();
  updateCounts();
  log(`[FOUND] [ARP] Host attivo: ${h.ip} [${h.mac || "—"}] - ${h.hostname || "Device"}`);
}

function applySnapshot(data) {
  store.modbus = data.modbus_devices || [];
  store.bacnet = data.bacnet_devices || [];
  store.knx    = data.knx_devices || [];
  store.hosts  = data.ip_hosts || [];

  renderModbusTable();
  renderBACnetTable();
  renderKNXTable();
  renderHostsTable();
  updateCounts();

  if (data.session_config) {
    applyConfig(data.session_config);
  }

  if (data.sessions?.length) {
    updateTelemetryProgress(data.sessions[data.sessions.length - 1]);
  }
}

function clearAllTables() {
  store.modbus = [];
  store.bacnet = [];
  store.knx    = [];
  store.hosts  = [];
  renderModbusTable();
  renderBACnetTable();
  renderKNXTable();
  renderHostsTable();
  updateCounts();
  log("[OK] [DONE] Cache in memoria e stato di collaudo azzerati.");
}

// ── Rendering Tables with Filters & Search ────────────────────────────────────

function matchesSearch(text) {
  if (!currentSearch) return true;
  return (text || "").toLowerCase().includes(currentSearch.toLowerCase());
}

// Utility: sort devices by column (helper for sortable headers)
window.sortDeviceTable = function(table, colIndex, dataType = 'string') {
  const rows = Array.from(document.querySelectorAll(`#${table} tbody tr`));
  const isAsc = rows[0]?.dataset.sortAsc !== 'true';

  rows.sort((a, b) => {
    const aVal = a.children[colIndex].textContent.trim();
    const bVal = b.children[colIndex].textContent.trim();

    let compare = 0;
    if (dataType === 'number') {
      compare = parseFloat(aVal) - parseFloat(bVal);
    } else {
      compare = aVal.localeCompare(bVal);
    }
    return isAsc ? compare : -compare;
  });

  rows.forEach(row => row.dataset.sortAsc = isAsc);
  const tbody = document.querySelector(`#${table} tbody`);
  tbody.innerHTML = '';
  rows.forEach(row => tbody.appendChild(row));
};

function renderCommissioningPill(d, proto) {
  const status = d.commissioning_status || "pending";
  let label = "⚪ Da testare";
  let cls = "bham-comm-pill-pending";
  if (status === "ok") {
    label = "🟢 Conforme";
    cls = "bham-comm-pill-ok";
  } else if (status === "warning") {
    label = "🟡 Riserva";
    cls = "bham-comm-pill-warn";
  } else if (status === "failed") {
    label = "🔴 Non Conf.";
    cls = "bham-comm-pill-fail";
  }
  const id = deviceRef(proto, d);
  const devName = d.vendor_name || d.device_name || d.hostname || `ID ${id}`;
  const notesAttr = d.commissioning_notes ? ` title="${escapeHtml(d.commissioning_notes)}"` : ' title="Clicca per registrare il collaudo As-Built"';
  return `<td><button type="button" onclick="openCommissioningModal(${jsArg(proto)}, ${jsArg(id)}, ${jsArg(devName)})" class="bham-comm-pill ${cls}" style="cursor:pointer;border:none"${notesAttr}>${label}</button></td>`;
}

function renderModbusTable() {
  const tb = document.getElementById("modbus-table");
  if (!tb) return;

  const rows = store.modbus.filter(d => {
    const hay = `${d.slave_id} ${d.protocol} ${d.ip} ${d.vendor_name} ${d.model_name}`;
    return matchesSearch(hay);
  }).sort((a, b) => a.slave_id - b.slave_id);

  const detailsTxt = window.t ? window.t("btn_details") : "Dettagli";

  tb.innerHTML = rows.map(d => {
    const endpoint = d.ip ? `${d.ip}:${d.tcp_port || 502}` : (d.serial_params?.port ? `${d.serial_params.port}:${d.slave_id}` : `ID:${d.slave_id}`);
    const proto = d.protocol === "modbus_tcp" ? "TCP" : "RTU";
    const ms = d.response_time_ms ? `${Math.round(d.response_time_ms)} ms` : "—";
    const vendor = [d.vendor_name, d.model_name].filter(Boolean).join(" ") || "Dispositivo Modbus";

    return `
      <tr>
        <td class="cell-mono color-modbus" style="font-weight:700">${d.slave_id}</td>
        <td><span class="bham-badge-proto ${proto === 'TCP' ? 'proto-tcp' : 'proto-rtu'}">${proto}</span></td>
        <td class="cell-mono cell-text-main">${escapeHtml(endpoint)}</td>
        <td class="cell-mono cell-latency">${ms}</td>
        <td class="cell-text-main">${escapeHtml(vendor)}</td>
        <td><span class="bham-status-badge bham-status-online"><span class="bham-status-dot"></span>Online</span></td>
        ${renderCommissioningPill(d, 'modbus')}
        <td><button type="button" onclick="inspectModbusSlave(${jsArg(modbusKey(d))})" class="bham-table-action-btn">${detailsTxt}</button></td>
      </tr>
    `;
  }).join("");
}

function renderBACnetTable() {
  const tb = document.getElementById("bacnet-table");
  if (!tb) return;

  const rows = store.bacnet.filter(d => {
    const hay = `${d.device_id} ${d.address} ${d.vendor_name} ${d.model_name} ${d.firmware_revision}`;
    return matchesSearch(hay);
  });

  tb.innerHTML = rows.map(d => {
    const fw = d.firmware_revision ? (d.firmware_revision.startsWith('v') ? d.firmware_revision : `v${d.firmware_revision}`) : "—";
    const objCount = d.object_list?.length ? `${d.object_list.length} obj` : "—";
    const isBbmd = Boolean(d.bbmd_routed || (d.tags && d.tags.includes('bbmd_routed')));
    const bbmdBadge = isBbmd ? `<span class="bham-badge-proto" style="font-size:10px;margin-left:5px;vertical-align:middle;background:rgba(6,182,212,0.18);color:#06b6d4;border:1px solid rgba(6,182,212,0.4)" title="Dispositivo traversato via router BBMD ${escapeHtml(d.routed_via)}">BBMD</span>` : "";

    return `
      <tr>
        <td class="cell-mono color-bacnet" style="font-weight:700">${d.device_id}${bbmdBadge}</td>
        <td class="cell-mono cell-text-main">${escapeHtml(d.address)}</td>
        <td class="cell-text-main">${escapeHtml(d.vendor_name || "—")}</td>
        <td class="cell-text-muted">${escapeHtml(d.model_name || "—")}</td>
        <td class="cell-mono cell-text-dim">${escapeHtml(fw)}</td>
        <td class="cell-mono cell-text-main" style="font-weight:600">${objCount}</td>
        ${renderCommissioningPill(d, 'bacnet')}
        <td><button type="button" onclick="inspectBACnetDevice(${d.device_id})" class="bham-table-action-btn">🔍 Oggetti</button></td>
      </tr>
    `;
  }).join("");
}

function renderKNXTable() {
  const tb = document.getElementById("knx-table");
  if (!tb) return;

  const rows = store.knx.filter(k => {
    const hay = `${k.individual_address} ${k.ip_address} ${k.device_name} ${k.serial_number} ${k.mac_address}`;
    return matchesSearch(hay);
  });

  tb.innerHTML = rows.map(k => {
    return `
      <tr>
        <td class="cell-mono color-knx" style="font-weight:700">${escapeHtml(k.individual_address)}</td>
        <td class="cell-mono cell-text-main">${escapeHtml(`${k.ip_address}:${k.port}`)}</td>
        <td class="cell-text-main">${escapeHtml(k.device_name || "KNXnet/IP Device")}</td>
        <td class="cell-mono cell-text-dim">${escapeHtml(k.serial_number || "—")}</td>
        <td class="cell-mono cell-text-dim">${escapeHtml(k.mac_address || "—")}</td>
        <td><span class="bham-badge-proto proto-knx">${escapeHtml(k.medium || "TP1")}</span></td>
        ${renderCommissioningPill(k, 'knx')}
      </tr>
    `;
  }).join("");
}

function renderHostsTable() {
  const tb = document.getElementById("hosts-table");
  if (!tb) return;

  const rows = store.hosts.filter(h => {
    const hay = `${h.ip} ${h.mac || ""} ${h.hostname || ""} ${h.vendor || ""}`;
    return matchesSearch(hay);
  });

  if (!rows.length) {
    tb.innerHTML = `<tr><td colspan="8" class="cell-text-dim" style="text-align:center;padding:16px">Nessun host IP rilevato. Avvia la scansione subnet BACS o lo sniffer ARP.</td></tr>`;
    return;
  }

  tb.innerHTML = rows.map(h => {
    const vendorName = h.vendor || guessOuiVendor(h.mac);
    const vendorBadge = vendorName && vendorName !== "—" && vendorName !== "Dispositivo Ethernet"
      ? `<span class="bham-badge-vendor" title="Produttore OUI IEEE">${escapeHtml(vendorName)}</span>`
      : `<span class="cell-text-dim">Generico</span>`;

    const hostLabel = h.hostname
      ? `<span style="font-weight:600">${escapeHtml(h.hostname)}</span> ${h.hostname_source ? `<span class="bham-service-tag tag-web" style="font-size:9px">${escapeHtml(h.hostname_source.toUpperCase())}</span>` : ''}`
      : `<span class="cell-text-dim">—</span>`;

    // Servizi BACS
    let servicesHtml = "";
    if (h.services && Object.keys(h.services).length > 0) {
      servicesHtml = Object.entries(h.services).map(([p, s]) => {
        const portNum = parseInt(p);
        let tagClass = "tag-web";
        if (portNum === 502) tagClass = "tag-modbus";
        else if (portNum === 47808) tagClass = "tag-bacnet";
        else if (portNum === 3671) tagClass = "tag-knx";
        else if (portNum === 1911 || portNum === 8443 || portNum === 8080) tagClass = "tag-niagara";
        else if (portNum === 1883 || portNum === 8883) tagClass = "tag-mqtt";
        return `<span class="bham-service-tag ${tagClass}">${escapeHtml(s)}</span>`;
      }).join(" ");
    } else if (h.open_ports && h.open_ports.length > 0) {
      servicesHtml = h.open_ports.map(p => `<span class="bham-service-tag tag-web">Port ${escapeHtml(p)}</span>`).join(" ");
    } else {
      servicesHtml = `<span class="cell-text-dim">—</span>`;
    }

    const latency = h.response_time_ms ? `${h.response_time_ms} ms` : "—";

    return `
      <tr>
        <td class="cell-mono color-network" style="font-weight:600">${escapeHtml(h.ip)}</td>
        <td class="cell-mono cell-text-dim">${escapeHtml(h.mac || "—")}${h.mac_claims?.length > 1
          ? ` <span class="bham-badge-warn" title="${escapeHtml(h.mac_claims.map(c => c.mac).join(", "))}">⚠ ${h.mac_claims.length} MAC</span>` : ""}</td>
        <td>${vendorBadge}</td>
        <td class="cell-mono cell-text-main">${hostLabel}</td>
        <td>${servicesHtml}</td>
        <td class="cell-mono cell-text-dim">${latency}</td>
        ${renderCommissioningPill(h, 'hosts')}
        <td>
          <button onclick="openDeviceLens(${jsArg(h.ip)})" class="bham-action-btn-sm" style="color:var(--bham-modbus);font-weight:600" title="Apri 1-Click Device Lens">🔍 Lens</button>
        </td>
      </tr>
    `;
  }).join("");
}

function guessOuiVendor(mac) {
  if (!mac) return "—";
  const m = mac.toLowerCase().replace(/[:-]/g, "").substring(0, 6);
  if (m.startsWith("0008a2") || m.startsWith("00000c")) return "Cisco Systems";
  if (m.startsWith("001c06") || m.startsWith("b0f893")) return "Siemens AG";
  if (m.startsWith("0030de") || m.startsWith("70b3d5")) return "WAGO Kontakttechnik";
  if (m.startsWith("00108d") || m.startsWith("000760")) return "Johnson Controls";
  if (m.startsWith("0090e8") || m.startsWith("000a19")) return "Moxa Inc.";
  if (m.startsWith("0080f4") || m.startsWith("000054")) return "Schneider Electric";
  if (m.startsWith("0004cd") || m.startsWith("000b90")) return "Carel Industries S.p.A.";
  if (m.startsWith("000105") || m.startsWith("003056")) return "Beckhoff Automation";
  if (m.startsWith("0050f1") || m.startsWith("000ec3")) return "Tridium Inc. (JACE)";
  if (m.startsWith("001cd2")) return "Belimo Automation AG";
  if (m.startsWith("b827eb") || m.startsWith("dca632")) return "Raspberry Pi Foundation";
  return "Dispositivo Ethernet";
}

function updateCounts() {
  const mb = store.modbus.length;
  const bn = store.bacnet.length;
  const kx = store.knx.length;
  const hp = store.hosts.length;
  const total = mb + bn + kx + hp;

  // Tabs
  const cAll = document.getElementById("count-all");
  const cMb  = document.getElementById("count-modbus");
  const cBn  = document.getElementById("count-bacnet");
  const cKx  = document.getElementById("count-knx");
  const cHp  = document.getElementById("count-hosts");
  if (cAll) cAll.textContent = total;
  if (cMb)  cMb.textContent  = mb;
  if (cBn)  cBn.textContent  = bn;
  if (cKx)  cKx.textContent  = kx;
  if (cHp)  cHp.textContent  = hp;

  // Table header badges
  const bMb = document.getElementById("mb-count-badge");
  const bBn = document.getElementById("bn-count-badge");
  const bKx = document.getElementById("knx-count-badge");
  const bHp = document.getElementById("ip-count-badge");
  if (bMb) bMb.textContent = mb;
  if (bBn) bBn.textContent = bn;
  if (bKx) bKx.textContent = kx;
  if (bHp) bHp.textContent = hp;

  // Rack Unit Discovery Badges per Channel
  const mbRtu = store.modbus.filter(d => d.protocol !== "modbus_tcp").length;
  const mbTcp = store.modbus.filter(d => d.protocol === "modbus_tcp").length;

  const rRtu = document.getElementById("rack-count-rtu");
  const rTcp = document.getElementById("rack-count-tcp");
  const rBn  = document.getElementById("rack-count-bacnet");
  const rKx  = document.getElementById("rack-count-knx");
  const rHp  = document.getElementById("rack-count-arp");

  if (rRtu) {
    rRtu.textContent = `${mbRtu} dev`;
    rRtu.classList.toggle("has-devices", mbRtu > 0);
  }
  if (rTcp) {
    rTcp.textContent = `${mbTcp} dev`;
    rTcp.classList.toggle("has-devices", mbTcp > 0);
  }
  if (rBn) {
    rBn.textContent = `${bn} dev`;
    rBn.classList.toggle("has-devices", bn > 0);
  }
  if (rKx) {
    rKx.textContent = `${kx} dev`;
    rKx.classList.toggle("has-devices", kx > 0);
  }
  if (rHp) {
    rHp.textContent = `${hp} host`;
    rHp.classList.toggle("has-devices", hp > 0);
  }

  // Telemetry label if idle
  const pSum = document.getElementById("telemetry-summary");
  if (pSum && !scanStartTime) {
    const t = window.t || ((k, p) => k);
    pSum.textContent = t("status_ready", { n: total });
  }

  updateCommissioningSummaryBadge();

  // Refresh active filter and empty state visibility
  setProtocolFilter(currentFilter);
}

// ── Protocol Tabs & Search Handlers ───────────────────────────────────────────

function setProtocolFilter(filter) {
  currentFilter = filter;
  document.querySelectorAll(".bham-tab").forEach(tab => {
    if (tab.getAttribute("data-filter") === filter) {
      tab.classList.add("active");
    } else {
      tab.classList.remove("active");
    }
  });

  const total = store.modbus.length + store.bacnet.length + store.knx.length + store.hosts.length;
  const emptyState = document.getElementById("discovery-empty-state");
  const cardMb = document.getElementById("card-modbus");
  const cardBn = document.getElementById("card-bacnet");
  const cardKx = document.getElementById("card-knx");
  const cardHp = document.getElementById("card-hosts");
  const topoContainer = document.getElementById("bham-topology-container");

  if (currentMainView === "topology") {
    if (emptyState) emptyState.classList.add("hidden");
    if (cardMb) cardMb.classList.add("hidden");
    if (cardBn) cardBn.classList.add("hidden");
    if (cardKx) cardKx.classList.add("hidden");
    if (cardHp) cardHp.classList.add("hidden");
    if (topoContainer) topoContainer.classList.remove("hidden");
    renderTopology();
    return;
  }

  if (topoContainer) topoContainer.classList.add("hidden");

  if (total === 0 && !currentSearch) {
    if (emptyState) emptyState.classList.remove("hidden");
    if (cardMb) cardMb.classList.add("hidden");
    if (cardBn) cardBn.classList.add("hidden");
    if (cardKx) cardKx.classList.add("hidden");
    if (cardHp) cardHp.classList.add("hidden");
    return;
  }

  if (emptyState) emptyState.classList.add("hidden");

  if (cardMb) {
    cardMb.classList.remove("hidden");
    cardMb.style.display = (filter === "all" || filter === "modbus") ? "block" : "none";
  }
  if (cardBn) {
    cardBn.classList.remove("hidden");
    cardBn.style.display = (filter === "all" || filter === "bacnet") ? "block" : "none";
  }
  if (cardKx) {
    cardKx.classList.remove("hidden");
    cardKx.style.display = (filter === "all" || filter === "knx")    ? "block" : "none";
  }
  if (cardHp) {
    cardHp.classList.remove("hidden");
    cardHp.style.display = (filter === "all" || filter === "hosts")  ? "block" : "none";
  }
}

function onSearchInput(query) {
  currentSearch = query.trim();
  renderModbusTable();
  renderBACnetTable();
  renderKNXTable();
  renderHostsTable();
  if (currentMainView === "topology") {
    renderTopology();
  }
}

// ── Syntax-Highlighted Live Log Console ───────────────────────────────────────

// ── Syntax-Highlighted Live Log Console ───────────────────────────────────────

function log(rawMsg, level = "INFO", logger = "") {
  const el = document.getElementById("log-console");
  if (!el) return;

  const rawStr = (typeof rawMsg === "string" ? rawMsg : JSON.stringify(rawMsg)) || "";
  const clean = rawStr.replace(/\x1b\[[0-9;]*m/g, "");
  const ts = new Date().toTimeString().substring(0, 8);

  // Infer level if default INFO
  let lvl = (level || "INFO").toUpperCase();
  if (lvl === "INFO") {
    if (clean.includes("[WARN]")) lvl = "WARNING";
    else if (clean.includes("[ERROR]") || clean.includes("CRITICAL")) lvl = "ERROR";
    else if (clean.includes("[DEBUG]")) lvl = "DEBUG";
  }

  // Syntax highlighting for technical bracket tags
  let lineHtml = `<span class="log-ts">[${ts}]</span> ` +
    escapeHtml(clean)   // hostname, banner e nomi oggetto arrivano dalla rete
      .replace(/\[NET\]/g, `<span class="log-net">[NET]</span>`)
      .replace(/\[MODBUS\]/g, `<span class="log-modbus">[MODBUS]</span>`)
      .replace(/\[BACNET\]/g, `<span class="log-bacnet">[BACNET]</span>`)
      .replace(/\[KNX\]/g, `<span class="log-knx">[KNX]</span>`)
      .replace(/\[ARP\]/g, `<span class="log-arp">[ARP]</span>`)
      .replace(/\[FOUND\]/g, `<span class="log-found">[FOUND]</span>`)
      .replace(/\[DONE\]/g, `<span class="log-done">[DONE]</span>`)
      .replace(/\[OK\]/g, `<span class="log-ok">[OK]</span>`)
      .replace(/\[ABORT\]/g, `<span class="log-abort">[ABORT]</span>`)
      .replace(/\[WARN\]/g, `<span class="log-warn">[WARN]</span>`)
      .replace(/\[ERROR\]/g, `<span class="log-error">[ERROR]</span>`)
      .replace(/\[SNIFF\]/g, `<span class="log-sniff">[SNIFF]</span>`)
      .replace(/\[SERIAL\]/g, `<span class="log-serial">[SERIAL]</span>`)
      .replace(/\[HEALTH\]/g, `<span class="log-health">[HEALTH]</span>`);

  const row = document.createElement("div");
  row.className = `log-row log-lvl-${lvl.toLowerCase()}`;
  row.setAttribute("data-level", lvl);
  row.setAttribute("data-text", clean.toLowerCase());
  row.innerHTML = lineHtml;

  // Filter check
  const curLevel = document.getElementById("log-level-filter")?.value || "ALL";
  const curSearch = (document.getElementById("log-search-filter")?.value || "").toLowerCase().trim();
  const lvlPriority = { DEBUG: 10, INFO: 20, WARNING: 30, WARN: 30, ERROR: 40, CRITICAL: 50 };
  const minPriority = curLevel === "ALL" ? 0 : (lvlPriority[curLevel] || 0);
  const rowPriority = lvlPriority[lvl] || 20;

  const levelMatch = rowPriority >= minPriority;
  const searchMatch = !curSearch || clean.toLowerCase().includes(curSearch);

  if (!levelMatch || !searchMatch) {
    row.style.display = "none";
  }

  el.appendChild(row);

  const maxBuffer = parseInt(document.getElementById("cfg-console-buffer")?.value) || 600;
  if (el.children.length > maxBuffer) {
    el.removeChild(el.firstChild);
  }

  if (row.style.display !== "none") {
    const scrollCheck = document.getElementById("log-autoscroll");
    if (!scrollCheck || scrollCheck.checked) {
      el.scrollTop = el.scrollHeight;
    }
  }
}

function filterConsoleLogs() {
  const el = document.getElementById("log-console");
  if (!el) return;
  const curLevel = document.getElementById("log-level-filter")?.value || "ALL";
  const curSearch = (document.getElementById("log-search-filter")?.value || "").toLowerCase().trim();
  const lvlPriority = { DEBUG: 10, INFO: 20, WARNING: 30, WARN: 30, ERROR: 40, CRITICAL: 50 };
  const minPriority = curLevel === "ALL" ? 0 : (lvlPriority[curLevel] || 0);

  const rows = el.children;
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    const lvl = row.getAttribute("data-level") || "INFO";
    const text = row.getAttribute("data-text") || "";
    const rowPriority = lvlPriority[lvl] || 20;

    const levelMatch = rowPriority >= minPriority;
    const searchMatch = !curSearch || text.includes(curSearch);
    row.style.display = (levelMatch && searchMatch) ? "" : "none";
  }
  const scrollCheck = document.getElementById("log-autoscroll");
  if (!scrollCheck || scrollCheck.checked) {
    el.scrollTop = el.scrollHeight;
  }
}

function clearConsoleLog() {
  const el = document.getElementById("log-console");
  if (el) el.innerHTML = "";
  const tbody = document.getElementById("serial-frames-tbody");
  if (tbody) tbody.innerHTML = "";
  totalSniffedFrames = 0;
  const badge = document.getElementById("serial-frame-badge");
  if (badge) {
    badge.textContent = "0";
    badge.style.display = "none";
  }
  const centerBadge = document.getElementById("center-frame-badge");
  if (centerBadge) {
    centerBadge.textContent = "0";
    centerBadge.style.display = "none";
  }
}

function exportConsoleLog() {
  const el = document.getElementById("log-console");
  if (!el) return;
  const content = el.innerText;
  const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `bham_live_log_${new Date().toISOString().substring(0, 19).replace(/[:T]/g, '_')}.txt`;
  a.click();
}

function handlePromptKey(e) {
  if (e.key === "Enter") {
    const input = document.getElementById("prompt-input");
    const cmd = input.value.trim();
    if (!cmd) return;
    log(`> ${cmd}`);
    input.value = "";

    if (cmd.startsWith("ping ")) {
      const ip = cmd.replace("ping ", "").trim();
      if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(ip)) {
        log("[WARN] Indicare un indirizzo IPv4, ad esempio: ping 192.168.1.10");
      } else {
        log(`[NET] Verifica di ${ip}: se risponde compare tra gli host IP...`);
        postAPI("/scan/ip", { subnet: `${ip}/32` });
      }
    } else if (cmd === "status") {
      log(`[NET] Modbus: ${store.modbus.length} | BACnet: ${store.bacnet.length} | KNX: ${store.knx.length} | Hosts: ${store.hosts.length}`);
    } else if (cmd === "clear") {
      clearConsoleLog();
    } else if (cmd === "abort") {
      abortScan();
    } else if (cmd === "scan") {
      startRapidScan();
    } else {
      log(`[WARN] Comando "${cmd}" non riconosciuto. Comandi disponibili: ping <ip>, status, scan, abort, clear.`);
    }
  }
}

// ── In-Memory CSV Export ───────────────────────────────────────────────────────

function exportCSV() {
  const rows = [
    ...store.modbus.map(d => ["Modbus", d.slave_id,
      d.ip ? `${d.ip}:${d.tcp_port || 502}` : (d.serial_params?.port ? `${d.serial_params.port}:${d.slave_id}` : `ID:${d.slave_id}`),
      d.vendor_name, d.model_name, d.response_time_ms ? d.response_time_ms.toFixed(1) + "ms" : ""]),
    ...store.bacnet.map(d => ["BACnet", d.device_id, d.address, d.vendor_name, d.model_name, d.firmware_revision]),
    ...store.knx.map(k => ["KNX", k.individual_address, `${k.ip_address}:${k.port}`, k.device_name, k.serial_number, k.medium || "TP1"]),
    ...store.hosts.map(h => ["ARP_Host", h.ip, h.mac, h.vendor || guessOuiVendor(h.mac), h.hostname, h.first_seen]),
  ].map(r => [...r, "Online"]);
  downloadCsv(["Protocol", "Identifier", "Address/Endpoint", "Vendor/Name", "Model/Serial", "Details", "Status"], rows,
    `bham_discovery_${new Date().toISOString().substring(0, 10)}.csv`);
  log("[OK] [DONE] Esportazione CSV completata con successo.");
}

// ── Scan Controls ─────────────────────────────────────────────────────────────

async function postAPI(path, body) {
  try {
    const r = await fetch(`${API}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await r.json().catch(() => null);
    if (!r.ok) {
      // `detail` è un testo, l'oggetto di un 409 o l'elenco di un 422.
      const d = data?.detail;
      const error = (typeof d === "string" && d) || d?.detail || d?.[0]?.msg || `Richiesta rifiutata (HTTP ${r.status})`;
      log(`[ERROR] ${error}`);
      showToast(error, "error", 6000);
      if (path.startsWith("/scan/")) resetAllRackLeds();
      return { success: false, status: "error", error };
    }
    if (data && data.status === "safe_mode_locked") {
      showToast(data.error || "Safe Mode ATTIVO: sbloccare Safe Mode per consentire manovre di scrittura.", "warning");
      openSafeModeModal();
    }
    return data;
  } catch (e) {
    log("[ERROR] Errore chiamata API: " + e.message);
    return null;
  }
}

/** «5», «1 - 32», «1-5, 9» → elenco di ID; vuoto se qualcosa non è valido. */
function parseIdRange(text) {
  const ids = new Set();
  for (const part of String(text).split(/[,;]/)) {
    const m = /^\s*(\d+)\s*(?:[-–]\s*(\d+)\s*)?$/.exec(part);
    if (!m) return [];
    const from = Number(m[1]), to = Number(m[2] ?? m[1]);
    if (from < 1 || to > 247 || from > to) return [];
    for (let i = from; i <= to; i++) ids.add(i);
  }
  return [...ids];
}

function startRTU() {
  const rawRange = document.getElementById("rtu-id-range")?.value.trim() || "1 - 247";
  const ids = parseIdRange(rawRange);
  if (!ids.length) {
    showToast("Range ID non valido: usare ad esempio «1 - 32» oppure «5, 7, 10 - 12».", "warning");
    return;
  }
  const port  = document.getElementById("setup-port")?.value.trim() || "/dev/ttyUSB0";

  openConsoleTab("log");
  setRackLed("rtu", "scanning");
  // Prima la velocità dichiarata per l'impianto, poi quelle più comuni.
  const baud = parseInt(document.getElementById("setup-baud")?.value) || store.config?.serial_baudrate || 9600;
  const parity = document.getElementById("setup-parity")?.value || store.config?.serial_parity || "N";
  const stop = parseInt(document.getElementById("setup-stop")?.value) || 1;
  log(`[MODBUS] Avvio scansione RTU ID ${rawRange} su ${port} (prima ${baud} 8${parity}${stop})...`);
  return postAPI("/scan/modbus/rtu", {
    port, id_range: ids, stopbits: [stop],
    baudrates: [...new Set([baud, 9600, 19200])],
    parities: [...new Set([parity, "N", "E"])],
  });
}

// ── Console Tabs (Live Log vs RS485 Inspector vs KNX Monitor) ───────────────

function switchConsoleTab(tab) {
  const col = document.getElementById("console-col");
  if (col && col.classList.contains("collapsed")) {
    expandConsole();
  }
  const logBtn = document.getElementById("view-tab-log");
  const serialBtn = document.getElementById("view-tab-serial");
  const knxBtn = document.getElementById("view-tab-knx");
  const centerLog = document.getElementById("center-tab-log");
  const centerSerial = document.getElementById("center-tab-serial");
  const centerKnx = document.getElementById("center-tab-knx");

  const logConsole = document.getElementById("log-console");
  const serialConsole = document.getElementById("serial-frames-console");
  const knxConsole = document.getElementById("knx-telegrams-console");

  [logBtn, serialBtn, knxBtn, centerLog, centerSerial, centerKnx].forEach(b => b?.classList.remove("active"));
  [logConsole, serialConsole, knxConsole].forEach(c => c?.classList.add("hidden"));

  const scrollCheck = document.getElementById("log-autoscroll");

  if (tab === "serial") {
    serialBtn?.classList.add("active");
    centerSerial?.classList.add("active");
    serialConsole?.classList.remove("hidden");
    if (serialConsole && (!scrollCheck || scrollCheck.checked)) {
      serialConsole.scrollTop = serialConsole.scrollHeight;
    }
  } else if (tab === "knx") {
    knxBtn?.classList.add("active");
    centerKnx?.classList.add("active");
    knxConsole?.classList.remove("hidden");
    if (!knxTelegramsLoaded) {
      loadKNXTelegrams();
    }
    if (knxConsole && (!scrollCheck || scrollCheck.checked)) {
      knxConsole.scrollTop = knxConsole.scrollHeight;
    }
  } else {
    logBtn?.classList.add("active");
    centerLog?.classList.add("active");
    logConsole?.classList.remove("hidden");
    if (logConsole && (!scrollCheck || scrollCheck.checked)) {
      logConsole.scrollTop = logConsole.scrollHeight;
    }
  }
}

// ── KNX Group Monitor & Live Telegram Sniffer ────────────────────────────────

let knxMonitorRunning = false;
let knxTelegrams = [];
let knxTelegramsLoaded = false;

async function toggleKNXMonitor() {
  const btn = document.getElementById("btn-toggle-knx-monitor");
  const lbl = document.getElementById("knx-monitor-state-label");
  try {
    if (!knxMonitorRunning) {
      if (btn) btn.textContent = "⏳ Avvio...";
      const res = await postAPI("/knx/monitor/start", {});
      if (res && res.running) {
        knxMonitorRunning = true;
        if (btn) { btn.textContent = "⏹ Ferma Monitor"; btn.classList.add("bham-btn-danger"); }
        if (lbl) { lbl.textContent = "Stato: In Ascolto (Multicast 3671)"; lbl.style.color = "#10b981"; }
        showToast("KNX Group Monitor avviato in ascolto", "success");
      } else {
        if (btn) btn.textContent = "▶ Avvia Monitor";
        showToast(res?.message || "Impossibile avviare KNX Monitor", "error");
      }
    } else {
      if (btn) btn.textContent = "⏳ Arresto...";
      await postAPI("/knx/monitor/stop", {});
      knxMonitorRunning = false;
      if (btn) { btn.textContent = "▶ Avvia Monitor"; btn.classList.remove("bham-btn-danger"); }
      if (lbl) { lbl.textContent = "Stato: Standby"; lbl.style.color = "var(--bham-text-dim)"; }
      showToast("KNX Group Monitor arrestato", "info");
    }
  } catch (err) {
    showToast(`Errore KNX Monitor: ${err.message}`, "error");
    if (btn) btn.textContent = knxMonitorRunning ? "⏹ Ferma Monitor" : "▶ Avvia Monitor";
  }
}

async function loadKNXTelegrams() {
  try {
    const res = await fetch(`${API}/knx/telegrams?limit=200`).then(r => r.json());
    if (Array.isArray(res)) {
      knxTelegrams = res;
      knxTelegramsLoaded = true;
      updateKNXBadges();
      renderKNXTelegramsTable();
    }
  } catch (err) {
    console.error("Errore recupero telegrammi KNX:", err);
  }
}

function updateKNXBadges() {
  const count = knxTelegrams.length;
  const b1 = document.getElementById("knx-telegram-badge");
  const b2 = document.getElementById("center-knx-badge");
  [b1, b2].forEach(b => {
    if (b) {
      b.textContent = count;
      b.style.display = count > 0 ? "inline-block" : "none";
    }
  });
}

function handleKNXTelegram(telegram) {
  knxTelegrams.push(telegram);
  if (knxTelegrams.length > 1000) {
    knxTelegrams.shift();
  }
  updateKNXBadges();

  const filterInput = document.getElementById("knx-group-filter-input");
  const filterVal = filterInput?.value.trim().toLowerCase() || "";
  if (!filterVal || (telegram.destination_group && telegram.destination_group.toLowerCase().includes(filterVal)) || (telegram.source_address && telegram.source_address.toLowerCase().includes(filterVal))) {
    appendKNXTelegramRow(telegram);
  }
}

function appendKNXTelegramRow(t) {
  const tbody = document.getElementById("knx-telegrams-tbody");
  if (!tbody) return;

  const prioClass = t.priority === "urgent" || t.priority === "system" ? "bham-badge-warn" : "bham-badge-proto";
  const tr = document.createElement("tr");
  tr.innerHTML = `
    <td class="cell-mono text-dim" style="font-size:10px">${escapeHtml(t.timestamp || "")}</td>
    <td><span class="${prioClass}" style="font-size:9.5px;padding:1px 4px">${escapeHtml(t.priority || "normal")}</span></td>
    <td class="cell-mono color-knx" style="font-weight:600">${escapeHtml(t.source_address || "")}</td>
    <td class="cell-mono" style="font-weight:700;color:var(--bham-text-main)">${escapeHtml(t.destination_group || "")}</td>
    <td class="cell-mono" style="font-size:10.5px">${escapeHtml(t.service || "")}</td>
    <td class="cell-mono text-dim" style="font-size:10.5px">${escapeHtml(t.raw_hex || "")}</td>
    <td class="cell-mono bham-live-val" style="font-weight:600">${escapeHtml(String(t.decoded_value !== null ? t.decoded_value : "—"))} ${escapeHtml(t.unit || "")}</td>
    <td class="cell-mono text-dim" style="font-size:10px">${escapeHtml(t.dpt_guess || "—")}</td>
    <td class="cell-mono text-dim" style="text-align:center">${escapeHtml(String(t.hop_count !== undefined ? t.hop_count : 6))}</td>
  `;
  tbody.appendChild(tr);

  while (tbody.children.length > 500) {
    tbody.removeChild(tbody.firstChild);
  }

  const scrollCheck = document.getElementById("log-autoscroll");
  const knxConsole = document.getElementById("knx-telegrams-console");
  if (knxConsole && (!scrollCheck || scrollCheck.checked)) {
    knxConsole.scrollTop = knxConsole.scrollHeight;
  }
}

function renderKNXTelegramsTable() {
  const tbody = document.getElementById("knx-telegrams-tbody");
  if (!tbody) return;
  tbody.innerHTML = "";

  const filterInput = document.getElementById("knx-group-filter-input");
  const filterVal = filterInput?.value.trim().toLowerCase() || "";

  const filtered = filterVal
    ? knxTelegrams.filter(t => (t.destination_group && t.destination_group.toLowerCase().includes(filterVal)) || (t.source_address && t.source_address.toLowerCase().includes(filterVal)))
    : knxTelegrams;

  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="text-dim" style="text-align:center;padding:16px">Nessun telegramma KNX presente${filterVal ? " per il filtro impostato" : ""}.</td></tr>`;
    return;
  }

  const slice = filtered.slice(-300);
  slice.forEach(t => appendKNXTelegramRow(t));
}

function filterKNXTelegrams() {
  renderKNXTelegramsTable();
}

async function clearKNXTelegrams() {
  try {
    await fetch(`${API}/knx/telegrams`, { method: "DELETE" });
    handleKNXTelegramsCleared();
    showToast("Buffer telegrammi KNX azzerato", "info");
  } catch (err) {
    showToast(`Errore cancellazione: ${err.message}`, "error");
  }
}

function handleKNXTelegramsCleared() {
  knxTelegrams = [];
  updateKNXBadges();
  const tbody = document.getElementById("knx-telegrams-tbody");
  if (tbody) tbody.innerHTML = `<tr><td colspan="9" class="text-dim" style="text-align:center;padding:16px">Buffer telegrammi KNX azzerato.</td></tr>`;
}

function exportKNXTelegramsCSV() {
  if (!knxTelegrams.length) {
    showToast("Nessun telegramma KNX da esportare", "warning");
    return;
  }
  const headers = ["Timestamp", "Priority", "Source_Address", "Destination_Group", "Service", "Raw_Hex", "Decoded_Value", "Unit", "DPT_Guess", "Hop_Count"];
  const rows = knxTelegrams.map(t => [t.timestamp, t.priority, t.source_address, t.destination_group, t.service,
    t.raw_hex, t.decoded_value, t.unit, t.dpt_guess, t.hop_count]);
  downloadCsv(headers, rows, `bham_knx_telegrams_${new Date().toISOString().slice(0, 10)}.csv`);
}

// ── Serial Sniffer (RS485 Zero-TX) ───────────────────────────────────────────

let totalSniffedFrames = 0;

function startSerialSniff() {
  const port = store.config?.serial_port || document.getElementById("setup-port")?.value.trim() || "/dev/ttyUSB0";
  const proto = document.getElementById("serial-sniff-proto")?.value || "auto";
  const baud = parseInt(document.getElementById("serial-sniff-baud")?.value) || 0;
  const parity = document.getElementById("serial-sniff-parity")?.value || "auto";
  const rawDur = parseFloat(document.getElementById("sniffer-dur")?.value);
  const dur = rawDur >= 0 ? rawDur : 30; // 0 = ascolto continuo

  totalSniffedFrames = 0;
  const badge = document.getElementById("serial-frame-badge");
  if (badge) {
    badge.textContent = "0";
    badge.style.display = "inline-block";
  }
  const centerBadge = document.getElementById("center-frame-badge");
  if (centerBadge) {
    centerBadge.textContent = "0";
    centerBadge.style.display = "inline-block";
  }
  const rSniff = document.getElementById("rack-count-sniff");
  if (rSniff) {
    rSniff.textContent = "0 frame";
    rSniff.classList.remove("has-devices");
  }
  setRackLed("sniff", "scanning");

  // Switch to inspector view automatically and expand dock so user sees live frames immediately
  openConsoleTab("serial");

  const durLabel = dur > 0 ? `${dur}s` : "ascolto continuo";
  log(`[SNIFF] Avvio Sniffer Seriale (Zero-TX) su ${port} (proto: ${proto}, baud: ${baud || "auto"}, parità: ${parity}, durata: ${durLabel})...`);

  postAPI("/scan/serial/sniff", {
    port: port,
    baudrate: baud,
    parity: parity,
    protocol_filter: proto,
    duration: dur,
  });
}

function stopSerialSniff() {
  log("[ABORT] Richiesta arresto sniffer seriale in corso...");
  setRackLed("sniff", totalSniffedFrames > 0 ? "ok" : "idle");
  abortScan();
}

function handleSerialFrame(frame) {
  totalSniffedFrames++;
  const badge = document.getElementById("serial-frame-badge");
  if (badge) {
    badge.textContent = String(totalSniffedFrames);
    badge.style.display = "inline-block";
  }
  const centerBadge = document.getElementById("center-frame-badge");
  if (centerBadge) {
    centerBadge.textContent = String(totalSniffedFrames);
    centerBadge.style.display = "inline-block";
  }
  const rSniff = document.getElementById("rack-count-sniff");
  if (rSniff) {
    rSniff.textContent = `${totalSniffedFrames} frame`;
    rSniff.classList.add("has-devices");
  }

  const tbody = document.getElementById("serial-frames-tbody");
  if (!tbody) return;

  const row = document.createElement("tr");

  // Format timestamp HH:MM:SS
  const ts = frame.timestamp ? new Date(frame.timestamp).toTimeString().substring(0, 8) : new Date().toTimeString().substring(0, 8);

  // Direction badge
  let dirHtml = "";
  if (frame.direction === "master_to_slave") {
    dirHtml = `<span class="bham-frame-dir-m2s">M ➔ S</span>`;
  } else if (frame.direction === "slave_to_master") {
    dirHtml = `<span class="bham-frame-dir-s2m">S ➔ M</span>`;
  } else if (frame.direction === "token") {
    dirHtml = `<span class="bham-frame-dir-token">TOKEN</span>`;
  } else if (frame.direction === "poll") {
    dirHtml = `<span class="bham-frame-dir-poll">POLL</span>`;
  } else {
    dirHtml = `<span class="text-dim">--</span>`;
  }

  // Protocol badge
  const isBacnet = frame.protocol === "bacnet_mstp";
  const protoHtml = isBacnet ? `<span class="color-bacnet">MS-TP</span>` : `<span class="color-modbus">MODBUS</span>`;

  // Addresses
  const addrHtml = `<span class="mono">${escapeHtml(frame.source_addr ?? "?")} ➔ ${escapeHtml(frame.dest_addr ?? "?")}</span>`;

  // Function
  const funcHtml = `<span class="mono" style="font-weight:600">${escapeHtml(frame.function_name || "--")}</span>`;

  // Summary and raw hex
  const summaryHtml = `<div>${escapeHtml(frame.summary)}</div><div class="text-dim mono" style="font-size:8.5px;letter-spacing:0.3px">${escapeHtml(frame.raw_hex)}</div>`;

  // CRC status
  const crcHtml = frame.crc_ok
    ? `<span class="bham-frame-crc-ok">OK</span>`
    : `<span class="bham-frame-crc-err">ERR</span>`;

  row.innerHTML = `
    <td class="mono text-dim">${ts}</td>
    <td>${dirHtml}</td>
    <td>${protoHtml}</td>
    <td>${addrHtml}</td>
    <td>${funcHtml}</td>
    <td>${summaryHtml}</td>
    <td>${crcHtml}</td>
  `;

  tbody.appendChild(row);

  // Keep table bounded to last 400 frames
  if (tbody.children.length > 400) {
    tbody.removeChild(tbody.firstChild);
  }

  // Auto-scroll inspector container
  const scrollCheck = document.getElementById("log-autoscroll");
  const serialConsole = document.getElementById("serial-frames-console");
  if (serialConsole && (!scrollCheck || scrollCheck.checked)) {
    serialConsole.scrollTop = serialConsole.scrollHeight;
  }
}

function handleBusHealth(health) {
  const pElem = document.getElementById("health-params");
  if (pElem) {
    pElem.textContent = `${health.baudrate} ${health.parity}81`;
  }

  const fpsElem = document.getElementById("health-fps");
  if (fpsElem) {
    fpsElem.textContent = `${health.frames_per_sec} fps`;
  }

  const loadElem = document.getElementById("health-load");
  if (loadElem) {
    loadElem.textContent = `${health.bus_load_pct}%`;
  }

  const perElem = document.getElementById("health-per");
  if (perElem) {
    perElem.textContent = `${health.packet_error_rate_pct}%`;
    if (health.packet_error_rate_pct <= 1.0) {
      perElem.style.color = "#10b981"; // green
    } else if (health.packet_error_rate_pct <= 5.0) {
      perElem.style.color = "#f59e0b"; // yellow
    } else {
      perElem.style.color = "#ef4444"; // red
    }
  }

  const nodesElem = document.getElementById("health-nodes");
  if (nodesElem && health.active_nodes) {
    if (health.active_nodes.length === 0) {
      nodesElem.innerHTML = `<span class="mono text-dim" style="font-size:9.5px">In attesa traffico...</span>`;
    } else {
      nodesElem.innerHTML = health.active_nodes.map(n => `<span class="bham-node-chip">${escapeHtml(n)}</span>`).join("");
    }
  }

  const diagWrap = document.getElementById("health-diag-wrap");
  const diagElem = document.getElementById("health-diagnosis");
  if (diagElem && diagWrap) {
    if (health.physical_diagnosis) {
      diagWrap.style.display = "inline-flex";
      diagElem.textContent = health.physical_diagnosis;
      diagElem.setAttribute("title", health.physical_diagnosis);
      if (health.physical_status === "CRITICAL") {
        diagElem.style.color = "#ef4444";
      } else if (health.physical_status === "WARNING") {
        diagElem.style.color = "#f59e0b";
      } else {
        diagElem.style.color = "#10b981";
      }
    } else {
      diagWrap.style.display = "none";
    }
  }
}

// ── Scan Presets & Field Quick Profiles ─────────────────────────────────────

const SCAN_PROFILES = {
  hvac_std: {
    label: "HVAC Standard",
    badge: "HVAC Std",
    rtuSlow: 0.40,
    rtuFast: 0.12,
    baud: "9600",
    parity: "N",
    stop: "1",
    idRange: "1 - 32",
    timeoutMs: 400,
    tcpPort: "502",
    bacnetPort: "BAC0",
    knxPort: "3671",
  },
  energy_meters: {
    label: "Contatori Energia",
    badge: "Meters",
    rtuSlow: 0.35,
    rtuFast: 0.10,
    baud: "19200",
    parity: "E",
    stop: "1",
    idRange: "1 - 64",
    timeoutMs: 350,
    tcpPort: "502",
    bacnetPort: "BAC0",
    knxPort: "3671",
  },
  dali_gw: {
    label: "Gateway Luce / DALI",
    badge: "DALI GW",
    rtuSlow: 0.35,
    rtuFast: 0.10,
    baud: "19200",
    parity: "N",
    stop: "1",
    idRange: "1 - 32",
    timeoutMs: 350,
    tcpPort: "502",
    bacnetPort: "BAC0",
    knxPort: "3671",
  },
  deep_slow: {
    label: "Ricerca Approfondita (Bus Lento)",
    badge: "Deep Slow",
    rtuSlow: 1.00,
    rtuFast: 0.25,
    baud: "9600",
    parity: "N",
    stop: "1",
    idRange: "1 - 247",
    timeoutMs: 800,
    tcpPort: "502, 503, 5020",
    bacnetPort: "BAC0..3",
    knxPort: "3671",
  },
};

function applyQuickProfile(profileKey) {
  // Update visual archetype cards active state
  document.querySelectorAll(".bham-archetype-btn").forEach(btn => {
    if (btn.getAttribute("data-archetype") === profileKey) {
      btn.classList.add("active");
    } else {
      btn.classList.remove("active");
    }
  });

  if (profileKey === "custom" || !SCAN_PROFILES[profileKey]) {
    const b = document.getElementById("quick-profile-badge");
    if (b) b.textContent = "Custom";
    const s = document.getElementById("cfg-scan-preset");
    if (s) s.value = "custom";
    return;
  }
  const prof = SCAN_PROFILES[profileKey];

  const sel1 = document.getElementById("quick-profile-select");
  if (sel1) sel1.value = profileKey;
  const sel2 = document.getElementById("cfg-scan-preset");
  if (sel2) sel2.value = profileKey;

  const badge = document.getElementById("quick-profile-badge");
  if (badge) badge.textContent = prof.badge;

  const rtuRange = document.getElementById("rtu-id-range");
  if (rtuRange) rtuRange.value = prof.idRange;
  const cfgRtuRange = document.getElementById("cfg-rtu-id-range");
  if (cfgRtuRange) cfgRtuRange.value = prof.idRange;
  updateChipActive("chips-rtu-range", prof.idRange);

  const rtuTimeout = document.getElementById("rtu-timeout");
  if (rtuTimeout) rtuTimeout.value = prof.timeoutMs;
  const cfgRtuTimeout = document.getElementById("cfg-rtu-timeout");
  if (cfgRtuTimeout) cfgRtuTimeout.value = prof.timeoutMs;
  updateChipActive("chips-rtu-timeout", String(prof.timeoutMs));

  const cfgSlow = document.getElementById("cfg-rtu-slow");
  if (cfgSlow) cfgSlow.value = prof.rtuSlow;
  const cfgFast = document.getElementById("cfg-rtu-fast");
  if (cfgFast) cfgFast.value = prof.rtuFast;
  const setupBaud = document.getElementById("setup-baud");
  if (setupBaud) setupBaud.value = prof.baud;
  const setupParity = document.getElementById("setup-parity");
  if (setupParity) setupParity.value = prof.parity;
  const setupStop = document.getElementById("setup-stop");
  if (setupStop) setupStop.value = prof.stop;

  if (prof.tcpHosts) syncTcpHostsFromInput(prof.tcpHosts);
  if (prof.tcpPort) setTcpPortPreset(prof.tcpPort);
  if (prof.bacnetPort) setBacnetPortPreset(prof.bacnetPort);
  if (prof.knxPort) setKnxPortPreset(prof.knxPort);
  if (prof.knxTimeout) {
    const kt = document.getElementById("cfg-knx-timeout");
    if (kt) kt.value = prof.knxTimeout;
  }
  if (prof.ipSubnet) setIpScannerSubnetPreset(prof.ipSubnet);

  localStorage.setItem("bham-selected-profile", profileKey);
  log(`[PROFILE] Applicato profilo d'impianto: ${prof.label} (${prof.baud} 8${prof.parity}${prof.stop}, timeout=${prof.timeoutMs}ms)`);
}

function selectScanArchetype(profileKey) {
  applyQuickProfile(profileKey);
  const p = SCAN_PROFILES[profileKey];
  if (p) {
    showToast(`Profilo impostato: ${p.label}`, "info");
  }
}

function applyScanPreset(val) {
  selectScanArchetype(val);
}

// ── Custom Scan Profiles Manager (Save, Apply, Export, Import) ──────────────

const CUSTOM_PROFILES_STORAGE_KEY = "bham-custom-scan-profiles";

function getCustomScanProfiles() {
  try {
    const raw = localStorage.getItem(CUSTOM_PROFILES_STORAGE_KEY);
    return raw ? JSON.parse(raw) : {};
  } catch (e) {
    console.warn("Failed to load custom profiles:", e);
    return {};
  }
}

function saveCustomScanProfiles(profiles) {
  try {
    localStorage.setItem(CUSTOM_PROFILES_STORAGE_KEY, JSON.stringify(profiles));
  } catch (e) {
    console.error("Failed to save custom profiles:", e);
  }
}

function openSaveCustomProfileModal() {
  const m = document.getElementById("modal-save-custom-profile");
  if (!m) return;
  const nameInp = document.getElementById("custom-prof-name");
  if (nameInp) nameInp.value = "";
  const descInp = document.getElementById("custom-prof-desc");
  if (descInp) descInp.value = "";
  m.classList.remove("hidden");
}

function closeSaveCustomProfileModal() {
  document.getElementById("modal-save-custom-profile")?.classList.add("hidden");
}

function confirmSaveCustomProfile() {
  const nameInp = document.getElementById("custom-prof-name");
  const descInp = document.getElementById("custom-prof-desc");
  const name = nameInp?.value.trim();
  if (!name) {
    showToast("Inserisci un nome per il profilo", "warning");
    return;
  }
  const desc = descInp?.value.trim() || "Profilo personalizzato d'impianto";
  const key = "custom_" + Date.now();

  // Snapshot current active parameters
  const prof = {
    id: key,
    label: name,
    desc: desc,
    badge: name.slice(0, 10),
    isCustom: true,
    rtuSlow: parseFloat(document.getElementById("cfg-rtu-slow")?.value) || 0.40,
    rtuFast: parseFloat(document.getElementById("cfg-rtu-fast")?.value) || 0.12,
    baud: document.getElementById("setup-baud")?.value || "9600",
    parity: document.getElementById("setup-parity")?.value || "N",
    stop: document.getElementById("setup-stop")?.value || "1",
    idRange: document.getElementById("cfg-rtu-id-range")?.value || "1 - 32",
    timeoutMs: parseInt(document.getElementById("cfg-rtu-timeout")?.value) || 400,
    tcpHosts: document.getElementById("cfg-tcp-hosts")?.value || "192.168.1.1",
    tcpPort: document.getElementById("cfg-modbus-tcp-port")?.value || "502",
    bacnetPort: document.getElementById("cfg-bacnet-port")?.value || "BAC0",
    knxPort: document.getElementById("cfg-knx-port")?.value || "3671",
    knxTimeout: parseFloat(document.getElementById("cfg-knx-timeout")?.value) || 3.5,
    ipSubnet: document.getElementById("cfg-ipscan-subnet")?.value || "192.168.1.0/24",
    createdAt: new Date().toISOString()
  };

  const all = getCustomScanProfiles();
  all[key] = prof;
  saveCustomScanProfiles(all);

  // Register in runtime SCAN_PROFILES
  SCAN_PROFILES[key] = prof;

  closeSaveCustomProfileModal();
  renderCustomProfilesList();
  showToast(`Profilo "${name}" salvato con successo!`, "success");
  log(`[PROFILE] Nuovo profilo personalizzato creato: ${name}`);
}

function renderCustomProfilesList() {
  const container = document.getElementById("custom-profiles-container");
  const customProfs = getCustomScanProfiles();
  const keys = Object.keys(customProfs);

  // Sync to runtime SCAN_PROFILES and dropdown select
  keys.forEach(k => {
    SCAN_PROFILES[k] = customProfs[k];
  });

  // Update cfg-scan-preset and quick-profile-select dropdowns
  [document.getElementById("cfg-scan-preset"), document.getElementById("quick-profile-select")].forEach(sel => {
    if (!sel) return;
    Array.from(sel.options).forEach(opt => {
      if (opt.value.startsWith("custom_")) opt.remove();
    });
    keys.forEach(k => {
      const p = customProfs[k];
      const opt = document.createElement("option");
      opt.value = k;
      opt.textContent = `⭐ ${p.label} (${p.baud} 8${p.parity}${p.stop})`;
      sel.appendChild(opt);
    });
  });

  if (!container) return;
  if (!keys.length) {
    container.innerHTML = `<span class="mono text-dim" style="font-size:11px;grid-column:1/-1">Nessun profilo personalizzato salvato. Clicca su "Salva Come Profilo" per registrare i parametri correnti.</span>`;
    return;
  }

  container.innerHTML = keys.map(k => {
    const p = customProfs[k];
    return `
      <div class="bham-custom-profile-card">
        <div class="bham-custom-profile-name">
          <span>⭐ ${escapeHtml(p.label)}</span>
        </div>
        <div class="bham-custom-profile-desc">${escapeHtml(p.desc)}</div>
        <div class="bham-custom-profile-tags">${escapeHtml(`${p.baud} 8${p.parity}${p.stop}`)} • ID ${escapeHtml(p.idRange)} • :${escapeHtml(p.tcpPort)}</div>
        <div class="bham-custom-profile-actions">
          <button type="button" class="bham-btn-chip active" style="font-size:10px;padding:2px 6px" onclick="applyQuickProfile(${jsArg(k)})">Applica</button>
          <button type="button" class="bham-btn-chip" style="font-size:10px;padding:2px 6px" onclick="exportSingleCustomProfile(${jsArg(k)})" title="Esporta solo questo profilo">Esporta</button>
          <button type="button" class="bham-btn-chip" style="font-size:10px;padding:2px 6px;color:#f87171" onclick="deleteCustomScanProfile(${jsArg(k)})" title="Elimina profilo">✕</button>
        </div>
      </div>
    `;
  }).join("");
}

function deleteCustomScanProfile(key) {
  const all = getCustomScanProfiles();
  if (!all[key]) return;
  const name = all[key].label;
  if (!confirm(`Sei sicuro di voler eliminare il profilo "${name}"?`)) return;
  delete all[key];
  delete SCAN_PROFILES[key];
  saveCustomScanProfiles(all);
  renderCustomProfilesList();
  showToast(`Profilo "${name}" eliminato.`, "info");
}

function exportCustomProfilesJSON() {
  const all = getCustomScanProfiles();
  const blob = new Blob([JSON.stringify(all, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `BHAM_Profili_Custom_${new Date().toISOString().slice(0, 10)}.json`;
  a.click();
  URL.revokeObjectURL(url);
  showToast("File profili esportato!", "success");
}

function exportSingleCustomProfile(key) {
  const all = getCustomScanProfiles();
  if (!all[key]) return;
  const single = { [key]: all[key] };
  const blob = new Blob([JSON.stringify(single, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `BHAM_Profilo_${all[key].label.replace(/[^a-zA-Z0-9_-]/g, "_")}.json`;
  a.click();
  URL.revokeObjectURL(url);
}

function importCustomProfilesFile(event) {
  const file = event.target?.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = (e) => {
    try {
      const data = JSON.parse(e.target.result);
      if (typeof data !== "object") throw new Error("Formato non valido");
      const current = getCustomScanProfiles();
      let count = 0;
      Object.keys(data).forEach(k => {
        const item = data[k];
        if (item && item.label) {
          current[k] = item;
          SCAN_PROFILES[k] = item;
          count++;
        }
      });
      saveCustomScanProfiles(current);
      renderCustomProfilesList();
      showToast(`Importati ${count} profili personalizzati!`, "success");
    } catch (err) {
      showToast(`Errore nell'importazione: ${err.message}`, "error");
    }
  };
  reader.readAsText(file);
  event.target.value = "";
}

function updateChipActive(containerId, matchVal) {
  const container = document.getElementById(containerId);
  if (!container) return;
  const matchStr = String(matchVal).trim().toLowerCase();
  container.querySelectorAll(".bham-btn-chip").forEach(btn => {
    const val = (btn.getAttribute("data-val") || btn.textContent || "").trim().toLowerCase();
    if (val === matchStr || val.startsWith(matchStr + " ") || matchStr.startsWith(val)) {
      btn.classList.add("active");
    } else {
      btn.classList.remove("active");
    }
  });
}

function setRtuRangePreset(val) {
  const inp = document.getElementById("cfg-rtu-id-range");
  if (inp) inp.value = val;
  const side = document.getElementById("rtu-id-range");
  if (side) side.value = val;
  updateChipActive("chips-rtu-range", val);
}

function setRtuTimeoutPreset(val) {
  const inp = document.getElementById("cfg-rtu-timeout");
  if (inp) inp.value = val;
  const side = document.getElementById("rtu-timeout");
  if (side) side.value = val;
  updateChipActive("chips-rtu-timeout", String(val));
}

function setRtuSerialPreset(baud, parity, stop) {
  const b = document.getElementById("setup-baud");
  if (b) b.value = String(baud);
  const p = document.getElementById("setup-parity");
  if (p) p.value = parity;
  const s = document.getElementById("setup-stop");
  if (s) s.value = String(stop);
  updateChipActive("chips-rtu-serial", `${baud} 8${parity}${stop}`);
  showToast(`Seriale impostata: ${baud} 8${parity}${stop}`, "info");
}

function setRtuTuningPreset(slow, fast, spy) {
  const sl = document.getElementById("cfg-rtu-slow");
  if (sl) sl.value = slow;
  const fa = document.getElementById("cfg-rtu-fast");
  if (fa) fa.value = fast;
  const sp = document.getElementById("cfg-spy-ids");
  if (sp && spy) sp.value = spy;
  updateChipActive("chips-rtu-tuning", `${slow}/${fast}`);
  showToast(`Accordatore impostato: ${slow}s / ${fast}s`, "info");
}

function setTcpHostPreset(val) {
  syncTcpHostsFromInput(val);
  updateChipActive("chips-tcp-hosts", val);
}

function setKnxMulticastPreset(val) {
  const inp = document.getElementById("cfg-knx-multi");
  if (inp) inp.value = val;
  updateChipActive("chips-knx-multi", val);
}

function setKnxTimeoutPreset(val) {
  const inp = document.getElementById("cfg-knx-timeout");
  if (inp) inp.value = val;
  updateChipActive("chips-knx-timeout", String(val));
}

function setIpScannerSubnetPreset(val) {
  const inp = document.getElementById("cfg-ipscan-subnet");
  if (inp) inp.value = val;
  const side = document.getElementById("ipscan-subnet");
  if (side) side.value = val;
  updateChipActive("chips-ipscan-subnet", val);
}

function setIpScannerPortsPreset(val) {
  const inp = document.getElementById("cfg-ipscan-ports");
  if (inp) inp.value = val;
  const side = document.getElementById("ipscan-ports");
  if (side) side.value = val;
  updateChipActive("chips-ipscan-ports", val);
}

function setIpScannerConcurrencyPreset(val) {
  const inp = document.getElementById("cfg-ipscan-concurrency");
  if (inp) inp.value = val;
  const side = document.getElementById("ipscan-concurrency");
  if (side) side.value = val;
  updateChipActive("chips-ipscan-concurrency", String(val));
}

function setArpDurationPreset(val) {
  const inp = document.getElementById("cfg-arp-dur");
  if (inp) inp.value = val;
  const side = document.getElementById("arp-dur");
  if (side) side.value = val;
  updateChipActive("chips-arp-dur", String(val));
}

function setSnifferPreset(proto, baud, parity, dur) {
  const p = document.getElementById("serial-sniff-proto");
  if (p) p.value = proto;
  const b = document.getElementById("serial-sniff-baud");
  if (b) b.value = String(baud);
  const pr = document.getElementById("serial-sniff-parity");
  if (pr) pr.value = parity;
  const d = document.getElementById("serial-sniff-dur");
  if (d) d.value = String(dur);
  const side = document.getElementById("sniffer-dur");
  if (side) side.value = String(dur);
  updateChipActive("chips-sniffer", `${proto}_${baud}`);
  showToast(`Preset Sniffer: ${proto} ${baud || 'Auto'} ${parity}`, "info");
}

function useActiveIfaceForProtocol(proto) {
  const activeIf = document.getElementById("active-iface-badge")?.textContent?.trim() || "eth0";
  if (proto === "bacnet") {
    const el = document.getElementById("cfg-bacnet-iface");
    if (el) el.value = activeIf;
  } else if (proto === "knx") {
    const el = document.getElementById("cfg-knx-iface");
    if (el) el.value = activeIf;
  }
  showToast(`Interfaccia ${proto.toUpperCase()} impostata a ${activeIf}`, "info");
}

// ── Hardware Quick Self-Test ────────────────────────────────────────────────

async function runHardwareSelfTest() {
  const btn = document.getElementById("btn-run-selftest");
  const resultsDiv = document.getElementById("selftest-results");
  if (!resultsDiv) return;

  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ Test in corso...";
  }

  resultsDiv.style.display = "block";
  resultsDiv.innerHTML = `<span class="mono text-dim" style="font-size:11px">Esecuzione diagnosi istantanea hardware e permessi...</span>`;

  try {
    const portVal = document.getElementById("setup-port")?.value || "";
    const url = portVal ? `${API}/hardware/self-test?port=${encodeURIComponent(portVal)}` : `${API}/hardware/self-test`;
    const res = await fetch(url).then(r => r.json());

    const statusBadge = (st) => {
      if (st === "ok") return `<span style="color:#10b981;font-weight:700">● OK</span>`;
      if (st === "warning") return `<span style="color:#f59e0b;font-weight:700">▲ AVVISO</span>`;
      return `<span style="color:#ef4444;font-weight:700">✕ ERRORE</span>`;
    };

    let html = `
      <div style="display:flex;flex-direction:column;gap:6px;margin-top:4px">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;background:var(--bham-bg-surface);padding:6px 8px;border-radius:4px;border:1px solid var(--bham-border)">
          <div>
            <span style="font-weight:600;color:var(--bham-modbus)">Porta Seriale RS485</span>
            <div style="color:var(--bham-text-dim);font-size:10.5px;margin-top:2px">${res.serial.message}</div>
          </div>
          <div>${statusBadge(res.serial.status)}</div>
        </div>
        <div style="display:flex;align-items:flex-start;justify-content:space-between;background:var(--bham-bg-surface);padding:6px 8px;border-radius:4px;border:1px solid var(--bham-border)">
          <div>
            <span style="font-weight:600;color:var(--bham-bacnet)">Interfacce di Rete (NIC)</span>
            <div style="color:var(--bham-text-dim);font-size:10.5px;margin-top:2px">${res.network.message}</div>
          </div>
          <div>${statusBadge(res.network.status)}</div>
        </div>
        <div style="display:flex;align-items:flex-start;justify-content:space-between;background:var(--bham-bg-surface);padding:6px 8px;border-radius:4px;border:1px solid var(--bham-border)">
          <div>
            <span style="font-weight:600;color:var(--bham-text-main)">Permessi OS & Driver</span>
            <div style="color:var(--bham-text-dim);font-size:10.5px;margin-top:2px">${res.privileges.message}</div>
          </div>
          <div>${statusBadge(res.privileges.status)}</div>
        </div>
      </div>
    `;

    resultsDiv.innerHTML = html;
    log(`[SELFTEST] Esito generale: ${res.overall.toUpperCase()} (Seriale: ${res.serial.status}, Rete: ${res.network.status}, Permessi: ${res.privileges.status})`);
  } catch (err) {
    resultsDiv.innerHTML = `<span style="color:#ef4444;font-size:11px">Errore esecuzione Self-Test: ${escapeHtml(err.message)}</span>`;
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "⚡ Esegui Self-Test";
    }
  }
}

// ── Port Presets & Dynamic Hints ─────────────────────────────────────────────

function updateTcpPortHint(val) {
  const hint = document.getElementById("tcp-port-hint");
  if (!hint) return;
  const clean = val.trim();
  hint.textContent = clean ? `Port: ${clean}` : "Port: 502";
}

function setTcpPortPreset(val) {
  syncTcpPortFromInput(val);
  updateTcpPortHint(val);
  updateChipActive("chips-tcp-port", val);
}

function updateBacnetPortHint(val) {
  const hint = document.getElementById("bacnet-port-hint");
  if (!hint) return;
  const clean = val.trim().toUpperCase();
  if (!clean || clean === "BAC0" || clean === "47808") {
    hint.textContent = "BAC0 (47808)";
  } else if (clean === "BAC1" || clean === "47809") {
    hint.textContent = "BAC1 (47809)";
  } else if (clean.startsWith("BAC") && clean.length === 4) {
    const hex = parseInt(clean, 16);
    hint.textContent = isNaN(hex) ? clean : `${clean} (${hex})`;
  } else if (clean.includes("..") || clean.includes("-")) {
    hint.textContent = `Range: ${clean}`;
  } else if (clean.includes(",")) {
    hint.textContent = `Multi: ${clean}`;
  } else {
    hint.textContent = `Port: ${clean}`;
  }
}

function setBacnetPortPreset(val) {
  const input = document.getElementById("bacnet-port");
  if (input) {
    input.value = val;
    updateBacnetPortHint(val);
  }
  const cfg = document.getElementById("cfg-bacnet-port");
  if (cfg) {
    cfg.value = val;
  }
  updateChipActive("chips-bacnet-port", val);
}

function updateKnxPortHint(val) {
  const hint = document.getElementById("knx-port-hint");
  if (!hint) return;
  const clean = val.trim();
  hint.textContent = clean ? `224.0.23.12:${clean}` : "224.0.23.12:3671";
}

function setKnxPortPreset(val) {
  const input = document.getElementById("knx-port");
  if (input) {
    input.value = val;
    updateKnxPortHint(val);
  }
  const cfg = document.getElementById("cfg-knx-port");
  if (cfg) {
    cfg.value = val;
  }
  updateChipActive("chips-knx-port", val);
}

function startTCP() {
  const hostsVal = document.getElementById("tcp-hosts")?.value ||
                   document.getElementById("cfg-tcp-hosts")?.value ||
                   document.getElementById("rapid-tcp-hosts")?.value ||
                   localStorage.getItem("bham-tcp-hosts") || "";
  const hosts = parseHostsList(hostsVal);
  if (!hosts.length) {
    log("[WARN] Inserisci almeno un host Modbus TCP (es. 192.168.1.0/24 o 192.168.1.10-50).");
    showToast("Nessun IP impostato per Modbus TCP", "warning");
    return;
  }
  const portVal = document.getElementById("tcp-port")?.value?.trim() ||
                  document.getElementById("cfg-modbus-tcp-port")?.value?.trim() ||
                  document.getElementById("rapid-tcp-port")?.value?.trim() || "502";
  const estCount = calculateEstimatedIpCount(hostsVal);
  openConsoleTab("log");
  setRackLed("tcp", "scanning");
  log(`[MODBUS] Avvio scansione TCP su ${hosts.length} specifica/e (~${estCount} IP, porta/e: ${portVal}). Target: ${hosts.slice(0, 3).join(", ")}${hosts.length > 3 ? "..." : ""}...`);
  postAPI("/scan/modbus/tcp", { hosts, tcp_port: portVal });
}

function startBACnet() {
  const iface = document.getElementById("bacnet-iface")?.value.trim() || "";
  const portVal = document.getElementById("bacnet-port")?.value.trim() || "BAC0";
  const bbmdIp = document.getElementById("bbmd-ip")?.value.trim() || "";
  const bbmdPort = document.getElementById("bbmd-port")?.value.trim() || "47808";
  const bbmdTtl = parseInt(document.getElementById("bbmd-ttl")?.value) || 60;

  openConsoleTab("log");
  setRackLed("bacnet", "scanning");

  const payload = { iface, port: portVal };
  if (bbmdIp) {
    payload.bbmd_ip = bbmdIp;
    payload.bbmd_port = bbmdPort;
    payload.bbmd_ttl = bbmdTtl;
    log(`[BACNET] Foreign Device Registration verso BBMD ${bbmdIp}:${bbmdPort} (TTL: ${bbmdTtl}s)...`);
  } else {
    log(`[BACNET] Who-Is inviato in broadcast su ${iface || "default"} (porta: ${portVal})...`);
  }
  postAPI("/scan/bacnet/ip", payload);
}

function startKNX() {
  const iface = document.getElementById("knx-iface")?.value.trim() || "";
  const portVal = document.getElementById("knx-port")?.value.trim() || "3671";
  const timeout = parseFloat(document.getElementById("cfg-knx-timeout")?.value) || 3.5;
  openConsoleTab("log");
  setRackLed("knx", "scanning");
  log(`[KNX] SEARCH_REQUEST inviato via multicast (224.0.23.12:${portVal}) su ${iface || "default"}...`);
  postAPI("/scan/knx/ip", { iface, port: portVal, timeout });
}

function startIPScan() {
  const subnet = document.getElementById("ipscan-subnet")?.value.trim() || "192.168.1.0/24";
  const portsRaw = document.getElementById("ipscan-ports")?.value.trim() || "502,47808,3671,80,443,1911";
  const ports = portsRaw.split(",").map(p => parseInt(p.trim())).filter(p => !isNaN(p) && p > 0);
  const concurrency = parseInt(document.getElementById("ipscan-concurrency")?.value) || 50;

  openConsoleTab("log");
  setRackLed("arp", "scanning");
  log(`[IP SCAN] Avvio scansione attiva subnet BACS: ${subnet} (${ports.length} porte mirate, conc=${concurrency})...`);
  postAPI("/scan/ip", {
    subnet,
    ports,
    concurrency,
    ping_timeout_ms: 400,
    port_timeout_ms: 500,
    resolve_names: true
  });
}

function startARP() {
  const iface = document.getElementById("arp-iface")?.value.trim() || "";
  const duration = parseFloat(document.getElementById("arp-dur")?.value) || 30;
  openConsoleTab("log");
  setRackLed("arp", "scanning");
  log(`[ARP] Sniffer promiscuo attivo su ${iface || "eth0"} (${duration}s)...`);
  postAPI("/scan/arp", { iface, duration });
}

function startRapidScan() {
  log("================================================================");
  log("[NET] AVVIO SCAN RAPIDO AUTOMATIZZATO (RTU + BACNET + KNX + ARP)");
  log("================================================================");
  startRTU();
  setTimeout(startBACnet, 1000);
  setTimeout(startKNX, 2000);
  setTimeout(startARP, 3500);
}

async function abortScan() {
  log("[ABORT] Richiesta di arresto immediato inviata a tutti i motori.");
  resetAllRackLeds();
  await postAPI("/scan/abort", {});
}

async function clearState() {
  await fetch(`${API}/state`, { method: "DELETE" });
  clearAllTables();
  resetAllRackLeds();
}

async function runFC43() {
  const port = document.getElementById("fc43-port")?.value.trim() || store.config?.serial_port || "";
  const slave_id = readIntField("fc43-unit-id", "Slave ID", 1, 247);
  if (slave_id === null) return;
  if (!port) { showToast("Configurare prima la porta seriale.", "warning"); return; }
  setRackLed("fc43", "scanning");
  log(`[MODBUS] [FC43] Lettura Device ID MEI per Slave ${slave_id} su ${port}...`);
  const r = await postAPI("/diag/modbus/fc43", {
    port, slave_id,
    baudrate: store.config?.serial_baudrate || 9600,
    parity: store.config?.serial_parity || "N",
    stopbits: 1,
  });
  setRackLed("fc43", r?.supported ? "ok" : "idle");
  if (r?.error) {
    log(`[WARN] [FC43] Slave ${slave_id}: ${r.error}`);
  } else if (r) {
    log(`[OK] [FC43] Risultato: ${JSON.stringify(r)}`);
  }
}

// ── Modbus Slave Inspector Modal ──────────────────────────────────────────────

// ── Modbus Slave Inspector Modal & Smart Scan ─────────────────────────────────

let currentInspectedSlaveId = null;
let currentInspectedKey = null; // chiave completa: lo stesso ID può stare su più linee

async function inspectModbusSlave(ref) {
  const d = findDevice("modbus", ref);
  if (!d) return;

  const slaveId = d.slave_id;
  currentInspectedKey = modbusKey(d);
  currentInspectedSlaveId = slaveId;
  const modal = document.getElementById("slave-modal");
  const title = document.getElementById("slave-modal-title");
  const metaGrid = document.getElementById("slave-modal-meta");
  const tbody = document.getElementById("slave-modal-registers-tbody");
  const smartTbody = document.getElementById("slave-modal-smart-tbody");

  if (title) title.textContent = `Modbus Slave ID #${d.slave_id} (${d.protocol === 'modbus_tcp' ? 'TCP' : 'RTU'})`;

  if (metaGrid) {
    metaGrid.innerHTML = `
      <div><strong>Endpoint:</strong> <span class="mono">${escapeHtml(d.ip ? `${d.ip}:${d.tcp_port || 502}` : (d.serial_params?.port || "—"))}</span></div>
      <div><strong>Tempo Risposta:</strong> <span class="cell-mono cell-latency">${d.response_time_ms ? d.response_time_ms.toFixed(1) + ' ms' : '—'}</span></div>
      <div><strong>Costruttore:</strong> ${escapeHtml(d.vendor_name || 'Non specificato')}</div>
      <div><strong>Modello:</strong> ${escapeHtml(d.model_name || d.product_name || 'Non specificato')}</div>
      <div><strong>Rilevato il:</strong> <span class="mono text-dim">${d.discovered_at ? new Date(d.discovered_at).toLocaleString() : '—'}</span></div>
      <div><strong>Stato:</strong> <span class="bham-status-badge bham-status-online"><span class="bham-status-dot"></span>Online</span></div>
    `;
  }

  // Se abbiamo registri già scoperti in memoria, mostriamoli
  if (smartTbody) {
    if (d.registers && Object.keys(d.registers).length) {
      renderSmartRegisters(Object.entries(d.registers).map(([k, r]) =>
        r && typeof r === "object" ? r : { address: k.replace(/^\D+/, ""), raw_dec: r }));
    } else {
      smartTbody.innerHTML = `<tr><td colspan="6" class="text-dim" style="text-align:center;padding:12px">Premi "⚡ Avvia Auto-Scan" per scoprire automaticamente i registri attivi su questo slave.</td></tr>`;
    }
  }

  switchSlaveSubTab("mapped");

  // Fetch mapped registers from BACS Help
  if (tbody) {
    tbody.innerHTML = `<tr><td colspan="6" class="text-dim" style="text-align:center;padding:8px">Caricamento registri...</td></tr>`;
    try {
      const res = await fetch(`${API}/maps/${slaveId}?device_key=${encodeURIComponent(currentInspectedKey || "")}`);
      if (res.ok) {
        const mapData = await res.json();
        const points = mapData.points || [];
        if (points.length) {
          tbody.innerHTML = points.map(p => `
            <tr>
              <td class="cell-mono color-modbus" style="font-weight:700">${p.register}</td>
              <td><span class="mono" style="color:var(--bham-text-muted)">${escapeHtml(p.register_type.toUpperCase())}</span></td>
              <td class="cell-text-main">${escapeHtml(p.label)} <span class="text-dim">${p.description ? '– ' + escapeHtml(p.description) : ''}</span></td>
              <td class="cell-mono cell-text-main">${escapeHtml(p.unit || '—')}</td>
              <td class="cell-mono text-dim">${p.scale || 1.0}</td>
              <td style="text-align:right">
                <button type="button" onclick="WatchListManager.addModbusPoint(${jsArg(currentInspectedKey)}, ${p.register}, ${jsArg(p.register_type)}, null, ${jsArg(p.label)}, ${jsArg(p.unit)}, ${p.scale || 1.0}, ${jsArg(p.data_type)})" class="bham-action-btn-sm" style="color:var(--bham-modbus);font-weight:600" title="Aggiungi alla Watch List">📈 Segui</button>
              </td>
            </tr>
          `).join("");
        } else {
          tbody.innerHTML = `<tr><td colspan="6" class="text-dim" style="text-align:center;padding:8px">Nessun punto mappato per questo slave.</td></tr>`;
        }
      } else {
        tbody.innerHTML = `<tr><td colspan="6" class="text-dim" style="text-align:center;padding:8px">Nessuna mappa BACS Help registrata per lo Slave #${slaveId}.</td></tr>`;
      }
    } catch (e) {
      tbody.innerHTML = `<tr><td colspan="6" class="text-dim" style="text-align:center;padding:8px">Errore consultazione mappa: ${escapeHtml(e.message)}</td></tr>`;
    }
  }

  if (modal) modal.classList.remove("hidden");
}

function switchSlaveSubTab(tab) {
  const pMap = document.getElementById("panel-slave-mapped");
  const pSmart = document.getElementById("panel-slave-smart");
  const pQuick = document.getElementById("panel-slave-quick");
  const bMap = document.getElementById("btn-tab-slave-mapped");
  const bSmart = document.getElementById("btn-tab-slave-smart");
  const bQuick = document.getElementById("btn-tab-slave-quick");
  const bRunSmart = document.getElementById("btn-run-smart-scan");

  bMap?.classList.remove("active");
  bSmart?.classList.remove("active");
  bQuick?.classList.remove("active");
  pMap?.classList.add("hidden");
  pSmart?.classList.add("hidden");
  pQuick?.classList.add("hidden");

  if (tab === "smart") {
    bSmart?.classList.add("active");
    pSmart?.classList.remove("hidden");
    if (bRunSmart) bRunSmart.style.display = "";
  } else if (tab === "quick") {
    bQuick?.classList.add("active");
    pQuick?.classList.remove("hidden");
    if (bRunSmart) bRunSmart.style.display = "none";
  } else {
    bMap?.classList.add("active");
    pMap?.classList.remove("hidden");
    if (bRunSmart) bRunSmart.style.display = "";
  }
}

async function runSmartRegisterScan() {
  if (currentInspectedSlaveId == null) return;
  const btn = document.getElementById("btn-run-smart-scan");
  const origText = btn ? btn.textContent : "⚡ Avvia Auto-Scan";
  if (btn) {
    btn.textContent = "⏳ Scansione in corso...";
    btn.disabled = true;
  }

  switchSlaveSubTab("smart");
  const smartTbody = document.getElementById("slave-modal-smart-tbody");
  if (smartTbody) {
    smartTbody.innerHTML = `<tr><td colspan="6" class="text-dim" style="text-align:center;padding:12px">Scansione euristica blocchi FC03/FC04 in corso...</td></tr>`;
  }

  log(`[MODBUS] Avvio Auto-Scan registri su Slave #${currentInspectedSlaveId}...`);
  try {
    const dev = findDevice("modbus", currentInspectedKey);
    const res = await postAPI("/modbus/smart-scan", dev ? modbusTarget(dev) : { slave_id: currentInspectedSlaveId });
    if (res && res.registers && res.registers.length) {
      renderSmartRegisters(res.registers);
      log(`[OK] [DONE] Auto-Scan: trovati ${res.found_count} registri attivi su Slave #${currentInspectedSlaveId} in ${res.elapsed_ms}ms.`);
    } else {
      if (smartTbody) {
        smartTbody.innerHTML = `<tr><td colspan="6" class="text-dim" style="text-align:center;padding:12px">Nessun registro attivo riscontrato o errore: ${escapeHtml(res?.error || 'Nessuna risposta')}</td></tr>`;
      }
      log(`[WARN] Auto-Scan completato: nessun registro rilevato per Slave #${currentInspectedSlaveId}.`);
    }
  } catch (err) {
    if (smartTbody) {
      smartTbody.innerHTML = `<tr><td colspan="6" class="text-dim" style="text-align:center;padding:12px">Errore durante la scansione: ${escapeHtml(err.message)}</td></tr>`;
    }
  } finally {
    if (btn) {
      btn.textContent = origText;
      btn.disabled = false;
    }
  }
}

function renderSmartRegisters(regList) {
  const smartTbody = document.getElementById("slave-modal-smart-tbody");
  if (!smartTbody) return;

  smartTbody.innerHTML = regList.map(r => {
    const f32Html = r.float32 !== null && r.float32 !== undefined
      ? `<span class="cell-mono cell-latency" style="font-weight:600">${r.float32}</span>`
      : `<span class="text-dim">—</span>`;

    const isFloat = r.float32 !== null && r.float32 !== undefined;
    const valToWatch = Number(isFloat ? r.float32 : (r.int16 ?? r.raw_dec));

    return `
      <tr>
        <td class="cell-mono color-modbus" style="font-weight:700">${escapeHtml(r.address)}</td>
        <td><span class="mono text-dim">${escapeHtml((r.type || 'HOLDING').toUpperCase())}</span></td>
        <td class="cell-mono cell-text-main">${escapeHtml(r.raw_dec ?? "—")}</td>
        <td class="cell-mono text-dim">${escapeHtml(r.raw_hex ?? "—")}</td>
        <td class="cell-mono cell-text-muted">${escapeHtml(r.int16 ?? "—")}</td>
        <td>${f32Html}</td>
        <td style="text-align:right">
          <button type="button" onclick="WatchListManager.addModbusPoint(${jsArg(currentInspectedKey)}, ${Number(r.address)}, ${jsArg((r.type || 'holding').toLowerCase())}, ${valToWatch}, null, null, 1, '${isFloat ? "float32" : "int16"}')" class="bham-action-btn-sm" style="color:var(--bham-modbus);font-weight:600" title="Aggiungi alla Watch List">📈 Segui</button>
        </td>
      </tr>
    `;
  }).join("");
}

function closeSlaveModal() {
  currentInspectedSlaveId = null;
  currentInspectedKey = null;
  document.getElementById("slave-modal")?.classList.add("hidden");
  const resCard = document.getElementById("quick-cmd-result");
  if (resCard) resCard.style.display = "none";
}

function handleQuickFCOptionChange() {
  const fc = parseInt(document.getElementById("quick-fc-select")?.value || "3");
  const countWrap = document.getElementById("quick-count-wrap");
  const valWrap = document.getElementById("quick-val-wrap");
  const typeWrap = document.getElementById("quick-type-wrap");

  if ([1, 2, 3, 4].includes(fc)) {
    if (countWrap) countWrap.style.display = "";
    if (valWrap) valWrap.style.display = "none";
    if (typeWrap) typeWrap.style.display = "none";
  } else if ([5, 6].includes(fc)) {
    if (countWrap) countWrap.style.display = "none";
    if (valWrap) valWrap.style.display = "";
    if (typeWrap) typeWrap.style.display = fc === 6 ? "" : "none";
  } else if ([15, 16].includes(fc)) {
    if (countWrap) countWrap.style.display = "";
    if (valWrap) valWrap.style.display = "";
    if (typeWrap) typeWrap.style.display = fc === 16 ? "" : "none";
  }
}

function parseModbusValuesInput(rawStr, dataType, fc) {
  if (!rawStr) return [];
  const isBool = fc === 5 || fc === 15 || dataType === "bool";
  const isFloat = !isBool && String(dataType).startsWith("float");
  // Tra i decimali la virgola è quella italiana: più valori si separano con spazio o «;».
  const parts = rawStr.split(isFloat ? /[\s;]+/ : /[\s,;]+/).filter(x => x !== "");
  const values = parts.map(p => {
    const low = p.toLowerCase();
    if (isBool) {
      if (["1", "true", "on", "active"].includes(low)) return true;
      return ["0", "false", "off", "inactive"].includes(low) ? false : null;
    }
    if (isFloat) return /^[-+]?(\d+([.,]\d*)?|[.,]\d+)(e[-+]?\d+)?$/.test(low) ? Number(low.replace(",", ".")) : null;
    return /^([-+]?\d+|0x[0-9a-f]+)$/.test(low) ? Number(low) : null;
  });
  // Un valore illeggibile annulla il comando: scrivere 0 al suo posto è una manovra.
  return values.includes(null) ? [] : values;
}

function renderModbusResultGrid(res, targetGridEl) {
  if (!targetGridEl) return;
  targetGridEl.innerHTML = "";
  if (!res || res.status !== "ok") {
    targetGridEl.innerHTML = `<div style="grid-column:1/-1;color:#ef4444;font-size:11.5px;padding:4px 0">❌ Errore: ${escapeHtml(res?.error || 'Nessuna risposta dal dispositivo')}</div>`;
    return;
  }

  // If write response
  if (res.written_values !== undefined || res.registers_written !== undefined) {
    const written = res.written_values ?? res.registers_written;
    targetGridEl.innerHTML = `
      <div class="bham-result-item" style="grid-column:1/-1">
        <span class="bham-result-item-lbl">SCRITTURA COMPLETATA CON SUCCESSO</span>
        <span class="bham-result-item-val mono" style="color:var(--bham-modbus)">Valori scritti: ${escapeHtml(JSON.stringify(written))}</span>
        <span class="mono" style="font-size:10.5px">${res.verified_values
          ? `Riletti dal dispositivo: ${escapeHtml(JSON.stringify(res.verified_values))}`
          : "Rilettura non disponibile: verificare sul posto."}</span>
      </div>
    `;
    return;
  }

  // If read response
  let html = "";
  if (res.coils && res.coils.length) {
    res.coils.forEach((c, idx) => {
      html += `
        <div class="bham-result-item">
          <span class="bham-result-item-lbl">COIL +${idx}</span>
          <span class="bham-result-item-val mono" style="color:${c ? '#10b981' : '#64748b'}">${c ? 'ON (1)' : 'OFF (0)'}</span>
        </div>
      `;
    });
  } else if (res.registers && res.registers.length) {
    res.registers.forEach((reg, idx) => {
      const hex = res.hex_values && res.hex_values[idx] ? res.hex_values[idx] : `0x${reg.toString(16).padStart(4, '0').toUpperCase()}`;
      const int16 = res.int16_values && res.int16_values[idx] !== undefined ? res.int16_values[idx] : (reg > 32767 ? reg - 65536 : reg);
      html += `
        <div class="bham-result-item">
          <span class="bham-result-item-lbl">REG +${idx} (UINT16)</span>
          <span class="bham-result-item-val mono">${reg}</span>
          <div style="font-size:9.5px;color:var(--bham-text-dim);margin-top:2px">${hex} | Int16: ${int16}</div>
        </div>
      `;
    });
    if (res.float32_be && res.float32_be.length) {
      res.float32_be.forEach((f, idx) => {
        const le = res.float32_le ? res.float32_le[idx] : null;
        html += `
          <div class="bham-result-item" style="border-left:2px solid #0284c7">
            <span class="bham-result-item-lbl">FLOAT32 BE (REG +${idx*2}..${idx*2+1})</span>
            <span class="bham-result-item-val mono" style="color:#0284c7">${f !== null ? f.toFixed(4) : 'NaN'}</span>
            ${le !== null ? `<div style="font-size:9.5px;color:var(--bham-text-dim);margin-top:2px">Word-Swap (LE): ${le.toFixed(4)}</div>` : ''}
          </div>
        `;
      });
    }
  }
  targetGridEl.innerHTML = html || `<div style="grid-column:1/-1;font-size:11px;color:var(--bham-text-dim)">Nessun dato restituito</div>`;
}

async function executeSlaveQuickCommand() {
  if (currentInspectedSlaveId == null) return;
  const d = findDevice("modbus", currentInspectedKey);
  if (!d) { showToast("Il dispositivo non è più nell'elenco: ripetere la scansione.", "warning"); return; }
  const target = modbusTarget(d);

  const fc = parseInt(document.getElementById("quick-fc-select")?.value || "3");
  const addr = readIntField("quick-addr-input", "Indirizzo", 0, 65535);
  if (addr === null) return;
  const count = parseInt(document.getElementById("quick-count-input")?.value || "1") || 1;
  const rawVal = document.getElementById("quick-val-input")?.value || "";
  const dataType = document.getElementById("quick-type-select")?.value || "uint16";

  const btn = document.getElementById("btn-quick-execute");
  const resCard = document.getElementById("quick-cmd-result");
  const resElapsed = document.getElementById("quick-res-elapsed");
  const resGrid = document.getElementById("quick-res-grid");

  if (btn) { btn.disabled = true; btn.textContent = "⏳ Esecuzione..."; }
  if (resCard) resCard.style.display = "block";
  if (resGrid) resGrid.innerHTML = `<div style="grid-column:1/-1;font-size:11px;color:var(--bham-text-dim)">Invio frame di comando...</div>`;

  try {
    if ([1, 2, 3, 4].includes(fc)) {
      const res = await postAPI("/tools/modbus/read", {
        ...target,
        function_code: fc,
        address: addr,
        count: count
      });
      if (resElapsed) resElapsed.textContent = `${res?.elapsed_ms ?? 0} ms`;
      renderModbusResultGrid(res, resGrid);
      if (res && res.status === "ok") {
        log(`[MODBUS] [OK] Quick Read FC0${fc} Slave #${currentInspectedSlaveId} Addr ${addr} Count ${count} (${res.elapsed_ms}ms)`);
      } else {
        log(`[MODBUS] [WARN] Quick Read FC0${fc} fallito: ${res?.error || 'Nessuna risposta'}`);
      }
    } else {
      const vals = parseModbusValuesInput(rawVal, dataType, fc);
      if (!vals.length) {
        showToast("Specificare un valore valido da forzare.", "warn");
        if (btn) { btn.disabled = false; btn.textContent = "⚡ Esegui"; }
        return;
      }
      const res = await postAPI("/tools/modbus/write", {
        ...target,
        function_code: fc,
        address: addr,
        values: vals,
        data_type: dataType
      });
      if (resElapsed) resElapsed.textContent = `${res?.elapsed_ms ?? 0} ms`;
      renderModbusResultGrid(res, resGrid);
      if (res && res.status === "ok") {
        showToast(`Scrittura Modbus completata: Slave #${currentInspectedSlaveId} Addr ${addr}`, "success");
        log(`[MODBUS] [OK] Quick Write FC${fc} Slave #${currentInspectedSlaveId} Addr ${addr} Valori=${JSON.stringify(vals)} (${res.elapsed_ms}ms)`);
      } else {
        showToast(`Errore scrittura Modbus: ${res?.error || 'Errore'}`, "error");
        log(`[MODBUS] [WARN] Quick Write FC${fc} fallito: ${res?.error || 'Errore'}`);
      }
    }
  } catch (err) {
    showToast(`Errore esecuzione comando: ${err.message}`, "error");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "⚡ Esegui"; }
  }
}

// ── BACnet Device Object Explorer Modal ───────────────────────────────────────

let currentBACnetDeviceId = null;
let currentBACnetObjects = [];

async function inspectBACnetDevice(deviceId) {
  const d = store.bacnet.find(x => x.device_id === deviceId);
  if (!d) return;

  currentBACnetDeviceId = deviceId;
  const modal = document.getElementById("bacnet-modal");
  const title = document.getElementById("bacnet-modal-title");
  const metaGrid = document.getElementById("bacnet-modal-meta");
  const searchInput = document.getElementById("bacnet-obj-search");

  if (searchInput) searchInput.value = "";
  if (title) title.textContent = `BACnet Device Explorer #${d.device_id} (${d.model_name || 'Generic Device'})`;

  if (metaGrid) {
    metaGrid.innerHTML = `
      <div><strong>Indirizzo IP/Porta:</strong> <span class="mono">${escapeHtml(d.address)}</span></div>
      <div><strong>Vendor:</strong> ${escapeHtml(d.vendor_name || 'Non specificato')} (ID: ${escapeHtml(d.vendor_id ?? '—')})</div>
      <div><strong>Modello:</strong> ${escapeHtml(d.model_name || 'Non specificato')}</div>
      <div><strong>Firmware:</strong> <span class="mono text-dim">${escapeHtml(d.firmware_revision || '—')}</span></div>
      <div><strong>Software Ver:</strong> <span class="mono text-dim">${escapeHtml(d.application_software_version || '—')}</span></div>
      <div><strong>Stato:</strong> <span class="bham-status-badge bham-status-online"><span class="bham-status-dot"></span>Online</span></div>
    `;
  }

  if (modal) modal.classList.remove("hidden");

  if (d.object_list && d.object_list.length) {
    currentBACnetObjects = d.object_list;
    renderBACnetObjectsTable(currentBACnetObjects);
  } else {
    await refreshBACnetObjects();
  }
}

async function refreshBACnetObjects() {
  if (currentBACnetDeviceId == null) return;
  const tbody = document.getElementById("bacnet-modal-objects-tbody");
  const countBadge = document.getElementById("bacnet-obj-count-badge");
  const btn = document.getElementById("btn-refresh-bacnet-objects");

  if (btn) {
    btn.textContent = "⏳ Lettura...";
    btn.disabled = true;
  }

  if (tbody) {
    tbody.innerHTML = `<tr><td colspan="5" class="text-dim" style="text-align:center;padding:14px">Interrogazione stack BACnet per elenco oggetti e present_value...</td></tr>`;
  }

  log(`[BACNET] Esplorazione oggetti per Device #${currentBACnetDeviceId}...`);

  try {
    const res = await postAPI(`/bacnet/devices/${currentBACnetDeviceId}/objects`, {});
    currentBACnetObjects = res?.objects || [];
    renderBACnetObjectsTable(currentBACnetObjects);

    if (countBadge) {
      countBadge.textContent = `${currentBACnetObjects.length} oggetti`;
    }

    if (res?.error) {
      showToast(`Elenco oggetti incompleto: ${res.error}`, "warning");
      log(`[WARN] BACnet Explorer Device #${currentBACnetDeviceId}: ${res.error}`);
    } else if (currentBACnetObjects.length) {
      log(`[OK] [DONE] BACnet Explorer: trovati ${currentBACnetObjects.length} oggetti su Device #${currentBACnetDeviceId}.`);
    } else {
      log(`[WARN] Nessun oggetto restituito da Device #${currentBACnetDeviceId}.`);
    }
  } catch (err) {
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="5" class="text-dim" style="text-align:center;padding:14px">Errore consultazione oggetti: ${escapeHtml(err.message)}</td></tr>`;
    }
  } finally {
    if (btn) {
      btn.textContent = "🔄 Rileggi Oggetti";
      btn.disabled = false;
    }
  }
}

function renderBACnetObjectsTable(objList) {
  const tbody = document.getElementById("bacnet-modal-objects-tbody");
  const countBadge = document.getElementById("bacnet-obj-count-badge");
  if (countBadge) countBadge.textContent = `${objList.length} oggetti`;
  if (!tbody) return;

  if (!objList.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="text-dim" style="text-align:center;padding:14px">Nessun oggetto trovato o corrispondente al filtro.</td></tr>`;
    return;
  }

  tbody.innerHTML = objList.map(obj => {
    let typeClass = "bham-badge-proto";
    const t = (obj.type || "").toLowerCase();
    if (t.includes("analog")) typeClass += " proto-rtu";
    else if (t.includes("binary")) typeClass += " proto-tcp";
    else typeClass += " proto-knx";

    const idStr = escapeHtml(obj.identifier || "");
    const typeStr = escapeHtml(obj.type || "");
    const inst = Number(obj.instance ?? 0);
    const nameStr = escapeHtml(obj.name || "");
    const valStr = escapeHtml(String(obj.present_value ?? "—"));
    const unitsStr = escapeHtml(obj.units || "—");

    return `
      <tr>
        <td class="cell-mono color-bacnet" style="font-weight:700">${idStr}</td>
        <td><span class="${typeClass}" style="font-size:10px">${typeStr}</span></td>
        <td class="cell-text-main" style="font-weight:600">${nameStr}</td>
        <td class="cell-mono cell-latency" style="font-weight:600">${valStr}</td>
        <td class="cell-mono cell-text-muted">${unitsStr}</td>
        <td style="text-align:center;white-space:nowrap">
          <button class="bham-action-btn-sm" style="font-size:10px;padding:2px 7px" onclick="openBACnetOverrideModal(${jsArg(obj.identifier)}, ${jsArg(obj.type)}, ${inst}, ${jsArg(obj.name)}, ${jsArg(obj.present_value ?? "—")})" title="Forza o rilascia valore">
            ⚡ Override
          </button>
          <button class="bham-action-btn-sm" style="font-size:10px;padding:2px 7px;color:var(--bham-bacnet);font-weight:600;margin-left:4px" onclick="WatchListManager.addBACnetPoint(currentBACnetDeviceId, ${jsArg(obj.type)}, ${inst}, ${jsArg(obj.present_value ?? "—")}, ${jsArg(obj.name)}, ${jsArg(obj.units)})" title="Aggiungi alla Watch List">
            📈 Segui
          </button>
        </td>
      </tr>
    `;
  }).join("");
}

function filterBACnetObjects(query) {
  const q = query.trim().toLowerCase();
  if (!q) {
    renderBACnetObjectsTable(currentBACnetObjects);
    return;
  }
  const filtered = currentBACnetObjects.filter(o => {
    const hay = `${o.identifier} ${o.type} ${o.name} ${o.present_value} ${o.units}`.toLowerCase();
    return hay.includes(q);
  });
  renderBACnetObjectsTable(filtered);
}

function closeBACnetModal() {
  currentBACnetDeviceId = null;
  document.getElementById("bacnet-modal")?.classList.add("hidden");
}

// ── BACnet Point Commander (Override & Relinquish) ────────────────────────────

let currentBACnetOverrideTarget = null;

function openBACnetOverrideModal(identifier, objType, instance, name, currentVal) {
  let type = objType;
  let inst = instance;
  if (!type && identifier.includes(":")) {
    const parts = identifier.split(":");
    type = parts[0];
    inst = parseInt(parts[1]) || 0;
  }
  currentBACnetOverrideTarget = {
    deviceId: currentBACnetDeviceId,
    identifier,
    type,
    instance: inst,
    name,
    currentVal
  };
  const targetLbl = document.getElementById("ov-target-label");
  const curValEl = document.getElementById("ov-current-val");
  const inputEl = document.getElementById("ov-new-value-input");
  const prioEl = document.getElementById("ov-priority-select");
  const statusEl = document.getElementById("ov-status-msg");

  if (targetLbl) targetLbl.textContent = `${identifier} — ${name || 'Oggetto'}`;
  if (curValEl) curValEl.textContent = `Valore attuale: ${currentVal !== undefined ? currentVal : '—'}`;
  if (inputEl) inputEl.value = (currentVal !== undefined && currentVal !== '—') ? currentVal : '';
  if (prioEl) prioEl.value = "8";
  if (statusEl) { statusEl.style.display = "none"; statusEl.innerHTML = ""; }

  const modal = document.getElementById("bacnet-override-modal");
  if (modal) modal.classList.remove("hidden");
}

function closeBACnetOverrideModal() {
  const modal = document.getElementById("bacnet-override-modal");
  if (modal) modal.classList.add("hidden");
  currentBACnetOverrideTarget = null;
}

async function executeBACnetOverride() {
  if (!currentBACnetOverrideTarget) return;
  const inputEl = document.getElementById("ov-new-value-input");
  const prioEl = document.getElementById("ov-priority-select");
  const statusEl = document.getElementById("ov-status-msg");
  const rawVal = inputEl ? inputEl.value.trim() : "";
  const priority = parseInt(prioEl ? prioEl.value : "8") || 8;

  if (rawVal === "") {
    showToast("Specificare un valore da forzare.", "warn");
    return;
  }

  let parsedVal = rawVal;
  if (!isNaN(Number(rawVal))) {
    parsedVal = Number(rawVal);
  } else if (rawVal.toLowerCase() === "true" || rawVal.toLowerCase() === "active") {
    parsedVal = true;
  } else if (rawVal.toLowerCase() === "false" || rawVal.toLowerCase() === "inactive") {
    parsedVal = false;
  }

  const payload = {
    device_id: currentBACnetOverrideTarget.deviceId,
    object_type: currentBACnetOverrideTarget.type,
    instance: currentBACnetOverrideTarget.instance,
    value: parsedVal,
    priority: priority,
    relinquish: false
  };

  try {
    const res = await postAPI("/tools/bacnet/write", payload);
    if (res && res.status === "ok") {
      showToast(`Valore forzato con successo: ${currentBACnetOverrideTarget.identifier} = ${res.written_value} (Prio ${res.priority})`, "success");
      log(`[BACNET] [OK] Override impostato su Dev ${res.device_id} ${res.object_type}:${res.instance} = ${res.written_value} [Prio ${res.priority}] (${res.elapsed_ms}ms)`);
      closeBACnetOverrideModal();
      await refreshBACnetObjects();
    } else {
      const err = res?.error || "Errore sconosciuto";
      if (statusEl) {
        statusEl.className = "bham-toast bham-toast-error";
        statusEl.style.display = "block";
        statusEl.textContent = `Errore forzatura: ${err}`;
      }
      showToast(`Errore forzatura BACnet: ${err}`, "error");
    }
  } catch (e) {
    showToast(`Errore override: ${e.message}`, "error");
  }
}

async function executeBACnetRelinquish() {
  if (!currentBACnetOverrideTarget) return;
  const prioEl = document.getElementById("ov-priority-select");
  const statusEl = document.getElementById("ov-status-msg");
  const priority = parseInt(prioEl ? prioEl.value : "8") || 8;

  const payload = {
    device_id: currentBACnetOverrideTarget.deviceId,
    object_type: currentBACnetOverrideTarget.type,
    instance: currentBACnetOverrideTarget.instance,
    priority: priority
  };

  try {
    const res = await postAPI("/tools/bacnet/relinquish", payload);
    if (res && res.status === "ok") {
      showToast(`Forzatura rilasciata su ${currentBACnetOverrideTarget.identifier} (Prio ${res.priority})`, "success");
      log(`[BACNET] [OK] Relinquish eseguito su Dev ${res.device_id} ${res.object_type}:${res.instance} [Prio ${res.priority}] (${res.elapsed_ms}ms)`);
      closeBACnetOverrideModal();
      await refreshBACnetObjects();
    } else {
      const err = res?.error || "Errore sconosciuto";
      if (statusEl) {
        statusEl.className = "bham-toast bham-toast-error";
        statusEl.style.display = "block";
        statusEl.textContent = `Errore rilascio: ${err}`;
      }
      showToast(`Errore rilascio: ${err}`, "error");
    }
  } catch (e) {
    showToast(`Errore rilascio: ${e.message}`, "error");
  }
}

// ── Unified Field Tools ("Banco Prova & Override") Modal ──────────────────────

function openToolsModal(tab = "modbus") {
  const modal = document.getElementById("tools-modal");
  if (!modal) return;
  const portInput = document.getElementById("tool-modbus-port");
  if (portInput && store.config?.serial_port) {
    portInput.value = store.config.serial_port;
  }
  switchToolTab(tab);
  modal.classList.remove("hidden");
}

function closeToolsModal() {
  document.getElementById("tools-modal")?.classList.add("hidden");
}

function switchToolTab(tab) {
  const btnMb = document.getElementById("btn-tool-tab-modbus");
  const btnBn = document.getElementById("btn-tool-tab-bacnet");
  const btnBench = document.getElementById("btn-tool-tab-benchmark");
  const panMb = document.getElementById("panel-tool-modbus");
  const panBn = document.getElementById("panel-tool-bacnet");
  const panBench = document.getElementById("panel-tool-benchmark");

  btnMb?.classList.remove("active");
  btnBn?.classList.remove("active");
  btnBench?.classList.remove("active");
  panMb?.classList.add("hidden");
  panBn?.classList.add("hidden");
  panBench?.classList.add("hidden");

  if (tab === "bacnet") {
    btnBn?.classList.add("active");
    panBn?.classList.remove("hidden");
  } else if (tab === "benchmark") {
    btnBench?.classList.add("active");
    panBench?.classList.remove("hidden");
    const portInp = document.getElementById("bench-port");
    if (portInp && store.config?.serial_port) {
      portInp.value = store.config.serial_port;
    }
  } else {
    btnMb?.classList.add("active");
    panMb?.classList.remove("hidden");
  }
}

function handleToolModbusProtoChange() {
  const proto = document.getElementById("tool-modbus-proto")?.value || "rtu";
  const portWrap = document.getElementById("tool-modbus-port-wrap");
  const ipWrap = document.getElementById("tool-modbus-ip-wrap");
  if (proto === "tcp") {
    if (portWrap) portWrap.style.display = "none";
    if (ipWrap) ipWrap.style.display = "";
  } else {
    if (portWrap) portWrap.style.display = "";
    if (ipWrap) ipWrap.style.display = "none";
  }
}

function handleToolModbusFCOptionChange() {
  const fc = parseInt(document.getElementById("tool-modbus-fc")?.value || "3");
  const countWrap = document.getElementById("tool-modbus-count-wrap");
  const valWrap = document.getElementById("tool-modbus-val-wrap");
  const typeWrap = document.getElementById("tool-modbus-type-wrap");

  if ([1, 2, 3, 4].includes(fc)) {
    if (countWrap) countWrap.style.display = "";
    if (valWrap) valWrap.style.display = "none";
    if (typeWrap) typeWrap.style.display = "none";
  } else if ([5, 6].includes(fc)) {
    if (countWrap) countWrap.style.display = "none";
    if (valWrap) valWrap.style.display = "";
    if (typeWrap) typeWrap.style.display = fc === 6 ? "" : "none";
  } else if ([15, 16].includes(fc)) {
    if (countWrap) countWrap.style.display = "";
    if (valWrap) valWrap.style.display = "";
    if (typeWrap) typeWrap.style.display = fc === 16 ? "" : "none";
  }
}

async function executeToolModbusCommand() {
  const proto = document.getElementById("tool-modbus-proto")?.value || "rtu";
  const port = document.getElementById("tool-modbus-port")?.value || "/dev/ttyUSB0";
  const ip = document.getElementById("tool-modbus-ip")?.value.trim() || "";
  const slaveId = readIntField("tool-modbus-slave", "Slave ID", 0, 255);
  const fc = parseInt(document.getElementById("tool-modbus-fc")?.value || "3");
  const addr = readIntField("tool-modbus-addr", "Indirizzo", 0, 65535);
  if (slaveId === null || addr === null) return;
  const count = parseInt(document.getElementById("tool-modbus-count")?.value || "1") || 1;
  const rawVal = document.getElementById("tool-modbus-val")?.value || "";
  const dataType = document.getElementById("tool-modbus-datatype")?.value || "uint16";

  const resCard = document.getElementById("tool-modbus-result");
  const resElapsed = document.getElementById("tool-modbus-elapsed");
  const resGrid = document.getElementById("tool-modbus-res-grid");

  if (resCard) resCard.style.display = "block";
  if (resGrid) resGrid.innerHTML = `<div style="grid-column:1/-1;font-size:11px;color:var(--bham-text-dim)">Invio comando Modbus in corso...</div>`;

  try {
    if ([1, 2, 3, 4].includes(fc)) {
      const res = await postAPI("/tools/modbus/read", {
        protocol: proto,
        port: port,
        baudrate: store.config?.serial_baudrate || 9600,
        parity: store.config?.serial_parity || "N",
        ip: ip || undefined,
        slave_id: slaveId,
        function_code: fc,
        address: addr,
        count: count
      });
      if (resElapsed) resElapsed.textContent = `${res?.elapsed_ms ?? 0} ms`;
      renderModbusResultGrid(res, resGrid);
      if (res && res.status === "ok") {
        log(`[MODBUS] [OK] Field Tool: Read FC0${fc} Slave #${slaveId} Addr ${addr} Count ${count} (${res.elapsed_ms}ms)`);
      } else {
        log(`[MODBUS] [WARN] Field Tool: Read fallito: ${res?.error || 'Nessuna risposta'}`);
      }
    } else {
      const vals = parseModbusValuesInput(rawVal, dataType, fc);
      if (!vals.length) {
        showToast("Specificare un valore valido da forzare.", "warn");
        return;
      }
      const res = await postAPI("/tools/modbus/write", {
        protocol: proto,
        port: port,
        baudrate: store.config?.serial_baudrate || 9600,
        parity: store.config?.serial_parity || "N",
        ip: ip || undefined,
        slave_id: slaveId,
        function_code: fc,
        address: addr,
        values: vals,
        data_type: dataType
      });
      if (resElapsed) resElapsed.textContent = `${res?.elapsed_ms ?? 0} ms`;
      renderModbusResultGrid(res, resGrid);
      if (res && res.status === "ok") {
        showToast(`Comando Modbus eseguito con successo su Slave #${slaveId} Addr ${addr}`, "success");
        log(`[MODBUS] [OK] Field Tool: Write FC${fc} Slave #${slaveId} Addr ${addr} Valori=${JSON.stringify(vals)} (${res.elapsed_ms}ms)`);
      } else {
        showToast(`Errore Modbus: ${res?.error || 'Errore'}`, "error");
        log(`[MODBUS] [WARN] Field Tool: Write fallito: ${res?.error || 'Errore'}`);
      }
    }
  } catch (e) {
    showToast(`Errore esecuzione: ${e.message}`, "error");
  }
}

async function executeToolBACnetOverride() {
  const devId = readIntField("tool-bacnet-devid", "Device ID", 0, 4194302);
  const objType = document.getElementById("tool-bacnet-objtype")?.value || "analogOutput";
  const instance = readIntField("tool-bacnet-instance", "Istanza", 0, 4194302);
  if (devId === null || instance === null) return;
  const rawVal = document.getElementById("tool-bacnet-val")?.value || "";
  const priority = parseInt(document.getElementById("tool-bacnet-priority")?.value || "8") || 8;

  const resCard = document.getElementById("tool-bacnet-result");
  const resElapsed = document.getElementById("tool-bacnet-elapsed");
  const resMsg = document.getElementById("tool-bacnet-res-msg");

  if (rawVal === "") {
    showToast("Specificare un valore da forzare.", "warn");
    return;
  }

  let parsedVal = rawVal;
  if (!isNaN(Number(rawVal))) {
    parsedVal = Number(rawVal);
  } else if (rawVal.toLowerCase() === "true" || rawVal.toLowerCase() === "active") {
    parsedVal = true;
  } else if (rawVal.toLowerCase() === "false" || rawVal.toLowerCase() === "inactive") {
    parsedVal = false;
  }

  if (resCard) resCard.style.display = "block";
  if (resMsg) resMsg.textContent = "Invio override BACnet in corso...";

  try {
    const res = await postAPI("/tools/bacnet/write", {
      device_id: devId,
      object_type: objType,
      instance: instance,
      value: parsedVal,
      priority: priority,
      relinquish: false
    });
    if (resElapsed) resElapsed.textContent = `${res?.elapsed_ms ?? 0} ms`;
    if (res && res.status === "ok") {
      if (resMsg) resMsg.innerHTML = `<span style="color:#10b981;font-weight:600">✅ Override riuscito:</span> Device #${res.device_id} ${escapeHtml(res.object_type)}:${escapeHtml(res.instance)} impostato a <strong class="mono">${escapeHtml(res.written_value)}</strong> a Priorità ${res.priority}.`;
      showToast(`Override BACnet riuscito: Dev #${devId} ${objType}:${instance} = ${res.written_value}`, "success");
      log(`[BACNET] [OK] Field Tool: Override su Dev #${devId} ${objType}:${instance} = ${res.written_value} (Prio ${res.priority}) in ${res.elapsed_ms}ms`);
    } else {
      if (resMsg) resMsg.innerHTML = `<span style="color:#ef4444;font-weight:600">❌ Errore override:</span> ${escapeHtml(res?.error || 'Nessuna risposta dal dispositivo BACnet')}`;
      showToast(`Errore override BACnet: ${res?.error}`, "error");
    }
  } catch (err) {
    showToast(`Errore: ${err.message}`, "error");
  }
}

async function executeToolBACnetRelinquish() {
  const devId = readIntField("tool-bacnet-devid", "Device ID", 0, 4194302);
  const objType = document.getElementById("tool-bacnet-objtype")?.value || "analogOutput";
  const instance = readIntField("tool-bacnet-instance", "Istanza", 0, 4194302);
  if (devId === null || instance === null) return;
  const priority = parseInt(document.getElementById("tool-bacnet-priority")?.value || "8") || 8;

  const resCard = document.getElementById("tool-bacnet-result");
  const resElapsed = document.getElementById("tool-bacnet-elapsed");
  const resMsg = document.getElementById("tool-bacnet-res-msg");

  if (resCard) resCard.style.display = "block";
  if (resMsg) resMsg.textContent = "Invio rilascio BACnet (relinquish) in corso...";

  try {
    const res = await postAPI("/tools/bacnet/relinquish", {
      device_id: devId,
      object_type: objType,
      instance: instance,
      priority: priority
    });
    if (resElapsed) resElapsed.textContent = `${res?.elapsed_ms ?? 0} ms`;
    if (res && res.status === "ok") {
      if (resMsg) resMsg.innerHTML = `<span style="color:#10b981;font-weight:600">✅ Rilascio riuscito:</span> Device #${res.device_id} ${escapeHtml(res.object_type)}:${escapeHtml(res.instance)} rilasciato a Priorità ${res.priority}.`;
      showToast(`Rilascio BACnet riuscito: Dev #${devId} ${objType}:${instance} [Prio ${res.priority}]`, "success");
      log(`[BACNET] [OK] Field Tool: Relinquish su Dev #${devId} ${objType}:${instance} (Prio ${res.priority}) in ${res.elapsed_ms}ms`);
    } else {
      if (resMsg) resMsg.innerHTML = `<span style="color:#ef4444;font-weight:600">❌ Errore rilascio:</span> ${escapeHtml(res?.error || 'Nessuna risposta dal dispositivo BACnet')}`;
      showToast(`Errore rilascio BACnet: ${res?.error}`, "error");
    }
  } catch (err) {
    showToast(`Errore: ${err.message}`, "error");
  }
}

// ── Bus Stress Test & Latency Benchmark ───────────────────────────────────────

function handleBenchProtoChange() {
  const proto = document.getElementById("bench-proto")?.value || "rtu";
  const portWrap = document.getElementById("bench-port-wrap");
  const ipWrap = document.getElementById("bench-ip-wrap");
  if (proto === "tcp") {
    if (portWrap) portWrap.style.display = "none";
    if (ipWrap) ipWrap.style.display = "";
  } else {
    if (portWrap) portWrap.style.display = "";
    if (ipWrap) ipWrap.style.display = "none";
  }
}

async function executeBusBenchmark() {
  const btn = document.getElementById("btn-run-benchmark");
  const proto = document.getElementById("bench-proto")?.value || "rtu";
  const port = document.getElementById("bench-port")?.value || (store.config?.serial_port || "/dev/ttyUSB0");
  const ip = document.getElementById("bench-ip")?.value || "";
  const slaveId = parseInt(document.getElementById("bench-slave")?.value || "1") || 1;
  const iterations = parseInt(document.getElementById("bench-iterations")?.value || "25") || 25;

  if (proto === "tcp" && !ip) {
    showToast("Inserisci un indirizzo IP host per il test Modbus TCP", "warning");
    return;
  }

  const origTxt = btn ? btn.textContent : "⚡ Avvia Stress Test Linea";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ Stress Test in corso...";
  }

  try {
    const payload = {
      protocol: proto,
      port: port,
      baudrate: store.config?.serial_baudrate || 9600,
      parity: store.config?.serial_parity || "N",
      ip: ip,
      slave_id: slaveId,
      iterations: iterations
    };
    const res = await postAPI("/tools/modbus/benchmark", payload);
    if (!res || res.status === "error") return; // già segnalato da postAPI
    const notRun = res.rating === "NOT_EXECUTED";
    const box = document.getElementById("bench-results-box");
    if (box) box.style.display = "block";

    // Rating badge
    const badge = document.getElementById("bench-rating-badge");
    const rLabel = res.rating_label || res.rating || "BUONO";
    const rKey = (res.rating || "").toLowerCase();
    if (badge) {
      badge.className = "bham-rating-badge";
      if (rKey.includes("excellent") || rKey.includes("eccellente")) badge.classList.add("bham-rating-excellent");
      else if (rKey.includes("good") || rKey.includes("buono")) badge.classList.add("bham-rating-good");
      else if (rKey.includes("degraded") || rKey.includes("degradato")) badge.classList.add("bham-rating-degraded");
      else badge.classList.add("bham-rating-critical");
      badge.textContent = rLabel.toUpperCase();
    }

    // Boxes
    const ferPct = res.packet_error_rate_pct !== undefined ? res.packet_error_rate_pct : (res.fer_percent ?? 0.0);
    const failFrames = res.fail_count !== undefined ? res.fail_count : (res.failed_frames ?? 0);
    const totFrames = res.iterations !== undefined ? res.iterations : (res.total_frames ?? 0);
    const ferEl = document.getElementById("bench-fer-val");
    if (ferEl) ferEl.textContent = notRun ? "—" : `${ferPct.toFixed(1)}% (${failFrames}/${totFrames})`;

    const avgEl = document.getElementById("bench-avg-val");
    if (avgEl) avgEl.textContent = notRun ? "—" : `${(res.avg_latency_ms ?? 0).toFixed(1)} ms`;

    const minmaxEl = document.getElementById("bench-minmax-val");
    if (minmaxEl) minmaxEl.textContent = notRun ? "—" : `${(res.min_latency_ms ?? 0).toFixed(1)} / ${(res.max_latency_ms ?? 0).toFixed(1)} ms`;

    const jitEl = document.getElementById("bench-jitter-val");
    if (jitEl) jitEl.textContent = notRun ? "—" : `±${(res.jitter_ms ?? 0).toFixed(2)} ms`;

    const diagEl = document.getElementById("bench-diagnosis-text");
    if (diagEl) diagEl.textContent = res.diagnosis || "Test completato.";

    // Histogram
    const chart = document.getElementById("bench-latency-chart");
    const latList = res.latencies || res.latencies_ms || [];
    if (chart) chart.innerHTML = "";
    if (chart && latList.length) {
      const maxLat = Math.max(...latList, 50);
      chart.innerHTML = latList.map((lat, idx) => {
        const heightPct = Math.max(8, Math.min(100, Math.round((lat / maxLat) * 100)));
        let barColor = "var(--bham-modbus)";
        if (lat <= 0) barColor = "#ef4444";
        else if (lat > 150) barColor = "#ea580c";
        else if (lat > 70) barColor = "#f59e0b";
        return `<div class="bham-latency-bar" style="height:${heightPct}%;background:${barColor}" title="Frame #${idx+1}: ${lat.toFixed(1)} ms"></div>`;
      }).join("");
    }

    if (notRun) {
      showToast(`Stress test non eseguito: ${res.diagnosis || res.error || "linea non disponibile"}`, "warning");
      return;
    }
    if (ferPct === 0) {
      if (window.BhamAudio) BhamAudio.playScanComplete();
    } else {
      if (window.BhamAudio) BhamAudio.playWarning();
    }

    const isGood = rKey.includes("excellent") || rKey.includes("eccellente") || rKey.includes("good") || rKey.includes("buono");
    showToast(`Stress test completato: Bus ${rLabel.toUpperCase()}`, isGood ? "success" : "warning");
  } catch (e) {
    showToast(`Errore stress test: ${e.message}`, "error");
    if (window.BhamAudio) BhamAudio.playWarning();
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = origTxt;
    }
  }
}

// ── Unified Settings Modal (Centro Impostazioni) ───────────────────────────────

function openSettingsModal(defaultTab = "hw") {
  document.getElementById("settings-overlay")?.classList.remove("hidden");
  switchSettingsTab(defaultTab);
  scanSerialPorts();
  scanNetworkIfaces();
  const curPort = document.getElementById("setup-port")?.value || "ttyUSB0";
  const quickPortEl = document.getElementById("rtu-quick-port");
  if (quickPortEl) quickPortEl.textContent = curPort;
}

function closeSettingsModal() {
  document.getElementById("settings-overlay")?.classList.add("hidden");
}

function switchSettingsTab(tabName) {
  const tabs = ["hw", "scan", "appearance", "sessions", "maps", "security", "diagnostics"];
  tabs.forEach(t => {
    const btn = document.getElementById(`tab-btn-${t}`);
    const panel = document.getElementById(`panel-settings-${t}`);
    if (t === tabName) {
      btn?.classList.add("active");
      panel?.classList.remove("hidden");
    } else {
      btn?.classList.remove("active");
      panel?.classList.add("hidden");
    }
  });

  if (tabName === "sessions") {
    refreshSavedSessionsList();
  } else if (tabName === "maps") {
    refreshMapsStatus();
  } else if (tabName === "diagnostics") {
    loadSystemDiagnosticsUI();
    loadCompanionsUI();
  } else if (tabName === "security") {
    loadIntegrationsUI();
  }
}

async function loadSystemDiagnosticsUI() {
  const container = document.getElementById("diagnostics-content-area");
  if (!container) return;
  container.innerHTML = '<div style="color:var(--bham-text-muted)">Interrogazione requisiti di sistema e diagnostica in corso...</div>';

  try {
    const res = await fetch("/api/v1/system/diagnostics");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    const isWin = data.os === "windows";
    let npcapSection = "";
    if (!isWin) {
      const capColor = data.has_packet_capture ? "var(--bham-green)" : "var(--bham-warning)";
      const capLabel = data.has_packet_capture ? "✅ Operativo (CAP_NET_RAW / root)" : "⚠️ Privilegi mancanti (usa sudo setcap)";
      npcapSection = `
        <div style="padding:8px 10px;background:rgba(255,255,255,0.03);border:1px solid var(--bham-border);border-radius:4px;margin-bottom:8px">
          <strong>Cattura Pacchetti Linux:</strong> <span style="color:${capColor}">${capLabel}</span>
        </div>
      `;
    }

    let warningsHtml = "";
    if (data.missing_requirements && data.missing_requirements.length > 0) {
      warningsHtml = `
        <div style="margin-top:10px;padding:8px 10px;background:rgba(231,76,60,0.1);border:1px solid rgba(231,76,60,0.3);border-radius:4px">
          <strong style="color:var(--bham-danger)">Requisiti o Driver Mancanti:</strong>
          <ul style="margin:4px 0 0 16px;padding:0">
            ${data.missing_requirements.map(m => `<li>${escapeHtml(m)}</li>`).join("")}
          </ul>
        </div>
      `;
    }

    let recsHtml = "";
    if (data.recommendations && data.recommendations.length > 0) {
      recsHtml = `
        <div style="margin-top:8px;padding:8px 10px;background:rgba(52,152,219,0.1);border:1px solid rgba(52,152,219,0.3);border-radius:4px">
          <strong style="color:var(--bham-bacnet)">Azioni Correttive Consigliate:</strong>
          <ul style="margin:4px 0 0 16px;padding:0">
            ${data.recommendations.map(r => `<li>${escapeHtml(r)}</li>`).join("")}
          </ul>
        </div>
      `;
    }

    container.innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(auto-fit, minmax(220px, 1fr));gap:10px;margin-bottom:12px">
        <div style="padding:8px 10px;background:var(--bham-bg-surface);border:1px solid var(--bham-border);border-radius:4px">
          <div style="font-size:10.5px;color:var(--bham-text-muted);text-transform:uppercase">Sistema Operativo</div>
          <div style="font-weight:700;font-size:13px;color:var(--bham-text-main);margin-top:2px">${escapeHtml(data.os_name)} (${escapeHtml(data.arch)})</div>
          <div style="font-size:10.5px;color:var(--bham-text-dim)">Release: ${escapeHtml(data.os_release)}</div>
          <div style="margin-top:4px"><span class="bham-badge ${data.is_admin_or_root ? 'badge-safe' : ''}">${data.is_admin_or_root ? 'Privilegi Elevati (Admin/Root)' : 'Privilegi Standard'}</span></div>
        </div>
        <div style="padding:8px 10px;background:var(--bham-bg-surface);border:1px solid var(--bham-border);border-radius:4px">
          <div style="font-size:10.5px;color:var(--bham-text-muted);text-transform:uppercase">Runtime Python</div>
          <div style="font-weight:700;font-size:13px;color:var(--bham-text-main);margin-top:2px">Python ${escapeHtml(data.python.version)}</div>
          <div style="font-size:10.5px;color:var(--bham-text-dim)">Ambiente Virtuale: ${data.python.is_venv ? '✅ Attivo (.venv)' : '⚠️ Globale'}</div>
          <div style="font-size:10px;color:var(--bham-text-muted);word-break:break-all;margin-top:2px">${escapeHtml(data.python.executable)}</div>
        </div>
        <div style="padding:8px 10px;background:var(--bham-bg-surface);border:1px solid var(--bham-border);border-radius:4px">
          <div style="font-size:10.5px;color:var(--bham-text-muted);text-transform:uppercase">Hardware &amp; Reti</div>
          <div style="font-weight:700;font-size:13px;color:var(--bham-text-main);margin-top:2px">${data.serial_ports_count} Porte Seriali, ${data.network_interfaces_count} NIC</div>
          <div style="font-size:10.5px;color:var(--bham-text-dim)">Accesso Seriale RS485: ${data.has_serial_access ? '✅ Consentito' : '❌ Limitato'}</div>
          <div style="font-size:10.5px;color:var(--bham-text-dim)">Wireshark / TShark: ${data.tshark_available ? '✅ Disponibile' : 'Non rilevato'}</div>
        </div>
      </div>
      ${npcapSection}
      ${warningsHtml}
      ${recsHtml}
    `;
  } catch (err) {
    container.innerHTML = `<div style="color:var(--bham-danger)">Errore nel caricamento della diagnostica: ${escapeHtml(err.message)}</div>`;
  }
}

/** Componenti esterni: stato e pulsanti. Con `updates` cerca anche versioni nuove. */
async function loadCompanionsUI(updates = false) {
  const box = document.getElementById("companions-content");
  if (!box) return;
  clearTimeout(loadCompanionsUI.timer);
  const res = await fetch(`${API}/system/companions${updates ? "?updates=true" : ""}`).catch(() => null);
  if (!res?.ok) {
    box.textContent = "Stato dei componenti non disponibile.";
    return;
  }
  const items = await res.json();
  box.innerHTML = items.length ? renderCompanions(items) : "Nessun componente da installare su questo sistema.";
  if (items.some(c => c.job.state === "running")) loadCompanionsUI.timer = setTimeout(loadCompanionsUI, 2000);
}

function renderCompanions(items) {
  return items.map(c => {
    const running = c.job.state === "running";
    const icon = running ? "⏳" : c.ok ? "✅" : c.ok === null ? "❔" : c.required ? "⚠️" : "➖";
    const note = c.job.message || (c.update ? `Disponibile la versione ${c.update}.` : c.detail);
    const button = running || (c.ok !== false && !c.update) ? "" :
      `<button type="button" onclick="installCompanion(${jsArg(c.id)}, ${jsArg(c.name)}, ${c.interactive})" class="bham-btn-action bham-btn-rtu" style="width:auto;height:28px;padding:0 12px;font-size:11px">${escapeHtml(c.update ? "Aggiorna" : c.action)}</button>`;
    return `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 0;border-bottom:1px solid var(--bham-border)">
        <div>
          <strong>${icon} ${escapeHtml(c.name)}</strong> <span class="mono">${escapeHtml(c.version)}</span>
          <div style="font-size:11px;color:var(--bham-text-muted)">${escapeHtml(c.purpose)}. ${escapeHtml(note)}</div>
        </div>
        ${button}
      </div>`;
  }).join("");
}

async function installCompanion(id, name, interactive) {
  const how = interactive ? "Le finestre dell'installer vanno confermate" : "La richiesta di Windows va confermata";
  if (!confirm(`Procedere con ${name}? ${how} sul PC che esegue BHAM.`)) return;
  await postAPI(`/system/companions/${encodeURIComponent(id)}/install`, {});
  loadCompanionsUI();
}

async function loadIntegrationsUI() {
  const res = await fetch(`${API}/system/integrations`).catch(() => null);
  if (!res?.ok) return;
  const cfg = await res.json();
  document.getElementById("integration-enabled").checked = cfg.enabled;
  document.getElementById("integration-origins").value = cfg.origins.join("\n");
}

async function saveIntegrations() {
  const enabled = document.getElementById("integration-enabled").checked;
  const origins = document.getElementById("integration-origins").value.split(/[\s,]+/).filter(Boolean);
  if (enabled && origins.includes("*") &&
      !confirm("Con * qualunque sito aperto nel browser di questo PC potrà leggere i dati e comandare gli impianti. Confermi?")) return;
  const res = await fetch(`${API}/system/integrations`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled, origins }),
  }).catch(() => null);
  const data = await res?.json().catch(() => null);
  if (!res?.ok) {
    showToast(typeof data?.detail === "string" ? data.detail : "Impostazione non salvata", "error", 6000);
    return;
  }
  showToast(enabled ? `Modalità Integrazione attiva: ${data.origins.join(", ")}` : "Modalità Integrazione disattivata", enabled ? "warning" : "success");
  loadIntegrationsUI();
}

/** Interroga separatamente ogni scheda che risponde per l'IP. */
async function probeCards(ip) {
  const started = await postAPI("/scan/ip/cards", { ip });
  if (!started?.session_id) return;
  showToast(`Interrogo le schede che rispondono per ${ip}…`, "info");
  await waitForSession(started.session_id, 30000);
  const session = await fetch(`${API}/sessions/${started.session_id}`).then(r => r.json()).catch(() => null);
  if (session?.error_message) showToast(session.error_message, "error", 8000);
  else showToast(`${ip}: ${session?.found_devices ?? 0} schede hanno risposto`, "success");
  if (!document.getElementById("modal-device-lens")?.classList.contains("hidden")) openDeviceLens(ip);
}

function saveScanParameters() {
  const slow = parseFloat(document.getElementById("cfg-rtu-slow")?.value) || 0.50;
  const fast = parseFloat(document.getElementById("cfg-rtu-fast")?.value) || 0.12;
  const spy = document.getElementById("cfg-spy-ids")?.value.trim() || "1, 2, 10";
  const knxTimeout = parseFloat(document.getElementById("cfg-knx-timeout")?.value) || 3.5;
  const knxMulti = document.getElementById("cfg-knx-multi")?.value.trim() || "224.0.23.12";
  const arpDur = parseFloat(document.getElementById("cfg-arp-dur")?.value) || 30;
  const tcpPort = document.getElementById("cfg-modbus-tcp-port")?.value.trim() || "502";
  const tcpHosts = document.getElementById("cfg-tcp-hosts")?.value.trim() || "";
  const bacnetPort = document.getElementById("cfg-bacnet-port")?.value.trim() || "BAC0";
  const bacnetIface = document.getElementById("cfg-bacnet-iface")?.value.trim() || "eth0";
  const knxPort = document.getElementById("cfg-knx-port")?.value.trim() || "3671";
  const knxIface = document.getElementById("cfg-knx-iface")?.value.trim() || "eth0";
  const rtuRange = document.getElementById("cfg-rtu-id-range")?.value.trim() || "1 - 32";
  const rtuTimeout = parseInt(document.getElementById("cfg-rtu-timeout")?.value, 10) || 400;
  const ipSubnet = document.getElementById("cfg-ipscan-subnet")?.value.trim() || "192.168.1.0/24";
  const ipPorts = document.getElementById("cfg-ipscan-ports")?.value.trim() || "502,47808,3671,80,443";
  const ipConcurrency = parseInt(document.getElementById("cfg-ipscan-concurrency")?.value, 10) || 50;

  localStorage.setItem("bham-scan-params", JSON.stringify({
    slow, fast, spy, knxTimeout, knxMulti, arpDur, tcpPort, tcpHosts,
    bacnetPort, bacnetIface, knxPort, knxIface, rtuRange, rtuTimeout,
    ipSubnet, ipPorts, ipConcurrency
  }));

  // Sync to sidebar protocol cards
  if (rtuRange) setRtuRangePreset(rtuRange);
  if (rtuTimeout) setRtuTimeoutPreset(rtuTimeout);
  if (tcpPort) setTcpPortPreset(tcpPort);
  if (tcpHosts) setTcpHostPreset(tcpHosts);
  if (bacnetPort) setBacnetPortPreset(bacnetPort);
  if (knxPort) setKnxPortPreset(knxPort);
  if (ipSubnet) setIpScannerSubnetPreset(ipSubnet);
  if (ipPorts) setIpScannerPortsPreset(ipPorts);
  if (ipConcurrency) setIpScannerConcurrencyPreset(ipConcurrency);

  showToast("Parametri protocolli salvati e applicati!", "success");
  log(`[OK] Parametri di scansione aggiornati: RTU range=${rtuRange}, timeout=${rtuTimeout}ms, TCP=${tcpPort}, BACnet=${bacnetPort}, KNX=${knxPort}`);
  closeSettingsModal();
}

// ── Hardware & Network Scans in Settings ───────────────────────────────────────

async function scanSerialPorts() {
  const el = document.getElementById("serial-scan-result");
  if (!el) return;
  el.textContent = "Scansione porte seriali in corso...";
  try {
    const res = await fetch(`${API}/setup/serial-ports`).then(r => r.json());
    if (!res.length) {
      el.textContent = "Nessun dispositivo RS485 rilevato.";
      return;
    }
    el.innerHTML = res.map(p => `
      <button type="button" onclick="document.getElementById('setup-port').value='${p.port}'"
        style="margin:2px;padding:3px 8px;border-radius:var(--bham-radius-sm);background:var(--bham-bg-surface);color:var(--bham-modbus);border:1px solid var(--bham-border);cursor:pointer;font-family:var(--font-mono, monospace);font-size:11px;font-weight:600">
        ${p.port} ${p.rs485_likely ? '[RS485]' : ''}
      </button>
    `).join("");
    const likely = res.find(p => p.rs485_likely);
    if (likely) document.getElementById("setup-port").value = likely.port;
  } catch (e) {
    el.textContent = "Errore scansione seriale: " + e.message;
  }
}

let _ifaceMap = {};
async function scanNetworkIfaces() {
  const el = document.getElementById("net-scan-result");
  if (!el) return;
  el.textContent = "Scansione interfacce di rete in corso...";
  try {
    const res = await fetch(`${API}/setup/network-interfaces`).then(r => r.json());
    const ifaces = res.interfaces || [];
    _ifaceMap = {};
    ifaces.forEach(i => { _ifaceMap[i.name] = i; });

    const opts = `<option value="">-- seleziona --</option>` +
      ifaces.map(i => `<option value="${i.name}">${i.name} (${i.ip})</option>`).join("");

    const sScan = document.getElementById("setup-scan-iface");
    const sClient = document.getElementById("setup-client-iface");
    if (sScan) sScan.innerHTML = opts;
    if (sClient) sClient.innerHTML = opts;

    if (ifaces.length) {
      const wired = ifaces.find(i => !i.is_wireless) || ifaces[0];
      if (sScan) sScan.value = wired.name;
      if (sClient) sClient.value = wired.name;
      onIfaceChange("scan");
      onIfaceChange("client");
      el.textContent = `${ifaces.length} interfaccia/e rilevata/e.`;
    }

    const lanContainer = document.getElementById("lan-access-urls");
    if (lanContainer) {
      const port = res.port || (location.port || 8765);
      const lanIps = (res.lan_ips && res.lan_ips.length) ? res.lan_ips : (ifaces.map(i => i.ip).filter(Boolean));
      if (lanIps.length) {
        lanContainer.innerHTML = lanIps.map(ip => {
          const u = `http://${ip}:${port}`;
          return `<button type="button" class="mono" onclick="copyToClipboard('${u}', this)" title="Clicca per copiare l'URL" style="cursor:pointer;padding:4px 9px;border-radius:4px;font-size:11px;background:var(--bham-bg-surface);border:1px solid var(--bham-border);color:var(--bham-text-main);display:inline-flex;align-items:center;gap:6px;transition:all 0.15s ease">
            <svg class="bham-svg-sm" viewBox="0 0 24 24" style="width:12px;height:12px;color:var(--bham-modbus)"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
            <span class="url-text">${u}</span>
          </button>`;
        }).join("");
      } else {
        const fallback = `http://${location.hostname || '127.0.0.1'}:${port}`;
        lanContainer.innerHTML = `<span class="mono text-dim" style="font-size:10.5px">${fallback}</span>`;
      }
    }
  } catch (e) {
    el.textContent = "Errore scansione NIC: " + e.message;
  }
}

function copyToClipboard(text, btn) {
  const showSuccess = () => {
    if (!btn) return;
    btn.style.borderColor = "var(--bham-success)";
    btn.style.color = "var(--bham-success)";
    const urlSpan = btn.querySelector(".url-text");
    const oldLabel = urlSpan ? urlSpan.textContent : "";
    if (urlSpan) urlSpan.textContent = "✓ Copiato!";
    setTimeout(() => {
      btn.style.borderColor = "";
      btn.style.color = "";
      if (urlSpan) urlSpan.textContent = oldLabel;
    }, 1500);
  };

  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(showSuccess).catch(() => {
      _fallbackCopy(text, showSuccess);
    });
  } else {
    _fallbackCopy(text, showSuccess);
  }
}

function _fallbackCopy(text, callback) {
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  try {
    document.execCommand("copy");
    if (callback) callback();
  } catch (e) {
    console.warn("Fallback copy failed", e);
  }
  document.body.removeChild(ta);
}

function onIfaceChange(role) {
  const sel = document.getElementById(`setup-${role}-iface`);
  const ipEl = document.getElementById(`setup-${role}-ip`);
  const iface = _ifaceMap[sel?.value];
  if (ipEl) ipEl.textContent = iface ? `IP: ${iface.ip} / ${iface.netmask}` : "";
}

async function confirmSetup() {
  const port     = document.getElementById("setup-port")?.value.trim() || "/dev/ttyUSB0";
  const baudrate = parseInt(document.getElementById("setup-baud")?.value) || 9600;
  const parity   = document.getElementById("setup-parity")?.value || "N";
  const stopbits = parseInt(document.getElementById("setup-stop")?.value) || 1;
  const scanName = document.getElementById("setup-scan-iface")?.value || "eth0";
  const site     = document.getElementById("setup-site")?.value.trim() || "Cliente Rossi (Imp. 3)";

  const scanIface = _ifaceMap[scanName];
  const body = {
    serial_port:       port,
    serial_baudrate:   baudrate,
    serial_parity:     parity,
    serial_stopbits:   stopbits,
    scan_iface:        scanName,
    scan_ip:           scanIface?.ip || "192.168.1.50",
    client_iface:      scanName,
    client_ip:         scanIface?.ip || "192.168.1.50",
    single_iface_mode: true,
    site_name:         site,
  };

  const res = await postAPI("/setup/configure", body);
  if (res?.configured) {
    applyConfig(res.config);
    closeSettingsModal();
    log(`[OK] [DONE] Configurazione salvata: ${site} | ${port} | ${scanName}`);
  }
}

// ── Saved Sessions Lifecycle ──────────────────────────────────────────────────

function openSaveModal() {
  const nameInput = document.getElementById("save-name");
  if (nameInput) nameInput.value = store.config?.site_name || "Cliente Rossi (Imp. 3)";
  document.getElementById("save-modal")?.classList.remove("hidden");
}

function closeSaveModal() {
  document.getElementById("save-modal")?.classList.add("hidden");
}

async function saveSession() {
  const name = document.getElementById("save-name")?.value.trim();
  if (!name) return;
  const res = await postAPI("/saved-sessions/save", { name });
  if (res?.saved) {
    log(`[OK] [DONE] Sessione "${name}" salvata in ${res.filename}`);
    closeSaveModal();
  }
}

async function refreshSavedSessionsList() {
  const tbody = document.getElementById("saved-sessions-tbody");
  if (!tbody) return;

  tbody.innerHTML = `<tr><td colspan="4" class="text-dim" style="text-align:center;padding:12px">Caricamento sessioni salvate...</td></tr>`;

  try {
    const list = await fetch(`${API}/saved-sessions/list`).then(r => r.json());
    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="4" class="text-dim" style="text-align:center;padding:12px">Nessuna sessione salvata presente in archivio.</td></tr>`;
      return;
    }

    tbody.innerHTML = list.map(s => {
      const counts = s.device_counts || {};
      const devBadge = `MB:${counts.modbus || 0} | BN:${counts.bacnet || 0} | KNX:${counts.knx || 0} | IP:${counts.ip_hosts || 0}`;

      return `
        <tr>
          <td class="cell-text-main" style="font-weight:600">${escapeHtml(s.name)}</td>
          <td class="mono text-dim">${s.saved_at ? escapeHtml(s.saved_at.substring(0, 19).replace('T', ' ')) : '—'}</td>
          <td><span class="mono text-dim" style="font-size:11px">${devBadge}</span></td>
          <td style="display:flex;gap:4px">
            <button onclick="openDiffModalForSession(${jsArg(s.filename)})" class="bham-action-btn-sm" style="color:#d97706;font-weight:600">⚡ Diff</button>
            <button onclick="restoreSession(${jsArg(s.filename)})" class="bham-action-btn-sm" style="color:var(--bham-modbus);font-weight:600">Ripristina</button>
            <a href="${API}/saved-sessions/${encodeURIComponent(s.filename)}" target="_blank" class="bham-action-btn-sm">JSON</a>
            <button onclick="deleteSessionFile(${jsArg(s.filename)})" class="bham-action-btn-sm bham-action-btn-danger">Elimina</button>
          </td>
        </tr>
      `;
    }).join("");
  } catch (e) {
    tbody.innerHTML = `<tr><td colspan="4" class="text-dim" style="text-align:center;padding:12px">Errore: ${escapeHtml(e.message)}</td></tr>`;
  }
}

async function restoreSession(filename) {
  log(`[NET] Ripristino sessione salvata "${filename}" in corso...`);
  const res = await postAPI(`/saved-sessions/${encodeURIComponent(filename)}/restore`, {});
  if (res?.restored) {
    log(`[OK] [DONE] Sessione "${res.name}" ripristinata con successo nello stato attivo.`);
    closeSettingsModal();
  }
}

async function deleteSessionFile(filename) {
  if (!confirm(`Sei sicuro di voler eliminare la sessione salvata "${filename}"?`)) return;
  try {
    const res = await fetch(`${API}/saved-sessions/${encodeURIComponent(filename)}`, { method: "DELETE" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    log(`[OK] Sessione "${filename}" eliminata.`);
    refreshSavedSessionsList();
  } catch (e) {
    log(`[ERROR] Impossibile eliminare: ${e.message}`);
  }
}

// ── BACS Help Maps Management ─────────────────────────────────────────────────

async function refreshMapsStatus() {
  const badge = document.getElementById("maps-status-badge");
  try {
    const res = await fetch(`${API}/maps/export`);
    if (res.ok) {
      const maps = await res.json();
      const count = maps.devices.length;
      if (badge) badge.textContent = `Mappe caricate per ${count} dispositivi.`;
    }
  } catch (e) {
    if (badge) badge.textContent = "Stato mappe non disponibile.";
  }
}

async function importBacsMapsFromInput() {
  const textarea = document.getElementById("maps-import-textarea");
  const text = textarea?.value.trim();
  if (!text) {
    alert("Incolla prima il JSON delle definizioni mappe BACS Help.");
    return;
  }

  try {
    const json = JSON.parse(text);
    const res = await postAPI("/maps/import", json);
    if (res && !res.error) {
      log(`[OK] [DONE] Importati ${res.imported} punti mappa su ${res.total_slaves} slave ID.`);
      textarea.value = "";
      refreshMapsStatus();
    }
  } catch (e) {
    alert("JSON non valido: " + e.message);
  }
}

async function clearBacsMaps() {
  if (!confirm("Svuotare tutte le mappe registri BACS Help caricate in memoria?")) return;
  const res = await fetch(`${API}/maps`, { method: "DELETE" }).catch(() => null);
  if (!res?.ok) {
    showToast("Impossibile svuotare le mappe.", "error");
    return;
  }
  log("[OK] Mappe BACS Help svuotate.");
  refreshMapsStatus();
}

// ── Interactive Field Manual, Quick Assistant & Calculators ────────────────────

function toggleEmptyTips() {
  const box = document.getElementById("empty-tips-box");
  const content = document.getElementById("empty-tips-content");
  const chev = document.getElementById("empty-tips-chevron");
  if (!box || !content) return;
  const isHidden = content.classList.contains("hidden");
  if (isHidden) {
    content.classList.remove("hidden");
    box.classList.add("open");
    if (chev) chev.textContent = "▲ Chiudi verifiche";
  } else {
    content.classList.add("hidden");
    box.classList.remove("open");
    if (chev) chev.textContent = "▼ Espandi 4 verifiche";
  }
}

function openHelpModal() {
  document.getElementById("help-overlay")?.classList.remove("hidden");
  switchHelpTab("quick");
  if (typeof renderManualContent === "function") {
    renderManualContent();
  }
}

function closeHelpModal() {
  document.getElementById("help-overlay")?.classList.add("hidden");
}

function switchHelpTab(tab) {
  const btnQuick = document.getElementById("btn-help-tab-quick");
  const btnManual = document.getElementById("btn-help-tab-manual");
  const btnCalcs = document.getElementById("btn-help-tab-calcs");
  const panQuick = document.getElementById("help-panel-quick");
  const panManual = document.getElementById("help-panel-manual");
  const panCalcs = document.getElementById("help-panel-calcs");

  btnQuick?.classList.remove("active");
  btnManual?.classList.remove("active");
  btnCalcs?.classList.remove("active");
  panQuick?.classList.add("hidden");
  panManual?.classList.add("hidden");
  panCalcs?.classList.add("hidden");

  if (tab === "calcs") {
    btnCalcs?.classList.add("active");
    panCalcs?.classList.remove("hidden");
    runRs485Calc();
    runModbusExceptionCalc();
    runSubnetCalc();
  } else if (tab === "manual") {
    btnManual?.classList.add("active");
    panManual?.classList.remove("hidden");
  } else {
    btnQuick?.classList.add("active");
    panQuick?.classList.remove("hidden");
  }
}

function openHelpTopic(topic) {
  openHelpModal();
  if (topic === "modbus_rtu" || topic === "modbus_tcp" || topic === "bacnet" || topic === "knx" || topic === "troubleshoot") {
    switchHelpTab("quick");
    const searchInp = document.getElementById("help-quick-search");
    if (searchInp) {
      if (topic === "modbus_rtu") searchInp.value = "rtu";
      else if (topic === "modbus_tcp") searchInp.value = "tcp";
      else if (topic === "bacnet") searchInp.value = "bacnet";
      else if (topic === "knx") searchInp.value = "knx";
      else searchInp.value = "";
      filterHelpFaq(searchInp.value);
    }
  } else {
    switchHelpTab("manual");
    if (typeof selectChapter === "function") {
      selectChapter(topic);
    }
  }
}

function filterHelpFaq(query) {
  const q = (query || "").toLowerCase().trim();
  document.querySelectorAll(".bham-trouble-item").forEach(el => {
    const kw = (el.getAttribute("data-faq-keywords") || "").toLowerCase();
    const text = el.textContent.toLowerCase();
    if (!q || kw.includes(q) || text.includes(q)) {
      el.style.display = "";
      if (q) {
        const body = el.querySelector(".faq-body");
        if (body) body.classList.remove("hidden");
        const chev = el.querySelector(".faq-chevron");
        if (chev) chev.textContent = "▲";
      }
    } else {
      el.style.display = "none";
    }
  });
}

function toggleFaqAccordion(toggleEl) {
  const container = toggleEl.closest(".bham-trouble-item");
  if (!container) return;
  const body = container.querySelector(".faq-body");
  const chev = container.querySelector(".faq-chevron");
  if (!body) return;
  const isHidden = body.classList.contains("hidden");
  if (isHidden) {
    body.classList.remove("hidden");
    if (chev) chev.textContent = "▲";
  } else {
    body.classList.add("hidden");
    if (chev) chev.textContent = "▼";
  }
}

// ── Field Calculators Engine ──────────────────────────────────────────────────

function runRs485Calc() {
  const input = document.getElementById("calc-rs485-meters");
  const res = document.getElementById("calc-rs485-result");
  if (!input || !res) return;
  const meters = Math.max(1, parseInt(input.value) || 100);
  let maxBaud = 115200;
  let termNote = "Consigliata terminazione 120Ω su entrambi i capi.";
  let delay = (meters * 0.005).toFixed(2);

  if (meters > 1000) {
    maxBaud = 9600;
    termNote = "OBBLIGATORIA terminazione 120Ω 1/4W su entrambi i capi. Cavo AWG24 twistato e schermato con bias di polarizzazione.";
  } else if (meters > 600) {
    maxBaud = 19200;
    termNote = "OBBLIGATORIA terminazione 120Ω. Evitare assolutamente diramazioni a stella superiori a 1 metro.";
  } else if (meters > 250) {
    maxBaud = 38400;
    termNote = "Terminazione 120Ω fortemente raccomandata.";
  } else if (meters > 100) {
    maxBaud = 57600;
  } else {
    maxBaud = 115200;
  }

  res.innerHTML = `
    <div><strong>Metri:</strong> ${meters} m | <strong>Baudrate Max Consigliato:</strong> <span class="color-modbus" style="font-weight:700">${maxBaud} bps</span></div>
    <div><strong>Ritardo Propagazione Bus:</strong> ~${delay} µs | <strong>Terminazione:</strong> ${termNote}</div>
  `;
}

const MODBUS_EXCEPTIONS_MAP = {
  "01": { name: "Illegal Function", desc: "La funzione richiesta (es. FC03/FC04/FC06) non è supportata o non è implementata nel firmware dello slave.", fix: "Verifica se il dispositivo supporta registri Holding (FC03) o solo Input (FC04)." },
  "02": { name: "Illegal Data Address", desc: "L'indirizzo di registro richiesto non esiste o è al di fuori dell'intervallo valido.", fix: "Verifica la base di indirizzamento (offset 0 vs offset 1, es. 40001 vs 40000). Consulta la mappa registri BACS Help." },
  "03": { name: "Illegal Data Value", desc: "Il valore scritto o il numero di registri richiesti supera il limite consentito.", fix: "Verifica che il valore rientri nel range min/max o riduci il blocco di lettura (massimo 10-20 registri alla volta)." },
  "04": { name: "Slave Device Failure", desc: "Errore irreversibile interno nel dispositivo slave durante l'elaborazione del comando.", fix: "Verifica l'alimentazione dello slave, la presenza di allarmi hardware o prova a riavviare la periferica." },
  "05": { name: "Acknowledge", desc: "Lo slave ha accettato il comando ma richiede tempo esteso per completare l'operazione.", fix: "Aumenta il timeout di risposta in BHAM (es. 800ms) ed evita interrogazioni frequenti." },
  "06": { name: "Slave Device Busy", desc: "Lo slave è attualmente occupato con un'altra operazione e non può rispondere.", fix: "Riduci la frequenza di polling o attendi qualche secondo prima di ritrasmettere." },
  "0A": { name: "Gateway Path Unavailable", desc: "Il convertitore Ethernet-RS485 è attivo ma non riesce a comunicare con il bus seriale a valle.", fix: "Verifica il cavo seriale collegato al convertitore Moxa/Seneca e che il baudrate coincida." },
  "0B": { name: "Gateway Target Failed", desc: "Il dispositivo seriale di destinazione a valle del gateway non ha risposto entro il timeout.", fix: "Verifica che lo Slave ID coincida con lo Unit ID e che la periferica seriale sia accesa." },
};

function runModbusExceptionCalc() {
  const input = document.getElementById("calc-modbus-code");
  const res = document.getElementById("calc-modbus-result");
  if (!input || !res) return;
  const raw = input.value.trim().toUpperCase().padStart(2, "0");
  const entry = MODBUS_EXCEPTIONS_MAP[raw];
  if (entry) {
    res.innerHTML = `
      <div><strong class="color-modbus">Codice 0x${raw}: ${entry.name}</strong></div>
      <div style="margin:2px 0"><em>${entry.desc}</em></div>
      <div style="color:var(--bham-text-dim)">💡 <strong>Cosa fare:</strong> ${entry.fix}</div>
    `;
  } else {
    res.innerHTML = `<div>Codice 0x${raw}: Errore non standard o specifico del costruttore. Controlla il manuale dell'apparato.</div>`;
  }
}

function setModbusExceptionCode(code) {
  const inp = document.getElementById("calc-modbus-code");
  if (inp) {
    inp.value = code;
    runModbusExceptionCalc();
  }
}

function runSubnetCalc() {
  const inp = document.getElementById("calc-subnet-input");
  const res = document.getElementById("calc-subnet-result");
  if (!inp || !res) return;
  const raw = inp.value.trim();
  const parts = raw.split("/");
  const ip = parts[0];
  const cidr = parseInt(parts[1]) || 24;

  if (cidr < 1 || cidr > 32) {
    res.textContent = "CIDR non valido (usa un valore tra /8 e /32).";
    return;
  }

  const maskNum = -1 << (32 - cidr);
  const maskStr = [
    (maskNum >>> 24) & 255,
    (maskNum >>> 16) & 255,
    (maskNum >>> 8) & 255,
    maskNum & 255
  ].join(".");

  const octets = ip.split(".").map(Number);
  if (octets.length !== 4 || octets.some(o => isNaN(o) || o < 0 || o > 255)) {
    res.textContent = "Formato IP non valido (es. 192.168.1.0/24).";
    return;
  }

  const ipNum = ((octets[0] << 24) | (octets[1] << 16) | (octets[2] << 8) | octets[3]) >>> 0;
  const netNum = (ipNum & maskNum) >>> 0;
  const bcastNum = (netNum | (~maskNum)) >>> 0;
  const hostsCount = cidr >= 31 ? (cidr === 32 ? 1 : 2) : Math.max(0, (1 << (32 - cidr)) - 2);

  const numToIp = (num) => [(num >>> 24) & 255, (num >>> 16) & 255, (num >>> 8) & 255, num & 255].join(".");
  const netStr = numToIp(netNum);
  const firstHost = cidr >= 31 ? netStr : numToIp(netNum + 1);
  const lastHost = cidr >= 31 ? numToIp(bcastNum) : numToIp(bcastNum - 1);
  const bcastStr = numToIp(bcastNum);

  res.innerHTML = `
    <div><strong>Rete:</strong> ${netStr}/${cidr} | <strong>Netmask:</strong> ${maskStr}</div>
    <div><strong>Range Utile:</strong> ${firstHost} ➔ ${lastHost} | <strong>Host Utili:</strong> <span class="color-network" style="font-weight:700">${hostsCount}</span></div>
    <div><strong>Broadcast:</strong> ${bcastStr}</div>
  `;
}

// ── UI Customization & Report Settings ─────────────────────────────────────────

function applyUiDensity(density) {
  if (density === "compact") {
    document.body.classList.add("bham-density-compact");
    document.getElementById("density-btn-compact")?.classList.add("active");
    document.getElementById("density-btn-comfortable")?.classList.remove("active");
    localStorage.setItem("bham-ui-density", "compact");
  } else {
    document.body.classList.remove("bham-density-compact");
    document.getElementById("density-btn-comfortable")?.classList.add("active");
    document.getElementById("density-btn-compact")?.classList.remove("active");
    localStorage.setItem("bham-ui-density", "comfortable");
  }
}

function saveReportConfig() {
  const tech = document.getElementById("cfg-report-technician")?.value.trim() || "";
  const comp = document.getElementById("cfg-report-company")?.value.trim() || "";
  const notes = document.getElementById("cfg-report-notes")?.value.trim() || "";
  localStorage.setItem("bham-report-technician", tech);
  localStorage.setItem("bham-report-company", comp);
  localStorage.setItem("bham-report-notes", notes);
}

function loadReportConfig() {
  const tech = localStorage.getItem("bham-report-technician") || "";
  const comp = localStorage.getItem("bham-report-company") || "";
  const notes = localStorage.getItem("bham-report-notes") || "";
  if (tech && document.getElementById("cfg-report-technician")) document.getElementById("cfg-report-technician").value = tech;
  if (comp && document.getElementById("cfg-report-company")) document.getElementById("cfg-report-company").value = comp;
  if (notes && document.getElementById("cfg-report-notes")) document.getElementById("cfg-report-notes").value = notes;
}

// ── Keyboard Shortcuts (F1 for Help, Esc to close modals) ──────────────────────

window.addEventListener("keydown", (e) => {
  if (e.key === "F1") {
    e.preventDefault();
    openHelpModal();
  } else if (e.key === "Escape") {
    closeSettingsModal();
    closeHelpModal();
    closeSaveModal();
    closeSaveCustomProfileModal();
    closeSlaveModal();
    closeTopologyInspector();
  }
});

// =============================================================================
// BHAM – Interactive Network Topology Engine (Milestone 1)
// =============================================================================

/** Valore da passare a un gestore onclick="f(${jsArg(v)})", senza altre virgolette. */
function jsArg(v) {
  return escapeHtml(JSON.stringify(String(v ?? "")));
}

/** Cella CSV: virgolette raddoppiate e niente formule dai nomi letti sul campo. */
function csvCell(v) {
  let text = String(v ?? "");
  if (/^[=+@\t\r]/.test(text) || (text.startsWith("-") && isNaN(Number(text)))) text = "'" + text;
  return `"${text.replace(/"/g, '""')}"`;
}

function downloadBlob(blob, filename) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function downloadCsv(headers, rows, filename) {
  const text = "\uFEFF" + [headers, ...rows].map(r => r.map(csvCell).join(",")).join("\r\n");
  downloadBlob(new Blob([text], { type: "text/csv;charset=utf-8;" }), filename);
}

// Un link normale non può portare il token: da tablet e telefoni i report
// rispondevano 401. Con un token in memoria il file si scarica via fetch.
document.addEventListener("click", async (evt) => {
  const link = evt.target.closest?.(`a[href^="${API}/"]`);
  if (!link || !getLanToken()) return;
  evt.preventDefault();
  try {
    const res = await fetch(link.getAttribute("href"));
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const name = /filename="?([^";]+)/.exec(res.headers.get("Content-Disposition") || "");
    downloadBlob(await res.blob(), name ? name[1] : link.getAttribute("href").split("/").pop().split("?")[0]);
  } catch (e) {
    showToast(`Download non riuscito: ${e.message}`, "error");
  }
});

// ── Identità dei dispositivi ──────────────────────────────────────────────────

/** Stessa chiave di AppState.modbus_key: endpoint e slave, mai il solo slave. */
function modbusKey(d) {
  let port = d.serial_params ? d.serial_params.port : (d.ip || "tcp");
  if (d.ip && !d.serial_params && (d.tcp_port ?? 502) !== 502) port = `${port}:${d.tcp_port}`;
  return `${port}-${d.slave_id}`;
}

function deviceRef(protocol, d) {
  if (protocol === "modbus") return modbusKey(d);
  if (protocol === "bacnet") return String(d.device_id);
  if (protocol === "knx") return `${d.ip_address}:${d.individual_address}`;
  return String(d.ip);
}

/** Dispositivo per chiave; un ID nudo vale come nel backend, per il primo che lo porta. */
function findDevice(protocol, ref) {
  const list = store[protocol === "ip" ? "hosts" : protocol] || [];
  return list.find(d => deviceRef(protocol, d) === String(ref)) ||
         list.find(d => String(protocol === "modbus" ? d.slave_id : d.individual_address) === String(ref));
}

/** Parametri di linea del dispositivo stesso, non quelli della configurazione. */
function modbusTarget(d) {
  if (d.ip && !d.serial_params) return { protocol: "tcp", ip: d.ip, tcp_port: d.tcp_port || 502, slave_id: d.slave_id };
  const sp = d.serial_params || {};
  return {
    protocol: "rtu",
    port: sp.port || store.config?.serial_port || "",
    baudrate: sp.baudrate || store.config?.serial_baudrate || 9600,
    parity: sp.parity || store.config?.serial_parity || "N",
    stopbits: sp.stopbits || 1,
    slave_id: d.slave_id,
  };
}

/** Intero da un campo, oppure null con avviso: mai un valore di ripiego su un comando. */
function readIntField(id, label, min, max) {
  const raw = document.getElementById(id)?.value.trim() ?? "";
  const n = /^(\d+|0x[0-9a-f]+)$/i.test(raw) ? Number(raw) : NaN;
  if (n >= min && n <= max) return n;
  showToast(`${label}: inserire un numero intero tra ${min} e ${max}.`, "warning");
  return null;
}

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

let currentMainView = "table"; // "table" | "topology"

const topoState = {
  orientation: "horizontal", // "horizontal" | "vertical"
  scale: 1,
  panX: 40,
  panY: 40,
  isPanning: false,
  startX: 0,
  startY: 0,
  selectedNodeId: null,
  nodesMap: {},
  nodes: [],
  links: [],
  initializedEvents: false,
};

function switchMainView(mode) {
  currentMainView = mode;
  const btnTable = document.getElementById("view-mode-table");
  const btnTopo = document.getElementById("view-mode-topology");
  const topoContainer = document.getElementById("bham-topology-container");
  const emptyState = document.getElementById("discovery-empty-state");
  const cardMb = document.getElementById("card-modbus");
  const cardBn = document.getElementById("card-bacnet");
  const cardKx = document.getElementById("card-knx");
  const cardHp = document.getElementById("card-hosts");

  if (mode === "table") {
    if (btnTable) btnTable.classList.add("active");
    if (btnTopo) btnTopo.classList.remove("active");
    if (topoContainer) topoContainer.classList.add("hidden");
    setProtocolFilter(currentFilter);
  } else {
    if (btnTable) btnTable.classList.remove("active");
    if (btnTopo) btnTopo.classList.add("active");
    if (topoContainer) topoContainer.classList.remove("hidden");
    if (emptyState) emptyState.classList.add("hidden");
    if (cardMb) cardMb.classList.add("hidden");
    if (cardBn) cardBn.classList.add("hidden");
    if (cardKx) cardKx.classList.add("hidden");
    if (cardHp) cardHp.classList.add("hidden");

    initTopologyEvents();
    renderTopology();
    setTimeout(topoFitView, 60);
  }

  try {
    localStorage.setItem("bham-main-view", mode);
  } catch (_) {}
}

function initTopologyEvents() {
  if (topoState.initializedEvents) return;
  topoState.initializedEvents = true;

  const vp = document.getElementById("topology-viewport");
  if (!vp) return;

  vp.addEventListener("mousedown", (e) => {
    if (e.target.closest(".topo-node") || e.target.closest(".bham-topo-hud") || e.target.closest(".bham-topo-inspector")) {
      return;
    }
    topoState.isPanning = true;
    topoState.startX = e.clientX - topoState.panX;
    topoState.startY = e.clientY - topoState.panY;
    vp.style.cursor = "grabbing";
  });

  window.addEventListener("mousemove", (e) => {
    if (!topoState.isPanning) return;
    topoState.panX = e.clientX - topoState.startX;
    topoState.panY = e.clientY - topoState.startY;
    applyTopologyTransform();
  });

  window.addEventListener("mouseup", () => {
    if (topoState.isPanning) {
      topoState.isPanning = false;
      if (vp) vp.style.cursor = "grab";
    }
  });

  vp.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = vp.getBoundingClientRect();
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;

    const zoomFactor = e.deltaY < 0 ? 1.15 : 0.87;
    const newScale = Math.min(Math.max(topoState.scale * zoomFactor, 0.25), 3.0);

    topoState.panX = mouseX - (mouseX - topoState.panX) * (newScale / topoState.scale);
    topoState.panY = mouseY - (mouseY - topoState.panY) * (newScale / topoState.scale);
    topoState.scale = newScale;

    applyTopologyTransform();
  }, { passive: false });
}

function applyTopologyTransform() {
  const root = document.getElementById("topology-graph-root");
  if (root) {
    root.setAttribute("transform", `translate(${topoState.panX.toFixed(1)}, ${topoState.panY.toFixed(1)}) scale(${topoState.scale.toFixed(3)})`);
  }
}

function topoZoomIn() {
  topoState.scale = Math.min(topoState.scale * 1.25, 3.0);
  applyTopologyTransform();
}

function topoZoomOut() {
  topoState.scale = Math.max(topoState.scale * 0.8, 0.25);
  applyTopologyTransform();
}

function topoSetOrientation(orient) {
  topoState.orientation = orient;
  const btnH = document.getElementById("topo-btn-layout-h");
  const btnV = document.getElementById("topo-btn-layout-v");
  if (orient === "horizontal") {
    if (btnH) btnH.classList.add("active");
    if (btnV) btnV.classList.remove("active");
  } else {
    if (btnH) btnH.classList.remove("active");
    if (btnV) btnV.classList.add("active");
  }
  renderTopology();
  setTimeout(topoFitView, 50);
}

function topoFitView() {
  const vp = document.getElementById("topology-viewport");
  if (!vp || topoState.nodes.length === 0) return;

  const rect = vp.getBoundingClientRect();
  const width = rect.width || 800;
  const height = rect.height || 500;

  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  topoState.nodes.forEach(n => {
    minX = Math.min(minX, n.x);
    maxX = Math.max(maxX, n.x + n.width);
    minY = Math.min(minY, n.y);
    maxY = Math.max(maxY, n.y + n.height);
  });

  const graphW = Math.max(maxX - minX, 100);
  const graphH = Math.max(maxY - minY, 100);

  const padding = 60;
  const scaleX = (width - padding * 2) / graphW;
  const scaleY = (height - padding * 2) / graphH;
  let newScale = Math.min(scaleX, scaleY, 1.15);
  newScale = Math.max(newScale, 0.4);

  topoState.scale = newScale;
  topoState.panX = (width - graphW * newScale) / 2 - minX * newScale;
  topoState.panY = (height - graphH * newScale) / 2 - minY * newScale;

  applyTopologyTransform();
}

function buildTopologyData() {
  const cfg = store.config || {};
  const siteName = cfg.site_name || "BHAM Field Station";
  const serialPort = cfg.serial_port || "/dev/ttyUSB0";
  const baud = cfg.serial_baudrate || 9600;
  const parity = cfg.serial_parity || "N";
  const nic = cfg.scan_iface || "eth0";
  const nicIp = cfg.scan_ip || "";

  const nodes = [];
  const links = [];

  const showModbus = (currentFilter === "all" || currentFilter === "modbus");
  const showBacnet = (currentFilter === "all" || currentFilter === "bacnet");
  const showKnx    = (currentFilter === "all" || currentFilter === "knx");
  const showHosts  = (currentFilter === "all" || currentFilter === "hosts");

  // 1. Root Host
  nodes.push({
    id: "node:host",
    label: siteName,
    sublabel: "Host di Collaudo / Master",
    category: "host",
    protocol: "system",
    protoColor: "host",
    status: "online",
    parent_id: null,
    level: 0,
    width: 184,
    height: 54,
    metrics: { "Totale Dispositivi": store.modbus.length + store.bacnet.length + store.knx.length + store.hosts.length },
    data: { siteName, scanIp: nicIp, serialPort }
  });

  const rtuDevs = store.modbus.filter(d => d.protocol === "modbus_rtu" || d.serial_params);
  const tcpDevs = store.modbus.filter(d => d.protocol === "modbus_tcp");
  const mstpDevs = store.bacnet.filter(d => d.protocol === "bacnet_mstp");
  const bacnetIpDevs = store.bacnet.filter(d => d.protocol !== "bacnet_mstp");

  const hasSerialDevs = (rtuDevs.length > 0 || mstpDevs.length > 0);
  const hasIpDevs = (tcpDevs.length > 0 || bacnetIpDevs.length > 0 || store.knx.length > 0 || store.hosts.length > 0);

  // 2. Interfaces
  if (showModbus || showBacnet || currentFilter === "all") {
    nodes.push({
      id: "node:iface:serial",
      label: serialPort,
      sublabel: `RS485 (${baud} 8${parity}1)`,
      category: "interface",
      protocol: "serial",
      protoColor: "serial",
      status: hasSerialDevs ? "active" : "standby",
      parent_id: "node:host",
      level: 1,
      width: 180,
      height: 52,
      metrics: { "Baudrate": baud, "Parità": `8${parity}1`, "Stato": hasSerialDevs ? "Attivo" : "Standby" },
      data: { port: serialPort, baud, parity }
    });
    links.push({ source: "node:host", target: "node:iface:serial", protocol: "serial" });
  }

  if (showModbus || showBacnet || showKnx || showHosts || currentFilter === "all") {
    nodes.push({
      id: "node:iface:nic",
      label: nic,
      sublabel: nicIp ? nicIp : "Ethernet LAN",
      category: "interface",
      protocol: "ethernet",
      protoColor: "nic",
      status: hasIpDevs ? "active" : "standby",
      parent_id: "node:host",
      level: 1,
      width: 180,
      height: 52,
      metrics: { "Interfaccia": nic, "IP Subnet": nicIp || "dhcp/auto", "Stato": hasIpDevs ? "Attivo" : "Standby" },
      data: { iface: nic, ip: nicIp }
    });
    links.push({ source: "node:host", target: "node:iface:nic", protocol: "ethernet" });
  }

  // 3. Protocol Buses
  if (showModbus && (rtuDevs.length > 0 || currentFilter === "modbus" || currentFilter === "all")) {
    nodes.push({
      id: "node:bus:modbus_rtu",
      label: "Modbus RTU Bus",
      sublabel: `${rtuDevs.length} slave`,
      category: "bus",
      protocol: "modbus_rtu",
      protoColor: "modbus",
      status: rtuDevs.length > 0 ? "active" : "standby",
      parent_id: "node:iface:serial",
      level: 2,
      width: 176,
      height: 50,
      metrics: { "Slave Rilevati": rtuDevs.length, "Protocollo": "Modbus RTU (RS485)" },
      data: { count: rtuDevs.length }
    });
    links.push({ source: "node:iface:serial", target: "node:bus:modbus_rtu", protocol: "modbus" });
  }

  if (showBacnet && mstpDevs.length > 0) {
    nodes.push({
      id: "node:bus:bacnet_mstp",
      label: "BACnet MS-TP Ring",
      sublabel: `${mstpDevs.length} nodi`,
      category: "bus",
      protocol: "bacnet_mstp",
      protoColor: "bacnet",
      status: "active",
      parent_id: "node:iface:serial",
      level: 2,
      width: 176,
      height: 50,
      metrics: { "Nodi MS-TP": mstpDevs.length, "Protocollo": "BACnet MS-TP Token Ring" },
      data: { count: mstpDevs.length }
    });
    links.push({ source: "node:iface:serial", target: "node:bus:bacnet_mstp", protocol: "bacnet" });
  }

  if (showModbus && (tcpDevs.length > 0 || currentFilter === "modbus")) {
    nodes.push({
      id: "node:bus:modbus_tcp",
      label: "Modbus TCP",
      sublabel: `${tcpDevs.length} server`,
      category: "bus",
      protocol: "modbus_tcp",
      protoColor: "modbus",
      status: tcpDevs.length > 0 ? "active" : "standby",
      parent_id: "node:iface:nic",
      level: 2,
      width: 176,
      height: 50,
      metrics: { "Server Modbus TCP": tcpDevs.length },
      data: { count: tcpDevs.length }
    });
    links.push({ source: "node:iface:nic", target: "node:bus:modbus_tcp", protocol: "modbus" });
  }

  if (showBacnet && (bacnetIpDevs.length > 0 || currentFilter === "bacnet" || currentFilter === "all")) {
    nodes.push({
      id: "node:bus:bacnet_ip",
      label: "BACnet/IP Network",
      sublabel: `${bacnetIpDevs.length} dispositivi`,
      category: "bus",
      protocol: "bacnet_ip",
      protoColor: "bacnet",
      status: bacnetIpDevs.length > 0 ? "active" : "standby",
      parent_id: "node:iface:nic",
      level: 2,
      width: 176,
      height: 50,
      metrics: { "Dispositivi BACnet": bacnetIpDevs.length, "Porta": "UDP 47808 (BAC0)" },
      data: { count: bacnetIpDevs.length }
    });
    links.push({ source: "node:iface:nic", target: "node:bus:bacnet_ip", protocol: "bacnet" });
  }

  if (showKnx && (store.knx.length > 0 || currentFilter === "knx" || currentFilter === "all")) {
    nodes.push({
      id: "node:bus:knx_ip",
      label: "KNXnet/IP Network",
      sublabel: `${store.knx.length} router/gw`,
      category: "bus",
      protocol: "knx_ip",
      protoColor: "knx",
      status: store.knx.length > 0 ? "active" : "standby",
      parent_id: "node:iface:nic",
      level: 2,
      width: 176,
      height: 50,
      metrics: { "Router KNX": store.knx.length, "Multicast": "224.0.23.12:3671" },
      data: { count: store.knx.length }
    });
    links.push({ source: "node:iface:nic", target: "node:bus:knx_ip", protocol: "knx" });
  }

  if (showHosts && (store.hosts.length > 0 || currentFilter === "hosts" || currentFilter === "all")) {
    nodes.push({
      id: "node:bus:arp",
      label: "IP Subnet (ARP)",
      sublabel: `${store.hosts.length} host L2`,
      category: "bus",
      protocol: "arp",
      protoColor: "arp",
      status: store.hosts.length > 0 ? "active" : "standby",
      parent_id: "node:iface:nic",
      level: 2,
      width: 176,
      height: 50,
      metrics: { "Host ARP": store.hosts.length },
      data: { count: store.hosts.length }
    });
    links.push({ source: "node:iface:nic", target: "node:bus:arp", protocol: "arp" });
  }

  // 4. Device Leaf Nodes
  if (showModbus) {
    rtuDevs.forEach(dev => {
      const nid = `node:dev:modbus:rtu:${dev.slave_id}`;
      const modelStr = dev.model_name || dev.vendor_name || (dev.registers ? (dev.registers.model || dev.registers.vendor) : "") || `ID #${dev.slave_id}`;
      const isSniffed = (dev.tags && dev.tags.includes("sniffed"));
      nodes.push({
        id: nid,
        label: `Slave #${dev.slave_id}`,
        sublabel: modelStr,
        category: "device",
        protocol: "modbus_rtu",
        protoColor: "modbus",
        status: isSniffed ? "sniffed" : "active",
        parent_id: "node:bus:modbus_rtu",
        level: 3,
        width: 176,
        height: 50,
        badge: dev.response_time_ms ? `${dev.response_time_ms.toFixed(0)}ms` : (isSniffed ? "SNIFF" : "OK"),
        metrics: {
          "Slave ID": dev.slave_id,
          "Protocollo": "Modbus RTU",
          "Porta": dev.serial_params?.port || serialPort,
          "Latenza": dev.response_time_ms ? `${dev.response_time_ms.toFixed(1)} ms` : "—",
          "Registri": dev.registers ? Object.keys(dev.registers).length : 0,
          "Tipo": isSniffed ? "Passivo (Sniffed)" : "Attivo (Sondato)"
        },
        data: dev
      });
      links.push({ source: "node:bus:modbus_rtu", target: nid, protocol: "modbus" });
    });
  }

  if (showBacnet) {
    mstpDevs.forEach(dev => {
      const nid = `node:dev:bacnet:mstp:${dev.device_id}`;
      nodes.push({
        id: nid,
        label: `MS-TP #${dev.device_id}`,
        sublabel: dev.vendor_name || `MAC ${dev.address}`,
        category: "device",
        protocol: "bacnet_mstp",
        protoColor: "bacnet",
        status: "active",
        parent_id: "node:bus:bacnet_mstp",
        level: 3,
        width: 176,
        height: 50,
        badge: "MS-TP",
        metrics: {
          "Device ID": dev.device_id,
          "Indirizzo MAC": dev.address,
          "Vendor": dev.vendor_name || "—",
          "Modello": dev.model_name || "—",
          "Oggetti": dev.object_list ? dev.object_list.length : 0
        },
        data: dev
      });
      links.push({ source: "node:bus:bacnet_mstp", target: nid, protocol: "bacnet" });
    });
  }

  if (showModbus) {
    tcpDevs.forEach(dev => {
      const nid = `node:dev:modbus:tcp:${dev.ip}_${dev.tcp_port}_${dev.slave_id}`;
      nodes.push({
        id: nid,
        label: `TCP #${dev.slave_id}`,
        sublabel: `${dev.ip}:${dev.tcp_port}`,
        category: "device",
        protocol: "modbus_tcp",
        protoColor: "modbus",
        status: "active",
        parent_id: "node:bus:modbus_tcp",
        level: 3,
        width: 176,
        height: 50,
        badge: `${dev.tcp_port}`,
        metrics: {
          "Slave ID": dev.slave_id,
          "IP": dev.ip,
          "Porta TCP": dev.tcp_port,
          "Latenza": dev.response_time_ms ? `${dev.response_time_ms.toFixed(1)} ms` : "—"
        },
        data: dev
      });
      links.push({ source: "node:bus:modbus_tcp", target: nid, protocol: "modbus" });
    });
  }

  if (showBacnet) {
    bacnetIpDevs.forEach(dev => {
      const nid = `node:dev:bacnet:ip:${dev.device_id}`;
      const subParts = [dev.vendor_name, dev.model_name].filter(Boolean);
      const sub = subParts.length ? subParts.join(" - ") : dev.address;
      nodes.push({
        id: nid,
        label: `Dev #${dev.device_id}`,
        sublabel: sub,
        category: "device",
        protocol: "bacnet_ip",
        protoColor: "bacnet",
        status: "active",
        parent_id: "node:bus:bacnet_ip",
        level: 3,
        width: 176,
        height: 50,
        badge: dev.object_list ? `${dev.object_list.length} obj` : "BACnet",
        metrics: {
          "Device ID": dev.device_id,
          "Indirizzo": dev.address,
          "Vendor": dev.vendor_name || "—",
          "Modello": dev.model_name || "—",
          "Firmware": dev.firmware_revision || "—",
          "Oggetti": dev.object_list ? dev.object_list.length : 0
        },
        data: dev
      });
      links.push({ source: "node:bus:bacnet_ip", target: nid, protocol: "bacnet" });
    });
  }

  if (showKnx) {
    store.knx.forEach(dev => {
      const nid = `node:dev:knx:${dev.individual_address}`;
      nodes.push({
        id: nid,
        label: `KNX ${dev.individual_address}`,
        sublabel: dev.device_name || dev.ip_address,
        category: "device",
        protocol: "knx_ip",
        protoColor: "knx",
        status: "active",
        parent_id: "node:bus:knx_ip",
        level: 3,
        width: 176,
        height: 50,
        badge: dev.medium || "TP1",
        metrics: {
          "Indirizzo Fisico": dev.individual_address,
          "Nome": dev.device_name || "—",
          "IP": `${dev.ip_address}:${dev.port || 3671}`,
          "MAC": dev.mac_address || "—",
          "Seriale": dev.serial_number || "—",
          "Medium": dev.medium || "TP1"
        },
        data: dev
      });
      links.push({ source: "node:bus:knx_ip", target: nid, protocol: "knx" });
    });
  }

  if (showHosts) {
    store.hosts.forEach(host => {
      const nid = `node:dev:arp:${host.ip.replace(/[^a-zA-Z0-9]/g, "_")}`;
      const vendorStr = host.vendor || "";
      const sub = vendorStr ? `${vendorStr}${host.hostname ? ' • ' + host.hostname : ''}` : (host.hostname || host.mac || "Host IP");
      const badgeText = vendorStr ? vendorStr.split(" ")[0].substring(0, 6).toUpperCase() : "IP";
      nodes.push({
        id: nid,
        label: host.ip,
        sublabel: sub,
        category: "device",
        protocol: "arp",
        protoColor: "arp",
        status: "active",
        parent_id: "node:bus:arp",
        level: 3,
        width: 176,
        height: 50,
        badge: badgeText,
        metrics: {
          "Indirizzo IP": host.ip,
          "MAC Address": host.mac || "—",
          "Produttore OUI": host.vendor || "Generico",
          "Hostname": host.hostname ? `${host.hostname} (${host.hostname_source || 'DNS'})` : "—",
          "Servizi BACS": (host.services && host.services.length) ? host.services.join(", ") : "—",
          "Porte Aperte": (host.open_ports && host.open_ports.length) ? host.open_ports.join(", ") : "—",
          "Latenza": host.response_time_ms ? `${host.response_time_ms} ms` : "—",
          "Rilevato": host.first_seen ? new Date(host.first_seen).toLocaleTimeString() : "—"
        },
        data: host
      });
      links.push({ source: "node:bus:arp", target: nid, protocol: "arp" });
    });
  }

  return { nodes, links };
}

function calculateTopologyLayout(nodes, links, orientation) {
  const nodesMap = {};
  nodes.forEach(n => {
    nodesMap[n.id] = n;
    n.children = [];
  });

  links.forEach(l => {
    if (nodesMap[l.source] && nodesMap[l.target]) {
      nodesMap[l.source].children.push(nodesMap[l.target]);
    }
  });

  const isHoriz = (orientation === "horizontal");
  const colDistance = isHoriz ? 250 : 120;
  const rowDistance = isHoriz ? 68 : 190;

  let leafCounter = 0;
  function layoutSubtree(node) {
    if (!node.children || node.children.length === 0) {
      node.slot = leafCounter++;
      return;
    }
    node.children.forEach(c => layoutSubtree(c));
    const first = node.children[0].slot;
    const last = node.children[node.children.length - 1].slot;
    node.slot = (first + last) / 2;
  }

  const root = nodesMap["node:host"];
  if (root) {
    layoutSubtree(root);
  } else {
    nodes.forEach((n, idx) => { n.slot = idx; });
  }

  nodes.forEach(n => {
    if (isHoriz) {
      n.x = (n.level || 0) * colDistance + 40;
      n.y = (n.slot !== undefined ? n.slot : 0) * rowDistance + 40;
    } else {
      n.x = (n.slot !== undefined ? n.slot : 0) * rowDistance + 40;
      n.y = (n.level || 0) * colDistance + 40;
    }
  });

  return { nodes, links, nodesMap };
}

function renderTopology() {
  const container = document.getElementById("bham-topology-container");
  if (!container || container.classList.contains("hidden")) return;

  const rawData = buildTopologyData();
  const { nodes, links, nodesMap } = calculateTopologyLayout(rawData.nodes, rawData.links, topoState.orientation);
  topoState.nodes = nodes;
  topoState.links = links;
  topoState.nodesMap = nodesMap;

  const linksLayer = document.getElementById("topology-links-layer");
  const nodesLayer = document.getElementById("topology-nodes-layer");
  if (!linksLayer || !nodesLayer) return;

  linksLayer.innerHTML = "";
  nodesLayer.innerHTML = "";

  const isHoriz = (topoState.orientation === "horizontal");

  links.forEach(l => {
    const s = nodesMap[l.source];
    const t = nodesMap[l.target];
    if (!s || !t) return;

    let x1, y1, x2, y2, d;
    if (isHoriz) {
      x1 = s.x + s.width;
      y1 = s.y + s.height / 2;
      x2 = t.x;
      y2 = t.y + t.height / 2;
      const dx = (x2 - x1) * 0.45;
      d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
    } else {
      x1 = s.x + s.width / 2;
      y1 = s.y + s.height;
      x2 = t.x + t.width / 2;
      y2 = t.y;
      const dy = (y2 - y1) * 0.45;
      d = `M ${x1} ${y1} C ${x1} ${y1 + dy}, ${x2} ${y2 - dy}, ${x2} ${y2}`;
    }

    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", d);
    path.setAttribute("class", `topo-link link-${l.protocol || 'system'}`);
    path.setAttribute("marker-end", `url(#arrow-${l.protocol || 'system'})`);
    path.dataset.source = l.source;
    path.dataset.target = l.target;
    linksLayer.appendChild(path);
  });

  nodes.forEach(n => {
    const isSelected = (topoState.selectedNodeId === n.id);
    const matchesSearchFilter = matchesSearch(n.label) || matchesSearch(n.sublabel) || matchesSearch(n.protocol);
    const isDimmed = (currentSearch && !matchesSearchFilter);

    const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
    g.setAttribute("class", `topo-node ${isSelected ? 'selected' : ''} ${isDimmed ? 'dimmed' : ''}`);
    g.setAttribute("transform", `translate(${n.x}, ${n.y})`);
    g.setAttribute("data-id", n.id);
    g.onclick = (e) => {
      e.stopPropagation();
      selectTopologyNode(n.id);
    };

    let badgeHtml = "";
    if (n.badge) {
      badgeHtml = `
        <rect class="topo-node-badge-bg topo-accent-${n.protoColor}" x="${n.width - 50}" y="8" width="42" height="15" fill-opacity="0.15"></rect>
        <text class="topo-node-badge-text" x="${n.width - 29}" y="19" text-anchor="middle" fill="currentColor">${escapeHtml(n.badge)}</text>
      `;
    }

    g.innerHTML = `
      <rect class="topo-node-card" width="${n.width}" height="${n.height}"></rect>
      <rect class="topo-node-accent topo-accent-${n.protoColor}" x="0" y="0" width="${isHoriz ? 4 : n.width}" height="${isHoriz ? n.height : 4}"></rect>
      <text class="topo-node-title" x="14" y="23">${escapeHtml(n.label)}</text>
      <text class="topo-node-sub" x="14" y="39">${escapeHtml(n.sublabel)}</text>
      ${badgeHtml}
    `;

    nodesLayer.appendChild(g);
  });
}

function selectTopologyNode(nodeId) {
  topoState.selectedNodeId = nodeId;
  const n = topoState.nodesMap[nodeId];
  if (!n) return;

  document.querySelectorAll(".topo-node").forEach(el => {
    el.classList.toggle("selected", el.getAttribute("data-id") === nodeId);
  });

  const inspector = document.getElementById("topology-inspector");
  const icon = document.getElementById("topo-inspect-icon");
  const label = document.getElementById("topo-inspect-label");
  const sublabel = document.getElementById("topo-inspect-sublabel");
  const body = document.getElementById("topo-inspect-body");
  const actions = document.getElementById("topo-inspect-actions");

  if (!inspector || !label || !body || !actions) return;

  if (icon) {
    icon.className = `bham-topo-inspect-icon topo-accent-${n.protoColor}`;
    icon.textContent = n.label.substring(0, 3).toUpperCase();
  }

  label.textContent = n.label;
  sublabel.textContent = `${n.sublabel} • ${n.protocol.toUpperCase()}`;

  let rowsHtml = "";
  if (n.metrics) {
    for (const [k, v] of Object.entries(n.metrics)) {
      if (typeof v === "object" && v !== null) continue;
      rowsHtml += `
        <div class="topo-inspect-row">
          <span class="topo-inspect-key">${escapeHtml(k)}</span>
          <span class="topo-inspect-val mono">${escapeHtml(String(v))}</span>
        </div>
      `;
    }
  }
  body.innerHTML = rowsHtml;

  let actHtml = "";
  if (n.protocol === "modbus_rtu" && n.data && n.data.slave_id) {
    actHtml += `<button class="bham-btn-action bham-btn-rtu" onclick="inspectModbusSlave(${jsArg(modbusKey(n.data))})"><span data-i18n="topo_btn_modbus_details">🔍 Dettagli Slave / Mappa</span></button>`;
  } else if (n.protocol === "modbus_tcp" && n.data && n.data.slave_id) {
    actHtml += `<button class="bham-btn-action bham-btn-tcp" onclick="inspectModbusSlave(${jsArg(modbusKey(n.data))})"><span data-i18n="topo_btn_modbus_details">🔍 Dettagli Slave / Mappa</span></button>`;
  } else if ((n.protocol === "bacnet_ip" || n.protocol === "bacnet_mstp") && n.data && n.data.device_id) {
    actHtml += `<button class="bham-btn-action bham-btn-bacnet" onclick="inspectBACnetDevice(${n.data.device_id})"><span data-i18n="topo_btn_bacnet_objects">🔍 Esplora Oggetti</span></button>`;
  } else if (n.id === "node:iface:serial") {
    actHtml += `<button class="bham-btn-action bham-btn-sniff" onclick="openConsoleTab('serial')"><span>📊 RS485 Inspector</span></button>`;
  }

  if (n.data && n.data.ip) {
    actHtml += `<button class="bham-btn-action" style="background:#0ea5e9;color:#fff;margin-right:6px;" onclick="openDeviceLens(${jsArg(n.data.ip)})"><span>🔍 Device Lens</span></button>`;
  }

  actHtml += `<button class="bham-btn-secondary" onclick="switchMainView('table')"><span data-i18n="topo_btn_show_table">📋 Mostra in Tabella</span></button>`;

  actions.innerHTML = actHtml;
  inspector.classList.remove("hidden");
}

function closeTopologyInspector() {
  const inspector = document.getElementById("topology-inspector");
  if (inspector) inspector.classList.add("hidden");
  topoState.selectedNodeId = null;
  document.querySelectorAll(".topo-node.selected").forEach(el => el.classList.remove("selected"));
}

function exportTopologySVG() {
  const svg = document.getElementById("topology-svg");
  if (!svg) return;

  const clone = svg.cloneNode(true);
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");

  const styleEl = document.createElement("style");
  styleEl.textContent = `
    .topo-node-card { fill: #ffffff; stroke: #cbd5e1; stroke-width: 1.5; rx: 7; ry: 7; }
    .topo-node-title { font-family: sans-serif; font-size: 11.5px; font-weight: bold; fill: #0f172a; }
    .topo-node-sub { font-family: monospace; font-size: 9.5px; fill: #64748b; }
    .topo-link { fill: none; stroke-width: 1.8; stroke-linecap: round; }
    .link-serial { stroke: #f59e0b; }
    .link-ethernet { stroke: #10b981; }
    .link-modbus { stroke: #0284c7; }
    .link-bacnet { stroke: #8b5cf6; }
    .link-knx { stroke: #ea580c; }
    .link-arp { stroke: #10b981; stroke-dasharray: 4 3; }
    .link-system { stroke: #64748b; }
    .topo-accent-host { fill: #2563eb; }
    .topo-accent-serial { fill: #d97706; }
    .topo-accent-nic { fill: #059669; }
    .topo-accent-modbus { fill: #0284c7; }
    .topo-accent-bacnet { fill: #7c3aed; }
    .topo-accent-knx { fill: #c2410c; }
    .topo-accent-arp { fill: #059669; }
    .topo-grid-dot { fill: #cbd5e1; }
  `;
  clone.insertBefore(styleEl, clone.firstChild);

  const xml = new XMLSerializer().serializeToString(clone);
  const blob = new Blob([xml], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const site = (store.config?.site_name || "bham_topology").replace(/[^a-zA-Z0-9_-]/g, "_");
  const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
  a.href = url;
  a.download = `${site}_${ts}.svg`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
  log("[OK] Mappa topologica esportata con successo in formato vettoriale SVG.");
}

// ── Initialize App ────────────────────────────────────────────────────────────

function loadSavedScanParams() {
  try {
    const raw = localStorage.getItem("bham-scan-params");
    if (raw) {
      const p = JSON.parse(raw);
      if (p.slow && document.getElementById("cfg-rtu-slow")) document.getElementById("cfg-rtu-slow").value = p.slow;
      if (p.fast && document.getElementById("cfg-rtu-fast")) document.getElementById("cfg-rtu-fast").value = p.fast;
      if (p.spy && document.getElementById("cfg-spy-ids")) document.getElementById("cfg-spy-ids").value = p.spy;
      if (p.knxTimeout && document.getElementById("cfg-knx-timeout")) document.getElementById("cfg-knx-timeout").value = p.knxTimeout;
      if (p.knxMulti && document.getElementById("cfg-knx-multi")) document.getElementById("cfg-knx-multi").value = p.knxMulti;
      if (p.arpDur && document.getElementById("cfg-arp-dur")) document.getElementById("cfg-arp-dur").value = p.arpDur;
      if (p.rtuRange) {
        if (document.getElementById("cfg-rtu-id-range")) document.getElementById("cfg-rtu-id-range").value = p.rtuRange;
        setRtuRangePreset(p.rtuRange);
      }
      if (p.rtuTimeout) {
        if (document.getElementById("cfg-rtu-timeout")) document.getElementById("cfg-rtu-timeout").value = p.rtuTimeout;
        setRtuTimeoutPreset(p.rtuTimeout);
      }
      if (p.tcpPort) {
        if (document.getElementById("cfg-modbus-tcp-port")) document.getElementById("cfg-modbus-tcp-port").value = p.tcpPort;
        setTcpPortPreset(p.tcpPort);
      }
      if (p.tcpHosts) {
        if (document.getElementById("cfg-tcp-hosts")) document.getElementById("cfg-tcp-hosts").value = p.tcpHosts;
        setTcpHostPreset(p.tcpHosts);
      }
      if (p.bacnetPort) {
        if (document.getElementById("cfg-bacnet-port")) document.getElementById("cfg-bacnet-port").value = p.bacnetPort;
        setBacnetPortPreset(p.bacnetPort);
      }
      if (p.bacnetIface && document.getElementById("cfg-bacnet-iface")) {
        document.getElementById("cfg-bacnet-iface").value = p.bacnetIface;
      }
      if (p.knxPort) {
        if (document.getElementById("cfg-knx-port")) document.getElementById("cfg-knx-port").value = p.knxPort;
        setKnxPortPreset(p.knxPort);
      }
      if (p.knxIface && document.getElementById("cfg-knx-iface")) {
        document.getElementById("cfg-knx-iface").value = p.knxIface;
      }
      if (p.ipSubnet) {
        if (document.getElementById("cfg-ipscan-subnet")) document.getElementById("cfg-ipscan-subnet").value = p.ipSubnet;
        setIpScannerSubnetPreset(p.ipSubnet);
      }
      if (p.ipPorts) {
        if (document.getElementById("cfg-ipscan-ports")) document.getElementById("cfg-ipscan-ports").value = p.ipPorts;
        setIpScannerPortsPreset(p.ipPorts);
      }
      if (p.ipConcurrency) {
        if (document.getElementById("cfg-ipscan-concurrency")) document.getElementById("cfg-ipscan-concurrency").value = p.ipConcurrency;
        setIpScannerConcurrencyPreset(p.ipConcurrency);
      }
    }

    const savedTcpHosts = localStorage.getItem("bham-tcp-hosts");
    if (savedTcpHosts) {
      syncTcpHostsFromInput(savedTcpHosts);
    } else {
      const initialHosts = document.getElementById("tcp-hosts")?.value || document.getElementById("cfg-tcp-hosts")?.value || "192.168.1.1";
      const initialPort = document.getElementById("tcp-port")?.value || document.getElementById("cfg-modbus-tcp-port")?.value || "502";
      updateTcpTargetPreview(initialHosts, initialPort);
    }
    const savedTcpPort = localStorage.getItem("bham-tcp-port");
    if (savedTcpPort) {
      syncTcpPortFromInput(savedTcpPort);
    }

    const savedProf = localStorage.getItem("bham-selected-profile");
    if (savedProf && SCAN_PROFILES[savedProf]) {
      applyQuickProfile(savedProf);
    }

    const coll = localStorage.getItem("bham-console-collapsed");
    const col = document.getElementById("console-col");
    if (col) {
      if (coll === "1") {
        collapseConsole();
      } else {
        expandConsole();
      }
    }
    const savedView = localStorage.getItem("bham-main-view");
    if (savedView === "topology") {
      switchMainView("topology");
    }

    // Custom Profiles, UI density & report settings
    renderCustomProfilesList();
    loadReportConfig();
    const savedDensity = localStorage.getItem("bham-ui-density") || "comfortable";
    applyUiDensity(savedDensity);
  } catch (e) {
    console.warn("Failed to load saved scan params:", e);
  }
}

// ── Session Diff ("Prima vs Dopo") Engine ─────────────────────────────────────

let _diffSessionsList = [];
let _lastDiffResult = null;
let _diffProtoFilter = "all";
let _diffStatusFilter = "all";
let _diffSearchTerm = "";

function filterDiffSearch(val) {
  _diffSearchTerm = (val || "").trim().toLowerCase();
  renderDiffTable();
}

function escapeDiffHTML(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

async function openDiffModal() {
  const modal = document.getElementById("diff-modal");
  if (!modal) return;
  modal.style.display = "flex";

  const baseSelect = document.getElementById("diff-baseline-select");
  const targetSelect = document.getElementById("diff-target-select");
  if (!baseSelect || !targetSelect) return;

  baseSelect.innerHTML = `<option value="">Caricamento sessioni...</option>`;
  targetSelect.innerHTML = `<option value="__live__">⚡ Stato Attivo Attuale (Live)</option>`;

  try {
    const list = await fetch(`${API}/saved-sessions/list`).then(r => r.json());
    _diffSessionsList = list || [];

    if (!_diffSessionsList.length) {
      baseSelect.innerHTML = `<option value="">Nessuna sessione salvata trovata in archivio</option>`;
      targetSelect.innerHTML = `<option value="__live__">⚡ Stato Attivo Attuale (Live)</option>`;
      return;
    }

    baseSelect.innerHTML = _diffSessionsList.map(s => {
      const counts = s.device_counts || {};
      const devBadge = `(MB:${counts.modbus || 0} BN:${counts.bacnet || 0} KNX:${counts.knx || 0} IP:${counts.ip_hosts || 0})`;
      const dt = s.saved_at ? s.saved_at.substring(0, 19).replace('T', ' ') : '';
      return `<option value="${escapeHtml(s.filename)}">${escapeHtml(s.name)} [${escapeHtml(dt)}] ${devBadge}</option>`;
    }).join("");

    targetSelect.innerHTML = `
      <option value="__live__">⚡ Stato Attivo Attuale (Live State)</option>
      ${_diffSessionsList.map(s => {
        const counts = s.device_counts || {};
        const devBadge = `(MB:${counts.modbus || 0} BN:${counts.bacnet || 0} KNX:${counts.knx || 0} IP:${counts.ip_hosts || 0})`;
        const dt = s.saved_at ? s.saved_at.substring(0, 19).replace('T', ' ') : '';
        return `<option value="${escapeHtml(s.filename)}">${escapeHtml(s.name)} [${escapeHtml(dt)}] ${devBadge}</option>`;
      }).join("")}
    `;

    if (_lastDiffResult) {
      displayDiffResults(_lastDiffResult);
    }
  } catch (err) {
    console.error("Errore caricamento sessioni per diff:", err);
    baseSelect.innerHTML = `<option value="">Errore caricamento: ${escapeHtml(err.message)}</option>`;
  }
}

async function openDiffModalForSession(filename) {
  closeSettingsModal();
  await openDiffModal();
  const baseSelect = document.getElementById("diff-baseline-select");
  const targetSelect = document.getElementById("diff-target-select");
  if (baseSelect) baseSelect.value = filename;
  if (targetSelect) targetSelect.value = "__live__";
  await runSessionDiff();
}

function closeDiffModal() {
  const modal = document.getElementById("diff-modal");
  if (modal) modal.style.display = "none";
}

async function runSessionDiff() {
  const baseSelect = document.getElementById("diff-baseline-select");
  const targetSelect = document.getElementById("diff-target-select");
  const btn = document.getElementById("btn-run-diff");
  if (!baseSelect || !targetSelect) return;

  const baseline_filename = baseSelect.value;
  const target_filename = targetSelect.value;

  if (!baseline_filename) {
    alert("Seleziona una sessione di Baseline valida.");
    return;
  }

  const oldBtnHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<svg class="bham-svg-sm bham-spin" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" stroke-width="2"></circle></svg> Calcolo in corso...`;
  }

  try {
    const res = await postAPI("/sessions/diff", {
      baseline_filename: baseline_filename,
      target_filename: target_filename === "__live__" ? null : target_filename,
    });

    if (res && res.summary) {
      _lastDiffResult = res;
      displayDiffResults(res);
      log(`[OK] [DIFF] Confronto completato: +${res.summary.total.added} aggiunti, -${res.summary.total.removed} rimossi, ~${res.summary.total.modified} modificati.`);
    } else {
      alert("Errore durante il calcolo del confronto: risposta non valida.");
    }
  } catch (err) {
    console.error("Errore calcolo diff:", err);
    alert(`Errore calcolo diff: ${err.message}`);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = oldBtnHtml;
    }
  }
}

function displayDiffResults(res) {
  const banner = document.getElementById("diff-summary-banner");
  const filterToolbar = document.getElementById("diff-filter-toolbar");
  const prompt = document.getElementById("diff-empty-prompt");
  const table = document.getElementById("diff-data-table");
  const btnCsv = document.getElementById("btn-export-diff-csv");
  const btnJson = document.getElementById("btn-export-diff-json");

  if (banner) banner.style.display = "flex";
  if (filterToolbar) filterToolbar.style.display = "flex";
  if (prompt) prompt.style.display = "none";
  if (table) table.style.display = "table";
  if (btnCsv) btnCsv.style.display = "inline-flex";
  if (btnJson) btnJson.style.display = "inline-flex";

  const tot = res.summary?.total || {};
  const setTxt = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.textContent = val !== undefined ? val : 0;
  };

  setTxt("diff-stat-added", tot.added);
  setTxt("diff-stat-removed", tot.removed);
  setTxt("diff-stat-modified", tot.modified);
  setTxt("diff-stat-unchanged", tot.unchanged);

  renderDiffTable();
}

function setDiffProtoFilter(proto) {
  _diffProtoFilter = proto;
  const tabs = document.querySelectorAll("#diff-filter-toolbar .bham-tabs .bham-tab");
  tabs.forEach(tab => {
    const id = tab.id;
    if (
      (proto === "all" && id === "diff-tab-all") ||
      (proto === "modbus" && id === "diff-tab-modbus") ||
      (proto === "bacnet" && id === "diff-tab-bacnet") ||
      (proto === "knx" && id === "diff-tab-knx") ||
      (proto === "ip_host" && id === "diff-tab-hosts")
    ) {
      tab.classList.add("active");
    } else {
      tab.classList.remove("active");
    }
  });
  renderDiffTable();
}

function setDiffStatusFilter(status) {
  _diffStatusFilter = status;
  const btns = document.querySelectorAll(".bham-diff-status-btn");
  btns.forEach(btn => {
    if (btn.id === `diff-status-${status}`) {
      btn.classList.add("active");
    } else {
      btn.classList.remove("active");
    }
  });
  renderDiffTable();
}

function renderDiffTable() {
  const tbody = document.getElementById("diff-data-tbody");
  if (!tbody || !_lastDiffResult) return;

  let items = _lastDiffResult.items || [];

  if (_diffProtoFilter !== "all") {
    items = items.filter(it => it.protocol === _diffProtoFilter);
  }

  if (_diffStatusFilter !== "all") {
    items = items.filter(it => it.status === _diffStatusFilter);
  }

  if (_diffSearchTerm) {
    items = items.filter(it => {
      const matchId = (it.identifier || "").toLowerCase().includes(_diffSearchTerm);
      const matchLbl = (it.label || "").toLowerCase().includes(_diffSearchTerm);
      const matchProto = (it.protocol || "").toLowerCase().includes(_diffSearchTerm);
      const matchChanges = it.changes && it.changes.some(ch => (ch.description || ch.field || "").toLowerCase().includes(_diffSearchTerm));
      return matchId || matchLbl || matchProto || matchChanges;
    });
  }

  if (!items.length) {
    tbody.innerHTML = `<tr><td colspan="4" class="text-dim" style="text-align:center;padding:20px">Nessuna periferica corrisponde ai filtri selezionati.</td></tr>`;
    return;
  }

  tbody.innerHTML = items.map(it => {
    let protoBadge = `<span class="badge" style="font-size:10px">${it.protocol.toUpperCase()}</span>`;
    if (it.protocol === "modbus") protoBadge = `<span class="badge badge-modbus" style="font-size:10px">MODBUS</span>`;
    else if (it.protocol === "bacnet") protoBadge = `<span class="badge badge-bacnet" style="font-size:10px">BACNET</span>`;
    else if (it.protocol === "knx") protoBadge = `<span class="badge badge-knx" style="font-size:10px">KNX</span>`;
    else if (it.protocol === "ip_host") protoBadge = `<span class="badge badge-arp" style="font-size:10px">ARP HOST</span>`;

    let statusBadge = "";
    if (it.status === "added") {
      statusBadge = `<span class="bham-diff-badge bham-diff-badge-added">🟢 + NUOVO</span>`;
    } else if (it.status === "removed") {
      statusBadge = `<span class="bham-diff-badge bham-diff-badge-removed">🔴 - ASSENTE</span>`;
    } else if (it.status === "modified") {
      statusBadge = `<span class="bham-diff-badge bham-diff-badge-modified">🟡 ~ MODIFICATO</span>`;
    } else {
      statusBadge = `<span class="bham-diff-badge bham-diff-badge-unchanged">⚪ = INVARIATO</span>`;
    }

    let detailsHtml = "";
    if (it.status === "modified" && it.changes && it.changes.length) {
      detailsHtml = it.changes.map(ch => {
        const desc = ch.description || ch.field;
        const oldVal = ch.baseline !== null && ch.baseline !== undefined ? JSON.stringify(ch.baseline) : "—";
        const newVal = ch.target !== null && ch.target !== undefined ? JSON.stringify(ch.target) : "—";

        if (ch.field === "commissioning_status") {
          const pill = (st) => {
            if (st === "ok") return `<span class="bham-comm-pill bham-comm-pill-ok" style="font-size:10px;padding:1px 6px">🟢 Conforme (OK)</span>`;
            if (st === "warning") return `<span class="bham-comm-pill bham-comm-pill-warn" style="font-size:10px;padding:1px 6px">🟡 Con Riserva</span>`;
            if (st === "failed") return `<span class="bham-comm-pill bham-comm-pill-fail" style="font-size:10px;padding:1px 6px">🔴 Non Conforme</span>`;
            return `<span class="bham-comm-pill bham-comm-pill-pending" style="font-size:10px;padding:1px 6px">⚪ Non Testato</span>`;
          };
          return `
            <div class="bham-diff-change-item" style="display:flex;align-items:center;gap:6px;margin:2px 0">
              <b>📋 Esito Collaudo</b>: ${pill(ch.baseline)} ➔ ${pill(ch.target)}
            </div>
          `;
        }

        if (ch.field.startsWith("reg_") || ch.field === "registers_values") {
          return `
            <div class="bham-diff-change-item" style="margin:2px 0">
              <b style="color:var(--bham-color-modbus)">📊 ${escapeDiffHTML(desc)}</b>:
              <span class="bham-diff-change-val-old">${escapeDiffHTML(oldVal)}</span>
              ➔
              <span class="bham-diff-change-val-new" style="font-weight:700">${escapeDiffHTML(newVal)}</span>
            </div>
          `;
        }

        return `
          <div class="bham-diff-change-item" style="margin:2px 0">
            <b>${escapeDiffHTML(desc)}</b>:
            <span class="bham-diff-change-val-old">${escapeDiffHTML(oldVal)}</span>
            ➔
            <span class="bham-diff-change-val-new">${escapeDiffHTML(newVal)}</span>
          </div>
        `;
      }).join("");
    } else if (it.status === "added") {
      const td = it.target_data || {};
      const parts = [];
      if (td.ip) parts.push(`IP: ${td.ip}`);
      if (td.tcp_port) parts.push(`Porta: ${td.tcp_port}`);
      if (td.serial_params) parts.push(`Seriale: ${td.serial_params.port} @ ${td.serial_params.baudrate}bps`);
      if (td.address) parts.push(`Addr: ${td.address}`);
      if (td.individual_address) parts.push(`Indirizzo KNX: ${td.individual_address}`);
      if (td.vendor_name) parts.push(`Costruttore: ${td.vendor_name}`);
      if (td.model_name) parts.push(`Modello: ${td.model_name}`);
      if (td.mac) parts.push(`MAC: ${td.mac}`);
      detailsHtml = `<span class="text-dim" style="font-size:11px">${escapeDiffHTML(parts.join(" | ") || "Apparato rilevato nella nuova scansione")}</span>`;
    } else if (it.status === "removed") {
      const bd = it.baseline_data || {};
      const parts = [];
      if (bd.ip) parts.push(`IP: ${bd.ip}`);
      if (bd.tcp_port) parts.push(`Porta: ${bd.tcp_port}`);
      if (bd.serial_params) parts.push(`Seriale: ${bd.serial_params.port} @ ${bd.serial_params.baudrate}bps`);
      if (bd.address) parts.push(`Addr: ${bd.address}`);
      if (bd.individual_address) parts.push(`Indirizzo KNX: ${bd.individual_address}`);
      if (bd.vendor_name) parts.push(`Costruttore: ${bd.vendor_name}`);
      if (bd.model_name) parts.push(`Modello: ${bd.model_name}`);
      if (bd.mac) parts.push(`MAC: ${bd.mac}`);
      detailsHtml = `<span class="text-dim" style="font-size:11px;color:#ef4444">${escapeDiffHTML(parts.join(" | ") || "Non risponde più alle richieste o scollegato")}</span>`;
    } else {
      detailsHtml = `<span class="text-dim" style="font-size:11px">Configurazione e parametri identici.</span>`;
    }

    return `
      <tr>
        <td>${protoBadge}</td>
        <td>
          <div style="font-weight:600;font-size:12px">${escapeDiffHTML(it.identifier)}</div>
          <div class="text-dim" style="font-size:10.5px">${escapeDiffHTML(it.label)}</div>
        </td>
        <td style="text-align:center">${statusBadge}</td>
        <td>${detailsHtml}</td>
      </tr>
    `;
  }).join("");
}

function exportDiffCSV() {
  if (!_lastDiffResult || !_lastDiffResult.items) return;
  const headers = ["Protocollo", "Identificatore", "Etichetta", "Stato", "Dettagli"];
  const rows = _lastDiffResult.items.map(it => {
    let details = "";
    if (it.changes && it.changes.length) {
      details = it.changes.map(c => `${c.description || c.field}: ${c.baseline} -> ${c.target}`).join(" ; ");
    } else if (it.status === "added") {
      details = "Nuovo apparato";
    } else if (it.status === "removed") {
      details = "Apparato offline o rimosso";
    } else {
      details = "Invariato";
    }
    return [it.protocol, it.identifier, it.label, it.status, details];
  });
  downloadCsv(headers, rows, `bham_session_diff_${new Date().toISOString().replace(/[:.]/g, "-").substring(0, 19)}.csv`);
}

function exportDiffJSON() {
  if (!_lastDiffResult) return;
  const jsonStr = JSON.stringify(_lastDiffResult, null, 2);
  const blob = new Blob([jsonStr], { type: "application/json;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const ts = new Date().toISOString().replace(/[:.]/g, "-").substring(0, 19);
  a.href = url;
  a.download = `bham_session_diff_${ts}.json`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

// ── BBMD (BACnet Broadcast Management Device) Diagnostics ────────────────────

function toggleBBMDBox() {
  const drawer = document.getElementById("bbmd-fields-drawer");
  const chevron = document.getElementById("bbmd-toggle-chevron");
  if (!drawer) return;
  const isHidden = drawer.style.display === "none";
  drawer.style.display = isHidden ? "block" : "none";
  if (chevron) chevron.textContent = isHidden ? "▼" : "▶";
}

function openBBMDModal() {
  const defaultIp = document.getElementById("bbmd-ip")?.value.trim() || "";
  const defaultPort = document.getElementById("bbmd-port")?.value.trim() || "47808";

  const modalIp = document.getElementById("modal-bbmd-ip");
  const modalPort = document.getElementById("modal-bbmd-port");
  if (modalIp && !modalIp.value && defaultIp) modalIp.value = defaultIp;
  if (modalPort && !modalPort.value && defaultPort) modalPort.value = defaultPort;

  const modal = document.getElementById("bbmd-modal");
  if (modal) modal.style.display = "flex";
  if (modalIp && modalIp.value) {
    fetchBBMDTables();
  }
}

function closeBBMDModal() {
  const m = document.getElementById("bbmd-modal");
  if (m) m.style.display = "none";
}

async function fetchBBMDTables() {
  const ipInput = document.getElementById("modal-bbmd-ip");
  const portInput = document.getElementById("modal-bbmd-port");
  const ip = ipInput?.value.trim();
  const port = parseInt(portInput?.value) || 47808;

  if (!ip) {
    alert(window.t ? window.t("bbmd_missing_ip_alert") : "Inserisci un indirizzo IP valido per il router BBMD.");
    return;
  }

  // Sincronizza anche il campo nella sidebar se vuoto
  const sideIp = document.getElementById("bbmd-ip");
  if (sideIp && !sideIp.value) sideIp.value = ip;

  const btn = document.getElementById("btn-modal-query-bbmd");
  const statusMsg = document.getElementById("bbmd-status-msg");
  if (btn) btn.disabled = true;
  if (statusMsg) {
    statusMsg.style.display = "block";
    statusMsg.innerHTML = `<span style="color:var(--text-muted)">Interrogazione tabelle BBMD in corso (${escapeHtml(ip)}:${port})...</span>`;
  }

  try {
    const res = await fetch(`/api/v1/bacnet/bbmd/tables?bbmd_ip=${encodeURIComponent(ip)}&bbmd_port=${port}&timeout=3.5`);
    const data = await res.json();
    renderBBMDTables(data);
  } catch (err) {
    console.error("Errore lettura tabelle BBMD:", err);
    if (statusMsg) {
      statusMsg.innerHTML = `<span style="color:var(--accent-danger)">Errore di comunicazione: ${escapeHtml(err.message || err)}</span>`;
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

function renderBBMDTables(data) {
  const statusMsg = document.getElementById("bbmd-status-msg");
  const bdtTbody = document.getElementById("bbmd-bdt-tbody");
  const fdtTbody = document.getElementById("bbmd-fdt-tbody");
  const bdtCount = document.getElementById("bbmd-bdt-count");
  const fdtCount = document.getElementById("bbmd-fdt-count");

  const bdtList = data?.bdt || [];
  const fdtList = data?.fdt || [];

  if (bdtCount) bdtCount.textContent = `${bdtList.length} peer`;
  if (fdtCount) fdtCount.textContent = `${fdtList.length} dev`;

  if (statusMsg) {
    if (data.error) {
      statusMsg.innerHTML = `<span style="color:var(--accent-warning)">Avviso BBMD: ${escapeHtml(data.error)}</span>`;
      statusMsg.style.display = "block";
    } else if (bdtList.length === 0 && fdtList.length === 0) {
      statusMsg.innerHTML = `<span style="color:var(--text-muted)">Nessuna voce presente o risposta BVLL vuota dal nodo ${escapeHtml(data.bbmd_ip)}.</span>`;
      statusMsg.style.display = "block";
    } else {
      statusMsg.innerHTML = `<span style="color:var(--accent-success)">Tabelle lette con successo da ${escapeHtml(data.bbmd_ip)}:${escapeHtml(data.bbmd_port)}</span>`;
      statusMsg.style.display = "block";
    }
  }

  if (bdtTbody) {
    if (bdtList.length === 0) {
      bdtTbody.innerHTML = `<tr><td colspan="4" style="text-align:center; color:var(--text-muted); padding:14px;">Nessun peer router BBMD configurato nella tabella BDT.</td></tr>`;
    } else {
      bdtTbody.innerHTML = bdtList.map(entry => `
        <tr>
          <td class="cell-mono cell-text-main" style="font-weight:600">${escapeHtml(entry.ip)}</td>
          <td class="cell-mono cell-text-dim">${escapeHtml(entry.port)}</td>
          <td class="cell-mono cell-text-muted">${escapeHtml(entry.broadcast_mask)}</td>
          <td style="text-align:center"><span class="bham-badge-proto proto-bacnet">Peer BDT</span></td>
        </tr>
      `).join("");
    }
  }

  if (fdtTbody) {
    if (fdtList.length === 0) {
      fdtTbody.innerHTML = `<tr><td colspan="4" style="text-align:center; color:var(--text-muted); padding:14px;">Nessun Foreign Device attualmente registrato nella tabella FDT.</td></tr>`;
    } else {
      fdtTbody.innerHTML = fdtList.map(entry => `
        <tr>
          <td class="cell-mono color-bacnet" style="font-weight:600">${escapeHtml(entry.ip)}</td>
          <td class="cell-mono cell-text-dim">${escapeHtml(entry.port)}</td>
          <td class="cell-mono cell-text-muted">${escapeHtml(entry.ttl)}s</td>
          <td class="cell-mono cell-text-main" style="font-weight:600; color:var(--accent-success)">${escapeHtml(entry.remaining_time)}s</td>
        </tr>
      `).join("");
    }
  }
}

// ════════════════════════════════════════════════════════════════════════════
// SAFE MODE INTERLOCK (v0.8.0)
// ════════════════════════════════════════════════════════════════════════════
let currentSafeModeStatus = { armed: false };
let safeModeTimerInterval = null;

async function fetchSafeModeStatus() {
  try {
    const res = await fetch("/api/v1/safe-mode/status");
    if (!res.ok) return;
    const data = await res.json();
    currentSafeModeStatus = data;
    updateSafeModeUI(data);
  } catch (err) {
    console.debug("SafeMode status fetch error:", err);
  }
}

function updateSafeModeUI(status) {
  const badgeBtn = document.getElementById("btn-safe-mode");
  const badgeText = document.getElementById("safe-mode-badge-text");
  if (!badgeBtn || !badgeText) return;

  if (status.armed) {
    badgeBtn.classList.remove("bham-safe-mode-locked");
    badgeBtn.classList.add("bham-safe-mode-armed");
    const min = Math.ceil(status.remaining_minutes || 0);
    badgeText.textContent = t("safe_mode_armed_badge", { op: status.operator || "Tech", min: min });
    badgeBtn.title = `Safe Mode SBLOCCATO per ${status.operator} (${status.job_order}). Clicca per estendere o disarmare.`;

    if (status.remaining_seconds <= 120 && status.remaining_seconds > 0) {
      badgeBtn.classList.add("bham-safe-mode-expiring");
    } else {
      badgeBtn.classList.remove("bham-safe-mode-expiring");
    }
  } else {
    badgeBtn.classList.remove("bham-safe-mode-armed");
    badgeBtn.classList.remove("bham-safe-mode-expiring");
    badgeBtn.classList.add("bham-safe-mode-locked");
    badgeText.textContent = t("safe_mode_disarmed_badge");
    badgeBtn.title = "Safe Mode ATTIVO: le forzature sul campo sono bloccate per sicurezza. Clicca per sbloccare.";
  }
}

function openSafeModeModal() {
  fetchSafeModeStatus().then(() => {
    const modal = document.getElementById("modal-safe-mode");
    const armedView = document.getElementById("safe-mode-armed-view");
    const disarmedView = document.getElementById("safe-mode-disarmed-view");

    if (currentSafeModeStatus.armed) {
      if (armedView) armedView.classList.remove("hidden");
      if (disarmedView) disarmedView.classList.add("hidden");
      const opEl = document.getElementById("sm-active-op");
      const jobEl = document.getElementById("sm-active-job");
      const cdEl = document.getElementById("sm-active-countdown");
      if (opEl) opEl.textContent = currentSafeModeStatus.operator;
      if (jobEl) jobEl.textContent = currentSafeModeStatus.job_order;
      if (cdEl) {
        const m = Math.floor(currentSafeModeStatus.remaining_seconds / 60);
        const s = currentSafeModeStatus.remaining_seconds % 60;
        cdEl.textContent = `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
      }
    } else {
      if (armedView) armedView.classList.add("hidden");
      if (disarmedView) disarmedView.classList.remove("hidden");

      // Auto-fill operatore e commessa da localStorage se memorizzati
      const savedOp = localStorage.getItem("bham-sm-op");
      const savedJob = localStorage.getItem("bham-sm-job");
      const opInput = document.getElementById("sm-input-operator");
      const jobInput = document.getElementById("sm-input-job");
      if (opInput && !opInput.value && savedOp) opInput.value = savedOp;
      if (jobInput && !jobInput.value && savedJob) jobInput.value = savedJob;
    }
    if (modal) modal.classList.remove("hidden");
  });
}

function closeSafeModeModal() {
  document.getElementById("modal-safe-mode")?.classList.add("hidden");
}

async function executeArmSafeMode() {
  const op = document.getElementById("sm-input-operator")?.value.trim();
  const job = document.getElementById("sm-input-job")?.value.trim();
  const dur = parseInt(document.getElementById("sm-select-duration")?.value || "30", 10);
  const remember = document.getElementById("sm-remember-me")?.checked;

  if (!op || !job) {
    showToast("Inserire Nome Operatore e Commessa per sbloccare Safe Mode.", "warning");
    return;
  }

  try {
    const res = await fetch("/api/v1/safe-mode/arm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ operator: op, job_order: job, duration_minutes: dur }),
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Errore durante l'arm");
    }
    const data = await res.json();
    currentSafeModeStatus = data;
    updateSafeModeUI(data);

    if (remember) {
      localStorage.setItem("bham-sm-op", op);
      localStorage.setItem("bham-sm-job", job);
    }

    closeSafeModeModal();
    showToast(t("toast_safe_mode_armed", { min: dur }), "success");
  } catch (err) {
    showToast(`Errore Safe Mode: ${err.message}`, "error");
  }
}

async function executeExtendSafeMode(extraMinutes = 15) {
  try {
    const res = await fetch("/api/v1/safe-mode/extend", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ extra_minutes: extraMinutes }),
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Errore durante l'estensione");
    }
    const data = await res.json();
    currentSafeModeStatus = data;
    updateSafeModeUI(data);

    const cdEl = document.getElementById("sm-active-countdown");
    if (cdEl) {
      const m = Math.floor(data.remaining_seconds / 60);
      const s = data.remaining_seconds % 60;
      cdEl.textContent = `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
    }

    showToast(`Safe Mode prolungato di +${extraMinutes} minuti! (Totale: ${Math.ceil(data.remaining_minutes)}m)`, "success");
  } catch (err) {
    showToast(`Errore estensione Safe Mode: ${err.message}`, "error");
  }
}

function tickSafeModeCountdown() {
  if (!currentSafeModeStatus || !currentSafeModeStatus.armed) return;
  if (currentSafeModeStatus.remaining_seconds > 0) {
    currentSafeModeStatus.remaining_seconds--;
    currentSafeModeStatus.remaining_minutes = currentSafeModeStatus.remaining_seconds / 60;
  }
  const sec = currentSafeModeStatus.remaining_seconds;
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  const timeStr = `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;

  const cdEl = document.getElementById("sm-active-countdown");
  if (cdEl) cdEl.textContent = timeStr;

  const badgeBtn = document.getElementById("btn-safe-mode");
  const badgeText = document.getElementById("safe-mode-badge-text");
  if (badgeBtn && badgeText) {
    if (sec <= 120 && sec > 0) {
      badgeBtn.classList.add("bham-safe-mode-expiring");
      badgeText.textContent = `⚠️ SCADENZA IMMINENTE (${timeStr})`;
    } else {
      badgeBtn.classList.remove("bham-safe-mode-expiring");
      const minCeil = Math.ceil(sec / 60);
      badgeText.textContent = t("safe_mode_armed_badge", { op: currentSafeModeStatus.operator || "Tech", min: minCeil });
    }
  }

  if (sec <= 0) {
    fetchSafeModeStatus();
  }
}

async function executeDisarmSafeMode() {
  try {
    const res = await fetch("/api/v1/safe-mode/disarm", { method: "POST" });
    const data = await res.json();
    currentSafeModeStatus = data;
    updateSafeModeUI(data);
    closeSafeModeModal();
    showToast(t("toast_safe_mode_disarmed"), "info");
  } catch (err) {
    showToast(`Errore Disarm Safe Mode: ${err.message}`, "error");
  }
}

// ════════════════════════════════════════════════════════════════════════════
// REGISTRO MANOVRE / AUDIT JOURNAL (v0.8.0)
// ════════════════════════════════════════════════════════════════════════════
function openAuditModal() {
  document.getElementById("modal-audit")?.classList.remove("hidden");
  refreshAuditJournal();
}

function closeAuditModal() {
  document.getElementById("modal-audit")?.classList.add("hidden");
}

async function refreshAuditJournal() {
  const badgeEl = document.getElementById("audit-integrity-badge");
  const tbody = document.getElementById("audit-table-body");
  if (badgeEl) badgeEl.innerHTML = `<span class="mono text-dim">Verifica integrità SHA-256 in corso...</span>`;

  try {
    // 1. Verify integrity
    const integRes = await fetch("/api/v1/audit/verify");
    const integ = await integRes.json();
    if (badgeEl) {
      if (integ.valid) {
        badgeEl.innerHTML = `<span style="color:#10b981">${t("audit_integrity_valid")}</span> <span class="mono text-dim" style="font-size:10.5px">(${integ.total_entries} manovre firmate, hash: ${escapeHtml((integ.last_hash || '').slice(0, 10))}...)</span>`;
      } else {
        badgeEl.innerHTML = `<span style="color:#ef4444">${t("audit_integrity_invalid")}</span> <span class="mono" style="font-size:10.5px">(${escapeHtml(integ.errors.join(', '))})</span>`;
      }
    }

    // 2. Load recent entries
    const jRes = await fetch("/api/v1/audit/journal?limit=100");
    const entries = await jRes.json();
    if (!tbody) return;

    if (!entries || entries.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7" class="text-center text-dim" style="padding:16px">Nessuna manovra registrata sul bus.</td></tr>`;
      return;
    }

    tbody.innerHTML = entries.map(e => {
      const statusColor = e.status === "success" ? "#10b981" : (e.status === "interrupted" ? "#f59e0b" : "#ef4444");
      const targetStr = e.target ? (e.target.slave_id !== undefined ? `Slave #${e.target.slave_id} (R${e.target.address})` : (e.target.device_id !== undefined ? `Dev #${e.target.device_id} (${e.target.object || ''})` : JSON.stringify(e.target))) : "—";
      const valReq = e.value_requested !== undefined && e.value_requested !== null ? JSON.stringify(e.value_requested) : "—";
      const valVer = e.value_verified !== undefined && e.value_verified !== null ? JSON.stringify(e.value_verified) : "—";

      return `
        <tr>
          <td class="cell-mono" style="font-weight:700">${escapeHtml(e.entry_id)}</td>
          <td class="cell-mono text-dim">${escapeHtml(e.timestamp_iso || '')}</td>
          <td><strong style="color:var(--bham-text-main)">${escapeHtml(e.operator || '')}</strong> <span class="text-dim mono">(${escapeHtml(e.job_order || '')})</span></td>
          <td><span class="mono" style="font-weight:600">${escapeHtml(e.action || '')}</span> <span class="badge-tag">${escapeHtml(e.phase || '')}</span></td>
          <td class="cell-mono">${escapeHtml(targetStr)}</td>
          <td class="cell-mono text-dim">${escapeHtml(valReq)} &rarr; ${escapeHtml(valVer)}</td>
          <td><span style="color:${statusColor};font-weight:700;text-transform:uppercase">${escapeHtml(e.status || '')}</span></td>
        </tr>
      `;
    }).join("");
  } catch (err) {
    if (badgeEl) badgeEl.innerHTML = `<span style="color:#ef4444">Errore lettura audit: ${escapeHtml(err.message)}</span>`;
  }
}

async function exportAuditJournal() {
  try {
    const res = await fetch("/api/v1/audit/export");
    if (!res.ok) throw new Error("Errore durante esportazione audit");
    const data = await res.json();
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `bham_audit_journal_${new Date().toISOString().replace(/[:.]/g, "-")}.json`;
    a.click();
    URL.revokeObjectURL(url);
    showToast("Registro Manovre scaricato con successo!", "success");
  } catch (err) {
    showToast(`Errore esportazione: ${err.message}`, "error");
  }
}

// ════════════════════════════════════════════════════════════════════════════
// LIBRERIA PROFILI MODBUS & CUSTOM MANAGER (v0.8.0)
// ════════════════════════════════════════════════════════════════════════════
let allCachedProfiles = [];
let currentInspectedProfile = null;
let currentProfileCategory = "all";

function openProfilesModal() {
  document.getElementById("modal-profiles")?.classList.remove("hidden");
  loadProfilesLibrary("all");
}

function closeProfilesModal() {
  document.getElementById("modal-profiles")?.classList.add("hidden");
}

function filterProfilesCategory(cat) {
  currentProfileCategory = cat;
  document.querySelectorAll("[data-prof-cat]").forEach(btn => {
    if (btn.getAttribute("data-prof-cat") === cat) btn.classList.add("active");
    else btn.classList.remove("active");
  });
  renderProfilesGrid();
}

async function loadProfilesLibrary(category = "all") {
  const container = document.getElementById("profiles-grid-container");
  if (container) container.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:20px;color:var(--bham-text-dim)">Caricamento profili...</div>`;

  try {
    const res = await fetch("/api/v1/profiles");
    if (!res.ok) throw new Error("Impossibile caricare profili");
    allCachedProfiles = await res.json();
    renderProfilesGrid();
  } catch (err) {
    if (container) container.innerHTML = `<div style="grid-column:1/-1;color:#ef4444;text-align:center">Errore: ${escapeHtml(err.message)}</div>`;
  }
}

function renderProfilesGrid() {
  const container = document.getElementById("profiles-grid-container");
  if (!container) return;

  let filtered = allCachedProfiles;
  if (currentProfileCategory !== "all") {
    filtered = allCachedProfiles.filter(p => (p.category || 'custom').toLowerCase() === currentProfileCategory.toLowerCase());
  }

  if (filtered.length === 0) {
    container.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:24px;color:var(--bham-text-dim)">Nessun profilo presente in questa categoria.</div>`;
    return;
  }

  container.innerHTML = filtered.map(p => {
    const catLabel = p.category === "multimeter" ? "Multimetro" : (p.category === "energy_heat" ? "Contabilizzatore" : (p.category === "actuator_hvac" ? "Attuatore & HVAC" : "Personalizzato"));
    const deleteBtn = !p.is_builtin
      ? `<button onclick="deleteCustomProfile(${jsArg(p.id)})" class="bham-btn-secondary" style="height:26px;font-size:10.5px;color:#ef4444" title="Elimina profilo">🗑️</button>`
      : "";

    return `
      <div style="background:var(--bham-bg-sub);border:1px solid var(--bham-border);border-radius:6px;padding:12px;display:flex;flex-direction:column;justify-content:space-between">
        <div>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:6px">
            <span class="bham-badge-proto proto-modbus" style="font-size:9.5px">${catLabel}</span>
            <span class="mono text-dim" style="font-size:10.5px">${p.point_count} punti</span>
          </div>
          <h4 style="margin:8px 0 4px 0;font-size:13px;font-weight:700;color:var(--bham-text-main)">${escapeHtml(p.name)}</h4>
          <div style="font-size:11px;color:var(--bham-text-dim);margin-bottom:6px">
            <strong>${escapeHtml(p.manufacturer || '')}</strong> ${escapeHtml(p.model || '')}
          </div>
          <p style="font-size:11px;color:var(--bham-text-muted);margin:0;line-height:1.3;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">
            ${escapeHtml(p.description || '')}
          </p>
        </div>

        <div style="display:flex;gap:6px;margin-top:12px;justify-content:flex-end">
          ${deleteBtn}
          <button onclick="inspectProfile(${jsArg(p.id)})" class="bham-btn-secondary" style="height:26px;font-size:11px">
            👁️ Ispeziona
          </button>
          <button onclick="promptApplyProfile(${jsArg(p.id)})" class="bham-btn-action bham-btn-rtu" style="height:26px;font-size:11px;padding:0 10px">
            ⚡ Applica
          </button>
        </div>
      </div>
    `;
  }).join("");
}

async function inspectProfile(profileId) {
  try {
    const res = await fetch(`/api/v1/profiles/${profileId}`);
    if (!res.ok) throw new Error("Profilo non trovato");
    const p = await res.json();
    currentInspectedProfile = p;

    document.getElementById("inspect-profile-name").textContent = p.name;
    document.getElementById("inspect-profile-desc").textContent = `${p.manufacturer || ''} ${p.model || ''} – ${p.description || ''} (Baud: ${p.default_baudrate}, Parità: ${p.default_parity})`;

    const tbody = document.getElementById("inspect-profile-points-body");
    if (tbody) {
      tbody.innerHTML = (p.points || []).map(pt => `
        <tr>
          <td class="cell-mono color-modbus" style="font-weight:700">${escapeHtml(pt.address)}</td>
          <td><strong style="color:var(--bham-text-main)">${escapeHtml(pt.name)}</strong></td>
          <td class="mono text-dim">${escapeHtml(pt.type || 'holding')}</td>
          <td class="mono text-dim">${escapeHtml(pt.format || 'uint16')}</td>
          <td class="mono" style="font-weight:600">${escapeHtml(pt.unit || '—')}</td>
          <td class="mono text-dim">${escapeHtml(pt.scale)}</td>
          <td><span class="badge-tag">${escapeHtml((pt.access || 'ro').toUpperCase())}</span></td>
          <td style="color:var(--bham-text-muted)">${escapeHtml(pt.description || '')}</td>
        </tr>
      `).join("");
    }

    document.getElementById("modal-profile-inspect")?.classList.remove("hidden");
  } catch (err) {
    showToast(`Errore ispezione profilo: ${err.message}`, "error");
  }
}

function closeProfileInspectModal() {
  document.getElementById("modal-profile-inspect")?.classList.add("hidden");
}

function promptApplyCurrentProfile() {
  if (currentInspectedProfile) {
    promptApplyProfile(currentInspectedProfile.id);
  }
}

function promptApplyProfile(profileId) {
  const p = allCachedProfiles.find(x => x.id === profileId) || currentInspectedProfile;
  if (!p) return;
  currentInspectedProfile = p;

  const sub = document.getElementById("apply-profile-sub");
  if (sub) sub.textContent = `Profilo: ${p.name} (${p.point_count || p.points?.length} registri)`;

  const select = document.getElementById("apply-slave-select");
  if (select) {
    select.innerHTML = "";
    // If active modbus devices in state
    const devs = store.modbus;
    if (devs.length > 0) {
      devs.forEach(d => {
        const opt = document.createElement("option");
        opt.value = modbusKey(d);
        opt.textContent = `Slave #${d.slave_id} su ${d.ip || d.serial_params?.port || "bus"} - ${d.product_name || d.vendor_name || 'Dispositivo rilevato'}`;
        select.appendChild(opt);
      });
    } else {
      for (let i = 1; i <= 10; i++) {
        const opt = document.createElement("option");
        opt.value = i;
        opt.textContent = `Slave #${i}`;
        select.appendChild(opt);
      }
    }
  }

  document.getElementById("modal-apply-profile")?.classList.remove("hidden");
}

function closeApplyProfileModal() {
  document.getElementById("modal-apply-profile")?.classList.add("hidden");
}

async function executeApplyProfile() {
  if (!currentInspectedProfile) return;
  const ref = document.getElementById("apply-slave-select")?.value || "1";
  const dev = findDevice("modbus", ref);
  const sid = dev ? dev.slave_id : parseInt(ref, 10);

  try {
    const data = await postAPI("/profiles/apply", {
      slave_id: sid, device_key: dev ? modbusKey(dev) : null, profile_id: currentInspectedProfile.id,
    });
    if (!data || data.error) return; // già segnalato da postAPI
    closeApplyProfileModal();
    closeProfileInspectModal();
    showToast(t("toast_profile_applied", { name: data.profile_name, sid: sid, n: data.mapped_points_count }), "success");
  } catch (err) {
    showToast(`Errore applicazione: ${err.message}`, "error");
  }
}

async function deleteCustomProfile(profileId) {
  if (!confirm(`Sei sicuro di voler eliminare il profilo personalizzato '${profileId}'?`)) return;

  try {
    const res = await fetch(`/api/v1/profiles/custom/${profileId}`, { method: "DELETE" });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Errore eliminazione");
    }
    showToast("Profilo eliminato con successo", "info");
    loadProfilesLibrary(currentProfileCategory);
  } catch (err) {
    showToast(`Errore eliminazione profilo: ${err.message}`, "error");
  }
}

function openNewProfileModal() {
  const nameInput = document.getElementById("cust-prof-name");
  const mfgInput = document.getElementById("cust-prof-mfg");
  const modelInput = document.getElementById("cust-prof-model");
  const tbody = document.getElementById("cust-points-table-body");

  if (nameInput) nameInput.value = "";
  if (mfgInput) mfgInput.value = "";
  if (modelInput) modelInput.value = "";
  if (tbody) {
    tbody.innerHTML = "";
    addCustomPointRow(0, "Setpoint_Temp", "holding", "int16", "°C", 0.1);
    addCustomPointRow(1, "Actual_Temp", "holding", "int16", "°C", 0.1);
  }

  document.getElementById("modal-new-profile")?.classList.remove("hidden");
}

function closeNewProfileModal() {
  document.getElementById("modal-new-profile")?.classList.add("hidden");
}

function addCustomPointRow(addr = 0, name = "", type = "holding", format = "uint16", unit = "", scale = 1.0) {
  const tbody = document.getElementById("cust-points-table-body");
  if (!tbody) return;

  const tr = document.createElement("tr");
  tr.innerHTML = `
    <td><input type="number" class="bham-input mono cust-pt-addr" value="${addr}" style="height:26px;font-size:11px;padding:2px 4px" /></td>
    <td><input type="text" class="bham-input cust-pt-name" value="${escapeHtml(name)}" placeholder="Nome punto" style="height:26px;font-size:11px;padding:2px 4px" /></td>
    <td>
      <select class="bham-select cust-pt-type" style="height:26px;font-size:10px;padding:0 2px">
        <option value="holding" ${type === "holding" ? "selected" : ""}>Holding</option>
        <option value="input" ${type === "input" ? "selected" : ""}>Input</option>
        <option value="coil" ${type === "coil" ? "selected" : ""}>Coil</option>
        <option value="discrete" ${type === "discrete" ? "selected" : ""}>Discrete</option>
      </select>
    </td>
    <td>
      <select class="bham-select cust-pt-format" style="height:26px;font-size:10px;padding:0 2px">
        <option value="uint16" ${format === "uint16" ? "selected" : ""}>UInt16</option>
        <option value="int16" ${format === "int16" ? "selected" : ""}>Int16</option>
        <option value="float32_be" ${format === "float32_be" ? "selected" : ""}>Float32 BE</option>
        <option value="float32_le" ${format === "float32_le" ? "selected" : ""}>Float32 LE</option>
        <option value="uint32" ${format === "uint32" ? "selected" : ""}>UInt32</option>
        <option value="int32" ${format === "int32" ? "selected" : ""}>Int32</option>
        <option value="bool" ${format === "bool" ? "selected" : ""}>Bool</option>
      </select>
    </td>
    <td><input type="text" class="bham-input mono cust-pt-unit" value="${escapeHtml(unit)}" placeholder="V, A..." style="height:26px;font-size:11px;padding:2px 4px" /></td>
    <td><input type="number" step="any" class="bham-input mono cust-pt-scale" value="${scale}" style="height:26px;font-size:11px;padding:2px 4px" /></td>
    <td style="text-align:center"><button onclick="this.closest('tr').remove()" class="bham-btn-secondary" style="height:24px;width:24px;padding:0;color:#ef4444">&times;</button></td>
  `;
  tbody.appendChild(tr);
}

async function executeSaveCustomProfile() {
  const name = document.getElementById("cust-prof-name")?.value.trim();
  const mfg = document.getElementById("cust-prof-mfg")?.value.trim();
  const model = document.getElementById("cust-prof-model")?.value.trim();
  const cat = document.getElementById("cust-prof-cat")?.value || "custom";

  if (!name) {
    showToast("Il nome del dispositivo è obbligatorio.", "warning");
    return;
  }

  const rows = document.querySelectorAll("#cust-points-table-body tr");
  const points = [];
  rows.forEach(r => {
    const addr = parseInt(r.querySelector(".cust-pt-addr")?.value || "0", 10);
    const ptName = r.querySelector(".cust-pt-name")?.value.trim() || `Reg_${addr}`;
    const ptType = r.querySelector(".cust-pt-type")?.value || "holding";
    const ptFmt = r.querySelector(".cust-pt-format")?.value || "uint16";
    const ptUnit = r.querySelector(".cust-pt-unit")?.value.trim() || "";
    const ptScale = parseFloat(r.querySelector(".cust-pt-scale")?.value || "1.0");

    points.push({
      address: addr,
      name: ptName,
      type: ptType,
      format: ptFmt,
      unit: ptUnit,
      scale: ptScale,
      access: ptType === "holding" || ptType === "coil" ? "rw" : "ro",
    });
  });

  const payload = {
    name: name,
    manufacturer: mfg,
    model: model,
    category: cat,
    default_baudrate: 9600,
    default_parity: "N",
    default_stopbits: 1,
    points: points,
  };

  try {
    const res = await fetch("/api/v1/profiles/custom", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Errore salvataggio profilo");
    }
    closeNewProfileModal();
    showToast(`Profilo custom '${name}' salvato con successo!`, "success");
    loadProfilesLibrary(currentProfileCategory);
  } catch (err) {
    showToast(`Errore salvataggio: ${err.message}`, "error");
  }
}

// ── 1-Click Device Lens ───────────────────────────────────────────────────────
/** Confronto fra le schede che rispondono per lo stesso IP; vuoto se è una sola. */
function renderMacClaims(claims) {
  if (!claims || claims.length < 2) return "";
  const when = t => new Date(t).toLocaleString();
  const row = (label, value) => `<tr><td class="cell-text-dim">${label}</td>${claims.map(c =>
    `<td class="mono">${escapeHtml(value(c) || "non rilevato")}</td>`).join("")}</tr>`;
  return `
    <div style="border:1px solid #ef4444;border-radius:6px;padding:12px;margin-bottom:12px">
      <div style="font-weight:700;font-size:12.5px;color:#ef4444;margin-bottom:6px">⚠ ${claims.length} MAC diversi rispondono per questo IP</div>
      <table style="width:100%;font-size:11.5px">
        ${row("MAC", c => c.mac)}
        ${row("Produttore", c => c.vendor)}
        ${row("Nome", c => c.hostname)}
        ${row("Porte", c => (c.open_ports || []).join(", "))}
        ${row("Prima volta", c => when(c.first_seen))}
        ${row("Ultima volta", c => when(c.last_seen))}
        ${row("Avvistamenti", c => String(c.sightings))}
      </table>
    </div>
  `;
}

function openDeviceLens(ip) {
  const host = store.hosts.find(h => h.ip === ip) || { ip };
  const modal = document.getElementById("modal-device-lens");
  if (!modal) return;

  const titleEl = document.getElementById("lens-device-title");
  const subEl = document.getElementById("lens-device-sub");
  const bodyEl = document.getElementById("lens-body");

  const vendorName = host.vendor || guessOuiVendor(host.mac);
  titleEl.innerHTML = `<span>1-Click Device Lens:</span> <span class="mono color-network">${escapeHtml(ip)}</span>`;
  subEl.textContent = `Identità hardware, porte BACS, documentazione tecnica e profili.`;

  // Ricerca correlazioni
  const mbDevs = store.modbus.filter(m => m.ip === ip);
  const bnDevs = store.bacnet.filter(b => b.address && b.address.includes(ip));

  const queryTerms = [vendorName !== "Dispositivo Ethernet" && vendorName !== "Generico" ? vendorName : "", host.hostname || "", "manual datasheet pdf"].filter(Boolean).join(" ");

  let mbHtml = "";
  if (mbDevs.length > 0) {
    mbHtml = `
      <div style="background:var(--bg-hover);padding:10px;border-radius:6px;border:1px solid var(--border-color);margin-top:10px">
        <div style="font-weight:600;font-size:12px;color:var(--bham-modbus);margin-bottom:6px">⚡ Dispositivi Modbus Associati:</div>
        ${mbDevs.map(m => `
          <div style="font-size:11.5px;margin-bottom:4px">
            • <b>Slave #${m.slave_id}</b>: ${escapeHtml(m.product_name || m.vendor_name || "Modbus Node")} 
            (${Object.keys(m.registers || {}).length} registri mappati)
          </div>
        `).join("")}
      </div>
    `;
  }

  let servicesList = "";
  if (host.services && Object.keys(host.services).length > 0) {
    servicesList = Object.entries(host.services).map(([port, name]) => `
      <div style="display:flex;justify-content:space-between;padding:4px 0;border-bottom:1px solid var(--border-color);font-size:11.5px">
        <span class="mono">TCP/${escapeHtml(port)}</span>
        <span style="font-weight:600">${escapeHtml(name)}</span>
        <span class="bham-service-tag tag-web">ATTIVO</span>
      </div>
    `).join("");
  } else {
    servicesList = `<div class="cell-text-dim" style="font-size:11.5px;padding:6px 0">Nessun servizio BACS rilevato su porte standard.</div>`;
  }

  bodyEl.innerHTML = `
    ${renderMacClaims(host.mac_claims)}
    <button type="button" onclick="probeCards(${jsArg(ip)})" class="bham-action-btn-sm" style="margin-bottom:12px" title="Interroga separatamente ogni MAC che risponde per questo IP">🔎 Verifica quali schede rispondono</button>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
      <!-- Identità Hardware -->
      <div style="background:var(--bg-hover);padding:12px;border-radius:6px;border:1px solid var(--border-color)">
        <div style="font-weight:700;font-size:12.5px;margin-bottom:8px;color:var(--text-main)">📋 Identità e Rete</div>
        <div style="font-size:11.5px;display:flex;flex-direction:column;gap:6px">
          <div><span class="cell-text-dim">Indirizzo IP:</span> <b class="mono">${escapeHtml(ip)}</b></div>
          <div><span class="cell-text-dim">MAC Address:</span> <span class="mono">${escapeHtml(host.mac || "—")}</span></div>
          <div><span class="cell-text-dim">Produttore (OUI):</span> <b style="color:var(--bham-modbus)">${escapeHtml(vendorName)}</b></div>
          <div><span class="cell-text-dim">Hostname:</span> <b>${escapeHtml(host.hostname || "—")}</b> ${host.hostname_source ? `(${escapeHtml(host.hostname_source)})` : ""}</div>
          <div><span class="cell-text-dim">Latenza:</span> <span class="mono">${host.response_time_ms ? host.response_time_ms + " ms" : "—"}</span></div>
        </div>
      </div>

      <!-- Servizi e Porte BACS -->
      <div style="background:var(--bg-hover);padding:12px;border-radius:6px;border:1px solid var(--border-color)">
        <div style="font-weight:700;font-size:12.5px;margin-bottom:8px;color:var(--text-main)">🔌 Servizi BACS Rilevati</div>
        ${servicesList}
      </div>
    </div>

    ${mbHtml}

    <!-- Sezione Documentale 1-Click -->
    <div style="margin-top:14px;background:rgba(2,132,199,0.06);border:1px solid rgba(2,132,199,0.25);padding:12px;border-radius:6px">
      <div style="font-weight:700;font-size:12.5px;color:var(--bham-modbus);margin-bottom:4px">📚 Ricerca Documentale 1-Click</div>
      <p style="font-size:11.5px;color:var(--text-dim);margin:0 0 10px 0">
        Apri immediatamente una ricerca mirata online per schede tecniche, schemi d'inserzione e manuali di configurazione PDF.
      </p>
      <div style="display:flex;gap:8px;align-items:center">
        <input id="lens-query-input" type="text" class="bham-input" style="flex:1" value="${escapeHtml(queryTerms)}" />
        <button onclick="executeLensSearch()" class="bham-btn-action bham-btn-rtu" style="width:auto;padding:0 16px;white-space:nowrap">
          🌐 Cerca Manuale PDF
        </button>
      </div>
    </div>

    <!-- Sezione Associazione Profilo Modbus -->
    <div style="margin-top:14px;background:var(--bg-hover);border:1px solid var(--border-color);padding:12px;border-radius:6px">
      <div style="font-weight:700;font-size:12.5px;margin-bottom:4px">⚡ Associazione Rapida Profilo Modbus</div>
      <p style="font-size:11.5px;color:var(--text-dim);margin:0 0 10px 0">
        Associa istantaneamente la mappa registri ufficiale del produttore a questo host.
      </p>
      <div style="display:flex;gap:8px;align-items:center">
        <select id="lens-profile-select" class="bham-input" style="flex:1">
          <option value="">Seleziona profilo Modbus dalla libreria...</option>
        </select>
        <button onclick="executeLensApplyProfile(${jsArg(ip)})" class="bham-action-btn-sm" style="background:var(--bham-modbus);color:#fff;padding:6px 14px;font-weight:600">
          Applica
        </button>
      </div>
    </div>

    <div style="display:flex;justify-content:flex-end;margin-top:16px">
      <button onclick="closeDeviceLensModal()" class="bham-btn-secondary" style="width:auto;padding:0 20px">Chiudi</button>
    </div>
  `;

  modal.classList.remove("hidden");

  // I profili offerti sono quelli davvero presenti in libreria.
  fetch(`${API}/profiles`).then(r => r.json()).then(list => {
    const select = document.getElementById("lens-profile-select");
    for (const p of list) select?.add(new Option(`${p.manufacturer || ""} ${p.name}`.trim(), p.id));
  }).catch(() => {});
}

function closeDeviceLensModal() {
  document.getElementById("modal-device-lens")?.classList.add("hidden");
}

function executeLensSearch() {
  const q = document.getElementById("lens-query-input")?.value.trim();
  if (q) {
    window.open(`https://www.google.com/search?q=${encodeURIComponent(q)}`, "_blank");
  }
}

async function executeLensApplyProfile(ip) {
  const profileKey = document.getElementById("lens-profile-select")?.value;
  if (!profileKey) {
    showToast("Seleziona prima un profilo dalla lista!", "warning");
    return;
  }
  const devs = store.modbus.filter(d => d.ip === ip);
  if (devs.length !== 1) {
    showToast(devs.length
      ? `Su ${ip} rispondono ${devs.length} slave: applicare il profilo dalla libreria, scegliendo quale.`
      : `Nessun dispositivo Modbus rilevato su ${ip}: eseguire prima la scansione Modbus TCP.`, "warning", 6000);
    return;
  }
  const res = await postAPI("/profiles/apply", {
    slave_id: devs[0].slave_id, device_key: modbusKey(devs[0]), profile_id: profileKey,
  });
  if (!res || res.error) return;
  showToast(`Profilo «${res.profile_name}» applicato allo slave ${res.slave_id} di ${ip}.`, "success");
  closeDeviceLensModal();
}

// ── BACS Discovery Wizard ────────────────────────────────────────────────────
let _wizardCurrentStep = 1;

function openWizardModal() {
  _wizardCurrentStep = 1;
  wizardGoToStep(1);
  const modal = document.getElementById("modal-discovery-wizard");
  if (modal) modal.classList.remove("hidden");
  wizardPopulateHardware();
}

function closeWizardModal() {
  document.getElementById("modal-discovery-wizard")?.classList.add("hidden");
}

function wizardGoToStep(step) {
  _wizardCurrentStep = step;
  for (let i = 1; i <= 4; i++) {
    const sEl = document.getElementById(`wz-step-${i}`);
    const nEl = document.getElementById(`wz-step-node-${i}`);
    if (sEl) sEl.style.display = i === step ? "block" : "none";
    if (nEl) {
      nEl.classList.remove("active", "completed");
      if (i === step) nEl.classList.add("active");
      else if (i < step) nEl.classList.add("completed");
    }
  }
}

async function wizardPopulateHardware() {
  try {
    const [ifacesData, portsData] = await Promise.all([
      fetch(`${API}/setup/network-interfaces`).then(r => r.json()).catch(() => ({ interfaces: [] })),
      fetch(`${API}/setup/serial-ports`).then(r => r.json()).catch(() => []),
    ]);

    const ifaceSel = document.getElementById("wz-select-iface");
    const subnetInp = document.getElementById("wz-input-subnet");
    if (ifaceSel && ifacesData.interfaces) {
      ifaceSel.innerHTML = ifacesData.interfaces.map(iface => {
        const ip = iface.ip || "";
        return `<option value="${escapeHtml(iface.name)}" data-ip="${escapeHtml(ip)}">${escapeHtml(iface.name)} (${escapeHtml(ip || "Nessun IP")})</option>`;
      }).join("");

      if (ifacesData.interfaces.length > 0) {
        const firstIp = ifacesData.interfaces[0].ip;
        if (firstIp && firstIp.includes(".")) {
          const base = firstIp.substring(0, firstIp.lastIndexOf("."));
          if (subnetInp) subnetInp.value = `${base}.0/24`;
        }
      }
    }

    const portSel = document.getElementById("wz-select-port");
    if (portSel && Array.isArray(portsData)) {
      portSel.innerHTML = portsData.map(p => {
        const isRs485 = p.rs485_likely;
        const tag = isRs485 ? " ⭐ [RS485 Rilevato]" : "";
        return `<option value="${escapeHtml(p.port)}">${escapeHtml(p.port)} - ${escapeHtml(p.description || "Seriale")}${tag}</option>`;
      }).join("");
    }
  } catch (err) {
    console.warn("Errore popolamento hardware wizard:", err);
  }
}

function wizardOnIfaceChanged() {
  const ifaceSel = document.getElementById("wz-select-iface");
  const subnetInp = document.getElementById("wz-input-subnet");
  if (!ifaceSel || !subnetInp) return;
  const opt = ifaceSel.selectedOptions[0];
  const ip = opt?.getAttribute("data-ip");
  if (ip && ip.includes(".")) {
    const base = ip.substring(0, ip.lastIndexOf("."));
    subnetInp.value = `${base}.0/24`;
  }
}

function wizardUpdateStatus(msg) {
  const box = document.getElementById("wz-status-box");
  if (box) {
    box.innerHTML += `<div>${new Date().toLocaleTimeString()} - ${escapeHtml(msg)}</div>`;
    box.scrollTop = box.scrollHeight;
  }
}

async function wizardScanRTU(baudrates, parities, ids) {
  const port = document.getElementById("wz-select-port")?.value || "";
  const res = await postAPI("/scan/modbus/rtu", { port, baudrates, parities, stopbits: [1], id_range: ids });
  if (!res?.session_id) {
    wizardUpdateStatus(`❌ Scansione RS485 non avviata: ${res?.error || "nessuna risposta dal servizio"}`);
    return null;
  }
  const outcome = await waitForSession(res.session_id);
  if (outcome !== "completed") {
    wizardUpdateStatus(outcome === "aborted" ? "Scansione RS485 interrotta." : "❌ Scansione RS485 terminata con errore.");
    return null;
  }
  return store.modbus.filter(d => d.serial_params?.port === port).length;
}

async function wizardStartExecution() {
  const doIP = document.getElementById("wz-chk-ip")?.checked;
  const doSerial = document.getElementById("wz-chk-serial")?.checked;
  const subnet = document.getElementById("wz-input-subnet")?.value.trim() || "192.168.1.0/24";
  const port = document.getElementById("wz-select-port")?.value || "";
  const baud = parseInt(document.getElementById("wz-baudrate")?.value) || 9600;
  const range = document.getElementById("wz-range")?.value.trim() || "1-32";
  const adaptiveFallback = document.getElementById("wz-adaptive-fallback")?.checked;
  const ids = parseIdRange(range);
  if (doSerial && port && !ids.length) {
    showToast("Range ID non valido: usare ad esempio «1-32».", "warning");
    return;
  }

  wizardGoToStep(4);
  const statusBox = document.getElementById("wz-status-box");
  if (statusBox) statusBox.innerHTML = "";
  const pBar = document.getElementById("wz-progress-bar");
  const progress = pct => { if (pBar) pBar.style.width = `${pct}%`; };
  const fallbackPanel = document.getElementById("wz-fallback-panel");
  if (fallbackPanel) fallbackPanel.style.display = "none";
  const finishBtn = document.getElementById("wz-btn-finish");
  if (finishBtn) finishBtn.style.display = "none";

  progress(10);
  wizardUpdateStatus("🚀 Inizializzazione Discovery Guidata...");
  const jobs = [];

  if (doIP) {
    wizardUpdateStatus(`🌐 Scansione Ethernet avviata su subnet: ${subnet}...`);
    const watch = async (label, request) => {
      const res = await request;
      const outcome = res?.session_id ? await waitForSession(res.session_id) : null;
      wizardUpdateStatus(outcome === "completed" ? `✓ ${label}: completata.` : `❌ ${label}: ${res?.error || "non completata"}`);
    };
    jobs.push(watch("Scansione IP", postAPI("/scan/ip", {
      subnet,
      ports: [502, 47808, 3671, 80, 443, 1911],
      concurrency: 50,
      ping_timeout_ms: 350,
      port_timeout_ms: 450,
      resolve_names: true
    })));
    jobs.push(watch("Ricerca BACnet", postAPI("/scan/bacnet/ip", { iface: "", port: 47808, timeout: 2.0 })));
  }

  if (doSerial && port) {
    wizardUpdateStatus(`🔌 Scansione RS485 avviata su ${port} @ ${baud} 8N1 (ID ${range})...`);
    jobs.push(wizardScanRTU([baud], ["N"], ids).then(count => {
      if (count === null) return;
      wizardUpdateStatus(count ? `✓ Trovati ${count} nodi Modbus su ${port}.` : `⚠️ Nessun dispositivo Modbus ha risposto a ${baud} 8N1.`);
      if (!count && adaptiveFallback && fallbackPanel) fallbackPanel.style.display = "block";
    }));
  } else if (doSerial) {
    wizardUpdateStatus("⚠️ Nessuna porta seriale disponibile: RS485 non analizzato.");
  }

  progress(50);
  await Promise.all(jobs);
  progress(100);
  if (finishBtn) finishBtn.style.display = "block";
  wizardUpdateStatus("Discovery terminata.");
}

async function wizardExecuteBaudProbe() {
  if (!document.getElementById("wz-select-port")?.value) return;
  wizardUpdateStatus("⚡ Prova a 19200 e 38400, parità N ed E, ID 1-16...");
  const fallbackPanel = document.getElementById("wz-fallback-panel");
  if (fallbackPanel) fallbackPanel.style.display = "none";
  const count = await wizardScanRTU([19200, 38400], ["N", "E"], parseIdRange("1-16"));
  if (count !== null) wizardUpdateStatus(count ? `✓ Trovati ${count} nodi Modbus.` : "Nessuna risposta: provare l'ascolto passivo.");
}

async function wizardExecutePassiveSniff() {
  const port = document.getElementById("wz-select-port")?.value || "";
  if (!port) return;
  wizardUpdateStatus("🎧 Avvio Sniffer Passivo Zero-TX (15s) per estrazione baudrate master...");
  const fallbackPanel = document.getElementById("wz-fallback-panel");
  if (fallbackPanel) fallbackPanel.style.display = "none";
  await postAPI("/scan/serial/sniff", {
    port,
    baudrate: 0,
    parity: "auto",
    stopbits: 1,
    protocol_filter: "auto",
    duration: 15.0
  });
  openConsoleTab("serial");
}

// ══════════════════════════════════════════════════════════════════════════════
// BHAM AUDIO FEEDBACK (Web Audio API Synthesizer)
// ══════════════════════════════════════════════════════════════════════════════

const BhamAudio = {
  ctx: null,
  enabled: localStorage.getItem("bham-audio-enabled") !== "false",

  init() {
    if (!this.ctx && (window.AudioContext || window.webkitAudioContext)) {
      this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (this.ctx && this.ctx.state === "suspended") {
      this.ctx.resume();
    }
  },

  playTone(freq, duration = 0.12, type = "sine", delay = 0, gainLevel = 0.12) {
    if (!this.enabled) return;
    try {
      this.init();
      if (!this.ctx) return;
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      const startTime = this.ctx.currentTime + delay;
      osc.type = type;
      osc.frequency.setValueAtTime(freq, startTime);
      gain.gain.setValueAtTime(gainLevel, startTime);
      gain.gain.exponentialRampToValueAtTime(0.001, startTime + duration);
      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.start(startTime);
      osc.stop(startTime + duration);
    } catch (e) {
      console.warn("Audio feedback error:", e);
    }
  },

  playDeviceFound() {
    // Pleasant dual chime: 587 Hz (D5) -> 880 Hz (A5)
    this.playTone(587.33, 0.10, "sine", 0, 0.12);
    this.playTone(880.00, 0.22, "sine", 0.09, 0.15);
  },

  playScanComplete() {
    // Four-tone fanfare: C5, E5, G5, C6
    this.playTone(523.25, 0.12, "triangle", 0, 0.12);
    this.playTone(659.25, 0.12, "triangle", 0.10, 0.12);
    this.playTone(784.00, 0.14, "triangle", 0.20, 0.12);
    this.playTone(1046.50, 0.35, "triangle", 0.32, 0.16);
  },

  playWarning() {
    // Low warning buzzer
    this.playTone(220, 0.18, "sawtooth", 0, 0.08);
    this.playTone(174.6, 0.25, "sawtooth", 0.15, 0.08);
  },

  toggle() {
    this.enabled = !this.enabled;
    localStorage.setItem("bham-audio-enabled", this.enabled ? "true" : "false");
    this.updateUI();
    if (this.enabled) {
      this.playTone(880, 0.1, "sine");
    }
    showToast(this.enabled ? "Feedback audio attivato 🔊" : "Feedback audio disattivato 🔇", "info", 2000);
  },

  updateUI() {
    const icon = document.getElementById("audio-icon");
    if (icon) icon.textContent = this.enabled ? "🔊" : "🔇";
  }
};

function toggleAudioFeedback() {
  BhamAudio.toggle();
}

// ══════════════════════════════════════════════════════════════════════════════
// MOBILE & TABLET QR CODE ACCESS MODAL
// ══════════════════════════════════════════════════════════════════════════════

let currentMobileQrUrl = "";

async function openMobileQrModal() {
  const modal = document.getElementById("modal-mobile-qr");
  if (!modal) return;
  modal.classList.remove("hidden");
  const wrap = document.getElementById("mobile-qr-svg-wrap");
  const txt = document.getElementById("mobile-qr-url-text");
  if (wrap) wrap.innerHTML = `<span class="text-dim">Generazione codice QR LAN...</span>`;
  try {
    const hasLanHost = location.hostname && location.hostname !== "localhost" && location.hostname !== "127.0.0.1";
    const query = hasLanHost ? `?url=${encodeURIComponent(location.protocol + "//" + location.host)}` : "";
    const resp = await fetch(`${API}/network/qr-code${query}`);
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status} - Impossibile generare QR`);
    }
    const res = await resp.json();
    if (res && res.svg) {
      currentMobileQrUrl = res.url;
      if (wrap) wrap.innerHTML = res.svg;
      if (txt) txt.textContent = res.url;
    } else {
      if (wrap) wrap.innerHTML = `<span class="text-dim" style="color:#ef4444">Impossibile generare il QR code</span>`;
    }
  } catch (e) {
    if (wrap) wrap.innerHTML = `<span class="text-dim" style="color:#ef4444">Errore di connessione: ${escapeHtml(e.message)}</span>`;
  }
}

function closeMobileQrModal() {
  document.getElementById("modal-mobile-qr")?.classList.add("hidden");
}

function copyMobileQrUrl() {
  const url = currentMobileQrUrl || document.getElementById("mobile-qr-url-text")?.textContent;
  if (!url) return;
  if (navigator.clipboard) {
    navigator.clipboard.writeText(url).then(() => {
      showToast("URL copiato negli appunti!", "success");
    }).catch(() => {
      prompt("Copia l'indirizzo per il tablet:", url);
    });
  } else {
    prompt("Copia l'indirizzo per il tablet:", url);
  }
}

// ══════════════════════════════════════════════════════════════════════════════
// BMS & SCADA TAG EXPORT DROPDOWN
// ══════════════════════════════════════════════════════════════════════════════

function toggleTagsExportMenu(evt) {
  if (evt) evt.stopPropagation();
  const menu = document.getElementById("tags-export-menu");
  if (menu) {
    menu.classList.toggle("hidden");
  }
}

document.addEventListener("click", (evt) => {
  const menu = document.getElementById("tags-export-menu");
  const btn = document.getElementById("btn-export-tags-scada");
  if (menu && !menu.classList.contains("hidden")) {
    if (!menu.contains(evt.target) && !btn?.contains(evt.target)) {
      menu.classList.add("hidden");
    }
  }
});

// ══════════════════════════════════════════════════════════════════════════════
// LIVE WATCH LIST & TRENDS MONITOR
// ══════════════════════════════════════════════════════════════════════════════

/** Numero mostrabile: gli oggetti binari BACnet rispondono active/inactive. */
function watchNumber(value) {
  if (value === null || value === undefined || value === "") return null;
  const text = String(value).toLowerCase();
  if (["active", "true", "on"].includes(text)) return 1;
  if (["inactive", "false", "off"].includes(text)) return 0;
  const n = Number(text);
  return Number.isFinite(n) ? n : null;
}

function watchRegisterCount(format) {
  const f = String(format || "");
  return f.includes("64") || f === "double" ? 4 : (f.includes("32") || f.startsWith("float") ? 2 : 1);
}

/** Valore del punto nel formato dichiarato dalla mappa; null se la lettura è fallita. */
function decodeWatchValue(res, format) {
  if (!res || res.success === false) return null;
  if (res.coils?.length) return res.coils[0] ? 1 : 0;
  const f = String(format || "uint16").toLowerCase();
  const n = watchRegisterCount(f);
  if ((res.registers?.length || 0) < n) return null;
  let words = res.registers.slice(0, n);
  if (/swap|_le|cdab/.test(f)) words = words.reverse();
  const view = new DataView(new ArrayBuffer(8));
  words.forEach((w, i) => view.setUint16(i * 2, w));
  const float = f.startsWith("float") || f === "double";
  if (n === 4) return float ? view.getFloat64(0) : Number(f.startsWith("u") ? view.getBigUint64(0) : view.getBigInt64(0));
  if (n === 2) return float ? view.getFloat32(0) : (f.startsWith("u") ? view.getUint32(0) : view.getInt32(0));
  return f.startsWith("int") ? view.getInt16(0) : view.getUint16(0);
}

const WatchListManager = {
  points: [],
  intervalMs: 1000,
  timer: null,
  running: true,
  polling: false,
  cycleCount: 0,

  init() {
    try {
      const saved = localStorage.getItem("bham-watchlist");
      if (saved) {
        this.points = JSON.parse(saved).map(p => ({
          lastVal: null, lastDelta: null, min: null, max: null, history: [], lastUpdated: "", ...p,
        }));
      }
    } catch (e) {
      this.points = [];
    }
    this.updateBadge();
  },

  save() {
    try {
      const toSave = this.points.map(p => ({
        id: p.id,
        protocol: p.protocol,
        slave_id: p.slave_id,
        address: p.address,
        reg_type: p.reg_type,
        device_id: p.device_id,
        object_type: p.object_type,
        instance: p.instance,
        label: p.label,
        unit: p.unit,
        scale: p.scale,
        format: p.format,
        target: p.target
      }));
      localStorage.setItem("bham-watchlist", JSON.stringify(toSave));
    } catch (e) {}
    this.updateBadge();
  },

  updateBadge() {
    const badge = document.getElementById("watchlist-count");
    if (!badge) return;
    const count = this.points.length;
    badge.textContent = count;
    badge.classList.toggle("hidden", count === 0);
  },

  openModal() {
    const modal = document.getElementById("modal-watchlist");
    if (!modal) return;
    modal.classList.remove("hidden");
    this.renderTable();
    this.startPolling();
  },

  closeModal() {
    document.getElementById("modal-watchlist")?.classList.add("hidden");
    this.stopPolling(); // a finestra chiusa non si interroga il bus
  },

  setFreq(ms) {
    this.intervalMs = ms;
    [1000, 2000, 5000].forEach(f => {
      const btn = document.getElementById(`wl-freq-${f / 1000}`);
      btn?.classList.toggle("active", f === ms);
    });
    if (this.running) {
      this.stopPolling();
      this.startPolling();
    }
  },

  togglePolling() {
    this.running = !this.running;
    const btn = document.getElementById("btn-wl-toggle-poll");
    const led = document.getElementById("wl-polling-status");
    if (this.running) {
      if (btn) btn.textContent = "⏸️ Pausa";
      if (led) { led.className = "bham-led led-online"; led.title = "Polling attivo"; }
      this.startPolling();
    } else {
      if (btn) btn.textContent = "▶️ Riprendi";
      if (led) { led.className = "bham-led led-offline"; led.title = "Polling in pausa"; }
      this.stopPolling();
    }
  },

  startPolling() {
    if (this.timer) clearInterval(this.timer);
    if (!this.running) return;
    this.timer = setInterval(() => this.pollCycle(), this.intervalMs);
    this.pollCycle();
  },

  stopPolling() {
    if (this.timer) {
      clearInterval(this.timer);
      this.timer = null;
    }
  },

  addModbusPoint(ref, address, regType = "holding", initialVal = null, label = null, unit = null, scale = 1.0, format = "uint16") {
    const dev = findDevice("modbus", ref);
    const slaveId = dev ? dev.slave_id : parseInt(ref);
    if (isNaN(slaveId) || isNaN(parseInt(address))) return;
    const target = modbusTarget(dev || { slave_id: slaveId });
    const id = `mb-${dev ? modbusKey(dev) : slaveId}-${regType}-${address}`;
    const existing = this.points.find(p => p.id === id);
    if (existing) {
      showToast(`Punto Modbus #${slaveId}:${address} già presente nella Watch List`, "info");
      return;
    }
    const newPt = {
      id,
      protocol: `modbus_${target.protocol}`,
      slave_id: slaveId,
      format: format || "uint16",
      target,
      address: parseInt(address),
      reg_type: (regType || "holding").toLowerCase(),
      label: label || `Registro ${address}`,
      unit: unit || "",
      scale: parseFloat(scale) || 1.0,
      lastVal: initialVal !== null ? initialVal : null,
      lastDelta: null,
      min: initialVal !== null ? initialVal : null,
      max: initialVal !== null ? initialVal : null,
      history: initialVal !== null ? [initialVal] : [],
      lastUpdated: new Date().toLocaleTimeString()
    };
    this.points.push(newPt);
    this.save();
    showToast(`Punto #${slaveId}:${address} aggiunto alla Watch List`, "success");
    if (!document.getElementById("modal-watchlist")?.classList.contains("hidden")) {
      this.renderTable();
    }
  },

  addBACnetPoint(deviceId, objectType, instance, initialVal = null, label = null, unit = null, address = null) {
    const id = `bac-${deviceId}-${objectType}-${instance}`;
    const existing = this.points.find(p => p.id === id);
    if (existing) {
      showToast(`Punto BACnet #${deviceId} ${objectType}:${instance} già presente nella Watch List`, "info");
      return;
    }
    const numInitVal = watchNumber(initialVal);
    const newPt = {
      id,
      protocol: "bacnet",
      device_id: parseInt(deviceId),
      object_type: objectType,
      instance: parseInt(instance),
      address: address || "",
      label: label || `${objectType}:${instance}`,
      unit: unit && unit !== "—" ? unit : "",
      scale: 1.0,
      lastVal: numInitVal,
      lastDelta: null,
      min: numInitVal,
      max: numInitVal,
      history: numInitVal !== null ? [numInitVal] : [],
      lastUpdated: new Date().toLocaleTimeString()
    };
    this.points.push(newPt);
    this.save();
    showToast(`Punto BACnet #${deviceId} ${objectType}:${instance} aggiunto alla Watch List`, "success");
    if (!document.getElementById("modal-watchlist")?.classList.contains("hidden")) {
      this.renderTable();
    }
  },

  removePoint(id) {
    this.points = this.points.filter(p => p.id !== id);
    this.save();
    this.renderTable();
  },

  clear() {
    if (!this.points.length) return;
    if (confirm("Vuoi rimuovere tutti i punti dalla Watch List?")) {
      this.points = [];
      this.save();
      this.renderTable();
    }
  },

  async pollCycle() {
    // Con apparati lenti un giro dura più dell'intervallo: mai due insieme sul bus.
    if (!this.points.length || this.polling) return;
    this.polling = true;
    try {
      await this.readPoints();
    } finally {
      this.polling = false;
    }
  },

  async readPoints() {
    this.cycleCount++;
    const cycleLabel = document.getElementById("wl-cycle-count");
    if (cycleLabel) cycleLabel.textContent = `${this.cycleCount} cicli`;

    for (const pt of [...this.points]) {
      if (!this.timer) return;
      try {
        let val = null;
        if (pt.protocol && pt.protocol.startsWith("modbus")) {
          const fc = pt.reg_type === "input" ? 4 : (pt.reg_type === "coil" ? 1 : (pt.reg_type === "discrete" ? 2 : 3));
          const reqBody = {
            ...(pt.target || modbusTarget({ slave_id: pt.slave_id })),
            function_code: fc,
            address: pt.address,
            count: fc < 3 ? 1 : watchRegisterCount(pt.format)
          };
          const res = await postAPI("/tools/modbus/read", reqBody);
          const raw = decodeWatchValue(res, pt.format);
          if (raw !== null) val = raw * pt.scale;
        } else if (pt.protocol === "bacnet") {
          const reqBody = {
            device_id: pt.device_id,
            address: pt.address || null,
            object_type: pt.object_type,
            instance: pt.instance
          };
          const res = await postAPI("/tools/bacnet/read", reqBody);
          if (res?.success) val = watchNumber(res.value);
        }
        if (val !== null) {
          if (pt.lastVal !== null) {
            pt.lastDelta = Number((val - pt.lastVal).toPrecision(6));
          }
          pt.lastVal = Number(val.toPrecision(7));
          pt.min = pt.min === null ? pt.lastVal : Math.min(pt.min, pt.lastVal);
          pt.max = pt.max === null ? pt.lastVal : Math.max(pt.max, pt.lastVal);
          pt.history.push(pt.lastVal);
          if (pt.history.length > 25) pt.history.shift();
          pt.lastUpdated = new Date().toLocaleTimeString();
        }
      } catch (e) {
        // Silently handle read error during background polling
      }
    }

    if (!document.getElementById("modal-watchlist")?.classList.contains("hidden")) {
      this.renderTable();
    }
  },

  renderSparkline(history) {
    if (!history || history.length < 2) {
      return `<svg class="bham-sparkline-svg" viewBox="0 0 100 24"><line x1="0" y1="12" x2="100" y2="12" stroke="var(--bham-border)" stroke-width="1" stroke-dasharray="2,2"/></svg>`;
    }
    const min = Math.min(...history);
    const max = Math.max(...history);
    const range = (max - min) || 1;
    const w = 100;
    const h = 24;
    const pad = 3;
    const step = w / (history.length - 1);
    const pts = history.map((val, idx) => {
      const x = (idx * step).toFixed(1);
      const y = (h - pad - ((val - min) / range) * (h - pad * 2)).toFixed(1);
      return `${x},${y}`;
    }).join(" ");

    return `<svg class="bham-sparkline-svg" viewBox="0 0 100 24">
      <polyline fill="none" stroke="#10b981" stroke-width="2" points="${pts}" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>`;
  },

  renderTable() {
    const tbody = document.getElementById("watchlist-table-body");
    if (!tbody) return;
    if (!this.points.length) {
      tbody.innerHTML = `<tr><td colspan="10" class="text-dim" style="text-align:center;padding:24px">Nessun punto nella Watch List. Clicca <b>➕ Aggiungi Punto</b> o usa il pulsante <b>📈 Segui</b> nell'Inspector o BACnet Explorer.</td></tr>`;
      return;
    }
    tbody.innerHTML = this.points.map(pt => {
      const valStr = pt.lastVal !== null ? `${pt.lastVal} ${pt.unit}`.trim() : "—";
      const minStr = pt.min !== null ? `${pt.min}` : "—";
      const maxStr = pt.max !== null ? `${pt.max}` : "—";
      let deltaBadge = "—";
      if (pt.lastDelta !== null) {
        if (pt.lastDelta > 0) deltaBadge = `<span style="color:#10b981;font-weight:600">+${pt.lastDelta}</span>`;
        else if (pt.lastDelta < 0) deltaBadge = `<span style="color:#ef4444;font-weight:600">${pt.lastDelta}</span>`;
        else deltaBadge = `<span class="text-dim">0</span>`;
      }
      const sparkSvg = this.renderSparkline(pt.history);
      const protoClass = pt.protocol.includes('tcp') ? 'proto-tcp' : (pt.protocol === 'bacnet' ? 'proto-knx' : 'proto-rtu');
      const devStr = pt.protocol === 'bacnet' ? `Dev #${pt.device_id}` : `ID ${pt.slave_id}`;
      const addrStr = pt.protocol === 'bacnet' ? `${pt.object_type}:${pt.instance}` : `${(pt.reg_type || 'HOLDING').toUpperCase()} #${pt.address}`;
      return `
        <tr>
          <td><span class="bham-badge-proto ${protoClass}">${escapeHtml(pt.protocol.toUpperCase())}</span></td>
          <td class="cell-mono cell-text-main">${devStr}</td>
          <td class="cell-text-main" style="font-weight:600">${escapeHtml(pt.label)}</td>
          <td class="cell-mono text-dim">${escapeHtml(addrStr)}</td>
          <td class="cell-mono bham-live-val">${escapeHtml(valStr)}</td>
          <td class="cell-mono text-dim">${minStr}</td>
          <td class="cell-mono text-dim">${maxStr}</td>
          <td class="cell-mono">${deltaBadge}</td>
          <td>${sparkSvg}</td>
          <td style="text-align:center">
            <button onclick="WatchListManager.removePoint(${jsArg(pt.id)})" class="bham-action-btn-sm" style="color:#ef4444;background:none;border:none;cursor:pointer" title="Rimuovi da Watch List">✕</button>
          </td>
        </tr>
      `;
    }).join("");
  },

  exportCSV() {
    if (!this.points.length) {
      showToast("Nessun punto da esportare nella Watch List.", "warning");
      return;
    }
    const headers = ["ID", "Protocol", "Device_Slave_ID", "Address_Object", "Type", "Label", "Last_Value", "Unit", "Min", "Max", "Samples_Count", "Last_Updated"];
    const rows = this.points.map(p => [
      p.id,
      p.protocol,
      p.protocol === "bacnet" ? p.device_id : p.slave_id,
      p.protocol === "bacnet" ? `${p.object_type}:${p.instance}` : p.address,
      p.protocol === "bacnet" ? p.object_type : p.reg_type,
      p.label, p.lastVal, p.unit, p.min, p.max, p.history.length, p.lastUpdated
    ]);
    downloadCsv(headers, rows, `bham_watchlist_log_${new Date().toISOString().slice(0, 10)}.csv`);
  }
};

// Le `const` non diventano proprietà di window: senza queste righe la Watch List
// salvata non veniva ricaricata e i segnali acustici non partivano mai.
window.BhamAudio = BhamAudio;
window.WatchListManager = WatchListManager;

function openWatchListModal() {
  WatchListManager.openModal();
}

function closeWatchListModal() {
  WatchListManager.closeModal();
}

function setWatchListFreq(ms) {
  WatchListManager.setFreq(ms);
}

function toggleWatchListPolling() {
  WatchListManager.togglePolling();
}

function exportWatchListCSV() {
  WatchListManager.exportCSV();
}

function clearWatchList() {
  WatchListManager.clear();
}

function openAddWatchListPointPrompt() {
  const slaveStr = prompt("Inserisci Modbus Slave ID (es. 1):", "1");
  if (!slaveStr) return;
  const slaveId = parseInt(slaveStr);
  const addrStr = prompt("Inserisci l'indirizzo del registro a partire da 0 (il 40001 dei manuali è lo 0):", "0");
  if (!addrStr) return;
  const addr = parseInt(addrStr);
  const label = prompt("Etichetta / Descrizione (opzionale):", `Slave ${slaveId} Reg ${addr}`) || `Reg ${addr}`;
  const unit = prompt("Unità di misura (opzionale, es. °C, bar, kW):", "") || "";
  WatchListManager.addModbusPoint(slaveId, addr, "holding", null, label, unit, 1.0);
}

// ══════════════════════════════════════════════════════════════════════════════
// COMMISSIONING CHECKLIST & AS-BUILT STATUS HANDLERS
// ══════════════════════════════════════════════════════════════════════════════

let currentCommTarget = null; // { protocol, id, label }

function openCommissioningModal(protocol, deviceId, deviceLabel) {
  currentCommTarget = { protocol, id: deviceId, label: deviceLabel };
  const modal = document.getElementById("modal-commissioning-status");
  const desc = document.getElementById("comm-target-desc");
  const notes = document.getElementById("comm-notes-input");
  if (!modal) return;

  const dev = findDevice(protocol, deviceId);

  const currentStatus = dev?.commissioning_status || "pending";
  const currentNotes = dev?.commissioning_notes || "";

  if (desc) {
    desc.innerHTML = `Dispositivo: <b>${escapeHtml(deviceLabel || deviceId)}</b> (${protocol.toUpperCase()})`;
  }
  if (notes) {
    notes.value = currentNotes;
  }

  const radios = document.querySelectorAll("input[name='comm-status-radio']");
  radios.forEach(r => {
    r.checked = r.value === currentStatus;
  });

  modal.classList.remove("hidden");
}

function closeCommissioningModal() {
  currentCommTarget = null;
  document.getElementById("modal-commissioning-status")?.classList.add("hidden");
}

async function saveCommissioningStatus() {
  if (!currentCommTarget) return;
  const radios = document.querySelectorAll("input[name='comm-status-radio']");
  let selectedStatus = "ok";
  radios.forEach(r => {
    if (r.checked) selectedStatus = r.value;
  });
  const notes = document.getElementById("comm-notes-input")?.value || "";

  try {
    const protoKey = currentCommTarget.protocol === "hosts" ? "ip" : currentCommTarget.protocol;
    const payload = {
      protocol: protoKey,
      identifier: String(currentCommTarget.id),
      status: selectedStatus,
      notes: notes,
      commissioned_by: "Field Technician"
    };
    const res = await postAPI("/device/commissioning-status", payload);
    if (res && (res.success || res.ok)) {
      showToast(`Stato collaudo aggiornato: ${selectedStatus.toUpperCase()}`, "success");
      handleCommissioningUpdated({ ...payload, commissioned_at: res.timestamp });
      closeCommissioningModal();
    }
  } catch (e) {
    showToast(`Errore salvataggio collaudo: ${e.message}`, "error");
  }
}

function handleCommissioningUpdated(msg) {
  const dev = findDevice(msg.protocol, msg.identifier);
  if (dev) {
    Object.assign(dev, {
      commissioning_status: msg.status,
      commissioning_notes: msg.notes,
      commissioned_by: msg.commissioned_by,
      commissioned_at: msg.commissioned_at,
    });
    ({ modbus: renderModbusTable, bacnet: renderBACnetTable, knx: renderKNXTable, ip: renderHostsTable })[msg.protocol]?.();
  }
  updateCommissioningSummaryBadge();
}

function updateCommissioningSummaryBadge() {
  const badge = document.getElementById("comm-summary-badge");
  if (!badge) return;
  const allDevices = [
    ...(store.modbus || []),
    ...(store.bacnet || []),
    ...(store.knx || []),
    ...(store.hosts || [])
  ];
  const total = allDevices.length;
  if (total === 0) {
    badge.textContent = "Collaudo: 0/0 (0%)";
    badge.title = "Avanzamento Collaudo Funzionale As-Built: nessun dispositivo";
    return;
  }
  const done = allDevices.filter(d => d.commissioning_status && d.commissioning_status !== "pending").length;
  const pct = Math.round((done / total) * 100);
  badge.textContent = `Collaudo: ${done}/${total} (${pct}%)`;
  badge.title = `Avanzamento Collaudo Funzionale As-Built: ${done} su ${total} dispositivi collaudati (${pct}%)`;
}

if (window.I18N) {
  window.I18N.init();
}
loadSavedScanParams();
connectWS();

// Inizializza audio, watchlist e stato collaudo
if (window.BhamAudio) BhamAudio.updateUI();
if (window.WatchListManager) WatchListManager.init();
updateCommissioningSummaryBadge();

// Inizializza monitoraggio periodico Safe Mode e ticker al secondo
setInterval(fetchSafeModeStatus, 10000);
setInterval(tickSafeModeCountdown, 1000);
fetchSafeModeStatus();

setTimeout(() => {
  const langSel = document.getElementById("setup-lang");
  if (langSel && window.I18N) {
    langSel.value = window.I18N.currentLanguage || localStorage.getItem("bham-lang") || "it";
  }
}, 500);
