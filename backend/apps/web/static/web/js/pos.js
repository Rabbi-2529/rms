// POS: tables / open orders, menu, current order, kitchen tickets, payments, shift.
import {
  api, apiAll, badge, boot, connectLive, dt, esc, formModal, icon, modal, money, printText, reasonField, reasons, showError, t as tr, toast,
} from "./core.js";
import { refundDialog } from "./refundui.js";
import { tagIcons } from "./tags.js";

const { user, content, branch } = await boot({ roles: ["owner", "manager", "cashier", "waiter"], needsBranch: true });
const CASH = ["owner", "manager", "cashier"].includes(user.role);
const SUPERVISOR = ["owner", "manager"].includes(user.role);
const CRM = CASH && (user.modules || []).includes("crm");

// Customer display (Counter screens): a window of this browser on the second screen follows the order here.
const display = "BroadcastChannel" in window ? new BroadcastChannel(`rms_display_${branch.id}`) : null;
let displayPaid = null; // what the display shows after a payment closes the order
function displayState() {
  const o = state.order;
  const lines = [];
  (o?.items || []).filter((i) => i.kitchen_status !== "void").forEach((i) => lines.push({
    name: i.name + (i.variant_name ? ` (${i.variant_name})` : ""), quantity: i.quantity, total: i.line_total,
    extra: i.modifiers.map((m) => m.name).join(", "),
  }));
  state.pending.forEach((l) => lines.push({
    name: l.item.name + (l.variant ? ` (${l.variant.name})` : ""), quantity: l.quantity, total: l.unit * l.quantity,
    extra: l.mods.map((m) => m.name).join(", "),
  }));
  const pendingTotal = state.pending.reduce((s, l) => s + l.unit * l.quantity, 0);
  if (!lines.length) return { type: "idle" };
  if (!o) return { type: "order", order: { lines, total: pendingTotal, unsaved: true } };
  return { type: "order", order: {
    number: o.number, lines, subtotal: Number(o.subtotal) + pendingTotal, unsaved: pendingTotal > 0,
    discount: Number(o.discount_amount || 0), service: o.service_charge_amount, tax: o.tax_amount,
    paid: o.paid_amount, total: Number(o.total) + pendingTotal, due: Number(o.due_amount) + pendingTotal,
  } };
}
function feedDisplay() {
  if (!display) return;
  if (displayPaid && state.order?.id === displayPaid.id) return display.postMessage(displayPaid.msg);
  displayPaid = null;
  display.postMessage(displayState());
}
if (display) display.onmessage = (e) => { if (e.data?.type === "hello") feedDisplay(); };

const state = {
  mode: "dine_in",           // dine_in | takeaway | delivery
  menu: [], tables: [], openOrders: [], settings: null, shift: null,
  category: null, search: "",
  table: null,               // selected table (dine-in)
  order: null,               // order from the server
  pending: [],               // lines not saved yet
  draft: { customer_name: "", customer_phone: "", delivery_address: "", guests: 1, notes: "" },
  guest: { orders: [], calls: [], web: [] }, // table QR orders, "call waiter" / "bill" requests, online orders
};

content.innerHTML = `
<div class="pos">
  <section class="pos-panel pos-left">
    <div class="panel-head">
      <div class="seg seg-lg" id="modes">
        <button data-mode="dine_in" class="active">${icon("chair")}<span>Dine-in</span></button><button data-mode="takeaway">${icon("bag")}<span>Takeaway</span></button><button data-mode="delivery">${icon("truck")}<span>Delivery</span></button>
      </div>
      <button type="button" class="btn btn-sm guests-btn" id="guests" hidden></button>
      ${CASH && display ? `<button type="button" class="btn btn-sm btn-ghost" id="cust-display" title="Open the customer display"><span aria-hidden="true">🖥️</span></button>` : ""}
    </div>
    <div class="panel-body" id="left"></div>
  </section>
  <section class="pos-panel pos-menu">
    <div class="panel-head menu-head">
      <div class="menu-tools">
        <label class="pos-search">${icon("search")}<input id="search" type="search" placeholder="Search menu or code…" autocomplete="off"><kbd class="key-hint">F2</kbd></label>
        <div class="seg view-seg" id="view" role="group" aria-label="Menu view">
          <button type="button" data-view="grid" title="Pictures and names">${icon("grid")}</button><button type="button" data-view="list" title="Names only (no pictures)">${icon("list")}</button>
        </div>
        <button type="button" class="btn btn-sm keys-btn" id="keys" title="Keyboard shortcuts (?)"><span aria-hidden="true">⌨</span></button>
      </div>
      <div class="cat-bar" id="cats"></div>
    </div>
    <div class="panel-body"><div class="item-grid" id="items"></div></div>
  </section>
  <section class="pos-panel pos-bill">
    <div class="panel-head bill-head" id="order-head"></div>
    <div class="panel-body"><div class="cart-lines" id="cart"></div></div>
    <div class="totals" id="totals"></div>
    <div class="pos-actions" id="actions"></div>
    ${CASH ? `<div class="shift-bar" id="shift"></div>` : ""}
  </section>
</div>`;
// The POS needs the whole width: the sidebar slides in from ☰ and closes on the next tap.
document.querySelector(".main")?.addEventListener("click", (e) => {
  if (!e.target.closest("#menu-toggle")) document.body.classList.remove("nav-open");
});
const HUES = [217, 152, 28, 340, 262, 188, 8, 96];
const hueOf = (catId) => HUES[Math.max(0, state.menu.findIndex((c) => c.id === catId)) % HUES.length];
const initials = (name) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
const priceRange = (vs) => {
  const p = vs.map((v) => Number(v.price));
  const lo = Math.min(...p), hi = Math.max(...p);
  return lo === hi ? money(lo) : `${money(lo)} <small>–</small> ${money(hi)}`;
};
// veg / non-veg mark in the tile corner (only when the item is tagged)
function diet(i) {
  const tags = i.tags || [];
  if (tags.includes("veg") || tags.includes("vegan")) return `<span class="diet veg" title="${esc(tr("Vegetarian"))}"></span>`;
  if (tags.some((x) => ["seafood", "egg"].includes(x))) return `<span class="diet nonveg" title="${esc(tr("Non-vegetarian"))}"></span>`;
  return "";
}
// keys shown on the order buttons (see the keyboard section at the end)
const KEY_OF = { kot: "F8", save: "F7", pay: "F9", close: "F9", receipt: "F10" };
const VIEW_KEY = "rms_pos_view";
state.view = localStorage.getItem(VIEW_KEY) === "list" ? "list" : "grid";
content.querySelector("#view").querySelectorAll("[data-view]").forEach((b) => {
  b.onclick = () => { state.view = b.dataset.view; localStorage.setItem(VIEW_KEY, state.view); renderMenu(); };
});
function since(iso) {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${m % 60}m`;
}
// how many of each menu item are on the current bill (shown on the menu tiles)
function inOrder() {
  const n = {};
  (state.order?.items || []).forEach((i) => { if (i.kitchen_status !== "void") n[i.menu_item] = (n[i.menu_item] || 0) + i.quantity; });
  state.pending.forEach((l) => { n[l.item.id] = (n[l.item.id] || 0) + l.quantity; });
  return n;
}

const $ = (sel) => content.querySelector(sel);
$("#cust-display")?.addEventListener("click", () => window.open("/app/display/", "rms_display", "popup,width=1280,height=800"));

// ------------------------------------------------------------- Loading --
async function loadAll() {
  const [menu, tables, orders, settings, shift, methods] = await Promise.all([
    api("/menu/pos/"),
    apiAll("/tables/", { is_active: true }),
    apiAll("/orders/", { status: "open" }),
    api("/pos-settings/"),
    CASH ? api("/shifts/current/") : null,
    CASH ? api("/payment-methods/", { query: { is_active: true } }) : [],
  ]);
  state.methods = methods || [];
  state.menu = menu.categories;
  state.tables = tables;
  state.openOrders = orders;
  state.settings = settings;
  state.shift = shift?.shift || null;
  if (!state.category && state.menu.length) state.category = "all";
  renderAll();
}

async function refreshLists() {
  const [tables, orders] = await Promise.all([apiAll("/tables/", { is_active: true }), apiAll("/orders/", { status: "open" })]);
  state.tables = tables;
  state.openOrders = orders;
  renderLeft();
}

// Live events can trigger a reload while a change is on its way; a reload that started
// before (or during) a change must not overwrite the newer result.
let orderSeq = 0;
async function mutate(path, opts) {
  orderSeq++;
  try { return await api(path, opts); } finally { orderSeq++; }
}

async function reloadOrder() {
  if (!state.order) return;
  const seq = ++orderSeq;
  const fresh = await api(`/orders/${state.order.id}/`);
  if (seq !== orderSeq || fresh.id !== state.order?.id) return;
  state.order = fresh;
  if (state.order.status !== "open") {
    toast(`Order #${state.order.number} is ${state.order.status}.`);
  }
  renderOrder();
}

function renderAll() { renderLeft(); renderMenu(); renderOrder(); renderShift(); renderGuests(); }

