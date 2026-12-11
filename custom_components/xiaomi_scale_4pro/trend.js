/*
 * Xiaomi Body Composition Scale 4 Pro trend panel.
 *
 * Read-only sidebar panel: pick a household member (or Guest), pick a
 * time range (7D / 30D / 1Y presets or a custom interval), and scroll
 * through one small-multiple line chart per body metric.  All data flows
 * through the existing xiaomi_scale_4pro/logcat websocket command.
 */
"use strict";

import { STRINGS, langOf as panelLangOf, esc } from "/xiaomi-scale-4pro-panel/panel.js";

const TREND_STRINGS = {
  en: {
    trendTitle: "Scale trend", custom: "Custom", apply: "Apply",
    start: "Start", end: "End", last7d: "7D", last30d: "30D", last1y: "1Y",
    noDataPoints: "No data in this range.", invalidRange: "Start must be before end.",
    bmi: "BMI", protein: "Protein", boneMass: "Bone mass", muscleMass: "Muscle mass",
    bmr: "BMR", visceralFat: "Visceral fat", leanBodyMass: "Lean body mass",
    bodyScore: "Body score", water: "Water",
  },
  "zh-Hans": {
    trendTitle: "体脂秤趋势", custom: "自定义", apply: "应用",
    start: "开始", end: "结束", last7d: "近7天", last30d: "近30天", last1y: "近1年",
    noDataPoints: "该区间内暂无数据。", invalidRange: "开始时间必须早于结束时间。",
    bmi: "BMI", protein: "蛋白质", boneMass: "骨量", muscleMass: "肌肉量",
    bmr: "基础代谢率", visceralFat: "内脏脂肪", leanBodyMass: "去脂体重",
    bodyScore: "身体得分", water: "水分",
  },
  "zh-Hant": {
    trendTitle: "體脂秤趨勢", custom: "自定義", apply: "套用",
    start: "開始", end: "結束", last7d: "近7天", last30d: "近30天", last1y: "近1年",
    noDataPoints: "該區間內暫無資料。", invalidRange: "開始時間必須早於結束時間。",
    bmi: "BMI", protein: "蛋白質", boneMass: "骨量", muscleMass: "肌肉量",
    bmr: "基礎代謝率", visceralFat: "內臟脂肪", leanBodyMass: "去脂體重",
    bodyScore: "身體得分", water: "水分",
  },
  fr: {
    trendTitle: "Tendances de la balance", custom: "Personnalisé", apply: "Appliquer",
    start: "Début", end: "Fin", last7d: "7 j", last30d: "30 j", last1y: "1 an",
    noDataPoints: "Aucune donnée sur cette période.", invalidRange: "Le début doit précéder la fin.",
    bmi: "IMC", protein: "Protéines", boneMass: "Masse osseuse", muscleMass: "Muscle",
    bmr: "Métabolisme de base", visceralFat: "Graisse viscérale", leanBodyMass: "Masse maigre",
    bodyScore: "Score corporel", water: "Eau",
  },
  ja: {
    trendTitle: "体組成計の推移", custom: "カスタム", apply: "適用",
    start: "開始", end: "終了", last7d: "7日", last30d: "30日", last1y: "1年",
    noDataPoints: "この期間のデータはありません。", invalidRange: "開始は終了より前の時刻が必要です。",
    bmi: "BMI", protein: "タンパク質", boneMass: "骨量", muscleMass: "筋肉量",
    bmr: "基礎代謝率", visceralFat: "内臓脂肪", leanBodyMass: "除脂肪体重",
    bodyScore: "身体スコア", water: "水分",
  },
  ko: {
    trendTitle: "체중계 추세", custom: "사용자 지정", apply: "적용",
    start: "시작", end: "종료", last7d: "7일", last30d: "30일", last1y: "1년",
    noDataPoints: "이 기간에 데이터가 없습니다.", invalidRange: "시작은 종료보다 빨라야 합니다.",
    bmi: "BMI", protein: "단백질", boneMass: "골량", muscleMass: "근육량",
    bmr: "기초대사율", visceralFat: "내장지방", leanBodyMass: "제지방량",
    bodyScore: "신체 점수", water: "수분",
  },
  es: {
    trendTitle: "Tendencias de la báscula", custom: "Personalizado", apply: "Aplicar",
    start: "Inicio", end: "Fin", last7d: "7 días", last30d: "30 días", last1y: "1 año",
    noDataPoints: "Sin datos en este intervalo.", invalidRange: "El inicio debe ser anterior al fin.",
    bmi: "IMC", protein: "Proteína", boneMass: "Masa ósea", muscleMass: "Músculo",
    bmr: "TMB", visceralFat: "Grasa visceral", leanBodyMass: "Masa magra",
    bodyScore: "Puntuación corporal", water: "Agua",
  },
};

