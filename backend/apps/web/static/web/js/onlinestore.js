// Online store: orders from the restaurant's order site, its settings and brand, and per-branch hours,
// holidays, delivery areas and a "pause orders" switch.
import {
  api, apiAll, badge, boot, confirmBox, dt, esc, formHtml, formModal, modal, money, onActions, readForm, showError,
  tableHtml, toast,
} from "./core.js";

const { user, content, branch } = await boot({ roles: ["owner", "manager"], needsBranch: true });
const OWNER = user.role === "owner";
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function tabs(names, onChange) {
  const wrap = document.createElement("div");
  const want = location.hash.slice(1);
  const first = names.some(([k]) => k === want) ? want : names[0][0];
  wrap.innerHTML = `<div class="tabs">${names.map(([k, l]) => `<button class="tab" data-tab="${k}">${esc(l)}</button>`).join("")}</div><div data-pane></div>`;
  const pane = wrap.querySelector("[data-pane]");
  const show = (key) => {
    wrap.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === key));
    history.replaceState(null, "", `#${key}`);
    pane.innerHTML = `<div class="loading">Loading…</div>`;
    onChange(key, pane).catch(showError);
  };
  wrap.querySelectorAll(".tab").forEach((t) => { t.onclick = () => show(t.dataset.tab); });
  show(first);
  return wrap;
}

const settings = await api("/store/settings/");
content.innerHTML = `
  <div class="toolbar"><p class="muted" style="margin:0;max-width:760px">Your own ordering website: guests order takeaway or delivery and pay cash or online.
    New orders appear on the POS under <strong>🔔 Guests</strong>.</p><div class="spacer"></div>
    ${badge(settings.is_enabled ? "active" : "inactive", settings.is_enabled ? "Taking orders" : "Turned off")}
    <a class="btn btn-sm" href="${esc(settings.site_url)}" target="_blank" rel="noopener">Open the order site ↗</a></div>`;
content.append(tabs([["orders", "Orders"], ["branch", `This branch: ${branch.name}`], ["settings", "Settings & brand"]], async (key, pane) => {
  if (key === "orders") return ordersTab(pane);
  if (key === "branch") return branchTab(pane);
  return settingsTab(pane);
}));

// ================================================================ Orders ==
const STATUS_BADGE = { pending: "pending", accepted: "completed", rejected: "cancelled", cancelled: "inactive", awaiting_payment: "draft" };

async function ordersTab(pane) {
  const status = new URLSearchParams(location.search).get("status") || "";
  const rows = await apiAll("/web-orders/", { status });
  pane.innerHTML = `<section class="card"><div class="card-head"><h2>Online orders</h2><div class="actions">
      <select id="wo-status" style="width:auto">${[["", "All (paid or cash)"], ["pending", "Waiting"], ["accepted", "Accepted"],
        ["rejected", "Rejected"], ["awaiting_payment", "Payment not finished"], ["cancelled", "Payment failed"]]
        .map(([v, l]) => `<option value="${v}" ${v === status ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></div></div>
    <div id="wo-list">${tableHtml([
      { label: "Order", render: (w) => `<strong>${esc(w.code)}</strong>`, sort: (w) => w.id },
      { label: "Time", render: (w) => dt(w.created_at), sort: (w) => w.created_at },
      { label: "Type", render: (w) => esc(w.order_type === "delivery" ? `Delivery${w.zone_name ? ` · ${w.zone_name}` : ""}` : "Takeaway") },
      { label: "Customer", render: (w) => `${esc(w.customer_name)}<div class="muted small">${esc(w.customer_phone)}</div>` },
      { label: "Total", cls: "num", render: (w) => money(w.total), sort: (w) => Number(w.total) },
      { label: "Payment", render: (w) => `${esc(w.payment === "online" ? "Online" : "Cash")} ${w.payment_status !== "unpaid" ? badge(w.payment_status === "paid" ? "paid" : w.payment_status === "refunded" ? "inactive" : "overdue", w.payment_status_display) : ""}` },
      { label: "Status", render: (w) => `${badge(STATUS_BADGE[w.status] || w.status, w.status_display)}${w.order_number ? `<div class="muted small">POS #${esc(w.order_number)}</div>` : ""}` },
      { label: "", cls: "actions", render: (w) => `<button class="btn btn-sm" data-act="view">View</button>
        ${w.status === "pending" ? `<button class="btn btn-sm btn-success" data-act="accept">Accept</button><button class="btn btn-sm btn-danger" data-act="reject">Reject</button>` : ""}
        ${w.payment_status === "refund_due" ? `<button class="btn btn-sm" data-act="refunded">Mark refunded</button>` : ""}` },
    ], rows, "No online orders yet. Share the link to your order site with your guests.")}</div></section>`;
  pane.querySelector("#wo-status").onchange = (e) => {
    const u = new URL(location.href);
    if (e.target.value) u.searchParams.set("status", e.target.value); else u.searchParams.delete("status");
    history.replaceState(null, "", u);
    ordersTab(pane).catch(showError);
  };
  onActions(pane, rows, {
    view: (w) => viewOrder(w),
    accept: async (w) => { await api(`/web-orders/${w.id}/accept/`, { method: "POST" }); toast(`${w.code}: sent to the kitchen.`, "success"); ordersTab(pane); },
    reject: (w) => rejectOrder(w, () => ordersTab(pane)),
    refunded: async (w) => {
      if (!(await confirmBox(`Did you give ${money(w.total)} back to ${w.customer_name} from the payment gateway's panel?`, { ok: "Yes, refunded" }))) return;
      await api(`/web-orders/${w.id}/refunded/`, { method: "POST" });
      ordersTab(pane);
    },
  });
}

