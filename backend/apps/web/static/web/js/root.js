// Root (platform admin) pages: dashboard, restaurants, subscriptions, plans, invoices, settings.
import {
  MODULE_LABELS, api, apiAll, badge, boot, card, confirmBox, dateOnly, dt, esc, formHtml, formModal, limitText, modal,
  money, onActions, readForm, showError, t as tr, tableHtml, toast,
} from "./core.js";

const page = document.body.dataset.page;
const { content } = await boot({ roles: ["root"] });

const PAGES = { "root-dashboard": dashboard, "root-restaurants": restaurants, "root-plans": plans, "root-invoices": invoices,
  "root-payments": payments, "root-storage": storage, "root-subscriptions": subscriptions, "root-settings": settingsPage };
PAGES[page]().catch(showError);

// ------------------------------------------------------------ Dashboard --
async function dashboard() {
  const s = await api("/root/stats/");
  const stat = (label, value, hint = "") =>
    `<div class="card stat"><div class="label">${esc(label)}</div><div class="value">${esc(value)}</div><div class="hint">${esc(hint)}</div></div>`;
  const byStatus = Object.entries(s.subscriptions_by_status).map(([k, v]) => `${badge(k)} ${v}`).join(" &nbsp; ") || "—";
  const byPlan = Object.entries(s.subscriptions_by_plan).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${v}</td></tr>`).join("");
  content.innerHTML = `
    <div class="grid grid-4">
      ${stat("Restaurants", s.restaurants.total, `${s.restaurants.active} active · ${s.restaurants.suspended} suspended`)}
      ${stat("Active branches", s.branches)}
      ${stat("Staff accounts", s.users)}
      ${stat("Monthly recurring revenue", money(s.monthly_recurring_revenue), `${s.unpaid_invoices} unpaid invoice(s)`)}
    </div>
    <div class="grid grid-2" style="margin-top:16px">
      ${card("Subscriptions by status", `<p>${byStatus}</p>`)}
      ${card("Restaurants per plan", byPlan ? `<table class="table">${byPlan}</table>` : `<div class="empty">No subscriptions yet.</div>`)}
    </div>
    <div class="row" style="margin-top:16px">
      <a class="btn btn-primary" href="/app/root/restaurants/">Manage restaurants</a>
      <a class="btn" href="/app/root/invoices/?status=unpaid">Unpaid invoices</a>
    </div>`;
}

// ---------------------------------------------------------- Restaurants --
async function restaurants() {
  const planList = await apiAll("/root/plans/");
  const activePlans = planList.filter((p) => p.is_active);
  content.innerHTML = `
    <div class="toolbar">
      <input id="q" placeholder="Search name, phone, owner…" style="max-width:280px">
      <select id="status" style="max-width:160px">
        <option value="">All statuses</option><option value="true">Active</option><option value="false">Suspended</option>
      </select>
      <div class="spacer"></div>
      <button class="btn btn-primary" id="new">+ New restaurant</button>
    </div>
    <div class="card" id="list"><div class="loading">Loading…</div></div>`;
  const q = content.querySelector("#q");
  const status = content.querySelector("#status");
  let timer;
  q.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 300); };
  status.onchange = load;
  content.querySelector("#new").onclick = () => createRestaurant(activePlans, load);

  async function load() {
    const rows = await apiAll("/root/restaurants/", { search: q.value, is_active: status.value });
    const list = content.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Restaurant", render: (r) => `<strong>${esc(r.name)}</strong><div class="muted small">${esc(r.phone || r.email || "")}</div>` },
      { label: "Owner", render: (r) => esc(r.owner?.username || "—") },
      { label: "Plan", render: (r) => esc(r.subscription?.plan?.name || "—") },
      { label: "Subscription", render: (r) => r.subscription ? `${badge(r.subscription.status)}<div class="muted small">until ${dateOnly(r.subscription.current_period_end)}</div>` : "—" },
      { label: "Branches", cls: "num", render: (r) => `${r.usage.branches.used} / ${limitText(r.usage.branches.limit)}` },
      { label: "Users", cls: "num", render: (r) => `${r.usage.users.used} / ${limitText(r.usage.users.limit)}` },
      { label: "Website", render: (r) => (r.modules.includes("website") ? badge("active", "On") : `<span class="muted small">Off</span>`) },
      { label: "Status", render: (r) => r.is_active ? badge("active") : badge("suspended") },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="open">Manage</button>` },
    ], rows, "No restaurants yet. Create the first one.", { search: false });
    onActions(list, rows, { open: (r) => restaurantDetail(r.id, activePlans, load) });
  }
  await load();
}