// ------------------------------------------------- Guests (QR codes) --
const CALL_LABEL = { waiter: "Call waiter", bill: "Bring the bill" };

function guestFlags(tableId) {
  const o = state.guest.orders.filter((g) => g.table === tableId).length;
  const c = state.guest.calls.filter((g) => g.table === tableId).map((g) => tr(CALL_LABEL[g.kind]));
  return [o ? tr("New guest order") : "", ...c].filter(Boolean).join(" · ");
}

async function loadGuests() {
  const [orders, calls, web] = await Promise.all([
    apiAll("/guest-orders/", { status: "pending" }), apiAll("/table-calls/", { status: "open" }),
    apiAll("/web-orders/", { status: "pending" }).catch(() => []),
  ]);
  state.guest = { orders, calls, web };
  renderGuests();
  if (state.mode === "dine_in") renderLeft();
}

function renderGuests() {
  const btn = $("#guests");
  const n = state.guest.orders.length + state.guest.calls.length + state.guest.web.length;
  btn.hidden = !n;
  btn.classList.toggle("ringing", n > 0);
  btn.innerHTML = `🔔 ${esc(tr("Guests"))} <span class="count">${n}</span>`;
}

function beep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.frequency.value = 880;
    g.gain.setValueAtTime(0.15, ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.5);
    o.connect(g).connect(ctx.destination);
    o.start();
    o.stop(ctx.currentTime + 0.5);
  } catch { /* no sound */ }
}

$("#guests").onclick = () => guestsDialog();

function guestsDialog() {
  const body = document.createElement("div");
  const draw = () => {
    const { orders, calls, web } = state.guest;
    body.innerHTML = `${web.length ? `<h3 class="sub-title">${esc(tr("Online orders"))}</h3>
      ${web.map((w, i) => `<div class="guest-row order"><div>
          <strong>${esc(w.code)} · ${esc(tr(w.order_type === "delivery" ? "Delivery" : "Takeaway"))}</strong>
          <span>· ${esc(w.customer_name)} · <a href="tel:${esc(w.customer_phone)}">${esc(w.customer_phone)}</a></span>
          <small class="muted">${dt(w.created_at)}</small>
          ${w.delivery_address ? `<div class="small">📍 ${esc(w.delivery_address)}${w.zone_name ? ` <span class="muted">(${esc(w.zone_name)})</span>` : ""}</div>` : ""}
          <ul>${w.items.map((l) => `<li>${l.quantity} × ${esc(l.name)}${l.extras?.length ? ` <span class="muted">+ ${esc(l.extras.join(", "))}</span>` : ""}
            ${l.notes ? `<em>“${esc(l.notes)}”</em>` : ""}</li>`).join("")}</ul>
          ${w.note ? `<div class="muted small">${esc(tr("Note"))}: ${esc(w.note)}</div>` : ""}
          <div class="small"><strong>${money(w.total)}</strong> ${w.payment_status === "paid" ? badge("paid", tr("Paid online"))
            : `<span class="muted">${esc(tr(w.order_type === "delivery" ? "Cash on delivery" : "Pay at pickup"))}</span>`}</div>
        </div>
        <div class="guest-acts"><button class="btn btn-sm btn-success" data-waccept="${i}">${esc(tr("Accept & send to kitchen"))}</button>
          <button class="btn btn-sm btn-danger" data-wreject="${i}">${esc(tr("Reject"))}</button></div></div>`).join("")}` : ""}
      ${calls.length ? `<h3 class="sub-title">${esc(tr("Requests"))}</h3>
      ${calls.map((c, i) => `<div class="guest-row"><div><strong>${esc(tr("Table"))} ${esc(c.table_name)}</strong>
        <span>${esc(tr(CALL_LABEL[c.kind]))}</span><small class="muted">${dt(c.created_at)}</small></div>
        <button class="btn btn-sm btn-primary" data-done="${i}">${esc(tr("Done"))}</button></div>`).join("")}` : ""}
      ${orders.length ? `<h3 class="sub-title">${esc(tr("Orders from tables"))}</h3>
      ${orders.map((g, i) => `<div class="guest-row order"><div>
          <strong>${esc(tr("Table"))} ${esc(g.table_name)}</strong>${g.guest_name ? ` <span>· ${esc(g.guest_name)}</span>` : ""}
          <small class="muted">${dt(g.created_at)}</small>
          <ul>${g.items.map((l) => `<li>${l.quantity} × ${esc(l.name)}${l.extras?.length ? ` <span class="muted">+ ${esc(l.extras.join(", "))}</span>` : ""}
            ${l.notes ? `<em>“${esc(l.notes)}”</em>` : ""}</li>`).join("")}</ul>
          ${g.note ? `<div class="muted small">${esc(tr("Note"))}: ${esc(g.note)}</div>` : ""}
          <div class="small"><strong>${money(g.estimated_total)}</strong> <span class="muted">${esc(tr("before VAT and service charge"))}</span></div>
        </div>
        <div class="guest-acts"><button class="btn btn-sm btn-success" data-accept="${i}">${esc(tr("Accept & send to kitchen"))}</button>
          <button class="btn btn-sm btn-danger" data-reject="${i}">${esc(tr("Reject"))}</button></div></div>`).join("")}` : ""}
      ${!orders.length && !calls.length && !web.length ? `<div class="empty">${esc(tr("Nothing waiting."))}</div>` : ""}`;
    const act = (fn) => async (ev) => {
      ev.target.disabled = true;
      try { await fn(); await loadGuests(); await refreshLists(); draw(); } catch (e) { showError(e); ev.target.disabled = false; }
    };
    body.querySelectorAll("[data-done]").forEach((b) => {
      const c = state.guest.calls[Number(b.dataset.done)];
      b.onclick = act(() => api(`/table-calls/${c.id}/done/`, { method: "POST" }));
    });
    body.querySelectorAll("[data-accept]").forEach((b) => {
      const g = state.guest.orders[Number(b.dataset.accept)];
      b.onclick = act(async () => {
        const out = await api(`/guest-orders/${g.id}/accept/`, { method: "POST" });
        toast(tr("Table {0}: sent to the kitchen.", g.table_name), "success");
        if (state.order?.id === out.order && !state.pending.length) await reloadOrder();
      });
    });
    body.querySelectorAll("[data-waccept]").forEach((b) => {
      const w = state.guest.web[Number(b.dataset.waccept)];
      b.onclick = act(async () => {
        await api(`/web-orders/${w.id}/accept/`, { method: "POST" });
        toast(tr("{0}: sent to the kitchen.", w.code), "success");
      });
    });
    body.querySelectorAll("[data-wreject]").forEach((b) => {
      const w = state.guest.web[Number(b.dataset.wreject)];
      b.onclick = () => formModal({
        title: tr("Reject online order {0}", w.code), submit: tr("Reject"),
        intro: w.payment_status === "paid" ? tr("It was paid online: give the money back from the payment gateway's panel, then mark it refunded on the Online store page.") : "",
        fields: [{ name: "reason", label: "Reason shown to the customer", full: true, placeholder: "e.g. We do not deliver that far" }],
        onSubmit: async (d) => { await api(`/web-orders/${w.id}/reject/`, { method: "POST", body: d }); await loadGuests(); draw(); },
      });
    });
    body.querySelectorAll("[data-reject]").forEach((b) => {
      const g = state.guest.orders[Number(b.dataset.reject)];
      b.onclick = () => formModal({
        title: tr("Reject the order from table {0}", g.table_name), submit: tr("Reject"),
        fields: [{ name: "reason", label: "Reason shown to the guest", full: true, placeholder: "e.g. Pizza is finished for today" }],
        onSubmit: async (d) => { await api(`/guest-orders/${g.id}/reject/`, { method: "POST", body: d }); await loadGuests(); draw(); },
      });
    });
  };
  draw();
  modal({ title: tr("Guests and online orders"), body, wide: true, actions: [{ label: "Close" }] });
}

// ---------------------------------------------------------------- Left --
$("#modes").onclick = (e) => {
  const b = e.target.closest("button[data-mode]");
  if (!b) return;
  if (state.pending.length && !confirm(tr("Discard the items not saved yet?"))) return;
  state.mode = b.dataset.mode;
  $("#modes").querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
  newOrder();
};