function rejectOrder(w, done) {
  formModal({
    title: `Reject online order ${w.code}`, submit: "Reject",
    intro: w.payment_status === "paid" ? "It was paid online: give the money back from the payment gateway's panel, then mark it refunded here." : "",
    fields: [{ name: "reason", label: "Reason shown to the customer", full: true, placeholder: "e.g. We do not deliver that far" }],
    onSubmit: async (d) => { await api(`/web-orders/${w.id}/reject/`, { method: "POST", body: d }); done(); },
  });
}

function viewOrder(w) {
  const row = (l, v) => (Number(v) ? `<div class="s-row"><span>${esc(l)}</span><span>${money(v)}</span></div>` : "");
  const body = document.createElement("div");
  body.innerHTML = `<p><strong>${esc(w.customer_name)}</strong> · <a href="tel:${esc(w.customer_phone)}">${esc(w.customer_phone)}</a><br>
      ${w.delivery_address ? `📍 ${esc(w.delivery_address)}${w.zone_name ? ` (${esc(w.zone_name)})` : ""}<br>` : ""}
      <span class="muted">${esc(w.branch_name)} · ${dt(w.created_at)} · ${esc(w.order_type === "delivery" ? "Delivery" : "Takeaway")}</span></p>
    <ul>${w.items.map((l) => `<li>${l.quantity} × ${esc(l.name)}${l.extras?.length ? ` <span class="muted">+ ${esc(l.extras.join(", "))}</span>` : ""}
      ${l.notes ? ` <em class="muted">“${esc(l.notes)}”</em>` : ""} <span class="muted">· ${money(Number(l.unit_price) * l.quantity)}</span></li>`).join("")}</ul>
    ${w.note ? `<p>Note: ${esc(w.note)}</p>` : ""}
    <div class="s-bill">${row("Subtotal", w.subtotal)}${row("VAT", w.tax_amount)}${row("Service charge", w.service_charge_amount)}${row("Delivery fee", w.delivery_fee)}
      <div class="s-row s-total"><span>Total</span><strong>${money(w.total)}</strong></div></div>
    <p>${esc(w.payment_display)} · ${esc(w.payment_status_display)}${w.gateway_ref ? ` <span class="muted mono">(${esc(w.gateway)} ${esc(w.gateway_ref)})</span>` : ""}</p>
    ${w.reject_reason ? `<p class="muted">Rejected: ${esc(w.reject_reason)}</p>` : ""}
    ${w.handled_by_name ? `<p class="muted small">${esc(w.status_display)} by ${esc(w.handled_by_name)} · ${dt(w.handled_at)}</p>` : ""}`;
  modal({ title: `Online order ${w.code}`, body, actions: [{ label: "Close" }] });
}

