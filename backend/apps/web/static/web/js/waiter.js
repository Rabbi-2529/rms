// Waiter requests: guests pressing "Call waiter" / "Bring the bill" on the table's QR page.
// Live (websocket, with a 20 s refresh as a fallback), oldest first, with how long each guest has waited.
import {
  api, apiAll, boot, connectLive, dt, esc, icon, showError, t as tr, tableHtml, toast, today,
} from "./core.js";

const { content, branch } = await boot({ roles: ["owner", "manager", "cashier", "waiter"], needsBranch: true });

const KIND = {
  waiter: { label: "Call waiter", emoji: "🙋", cls: "waiter" },
  bill: { label: "Bring the bill", emoji: "🧾", cls: "bill" },
};
const LATE_MIN = 5;   // a request older than this turns red

const state = { open: [], history: [], from: today(), to: today(), kind: "", settings: null };

content.innerHTML = `
<div class="wr">
  <div class="grid grid-4 wr-stats" id="stats"></div>
  <div class="wr-off" id="off" hidden></div>
  <section class="card">
    <div class="card-head"><h2>Waiting now</h2><span class="live-dot" id="live" title="Live updates"></span>
      <div class="actions"><div class="seg" id="kinds"><button data-k="" class="active">All</button><button data-k="waiter">Call waiter</button><button data-k="bill">Bring the bill</button></div></div></div>
    <div class="card-body"><div class="wr-grid" id="open"></div></div>
  </section>
  <section class="card">
    <div class="card-head"><h2>History</h2>
      <div class="actions"><input type="date" id="from" value="${state.from}" style="max-width:160px"><span class="muted">–</span><input type="date" id="to" value="${state.to}" style="max-width:160px"></div></div>
    <div id="history"></div>
  </section>
</div>`;
const $ = (s) => content.querySelector(s);

function minutes(iso, until = Date.now()) {
  return Math.max(0, Math.floor((new Date(until) - new Date(iso)) / 60000));
}
function waited(iso, until) {
  const m = minutes(iso, until);
  if (m < 1) return tr("just now");
  return m < 60 ? tr("{0} min", m) : tr("{0} h {1} min", Math.floor(m / 60), m % 60);
}

async function loadOpen() {
  state.open = (await apiAll("/table-calls/", { status: "open" })).sort((a, b) => a.created_at.localeCompare(b.created_at));
  window.dispatchEvent(new Event("rms:counts"));
  renderOpen();
  renderStats();
}

async function loadHistory() {
  state.history = await apiAll("/table-calls/", { from: state.from, to: state.to });
  renderHistory();
  renderStats();
}

function renderStats() {
  const day = state.history;
  const done = day.filter((c) => c.done_at);
  const avg = done.length ? done.reduce((s, c) => s + (new Date(c.done_at) - new Date(c.created_at)), 0) / done.length / 60000 : null;
  const stat = (label, value, hint, cls) => `<div class="card stat ${cls}"><div class="label">${esc(label)}</div><div class="value">${value}</div><div class="hint">${hint}</div></div>`;
  const oneDay = state.from === state.to;
  $("#stats").innerHTML = [
    stat("Waiting now", state.open.length, state.open.some((c) => minutes(c.created_at) >= LATE_MIN) ? `<span class="wr-late-txt">${esc(tr("Someone is waiting long"))}</span>` : esc(tr("All tables answered")), ""),
    stat("Call waiter", day.filter((c) => c.kind === "waiter").length, esc(tr(oneDay ? "In this day" : "In this period")), ""),
    stat("Bring the bill", day.filter((c) => c.kind === "bill").length, esc(tr(oneDay ? "In this day" : "In this period")), ""),
    stat("Average answer time", avg === null ? "—" : esc(tr("{0} min", avg < 1 ? "<1" : Math.round(avg))), esc(tr("From request to done")), ""),
  ].join("");
}

