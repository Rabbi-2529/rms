// Restaurant pages: dashboard, branches, staff, settings.
import {
  ROLE_LABELS, api, apiAll, badge, boot, card, dateOnly, dt, esc, formHtml, formModal, limitText,
  money, onActions, readForm, showError, tableHtml, toast, lang, confirmBox,
} from "./core.js";
import { renderChart } from "./charts.js";

const page = document.body.dataset.page;
const ADMIN = ["owner", "manager"];
const ctx = await boot({ roles: page === "dashboard" ? null : ADMIN });
if (ctx.user.is_root) location.href = "/app/root/";
const { user, content } = ctx;
const isOwner = user.role === "owner";

const PAGES = { dashboard, branches, staff, settings };
PAGES[page]().catch(showError);

function meter(used, limit) {
  if (limit === null) return `<div class="meter"><span style="width:6%"></span></div>`;
  const pct = limit ? Math.min(100, (used / limit) * 100) : 100;
  return `<div class="meter ${used >= limit ? "full" : ""}"><span style="width:${pct}%"></span></div>`;
}

// ------------------------------------------------------------ Dashboard --
async function dashboard() {
  const pctTxt = (v) => (v === null || v === undefined ? "" : `<span class="delta ${v >= 0 ? "up" : "down"}">${v >= 0 ? "▲" : "▼"} ${Math.abs(v).toFixed(1)}%</span>`);
  const canDash = ["owner", "manager", "accountant", "hr"].includes(user.role);
  const branchChoice = !user.branch && ctx.branches.length > 1;
  const pick = branchChoice ? (localStorage.getItem("rms_dash_branch") || "all") : "";
  const [r, d] = await Promise.all([
    api("/restaurant/"),
    canDash ? api("/reports/dashboard/", { query: pick ? { branch: pick } : {} }).catch(() => null) : null,
  ]);
  const sub = r.subscription;
  const stat = (label, value, hint = "", extra = "", cls = "") =>
    `<div class="card stat ${cls}"><div class="label">${esc(label)}</div><div class="value">${value}</div><div class="hint">${hint}</div>${extra}</div>`;
  const hasReports = (user.modules || []).includes("reports");
  let live = "";
  if (d?.today) {
    const t = d.today;
    live = `<div class="dash-top">
        ${stat("Sales today", money(t.net), `${pctTxt(t.vs_last_week)} vs last ${new Date(Date.now() - 7 * 864e5).toLocaleDateString(undefined, { weekday: "long" })} by ${esc(d.time)} (${money(t.last_week_same_time)})`, "", "dash-hero")}
        ${stat("Orders", t.orders, `${t.guests} guest(s) · avg bill ${money(t.avg_bill)}`)}
        ${stat("Open now", t.open_orders, `${money(t.open_value)} on open bills · <a href="/app/orders/?status=open">View</a>`)}
        ${d.food_cost_7d !== undefined ? stat("Food cost (7 days)", d.food_cost_7d === null ? "—" : `${d.food_cost_7d.toFixed(1)}%`, "ingredients used ÷ food sales")
          : stat("Yesterday", money(t.yesterday), pctTxt(t.vs_yesterday) + " today so far vs all of yesterday")}
      </div>
      <div class="grid grid-2" style="margin-top:16px">
        <section class="card card-body" id="ch-hourly"></section>
        <section class="card card-body" id="ch-trend"></section>
      </div>
      <div class="grid grid-${d.branches ? 3 : 2}" style="margin-top:16px">
        ${card("Top items today", d.top_items.length ? `<ol class="rank-list">${d.top_items.map((x, i) => `<li><span class="n">${i + 1}</span><span>${esc(x.name)}<div class="sub">${money(x.sales)}</div></span><strong>${x.qty}</strong></li>`).join("")}</ol>` : `<div class="empty small">No sales yet today.</div>`,
          hasReports ? `<a class="btn btn-sm btn-ghost" href="/app/reports/sales-items/">Report</a>` : "")}
        ${card("Payments today", d.payments.length ? `<ol class="rank-list">${d.payments.map((x) => `<li><span></span><span>${esc(x.method)}</span><strong>${money(x.amount)}</strong></li>`).join("")}</ol>` : `<div class="empty small">No payments yet today.</div>`,
          hasReports ? `<a class="btn btn-sm btn-ghost" href="/app/reports/sales-payments/">Report</a>` : "")}
        ${d.branches ? card("Branches today", `<ol class="rank-list">${[...d.branches].sort((a, b) => b.net - a.net).map((x, i) => `<li><span class="n">${i + 1}</span><span>${esc(x.branch)}<div class="sub">${x.orders} order(s) · ${x.open} open</div></span><strong>${money(x.net)}</strong></li>`).join("")}</ol>`,
          hasReports && ["owner", "accountant"].includes(user.role) ? `<a class="btn btn-sm btn-ghost" href="/app/reports/branches/">Report</a>` : "") : ""}
      </div>`;
  }
  const alerts = d?.alerts?.length ? card("Needs attention", `<div class="dash-alerts">${d.alerts.map((a) => `<a href="${esc(a.href)}"><span class="sym ${esc(a.kind)}" aria-hidden="true">${a.kind === "blue" ? "i" : "!"}</span>${esc(a.text)}<span class="spacer"></span>›</a>`).join("")}</div>`) : "";
  const warn = sub && sub.status === "grace"
    ? `<p class="notice warn">Your subscription ended on ${dateOnly(sub.current_period_end)}. Renew before ${dateOnly(sub.grace_ends_at)} to keep making changes.</p>`
    : sub && sub.status === "expired"
      ? `<p class="notice danger">Your subscription has expired. The system is read-only until it is renewed.</p>` : "";
  const branchSel = branchChoice && d ? `<select id="dash-branch" style="max-width:200px" data-plain><option value="all">All branches</option>${ctx.branches.map((b) => `<option value="${b.id}">${esc(b.name)}</option>`).join("")}</select>` : "";
  content.innerHTML = `
    ${warn}
    ${d ? `<div class="toolbar"><span class="muted">${esc(d.branch_name)} · ${dateOnly(d.date)} · updated ${esc(d.time)}</span><span class="spacer"></span>
      ${branchSel}<button class="btn btn-sm" id="dash-refresh">Refresh</button>${hasReports ? `<a class="btn btn-sm" href="/app/reports/">All reports</a>` : ""}</div>` : ""}
    ${live}
    ${alerts ? `<div style="margin-top:16px">${alerts}</div>` : ""}
    <div class="grid grid-4" style="margin-top:16px">
      ${stat("Branches", `${r.usage.branches.used} <span class="muted small">/ ${limitText(r.usage.branches.limit)}</span>`, "", meter(r.usage.branches.used, r.usage.branches.limit))}
      ${stat("Users", `${r.usage.users.used} <span class="muted small">/ ${limitText(r.usage.users.limit)}</span>`, "", meter(r.usage.users.used, r.usage.users.limit))}
    </div>
    <div class="grid grid-2" style="margin-top:16px">
      ${card("Subscription", `<dl class="details">
        <dt>Plan</dt><dd><strong>${esc(sub?.plan?.name || "—")}</strong> ${sub ? badge(sub.status) : ""}</dd>
        <dt>Billing</dt><dd>${esc(sub?.billing_cycle || "—")}</dd>
        <dt>Paid until</dt><dd>${dateOnly(sub?.current_period_end)}</dd>
        <dt>Modules</dt><dd>${(sub?.plan?.modules || []).map((m) => badge("brand", m)).join(" ")}</dd>
      </dl>`)}
      ${card("Quick links", `<div class="row">
        ${(user.modules || []).includes("oms") ? `<a class="btn btn-primary" href="/app/pos/">Open POS</a>
        <a class="btn" href="/app/kitchen/">Kitchen display</a><a class="btn" href="/app/menu/">Menu</a>` : ""}
        ${ADMIN.includes(user.role) ? `<a class="btn" href="/app/staff/">Staff</a><a class="btn" href="/app/branches/">Branches</a>` : ""}
      </div><p class="muted small" style="margin-top:14px">${esc(r.name)} · ${esc(r.currency)} · ${esc(r.timezone)}</p>`)}
    </div>`;
  if (d?.hourly) renderChart(content.querySelector("#ch-hourly"), d.hourly);
  if (d?.trend) renderChart(content.querySelector("#ch-trend"), d.trend);
  const sel = content.querySelector("#dash-branch");
  if (sel) {
    sel.value = pick;
    sel.onchange = () => { localStorage.setItem("rms_dash_branch", sel.value); dashboard().catch(showError); };
  }
  content.querySelector("#dash-refresh")?.addEventListener("click", () => dashboard().catch(showError));
}

