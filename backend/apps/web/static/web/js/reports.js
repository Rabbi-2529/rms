// Reports: one page for every report (period, branch, Excel, Print / PDF) and the email schedules page.
import {
  api, boot, card, confirmBox, dateOnly, download, dt, esc, formModal, modal, money, onActions, showError, tableHtml, toast,
} from "./core.js";
import { renderChart } from "./charts.js";

const page = document.body.dataset.page;   // "reports" (index), "report" (one report) or "reports-schedules"
const { user, content, branches } = await boot({
  roles: page === "reports-schedules" ? ["owner", "accountant"] : ["owner", "manager", "accountant", "hr"],
});
const reportUrl = (key) => `/app/reports/${key}/`;
if (!(user.modules || []).includes("reports")) {
  content.innerHTML = `<div class="card card-body notice warn">Reports are not part of your plan.</div>`;
  throw new Error("reports module missing");
}
const { reports, can_schedule: canSchedule } = await api("/reports/");
const BY_KEY = Object.fromEntries(reports.map((r) => [r.key, r]));
const BRANCH_STAFF = !!user.branch;

// ------------------------------------------------------------------ dates --
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
function presetRange(name) {
  const t = new Date(); t.setHours(0, 0, 0, 0);
  const monday = addDays(t, -((t.getDay() + 6) % 7));
  switch (name) {
    case "today": return [t, t];
    case "yesterday": return [addDays(t, -1), addDays(t, -1)];
    case "week": return [monday, t];
    case "last_week": return [addDays(monday, -7), addDays(monday, -1)];
    case "last_30": return [addDays(t, -29), t];
    case "last_month": { const s = new Date(t.getFullYear(), t.getMonth() - 1, 1); return [s, new Date(t.getFullYear(), t.getMonth(), 0)]; }
    case "year": return [new Date(t.getFullYear(), 0, 1), t];
    default: return [new Date(t.getFullYear(), t.getMonth(), 1), t];
  }
}
const PRESETS = [["today", "Today"], ["yesterday", "Yesterday"], ["week", "This week"], ["last_week", "Last week"],
  ["month", "This month"], ["last_month", "Last month"], ["last_30", "Last 30 days"], ["year", "This year"], ["custom", "Custom…"]];

// ------------------------------------------------------------------ format --
function fmt(v, kind) {
  if (v === null || v === undefined || v === "") return "—";
  switch (kind) {
    case "money": return money(v);
    case "percent": return `${Number(v).toFixed(1)}%`;
    case "int": return Number(v).toLocaleString();
    case "number": return Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 });
    case "date": return /^\d{4}-\d{2}-\d{2}/.test(String(v)) ? dateOnly(v) : esc(v);   // the totals row says "Total"
    default: return esc(v);
  }
}
const NUMERIC = new Set(["money", "percent", "int", "number"]);

function reportTable(t, plain) {
  if (!t.rows.length) return `<div class="empty">Nothing for this period.</div>`;
  const big = !plain && t.rows.length > 12;
  const th = t.columns.map((c) => `<th class="${NUMERIC.has(c.kind) ? "num" : ""}">${esc(c.label)}</th>`).join("");
  const td = (row, c) => {
    const v = row[c.key];
    const order = NUMERIC.has(c.kind) || c.kind === "date" ? ` data-order="${esc(v ?? "")}"` : "";
    return `<td class="${NUMERIC.has(c.kind) ? "num" : ""}${row.level === 1 && c.key === "line" ? " strong" : ""}"${order}>${fmt(v, c.kind)}</td>`;
  };
  const foot = t.totals ? `<tfoot><tr>${t.columns.map((c) => `<td class="${NUMERIC.has(c.kind) ? "num" : ""}">${t.totals[c.key] === undefined ? "" : fmt(t.totals[c.key], c.kind)}</td>`).join("")}</tr></tfoot>` : "";
  return `<div class="table-wrap"><table class="table report-table${big ? " dt" : ""}"${big ? ` data-search="1" data-page-length="25"` : ""}>
    <thead><tr>${th}</tr></thead><tbody>${t.rows.map((r) => `<tr class="${r.level === 1 ? "group-row" : ""}">${t.columns.map((c) => td(r, c)).join("")}</tr>`).join("")}</tbody>${foot}</table></div>
    ${t.note ? `<p class="muted small" style="margin:8px 0 0">${esc(t.note)}</p>` : ""}`;
}