function createRestaurant(plans, done) {
  const fields = [
    { type: "heading", label: "Restaurant" },
    { name: "name", label: "Restaurant name", required: true },
    { name: "phone", label: "Phone" },
    { name: "email", label: "Email", type: "email" },
    { name: "currency", label: "Currency (3 letters)", value: "USD" },
    { name: "address", label: "Address", type: "textarea", rows: 2 },
    { type: "heading", label: "Subscription" },
    { name: "plan", label: "Plan", type: "select", required: true,
      options: plans.map((p) => ({ value: p.id, label: `${p.name} — ${limitText(p.max_branches)} branch(es), ${money(p.price_monthly)}/month` })) },
    { name: "billing_cycle", label: "Billing", type: "select", options: [{ value: "monthly", label: "Monthly" }, { value: "yearly", label: "Yearly" }, { value: "lifetime", label: "Lifetime (pay once)" }] },
    { name: "start_trial", label: "Start with the plan's free trial", type: "checkbox" },
    { name: "main_branch_name", label: "First branch name", value: "Main Branch" },
    { type: "heading", label: "Owner account" },
    { name: "owner_username", label: "Username", required: true, autocomplete: "off" },
    { name: "owner_password", label: "Password", type: "password", required: true, help: "At least 8 characters", autocomplete: "new-password" },
    { name: "owner_first_name", label: "First name" },
    { name: "owner_last_name", label: "Last name" },
    { name: "owner_email", label: "Owner email", type: "email" },
    { name: "owner_phone", label: "Owner phone" },
  ];
  formModal({
    title: "New restaurant", fields, wide: true, submit: "Create restaurant",
    onSubmit: async (d) => {
      const owner = {};
      for (const k of Object.keys(d)) if (k.startsWith("owner_")) { owner[k.slice(6)] = d[k]; delete d[k]; }
      const r = await api("/root/restaurants/", { method: "POST", body: { ...d, plan: Number(d.plan), owner } });
      toast(`${r.name} created with its owner and main branch.`, "success");
      done();
    },
  });
}

async function restaurantDetail(id, plans, refresh) {
  const r = await api(`/root/restaurants/${id}/`);
  const sub = r.subscription;
  const u = r.usage;
  const meter = (used, limit) => {
    if (limit === null) return `<div class="meter"><span style="width:8%"></span></div>`;
    const pct = limit ? Math.min(100, (used / limit) * 100) : 100;
    return `<div class="meter ${used >= limit ? "full" : ""}"><span style="width:${pct}%"></span></div>`;
  };
  const body = `
    ${r.is_active ? "" : `<p class="notice danger">Suspended${r.suspended_reason ? ": " + esc(r.suspended_reason) : ""}. Nobody can sign in.</p>`}
    <dl class="details">
      <dt>Owner</dt><dd>${esc(r.owner?.username || "—")} ${r.owner?.email ? `<span class="muted">(${esc(r.owner.email)})</span>` : ""}</dd>
      <dt>Plan</dt><dd>${esc(sub?.plan?.name || "—")} · ${esc(sub?.billing_cycle || "")} ${sub ? badge(sub.status) : ""}</dd>
      <dt>Paid until</dt><dd>${dateOnly(sub?.current_period_end)} <span class="muted small">(grace until ${dateOnly(sub?.grace_ends_at)})</span></dd>
      <dt>Branch creation</dt><dd>${r.can_create_branch ? badge("active", "Allowed") : badge("cancelled", "Blocked by Root")}</dd>
      <dt>Branches</dt><dd>${u.branches.used} of ${limitText(u.branches.limit)} <span class="muted small">(plan + ${r.extra_branch_limit} extra)</span>${meter(u.branches.used, u.branches.limit)}</dd>
      <dt>Users</dt><dd>${u.users.used} of ${limitText(u.users.limit)} <span class="muted small">(plan + ${r.extra_user_limit} extra)</span>${meter(u.users.used, u.users.limit)}</dd>
      <dt>Contact</dt><dd>${esc([r.phone, r.email].filter(Boolean).join(" · ") || "—")}</dd>
      <dt>Modules</dt><dd>${(sub?.plan?.modules || []).map((m) => badge("", MODULE_LABELS[m] || m)).join(" ") || "—"}</dd>
      <dt>Turned on by Root</dt><dd>${(r.extra_modules || []).map((m) => badge("active", MODULE_LABELS[m] || m)).join(" ") || "—"}</dd>
      <dt>Website</dt><dd>${r.modules.includes("website")
        ? `${badge("active", "On")} <a href="/app/root/websites/?restaurant=${r.id}">Theme and domain →</a>`
        : `<span class="muted">Off — turn it on under “Modules & website”.</span>`}</dd>
      <dt>Address</dt><dd>${esc(r.address || "—")}</dd>
      <dt>Currency · time zone</dt><dd translate="no">${esc(r.currency)} · ${esc(r.timezone)}</dd>
    </dl>`;
  const reopen = () => { refresh(); restaurantDetail(id, plans, refresh); };
  modal({
    title: r.name, body, wide: true,
    actions: [
      { label: "Edit details", onClick: () => { editRestaurant(r, reopen); } },
      { label: "Modules & website", onClick: () => { modulesDialog(r, reopen); } },
      { label: "Branch access", onClick: () => { branchAccess(r, reopen); } },
      { label: "Change plan", onClick: () => { changePlan(r, plans, reopen); } },
      { label: "Issue renewal invoice", onClick: async () => {
        const inv = await api(`/root/restaurants/${id}/renew/`, { method: "POST", body: {} });
        toast(`Invoice ${inv.number} issued: ${money(inv.amount)}.`, "success");
        refresh();
      } },
      { label: "Owner password", onClick: () => { ownerPassword(r); } },
      r.is_active
        ? { label: "Suspend", kind: "danger", onClick: () => { suspend(r, reopen); } }
        : { label: "Activate", kind: "primary", onClick: async () => {
          await api(`/root/restaurants/${id}/activate/`, { method: "POST" });
          toast("Restaurant activated.", "success");
          reopen();
        } },
      { label: "Close" },
    ],
  });
}