// ================================================================ Branch ==
async function branchTab(pane) {
  const [bs, zones, closures] = await Promise.all([api("/store/branch/"), api("/store/zones/"), api("/store/closures/")]);
  const st = bs.status;
  pane.innerHTML = `
    <div class="grid" style="grid-template-columns:minmax(0,1fr) minmax(0,1fr)">
      <section class="card"><div class="card-head"><h2>Right now</h2></div><div class="card-body">
        <p>${badge(st.open ? "active" : "inactive", st.open ? "Open for online orders" : "Not taking online orders")}
          ${!st.open && st.reason ? ` <span class="muted">${esc(st.reason)}</span>` : ""}${st.next_open ? ` <span class="muted">· opens ${esc(st.next_open)}</span>` : ""}</p>
        <p class="muted small">Kitchen too busy? Pause new online orders for a while; they open again by themselves.</p>
        <div class="actions" style="display:flex;gap:6px;flex-wrap:wrap">
          ${[15, 30, 60].map((m) => `<button class="btn btn-sm" data-pause="${m}">Pause ${m} min</button>`).join("")}
          ${bs.paused_until ? `<button class="btn btn-sm btn-primary" data-pause="0">Take orders again</button>` : ""}</div>
        <form id="bs-form" style="margin-top:14px">${formHtml([
          { name: "is_enabled", label: "This branch takes online orders", type: "checkbox" },
          { name: "takeaway", label: "Takeaway (customer picks up)", type: "checkbox" },
          { name: "delivery", label: "Delivery (needs at least one delivery area)", type: "checkbox" },
        ], bs)}<button class="btn btn-primary btn-sm">Save</button></form>
      </div></section>
      <section class="card"><div class="card-head"><h2>Opening hours</h2></div><div class="card-body">
        <p class="muted small">Online orders are taken only in these hours. A closing time before the opening time runs past midnight (e.g. 18:00 – 02:00).</p>
        <form id="hours"><div class="hours-grid">${bs.hours.map((h, i) => `<div class="hours-row" data-day="${i}">
          <span>${esc(DAYS[i])}</span>
          <input type="time" name="open" value="${esc(h.open)}" aria-label="${esc(DAYS[i])} opens" ${h.closed ? "disabled" : ""}>
          <input type="time" name="close" value="${esc(h.close)}" aria-label="${esc(DAYS[i])} closes" ${h.closed ? "disabled" : ""}>
          <label class="small"><input type="checkbox" name="closed" ${h.closed ? "checked" : ""}> Closed</label></div>`).join("")}</div>
        <div style="display:flex;gap:8px;margin-top:8px"><button class="btn btn-primary btn-sm">Save hours</button>
          <button type="button" class="btn btn-sm" id="copy-mon">Copy Monday to all days</button></div></form>
      </div></section>
    </div>
    <section class="card"><div class="card-head"><h2>Delivery areas</h2><div class="actions"><button class="btn btn-sm btn-primary" id="new-zone">+ Area</button></div></div>
      <div id="zones">${tableHtml([
        { label: "Area", render: (z) => `<strong>${esc(z.name)}</strong>` },
        { label: "Delivery fee", cls: "num", render: (z) => money(z.fee) },
        { label: "Minimum order", cls: "num", render: (z) => (Number(z.min_order) ? money(z.min_order) : "—") },
        { label: "Usual delivery time", render: (z) => `${z.eta_minutes} min` },
        { label: "Status", render: (z) => badge(z.is_active ? "active" : "inactive") },
        { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-danger" data-act="del">×</button>` },
      ], zones, "No delivery areas yet: add the areas you deliver to, with their fee.", { search: false })}</div></section>
    <section class="card"><div class="card-head"><h2>Holidays and closed days</h2><div class="actions"><button class="btn btn-sm btn-primary" id="new-closure">+ Closed day</button></div></div>
      <div id="closures">${tableHtml([
        { label: "Date", render: (c) => esc(c.date), sort: (c) => c.date },
        { label: "Reason", render: (c) => esc(c.reason || "—") },
        { label: "", cls: "actions", render: () => `<button class="btn btn-sm btn-danger" data-act="del">×</button>` },
      ], closures, "No closed days coming up.", { search: false })}</div></section>`;

  const reload = () => branchTab(pane).catch(showError);
  pane.querySelectorAll("[data-pause]").forEach((b) => {
    b.onclick = async () => {
      try { await api("/store/branch/", { method: "POST", body: { minutes: Number(b.dataset.pause) } }); toast(Number(b.dataset.pause) ? "Online orders paused." : "Taking online orders again.", "success"); reload(); } catch (e) { showError(e); }
    };
  });
  const flagFields = [{ name: "is_enabled", type: "checkbox" }, { name: "takeaway", type: "checkbox" }, { name: "delivery", type: "checkbox" }];
  pane.querySelector("#bs-form").onsubmit = async (ev) => {
    ev.preventDefault();
    try { await api("/store/branch/", { method: "PATCH", body: readForm(ev.target, flagFields) }); toast("Saved.", "success"); reload(); } catch (e) { showError(e); }
  };
  const hours = pane.querySelector("#hours");
  hours.querySelectorAll("[name=closed]").forEach((c) => {
    c.onchange = () => c.closest(".hours-row").querySelectorAll("input[type=time]").forEach((x) => { x.disabled = c.checked; });
  });
  pane.querySelector("#copy-mon").onclick = () => {
    const rows = [...hours.querySelectorAll(".hours-row")];
    const [o, c, x] = ["open", "close", "closed"].map((n) => rows[0].querySelector(`[name=${n}]`));
    rows.slice(1).forEach((r) => {
      r.querySelector("[name=open]").value = o.value;
      r.querySelector("[name=close]").value = c.value;
      r.querySelector("[name=closed]").checked = x.checked;
      r.querySelectorAll("input[type=time]").forEach((t) => { t.disabled = x.checked; });
    });
  };
  hours.onsubmit = async (ev) => {
    ev.preventDefault();
    const body = { hours: [...hours.querySelectorAll(".hours-row")].map((r) => ({
      open: r.querySelector("[name=open]").value, close: r.querySelector("[name=close]").value, closed: r.querySelector("[name=closed]").checked })) };
    try { await api("/store/branch/", { method: "PATCH", body }); toast("Opening hours saved.", "success"); reload(); } catch (e) { showError(e); }
  };

  const zoneFields = [
    { name: "name", label: "Area", required: true, placeholder: "e.g. Gulshan 1" },
    { name: "fee", label: "Delivery fee", type: "number", step: "0.01", min: 0, value: 0 },
    { name: "min_order", label: "Minimum order (0 = none)", type: "number", step: "0.01", min: 0, value: 0 },
    { name: "eta_minutes", label: "Usual delivery time (minutes)", type: "number", min: 1, value: 45 },
    { name: "sort_order", label: "Order in the list", type: "number", min: 0, value: 0 },
    { name: "is_active", label: "In use", type: "checkbox", value: true },
  ];
  const editZone = (z) => formModal({
    title: z ? `Delivery area: ${z.name}` : "New delivery area", fields: zoneFields, values: z || {},
    onSubmit: async (d) => { await api(z ? `/store/zones/${z.id}/` : "/store/zones/", { method: z ? "PATCH" : "POST", body: d }); reload(); },
  });
  pane.querySelector("#new-zone").onclick = () => editZone(null);
  onActions(pane.querySelector("#zones"), zones, {
    edit: editZone,
    del: async (z) => {
      if (!(await confirmBox(`Delete the delivery area ${z.name}?`, { danger: true, ok: "Delete" }))) return;
      await api(`/store/zones/${z.id}/`, { method: "DELETE" });
      reload();
    },
  });
  pane.querySelector("#new-closure").onclick = () => formModal({
    title: "Closed day", fields: [{ name: "date", label: "Date", type: "date", required: true },
      { name: "reason", label: "Reason (shown to guests)", placeholder: "e.g. Eid holiday" }],
    onSubmit: async (d) => { await api("/store/closures/", { method: "POST", body: d }); reload(); },
  });
  onActions(pane.querySelector("#closures"), closures, {
    del: async (c) => { await api(`/store/closures/${c.id}/`, { method: "DELETE" }); reload(); },
  });
}

// ============================================================== Settings ==
async function settingsTab(pane) {
  const s = await api("/store/settings/");
  const fields = [
    { type: "heading", label: "Ordering" },
    { name: "is_enabled", label: "Take orders on the order site", type: "checkbox" },
    { name: "auto_accept", label: "Send orders to the kitchen at once (no staff check)", type: "checkbox" },
    { name: "takeaway", label: "Takeaway", type: "checkbox" },
    { name: "delivery", label: "Delivery", type: "checkbox" },
    { name: "min_order", label: "Minimum order (0 = none)", type: "number", step: "0.01", min: 0 },
    { name: "prep_minutes", label: "Usual time to get an order ready (minutes)", type: "number", min: 1 },
    { type: "heading", label: "Payment" },
    { name: "pay_on_delivery", label: "Cash on delivery / pay at pickup", type: "checkbox" },
    { name: "pay_online", label: "Online payment (bKash, Nagad, Rocket, cards) through SSLCommerz", type: "checkbox" },
    { name: "sslcommerz_store_id", label: "SSLCommerz store id", help: "Your own merchant account: the money goes to you." },
    { name: "sslcommerz_store_password", label: "SSLCommerz store password", type: "password", autocomplete: "new-password",
      placeholder: s.sslcommerz_password_set ? "Saved (type to change)" : "", help: "Kept on the server; never shown again." },
    { name: "sslcommerz_sandbox", label: "SSLCommerz test mode (sandbox)", type: "checkbox" },
    { type: "heading", label: "Brand" },
    { name: "tagline", label: "Tagline", placeholder: "e.g. Wood-fired pizza in Gulshan" },
    { name: "brand_color", label: "Brand colour", type: "color" },
    { name: "notice", label: "Banner on top (optional)", full: true, placeholder: "e.g. Free delivery on orders over 1000 this week" },
    { name: "about", label: "About us (shown at the bottom)", type: "textarea", rows: 2 },
  ];
  const img = (label, key) => `<div class="s-imgbox"><div class="muted small">${esc(label)}</div>
    ${s[key] ? `<img src="${esc(s[key])}" alt="">` : `<div class="empty small">None</div>`}
    ${OWNER ? `<div style="display:flex;gap:6px;margin-top:6px"><label class="btn btn-sm">Upload…<input type="file" accept="image/*" data-img="${key}" hidden></label>
      ${s[key] ? `<button class="btn btn-sm btn-danger" data-remove="${key}">Remove</button>` : ""}</div>` : ""}</div>`;
  pane.innerHTML = `<div class="grid" style="grid-template-columns:minmax(0,2fr) minmax(0,1fr)">
    <section class="card"><div class="card-head"><h2>Settings</h2></div><div class="card-body">
      <form id="st-form">${formHtml(fields, { ...s, sslcommerz_store_password: "" })}
        ${OWNER ? `<button class="btn btn-primary">Save</button>` : `<p class="muted small">Only the owner can change these.</p>`}</form></div></section>
    <div>
      <section class="card"><div class="card-head"><h2>Your order site</h2></div><div class="card-body s-share">
        <div class="qr-img">${s.site_qr}</div>
        <p class="mono small" style="word-break:break-all">${esc(s.site_url)}</p>
        <div style="display:flex;gap:6px;justify-content:center"><button class="btn btn-sm" id="copy-link">Copy link</button>
          <a class="btn btn-sm" href="${esc(s.site_url)}" target="_blank" rel="noopener">Open ↗</a></div>
        <p class="muted small">Put this link on Facebook, Google Maps and your flyers. Online payment: ${esc(s.gateway || "off")}${s.gateway === "Test gateway" ? " (development only, no real money)" : ""}.</p>
      </div></section>
      <section class="card"><div class="card-head"><h2>Logo and cover photo</h2></div><div class="card-body">
        ${img("Logo (square)", "logo")}${img("Cover photo (wide)", "cover")}</div></section>
    </div></div>`;
  const form = pane.querySelector("#st-form");
  if (!OWNER) form.querySelectorAll("input, textarea, select").forEach((el) => { el.disabled = true; });
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const d = readForm(form, fields);
    if (!d.sslcommerz_store_password) delete d.sslcommerz_store_password;
    try { await api("/store/settings/", { method: "PATCH", body: d }); toast("Saved.", "success"); settingsTab(pane); } catch (e) { showError(e); }
  };
  pane.querySelector("#copy-link").onclick = async () => {
    try { await navigator.clipboard.writeText(s.site_url); toast("Link copied.", "success"); } catch { toast(s.site_url); }
  };
  pane.querySelectorAll("[data-img]").forEach((input) => {
    input.onchange = async () => {
      const file = input.files[0];
      if (!file) return;
      if (file.size > 2 * 1024 * 1024) return toast("Use a picture under 2 MB.", "error");
      const fd = new FormData();
      fd.append(input.dataset.img, file);
      try { await api("/store/settings/", { method: "PATCH", body: fd }); toast("Picture saved.", "success"); settingsTab(pane); } catch (e) { showError(e); }
    };
  });
  pane.querySelectorAll("[data-remove]").forEach((b) => {
    b.onclick = async () => {
      try { await api("/store/settings/", { method: "PATCH", body: { [`remove_${b.dataset.remove}`]: true } }); settingsTab(pane); } catch (e) { showError(e); }
    };
  });
}