const METRICS = [
  { key: "weight", labelKey: "weight", unit: "kg", get: (e) => e.weight },
  { key: "body_fat", labelKey: "bodyFat", unit: "%", get: (e) => e.body_fat ?? e.body?.body_fat },
  { key: "bmi", labelKey: "bmi", unit: "", get: (e) => e.body?.bmi },
  { key: "protein", labelKey: "protein", unit: "%", get: (e) => e.body?.protein },
  { key: "bone_mass", labelKey: "boneMass", unit: "kg", get: (e) => e.body?.bone_mass },
  { key: "muscle_mass", labelKey: "muscleMass", unit: "kg", get: (e) => e.muscle_mass ?? e.body?.muscle_mass },
  { key: "bmr", labelKey: "bmr", unit: "kcal", get: (e) => e.body?.bmr },
  { key: "visceral_fat", labelKey: "visceralFat", unit: "", get: (e) => e.body?.visceral_fat },
  { key: "lean_body_mass", labelKey: "leanBodyMass", unit: "kg", get: (e) => e.body?.lean_body_mass },
  { key: "body_score", labelKey: "bodyScore", unit: "", get: (e) => e.body?.body_score },
  { key: "water", labelKey: "water", unit: "%", get: (e) => e.body?.water },
];

function formatValue(metric, value) {
  if (value == null || Number.isNaN(Number(value))) return "—";
  const num = Number(value);
  const text = Number.isInteger(num) ? String(num) : num.toFixed(1);
  return metric.unit ? `${text} ${metric.unit}` : text;
}

class XiaomiScaleTrendPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._ready = false;
    this._lang = "en";
    this._mac = null;
    this._scales = [];
    this._members = [];
    this._userId = null;
    this._preset = "30d";
    this._rangeStart = 0;
    this._rangeEnd = 0;
    this._entries = [];
    this._visibleMetrics = new Set(METRICS.map((m) => m.key));
    this._setPresetRange("30d");
  }

  set hass(hass) {
    this._hass = hass;
    const lang = panelLangOf(hass);
    const changed = this._ready && lang !== this._lang;
    this._lang = lang;
    if (!this._ready) {
      this._ready = true;
      this._render();
      this._init().catch((err) => this._toast(err && err.message ? err.message : String(err)));
    } else if (changed) {
      this._applyI18n();
      this._renderUserChips();
      this._renderMetricChips();
      this._renderCharts();
    }
  }

  get hass() {
    return this._hass;
  }

  t(key) {
    const own = TREND_STRINGS[this._lang] || {};
    if (key in own) return own[key];
    const shared = STRINGS[this._lang] || STRINGS.en;
    return shared[key] || STRINGS.en[key] || key;
  }

  _setPresetRange(preset) {
    this._preset = preset;
    const days = preset === "7d" ? 7 : preset === "1y" ? 365 : 30;
    this._rangeEnd = Math.floor(Date.now() / 1000);
    this._rangeStart = this._rangeEnd - days * 86400;
  }

  _render() {
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; height: 100%; overflow: auto; background: var(--primary-background-color, #111); color: var(--primary-text-color, #eee); font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
        .wrap { padding: 16px; max-width: 900px; margin: 0 auto; }
        header { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }
        h2 { margin: 0 12px 0 0; font-size: 20px; }
        select, input, button { font: inherit; color: var(--primary-text-color, #eee); background: var(--secondary-background-color, #222); border: 1px solid var(--divider-color, #444); border-radius: 6px; padding: 6px 8px; }
        button { cursor: pointer; background: var(--primary-color, #03a9f4); color: #fff; border: none; }
        button.secondary { background: var(--secondary-background-color, #333); color: var(--primary-text-color, #eee); border: 1px solid var(--divider-color, #444); }
        .chip.active { outline: 2px solid var(--primary-color, #03a9f4); }
        .chip.off { opacity: .45; }
        .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }
        .card { background: var(--card-background-color, #222); border-radius: 8px; padding: 12px 16px; margin-bottom: 12px; }
        .card h4 { margin: 0 0 4px; font-size: 15px; }
        .stats { opacity: .75; font-size: 12px; margin-bottom: 6px; }
        .err { color: #ff8a80; min-height: 20px; margin: 8px 0; white-space: pre-wrap; }
      </style>
      <div class="wrap">
        <header>
          <h2 data-i18n="trendTitle"></h2>
          <select id="scaleSelect"></select>
          <button id="refreshBtn" class="secondary"></button>
        </header>
        <div class="row" id="userChips"></div>
        <div class="row">
          <button id="preset7d" class="chip secondary"></button>
          <button id="preset30d" class="chip secondary"></button>
          <button id="preset1y" class="chip secondary"></button>
          <label><span data-i18n="start"></span> <input type="datetime-local" id="startInput"></label>
          <label><span data-i18n="end"></span> <input type="datetime-local" id="endInput"></label>
          <button id="customBtn" class="secondary"></button>
        </div>
        <div class="row" id="metricChips"></div>
        <div class="err" id="errorBox"></div>
        <div id="trendCharts"></div>
      </div>`;
    this._applyI18n();
    this._bind();
    this._syncPresetButtons();
  }

  _applyI18n() {
    const root = this.shadowRoot;
    root.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = this.t(el.getAttribute("data-i18n"));
    });
    root.getElementById("refreshBtn").textContent = this.t("refresh");
    root.getElementById("preset7d").textContent = this.t("last7d");
    root.getElementById("preset30d").textContent = this.t("last30d");
    root.getElementById("preset1y").textContent = this.t("last1y");
    root.getElementById("customBtn").textContent = this.t("custom");
  }

  _bind() {
    const root = this.shadowRoot;
    const $ = (id) => root.getElementById(id);
    $("refreshBtn").addEventListener("click", () => this._reloadEntries());
    $("scaleSelect").addEventListener("change", (ev) => {
      this._mac = ev.target.value;
      this._init().catch(() => {});
    });
    for (const [id, preset] of [["preset7d", "7d"], ["preset30d", "30d"], ["preset1y", "1y"]]) {
      $(id).addEventListener("click", () => {
        this._setPresetRange(preset);
        this._syncPresetButtons();
        this._reloadEntries();
      });
    }
    $("customBtn").addEventListener("click", () => {
      const start = $("startInput").value;
      const end = $("endInput").value;
      const parse = (v) => (v ? Math.floor(new Date(v).getTime() / 1000) : NaN);
      const startTs = parse(start);
      const endTs = parse(end);
      if (!Number.isFinite(startTs) || !Number.isFinite(endTs) || startTs >= endTs) {
        this._toast(this.t("invalidRange"));
        return;
      }
      this._preset = "custom";
      this._rangeStart = startTs;
      this._rangeEnd = endTs;
      this._syncPresetButtons();
      this._reloadEntries();
    });
  }

  _syncPresetButtons() {
    const root = this.shadowRoot;
    for (const [id, preset] of [["preset7d", "7d"], ["preset30d", "30d"], ["preset1y", "1y"]]) {
      root.getElementById(id)?.classList.toggle("active", this._preset === preset);
    }
  }

  _toast(message) {
    const box = this.shadowRoot.getElementById("errorBox");
    if (box) box.textContent = message || "";
  }

  async _init() {
    const data = await this._call("xiaomi_scale_4pro/scales", {});
    this._scales = data.scales || [];
    const select = this.shadowRoot.getElementById("scaleSelect");
    select.innerHTML = this._scales
      .map((s) => `<option value="${esc(s.mac)}">${esc(s.title)} (${esc(s.mac)})</option>`)
      .join("");
    select.style.display = this._scales.length > 1 ? "" : "none";
    if (this._scales.length) this._mac = this._scales[0].mac;
    const membersData = await this._call("xiaomi_scale_4pro/members", { mac: this._mac });
    this._members = membersData.members || [];
    this._userId = this._members[0]?.id || "guest";
    this._renderUserChips();
    this._renderMetricChips();
    await this._reloadEntries();
  }

  async _reloadEntries() {
    if (!this._mac || !this._userId) return;
    try {
      this._entries = await this._fetchEntries(this._userId);
      this._toast("");
      this._renderCharts();
    } catch (err) {
      this._toast(err && err.message ? err.message : String(err));
    }
  }

  async _fetchEntries(userId) {
    const all = [];
    let offset = 0;
    for (;;) {
      const data = await this._call("xiaomi_scale_4pro/logcat", {
        mac: this._mac,
        member: userId,
        start_time: this._rangeStart,
        end_time: this._rangeEnd,
        offset,
        limit: 500,
      });
      const batch = data.entries || [];
      all.push(...batch);
      offset += batch.length;
      if (!batch.length || offset >= (data.total || 0) || offset > 5000) break;
    }
    return all;
  }

  _renderUserChips() {
    const box = this.shadowRoot.getElementById("userChips");
    if (!box) return;
    const users = [
      ...this._members.map((m) => ({ id: m.id, name: m.name })),
      { id: "guest", name: this.t("guest") },
    ];
    box.innerHTML = users
      .map(
        (u) =>
          `<button class="chip secondary ${u.id === this._userId ? "active" : ""}" data-user="${esc(u.id)}">${esc(u.name)}</button>`
      )
      .join("");
    box.querySelectorAll("[data-user]").forEach((el) => {
      el.addEventListener("click", () => {
        this._userId = el.getAttribute("data-user");
        this._renderUserChips();
        this._reloadEntries().catch(() => {});
      });
    });
  }

  _renderMetricChips() {
    const box = this.shadowRoot.getElementById("metricChips");
    if (!box) return;
    box.innerHTML = METRICS.map(
      (m) =>
        `<button class="chip secondary ${this._visibleMetrics.has(m.key) ? "active" : "off"}" data-metric="${m.key}">${esc(this.t(m.labelKey))}</button>`
    ).join("");
    box.querySelectorAll("[data-metric]").forEach((el) => {
      el.addEventListener("click", () => {
        const key = el.getAttribute("data-metric");
        if (this._visibleMetrics.has(key)) this._visibleMetrics.delete(key);
        else this._visibleMetrics.add(key);
        this._renderMetricChips();
        this._renderCharts();
      });
    });
  }

  _seriesFor(metric) {
    const points = [];
    for (const e of this._entries) {
      const value = metric.get(e);
      const ts = Number(e.timestamp);
      if (value != null && Number.isFinite(Number(value)) && Number.isFinite(ts)) {
        points.push({ ts, v: Number(value) });
      }
    }
    points.sort((a, b) => a.ts - b.ts);
    return points;
  }

  _chartSvg(metric, points) {
    const W = 640;
    const H = 150;
    const padL = 44;
    const padR = 8;
    const padT = 10;
    const padB = 18;
    const values = points.map((p) => p.v);
    let min = Math.min(...values);
    let max = Math.max(...values);
    if (min === max) {
      min -= 1;
      max += 1;
    }
    const span = max - min;
    min -= span * 0.08;
    max += span * 0.08;
    const t0 = this._rangeStart;
    const t1 = this._rangeEnd > t0 ? this._rangeEnd : t0 + 1;
    const x = (ts) => padL + ((ts - t0) / (t1 - t0)) * (W - padL - padR);
    const y = (v) => padT + (1 - (v - min) / (max - min)) * (H - padT - padB);
    const line = points.map((p) => `${x(p.ts).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");
    const dots =
      points.length <= 200
        ? points.map((p) => `<circle cx="${x(p.ts).toFixed(1)}" cy="${y(p.v).toFixed(1)}" r="2.2" fill="var(--primary-color,#03a9f4)"/>`).join("")
        : "";
    return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" preserveAspectRatio="none" role="img">
      <text x="2" y="${padT + 4}" fill="currentColor" opacity=".7" font-size="11">${esc(formatValue(metric, max))}</text>
      <text x="2" y="${H - padB + 4}" fill="currentColor" opacity=".7" font-size="11">${esc(formatValue(metric, min))}</text>
      <polyline fill="none" stroke="var(--primary-color,#03a9f4)" stroke-width="1.8" points="${line}"/>
      ${dots}
    </svg>`;
  }

  _renderCharts() {
    const box = this.shadowRoot.getElementById("trendCharts");
    if (!box) return;
    const visible = METRICS.filter((m) => this._visibleMetrics.has(m.key));
    if (!visible.length) {
      box.innerHTML = "";
      return;
    }
    box.innerHTML = visible
      .map((metric) => {
        const points = this._seriesFor(metric);
        const label = esc(this.t(metric.labelKey));
        if (!points.length) {
          return `<div class="card"><h4>${label}</h4><div>${esc(this.t("noDataPoints"))}</div></div>`;
        }
        const values = points.map((p) => p.v);
        const avg = values.reduce((a, b) => a + b, 0) / values.length;
        const last = points[points.length - 1].v;
        const stats = `${esc(formatValue(metric, last))} · avg ${esc(formatValue(metric, avg))} · ${esc(formatValue(metric, Math.min(...values)))}–${esc(formatValue(metric, Math.max(...values)))}`;
        return `<div class="card"><h4>${label}</h4><div class="stats">${stats} (${points.length})</div>${this._chartSvg(metric, points)}</div>`;
      })
      .join("");
  }

  _call(type, data) {
    return this._hass.connection.sendMessagePromise({ type, ...data });
  }
}

if (!customElements.get("xiaomi-scale-4pro-trend")) {
  customElements.define("xiaomi-scale-4pro-trend", XiaomiScaleTrendPanel);
}