function editRestaurant(r, done) {
  formModal({
    title: `Edit ${r.name}`, wide: true,
    fields: [
      { name: "name", label: "Restaurant name", required: true },
      { name: "phone", label: "Phone" },
      { name: "email", label: "Email", type: "email" },
      { name: "vat_number", label: "VAT / BIN number" },
      { name: "currency", label: "Currency (3 letters)" },
      { name: "timezone", label: "Time zone", help: "e.g. Asia/Dhaka" },
      { name: "address", label: "Address", type: "textarea", rows: 2 },
    ],
    values: r,
    onSubmit: async (d) => {
      await api(`/root/restaurants/${r.id}/`, { method: "PATCH", body: d });
      toast("Restaurant saved.", "success");
      done();
    },
  });
}

// Root turns modules on for one restaurant on top of its plan (the website is only given this way).
function modulesDialog(r, done) {
  const inPlan = new Set(r.subscription?.plan?.modules || []);
  const extra = new Set(r.extra_modules || []);
  const NOTES = { website: "Public website with menu, about us, gallery, contact and table booking. You set its theme and domain." };
  const rows = Object.entries(MODULE_LABELS).map(([m, label]) => {
    const planHas = inPlan.has(m);
    return `<label class="mod-row ${planHas || extra.has(m) ? "on" : ""}">
      <span class="mod-name">${esc(label)}${NOTES[m] ? `<small>${esc(NOTES[m])}</small>` : ""}</span>
      ${planHas ? `<span class="muted small">In the plan</span>` : `<input type="checkbox" name="mod" value="${m}" ${extra.has(m) ? "checked" : ""}>`}
    </label>`;
  }).join("");
  const dlg = modal({
    title: `Modules — ${r.name}`,
    body: `<p class="muted small" style="margin-top:0">Tick a module to give it to this restaurant on top of its plan. It shows in their menu at once.</p>
      <div class="mod-list">${rows}</div>`,
    actions: [
      { label: "Cancel" },
      { label: "Save", kind: "primary", onClick: async () => {
        const list = [...dlg.querySelectorAll('[name="mod"]:checked')].map((c) => c.value);
        await api(`/root/restaurants/${r.id}/modules/`, { method: "POST", body: { extra_modules: list } });
        toast("Modules saved.", "success");
        done();
      } },
    ],
  });
  dlg.querySelectorAll('[name="mod"]').forEach((c) => { c.onchange = () => c.closest(".mod-row").classList.toggle("on", c.checked); });
}

function ownerPassword(r) {
  formModal({
    title: `New password for ${r.owner?.username || "the owner"}`,
    intro: "The owner is signed out everywhere and signs in again with this password. Tell it to them privately.",
    fields: [{ name: "password", label: "New password", type: "password", required: true, full: true,
      help: "At least 8 characters", autocomplete: "new-password" }],
    submit: "Set password",
    onSubmit: async (d) => {
      await api(`/root/restaurants/${r.id}/owner-password/`, { method: "POST", body: d });
      toast("Password changed.", "success");
    },
  });
}

function branchAccess(r, done) {
  formModal({
    title: `Branch access — ${r.name}`,
    intro: "Control how many branches and users this restaurant may have on top of its plan.",
    fields: [
      { name: "can_create_branch", label: "Owner may create branches", type: "checkbox", full: true },
      { name: "extra_branch_limit", label: "Extra branches (beyond plan)", type: "number", min: 0 },
      { name: "extra_user_limit", label: "Extra users (beyond plan)", type: "number", min: 0 },
    ],
    values: r,
    onSubmit: async (d) => {
      await api(`/root/restaurants/${r.id}/branch-access/`, { method: "POST", body: d });
      toast("Access updated.", "success");
      done();
    },
  });
}

function changePlan(r, plans, done) {
  formModal({
    title: `Change plan — ${r.name}`,
    intro: "Downgrades are refused while the restaurant uses more branches or users than the new plan allows.",
    fields: [
      { name: "plan", label: "New plan", type: "select", full: true,
        options: plans.map((p) => ({ value: p.id, label: `${p.name} (${limitText(p.max_branches)} branches, ${limitText(p.max_users)} users)` })) },
      { name: "billing_cycle", label: "Billing", type: "select", options: [{ value: "monthly", label: "Monthly" }, { value: "yearly", label: "Yearly" }, { value: "lifetime", label: "Lifetime (pay once)" }] },
    ],
    values: { plan: r.subscription?.plan?.id, billing_cycle: r.subscription?.billing_cycle },
    onSubmit: async (d) => {
      await api(`/root/restaurants/${r.id}/change-plan/`, { method: "POST", body: { ...d, plan: Number(d.plan) } });
      toast("Plan changed.", "success");
      done();
    },
  });
}

function suspend(r, done) {
  formModal({
    title: `Suspend ${r.name}?`,
    intro: "All its users are signed out and cannot sign in until you activate it again.",
    fields: [{ name: "reason", label: "Reason", full: true }],
    submit: "Suspend",
    onSubmit: async (d) => {
      await api(`/root/restaurants/${r.id}/suspend/`, { method: "POST", body: d });
      toast("Restaurant suspended.", "success");
      done();
    },
  });
}

