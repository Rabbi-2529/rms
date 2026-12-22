// Orders list and shifts list.
import {
  api, apiAll, badge, boot, dt, esc, formModal, modal, money, onActions, printText, reasonField, showError, tableHtml, toast, today,
} from "./core.js";
import { refundDialog } from "./refundui.js";

const page = document.body.dataset.page;
const { user, content } = await boot({
  roles: page === "shifts" ? ["owner", "manager", "cashier"] : ["owner", "manager", "cashier", "waiter"],
});
const SUPERVISOR = ["owner", "manager"].includes(user.role);
(page === "shifts" ? shifts : orders)().catch(showError);

// --------------------------------------------------------------- Orders --
async function orders() {
  const params = new URLSearchParams(location.search);
  content.innerHTML = `
    <div class="toolbar">
      <input type="date" id="date" value="${params.get("status") === "open" ? "" : today()}" style="max-width:170px">
      <select id="status" style="max-width:150px">
        <option value="">All statuses</option><option value="open">Open</option><option value="completed">Completed</option><option value="cancelled">Cancelled</option>
      </select>
      <select id="type" style="max-width:150px">
        <option value="">All types</option><option value="dine_in">Dine-in</option><option value="takeaway">Takeaway</option><option value="delivery">Delivery</option>
      </select>
      <input id="q" placeholder="Order no., customer, phone…" style="max-width:220px">
      <div class="spacer"></div><span class="muted" id="sum"></span>
    </div>
    <div class="card" id="list"></div>`;
  const $ = (s) => content.querySelector(s);
  $("#status").value = params.get("status") || "";
  let timer;
  $("#q").oninput = () => { clearTimeout(timer); timer = setTimeout(load, 300); };
  ["#date", "#status", "#type"].forEach((s) => { $(s).onchange = load; });

  async function load() {
    const rows = await apiAll("/orders/", {
      business_date: $("#date").value, status: $("#status").value, order_type: $("#type").value, search: $("#q").value,
    });
    const done = rows.filter((o) => o.status === "completed");
    $("#sum").textContent = `${rows.length} order(s) · completed sales ${money(done.reduce((s, o) => s + Number(o.total), 0))}`;
    const list = $("#list");
    list.innerHTML = tableHtml([
      { label: "Order", render: (o) => `<strong>#${esc(o.number)}</strong><div class="muted small">${dt(o.created_at)}</div>` },
      { label: "Type", render: (o) => `${esc(o.order_type.replace("_", "-"))}${o.table_name ? ` · ${esc(o.table_name)}` : ""}${o.source === "online" ? ` ${badge("blue", "online")}` : ""}` },
      { label: "Customer", render: (o) => esc(o.customer_name || o.customer_phone || "—") },
      { label: "Status", render: (o) => `${badge(o.status)} ${o.status !== "cancelled" ? badge(o.payment_status) : ""}` },
      { label: "Total", cls: "num", render: (o) => money(o.total) },
      { label: "Due", cls: "num", render: (o) => (Number(o.due_amount) && o.status !== "cancelled" ? money(o.due_amount) : "—") },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="view">View</button>` },
    ], rows, "No orders for this filter.", { search: false });
    onActions(list, rows, { view: (o) => viewOrder(o.id, load) });
  }
  await load();
}

async function viewOrder(id, refresh) {
  const o = await api(`/orders/${id}/`);
  const items = o.items.map((i) => `<tr class="${i.kitchen_status === "void" ? "muted" : ""}">
      <td>${i.quantity} × ${esc(i.name)}${i.variant_name ? ` (${esc(i.variant_name)})` : ""}
        ${i.modifiers.length ? `<div class="small muted">+ ${i.modifiers.map((m) => esc(m.name)).join(", ")}</div>` : ""}
        ${i.void_reason ? `<div class="small" style="color:var(--danger)">Void: ${esc(i.void_reason)}</div>` : ""}</td>
      <td>${badge(i.kitchen_status)}</td><td class="num">${money(i.line_total)}</td></tr>`).join("");
  const pays = o.payments.map((p) => `<tr><td>${esc(p.method_name || p.method)}${p.reference ? ` <span class="muted small">${esc(p.reference)}</span>` : ""}</td>
      <td class="small muted">${dt(p.created_at)} · ${esc(p.received_by_name || "online")}</td><td class="num">${money(p.amount)}</td></tr>`).join("");
  const body = `
    <dl class="details" style="margin-bottom:14px">
      <dt>Status</dt><dd>${badge(o.status)} ${badge(o.payment_status)}</dd>
      <dt>Type</dt><dd>${esc(o.order_type)}${o.table_name ? ` · table ${esc(o.table_name)}` : ""} · ${esc(o.source)}</dd>
      ${o.customer_name || o.customer_phone ? `<dt>Customer</dt><dd>${esc([o.customer_name, o.customer_phone].filter(Boolean).join(" · "))}</dd>` : ""}
      ${o.delivery_address ? `<dt>Address</dt><dd>${esc(o.delivery_address)}</dd>` : ""}
      ${o.cancel_reason ? `<dt>Cancelled</dt><dd>${esc(o.cancel_reason)}</dd>` : ""}
      <dt>Opened</dt><dd>${dt(o.created_at)}${o.waiter_name ? ` · waiter ${esc(o.waiter_name)}` : ""}</dd>
    </dl>
    <table class="table">${items}
      <tr><td colspan="2">Subtotal</td><td class="num">${money(o.subtotal)}</td></tr>
      ${(o.offer_lines || []).filter((x) => Number(x.amount)).map((x) => `<tr><td colspan="2">🎁 ${esc(x.badge || x.name)}${x.items?.length
        ? ` <span class="muted small">${esc(x.items.join(", "))}</span>` : ""}</td><td class="num">−${money(x.amount)}</td></tr>`).join("")}
      ${Number(o.discount_amount) - Number(o.offer_discount || 0) ? `<tr><td colspan="2">Discount ${esc(o.discount_reason)}</td><td class="num">−${money(Number(o.discount_amount) - Number(o.offer_discount || 0))}</td></tr>` : ""}
      ${Number(o.service_charge_amount) ? `<tr><td colspan="2">Service charge</td><td class="num">${money(o.service_charge_amount)}</td></tr>` : ""}
      ${Number(o.tax_amount) ? `<tr><td colspan="2">VAT</td><td class="num">${money(o.tax_amount)}</td></tr>` : ""}
      ${Number(o.delivery_fee) ? `<tr><td colspan="2">Delivery fee</td><td class="num">${money(o.delivery_fee)}</td></tr>` : ""}
      ${Number(o.delivery_discount) ? `<tr><td colspan="2">🎁 Free delivery</td><td class="num">−${money(o.delivery_discount)}</td></tr>` : ""}
      <tr><th colspan="2">Total</th><th class="num">${money(o.total)}</th></tr>
      ${Number(o.refunded_amount) ? `<tr><td colspan="2" style="color:var(--danger)">Refunded</td><td class="num" style="color:var(--danger)">−${money(o.refunded_amount)}</td></tr>` : ""}</table>
    ${pays ? `<h3 style="margin:16px 0 8px">Payments</h3><table class="table">${pays}</table>` : ""}`;
  const actions = [
    { label: "Receipt", onClick: async () => { printText((await api(`/orders/${id}/receipt/`)).text); return false; } },
  ];
  if (SUPERVISOR && o.status !== "cancelled" && Number(o.paid_amount) > 0 && Number(o.refunded_amount) < Number(o.paid_amount)) {
    actions.push({ label: "Refund", kind: "danger", onClick: async () => { await refundDialog(id, () => refresh()); } });
  }
  if (o.status === "open") {
    actions.push({ label: "Open in POS", onClick: () => { location.href = "/app/pos/"; } });
    actions.push({ label: "Cancel order", kind: "danger", onClick: async () => formModal({
      title: `Cancel order #${o.number}`,
      intro: SUPERVISOR ? "" : "Orders already in the kitchen can only be cancelled by a manager.",
      fields: [await reasonField("cancel")], submit: "Cancel order",
      onSubmit: async (d) => { await api(`/orders/${id}/cancel/`, { method: "POST", body: d }); toast("Order cancelled.", "success"); refresh(); },
    }) });
  }
  actions.push({ label: "Close" });
  modal({ title: `Order #${o.number} · ${o.business_date}`, body, wide: true, actions });
}

