// Small SVG charts for reports and the dashboard: vertical bars, horizontal bars and lines.
// Thin marks with rounded data ends, a recessive grid, a hover tooltip on every mark
// (crosshair on lines), a legend for 2+ series and a "Table" view of the same numbers.
// Colours: the first validated categorical slots (blue, orange) on the white card surface.
import { esc } from "./core.js";

const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)"];
const NS = "http://www.w3.org/2000/svg";

function fmt(v, kind, full = false) {
  const n = Number(v || 0);
  if (kind === "percent") return `${n.toFixed(1)}%`;
  if (!full && Math.abs(n) >= 1e6) return `${(n / 1e6).toFixed(1).replace(/\.0$/, "")}M`;
  if (!full && Math.abs(n) >= 1e3) return `${(n / 1e3).toFixed(1).replace(/\.0$/, "")}k`;
  if (kind === "money") return n.toLocaleString(undefined, { minimumFractionDigits: full ? 2 : 0, maximumFractionDigits: 2 });
  return n.toLocaleString(undefined, { maximumFractionDigits: 1 });
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** ISO dates on an axis read better as "7 Dec". */
function shortLabel(l) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(l));
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : String(l);
}

function niceMax(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  const f = v / p;
  return ([1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10].find((x) => f <= x + 1e-9)) * p;   // steps that split into quarters cleanly
}