// ------------------------------------------------------------- Branches --
async function branches() {
  async function load() {
    const [r, rows] = await Promise.all([api("/restaurant/"), apiAll("/branches/")]);
    const u = r.usage.branches;
    const limitNote = !u.can_add && isOwner
      ? `<p class="notice warn">${r.can_create_branch
        ? `Your ${esc(r.subscription?.plan?.name || "")} plan allows ${limitText(u.limit)} active branch(es). Contact the platform admin to upgrade.`
        : "Branch creation is turned off for your account. Contact the platform admin."}</p>` : "";
    content.innerHTML = `
      ${limitNote}
      <div class="toolbar">
        <span class="muted">${u.used} of ${limitText(u.limit)} branches in use</span>
        <div class="spacer"></div>
        ${isOwner ? `<button class="btn btn-primary" id="new" ${u.can_add ? "" : "disabled"}>+ New branch</button>` : ""}
      </div>
      <div class="card" id="list"></div>`;
    content.querySelector("#new")?.addEventListener("click", () => editBranch(null));
    const list = content.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Branch", render: (b) => `<strong>${esc(b.name)}</strong> ${b.is_main ? badge("brand", "Main") : ""}<div class="muted small">${esc(b.address || "")}</div>` },
      { label: "Code", render: (b) => `<span class="mono">${esc(b.code)}</span>` },
      { label: "Phone", render: (b) => esc(b.phone || "—") },
      { label: "Staff", cls: "num", render: (b) => b.staff_count },
      { label: "Status", render: (b) => (b.is_active ? badge("active") : badge("inactive")) },
      { label: "", cls: "actions", render: (b) => `<button class="btn btn-sm" data-act="edit">Edit</button>
        ${isOwner && !b.is_main ? (b.is_active
          ? `<button class="btn btn-sm btn-danger" data-act="off">Deactivate</button>`
          : `<button class="btn btn-sm" data-act="on">Activate</button>`) : ""}` },
    ], rows);
    onActions(list, rows, {
      edit: (b) => editBranch(b),
      off: async (b) => { await api(`/branches/${b.id}/deactivate/`, { method: "POST" }); toast("Branch deactivated.", "success"); load(); },
      on: async (b) => { await api(`/branches/${b.id}/activate/`, { method: "POST" }); toast("Branch activated.", "success"); load(); },
    });
  }
  function editBranch(b) {
    formModal({
      title: b ? `Edit ${b.name}` : "New branch",
      fields: [
        { name: "name", label: "Name", required: true },
        { name: "code", label: "Code", help: "Empty = automatic" },
        { name: "phone", label: "Phone" },
        { name: "email", label: "Email", type: "email" },
        { name: "address", label: "Address", type: "textarea", rows: 2 },
      ],
      values: b || {},
      onSubmit: async (d) => {
        await api(b ? `/branches/${b.id}/` : "/branches/", { method: b ? "PATCH" : "POST", body: d });
        toast("Branch saved.", "success");
        load();
      },
    });
  }
  await load();
}

