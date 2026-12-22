// Counter screens (TB4): the hub page, the customer display (fed by the POS in this browser) and the
// order-ready board (fed by the kitchen).
import { api, boot, card, connectLive, esc, formHtml, money, readForm, showError, t as tr, toast } from "./core.js";

const page = document.body.dataset.page;
const ROLES = { screens: ["owner", "manager", "cashier"], display: ["owner", "manager", "cashier"],
  "ready-board": ["owner", "manager", "cashier", "waiter", "chef"] };
const { user, content, branch } = await boot({ roles: ROLES[page], needsBranch: true });
const SUPERVISOR = ["owner", "manager"].includes(user.role);

const displayChannel = (branchId) => `rms_display_${branchId}`;

function fullScreenButton() {
  const b = document.createElement("button");
  b.className = "scr-full";
  b.type = "button";
  b.title = tr("Full screen");
  b.textContent = "⛶";
  b.onclick = () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.());
  const exit = document.createElement("a");
  exit.className = "scr-exit";
  exit.href = "/app/screens/";
  exit.title = tr("Back to Counter screens");
  exit.textContent = "✕";
  document.body.append(b, exit);
}

// =============================================================== hub ==
async function hub() {
  const s = await api("/screens/settings/");
  const open = (path, name) => window.open(path, name, "popup,width=1280,height=800");
  const fields = [
    { name: "display_message", label: "Welcome message on the customer display", full: true },
    { name: "pay_qr_label", label: "Text under the payment QR", placeholder: "e.g. bKash merchant 01XXXXXXXXX", full: true },
    { name: "kiosk_enabled", label: "Self-order kiosk is on", type: "checkbox" },
    { name: "kiosk_eat_in", label: "Kiosk offers 'Eat here' as well as takeaway", type: "checkbox" },
  ];
  content.innerHTML = `
    <div class="grid grid-3 scr-cards">
      <div class="card"><div class="card-body"><div class="scr-ico">🖥️</div><h2>${esc(tr("Customer display"))}</h2>
        <p class="muted">${esc(tr("A second screen facing the customer at the counter: the items and total as you ring them up, and your payment QR."))}</p>
        <button class="btn btn-primary" data-open="display">${esc(tr("Open on this computer"))}</button>
        <p class="muted small">${esc(tr("Open it in the same browser as the POS and drag the window to the second screen."))}</p></div></div>
      <div class="card"><div class="card-body"><div class="scr-ico">🔔</div><h2>${esc(tr("Order-ready board"))}</h2>
        <p class="muted">${esc(tr("A TV for takeaway customers: order numbers move from Preparing to Ready as the kitchen marks them."))}</p>
        <button class="btn btn-primary" data-open="ready-board">${esc(tr("Open board"))}</button>
        <p class="muted small">${esc(tr("On a TV: sign in there with a staff account and open /app/ready-board/."))}</p></div></div>
      <div class="card"><div class="card-body"><div class="scr-ico">📱</div><h2>${esc(tr("Self-order kiosk"))}</h2>
        <p class="muted">${esc(tr("A tablet where customers order by themselves and pay at the counter. Paying sends the order to the kitchen."))}</p>
        <button class="btn btn-primary" data-open="kiosk" ${s.kiosk_enabled ? "" : "disabled"}>${esc(tr("Open kiosk"))}</button>
        <p class="muted small">${esc(s.kiosk_enabled ? tr("On the tablet: sign in with a cashier account and open /app/kiosk/.") : tr("Turn the kiosk on below first."))}</p></div></div>
    </div>
    ${card("Settings", `<form id="scr-form">${formHtml(fields, s)}
      <div class="field full"><label>${esc(tr("Payment QR picture (bKash / Nagad merchant QR)"))}</label>
        <div class="scr-qr-row">${s.pay_qr ? `<img src="${esc(s.pay_qr)}" alt="" class="scr-qr-thumb">` : `<span class="muted small">${esc(tr("None yet"))}</span>`}
          ${SUPERVISOR ? `<input type="file" id="pay-qr" accept="image/*">${s.pay_qr ? `<button type="button" class="btn btn-sm" id="rm-qr">${esc(tr("Remove"))}</button>` : ""}` : ""}</div>
        <small class="muted">${esc(tr("Shown on the customer display and the kiosk. Under 2 MB."))}</small></div></form>
      ${SUPERVISOR ? `<div class="row" style="justify-content:flex-end"><button class="btn btn-primary" id="save">${esc(tr("Save"))}</button></div>` : ""}`)}`;
  if (!SUPERVISOR) content.querySelectorAll("#scr-form input").forEach((el) => { el.disabled = true; });
  content.querySelectorAll("[data-open]").forEach((b) => { b.onclick = () => open(`/app/${b.dataset.open}/`, `rms_${b.dataset.open}`); });
  content.querySelector("#rm-qr")?.addEventListener("click", async () => {
    try { await api("/screens/settings/", { method: "PATCH", body: { remove_pay_qr: true } }); toast(tr("Saved."), "success"); hub(); } catch (e) { showError(e); }
  });
  content.querySelector("#save")?.addEventListener("click", async () => {
    try {
      const v = readForm(content.querySelector("#scr-form"), fields);
      const file = content.querySelector("#pay-qr").files[0];
      if (file) {
        const fd = new FormData();
        Object.entries(v).forEach(([k, x]) => fd.append(k, typeof x === "boolean" ? (x ? "true" : "false") : x));
        fd.append("pay_qr", file);
        await api("/screens/settings/", { method: "PATCH", body: fd });
      } else {
        await api("/screens/settings/", { method: "PATCH", body: v });
      }
      toast(tr("Saved."), "success");
      hub();
    } catch (e) { showError(e); }
  });
}