function renderLeft() {
  const left = $("#left");
  if (state.mode === "dine_in") {
    const byArea = {};
    state.tables.forEach((t) => { (byArea[t.area_name || "Tables"] ||= []).push(t); });
    if (!state.tables.length) {
      left.innerHTML = `<div class="empty">No tables yet.${SUPERVISOR ? ` <a href="/app/tables/">Add tables</a>` : ""}</div>`;
      return;
    }
    left.innerHTML = Object.entries(byArea).map(([area, list]) => `
      <div class="area-title">${esc(area)}</div>
      <div class="table-grid">${list.map((t) => {
        const total = t.open_orders.reduce((s, o) => s + Number(o.total), 0);
        const asks = guestFlags(t.id);
        const busy = t.open_orders.length > 0;
        const first = busy ? t.open_orders.reduce((a, o) => (o.created_at < a ? o.created_at : a), t.open_orders[0].created_at) : null;
        return `<div class="table-tile ${busy ? "occupied" : t.status} ${state.table?.id === t.id ? "selected" : ""} ${asks ? "asking" : ""}" data-table="${t.id}" tabindex="0" role="button">
          ${asks ? `<span class="tile-flag" title="${esc(asks)}">🔔</span>` : ""}
          <span class="t-name">${esc(t.name)}</span>
          ${busy ? `<span class="t-amt">${money(total)}</span><span class="t-meta">${first ? `⏱ ${since(first)}` : ""}${t.open_orders.length > 1 ? ` · ${t.open_orders.length} bills` : ""}</span>`
            : `<span class="t-meta">${icon("chair")}${t.capacity}</span>`}</div>`;
      }).join("")}</div>`).join("") + `<div class="t-legend"><span><i class="free"></i>Vacant</span><span><i class="occupied"></i>Occupied</span><span><i class="reserved"></i>Reserved</span></div>`;
    left.querySelectorAll("[data-table]").forEach((el) => { el.onclick = () => pickTable(Number(el.dataset.table)); });
  } else {
    const list = state.openOrders.filter((o) => o.order_type === state.mode);
    left.innerHTML = `<button class="btn btn-primary btn-block btn-lg" id="new-order" style="margin-bottom:12px">+ New ${state.mode === "delivery" ? "delivery" : "takeaway"}</button>
      ${list.length ? list.map((o) => `<div class="order-list-item ${state.order?.id === o.id ? "selected" : ""}" data-order="${o.id}" tabindex="0" role="button">
        <span class="o-token">#${esc(o.number)}</span>
        <div class="o-who"><strong>${esc(o.customer_name || o.customer_phone || "Walk-in")}</strong><div class="muted small">${o.created_at ? `⏱ ${since(o.created_at)}` : ""}</div></div>
        <div class="right"><strong>${money(o.total)}</strong><div>${badge(o.payment_status)}</div></div></div>`).join("")
        : `<div class="empty">No open ${state.mode} orders.</div>`}`;
    left.querySelector("#new-order").onclick = () => {
      if (state.pending.length && !confirm(tr("Discard the items not saved yet?"))) return;
      newOrder();
    };
    left.querySelectorAll("[data-order]").forEach((el) => { el.onclick = () => openOrder(Number(el.dataset.order)); });
  }
}

