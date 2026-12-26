/**
 * BHAM – Centro Collaudo
 * Diagnosi d'impianto, Registratore Trend e Prove di accettazione.
 *
 * Ogni testo che proviene dal campo (nomi punto, dispositivi, errori) passa da
 * escapeHtml: arriva da apparati che non controlliamo.
 */

"use strict";

const CommissioningCenter = (() => {
  const BASE = "/commissioning";
  const REFRESH_MS = 2000;
  const $ = (id) => document.getElementById(id);
  const tr = (key, params) => window.t(key, params);
  const esc = escapeHtml;

  const ui = {
    tab: "diagnosis",
    campaignId: null,
    detail: null,
    points: [],            // inventario per il selettore
    picked: new Map(),     // indice punto → {low, high}
    creating: false,
    plan: null,            // piano in modifica {id, name, checks}
    refreshTimer: null,
  };

  // ── Rete ──────────────────────────────────────────────────────────────────

  function errorText(data, status) {
    const detail = data && data.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => d.msg).join(" · ");
    if (detail && detail.detail) return detail.detail;
    return `HTTP ${status}`;
  }

  /** Chiamata API: mostra l'errore all'operatore e ritorna null se fallisce. */
  async function call(path, { method = "GET", body } = {}) {
    try {
      const res = await fetch(`${API}${BASE}${path}`, {
        method,
        headers: body ? { "Content-Type": "application/json" } : {},
        body: body ? JSON.stringify(body) : undefined,
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        showToast(errorText(data, res.status), "error", 7000);
        return null;
      }
      return data;
    } catch (err) {
      showToast(`${tr("cc_net_error")}: ${err.message}`, "error");
      return null;
    }
  }

  // ── Formati ───────────────────────────────────────────────────────────────

  const num = (v) => (v === null || v === undefined ? "—"
    : Number(v).toLocaleString(I18N.currentLang, { maximumFractionDigits: 2 }));
  const clock = (ts) => new Date(ts * 1000).toLocaleTimeString(I18N.currentLang);
  const stamp = (ts) => new Date(ts * 1000).toLocaleString(I18N.currentLang, { dateStyle: "short", timeStyle: "short" });
  const parseNum = (s) => {
    const text = String(s ?? "").trim().replace(",", ".");
    if (text === "") return null;
    const n = Number(text);
    return Number.isFinite(n) ? n : NaN;
  };
  const pill = (kind, text) => `<span class="cc-pill cc-${kind}">${esc(text)}</span>`;
  const empty = (key) => `<div class="cc-empty">${esc(tr(key))}</div>`;

  // ── Apertura e schede ─────────────────────────────────────────────────────

  function open(tab = ui.tab) {
    $("modal-commissioning").classList.remove("hidden");
    show(tab);
  }

  function close() {
    $("modal-commissioning").classList.add("hidden");
    clearTimeout(ui.refreshTimer);
  }

  const isOpen = () => !$("modal-commissioning").classList.contains("hidden");

  function show(tab) {
    ui.tab = tab;
    clearTimeout(ui.refreshTimer);
    for (const name of ["diagnosis", "trends", "plans"]) {
      $(`cc-panel-${name}`).classList.toggle("hidden", name !== tab);
      const btn = $(`cc-tab-${name}`);
      btn.classList.toggle("active", name === tab);
      btn.setAttribute("aria-selected", String(name === tab));
    }
    ({ diagnosis: loadDiagnosis, trends: loadTrends, plans: loadPlans })[tab]();
  }

  // ── Diagnosi ──────────────────────────────────────────────────────────────

  async function loadDiagnosis() {
    const d = await call("/diagnosis");
    if (!d) return;
    const box = $("cc-panel-diagnosis");
    if (d.score === null) {
      box.innerHTML = empty("cc_diag_no_devices");
      return;
    }
    const level = d.counts.critical ? "critical" : d.counts.warning ? "warning" : "ok";
    const cards = d.findings.map((f) => {
      const more = f.entity_count - f.entities.length;
      return `
        <article class="cc-finding cc-edge-${f.severity}">
          <header>${pill(f.severity, tr(`cc_sev_${f.severity}`))}<h4>${esc(f.title)}</h4><code>${esc(f.code)}</code></header>
          <p>${esc(f.detail)}</p>
          <p class="cc-action"><strong>${esc(tr("cc_diag_action"))}</strong> ${esc(f.action)}</p>
          ${f.entities.length ? `<details><summary>${esc(tr("cc_diag_entities", { n: f.entity_count }))}</summary>
            <ul>${f.entities.map((e) => `<li>${esc(e)}</li>`).join("")}${more > 0 ? `<li>+${more}</li>` : ""}</ul></details>` : ""}
        </article>`;
    }).join("");
    box.innerHTML = `
      <div class="cc-score cc-edge-${level}">
        <div class="cc-score-value">${d.score}<small>/100</small></div>
        <div class="cc-score-meta">
          <strong>${esc(tr(`cc_diag_level_${level}`))}</strong>
          <span>${esc(tr("cc_diag_summary", { c: d.counts.critical, w: d.counts.warning, i: d.counts.info }))}</span>
          <span class="text-dim">${esc(tr("cc_diag_scope", { d: d.devices, r: d.rules_evaluated }))}</span>
          ${d.rules_failed.length ? `<span class="cc-text-bad">${esc(tr("cc_diag_rules_failed", { r: d.rules_failed.join(", ") }))}</span>` : ""}
        </div>
        <button class="bham-btn-secondary cc-btn" data-act="diag-refresh">${esc(tr("cc_refresh"))}</button>
      </div>
      ${cards || empty("cc_diag_clean")}`;
  }

  // ── Trend: elenco ─────────────────────────────────────────────────────────

  async function loadTrends() {
    const list = await call("/trends");
    if (!list) return;
    if (!ui.creating && !list.some((c) => c.id === ui.campaignId)) ui.campaignId = list.length ? list[0].id : null;
    updateBadge(list.filter((c) => c.status === "running").length);

    $("cc-trend-list").innerHTML = `
      <button class="bham-btn-action bham-btn-rtu cc-btn-wide" data-act="trend-new">${esc(tr("cc_trend_new"))}</button>
      ${list.map((c) => `
        <button class="cc-item ${!ui.creating && c.id === ui.campaignId ? "active" : ""}" data-act="trend-open" data-id="${esc(c.id)}">
          <strong>${esc(c.name)}</strong>
          <span>${pill(c.status, tr(`cc_status_${c.status}`))} ${esc(stamp(c.created_at))}</span>
          <span class="text-dim">${esc(tr("cc_trend_item", { p: c.point_count, s: num(c.interval_s) }))}${c.event_count ? ` · ${esc(tr("cc_trend_alarms", { n: c.event_count }))}` : ""}</span>
        </button>`).join("")}`;

    if (ui.creating) return;
    if (ui.campaignId) await loadCampaign();
    else $("cc-trend-main").innerHTML = empty("cc_trend_none");
  }

  function updateBadge(running) {
    const badge = $("commissioning-badge");
    badge.textContent = running;
    badge.classList.toggle("hidden", !running);
  }

  // ── Trend: nuova campagna ─────────────────────────────────────────────────

  async function newTrend() {
    ui.creating = true;
    ui.picked.clear();
    ui.points = (await call("/points")) || [];
    await loadTrends();
    if (!ui.points.length) {
      $("cc-trend-main").innerHTML = empty("cc_points_none");
      return;
    }
    const opt = (pairs, selected) => pairs.map(([v, l]) => `<option value="${v}" ${v === selected ? "selected" : ""}>${esc(l)}</option>`).join("");
    $("cc-trend-main").innerHTML = `
      <div class="cc-form">
        <label>${esc(tr("cc_name"))}<input id="cc-trend-name" class="bham-input-sm" maxlength="120" value="${esc(tr("cc_trend_default_name"))} ${esc(new Date().toLocaleDateString(I18N.currentLang))}"></label>
        <label>${esc(tr("cc_trend_interval"))}<select id="cc-trend-interval" class="bham-input-sm">${opt([[1, "1 s"], [5, "5 s"], [10, "10 s"], [30, "30 s"], [60, "1 min"], [300, "5 min"], [900, "15 min"]], 10)}</select></label>
        <label>${esc(tr("cc_trend_duration"))}<select id="cc-trend-duration" class="bham-input-sm">${opt([[0, tr("cc_trend_manual")], [600, "10 min"], [3600, "1 h"], [28800, "8 h"], [86400, "24 h"], [604800, "7 d"]], 0)}</select></label>
        <label>${esc(tr("cc_filter"))}<input id="cc-point-filter" class="bham-input-sm" type="search" placeholder="${esc(tr("cc_filter_ph"))}"></label>
      </div>
      <div class="cc-table-wrap"><table class="cc-table">
        <thead><tr><th></th><th>${esc(tr("cc_point"))}</th><th>${esc(tr("cc_unit"))}</th><th>${esc(tr("cc_low"))}</th><th>${esc(tr("cc_high"))}</th></tr></thead>
        <tbody>${ui.points.map((p, i) => `
          <tr data-search="${esc(`${p.label} ${reference(p)}`.toLowerCase())}">
            <td><input type="checkbox" data-pick="${i}" aria-label="${esc(p.label)}"></td>
            <td><strong>${esc(p.label)}</strong><small>${esc(reference(p))}</small></td>
            <td>${esc(p.unit)}</td>
            <td><input class="bham-input-sm cc-num" inputmode="decimal" data-low="${i}" aria-label="${esc(tr("cc_low"))} ${esc(p.label)}"></td>
            <td><input class="bham-input-sm cc-num" inputmode="decimal" data-high="${i}" aria-label="${esc(tr("cc_high"))} ${esc(p.label)}"></td>
          </tr>`).join("")}</tbody></table></div>
      <div class="cc-actions">
        <span class="text-dim">${esc(tr("cc_trend_hint"))}</span>
        <button class="bham-btn-secondary cc-btn" data-act="trend-cancel">${esc(tr("cc_cancel"))}</button>
        <button class="bham-btn-action bham-btn-rtu cc-btn" data-act="trend-start">${esc(tr("cc_trend_start"))}</button>
      </div>`;
  }

  function reference(p) {
    if (p.protocol === "bacnet") return `BACnet #${p.device_id} ${p.object_type}:${p.instance}`;
    const endpoint = p.protocol === "modbus_tcp" ? `${p.ip}:${p.tcp_port}` : p.port;
    return `Modbus ${endpoint} ID ${p.slave_id} ${p.register_type} ${p.address}`;
  }

  async function startTrend() {
    const main = $("cc-trend-main");
    const points = [];
    for (const box of main.querySelectorAll("[data-pick]:checked")) {
      const i = box.dataset.pick;
      const low = parseNum(main.querySelector(`[data-low="${i}"]`).value);
      const high = parseNum(main.querySelector(`[data-high="${i}"]`).value);
      if (Number.isNaN(low) || Number.isNaN(high)) {
        showToast(tr("cc_bad_number", { p: ui.points[i].label }), "warning");
        return;
      }
      points.push({ point: ui.points[i], low, high });
    }
    if (!points.length) {
      showToast(tr("cc_pick_one"), "warning");
      return;
    }
    const created = await call("/trends", {
      method: "POST",
      body: {
        name: $("cc-trend-name").value.trim() || tr("cc_trend_default_name"),
        interval_s: Number($("cc-trend-interval").value),
        duration_s: Number($("cc-trend-duration").value) || null,
        points,
      },
    });
    if (!created) return;
    ui.creating = false;
    ui.campaignId = created.id;
    showToast(tr("cc_trend_started"), "success");
    loadTrends();
  }

  // ── Trend: dettaglio ──────────────────────────────────────────────────────

  async function loadCampaign() {
    const id = ui.campaignId;
    const d = await call(`/trends/${id}?buckets=300`);
    // L'operatore può aver cambiato vista mentre la risposta era in viaggio.
    if (!d || ui.campaignId !== id || ui.creating) return;
    ui.detail = d;
    const running = d.status === "running";
    const main = $("cc-trend-main");
    const scroll = main.scrollTop;
    main.innerHTML = `
      <div class="cc-head">
        <div><h4>${esc(d.name)}</h4>
          <span>${pill(d.status, tr(`cc_status_${d.status}`))} ${esc(stamp(d.created_at))}${d.ended_at ? ` → ${esc(stamp(d.ended_at))}` : ""}</span>
          ${d.overruns ? `<span class="cc-text-bad">${esc(tr("cc_trend_overruns", { n: d.overruns }))}</span>` : ""}
        </div>
        <div class="cc-actions">
          ${running ? `<button class="bham-btn-secondary cc-btn" data-act="trend-stop">${esc(tr("cc_trend_stop"))}</button>` : ""}
          <button class="bham-btn-secondary cc-btn" data-act="trend-csv">CSV</button>
          ${running ? "" : `<button class="bham-btn-secondary cc-btn cc-text-bad" data-act="trend-delete">${esc(tr("cc_delete"))}</button>`}
        </div>
      </div>
      <div class="cc-charts">${d.points.map(chartCard).join("")}</div>
      ${d.events.length ? `<h4>${esc(tr("cc_events"))}</h4><ul class="cc-events">${d.events.slice(0, 50).map((e) => `
        <li>${pill(e.kind === "clear" ? "ok" : e.kind === "comm_lost" ? "critical" : "warning", tr(`cc_ev_${e.kind}`))}
        <time>${esc(stamp(e.ts))}</time> ${esc(e.message)}</li>`).join("")}</ul>` : ""}`;
    main.scrollTop = scroll;
    clearTimeout(ui.refreshTimer);
    if (running) {
      ui.refreshTimer = setTimeout(() => {
        if (isOpen() && ui.tab === "trends" && !ui.creating) loadCampaign();
      }, Math.max(REFRESH_MS, d.interval_s * 1000));
    }
  }

  const W = 440, H = 120, PAD = { l: 46, r: 10, t: 8, b: 18 };

  function scales(p) {
    const good = p.series.filter((s) => s.avg !== null);
    if (!good.length) return null;
    let lo = Math.min(...good.map((s) => s.min)), hi = Math.max(...good.map((s) => s.max));
    // Le soglie entrano nella scala solo se vicine: una soglia lontana
    // schiaccerebbe la curva in una linea piatta.
    const reach = Math.max(hi - lo, Math.abs(hi) * 0.02, 0.5);
    for (const limit of [p.low, p.high]) {
      if (limit !== null && limit >= lo - 2 * reach && limit <= hi + 2 * reach) {
        lo = Math.min(lo, limit); hi = Math.max(hi, limit);
      }
    }
    const margin = (hi - lo) * 0.1 || Math.max(Math.abs(hi) * 0.02, 0.5);
    lo -= margin; hi += margin;
    const t0 = p.series[0].ts, t1 = p.series[p.series.length - 1].ts;
    const x = (t) => PAD.l + (t1 === t0 ? 0.5 : (t - t0) / (t1 - t0)) * (W - PAD.l - PAD.r);
    const y = (v) => H - PAD.b - ((v - lo) / (hi - lo)) * (H - PAD.t - PAD.b);
    return { lo, hi, t0, t1, x, y };
  }

  function chartCard(p) {
    const s = p.stats, unit = p.spec.unit, sc = scales(p);
    const breached = s.last !== null && ((p.high !== null && s.last > p.high) || (p.low !== null && s.last < p.low));
    let plot = `<div class="cc-empty">${esc(tr("cc_no_samples"))}</div>`;
    if (sc) {
      // Una lettura fallita interrompe la linea: unirne i lembi nasconderebbe il guasto.
      const runs = [];
      let run = [];
      for (const b of p.series) {
        if (b.avg === null) { if (run.length) runs.push(run); run = []; } else run.push(b);
      }
      if (run.length) runs.push(run);
      const at = (b, k) => `${sc.x(b.ts).toFixed(1)},${sc.y(b[k]).toFixed(1)}`;
      const marks = runs.map((r) => (r.length === 1
        ? `<circle class="cc-dot" cx="${sc.x(r[0].ts)}" cy="${sc.y(r[0].avg)}" r="2.5"/>`
        : `<path class="cc-band" d="M${r.map((b) => at(b, "max")).join("L")}L${[...r].reverse().map((b) => at(b, "min")).join("L")}Z"/>
           <path class="cc-line" d="M${r.map((b) => at(b, "avg")).join("L")}"/>`)).join("");
      const limits = [p.low, p.high].filter((v) => v !== null && v >= sc.lo && v <= sc.hi)
        .map((v) => `<line class="cc-limit" x1="${PAD.l}" x2="${W - PAD.r}" y1="${sc.y(v)}" y2="${sc.y(v)}"/>`).join("");
      const ticks = [sc.lo, (sc.lo + sc.hi) / 2, sc.hi].map((v) => `
        <line class="cc-grid" x1="${PAD.l}" x2="${W - PAD.r}" y1="${sc.y(v)}" y2="${sc.y(v)}"/>
        <text x="${PAD.l - 5}" y="${sc.y(v) + 3}" text-anchor="end">${esc(num(v))}</text>`).join("");
      plot = `<svg viewBox="0 0 ${W} ${H}" data-chart="${p.id}" role="img" aria-label="${esc(p.spec.label)}">
        ${ticks}${limits}${marks}
        <text x="${PAD.l}" y="${H - 4}">${esc(clock(sc.t0))}</text>
        <text x="${W - PAD.r}" y="${H - 4}" text-anchor="end">${esc(clock(sc.t1))}</text>
        <line class="cc-cross" y1="${PAD.t}" y2="${H - PAD.b}" visibility="hidden"/>
      </svg>`;
    }
    const limitText = [p.low !== null ? `≥ ${num(p.low)}` : "", p.high !== null ? `≤ ${num(p.high)}` : ""].filter(Boolean).join(" · ");
    return `
      <figure class="cc-chart">
        <figcaption>
          <div><strong>${esc(p.spec.label)}</strong><small>${esc(reference(p.spec))}</small></div>
          <div class="cc-last">${breached ? `<span class="cc-text-bad" title="${esc(tr("cc_out_of_limits"))}">⚠</span> ` : ""}${esc(num(s.last))} <small>${esc(unit)}</small></div>
        </figcaption>
        ${plot}
        <div class="cc-readout" data-readout="${p.id}">${readoutDefault(p, limitText)}</div>
      </figure>`;
  }

  function readoutDefault(p, limitText = "") {
    const s = p.stats;
    return `min ${esc(num(s.min))} · ${esc(tr("cc_avg"))} ${esc(num(s.avg))} · max ${esc(num(s.max))} · ${esc(tr("cc_avail"))} ${esc(num(s.availability_pct))}%${limitText ? ` · ${esc(limitText)}` : ""}`;
  }

  function hoverChart(evt) {
    const svg = evt.target.closest("svg[data-chart]");
    if (!svg || !ui.detail) return;
    const p = ui.detail.points.find((q) => String(q.id) === svg.dataset.chart);
    const sc = p && scales(p);
    if (!sc) return;
    const box = svg.getBoundingClientRect();
    const px = ((evt.clientX - box.left) / box.width) * W;
    let best = p.series[0];
    for (const b of p.series) if (Math.abs(sc.x(b.ts) - px) < Math.abs(sc.x(best.ts) - px)) best = b;
    const cross = svg.querySelector(".cc-cross");
    cross.setAttribute("x1", sc.x(best.ts));
    cross.setAttribute("x2", sc.x(best.ts));
    cross.setAttribute("visibility", "visible");
    const range = best.min !== best.max ? ` (${num(best.min)} … ${num(best.max)})` : "";
    document.querySelector(`[data-readout="${p.id}"]`).textContent = best.avg === null
      ? `${clock(best.ts)} — ${tr("cc_read_failed")}`
      : `${clock(best.ts)} — ${num(best.avg)} ${p.spec.unit}${range}`;
  }

  function leaveChart(evt) {
    const svg = evt.target.closest?.("svg[data-chart]");
    if (!svg || svg.contains(evt.relatedTarget) || !ui.detail) return;
    svg.querySelector(".cc-cross").setAttribute("visibility", "hidden");
    const p = ui.detail.points.find((q) => String(q.id) === svg.dataset.chart);
    if (p) document.querySelector(`[data-readout="${p.id}"]`).innerHTML = readoutDefault(p);
  }

  async function downloadCsv() {
    // Via fetch e non con un link diretto: da LAN serve l'header col token.
    const res = await fetch(`${API}${BASE}/trends/${ui.campaignId}/csv`);
    if (!res.ok) { showToast(errorText(null, res.status), "error"); return; }
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: `BHAM_Trend_${ui.campaignId}.csv` });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  // ── Prove di collaudo ─────────────────────────────────────────────────────

  async function loadPlans() {
    const [plans, runs] = await Promise.all([call("/plans"), call("/runs")]);
    if (!plans || !runs) return;
    $("cc-plan-list").innerHTML = `
      <button class="bham-btn-action bham-btn-rtu cc-btn-wide" data-act="plan-draft">${esc(tr("cc_plan_draft"))}</button>
      <h5>${esc(tr("cc_plans"))}</h5>
      ${plans.map((p) => `<button class="cc-item ${ui.plan && ui.plan.id === p.id ? "active" : ""}" data-act="plan-open" data-id="${esc(p.id)}">
        <strong>${esc(p.name)}</strong><span class="text-dim">${esc(tr("cc_plan_checks", { n: p.checks.length }))}</span></button>`).join("") || `<p class="text-dim">${esc(tr("cc_plans_none"))}</p>`}
      <h5>${esc(tr("cc_runs"))}</h5>
      ${runs.map((r) => `<button class="cc-item" data-act="run-open" data-id="${esc(r.id)}">
        <strong>${esc(r.plan_name)}</strong><span>${pill(r.verdict, tr(`cc_verdict_${r.verdict}`))}${r.simulated ? ` ${pill("info", tr("cc_simulated"))}` : ""}</span>
        <span class="text-dim">${esc(new Date(r.finished_at).toLocaleString(I18N.currentLang))}</span></button>`).join("") || `<p class="text-dim">${esc(tr("cc_runs_none"))}</p>`}`;
    ui.planCache = plans;
    ui.runCache = runs;
    if (ui.plan) renderPlan();
    else if (!$("cc-plan-main").children.length) $("cc-plan-main").innerHTML = empty("cc_plan_intro");
  }

  async function draftPlan() {
    const checks = await call("/plans/draft");
    if (!checks) return;
    if (!checks.length) { $("cc-plan-main").innerHTML = empty("cc_points_none"); return; }
    ui.plan = { id: null, name: `${tr("cc_plan_default_name")} ${new Date().toLocaleDateString(I18N.currentLang)}`, checks };
    renderPlan();
  }

  const OPERATORS = ["readable", "between", "approx", "gte", "lte"];

  function limitInputs(c, i) {
    const input = (field, label) => `<input class="bham-input-sm cc-num" inputmode="decimal" data-check="${i}" data-field="${field}"
      value="${c[field] ?? ""}" placeholder="${esc(label)}" aria-label="${esc(label)} ${esc(c.point.label)}">`;
    if (c.operator === "between") return input("low", tr("cc_low")) + input("high", tr("cc_high"));
    if (c.operator === "approx") return input("expected", tr("cc_expected")) + input("tolerance", "±");
    if (c.operator === "gte" || c.operator === "lte") return input("expected", tr("cc_limit"));
    return "";
  }

  function renderPlan() {
    const p = ui.plan;
    $("cc-plan-main").innerHTML = `
      <div class="cc-form">
        <label>${esc(tr("cc_name"))}<input id="cc-plan-name" class="bham-input-sm" maxlength="120" value="${esc(p.name)}"></label>
        <label>${esc(tr("cc_operator"))}<input id="cc-run-operator" class="bham-input-sm" maxlength="120" value="${esc(localStorage.getItem("bham-cc-operator") || "")}"></label>
        <label>${esc(tr("cc_job"))}<input id="cc-run-job" class="bham-input-sm" maxlength="120" value="${esc(localStorage.getItem("bham-cc-job") || "")}"></label>
      </div>
      <div class="cc-table-wrap"><table class="cc-table">
        <thead><tr><th>${esc(tr("cc_point"))}</th><th>${esc(tr("cc_criterion"))}</th><th>${esc(tr("cc_limits"))}</th><th>${esc(tr("cc_required"))}</th><th></th></tr></thead>
        <tbody>${p.checks.map((c, i) => `
          <tr><td><strong>${esc(c.point.label)}</strong><small>${esc(reference(c.point))}</small></td>
            <td><select class="bham-input-sm" data-check="${i}" data-field="operator" aria-label="${esc(tr("cc_criterion"))} ${esc(c.point.label)}">${OPERATORS.map((o) => `<option value="${o}" ${o === c.operator ? "selected" : ""}>${esc(tr(`cc_op_${o}`))}</option>`).join("")}</select></td>
            <td class="cc-limits">${limitInputs(c, i)} <small>${esc(c.point.unit)}</small></td>
            <td><input type="checkbox" data-check="${i}" data-field="required" ${c.required ? "checked" : ""} aria-label="${esc(tr("cc_required"))} ${esc(c.point.label)}"></td>
            <td><button class="cc-icon" data-act="check-remove" data-index="${i}" aria-label="${esc(tr("cc_delete"))} ${esc(c.point.label)}">✕</button></td></tr>`).join("")}</tbody></table></div>
      <div class="cc-actions">
        <label class="cc-inline"><input type="checkbox" id="cc-run-apply" checked> ${esc(tr("cc_apply"))}</label>
        ${p.id ? `<button class="bham-btn-secondary cc-btn cc-text-bad" data-act="plan-delete">${esc(tr("cc_delete"))}</button>` : ""}
        <button class="bham-btn-secondary cc-btn" data-act="plan-save">${esc(tr("cc_save"))}</button>
        <button class="bham-btn-action bham-btn-rtu cc-btn" data-act="plan-run">${esc(tr("cc_run"))}</button>
      </div>`;
  }

  function editCheck(el) {
    const check = ui.plan && ui.plan.checks[Number(el.dataset.check)];
    if (!check) return;
    const field = el.dataset.field;
    if (field === "required") check.required = el.checked;
    else if (field === "operator") {
      check.operator = el.value;
      ui.plan.name = $("cc-plan-name").value;
      el.closest("tr").querySelector(".cc-limits").innerHTML =
        `${limitInputs(check, Number(el.dataset.check))} <small>${esc(check.point.unit)}</small>`;
    } else check[field] = parseNum(el.value);
  }

  async function savePlan() {
    const p = ui.plan;
    p.name = $("cc-plan-name").value.trim();
    for (const c of p.checks) {
      if (["low", "high", "expected", "tolerance"].some((f) => Number.isNaN(c[f]))) {
        showToast(tr("cc_bad_number", { p: c.point.label }), "warning");
        return null;
      }
    }
    const body = { name: p.name, checks: p.checks.map((c) => ({ ...c, tolerance: c.tolerance ?? 0 })) };
    const saved = await call(p.id ? `/plans/${p.id}` : "/plans", { method: p.id ? "PUT" : "POST", body });
    if (saved) ui.plan = saved;
    return saved;
  }

  async function runPlan(button) {
    const operator = $("cc-run-operator").value.trim();
    const job = $("cc-run-job").value.trim();
    const apply = $("cc-run-apply").checked;
    if (!operator) {
      showToast(tr("cc_need_operator"), "warning");
      $("cc-run-operator").focus();
      return;
    }
    localStorage.setItem("bham-cc-operator", operator);
    localStorage.setItem("bham-cc-job", job);
    button.disabled = true;
    button.textContent = tr("cc_running");
    try {
      const saved = await savePlan();
      if (!saved) return;
      const run = await call(`/plans/${saved.id}/run`, {
        method: "POST", body: { operator, job_order: job, apply_to_devices: apply },
      });
      if (!run) return;
      ui.plan = null;
      renderRun(run);
      loadPlans();
    } finally {
      button.disabled = false;
      button.textContent = tr("cc_run");
    }
  }

  function renderRun(r) {
    const order = { fail: 0, error: 1, pass: 2 };
    const rows = [...r.results].sort((a, b) => order[a.status] - order[b.status]);
    $("cc-plan-main").innerHTML = `
      <div class="cc-score cc-edge-${{ passed: "ok", reserve: "warning", failed: "critical" }[r.verdict]}">
        <div class="cc-score-value">${r.counts.pass}<small>/${r.results.length}</small></div>
        <div class="cc-score-meta"><strong>${esc(r.plan_name)} – ${esc(tr(`cc_verdict_${r.verdict}`))}${r.simulated ? ` (${esc(tr("cc_simulated"))})` : ""}</strong>
          <span>${esc(tr("cc_run_summary", { f: r.counts.fail, e: r.counts.error }))} · ${esc(r.operator)}${r.job_order ? ` · ${esc(r.job_order)}` : ""} · ${esc(new Date(r.finished_at).toLocaleString(I18N.currentLang))}</span>
          <span class="cc-digest ${r.intact ? "text-dim" : "cc-text-bad"}">${r.intact ? "SHA-256" : esc(tr("cc_tampered"))} ${esc(r.digest)}</span></div>
      </div>
      <div class="cc-table-wrap"><table class="cc-table">
        <thead><tr><th>${esc(tr("cc_result"))}</th><th>${esc(tr("cc_point"))}</th><th>${esc(tr("cc_criterion"))}</th><th>${esc(tr("cc_measured"))}</th></tr></thead>
        <tbody>${rows.map((x) => `<tr><td>${pill(x.status, tr(`cc_res_${x.status}`))}</td>
          <td><strong>${esc(x.label)}</strong><small>${esc(x.reference)}</small></td><td>${esc(x.criterion)}</td>
          <td>${x.status === "error" ? `<small class="cc-text-bad">${esc(x.detail)}</small>` : `${esc(x.measured_text)} ${esc(x.unit)}`}</td></tr>`).join("")}</tbody></table></div>
      <p class="text-dim">${esc(tr("cc_run_in_report"))}</p>`;
  }

  // ── Azioni ────────────────────────────────────────────────────────────────

  const ACTIONS = {
    "diag-refresh": loadDiagnosis,
    "trend-new": newTrend,
    "trend-cancel": () => { ui.creating = false; loadTrends(); },
    "trend-start": startTrend,
    "trend-open": (el) => { ui.creating = false; ui.campaignId = el.dataset.id; loadTrends(); },
    "trend-stop": async () => { if (await call(`/trends/${ui.campaignId}/stop`, { method: "POST" })) loadTrends(); },
    "trend-csv": downloadCsv,
    "trend-delete": async () => {
      if (!confirm(tr("cc_confirm_delete"))) return;
      if (await call(`/trends/${ui.campaignId}`, { method: "DELETE" })) { ui.campaignId = null; loadTrends(); }
    },
    "plan-draft": draftPlan,
    "plan-open": (el) => {
      ui.plan = structuredClone(ui.planCache.find((p) => p.id === el.dataset.id));
      loadPlans();
    },
    "run-open": (el) => { ui.plan = null; renderRun(ui.runCache.find((r) => r.id === el.dataset.id)); },
    "plan-save": async () => { if (await savePlan()) { showToast(tr("cc_saved"), "success"); loadPlans(); } },
    "plan-run": runPlan,
    "plan-delete": async () => {
      if (!confirm(tr("cc_confirm_delete"))) return;
      if (await call(`/plans/${ui.plan.id}`, { method: "DELETE" })) {
        ui.plan = null;
        $("cc-plan-main").innerHTML = "";
        loadPlans();
      }
    },
    "check-remove": (el) => {
      ui.plan.name = $("cc-plan-name").value;
      ui.plan.checks.splice(Number(el.dataset.index), 1);
      renderPlan();
    },
  };

  function init() {
    const modal = $("modal-commissioning");
    if (!modal) return;
    modal.addEventListener("click", (e) => {
      if (e.target === modal) { close(); return; }
      const el = e.target.closest("[data-act]");
      if (el && ACTIONS[el.dataset.act]) ACTIONS[el.dataset.act](el);
    });
    modal.addEventListener("input", (e) => {
      if (e.target.id === "cc-point-filter") {
        const q = e.target.value.trim().toLowerCase();
        modal.querySelectorAll("tr[data-search]").forEach((row) => row.classList.toggle("hidden", !row.dataset.search.includes(q)));
      } else if (e.target.dataset.check !== undefined) editCheck(e.target);
    });
    modal.addEventListener("pointermove", hoverChart);
    modal.addEventListener("pointerout", leaveChart);
    window.addEventListener("keydown", (e) => { if (e.key === "Escape" && isOpen()) close(); });
  }

  /** Eventi dal demone: arrivano anche a finestra chiusa, ed è lì che servono. */
  function onEvent(msg) {
    if (msg.event === "trend_event" && msg.kind !== "clear") {
      BhamAudio.playWarning();
      showToast(msg.message, msg.kind === "comm_lost" ? "error" : "warning", 8000);
    } else if (msg.event === "trend_finished") {
      showToast(tr("cc_trend_finished", { n: msg.name, s: tr(`cc_status_${msg.status}`) }), msg.status === "completed" ? "success" : "warning");
      if (isOpen() && ui.tab === "trends") loadTrends();
      else call("/trends").then((l) => l && updateBadge(l.filter((c) => c.status === "running").length));
    }
  }

  /** Dopo un ricaricamento il badge deve dire se il demone sta ancora registrando. */
  async function restoreBadge() {
    try {
      const res = await fetch(`${API}${BASE}/trends`);
      if (res.ok) updateBadge((await res.json()).filter((c) => c.status === "running").length);
    } catch { /* il pill di connessione segnala già il demone irraggiungibile */ }
  }

  init();
  restoreBadge();
  return { open, close, show, onEvent };
})();

window.CommissioningCenter = CommissioningCenter;