/** Path for a bar with 4px rounded corners on the data end only (the baseline end stays square). */
function barPath(x, y, w, h, horizontal) {
  const r = Math.min(4, (horizontal ? h : w) / 2, horizontal ? w : h);
  if (h <= 0 || w <= 0) return "";
  if (horizontal) {   // grows to the right
    return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x}Z`;
  }
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

function tableView(spec) {
  return `<div class="table-wrap"><table class="table chart-table"><thead><tr><th>${esc(spec.axis || "")}</th>${spec.series
    .map((s) => `<th class="num">${esc(s.name)}</th>`).join("")}</tr></thead><tbody>${spec.labels
    .map((l, i) => `<tr><td>${esc(l)}</td>${spec.series.map((s) => `<td class="num">${fmt(s.values[i], spec.value_kind, true)}</td>`).join("")}</tr>`)
    .join("")}</tbody></table></div>`;
}

/**
 * Draw a chart into ``el``. spec: { title, kind: "bar"|"hbar"|"line", labels, series: [{name, values}], value_kind }.
 * Returns the element. Empty data shows a short note instead of an empty plot.
 */
export function renderChart(el, spec, { height = 240 } = {}) {
  const series = (spec.series || []).map((s) => ({ ...s, values: s.values.map((v) => Number(v || 0)) }));
  const labels = (spec.labels || []).map(shortLabel);
  const kind = spec.kind || "bar";
  const vk = spec.value_kind || "money";
  const empty = !labels.length || series.every((s) => s.values.every((v) => !v));
  el.classList.add("chart");
  el.innerHTML = `<div class="chart-head"><h3>${esc(spec.title || "")}</h3><span class="spacer"></span>
      ${series.length > 1 ? `<div class="chart-legend">${series.map((s, i) => `<span><i style="background:${SERIES[i]}"></i>${esc(s.name)}</span>`).join("")}</div>` : ""}
      ${empty ? "" : `<button type="button" class="btn btn-sm btn-ghost chart-toggle" aria-pressed="false">Table</button>`}</div>
    <div class="chart-body"></div><div class="chart-tip" role="status" hidden></div>`;
  const body = el.querySelector(".chart-body");
  if (empty) { body.innerHTML = `<div class="empty small">No data for this period.</div>`; return el; }
  const tip = el.querySelector(".chart-tip");
  let showingTable = false;
  el.querySelector(".chart-toggle").onclick = (e) => {
    showingTable = !showingTable;
    e.target.textContent = showingTable ? "Chart" : "Table";
    e.target.setAttribute("aria-pressed", String(showingTable));
    draw();
  };

  const showTip = (html, x, y) => {
    tip.innerHTML = html;
    tip.hidden = false;
    const box = el.getBoundingClientRect();
    const w = tip.offsetWidth;
    tip.style.left = `${Math.max(4, Math.min(x - box.left + 12, box.width - w - 4))}px`;
    tip.style.top = `${Math.max(4, y - box.top - tip.offsetHeight - 10)}px`;
  };
  const hideTip = () => { tip.hidden = true; };
  const tipHtml = (i) => `<strong>${esc(labels[i])}</strong>${series.map((s, k) =>
    `<div><i style="background:${SERIES[k]}"></i>${series.length > 1 ? esc(s.name) + ": " : ""}<b>${fmt(s.values[i], vk, true)}</b></div>`).join("")}`;

  function draw() {
    if (showingTable) { body.innerHTML = tableView({ ...spec, series }); return; }
    const W = Math.max(body.clientWidth || el.clientWidth || 520, 260);
    const max = niceMax(Math.max(...series.flatMap((s) => s.values), 0));
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * max);
    const svg = document.createElementNS(NS, "svg");
    if (kind === "hbar") {
      const rowH = series.length > 1 ? 30 : 26;
      const labelW = Math.min(170, Math.max(70, Math.max(...labels.map((l) => String(l).length)) * 7));
      const H = labels.length * rowH + 26;
      const plotW = W - labelW - 54;
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      svg.setAttribute("height", H);
      let g = "";
      ticks.forEach((t) => {
        const x = labelW + (t / max) * plotW;
        g += `<line x1="${x}" x2="${x}" y1="0" y2="${H - 20}" class="grid"/><text x="${x}" y="${H - 6}" class="tick" text-anchor="middle">${fmt(t, vk)}</text>`;
      });
      const barH = Math.min(12, (rowH - 10) / series.length);
      labels.forEach((l, i) => {
        const y0 = i * rowH + (rowH - barH * series.length - 2 * (series.length - 1)) / 2;
        g += `<text x="${labelW - 8}" y="${i * rowH + rowH / 2 + 4}" class="label" text-anchor="end">${esc(String(l).length > 24 ? String(l).slice(0, 23) + "…" : l)}</text>`;
        series.forEach((s, k) => {
          const w = (Math.max(s.values[i], 0) / max) * plotW;
          g += `<path d="${barPath(labelW, y0 + k * (barH + 2), w, barH, true)}" fill="${SERIES[k]}"/>`;
        });
        if (series.length === 1) {
          const w = (Math.max(series[0].values[i], 0) / max) * plotW;
          g += `<text x="${labelW + w + 6}" y="${i * rowH + rowH / 2 + 4}" class="value">${fmt(series[0].values[i], vk)}</text>`;
        }
        g += `<rect x="0" y="${i * rowH}" width="${W}" height="${rowH}" class="hit" data-i="${i}"/>`;
      });
      svg.innerHTML = g;
    } else {
      const H = height;
      const left = 46, right = 10, top = 10, bottom = 26;
      const plotW = W - left - right, plotH = H - top - bottom;
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      svg.setAttribute("height", H);
      const y = (v) => top + plotH - (Math.max(v, 0) / max) * plotH;
      let g = "";
      ticks.forEach((t) => { g += `<line x1="${left}" x2="${W - right}" y1="${y(t)}" y2="${y(t)}" class="grid"/><text x="${left - 6}" y="${y(t) + 4}" class="tick" text-anchor="end">${fmt(t, vk)}</text>`; });
      const n = labels.length;
      const step = plotW / n;
      const every = Math.max(1, Math.ceil(n / Math.floor(plotW / 54)));
      labels.forEach((l, i) => {
        if (i % every === 0) g += `<text x="${left + step * i + step / 2}" y="${H - 8}" class="tick" text-anchor="middle">${esc(l)}</text>`;
      });
      g += `<line x1="${left}" x2="${W - right}" y1="${y(0)}" y2="${y(0)}" class="axis"/>`;
      if (kind === "line") {
        series.forEach((s, k) => {
          const pts = s.values.map((v, i) => `${left + step * i + step / 2},${y(v)}`);
          g += `<polyline points="${pts.join(" ")}" fill="none" stroke="${SERIES[k]}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
          const last = s.values.length - 1;   // mark the latest point
          g += `<circle cx="${left + step * last + step / 2}" cy="${y(s.values[last])}" r="4" fill="${SERIES[k]}" stroke="var(--surface)" stroke-width="2"/>`;
        });
        g += `<line class="crosshair" x1="0" x2="0" y1="${top}" y2="${top + plotH}" visibility="hidden"/>`;
        series.forEach((s, k) => { g += `<circle class="hover-dot" data-k="${k}" r="4" fill="${SERIES[k]}" stroke="var(--surface)" stroke-width="2" visibility="hidden"/>`; });
      } else {
        const gap = 2;
        const groupW = Math.min(step * 0.7, 18 * series.length + gap * (series.length - 1));
        const bw = (groupW - gap * (series.length - 1)) / series.length;
        labels.forEach((l, i) => {
          const x0 = left + step * i + (step - groupW) / 2;
          series.forEach((s, k) => {
            const top0 = y(s.values[i]);
            g += `<path d="${barPath(x0 + k * (bw + gap), top0, bw, y(0) - top0, false)}" fill="${SERIES[k]}"/>`;
          });
        });
      }
      labels.forEach((l, i) => { g += `<rect x="${left + step * i}" y="${top}" width="${step}" height="${plotH}" class="hit" data-i="${i}"/>`; });
      svg.innerHTML = g;
      if (kind === "line") {
        const cross = svg.querySelector(".crosshair");
        const dots = svg.querySelectorAll(".hover-dot");
        svg.querySelectorAll(".hit").forEach((h) => {
          h.addEventListener("mouseenter", () => {
            const i = Number(h.dataset.i);
            const cx = left + step * i + step / 2;
            cross.setAttribute("x1", cx); cross.setAttribute("x2", cx); cross.setAttribute("visibility", "visible");
            dots.forEach((d) => { d.setAttribute("cx", cx); d.setAttribute("cy", y(series[d.dataset.k].values[i])); d.setAttribute("visibility", "visible"); });
          });
        });
        svg.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); dots.forEach((d) => d.setAttribute("visibility", "hidden")); });
      }
    }
    svg.setAttribute("width", "100%");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", spec.title || "Chart");
    svg.querySelectorAll(".hit").forEach((h) => {
      h.addEventListener("mousemove", (e) => showTip(tipHtml(Number(h.dataset.i)), e.clientX, e.clientY));
      h.addEventListener("mouseleave", hideTip);
    });
    body.replaceChildren(svg);
  }
  draw();
  if (window.ResizeObserver) {
    let last = body.clientWidth;
    new ResizeObserver(() => { if (Math.abs(body.clientWidth - last) > 8) { last = body.clientWidth; draw(); } }).observe(body);
  }
  return el;
}