// ---------------------------------------------------------------- Plans --
async function plans() {
  content.innerHTML = `
    <div class="toolbar">
      <p class="muted small" style="margin:0">Restaurants get the modules and limits of their plan. Extra modules can be given one by one under Restaurants.</p>
      <div class="spacer"></div><button class="btn btn-primary" id="new">+ New plan</button>
    </div>
    <div class="plan-grid" id="list"><div class="loading">Loading…</div></div>`;
  content.querySelector("#new").onclick = () => editPlan(null, load);
  const tick = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12l5 5 9-10"/></svg>';
  const dash = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><path d="M6 12h12"/></svg>';
  const yearlySaving = (p) => {
    const full = Number(p.price_monthly) * 12;
    const y = Number(p.price_yearly);
    return full > 0 && y > 0 && y < full ? Math.round((1 - y / full) * 100) : 0;
  };
  async function load() {
    const rows = await apiAll("/root/plans/");
    const most = Math.max(0, ...rows.map((p) => p.restaurants || 0));
    const top = most ? rows.findIndex((p) => p.restaurants === most) : -1;
    const list = content.querySelector("#list");
    list.innerHTML = rows.map((p, i) => {
      const save = yearlySaving(p);
      return `<article class="plan-card tone-${i % 4} ${p.is_active ? "" : "off"}" data-i="${i}">
        <header class="plan-head">
          <div class="plan-title"><h3 translate="no">${esc(p.name)}</h3><span class="mono small">${esc(p.code)}</span></div>
          <div class="plan-tags">
            ${i === top ? `<span class="plan-tag star">Most used</span>` : ""}
            ${p.is_active ? "" : `<span class="plan-tag">Inactive</span>`}
            ${p.is_public ? "" : `<span class="plan-tag">Hidden</span>`}
          </div>
        </header>
        <div class="plan-price">
          <div><span class="plan-amount">${money(p.price_monthly)}</span><span class="muted"> / month</span></div>
          <div class="muted small">${money(p.price_yearly)} / year${save ? ` <span class="plan-save">${tr("save {0}%", save)}</span>` : ""}
            ${p.price_lifetime != null ? ` · ${money(p.price_lifetime)} lifetime` : ""}</div>
        </div>
        ${p.description ? `<p class="plan-desc">${esc(p.description)}</p>` : ""}
        <div class="plan-stats">
          <div><b>${limitText(p.max_branches)}</b><span>Branches</span></div>
          <div><b>${limitText(p.max_users)}</b><span>Users</span></div>
          <div><b>${p.trial_days ? tr("{0} days", p.trial_days) : "—"}</b><span>Free trial</span></div>
        </div>
        <ul class="plan-mods">${Object.entries(MODULE_LABELS).filter(([m]) => m !== "website").map(([m, label]) => {
          const on = p.modules.includes(m);
          return `<li class="${on ? "on" : ""}"><i>${on ? tick : dash}</i>${esc(label)}</li>`;
        }).join("")}</ul>
        <footer class="plan-foot">
          <span class="muted small">${tr("{0} restaurant(s)", p.restaurants || 0)}</span>
          <div class="spacer"></div>
          <button class="btn btn-sm" data-act="edit">Edit</button>
          <button class="btn btn-sm btn-danger" data-act="del">Delete</button>
        </footer>
      </article>`;
    }).join("") + `<button type="button" class="plan-card plan-new" id="new2"><span>+</span>New plan</button>`;
    list.querySelector("#new2").onclick = () => editPlan(null, load);
    onActions(list, rows, {
      edit: (p) => editPlan(p, load),
      del: async (p) => {
        if (!(await confirmBox(`Delete plan "${p.name}"? If restaurants use it, it is deactivated instead.`, { danger: true, ok: "Delete" }))) return;
        await api(`/root/plans/${p.id}/`, { method: "DELETE" });
        toast("Plan removed.", "success");
        load();
      },
    });
  }
  await load();
}

function editPlan(p, done) {
  const fields = [
    { name: "name", label: "Name", required: true },
    { name: "code", label: "Code", required: true, help: "Short id, e.g. pro" },
    { name: "max_branches", label: "Max branches", type: "number", min: 1, nullable: true, help: "Empty = unlimited" },
    { name: "max_users", label: "Max users", type: "number", min: 1, nullable: true, help: "Empty = unlimited" },
    { name: "price_monthly", label: "Monthly price", type: "number", step: "0.01", min: 0 },
    { name: "price_yearly", label: "Yearly price", type: "number", step: "0.01", min: 0 },
    { name: "price_lifetime", label: "Lifetime price", type: "number", step: "0.01", min: 0, nullable: true, help: "Pay once; empty = not sold for life" },
    { name: "trial_days", label: "Trial days", type: "number", min: 0 },
    { name: "sort_order", label: "Sort order", type: "number", min: 0 },
    { name: "modules", label: "Modules", type: "checkboxes", options: Object.entries(MODULE_LABELS).filter(([value]) => value !== "website" || (p && p.modules.includes("website"))).map(([value, label]) => ({ value, label })) },
    { name: "description", label: "Description", type: "textarea", rows: 2 },
    { name: "is_active", label: "Available for new restaurants", type: "checkbox" },
    { name: "is_public", label: "Shown on the public price page and sign-up", type: "checkbox" },
  ];
  formModal({
    title: p ? `Edit ${p.name}` : "New plan", fields, wide: true,
    values: p || { is_active: true, is_public: true, modules: ["oms"], trial_days: 14, price_monthly: "0", price_yearly: "0", sort_order: 0 },
    onSubmit: async (d) => {
      await api(p ? `/root/plans/${p.id}/` : "/root/plans/", { method: p ? "PATCH" : "POST", body: d });
      toast("Plan saved.", "success");
      done();
    },
  });
}

