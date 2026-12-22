// Purchasing pages: purchase orders -> goods received -> returns, and suppliers.
import {
  api, apiAll, badge, boot, confirmBox, dateOnly, esc, formHtml, formModal, modal, money, onActions, readForm,
  showError, tableHtml, toast, today,
} from "./core.js";
import { linesEditor, linesTable, loadCatalog, qty } from "./stockui.js";

const page = document.body.dataset.page;
const { user, content, branch } = await boot({ roles: ["owner", "manager", "storekeeper"], needsBranch: true });
const SUPERVISOR = ["owner", "manager"].includes(user.role);

(page === "suppliers" ? suppliersPage : purchasesPage)().catch(showError);

async function activeSuppliers() {
  return apiAll("/suppliers/", { is_active: true });
}

function needSupplier(list) {
  if (!list.length) throw new Error("Add a supplier first (Suppliers page).");
}

// ============================================================ Purchases ==
async function purchasesPage() {
  content.innerHTML = `<div class="tabs">
      <button class="tab active" data-tab="po">Purchase orders</button>
      <button class="tab" data-tab="grn">Goods received</button>
      <button class="tab" data-tab="ret">Returns</button></div><div id="pane"></div>`;
  const pane = content.querySelector("#pane");
  const TABS = { po: poTab, grn: grnTab, ret: returnsTab };
  content.querySelectorAll(".tab").forEach((t) => {
    t.onclick = () => {
      content.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
      TABS[t.dataset.tab](pane).catch(showError);
    };
  });
  await poTab(pane);
}

// ---------------------------------------------------------------- POs --
async function poTab(pane) {
  pane.innerHTML = `<div class="toolbar">
      <select id="status" style="max-width:200px"><option value="">All orders</option>
        <option value="draft">Draft (requisition)</option><option value="approved">Approved</option>
        <option value="partial">Partly received</option><option value="received">Received</option><option value="cancelled">Cancelled</option></select>
      <input id="q" placeholder="PO number, supplier…" style="max-width:220px">
      <div class="spacer"></div>
      <button class="btn btn-primary" id="new">+ New purchase order</button></div>
    <div class="card" id="list"></div>`;
  const load = async () => {
    const rows = await apiAll("/purchase-orders/", { status: pane.querySelector("#status").value, search: pane.querySelector("#q").value });
    const list = pane.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Order", render: (p) => `<strong class="mono">${esc(p.number)}</strong><div class="muted small">${dateOnly(p.order_date)}</div>` },
      { label: "Supplier", render: (p) => esc(p.supplier_name) },
      { label: "Items", cls: "num", render: (p) => p.lines.length },
      { label: "Expected", render: (p) => (p.expected_date ? dateOnly(p.expected_date) : "—") },
      { label: "Total", cls: "num", sort: (p) => Number(p.total), render: (p) => money(p.total) },
      { label: "Status", render: (p) => badge(p.status, p.status_display) },
      { label: "", cls: "actions", render: (p) => `<button class="btn btn-sm" data-act="view">Open</button>
        ${["approved", "partial"].includes(p.status) ? `<button class="btn btn-sm btn-success" data-act="receive">Receive</button>` : ""}
        ${p.status === "draft" && SUPERVISOR ? `<button class="btn btn-sm btn-primary" data-act="approve">Approve</button>` : ""}` },
    ], rows, "No purchase orders.", { search: false });
    onActions(list, rows, {
      view: (p) => poDetail(p, load),
      receive: (p) => receiveDialog(p, load),
      approve: async (p) => { await api(`/purchase-orders/${p.id}/approve/`, { method: "POST" }); toast(`${p.number} approved.`, "success"); load(); },
    });
  };
  let timer;
  pane.querySelector("#q").oninput = () => { clearTimeout(timer); timer = setTimeout(() => load().catch(showError), 300); };
  pane.querySelector("#status").onchange = () => load().catch(showError);
  pane.querySelector("#new").onclick = () => poForm(null, load).catch(showError);
  await load();
}