function tile(s) {
  const ch = s.change === null || s.change === undefined ? ""
    : `<span class="delta ${s.change >= 0 ? "up" : "down"}" title="Compared with the previous period">${s.change >= 0 ? "▲" : "▼"} ${Math.abs(s.change).toFixed(1)}%</span>`;
  return `<div class="card stat"><div class="label">${esc(s.label)}</div><div class="value${s.kind === "text" ? " value-text" : ""}">${fmt(s.value, s.kind)}</div>
    <div class="hint">${ch} ${esc(s.hint || "")}</div></div>`;
}

// ================================================================ index page ==
const GROUP_NOTES = {
  Sales: "Bills, items, hours, staff, payments, discounts, VAT and dues",
  Purchases: "Goods received, suppliers, prices, orders, returns and what you owe",
  Inventory: "Stock value, food cost, wastage and what to reorder",
  Finance: "Profit & loss and where the money went",
  Customers: "Who comes back, ratings, coupons and loyalty points",
  HR: "Attendance, payroll and leave",
};

function indexPage() {
  const q = new URLSearchParams(location.search);
  const old = q.get("r");
  if (old && BY_KEY[old]) {   // old links: /app/reports/?r=key
    q.delete("r");
    location.replace(`${reportUrl(old)}${q.toString() ? "?" + q : ""}`);
    return;
  }
  if (!reports.length) { content.innerHTML = `<div class="card card-body empty">No reports for your role.</div>`; return; }
  const groups = [...new Set(reports.map((r) => r.group))];
  content.innerHTML = `<div class="toolbar"><span class="muted report-count">${reports.length} reports for your role · open one, pick the period and branch,
      then download it as Excel or print it as PDF.</span><span class="spacer"></span>
      <button class="btn" id="ai-week" hidden>✨ Weekly summary</button>
      ${canSchedule ? `<a class="btn" href="/app/reports/schedules/">Email schedules</a>` : ""}</div>
    <div class="report-index">${groups.map((g) => {
      const list = reports.filter((r) => r.group === g);
      return card(`${g} (${list.length})`, `<p class="muted small" style="margin:0 0 6px">${esc(GROUP_NOTES[g] || "")}</p><ul>${list
        .map((r) => `<li><a href="${reportUrl(r.key)}">${esc(r.title)}<small>${r.snapshot ? "as of now" : r.monthly ? "by month" : ""}</small></a></li>`).join("")}</ul>`);
    }).join("")}</div>`;
  if (["owner", "manager"].includes(user.role)) aiWeekly();
}

// Optional AI helper (TB6): a plain-language summary of the last 7 days, in English or Bangla.
async function aiWeekly() {
  const st = await api("/ai/status/").catch(() => ({ enabled: false }));
  const btn = content.querySelector("#ai-week");
  if (!st.enabled || !btn) return;
  btn.hidden = false;
  btn.onclick = () => formModal({
    title: "Weekly summary", intro: "Claude reads the last 7 days' numbers and writes a short summary. Check it against the reports.",
    fields: [{ name: "language", label: "Language", type: "select", options: [{ value: "en", label: "English" }, { value: "bn", label: "বাংলা" }] }],
    submit: "Write summary",
    onSubmit: async (d) => {
      const r = await api("/ai/weekly-summary/", { method: "POST", body: d });
      const b = document.createElement("div");
      b.innerHTML = `<p class="muted small">${esc(r.numbers.period)} · ${esc(String(r.numbers.orders))} orders · ${money(r.numbers.sales)}</p>
        <div class="ai-text">${esc(r.text).replace(/\n/g, "<br>")}</div>`;
      modal({ title: "Weekly summary", body: b, wide: true });
    },
  });
}

