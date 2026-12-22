(function () {
  "use strict";

  const KH = "高雄市";
  const DEFAULT_CITIES = ["新北市", "臺北市", "桃園市", "臺中市", "臺南市", "高雄市"];
  const MINI_ORDER = ["高雄市", "臺北市", "新北市", "桃園市", "臺中市", "臺南市"];
  const CITY_SHORT = { "高雄市": "高雄", "臺北市": "臺北", "新北市": "新北", "桃園市": "桃園", "臺中市": "臺中", "臺南市": "臺南" };
  const CITY_ONE = { "高雄市": "高", "臺北市": "北", "新北市": "新", "桃園市": "桃", "臺中市": "中", "臺南市": "南" };
  const TAB_IDS = ["overview", "traffic", "crime", "labor", "housing", "economy", "popenv", "edge", "terms", "sources"];
  const SVG_NS = "http://www.w3.org/2000/svg";
  const BASE_YEAR = 109;
  const A1_NAME = "A1死亡人數（24小時內）";
  const D30_NAME = "30日內死亡人數";
  const GUN_NAME = "槍擊案件";

  let AUTO = null;
  let MANUAL = null;
  let META = null;

  const state = {
    tab: "overview",
    traffic: { metric: D30_NAME, mode: "monthly", expandAll: false, startYear: null, endYear: null, infoOpen: false, selectedRail: "yellow", view6: window.innerWidth < 640 ? "map" : "bar" },
    crime: { metric: "暴力犯罪", mode: "monthly", expandAll: false, startYear: null, endYear: null, view6: window.innerWidth < 640 ? "map" : "bar" },
    labor: { periodKey: null, category: "deaths", view6: window.innerWidth < 640 ? "map" : "bar" },
    housing: { view6: window.innerWidth < 640 ? "map" : "bar" },
    economy: { rankMode: "yoy" }, // yoy | total
    edge: { filter: "all", openRow: null },
    terms: { mode: "single", termId: "chen_all", openRow: null } // single | cross
  };

  const prefs = { theme: "light", size: "m" };
  try {
    const saved = JSON.parse(localStorage.getItem("kh-dash-prefs-v2") || localStorage.getItem("kh-dash-prefs") || "{}");
    if (saved.theme === "light" || saved.theme === "dark") prefs.theme = saved.theme;
    if (saved.size === "m" || saved.size === "l" || saved.size === "xl") prefs.size = saved.size;
  } catch (e) { /* 無法讀取 localStorage 時採預設值 */ }

  const tooltipEl = document.getElementById("tooltip");
  let activeHoverHide = null;

  /* ---------------- Utilities ---------------- */
  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function esc(str) {
    if (str === null || str === undefined) return "";
    return String(str).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function safeUrl(url) {
    return url && /^https?:\/\//i.test(String(url).trim()) ? String(url).trim() : "#";
  }

  function pad2(n) { return String(n).padStart(2, "0"); }

  function parseYM(key) {
    const m = String(key || "").match(/^(\d{2,3})-(\d{1,2})$/);
    return m ? { year: Number(m[1]), month: Number(m[2]) } : null;
  }

  function fmtYM(key) {
    const p = parseYM(key);
    return p ? `${p.year}年${p.month}月` : (key ? String(key) : "尚未取得");
  }

  function fmtSnapshot(key) {
    const m = String(key || "").match(/^(\d{2,3})-(\d{1,2})-(\d{1,2})$/);
    return m ? `${Number(m[1])}年${Number(m[2])}月${Number(m[3])}日` : (key || "尚未取得");
  }

  function fmtRange(year, months) {
    return months === 1 ? `${year}年1月` : `${year}年1–${months}月`;
  }

  function fmtInt(n) {
    if (typeof n !== "number" || !isFinite(n)) return "—";
    return Math.round(n).toLocaleString("zh-Hant-TW");
  }

  function fmtNum(n, digits) {
    if (typeof n !== "number" || !isFinite(n)) return "—";
    return digits ? n.toFixed(digits) : fmtInt(n);
  }

  function fmtPctSigned(n) {
    if (typeof n !== "number" || !isFinite(n)) return "—";
    const r = Math.abs(n) < 0.05 ? 0 : n;
    if (r === 0) return "0.0%";
    return (r > 0 ? "+" : "−") + Math.abs(r).toFixed(1) + "%";
  }

  function getCities() {
    const raw = (AUTO && Array.isArray(AUTO.cities) && AUTO.cities.length) ? AUTO.cities : DEFAULT_CITIES;
    return [KH].concat(raw.filter(c => c !== KH));
  }

  function getSeriesVal(cityMap, year, month) {
    if (!cityMap) return null;
    const k1 = `${year}-${pad2(month)}`;
    const k2 = `${year}-${month}`;
    const v = k1 in cityMap ? cityMap[k1] : cityMap[k2];
    return (typeof v === "number" && isFinite(v)) ? v : null;
  }

  function getYears(metricSeries) {
    const set = new Set();
    getCities().forEach(c => {
      const m = metricSeries && metricSeries[c];
      if (!m) return;
      Object.keys(m).forEach(k => {
        const p = parseYM(k);
        if (p && typeof m[k] === "number" && isFinite(m[k])) set.add(p.year);
      });
    });
    return Array.from(set).sort((a, b) => a - b);
  }

  function latestSixCityYM(metricSeries) {
    if (!metricSeries) return null;
    const cities = getCities();
    const months = new Set();
    cities.forEach(c => {
      if (metricSeries[c]) Object.keys(metricSeries[c]).forEach(k => months.add(k));
    });
    const sorted = Array.from(months).sort((a, b) => {
      const pa = parseYM(a) || { year: 0, month: 0 };
      const pb = parseYM(b) || { year: 0, month: 0 };
      return pa.year !== pb.year ? pa.year - pb.year : pa.month - pb.month;
    });
    for (let i = sorted.length - 1; i >= 0; i--) {
      const p = parseYM(sorted[i]);
      if (p && cities.every(c => getSeriesVal(metricSeries[c], p.year, p.month) !== null)) {
        return sorted[i];
      }
    }
    return null;
  }

  function sumYTD(metricSeries, city, year, endMonth) {
    const m = metricSeries && metricSeries[city];
    if (!m) return null;
    let sum = 0, count = 0;
    for (let mo = 1; mo <= endMonth; mo++) {
      const v = getSeriesVal(m, year, mo);
      if (v !== null) { sum += v; count++; }
    }
    return count === endMonth ? { sum, count } : null;
  }

  function computeRanks(entries, direction) {
    const valid = entries.filter(e => typeof e.value === "number" && isFinite(e.value));
    const invalid = entries.filter(e => !(typeof e.value === "number" && isFinite(e.value)));
    valid.sort((a, b) => {
      const d = direction === "asc" ? (a.value - b.value) : (b.value - a.value);
      if (Math.abs(d) < 1e-9) return a.city === KH ? -1 : (b.city === KH ? 1 : 0);
      return d;
    });
    const out = valid.map(e => ({ city: e.city, value: e.value, rank: 0, tied: false }));
    for (let i = 0; i < out.length; i++) {
      out[i].rank = (i > 0 && Math.abs(out[i].value - out[i - 1].value) < 1e-9) ? out[i - 1].rank : (i + 1);
    }
    const cnt = {};
    out.forEach(e => { cnt[e.rank] = (cnt[e.rank] || 0) + 1; });
    out.forEach(e => { e.tied = cnt[e.rank] > 1; });
    invalid.forEach(e => out.push({ city: e.city, value: null, rank: null, tied: false }));
    return out;
  }

  /* 3 級名次標籤（前段 1–3 綠、中段 4 灰、後段 5–6 淺紅） */
  function rankBadgeHTML(item) {
    if (!item || item.rank === null) return '<span class="rk rk-na">尚未取得</span>';
    const cls = item.rank <= 3 ? "rk-top" : (item.rank === 4 ? "rk-mid" : "rk-low");
    return `<span class="rk ${cls}">第 ${item.rank} 名${item.tied ? "（並列）" : ""}</span>`;
  }

  function dirIconHTML(lowerIsBetter) {
    return `<span class="dir-tag">✓ ${lowerIsBetter ? "越少越好" : "越多越好"}</span>`;
  }

  function rankLegendHTML() {
    return '<div class="rk-legend"><span>六都名次：</span>' +
      '<span class="rk rk-top">前段（第 1–3 名）</span>' +
      '<span class="rk rk-mid">中段（第 4 名）</span>' +
      '<span class="rk rk-low">後段（第 5–6 名）</span></div>';
  }

  function deltaPillHTML(cur, prev, unit, lowerIsBetter, isPctVal, baseLabel) {
    const base = baseLabel || "較去年同期";
    if (cur === null || prev === null || !isFinite(cur) || !isFinite(prev)) {
      return '<span class="delta-pill is-flat">尚無去年同期可比較</span>';
    }
    const diff = cur - prev;
    if (Math.abs(diff) < 1e-6) return `<span class="delta-pill is-flat">${esc(base)} → 持平</span>`;
    const isDown = diff < 0;
    const good = lowerIsBetter ? isDown : !isDown;
    const cls = good ? "is-good" : "is-bad";
    const arrow = isDown ? "↓" : "↑";
    const word = good ? "改善" : "惡化";
    const pct = prev !== 0 ? `（${fmtPctSigned((diff / Math.abs(prev)) * 100)}）` : "";
    const diffTxt = isPctVal ? `${Math.abs(diff).toFixed(1)} 個百分點` : `${fmtInt(Math.abs(diff))} ${unit}`;
    return `<span class="delta-pill ${cls}">${esc(base)} ${arrow} ${word} ${esc(diffTxt)}${esc(pct)}</span>`;
  }

  function getMetaFor(domainKey) {
    return (META && META.sources && META.sources[domainKey]) || null;
  }

  function failedBannerHTML(domainKey, fallbackCutoff) {
    const m = getMetaFor(domainKey);
    if (!m || m.status !== "failed") return "";
    const cutoff = m.period_latest ? (m.period_latest.length > 7 ? fmtSnapshot(m.period_latest) : fmtYM(m.period_latest)) : (fallbackCutoff || "—");
    return `<div class="status-banner">本項更新失敗，顯示上次資料（截至 ${esc(cutoff)}）。${m.error ? "原因：" + esc(m.error) : ""}</div>`;
  }

  function chartMetaLabel(cutoff, freq, sourceName) {
    return `資料至 ${cutoff || "尚未取得"}｜${freq || "定期更新"}｜來源：${sourceName || "官方公開資料"}`;
  }

  /* ---------------- Tooltip ---------------- */
  function showTooltip(x, y, title, rows) {
    if (!tooltipEl) return;
    let html = title ? `<div class="tooltip-title">${esc(title)}</div>` : "";
    (rows || []).forEach(r => {
      html += `<div class="tooltip-row${r.isKH ? " kh" : ""}"><span>${esc(r.label)}</span><span class="num">${esc(r.value)}</span></div>`;
    });
    tooltipEl.innerHTML = html;
    tooltipEl.style.display = "block";
    tooltipEl.setAttribute("aria-hidden", "false");
    const rect = tooltipEl.getBoundingClientRect();
    let left = x + 14, top = y - rect.height / 2;
    if (left + rect.width > window.innerWidth - 10) left = x - rect.width - 14;
    if (left < 10) left = 10;
    if (top < 10) top = 10;
    if (top + rect.height > window.innerHeight - 10) top = window.innerHeight - rect.height - 10;
    tooltipEl.style.left = Math.round(left) + "px";
    tooltipEl.style.top = Math.round(top) + "px";
  }

  function hideTooltip() {
    if (!tooltipEl) return;
    tooltipEl.style.display = "none";
    tooltipEl.setAttribute("aria-hidden", "true");
    if (activeHoverHide) { const fn = activeHoverHide; activeHoverHide = null; fn(); }
  }

  /* ---------------- CSV Download ---------------- */
  function downloadCSV(filename, headers, rows) {
    const q = v => {
      const s = v === null || v === undefined ? "" : String(v);
      return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const csv = "\uFEFF" + [headers.map(q).join(",")].concat(rows.map(r => r.map(q).join(","))).join("\r\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = filename;
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  /* ---------------- SVG Helpers & Chart Components ---------------- */
  function svgEl(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs || {}).forEach(k => { if (attrs[k] !== null && attrs[k] !== undefined) el.setAttribute(k, String(attrs[k])); });
    return el;
  }

  function getCityColor(city) { return cssVar(city === KH ? "--city-kh" : "--city-other"); }
  function getLineColor(city) {
    if (city === KH) return cssVar("--city-kh");
    const idx = ["新北市", "臺北市", "桃園市", "臺中市", "臺南市"].indexOf(city);
    const dark = document.documentElement.getAttribute("data-kh-theme") === "dark";
    const pal = dark ? ["#8ea3b3", "#7a90a0", "#687e8e", "#596e7d", "#4c5f6e"] : ["#6d8496", "#8095a6", "#93a6b5", "#a4b5c2", "#b5c3ce"];
    return pal[idx] || pal[2];
  }

  /* Sparkline SVG string (近 12 個月或歷年走勢) */
  function buildSparklineSVG(values, color) {
    const valid = values.filter(v => typeof v === "number" && isFinite(v));
    if (valid.length < 2) return '<svg viewBox="0 0 140 42" aria-hidden="true"><text x="70" y="25" text-anchor="middle" font-size="10" fill="currentColor" opacity="0.5">尚無走勢</text></svg>';
    const w = 140, h = 42, pad = 5;
    const min = Math.min(...valid), max = Math.max(...valid);
    const span = max - min || 1;
    const pts = [];
    values.forEach((v, i) => {
      if (typeof v !== "number" || !isFinite(v)) return;
      const x = pad + (i / Math.max(1, values.length - 1)) * (w - pad * 2);
      const y = h - pad - ((v - min) / span) * (h - pad * 2);
      pts.push([x, y]);
    });
    const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
    const area = d + ` L${pts[pts.length - 1][0].toFixed(1)},${h - pad} L${pts[0][0].toFixed(1)},${h - pad} Z`;
    const last = pts[pts.length - 1];
    const col = color || cssVar("--city-kh") || "#2e7d52";
    return `<svg viewBox="0 0 ${w} ${h}" aria-hidden="true">
      <path d="${area}" fill="${esc(col)}" fill-opacity="0.14"/>
      <path d="${d}" fill="none" stroke="${esc(col)}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="3" fill="${esc(col)}"/>
    </svg>`;
  }

  /* 迷你六都長條圖（依規範 5.5：只標高雄數值，其他城市只畫長條） */
  function buildMiniBarsSVG(valueMap) {
    const w = 136, h = 46, padL = 4, padR = 4, padT = 14, padB = 12, plotH = h - padT - padB;
    const colW = (w - padL - padR) / MINI_ORDER.length, barW = 14;
    const vals = MINI_ORDER.map(c => (typeof valueMap[c] === "number" && isFinite(valueMap[c])) ? valueMap[c] : null);
    const maxV = Math.max(...vals.filter(v => v !== null), 1);
    const khCol = cssVar("--city-kh") || "#2e7d52";
    const otCol = cssVar("--city-other") || "#92a4b4";
    const txCol = cssVar("--text") || "#1e2933";
    const mtCol = cssVar("--text-muted") || "#596875";
    let out = `<svg viewBox="0 0 ${w} ${h}" aria-hidden="true">`;
    MINI_ORDER.forEach((c, i) => {
      const v = vals[i];
      const cx = padL + i * colW + colW / 2;
      const isKH = c === KH;
      if (v !== null) {
        const bh = Math.max(2, (Math.max(0, v) / maxV) * plotH);
        const by = padT + plotH - bh;
        out += `<rect x="${(cx - barW / 2).toFixed(1)}" y="${by.toFixed(1)}" width="${barW}" height="${bh.toFixed(1)}" rx="2" fill="${esc(isKH ? khCol : otCol)}"/>`;
        if (isKH) {
          const anchor = i === 0 ? "start" : "middle";
          const tx = i === 0 ? 2 : cx;
          out += `<text x="${tx.toFixed(1)}" y="${Math.max(10, by - 3).toFixed(1)}" text-anchor="${anchor}" font-size="9.5" font-weight="700" fill="${esc(txCol)}">${esc(fmtInt(v))}</text>`;
        }
      }
      out += `<text x="${cx.toFixed(1)}" y="${h - 2}" text-anchor="middle" font-size="8.5" font-weight="${isKH ? "700" : "400"}" fill="${esc(isKH ? txCol : mtCol)}">${esc(CITY_ONE[c] || c.slice(0, 1))}</text>`;
    });
    out += "</svg>";
    return out;
  }

  /* 水平長條圖（六都比較） */
  function drawHorizontalBars(container, opts) {
    container.innerHTML = "";
    const items = opts.items || [];
    const valid = items.map(it => it.value).filter(v => typeof v === "number" && isFinite(v));
    if (!valid.length) {
      container.innerHTML = '<div class="empty-box">尚未取得資料</div>';
      return;
    }
    const w = Math.max(300, container.clientWidth || 560);
    const rowH = opts.compact ? 30 : 36;
    const barH = opts.compact ? 18 : 22;
    const padT = 8, padB = 10, cityW = 58, valW = 68;
    const h = padT + items.length * rowH + padB;
    const minV = opts.diverging ? Math.min(0, ...valid) : 0;
    const maxV = opts.diverging ? Math.max(0, ...valid) : Math.max(1, ...valid);
    const span = (maxV - minV) || 1;
    const padL = cityW + (minV < 0 ? valW : 8);
    const padR = maxV > 0 ? valW : 16;
    const plotW = Math.max(80, w - padL - padR);
    const xOf = v => padL + ((v - minV) / span) * plotW;
    const zeroX = xOf(0);

    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": opts.ariaLabel || "六都橫條圖" });
    const txCol = cssVar("--text"), mtCol = cssVar("--text-muted"), axisCol = cssVar("--axis"), khBand = cssVar("--kh-band");

    items.forEach((it, i) => {
      if (it.city === KH) {
        svg.appendChild(svgEl("rect", { x: 0, y: padT + i * rowH + 1, width: w, height: rowH - 2, rx: 5, fill: khBand }));
      }
    });
    svg.appendChild(svgEl("line", { x1: zeroX, x2: zeroX, y1: padT, y2: padT + items.length * rowH, stroke: axisCol, "stroke-width": 1 }));

    items.forEach((it, i) => {
      const cy = padT + i * rowH + rowH / 2;
      const isKH = it.city === KH;
      const lbl = svgEl("text", { x: cityW - 6, y: cy + 4, "text-anchor": "end", "font-size": 12.5, "font-weight": isKH ? 700 : 500, fill: txCol });
      lbl.textContent = it.label || it.city;
      svg.appendChild(lbl);

      if (typeof it.value !== "number" || !isFinite(it.value)) {
        const na = svgEl("text", { x: zeroX + 6, y: cy + 4, "font-size": 12, fill: mtCol });
        na.textContent = "尚未公布";
        svg.appendChild(na);
        return;
      }
      const isNeg = it.value < 0;
      const bx = isNeg ? xOf(it.value) : zeroX;
      const bw = Math.max(2, Math.abs(xOf(it.value) - zeroX));
      const fill = it.color || getCityColor(it.city);
      const rect = svgEl("rect", { x: bx, y: cy - barH / 2, width: bw, height: barH, rx: 4, fill, style: "cursor:pointer" });
      const fmtV = opts.isPercent ? fmtPctSigned(it.value) : `${fmtInt(it.value)} ${opts.unit || ""}`;
      rect.addEventListener("pointermove", e => showTooltip(e.clientX, e.clientY, opts.tooltipTitle || it.city, [{ label: it.city, value: fmtV, isKH }]));
      rect.addEventListener("pointerleave", hideTooltip);
      svg.appendChild(rect);

      const vt = svgEl("text", {
        x: isNeg ? bx - 5 : bx + bw + 6,
        y: cy + 4,
        "text-anchor": isNeg ? "end" : "start",
        "font-size": 12,
        "font-weight": isKH ? 700 : 500,
        fill: txCol
      });
      vt.textContent = opts.isPercent ? fmtPctSigned(it.value) : fmtInt(it.value);
      svg.appendChild(vt);
    });
    container.appendChild(svg);
  }

  /* 折線圖：支援「高雄 vs 六都平均（帶差距填色）」或「展開六都」 */
  function drawTrendLineChart(container, opts) {
    container.innerHTML = "";
    const labels = opts.labels || [];
    const series = opts.series || [];
    if (!labels.length || !series.length) {
      container.innerHTML = '<div class="empty-box">目前無資料可顯示</div>';
      return;
    }
    const w = Math.max(310, container.clientWidth || 680);
    const h = w < 480 ? 240 : 290;
    const padL = 44, padR = 20, padT = 22, padB = 30;
    const plotW = w - padL - padR, plotH = h - padT - padB;

    let maxV = 0;
    series.forEach(s => s.values.forEach(v => { if (typeof v === "number" && isFinite(v) && v > maxV) maxV = v; }));
    maxV = Math.max(5, Math.ceil(maxV * 1.12));

    const xOf = i => labels.length === 1 ? padL + plotW / 2 : padL + (i / (labels.length - 1)) * plotW;
    const yOf = v => padT + plotH - (v / maxV) * plotH;

    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": opts.ariaLabel || "逐月趨勢圖" });
    const gridCol = cssVar("--grid"), axisCol = cssVar("--axis"), mtCol = cssVar("--text-muted"), txCol = cssVar("--text");

    for (let t = 0; t <= 4; t++) {
      const val = Math.round((maxV / 4) * t);
      const y = yOf(val);
      svg.appendChild(svgEl("line", { x1: padL, x2: padL + plotW, y1: y, y2: y, stroke: t === 0 ? axisCol : gridCol }));
      const lbl = svgEl("text", { x: padL - 6, y: y + 4, "text-anchor": "end", "font-size": 11, fill: mtCol });
      lbl.textContent = fmtInt(val);
      svg.appendChild(lbl);
    }

    // 參考線（113-09 警方計算方式改變）
    if (opts.refIndex !== null && opts.refIndex >= 0 && opts.refIndex < labels.length) {
      const rx = xOf(opts.refIndex);
      svg.appendChild(svgEl("line", { x1: rx, x2: rx, y1: padT, y2: padT + plotH, stroke: axisCol, "stroke-dasharray": "4 3" }));
      const rt = svgEl("text", { x: rx > padL + plotW * 0.65 ? rx - 4 : rx + 4, y: padT - 6, "text-anchor": rx > padL + plotW * 0.65 ? "end" : "start", "font-size": 10.5, fill: mtCol });
      rt.textContent = opts.refLabel || "113/09 計算方式改變";
      svg.appendChild(rt);
    }

    // X 軸刻度
    const tickCount = w < 460 ? 5 : 8;
    const step = Math.max(1, Math.ceil((labels.length - 1) / (tickCount - 1)));
    for (let i = 0; i < labels.length; i += step) {
      const x = xOf(i);
      const tl = svgEl("text", { x, y: padT + plotH + 18, "text-anchor": i === 0 ? "start" : "middle", "font-size": 11, fill: mtCol });
      tl.textContent = labels[i].replace("-", "/");
      svg.appendChild(tl);
    }

    // 若為「高雄 vs 六都平均」模式，畫兩線之間淡色差距填色
    if (opts.fillGap && series.length === 2) {
      const khS = series.find(s => s.isKH);
      const avgS = series.find(s => s.isAvg);
      if (khS && avgS) {
        let segPtsTop = [], segPtsBot = [];
        const flush = () => {
          if (segPtsTop.length >= 2) {
            const d = "M" + segPtsTop.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" L") +
              " L" + segPtsBot.reverse().map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" L") + " Z";
            svg.appendChild(svgEl("path", { d, fill: cssVar("--city-kh"), "fill-opacity": 0.13 }));
          }
          segPtsTop = []; segPtsBot = [];
        };
        labels.forEach((_, idx) => {
          const v1 = khS.values[idx], v2 = avgS.values[idx];
          if (typeof v1 === "number" && typeof v2 === "number") {
            segPtsTop.push([xOf(idx), yOf(v1)]);
            segPtsBot.push([xOf(idx), yOf(v2)]);
          } else {
            flush();
          }
        });
        flush();
      }
    }

    // 畫折線（非高雄先畫，高雄最上層）
    const ordered = series.slice().sort((a, b) => (a.isKH ? 1 : 0) - (b.isKH ? 1 : 0));
    ordered.forEach(s => {
      let d = "", down = false;
      s.values.forEach((v, i) => {
        if (typeof v !== "number" || !isFinite(v)) { down = false; return; }
        d += `${down ? " L" : " M"}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`;
        down = true;
      });
      if (!d) return;
      svg.appendChild(svgEl("path", {
        d: d.trim(),
        fill: "none",
        stroke: s.color || getLineColor(s.label),
        "stroke-width": s.isKH ? 3 : (s.isAvg ? 2 : 1.5),
        "stroke-dasharray": s.isAvg ? "5 4" : null,
        "stroke-opacity": s.isKH ? 1 : 0.8,
        "stroke-linejoin": "round",
        "stroke-linecap": "round"
      }));
    });

    // Hover crosshair
    const ch = svgEl("line", { x1: padL, x2: padL, y1: padT, y2: padT + plotH, stroke: txCol, "stroke-dasharray": "3 3", opacity: 0.5, style: "display:none" });
    svg.appendChild(ch);
    const hit = svgEl("rect", { x: padL, y: padT, width: plotW, height: plotH, fill: "transparent", style: "cursor:crosshair" });
    hit.addEventListener("pointermove", e => {
      const rect = svg.getBoundingClientRect();
      const relX = ((e.clientX - rect.left) / rect.width) * w;
      const idx = Math.max(0, Math.min(labels.length - 1, Math.round(((relX - padL) / plotW) * (labels.length - 1))));
      ch.setAttribute("x1", xOf(idx)); ch.setAttribute("x2", xOf(idx)); ch.style.display = "block";
      activeHoverHide = () => { ch.style.display = "none"; };
      const rows = series.map(s => ({
        label: s.label,
        value: typeof s.values[idx] === "number" ? `${s.isAvg ? s.values[idx].toFixed(1) : fmtInt(s.values[idx])} ${opts.unit || ""}` : "尚未公布",
        isKH: !!s.isKH
      }));
      showTooltip(e.clientX, e.clientY, fmtYM(labels[idx]), rows);
    });
    hit.addEventListener("pointerleave", hideTooltip);
    svg.appendChild(hit);
    container.appendChild(svg);
  }

  /* 名次變化圖（Bump Chart：高雄在六都中的歷年名次變化，1 在上、6 在下） */
  function drawBumpChart(container, opts) {
    container.innerHTML = "";
    const points = opts.points || []; // [{year, rank, value}]
    const valid = points.filter(p => p.rank !== null);
    if (valid.length < 2) {
      container.innerHTML = '<div class="empty-box">歷年名次資料不足，無法繪製名次變化圖</div>';
      return;
    }
    const w = Math.max(300, container.clientWidth || 540);
    const h = 190;
    const padL = 46, padR = 24, padT = 18, padB = 28;
    const plotW = w - padL - padR, plotH = h - padT - padB;
    const xOf = i => padL + (i / Math.max(1, points.length - 1)) * plotW;
    const yOf = rk => padT + ((rk - 1) / 5) * plotH;

    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": "高雄歷年六都名次變化圖" });
    const gridCol = cssVar("--grid"), mtCol = cssVar("--text-muted"), khCol = cssVar("--city-kh"), txCol = cssVar("--text");

    // 前段 1-3 名淡綠底帶
    svg.appendChild(svgEl("rect", { x: padL, y: padT - 6, width: plotW, height: yOf(3) - padT + 14, rx: 4, fill: cssVar("--rk-top-bg"), opacity: 0.65 }));

    for (let r = 1; r <= 6; r++) {
      const y = yOf(r);
      svg.appendChild(svgEl("line", { x1: padL, x2: padL + plotW, y1: y, y2: y, stroke: gridCol }));
      const rl = svgEl("text", { x: padL - 8, y: y + 4, "text-anchor": "end", "font-size": 11, fill: r <= 3 ? cssVar("--rk-top-tx") : mtCol, "font-weight": r <= 3 ? 700 : 400 });
      rl.textContent = `第 ${r} 名`;
      svg.appendChild(rl);
    }

    let d = "", down = false;
    points.forEach((p, i) => {
      const x = xOf(i);
      const xl = svgEl("text", { x, y: h - 6, "text-anchor": "middle", "font-size": 11, fill: mtCol });
      xl.textContent = `${p.year}年`;
      svg.appendChild(xl);
      if (p.rank !== null) {
        d += `${down ? " L" : " M"}${x.toFixed(1)},${yOf(p.rank).toFixed(1)}`;
        down = true;
      } else { down = false; }
    });
    if (d) {
      svg.appendChild(svgEl("path", { d: d.trim(), fill: "none", stroke: khCol, "stroke-width": 3, "stroke-linejoin": "round" }));
    }

    points.forEach((p, i) => {
      if (p.rank === null) return;
      const cx = xOf(i), cy = yOf(p.rank);
      const c = svgEl("circle", { cx, cy, r: 5.5, fill: khCol, stroke: cssVar("--surface"), "stroke-width": 2, style: "cursor:pointer" });
      c.addEventListener("pointermove", e => showTooltip(e.clientX, e.clientY, `${p.year}年 高雄市`, [
        { label: "六都名次", value: `第 ${p.rank} 名`, isKH: true },
        { label: "數值", value: `${fmtInt(p.value)} ${opts.unit || ""}`, isKH: false }
      ]));
      c.addEventListener("pointerleave", hideTooltip);
      svg.appendChild(c);
      const t = svgEl("text", { x: cx, y: cy - 9, "text-anchor": "middle", "font-size": 10.5, "font-weight": 700, fill: txCol });
      t.textContent = `第${p.rank}`;
      svg.appendChild(t);
    });
    container.appendChild(svg);
  }

  /* 六都方塊地圖（Tile Grid Map：上排 新北／臺北／桃園，中排 臺中，下排 臺南／高雄） */
  function buildTileMapHTML(ranked, unit, lowerIsBetter) {
    const byCity = {};
    ranked.forEach(r => { byCity[r.city] = r; });
    const vals = ranked.map(r => r.value).filter(v => typeof v === "number" && isFinite(v));
    const minV = vals.length ? Math.min(...vals) : 0;
    const maxV = vals.length ? Math.max(...vals) : 1;
    const span = (maxV - minV) || 1;

    const layout = [
      "新北市", "臺北市", "桃園市",
      null, "臺中市", null,
      "臺南市", "高雄市", null
    ];

    const dark = document.documentElement.getAttribute("data-kh-theme") === "dark";
    let html = '<div class="tile-map" role="list" aria-label="六都方塊地圖">';
    layout.forEach(city => {
      if (!city) { html += '<div class="tile-cell is-empty" aria-hidden="true"></div>'; return; }
      const item = byCity[city] || { value: null, rank: null };
      const isKH = city === KH;
      let bg = cssVar("--surface-subtle"), fg = cssVar("--text");
      if (typeof item.value === "number" && isFinite(item.value)) {
        // 越接近「表現較好」越綠，或依數值深淺上色
        const norm = (item.value - minV) / span; // 0..1
        const goodScore = lowerIsBetter ? (1 - norm) : norm;
        const alpha = (0.14 + goodScore * 0.34).toFixed(2);
        bg = dark ? `rgba(110, 196, 146, ${alpha})` : `rgba(46, 125, 82, ${alpha})`;
      }
      html += `<div class="tile-cell${isKH ? " is-kh" : ""}" role="listitem" style="background:${bg};color:${fg}">
        <span class="tile-city">${esc(CITY_SHORT[city])}</span>
        <span class="tile-val num">${item.value !== null ? esc(fmtInt(item.value)) : "—"}</span>
        <span class="tile-rk">${item.rank ? `第 ${item.rank} 名` : "尚未公布"}</span>
      </div>`;
    });
    html += "</div>";
    return html;
  }

  /* 堆疊橫條圖（社宅） */
  function drawStackedBars(container, rows, unit) {
    container.innerHTML = "";
    const w = Math.max(300, container.clientWidth || 560);
    const rowH = 36, barH = 20, padT = 8, padB = 10, labelW = 68, padR = 64;
    const h = padT + rows.length * rowH + padB;
    const maxT = Math.max(1, ...rows.map(r => r.total || 0));
    const plotW = Math.max(80, w - labelW - padR);
    const xOf = v => labelW + (v / maxT) * plotW;

    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": "社宅堆疊長條圖" });
    const txCol = cssVar("--text"), khBand = cssVar("--kh-band");
    rows.forEach((r, i) => {
      const cy = padT + i * rowH + rowH / 2;
      if (r.isKH) svg.appendChild(svgEl("rect", { x: 0, y: padT + i * rowH + 1, width: w, height: rowH - 2, rx: 5, fill: khBand }));
      const lbl = svgEl("text", { x: labelW - 8, y: cy + 4, "text-anchor": "end", "font-size": 12.5, "font-weight": r.isKH ? 700 : 500, fill: txCol });
      lbl.textContent = r.label;
      svg.appendChild(lbl);
      let acc = 0;
      r.segments.forEach(seg => {
        if (!seg.value || seg.value <= 0) return;
        const sx = xOf(acc), sw = Math.max(1, xOf(acc + seg.value) - sx);
        acc += seg.value;
        const rect = svgEl("rect", { x: sx, y: cy - barH / 2, width: sw, height: barH, fill: seg.color, style: "cursor:pointer" });
        rect.addEventListener("pointermove", e => {
          const tip = r.segments.map(s => ({ label: s.key, value: `${fmtInt(s.value)} ${unit}` }))
            .concat([{ label: "達成數（已完工＋興建中）", value: `${fmtInt(r.total)} ${unit}`, isKH: true }]);
          if (r.plan !== undefined) tip.push({ label: "規劃中", value: `${fmtInt(r.plan)} ${unit}` });
          showTooltip(e.clientX, e.clientY, r.label, tip);
        });
        rect.addEventListener("pointerleave", hideTooltip);
        svg.appendChild(rect);
      });
      const tt = svgEl("text", { x: xOf(acc) + 6, y: cy + 4, "font-size": 12, "font-weight": r.isKH ? 700 : 500, fill: txCol });
      tt.textContent = fmtInt(r.total);
      svg.appendChild(tt);
    });
    container.appendChild(svg);
  }

  /* 簡易直條圖（歷年同期比較） */
  function drawSimpleBars(container, groups, unit) {
    container.innerHTML = "";
    if (!groups.length) { container.innerHTML = '<div class="empty-box">目前無資料</div>'; return; }
    const w = Math.max(300, container.clientWidth || 560);
    const h = 210, padL = 40, padR = 16, padT = 22, padB = 28;
    const plotW = w - padL - padR, plotH = h - padT - padB;
    const maxV = Math.max(1, ...groups.map(g => g.value || 0)) * 1.15;
    const band = plotW / groups.length, barW = Math.min(44, band * 0.56);
    const yOf = v => padT + plotH - (v / maxV) * plotH;

    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": "歷年比較長條圖" });
    const axisCol = cssVar("--axis"), mtCol = cssVar("--text-muted"), txCol = cssVar("--text");
    svg.appendChild(svgEl("line", { x1: padL, x2: padL + plotW, y1: padT + plotH, y2: padT + plotH, stroke: axisCol }));

    groups.forEach((g, i) => {
      const cx = padL + i * band + band / 2;
      if (typeof g.value === "number" && isFinite(g.value)) {
        const by = yOf(g.value), bh = Math.max(2, padT + plotH - by);
        const r = svgEl("rect", { x: cx - barW / 2, y: by, width: barW, height: bh, rx: 4, fill: g.color, style: "cursor:pointer" });
        r.addEventListener("pointermove", e => showTooltip(e.clientX, e.clientY, g.label, [{ label: KH, value: `${fmtInt(g.value)} ${unit}`, isKH: true }]));
        r.addEventListener("pointerleave", hideTooltip);
        svg.appendChild(r);
        const vt = svgEl("text", { x: cx, y: Math.max(12, by - 5), "text-anchor": "middle", "font-size": 11.5, "font-weight": g.highlight ? 700 : 500, fill: txCol });
        vt.textContent = fmtInt(g.value);
        svg.appendChild(vt);
      }
      const xl = svgEl("text", { x: cx, y: h - 7, "text-anchor": "middle", "font-size": 11, fill: mtCol });
      xl.textContent = g.label;
      svg.appendChild(xl);
    });
    container.appendChild(svg);
  }

  /* 共用頁尾 */
  function buildFooterHTML(items, includeNPA) {
    let html = '<footer class="page-footer"><h3>資料來源與警語</h3><ul>';
    items.forEach(it => {
      html += `<li><strong>${esc(it.label)}：</strong><a href="${esc(safeUrl(it.url))}" target="_blank" rel="noopener noreferrer">${esc(it.agency)}</a>｜${esc(it.freq)}｜資料至 ${esc(it.cutoff || "尚未取得")}</li>`;
    });
    html += "</ul><p>本頁數據一律取自上述機關官方公開資料，僅供參考；各機關可能事後修正，正式引用請以原機關最新公布為準。</p>";
    if (includeNPA) {
      html += '<p class="npa-note">警政署提醒：各縣市區域特性不一，刑案數據不等同治安好壞，不宜作縣市比較。</p>';
    }
    html += "</footer>";
    return html;
  }

  /* ---------------- 核心指標彙整（供總覽成績單與高雄比較共用） ---------------- */
  function buildAllScorecardItems() {
    const cities = getCities();
    const out = [];

    // 1. 交通 30 日內死亡
    const t30 = AUTO.traffic && AUTO.traffic.series && AUTO.traffic.series[D30_NAME];
    const t30LP = parseYM(latestSixCityYM(t30));
    if (t30 && t30LP) {
      const ranked = computeRanks(cities.map(c => { const r = sumYTD(t30, c, t30LP.year, t30LP.month); return { city: c, value: r ? r.sum : null }; }), "asc");
      const kh = ranked.find(r => r.city === KH);
      const prev = sumYTD(t30, KH, t30LP.year - 1, t30LP.month);
      const spark = getYears(t30).slice(-5).map(y => { const r = sumYTD(t30, KH, y, t30LP.month); return r ? r.sum : null; });
      out.push({
        id: "traffic_30d", domain: "交通", title: "交通 30 日內死亡累計人數", unit: "人", lowerIsBetter: true, isPercent: false,
        khVal: kh.value, prevVal: prev ? prev.sum : null, rankItem: kh, ranked, spark,
        period: `${fmtRange(t30LP.year, t30LP.month)}累計`, cutoff: fmtYM(latestSixCityYM(t30)),
        sourceName: "交通部道安總動員", freq: "每月更新", note: "人數合計，未依人口數換算"
      });
      // 較 109 年同期增減率
      const pctRanked = computeRanks(cities.map(c => {
        const cur = sumYTD(t30, c, t30LP.year, t30LP.month), base = sumYTD(t30, c, BASE_YEAR, t30LP.month);
        return { city: c, value: (cur && base && base.sum > 0) ? ((cur.sum - base.sum) / base.sum) * 100 : null };
      }), "asc");
      const khP = pctRanked.find(r => r.city === KH);
      out.push({
        id: "traffic_30d_109", domain: "交通", title: `交通 30 日內死亡較 ${BASE_YEAR} 年同期增減率`, unit: "%", lowerIsBetter: true, isPercent: true,
        khVal: khP.value, prevVal: 0, rankItem: khP, ranked: pctRanked, spark,
        period: `${fmtRange(t30LP.year, t30LP.month)} vs ${BASE_YEAR}年同期`, cutoff: fmtYM(latestSixCityYM(t30)),
        sourceName: "交通部道安總動員", freq: "每月更新", note: "降幅越多為第 1"
      });
    }

    // 2. 交通 A1
    const tA1 = AUTO.traffic && AUTO.traffic.series && AUTO.traffic.series[A1_NAME];
    const tA1LP = parseYM(latestSixCityYM(tA1));
    if (tA1 && tA1LP) {
      const ranked = computeRanks(cities.map(c => { const r = sumYTD(tA1, c, tA1LP.year, tA1LP.month); return { city: c, value: r ? r.sum : null }; }), "asc");
      const kh = ranked.find(r => r.city === KH);
      const prev = sumYTD(tA1, KH, tA1LP.year - 1, tA1LP.month);
      const spark = getYears(tA1).slice(-5).map(y => { const r = sumYTD(tA1, KH, y, tA1LP.month); return r ? r.sum : null; });
      out.push({
        id: "traffic_a1", domain: "交通", title: "交通 A1 死亡累計人數（24 小時內）", unit: "人", lowerIsBetter: true, isPercent: false,
        khVal: kh.value, prevVal: prev ? prev.sum : null, rankItem: kh, ranked, spark,
        period: `${fmtRange(tA1LP.year, tA1LP.month)}累計`, cutoff: fmtYM(latestSixCityYM(tA1)),
        sourceName: "內政部警政署統計查詢網", freq: "每月更新", note: "事故當場或 24 小時內死亡"
      });
      const pctRanked = computeRanks(cities.map(c => {
        const cur = sumYTD(tA1, c, tA1LP.year, tA1LP.month), base = sumYTD(tA1, c, BASE_YEAR, tA1LP.month);
        return { city: c, value: (cur && base && base.sum > 0) ? ((cur.sum - base.sum) / base.sum) * 100 : null };
      }), "asc");
      const khP = pctRanked.find(r => r.city === KH);
      out.push({
        id: "traffic_a1_109", domain: "交通", title: `交通 A1 死亡較 ${BASE_YEAR} 年同期增減率`, unit: "%", lowerIsBetter: true, isPercent: true,
        khVal: khP.value, prevVal: 0, rankItem: khP, ranked: pctRanked, spark,
        period: `${fmtRange(tA1LP.year, tA1LP.month)} vs ${BASE_YEAR}年同期`, cutoff: fmtYM(latestSixCityYM(tA1)),
        sourceName: "內政部警政署統計查詢網", freq: "每月更新", note: "降幅越多為第 1"
      });
    }

    // 3. 治安：暴力犯罪、重大刑案、槍擊案件
    const violent = AUTO.crime && AUTO.crime.series && AUTO.crime.series["暴力犯罪"];
    const vLP = parseYM(latestSixCityYM(violent));
    if (violent && vLP) {
      const ranked = computeRanks(cities.map(c => { const r = sumYTD(violent, c, vLP.year, vLP.month); return { city: c, value: r ? r.sum : null }; }), "asc");
      const kh = ranked.find(r => r.city === KH);
      const prev = sumYTD(violent, KH, vLP.year - 1, vLP.month);
      const spark = getYears(violent).slice(-5).map(y => { const r = sumYTD(violent, KH, y, vLP.month); return r ? r.sum : null; });
      out.push({
        id: "crime_violent", domain: "治安", title: "暴力犯罪累計件數", unit: "件", lowerIsBetter: true, isPercent: false,
        khVal: kh.value, prevVal: prev ? prev.sum : null, rankItem: kh, ranked, spark,
        period: `${fmtRange(vLP.year, vLP.month)}累計`, cutoff: fmtYM(latestSixCityYM(violent)),
        sourceName: "內政部警政署統計查詢網", freq: "每月更新", note: "件數合計，未依人口數換算"
      });
      const pctR = computeRanks(cities.map(c => {
        const cur = sumYTD(violent, c, vLP.year, vLP.month), base = sumYTD(violent, c, BASE_YEAR, vLP.month);
        return { city: c, value: (cur && base && base.sum > 0) ? ((cur.sum - base.sum) / base.sum) * 100 : null };
      }), "asc");
      out.push({
        id: "crime_violent_109", domain: "治安", title: `暴力犯罪較 ${BASE_YEAR} 年同期增減率`, unit: "%", lowerIsBetter: true, isPercent: true,
        khVal: pctR.find(r => r.city === KH).value, prevVal: 0, rankItem: pctR.find(r => r.city === KH), ranked: pctR, spark,
        period: `${fmtRange(vLP.year, vLP.month)} vs ${BASE_YEAR}年同期`, cutoff: fmtYM(latestSixCityYM(violent)),
        sourceName: "內政部警政署統計查詢網", freq: "每月更新", note: "113 年 9 月起警方計算方式改變"
      });
    }

    const major = AUTO.crime && AUTO.crime.series && AUTO.crime.series["重大刑案"];
    const mLP = parseYM(latestSixCityYM(major));
    if (major && mLP) {
      const ranked = computeRanks(cities.map(c => { const r = sumYTD(major, c, mLP.year, mLP.month); return { city: c, value: r ? r.sum : null }; }), "asc");
      const kh = ranked.find(r => r.city === KH);
      const prev = sumYTD(major, KH, mLP.year - 1, mLP.month);
      const spark = getYears(major).slice(-5).map(y => { const r = sumYTD(major, KH, y, mLP.month); return r ? r.sum : null; });
      out.push({
        id: "crime_major", domain: "治安", title: "重大刑案累計件數", unit: "件", lowerIsBetter: true, isPercent: false,
        khVal: kh.value, prevVal: prev ? prev.sum : null, rankItem: kh, ranked, spark,
        period: `${fmtRange(mLP.year, mLP.month)}累計`, cutoff: fmtYM(latestSixCityYM(major)),
        sourceName: "內政部警政署統計查詢網", freq: "每月更新", note: "重大刑案＝暴力犯罪＋重大竊盜"
      });
    }

    if (MANUAL && MANUAL.gun && MANUAL.gun.six) {
      const g = MANUAL.gun, gp = parseYM(g.latest);
      const ranked = computeRanks(cities.map(c => ({ city: c, value: g.six[c] })), "asc");
      const kh = ranked.find(r => r.city === KH);
      const ys = Object.keys(g.same || {}).map(Number).sort((a, b) => a - b);
      const spark = ys.slice(-5).map(y => g.same[y]);
      out.push({
        id: "crime_gun", domain: "治安", title: "槍擊案件累計件數", unit: "件", lowerIsBetter: true, isPercent: false,
        khVal: kh.value, prevVal: gp ? g.same[gp.year - 1] : null, rankItem: kh, ranked, spark,
        period: gp ? `${fmtRange(gp.year, gp.month)}累計` : "—", cutoff: fmtYM(g.latest),
        sourceName: "高雄市議會公開報告", freq: "每半年（人工）", note: "六都數字為市府彙整"
      });
    }

    // 4. 職安
    const lPeriods = (AUTO.labor && AUTO.labor.periods || []).slice().sort((a, b) => b.year !== a.year ? b.year - a.year : b.months - a.months);
    const lLatest = lPeriods[0];
    if (lLatest) {
      const ranked = computeRanks(cities.map(c => ({ city: c, value: lLatest.deaths ? lLatest.deaths[c] : null })), "asc");
      const kh = ranked.find(r => r.city === KH);
      const prevSame = lPeriods.find(p => p.year === lLatest.year - 1 && p.months === lLatest.months);
      const prevVal = prevSame && prevSame.deaths ? prevSame.deaths[KH] : null;
      const spark = lPeriods.filter(p => p.months === lLatest.months).sort((a, b) => a.year - b.year).map(p => p.deaths[KH]);
      out.push({
        id: "labor_deaths", domain: "職安", title: "重大職災死亡累計人數（全產業）", unit: "人", lowerIsBetter: true, isPercent: false,
        khVal: kh.value, prevVal, rankItem: kh, ranked, spark,
        period: `${fmtRange(lLatest.year, lLatest.months)}累計`, cutoff: fmtRange(lLatest.year, lLatest.months),
        sourceName: "勞動部職安署", freq: "每季更新", note: "尚待認定案件未列入"
      });
      if (prevSame) {
        const pctR = computeRanks(cities.map(c => {
          const cv = lLatest.deaths[c], pv = prevSame.deaths[c];
          return { city: c, value: (typeof cv === "number" && typeof pv === "number" && pv > 0) ? ((cv - pv) / pv) * 100 : null };
        }), "asc");
        out.push({
          id: "labor_yoy", domain: "職安", title: "職災死亡最新期別年增減率", unit: "%", lowerIsBetter: true, isPercent: true,
          khVal: pctR.find(r => r.city === KH).value, prevVal: 0, rankItem: pctR.find(r => r.city === KH), ranked: pctR, spark,
          period: `${fmtRange(lLatest.year, lLatest.months)} vs 去年同期`, cutoff: fmtRange(lLatest.year, lLatest.months),
          sourceName: "勞動部職安署", freq: "每季更新", note: "降幅越多為第 1"
        });
      }
    }

    // 5. 社宅
    const hSnaps = AUTO.housing && AUTO.housing.snapshots ? Object.keys(AUTO.housing.snapshots).sort() : [];
    const hLatest = (AUTO.housing && AUTO.housing.latest) || hSnaps[hSnaps.length - 1];
    if (hLatest && AUTO.housing.snapshots[hLatest]) {
      const snap = AUTO.housing.snapshots[hLatest];
      const achR = computeRanks(cities.map(c => ({ city: c, value: snap[c] && snap[c]["小計"] ? snap[c]["小計"]["達成數"] : null })), "desc");
      const bdR = computeRanks(cities.map(c => ({ city: c, value: snap[c] && snap[c]["小計"] ? snap[c]["小計"]["興建中"] : null })), "desc");
      out.push({
        id: "housing_ach", domain: "社宅", title: "社宅達成數（已完工＋興建中）", unit: "戶", lowerIsBetter: false, isPercent: false,
        khVal: achR.find(r => r.city === KH).value, prevVal: null, rankItem: achR.find(r => r.city === KH), ranked: achR, spark: [],
        period: `截至 ${fmtSnapshot(hLatest)}`, cutoff: fmtSnapshot(hLatest),
        sourceName: "內政部不動產資訊平台", freq: "每月更新", note: "含中央與地方興辦"
      });
      out.push({
        id: "housing_build", domain: "社宅", title: "社宅興建中戶數", unit: "戶", lowerIsBetter: false, isPercent: false,
        khVal: bdR.find(r => r.city === KH).value, prevVal: null, rankItem: bdR.find(r => r.city === KH), ranked: bdR, spark: [],
        period: `截至 ${fmtSnapshot(hLatest)}`, cutoff: fmtSnapshot(hLatest),
        sourceName: "內政部不動產資訊平台", freq: "每月更新", note: "含中央與地方興辦"
      });
    }

    // 6. 經濟（六都可比之核心指標自動納入成績單；單一實體如南科/高雄港/小港機場不列六都排名）
    const econInds = Object.values((AUTO.economy && AUTO.economy.indicators) || {});
    econInds.forEach(ind => {
      if (!ind || !ind.latest || !ind.series || ind.single_entity) return;
      const lat = ind.latest;
      const lp = parseYM(lat);
      const prevYM = lp ? `${lp.year - 1}-${pad2(lp.month)}` : null;
      const lower = ind.direction === "lower_better";
      const valRanked = computeRanks(cities.map(c => ({ city: c, value: ind.series[c] ? ind.series[c][lat] : null })), lower ? "asc" : "desc");
      const khV = valRanked.find(r => r.city === KH);
      const prevVal = (prevYM && ind.series[KH]) ? ind.series[KH][prevYM] : null;
      const keys = Object.keys(ind.series[KH] || {}).sort();
      const spark = keys.slice(-6).map(k => ind.series[KH][k]);
      out.push({
        id: "econ_" + ind.id, domain: "經濟", title: ind.name, unit: ind.unit, lowerIsBetter: lower, isPercent: ind.unit === "%",
        khVal: khV ? khV.value : null, prevVal: typeof prevVal === "number" ? prevVal : null,
        rankItem: khV, ranked: valRanked, spark,
        period: fmtYM(lat), cutoff: fmtYM(lat),
        sourceName: ind.meta.source_name, freq: ind.meta.frequency, note: ind.meta.note
      });
    });

    // 7. 人口（內政部戶政司）
    const popObj = AUTO.population_env && AUTO.population_env.population;
    if (popObj && popObj.latest && popObj.series && popObj.series["人口數"]) {
      const lat = popObj.latest, lp = parseYM(lat);
      const prevYM = lp ? `${lp.year - 1}-${pad2(lp.month)}` : null;
      const popR = computeRanks(cities.map(c => ({ city: c, value: popObj.series["人口數"][c] ? popObj.series["人口數"][c][lat] : null })), "desc");
      const khP = popR.find(r => r.city === KH);
      const pKeys = Object.keys(popObj.series["人口數"][KH] || {}).sort();
      out.push({
        id: "pop_total", domain: "人口環境", title: "現住人口數", unit: "人", lowerIsBetter: false, isPercent: false,
        khVal: khP ? khP.value : null, prevVal: prevYM ? popObj.series["人口數"][KH][prevYM] : null,
        rankItem: khP, ranked: popR, spark: pKeys.slice(-12).map(k => popObj.series["人口數"][KH][k]),
        period: fmtYM(lat), cutoff: fmtYM(lat),
        sourceName: "內政部戶政司", freq: "每月更新", note: "月底設籍現住人口數"
      });
    }

    // 6b. 空氣品質（PM2.5 年均值、空品良好日數比例）
    const envObj = AUTO.population_env && AUTO.population_env.environment;
    if (envObj && envObj.latest && envObj.series) {
      const eLat = envObj.latest;
      const pmS = envObj.series["PM2.5年均值"];
      if (pmS && pmS[KH] && typeof pmS[KH][eLat] === "number") {
        const pmKeys = Object.keys(pmS[KH]).sort();
        const prevKey = pmKeys.length >= 2 ? pmKeys[pmKeys.length - 2] : null;
        const pmR = computeRanks(cities.map(c => ({ city: c, value: pmS[c] ? pmS[c][eLat] : null })), "asc");
        const khPm = pmR.find(r => r.city === KH);
        out.push({
          id: "env_pm25", domain: "人口環境", title: "PM2.5 年均值", unit: "μg/m³", lowerIsBetter: true, isPercent: false,
          khVal: khPm ? khPm.value : null, prevVal: prevKey ? pmS[KH][prevKey] : null,
          rankItem: khPm, ranked: pmR, spark: pmKeys.map(k => pmS[KH][k]),
          period: `至 ${fmtYM(eLat)}`, cutoff: fmtYM(eLat),
          sourceName: "環境部空品監測網", freq: "每月更新", note: "各測站月報彙總均值（越低越好）"
        });
      }
      const gdS = envObj.series["空品良好日數比例"];
      if (gdS && gdS[KH] && typeof gdS[KH][eLat] === "number") {
        const gdKeys = Object.keys(gdS[KH]).sort();
        const prevKey = gdKeys.length >= 2 ? gdKeys[gdKeys.length - 2] : null;
        const gdR = computeRanks(cities.map(c => ({ city: c, value: gdS[c] ? gdS[c][eLat] : null })), "desc");
        const khGd = gdR.find(r => r.city === KH);
        out.push({
          id: "env_good_days", domain: "人口環境", title: "空品良好／普通日數比例", unit: "%", lowerIsBetter: false, isPercent: true,
          khVal: khGd ? khGd.value : null, prevVal: prevKey ? gdS[KH][prevKey] : null,
          rankItem: khGd, ranked: gdR, spark: gdKeys.map(k => gdS[KH][k]),
          period: `至 ${fmtYM(eLat)}`, cutoff: fmtYM(eLat),
          sourceName: "環境部空品監測網", freq: "每月更新", note: "AQI ≤ 100 日數占全年／當年比例（越高越好）"
        });
      }
    }

    // 計算是否符合「高雄領先項目」（六都前 3 名、增減率須實際改善）
    out.forEach(it => {
      const r = it.rankItem;
      const pctBad = it.isPercent && it.unit === "%" && it.prevVal === 0 && (it.lowerIsBetter ? it.khVal >= 0 : it.khVal <= 0);
      it.isLeading = !!(r && r.rank !== null && r.rank <= 3 && !pctBad);
      if (it.khVal !== null && it.prevVal !== null && !(it.isPercent && it.prevVal === 0)) {
        it.improved = it.lowerIsBetter ? (it.khVal < it.prevVal) : (it.khVal > it.prevVal);
      } else if (it.isPercent && it.khVal !== null && it.prevVal === 0) {
        it.improved = it.lowerIsBetter ? (it.khVal < 0) : (it.khVal > 0);
      } else {
        it.improved = null;
      }
    });
    return out;
  }

  /* ---------------- 1. 總覽 (OVERVIEW) ---------------- */
  function renderOverview() {
    const panel = document.getElementById("panel-overview");
    const allItems = buildAllScorecardItems();
    const totalN = allItems.length;
    const top3Count = allItems.filter(it => it.rankItem && it.rankItem.rank !== null && it.rankItem.rank <= 3).length;
    const improvedCount = allItems.filter(it => it.improved === true).length;

    const cities = getCities();
    const cards = [];

    // 卡片 1：交通（30 日內死亡）
    const tItem = allItems.find(x => x.id === "traffic_30d");
    if (tItem) {
      const miniMap = {}; tItem.ranked.forEach(r => { miniMap[r.city] = r.value; });
      const t30 = AUTO.traffic.series[D30_NAME][KH] || {};
      const mKeys = Object.keys(t30).sort().slice(-12);
      cards.push({
        tab: "traffic", theme: "traffic", title: "交通｜30 日內死亡",
        big: fmtInt(tItem.khVal), unit: "人", period: tItem.period,
        delta: deltaPillHTML(tItem.khVal, tItem.prevVal, "人", true),
        rank: rankBadgeHTML(tItem.rankItem), dir: dirIconHTML(true),
        spark: mKeys.map(k => t30[k]), miniMap, cutoff: tItem.cutoff, freq: "每月更新"
      });
    }

    // 卡片 2：治安（暴力犯罪）
    const cItem = allItems.find(x => x.id === "crime_violent");
    if (cItem) {
      const miniMap = {}; cItem.ranked.forEach(r => { miniMap[r.city] = r.value; });
      const vS = AUTO.crime.series["暴力犯罪"][KH] || {};
      const mKeys = Object.keys(vS).sort().slice(-12);
      cards.push({
        tab: "crime", theme: "crime", title: "治安｜暴力犯罪",
        big: fmtInt(cItem.khVal), unit: "件", period: cItem.period,
        delta: deltaPillHTML(cItem.khVal, cItem.prevVal, "件", true),
        rank: rankBadgeHTML(cItem.rankItem), dir: dirIconHTML(true),
        spark: mKeys.map(k => vS[k]), miniMap, cutoff: cItem.cutoff, freq: "每月更新"
      });
    }

    // 卡片 3：職安
    const lItem = allItems.find(x => x.id === "labor_deaths");
    if (lItem) {
      const miniMap = {}; lItem.ranked.forEach(r => { miniMap[r.city] = r.value; });
      cards.push({
        tab: "labor", theme: "labor", title: "職安｜重大職災死亡",
        big: fmtInt(lItem.khVal), unit: "人", period: lItem.period,
        delta: deltaPillHTML(lItem.khVal, lItem.prevVal, "人", true),
        rank: rankBadgeHTML(lItem.rankItem), dir: dirIconHTML(true),
        spark: lItem.spark, miniMap, cutoff: lItem.cutoff, freq: "每季更新"
      });
    }

    // 卡片 4：社宅
    const hItem = allItems.find(x => x.id === "housing_ach");
    const hbItem = allItems.find(x => x.id === "housing_build");
    if (hItem) {
      const miniMap = {}; hItem.ranked.forEach(r => { miniMap[r.city] = r.value; });
      cards.push({
        tab: "housing", theme: "housing", title: "社宅｜達成數（已完工＋興建中）",
        big: fmtInt(hItem.khVal), unit: "戶", period: hItem.period,
        delta: hbItem ? `<span class="delta-pill is-good">興建中 ${fmtInt(hbItem.khVal)} 戶（六都第 ${hbItem.rankItem.rank}）</span>` : "",
        rank: rankBadgeHTML(hItem.rankItem), dir: dirIconHTML(false),
        spark: [], miniMap, cutoff: hItem.cutoff, freq: "每月更新"
      });
    }

    // 卡片 5：經濟（營利事業銷售額當年累計＋六都 YoY 排名）
    const econInds = (AUTO.economy && AUTO.economy.indicators) || {};
    const salesInd = econInds.business_sales;
    const unempInd = econInds.unemployment_rate;
    if (salesInd && salesInd.latest && salesInd.series && salesInd.series[KH]) {
      const lat = salesInd.latest, lp = parseYM(lat);
      const prevYM = lp ? `${lp.year - 1}-${pad2(lp.month)}` : null;
      const khCur = salesInd.series[KH][lat];
      const khPrev = prevYM ? salesInd.series[KH][prevYM] : null;
      const miniMap = {};
      const yoyEntries = cities.map(c => {
        const cv = salesInd.series[c] ? salesInd.series[c][lat] : null;
        const pv = (prevYM && salesInd.series[c]) ? salesInd.series[c][prevYM] : null;
        miniMap[c] = cv;
        return { city: c, value: (typeof cv === "number" && typeof pv === "number" && pv > 0) ? ((cv - pv) / pv) * 100 : null };
      });
      const yoyR = computeRanks(yoyEntries, "desc").find(r => r.city === KH);
      const sKeys = Object.keys(salesInd.series[KH]).sort();
      const unempKh = (unempInd && unempInd.latest && unempInd.series && unempInd.series[KH]) ? unempInd.series[KH][unempInd.latest] : null;
      cards.push({
        tab: "economy", theme: "economy", title: "經濟｜營利事業銷售額",
        big: typeof khCur === "number" ? (khCur / 1000000).toFixed(2) : "尚未取得",
        unit: "兆元", period: lp ? `${fmtRange(lp.year, lp.month)}累計` : "",
        delta: deltaPillHTML(khCur, khPrev, "百萬元", false) + (unempKh !== null ? ` <span class="rk rk-top">失業率 ${unempKh.toFixed(1)}%</span>` : ""),
        rank: rankBadgeHTML(yoyR), dir: '<span class="dir-tag">✓ 成長率排名</span>',
        spark: sKeys.map(k => salesInd.series[KH][k]), miniMap, cutoff: fmtYM(lat), freq: "每月更新"
      });
    } else {
      cards.push({
        tab: "economy", theme: "economy", title: "經濟｜民生與產業指標",
        big: "尚未取得", unit: "", period: "12 項官方指標（4 層架構）",
        delta: '<span class="delta-pill is-flat">點擊檢視四層經濟指標與 S 廊帶</span>',
        rank: '<span class="rk rk-na">待資料串接</span>', dir: dirIconHTML(false),
        spark: [], miniMap: null, cutoff: "尚未取得", freq: "每月／每年"
      });
    }

    // 卡片 6：軌道建設（讀取 manual.json）
    const rail = MANUAL && MANUAL.rail;
    const constructing = rail ? rail.lines.filter(l => l.status === "constructing") : [];
    const lrtCum = rail && rail.ridership ? rail.ridership.lrt_cumulative_10k : null;
    cards.push({
      tab: "traffic", hashTarget: "traffic-rail", theme: "traffic", title: "軌道建設｜四線齊發進度",
      big: constructing.length ? `${constructing.length} 條` : "—", unit: "施工中路線",
      period: rail ? `資料至 ${fmtYM(rail.period_latest)}` : "",
      delta: lrtCum ? `<span class="delta-pill is-good">輕軌累計運量 ${fmtInt(lrtCum)} 萬人次</span>` : "",
      rank: rail && rail["待核對"] ? '<span class="badge-verify">待核對最新月報</span>' : '<span class="rk rk-top">持續推進</span>',
      dir: '<span class="dir-tag">含紫線審議進度</span>',
      spark: [], miniMap: null, cutoff: rail ? fmtYM(rail.period_latest) : "—", freq: "人工更新"
    });

    let html = `
      <div class="scorecard-banner">
        <p class="scorecard-headline num">
          高雄施政成績單：共 <strong>${totalN}</strong> 項可比指標，高雄有 <strong>${top3Count}</strong> 項為六都前 3 名、<strong>${improvedCount}</strong> 項比去年同期改善。
        </p>
        <div class="scorecard-pills">
          <a class="btn" href="#edge" data-nav="edge">查看完整成績單總表 →</a>
        </div>
      </div>
      ${rankLegendHTML()}
      <div class="kpi-grid">`;

    cards.forEach(c => {
      html += `<a class="kpi-card" href="#${esc(c.hashTarget || c.tab)}" data-nav="${esc(c.tab)}" ${c.hashTarget ? `data-scroll="${esc(c.hashTarget)}"` : ""}>
        <div class="kpi-head t-${esc(c.theme)}">
          <span class="kpi-label">${esc(c.title)}</span>
          ${c.rank}
        </div>
        <div class="kpi-body">
          <div class="kpi-value-row">
            <div><span class="kpi-big num">${esc(c.big)}</span><span class="kpi-unit">${esc(c.unit)}</span></div>
            <span class="kpi-period">${esc(c.period)}</span>
          </div>
          <div class="kpi-meta-row">${c.delta} ${c.dir}</div>
          ${(c.spark.length >= 2 || c.miniMap) ? `<div class="kpi-spark-row">
            <div class="kpi-spark-box">${buildSparklineSVG(c.spark, cssVar("--city-kh"))}</div>
            ${c.miniMap ? `<div class="kpi-mini-box">${buildMiniBarsSVG(c.miniMap)}</div>` : ""}
          </div>` : ""}
        </div>
        <div class="kpi-footer">
          <span>資料至 ${esc(c.cutoff)}｜${esc(c.freq)}</span>
          <span class="kpi-action">查看明細 →</span>
        </div>
      </a>`;
    });

    html += "</div>";
    html += buildFooterHTML([
      { label: "交通 30 日內", agency: "交通部道安總動員", url: "https://roadsafety.tw/", freq: "每月更新", cutoff: tItem ? tItem.cutoff : "—" },
      { label: "治安與 A1", agency: "內政部警政署統計查詢網", url: "https://ba.npa.gov.tw/statis/webMain.aspx?k=defjsp", freq: "每月更新", cutoff: cItem ? cItem.cutoff : "—" },
      { label: "職安", agency: "勞動部職安署", url: "https://www.osha.gov.tw/48110/48417/198096/198099/lpsimplelist", freq: "每季更新", cutoff: lItem ? lItem.cutoff : "—" },
      { label: "社宅", agency: "內政部不動產資訊平台", url: "https://pip.moi.gov.tw/Publicize/Info/B5010?mode=7", freq: "每月更新", cutoff: hItem ? hItem.cutoff : "—" }
    ], false);

    panel.innerHTML = html;
    bindNavLinks(panel);
  }

  /* ---------------- 2 & 3. 交通 / 治安共用趨勢與排行渲染 ---------------- */
  function renderSeriesTab(domain) {
    const isCrime = domain === "crime";
    const panel = document.getElementById("panel-" + domain);
    const st = state[domain];
    const domObj = isCrime ? AUTO.crime : AUTO.traffic;
    const cities = getCities();

    if (isCrime && st.metric === GUN_NAME) {
      renderGunSubtab(panel);
      return;
    }

    const metrics = Object.keys((domObj && domObj.series) || {});
    if (!metrics.includes(st.metric)) st.metric = isCrime ? "暴力犯罪" : D30_NAME;

    const mSeries = domObj.series[st.metric] || {};
    const unit = isCrime ? (st.metric === "酒駕死亡" ? "人" : "件") : "人";
    const latestYM = latestSixCityYM(mSeries);
    const lp = parseYM(latestYM);
    const years = getYears(mSeries);
    const latestYear = lp ? lp.year : (years[years.length - 1] || 115);
    const latestMonth = lp ? lp.month : 12;

    if (!years.includes(st.startYear)) st.startYear = Math.max(years[0] || latestYear, latestYear - 4);
    if (!years.includes(st.endYear)) st.endYear = latestYear;
    if (st.startYear > st.endYear) st.startYear = st.endYear;

    const ranked = computeRanks(cities.map(c => {
      const r = lp ? sumYTD(mSeries, c, lp.year, lp.month) : null;
      return { city: c, value: r ? r.sum : null };
    }), "asc");
    const khR = ranked.find(r => r.city === KH);
    const prevObj = lp ? sumYTD(mSeries, KH, lp.year - 1, lp.month) : null;
    const isA1 = !isCrime && st.metric === A1_NAME;
    const srcName = isA1 || isCrime ? "內政部警政署統計查詢網" : "交通部道安總動員";
    const metaLbl = chartMetaLabel(fmtYM(latestYM), "每月更新", srcName);

    let html = `<div class="section-head">
      <div class="section-title-wrap">
        <span class="topic-dot t-${domain}"></span>
        <h2 class="section-title">${isCrime ? "治安統計" : "交通死亡統計"}｜${esc(st.metric)}</h2>
        ${!isCrime ? `<button type="button" class="info-btn" id="traffic-info-btn" aria-expanded="${st.infoOpen}" title="了解 30 日內死亡與 A1 算法差異">ⓘ</button>` : ""}
        ${dirIconHTML(true)}
      </div>
      <p class="section-sub">單位：${unit}</p>
    </div>`;

    if (!isCrime) {
      html += `<div class="info-popover${st.infoOpen ? " open" : ""}" id="traffic-info-box">
        <strong>30 日內死亡 vs A1（24 小時內死亡）有什麼不同？</strong><br>
        • <strong>30 日內死亡（預設，交通部道安總動員）</strong>：事故發生後 30 日內因傷重不治者皆計入，較貼近真實事故致死規模（112 年後為初估值）。<br>
        • <strong>A1 死亡（進階切換，警政署）</strong>：僅計事故當場或 24 小時內死亡者，數字較少，兩者口徑不同不可混用。
      </div>`;
    }

    html += failedBannerHTML(domain, fmtYM(latestYM));

    // 一句話重點判讀
    html += `<div class="insight-line num t-${domain}">
      高雄今年 1–${latestMonth} 月累計 <strong>${fmtInt(khR.value)} ${unit}</strong>，
      ${deltaPillHTML(khR.value, prevObj ? prevObj.sum : null, unit, true)}，
      <span style="white-space:nowrap">六都中 ${rankBadgeHTML(khR)}。</span>
      ${isCrime && st.metric === "竊盜" ? "（註：113 年 9 月起警方計算方式改變，前後不宜直接比較）" : ""}
      ${isCrime && st.metric === "酒駕死亡" ? "（註：官方尚未公布之月份已自動標示為尚未公布，不計入累計）" : ""}
    </div>`;

    // 指標切換（交通：預設 30 日內，A1 放「進階」切換；治安：子標籤）
    if (!isCrime) {
      html += `<div class="filters">
        <div class="filter-group">
          <span class="filter-label">統計口徑（進階切換）</span>
          <div class="seg-group" role="group">
            <button type="button" class="seg-btn" data-tmetric="${D30_NAME}" aria-pressed="${st.metric === D30_NAME}">30 日內死亡（預設）</button>
            <button type="button" class="seg-btn" data-tmetric="${A1_NAME}" aria-pressed="${st.metric === A1_NAME}">進階：A1（24 小時內）</button>
          </div>
        </div>
        <div class="filter-group">
          <span class="filter-label">快速跳轉</span>
          <button type="button" class="btn" id="jump-rail-btn">🚆 查看軌道建設進度 ↓</button>
        </div>
      </div>`;
    } else {
      const mainM = ["暴力犯罪", GUN_NAME, "重大刑案"];
      const otherM = metrics.filter(m => !mainM.includes(m));
      html += '<div class="sub-tabs"><div class="sub-row">' +
        mainM.map(m => `<button type="button" class="sub-tab is-main" data-cmetric="${esc(m)}" aria-pressed="${m === st.metric}">${esc(m)}</button>`).join("") +
        '</div><div class="sub-row">' +
        otherM.map(m => `<button type="button" class="sub-tab" data-cmetric="${esc(m)}" aria-pressed="${m === st.metric}">${esc(m)}</button>`).join("") +
        "</div></div>";
    }

    // 六都今年 1-X 月累計比較（橫條圖／方塊地圖切換，避免同數據重複並排）
    html += `<div class="card">
      <div class="chart-head">
        <div>
          <h3 class="chart-title">六都 ${latestYear} 年 1–${latestMonth} 月累計（由少到多）</h3>
          <span class="chart-meta">${esc(metaLbl)}</span>
        </div>
        <div class="seg-group" role="group" aria-label="檢視切換">
          <button type="button" class="seg-btn" data-v6="bar" aria-pressed="${st.view6 === "bar"}">橫條圖</button>
          <button type="button" class="seg-btn" data-v6="map" aria-pressed="${st.view6 === "map"}">六都方塊地圖</button>
        </div>
      </div>
      ${st.view6 === "map" ? buildTileMapHTML(ranked, unit, true) : `<div class="chart-box" id="${domain}-rank-bar"></div>`}
    </div>`;

    // 趨勢圖控制列（預設「高雄 vs 六都平均」，按鈕「展開六都」；白話切換「今年 1–X 月 vs 往年 1–X 月」）
    html += `<div class="filters">
      <div class="filter-group">
        <span class="filter-label">檢視方式</span>
        <div class="seg-group" role="group">
          <button type="button" class="seg-btn" data-mode="monthly" aria-pressed="${st.mode === "monthly"}">逐月趨勢</button>
          <button type="button" class="seg-btn" data-mode="ytd" aria-pressed="${st.mode === "ytd"}">今年 1–${latestMonth} 月 vs 往年 1–${latestMonth} 月</button>
        </div>
      </div>
      ${st.mode === "monthly" ? `<div class="filter-group">
        <span class="filter-label">折線顯示</span>
        <button type="button" class="btn${st.expandAll ? " is-active" : ""}" id="${domain}-expand-btn">${st.expandAll ? "切回：高雄 vs 六都平均" : "展開六都（6 條線）"}</button>
      </div>` : ""}
      <div class="filter-group">
        <span class="filter-label">起訖年</span>
        <div style="display:flex;gap:6px;align-items:center">
          <select class="ctrl" id="${domain}-start">${years.map(y => `<option value="${y}"${y === st.startYear ? " selected" : ""}>${y}年</option>`).join("")}</select>
          <span>至</span>
          <select class="ctrl" id="${domain}-end">${years.map(y => `<option value="${y}"${y === st.endYear ? " selected" : ""}>${y}年</option>`).join("")}</select>
        </div>
      </div>
    </div>`;

    // 主趨勢圖卡
    html += `<div class="card">
      <div class="chart-head">
        <h3 class="chart-title">${st.mode === "monthly"
          ? `${esc(st.metric)}：${st.expandAll ? "六都逐月趨勢" : "高雄 vs 六都平均（逐月）"}`
          : `${esc(st.metric)}：今年 1–${latestMonth} 月 vs 往年 1–${latestMonth} 月`}</h3>
        <span class="chart-meta">${esc(metaLbl)}</span>
      </div>
      ${st.mode === "monthly" ? `<div class="legend">
        <span class="legend-item"><span class="swatch line" style="background:var(--city-kh)"></span>高雄市（粗綠線）</span>
        ${st.expandAll ? '<span class="legend-item"><span class="swatch line" style="background:var(--city-other)"></span>其他五都</span>'
          : '<span class="legend-item"><span class="swatch dashed"></span>六都平均（灰色虛線，淡綠填色為差距）</span>'}
      </div>` : ""}
      <div class="chart-box" id="${domain}-trend"></div>
      ${isCrime && st.metric !== "酒駕死亡" ? '<p class="chart-note">註：113 年 9 月起警方計算方式改變（部分案類改為 1 被害人 1 發生數），前後不宜直接比較。</p>' : ""}
    </div>`;

    // 名次變化圖（Bump Chart）
    html += `<div class="card">
      <div class="chart-head">
        <h3 class="chart-title">高雄市歷年六都名次變化（各年 1–${latestMonth} 月同期）</h3>
        <span class="chart-meta">${esc(metaLbl)}</span>
      </div>
      <p class="chart-sub">越靠上方名次越前段（第 1 名為最少）；淺綠帶為前段（第 1–3 名）。</p>
      <div class="chart-box" id="${domain}-bump"></div>
    </div>`;

    // 收合式資料表 + CSV 下載
    html += `<details class="table-details">
      <summary>檢視篩選資料表與下載 CSV</summary>
      <div class="table-toolbar">
        <span class="section-sub">${esc(st.metric)}（單位：${unit}；未公布月份顯示「尚未公布」）</span>
        <button type="button" class="btn" id="${domain}-csv">下載 CSV</button>
      </div>
      <div class="table-wrap" id="${domain}-table"></div>
    </details>`;

    // 交通分頁專屬：新增軌道建設進度區塊
    if (!isCrime) {
      html += buildRailSectionHTML();
    }

    html += buildFooterHTML(
      isCrime
        ? [{ label: "治安統計", agency: "內政部警政署統計查詢網", url: "https://ba.npa.gov.tw/statis/webMain.aspx?k=defjsp", freq: "每月更新", cutoff: fmtYM(latestYM) }]
        : [
            { label: "30 日內死亡", agency: "交通部道安總動員", url: "https://roadsafety.tw/", freq: "每月更新", cutoff: fmtYM(latestSixCityYM(AUTO.traffic.series[D30_NAME])) },
            { label: "A1 死亡", agency: "內政部警政署統計查詢網", url: "https://ba.npa.gov.tw/statis/webMain.aspx?k=defjsp", freq: "每月更新", cutoff: fmtYM(latestSixCityYM(AUTO.traffic.series[A1_NAME])) },
            { label: "軌道建設", agency: "高雄市政府捷運工程局", url: "https://mtbu.kcg.gov.tw/", freq: "人工更新", cutoff: MANUAL && MANUAL.rail ? fmtYM(MANUAL.rail.period_latest) : "—" }
          ],
      isCrime
    );

    panel.innerHTML = html;

    // 繪製六都橫條圖（僅於橫條圖模式繪製）
    const rkBarEl = document.getElementById(`${domain}-rank-bar`);
    if (rkBarEl) {
      drawHorizontalBars(rkBarEl, {
        items: ranked, unit, tooltipTitle: `${latestYear}年1–${latestMonth}月累計`, ariaLabel: `${st.metric}六都排名`
      });
    }

    // 準備趨勢圖與表格資料
    const selYears = years.filter(y => y >= st.startYear && y <= st.endYear);
    let csvHeaders = [], csvRows = [];

    if (st.mode === "monthly") {
      const mKeys = [];
      selYears.forEach(y => {
        for (let mo = 1; mo <= 12; mo++) {
          const ym = `${y}-${pad2(mo)}`;
          if (cities.some(c => mSeries[c] && ym in mSeries[c])) mKeys.push(ym);
        }
      });
      const khVals = mKeys.map(k => { const p = parseYM(k); return getSeriesVal(mSeries[KH], p.year, p.month); });
      let lineSeries;
      if (st.expandAll) {
        lineSeries = cities.map(c => ({
          label: c, isKH: c === KH,
          values: mKeys.map(k => { const p = parseYM(k); return getSeriesVal(mSeries[c], p.year, p.month); })
        }));
      } else {
        const avgVals = mKeys.map(k => {
          const p = parseYM(k);
          const vs = cities.map(c => getSeriesVal(mSeries[c], p.year, p.month)).filter(v => v !== null);
          return vs.length === cities.length ? vs.reduce((a, b) => a + b, 0) / vs.length : null;
        });
        lineSeries = [
          { label: "高雄市", isKH: true, color: cssVar("--city-kh"), values: khVals },
          { label: "六都平均", isAvg: true, color: cssVar("--axis"), values: avgVals }
        ];
      }
      const refIdx = (isCrime && st.metric !== "酒駕死亡") ? mKeys.indexOf("113-09") : -1;
      drawTrendLineChart(document.getElementById(`${domain}-trend`), {
        labels: mKeys, series: lineSeries, unit, fillGap: !st.expandAll,
        refIndex: refIdx > 0 ? refIdx : null, refLabel: "113/09 警方計算方式改變"
      });
      csvHeaders = ["年月"].concat(cities.map(c => `${c}（${unit}）`));
      csvRows = mKeys.map(k => {
        const p = parseYM(k);
        return [fmtYM(k)].concat(cities.map(c => {
          const v = getSeriesVal(mSeries[c], p.year, p.month);
          return v === null ? "尚未公布" : v;
        }));
      });
    } else {
      // 小倍數各城市同期累計
      const wrap = document.getElementById(`${domain}-trend`);
      const groups = selYears.map(y => {
        const r = sumYTD(mSeries, KH, y, latestMonth);
        return { label: `${y}年`, value: r ? r.sum : null, color: y === latestYear ? cssVar("--city-kh") : cssVar("--bar-gray"), highlight: y === latestYear };
      });
      drawSimpleBars(wrap, groups, unit);
      csvHeaders = [`年度（1–${latestMonth}月累計）`].concat(cities.map(c => `${c}（${unit}）`));
      csvRows = selYears.map(y => [`${y}年1–${latestMonth}月`].concat(cities.map(c => {
        const r = sumYTD(mSeries, c, y, latestMonth);
        return r ? r.sum : "尚未公布";
      })));
    }

    // 名次變化圖（Bump Chart）
    const bumpPts = years.map(y => {
      const rks = computeRanks(cities.map(c => { const r = sumYTD(mSeries, c, y, latestMonth); return { city: c, value: r ? r.sum : null }; }), "asc");
      const k = rks.find(x => x.city === KH);
      return { year: y, rank: k ? k.rank : null, value: k ? k.value : null };
    });
    drawBumpChart(document.getElementById(`${domain}-bump`), { points: bumpPts, unit });

    // 資料表 DOM
    let tHtml = `<table class="data-table"><thead><tr>${csvHeaders.map(h => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>`;
    csvRows.forEach(r => {
      tHtml += `<tr>${r.map((cell, ci) => `<td>${ci === 0 || cell === "尚未公布" ? esc(cell) : esc(fmtInt(Number(cell)))}</td>`).join("")}</tr>`;
    });
    tHtml += "</tbody></table>";
    document.getElementById(`${domain}-table`).innerHTML = tHtml;

    // 綁定事件
    const infoBtn = document.getElementById("traffic-info-btn");
    if (infoBtn) infoBtn.addEventListener("click", () => {
      st.infoOpen = !st.infoOpen;
      infoBtn.setAttribute("aria-expanded", String(st.infoOpen));
      document.getElementById("traffic-info-box").classList.toggle("open", st.infoOpen);
    });
    const jumpRail = document.getElementById("jump-rail-btn");
    if (jumpRail) jumpRail.addEventListener("click", () => {
      const el = document.getElementById("traffic-rail");
      if (el) el.scrollIntoView({ behavior: "smooth" });
    });
    panel.querySelectorAll("[data-tmetric]").forEach(b => b.addEventListener("click", () => { st.metric = b.getAttribute("data-tmetric"); renderSeriesTab("traffic"); }));
    panel.querySelectorAll("[data-cmetric]").forEach(b => b.addEventListener("click", () => { st.metric = b.getAttribute("data-cmetric"); renderSeriesTab("crime"); }));
    panel.querySelectorAll("[data-mode]").forEach(b => b.addEventListener("click", () => { st.mode = b.getAttribute("data-mode"); renderSeriesTab(domain); }));
    panel.querySelectorAll("[data-v6]").forEach(b => b.addEventListener("click", () => { st.view6 = b.getAttribute("data-v6"); renderSeriesTab(domain); }));
    const expBtn = document.getElementById(`${domain}-expand-btn`);
    if (expBtn) expBtn.addEventListener("click", () => { st.expandAll = !st.expandAll; renderSeriesTab(domain); });
    document.getElementById(`${domain}-start`).addEventListener("change", e => { st.startYear = Number(e.target.value); if (st.startYear > st.endYear) st.endYear = st.startYear; renderSeriesTab(domain); });
    document.getElementById(`${domain}-end`).addEventListener("change", e => { st.endYear = Number(e.target.value); if (st.endYear < st.startYear) st.startYear = st.endYear; renderSeriesTab(domain); });
    document.getElementById(`${domain}-csv`).addEventListener("click", () => downloadCSV(`${st.metric}_${st.startYear}-${st.endYear}.csv`, csvHeaders, csvRows));

    if (!isCrime) bindRailInteractions(panel);
  }

  /* ---------------- 軌道建設進度區塊（交通分頁內） ---------------- */
  function buildRailSectionHTML() {
    const rail = MANUAL && MANUAL.rail;
    if (!rail) return "";
    const metaLbl = chartMetaLabel(fmtYM(rail.period_latest), rail.frequency, rail.source_name);
    const stages = rail.stages || [];
    const constructing = rail.lines.filter(l => l.status === "constructing");

    // 1. 階段進度軌
    let tracksHTML = '<div class="rail-track-list">';
    rail.lines.forEach(line => {
      tracksHTML += `<div class="rail-track-row">
        <div class="rail-row-head">
          <span class="rail-line-name"><span class="rail-dot" style="background:${esc(line.color)}"></span>${esc(line.name)} ${line["待核對"] ? '<span class="badge-verify">待核對</span>' : ""}</span>
          <span class="section-sub">${esc(line.open_display)}</span>
        </div>
        <div class="rail-stages">
          ${stages.map((stName, idx) => {
            const isDone = idx < line.stage_index || (line.stage_index === 5 && idx === 5);
            const isCur = idx === line.stage_index;
            const nodeStyle = isDone || isCur ? `background:${esc(line.color)};border-color:${esc(line.color)};color:#fff` : "";
            return `<div class="rail-step${isDone ? " is-done" : ""}${isCur ? " is-current" : ""}">
              <span class="rail-node" style="${nodeStyle}">${isCur ? "🚆" : (isDone ? "✓" : "")}</span>
              <span>${esc(stName)}</span>
            </div>`;
          }).join("")}
        </div>
      </div>`;
    });
    tracksHTML += "</div>";

    // 2. 施工進度雙條圖（灰色＝預定、彩色＝實際）
    let dualHTML = '<div style="display:flex;flex-direction:column;gap:14px">';
    constructing.forEach(line => {
      const diffTxt = line.diff_pct === null ? "—" : (line.diff_pct >= 0 ? `較預定進度 超前 ${line.diff_pct.toFixed(2)}%` : `較預定進度 落後 ${Math.abs(line.diff_pct).toFixed(2)}%`);
      const diffCls = line.diff_pct >= 0 ? "is-good" : "is-bad";
      dualHTML += `<div>
        <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px;margin-bottom:4px">
          <strong>${esc(line.name)} ${line["待核對"] ? '<span class="badge-verify">待核對</span>' : ""}</strong>
          <span class="delta-pill ${diffCls}">${esc(diffTxt)}</span>
        </div>
        <div style="display:grid;grid-template-columns:56px 1fr 54px;gap:6px;align-items:center;font-size:0.82rem;margin-bottom:4px">
          <span class="section-sub">預定</span>
          <div style="height:12px;background:var(--surface-subtle);border-radius:6px;overflow:hidden"><div style="height:100%;width:${Math.min(100, line.planned_pct || 0)}%;background:var(--bar-gray);border-radius:6px"></div></div>
          <span class="num" style="text-align:right">${line.planned_pct !== null ? line.planned_pct.toFixed(2) + "%" : "—"}</span>
        </div>
        <div style="display:grid;grid-template-columns:56px 1fr 54px;gap:6px;align-items:center;font-size:0.82rem">
          <span style="font-weight:700">實際</span>
          <div style="height:14px;background:var(--surface-subtle);border-radius:6px;overflow:hidden"><div style="height:100%;width:${Math.min(100, line.actual_pct || 0)}%;background:${esc(line.color)};border-radius:6px"></div></div>
          <span class="num" style="text-align:right;font-weight:700">${line.actual_pct !== null ? line.actual_pct.toFixed(2) + "%" : "—"}</span>
        </div>
        <div class="chart-note">${esc(line.open_display)}</div>
      </div>`;
    });
    dualHTML += "</div>";

    // 3. 路網示意圖（SVG 簡化互動示意，點選路線跳出卡片）
    const selLine = rail.lines.find(l => l.id === state.traffic.selectedRail) || rail.lines[2];
    const mapSVG = `<svg viewBox="0 0 420 270" role="img" aria-label="高雄捷運路網示意圖" style="background:var(--surface-subtle);border-radius:8px">
      <!-- 紅線（已營運實線） -->
      <line x1="175" y1="68" x2="175" y2="215" stroke="#d32f2f" stroke-width="5" stroke-linecap="round"/>
      <!-- 橘線（已營運實線） -->
      <line x1="88" y1="165" x2="345" y2="165" stroke="#f57c00" stroke-width="5" stroke-linecap="round"/>
      <!-- 環狀輕軌（已營運實線，可點選） -->
      <rect x="112" y="122" width="126" height="86" rx="28" fill="none" stroke="#558b2f" stroke-width="4.5" data-rail-id="lrt" style="cursor:pointer"/>
      <!-- 岡山路竹延伸線二階（施工中虛線） -->
      <line x1="175" y1="16" x2="175" y2="68" stroke="#c62828" stroke-width="5" stroke-dasharray="8 5" stroke-linecap="round" data-rail-id="rk" style="cursor:pointer"/>
      <!-- 小港林園線（施工中虛線） -->
      <line x1="175" y1="215" x2="215" y2="255" stroke="#ad1457" stroke-width="5" stroke-dasharray="8 5" stroke-linecap="round" data-rail-id="rl" style="cursor:pointer"/>
      <!-- 黃線（施工中虛線） -->
      <path d="M135,192 L245,192 L285,120 L245,95" fill="none" stroke="#d49b00" stroke-width="5" stroke-dasharray="8 5" stroke-linecap="round" stroke-linejoin="round" data-rail-id="yellow" style="cursor:pointer"/>
      <!-- 紫線（規劃中淡色虛線） -->
      <path d="M245,95 L175,95 L118,75 L175,52 L280,46" fill="none" stroke="#8e44ad" stroke-width="4" stroke-dasharray="5 5" stroke-opacity="0.72" stroke-linecap="round" stroke-linejoin="round" data-rail-id="purple" style="cursor:pointer"/>
      <!-- 關鍵節點標註 -->
      <circle cx="175" cy="95" r="5" fill="var(--surface)" stroke="#1e2933" stroke-width="2"/><text x="184" y="92" font-size="10.5" fill="var(--text)" font-weight="700">高鐵左營</text>
      <circle cx="175" cy="52" r="4.5" fill="var(--surface)" stroke="#1e2933" stroke-width="2"/><text x="184" y="56" font-size="10" fill="var(--text)">青埔站</text>
      <text x="184" y="28" font-size="10.5" fill="#c62828" font-weight="700" data-rail-id="rk" style="cursor:pointer">岡山路竹二階</text>
      <text x="285" y="49" font-size="10.5" fill="#6a1b9a" font-weight="700" data-rail-id="purple" style="cursor:pointer">紫線（規劃中）</text>
      <text x="290" y="126" font-size="10.5" fill="#b38200" font-weight="700" data-rail-id="yellow" style="cursor:pointer">黃線（施工中）</text>
      <text x="122" y="116" font-size="10" fill="#558b2f" font-weight="700" data-rail-id="lrt" style="cursor:pointer">環狀輕軌</text>
      <text x="224" y="252" font-size="10.5" fill="#ad1457" font-weight="700" data-rail-id="rl" style="cursor:pointer">小港林園線</text>
    </svg>`;

    // 4. 紫線時間軸與重點
    const tlHTML = `<div class="timeline">${(rail.purple_timeline || []).map(item => `
      <div class="tl-item is-${esc(item.status)}">
        <span class="tl-dot"></span>
        <div class="tl-date">${esc(item.date)}</div>
        <div class="tl-title">${esc(item.title)}</div>
        <div class="tl-desc">${esc(item.detail)}</div>
      </div>`).join("")}</div>
      <div class="tag-grid">${(rail.purple_highlights || []).map(h => `<div class="tag-box"><strong>${esc(h.tag)}</strong><span>${esc(h.desc)}</span></div>`).join("")}</div>`;

    // 5. 已營運路線運量
    const rd = rail.ridership || {};
    const autoRail = AUTO.traffic && AUTO.traffic.rail_ridership;
    const autoLines = (autoRail && autoRail.lines) || {};
    const hasRailMonthly = Object.values(autoLines).some(m => m && Object.keys(m).length > 0);
    const railLat = autoRail && autoRail.latest;
    const lrtLatestVal = railLat && autoLines["環狀輕軌"] ? autoLines["環狀輕軌"][railLat] : null;
    const redLatestVal = railLat && autoLines["紅線"] ? autoLines["紅線"][railLat] : null;
    const orgLatestVal = railLat && autoLines["橘線"] ? autoLines["橘線"][railLat] : null;

    const riderHTML = `<div class="two-col">
      <div class="card" style="margin-bottom:0">
        <div class="chart-head"><h4 class="chart-title">環狀輕軌累計運量</h4><span class="chart-meta">截至 ${esc(fmtSnapshot(rd.lrt_cumulative_as_of))}</span></div>
        <div class="kpi-big num">${rd.lrt_cumulative_10k ? fmtInt(rd.lrt_cumulative_10k) : "—"}<span class="kpi-unit">萬人次</span></div>
        <p class="chart-note">114 年全年總運量：<strong>${rd.lrt_year_114_10k ? fmtInt(rd.lrt_year_114_10k) : "—"} 萬人次</strong>（全長 22.1 公里、38 站）。</p>
        ${railLat ? `<div class="chart-note" style="margin-top:8px">最新單月（${esc(fmtYM(railLat))}）：${typeof redLatestVal === "number" ? `紅線 <strong>${fmtInt(redLatestVal)}</strong>、` : ""}${typeof orgLatestVal === "number" ? `橘線 <strong>${fmtInt(orgLatestVal)}</strong>、` : ""}${typeof lrtLatestVal === "number" ? `輕軌 <strong>${fmtInt(lrtLatestVal)}</strong> 人次` : ""}</div>` : ""}
      </div>
      <div class="card" style="margin-bottom:0">
        <div class="chart-head"><h4 class="chart-title">紅線／橘線／輕軌逐月運量走勢</h4><span class="chart-meta">${esc(railLat ? `資料至 ${fmtYM(railLat)}｜每月自動更新` : (rd.frequency || "每月"))}</span></div>
        ${hasRailMonthly ? '<div class="chart-box" id="rail-ridership-chart"></div>' : '<div class="empty-box">逐月運量明細尚未取得（待串接高捷公司月報表 PDF 解析，不以估計值替代）。</div>'}
      </div>
    </div>`;

    return `<section id="traffic-rail" style="margin-top:26px">
      <div class="section-head">
        <div class="section-title-wrap">
          <span class="topic-dot t-traffic"></span>
          <h2 class="section-title">軌道建設進度</h2>
          ${rail["待核對"] ? '<span class="badge-verify">部分進度待核對最新月報</span>' : ""}
        </div>
        <p class="section-sub">${esc(metaLbl)}</p>
      </div>
      <div class="card">
        <div class="chart-head"><h3 class="chart-title">各路線推動階段進度軌</h3><span class="chart-meta">🚆 代表目前所在階段</span></div>
        ${tracksHTML}
      </div>
      <div class="two-col">
        <div class="card">
          <div class="chart-head"><h3 class="chart-title">施工中路線：預定 vs 實際進度</h3><span class="chart-meta">資料至 ${esc(fmtYM(rail.period_latest))}</span></div>
          ${dualHTML}
        </div>
        <div class="card">
          <div class="chart-head"><h3 class="chart-title">高雄軌道建設路網示意圖</h3><span class="chart-meta">點擊路線查看詳細資訊</span></div>
          <div class="legend">
            <span class="legend-item"><span class="swatch line" style="background:#d32f2f"></span>已營運（實線）</span>
            <span class="legend-item"><span class="swatch dashed" style="border-top-color:#d49b00"></span>施工中（虛線）</span>
            <span class="legend-item"><span class="swatch dashed" style="border-top-color:#8e44ad"></span>規劃中（淡虛線）</span>
          </div>
          <div class="sub-row" style="margin-bottom:8px">
            ${rail.lines.map(l => `<button type="button" class="btn${l.id === selLine.id ? " is-active" : ""}" data-rail-id="${esc(l.id)}">${esc(l.name.replace("（都會線）", "").replace("（高鐵右昌學園線）", ""))}</button>`).join("")}
          </div>
          ${mapSVG}
          <div class="rail-detail-card" id="rail-detail-card">${buildRailDetailHTML(selLine)}</div>
        </div>
      </div>
      <div class="card" id="traffic-purple">
        <div class="chart-head"><h3 class="chart-title">捷運紫線（高鐵右昌學園線）推動時間軸與沿線重點</h3><span class="chart-meta">目前節點：交通部審議中</span></div>
        ${tlHTML}
      </div>
      <div class="card">
        <div class="chart-head"><h3 class="chart-title">已營運路線運量</h3><span class="chart-meta">來源：${esc(rd.source_name || "高捷公司／捷運局")}</span></div>
        ${riderHTML}
      </div>
    </section>`;
  }

  function buildRailDetailHTML(line) {
    return `<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;margin-bottom:6px">
      <strong style="font-size:1rem"><span class="rail-dot" style="background:${esc(line.color)};margin-right:6px"></span>${esc(line.name)}</strong>
      <span class="rk ${line.status === "operating" ? "rk-top" : "rk-mid"}">${esc(line.stage_label)}</span>
    </div>
    <div class="num" style="font-size:0.88rem;margin-bottom:4px">
      長度：<strong>${line.length_km} 公里</strong>｜站數：<strong>${line.stations} 站</strong>｜實際進度：<strong>${line.actual_pct !== null ? line.actual_pct.toFixed(2) + "%" : "規劃審議中"}</strong>
    </div>
    <div style="font-size:0.86rem;margin-bottom:4px">通車時程：${esc(line.open_display)}</div>
    <div class="section-sub">${esc(line.summary)}</div>`;
  }

  function bindRailInteractions(panel) {
    const rail = MANUAL && MANUAL.rail;
    if (!rail) return;
    panel.querySelectorAll("[data-rail-id]").forEach(el => {
      el.addEventListener("click", () => {
        const id = el.getAttribute("data-rail-id");
        const line = rail.lines.find(l => l.id === id);
        if (!line) return;
        state.traffic.selectedRail = id;
        const box = document.getElementById("rail-detail-card");
        if (box) box.innerHTML = buildRailDetailHTML(line);
        panel.querySelectorAll("button[data-rail-id]").forEach(b => b.classList.toggle("is-active", b.getAttribute("data-rail-id") === id));
      });
    });

    const chartEl = document.getElementById("rail-ridership-chart");
    const autoRail = AUTO.traffic && AUTO.traffic.rail_ridership;
    if (chartEl && autoRail && autoRail.lines) {
      const lineDefs = [
        { key: "紅線", color: "#d32f2f" },
        { key: "橘線", color: "#f57c00" },
        { key: "環狀輕軌", color: "#558b2f" }
      ];
      const allYMs = Array.from(new Set(
        lineDefs.flatMap(ld => Object.keys(autoRail.lines[ld.key] || {}))
      )).sort().slice(-24);
      const series = lineDefs
        .filter(ld => Object.keys(autoRail.lines[ld.key] || {}).length > 0)
        .map(ld => ({
          label: ld.key,
          isKH: ld.key === "紅線" || ld.key === "環狀輕軌",
          color: ld.color,
          values: allYMs.map(ym => {
            const v = autoRail.lines[ld.key] ? autoRail.lines[ld.key][ym] : null;
            return typeof v === "number" ? v : null;
          })
        }));
      if (allYMs.length >= 2 && series.length > 0) {
        drawTrendLineChart(chartEl, { labels: allYMs, series, unit: "人次" });
      }
    }
  }

  /* 治安：槍擊案件子分頁 */
  function renderGunSubtab(panel) {
    const g = MANUAL && MANUAL.gun;
    const cities = getCities();
    const metrics = Object.keys((AUTO.crime && AUTO.crime.series) || {});
    const mainM = ["暴力犯罪", GUN_NAME, "重大刑案"];
    const otherM = metrics.filter(m => !mainM.includes(m));
    const lp = parseYM(g.latest);
    const ranked = computeRanks(cities.map(c => ({ city: c, value: g.six[c] })), "asc");
    const kh = ranked.find(r => r.city === KH);
    const metaLbl = chartMetaLabel(fmtYM(g.latest), g.frequency, g.source_name);

    let html = `<div class="section-head">
      <div class="section-title-wrap"><span class="topic-dot t-crime"></span><h2 class="section-title">治安統計｜槍擊案件</h2>${dirIconHTML(true)}</div>
      <p class="section-sub">單位：件（每半年人工更新）</p>
    </div>
    <div class="insight-line num t-crime">高雄 ${fmtRange(lp.year, lp.month)} 累計 <strong>${kh.value} 件</strong>，六都中 ${rankBadgeHTML(kh)}。</div>
    <div class="sub-tabs"><div class="sub-row">
      ${mainM.map(m => `<button type="button" class="sub-tab is-main" data-cmetric="${esc(m)}" aria-pressed="${m === GUN_NAME}">${esc(m)}</button>`).join("")}
    </div><div class="sub-row">
      ${otherM.map(m => `<button type="button" class="sub-tab" data-cmetric="${esc(m)}" aria-pressed="false">${esc(m)}</button>`).join("")}
    </div></div>
    <div class="card">
      <div class="chart-head"><h3 class="chart-title">六都 ${fmtRange(lp.year, lp.month)} 槍擊案件累計（由少到多）</h3><span class="chart-meta">${esc(metaLbl)}</span></div>
      <div class="chart-box" id="gun-c1"></div>
    </div>
    <div class="two-col">
      <div class="card"><div class="chart-head"><h3 class="chart-title">高雄市各年 1–${lp.month} 月同期</h3></div><div class="chart-box" id="gun-c2"></div></div>
      <div class="card"><div class="chart-head"><h3 class="chart-title">高雄市各年全年</h3></div><div class="chart-box" id="gun-c3"></div></div>
    </div>
    <p class="chart-note">出處：<a href="${esc(safeUrl(g.src1.url))}" target="_blank" rel="noopener noreferrer">${esc(g.src1.title)}</a>；<a href="${esc(safeUrl(g.src2.url))}" target="_blank" rel="noopener noreferrer">${esc(g.src2.title)}</a>。</p>
    ${buildFooterHTML([{ label: "槍擊案件", agency: g.source_name, url: g.source_url, freq: g.frequency, cutoff: fmtYM(g.latest) }], true)}`;

    panel.innerHTML = html;
    drawHorizontalBars(document.getElementById("gun-c1"), { items: ranked, unit: "件", tooltipTitle: fmtRange(lp.year, lp.month) });
    drawSimpleBars(document.getElementById("gun-c2"), Object.keys(g.same).map(Number).sort((a, b) => a - b).map(y => ({
      label: `${y}年`, value: g.same[y], color: y === lp.year ? cssVar("--city-kh") : cssVar("--bar-gray"), highlight: y === lp.year
    })), "件");
    drawSimpleBars(document.getElementById("gun-c3"), Object.keys(g.full).map(Number).sort((a, b) => a - b).map(y => ({
      label: `${y}年`, value: g.full[y], color: cssVar("--bar-gray")
    })), "件");
    panel.querySelectorAll("[data-cmetric]").forEach(b => b.addEventListener("click", () => { state.crime.metric = b.getAttribute("data-cmetric"); renderSeriesTab("crime"); }));
  }

  /* ---------------- 4. 職安 (LABOR) ---------------- */
  function renderLabor() {
    const panel = document.getElementById("panel-labor");
    const periods = (AUTO.labor && AUTO.labor.periods || []).slice().sort((a, b) => b.year !== a.year ? b.year - a.year : b.months - a.months);
    if (!periods.length) { panel.innerHTML = '<div class="empty-box">尚未取得職安統計資料</div>'; return; }
    if (!state.labor.periodKey || !periods.some(p => p.key === state.labor.periodKey)) state.labor.periodKey = AUTO.labor.latest || periods[0].key;
    const sel = periods.find(p => p.key === state.labor.periodKey) || periods[0];
    const cat = state.labor.category || "deaths";
    const catLbl = cat === "deaths" ? "全產業" : cat;
    const cities = getCities();
    const map = sel[cat] || {};
    const ranked = computeRanks(cities.map(c => ({ city: c, value: typeof map[c] === "number" ? map[c] : null })), "asc");
    const khR = ranked.find(r => r.city === KH);
    const prevP = periods.find(p => p.year === sel.year - 1 && p.months === sel.months);
    const prevVal = prevP && prevP[cat] ? prevP[cat][KH] : null;
    const metaLbl = chartMetaLabel(fmtRange(sel.year, sel.months), "每季更新", "勞動部職安署");

    let html = `<div class="section-head">
      <div class="section-title-wrap"><span class="topic-dot t-labor"></span><h2 class="section-title">職安統計｜重大職災死亡人數</h2>${dirIconHTML(true)}</div>
      <p class="section-sub">每期為當年 1 月起累計；單位：人</p>
    </div>
    ${failedBannerHTML("labor", fmtRange(sel.year, sel.months))}
    <div class="insight-line num t-labor">高雄 ${fmtRange(sel.year, sel.months)}（${catLbl}）累計 <strong>${fmtInt(khR.value)} 人</strong>，${deltaPillHTML(khR.value, prevVal, "人", true)}，六都中 ${rankBadgeHTML(khR)}。</div>
    <div class="filters">
      <div class="filter-group"><label class="filter-label" for="labor-period">選擇期別</label>
        <select class="ctrl" id="labor-period">${periods.map(p => `<option value="${esc(p.key)}"${p.key === sel.key ? " selected" : ""}>${fmtRange(p.year, p.months)}${p.months === 12 ? "（全年）" : ""}</option>`).join("")}</select>
      </div>
      <div class="filter-group"><span class="filter-label">產業別</span>
        <div class="seg-group" role="group">
          <button type="button" class="seg-btn" data-lcat="deaths" aria-pressed="${cat === "deaths"}">全產業</button>
          <button type="button" class="seg-btn" data-lcat="營造業" aria-pressed="${cat === "營造業"}">營造業</button>
          <button type="button" class="seg-btn" data-lcat="製造業" aria-pressed="${cat === "製造業"}">製造業</button>
        </div>
      </div>
    </div>
    <div class="card">
      <div class="chart-head">
        <div><h3 class="chart-title">${fmtRange(sel.year, sel.months)} 六都比較（${catLbl}）</h3><span class="chart-meta">${esc(metaLbl)}</span></div>
        <div class="seg-group" role="group">
          <button type="button" class="seg-btn" data-lv6="bar" aria-pressed="${state.labor.view6 === "bar"}">橫條圖</button>
          <button type="button" class="seg-btn" data-lv6="map" aria-pressed="${state.labor.view6 === "map"}">六都方塊地圖</button>
        </div>
      </div>
      ${state.labor.view6 === "map" ? buildTileMapHTML(ranked, "人", true) : '<div class="chart-box" id="labor-c1"></div>'}
    </div>
    <div class="card"><div class="chart-head"><h3 class="chart-title">高雄市今年 1–${sel.months} 月 vs 往年 1–${sel.months} 月（${catLbl}）</h3><span class="chart-meta">${esc(metaLbl)}</span></div><div class="chart-box" id="labor-c2"></div></div>
    <details class="table-details"><summary>檢視職安明細資料表與下載 CSV</summary>
      <div class="table-toolbar"><span class="section-sub">${fmtRange(sel.year, sel.months)} 六都各業別死亡人數（人）</span><button type="button" class="btn" id="labor-csv">下載 CSV</button></div>
      <div class="table-wrap" id="labor-table"></div>
    </details>
    ${buildFooterHTML([{ label: "職安統計", agency: "勞動部職業安全衛生署", url: "https://www.osha.gov.tw/48110/48417/198096/198099/lpsimplelist", freq: "每季更新", cutoff: fmtRange(sel.year, sel.months) }], false)}`;

    panel.innerHTML = html;
    const lc1 = document.getElementById("labor-c1");
    if (lc1) drawHorizontalBars(lc1, { items: ranked, unit: "人", tooltipTitle: `${fmtRange(sel.year, sel.months)}（${catLbl}）` });
    const sameM = periods.filter(p => p.months === sel.months).sort((a, b) => a.year - b.year);
    drawSimpleBars(document.getElementById("labor-c2"), sameM.map(p => ({
      label: `${p.year}年`, value: p[cat] ? p[cat][KH] : null, color: p.key === sel.key ? cssVar("--city-kh") : cssVar("--bar-gray"), highlight: p.key === sel.key
    })), "人");

    const headers = ["縣市", "全產業（人）", "營造業（人）", "製造業（人）", "期別"];
    const rows = cities.map(c => [c, sel.deaths[c] ?? "—", (sel["營造業"] || {})[c] ?? "—", (sel["製造業"] || {})[c] ?? "—", fmtRange(sel.year, sel.months)]);
    document.getElementById("labor-table").innerHTML = `<table class="data-table"><thead><tr>${headers.map(h => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr class="${r[0] === KH ? "kh-row" : ""}">${r.map(v => `<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;

    document.getElementById("labor-period").addEventListener("change", e => { state.labor.periodKey = e.target.value; renderLabor(); });
    panel.querySelectorAll("[data-lcat]").forEach(b => b.addEventListener("click", () => { state.labor.category = b.getAttribute("data-lcat"); renderLabor(); }));
    panel.querySelectorAll("[data-lv6]").forEach(b => b.addEventListener("click", () => { state.labor.view6 = b.getAttribute("data-lv6"); renderLabor(); }));
    document.getElementById("labor-csv").addEventListener("click", () => downloadCSV(`職安死亡_${sel.key}.csv`, headers, rows));
  }

  /* ---------------- 5. 社宅 (HOUSING) ---------------- */
  function renderHousing() {
    const panel = document.getElementById("panel-housing");
    const snaps = Object.keys((AUTO.housing && AUTO.housing.snapshots) || {}).sort();
    if (!snaps.length) { panel.innerHTML = '<div class="empty-box">尚未取得社宅資料</div>'; return; }
    const latestKey = AUTO.housing.latest || snaps[snaps.length - 1];
    const snap = AUTO.housing.snapshots[latestKey];
    const cities = getCities();
    const metaLbl = chartMetaLabel(fmtSnapshot(latestKey), "每月更新", "內政部不動產資訊平台");
    const achR = computeRanks(cities.map(c => ({ city: c, value: snap[c]["小計"]["達成數"] })), "desc");
    const bdR = computeRanks(cities.map(c => ({ city: c, value: snap[c]["小計"]["興建中"] })), "desc");
    const khSub = snap[KH]["小計"], khCen = snap[KH]["中央"], khLoc = snap[KH]["地方"];

    const exC = cssVar("--house-exist"), nwC = cssVar("--house-new"), bdC = cssVar("--house-build");
    const leg = `<div class="legend"><span class="legend-item"><span class="swatch" style="background:${exC}"></span>既有</span><span class="legend-item"><span class="swatch" style="background:${nwC}"></span>新完工</span><span class="legend-item"><span class="swatch" style="background:${bdC}"></span>興建中</span></div>`;

    let html = `<div class="section-head">
      <div class="section-title-wrap"><span class="topic-dot t-housing"></span><h2 class="section-title">社會住宅進度統計</h2>${dirIconHTML(false)}</div>
      <p class="section-sub">達成數（已完工＋興建中），含中央與地方興辦；單位：戶</p>
    </div>
    ${failedBannerHTML("housing", fmtSnapshot(latestKey))}
    <div class="insight-line num t-housing">高雄截至 ${fmtSnapshot(latestKey)} 達成數（已完工＋興建中）<strong>${fmtInt(khSub["達成數"])} 戶</strong>，六都中 ${rankBadgeHTML(achR.find(r => r.city === KH))}；其中興建中 <strong>${fmtInt(khSub["興建中"])} 戶</strong>，六都 ${rankBadgeHTML(bdR.find(r => r.city === KH))}。</div>
    <div class="two-col">
      <div class="card">
        <div class="chart-head">
          <div><h3 class="chart-title">六都社宅達成數（已完工＋興建中）</h3><span class="chart-meta">${esc(metaLbl)}</span></div>
          <div class="seg-group" role="group">
            <button type="button" class="seg-btn" data-hv6="bar" aria-pressed="${state.housing.view6 === "bar"}">橫條圖</button>
            <button type="button" class="seg-btn" data-hv6="map" aria-pressed="${state.housing.view6 === "map"}">六都方塊地圖</button>
          </div>
        </div>
        ${state.housing.view6 === "map" ? buildTileMapHTML(achR, "戶", false) : `${leg}<div class="chart-box" id="house-c1"></div>`}
      </div>
      <div class="card"><div class="chart-head"><h3 class="chart-title">高雄市：中央興辦 vs 地方興辦</h3><span class="chart-meta">${esc(metaLbl)}</span></div>${leg}<div class="chart-box" id="house-c2"></div>
        <p class="chart-note num">合計達成數 ${fmtInt(khSub["達成數"])} 戶（中央 ${fmtInt(khCen["達成數"])} 戶、地方 ${fmtInt(khLoc["達成數"])} 戶）；規劃中 ${fmtInt(khSub["規劃中"])} 戶。</p>
      </div>
    </div>
    <div class="two-col">
      <div class="card"><div class="chart-head"><h3 class="chart-title">六都社宅達成數趨勢</h3><span class="chart-meta">${esc(metaLbl)}</span></div>
        ${snaps.length > 1 ? '<div class="chart-box" id="house-trend"></div>' : '<div class="empty-box">趨勢圖會在累積第二個月官方快照後自動顯示。</div>'}
      </div>
      ${snaps.length > 1 ? (() => {
        const firstK = snaps[0];
        const netItems = computeRanks(cities.map(c => ({
          city: c,
          value: snap[c]["小計"]["達成數"] - AUTO.housing.snapshots[firstK][c]["小計"]["達成數"]
        })), "desc");
        const khNet = netItems.find(r => r.city === KH);
        return `<div class="card">
          <div class="chart-head">
            <div><h3 class="chart-title">任期淨增加戶數（興辦數）比較</h3><span class="chart-meta">${esc(fmtSnapshot(firstK))} → ${esc(fmtSnapshot(latestKey))}</span></div>
            ${rankBadgeHTML(khNet)}
          </div>
          <div class="chart-box" id="house-net-add"></div>
          <p class="chart-note num">高雄同期間淨增加 <strong>+${fmtInt(khNet.value)} 戶</strong>（六都第 ${khNet.rank} 名）；截至 ${esc(fmtSnapshot(latestKey))} 累計總量 <strong>${fmtInt(khSub["達成數"])} 戶</strong>（六都第 ${achR.find(r => r.city === KH).rank} 名，含中央 ${fmtInt(khCen["達成數"])} 戶、地方 ${fmtInt(khLoc["達成數"])} 戶），興建中 <strong>${fmtInt(khSub["興建中"])} 戶</strong>（六都第 ${bdR.find(r => r.city === KH).rank} 名）。六都皆採國土署統一口徑（含中央與地方）。</p>
        </div>`;
      })() : ""}
    </div>
    <details class="table-details"><summary>檢視社宅明細資料表與下載 CSV</summary>
      <div class="table-toolbar"><span class="section-sub">截至 ${fmtSnapshot(latestKey)} 六都明細（戶）</span><button type="button" class="btn" id="house-csv">下載 CSV</button></div>
      <div class="table-wrap" id="house-table"></div>
    </details>
    ${buildFooterHTML([{ label: "社宅進度", agency: "內政部不動產資訊平台", url: "https://pip.moi.gov.tw/Publicize/Info/B5010?mode=7", freq: "每月更新", cutoff: fmtSnapshot(latestKey) }], false)}`;

    panel.innerHTML = html;
    const hc1 = document.getElementById("house-c1");
    if (hc1) drawStackedBars(hc1, achR.map(r => {
      const b = snap[r.city]["小計"];
      return { label: r.city, isKH: r.city === KH, total: b["達成數"], plan: b["規劃中"], segments: [{ key: "既有", value: b["既有"], color: exC }, { key: "新完工", value: b["新完工"], color: nwC }, { key: "興建中", value: b["興建中"], color: bdC }] };
    }), "戶");
    panel.querySelectorAll("[data-hv6]").forEach(b => b.addEventListener("click", () => { state.housing.view6 = b.getAttribute("data-hv6"); renderHousing(); }));
    drawStackedBars(document.getElementById("house-c2"), [
      { label: "中央興辦", isKH: false, total: khCen["達成數"], plan: khCen["規劃中"], segments: [{ key: "既有", value: khCen["既有"], color: exC }, { key: "新完工", value: khCen["新完工"], color: nwC }, { key: "興建中", value: khCen["興建中"], color: bdC }] },
      { label: "地方興辦", isKH: true, total: khLoc["達成數"], plan: khLoc["規劃中"], segments: [{ key: "既有", value: khLoc["既有"], color: exC }, { key: "新完工", value: khLoc["新完工"], color: nwC }, { key: "興建中", value: khLoc["興建中"], color: bdC }] }
    ], "戶");

    const hTrendEl = document.getElementById("house-trend");
    if (hTrendEl && snaps.length > 1) {
      const snapLabels = snaps.map(k => `${k.slice(0, 3)}年${Number(k.slice(4, 6))}月`);
      const avgVals = snaps.map(k => {
        const vs = cities.map(c => AUTO.housing.snapshots[k][c]["小計"]["達成數"]);
        return Math.round(vs.reduce((a, b) => a + b, 0) / vs.length);
      });
      drawTrendLineChart(hTrendEl, {
        labels: snapLabels,
        series: [
          { label: KH, isKH: true, color: cssVar("--city-kh"), values: snaps.map(k => AUTO.housing.snapshots[k][KH]["小計"]["達成數"]) },
          { label: "六都平均", isAvg: true, color: cssVar("--axis"), values: avgVals },
          ...cities.filter(c => c !== KH).map(c => ({
            label: c, isKH: false, color: cssVar("--city-other"),
            values: snaps.map(k => AUTO.housing.snapshots[k][c]["小計"]["達成數"])
          }))
        ],
        unit: "戶"
      });
    }
    const hNetEl = document.getElementById("house-net-add");
    if (hNetEl && snaps.length > 1) {
      const firstK = snaps[0];
      const netItems = computeRanks(cities.map(c => ({
        city: c,
        value: snap[c]["小計"]["達成數"] - AUTO.housing.snapshots[firstK][c]["小計"]["達成數"]
      })), "desc");
      drawHorizontalBars(hNetEl, {
        items: netItems,
        unit: "戶",
        compact: true,
        tooltipTitle: `${fmtSnapshot(firstK)} → ${fmtSnapshot(latestKey)} 社宅淨增加戶數（興辦數）`
      });
    }

    const headers = ["縣市", "興辦別", "既有", "新完工", "興建中", "達成數", "規劃中", "總計"];
    const rows = [];
    cities.forEach(c => ["中央", "地方", "小計"].forEach(sc => {
      const b = snap[c][sc];
      rows.push([c, sc, b["既有"], b["新完工"], b["興建中"], b["達成數"], b["規劃中"], b["總計"]]);
    }));
    document.getElementById("house-table").innerHTML = `<table class="data-table"><thead><tr>${headers.map(h => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr class="${r[0] === KH && r[1] === "小計" ? "kh-row" : ""}">${r.map((v, i) => `<td>${i < 2 ? esc(v) : esc(fmtInt(v))}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    document.getElementById("house-csv").addEventListener("click", () => downloadCSV(`社宅進度_${latestKey}.csv`, headers, rows));
  }

  /* ---------------- 6. 經濟 (ECONOMY — 新分頁，含實數、YoY/總量切換與六都圖表) ---------------- */
  function computeEconStats(ind, rankMode) {
    const cities = getCities();
    if (!ind || !ind.latest || !ind.series) return null;
    const lat = ind.latest;
    const lp = parseYM(lat);
    const prevYM = lp ? `${lp.year - 1}-${pad2(lp.month)}` : null;
    const lower = ind.direction === "lower_better";
    const khVal = ind.series[KH] ? ind.series[KH][lat] : null;
    const khPrev = (prevYM && ind.series[KH]) ? ind.series[KH][prevYM] : null;
    const keys = Object.keys(ind.series[KH] || {}).sort();
    const spark = keys.slice(-10).map(k => ind.series[KH][k]);

    if (ind.single_entity) {
      return { lat, prevYM, khVal, khPrev, lower, activeRanked: [], totalRanked: [], yoyRanked: [], useYoy: false, khR: null, spark, single: true };
    }

    const totalRanked = computeRanks(cities.map(c => ({ city: c, value: ind.series[c] ? ind.series[c][lat] : null })), lower ? "asc" : "desc");
    const yoyRanked = computeRanks(cities.map(c => {
      const cv = ind.series[c] ? ind.series[c][lat] : null;
      const pv = (prevYM && ind.series[c]) ? ind.series[c][prevYM] : null;
      if (typeof cv !== "number" || typeof pv !== "number" || pv === 0) return { city: c, value: null };
      const val = ind.unit === "%" ? (cv - pv) : ((cv - pv) / Math.abs(pv)) * 100;
      return { city: c, value: val };
    }), lower ? "asc" : "desc");

    const hasYoy = yoyRanked.some(r => r.value !== null);
    const useYoy = rankMode === "yoy" && hasYoy;
    const activeRanked = useYoy ? yoyRanked : totalRanked;
    const khR = activeRanked.find(r => r.city === KH);
    return { lat, prevYM, khVal, khPrev, lower, activeRanked, totalRanked, yoyRanked, useYoy, khR, spark, single: false };
  }

  function fmtEconVal(val, unit) {
    if (typeof val !== "number" || !isFinite(val)) return "尚未取得";
    if (unit === "%") return `${val.toFixed(1)}%`;
    if (unit === "億元") return `${val.toLocaleString("zh-Hant-TW", { maximumFractionDigits: 1 })} 億元`;
    if (unit === "百萬元" && val >= 1000000) return `${(val / 1000000).toFixed(2)} 兆元`;
    return `${fmtInt(val)} ${unit}`;
  }

  function renderEconomy() {
    const panel = document.getElementById("panel-economy");
    const inds = Object.values((AUTO.economy && AUTO.economy.indicators) || {});
    const layers = ["民生", "產業", "門戶", "觀光", "農漁"];
    const rankMode = state.economy.rankMode;
    const baseLabelOf = ind => {
      const p = parseYM(ind.latest);
      if (!p) return "較去年同期";
      return `較 ${p.year - 1} 年${p.month === 12 ? "" : p.month + "月"}同期`;
    };

    let html = `<div class="section-head">
      <div class="section-title-wrap"><span class="topic-dot t-economy"></span><h2 class="section-title">經濟指標</h2></div>
      <div class="seg-group" role="group" aria-label="排名切換">
        <button type="button" class="seg-btn" data-emode="yoy" aria-pressed="${rankMode === "yoy"}">較去年同期成長率（預設）</button>
        <button type="button" class="seg-btn" data-emode="total" aria-pressed="${rankMode === "total"}">總量</button>
      </div>
    </div>
    ${failedBannerHTML("economy", "尚未取得")}
    ${rankLegendHTML()}`;

    // 半導體 S 廊帶精簡導覽橫幅（不重複畫整組大卡片，直接連結紫線）
    const sInds = inds.filter(x => x.s_corridor);
    html += `<div class="s-corridor-box">
      <div class="section-head" style="margin-bottom:6px">
        <h3 class="section-title" style="font-size:1.05rem">半導體 S 廊帶重點指標</h3>
        <a class="btn" href="#traffic-purple" data-nav="traffic" data-scroll="traffic-purple">🚆 查看北高雄捷運紫線進度 →</a>
      </div>
      <div style="display:flex;flex-wrap:wrap;gap:8px 18px;font-size:0.9rem">
        ${sInds.map(ind => {
          const st = computeEconStats(ind, rankMode);
          return `<span><strong>${esc(ind.name)}：</strong><span class="num">${st ? esc(fmtEconVal(st.khVal, ind.unit)) : "尚未取得"}</span>${ind.latest ? `（${esc(fmtYM(ind.latest))}）` : ""}</span>`;
        }).join("")}
      </div>
    </div>`;

    // 四層架構（每項指標僅出現一次：整合實數、明確比較基準與六都／三大園區比較圖表，不重複列印）
    const chartTargets = [];
    layers.forEach(layer => {
      const items = inds.filter(x => x.layer === layer);
      const isSecondaryLayer = layer === "門戶";
      html += `<div class="econ-layer-head">
        <h3 class="econ-layer-title">${esc(layer)}層${isSecondaryLayer ? "（次要參考：易受國際航運與外部景氣影響）" : ""}</h3>
        <span class="section-sub">共 ${items.length} 項｜排序基準：${rankMode === "yoy" ? "較去年同期成長率" : "總量"}</span>
      </div>
      <div class="two-col">`;
      items.forEach(ind => {
        const lower = ind.direction === "lower_better";
        const st = computeEconStats(ind, rankMode);
        const capInfo = (ind.id === "new_companies" && ind.extra && ind.extra.capital_100m && ind.latest && ind.extra.capital_100m[ind.latest])
          ? `核准資本額：${ind.extra.capital_100m[ind.latest][KH]} 億元`
          : "";
        const hasSixBar = st && !st.single;
        const hasParkBar = ind.id === "science_park_revenue" && ind.extra && ind.extra.parks;
        if (hasSixBar) chartTargets.push({ type: "six", ind, st });
        if (hasParkBar) chartTargets.push({ type: "parks", ind });

        html += `<div class="card${ind.secondary_note ? " is-secondary" : ""}" style="margin-bottom:0;display:flex;flex-direction:column;gap:8px">
          <div class="chart-head" style="margin-bottom:0">
            <h4 class="chart-title">${esc(ind.name)}</h4>
            ${st ? (st.single ? '<span class="rk rk-mid">單一據點／園區</span>' : rankBadgeHTML(st.khR)) : dirIconHTML(lower)}
          </div>
          <div style="display:flex;align-items:baseline;justify-content:space-between;flex-wrap:wrap;gap:6px">
            <span class="${st ? "kpi-big num" : "econ-pending"}" style="font-size:${st ? "1.6rem" : "0.95rem"}">${st ? esc(fmtEconVal(st.khVal, ind.unit)) : "尚未取得"}</span>
            <span class="chart-meta">資料至 ${esc(ind.latest ? fmtYM(ind.latest) : "尚未取得")}｜${esc(ind.meta.frequency)}</span>
          </div>
          ${capInfo ? `<div class="chart-meta num">${esc(capInfo)}</div>` : ""}
          ${st ? `<div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center">${deltaPillHTML(st.khVal, st.khPrev, ind.unit, lower, ind.unit === "%", baseLabelOf(ind))} ${dirIconHTML(lower)}</div>` : ""}
          ${hasSixBar ? `<div class="chart-box" id="econ-bar-${esc(ind.id)}"></div>` : ""}
          ${hasParkBar ? `<div class="chart-box" id="econ-bar-parks"></div>` : ""}
          ${!hasSixBar && !hasParkBar && st && st.spark.length >= 2 ? `<div style="margin-top:2px">${buildSparklineSVG(st.spark, cssVar("--city-kh"))}</div>` : ""}
          <div class="chart-note" style="margin-top:auto">${esc(ind.secondary_note || ind.meta.note)}｜來源：<a href="${esc(safeUrl(ind.meta.source_url))}" target="_blank" rel="noopener noreferrer">${esc(ind.meta.source_name)}</a></div>
        </div>`;
      });
      html += "</div>";
    });

    html += buildFooterHTML(
      inds.slice(0, 6).map(i => ({ label: i.name, agency: i.meta.source_name, url: i.meta.source_url, freq: i.meta.frequency, cutoff: i.latest ? fmtYM(i.latest) : "尚未取得" })),
      false
    );
    panel.innerHTML = html;

    chartTargets.forEach(t => {
      if (t.type === "six") {
        const box = document.getElementById("econ-bar-" + t.ind.id);
        if (box) {
          drawHorizontalBars(box, {
            items: t.st.activeRanked,
            unit: t.st.useYoy ? "%" : t.ind.unit,
            isPercent: t.st.useYoy || t.ind.unit === "%",
            diverging: t.st.useYoy,
            compact: true,
            tooltipTitle: `${t.ind.name}（${t.st.useYoy ? baseLabelOf(t.ind) : fmtYM(t.ind.latest)}）`
          });
        }
      } else if (t.type === "parks") {
        const pBox = document.getElementById("econ-bar-parks");
        if (pBox) {
          const pItems = Object.entries(t.ind.extra.parks).map(([pName, info]) => ({
            city: pName.includes("南部") ? KH : pName.replace("科學園區", ""),
            label: pName.replace("科學園區", ""),
            value: info.values ? info.values[t.ind.latest] : null
          })).sort((a, b) => (b.value || 0) - (a.value || 0));
          drawHorizontalBars(pBox, { items: pItems, unit: "億元", compact: true, tooltipTitle: `${fmtYM(t.ind.latest)} 三大科學園區營業額` });
        }
      }
    });

    panel.querySelectorAll("[data-emode]").forEach(b => b.addEventListener("click", () => { state.economy.rankMode = b.getAttribute("data-emode"); renderEconomy(); }));
    bindNavLinks(panel);
  }

  /* ---------------- 7. 人口與環境 (POPENV — 含實數、六都比較、趨勢圖與 CSV) ---------------- */
  function renderPopEnv() {
    const panel = document.getElementById("panel-popenv");
    const pe = AUTO.population_env || {};
    const pop = pe.population || {};
    const env = pe.environment || {};
    const popMeta = pop.meta || {};
    const envMeta = env.meta || {};
    const cities = getCities();
    const lat = pop.latest;
    const lp = parseYM(lat);
    const prevYM = lp ? `${lp.year - 1}-${pad2(lp.month)}` : null;

    const popCards = [
      { key: "人口數", unit: "人", lower: false },
      { key: "人口增減", unit: "人", lower: false },
      { key: "淨遷入", unit: "人", lower: false },
      { key: "出生數", unit: "人", lower: false }
    ].map(cfg => {
      const s = pop.series && pop.series[cfg.key];
      const khVal = (s && lat && s[KH]) ? s[KH][lat] : null;
      const khPrev = (s && prevYM && s[KH]) ? s[KH][prevYM] : null;
      const ranked = (s && lat) ? computeRanks(cities.map(c => ({ city: c, value: s[c] ? s[c][lat] : null })), "desc") : [];
      const khR = ranked.find(r => r.city === KH);
      const keys = s && s[KH] ? Object.keys(s[KH]).sort() : [];
      return { ...cfg, khVal, khPrev, ranked, khR, spark: keys.slice(-12).map(k => s[KH][k]) };
    });

    const metaPopLbl = chartMetaLabel(lat ? fmtYM(lat) : "尚未取得", popMeta.frequency || "每月更新", popMeta.source_name || "內政部戶政司");

    const html = `<div class="section-head">
      <div class="section-title-wrap"><span class="topic-dot t-popenv"></span><h2 class="section-title">人口與環境</h2></div>
      <p class="section-sub">人口動態（內政部戶政司）與空氣品質趨勢（環境部）</p>
    </div>
    ${failedBannerHTML("population_env", lat ? fmtYM(lat) : "尚未取得")}
    <div class="card">
      <div class="chart-head">
        <h3 class="chart-title">人口動態（高雄市最新期別：${esc(lat ? fmtYM(lat) : "尚未取得")}）</h3>
        <span class="chart-meta">${esc(metaPopLbl)}</span>
      </div>
      <div class="kpi-grid-4" style="margin-bottom:14px">
        ${popCards.map(c => `<div class="econ-card">
          <div style="display:flex;justify-content:space-between;gap:6px"><span class="econ-name">${esc(c.key)}</span>${c.khR ? rankBadgeHTML(c.khR) : ""}</div>
          <span class="${typeof c.khVal === "number" ? "econ-val num" : "econ-pending"}">${typeof c.khVal === "number" ? (c.khVal > 0 && (c.key === "人口增減" || c.key === "淨遷入") ? "+" : "") + fmtInt(c.khVal) + " 人" : "尚未取得"}</span>
          ${typeof c.khVal === "number" ? `<div>${deltaPillHTML(c.khVal, c.khPrev, "人", false, false, prevYM ? `較 ${fmtYM(prevYM)}` : "較去年同月")}</div>` : ""}
          ${c.spark.length >= 2 ? `<div>${buildSparklineSVG(c.spark, cssVar("--city-kh"))}</div>` : ""}
        </div>`).join("")}
      </div>
      ${lat ? `<div class="two-col" style="margin-bottom:0">
        <div><h4 class="chart-title" style="font-size:0.95rem;margin-bottom:6px">六都現住人口數比較（${esc(fmtYM(lat))}）</h4><div class="chart-box" id="pop-bar-total"></div></div>
        <div><h4 class="chart-title" style="font-size:0.95rem;margin-bottom:6px">六都單月淨遷入比較（${esc(fmtYM(lat))}）</h4><div class="chart-box" id="pop-bar-net"></div></div>
      </div>` : ""}
    </div>
    ${lat ? `<div class="card">
      <div class="chart-head"><h3 class="chart-title">高雄市近一年每月出生數趨勢</h3><span class="chart-meta">${esc(metaPopLbl)}</span></div>
      <div class="chart-box" id="pop-trend-birth"></div>
    </div>
    <details class="table-details"><summary>檢視六都人口明細資料表與下載 CSV</summary>
      <div class="table-toolbar"><span class="section-sub">${esc(fmtYM(lat))} 六都人口動態（單位：人）</span><button type="button" class="btn" id="pop-csv">下載 CSV</button></div>
      <div class="table-wrap" id="pop-table"></div>
    </details>` : ""}
    <div class="card">
      <div class="chart-head">
        <h3 class="chart-title">空氣品質：PM2.5 歷年下降趨勢（主視覺）與空品良好日數比例</h3>
        <span class="chart-meta">${esc(chartMetaLabel(env.latest ? fmtYM(env.latest) : "尚未取得", envMeta.frequency || "每月更新", envMeta.source_name || "環境部"))}</span>
      </div>
      ${env.latest ? (() => {
        const eLat = env.latest;
        const pmS = (env.series && env.series["PM2.5年均值"]) || {};
        const gdS = (env.series && env.series["空品良好日數比例"]) || {};
        const pmKeys = Object.keys(pmS[KH] || {}).sort();
        const gdKeys = Object.keys(gdS[KH] || {}).sort();
        const pmPrevK = pmKeys.length >= 2 ? pmKeys[pmKeys.length - 2] : null;
        const gdPrevK = gdKeys.length >= 2 ? gdKeys[gdKeys.length - 2] : null;
        const pmR = computeRanks(cities.map(c => ({ city: c, value: pmS[c] ? pmS[c][eLat] : null })), "asc");
        const gdR = computeRanks(cities.map(c => ({ city: c, value: gdS[c] ? gdS[c][eLat] : null })), "desc");
        const khPmR = pmR.find(r => r.city === KH);
        const khGdR = gdR.find(r => r.city === KH);
        return `<div class="two-col" style="margin-bottom:14px">
          <div class="econ-card">
            <div style="display:flex;justify-content:space-between;gap:6px"><span class="econ-name">PM2.5 年均值（越低越好）</span>${rankBadgeHTML(khPmR)}</div>
            <span class="econ-val num">${khPmR && khPmR.value !== null ? khPmR.value.toFixed(1) + " μg/m³" : "尚未取得"}</span>
            <div>${deltaPillHTML(khPmR ? khPmR.value : null, pmPrevK ? pmS[KH][pmPrevK] : null, "μg/m³", true, false, pmPrevK ? `較 ${pmPrevK.slice(0, 3)} 年` : "較前一年")}</div>
            <span class="econ-meta">最新期別：${esc(fmtYM(eLat))}（當年為累計均值）</span>
          </div>
          <div class="econ-card">
            <div style="display:flex;justify-content:space-between;gap:6px"><span class="econ-name">空品良好／普通日數比例（AQI ≤ 100）</span>${rankBadgeHTML(khGdR)}</div>
            <span class="econ-val num">${khGdR && khGdR.value !== null ? khGdR.value.toFixed(1) + "%" : "尚未取得"}</span>
            <div>${deltaPillHTML(khGdR ? khGdR.value : null, gdPrevK ? gdS[KH][gdPrevK] : null, "個百分點", false, true, gdPrevK ? `較 ${gdPrevK.slice(0, 3)} 年` : "較前一年")}</div>
            <span class="econ-meta">最新期別：${esc(fmtYM(eLat))}（越高越好）</span>
          </div>
        </div>
        <h4 class="chart-title" style="font-size:0.95rem;margin-bottom:6px">高雄市 PM2.5 歷年下降趨勢（對照六都平均）</h4>
        <div class="chart-box" id="env-pm25-trend" style="margin-bottom:16px"></div>
        <div class="two-col" style="margin-bottom:0">
          <div><h4 class="chart-title" style="font-size:0.95rem;margin-bottom:6px">六都 PM2.5 均值比較（${esc(fmtYM(eLat))}，越低越好）</h4><div class="chart-box" id="env-bar-pm25"></div></div>
          <div><h4 class="chart-title" style="font-size:0.95rem;margin-bottom:6px">六都空品良好／普通日數比例（${esc(fmtYM(eLat))}，越高越好）</h4><div class="chart-box" id="env-bar-good"></div></div>
        </div>`;
      })() : `<div class="empty-box">
        PM2.5 年均值與空品良好日數比例目前<strong>尚未取得</strong>。<br>
        ${envMeta.error ? `<span style="font-size:0.84rem">${esc(envMeta.error)}</span>` : "來源暫時無法連線。"}
      </div>`}
    </div>
    ${buildFooterHTML([
      { label: "人口統計", agency: "內政部戶政司", url: "https://www.ris.gov.tw/app/portal/346", freq: "每月更新", cutoff: lat ? fmtYM(lat) : "尚未取得" },
      { label: "空氣品質", agency: "環境部空氣品質監測網", url: "https://airtw.moenv.gov.tw/", freq: "每月更新", cutoff: env.latest ? fmtYM(env.latest) : "尚未取得" }
    ], false)}`;

    panel.innerHTML = html;

    if (lat) {
      drawHorizontalBars(document.getElementById("pop-bar-total"), { items: popCards[0].ranked, unit: "人", compact: true, tooltipTitle: `${fmtYM(lat)} 現住人口數` });
      drawHorizontalBars(document.getElementById("pop-bar-net"), { items: popCards[2].ranked, unit: "人", diverging: true, compact: true, tooltipTitle: `${fmtYM(lat)} 單月淨遷入` });
      const birthS = pop.series["出生數"];
      const mKeys = Object.keys(birthS[KH] || {}).sort();
      const avgVals = mKeys.map(k => {
        const vs = cities.map(c => birthS[c] ? birthS[c][k] : null).filter(v => typeof v === "number");
        return vs.length === cities.length ? vs.reduce((a, b) => a + b, 0) / vs.length : null;
      });
      drawTrendLineChart(document.getElementById("pop-trend-birth"), {
        labels: mKeys,
        series: [
          { label: "高雄市", isKH: true, color: cssVar("--city-kh"), values: mKeys.map(k => birthS[KH][k]) },
          { label: "六都平均", isAvg: true, color: cssVar("--axis"), values: avgVals }
        ],
        unit: "人", fillGap: true
      });

      const headers = ["縣市", "現住人口數（人）", "人口增減（人）", "淨遷入（人）", "出生數（人）", "期別"];
      const rows = cities.map(c => [
        c,
        pop.series["人口數"][c][lat] ?? "—",
        pop.series["人口增減"][c][lat] ?? "—",
        pop.series["淨遷入"][c][lat] ?? "—",
        pop.series["出生數"][c][lat] ?? "—",
        fmtYM(lat)
      ]);
      document.getElementById("pop-table").innerHTML = `<table class="data-table"><thead><tr>${headers.map(h => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr class="${r[0] === KH ? "kh-row" : ""}">${r.map((v, i) => `<td>${i === 0 || i === 5 ? esc(v) : esc(fmtInt(Number(v)))}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
      document.getElementById("pop-csv").addEventListener("click", () => downloadCSV(`六都人口統計_${lat}.csv`, headers, rows));
    }

    if (env.latest && env.series) {
      const eLat = env.latest;
      const pmS = env.series["PM2.5年均值"] || {};
      const gdS = env.series["空品良好日數比例"] || {};
      const pmKeys = Object.keys(pmS[KH] || {}).sort();
      const pmAvg = pmKeys.map(k => {
        const vs = cities.map(c => pmS[c] ? pmS[c][k] : null).filter(v => typeof v === "number");
        return vs.length === cities.length ? Number((vs.reduce((a, b) => a + b, 0) / vs.length).toFixed(1)) : null;
      });
      drawTrendLineChart(document.getElementById("env-pm25-trend"), {
        labels: pmKeys.map(k => k.endsWith("-12") ? `${k.slice(0, 3)}年` : `${k.slice(0, 3)}年1-${Number(k.slice(4))}月`),
        series: [
          { label: "高雄市", isKH: true, color: cssVar("--city-kh"), values: pmKeys.map(k => pmS[KH][k]) },
          { label: "六都平均", isAvg: true, color: cssVar("--axis"), values: pmAvg }
        ],
        unit: "μg/m³", fillGap: true
      });
      const pmR = computeRanks(cities.map(c => ({ city: c, value: pmS[c] ? pmS[c][eLat] : null })), "asc");
      const gdR = computeRanks(cities.map(c => ({ city: c, value: gdS[c] ? gdS[c][eLat] : null })), "desc");
      drawHorizontalBars(document.getElementById("env-bar-pm25"), { items: pmR, unit: "μg/m³", compact: true, tooltipTitle: `${fmtYM(eLat)} PM2.5 均值` });
      drawHorizontalBars(document.getElementById("env-bar-good"), { items: gdR, unit: "%", compact: true, tooltipTitle: `${fmtYM(eLat)} 空品良好／普通日數比例` });
    }
  }

  /* ---------------- 8. 高雄比較 (EDGE — 改版成績單總表，點列展開) ---------------- */
  function renderEdge() {
    const panel = document.getElementById("panel-edge");
    const items = buildAllScorecardItems();
    const leading = items.filter(it => it.isLeading);
    const filtered = state.edge.filter === "leading" ? leading : items;
    const domains = ["治安", "交通", "職安", "社宅", "經濟", "人口環境"];

    let html = `<div class="section-head">
      <div class="section-title-wrap"><h2 class="section-title">高雄比較｜成績單總表</h2></div>
      <div class="seg-group" role="group">
        <button type="button" class="seg-btn" data-efilter="all" aria-pressed="${state.edge.filter === "all"}">全部項目（${items.length}）</button>
        <button type="button" class="seg-btn" data-efilter="leading" aria-pressed="${state.edge.filter === "leading"}">領先項目：六都前 3 名（${leading.length}）</button>
      </div>
    </div>
    <div class="insight-line">納入規則：同一指標六都比較，高雄排前 3 名且增減率類為實際改善、最新期別無反轉，即列入領先項目。<strong>點選任一列可展開完整六都比較圖表。</strong></div>
    ${rankLegendHTML()}`;

    domains.forEach(dom => {
      const grp = filtered.filter(it => it.domain === dom);
      if (!grp.length) return;
      html += `<div class="card">
        <div class="chart-head"><h3 class="chart-title">${esc(dom)}</h3><span class="chart-meta">共 ${grp.length} 項</span></div>
        <div class="edge-table-wrap"><table class="edge-table">
          <thead><tr><th>指標名稱</th><th>高雄數值</th><th>六都名次</th><th>比較變動（含基準）</th><th>趨勢小圖</th></tr></thead>
          <tbody>`;
      grp.forEach(it => {
        const isOpen = state.edge.openRow === it.id;
        const valStr = it.isPercent ? fmtPctSigned(it.khVal) : `${fmtInt(it.khVal)} ${it.unit}`;
        const cmpCell = (it.isPercent && it.prevVal === 0)
          ? `<span class="section-sub">${esc(it.period)}</span>`
          : deltaPillHTML(it.khVal, it.prevVal, it.unit, it.lowerIsBetter, it.unit === "%", "較去年同期");
        html += `<tr class="edge-row${isOpen ? " is-open" : ""}" data-eid="${esc(it.id)}">
          <td><strong>${esc(it.title)}</strong> ${it.isLeading ? '<span class="rk rk-top" style="font-size:0.72rem;margin-left:4px">領先</span>' : ""}<div class="chart-meta">${esc(it.period)}</div></td>
          <td class="num"><strong>${esc(valStr)}</strong></td>
          <td>${rankBadgeHTML(it.rankItem)}</td>
          <td>${cmpCell}</td>
          <td style="width:110px">${buildSparklineSVG(it.spark, cssVar("--city-kh"))}</td>
        </tr>`;
        if (isOpen) {
          html += `<tr class="edge-detail-row"><td colspan="5">
            <div class="chart-meta" style="margin-bottom:8px">${esc(chartMetaLabel(it.cutoff, it.freq, it.sourceName))}｜${esc(it.note)}</div>
            <div class="chart-box" id="edge-chart-${esc(it.id)}"></div>
          </td></tr>`;
        }
      });
      html += "</tbody></table></div></div>";
    });

    html += buildFooterHTML([
      { label: "綜合比較", agency: "各主管機關官方公開資料", url: "https://data.gov.tw/", freq: "隨各來源更新", cutoff: META ? META.updated_roc : "—" }
    ], true);
    panel.innerHTML = html;

    if (state.edge.openRow) {
      const openItem = items.find(x => x.id === state.edge.openRow);
      const box = document.getElementById(`edge-chart-${state.edge.openRow}`);
      if (openItem && box) {
        drawHorizontalBars(box, { items: openItem.ranked, unit: openItem.unit, isPercent: openItem.isPercent, diverging: openItem.isPercent, compact: true, tooltipTitle: openItem.title });
      }
    }

    panel.querySelectorAll("[data-efilter]").forEach(b => b.addEventListener("click", () => { state.edge.filter = b.getAttribute("data-efilter"); renderEdge(); }));
    panel.querySelectorAll("tr.edge-row").forEach(tr => tr.addEventListener("click", () => {
      const id = tr.getAttribute("data-eid");
      state.edge.openRow = state.edge.openRow === id ? null : id;
      renderEdge();
    }));
  }

  /* ---------------- 8b. 任期比較 (TERMS — 單一任期六都比較 + 跨任期縱向對照) ---------------- */
  function buildTermMetrics() {
    const out = [];
    const cities = getCities();
    const pushMonthly = (id, domain, title, unit, lower, series, kind, note) => {
      if (!series || !series[KH]) return;
      out.push({ id, domain, title, unit, lower, series, kind, note: note || "" });
    };

    if (AUTO.traffic && AUTO.traffic.series) {
      pushMonthly("t_30d", "交通", "30 日內死亡人數", "人", true, AUTO.traffic.series[D30_NAME], "flow", "流量月均；112 年後為初估值");
      pushMonthly("t_a1", "交通", "A1 死亡人數（24 小時內）", "人", true, AUTO.traffic.series[A1_NAME], "flow", "流量月均");
    }
    if (AUTO.crime && AUTO.crime.series) {
      pushMonthly("c_vio", "治安", "暴力犯罪", "件", true, AUTO.crime.series["暴力犯罪"], "flow", "流量月均；113/09 起改制");
      pushMonthly("c_maj", "治安", "重大刑案", "件", true, AUTO.crime.series["重大刑案"], "flow", "流量月均；113/09 起改制");
      pushMonthly("c_thf", "治安", "竊盜", "件", true, AUTO.crime.series["竊盜"], "flow", "流量月均；113/09 起改制");
      pushMonthly("c_dui", "治安", "酒駕死亡", "人", true, AUTO.crime.series["酒駕死亡"], "flow", "流量月均");
    }
    if (AUTO.housing && AUTO.housing.snapshots) {
      const hSeries = {};
      cities.forEach(c => { hSeries[c] = {}; });
      Object.keys(AUTO.housing.snapshots).sort().forEach(sd => {
        const ym = sd.slice(0, 6); // 109-10-31 -> 109-10
        cities.forEach(c => {
          const v = AUTO.housing.snapshots[sd][c] && AUTO.housing.snapshots[sd][c]["小計"]
            ? AUTO.housing.snapshots[sd][c]["小計"]["達成數"] : null;
          if (typeof v === "number") hSeries[c][ym] = v;
        });
      });
      pushMonthly("h_ach", "社宅", "社會住宅淨增加戶數（興辦數）", "戶", false, hSeries, "stock", "國土署統一口徑（既有＋新完工＋興建中，含中央與地方）");
    }
    if (AUTO.population_env && AUTO.population_env.population && AUTO.population_env.population.series) {
      pushMonthly("p_tot", "人口環境", "現住人口數", "人", false, AUTO.population_env.population.series["人口數"], "stock", "存量起訖比較");
    }
    if (AUTO.population_env && AUTO.population_env.environment && AUTO.population_env.environment.series) {
      pushMonthly("e_pm25", "人口環境", "PM2.5 年均值", "μg/m³", true, AUTO.population_env.environment.series["PM2.5年均值"], "stock", "年度均值（越低越好）");
      pushMonthly("e_good", "人口環境", "空品良好／普通日數比例", "%", false, AUTO.population_env.environment.series["空品良好日數比例"], "stock", "AQI ≤ 100 比例（越高越好）");
    }
    const econList = Object.values((AUTO.economy && AUTO.economy.indicators) || {});
    econList.forEach(ind => {
      if (ind.single_entity || !ind.series) return;
      // 排除僅有單月或極短期快照（如工廠清冊、新設公司僅 1–2 個月）的指標，避免切換任期時數字不變造成誤解
      const khKeys = Object.keys(ind.series[KH] || {}).sort();
      if (khKeys.length < 3) return;
      const y0 = parseYM(khKeys[0]), y1 = parseYM(khKeys[khKeys.length - 1]);
      if (!y0 || !y1 || (y1.year - y0.year) < 1) return;
      const isFlow = ind.id === "hotel_guests" || ind.id === "scenic_visitors";
      const note = (ind.id === "hotel_guests" || ind.id === "scenic_visitors") ? "期間含 COVID-19 疫情衝擊" : "";
      pushMonthly("ec_" + ind.id, "經濟農漁", ind.name, ind.unit, ind.direction === "lower_better", ind.series, isFlow ? "flow" : "stock", note);
    });
    return out;
  }

  function evalTermMetric(m, startYM, endYM) {
    const cities = getCities();
    const khMap = m.series[KH] || {};
    const endBound = endYM || "999-99";
    const keys = Object.keys(khMap).sort().filter(k => {
      if (k < startYM || k > endBound) return false;
      return cities.every(c => m.series[c] && typeof m.series[c][k] === "number");
    });
    if (!keys.length) return null;

    const firstK = keys[0], lastK = keys[keys.length - 1];
    const fmtVal = v => {
      if (v === null || v === undefined || !isFinite(v)) return "—";
      if (m.unit === "%" || m.unit === "μg/m³" || m.unit === "億元") return v.toFixed(1);
      return fmtInt(Math.round(v));
    };

    if (m.kind === "flow") {
      // 流量型月別指標：計算任期月均，並比較前段（前最多 6 月）vs 後段（後最多 6 月）變化
      const avgByCity = {};
      const deltaPctByCity = {};
      const win = Math.min(6, Math.floor(keys.length / 2));
      cities.forEach(c => {
        const vals = keys.map(k => m.series[c][k]);
        avgByCity[c] = vals.reduce((a, b) => a + b, 0) / vals.length;
        if (win >= 1) {
          const head = vals.slice(0, win).reduce((a, b) => a + b, 0) / win;
          const tail = vals.slice(-win).reduce((a, b) => a + b, 0) / win;
          deltaPctByCity[c] = head > 0 ? ((tail - head) / head) * 100 : null;
        } else {
          deltaPctByCity[c] = null;
        }
      });
      const avgRank = computeRanks(cities.map(c => ({ city: c, value: avgByCity[c] })), m.lower ? "asc" : "desc");
      const hasProg = cities.every(c => deltaPctByCity[c] !== null);
      const progRank = hasProg
        ? computeRanks(cities.map(c => ({ city: c, value: deltaPctByCity[c] })), m.lower ? "asc" : "desc")
        : [];
      const sixAvgProg = hasProg ? cities.reduce((a, c) => a + deltaPctByCity[c], 0) / cities.length : null;
      return {
        kind: "flow", keys, firstK, lastK, n: keys.length,
        khAvg: avgByCity[KH], khAvgStr: `${fmtVal(avgByCity[KH])} ${m.unit}/月`,
        khStart: m.series[KH][firstK], khEnd: m.series[KH][lastK],
        khProg: deltaPctByCity[KH], sixAvgProg,
        avgRank, khAvgR: avgRank.find(r => r.city === KH),
        progRank, khProgR: progRank.find(r => r.city === KH),
        progUnit: "%"
      };
    }

    // 存量／年度指標：比較期初 -> 期末變化（社宅採「淨增加戶數」避免基期為 0 扭曲）
    const startByCity = {}, endByCity = {}, diffByCity = {};
    const useAbsDiff = m.id === "h_ach" || m.unit === "%" || m.unit === "μg/m³";
    cities.forEach(c => {
      startByCity[c] = m.series[c][firstK];
      endByCity[c] = m.series[c][lastK];
      if (keys.length >= 2) {
        if (useAbsDiff) {
          diffByCity[c] = endByCity[c] - startByCity[c];
        } else if (startByCity[c] > 0) {
          diffByCity[c] = ((endByCity[c] - startByCity[c]) / startByCity[c]) * 100;
        } else {
          diffByCity[c] = null;
        }
      } else {
        diffByCity[c] = null;
      }
    });
    const endRank = computeRanks(cities.map(c => ({ city: c, value: endByCity[c] })), m.lower ? "asc" : "desc");
    const validDiffs = cities.map(c => diffByCity[c]).filter(v => v !== null);
    const hasProg = validDiffs.length >= 4 && diffByCity[KH] !== null;
    const progRank = hasProg
      ? computeRanks(cities.map(c => ({ city: c, value: diffByCity[c] })), m.lower ? "asc" : "desc")
      : [];
    const sixAvgProg = hasProg ? validDiffs.reduce((a, b) => a + b, 0) / validDiffs.length : null;
    const progUnit = m.id === "h_ach" ? "戶" : (m.unit === "%" ? "個百分點" : (m.unit === "μg/m³" ? "μg/m³" : "%"));
    return {
      kind: "stock", keys, firstK, lastK, n: keys.length,
      khStart: startByCity[KH], khEnd: endByCity[KH],
      khStartStr: `${fmtVal(startByCity[KH])} ${m.unit}`,
      khEndStr: `${fmtVal(endByCity[KH])} ${m.unit}`,
      khAbsDiff: keys.length >= 2 ? (endByCity[KH] - startByCity[KH]) : null,
      khProg: diffByCity[KH], sixAvgProg,
      endRank, khEndR: endRank.find(r => r.city === KH),
      progRank, khProgR: progRank.find(r => r.city === KH),
      progUnit
    };
  }

  function renderTerms() {
    const panel = document.getElementById("panel-terms");
    const cfg = MANUAL && MANUAL.mayor_terms;
    const terms = (cfg && cfg.terms) || [];
    if (!terms.length) {
      panel.innerHTML = '<div class="empty-box">尚未設定市長任期對照表（data/manual.json）</div>';
      return;
    }
    const metrics = buildTermMetrics();
    const mode = state.terms.mode;
    const curTerm = terms.find(t => t.id === state.terms.termId) || terms[terms.length - 1];

    const fmtProg = (val, unit, lower) => {
      if (val === null || val === undefined || !isFinite(val)) return '<span class="delta-pill is-flat">區間資料不足</span>';
      if (Math.abs(val) < 0.05) return '<span class="delta-pill is-flat">→ 持平</span>';
      const isDown = val < 0;
      const good = lower ? isDown : !isDown;
      const arrow = isDown ? "▼" : "▲";
      const sign = val > 0 ? "+" : "";
      const numStr = unit === "戶" ? fmtInt(Math.round(val)) : val.toFixed(1);
      return `<span class="delta-pill ${good ? "is-good" : "is-bad"}">${arrow} ${sign}${numStr}${esc(unit === "%" ? "%" : " " + unit)}</span>`;
    };

    let html = `<div class="section-head">
      <div class="section-title-wrap"><h2 class="section-title">任期比較｜市長任期與同期間六都對照</h2></div>
      <div class="seg-group" role="group" aria-label="比較視角切換">
        <button type="button" class="seg-btn" data-tmode="single" aria-pressed="${mode === "single"}">單一任期＋六都比較</button>
        <button type="button" class="seg-btn" data-tmode="cross" aria-pressed="${mode === "cross"}">跨任期縱向比較</button>
      </div>
    </div>
    <div class="insight-line" style="font-size:0.9rem">
      <strong>客觀比較原則：</strong>所有數據皆動態切自官方歷史序列（107/108 年起），依各指標在該任期內的<strong>實際最早與最晚公布期別</strong>計算；僅納入具備跨年度歷史之指標（排除僅有當月快照的工廠登記與近 2 月新設公司）。因各任期長短不同，流量型月別指標以<strong>月均值</strong>比較、存量／年度指標以<strong>期初→期末變化</strong>比較，並並列「同期間六都平均變化」以剝離外部景氣與疫情影響。
    </div>`;

    if (mode === "single") {
      const evaluated = metrics.map(m => ({ m, ev: evalTermMetric(m, curTerm.start, curTerm.end) })).filter(x => x.ev);
      const withProg = evaluated.filter(x => x.ev.khProgR && x.ev.khProgR.rank !== null);
      const top3Prog = withProg.filter(x => x.ev.khProgR.rank <= 3).length;
      const domains = ["交通", "治安", "社宅", "人口環境", "經濟農漁"];

      html += `<div class="card" style="padding:14px 16px">
        <div class="sub-row" style="margin-bottom:10px">
          ${terms.map(t => `<button type="button" class="btn${t.id === curTerm.id ? " is-active" : ""}" data-tid="${esc(t.id)}">${esc(t.label)}</button>`).join("")}
        </div>
        <div class="section-sub" style="margin-bottom:6px">${esc(curTerm.note)}</div>
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
          <div class="num" style="font-size:0.92rem">此任期共有 <strong>${evaluated.length}</strong> 項可檢視指標；其中 <strong>${withProg.length}</strong> 項可計算同期間六都進步排名，高雄有 <strong>${top3Prog}</strong> 項名列六都前 3 名。</div>
          <button type="button" class="btn" id="terms-single-csv">下載 CSV</button>
        </div>
      </div>
      ${evaluated.length ? rankLegendHTML() : '<div class="card"><div class="empty-box">此任期之官方統計尚未發布（新任期自 115 年 12 月 25 日起算，將於次月起隨每月 12 日、28 日排程自動累積更新）。</div></div>'}`;

      domains.forEach(dom => {
        const grp = evaluated.filter(x => x.m.domain === dom);
        if (!grp.length) return;
        html += `<div class="card">
          <div class="chart-head"><h3 class="chart-title">${esc(dom)}</h3><span class="chart-meta">共 ${grp.length} 項｜點選任一列展開同期間六都變化圖</span></div>
          <div class="edge-table-wrap"><table class="edge-table">
            <thead><tr><th>指標與實際區間</th><th>高雄任期表現</th><th>高雄變化（期初→期末）</th><th>同期間六都平均變化</th><th>同期間進步名次</th></tr></thead>
            <tbody>`;
        grp.forEach(({ m, ev }) => {
          const isOpen = state.terms.openRow === m.id;
          const periodTxt = ev.firstK === ev.lastK ? fmtYM(ev.firstK) : `${fmtYM(ev.firstK)} → ${fmtYM(ev.lastK)}`;
          const khMain = ev.kind === "flow"
            ? `月均 <strong>${esc(ev.khAvgStr)}</strong>`
            : `${esc(ev.khStartStr)} → <strong>${esc(ev.khEndStr)}</strong>`;
          html += `<tr class="edge-row" data-trow="${esc(m.id)}" tabindex="0" aria-expanded="${isOpen}">
            <td><strong>${esc(m.title)}</strong><div class="chart-meta">${esc(periodTxt)}${m.note ? "｜" + esc(m.note) : ""}</div></td>
            <td class="num">${khMain}</td>
            <td class="num">${fmtProg(ev.khProg, ev.progUnit, m.lower)}</td>
            <td class="num">${ev.sixAvgProg !== null ? `${ev.sixAvgProg > 0 ? "+" : ""}${ev.progUnit === "戶" ? fmtInt(Math.round(ev.sixAvgProg)) : ev.sixAvgProg.toFixed(1)}${esc(ev.progUnit === "%" ? "%" : " " + ev.progUnit)}` : "—"}</td>
            <td>${ev.khProgR ? rankBadgeHTML(ev.khProgR) : (ev.khEndR ? rankBadgeHTML(ev.khEndR) : '<span class="rk rk-na">僅單期</span>')}</td>
          </tr>`;
          if (isOpen) {
            html += `<tr class="edge-detail"><td colspan="5">
              <div style="font-size:0.86rem;color:var(--text-muted);margin-bottom:8px">${esc(curTerm.label)}｜實際資料區間：${esc(periodTxt)}（共 ${ev.n} 期）${m.note ? "｜" + esc(m.note) : ""}</div>
              <div class="chart-box" id="term-detail-bar-${esc(m.id)}"></div>
            </td></tr>`;
          }
        });
        html += "</tbody></table></div></div>";
      });

      panel.innerHTML = html;

      panel.querySelectorAll("[data-tid]").forEach(b => b.addEventListener("click", () => {
        state.terms.termId = b.getAttribute("data-tid");
        state.terms.openRow = null;
        renderTerms();
      }));
      panel.querySelectorAll("[data-trow]").forEach(tr => {
        const toggle = () => {
          const id = tr.getAttribute("data-trow");
          state.terms.openRow = state.terms.openRow === id ? null : id;
          renderTerms();
        };
        tr.addEventListener("click", toggle);
        tr.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
      });

      if (state.terms.openRow) {
        const hit = evaluated.find(x => x.m.id === state.terms.openRow);
        const box = document.getElementById("term-detail-bar-" + state.terms.openRow);
        if (hit && box) {
          const { m, ev } = hit;
          if (ev.progRank && ev.progRank.length) {
            drawHorizontalBars(box, {
              items: ev.progRank,
              unit: ev.progUnit,
              isPercent: ev.progUnit === "%",
              diverging: true,
              compact: true,
              tooltipTitle: `${m.title}（${curTerm.short} 六都變化幅度）`
            });
          } else {
            const fallbackRank = ev.avgRank || ev.endRank || [];
            drawHorizontalBars(box, {
              items: fallbackRank,
              unit: m.unit,
              compact: true,
              tooltipTitle: `${m.title}（${curTerm.short} 六都比較）`
            });
          }
        }
      }

      const csvBtn = document.getElementById("terms-single-csv");
      if (csvBtn) {
        csvBtn.addEventListener("click", () => {
          const headers = ["領域", "指標", "任期", "實際起迄", "高雄表現", "高雄變化", "六都平均變化", "同期間進步名次"];
          const rows = evaluated.map(({ m, ev }) => [
            m.domain, m.title, curTerm.label, `${ev.firstK}..${ev.lastK}`,
            ev.kind === "flow" ? ev.khAvgStr : `${ev.khStartStr} -> ${ev.khEndStr}`,
            ev.khProg !== null ? `${ev.khProg.toFixed(1)}${ev.progUnit}` : "—",
            ev.sixAvgProg !== null ? `${ev.sixAvgProg.toFixed(1)}${ev.progUnit}` : "—",
            ev.khProgR && ev.khProgR.rank ? `第 ${ev.khProgR.rank} 名` : "—"
          ]);
          downloadCSV(`高雄任期比較_${curTerm.id}.csv`, headers, rows);
        });
      }
    } else {
      // 跨任期縱向比較：並排比較前 3 個獨立任期（韓國瑜、陳其邁第一任、陳其邁第二任）
      const crossTerms = terms.filter(t => t.id !== "chen_all");
      const domains = ["交通", "治安", "社宅", "人口環境", "經濟農漁"];
      html += `<div class="card" style="padding:12px 16px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
        <span class="section-sub">縱向對照高雄市 107 年底以來各段任期表現（共 ${crossTerms.length} 段；流量型指標採月均值，存量／年度指標採期初→期末值）。</span>
        <button type="button" class="btn" id="terms-cross-csv">下載 CSV</button>
      </div>`;

      const csvRows = [];
      domains.forEach(dom => {
        const grp = metrics.filter(m => m.domain === dom);
        if (!grp.length) return;
        html += `<div class="card">
          <div class="chart-head"><h3 class="chart-title">${esc(dom)}</h3><span class="chart-meta">共 ${grp.length} 項</span></div>
          <div class="table-wrap"><table class="data-table wrap-cells">
            <thead><tr><th>指標與口徑</th>${crossTerms.map(t => `<th>${esc(t.short)}</th>`).join("")}</tr></thead>
            <tbody>`;
        grp.forEach(m => {
          const cells = crossTerms.map(t => evalTermMetric(m, t.start, t.end));
          csvRows.push([
            m.domain, m.title,
            ...cells.map(ev => !ev ? "尚無資料" : (ev.kind === "flow" ? `月均 ${ev.khAvgStr} (${ev.firstK}..${ev.lastK})` : `${ev.khStartStr} -> ${ev.khEndStr} (${ev.firstK}..${ev.lastK})`))
          ]);
          html += `<tr>
            <td><strong>${esc(m.title)}</strong>${dirIconHTML(m.lower)}<div class="chart-meta">${esc(m.note || (m.kind === "flow" ? "月均值" : "期初→期末"))}</div></td>
            ${cells.map(ev => {
              if (!ev) return '<td class="section-sub">此任期尚無資料</td>';
              const pLbl = ev.firstK === ev.lastK ? fmtYM(ev.firstK) : `${fmtYM(ev.firstK)}–${fmtYM(ev.lastK)}`;
              const mainTxt = ev.kind === "flow"
                ? `月均 <strong>${esc(ev.khAvgStr)}</strong>`
                : (ev.firstK === ev.lastK ? `<strong>${esc(ev.khEndStr)}</strong>` : `${esc(ev.khStartStr)} → <strong>${esc(ev.khEndStr)}</strong>`);
              const rk = ev.kind === "flow" ? ev.khAvgR : ev.khEndR;
              return `<td class="num"><div>${mainTxt}</div><div style="margin-top:3px;display:flex;gap:4px;align-items:center;flex-wrap:wrap">${rk ? rankBadgeHTML(rk) : ""}<span class="chart-meta">${esc(pLbl)}</span></div></td>`;
            }).join("")}
          </tr>`;
        });
        html += "</tbody></table></div></div>";
      });

      panel.innerHTML = html;
      const csvBtn = document.getElementById("terms-cross-csv");
      if (csvBtn) {
        csvBtn.addEventListener("click", () => {
          const headers = ["領域", "指標", ...crossTerms.map(t => t.short)];
          downloadCSV("高雄跨任期縱向比較.csv", headers, csvRows);
        });
      }
    }

    panel.querySelectorAll("[data-tmode]").forEach(b => b.addEventListener("click", () => {
      state.terms.mode = b.getAttribute("data-tmode");
      state.terms.openRow = null;
      renderTerms();
    }));
  }

  /* ---------------- 9. 資料來源 (SOURCES) ---------------- */
  function renderSources() {
    const panel = document.getElementById("panel-sources");
    const rows = [];

    const addRow = (label, metaObj) => {
      if (!metaObj) return;
      const st = metaObj.status === "ok" ? "正常"
        : metaObj.status === "manual" ? "人工維護"
        : metaObj.status === "failed" ? `更新失敗（顯示上次資料：${metaObj.period_latest || "—"}）`
        : "尚未取得／待串接";
      rows.push({
        label,
        agency: metaObj.source_name || "—",
        url: metaObj.source_url || "",
        freq: metaObj.frequency || "—",
        mode: metaObj.update_mode || "—",
        cutoff: metaObj.period_latest ? (metaObj.period_latest.length > 7 ? fmtSnapshot(metaObj.period_latest) : fmtYM(metaObj.period_latest)) : "尚未取得",
        status: st,
        note: metaObj.note || ""
      });
    };

    if (AUTO.traffic && AUTO.traffic.meta) {
      addRow("交通｜30 日內死亡人數", AUTO.traffic.meta[D30_NAME]);
      addRow("交通｜A1 死亡人數（24 小時內）", AUTO.traffic.meta[A1_NAME]);
    }
    if (AUTO.traffic && AUTO.traffic.rail_ridership && AUTO.traffic.rail_ridership.meta) {
      addRow("交通｜營運中軌道月運量（紅線、橘線、輕軌）", AUTO.traffic.rail_ridership.meta);
    }
    if (META && META.sources && META.sources.rail) addRow("交通｜軌道建設進度與紫線", META.sources.rail);
    if (AUTO.crime && AUTO.crime.meta) addRow("治安｜刑案與酒駕死亡", AUTO.crime.meta);
    if (META && META.sources && META.sources.gun) addRow("治安｜槍擊案件", META.sources.gun);
    if (AUTO.labor && AUTO.labor.meta) addRow("職安｜重大職災死亡", AUTO.labor.meta);
    if (AUTO.housing && AUTO.housing.meta) addRow("社宅｜社會住宅興辦進度", AUTO.housing.meta);
    Object.values((AUTO.economy && AUTO.economy.indicators) || {}).forEach(ind => addRow(`經濟（${ind.layer}）｜${ind.name}`, ind.meta));
    if (AUTO.population_env && AUTO.population_env.population) addRow("人口｜人口數、增減、遷徙、出生", AUTO.population_env.population.meta);
    if (AUTO.population_env && AUTO.population_env.environment) addRow("環境｜PM2.5 年均值、空品良好日數", AUTO.population_env.environment.meta);

    let html = `<div class="section-head">
      <h2 class="section-title">資料來源、更新方式與口徑說明</h2>
      <p class="section-sub">最後建置：${esc(META ? META.updated_roc : "—")}</p>
    </div>
    <div class="card"><div class="table-wrap"><table class="data-table wrap-cells">
      <thead><tr><th>項目</th><th>來源機關與網址</th><th>官方頻率</th><th>更新方式</th><th>資料至</th><th>更新狀態</th><th>口徑說明</th></tr></thead>
      <tbody>`;
    rows.forEach(r => {
      html += `<tr>
        <td><strong>${esc(r.label)}</strong></td>
        <td>${esc(r.agency)}<br><a href="${esc(safeUrl(r.url))}" target="_blank" rel="noopener noreferrer">${esc(r.url)}</a></td>
        <td>${esc(r.freq)}</td>
        <td><strong>${esc(r.mode)}</strong></td>
        <td class="num">${esc(r.cutoff)}</td>
        <td>${esc(r.status)}</td>
        <td>${esc(r.note)}</td>
      </tr>`;
    });
    html += "</tbody></table></div></div>";
    panel.innerHTML = html;
  }

  /* ---------------- Navigation & Init ---------------- */
  function bindNavLinks(scope) {
    scope.querySelectorAll("[data-nav]").forEach(a => {
      a.addEventListener("click", e => {
        e.preventDefault();
        const tab = a.getAttribute("data-nav");
        const scrollId = a.getAttribute("data-scroll");
        switchTab(tab, true);
        if (scrollId) {
          setTimeout(() => {
            const target = document.getElementById(scrollId);
            if (target) target.scrollIntoView({ behavior: "smooth" });
          }, 50);
        }
      });
    });
  }

  function renderTab(tab) {
    if (!AUTO || !MANUAL) return;
    if (tab === "overview") renderOverview();
    else if (tab === "traffic") renderSeriesTab("traffic");
    else if (tab === "crime") renderSeriesTab("crime");
    else if (tab === "labor") renderLabor();
    else if (tab === "housing") renderHousing();
    else if (tab === "economy") renderEconomy();
    else if (tab === "popenv") renderPopEnv();
    else if (tab === "edge") renderEdge();
    else if (tab === "terms") renderTerms();
    else if (tab === "sources") renderSources();
  }

  function switchTab(tab, updateHash) {
    if (!TAB_IDS.includes(tab)) tab = "overview";
    state.tab = tab;
    hideTooltip();
    TAB_IDS.forEach(t => {
      const btn = document.getElementById("tab-" + t);
      const panel = document.getElementById("panel-" + t);
      const active = t === tab;
      if (btn) { btn.setAttribute("aria-selected", String(active)); btn.tabIndex = active ? 0 : -1; }
      if (panel) panel.classList.toggle("active", active);
    });
    if (updateHash && location.hash !== "#" + tab) history.replaceState(null, "", "#" + tab);
    renderTab(tab);
  }

  function applyPrefs() {
    document.documentElement.setAttribute("data-kh-theme", prefs.theme);
    document.documentElement.setAttribute("data-size", prefs.size);
    document.querySelectorAll("[data-pref]").forEach(b => {
      b.setAttribute("aria-pressed", String(prefs[b.getAttribute("data-pref")] === b.getAttribute("data-val")));
    });
  }

  async function init() {
    applyPrefs();
    document.querySelectorAll("[data-pref]").forEach(b => b.addEventListener("click", () => {
      prefs[b.getAttribute("data-pref")] = b.getAttribute("data-val");
      try { localStorage.setItem("kh-dash-prefs-v2", JSON.stringify(prefs)); } catch (e) { /* ignore */ }
      applyPrefs();
      renderTab(state.tab);
    }));

    document.querySelectorAll(".tab-btn").forEach(btn => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab"), true));
    });

    let rTimer = null;
    window.addEventListener("resize", () => {
      hideTooltip();
      clearTimeout(rTimer);
      rTimer = setTimeout(() => renderTab(state.tab), 120);
    });
    window.addEventListener("scroll", hideTooltip, { passive: true });

    try {
      const [autoRes, manualRes, metaRes] = await Promise.all([
        fetch("data/auto.json", { cache: "no-store" }),
        fetch("data/manual.json", { cache: "no-store" }),
        fetch("data/meta.json", { cache: "no-store" })
      ]);
      if (!autoRes.ok || !manualRes.ok || !metaRes.ok) throw new Error("無法載入 data/*.json");
      AUTO = await autoRes.json();
      MANUAL = await manualRes.json();
      META = await metaRes.json();
      document.getElementById("site-updated").textContent = `資料更新：${META.updated_roc || "—"}｜全數取自官方公開資料`;
    } catch (err) {
      document.getElementById("site-updated").textContent = "資料載入失敗";
      document.getElementById("panel-overview").innerHTML = `<div class="empty-box">無法載入資料檔（請透過 HTTP 伺服器或 GitHub Pages 開啟）：${esc(err.message)}</div>`;
      switchTab("overview", false);
      return;
    }

    const rawHash = (location.hash || "").replace(/^#/, "");
    if (rawHash === "traffic-rail" || rawHash === "traffic-purple") {
      switchTab("traffic", false);
      setTimeout(() => { const el = document.getElementById(rawHash); if (el) el.scrollIntoView(); }, 80);
    } else {
      switchTab(TAB_IDS.includes(rawHash) ? rawHash : "overview", false);
    }
  }

  init();
})();