async function poForm(po, done) {
  const [suppliers, catalog] = await Promise.all([activeSuppliers(), loadCatalog()]);
  needSupplier(suppliers);
  const fields = [
    { name: "supplier", label: "Supplier", type: "select", required: true, options: suppliers.map((s) => ({ value: s.id, label: s.name })) },
    { name: "expected_date", label: "Expected delivery", type: "date", nullable: true },
    { name: "note", label: "Note", type: "textarea", rows: 2 },
  ];
  const body = document.createElement("div");
  const form = document.createElement("form");
  form.innerHTML = formHtml(fields, po || {});
  const editor = linesEditor({ catalog, price: true, lines: po?.lines || [] });
  body.append(form, editor.el);
  const p = document.createElement("p");
  p.className = "muted small";
  p.textContent = SUPERVISOR ? "Saved as a draft; approve it to order." : "Saved as a draft (requisition); a manager approves it.";
  body.appendChild(p);
  modal({
    title: po ? `Edit ${po.number}` : `New purchase order · ${branch.name}`, body, wide: true,
    actions: [{ label: "Cancel" }, { label: "Save draft", kind: "primary", onClick: async () => {
      const d = readForm(form, fields);
      d.supplier = Number(d.supplier);
      d.lines = editor.read();
      const saved = await api(po ? `/purchase-orders/${po.id}/` : "/purchase-orders/", { method: po ? "PATCH" : "POST", body: d });
      toast(`${saved.number} saved.`, "success");
      done();
    } }],
  });
}

function poDetail(po, done) {
  const actions = [];
  if (po.status === "draft") {
    actions.push({ label: "Delete", kind: "danger", onClick: async () => {
      if (!(await confirmBox(`Delete draft ${po.number}?`, { danger: true, ok: "Delete" }))) return false;
      await api(`/purchase-orders/${po.id}/`, { method: "DELETE" }); done();
    } });
    actions.push({ label: "Edit", onClick: () => { poForm(po, done).catch(showError); } });
    if (SUPERVISOR) actions.push({ label: "Approve", kind: "primary", onClick: async () => { await api(`/purchase-orders/${po.id}/approve/`, { method: "POST" }); toast("Approved.", "success"); done(); } });
  }
  if (po.status === "approved") actions.push({ label: "Cancel order", kind: "danger", onClick: async () => { await api(`/purchase-orders/${po.id}/cancel/`, { method: "POST" }); done(); } });
  if (["approved", "partial"].includes(po.status)) actions.push({ label: "Receive goods", kind: "success", onClick: () => { receiveDialog(po, done); } });
  actions.push({ label: "Close" });
  modal({
    title: `${po.number} · ${po.supplier_name}`, wide: true, actions,
    body: `<dl class="details" style="margin-bottom:14px">
        <dt>Status</dt><dd>${badge(po.status, po.status_display)}</dd>
        <dt>Branch</dt><dd>${esc(po.branch_name)}</dd>
        <dt>Ordered</dt><dd>${dateOnly(po.order_date)}${po.expected_date ? ` · expected ${dateOnly(po.expected_date)}` : ""}</dd>
        <dt>Raised by</dt><dd>${esc(po.created_by_name || "—")}${po.approved_by_name ? ` · approved by ${esc(po.approved_by_name)}` : ""}</dd>
        ${po.note ? `<dt>Note</dt><dd>${esc(po.note)}</dd>` : ""}
      </dl>${linesTable(po.lines, { received: po.status !== "draft" })}
      <p class="right" style="font-weight:700;font-size:16px">Total ${money(po.total)}</p>`,
  });
}