// ------------------------------------------------------------- Invoices --
async function invoices() {
  const initial = new URLSearchParams(location.search).get("status") || "";
  content.innerHTML = `
    <div class="toolbar">
      <select id="status" style="max-width:180px">
        <option value="">All invoices</option><option value="unpaid">Unpaid</option><option value="paid">Paid</option><option value="void">Void</option>
      </select>
      <input id="q" placeholder="Search number or restaurant…" style="max-width:280px">
      <div class="spacer"></div><span class="small muted" id="gateway"></span>
    </div>
    <div class="card" id="list"></div>`;
  api("/root/invoices/payment-options/").then((g) => {
    content.querySelector("#gateway").innerHTML = g.enabled
      ? `Online payment: <strong>${esc(g.gateway_name)}</strong>${g.sandbox ? " (test mode)" : ""}, ${esc(g.currency)}`
      : "Online payment is off (set PAYMENT_GATEWAY on the server)";
  }).catch(() => {});
  const status = content.querySelector("#status");
  const q = content.querySelector("#q");
  status.value = initial;
  status.onchange = load;
  let timer;
  q.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 300); };

  async function load() {
    const rows = await apiAll("/root/invoices/", { status: status.value, search: q.value });
    const list = content.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Invoice", render: (i) => `<strong class="mono">${esc(i.number)}</strong><div class="muted small">${dateOnly(i.created_at)}</div>` },
      { label: "Restaurant", render: (i) => esc(i.restaurant_name) },
      { label: "Plan", render: (i) => `<span translate="no">${esc(i.plan_name)}</span> <span class="muted small">${esc(i.billing_cycle)}</span>` },
      { label: "Period", render: (i) => `${dateOnly(i.period_start)} → ${dateOnly(i.period_end)}` },
      { label: "Amount", cls: "num", render: (i) => money(i.amount) },
      { label: "Status", render: (i) => `${badge(i.status)}${i.paid_at ? `<div class="muted small">${dateOnly(i.paid_at)} ${esc(i.payment_method)}</div>` : ""}` },
      { label: "", cls: "actions", render: (i) => (i.online_attempts ? `<button class="btn btn-sm" data-act="online">Online (${i.online_attempts})</button> ` : "")
        + (i.status === "unpaid"
          ? `<button class="btn btn-sm btn-primary" data-act="paid">Mark paid</button> <button class="btn btn-sm btn-danger" data-act="void">Void</button>` : "") },
    ], rows, "No invoices.", { search: false });
    onActions(list, rows, {
      online: async (i) => {
        const tries = await api(`/root/invoices/${i.id}/online-payments/`);
        modal({ title: `Online payments — ${i.number}`, wide: true, body: tableHtml([
          { label: "Started", render: (p) => dt(p.created_at) },
          { label: "Gateway", render: (p) => esc(p.gateway) },
          { label: "Transaction", render: (p) => `<span class="mono small">${esc(p.tran_id)}</span>` },
          { label: "Amount", cls: "num", render: (p) => `${esc(p.currency)} ${money(p.amount)}` },
          { label: "Status", render: (p) => badge(p.status) },
          { label: "Paid with", render: (p) => `${esc(p.card_type)} <span class="mono small">${esc(p.gateway_ref)}</span>` },
          { label: "Note", render: (p) => esc(p.message) },
        ], tries, "No online payments.", { search: false }), actions: [{ label: "Close" }] });
      },
      paid: (i) => formModal({
        title: `Mark ${i.number} paid`,
        intro: `${esc(i.restaurant_name)} — ${money(i.amount)}. The subscription is extended to ${dateOnly(i.period_end)}.`,
        fields: [{ name: "payment_method", label: "Payment method", placeholder: "bank, cash, card…" },
          { name: "payment_reference", label: "Reference" }],
        submit: "Mark paid",
        onSubmit: async (d) => {
          await api(`/root/invoices/${i.id}/mark-paid/`, { method: "POST", body: d });
          toast("Invoice paid; subscription extended.", "success");
          load();
        },
      }),
      void: async (i) => {
        if (!(await confirmBox(`Void invoice ${i.number}?`, { danger: true, ok: "Void" }))) return;
        await api(`/root/invoices/${i.id}/void/`, { method: "POST" });
        load();
      },
    });
  }
  await load();
}