// ---------------------------------------------------------------- Staff --
async function staff() {
  const [{ roles }, branchList] = await Promise.all([api("/roles/"), apiAll("/branches/", { is_active: true })]);
  const assignable = roles.filter((r) => r.can_assign);
  const BRANCH_ROLES = ["manager", "cashier", "waiter", "chef", "rider", "storekeeper"];
  content.innerHTML = `
    <div class="toolbar">
      <input id="q" placeholder="Search name, username, phone…" style="max-width:260px">
      <select id="role" style="max-width:170px"><option value="">All roles</option>
        ${roles.map((r) => `<option value="${r.value}">${esc(r.label)}</option>`).join("")}</select>
      ${user.branch ? "" : `<select id="branch" style="max-width:170px"><option value="">All branches</option>
        ${branchList.map((b) => `<option value="${b.id}">${esc(b.name)}</option>`).join("")}</select>`}
      <div class="spacer"></div>
      <button class="btn btn-primary" id="new">+ Add staff</button>
    </div>
    <div class="card" id="list"></div>`;
  const q = content.querySelector("#q");
  const roleSel = content.querySelector("#role");
  const branchSel = content.querySelector("#branch");
  let timer;
  q.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 300); };
  roleSel.onchange = load;
  if (branchSel) branchSel.onchange = load;
  content.querySelector("#new").onclick = () => editUser(null);

  async function load() {
    const rows = await apiAll("/users/", { search: q.value, role: roleSel.value, branch: branchSel?.value });
    const list = content.querySelector("#list");
    const canManage = (u) => assignable.some((r) => r.value === u.role) && u.id !== user.id;
    list.innerHTML = tableHtml([
      { label: "Name", render: (u) => `<strong>${esc([u.first_name, u.last_name].filter(Boolean).join(" ") || u.username)}</strong><div class="muted small">@${esc(u.username)}</div>` },
      { label: "Role", render: (u) => esc(u.role_display) },
      { label: "Branch", render: (u) => esc(u.branch_name || "All branches") },
      { label: "Phone", render: (u) => esc(u.phone || "—") },
      { label: "Last sign-in", render: (u) => dt(u.last_login) },
      { label: "Status", render: (u) => (u.is_active ? badge("active") : badge("inactive")) },
      { label: "", cls: "actions", render: (u) => canManage(u) ? `
        <button class="btn btn-sm" data-act="edit">Edit</button>
        <button class="btn btn-sm" data-act="pin">PIN</button>
        <button class="btn btn-sm" data-act="pw">Password</button>
        ${u.is_active ? `<button class="btn btn-sm btn-danger" data-act="off">Deactivate</button>` : `<button class="btn btn-sm" data-act="on">Activate</button>`}` : "" },
    ], rows, "No staff yet.", { search: false });
    onActions(list, rows, {
      edit: (u) => editUser(u),
      pin: (u) => formModal({
        title: `POS PIN for ${u.username}`, submit: "Set PIN",
        fields: [{ name: "pin", label: "PIN (4–6 digits)", type: "password", required: true, full: true }],
        onSubmit: async (d) => { await api(`/users/${u.id}/set-pin/`, { method: "POST", body: d }); toast("PIN set.", "success"); },
      }),
      pw: (u) => formModal({
        title: `New password for ${u.username}`, submit: "Set password",
        fields: [{ name: "password", label: "New password", type: "password", required: true, full: true, autocomplete: "new-password" }],
        onSubmit: async (d) => { await api(`/users/${u.id}/reset-password/`, { method: "POST", body: d }); toast("Password changed.", "success"); },
      }),
      off: async (u) => { await api(`/users/${u.id}/deactivate/`, { method: "POST" }); toast("User deactivated.", "success"); load(); },
      on: async (u) => { await api(`/users/${u.id}/activate/`, { method: "POST" }); toast("User activated.", "success"); load(); },
    });
  }

  function editUser(u) {
    const fields = [
      { name: "first_name", label: "First name" },
      { name: "last_name", label: "Last name" },
      ...(u ? [] : [{ name: "username", label: "Username", required: true, autocomplete: "off" }]),
      ...(u ? [] : [{ name: "password", label: "Password", type: "password", required: true, autocomplete: "new-password", help: "At least 8 characters" }]),
      { name: "role", label: "Role", type: "select", required: true, options: assignable.map((r) => ({ value: r.value, label: r.label })) },
      ...(user.branch ? [] : [{ name: "branch", label: "Branch", type: "select", nullable: true,
        options: [{ value: "", label: "All branches (owner-level roles)" }, ...branchList.map((b) => ({ value: b.id, label: b.name }))],
        help: `Needed for ${BRANCH_ROLES.map((r) => ROLE_LABELS[r].toLowerCase()).join(", ")}` }]),
      { name: "phone", label: "Phone" },
      { name: "email", label: "Email", type: "email" },
      { name: "language", label: "Language", type: "select", options: [{ value: "en", label: "English" }, { value: "bn", label: "বাংলা (Bangla)" }],
        help: "Screens and report emails for this person; they can change it themselves" },
    ];
    formModal({
      title: u ? `Edit ${u.username}` : "Add staff", fields,
      values: u || { role: "waiter", branch: branchList[0]?.id, language: lang },
      submit: u ? "Save" : "Create account",
      onSubmit: async (d) => {
        if (d.branch !== undefined && d.branch !== null) d.branch = Number(d.branch);
        await api(u ? `/users/${u.id}/` : "/users/", { method: u ? "PATCH" : "POST", body: d });
        toast(u ? "Saved." : "Staff account created.", "success");
        load();
      },
    });
  }
  await load();
}

