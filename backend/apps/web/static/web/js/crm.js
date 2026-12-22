// CRM & loyalty pages: overview, customers, reservations, coupons & offers, campaigns, feedback, loyalty setup.
import {
  api, apiAll, badge, boot, card, confirmBox, dateOnly, dt, esc, formModal, modal, money, onActions,
  showError, tableHtml, toast, today,
} from "./core.js";

const page = document.body.dataset.page;
const FRONT_DESK = { "crm-customers": 1, "crm-reservations": 1 };
const roles = FRONT_DESK[page] ? ["owner", "manager", "cashier"] : ["owner", "manager"];
const { user, content, branches, branch } = await boot({ roles, needsBranch: page === "crm-reservations" });
const ADMIN = ["owner", "manager"].includes(user.role);
const OWNER = user.role === "owner";

if (!(user.modules || []).includes("crm")) {
  content.innerHTML = `<div class="card card-body notice warn">CRM & loyalty is not part of your plan.</div>`;
  throw new Error("crm module missing");
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const AUDIENCE = { all: "All customers", tier: "A membership tier", inactive: "Not seen for a while",
  birthday_month: "Birthday this month", new: "New (last 30 days)" };
const RES_STATUS = { booked: ["blue", "Booked"], confirmed: ["green", "Confirmed"], seated: ["brand", "Seated"],
  completed: ["", "Completed"], cancelled: ["red", "Cancelled"], no_show: ["orange", "No-show"] };
const stars = (n) => (n ? `<span class="stars" title="${n} of 5">${"★".repeat(n)}<span class="muted">${"★".repeat(5 - n)}</span></span>` : "—");
const num = (v) => Number(v || 0).toLocaleString();
const tierBadge = (c) => (c.tier_name ? `<span class="badge" style="background:${esc(c.tier_color)}22;color:${esc(c.tier_color)}">${esc(c.tier_name)}</span>` : "");
const time = (v) => new Date(v).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

// The page title is in the top bar; this is the intro line and the page's buttons.
function header(_title, sub, actions = "") {
  return `<div class="toolbar"><p class="muted" style="margin:0;max-width:760px">${sub || ""}</p><div class="spacer"></div>${actions}</div>`;
}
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

// ================================================================ Overview ==
async function overviewPage() {
  const d = await api("/crm/overview/");
  const stat = (label, value, hint = "") =>
    `<div class="card stat"><div class="label">${esc(label)}</div><div class="value">${value}</div><div class="hint">${hint}</div></div>`;
  const tierTotal = d.tiers.reduce((s, t) => s + t.customers, 0) || 1;
  content.innerHTML = header("Customers & loyalty", "Who your guests are, what keeps them coming back.",
    OWNER ? `<button class="btn" id="jobs">Send due messages now</button>` : "") + `
    <div class="grid grid-4">
      ${stat("Customers", num(d.customers), `${num(d.new_this_month)} new this month`)}
      ${stat("Active (90 days)", num(d.active_90_days), `${d.customers ? Math.round((d.active_90_days / d.customers) * 100) : 0}% of all`)}
      ${stat("Points to be used", num(d.points_outstanding), "owed to customers")}
      ${stat("Rating", d.ratings ? `${d.rating} ★` : "—", `${num(d.ratings)} rating(s)`)}
    </div>
    <div class="grid grid-4" style="margin-top:16px">
      ${stat("Orders with a customer", `${num(d.orders_with_customer)}<span class="muted small"> / ${num(d.orders_this_month)}</span>`, "this month")}
      ${stat("Points used", money(d.points_discount_month), "discount this month")}
      ${stat("Coupons & offers", money(d.coupon_discount_month), "discount this month")}
      ${stat("Bookings ahead", num(d.upcoming_bookings), `${num(d.birthdays_this_month)} birthday(s) this month`)}
    </div>
    <div class="grid grid-2" style="margin-top:16px">
      ${card("Top customers", tableHtml([
        { label: "Customer", render: (c) => `<a href="/app/crm/customers/#${c.id}">${esc(c.name || c.phone)}</a> ${tierBadge(c)}<div class="muted small">${esc(c.phone)}</div>` },
        { label: "Visits", cls: "num", render: (c) => c.visits },
        { label: "Spent", cls: "num", render: (c) => money(c.total_spend), sort: (c) => c.total_spend },
        { label: "Points", cls: "num", render: (c) => num(c.points) },
      ], d.top_customers, "No customers yet. They are added at the POS by phone number.", { plain: true }))}
      ${card("Membership tiers", d.tiers.length ? `<div class="tier-bars">${d.tiers.map((t) => `
        <div class="tier-bar"><span><i style="background:${esc(t.color)}"></i>${esc(t.name)}</span>
          <div class="bar"><div style="width:${(t.customers / tierTotal) * 100}%;background:${esc(t.color)}"></div></div>
          <strong>${num(t.customers)}</strong></div>`).join("")}</div>`
        : `<div class="empty">No tiers yet. <a href="/app/crm/loyalty/">Set up loyalty</a></div>`)}
    </div>`;
  content.querySelector("#jobs")?.addEventListener("click", async () => {
    try {
      const r = await api("/crm/run-jobs/", { method: "POST" });
      toast(`Sent: ${r.campaigns} campaign(s), ${r.birthdays} birthday offer(s), ${r.reminders} booking reminder(s).`, "success");
    } catch (e) { showError(e); }
  });
}

// ================================================================ Customers ==
const CUSTOMER_FIELDS = [
  { name: "phone", label: "Phone", required: true, placeholder: "01XXXXXXXXX" },
  { name: "name", label: "Name" },
  { name: "email", label: "Email", type: "email" },
  { name: "birthday", label: "Birthday", type: "date", nullable: true },
  { name: "anniversary", label: "Anniversary", type: "date", nullable: true },
  { name: "marketing_opt_in", label: "Agrees to receive offers (SMS / email)", type: "checkbox", value: true },
  { name: "address", label: "Address", type: "textarea", rows: 2 },
  { name: "notes", label: "Notes (allergies, favourite table…)", type: "textarea", rows: 2 },
];

async function customersPage() {
  content.innerHTML = header("Customers", "Found by phone number at the POS, bookings and the rating page.",
    `<button class="btn btn-primary" id="add">+ Customer</button>`) + `<div class="card"><div class="card-body">
      <div class="toolbar"><input id="q" placeholder="Search name, phone or email…" style="max-width:300px">
      <select id="tier" style="max-width:180px"><option value="">All tiers</option></select></div>
      <div id="list"><div class="loading">Loading…</div></div></div></div>`;
  const tiers = await apiAll("/crm/tiers/");
  content.querySelector("#tier").innerHTML += tiers.map((t) => `<option value="${t.id}">${esc(t.name)}</option>`).join("");
  let timer;
  const load = async () => {
    const q = content.querySelector("#q").value.trim();
    const rows = await apiAll("/crm/customers/", { search: q, tier: content.querySelector("#tier").value, ordering: "-last_visit_at" });
    const box = content.querySelector("#list");
    box.innerHTML = tableHtml([
      { label: "Customer", render: (c) => `<a href="#" data-act="open"><strong>${esc(c.name || "—")}</strong></a> ${tierBadge(c)}<div class="muted small">${esc(c.phone)}${c.email ? " · " + esc(c.email) : ""}</div>`, sort: (c) => c.name },
      { label: "Visits", cls: "num", render: (c) => c.visits },
      { label: "Spent", cls: "num", render: (c) => money(c.total_spend), sort: (c) => Number(c.total_spend) },
      { label: "Points", cls: "num", render: (c) => num(c.points), sort: (c) => c.points },
      { label: "Last visit", render: (c) => (c.last_visit_at ? dateOnly(c.last_visit_at) : "—"), sort: (c) => c.last_visit_at || "" },
      { label: "Birthday", render: (c) => (c.birthday ? new Date(c.birthday + "T00:00").toLocaleDateString([], { day: "numeric", month: "short" }) : "—"), sort: (c) => (c.birthday || "").slice(5) },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button>` },
    ], rows, q ? "No customer matches." : "No customers yet. They are added at the POS by phone number.", { search: false });
    onActions(box, rows, { open: (c) => customerCard(c.id, load), edit: (c) => editCustomer(c, load) });
  };
  content.querySelector("#q").oninput = () => { clearTimeout(timer); timer = setTimeout(() => load().catch(showError), 300); };
  content.querySelector("#tier").onchange = () => load().catch(showError);
  content.querySelector("#add").onclick = () => editCustomer(null, load);
  await load();
  const id = Number(location.hash.slice(1));
  if (id) customerCard(id, load);
}

function editCustomer(c, done) {
  formModal({
    title: c ? `Edit ${c.name || c.phone}` : "New customer", fields: CUSTOMER_FIELDS, values: c || {},
    onSubmit: async (d) => {
      await api(c ? `/crm/customers/${c.id}/` : "/crm/customers/", { method: c ? "PATCH" : "POST", body: d });
      toast("Customer saved.", "success");
      await done();
    },
  });
}

async function customerCard(id, reload) {
  const [c, h] = await Promise.all([api(`/crm/customers/${id}/`), api(`/crm/customers/${id}/history/`)]);
  const dlg = modal({
    title: c.name || c.phone, wide: true,
    body: `<div class="mini-stats">
        <div><span class="muted small">Points</span><strong>${num(c.points)}</strong></div>
        <div><span class="muted small">Visits</span><strong>${c.visits}</strong></div>
        <div><span class="muted small">Total spent</span><strong>${money(c.total_spend)}</strong></div>
        <div><span class="muted small">Average bill</span><strong>${money(h.average_bill)}</strong></div>
      </div>
      <p class="muted">${esc(c.phone)}${c.email ? " · " + esc(c.email) : ""} ${tierBadge(c)}
        ${c.birthday ? ` · Birthday ${esc(c.birthday.slice(5))}` : ""}${c.first_visit_at ? ` · Customer since ${dateOnly(c.first_visit_at)}` : ""}
        ${c.marketing_opt_in ? "" : ` · ${badge("orange", "No offers")}`}</p>
      ${c.notes ? `<div class="notice">${esc(c.notes)}</div>` : ""}
      <h3>Favourite items</h3>
      ${h.favourites.length ? `<div class="choice-list">${h.favourites.map((f) => `<span class="choice">${esc(f.name)} <strong>× ${num(f.quantity)}</strong></span>`).join("")}</div>` : `<p class="muted">No orders yet.</p>`}
      <h3 style="margin-top:16px">Orders</h3>
      ${tableHtml([
        { label: "Order", render: (o) => `#${esc(o.number)}` },
        { label: "Date", render: (o) => dateOnly(o.date) },
        { label: "Branch", render: (o) => esc(o.branch) },
        { label: "Status", render: (o) => badge(o.status) },
        { label: "Points", cls: "num", render: (o) => (o.points_earned ? `+${o.points_earned}` : "") + (Number(o.points_discount) ? ` <span class="muted">used ${money(o.points_discount)}</span>` : "") },
        { label: "Total", cls: "num", render: (o) => money(o.total) },
      ], h.orders, "No orders yet.", { plain: true })}
      <h3 style="margin-top:16px">Points history</h3>
      ${tableHtml([
        { label: "Date", render: (p) => dt(p.created_at) },
        { label: "What", render: (p) => `${badge(p.kind === "earn" ? "green" : p.kind === "redeem" ? "blue" : "", p.kind)} ${esc(p.note)}${p.by ? ` <span class="muted small">by ${esc(p.by)}</span>` : ""}` },
        { label: "Points", cls: "num", render: (p) => (p.points > 0 ? "+" : "") + p.points },
        { label: "Balance", cls: "num", render: (p) => num(p.balance_after) },
      ], h.points, "No points yet.", { plain: true })}
      ${h.feedback.length ? `<h3 style="margin-top:16px">Ratings</h3>${h.feedback.map((f) => `<p>${stars(f.rating)} <span class="muted small">${dateOnly(f.submitted_at)} · #${esc(f.order_number)}</span><br>${esc(f.comment)}</p>`).join("")}` : ""}`,
    actions: [
      ...(ADMIN ? [{ label: "Add / take points", onClick: () => { adjustPoints(c, () => { reload(); customerCard(id, reload); }); } }] : []),
      { label: "Edit", onClick: () => { editCustomer(c, async () => { await reload(); customerCard(id, reload); }); } },
      { label: "Close", kind: "primary" },
    ],
  });
  return dlg;
}

function adjustPoints(c, done) {
  formModal({
    title: `Points for ${c.name || c.phone}`, intro: `Now ${num(c.points)} points. Use a minus to take points away.`,
    fields: [{ name: "points", label: "Points", type: "number", required: true }, { name: "note", label: "Reason", required: true, full: true }],
    onSubmit: async (d) => {
      await api(`/crm/customers/${c.id}/adjust-points/`, { method: "POST", body: { points: Number(d.points), note: d.note } });
      toast("Points updated.", "success");
      done();
    },
  });
}

// ================================================================ Reservations ==
async function reservationsPage() {
  let day = sessionStorage.getItem("rms_res_day") || today();
  const tables = await apiAll("/tables/", { is_active: true });
  content.innerHTML = header("Reservations", `Table bookings for ${esc(branch.name)}. Guests get an SMS reminder before their time.`,
    `<button class="btn btn-primary" id="add">+ Booking</button>`) + `<div class="card"><div class="card-body">
      <div class="toolbar"><button class="btn btn-sm" id="prev">‹</button><input type="date" id="day" value="${day}" style="max-width:170px">
      <button class="btn btn-sm" id="next">›</button><button class="btn btn-sm btn-ghost" id="today">Today</button>
      <span class="spacer"></span><span class="muted small" id="count"></span></div>
      <div id="list"><div class="loading">Loading…</div></div></div></div>`;
  const dayInput = content.querySelector("#day");
  const shift = (n) => { const d = new Date(day + "T00:00"); d.setDate(d.getDate() + n); setDay(d.toLocaleDateString("sv")); };
  const setDay = (v) => { day = v; sessionStorage.setItem("rms_res_day", v); if (dayInput._flatpickr) dayInput._flatpickr.setDate(v, false); else dayInput.value = v; load().catch(showError); };
  const load = async () => {
    const rows = (await apiAll("/crm/reservations/", { date: day, ordering: "starts_at" }))
      .sort((a, b) => a.starts_at.localeCompare(b.starts_at));
    const active = rows.filter((r) => ["booked", "confirmed", "seated"].includes(r.status));
    content.querySelector("#count").textContent = `${active.length} booking(s), ${active.reduce((s, r) => s + r.party_size, 0)} guests`;
    const box = content.querySelector("#list");
    const next = { booked: [["confirmed", "Confirm"], ["seated", "Seat"]], confirmed: [["seated", "Seat"]], seated: [["completed", "Done"]] };
    box.innerHTML = tableHtml([
      { label: "Time", render: (r) => `<strong>${time(r.starts_at)}</strong><div class="muted small">${r.duration_minutes} min</div>`, sort: (r) => r.starts_at },
      { label: "Guest", render: (r) => `<strong>${esc(r.name)}</strong> <span class="muted">× ${r.party_size}</span><div class="muted small">${esc(r.phone)}${r.customer_visits ? ` · ${r.customer_visits} visit(s) · ★ ${num(r.customer_points)}` : " · new guest"}</div>` },
      { label: "Table", render: (r) => esc(r.table_name || "—") },
      { label: "Notes", render: (r) => esc([r.notes, r.customer_notes].filter(Boolean).join(" · ")) || "—" },
      { label: "Status", render: (r) => badge(...RES_STATUS[r.status]) + (r.reminder_sent_at ? ` <span class="muted small" title="Reminder sent">✉</span>` : "") },
      { label: "", cls: "actions", render: (r) => (next[r.status] || []).map(([s, l]) => `<button class="btn btn-sm" data-act="set" data-s="${s}">${l}</button>`).join(" ")
        + (["booked", "confirmed"].includes(r.status) ? ` <button class="btn btn-sm btn-ghost" data-act="edit">Edit</button> <button class="btn btn-sm btn-ghost" data-act="no_show">No-show</button> <button class="btn btn-sm btn-ghost" data-act="cancel">Cancel</button>` : "") },
    ], rows, "No bookings on this day.", { search: false, plain: true });
    const setStatus = async (r, s) => { await api(`/crm/reservations/${r.id}/status/`, { method: "POST", body: { status: s } }); await load(); };
    onActions(box, rows, {
      set: (r, btn) => setStatus(r, btn.dataset.s),
      no_show: (r) => setStatus(r, "no_show"),
      cancel: async (r) => { if (await confirmBox(`Cancel ${r.name}'s booking?`, { danger: true, ok: "Cancel booking" })) await setStatus(r, "cancelled"); },
      edit: (r) => editBooking(r, tables, load),
    });
  };
  content.querySelector("#prev").onclick = () => shift(-1);
  content.querySelector("#next").onclick = () => shift(1);
  content.querySelector("#today").onclick = () => setDay(today());
  dayInput.onchange = () => { if (dayInput.value && dayInput.value !== day) setDay(dayInput.value); };
  content.querySelector("#add").onclick = () => editBooking(null, tables, load, day);
  await load();
}

function editBooking(r, tables, done, day) {
  const local = r ? new Date(r.starts_at) : null;
  const pad = (n) => String(n).padStart(2, "0");
  const fields = [
    { name: "phone", label: "Phone", required: true },
    { name: "name", label: "Name", required: true },
    { name: "party_size", label: "Guests", type: "number", min: 1, required: true },
    { name: "table", label: "Table", type: "select", nullable: true, options: [{ value: "", label: "Not chosen yet" }, ...tables.map((t) => ({ value: t.id, label: `${t.name} (${t.capacity} seats)` }))] },
    { name: "date", label: "Date", type: "date", required: true },
    { name: "time", label: "Time", type: "time", required: true },
    { name: "duration_minutes", label: "Minutes", type: "number", min: 15, step: 15 },
    { name: "notes", label: "Notes", type: "textarea", rows: 2 },
  ];
  const values = r ? { ...r, date: local.toLocaleDateString("sv"), time: `${pad(local.getHours())}:${pad(local.getMinutes())}` }
    : { party_size: 2, duration_minutes: 90, date: day || today(), time: "20:00" };
  const dlg = formModal({
    title: r ? `Booking · ${r.name}` : "New booking", fields, values,
    onSubmit: async (d) => {
      const starts = new Date(`${d.date}T${d.time}`);
      const body = { phone: d.phone, name: d.name, party_size: Number(d.party_size), table: d.table || null,
        duration_minutes: Number(d.duration_minutes || 90), notes: d.notes || "", starts_at: starts.toISOString() };
      await api(r ? `/crm/reservations/${r.id}/` : "/crm/reservations/", { method: r ? "PATCH" : "POST", body });
      toast("Booking saved.", "success");
      await done();
    },
  });
  // returning guest: fill the name from the phone number
  const phone = dlg.querySelector("[name=phone]");
  phone.addEventListener("change", async () => {
    const name = dlg.querySelector("[name=name]");
    if (name.value || phone.value.trim().length < 6) return;
    try { const c = await api("/crm/customers/lookup/", { query: { phone: phone.value } }); name.value = c.name || ""; } catch { /* new guest */ }
  });
}

// ================================================================ Coupons & offers ==
async function couponsPage() {
  content.innerHTML = header("Coupons & offers",
    "Coupons have a code the guest gives. Offers have no code: the cashier picks them at the POS when they apply (happy hour, weekday deals, combos).",
    `<button class="btn" id="add-offer">+ Offer</button> <button class="btn btn-primary" id="add-coupon">+ Coupon</button>`);
  const branchOpts = [{ value: "", label: "All branches" }, ...branches.map((b) => ({ value: b.id, label: b.name }))];
  const reload = () => tabsEl.querySelector(".tab.active").click();
  const tabsEl = content.appendChild(tabs([["coupon", "Coupons"], ["offer", "Offers"], ["personal", "Personal (birthday…)"]], async (kind, pane) => {
    const rows = await apiAll("/crm/coupons/", { kind });
    const when = (c) => [
      c.weekdays.length ? c.weekdays.map((d) => WEEKDAYS[d]).join(", ") : "",
      c.start_time ? `${c.start_time.slice(0, 5)}–${c.end_time.slice(0, 5)}` : "",
      c.starts_on || c.ends_on ? `${c.starts_on ? dateOnly(c.starts_on) : "…"} → ${c.ends_on ? dateOnly(c.ends_on) : "…"}` : "",
    ].filter(Boolean).join(" · ") || "Any time";
    pane.innerHTML = card("", tableHtml([
      { label: kind === "offer" ? "Offer" : "Code", render: (c) => `<strong>${esc(c.code || c.name)}</strong>${c.code ? `<div class="muted small">${esc(c.name)}</div>` : ""}${c.customer_name ? `<div class="muted small">for ${esc(c.customer_name)}</div>` : ""}` },
      { label: "Discount", render: (c) => (c.discount_type === "percent" ? `${Number(c.value)}%${c.max_discount ? ` <span class="muted small">up to ${money(c.max_discount)}</span>` : ""}` : money(c.value)) + (Number(c.min_order) ? `<div class="muted small">bill ≥ ${money(c.min_order)}</div>` : "") },
      { label: "When", render: when },
      { label: "Branch", render: (c) => esc(c.branch_name || "All") },
      { label: "Used", cls: "num", render: (c) => `${c.used_count}${c.max_uses ? ` / ${c.max_uses}` : ""}` },
      { label: "Status", render: (c) => (c.is_active ? (c.ends_on && c.ends_on < today() ? badge("expired") : badge("active")) : badge("inactive", "off")) },
      { label: "", cls: "actions", render: (c) => (ADMIN && (!user.branch || c.branch === user.branch.id) ? `<button class="btn btn-sm" data-act="edit">Edit</button> <button class="btn btn-sm btn-ghost" data-act="toggle">${c.is_active ? "Turn off" : "Turn on"}</button>` : "") },
    ], rows, kind === "offer" ? "No offers yet." : kind === "personal" ? "Birthday coupons appear here once sent." : "No coupons yet."));
    onActions(pane, rows, {
      edit: (c) => editCoupon(c, !c.code, branchOpts, reload),
      toggle: async (c) => { await api(`/crm/coupons/${c.id}/`, { method: "PATCH", body: { is_active: !c.is_active } }); reload(); },
    });
  }));
  content.querySelector("#add-coupon").onclick = () => editCoupon(null, false, branchOpts, () => tabsEl.querySelector('.tab[data-tab="coupon"]').click());
  content.querySelector("#add-offer").onclick = () => editCoupon(null, true, branchOpts, () => tabsEl.querySelector('.tab[data-tab="offer"]').click());
}

function editCoupon(c, offer, branchOpts, done) {
  const fields = [
    ...(offer ? [] : [{ name: "code", label: "Code", required: true, placeholder: "e.g. SAVE10" }]),
    { name: "name", label: offer ? "Offer name (shown at the POS)" : "Name", required: true, full: offer },
    { name: "discount_type", label: "Type", type: "select", options: [{ value: "percent", label: "Percent %" }, { value: "flat", label: "Fixed amount" }] },
    { name: "value", label: "Value", type: "number", step: "0.01", min: 0, required: true },
    { name: "max_discount", label: "Most discount (for %)", type: "number", step: "0.01", nullable: true },
    { name: "min_order", label: "Minimum bill", type: "number", step: "0.01" },
    { type: "heading", label: "When it applies" },
    { name: "starts_on", label: "From", type: "date", nullable: true },
    { name: "ends_on", label: "Until", type: "date", nullable: true },
    { name: "start_time", label: "From time (happy hour)", type: "time", nullable: true },
    { name: "end_time", label: "Until time", type: "time", nullable: true },
    { name: "weekdays", label: "Days (none = every day)", type: "checkboxes", numeric: true, options: WEEKDAYS.map((d, i) => ({ value: i, label: d })) },
    { type: "heading", label: "Limits" },
    ...(user.branch ? [] : [{ name: "branch", label: "Branch", type: "select", nullable: true, options: branchOpts }]),
    { name: "max_uses", label: "Total uses (0 = no limit)", type: "number", min: 0 },
    { name: "max_uses_per_customer", label: "Uses per customer (0 = no limit)", type: "number", min: 0, help: "Needs the customer on the order." },
    { name: "is_active", label: "Active", type: "checkbox", value: true },
  ];
  const values = c ? { ...c, start_time: c.start_time?.slice(0, 5), end_time: c.end_time?.slice(0, 5) }
    : { discount_type: "percent", min_order: 0, max_uses: 0, max_uses_per_customer: offer ? 0 : 1, weekdays: [] };
  formModal({
    title: c ? `Edit ${c.code || c.name}` : offer ? "New offer" : "New coupon", fields, values, wide: true,
    onSubmit: async (d) => {
      if (offer) d.code = "";
      for (const k of ["max_uses", "max_uses_per_customer", "min_order"]) if (d[k] === undefined) d[k] = 0;
      await api(c ? `/crm/coupons/${c.id}/` : "/crm/coupons/", { method: c ? "PATCH" : "POST", body: d });
      toast("Saved.", "success");
      done();
    },
  });
}

// ================================================================ Campaigns ==
async function campaignsPage() {
  content.innerHTML = header("Campaigns", "Send an SMS or email to a group of customers, now or at a set time. Only customers who agreed to offers get them.",
    `<button class="btn btn-primary" id="add">+ Campaign</button>`);
  const [tiers, coupons] = await Promise.all([apiAll("/crm/tiers/"), apiAll("/crm/coupons/", { kind: "coupon", active: "true" })]);
  content.appendChild(tabs([["campaigns", "Campaigns"], ["messages", "Messages sent"]], async (key, pane) => {
    if (key === "messages") {
      const rows = (await api("/crm/messages/", { query: { page_size: 200 } })).results;
      pane.innerHTML = card("", tableHtml([
        { label: "Sent", render: (m) => dt(m.sent_at), sort: (m) => m.sent_at },
        { label: "Kind", render: (m) => badge("", m.kind) },
        { label: "To", render: (m) => `${esc(m.customer_name || "")} <span class="muted small">${esc(m.to)}</span>` },
        { label: "Message", render: (m) => `<span class="small">${esc(m.body)}</span>` },
        { label: "", render: (m) => (m.ok ? badge("ok", m.channel) : `${badge("red", "failed")} <span class="muted small">${esc(m.error)}</span>`) },
      ], rows, "Nothing sent yet."));
      return;
    }
    const rows = await apiAll("/crm/campaigns/");
    pane.innerHTML = card("", tableHtml([
      { label: "Campaign", render: (c) => `<strong>${esc(c.name)}</strong><div class="muted small">${esc(c.message.slice(0, 90))}${c.message.length > 90 ? "…" : ""}</div>` },
      { label: "To", render: (c) => `${badge("", c.channel)} ${esc(c.audience === "tier" ? `Tier: ${c.tier_name}` : c.audience === "inactive" ? `Not seen ${c.inactive_days} days` : AUDIENCE[c.audience])}` },
      { label: "Coupon", render: (c) => esc(c.coupon_code || "—") },
      { label: "Status", render: (c) => badge(c.status) + (c.status === "scheduled" ? `<div class="muted small">${dt(c.scheduled_at)}</div>` : c.sent_at ? `<div class="muted small">${dt(c.sent_at)}</div>` : "") },
      { label: "Sent", cls: "num", render: (c) => (c.status === "sent" ? `${c.recipients}${c.failed ? ` <span class="muted small">(${c.failed} failed)</span>` : ""}` : "—") },
      { label: "", cls: "actions", render: (c) => (c.status === "sent" ? `<button class="btn btn-sm btn-ghost" data-act="copy">Copy</button>`
        : `${c.status === "scheduled" ? `<button class="btn btn-sm" data-act="unschedule">Unschedule</button>` : `<button class="btn btn-sm btn-primary" data-act="send">Send…</button>`}
           <button class="btn btn-sm" data-act="edit">Edit</button> <button class="btn btn-sm btn-ghost" data-act="del">Delete</button>`) },
    ], rows, "No campaigns yet."));
    const again = () => content.querySelector('.tab[data-tab="campaigns"]').click();
    onActions(pane, rows, {
      edit: (c) => editCampaign(c, tiers, coupons, again),
      copy: (c) => editCampaign({ ...c, id: null, name: `${c.name} (copy)` }, tiers, coupons, again),
      send: (c) => sendCampaign(c, again),
      unschedule: async (c) => { await api(`/crm/campaigns/${c.id}/unschedule/`, { method: "POST" }); again(); },
      del: async (c) => { if (await confirmBox(`Delete "${c.name}"?`, { danger: true, ok: "Delete" })) { await api(`/crm/campaigns/${c.id}/`, { method: "DELETE" }); again(); } },
    });
  }));
  content.querySelector("#add").onclick = () => editCampaign(null, tiers, coupons, () => content.querySelector('.tab[data-tab="campaigns"]').click());
}

function editCampaign(c, tiers, coupons, done) {
  const fields = [
    { name: "name", label: "Name", required: true },
    { name: "channel", label: "Send by", type: "select", options: [{ value: "sms", label: "SMS" }, { value: "email", label: "Email" }] },
    { name: "audience", label: "Who", type: "select", options: Object.entries(AUDIENCE).map(([value, label]) => ({ value, label })) },
    { name: "tier", label: "Tier (for “A membership tier”)", type: "select", nullable: true, options: [{ value: "", label: "—" }, ...tiers.map((t) => ({ value: t.id, label: t.name }))] },
    { name: "inactive_days", label: "Not seen for (days)", type: "number", min: 1 },
    { name: "coupon", label: "Coupon to include ({code})", type: "select", nullable: true, options: [{ value: "", label: "None" }, ...coupons.map((x) => ({ value: x.id, label: `${x.code} · ${x.name}` }))] },
    { name: "subject", label: "Email subject", full: true },
    { name: "message", label: "Message", type: "textarea", rows: 4, required: true, help: "{name}, {points}, {code} and {restaurant} are filled in for each customer." },
  ];
  formModal({
    title: c?.id ? `Edit ${c.name}` : "New campaign", fields, wide: true,
    values: c || { channel: "sms", audience: "all", inactive_days: 60, message: "Hi {name}, enjoy 10% off your next meal at {restaurant} with code {code}." },
    onSubmit: async (d) => {
      d.inactive_days = Number(d.inactive_days || 60);
      await api(c?.id ? `/crm/campaigns/${c.id}/` : "/crm/campaigns/", { method: c?.id ? "PATCH" : "POST", body: d });
      toast("Campaign saved.", "success");
      done();
    },
  });
}

async function sendCampaign(c, done) {
  const p = await api(`/crm/campaigns/${c.id}/preview/`);
  const tomorrow = new Date(Date.now() + 86400000).toLocaleDateString("sv");
  modal({
    title: `Send “${c.name}”`,
    body: `<p><strong>${num(p.recipients)}</strong> customer(s) will get this ${c.channel === "email" ? "email" : "SMS"}.</p>
      ${p.samples.map((s) => `<div class="notice small"><span class="muted">${esc(s.to)}</span><br>${esc(s.text)}</div>`).join("")}
      <form class="form-grid" id="when" style="margin-top:12px">
        <div class="field"><label>Send later on</label><input type="date" name="d" value="${tomorrow}" min="${today()}"></div>
        <div class="field"><label>At</label><input type="time" name="t" value="10:00"></div>
      </form>`,
    actions: [
      { label: "Cancel" },
      { label: "Schedule", onClick: async (dlg) => {
        const f = new FormData(dlg.querySelector("#when"));
        const at = new Date(`${f.get("d")}T${f.get("t")}`);
        await api(`/crm/campaigns/${c.id}/send/`, { method: "POST", body: { scheduled_at: at.toISOString() } });
        toast(`Scheduled for ${at.toLocaleString()}.`, "success");
        done();
      } },
      { label: `Send now to ${num(p.recipients)}`, kind: "primary", onClick: async () => {
        if (!p.recipients) throw new Error("Nobody to send to.");
        const r = await api(`/crm/campaigns/${c.id}/send/`, { method: "POST", body: {} });
        toast(`Sent to ${r.recipients}${r.failed ? `, ${r.failed} failed` : ""}.`, "success");
        done();
      } },
    ],
  });
}

// ================================================================ Feedback ==
async function feedbackPage() {
  const branchSel = user.branch ? "" : `<select id="branch" style="max-width:200px"><option value="all">All branches</option>${branches.map((b) => `<option value="${b.id}">${esc(b.name)}</option>`).join("")}</select>`;
  content.innerHTML = header("Feedback", "Ratings guests give from the link on their receipt.") + `
    <div class="card"><div class="card-body">
      <div class="toolbar">${branchSel}
        <input type="date" id="from" placeholder="From" style="max-width:150px"><input type="date" id="to" placeholder="To" style="max-width:150px">
        <label class="check-inline"><input type="checkbox" id="low"> Only 1–2 stars</label></div>
      <div id="sum"></div><div id="list"><div class="loading">Loading…</div></div></div></div>`;
  const $ = (s) => content.querySelector(s);
  const load = async () => {
    const q = { branch: $("#branch")?.value || "", date_from: $("#from").value, date_to: $("#to").value, low: $("#low").checked ? "true" : "" };
    const [s, rows] = await Promise.all([api("/crm/feedback/summary/", { query: q }), apiAll("/crm/feedback/", q)]);
    const max = Math.max(1, ...Object.values(s.stars));
    $("#sum").innerHTML = `<div class="feedback-sum">
      <div class="big-rating"><strong>${s.count ? s.average.toFixed(1) : "—"}</strong>${stars(Math.round(s.average))}<span class="muted small">${num(s.count)} rating(s) from ${num(s.links_given)} receipt link(s)</span></div>
      <div class="star-bars">${[5, 4, 3, 2, 1].map((i) => `<div><span>${i} ★</span><div class="bar"><div style="width:${(s.stars[i] / max) * 100}%"></div></div><span class="muted small">${s.stars[i]}</span></div>`).join("")}</div>
      <div class="mini-stats" style="grid-template-columns:1fr 1fr;margin:0"><div><span class="muted small">Food</span><strong>${s.food ? s.food.toFixed(1) + " ★" : "—"}</strong></div>
        <div><span class="muted small">Service</span><strong>${s.service ? s.service.toFixed(1) + " ★" : "—"}</strong></div></div></div>`;
    $("#list").innerHTML = tableHtml([
      { label: "Date", render: (f) => dt(f.submitted_at), sort: (f) => f.submitted_at },
      { label: "Rating", render: (f) => stars(f.rating), sort: (f) => f.rating },
      { label: "Food / service", render: (f) => `${f.food_rating || "—"} / ${f.service_rating || "—"}` },
      { label: "Comment", render: (f) => esc(f.comment) || `<span class="muted">—</span>` },
      { label: "Guest", render: (f) => (f.customer ? `<a href="/app/crm/customers/#${f.customer}">${esc(f.customer_name || f.customer_phone)}</a>` : "—") },
      { label: "Order", render: (f) => `#${esc(f.order_number)} <span class="muted small">${esc(f.branch_name)} · ${money(f.order_total)}</span>` },
      { label: "On website", render: (f) => (f.rating >= 4 && f.comment
        ? `<label class="check-inline" title="Good ratings with words can show on your website"><input type="checkbox" data-web="${f.id}" ${f.on_website ? "checked" : ""}> Show</label>`
        : `<span class="muted small">—</span>`) },
    ], rows, "No ratings yet.");
    $("#list").querySelectorAll("[data-web]").forEach((c) => {
      c.onchange = async () => {
        try {
          await api(`/crm/feedback/${c.dataset.web}/`, { method: "PATCH", body: { on_website: c.checked } });
          toast(c.checked ? "Shown on the website." : "Hidden from the website.", "success");
        } catch (e) { c.checked = !c.checked; showError(e); }
      };
    });
  };
  ["#branch", "#from", "#to", "#low"].forEach((s) => { const el = $(s); if (el) el.onchange = () => load().catch(showError); });
  await load();
}

// ================================================================ Loyalty setup ==
async function loyaltyPage() {
  content.innerHTML = header("Loyalty setup", "How guests earn and use points, membership tiers, birthday offers and rating links.");
  const s = await api("/crm/settings/");
  const box = document.createElement("div");
  box.className = "grid grid-2";
  content.appendChild(box);
  const example = (v) => `A bill of ${money(1000)} earns <strong>${Math.floor(1000 / Number(v.spend_per_point))}</strong> point(s), worth ${money(Math.floor(1000 / Number(v.spend_per_point)) * Number(v.point_value))} on a later bill.`;
  box.innerHTML = card("Points & offers", `<form id="settings">
      <div class="form-grid">
        <div class="field full check"><input type="checkbox" id="le" name="loyalty_enabled" ${s.loyalty_enabled ? "checked" : ""}><label for="le">Customers earn and use points</label></div>
        <div class="field"><label>Spend for 1 point</label><input name="spend_per_point" type="number" step="0.01" min="0.01" value="${s.spend_per_point}"></div>
        <div class="field"><label>1 point is worth</label><input name="point_value" type="number" step="0.01" min="0.01" value="${s.point_value}"></div>
        <div class="field"><label>Use points from</label><input name="min_redeem_points" type="number" min="0" value="${s.min_redeem_points}"><span class="help">points in the balance</span></div>
        <div class="field"><label>Points pay at most (%)</label><input name="max_redeem_percent" type="number" min="0" max="100" value="${s.max_redeem_percent}"><span class="help">of the bill</span></div>
        <p class="full muted small" id="ex">${example(s)}</p>
        <h3 class="full">Birthday</h3>
        <div class="field full check"><input type="checkbox" id="bo" name="birthday_offer" ${s.birthday_offer ? "checked" : ""}><label for="bo">Send a birthday coupon by SMS</label></div>
        <div class="field"><label>Discount %</label><input name="birthday_discount_percent" type="number" min="1" max="100" value="${s.birthday_discount_percent}"></div>
        <div class="field"><label>Valid for (days)</label><input name="birthday_valid_days" type="number" min="1" value="${s.birthday_valid_days}"></div>
        <div class="field full"><label>Birthday SMS</label><textarea name="birthday_message" rows="3">${esc(s.birthday_message)}</textarea><span class="help">{name}, {percent}, {code}, {until}, {restaurant} are filled in.</span></div>
        <h3 class="full">After the meal</h3>
        <div class="field full check"><input type="checkbox" id="fe" name="feedback_enabled" ${s.feedback_enabled ? "checked" : ""}><label for="fe">Print a rating link on receipts</label></div>
        <div class="field"><label>Booking reminder (hours before)</label><input name="reminder_hours" type="number" min="1" value="${s.reminder_hours}"></div>
      </div>
      ${OWNER ? `<button class="btn btn-primary" type="submit">Save</button>` : `<p class="muted small">Only the owner can change these.</p>`}
    </form>`) + `<div id="tiers"></div>`;
  const form = box.querySelector("#settings");
  form.oninput = () => {
    const f = new FormData(form);
    if (Number(f.get("spend_per_point")) > 0) box.querySelector("#ex").innerHTML = example({ spend_per_point: f.get("spend_per_point"), point_value: f.get("point_value") });
  };
  form.onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(form);
    const body = Object.fromEntries([...f.entries()]);
    for (const k of ["loyalty_enabled", "birthday_offer", "feedback_enabled"]) body[k] = form.querySelector(`[name=${k}]`).checked;
    try { await api("/crm/settings/", { method: "PATCH", body }); toast("Loyalty settings saved.", "success"); } catch (err) { showError(err); }
  };
  if (!OWNER) form.querySelectorAll("input,textarea").forEach((el) => { el.disabled = true; });
  const drawTiers = async () => {
    const rows = await apiAll("/crm/tiers/");
    const t = box.querySelector("#tiers");
    t.innerHTML = card("Membership tiers", `<p class="muted small">Customers move up by total spend. A higher tier earns points faster.</p>` + tableHtml([
      { label: "Tier", render: (x) => `<span class="swatch" style="background:${esc(x.color)}"></span> <strong>${esc(x.name)}</strong>` },
      { label: "From spend", cls: "num", render: (x) => money(x.min_spend) },
      { label: "Points ×", cls: "num", render: (x) => Number(x.earn_multiplier) },
      { label: "Customers", cls: "num", render: (x) => num(x.customers) },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button> <button class="btn btn-sm btn-ghost" data-act="del">Delete</button>` },
    ], rows, "No tiers. Everyone earns at the normal rate.", { plain: true }), `<button class="btn btn-sm btn-primary" id="add-tier">+ Tier</button>`);
    const edit = (x) => formModal({
      title: x ? `Edit ${x.name}` : "New tier",
      fields: [{ name: "name", label: "Name", required: true }, { name: "min_spend", label: "From total spend", type: "number", step: "0.01", required: true },
        { name: "earn_multiplier", label: "Points multiplier", type: "number", step: "0.05", help: "1.5 = 50% more points" }, { name: "color", label: "Colour", type: "color" }],
      values: x || { min_spend: 0, earn_multiplier: 1, color: "#6366f1" },
      onSubmit: async (d) => { await api(x ? `/crm/tiers/${x.id}/` : "/crm/tiers/", { method: x ? "PATCH" : "POST", body: d }); toast("Tier saved; customers re-sorted.", "success"); drawTiers(); },
    });
    t.querySelector("#add-tier").onclick = () => edit(null);
    onActions(t, rows, {
      edit,
      del: async (x) => { if (await confirmBox(`Delete the ${x.name} tier? Its customers move to the tier below.`, { danger: true, ok: "Delete" })) { await api(`/crm/tiers/${x.id}/`, { method: "DELETE" }); drawTiers(); } },
    });
  };
  await drawTiers();
}

const PAGES = {
  crm: overviewPage, "crm-customers": customersPage, "crm-reservations": reservationsPage, "crm-coupons": couponsPage,
  "crm-campaigns": campaignsPage, "crm-feedback": feedbackPage, "crm-loyalty": loyaltyPage,
};
PAGES[page]().catch(showError);