async function receiveDialog(po, done) {
  const catalog = await loadCatalog();
  const open = po.lines.filter((l) => Number(l.remaining) > 0);
  const body = document.createElement("div");
  body.innerHTML = `
    <div class="form-grid">
      <div class="field"><label>Supplier invoice no.</label><input name="supplier_invoice"></div>
      <div class="field"><label>Received on</label><input type="date" name="received_on" value="${today()}"></div>
    </div>
    <div class="table-wrap"><table class="table"><thead><tr><th>Item</th><th class="num">Ordered</th><th class="num">Still due</th>
      <th class="num">Receiving now</th><th class="num">Price / unit</th><th>Expiry</th></tr></thead><tbody>
      ${open.map((l) => `<tr data-line="${l.id}"><td><strong>${esc(l.item_name)}</strong></td>
        <td class="num">${qty(l.quantity, l.unit_symbol)}</td><td class="num">${qty(l.remaining, l.unit_symbol)}</td>
        <td class="num"><input class="qty-input" type="number" step="0.001" min="0" data-q value="${Number(l.remaining)}"></td>
        <td class="num"><input class="qty-input" type="number" step="0.01" min="0" data-p value="${Number(l.unit_price)}"></td>
        <td>${catalog.itemById[l.item]?.track_expiry ? `<input type="date" data-e>` : `<span class="muted small">—</span>`}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="muted small">Stock is added to ${esc(po.branch_name)} as soon as you save. Set a line to 0 if it did not come.</p>`;
  modal({
    title: `Receive ${po.number} · ${po.supplier_name}`, body, wide: true,
    actions: [{ label: "Cancel" }, { label: "Receive & add stock", kind: "success", onClick: async () => {
      const lines = [...body.querySelectorAll("[data-line]")].map((tr) => ({
        line: Number(tr.dataset.line), quantity: tr.querySelector("[data-q]").value, unit_price: tr.querySelector("[data-p]").value,
        expiry_date: tr.querySelector("[data-e]")?.value || null,
      })).filter((l) => Number(l.quantity) > 0);
      if (!lines.length) throw new Error("Enter at least one received quantity.");
      const grn = await api(`/purchase-orders/${po.id}/receive/`, { method: "POST", body: {
        lines, supplier_invoice: body.querySelector("[name=supplier_invoice]").value,
        received_on: body.querySelector("[name=received_on]").value || undefined } });
      toast(`${grn.number} posted: ${money(grn.total)} added to stock.`, "success");
      done();
    } }],
  });
}

// ---------------------------------------------------------------- GRNs --
async function grnTab(pane) {
  pane.innerHTML = `<div class="toolbar"><input id="q" placeholder="GRN, supplier, invoice…" style="max-width:240px">
    <div class="spacer"></div><button class="btn btn-primary" id="new">+ Receive without order</button></div><div class="card" id="list"></div>`;
  const load = async () => {
    const rows = await apiAll("/goods-receipts/", { search: pane.querySelector("#q").value });
    const list = pane.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "GRN", render: (g) => `<strong class="mono">${esc(g.number)}</strong><div class="muted small">${dateOnly(g.received_on)}</div>` },
      { label: "Supplier", render: (g) => `${esc(g.supplier_name)}${g.supplier_invoice ? `<div class="muted small">Invoice ${esc(g.supplier_invoice)}</div>` : ""}` },
      { label: "Order", render: (g) => (g.purchase_order_number ? `<span class="mono">${esc(g.purchase_order_number)}</span>` : `<span class="muted">direct</span>`) },
      { label: "Items", cls: "num", render: (g) => g.lines.length },
      { label: "Total", cls: "num", sort: (g) => Number(g.total), render: (g) => money(g.total) },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="view">View</button><button class="btn btn-sm" data-act="ret">Return</button>` },
    ], rows, "Nothing received yet.", { search: false });
    onActions(list, rows, {
      view: (g) => modal({ title: `${g.number} · ${g.supplier_name}`, wide: true,
        body: `<p class="muted">${dateOnly(g.received_on)} · ${esc(g.branch_name)} · by ${esc(g.created_by_name || "—")}</p>${linesTable(g.lines, { expiry: true })}
          <p class="right" style="font-weight:700;font-size:16px">Total ${money(g.total)}</p>` }),
      ret: (g) => returnForm(g, () => {}).catch(showError),
    });
  };
  let timer;
  pane.querySelector("#q").oninput = () => { clearTimeout(timer); timer = setTimeout(() => load().catch(showError), 300); };
  pane.querySelector("#new").onclick = async () => {
    try {
      const [suppliers, catalog] = await Promise.all([activeSuppliers(), loadCatalog()]);
      needSupplier(suppliers);
      const fields = [
        { name: "supplier", label: "Supplier", type: "select", options: suppliers.map((s) => ({ value: s.id, label: s.name })) },
        { name: "supplier_invoice", label: "Supplier invoice no." },
        { name: "received_on", label: "Received on", type: "date", value: today() },
        { name: "note", label: "Note" },
      ];
      const form = document.createElement("form");
      form.innerHTML = formHtml(fields, {});
      const editor = linesEditor({ catalog, price: true, expiry: true });
      const body = document.createElement("div");
      body.append(form, editor.el);
      modal({
        title: `Receive goods · ${branch.name}`, body, wide: true,
        actions: [{ label: "Cancel" }, { label: "Post GRN & add stock", kind: "success", onClick: async () => {
          const d = readForm(form, fields);
          d.supplier = Number(d.supplier);
          d.lines = editor.read();
          const g = await api("/goods-receipts/", { method: "POST", body: d });
          toast(`${g.number} posted: ${money(g.total)}.`, "success");
          load();
        } }],
      });
    } catch (e) { showError(e); }
  };
  await load();
}

