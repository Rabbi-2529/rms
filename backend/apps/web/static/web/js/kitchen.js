// Kitchen display: live KOT board (New → Preparing → Ready).
import { api, apiAll, boot, connectLive, esc, printText, showError, toast } from "./core.js";

const { user, content, branch } = await boot({ roles: ["owner", "manager", "chef", "waiter"], needsBranch: true });
const KITCHEN = ["owner", "manager", "chef"].includes(user.role);

let kots = [];
let station = localStorage.getItem("rms_station") || "";
let soundOn = localStorage.getItem("rms_sound") !== "off";
const fresh = new Set();

content.innerHTML = `
  <div class="kds-head">
    <span class="live-dot" id="live"></span><strong>${esc(branch.name)}</strong>
    <select id="station" style="max-width:180px"><option value="">All stations</option></select>
    <div class="spacer"></div>
    <label class="small"><input type="checkbox" id="sound" ${soundOn ? "checked" : ""}> Sound</label>
    <span class="small" id="clock"></span>
  </div>
  <div class="kds">
    <div class="kds-col"><h3>New <span id="n-new">0</span></h3><div id="col-new"></div></div>
    <div class="kds-col"><h3>Preparing <span id="n-preparing">0</span></h3><div id="col-preparing"></div></div>
    <div class="kds-col"><h3>Ready to serve <span id="n-ready">0</span></h3><div id="col-ready"></div></div>
  </div>`;
const $ = (s) => content.querySelector(s);
$("#sound").onchange = (e) => { soundOn = e.target.checked; localStorage.setItem("rms_sound", soundOn ? "on" : "off"); };
$("#station").onchange = (e) => { station = e.target.value; localStorage.setItem("rms_station", station); render(); };

async function load() {
  kots = await apiAll("/kots/", { status__in: "new,preparing,ready" });
  render();
}

function minutesSince(iso) { return Math.floor((Date.now() - new Date(iso).getTime()) / 60000); }

function render() {
  const stations = [...new Set(kots.map((k) => k.station))].sort();
  const sel = $("#station");
  sel.innerHTML = `<option value="">All stations</option>${stations.map((s) => `<option ${s === station ? "selected" : ""}>${esc(s)}</option>`).join("")}`;
  const shown = kots.filter((k) => !station || k.station === station);
  for (const status of ["new", "preparing", "ready"]) {
    const list = shown.filter((k) => k.status === status).sort((a, b) => a.created_at.localeCompare(b.created_at));
    $(`#n-${status}`).textContent = list.length;
    $(`#col-${status}`).innerHTML = list.map(cardHtml).join("") || `<div class="muted small center" style="padding:20px">—</div>`;
  }
  content.querySelectorAll("[data-kot]").forEach((el) => {
    const k = kots.find((x) => x.id === Number(el.dataset.kot));
    el.querySelectorAll("[data-next]").forEach((b) => { b.onclick = () => move(k, b.dataset.next, b); });
    el.querySelector("[data-print]").onclick = async () => {
      try { printText((await api(`/kots/${k.id}/print/`, { method: "POST" })).text); } catch (e) { showError(e); }
    };
  });
  fresh.clear();
}

function cardHtml(k) {
  const age = minutesSince(k.created_at);
  const next = { new: ["preparing", "Start"], preparing: ["ready", "Ready"], ready: ["served", "Served"] }[k.status];
  const canMove = next[0] === "served" ? true : KITCHEN;
  return `<div class="kot ${k.status} ${fresh.has(k.id) ? "flash" : ""}" data-kot="${k.id}">
    <div class="kot-head"><span>${esc(k.table_name ? "Table " + k.table_name : k.order_type.replace("_", " "))} · #${esc(k.order_number)}</span>
      <span class="age ${age >= 15 && k.status !== "ready" ? "late" : ""}">${age} min</span></div>
    <div class="kot-body">
      <div class="muted small">${esc(k.number)} · ${esc(k.station)}</div>
      ${k.items.map((i) => `<div class="kot-item ${i.status === "void" ? "void" : ""}">
        <strong>${i.quantity} × ${esc(i.name)}</strong>
        ${i.modifiers.length ? `<div class="mods">+ ${i.modifiers.map(esc).join(", ")}</div>` : ""}
        ${i.notes ? `<div class="notes">${esc(i.notes)}</div>` : ""}</div>`).join("")}
    </div>
    <div class="kot-foot">
      ${canMove ? `<button class="btn ${k.status === "ready" ? "btn-success" : "btn-primary"}" data-next="${next[0]}">${next[1]}</button>` : ""}
      <button class="btn" data-print title="Print ticket">Print</button>
    </div></div>`;
}

async function move(k, status, btn) {
  btn.disabled = true;
  try {
    const updated = await api(`/kots/${k.id}/status/`, { method: "POST", body: { status } });
    upsert(updated);
  } catch (e) { showError(e); btn.disabled = false; }
}

function upsert(k) {
  const i = kots.findIndex((x) => x.id === k.id);
  const active = ["new", "preparing", "ready"].includes(k.status);
  if (i >= 0) { if (active) kots[i] = k; else kots.splice(i, 1); }
  else if (active) kots.push(k);
  render();
}

function beep() {
  if (!soundOn) return;
  try {
    const ctx = new AudioContext();
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.frequency.value = 880;
    o.connect(g); g.connect(ctx.destination);
    g.gain.setValueAtTime(0.2, ctx.currentTime);
    o.start(); o.stop(ctx.currentTime + 0.25);
  } catch { /* audio not allowed yet */ }
}

connectLive(branch.id, (msg) => {
  if (msg.event === "kot.created") {
    fresh.add(msg.data.id);
    upsert(msg.data);
    if (!station || msg.data.station === station) { beep(); toast(`New ticket ${msg.data.number} · ${msg.data.station}`); }
  } else if (msg.event === "kot.updated") {
    upsert(msg.data);
  }
}, (on) => { $("#live").classList.toggle("on", on); $("#live").title = on ? "Live" : "Reconnecting…"; });

setInterval(() => { $("#clock").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); render(); }, 30000);
setInterval(() => load().catch(() => {}), 120000);  // safety net if the socket drops
$("#clock").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
load().catch(showError);