// ------------------------------------------------------------- Settings --
async function settings() {
  const hasOms = (user.modules || []).includes("oms");
  const [r, pos] = await Promise.all([api("/restaurant/"), hasOms ? api("/pos-settings/") : null]);
  const profileFields = [
    { name: "name", label: "Restaurant name", required: true },
    { name: "phone", label: "Phone" },
    { name: "email", label: "Email", type: "email" },
    { name: "vat_number", label: "VAT / BIN number" },
    { name: "currency", label: "Currency" },
    { name: "timezone", label: "Time zone", help: "e.g. Asia/Dhaka, Europe/London" },
    { name: "address", label: "Address", type: "textarea", rows: 2 },
  ];
  const posFields = [
    { name: "default_tax_rate", label: "Default VAT %", type: "number", step: "0.01", min: 0, help: "Items without their own rate" },
    { name: "service_charge_rate", label: "Service charge %", type: "number", step: "0.01", min: 0 },
    { name: "cashier_max_discount_percent", label: "Cashier max discount %", type: "number", step: "0.01", min: 0, help: "More needs a manager" },
    { name: "service_charge_dine_in_only", label: "Service charge on dine-in only", type: "checkbox" },
    { name: "allow_credit_sales", label: "Allow credit sales (pay later)", type: "checkbox" },
    { name: "receipt_header", label: "Receipt header", type: "textarea", rows: 2 },
    { name: "receipt_footer", label: "Receipt footer", type: "textarea", rows: 2 },
    { name: "qr_mode", label: "Guests scanning the table QR code can", type: "select",
      options: [{ value: "order", label: "See the menu and order" }, { value: "menu", label: "Only see the menu" }, { value: "off", label: "Nothing (turned off)" }],
      help: "Print the codes on Setup → Tables" },
    { name: "qr_auto_send", label: "Send guest orders to the kitchen at once (no staff check)", type: "checkbox" },
    { name: "qr_waiter_calls", label: "Guests can call a waiter / ask for the bill", type: "checkbox" },
  ];
  const save = (id) => (isOwner ? `<div class="row" style="justify-content:flex-end"><button class="btn btn-primary" id="${id}">Save</button></div>` : "");
  content.innerHTML = `
    <div class="tabs">
      <button class="tab active" data-tab="profile">Restaurant</button>
      ${hasOms ? `<button class="tab" data-tab="pos">POS &amp; receipts</button>` : ""}
      ${hasOms ? `<button class="tab" data-tab="methods">Payment methods</button>` : ""}
      ${isOwner ? `<button class="tab" data-tab="billing">Subscription invoices</button>` : ""}
      <button class="tab" data-tab="me">My account</button>
    </div>
    <div data-pane="profile">${card("", `<form id="profile">${formHtml(profileFields, r)}</form>${save("save-profile")}`)}</div>
    ${hasOms ? `<div data-pane="pos" hidden>${card("", `<form id="pos">${formHtml(posFields, pos)}</form>${save("save-pos")}`)}</div>` : ""}
    ${hasOms ? `<div data-pane="methods" hidden><div class="card" id="methods"><div class="loading">Loading…</div></div></div>` : ""}
    <div data-pane="billing" hidden><div class="card" id="invoices"><div class="loading">Loading…</div></div></div>
    <div data-pane="me" hidden>${card("", `
      <div class="row"><button class="btn" id="change-pw">Change my password</button><button class="btn" id="my-pin">Set my POS PIN</button></div>`)}</div>`;
  if (!isOwner) content.querySelectorAll("#profile input, #profile textarea, #pos input, #pos textarea, #pos select").forEach((el) => { el.disabled = true; });

  content.querySelectorAll(".tab").forEach((t) => {
    t.onclick = async () => {
      content.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
      content.querySelectorAll("[data-pane]").forEach((p) => { p.hidden = p.dataset.pane !== t.dataset.tab; });
      if (t.dataset.tab === "billing") loadInvoices().catch(showError);
      if (t.dataset.tab === "methods") loadMethods().catch(showError);
    };
  });
  // #methods, #billing... open that tab (also the gateway's way back to the invoices)
  const openHashTab = () => {
    const key = location.hash.slice(1);
    if (key) content.querySelector(`.tab[data-tab="${CSS.escape(key)}"]`)?.click();
  };
  window.addEventListener("hashchange", openHashTab);
  openHashTab();
  content.querySelector("#save-profile")?.addEventListener("click", async () => {
    try {
      await api("/restaurant/", { method: "PATCH", body: readForm(content.querySelector("#profile"), profileFields) });
      toast("Restaurant saved.", "success");
    } catch (e) { showError(e); }
  });
  content.querySelector("#save-pos")?.addEventListener("click", async () => {
    try {
      await api("/pos-settings/", { method: "PATCH", body: readForm(content.querySelector("#pos"), posFields) });
      toast("POS settings saved.", "success");
    } catch (e) { showError(e); }
  });
  content.querySelector("#change-pw").onclick = () => formModal({
    title: "Change my password", submit: "Change",
    fields: [{ name: "old_password", label: "Current password", type: "password", required: true, full: true },
      { name: "new_password", label: "New password", type: "password", required: true, full: true, autocomplete: "new-password" }],
    onSubmit: async (d) => { await api("/auth/change-password/", { method: "POST", body: d }); toast("Password changed.", "success"); },
  });
  content.querySelector("#my-pin").onclick = () => formModal({
    title: "My POS PIN", submit: "Save PIN",
    fields: [{ name: "pin", label: "PIN (4–6 digits)", type: "password", required: true, full: true }],
    onSubmit: async (d) => { await api("/auth/me/pin/", { method: "POST", body: d }); toast("PIN saved.", "success"); },
  });

  // Payment methods the cashier picks at the POS (Cash, Card, bKash, Nagad...), each tied to an account.
  const KINDS = [["cash", "Cash"], ["card", "Card"], ["mobile", "Mobile wallet"], ["bank", "Bank transfer"], ["other", "Other"]];
  async function loadMethods() {
    const box = content.querySelector("#methods");
    const hasBooks = (user.modules || []).includes("accounts");
    const [rows, accounts] = await Promise.all([
      api("/payment-methods/"),
      hasBooks && isOwner ? apiAll("/accounts/chart/", { is_active: true }).catch(() => []) : [],
    ]);
    const moneyAccounts = accounts.filter((a) => ["cash", "bank", "wallet"].includes(a.kind));
    box.innerHTML = `
      <div class="row" style="padding:14px 16px 10px"><p class="muted small" style="margin:0;flex:1">
        <span>Cashiers choose one of these when taking a payment. Only cash methods count toward the cash drawer.</span>
        ${hasBooks ? "<span>Each method's money goes to its account in the books (empty = the default account of its kind).</span>" : ""}</p>
        <div class="spacer"></div>${isOwner ? `<button class="btn btn-primary" id="pm-add">+ Add method</button>` : ""}</div>
      ${tableHtml([
        { label: "Order", cls: "num", render: (x) => x.sort_order },
        { label: "Name", render: (x) => `<strong>${esc(x.name)}</strong>` },
        { label: "Kind", render: (x) => esc(x.kind_display) },
        ...(hasBooks ? [{ label: "Account", render: (x) => (x.account_name ? esc(x.account_name) : `<span class="muted">Default</span>`) }] : []),
        { label: "Transaction id", render: (x) => (x.needs_reference ? "Required" : `<span class="muted">Optional</span>`) },
        { label: "Payments", cls: "num", render: (x) => x.used },
        { label: "Status", render: (x) => badge(x.is_active ? "active" : "inactive") },
        ...(isOwner ? [{ label: "", cls: "actions", render: (x) => `<button class="btn btn-sm" data-act="edit">Edit</button>
          <button class="btn btn-sm" data-act="toggle">${x.is_active ? "Turn off" : "Turn on"}</button>
          ${x.used ? "" : `<button class="btn btn-sm btn-danger" data-act="del">Delete</button>`}` }] : []),
      ], rows, "No payment methods.")}`;
    const fields = [
      { name: "name", label: "Name", required: true, placeholder: "e.g. bKash, Visa / Master card" },
      { name: "kind", label: "Kind", type: "select", required: true, options: KINDS.map(([value, label]) => ({ value, label })),
        help: "Cash goes to the drawer; the others do not" },
      ...(hasBooks ? [{ name: "account", label: "Account in the books", type: "select",
        options: [{ value: "", label: "Default for its kind" }, ...moneyAccounts.map((a) => ({ value: a.id, label: `${a.code} · ${a.name}` }))] }] : []),
      { name: "sort_order", label: "Order on the POS", type: "number", min: 0, step: 1 },
      { name: "needs_reference", label: "Cashier must type the transaction / slip id", type: "checkbox", full: true },
    ];
    const edit = (x) => formModal({
      title: x ? `Edit ${x.name}` : "Add payment method", fields,
      values: x ? { ...x, account: x.account || "" } : { kind: "mobile", sort_order: rows.length, needs_reference: true },
      onSubmit: async (d) => {
        const body = { ...d, account: d.account ? Number(d.account) : null };
        await api(x ? `/payment-methods/${x.id}/` : "/payment-methods/", { method: x ? "PATCH" : "POST", body });
        toast("Payment method saved.", "success");
        loadMethods().catch(showError);
      },
    });
    box.querySelector("#pm-add")?.addEventListener("click", () => edit(null));
    onActions(box, rows, {
      edit: (x) => edit(x),
      toggle: async (x) => { await api(`/payment-methods/${x.id}/`, { method: "PATCH", body: { is_active: !x.is_active } }); loadMethods().catch(showError); },
      del: async (x) => {
        if (!(await confirmBox(`Delete the payment method "${x.name}"?`, { danger: true, ok: "Delete" }))) return;
        await api(`/payment-methods/${x.id}/`, { method: "DELETE" });
        toast("Deleted.", "success");
        loadMethods().catch(showError);
      },
    });
  }

  // "I paid by bank / bKash" (TB6): for an unpaid invoice, or for a plan period (renew, upgrade, lifetime)
  async function manualPayment(invoice) {
    const plans = invoice ? [] : await apiAll("/plans/");
    const fields = [
      ...(invoice ? [] : [
        { name: "plan", label: "Plan", type: "select", required: true, options: plans.map((p) => ({ value: p.id, label: p.name })) },
        { name: "billing_cycle", label: "Period", type: "select", options: [{ value: "monthly", label: "1 month" }, { value: "yearly", label: "1 year" },
          ...(plans.some((p) => p.price_lifetime != null) ? [{ value: "lifetime", label: "Lifetime (pay once)" }] : [])] },
      ]),
      { name: "method", label: "Paid by", type: "select", options: [{ value: "bkash", label: "bKash" }, { value: "nagad", label: "Nagad" },
        { value: "rocket", label: "Rocket" }, { value: "bank", label: "Bank transfer / deposit" }, { value: "other", label: "Other" }] },
      { name: "reference", label: "Transaction id", required: true },
      { name: "paid_from", label: "From account / wallet number" },
      { name: "paid_on", label: "Date paid", type: "date", required: true, value: new Date().toISOString().slice(0, 10) },
      { name: "note", label: "Note", full: true },
      { name: "proof", label: "Receipt photo or PDF (optional)", type: "file", full: true },
    ];
    const cur = r.subscription || {};
    const dlg = formModal({
      title: invoice ? `I paid ${invoice.number}` : "I paid for a plan", fields, wide: true, submit: "Send for checking",
      values: { plan: cur.plan?.id ?? cur.plan, billing_cycle: cur.billing_cycle === "lifetime" ? "lifetime" : cur.billing_cycle || "monthly" },
      intro: invoice ? `Amount: <strong>${money(invoice.amount)}</strong>` : "We check the payment and extend your subscription.",
      onSubmit: async (d) => {
        const fd = new FormData();
        Object.entries(d).forEach(([k, v]) => { if (k !== "proof" && v !== null && v !== undefined && v !== "") fd.append(k, v); });
        if (invoice) fd.append("invoice", invoice.id);
        const file = dlg.querySelector('[name="proof"]')?.files?.[0];
        if (file) fd.append("proof", file);
        await api("/payment-requests/", { method: "POST", body: fd });
        toast("Sent. We will check it soon.", "success");
        loadInvoices();
      },
    });
    dlg.querySelector('[name="proof"]')?.setAttribute("accept", ".jpg,.jpeg,.png,.webp,.pdf");
  }

  async function loadInvoices() {
    const box = content.querySelector("#invoices");
    const [rows, opts, platform] = await Promise.all([apiAll("/invoices/"), api("/invoices/payment-options/").catch(() => ({ enabled: false })),
      api("/platform/").catch(() => ({}))]);
    const canPay = isOwner && opts.enabled;
    const back = new URLSearchParams(location.search).get("payment");
    const notice = back === "paid" ? `<div class="notice success">Payment received — thank you. Your subscription is renewed.</div>`
      : back === "cancelled" ? `<div class="notice">Payment cancelled. Nothing was charged.</div>`
      : back ? `<div class="notice danger">The payment did not go through. You can try again.</div>` : "";
    const how = opts.enabled
      ? `<span>Pay unpaid invoices online with bKash, Nagad, Rocket, cards or net banking.</span>
         <span>Gateway:</span> <strong>${esc(opts.gateway_name)}</strong>${opts.sandbox ? ` <span>(test mode)</span>` : ""}`
      : "To pay, send the amount by bank, bKash or Nagad, then press \"I paid\" with the transaction id; we check it and mark the invoice paid.";
    const payTo = platform.payment_instructions
      ? `<div class="pay-to"><strong>How to pay us</strong><div class="pre-line" translate="no">${esc(platform.payment_instructions)}</div></div>` : "";
    const help = platform.support_phone || platform.support_email
      ? `<p class="muted small" style="margin:8px 0 0"><span>Questions about your bill?</span> <span translate="no">${esc([platform.support_phone, platform.support_email].filter(Boolean).join(" · "))}</span></p>` : "";
    box.innerHTML = `<div style="padding:14px 16px 4px">${notice}<p class="muted small" style="margin:${notice ? "10px" : "0"} 0 0">${how}</p>${payTo}${help}</div>` + tableHtml([
      { label: "Invoice", render: (i) => `<span class="mono">${esc(i.number)}</span>` },
      { label: "Plan", render: (i) => `<span translate="no">${esc(i.plan_name)}</span>` },
      { label: "Period", render: (i) => `${dateOnly(i.period_start)} → ${dateOnly(i.period_end)}` },
      { label: "Due", render: (i) => dateOnly(i.due_date) },
      { label: "Amount", cls: "num", render: (i) => money(i.amount) },
      { label: "Status", render: (i) => badge(i.status) },
      { label: "Paid by", render: (i) => (i.status === "paid" ? `${esc(i.payment_method)}${i.payment_reference ? ` <span class="muted small mono">${esc(i.payment_reference)}</span>` : ""}` : "") },
      ...(isOwner ? [{ label: "", cls: "actions", render: (i) => (i.status === "unpaid" && Number(i.amount) > 0
        ? `${canPay ? `<button class="btn btn-sm btn-success" data-act="pay">Pay online</button>` : ""}<button class="btn btn-sm" data-act="manual">I paid</button>` : "") }] : []),
    ], rows, "No invoices.") + `<div style="padding:12px 16px"><div class="row" style="justify-content:space-between"><h3 style="margin:0">Payments sent for checking</h3>
      ${isOwner ? `<button class="btn btn-sm" id="manual-new">I paid for a plan…</button>` : ""}</div><div id="manual-list"></div></div>`;
    const reqs = await api("/payment-requests/").catch(() => []);
    box.querySelector("#manual-list").innerHTML = reqs.length ? tableHtml([
      { label: "Sent", render: (p) => dateOnly(p.created_at) },
      { label: "For", render: (p) => `<span translate="no">${esc(p.plan_name)}</span> · ${esc(p.billing_cycle)}${p.invoice_number ? ` <span class="mono small">${esc(p.invoice_number)}</span>` : ""}` },
      { label: "Paid by", render: (p) => `${esc(p.method)} <span class="mono small">${esc(p.reference)}</span>` },
      { label: "Amount", cls: "num", render: (p) => money(p.amount) },
      { label: "Status", render: (p) => `${badge(p.status === "pending" ? "orange" : p.status === "approved" ? "active" : "cancelled", { pending: "Being checked", approved: "Approved", rejected: "Rejected" }[p.status])}${p.review_note ? `<div class="muted small">${esc(p.review_note)}</div>` : ""}` },
    ], reqs, "", { search: false }) : `<p class="muted small">None yet.</p>`;
    box.querySelector("#manual-new")?.addEventListener("click", () => manualPayment(null).catch(showError));
    if (back) history.replaceState(null, "", location.pathname + location.hash);
    onActions(box, rows, {
      manual: (i) => manualPayment(i).catch(showError),
      pay: async (i) => {
        const out = await api(`/invoices/${i.id}/pay-online/`, { method: "POST", body: {} });
        location.href = out.redirect_url;
      },
    });
  }
}

