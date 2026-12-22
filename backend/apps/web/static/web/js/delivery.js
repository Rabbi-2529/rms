// Deliveries: the dispatch board (owner, manager, cashier) and the rider's own page on the phone.
import { api, badge, boot, confirmBox, connectLive, dt, esc, formModal, modal, money, showError, t as tr, toast } from "./core.js";

const page = document.body.dataset.page;
const { user, content, branch } = await boot({
  roles: page === "rider" ? ["rider"] : ["owner", "manager", "cashier"], needsBranch: true,
});

const KITCHEN = { pending: ["Not sent to kitchen", "overdue"], cooking: ["Cooking", "pending"], ready: ["Food ready", "active"], empty: ["No items", "inactive"] };
const time = (v) => (v ? new Date(v).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");
const mins = (from, to = new Date()) => Math.max(0, Math.round((new Date(to) - new Date(from)) / 60000));
const mapLink = (addr) => `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(addr)}`;

function card(d, actions) {
  const k = KITCHEN[d.kitchen] || KITCHEN.empty;
  const due = Number(d.due_amount);
  return `<article class="dv-card ${d.status}" data-id="${d.id}">
    <header><strong>#${esc(d.number)}</strong>${d.online_code ? ` <span class="muted small">${esc(d.online_code)}</span>` : ""}
      <span class="muted small">${time(d.ordered_at)} · ${mins(d.ordered_at)} ${esc(tr("min"))}</span></header>
    <div class="dv-who"><b>${esc(d.customer_name || "—")}</b>
      ${d.customer_phone ? ` · <a href="tel:${esc(d.customer_phone)}">${esc(d.customer_phone)}</a>` : ""}</div>
    ${d.address ? `<div class="dv-addr">📍 <a href="${mapLink(d.address)}" target="_blank" rel="noopener">${esc(d.address)}</a></div>` : ""}
    <div class="dv-items">${d.items.map(esc).join(" · ")}</div>
    <div class="dv-meta">${d.status !== "delivered" ? badge(k[1], tr(k[0])) : ""}
      ${due > 0 && d.order_status === "open" ? `<span class="dv-cod">${esc(tr("Collect"))} ${money(due)}</span>` : d.status === "delivered" ? (Number(d.cod_amount) ? `<span class="muted small">${esc(tr("Collected"))} ${money(d.cod_amount)}</span>` : "") : `<span class="muted small">${esc(tr("Paid"))}</span>`}
      ${d.rider_name ? `<span class="small">🛵 ${esc(d.rider_name)}</span>` : ""}</div>
    ${d.note ? `<div class="dv-note">⚠️ ${esc(d.note)}</div>` : ""}
    <div class="dv-acts">${actions(d)}</div></article>`;
}

async function act(d, what) {
  if (what === "delivered") {
    const due = Number(d.due_amount);
    const msg = due > 0 && d.order_status === "open" ? tr("Delivered to {0}? You collected {1} in cash.", d.customer_name || "—", money(due))
      : tr("Delivered to {0}?", d.customer_name || "—");
    if (!(await confirmBox(msg, { ok: tr("Delivered") }))) return false;
  }
  if (what === "failed") {
    return new Promise((resolve) => formModal({
      title: tr("Could not deliver #{0}", d.number), submit: "Save",
      fields: [{ name: "reason", label: "What happened?", required: true, full: true, placeholder: "e.g. Customer not answering" }],
      onSubmit: async (v) => { await api(`/deliveries/${d.id}/failed/`, { method: "POST", body: v }); resolve(true); },
    }));
  }
  await api(`/deliveries/${d.id}/${what}/`, { method: "POST" });
  return true;
}

// ============================================================== rider ==
async function riderPage() {
  const [list, me] = await Promise.all([api("/deliveries/"), api("/deliveries/mine/")]);
  const active = list.filter((d) => ["assigned", "picked_up", "failed"].includes(d.status));
  const done = list.filter((d) => d.status === "delivered");
  content.innerHTML = `
    <div class="dv-cash"><span>${esc(tr("Cash with me"))}</span><strong>${money(me.cash_held)}</strong>
      <small>${esc(tr("Hand it in at the counter."))}</small></div>
    <h2 class="dv-h">${esc(tr("To deliver"))} <span class="muted">(${active.length})</span></h2>
    ${active.length ? active.map((d) => card(d, (x) => (x.status === "picked_up"
      ? `<button class="btn btn-success" data-do="delivered">✅ ${esc(tr("Delivered"))}</button><button class="btn" data-do="failed">${esc(tr("Could not deliver"))}</button>`
      : `<button class="btn btn-primary" data-do="picked-up">🛵 ${esc(tr("Picked up"))}</button>`))).join("")
      : `<div class="empty">${esc(tr("Nothing to deliver right now."))}</div>`}
    ${done.length ? `<h2 class="dv-h">${esc(tr("Delivered today"))} <span class="muted">(${done.length})</span></h2>${done.map((d) => card(d, () => "")).join("")}` : ""}`;
  wire(list, riderPage);
}

// ============================================================ dispatch ==
let riders = [];
async function boardPage() {
  const [list, rs] = await Promise.all([api("/deliveries/", { query: { board: 1 } }), api("/deliveries/riders/")]);
  riders = rs;
  const col = (key, title, items, actions) => `<section class="dv-col"><h2>${esc(tr(title))} <span class="count">${items.length}</span></h2>
    ${items.map((d) => card(d, actions)).join("") || `<div class="empty small">—</div>`}</section>`;
  const riderSelect = (d) => `<select data-rider="${d.id}" class="btn-sm"><option value="">${esc(tr("Choose rider…"))}</option>
    ${riders.map((r) => `<option value="${r.rider}" ${r.rider === d.rider ? "selected" : ""}>${esc(r.name)}${r.active ? ` (${r.active})` : ""}</option>`).join("")}</select>`;
  const by = (s) => list.filter((d) => s.includes(d.status));
  content.innerHTML = `
    <div class="toolbar"><p class="muted" style="margin:0">${esc(tr("Delivery orders of {0}. Assign a rider; the rider marks picked up and delivered on their phone.", branch.name))}</p>
      <div class="spacer"></div><a class="btn btn-sm" href="/app/reports/delivery-riders/">${esc(tr("Delivery report"))}</a></div>
    <div class="dv-layout">
      <div class="dv-board">
        ${col("waiting", "Waiting for a rider", by(["waiting", "failed"]), (d) => `${riderSelect(d)}${d.status === "failed" ? `<span class="muted small">${esc(tr("Not delivered"))}</span>` : ""}`)}
        ${col("assigned", "Rider assigned", by(["assigned"]), (d) => `${riderSelect(d)}<button class="btn btn-sm btn-primary" data-do="picked-up">${esc(tr("Picked up"))}</button>`)}
        ${col("road", "On the way", by(["picked_up"]), () => `<button class="btn btn-sm btn-success" data-do="delivered">${esc(tr("Delivered"))}</button><button class="btn btn-sm" data-do="failed">${esc(tr("Could not deliver"))}</button>`)}
        ${col("done", "Delivered (12 h)", by(["delivered"]), (d) => `<span class="muted small">${time(d.delivered_at)}${d.picked_up_at ? ` · ${mins(d.picked_up_at, d.delivered_at)} ${esc(tr("min"))} ${esc(tr("on the road"))}` : ""}</span>`)}
      </div>
      <aside class="card dv-riders"><div class="card-head"><h2>${esc(tr("Riders"))}</h2></div>
        ${riders.length ? `<table class="table"><thead><tr><th>${esc(tr("Rider"))}</th><th class="num">${esc(tr("Cash held"))}</th><th></th></tr></thead><tbody>
          ${riders.map((r, i) => `<tr><td><strong>${esc(r.name)}</strong><div class="muted small">${r.active} ${esc(tr("active"))} · ${r.delivered_today} ${esc(tr("today"))}</div></td>
            <td class="num">${money(r.cash_held)}</td>
            <td>${Number(r.cash_held) > 0 ? `<button class="btn btn-sm" data-settle="${i}">${esc(tr("Receive cash"))}</button>` : ""}</td></tr>`).join("")}</tbody></table>`
          : `<div class="empty small">${esc(tr("No riders yet. Add staff with the role 'Delivery rider' on Setup → Staff."))}</div>`}
        <div class="card-body"><button class="btn btn-sm" id="history">${esc(tr("Cash handed in"))}</button></div>
      </aside>
    </div>`;
  content.querySelectorAll("[data-rider]").forEach((sel) => {
    sel.onchange = async () => {
      try { await api(`/deliveries/${sel.dataset.rider}/assign/`, { method: "POST", body: { rider: sel.value ? Number(sel.value) : null } }); boardPage(); } catch (e) { showError(e); boardPage(); }
    };
  });
  content.querySelectorAll("[data-settle]").forEach((b) => {
    const r = riders[Number(b.dataset.settle)];
    b.onclick = () => formModal({
      title: tr("Cash from {0}", r.name), submit: "Receive",
      intro: esc(tr("{0} holds {1} from cash-on-delivery orders. It goes into your open shift's drawer.", r.name, money(r.cash_held))),
      fields: [{ name: "amount", label: "Amount handed in", type: "number", step: "0.01", min: 0.01, value: r.cash_held, required: true },
        { name: "note", label: "Note (optional)", full: true }],
      onSubmit: async (v) => { await api("/deliveries/settle/", { method: "POST", body: { rider: r.rider, ...v } }); toast(tr("Cash received."), "success"); boardPage(); },
    });
  });
  content.querySelector("#history").onclick = async () => {
    const rows = await api("/deliveries/settlements/");
    const body = document.createElement("div");
    body.innerHTML = rows.length ? `<table class="table"><thead><tr><th>${esc(tr("When"))}</th><th>${esc(tr("Rider"))}</th><th class="num">${esc(tr("Amount"))}</th><th>${esc(tr("Received by"))}</th></tr></thead><tbody>
      ${rows.map((s) => `<tr><td>${dt(s.created_at)}</td><td>${esc(s.rider_name)}</td><td class="num">${money(s.amount)}</td><td>${esc(s.received_by_name)}${s.note ? `<div class="muted small">${esc(s.note)}</div>` : ""}</td></tr>`).join("")}</tbody></table>`
      : `<div class="empty">${esc(tr("Nothing handed in yet."))}</div>`;
    modal({ title: tr("Cash handed in by riders"), body, wide: true, actions: [{ label: "Close" }] });
  };
  wire(list, boardPage);
}

function wire(list, reload) {
  content.querySelectorAll("[data-do]").forEach((b) => {
    b.onclick = async () => {
      const d = list.find((x) => String(x.id) === b.closest("[data-id]").dataset.id);
      b.disabled = true;
      try { if (await act(d, b.dataset.do)) await reload(); } catch (e) { showError(e); } finally { b.disabled = false; }
    };
  });
}

const show = page === "rider" ? riderPage : boardPage;
await show().catch(showError);
let timer;
connectLive(branch.id, (msg) => {
  if (!["delivery.updated", "order.created", "order.updated", "kot.updated"].includes(msg.event)) return;
  if (page === "rider" && msg.event === "delivery.updated" && msg.data.rider === user.id && msg.data.status === "assigned") {
    toast(tr("New delivery: #{0}", msg.data.number), "success");
  }
  clearTimeout(timer);
  timer = setTimeout(() => show().catch(() => {}), 400);
});
setInterval(() => show().catch(() => {}), 60000);