// --------------------------------------------------------------- Shifts --
async function shifts() {
  content.innerHTML = `
    <div class="toolbar"><select id="status" style="max-width:160px"><option value="">All shifts</option><option value="open">Open</option><option value="closed">Closed</option></select>
      <div class="spacer"></div><a class="btn btn-primary" href="/app/pos/">Go to POS</a></div>
    <div class="card" id="list"></div>`;
  const status = content.querySelector("#status");
  status.onchange = load;
  async function load() {
    const rows = await apiAll("/shifts/", { status: status.value });
    const list = content.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Shift", render: (s) => `<strong>#${s.id}</strong> ${esc(s.user_name)}<div class="muted small">${esc(s.branch_name)}${s.counter_name ? ` · ${esc(s.counter_name)}` : ""}</div>` },
      { label: "Opened", render: (s) => dt(s.opened_at) },
      { label: "Closed", render: (s) => dt(s.closed_at) },
      { label: "Opening cash", cls: "num", render: (s) => money(s.opening_cash) },
      { label: "Expected", cls: "num", render: (s) => (s.expected_cash ? money(s.expected_cash) : "—") },
      { label: "Counted", cls: "num", render: (s) => (s.closing_cash ? money(s.closing_cash) : "—") },
      { label: "Difference", cls: "num", render: (s) => {
        if (s.cash_difference == null) return "—";
        const d = Number(s.cash_difference);
        return `<span style="color:${d < 0 ? "var(--danger)" : d > 0 ? "var(--warning)" : "var(--success)"}">${d > 0 ? "+" : ""}${money(d)}</span>`;
      } },
      { label: "Status", render: (s) => badge(s.status) },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="report">Report</button>` },
    ], rows, "No shifts yet.");
    onActions(list, rows, { report: (s) => showReport(s) });
  }
  await load();
}

async function showReport(s) {
  const r = await api(`/shifts/${s.id}/report/`);
  const line = (k, v) => `<dt>${esc(k)}</dt><dd>${v}</dd>`;
  modal({
    title: `${s.status === "closed" ? "Z" : "X"} report — shift #${s.id}`, wide: true,
    body: `<dl class="details">
      ${line("Cashier", esc(r.cashier))}${line("Branch", esc(r.branch))}${r.counter ? line("Counter", esc(r.counter)) : ""}
      ${line("Opened", dt(r.opened_at))}${line("Closed", dt(r.closed_at))}
      ${line("Orders closed", r.orders_completed)}${line("Orders cancelled", r.orders_cancelled)}
      ${line("Gross sales", money(r.gross_sales))}${line("Discounts", "−" + money(r.discounts))}
      ${line("Service charge", money(r.service_charge))}${line("VAT", money(r.tax))}
      ${line("Net sales", `<strong>${money(r.net_sales)}</strong>`)}${line("On credit (due)", money(r.credit_sales_due))}
      ${(r.payment_methods || []).map((x) => line(`Paid by ${x.name}`, money(x.amount))).join("")}
      ${Number(r.refunds) ? line("Refunds given back", "−" + money(r.refunds)) : ""}
      ${line("Opening cash", money(r.cash.opening))}${line("Cash sales", money(r.cash.sales))}
      ${line("Cash in / out", `+${money(r.cash.cash_in)} / −${money(r.cash.cash_out)}`)}
      ${line("Expected cash", `<strong>${money(r.cash.expected)}</strong>`)}
      ${r.cash.counted != null ? line("Counted cash", money(r.cash.counted)) + line("Difference", money(r.cash.difference)) : ""}
    </dl>`,
  });
}