async function pickTable(id) {
  if (state.pending.length && !confirm(tr("Discard the items not saved yet?"))) return;
  const t = state.tables.find((x) => x.id === id);
  state.table = t;
  state.pending = [];
  if (t.open_orders.length === 1) return openOrder(t.open_orders[0].id);
  if (t.open_orders.length > 1) {
    const dlg = modal({
      title: `Table ${t.name} has ${t.open_orders.length} orders`,
      body: `<div class="choice-list">${t.open_orders.map((o) => `<button class="choice" data-o="${o.id}">#${esc(o.number)} · ${money(o.total)}</button>`).join("")}
        <button class="choice" data-o="new">+ New order on this table</button></div>`,
    });
    dlg.querySelectorAll("[data-o]").forEach((b) => {
      b.onclick = () => { dlg.closeModal(); b.dataset.o === "new" ? newOrder(t) : openOrder(Number(b.dataset.o)); };
    });
    return;
  }
  newOrder(t);
}

function newOrder(table = null) {
  state.order = null;
  state.pending = [];
  state.table = state.mode === "dine_in" ? table : null;
  state.draft = { customer_name: "", customer_phone: "", delivery_address: "", guests: 1, notes: "" };
  renderLeft();
  renderOrder();
}

async function openOrder(id) {
  state.pending = [];
  state.order = await mutate(`/orders/${id}/`);
  state.mode = state.order.order_type;
  $("#modes").querySelectorAll("button").forEach((x) => x.classList.toggle("active", x.dataset.mode === state.mode));
  state.table = state.tables.find((t) => t.id === state.order.table) || null;
  renderLeft();
  renderOrder();
}

// ---------------------------------------------------------------- Menu --
$("#search").oninput = (e) => { state.search = e.target.value.trim().toLowerCase(); renderMenu(); };

function renderMenu() {
  const allItems = state.menu.flatMap((c) => c.items);
  $("#cats").innerHTML = state.search ? `<span class="muted small">${esc(tr("Search results"))}</span>`
    : `<button data-cat="all" class="cat-all ${state.category === "all" ? "active" : ""}">${esc(tr("Show all"))}<span class="cnt">${allItems.length}</span></button>`
      + state.menu.map((c) =>
        `<button data-cat="${c.id}" class="${c.id === state.category ? "active" : ""}" style="--hue:${hueOf(c.id)}">${esc(c.name)}<span class="cnt">${c.items.length}</span></button>`).join("");
  $("#cats").querySelectorAll("[data-cat]").forEach((b) => {
    b.onclick = () => { state.category = b.dataset.cat === "all" ? "all" : Number(b.dataset.cat); renderMenu(); };
  });
  const items = state.search
    ? allItems.filter((i) => i.name.toLowerCase().includes(state.search) || (i.code || "").toLowerCase().includes(state.search))
    : state.category === "all" ? allItems : (state.menu.find((c) => c.id === state.category)?.items || []);
  const box = $("#items");
  box.classList.toggle("list", state.view === "list");
  $("#view").querySelectorAll("[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === state.view));
  if (!state.menu.length) {
    box.innerHTML = `<div class="empty">The menu is empty.${SUPERVISOR ? ` <a href="/app/menu/">Add items</a>` : ""}</div>`;
    return;
  }
  const count = inOrder();
  const catOf = (item) => state.menu.find((c) => c.items.includes(item))?.id;
  box.innerHTML = items.map((i) => `
    <button class="item-tile ${i.available ? "" : "unavailable"}" data-item="${i.id}" ${i.available ? "" : "disabled"} style="--hue:${hueOf(catOf(i))}">
      ${count[i.id] ? `<span class="in-bill">${count[i.id]}</span>` : ""}
      ${diet(i)}
      <span class="media">${i.image ? `<img src="${esc(i.image)}" alt="" loading="lazy">` : `<span class="ph">${esc(initials(i.name))}</span>`}</span>
      <span class="info">
        <span class="name">${esc(i.name)}</span>
        <span class="sub">${!i.available ? `<span class="sold-txt">${esc(tr("Sold out"))}</span>` : i.variants.length ? `<span class="size-hint" title="${esc(i.variants.map((v) => v.name).join(", "))}">${esc(tr("{0} sizes", i.variants.length))}</span>` : (i.code ? `<span class="mono">${esc(i.code)}</span>` : "")}${(i.tags || []).length ? ` <span class="tags">${tagIcons(i.tags)}</span>` : ""}</span>
        <span class="price">${i.variants.length ? priceRange(i.variants) : money(i.price)}</span>
      </span>
    </button>`).join("") || `<div class="empty">No items.</div>`;
  box.querySelectorAll("[data-item]").forEach((b) => {
    b.onclick = () => chooseItem(state.menu.flatMap((c) => c.items).find((i) => i.id === Number(b.dataset.item)));
  });
}

function chooseItem(item) {
  if (state.order && state.order.status !== "open") newOrder(state.table);
  if (state.mode === "dine_in" && !state.table) { toast("Choose a table first.", "error"); return; }
  const simple = !item.variants.length && !item.modifier_groups.length;
  if (simple) return addPending(item, null, [], 1, "");
  const body = document.createElement("div");
  body.innerHTML = `
    ${item.variants.length ? `<div class="field"><label>${esc(tr("Size"))} <span class="muted small">${esc(tr("press 1–9 to choose"))}</span></label><div class="size-grid">${item.variants.map((v, i) =>
      `<button type="button" class="choice size-card ${i === 0 ? "active" : ""}" data-variant="${v.id}">${i < 9 ? `<kbd>${i + 1}</kbd>` : ""}<span class="s-name">${esc(v.name)}</span><span class="s-price">${money(v.price)}</span></button>`).join("")}</div></div>` : ""}
    ${item.modifier_groups.map((g) => `<div class="field"><label>${esc(g.name)}
      <span class="muted small">${g.min_select ? `choose at least ${g.min_select}` : "optional"}${g.max_select ? `, up to ${g.max_select}` : ""}</span></label>
      <div class="choice-list">${g.modifiers.map((m) => `<button type="button" class="choice" data-group="${g.id}" data-mod="${m.id}">${esc(m.name)}${Number(m.price) ? ` +${money(m.price)}` : ""}</button>`).join("")}</div></div>`).join("")}
    <div class="form-grid">
      <div class="field"><label>Quantity</label><input type="number" min="1" value="1" id="qty"></div>
      <div class="field"><label>Note for kitchen</label><input id="note" placeholder="e.g. no onion"></div>
    </div>`;
  body.querySelectorAll("[data-variant]").forEach((b) => {
    b.onclick = () => body.querySelectorAll("[data-variant]").forEach((x) => x.classList.toggle("active", x === b));
  });
  body.querySelectorAll("[data-mod]").forEach((b) => {
    b.onclick = () => {
      const g = item.modifier_groups.find((x) => x.id === Number(b.dataset.group));
      const chosen = body.querySelectorAll(`[data-group="${g.id}"].active`).length;
      if (!b.classList.contains("active") && g.max_select && chosen >= g.max_select) {
        if (g.max_select === 1) body.querySelectorAll(`[data-group="${g.id}"]`).forEach((x) => x.classList.remove("active"));
        else return toast(`Up to ${g.max_select} from ${g.name}.`, "error");
      }
      b.classList.toggle("active");
    };
  });
  modal({
    title: item.name, body,
    actions: [{ label: "Cancel" }, { label: "Add to order", kind: "primary", onClick: () => {
      for (const g of item.modifier_groups) {
        const n = body.querySelectorAll(`[data-group="${g.id}"].active`).length;
        if (n < g.min_select) throw new Error(`Choose at least ${g.min_select} from ${g.name}.`);
      }
      const vEl = body.querySelector("[data-variant].active");
      const variant = vEl ? item.variants.find((v) => v.id === Number(vEl.dataset.variant)) : null;
      const mods = [...body.querySelectorAll("[data-mod].active")].map((b) =>
        item.modifier_groups.flatMap((g) => g.modifiers).find((m) => m.id === Number(b.dataset.mod)));
      const qty = Math.max(1, parseInt(body.querySelector("#qty").value, 10) || 1);
      addPending(item, variant, mods, qty, body.querySelector("#note").value.trim());
    } }],
  });
}

function addPending(item, variant, mods, qty, notes) {
  const unit = Number(variant ? variant.price : item.price) + mods.reduce((s, m) => s + Number(m.price), 0);
  const key = `${item.id}|${variant?.id || ""}|${mods.map((m) => m.id).sort().join(",")}|${notes}`;
  const same = state.pending.find((l) => l.key === key);
  if (same) same.quantity += qty;
  else state.pending.push({ key, item, variant, mods, quantity: qty, notes, unit });
  renderOrder();
}

// --------------------------------------------------------------- Order --
function renderOrder() {
  const o = state.order;
  const head = $("#order-head");
  const where = state.mode === "dine_in" ? (state.table ? `Table ${esc(state.table.name)}` : "No table chosen") : (state.mode === "delivery" ? "Delivery" : "Takeaway");
  head.innerHTML = `<div class="bill-title"><span class="bill-no">${o ? `#${esc(o.number)}` : "New"}</span>
      <div><strong>${o ? "Order" : "New order"}</strong>
      <div class="muted small">${where}${o ? ` · ${badge(o.status)} ${badge(o.payment_status)}` : ""}</div></div></div>
    <div class="spacer"></div>
    ${o?.customer_info ? `<span class="badge brand" title="Loyalty points">★ ${o.customer_info.points}${o.customer_info.tier ? " · " + esc(o.customer_info.tier) : ""}</span>` : ""}
    ${state.mode !== "dine_in" || o ? `<button class="btn btn-sm cust-btn" id="customer">${icon("user")}<span>${esc(o?.customer_name || state.draft.customer_name || "Customer")}</span></button>` : ""}`;
  head.querySelector("#customer")?.addEventListener("click", editCustomer);

  const lines = [];
  (o?.items || []).forEach((it) => {
    const sent = it.kitchen_status !== "pending";
    lines.push(`<div class="cart-line ${it.kitchen_status === "void" ? "void" : ""}" data-saved="${it.id}">
      <div><strong>${esc(it.name)}${it.variant_name ? ` <span class="var">${esc(it.variant_name)}</span>` : ""}</strong></div>
      <div class="right"><strong>${money(it.line_total)}</strong></div>
      <div class="meta">${it.modifiers.map((m) => "+ " + esc(m.name)).join(", ")} ${it.notes ? `<em>“${esc(it.notes)}”</em>` : ""}</div>
      <div class="qty">${!sent && o.status === "open" ? `<button data-dec aria-label="Less">−</button><b>${it.quantity}</b><button data-inc aria-label="More">+</button>` : `<span class="q-fixed">${it.quantity} × ${money(it.unit_price)}</span>`}
        ${badge(it.kitchen_status === "pending" ? "pending" : it.kitchen_status, it.kitchen_status === "pending" ? "not sent" : it.kitchen_status)}</div>
      <div class="right">${o.status === "open" && it.kitchen_status !== "void" && (!sent || SUPERVISOR)
        ? `<button class="btn btn-sm btn-ghost" data-remove>${sent ? "Void" : "Remove"}</button>` : ""}</div>
    </div>`);
  });
  state.pending.forEach((l, i) => {
    lines.push(`<div class="cart-line new" data-pending="${i}">
      <div><strong>${esc(l.item.name)}${l.variant ? ` (${esc(l.variant.name)})` : ""}</strong></div>
      <div class="right"><strong>${money(l.unit * l.quantity)}</strong></div>
      <div class="meta">${l.mods.map((m) => "+ " + esc(m.name)).join(", ")} ${l.notes ? `<em>“${esc(l.notes)}”</em>` : ""}</div>
      <div class="qty"><button data-dec aria-label="Less">−</button><b>${l.quantity}</b><button data-inc aria-label="More">+</button> ${badge("new", "unsaved")}</div>
      <div class="right"><button class="btn btn-sm btn-ghost" data-remove>Remove</button></div>
    </div>`);
  });
  $("#cart").innerHTML = lines.join("") || `<div class="empty cart-empty"><span class="big">${icon(state.mode === "dine_in" && !state.table ? "chair" : "receipt")}</span>${state.mode === "dine_in" && !state.table ? "Choose a table to start." : "Tap menu items to add them."}</div>`;
  wireCart();

  const pendingTotal = state.pending.reduce((s, l) => s + l.unit * l.quantity, 0);
  const t = (label, v, cls = "") => `<div class="line ${cls}"><span>${label}</span><span>${v}</span></div>`;
  $("#totals").innerHTML = o ? `
    ${t("Subtotal", money(o.subtotal))}
    ${(o.offer_lines || []).filter((x) => Number(x.amount)).map((x) => `<div class="line offer-line"><span>🎁 ${esc(x.badge || x.name)}${x.items?.length
      ? `<small>${esc(x.items.join(", "))}</small>` : ""}</span><span>−${money(x.amount)}${CASH && o.status === "open"
      ? ` <button class="offer-x" data-offer-off="${x.offer}" title="${esc(tr("Take this offer off"))}" aria-label="${esc(tr("Take this offer off"))}">×</button>` : ""}</span></div>`).join("")}
    ${(o.offers_off || []).length && o.status === "open" ? `<div class="line muted small">${(o.offers_off || []).map((x) =>
      `<span>${esc(tr("Offer taken off"))} · ${esc(x.reason)} <button class="link-btn" data-offer-on="${x.id}">${esc(tr("Put back"))}</button></span>`).join("<br>")}</div>` : ""}
    ${manualDiscount(o) ? t(`Discount${o.discount_type === "percent" ? ` (${Number(o.discount_value)}%)` : ""}`, "−" + money(manualDiscount(o))) : ""}
    ${Number(o.coupon_discount) ? t(`Coupon ${esc(o.coupon_code || "")}`, "−" + money(o.coupon_discount)) : ""}
    ${Number(o.points_discount) ? t(`Points (${o.points_redeemed})`, "−" + money(o.points_discount)) : ""}
    ${Number(o.service_charge_amount) ? t(`Service (${Number(o.service_charge_rate)}%)`, money(o.service_charge_amount)) : ""}
    ${Number(o.tax_amount) ? t("VAT", money(o.tax_amount)) : ""}
    ${Number(o.delivery_fee) ? t("Delivery fee", money(o.delivery_fee)) : ""}
    ${Number(o.delivery_discount) ? t("🎁 " + esc(tr("Free delivery")), "−" + money(o.delivery_discount)) : ""}
    ${Number(o.paid_amount) ? t("Paid", money(o.paid_amount)) : ""}
    ${pendingTotal ? t("Unsaved items", "+" + money(pendingTotal), "muted") : ""}
    ${o.status === "open"
      ? t(Number(o.paid_amount) ? "Due" : "Total", money(o.due_amount), "grand")
      : t("Total", money(o.total), "grand") + (Number(o.due_amount) && o.status === "completed" ? t("On credit", money(o.due_amount)) : "")}`
    : `${pendingTotal ? t("Items", money(pendingTotal)) + `<div class="muted small">VAT and service charge are added when saved.</div>` : ""}`;

  $("#totals").querySelectorAll("[data-offer-off]").forEach((b) => { b.onclick = () => offerOff(Number(b.dataset.offerOff)); });
  $("#totals").querySelectorAll("[data-offer-on]").forEach((b) => {
    b.onclick = () => run(async () => {
      state.order = await mutate(`/orders/${o.id}/offer/`, { method: "POST", body: { offer: Number(b.dataset.offerOn), off: false } });
      renderOrder();
    });
  });

  const open = !o || o.status === "open";
  const hasItems = state.pending.length || (o?.items || []).some((i) => i.kitchen_status !== "void");
  const hasUnsent = state.pending.length || (o?.items || []).some((i) => i.kitchen_status === "pending");
  const btn = (id, label, kind = "", show = true, disabled = false, ico = "") =>
    show ? `<button class="btn ${kind}" id="${id}" ${disabled ? "disabled" : ""}>${ico ? icon(ico) : ""}<span>${label}</span>${KEY_OF[id] ? `<kbd class="key-hint">${KEY_OF[id]}</kbd>` : ""}</button>` : "";
  // the amount is shown only when it is final (unsaved items still get VAT / service added)
  const tools = [btn("discount", "Discount", "tool", CASH && !!o, false, "percent"), btn("loyalty", "Loyalty", "tool", CRM && !!o, false, "star"),
    btn("receipt", "Bill", "tool", !!o, false, "printer"), btn("more", "More", "tool", !!o, false, "dots")].filter(Boolean);
  $("#actions").innerHTML = open ? `
    <div class="act-row">${btn("kot", "Send to kitchen", "btn-primary", true, !hasUnsent, "flame")}${btn("save", "Save", "", true, !state.pending.length, "save")}</div>
    ${btn("pay", o && !state.pending.length ? `Pay <b>${money(o.due_amount)}</b>` : "Pay", "btn-success pay-btn", CASH && !(o && Number(o.total) > 0 && Number(o.due_amount) <= 0), !hasItems, "cash")}
    ${btn("close", "Close order (paid)", "btn-success pay-btn", CASH && !!o && Number(o.total) > 0 && Number(o.due_amount) <= 0 && !state.pending.length, false, "check")}
    ${tools.length ? `<div class="act-tools" style="--n:${tools.length}">${tools.join("")}</div>` : ""}`
    : `<div class="paid-done">✓ ${esc(tr("Paid and closed"))}</div><div class="act-row">${btn("receipt", "Print receipt", "btn-primary", true, false, "printer")}${btn("next", "Next order", "", true)}</div>`;
  const on = (id, fn) => $(`#${id}`)?.addEventListener("click", () => run(fn));
  on("kot", sendKot);
  on("save", saveOrder);
  on("pay", payDialog);
  on("close", async () => {
    state.order = await mutate(`/orders/${state.order.id}/complete/`, { method: "POST", body: {} });
    finished();
  });
  on("discount", discountDialog);
  on("loyalty", loyaltyDialog);
  on("more", moreDialog);
  on("receipt", showReceipt);
  on("next", () => newOrder(null));
  feedDisplay();
  markMenu();
}

// the little count on each menu tile: how many are on this bill
function markMenu() {
  const n = inOrder();
  $("#items").querySelectorAll("[data-item]").forEach((b) => {
    let badgeEl = b.querySelector(".in-bill");
    const c = n[Number(b.dataset.item)];
    if (!c) { badgeEl?.remove(); return; }
    if (!badgeEl) { badgeEl = document.createElement("span"); badgeEl.className = "in-bill"; b.prepend(badgeEl); }
    badgeEl.textContent = c;
  });
}

async function run(fn) {
  try { await fn(); } catch (e) { showError(e); }
}

function wireCart() {
  const cart = $("#cart");
  cart.querySelectorAll("[data-pending]").forEach((row) => {
    const l = state.pending[Number(row.dataset.pending)];
    row.querySelector("[data-inc]").onclick = () => { l.quantity++; renderOrder(); };
    row.querySelector("[data-dec]").onclick = () => { l.quantity > 1 ? l.quantity-- : state.pending.splice(state.pending.indexOf(l), 1); renderOrder(); };
    row.querySelector("[data-remove]").onclick = () => { state.pending.splice(state.pending.indexOf(l), 1); renderOrder(); };
  });
  cart.querySelectorAll("[data-saved]").forEach((row) => {
    const it = state.order.items.find((x) => x.id === Number(row.dataset.saved));
    const url = `/orders/${state.order.id}/items/${it.id}/`;
    row.querySelector("[data-inc]")?.addEventListener("click", () => run(async () => {
      state.order = await mutate(url, { method: "PATCH", body: { quantity: it.quantity + 1 } }); renderOrder();
    }));
    row.querySelector("[data-dec]")?.addEventListener("click", () => run(async () => {
      state.order = it.quantity > 1
        ? await mutate(url, { method: "PATCH", body: { quantity: it.quantity - 1 } })
        : await mutate(url, { method: "DELETE", body: {} });
      renderOrder(); refreshLists();
    }));
    row.querySelector("[data-remove]")?.addEventListener("click", () => {
      if (it.kitchen_status === "pending") {
        return run(async () => { state.order = await mutate(url, { method: "DELETE", body: {} }); renderOrder(); refreshLists(); });
      }
      run(async () => formModal({
        title: `Void ${it.quantity} × ${it.name}`, intro: "This item is already in the kitchen. The kitchen screen shows it as void.",
        fields: [await reasonField("void")], submit: "Void item",
        onSubmit: async (d) => { state.order = await mutate(url, { method: "DELETE", body: d }); renderOrder(); refreshLists(); },
      }));
    });
  });
}

function linesPayload() {
  return state.pending.map((l) => ({
    menu_item: l.item.id, variant: l.variant?.id ?? null, modifiers: l.mods.map((m) => m.id), quantity: l.quantity, notes: l.notes,
  }));
}

/** Save unsent local lines: creates the order the first time, then adds items. */
async function saveOrder({ quiet = false } = {}) {
  if (!state.pending.length) return state.order;
  if (!state.order) {
    if (state.mode === "dine_in" && !state.table) throw new Error("Choose a table first.");
    if (state.mode === "delivery" && !(state.draft.customer_phone && state.draft.delivery_address)) {
      editCustomer();
      throw new Error("Delivery orders need the customer's phone and address.");
    }
    state.order = await mutate("/orders/", { method: "POST", body: {
      order_type: state.mode, table: state.table?.id ?? null, items: linesPayload(), ...state.draft,
    } });
  } else {
    state.order = await mutate(`/orders/${state.order.id}/add-items/`, { method: "POST", body: { items: linesPayload() } });
  }
  state.pending = [];
  if (!quiet) toast(`Order #${state.order.number} saved.`, "success");
  renderOrder();
  refreshLists();
  return state.order;
}

async function sendKot() {
  await saveOrder({ quiet: true });
  const kots = await mutate(`/orders/${state.order.id}/send-kot/`, { method: "POST" });
  toast(`Sent to kitchen: ${kots.map((k) => `${k.number} (${k.station})`).join(", ")}`, "success");
  await reloadOrder();
}

function editCustomer() {
  const o = state.order;
  formModal({
    title: "Customer",
    fields: [
      { name: "customer_name", label: "Name" },
      { name: "customer_phone", label: "Phone", required: state.mode === "delivery" },
      { name: "guests", label: "Guests", type: "number", min: 1 },
      { name: "delivery_address", label: "Delivery address", type: "textarea", rows: 2, required: state.mode === "delivery" },
      { name: "notes", label: "Order note", type: "textarea", rows: 2 },
    ],
    values: o || state.draft,
    onSubmit: async (d) => {
      d.guests = Number(d.guests || 1);
      if (o) { await mutate(`/orders/${o.id}/`, { method: "PATCH", body: d }); await reloadOrder(); refreshLists(); }
      else { Object.assign(state.draft, d); renderOrder(); }
    },
  });
}

// ------------------------------------------------------------- Payment --
async function ensureShift() {
  if (state.shift) return true;
  await new Promise((resolve) => openShiftDialog(resolve));
  return !!state.shift;
}

async function payDialog() {
  await saveOrder({ quiet: true });
  if (!state.order) return;
  if (!(await ensureShift())) return;
  const o = await mutate(`/orders/${state.order.id}/`);
  state.order = o;
  renderOrder();
  // the restaurant's own methods (Cash, Card, bKash, Nagad...); Settings → Payment methods
  const methods = state.methods.length ? state.methods : [{ id: null, name: "Cash", kind: "cash" }];
  let pm = methods[0];
  const body = document.createElement("div");
  const draw = () => {
    const method = pm.kind;
    const due = Number(state.order.due_amount);
    body.innerHTML = `
      <div class="grid grid-3" style="margin-bottom:14px">
        <div class="card stat"><div class="label">Total</div><div class="value">${money(state.order.total)}</div></div>
        <div class="card stat"><div class="label">Paid</div><div class="value">${money(state.order.paid_amount)}</div></div>
        <div class="card stat"><div class="label">Due</div><div class="value" style="color:var(--primary)">${money(due)}</div></div>
      </div>
      <div class="field"><label>Method</label><div class="choice-list">
        ${methods.map((x, i) =>
          `<button type="button" class="choice ${x === pm ? "active" : ""}" data-m="${i}">${esc(x.name)}</button>`).join("")}</div></div>
      <div class="form-grid">
        <div class="field"><label>Amount to pay</label><input type="number" step="0.01" min="0.01" id="amount" value="${due.toFixed(2)}"></div>
        <div class="field" ${method === "cash" ? "" : "hidden"}><label>Cash received</label><input type="number" step="0.01" min="0" id="tendered" placeholder="${due.toFixed(2)}"></div>
        <div class="field" ${method === "cash" ? "hidden" : ""}><label>${pm.needs_reference ? "Transaction id *" : "Reference"}</label><input id="ref" placeholder="Slip / transaction id"></div>
      </div>
      <div class="notice" id="change" ${method === "cash" ? "" : "hidden"}>Change: <strong>0.00</strong></div>
      <p class="muted small">To split the bill, pay part with one method, then the rest with another.</p>
      ${state.settings?.allow_credit_sales ? `<button type="button" class="btn btn-sm" id="credit">Close on credit (customer pays later)</button>` : ""}`;
    body.querySelectorAll("[data-m]").forEach((b) => { b.onclick = () => { pm = methods[Number(b.dataset.m)]; draw(); }; });
    const amount = body.querySelector("#amount");
    const tendered = body.querySelector("#tendered");
    const change = () => {
      const c = Number(tendered.value || 0) - Number(amount.value || 0);
      body.querySelector("#change strong").textContent = money(Math.max(0, c));
    };
    amount.oninput = change;
    tendered.oninput = change;
    body.querySelector("#credit")?.addEventListener("click", () => run(async () => {
      if (!(state.order.customer_name && state.order.customer_phone)) { dlg.closeModal(); editCustomer(); throw new Error("Add the customer's name and phone first."); }
      state.order = await mutate(`/orders/${state.order.id}/complete/`, { method: "POST", body: { credit: true } });
      dlg.closeModal(); finished();
    }));
    setTimeout(() => (method === "cash" ? tendered : pm.needs_reference ? body.querySelector("#ref") : amount).focus(), 20);
  };
  draw();
  const dlg = modal({
    title: `Payment — order #${state.order.number}`, body, wide: true,
    actions: [{ label: "Cancel" }, { label: "Take payment", kind: "success", onClick: async () => {
      const amount = body.querySelector("#amount").value;
      const tendered = body.querySelector("#tendered")?.value;
      const payload = pm.id ? { payment_method: pm.id, amount } : { method: pm.kind, amount };
      if (pm.kind === "cash" && tendered) payload.tendered = tendered;
      if (pm.kind !== "cash") payload.reference = body.querySelector("#ref").value;
      state.order = await mutate(`/orders/${state.order.id}/pay/`, { method: "POST", body: payload });
      const last = state.order.payments[state.order.payments.length - 1];
      if (Number(last?.change_amount)) toast(`Give change: ${money(last.change_amount)}`, "success");
      if (state.order.status === "completed") { finished(); return true; }
      draw();
      renderOrder();
      return false;
    } }],
  });
}

function finished() {
  const last = state.order.payments?.[state.order.payments.length - 1];
  displayPaid = { id: state.order.id, msg: { type: "paid", order: { number: state.order.number, change: last?.change_amount || 0, lines: [1] } } };
  toast(`Order #${state.order.number} paid and closed.`, "success");
  renderOrder();
  refreshLists();
  showReceipt();
  refreshShift();
}

async function showReceipt() {
  await saveOrder({ quiet: true });
  const r = await api(`/orders/${state.order.id}/receipt/`);
  modal({
    title: state.order.status === "completed" ? "Receipt" : "Bill",
    body: `<pre class="receipt print-area">${esc(r.text)}</pre>`,
    actions: [{ label: "Close" }, { label: "Print", kind: "primary", onClick: () => { printText(r.text); return false; } }],
  });
}

async function discountDialog() {
  const o = state.order;
  const suggest = await reasons("discount");
  formModal({
    title: "Discount",
    intro: SUPERVISOR ? "" : `Cashiers can give up to ${Number(state.settings.cashier_max_discount_percent)}%. More needs a manager.`,
    fields: [
      { name: "discount_type", label: "Type", type: "select", options: [{ value: "percent", label: "Percent %" }, { value: "flat", label: "Fixed amount" }, { value: "none", label: "No discount" }] },
      { name: "value", label: "Value", type: "number", step: "0.01", min: 0 },
      { name: "reason", label: "Reason", full: true, suggest },
    ],
    values: { discount_type: o.discount_type === "none" ? "percent" : o.discount_type, value: o.discount_value, reason: o.discount_reason },
    submit: "Apply",
    onSubmit: async (d) => { state.order = await mutate(`/orders/${o.id}/discount/`, { method: "POST", body: d }); renderOrder(); refreshLists(); },
  });
}

function manualDiscount(o) {
  return Math.max(Number(o.discount_amount) - Number(o.coupon_discount || 0) - Number(o.points_discount || 0)
    - Number(o.offer_discount || 0), 0);
}

function offerOff(id) {
  const o = state.order;
  const line = (o.offer_lines || []).find((x) => x.offer === id);
  formModal({
    title: tr("Take the offer off this bill?"), intro: esc(line ? line.badge || line.name : ""),
    fields: [{ name: "reason", label: "Reason", required: true, full: true,
      suggest: [tr("Guest asked"), tr("Item changed"), tr("Manager's decision")] }],
    submit: "Take it off",
    onSubmit: async (d) => {
      state.order = await mutate(`/orders/${o.id}/offer/`, { method: "POST", body: { offer: id, off: true, reason: d.reason } });
      renderOrder();
    },
  });
}

// ------------------------------------------------------------- Loyalty --
async function loyaltyDialog() {
  await saveOrder({ quiet: true });
  const o = state.order;
  const info = await api(`/orders/${o.id}/offers/`);
  const c = o.customer_info;
  const dlg = modal({
    title: "Customer, points & coupons",
    body: `<form id="lc" class="form-grid">
        <label>Phone<input name="phone" value="${esc(c?.phone || o.customer_phone || "")}" placeholder="01XXXXXXXXX"></label>
        <label>Name<input name="name" value="${esc(c?.name || o.customer_name || "")}"></label>
        <div class="full row-actions"><button class="btn btn-sm" type="submit">${c ? "Change customer" : "Find / add customer"}</button>
          ${c ? `<button class="btn btn-sm btn-ghost" type="button" id="lc-remove">Remove</button>` : ""}</div>
      </form>
      ${c ? `<div class="card-lite">
        <strong>${esc(c.name || c.phone)}</strong> ${c.tier ? badge("blue", c.tier) : ""}
        <div class="muted small">${c.visits} visit${c.visits === 1 ? "" : "s"} · ${c.points} points${c.notes ? ` · ${esc(c.notes)}` : ""}</div>
        <form id="lp" class="inline-form">
          <label>Use points<input name="points" type="number" min="0" max="${info.max_points}" value="${o.points_redeemed || ""}" placeholder="0"></label>
          <button class="btn btn-sm" type="button" id="lp-max" ${info.max_points ? "" : "disabled"}>Max ${info.max_points}</button>
          <button class="btn btn-sm btn-primary" type="submit">Apply</button>
        </form>
        <div class="muted small">1 point = ${money(info.point_value || 1)}. Usable from ${info.min_redeem_points ?? 0} points; taken from the balance when the bill is paid.</div>
      </div>` : `<p class="muted small">Add the customer to earn points on this bill and use points or personal coupons.</p>`}
      <form id="lk" class="inline-form">
        <label>Coupon code<input name="code" value="${esc(o.coupon_code && o.coupon_code.match(/^[A-Z0-9]+$/) ? o.coupon_code : "")}" style="text-transform:uppercase"></label>
        <button class="btn btn-sm btn-primary" type="submit">Apply</button>
        ${o.coupon ? `<button class="btn btn-sm btn-ghost" type="button" id="lk-remove">Remove coupon</button>` : ""}
      </form>
      ${info.offers.length ? `<div class="choice-list">${info.offers.map((f) => `<button type="button" class="choice" data-offer="${f.id}">
        <strong>${esc(f.name)}</strong><span class="muted">−${money(f.amount)}</span></button>`).join("")}</div>` : ""}`,
    actions: [{ label: "Done" }],
  });
  const root = dlg;
  const after = async (order) => { state.order = order; renderOrder(); refreshLists(); dlg.closeModal(); loyaltyDialog(); };
  const go = (fn) => async (e) => { e?.preventDefault(); try { await after(await fn()); } catch (err) { showError(err); } };
  root.querySelector("#lc")?.addEventListener("submit", go(() => {
    const f = new FormData(root.querySelector("#lc"));
    if (!f.get("phone")) throw new Error("Enter the phone number.");
    return mutate(`/orders/${o.id}/customer/`, { method: "POST", body: { phone: f.get("phone"), name: f.get("name") } });
  }));
  root.querySelector("#lc-remove")?.addEventListener("click", go(() => mutate(`/orders/${o.id}/customer/`, { method: "POST", body: { phone: "" } })));
  root.querySelector("#lp-max")?.addEventListener("click", () => { root.querySelector("#lp [name=points]").value = info.max_points; });
  root.querySelector("#lp")?.addEventListener("submit", go(() => mutate(`/orders/${o.id}/redeem/`, {
    method: "POST", body: { points: Number(new FormData(root.querySelector("#lp")).get("points") || 0) } })));
  root.querySelector("#lk")?.addEventListener("submit", go(() => {
    const code = String(new FormData(root.querySelector("#lk")).get("code") || "").trim();
    if (!code) throw new Error("Enter the coupon code.");
    return mutate(`/orders/${o.id}/coupon/`, { method: "POST", body: { code } });
  }));
  root.querySelector("#lk-remove")?.addEventListener("click", go(() => mutate(`/orders/${o.id}/coupon/`, { method: "POST", body: {} })));
  root.querySelectorAll("[data-offer]").forEach((b) => b.addEventListener("click", go(() =>
    mutate(`/orders/${o.id}/coupon/`, { method: "POST", body: { offer: Number(b.dataset.offer) } }))));
}

function moreDialog() {
  const o = state.order;
  const body = `<div class="choice-list">
    ${o.order_type === "dine_in" ? `<button class="choice" data-a="transfer">Move to another table</button>` : ""}
    <button class="choice" data-a="split">Split bill</button>
    <button class="choice" data-a="merge">Merge another order into this</button>
    ${SUPERVISOR ? `<button class="choice" data-a="service">Change service charge</button>` : ""}
    ${SUPERVISOR && Number(o.paid_amount) > 0 ? `<button class="choice" data-a="refund" style="color:var(--danger)">Refund a payment</button>` : ""}
    <button class="choice" data-a="cancel" style="color:var(--danger)">Cancel order</button></div>`;
  const dlg = modal({ title: `Order #${o.number}`, body });
  const go = (fn) => () => { dlg.closeModal(); run(fn); };
  const acts = {
    transfer: () => formModal({
      title: "Move to table",
      fields: [{ name: "table", label: "Table", type: "select", full: true,
        options: state.tables.filter((t) => t.id !== o.table).map((t) => ({ value: t.id, label: `${t.name} (${t.status})` })) }],
      onSubmit: async (d) => {
        state.order = await mutate(`/orders/${o.id}/transfer/`, { method: "POST", body: { table: Number(d.table) } });
        state.table = state.tables.find((t) => t.id === state.order.table);
        await refreshLists(); renderOrder();
      },
    }),
    split: () => {
      const items = o.items.filter((i) => i.kitchen_status !== "void");
      const b = document.createElement("div");
      b.innerHTML = `<p class="muted">How many of each item go to the new bill?</p>${items.map((i) => `
        <div class="row" style="justify-content:space-between;margin-bottom:6px"><span>${esc(i.name)}${i.variant_name ? ` (${esc(i.variant_name)})` : ""} × ${i.quantity}</span>
        <input type="number" min="0" max="${i.quantity}" value="0" data-split="${i.id}" style="width:80px"></div>`).join("")}`;
      modal({
        title: "Split bill", body: b,
        actions: [{ label: "Cancel" }, { label: "Create new bill", kind: "primary", onClick: async () => {
          const lines = [...b.querySelectorAll("[data-split]")].map((el) => ({ item: Number(el.dataset.split), quantity: Number(el.value) })).filter((l) => l.quantity > 0);
          if (!lines.length) throw new Error("Choose at least one item.");
          state.order = await mutate(`/orders/${o.id}/split/`, { method: "POST", body: { items: lines } });
          toast(`New bill #${state.order.number} created.`, "success");
          await refreshLists(); renderOrder();
        } }],
      });
    },
    merge: () => {
      const others = state.openOrders.filter((x) => x.id !== o.id);
      if (!others.length) throw new Error("No other open orders.");
      formModal({
        title: "Merge orders",
        fields: [{ name: "orders", label: "Orders to merge into this one", type: "checkboxes", numeric: true,
          options: others.map((x) => ({ value: x.id, label: `#${x.number} ${x.table_name ? "· " + x.table_name : ""} · ${money(x.total)}` })) }],
        submit: "Merge",
        onSubmit: async (d) => {
          if (!d.orders.length) throw new Error("Choose at least one order.");
          state.order = await mutate(`/orders/${o.id}/merge/`, { method: "POST", body: d });
          await refreshLists(); renderOrder();
        },
      });
    },
    service: () => formModal({
      title: "Service charge", fields: [{ name: "rate", label: "Service charge %", type: "number", step: "0.01", min: 0, full: true }],
      values: { rate: o.service_charge_rate },
      onSubmit: async (d) => { state.order = await mutate(`/orders/${o.id}/service-charge/`, { method: "POST", body: d }); renderOrder(); },
    }),
    refund: () => refundDialog(o.id, async () => { state.order = await api(`/orders/${o.id}/`); renderOrder(); refreshLists(); refreshShift(); }),
    cancel: async () => formModal({
      title: `Cancel order #${o.number}`, intro: "Orders already in the kitchen can only be cancelled by a manager.",
      fields: [await reasonField("cancel")], submit: "Cancel order",
      onSubmit: async (d) => {
        await api(`/orders/${o.id}/cancel/`, { method: "POST", body: d });
        toast(`Order #${o.number} cancelled.`, "success");
        newOrder(null); refreshLists();
      },
    }),
  };
  dlg.querySelectorAll("[data-a]").forEach((b) => { b.onclick = go(acts[b.dataset.a]); });
}

// --------------------------------------------------------------- Shift --
async function refreshShift() {
  if (!CASH) return;
  state.shift = (await api("/shifts/current/")).shift;
  renderShift();
}

function renderShift() {
  if (!CASH) return;
  const box = $("#shift");
  box.innerHTML = state.shift
    ? `<span class="live-dot on"></span><span class="small"><strong>${state.shift.counter_name ? esc(state.shift.counter_name) : "Shift open"}</strong> <span class="muted">since ${dt(state.shift.opened_at)}</span></span><div class="spacer"></div>
       <button class="btn btn-sm" id="cash-move">Cash in/out</button><button class="btn btn-sm" id="close-shift">Close shift</button>`
    : `<span class="live-dot"></span><span class="small muted">No open shift — needed to take payments.</span><div class="spacer"></div>
       <button class="btn btn-sm btn-primary" id="open-shift">Open shift</button>`;
  box.querySelector("#open-shift")?.addEventListener("click", () => run(() => openShiftDialog()));
  box.querySelector("#close-shift")?.addEventListener("click", () => run(closeShiftDialog));
  box.querySelector("#cash-move")?.addEventListener("click", () => formModal({
    title: "Cash in / out of the drawer",
    fields: [{ name: "type", label: "Type", type: "select", options: [{ value: "out", label: "Cash out (expense, bank drop)" }, { value: "in", label: "Cash in" }] },
      { name: "amount", label: "Amount", type: "number", step: "0.01", min: 0.01, required: true },
      { name: "reason", label: "Reason", required: true, full: true }],
    onSubmit: async (d) => { await api(`/shifts/${state.shift.id}/cash-movement/`, { method: "POST", body: d }); toast("Recorded.", "success"); },
  }));
}

async function openShiftDialog(done = () => {}) {
  let ok = false;
  const counters = (await api("/counters/").catch(() => [])).filter((c) => c.is_active);
  const free = counters.filter((c) => !c.open_shift);
  if (counters.length && !free.length) { showError(new Error(tr("Every cash counter already has an open shift."))); return done(false); }
  const dlg = formModal({
    title: "Open shift", intro: "Count the cash in the drawer before you start.",
    fields: [
      ...(counters.length ? [{ name: "counter", label: "Cash counter", type: "select", required: true, full: true,
        options: free.map((c) => ({ value: c.id, label: c.name })) }] : []),
      { name: "opening_cash", label: "Opening cash (float)", type: "number", step: "0.01", min: 0, required: true, value: "0" },
      { name: "notes", label: "Note" }],
    submit: "Open shift",
    onSubmit: async (d) => {
      if (d.counter) d.counter = Number(d.counter);
      state.shift = await api("/shifts/open/", { method: "POST", body: d });
      ok = true;
      toast("Shift opened.", "success");
      renderShift();
    },
  });
  dlg.addEventListener("close", () => done(ok));
}

async function closeShiftDialog() {
  const { report } = await api("/shifts/current/");
  const rows = (report.payment_methods || []).map((x) => `<dt>${esc(x.name)}</dt><dd>${money(x.amount)}</dd>`).join("");
  formModal({
    title: "Close shift", wide: true,
    intro: `<dl class="details">
      <dt>Orders closed</dt><dd>${report.orders_completed}</dd>
      <dt>Net sales</dt><dd>${money(report.net_sales)}</dd>${rows}
      <dt>Opening cash</dt><dd>${money(report.cash.opening)}</dd>
      <dt>Cash in / out</dt><dd>+${money(report.cash.cash_in)} / −${money(report.cash.cash_out)}</dd>
      <dt><strong>Expected cash</strong></dt><dd><strong>${money(report.cash.expected)}</strong></dd></dl>`,
    fields: [{ name: "closing_cash", label: "Cash counted in the drawer", type: "number", step: "0.01", min: 0, required: true },
      { name: "notes", label: "Note" }],
    submit: "Close shift",
    onSubmit: async (d) => {
      const s = await api(`/shifts/${state.shift.id}/close/`, { method: "POST", body: d });
      const diff = Number(s.cash_difference);
      toast(diff === 0 ? "Shift closed. Cash matches." : `Shift closed. Cash ${diff > 0 ? "over" : "short"} by ${money(Math.abs(diff))}.`, diff === 0 ? "success" : "error");
      state.shift = null;
      renderShift();
    },
  });
}

// ---------------------------------------------------------------- Live --
let refreshTimer;
connectLive(branch.id, (msg) => {
  if (msg.event === "guest.order" || msg.event === "table.call" || msg.event === "web.order") {
    const fresh = msg.data.status === "pending" || msg.data.status === "open";
    if (fresh) {
      beep();
      toast(msg.event === "web.order" ? tr("New online order {0}", msg.data.code)
        : msg.event === "table.call" ? tr("Table {0}: {1}", msg.data.table_name, tr(CALL_LABEL[msg.data.kind]))
          : tr("New order from table {0}", msg.data.table_name), "success");
    } else if (msg.event === "web.order" && msg.data.status === "accepted") refreshLists().catch(() => {});
    loadGuests().catch(() => {});
    return;
  }
  if (msg.event === "kiosk.order" && CASH) {
    beep();
    toast(tr("Kiosk order #{0}: the customer pays {1} at the counter.", msg.data.number, money(msg.data.total)), "success");
  }
  if (!["order.created", "order.updated", "kot.created", "kot.updated", "table.updated"].includes(msg.event)) return;
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    refreshLists().catch(() => {});
    const id = msg.event.startsWith("kot") ? msg.data.order : msg.data.id;
    if (state.order && id === state.order.id && !state.pending.length) reloadOrder().catch(() => {});
  }, 300);
});

await loadAll().catch(showError);
loadGuests().catch(() => {});
setInterval(() => loadGuests().catch(() => {}), 60000); // in case the live connection drops

// ------------------------------------------------------------ Keyboard --
// Everything can be done without the mouse: type to search, arrows to move, Enter to add,
// function keys for the order buttons. "?" shows the list.
const SHORTCUTS = [
  ["F2  /", "Search the menu (or just start typing)"],
  ["↑ ↓ ← →", "Move between menu items or tables"],
  ["Enter", "Add the item / open the table (in search: add the first match)"],
  ["PgUp  PgDn", "Previous / next category"],
  ["Alt+1  Alt+2  Alt+3", "Dine-in / Takeaway / Delivery"],
  ["Alt+T", "Go to the tables or open orders"],
  ["Alt+V", "Switch pictures / names only"],
  ["+  −", "One more / one less of the last item on the bill"],
  ["Delete", "Remove the last item not saved yet"],
  ["F4", "New takeaway or delivery order"],
  ["F7", "Save"],
  ["F8", "Send to kitchen"],
  ["F9", "Pay (or close a paid order)"],
  ["F10", "Print the bill"],
  ["Esc", "Clear the search / close a window"],
  ["1 – 9", "In a size window: choose that size"],
];
function shortcutsHelp() {
  modal({
    title: tr("Keyboard shortcuts"),
    body: `<table class="table keys-table"><tbody>${SHORTCUTS.map(([k, what]) =>
      `<tr><td class="nowrap">${k.split("  ").map((x) => `<kbd>${esc(x)}</kbd>`).join(" ")}</td><td>${esc(tr(what))}</td></tr>`).join("")}</tbody></table>`,
  });
}
$("#keys").onclick = shortcutsHelp;

const isField = (el) => el && (["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) || el.isContentEditable);
const visible = (sel) => [...content.querySelectorAll(sel)].filter((el) => el.offsetParent !== null);
const ITEM_SEL = "#items [data-item]:not([disabled])";
const LEFT_SEL = "#left [data-table], #left [data-order], #left #new-order";

function focusAt(list, i) {
  const el = list[Math.max(0, Math.min(list.length - 1, i))];
  if (!el) return;
  el.focus();
  el.scrollIntoView({ block: "nearest" });
}
// arrows in a wrapped grid: left/right one step, up/down one row (rows found from the layout)
function moveIn(list, current, key) {
  const i = list.indexOf(current);
  const top = current.offsetTop;
  const cols = Math.max(1, list.filter((el) => el.offsetTop === list[0].offsetTop).length);
  const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -cols, ArrowDown: cols }[key];
  if (key === "ArrowUp" && list.slice(0, i).every((el) => el.offsetTop === top)) return false; // already on the top row
  focusAt(list, i + step);
  return true;
}
function focusSearch(text = null) {
  const s = $("#search");
  s.focus();
  if (text !== null) { s.value = text; s.dispatchEvent(new Event("input")); } else s.select();
}
function stepCategory(dir) {
  const keys = ["all", ...state.menu.map((c) => c.id)];
  const i = keys.indexOf(state.category);
  state.category = keys[(i + dir + keys.length) % keys.length];
  if (state.search) { $("#search").value = ""; state.search = ""; }
  renderMenu();
  content.querySelector("#cats .active")?.scrollIntoView({ inline: "nearest", block: "nearest" });
}
function lastLine(sel) {
  const rows = [...content.querySelectorAll("#cart .cart-line")].filter((r) => r.querySelector(sel));
  rows.at(-1)?.querySelector(sel).click();
}
const press = (id) => { const b = content.querySelector(`#${id}`); if (b && !b.disabled) b.click(); return !!b; };

document.addEventListener("keydown", (e) => {
  const k = e.key;
  const t = e.target;
  const dlg = document.querySelector("dialog[open]");
  if (dlg) {
    // in a window: Enter = its main button (forms already do this themselves); 1-9 = that size
    // (on the x or a choice button too; only the footer buttons keep their own Enter)
    if (k === "Enter" && !dlg.querySelector("form") && !t.closest?.(".modal-foot") && t.tagName !== "TEXTAREA") {
      const main = [...dlg.querySelectorAll(".modal-foot .btn-primary, .modal-foot .btn-success")].at(-1);
      if (main) { e.preventDefault(); main.click(); }
    } else if (/^[1-9]$/.test(k) && !isField(t)) {
      const sizes = dlg.querySelectorAll("[data-variant]");
      if (sizes[Number(k) - 1]) { e.preventDefault(); sizes[Number(k) - 1].click(); }
    }
    return;
  }
  const fkeys = {
    F2: () => focusSearch(),
    F4: () => { if (state.mode === "dine_in") toast(tr("Choose a table first.")); else press("new-order"); },
    F7: () => press("save"),
    F8: () => press("kot"),
    F9: () => press("pay") || press("close"),
    F10: () => press("receipt"),
  };
  if (fkeys[k]) { e.preventDefault(); fkeys[k](); return; }
  if (e.altKey && ["1", "2", "3"].includes(k)) {
    e.preventDefault();
    content.querySelectorAll("#modes [data-mode]")[Number(k) - 1]?.click();
    return;
  }
  if (e.altKey && k.toLowerCase() === "t") {
    e.preventDefault();
    const list = visible(LEFT_SEL);
    focusAt(list, Math.max(0, list.findIndex((el) => el.classList.contains("selected"))));
    return;
  }
  if (e.altKey && k.toLowerCase() === "v") {
    e.preventDefault();
    content.querySelector(`#view [data-view="${state.view === "grid" ? "list" : "grid"}"]`).click();
    return;
  }
  if (k === "PageDown" || k === "PageUp") { e.preventDefault(); stepCategory(k === "PageDown" ? 1 : -1); return; }

  if (t.id === "search") {
    if (k === "ArrowDown") { e.preventDefault(); focusAt(visible(ITEM_SEL), 0); }
    else if (k === "Enter") {
      e.preventDefault();
      visible(ITEM_SEL)[0]?.click();
      t.select();   // the next letters start a new search
    } else if (k === "Escape") {
      if (t.value) { t.value = ""; state.search = ""; renderMenu(); } else t.blur();
    }
    return;
  }
  if (isField(t) || e.ctrlKey || e.metaKey || e.altKey) return;

  // arrows inside the menu or the tables
  if (k.startsWith("Arrow")) {
    const inItems = t.closest?.("#items [data-item]");
    const inLeft = t.closest?.("#left [data-table], #left [data-order], #left #new-order");
    if (inItems || inLeft) {
      e.preventDefault();
      const list = visible(inItems ? ITEM_SEL : LEFT_SEL);
      if (!moveIn(list, inItems || inLeft, k) && inItems) focusSearch();
    }
    return;
  }
  if ((k === "Enter" || k === " ") && t.matches?.("[data-table], [data-order]")) { e.preventDefault(); t.click(); return; }
  if (k === "?") { e.preventDefault(); shortcutsHelp(); return; }
  if (k === "/") { e.preventDefault(); focusSearch(); return; }
  if (k === "+" || k === "=") { e.preventDefault(); lastLine("[data-inc]"); return; }
  if (k === "-") { e.preventDefault(); lastLine("[data-dec]"); return; }
  if (k === "Delete") {
    const rows = content.querySelectorAll("#cart .cart-line.new [data-remove]");
    if (rows.length) { e.preventDefault(); rows[rows.length - 1].click(); }
    return;
  }
  if (k === "Escape") { t.blur?.(); return; }
  // any other letter or digit starts a search
  if (k.length === 1 && /[\p{L}\p{N}]/u.test(k)) { e.preventDefault(); focusSearch(k); }
});