function renderOpen() {
  const list = state.open.filter((c) => !state.kind || c.kind === state.kind);
  const box = $("#open");
  if (!list.length) {
    box.innerHTML = `<div class="empty wr-empty">${icon("check")}<strong>${esc(tr("No one is waiting"))}</strong>
      <span>${esc(tr("New requests from the tables appear here at once, with a sound."))}</span></div>`;
    return;
  }
  box.innerHTML = list.map((c) => {
    const k = KIND[c.kind] || KIND.waiter;
    const late = minutes(c.created_at) >= LATE_MIN;
    return `<div class="wr-card ${k.cls} ${late ? "late" : ""}" data-id="${c.id}">
      <div class="wr-top"><span class="wr-emoji" aria-hidden="true">${k.emoji}</span>
        <div class="wr-table"><strong>${esc(tr("Table {0}", c.table_name))}</strong>${c.area_name ? `<small>${esc(c.area_name)}</small>` : ""}</div>
        <span class="wr-time" data-since="${esc(c.created_at)}">⏱ ${waited(c.created_at)}</span></div>
      <div class="wr-kind">${esc(tr(k.label))}</div>
      <div class="wr-foot"><span class="muted small">${dt(c.created_at)}</span>
        <button class="btn btn-sm btn-success" data-done="${c.id}">${icon("check")}<span>${esc(tr("Done"))}</span></button></div>
    </div>`;
  }).join("");
  box.querySelectorAll("[data-done]").forEach((b) => {
    b.onclick = async () => {
      b.disabled = true;
      try {
        await api(`/table-calls/${b.dataset.done}/done/`, { method: "POST", body: {} });
        state.open = state.open.filter((c) => String(c.id) !== b.dataset.done);
        window.dispatchEvent(new Event("rms:counts"));
        renderOpen();
        loadHistory().catch(() => {});
      } catch (e) { b.disabled = false; showError(e); }
    };
  });
}

function renderHistory() {
  const rows = state.history;
  $("#history").innerHTML = tableHtml([
    { label: "Table", render: (c) => `<strong>${esc(c.table_name)}</strong>${c.area_name ? ` <span class="muted small">${esc(c.area_name)}</span>` : ""}` },
    { label: "Request", render: (c) => `${(KIND[c.kind] || KIND.waiter).emoji} ${esc(tr((KIND[c.kind] || KIND.waiter).label))}` },
    { label: "Asked at", render: (c) => dt(c.created_at), sort: (c) => c.created_at },
    { label: "Answered", render: (c) => (c.done_at ? dt(c.done_at) : `<span class="badge orange">${esc(tr("Waiting"))}</span>`), sort: (c) => c.done_at || "" },
    { label: "Took", cls: "num", render: (c) => (c.done_at ? waited(c.created_at, c.done_at) : "—"),
      sort: (c) => (c.done_at ? new Date(c.done_at) - new Date(c.created_at) : -1) },
    { label: "By", render: (c) => esc(c.done_by_name || "—") },
  ], rows, "No requests in this period.");
}

// waiting timers tick every 30 s without a reload
setInterval(() => {
  content.querySelectorAll("[data-since]").forEach((el) => {
    el.textContent = `⏱ ${waited(el.dataset.since)}`;
    el.closest(".wr-card")?.classList.toggle("late", minutes(el.dataset.since) >= LATE_MIN);
  });
}, 30000);

$("#kinds").querySelectorAll("button").forEach((b) => {
  b.onclick = () => {
    state.kind = b.dataset.k;
    $("#kinds").querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
    renderOpen();
  };
});
["#from", "#to"].forEach((s) => {
  $(s).onchange = () => {
    state.from = $("#from").value || today();
    state.to = $("#to").value || state.from;
    loadHistory().catch(showError);
  };
});

function beep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [0, 0.22].forEach((at) => {
      const o = ctx.createOscillator();
      const g = ctx.createGain();
      o.frequency.value = 880;
      g.gain.setValueAtTime(0.15, ctx.currentTime + at);
      g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + at + 0.18);
      o.connect(g).connect(ctx.destination);
      o.start(ctx.currentTime + at);
      o.stop(ctx.currentTime + at + 0.2);
    });
  } catch { /* no sound */ }
}

// Guests can only call when "Waiter calls" is on in POS setup: say so instead of an empty page forever.
async function checkSetting() {
  try {
    const s = await api("/pos-settings/");
    const off = s && (s.qr_waiter_calls === false || s.qr_mode === "off");
    $("#off").hidden = !off;
    $("#off").innerHTML = off ? `${esc(tr("Guests cannot call a waiter now: it is turned off in POS setup."))} <a href="/app/pos-setup/">${esc(tr("Open POS setup"))}</a>` : "";
  } catch { /* setting not readable for this role */ }
}

connectLive(branch.id, (msg) => {
  if (msg.event !== "table.call") return;
  if (msg.data.status === "open") {
    beep();
    toast(tr("Table {0}: {1}", msg.data.table_name, tr((KIND[msg.data.kind] || KIND.waiter).label)), "success");
  }
  loadOpen().catch(() => {});
  loadHistory().catch(() => {});
}, (on) => { $("#live").classList.toggle("on", on); });
setInterval(() => { loadOpen().catch(() => {}); }, 20000);

await Promise.all([loadOpen(), loadHistory(), checkSetting()]).catch(showError);
