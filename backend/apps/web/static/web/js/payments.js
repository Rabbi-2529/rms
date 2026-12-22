// Payments menu: every payment taken on bills (with totals per way of paying) and bills still owed.
import {
  api, apiAll, boot, dateOnly, dt, esc, formModal, money, onActions, setDate, showError, t as tr, tableHtml, toast, today,
} from "./core.js";

const page = document.body.dataset.page;
const { user, content } = await boot({ roles: ["owner", "manager", "cashier"] });

const METHODS = [["cash", "Cash"], ["card", "Card"], ["mobile", "Mobile wallet"], ["bank", "Bank transfer"],
  ["online", "Paid online"], ["cod", "Cash on delivery (rider)"], ["other", "Other"]];
const TYPE = { dine_in: "Dine-in", takeaway: "Takeaway", delivery: "Delivery" };
const stat = (label, value, hint = "", cls = "") =>
  `<div class="card stat ${cls}"><div class="label">${esc(label)}</div><div class="value">${value}</div><div class="hint">${hint}</div></div>`;
function monthStart() { return `${today().slice(0, 8)}01`; }

// ------------------------------------------------------------ Payments --
async function payments() {
  content.innerHTML = `
    <div class="toolbar">
      <div class="seg" id="range"><button data-r="today" class="active">Today</button><button data-r="week">7 days</button><button data-r="month">This month</button></div>
      <input type="date" id="from" value="${today()}" style="max-width:160px"><span class="muted">–</span><input type="date" id="to" value="${today()}" style="max-width:160px">
      <select id="method" style="max-width:190px"><option value="">All ways of paying</option>${METHODS.map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join("")}</select>
      <select id="kind" style="max-width:150px"><option value="">Payments and refunds</option><option value="payment">Payments only</option><option value="refund">Refunds only</option></select>
      <input id="q" type="search" placeholder="Order no., customer, reference…" style="max-width:230px">
    </div>
    <div class="grid grid-4" id="stats"></div>
    <div class="grid pay-grid" style="margin-top:18px">
      <section class="card"><div class="card-head"><h2>By way of paying</h2></div><div class="card-body" id="methods"></div></section>
      <section class="card"><div class="card-head"><h2>Payments</h2><div class="actions"><span class="muted small" id="count"></span></div></div><div id="list"></div></section>
    </div>`;
  const $ = (s) => content.querySelector(s);
  const query = () => ({ from: $("#from").value, to: $("#to").value, method: $("#method").value, kind: $("#kind").value, search: $("#q").value.trim() });

  async function load() {
    const q = query();
    const [sum, rows] = await Promise.all([api("/order-payments/summary/", { query: q }), apiAll("/order-payments/", q)]);
    $("#stats").innerHTML = [
      stat("Received", money(sum.received), esc(tr("{0} payments", sum.payments))),
      stat("Refunded", money(sum.refunded), esc(tr("{0} refunds", sum.refunds))),
      stat("Net", money(sum.net), esc(tr("Received minus refunded"))),
      stat("Cash", money((sum.methods.find((m) => m.method === "cash") || {}).total || 0), esc(tr("Should be in the drawers"))),
    ].join("");
    const top = Math.max(...sum.methods.map((m) => Math.abs(Number(m.total))), 1);
    $("#methods").innerHTML = sum.methods.length ? `<div class="pm-bars">${sum.methods.map((m) => `
      <div class="pm-row"><div class="pm-name"><strong translate="no">${esc(m.name)}</strong><span class="muted small">${esc(tr("{0} payments", m.count))}${Number(m.refunds) ? ` · ${esc(tr("refunded {0}", money(m.refunds)))}` : ""}</span></div>
        <div class="pm-amt">${money(m.total)}</div>
        <div class="pm-track"><span style="width:${Math.max(2, Math.round((Math.abs(Number(m.total)) / top) * 100))}%"></span></div></div>`).join("")}</div>`
      : `<div class="empty">${esc(tr("No payments in this period."))}</div>`;
    $("#count").textContent = tr("{0} rows", rows.length);
    $("#list").innerHTML = tableHtml([
      { label: "Time", render: (p) => dt(p.created_at), sort: (p) => p.created_at },
      { label: "Order", render: (p) => `<strong>#${esc(p.order_number)}</strong><div class="muted small">${esc(tr(TYPE[p.order_type] || p.order_type))}${p.table_name ? ` · ${esc(p.table_name)}` : ""}</div>` },
      { label: "Customer", render: (p) => esc(p.customer_name || "—") },
      { label: "Paid by", render: (p) => `<span translate="no">${esc(p.method_name)}</span>${p.reference ? `<div class="muted small mono">${esc(p.reference)}</div>` : ""}` },
      { label: "Taken by", render: (p) => esc(p.received_by_name || "—") },
      { label: "Amount", cls: "num", render: (p) => (p.is_refund ? `<span class="pm-neg">${money(p.amount)}</span> <span class="badge red">${esc(tr("refund"))}</span>` : `<strong>${money(p.amount)}</strong>`),
        sort: (p) => Number(p.amount) },
    ], rows, "No payments for this filter.", { search: false });
  }

  const setRange = (r) => {
    const t = today();
    const d = new Date();
    if (r === "week") d.setDate(d.getDate() - 6);
    const from = r === "today" ? t : r === "month" ? monthStart()
      : `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    setDate($("#from"), from);
    setDate($("#to"), t);
  };
  $("#range").querySelectorAll("button").forEach((b) => {
    b.onclick = () => {
      $("#range").querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
      setRange(b.dataset.r);
      load().catch(showError);
    };
  });
  ["#from", "#to", "#method", "#kind"].forEach((s) => {
    $(s).onchange = () => {
      if (s === "#from" || s === "#to") $("#range").querySelectorAll("button").forEach((x) => x.classList.remove("active"));
      load().catch(showError);
    };
  });
  let timer;
  $("#q").oninput = () => { clearTimeout(timer); timer = setTimeout(() => load().catch(showError), 300); };
  await load();
}

// ---------------------------------------------------------------- Dues --
async function dues() {
  // receiving a due posts to the books, so it needs Accounts in the plan and an owner / manager
  const canReceive = ["owner", "manager"].includes(user.role) && (user.modules || []).includes("accounts");
  content.innerHTML = `
    <div class="toolbar"><input id="q" type="search" placeholder="Order no., customer, phone…" style="max-width:260px"><div class="spacer"></div>
      <span class="muted small">${esc(tr("Bills closed on credit that still have money owed."))}</span></div>
    <div class="grid grid-3" id="stats"></div>
    <section class="card" style="margin-top:18px"><div id="list"></div></section>`;
  const $ = (s) => content.querySelector(s);

  async function load() {
    const rows = await apiAll("/order-payments/dues/", { search: $("#q").value.trim() });
    const total = rows.reduce((s, o) => s + Number(o.due), 0);
    const days = (o) => Math.max(0, Math.floor((Date.now() - new Date(o.created_at)) / 86400000));
    const old = rows.filter((o) => days(o) > 30);
    $("#stats").innerHTML = [
      stat("Total due", money(total), esc(tr("{0} bills", rows.length))),
      stat("Older than 30 days", money(old.reduce((s, o) => s + Number(o.due), 0)), esc(tr("{0} bills", old.length))),
      stat("Customers", new Set(rows.map((o) => (o.customer_phone || o.customer_name || "").trim()).filter(Boolean)).size, esc(tr("with money owed"))),
    ].join("");
    $("#list").innerHTML = tableHtml([
      { label: "Order", render: (o) => `<strong>#${esc(o.number)}</strong><div class="muted small">${dateOnly(o.business_date)}${o.table_name ? ` · ${esc(o.table_name)}` : ""}</div>`, sort: (o) => o.created_at },
      { label: "Customer", render: (o) => `${esc(o.customer_name || "—")}${o.customer_phone ? `<div class="muted small">${esc(o.customer_phone)}</div>` : ""}` },
      { label: "Branch", render: (o) => esc(o.branch_name) },
      { label: "Bill", cls: "num", render: (o) => money(o.total), sort: (o) => Number(o.total) },
      { label: "Paid", cls: "num", render: (o) => money(o.paid_amount), sort: (o) => Number(o.paid_amount) },
      { label: "Due", cls: "num", render: (o) => `<strong class="pm-neg">${money(o.due)}</strong>`, sort: (o) => Number(o.due) },
      { label: "Age", cls: "num", render: (o) => `<span class="badge ${days(o) > 30 ? "red" : days(o) > 7 ? "orange" : ""}">${esc(tr("{0} days", days(o)))}</span>`, sort: (o) => days(o) },
      { label: "", cls: "actions", render: () => (canReceive ? `<button class="btn btn-sm btn-primary" data-act="receive">Receive</button>` : "") },
    ], rows, "Nothing is owed. 🎉", { search: false });
    onActions($("#list"), rows, { receive: (o) => receive(o, load) });
  }
  let timer;
  $("#q").oninput = () => { clearTimeout(timer); timer = setTimeout(() => load().catch(showError), 300); };
  await load();
}

async function receive(o, done) {
  const accounts = (await api("/accounts/chart/")).filter((a) => ["cash", "bank", "wallet"].includes(a.kind) && a.is_active);
  formModal({
    title: tr("Receive for order {0}", o.number),
    intro: tr("{0} still owes {1}.", o.customer_name || tr("The customer"), money(o.due)),
    fields: [
      { name: "amount", label: "Amount", type: "number", step: "0.01", min: "0.01", max: o.due, required: true, value: o.due },
      { name: "account", label: "Received into", type: "select", required: true, options: accounts.map((a) => ({ value: a.id, label: a.name })) },
      { name: "date", label: "Date", type: "date", required: true, value: today() },
      { name: "reference", label: "Reference", placeholder: "Receipt / transaction no." },
    ],
    submit: "Receive",
    onSubmit: async (data) => {
      await api("/accounts/due-collections/", { method: "POST", body: { ...data, order: o.id } });
      toast(tr("Payment received"), "success");
      await done();
    },
  });
}

(page === "payments-due" ? dues : payments)().catch(showError);