// ---------------------------------------------------- Manual payments (TB6) --
async function payments() {
  content.innerHTML = `<div class="toolbar"><div class="seg" id="st">${[["pending", "To check"], ["approved", "Approved"], ["rejected", "Rejected"], ["", "All"]]
    .map(([k, l], i) => `<button data-s="${k}" class="${i ? "" : "active"}">${l}</button>`).join("")}</div>
    <input id="q" placeholder="Transaction id or restaurant…" style="max-width:260px"></div>
    <p class="muted small">Owners send these after paying by bank, bKash or Nagad. Find the transaction id in your statement, then approve: the invoice is marked paid and the subscription extended.</p>
    <div class="card" id="list"></div>`;
  let st = "pending";
  const q = content.querySelector("#q");
  let timer;
  q.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 300); };
  content.querySelectorAll("[data-s]").forEach((b) => { b.onclick = () => {
    st = b.dataset.s;
    content.querySelectorAll("[data-s]").forEach((x) => x.classList.toggle("active", x === b));
    load();
  }; });
  async function load() {
    const rows = await apiAll("/root/payment-requests/", { status: st, search: q.value });
    const list = content.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Sent", render: (p) => `${dt(p.created_at)}<div class="muted small">paid ${dateOnly(p.paid_on)}</div>` },
      { label: "Restaurant", render: (p) => `<strong>${esc(p.restaurant_name)}</strong><div class="muted small"><span translate="no">${esc(p.plan_name)}</span> · ${esc(p.billing_cycle)}${p.invoice_number ? ` · ${esc(p.invoice_number)}` : ""}</div>` },
      { label: "Paid by", render: (p) => `${esc(p.method)} <span class="mono">${esc(p.reference)}</span>${p.paid_from ? `<div class="muted small">from ${esc(p.paid_from)}</div>` : ""}${p.note ? `<div class="small">${esc(p.note)}</div>` : ""}${p.proof ? `<div><a href="${esc(p.proof)}" target="_blank" rel="noopener">Receipt</a></div>` : ""}` },
      { label: "Amount", cls: "num", render: (p) => money(p.amount) },
      { label: "Status", render: (p) => `${badge(p.status === "pending" ? "orange" : p.status === "approved" ? "active" : "cancelled", p.status)}${p.review_note ? `<div class="muted small">${esc(p.review_note)}</div>` : ""}` },
      { label: "", cls: "actions", render: (p) => (p.status === "pending" ? `<button class="btn btn-sm btn-primary" data-act="ok">Approve</button><button class="btn btn-sm btn-danger" data-act="no">Reject</button>` : "") },
    ], rows, "Nothing here.", { search: false });
    onActions(list, rows, {
      ok: (p) => formModal({
        title: `Approve ${p.reference}`, intro: `${esc(p.restaurant_name)} · <strong>${money(p.amount)}</strong> by ${esc(p.method)}`,
        fields: [{ name: "note", label: "Note (optional)", full: true }], submit: "Approve",
        onSubmit: async (d) => { await api(`/root/payment-requests/${p.id}/approve/`, { method: "POST", body: d }); toast("Approved: subscription extended.", "success"); load(); },
      }),
      no: (p) => formModal({
        title: `Reject ${p.reference}`, fields: [{ name: "note", label: "Why (the owner sees this)", required: true, full: true }], submit: "Reject",
        onSubmit: async (d) => { await api(`/root/payment-requests/${p.id}/reject/`, { method: "POST", body: d }); toast("Rejected.", "success"); load(); },
      }),
    });
  }
  await load();
}