// ------------------------------------------------------------- Returns --
async function returnsTab(pane) {
  pane.innerHTML = `<div class="toolbar"><span class="muted">Goods sent back: stock goes out and you owe the supplier less.</span>
    <div class="spacer"></div><button class="btn btn-primary" id="new">+ New return</button></div><div class="card" id="list"></div>`;
  const load = async () => {
    const rows = await apiAll("/purchase-returns/");
    const list = pane.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Return", render: (r) => `<strong class="mono">${esc(r.number)}</strong><div class="muted small">${dateOnly(r.returned_on)}</div>` },
      { label: "Supplier", render: (r) => esc(r.supplier_name) },
      { label: "GRN", render: (r) => (r.goods_receipt_number ? `<span class="mono">${esc(r.goods_receipt_number)}</span>` : "—") },
      { label: "Reason", render: (r) => esc(r.reason) },
      { label: "Total", cls: "num", render: (r) => money(r.total) },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="view">View</button>` },
    ], rows, "No returns.");
    onActions(list, rows, {
      view: (r) => modal({ title: `${r.number} · ${r.supplier_name}`, wide: true, body: `<p>${esc(r.reason)}</p>${linesTable(r.lines)}` }),
    });
  };
  pane.querySelector("#new").onclick = () => returnForm(null, load).catch(showError);
  await load();
}

async function returnForm(grn, done) {
  const [suppliers, catalog] = await Promise.all([activeSuppliers(), loadCatalog()]);
  if (!grn) needSupplier(suppliers);
  const fields = [
    ...(grn ? [] : [{ name: "supplier", label: "Supplier", type: "select", options: suppliers.map((s) => ({ value: s.id, label: s.name })) }]),
    { name: "reason", label: "Reason", required: true, placeholder: "Damaged, wrong item, expired…" },
    { name: "returned_on", label: "Date", type: "date", value: today() },
  ];
  const form = document.createElement("form");
  form.innerHTML = formHtml(fields, {});
  const editor = linesEditor({ catalog, price: true, priceLabel: "Credit / unit",
    lines: grn ? grn.lines.map((l) => ({ item: l.item, quantity: "", unit: l.unit, unit_price: l.unit_price })) : [] });
  const body = document.createElement("div");
  body.append(form, editor.el);
  modal({
    title: grn ? `Return goods from ${grn.number}` : "New purchase return", body, wide: true,
    actions: [{ label: "Cancel" }, { label: "Post return", kind: "danger", onClick: async () => {
      const d = readForm(form, fields);
      if (grn) d.goods_receipt = grn.id; else d.supplier = Number(d.supplier);
      d.lines = editor.read();
      const r = await api("/purchase-returns/", { method: "POST", body: d });
      toast(`${r.number} posted: ${money(r.total)} credit.`, "success");
      done();
    } }],
  });
}

// ============================================================ Suppliers ==
async function suppliersPage() {
  content.innerHTML = `<div class="toolbar"><input id="q" placeholder="Search supplier…" style="max-width:260px">
    <label class="pill-filter"><input type="checkbox" id="owed"> Owed money only</label>
    <div class="spacer"></div><span class="muted" id="sum"></span><button class="btn btn-primary" id="new">+ New supplier</button></div>
    <div class="card" id="list"></div>`;
  let rows = [];
  const draw = () => {
    const q = content.querySelector("#q").value.toLowerCase();
    const owed = content.querySelector("#owed").checked;
    const shown = rows.filter((s) => (!q || `${s.name} ${s.contact_person} ${s.phone}`.toLowerCase().includes(q)) && (!owed || Number(s.balance) > 0));
    content.querySelector("#sum").textContent = `Total owed: ${money(rows.reduce((t, s) => t + Math.max(0, Number(s.balance)), 0))}`;
    const list = content.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Supplier", render: (s) => `<strong>${esc(s.name)}</strong><div class="muted small">${esc(s.contact_person || "")}</div>` },
      { label: "Phone", render: (s) => esc(s.phone || "—") },
      { label: "Email", render: (s) => esc(s.email || "—") },
      { label: "We owe", cls: "num", sort: (s) => Number(s.balance), render: (s) => `<strong style="color:${Number(s.balance) > 0 ? "var(--warning)" : "inherit"}">${money(s.balance)}</strong>` },
      { label: "", render: (s) => (s.is_active ? "" : badge("inactive")) },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="statement">Statement</button>
        ${SUPERVISOR ? `<button class="btn btn-sm btn-primary" data-act="pay">Pay</button>` : ""}<button class="btn btn-sm" data-act="edit">Edit</button>` },
    ], shown, rows.length ? "Nothing matches." : "No suppliers yet.", { search: false });
    onActions(list, shown, { edit, pay, statement });
  };
  const load = async () => { rows = await apiAll("/suppliers/"); draw(); };
  const edit = (s) => formModal({
    title: s ? `Edit ${s.name}` : "New supplier",
    fields: [
      { name: "name", label: "Name", required: true }, { name: "contact_person", label: "Contact person" },
      { name: "phone", label: "Phone" }, { name: "email", label: "Email", type: "email" },
      { name: "tax_number", label: "VAT / BIN" },
      { name: "opening_balance", label: "Opening balance (owed now)", type: "number", step: "0.01" },
      { name: "address", label: "Address", type: "textarea", rows: 2 }, { name: "notes", label: "Notes", type: "textarea", rows: 2 },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
    values: s || { is_active: true, opening_balance: "0" },
    onSubmit: async (d) => { await api(s ? `/suppliers/${s.id}/` : "/suppliers/", { method: s ? "PATCH" : "POST", body: d }); toast("Supplier saved.", "success"); load(); },
  });
  const pay = (s) => formModal({
    title: `Pay ${s.name}`, intro: `Currently owed: <strong>${money(s.balance)}</strong>`,
    fields: [
      { name: "amount", label: "Amount", type: "number", step: "0.01", min: 0.01, required: true, value: Math.max(0, Number(s.balance)).toFixed(2) },
      { name: "method", label: "Method", type: "select", options: [["cash", "Cash"], ["bank", "Bank transfer"], ["mobile", "Mobile wallet"], ["cheque", "Cheque"], ["other", "Other"]].map(([value, label]) => ({ value, label })) },
      { name: "paid_on", label: "Date", type: "date", value: today() }, { name: "reference", label: "Reference" },
      { name: "note", label: "Note", full: true },
    ],
    submit: "Record payment",
    onSubmit: async (d) => { await api("/supplier-payments/", { method: "POST", body: { ...d, supplier: s.id } }); toast("Payment recorded.", "success"); load(); },
  });
  const statement = async (s) => {
    const st = await api(`/suppliers/${s.id}/statement/`);
    const label = { grn: "Goods received", return: "Return", payment: "Payment" };
    modal({
      title: `Statement — ${s.name}`, wide: true,
      body: `<div class="table-wrap"><table class="table"><thead><tr><th>Date</th><th>Type</th><th>Ref</th><th class="num">Bill</th><th class="num">Paid / credit</th><th class="num">Balance</th></tr></thead><tbody>
        <tr><td colspan="5" class="muted">Opening balance</td><td class="num">${money(st.opening_balance)}</td></tr>
        ${st.rows.map((r) => `<tr><td>${dateOnly(r.date)}</td><td>${esc(label[r.type])}</td><td class="mono small">${esc(r.number)}<div class="muted">${esc(r.note || "")}</div></td>
          <td class="num">${Number(r.credit) ? money(r.credit) : ""}</td><td class="num">${Number(r.debit) ? money(r.debit) : ""}</td><td class="num">${money(r.balance)}</td></tr>`).join("")}
        <tr><th colspan="5">Balance owed</th><th class="num">${money(st.balance)}</th></tr></tbody></table></div>`,
    });
  };
  content.querySelector("#q").oninput = draw;
  content.querySelector("#owed").onchange = draw;
  content.querySelector("#new").onclick = () => edit(null);
  await load();
}