// =========================================================== display ==
async function display() {
  fullScreenButton();
  const s = await api("/screens/settings/");
  const name = user.restaurant?.name || "";
  const qr = s.pay_qr ? `<div class="cd-qr"><img src="${esc(s.pay_qr)}" alt=""><div>${esc(s.pay_qr_label || tr("Scan to pay"))}</div></div>` : "";
  let idleTimer;
  const show = (msg) => {
    clearTimeout(idleTimer);
    if (!msg || msg.type === "idle" || !msg.order || !msg.order.lines.length) {
      content.innerHTML = `<div class="cd cd-idle"><div class="cd-brand">${esc(name)}</div>
        <div class="cd-welcome">${esc(s.display_message || tr("Welcome!"))}</div><div class="muted">${esc(branch.name)}</div></div>`;
      return;
    }
    const o = msg.order;
    if (msg.type === "paid") {
      content.innerHTML = `<div class="cd cd-idle"><div class="cd-big">✅</div><div class="cd-welcome">${esc(tr("Thank you!"))}</div>
        ${Number(o.change) ? `<div class="cd-change">${esc(tr("Your change"))}: <b>${money(o.change)}</b></div>` : ""}
        ${o.number ? `<div class="muted">${esc(tr("Order"))} #${esc(o.number)}</div>` : ""}</div>`;
      idleTimer = setTimeout(() => show(null), 12000);
      return;
    }
    const row = (label, v, cls = "") => `<div class="cd-tot ${cls}"><span>${esc(tr(label))}</span><span>${v}</span></div>`;
    content.innerHTML = `<div class="cd cd-order">
      <section class="cd-lines"><h1>${o.number ? `${esc(tr("Order"))} #${esc(o.number)}` : esc(tr("Your order"))}</h1>
        <div class="cd-list">${o.lines.map((l) => `<div class="cd-line"><span class="q">${l.quantity}×</span>
          <span class="n">${esc(l.name)}${l.extra ? `<small>${esc(l.extra)}</small>` : ""}</span><span class="v">${money(l.total)}</span></div>`).join("")}</div></section>
      <aside class="cd-side"><div class="cd-brand small">${esc(name)}</div>
        <div class="cd-totals">
          ${o.subtotal !== undefined ? row("Subtotal", money(o.subtotal)) : ""}
          ${Number(o.discount) ? row("Discount", "−" + money(o.discount)) : ""}
          ${Number(o.service) ? row("Service charge", money(o.service)) : ""}
          ${Number(o.tax) ? row("VAT", money(o.tax)) : ""}
          ${Number(o.paid) ? row("Paid", money(o.paid)) : ""}
          ${row(Number(o.paid) ? "To pay" : "Total", money(o.due ?? o.total), "grand")}
          ${o.unsaved ? `<div class="muted small">${esc(tr("VAT and service charge are added when saved."))}</div>` : ""}
        </div>${qr}</aside></div>`;
  };
  show(null);
  const ch = new BroadcastChannel(displayChannel(branch.id));
  ch.onmessage = (e) => show(e.data);
  ch.postMessage({ type: "hello" }); // the POS answers with what is on it now
}

// ======================================================= ready board ==
async function board() {
  fullScreenButton();
  const canCollect = ["owner", "manager", "cashier", "waiter"].includes(user.role);
  let known = null;
  const chime = () => {
    try {
      const ctx = new AudioContext(); const o = ctx.createOscillator(); const g = ctx.createGain();
      o.connect(g); g.connect(ctx.destination); o.frequency.value = 880; g.gain.value = 0.15; o.start();
      o.frequency.setValueAtTime(1320, ctx.currentTime + 0.18); o.stop(ctx.currentTime + 0.4);
    } catch { /* no sound before the first tap */ }
  };
  const tile = (x, ready) => `<button type="button" class="rb-tile ${ready && known && !known.has(x.id) ? "new" : ""}" data-id="${x.id}" ${ready && canCollect ? "" : "disabled"}>
      <b>${esc(x.number)}</b>${x.name ? `<small>${esc(x.name)}</small>` : ""}</button>`;
  const draw = (data) => {
    const fresh = known && data.ready.some((x) => !known.has(x.id));
    content.innerHTML = `<div class="rb">
      <section class="rb-col"><h1>👨‍🍳 ${esc(tr("Preparing"))}</h1><div class="rb-grid">${data.preparing.map((x) => tile(x, false)).join("")}</div></section>
      <section class="rb-col ready"><h1>✅ ${esc(tr("Ready, please collect"))}</h1><div class="rb-grid">${data.ready.map((x) => tile(x, true)).join("")}</div></section>
      <footer class="rb-foot">${esc(user.restaurant?.name || "")} · ${esc(branch.name)}${canCollect ? ` · <span>${esc(tr("Tap a ready number when it is collected."))}</span>` : ""}</footer></div>`;
    known = new Set(data.ready.map((x) => x.id));
    if (fresh) chime();
    content.querySelectorAll(".rb-col.ready .rb-tile:not([disabled])").forEach((b) => {
      b.onclick = async () => {
        if (!b.classList.contains("confirm")) { b.classList.add("confirm"); b.querySelector("small")?.remove(); b.insertAdjacentHTML("beforeend", `<small>${esc(tr("Collected?"))}</small>`); setTimeout(() => load(), 4000); return; }
        try { draw(await api("/screens/ready-board/", { method: "POST", body: { order: Number(b.dataset.id) } })); } catch (e) { showError(e); }
      };
    });
  };
  const load = async () => draw(await api("/screens/ready-board/"));
  await load();
  let timer;
  connectLive(branch.id, (msg) => {
    if (!["kot.created", "kot.updated", "order.updated", "order.created"].includes(msg.event)) return;
    clearTimeout(timer);
    timer = setTimeout(() => load().catch(() => {}), 500);
  });
  setInterval(() => load().catch(() => {}), 30000);
}

const run = { screens: hub, display, "ready-board": board }[page];
run().catch(showError);