// ------------------------------------------------------------- Storage (TB6) --
function bytes(n) {
  if (n == null) return "—";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i ? 1 : 0)} ${u[i]}`;
}

async function storage() {
  const r = await api("/root/storage/");
  const rows = r.restaurants;
  content.innerHTML = `<div class="grid grid-3" style="margin-bottom:16px">
      <div class="card stat"><div class="label">Database (${esc(r.database)})</div><div class="value">${bytes(r.database_bytes)}</div></div>
      <div class="card stat"><div class="label">Uploaded files</div><div class="value">${bytes(r.file_bytes)}</div><div class="hint">${r.files} files</div></div>
      <div class="card stat"><div class="label">Restaurants</div><div class="value">${rows.length}</div></div></div>
    <div class="card" id="list"></div>`;
  content.querySelector("#list").innerHTML = tableHtml([
    { label: "Restaurant", render: (x) => `<strong>${esc(x.name)}</strong> ${x.is_active ? "" : badge("inactive")}` },
    ...r.labels.map((l) => ({ label: l, cls: "num", sort: (x) => x.rows[l] || 0, render: (x) => (x.rows[l] || 0).toLocaleString() })),
    { label: "Files", cls: "num", sort: (x) => x.file_bytes, render: (x) => `${bytes(x.file_bytes)}<div class="muted small">${x.files}</div>` },
  ], rows, "No restaurants.");
}

// -------------------------------------------------------- Subscriptions --
async function subscriptions() {
  const planList = await apiAll("/root/plans/");
  const activePlans = planList.filter((p) => p.is_active);
  const initial = new URLSearchParams(location.search);
  content.innerHTML = `
    <div class="toolbar">
      <input id="q" placeholder="Search restaurant, phone, owner…" style="max-width:260px">
      <select id="status" style="max-width:170px">
        <option value="">All statuses</option><option value="trial">Trial</option><option value="active">Active</option>
        <option value="grace">Grace period</option><option value="expired">Expired</option><option value="cancelled">Cancelled</option>
      </select>
      <select id="plan" style="max-width:170px"><option value="">All plans</option>
        ${planList.map((p) => `<option value="${p.id}" translate="no">${esc(p.name)}</option>`).join("")}</select>
      <select id="ending" style="max-width:190px">
        <option value="">Any end date</option><option value="7">Ending in 7 days</option><option value="30">Ending in 30 days</option>
      </select>
      <div class="spacer"></div>
    </div>
    <div class="card" id="list"><div class="loading">Loading…</div></div>`;
  const $ = (id) => content.querySelector(id);
  $("#status").value = initial.get("status") || "";
  $("#ending").value = initial.get("ending") || "";
  let timer;
  $("#q").oninput = () => { clearTimeout(timer); timer = setTimeout(load, 300); };
  ["#status", "#plan", "#ending"].forEach((id) => { $(id).onchange = load; });

  const daysLeft = (s) => {
    if (s.billing_cycle === "lifetime") return `<span class="days-left">Lifetime</span>`;
    if (s.days_left < 0) return `<span class="days-left over">${tr("{0} days over", -s.days_left)}</span>`;
    return `<span class="days-left ${s.days_left <= 7 ? "soon" : ""}">${tr("{0} days left", s.days_left)}</span>`;
  };

  async function load() {
    const rows = await apiAll("/root/subscriptions/", { search: $("#q").value, status: $("#status").value, plan: $("#plan").value,
      ending_within: $("#ending").value });
    const list = $("#list");
    list.innerHTML = tableHtml([
      { label: "Restaurant", render: (s) => `<strong>${esc(s.restaurant_name)}</strong>${s.restaurant_active ? "" : ` ${badge("suspended")}`}
        <div class="muted small">${esc([s.owner, s.phone].filter(Boolean).join(" · "))}</div>` },
      { label: "Plan", render: (s) => `<span translate="no">${esc(s.plan_name)}</span><div class="muted small">${esc(s.billing_cycle)}</div>` },
      { label: "Status", render: (s) => badge(s.status) },
      { label: "Started", render: (s) => dateOnly(s.started_at) },
      { label: "Paid until", render: (s) => `${dateOnly(s.current_period_end)}<div>${daysLeft(s)}</div>` },
      { label: "Unpaid invoices", cls: "num", render: (s) => (s.unpaid_invoices ? `<a href="/app/root/invoices/?status=unpaid">${s.unpaid_invoices}</a>` : "0") },
      { label: "", cls: "actions", render: (s) => `<button class="btn btn-sm" data-act="extend">Extend</button>
        <button class="btn btn-sm" data-act="plan">Change plan</button>
        <button class="btn btn-sm" data-act="invoice">Invoice</button>
        ${s.status === "cancelled" ? `<button class="btn btn-sm" data-act="reopen">Re-open</button>`
          : `<button class="btn btn-sm btn-danger" data-act="cancel">Cancel</button>`}` },
    ], rows, "No subscriptions match.");
    onActions(list, rows, {
      extend: (s) => formModal({
        title: `Extend — ${s.restaurant_name}`,
        intro: "Adds free days to the paid time, from today if it is already over. No invoice is made.",
        fields: [
          { name: "days", label: "Days to add", type: "number", min: 1, max: 3660, required: true, value: 30 },
          { name: "note", label: "Why (kept in the audit log)", full: true },
        ],
        submit: "Extend",
        onSubmit: async (d) => {
          const r = await api(`/root/subscriptions/${s.id}/extend/`, { method: "POST", body: { ...d, days: Number(d.days) } });
          toast(tr("Paid until {0}.", dateOnly(r.current_period_end)), "success");
          load();
        },
      }),
      plan: (s) => changePlan({ id: s.restaurant, name: s.restaurant_name, subscription: { plan: { id: s.plan }, billing_cycle: s.billing_cycle } },
        activePlans, load),
      invoice: async (s) => {
        const inv = await api(`/root/restaurants/${s.restaurant}/renew/`, { method: "POST", body: {} });
        toast(`Invoice ${inv.number} issued: ${money(inv.amount)}.`, "success");
        load();
      },
      cancel: async (s) => {
        if (!(await confirmBox(tr("Cancel the subscription of {0}? Its staff can no longer work until you re-open or extend it.", s.restaurant_name),
          { danger: true, ok: "Cancel subscription" }))) return;
        await api(`/root/subscriptions/${s.id}/cancel/`, { method: "POST" });
        toast("Subscription cancelled.", "success");
        load();
      },
      reopen: async (s) => {
        await api(`/root/subscriptions/${s.id}/reopen/`, { method: "POST" });
        toast("Subscription re-opened.", "success");
        load();
      },
    });
  }
  await load();
}

// ------------------------------------------------------------- Settings --
async function settingsPage() {
  let data = await api("/root/settings/");
  const fields = [
    { type: "heading", label: "Platform" },
    { name: "name", label: "Platform name", required: true, help: "Shown at the top of the panel" },
    { name: "support_phone", label: "Support phone" },
    { name: "support_email", label: "Support email", type: "email" },
    { name: "support_address", label: "Office address" },
    { type: "heading", label: "New restaurants" },
    { name: "default_currency", label: "Default currency", help: "3 letters, e.g. BDT. Empty = server setting" },
    { name: "default_timezone", label: "Default time zone", help: "e.g. Asia/Dhaka. Empty = server setting" },
    { name: "self_signup", label: "Restaurants may sign up themselves with a free trial", type: "checkbox", full: true },
    { type: "heading", label: "Billing" },
    { name: "grace_days", label: "Grace days", type: "number", min: 0, max: 60, help: "Days a restaurant keeps working after its paid time ends" },
    { name: "payment_instructions", label: "How owners pay you", type: "textarea", rows: 5,
      help: "Shown on every owner's billing page: bank account, bKash / Nagad numbers, account names." },
  ];
  const srv = data.server;
  const yes = (ok, text) => (ok ? badge("active", text || "Ready") : badge("cancelled", "Not set"));
  content.innerHTML = `
    <div class="grid grid-2" style="align-items:start">
      <div class="card"><div style="padding:16px 16px 0"><div class="logo-pick" id="logo"></div>
        <h3 class="full" style="margin:6px 0 10px">Appearance</h3>
        <p class="muted small" style="margin:-4px 0 10px">The look of the whole software for every restaurant. Click to try it; it is kept when you save.</p>
        <div class="look-grid" id="looks"></div>
        <div class="field" style="margin:14px 0 4px"><label>Main colour</label><div class="tint-row" id="tints"></div></div></div>
        <form id="f" style="padding:0 16px 16px">${formHtml(fields, data)}</form>
        <div class="row" style="padding:0 16px 16px"><span class="muted small">${tr("Last saved {0}", dt(data.updated_at))}</span><div class="spacer"></div>
          <button class="btn btn-primary" id="save">Save settings</button></div></div>
      ${card("Server settings", `<p class="muted small" style="margin-top:0">These live in the server's .env file. Passwords and keys are never shown here.</p>
        <dl class="server-list">
          <dt>Online payment gateway</dt><dd>${srv.payment_gateway ? `<span translate="no">${esc(srv.payment_gateway)}</span> ${yes(srv.payment_gateway_ready)}` : badge("cancelled", "Off")}</dd>
          <dt>Payment currency</dt><dd translate="no">${esc(srv.payment_currency)}</dd>
          <dt>Website domain</dt><dd>${srv.website_base_domain ? `<span translate="no">*.${esc(srv.website_base_domain)}</span>` : badge("cancelled", "Not set")}</dd>
          <dt>Public address</dt><dd translate="no">${esc(srv.site_url || "—")}</dd>
          <dt>Sending e-mail</dt><dd>${yes(srv.email_ready)}</dd>
          <dt>AI helpers</dt><dd>${yes(srv.ai_ready)}</dd>
          <dt>Mode</dt><dd>${srv.debug ? badge("orange", "Development") : badge("active", "Live")}</dd>
        </dl>`)}
    </div>`;
  const logoBox = content.querySelector("#logo");
  const drawLogo = () => {
    logoBox.innerHTML = `<div class="logo-box">${data.logo ? `<img src="${esc(data.logo)}" alt="">` : `<span>${esc((data.name || "R")[0].toUpperCase())}</span>`}</div>
      <div><strong>Software logo</strong><p class="muted small" style="margin:2px 0 8px">Square picture, JPG, PNG or WebP, up to 1 MB. Shown in the panel, sign-in page, landing page and browser tab.</p>
        <label class="btn btn-sm">Choose logo<input type="file" accept="image/jpeg,image/png,image/webp" hidden></label>
        ${data.logo ? `<button type="button" class="btn btn-sm btn-danger" data-del>Remove</button>` : ""}</div>`;
    logoBox.querySelector("input").onchange = async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      if (f.size > 1024 * 1024) { toast(tr("{0} is bigger than 1 MB.", f.name), "error"); return; }
      const fd = new FormData();
      fd.append("image", f);
      try { data = await api("/root/settings/logo/", { method: "POST", body: fd }); setBrandLogo(data.logo); drawLogo(); toast("Logo saved.", "success"); }
      catch (err) { showError(err); }
    };
    logoBox.querySelector("[data-del]")?.addEventListener("click", async () => {
      try { data = await api("/root/settings/logo/", { method: "DELETE" }); setBrandLogo(""); drawLogo(); toast("Logo removed.", "success"); }
      catch (err) { showError(err); }
    });
  };
  // show the new logo in the sidebar at once
  const setBrandLogo = (url) => {
    const brand = document.querySelector("a.brand");
    if (!brand) return;
    brand.querySelector(".brand-logo, .brand-mark")?.remove();
    brand.insertAdjacentHTML("afterbegin", url ? `<img class="brand-logo" src="${esc(url)}" alt="">`
      : `<span class="brand-mark">${esc((data.name || "R")[0].toUpperCase())}</span>`);
  };
  drawLogo();

  // Appearance: 4 layouts × 6 colours, previewed live on this page
  const STYLES = [["classic", "Light", "White menu on the left (default)"], ["dark", "Dark menu", "Dark menu on the left, light pages"],
    ["topnav", "Top menu", "Menu across the top, full-width pages"], ["vivid", "Colourful", "Coloured menu, compact for busy screens"]];
  const TINTS = [["blue", "#2563eb"], ["emerald", "#059669"], ["violet", "#7c3aed"], ["orange", "#ea580c"], ["rose", "#e11d48"], ["teal", "#0d9488"]];
  let look = { panel_style: data.panel_style || "classic", panel_color: data.panel_color || "blue" };
  const applyLook = () => {
    const html = document.documentElement;
    [...html.classList].filter((c) => c.startsWith("ui-") || c.startsWith("tint-")).forEach((c) => html.classList.remove(c));
    html.classList.add(`ui-${look.panel_style}`, `tint-${look.panel_color}`);
  };
  const drawLooks = () => {
    content.querySelector("#looks").innerHTML = STYLES.map(([v, name, hint]) => `<button type="button" class="look-card ${look.panel_style === v ? "active" : ""}" data-style="${v}">
      <span class="look-mini ${v}"><span class="lm-side"><i></i><i></i><i></i><i></i></span><span class="lm-main"><b></b><s></s></span></span>
      <strong>${esc(tr(name))}</strong><small>${esc(tr(hint))}</small></button>`).join("");
    const tints = data.logo_color ? [["logo", data.logo_color], ...TINTS] : TINTS;
    content.querySelector("#tints").innerHTML = tints.map(([v, hex]) => `<button type="button" class="tint-dot ${look.panel_color === v ? "active" : ""}"
      data-tint="${v}" style="background:${hex}" title="${esc(tr(v === "logo" ? "Logo colour" : v))}" aria-label="${esc(tr(v === "logo" ? "Logo colour" : v))}"></button>`).join("");
    content.querySelectorAll("[data-style]").forEach((b) => { b.onclick = () => { look.panel_style = b.dataset.style; applyLook(); drawLooks(); }; });
    content.querySelectorAll("[data-tint]").forEach((b) => { b.onclick = () => { look.panel_color = b.dataset.tint; applyLook(); drawLooks(); }; });
  };
  drawLooks();
  const form = content.querySelector("#f");
  content.querySelector("#save").onclick = async () => {
    const d = readForm(form, fields.filter((f) => f.name));
    d.grace_days = Number(d.grace_days || 0);
    Object.assign(d, look);
    const saved = await api("/root/settings/", { method: "PATCH", body: d });
    toast("Settings saved.", "success");
    document.querySelectorAll("[data-platform-name]").forEach((el) => { el.textContent = saved.name; });
  };
}