// ================================================================ report page ==
async function reportPage() {
  const key = location.pathname.split("/").filter(Boolean).pop();
  if (!BY_KEY[key]) {
    content.innerHTML = `<div class="card card-body notice warn">This report is not available for your role or plan. <a href="/app/reports/">All reports</a></div>`;
    return;
  }
  document.getElementById("page-title").textContent = BY_KEY[key].title;
  document.title = `${BY_KEY[key].title} · RMS`;
  const q = new URLSearchParams(location.search);
  const [df, dtTo] = presetRange("month");
  // values from the address bar are only kept when well-formed (they end up in the page)
  const ok = (v, re) => (v && re.test(v) ? v : "");
  const DAY = /^\d{4}-\d{2}-\d{2}$/;
  const qFrom = ok(q.get("from"), DAY), qTo = ok(q.get("to"), DAY);
  const state = {
    key,
    preset: qFrom ? "custom" : "month",
    from: qFrom || iso(df), to: qTo || iso(dtTo),
    month: ok(q.get("month"), /^\d{4}-\d{2}$/),   // empty: the report picks (payroll: the latest approved run)
    branch: ok(q.get("branch"), /^(all|\d+)$/) || "all",
  };
  content.innerHTML = `<div class="toolbar report-controls no-print">
      <span id="period-ctl"></span>
      ${BRANCH_STAFF ? `<span class="pill-filter">${esc(user.branch.name)}</span>`
        : `<select id="r-branch" style="max-width:190px" data-plain><option value="all">All branches</option>${branches.map((b) => `<option value="${b.id}">${esc(b.name)}</option>`).join("")}</select>`}
      <span class="spacer"></span>
      <button class="btn" id="r-xlsx">Excel</button><button class="btn" id="r-print">Print / PDF</button>
      ${canSchedule ? `<a class="btn btn-ghost" href="/app/reports/schedules/">Email schedules</a>` : ""}
    </div>
    <div id="r-out" class="print-area report-print"><div class="loading">Loading…</div></div>`;
  const $ = (s) => content.querySelector(s);
  if ($("#r-branch")) $("#r-branch").value = state.branch;
  let current = null;

  function periodControls() {
    const meta = BY_KEY[state.key];
    const box = $("#period-ctl");
    if (meta.snapshot) {
      box.innerHTML = `<span class="pill-filter" title="This report shows the position right now">As of now</span>`;
    } else if (meta.monthly) {
      box.innerHTML = `<input type="month" id="r-month" value="${esc(state.month)}" style="max-width:170px">`;
      $("#r-month").onchange = (e) => { state.month = e.target.value; load(); };
    } else {
      box.innerHTML = `<select id="r-preset" style="max-width:150px" data-plain>${PRESETS.map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}</select>
        <span id="r-custom" ${state.preset === "custom" ? "" : "hidden"}><input type="date" id="r-from" value="${esc(state.from)}" style="max-width:150px">
        <input type="date" id="r-to" value="${esc(state.to)}" style="max-width:150px"></span>`;
      $("#r-preset").value = state.preset;
      $("#r-preset").onchange = (e) => {
        state.preset = e.target.value;
        $("#r-custom").hidden = state.preset !== "custom";
        if (state.preset !== "custom") { const [a, b] = presetRange(state.preset); state.from = iso(a); state.to = iso(b); load(); }
      };
      const onDate = () => {
        const a = $("#r-from").value, b = $("#r-to").value;
        if (a && b && (a !== state.from || b !== state.to)) { state.from = a; state.to = b; load(); }
      };
      $("#r-from").onchange = onDate;
      $("#r-to").onchange = onDate;
    }
    if ($("#r-branch")) $("#r-branch").disabled = !!meta.whole_restaurant;
  }

  function query() {
    const meta = BY_KEY[state.key];
    const out = meta.snapshot ? {} : meta.monthly ? (state.month ? { month: state.month } : {}) : { from: state.from, to: state.to };
    if (!BRANCH_STAFF && !meta.whole_restaurant) out.branch = state.branch;
    return out;
  }

  async function load() {
    const qq = query();
    const qs = new URLSearchParams(qq).toString();
    history.replaceState(null, "", qs ? `?${qs}` : location.pathname);
    $("#r-out").innerHTML = `<div class="loading">Loading…</div>`;
    try {
      current = await api(`/reports/${state.key}/`, { query: qq });
      if (BY_KEY[state.key].monthly && $("#r-month")) $("#r-month").value = current.from.slice(0, 7);
      draw();
    } catch (e) {
      $("#r-out").innerHTML = `<div class="card card-body notice danger">${esc(e.message)}</div>`;
    }
  }

  function draw(plain = false) {
    const r = current;
    $("#r-out").innerHTML = `<div class="print-head"><strong>${esc(r.restaurant)}</strong> · ${esc(r.title)}<br>
        <span class="muted">${esc(r.branch_name)} · ${esc(r.period)} · printed ${new Date().toLocaleString()}</span></div>
      <p class="muted report-period">${esc(r.title)} · ${esc(r.branch_name)} · ${esc(r.period)}</p>
      <div class="grid grid-4 report-tiles">${r.summary.map(tile).join("")}</div>
      ${r.charts.length ? `<div class="grid grid-${r.charts.length > 1 ? 2 : 1} report-charts" style="margin-top:16px">${r.charts.map((_, i) => `<section class="card card-body" data-chart="${i}"></section>`).join("")}</div>` : ""}
      ${r.tables.map((t) => `<div style="margin-top:16px">${card(t.title, reportTable(t, plain))}</div>`).join("")}
      ${r.notes.length ? `<div class="report-notes muted small">${r.notes.map((n) => `<p>${esc(n)}</p>`).join("")}</div>` : ""}`;
    content.querySelectorAll("[data-chart]").forEach((el) => renderChart(el, r.charts[Number(el.dataset.chart)]));
  }

  if ($("#r-branch")) $("#r-branch").onchange = (e) => { state.branch = e.target.value; load(); };
  $("#r-xlsx").onclick = async () => {
    try { await download(`/reports/${state.key}/`, { ...query(), export: "xlsx" }, `${state.key}.xlsx`); } catch (e) { showError(e); }
  };
  $("#r-print").onclick = () => {
    if (!current) return;
    draw(true);   // every row, not the first page of the table
    const back = () => { window.removeEventListener("afterprint", back); draw(); };
    window.addEventListener("afterprint", back);
    setTimeout(() => window.print(), 50);
  };
  periodControls();
  await load();
}

// ================================================================ schedules ==
const FREQ = { daily: "Every day (yesterday's figures)", weekly: "Every week (last Monday–Sunday)", monthly: "Every month (last month)" };
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

async function schedulesPage() {
  content.innerHTML = `<div class="toolbar"><p class="muted" style="margin:0;max-width:760px">Reports emailed to you (and anyone you add) every day,
      week or month, with the Excel files attached. They go out when <code>manage.py send_report_emails</code> runs (hourly).</p>
      <span class="spacer"></span><a class="btn btn-ghost" href="/app/reports/">Back to reports</a><button class="btn btn-primary" id="add">+ Email schedule</button></div>
    <div id="list"><div class="loading">Loading…</div></div>`;
  const load = async () => {
    const rows = await api("/reports/schedules/");
    const box = content.querySelector("#list");
    const when = (s) => (s.frequency === "daily" ? `Daily at ${String(s.hour).padStart(2, "0")}:00`
      : s.frequency === "weekly" ? `${WEEKDAYS[s.weekday]}s at ${String(s.hour).padStart(2, "0")}:00`
        : `Day ${s.day_of_month} of each month at ${String(s.hour).padStart(2, "0")}:00`);
    box.innerHTML = card("", tableHtml([
      { label: "Name", render: (s) => `<strong>${esc(s.name)}</strong><div class="muted small">${s.reports.map((k) => esc(BY_KEY[k]?.title || k)).join(", ")}</div>` },
      { label: "When", render: (s) => `${when(s)}<div class="muted small">${esc(s.branch_name || "All branches")}</div>` },
      { label: "To", render: (s) => esc(s.recipients.split("\n").join(", ")) },
      { label: "Last sent", render: (s) => (s.last_sent_at ? dt(s.last_sent_at) : "—") + (s.last_error ? `<div class="small" style="color:var(--danger)">⚠ ${esc(s.last_error)}</div>` : "") },
      { label: "Status", render: (s) => (s.is_active ? `<span class="badge green">On</span>` : `<span class="badge">Off</span>`) },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="send">Send now</button> <button class="btn btn-sm" data-act="edit">Edit</button> <button class="btn btn-sm btn-ghost" data-act="del">Delete</button>` },
    ], rows, "No email schedules yet.", { plain: true }));
    onActions(box, rows, {
      send: async (s) => { await api(`/reports/schedules/${s.id}/send-now/`, { method: "POST" }); toast(`Sent to ${s.recipients.split("\n").length} address(es).`, "success"); load(); },
      edit: (s) => editSchedule(s, load),
      del: async (s) => { if (await confirmBox(`Delete the "${s.name}" email?`, { danger: true, ok: "Delete" })) { await api(`/reports/schedules/${s.id}/`, { method: "DELETE" }); load(); } },
    });
  };
  content.querySelector("#add").onclick = () => editSchedule(null, load);
  await load();
}

function editSchedule(s, done) {
  const fields = [
    { name: "name", label: "Name", required: true, placeholder: "e.g. Daily sales" },
    { name: "frequency", label: "How often", type: "select", options: Object.entries(FREQ).map(([value, label]) => ({ value, label })) },
    { name: "hour", label: "Send at", type: "select", options: Array.from({ length: 24 }, (_, h) => ({ value: h, label: `${String(h).padStart(2, "0")}:00` })) },
    { name: "weekday", label: "Day (weekly)", type: "select", options: WEEKDAYS.map((label, value) => ({ value, label })) },
    { name: "day_of_month", label: "Day of month (monthly)", type: "number", min: 1 },
    ...(BRANCH_STAFF ? [] : [{ name: "branch", label: "Branch", type: "select", nullable: true, options: [{ value: "", label: "All branches" }, ...branches.map((b) => ({ value: b.id, label: b.name }))] }]),
    { name: "reports", label: "Reports", type: "checkboxes", options: reports.map((r) => ({ value: r.key, label: r.title })) },
    { name: "recipients", label: "Send to (one email per line)", type: "textarea", rows: 3, required: true },
    { name: "language", label: "Language", type: "select", options: [{ value: "en", label: "English" }, { value: "bn", label: "বাংলা (Bangla)" }] },
    { name: "attach_excel", label: "Attach the Excel files", type: "checkbox", value: true },
    { name: "is_active", label: "On", type: "checkbox", value: true },
  ];
  const dlg = formModal({
    title: s ? `Edit ${s.name}` : "New email schedule", fields, wide: true,
    values: s || { frequency: "daily", hour: 8, weekday: 0, day_of_month: 1, reports: ["sales-summary"], recipients: user.email || "", language: user.language || "en" },
    onSubmit: async (d) => {
      d.hour = Number(d.hour); d.weekday = Number(d.weekday); d.day_of_month = Number(d.day_of_month || 1);
      await api(s ? `/reports/schedules/${s.id}/` : "/reports/schedules/", { method: s ? "PATCH" : "POST", body: d });
      toast("Email schedule saved.", "success");
      done();
    },
  });
  // show only the day field that fits the chosen frequency
  const freq = dlg.querySelector('[name="frequency"]');
  const sync = () => {
    dlg.querySelector('[name="weekday"]').closest(".field").hidden = freq.value !== "weekly";
    dlg.querySelector('[name="day_of_month"]').closest(".field").hidden = freq.value !== "monthly";
  };
  freq.addEventListener("change", sync);
  sync();
}

const PAGES = { reports: indexPage, report: reportPage, "reports-schedules": schedulesPage };
Promise.resolve(PAGES[page]()).catch(showError);
