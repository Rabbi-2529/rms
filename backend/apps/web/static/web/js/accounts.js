// Accounts pages: overview, journal & vouchers, cash & bank (reconciliation), financial reports,
// chart of accounts (with period closing) and expenses with approval.
import {
  api, apiAll, badge, boot, card, confirmBox, dateOnly, esc, formModal, modal, money, onActions, readForm,
  showError, t as tr, tableHtml, toast, today,
} from "./core.js";

const page = document.body.dataset.page;
const ALL = ["owner", "manager", "accountant"];
const KEEPERS_ONLY = ["accounts-bank", "accounts-chart"];
const { user, content, branches } = await boot({ roles: KEEPERS_ONLY.includes(page) ? ["owner", "accountant"] : ALL });
const KEEPER = ["owner", "accountant"].includes(user.role);   // keeps the books
const BRANCH_STAFF = !!user.branch;

const VOUCHERS = { journal: "Journal", payment: "Payment", receipt: "Receipt", contra: "Contra", sales: "Sales",
  purchase: "Purchase", expense: "Expense", inventory: "Inventory", closing: "Year-end closing" };
const TYPES = { asset: "Assets", liability: "Liabilities", equity: "Equity", income: "Income", expense: "Expenses" };
const KINDS = { general: "General", cash: "Cash", bank: "Bank", wallet: "Card / mobile wallet" };
const MONEY_KINDS = ["cash", "bank", "wallet"];


// ------------------------------------------------------------ shared --
const monthStart = () => today().slice(0, 8) + "01";
const amount = (v) => (Number(v) ? money(v) : "—");
const signed = (v) => `<span class="${Number(v) < 0 ? "neg" : ""}">${money(v)}</span>`;

let ACCOUNTS = null;
async function accounts(reload = false) {
  if (!ACCOUNTS || reload) ACCOUNTS = await api("/accounts/chart/");
  return ACCOUNTS;
}
function accountOptions(list, selected = "", { blank = "Choose account…", filter = () => true } = {}) {
  const groups = Object.entries(TYPES).map(([t, label]) => {
    const opts = list.filter((a) => a.type === t && (a.is_active || String(a.id) === String(selected)) && filter(a));
    return opts.length ? `<optgroup label="${label}">${opts.map((a) =>
      `<option value="${a.id}" ${String(a.id) === String(selected) ? "selected" : ""}>${esc(a.code)} · ${esc(a.name)}</option>`).join("")}</optgroup>` : "";
  }).join("");
  return `<option value="">${esc(blank)}</option>${groups}`;
}
const isMoney = (a) => MONEY_KINDS.includes(a.kind);

// Branch filter for restaurant-level users (owner, accountant). Branch staff always see their branch.
const BRANCH_KEY = "rms_acc_branch";
function branchValue() { return BRANCH_STAFF ? undefined : (sessionStorage.getItem(BRANCH_KEY) || "all"); }
function branchSelect({ hq = false } = {}) {
  if (BRANCH_STAFF) return `<span class="pill-filter">${esc(user.branch.name)}</span>`;
  const v = branchValue();
  return `<select data-branch style="max-width:200px">
    <option value="all" ${v === "all" ? "selected" : ""}>All branches</option>
    ${hq ? `<option value="hq" ${v === "hq" ? "selected" : ""}>Head office only</option>` : ""}
    ${branches.map((b) => `<option value="${b.id}" ${String(b.id) === v ? "selected" : ""}>${esc(b.name)}</option>`).join("")}
  </select>`;
}
function wireBranch(root, onChange) {
  const sel = root.querySelector("[data-branch]");
  if (sel) sel.onchange = () => { sessionStorage.setItem(BRANCH_KEY, sel.value); onChange(); };
}
function reportBranch() { const v = branchValue(); return v === "hq" ? "all" : v; }
function branchLabel() {
  if (BRANCH_STAFF) return user.branch.name;
  const v = branchValue();
  if (v === "all") return "All branches";
  if (v === "hq") return "Head office";
  return branches.find((b) => String(b.id) === v)?.name || "";
}

function tabs(names, onChange, initial) {
  const wrap = document.createElement("div");
  const first = initial && names.some(([k]) => k === initial) ? initial : names[0][0];
  wrap.innerHTML = `<div class="tabs">${names.map(([k, l]) => `<button class="tab ${k === first ? "active" : ""}" data-tab="${k}">${esc(l)}</button>`).join("")}</div><div data-pane></div>`;
  const pane = wrap.querySelector("[data-pane]");
  const show = (key) => {
    wrap.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === key));
    history.replaceState(null, "", `#${key}`);
    onChange(key, pane).catch(showError);
  };
  wrap.querySelectorAll(".tab").forEach((t) => { t.onclick = () => show(t.dataset.tab); });
  show(first);
  wrap.show = show;
  return wrap;
}

function printCard(el) {
  el.classList.add("print-area");
  window.print();
  el.classList.remove("print-area");
}

// ------------------------------------------------------------ journal entry view / voucher form --
async function showEntry(id, onChange = () => {}) {
  const e = await api(`/accounts/entries/${id}/`);
  const dr = e.lines.reduce((s, l) => s + Number(l.debit), 0);
  const cr = e.lines.reduce((s, l) => s + Number(l.credit), 0);
  const body = `
    <div class="kv-grid">
      <div><span class="muted small">Date</span><strong>${dateOnly(e.date)}</strong></div>
      <div><span class="muted small">Type</span><strong>${esc(VOUCHERS[e.voucher_type])}</strong></div>
      <div><span class="muted small">Branch</span><strong>${esc(e.branch_name || "Head office")}</strong></div>
      <div><span class="muted small">Reference</span><strong>${esc(e.reference || "—")}</strong></div>
    </div>
    ${e.memo ? `<p style="margin:12px 0">${esc(e.memo)}</p>` : ""}
    ${e.is_auto ? `<div class="notice" style="margin:10px 0">Posted automatically from ${esc(e.source_type.replaceAll("_", " "))}. To correct it, reverse it or post a journal entry.</div>` : ""}
    ${e.reverses ? `<div class="notice warn" style="margin:10px 0">Reversal of ${esc(e.reverses_number)}.</div>` : ""}
    ${e.reversed_by ? `<div class="notice warn" style="margin:10px 0">Reversed by ${esc(e.reversed_by.number)}.</div>` : ""}
    <div class="table-wrap"><table class="table"><thead><tr><th>Account</th><th>Note</th><th class="num">Debit</th><th class="num">Credit</th></tr></thead>
    <tbody>${e.lines.map((l) => `<tr><td><span class="mono muted small">${esc(l.account_code)}</span> ${esc(l.account_name)}</td>
      <td class="muted">${esc(l.memo)}${l.cleared_on ? ` ${badge("green", "Cleared " + dateOnly(l.cleared_on))}` : ""}</td>
      <td class="num">${amount(l.debit)}</td><td class="num">${amount(l.credit)}</td></tr>`).join("")}</tbody>
    <tfoot><tr><th colspan="2">Total</th><th class="num">${money(dr)}</th><th class="num">${money(cr)}</th></tr></tfoot></table></div>
    <p class="muted small" style="margin-top:10px">${e.created_by_name ? `Entered by ${esc(e.created_by_name)} · ` : ""}${new Date(e.created_at).toLocaleString()}</p>`;
  const manual = !e.is_auto && e.voucher_type !== "closing";
  const locked = e.reverses || e.reversed_by;
  const actions = [{ label: "Close" }];
  if (KEEPER && manual && !locked) {
    actions.unshift({ label: "Delete", kind: "danger", onClick: async () => {
      if (!(await confirmBox(`Delete ${e.number}? This cannot be undone.`, { danger: true, ok: "Delete" }))) return false;
      await api(`/accounts/entries/${e.id}/`, { method: "DELETE" });
      toast(`${e.number} deleted`, "success");
      onChange();
    } });
    actions.push({ label: "Edit", onClick: () => { voucherForm({ entry: e, onSaved: onChange }); } });
  }
  if (KEEPER && !locked && e.voucher_type !== "closing") {
    actions.push({ label: "Reverse", kind: "primary", onClick: async () => {
      if (!(await confirmBox(`Post the opposite of ${e.number} today?`, { ok: "Reverse" }))) return false;
      const rev = await api(`/accounts/entries/${e.id}/reverse/`, { method: "POST", body: {} });
      toast(`Reversed by ${rev.number}`, "success");
      onChange();
    } });
  }
  modal({ title: `${e.number} · ${VOUCHERS[e.voucher_type]}`, body, actions, wide: true });
}

const VOUCHER_HELP = {
  journal: "Any adjustment. Debits must equal credits.",
  payment: "Money going out: credit the cash / bank account, debit what it was for.",
  receipt: "Money coming in: debit the cash / bank account, credit where it came from.",
  contra: "Moving money between cash, bank and wallet accounts (e.g. bank deposit).",
};

async function voucherForm({ entry = null, type = "journal", lines = null, onSaved = () => {} } = {}) {
  const list = await accounts();
  const vt = entry?.voucher_type || type;
  const body = document.createElement("form");
  body.innerHTML = `
    <div class="form-grid">
      <div class="field"><label>Voucher type</label><select name="voucher_type" ${entry ? "disabled" : ""}>
        ${["journal", "payment", "receipt", "contra"].map((t) => `<option value="${t}" ${t === vt ? "selected" : ""}>${VOUCHERS[t]}</option>`).join("")}
      </select><span class="help" data-help>${esc(VOUCHER_HELP[vt])}</span></div>
      <div class="field"><label>Date *</label><input type="date" name="date" value="${esc(entry?.date || today())}" required></div>
      ${BRANCH_STAFF ? "" : `<div class="field"><label>Branch</label><select name="branch"><option value="">Head office (no branch)</option>
        ${branches.map((b) => `<option value="${b.id}" ${String(entry?.branch ?? "") === String(b.id) ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select></div>`}
      <div class="field"><label>Reference</label><input name="reference" value="${esc(entry?.reference || "")}" placeholder="Cheque / bill no."></div>
      <div class="field full"><label>Narration</label><input name="memo" value="${esc(entry?.memo || "")}" placeholder="What is this entry for?"></div>
    </div>
    <div class="lines-editor voucher-lines">
      <div class="line-row head"><span>Account</span><span>Note</span><span class="right">Debit</span><span class="right">Credit</span><span></span></div>
      <div class="rows"></div>
      <div class="lines-foot"><button type="button" class="btn btn-sm" data-add>+ Add line</button>
        <span class="total">Dr <span data-dr>0.00</span> · Cr <span data-cr>0.00</span> <span data-diff></span></span></div>
    </div>`;
  const rows = body.querySelector(".rows");
  const recalc = () => {
    let dr = 0; let cr = 0;
    rows.querySelectorAll(".line-row").forEach((r) => { dr += Number(r.querySelector("[data-d]").value || 0); cr += Number(r.querySelector("[data-c]").value || 0); });
    body.querySelector("[data-dr]").textContent = money(dr);
    body.querySelector("[data-cr]").textContent = money(cr);
    const diff = Math.round((dr - cr) * 100) / 100;
    body.querySelector("[data-diff]").innerHTML = diff ? badge("red", `Difference ${money(Math.abs(diff))}`) : (dr ? badge("green", "Balanced") : "");
  };
  const addRow = (l = {}) => {
    const row = document.createElement("div");
    row.className = "line-row";
    row.innerHTML = `<select data-a data-search>${accountOptions(list, l.account)}</select>
      <input data-m placeholder="Note" value="${esc(l.memo || "")}">
      <input type="number" step="0.01" min="0" data-d placeholder="0.00" value="${Number(l.debit) ? esc(l.debit) : ""}">
      <input type="number" step="0.01" min="0" data-c placeholder="0.00" value="${Number(l.credit) ? esc(l.credit) : ""}">
      <button type="button" class="btn btn-sm btn-ghost" title="Remove" data-rm>×</button>`;
    const d = row.querySelector("[data-d]"); const c = row.querySelector("[data-c]");
    d.oninput = () => { if (d.value) c.value = ""; recalc(); };
    c.oninput = () => { if (c.value) d.value = ""; recalc(); };
    row.querySelector("[data-rm]").onclick = () => { row.remove(); recalc(); };
    rows.appendChild(row);
  };
  (entry?.lines || lines || [{}, {}]).forEach(addRow);
  body.querySelector("[data-add]").onclick = () => addRow();
  const typeSel = body.querySelector("[name=voucher_type]");
  typeSel.onchange = () => { body.querySelector("[data-help]").textContent = VOUCHER_HELP[typeSel.value]; };
  recalc();
  modal({
    title: entry ? `Edit ${entry.number}` : "New voucher", body, wide: true,
    actions: [{ label: "Cancel" }, { label: entry ? "Save" : "Post entry", kind: "primary", onClick: async () => {
      const lines = [...rows.querySelectorAll(".line-row")].map((r) => ({
        account: r.querySelector("[data-a]").value, memo: r.querySelector("[data-m]").value.trim(),
        debit: r.querySelector("[data-d]").value || "0", credit: r.querySelector("[data-c]").value || "0",
      })).filter((l) => l.account || Number(l.debit) || Number(l.credit));
      if (lines.some((l) => !l.account)) throw new Error("Choose an account on every line with an amount.");
      const data = {
        voucher_type: typeSel.value, date: body.querySelector("[name=date]").value,
        reference: body.querySelector("[name=reference]").value.trim(), memo: body.querySelector("[name=memo]").value.trim(), lines,
      };
      if (!BRANCH_STAFF) data.branch = body.querySelector("[name=branch]").value || null;
      const saved = await api(entry ? `/accounts/entries/${entry.id}/` : "/accounts/entries/", { method: entry ? "PUT" : "POST", body: data });
      toast(`${saved.number} ${entry ? "saved" : "posted"}`, "success");
      onSaved(saved);
    } }],
  });
}

async function showLedger(accountId, from = monthStart(), to = today()) {
  const body = document.createElement("div");
  const list = await accounts();
  body.innerHTML = `<div class="toolbar">
      <select data-acc data-search style="min-width:260px">${accountOptions(list, accountId)}</select>
      <input type="date" data-from value="${from}" style="max-width:160px"><input type="date" data-to value="${to}" style="max-width:160px">
      ${branchSelect()}</div><div data-out></div>`;
  const draw = async () => {
    const id = body.querySelector("[data-acc]").value;
    if (!id) return;
    const r = await api("/accounts/reports/ledger/", { query: { account: id, from: body.querySelector("[data-from]").value,
      to: body.querySelector("[data-to]").value, branch: reportBranch() } });
    body.querySelector("[data-out]").innerHTML = ledgerHtml(r);
    body.querySelectorAll("[data-entry]").forEach((a) => { a.onclick = (ev) => { ev.preventDefault(); showEntry(a.dataset.entry, draw); }; });
  };
  body.querySelectorAll("[data-acc],[data-from],[data-to]").forEach((el) => { el.onchange = () => draw().catch(showError); });
  wireBranch(body, () => draw().catch(showError));
  modal({ title: "Account ledger", body, wide: true });
  await draw();
}

function ledgerHtml(r) {
  return `<div class="mini-stats">
      <div><span class="muted small">Opening</span><strong>${money(r.opening)}</strong></div>
      <div><span class="muted small">Entries</span><strong>${r.rows.length}</strong></div>
      <div><span class="muted small">Closing</span><strong>${money(r.closing)}</strong></div>
      <div><span class="muted small">Account</span><strong>${esc(r.account.code)} ${esc(r.account.name)}</strong></div></div>
    ${tableHtml([
      { label: "Date", sort: (x) => x.date, render: (x) => dateOnly(x.date) },
      { label: "Entry", render: (x) => `<a href="#" data-entry="${x.entry}" class="mono">${esc(x.number)}</a>` },
      { label: "Details", render: (x) => `${esc(x.memo)}${x.branch ? ` <span class="muted small">· ${esc(x.branch)}</span>` : ""}` },
      { label: "Debit", cls: "num", sort: (x) => Number(x.debit), render: (x) => amount(x.debit) },
      { label: "Credit", cls: "num", sort: (x) => Number(x.credit), render: (x) => amount(x.credit) },
      { label: "Balance", cls: "num", render: (x) => signed(x.balance) },
    ], r.rows, "No entries in this period.", { pageLength: 100 })}`;
}

// ================================================================ Overview ==
async function overviewPage() {
  content.innerHTML = `<div class="toolbar"><h2 class="page-sub">Books of ${esc(branchLabel())}</h2><div class="spacer"></div>${branchSelect()}
    <a class="btn" href="/app/expenses/">+ Expense</a>${KEEPER ? `<button class="btn" data-voucher>+ Voucher</button>` : ""}</div><div data-body class="loading">Loading…</div>`;
  wireBranch(content, () => overviewPage().catch(showError));
  content.querySelector("[data-voucher]")?.addEventListener("click", () => voucherForm({ onSaved: () => overviewPage() }));
  const [s, recent] = await Promise.all([
    api("/accounts/reports/summary/", { query: { branch: reportBranch() } }),
    api("/accounts/entries/", { query: { branch: branchValue() } }),
  ]);
  const m = s.month;
  recent.results = recent.results.slice(0, 8);
  const box = content.querySelector("[data-body]");
  box.className = "";
  const moneyTotal = s.money.reduce((t, a) => t + Number(a.balance), 0);
  box.innerHTML = `
    <div class="grid grid-4" style="margin-bottom:18px">
      <div class="card stat"><div class="label">Sales today</div><div class="value">${money(s.today.sales)}</div><div class="hint">before VAT and service charge</div></div>
      <div class="card stat"><div class="label">Sales this month</div><div class="value">${money(m.sales)}</div><div class="hint">gross profit ${money(m.gross_profit)}</div></div>
      <div class="card stat"><div class="label">Net profit this month</div><div class="value" style="color:${Number(m.net_profit) < 0 ? "var(--danger)" : "inherit"}">${money(m.net_profit)}</div><div class="hint">after cost of food and expenses</div></div>
      <div class="card stat"><div class="label">Expenses to approve</div><div class="value" style="color:${s.pending_expenses ? "var(--warning)" : "inherit"}">${s.pending_expenses}</div><div class="hint"><a href="/app/expenses/">Open expenses</a></div></div>
    </div>
    <div class="grid grid-2" style="margin-bottom:18px">
      ${card("Cash & bank", tableHtml([
        { label: "Account", render: (a) => `${esc(a.name)} <span class="muted small">${esc(KINDS[a.kind])}</span>` },
        { label: "Balance", cls: "num", render: (a) => signed(a.balance) },
      ], s.money, "No cash or bank accounts.", { plain: true }) + `<div class="lines-foot"><span>Total</span><span class="total">${money(moneyTotal)}</span></div>`,
        KEEPER ? `<a class="btn btn-sm" href="/app/accounts/bank/">Open</a>` : "")}
      ${card("Owed and owing", `<div class="kv-list">
        <a href="/app/accounts/reports/#receivables"><span>Customers owe us</span><strong>${money(s.receivable)}</strong></a>
        <a href="/app/accounts/reports/#payables"><span>We owe suppliers</span><strong>${money(s.payable)}</strong></a>
        <a href="/app/accounts/reports/#vat"><span>VAT to pay (output − input)</span><strong>${money(s.vat_payable)}</strong></a>
        <a href="/app/accounts/reports/#balance"><span>Stock (inventory) value</span><strong>${money(s.inventory)}</strong></a></div>`)}
    </div>
    ${card("This month", `<div class="kv-list">
      <div><span>Sales</span><strong>${money(m.sales)}</strong></div>
      <div><span>Cost of food sold</span><strong>${money(m.cost_of_sales)}</strong></div>
      <div><span>Gross profit</span><strong>${money(m.gross_profit)}</strong></div>
      <div><span>Other income</span><strong>${money(m.other_income)}</strong></div>
      <div><span>Operating expenses</span><strong>${money(m.operating_expenses)}</strong></div>
      <div class="kv-total"><span>Net profit</span><strong>${money(m.net_profit)}</strong></div></div>`,
      `<a class="btn btn-sm" href="/app/accounts/reports/">Full reports</a>`)}
    <div style="height:18px"></div>
    ${card("Latest entries", entriesTable(recent.results, { search: false, plain: true }), `<a class="btn btn-sm" href="/app/accounts/journal/">Journal</a>`)}`;
  wireEntryLinks(box, recent.results, () => overviewPage());
}

function entriesTable(rows, opts = {}) {
  return tableHtml([
    { label: "Date", sort: (e) => e.date, render: (e) => dateOnly(e.date) },
    { label: "No.", render: (e) => `<a href="#" data-act="view" class="mono">${esc(e.number)}</a>` },
    { label: "Type", render: (e) => `${badge(e.is_auto ? "auto" : "manual", VOUCHERS[e.voucher_type])}${e.reverses ? ` ${badge("orange", "reversal")}` : ""}` },
    { label: "Details", render: (e) => `${esc(e.memo || "")}<div class="muted small">${esc(e.accounts)}</div>` },
    { label: "Branch", render: (e) => esc(e.branch_name || "Head office") },
    { label: "Amount", cls: "num", sort: (e) => Number(e.total), render: (e) => money(e.total) },
  ], rows, "No entries yet.", opts);
}
function wireEntryLinks(root, rows, onChange) {
  onActions(root, rows, { view: (e) => showEntry(e.id, onChange) });
}

// ================================================================ Journal ==
async function journalPage() {
  const list = await accounts();
  content.innerHTML = `
    <div class="toolbar">
      ${branchSelect({ hq: true })}
      <input type="date" data-f="date_from" value="${monthStart()}" style="max-width:150px">
      <input type="date" data-f="date_to" value="${today()}" style="max-width:150px">
      <select data-f="voucher_type" style="width:150px"><option value="">All types</option>${Object.entries(VOUCHERS).map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}</select>
      <select data-f="auto" style="width:150px"><option value="">Auto + manual</option><option value="true">Automatic only</option><option value="false">Manual only</option></select>
      <select data-f="account" data-search style="min-width:220px">${accountOptions(list, "", { blank: "Any account" })}</select>
      <input data-f="search" placeholder="No. / narration…" style="max-width:180px">
      <div class="spacer"></div>
      ${KEEPER ? `<button class="btn btn-primary" data-new>+ New voucher</button>` : ""}
    </div>
    <div class="card" data-list><div class="loading">Loading…</div></div>`;
  const draw = async () => {
    const query = { branch: branchValue() };
    content.querySelectorAll("[data-f]").forEach((el) => { query[el.dataset.f] = el.value.trim(); });
    const rows = await apiAll("/accounts/entries/", query);
    const box = content.querySelector("[data-list]");
    const total = rows.reduce((s, e) => s + Number(e.total), 0);
    box.innerHTML = entriesTable(rows, { search: false, pageLength: 50 }) +
      (rows.length ? `<div class="lines-foot"><span>${rows.length} ${rows.length === 1 ? "entry" : "entries"}</span><span class="total">${money(total)}</span></div>` : "");
    wireEntryLinks(box, rows, () => draw().catch(showError));
  };
  let t;
  content.querySelectorAll("[data-f]").forEach((el) => {
    el.onchange = () => draw().catch(showError);
    if (el.dataset.f === "search") el.oninput = () => { clearTimeout(t); t = setTimeout(() => draw().catch(showError), 350); };
  });
  wireBranch(content, () => draw().catch(showError));
  content.querySelector("[data-new]")?.addEventListener("click", () => voucherForm({ onSaved: () => draw().catch(showError) }));
  await draw();
}

// ================================================================ Cash & bank ==
async function bankPage() {
  const list = await accounts(true);
  const s = await api("/accounts/reports/summary/", { query: { branch: "all" } });
  const bal = Object.fromEntries(s.money.map((a) => [a.id, a.balance]));
  const moneyAccs = list.filter(isMoney);
  content.innerHTML = `
    <div class="toolbar"><span class="muted">Balances of the whole restaurant, all branches.</span><div class="spacer"></div>
      <button class="btn" data-add>+ Bank account</button>
      <button class="btn" data-deposit>Deposit / transfer</button>
      <button class="btn btn-primary" data-receipt>+ Receipt</button><button class="btn btn-primary" data-payment>+ Payment</button></div>
    <div class="grid grid-3 money-cards" style="margin-bottom:18px">${moneyAccs.map((a) => `
      <div class="card stat"><div class="label">${esc(KINDS[a.kind])}${a.is_active ? "" : " · inactive"}</div>
        <div class="value" style="font-size:22px">${signed(bal[a.id] ?? 0)}</div>
        <div class="hint"><strong>${esc(a.name)}</strong>${a.bank_name ? ` · ${esc(a.bank_name)} ${esc(a.bank_account_number)}` : ""}</div>
        <div style="margin-top:10px;display:flex;gap:6px"><button class="btn btn-sm" data-ledger="${a.id}">Statement</button>
        <button class="btn btn-sm" data-rec="${a.id}">Reconcile</button></div></div>`).join("")}</div>
    <div data-rec-box></div>`;
  const reload = () => bankPage().catch(showError);
  content.querySelector("[data-add]").onclick = () => accountForm({ values: { type: "asset", kind: "bank", group: "Cash and bank" }, onSaved: reload });
  content.querySelector("[data-deposit]").onclick = () => voucherForm({ type: "contra", onSaved: reload });
  content.querySelector("[data-receipt]").onclick = () => voucherForm({ type: "receipt", onSaved: reload });
  content.querySelector("[data-payment]").onclick = () => voucherForm({ type: "payment", onSaved: reload });
  content.querySelectorAll("[data-ledger]").forEach((b) => { b.onclick = () => showLedger(b.dataset.ledger).catch(showError); });
  content.querySelectorAll("[data-rec]").forEach((b) => { b.onclick = () => reconcile(moneyAccs.find((a) => String(a.id) === b.dataset.rec)).catch(showError); });
}

async function reconcile(acc) {
  const box = content.querySelector("[data-rec-box]");
  const state = { date: today(), statement: "" };
  const draw = async () => {
    const r = await api("/accounts/reports/ledger/", { query: { account: acc.id, from: "2000-01-01", to: state.date, branch: "all" } });
    const rows = r.rows;
    const checked = new Set(rows.filter((x) => x.cleared_on).map((x) => x.line));
    box.innerHTML = card(`Reconcile ${acc.name}`, `
      <div class="toolbar">
        <label class="pill-filter">Statement date <input type="date" data-date value="${state.date}" style="max-width:160px"></label>
        <label class="pill-filter">Statement closing balance <input type="number" step="0.01" data-stmt value="${esc(state.statement)}" style="max-width:160px"></label>
        <label class="pill-filter"><input type="checkbox" data-open> Show only not cleared</label>
      </div>
      <div class="mini-stats">
        <div><span class="muted small">Balance in the books</span><strong>${money(r.closing)}</strong></div>
        <div><span class="muted small">Cleared (ticked)</span><strong data-cleared>0.00</strong></div>
        <div><span class="muted small">Statement</span><strong data-stmt-show>—</strong></div>
        <div><span class="muted small">Difference</span><strong data-diff>—</strong></div>
      </div>
      <div class="table-wrap"><table class="table"><thead><tr><th></th><th>Date</th><th>Entry</th><th>Details</th><th class="num">In</th><th class="num">Out</th></tr></thead>
      <tbody>${rows.map((x) => `<tr data-row="${x.line}" ${x.cleared_on ? 'class="cleared"' : ""}>
        <td><input type="checkbox" data-line="${x.line}" ${x.cleared_on ? "checked" : ""}></td><td>${dateOnly(x.date)}</td>
        <td class="mono">${esc(x.number)}</td><td>${esc(x.memo)}${x.cleared_on ? ` <span class="muted small">cleared ${dateOnly(x.cleared_on)}</span>` : ""}</td>
        <td class="num">${amount(x.debit)}</td><td class="num">${amount(x.credit)}</td></tr>`).join("") || `<tr><td colspan="6" class="empty">No entries.</td></tr>`}</tbody></table></div>`,
      `<button class="btn btn-primary btn-sm" data-save>Save ticks</button>`);
    const sum = () => {
      let c = 0;
      box.querySelectorAll("[data-line]:checked").forEach((cb) => { const x = rows.find((y) => y.line === Number(cb.dataset.line)); c += Number(x.debit) - Number(x.credit); });
      box.querySelector("[data-cleared]").textContent = money(c);
      const st = box.querySelector("[data-stmt]").value;
      box.querySelector("[data-stmt-show]").textContent = st === "" ? "—" : money(st);
      const diff = st === "" ? null : Math.round((Number(st) - c) * 100) / 100;
      box.querySelector("[data-diff]").innerHTML = diff === null ? "—" : diff ? `<span class="neg">${money(diff)}</span>` : `${badge("green", "Matches")}`;
    };
    box.querySelectorAll("[data-line]").forEach((cb) => { cb.onchange = sum; });
    box.querySelector("[data-stmt]").oninput = (e) => { state.statement = e.target.value; sum(); };
    box.querySelector("[data-date]").onchange = (e) => { state.date = e.target.value; draw().catch(showError); };
    box.querySelector("[data-open]").onchange = (e) => box.querySelectorAll("tr.cleared").forEach((tr) => { tr.hidden = e.target.checked; });
    box.querySelector("[data-save]").onclick = async () => {
      const now = [...box.querySelectorAll("[data-line]")];
      const add = now.filter((cb) => cb.checked && !checked.has(Number(cb.dataset.line))).map((cb) => Number(cb.dataset.line));
      const remove = now.filter((cb) => !cb.checked && checked.has(Number(cb.dataset.line))).map((cb) => Number(cb.dataset.line));
      try {
        if (add.length) await api("/accounts/reconcile/", { method: "POST", body: { account: acc.id, lines: add, cleared_on: state.date } });
        if (remove.length) await api("/accounts/reconcile/", { method: "POST", body: { account: acc.id, lines: remove, cleared_on: null } });
        toast(add.length || remove.length ? "Reconciliation saved" : "Nothing changed", "success");
        await draw();
      } catch (e) { showError(e); }
    };
    sum();
    box.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  await draw();
}

// ================================================================ Reports ==
async function reportsPage() {
  const names = [["pl", "Profit & loss"], ["balance", "Balance sheet"], ["trial", "Trial balance"], ["cash", "Cash flow"],
    ["vat", "VAT"], ["receivables", "Customer dues"], ["payables", "Supplier dues"], ["ledger", "Ledger"]];
  content.appendChild(tabs(names, (key, pane) => REPORTS[key](pane), location.hash.slice(1)));
}

function reportShell(pane, { period = false, asOf = false, branch = true, extra = "" }, draw) {
  pane.innerHTML = `<div class="toolbar">
      ${branch ? branchSelect() : ""}
      ${period ? `<input type="date" data-from value="${monthStart()}" style="max-width:150px"><span class="muted">to</span><input type="date" data-to value="${today()}" style="max-width:150px">` : ""}
      ${asOf ? `<span class="muted">As of</span><input type="date" data-asof value="${today()}" style="max-width:150px">` : ""}
      ${extra}<div class="spacer"></div><button class="btn" data-print>Print</button></div>
    <div class="card" data-out><div class="loading">Loading…</div></div>`;
  const q = () => ({
    branch: reportBranch(), from: pane.querySelector("[data-from]")?.value, to: pane.querySelector("[data-to]")?.value,
    as_of: pane.querySelector("[data-asof]")?.value,
  });
  const run = () => draw(q(), pane.querySelector("[data-out]")).catch(showError);
  pane.querySelectorAll("[data-from],[data-to],[data-asof],[data-opt]").forEach((el) => { el.onchange = run; });
  wireBranch(pane, run);
  pane.querySelector("[data-print]").onclick = () => printCard(pane.querySelector("[data-out]"));
  return run();
}

function reportHead(title, sub) {
  return `<div class="report-head"><h2>${esc(title)}</h2><div class="muted">${esc(user.restaurant?.name || "")} · ${esc(sub)}</div></div>`;
}
const period = (r) => `${dateOnly(r.from)} – ${dateOnly(r.to)}`;
const branchName = (r) => (r.branch ? r.branch.name : "All branches");

function statementRows(groups, { link = true } = {}) {
  return groups.map((g) => `
    <tr class="st-group"><td colspan="2">${esc(g.group)}</td></tr>
    ${g.rows.map((a) => `<tr><td class="st-indent">${link ? `<a href="#" data-ledger="${a.id}">` : ""}<span class="mono muted small">${esc(a.code)}</span> ${esc(a.name)}${link ? "</a>" : ""}</td><td class="num">${signed(a.amount)}</td></tr>`).join("")}
    <tr class="st-sub"><td>Total ${esc(g.group.toLowerCase())}</td><td class="num">${signed(g.total)}</td></tr>`).join("");
}
function wireLedgerLinks(box, from, to) {
  box.querySelectorAll("[data-ledger]").forEach((a) => { a.onclick = (ev) => { ev.preventDefault(); showLedger(a.dataset.ledger, from, to).catch(showError); }; });
}

const REPORTS = {
  pl: (pane) => reportShell(pane, { period: true, extra: BRANCH_STAFF ? "" : `<label class="pill-filter"><input type="checkbox" data-opt> Compare branches</label>` }, async (q, box) => {
    const byBranch = pane.querySelector("[data-opt]")?.checked && q.branch === "all";
    const r = await api("/accounts/reports/profit-loss/", { query: { ...q, by_branch: byBranch ? 1 : "" } });
    const sales = r.income.filter((g) => g.group === "Sales");
    const other = r.income.filter((g) => g.group !== "Sales");
    const cost = r.expenses.filter((g) => g.group === "Cost of sales");
    const opex = r.expenses.filter((g) => g.group !== "Cost of sales");
    box.innerHTML = reportHead("Profit & loss", `${branchName(r)} · ${period(r)}`) + `<table class="table statement"><tbody>
      ${statementRows(sales)}${statementRows(cost)}
      <tr class="st-total"><td>Gross profit${r.food_cost_percent ? ` <span class="muted small">food cost ${r.food_cost_percent}%</span>` : ""}</td><td class="num">${signed(r.gross_profit)}</td></tr>
      ${statementRows(other)}${statementRows(opex)}
      <tr class="st-grand"><td>Net profit${r.net_margin_percent ? ` <span class="muted small">${r.net_margin_percent}% of sales</span>` : ""}</td><td class="num">${signed(r.net_profit)}</td></tr>
      </tbody></table>${r.branches ? branchCompare(r.branches) : ""}`;
    wireLedgerLinks(box, q.from, q.to);
  }),
  balance: (pane) => reportShell(pane, { asOf: true }, async (q, box) => {
    const r = await api("/accounts/reports/balance-sheet/", { query: q });
    box.innerHTML = reportHead("Balance sheet", `${branchName(r)} · as of ${dateOnly(r.as_of)}`) +
      (r.balanced ? "" : `<div class="notice danger" style="margin:0 20px 12px">Assets do not equal liabilities + equity. Check the trial balance.</div>`) +
      `<table class="table statement"><tbody>
      ${statementRows(r.assets)}<tr class="st-grand"><td>Total assets</td><td class="num">${signed(r.total_assets)}</td></tr>
      ${statementRows(r.liabilities)}<tr class="st-total"><td>Total liabilities</td><td class="num">${signed(r.total_liabilities)}</td></tr>
      ${statementRows(r.equity)}
      <tr><td class="st-indent">Profit not yet closed into retained earnings</td><td class="num">${signed(r.profit_not_closed)}</td></tr>
      <tr class="st-total"><td>Total equity</td><td class="num">${signed(r.total_equity)}</td></tr>
      <tr class="st-grand"><td>Total liabilities and equity</td><td class="num">${signed(r.total_liabilities_and_equity)}</td></tr></tbody></table>`;
    wireLedgerLinks(box, "2000-01-01", q.as_of);
  }),
  trial: (pane) => reportShell(pane, { asOf: true }, async (q, box) => {
    const r = await api("/accounts/reports/trial-balance/", { query: q });
    box.innerHTML = reportHead("Trial balance", `${branchName(r)} · as of ${dateOnly(r.as_of)}`) +
      `<div style="padding:0 20px 12px">${r.balanced ? badge("green", "Balanced: debits equal credits") : badge("red", "Not balanced")}</div>
      <table class="table statement"><thead><tr><th>Account</th><th>Type</th><th class="num">Debit</th><th class="num">Credit</th></tr></thead><tbody>
      ${r.rows.map((a) => `<tr><td><a href="#" data-ledger="${a.id}"><span class="mono muted small">${esc(a.code)}</span> ${esc(a.name)}</a></td><td class="muted">${esc(TYPES[a.type])}</td>
        <td class="num">${amount(a.debit)}</td><td class="num">${amount(a.credit)}</td></tr>`).join("") || `<tr><td colspan="4" class="empty">No entries yet.</td></tr>`}
      <tr class="st-grand"><td colspan="2">Total</td><td class="num">${money(r.total_debit)}</td><td class="num">${money(r.total_credit)}</td></tr></tbody></table>`;
    wireLedgerLinks(box, "2000-01-01", q.as_of);
  }),
  cash: (pane) => reportShell(pane, { period: true }, async (q, box) => {
    const r = await api("/accounts/reports/cash-flow/", { query: q });
    box.innerHTML = reportHead("Cash flow", `${branchName(r)} · ${period(r)} · cash, bank and wallets`) + `<table class="table statement"><tbody>
      <tr class="st-total"><td>Cash at the start</td><td class="num">${signed(r.opening_cash)}</td></tr>
      ${r.sections.map((sct) => `<tr class="st-group"><td colspan="2">${esc(sct.name)} activities</td></tr>
        ${sct.rows.map((a) => `<tr><td class="st-indent"><span class="mono muted small">${esc(a.code)}</span> ${esc(a.name)}</td><td class="num">${signed(a.amount)}</td></tr>`).join("") || `<tr><td class="st-indent muted" colspan="2">Nothing</td></tr>`}
        <tr class="st-sub"><td>Net cash from ${esc(sct.name.toLowerCase())} activities</td><td class="num">${signed(sct.total)}</td></tr>`).join("")}
      <tr class="st-total"><td>Net change in cash</td><td class="num">${signed(r.net_change)}</td></tr>
      <tr class="st-grand"><td>Cash at the end</td><td class="num">${signed(r.closing_cash)}</td></tr></tbody></table>`;
  }),
  vat: (pane) => reportShell(pane, { period: true }, async (q, box) => {
    const r = await api("/accounts/reports/vat/", { query: q });
    box.innerHTML = reportHead("VAT", `${branchName(r)} · ${period(r)}`) + `<table class="table statement"><thead><tr><th>Month</th>
      <th class="num">VAT collected on sales</th><th class="num">VAT paid on expenses</th><th class="num">Net to pay</th></tr></thead><tbody>
      ${r.months.map((m) => `<tr><td>${esc(m.month)}</td><td class="num">${money(m.output)}</td><td class="num">${money(m.input)}</td><td class="num">${signed(m.net)}</td></tr>`).join("") || `<tr><td colspan="4" class="empty">No VAT in this period.</td></tr>`}
      <tr class="st-grand"><td>Total</td><td class="num">${money(r.output_vat)}</td><td class="num">${money(r.input_vat)}</td><td class="num">${signed(r.net_payable)}</td></tr></tbody></table>`;
  }),
  receivables: (pane) => reportShell(pane, { asOf: true }, async (q, box) => {
    const r = await api("/accounts/reports/receivables/", { query: q });
    box.innerHTML = reportHead("Customer dues", `${branchName(r)} · orders closed on credit · as of ${dateOnly(r.as_of)}`) + agingTable(r, "Customer", (c) =>
      `<strong>${esc(c.name)}</strong> <span class="muted small">${esc(c.phone || "")}</span>`, "Receive");
    onActions(box, r.rows, { go: (c) => receiveDue(c, () => REPORTS.receivables(pane)) });
  }),
  payables: (pane) => reportShell(pane, { asOf: true, branch: false }, async (q, box) => {
    const r = await api("/accounts/reports/payables/", { query: q });
    box.innerHTML = reportHead("Supplier dues", `whole restaurant · as of ${dateOnly(r.as_of)}`) + agingTable(r, "Supplier", (s) =>
      `<strong>${esc(s.name)}</strong> <span class="muted small">${esc(s.phone || "")}</span>`, "Pay");
    onActions(box, r.rows, { go: (s) => paySupplier(s, () => REPORTS.payables(pane)) });
  }),
  ledger: async (pane) => {
    const list = await accounts();
    pane.innerHTML = `<div class="toolbar"><select data-acc data-search style="min-width:280px">${accountOptions(list, "")}</select>
      <input type="date" data-from value="${monthStart()}" style="max-width:150px"><input type="date" data-to value="${today()}" style="max-width:150px">
      ${branchSelect()}<div class="spacer"></div><button class="btn" data-print>Print</button></div><div class="card" data-out><div class="empty">Choose an account.</div></div>`;
    const draw = async () => {
      const id = pane.querySelector("[data-acc]").value;
      if (!id) return;
      const r = await api("/accounts/reports/ledger/", { query: { account: id, from: pane.querySelector("[data-from]").value,
        to: pane.querySelector("[data-to]").value, branch: reportBranch() } });
      const out = pane.querySelector("[data-out]");
      out.innerHTML = reportHead(`Ledger: ${r.account.code} ${r.account.name}`, `${branchName(r)} · ${period(r)}`) + `<div style="padding:0 16px 16px">${ledgerHtml(r)}</div>`;
      out.querySelectorAll("[data-entry]").forEach((a) => { a.onclick = (ev) => { ev.preventDefault(); showEntry(a.dataset.entry, draw); }; });
    };
    pane.querySelectorAll("[data-acc],[data-from],[data-to]").forEach((el) => { el.onchange = () => draw().catch(showError); });
    wireBranch(pane, () => draw().catch(showError));
    pane.querySelector("[data-print]").onclick = () => printCard(pane.querySelector("[data-out]"));
  },
};

function branchCompare(cols) {
  const rows = [["sales", "Sales"], ["cost_of_sales", "Cost of food sold"], ["gross_profit", "Gross profit"],
    ["other_income", "Other income"], ["operating_expenses", "Operating expenses"], ["net_profit", "Net profit"]];
  return `<h3 style="padding:16px 20px 0">By branch</h3><div class="table-wrap"><table class="table statement"><thead><tr><th></th>${cols.map((c) => `<th class="num">${esc(c.name)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(([k, l]) => `<tr class="${k === "net_profit" ? "st-grand" : k === "gross_profit" ? "st-total" : ""}"><td>${l}</td>${cols.map((c) => `<td class="num">${signed(c[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function agingTable(r, label, nameHtml, actionLabel) {
  if (!r.rows.length) return `<div class="empty">Nothing is owed.</div>`;
  return `<div class="table-wrap"><table class="table statement"><thead><tr><th>${label}</th>${r.buckets.map((b) => `<th class="num">${b} days</th>`).join("")}<th class="num">Total</th><th></th></tr></thead>
    <tbody>${r.rows.map((x, i) => `<tr data-i="${i}"><td>${nameHtml(x)}</td>${r.buckets.map((b) => `<td class="num">${amount(x[b])}</td>`).join("")}
      <td class="num"><strong>${money(x.total)}</strong></td><td class="actions"><button class="btn btn-sm" data-act="go">${actionLabel}</button></td></tr>`).join("")}
    <tr class="st-grand"><td>Total</td>${r.buckets.map((b) => `<td class="num">${money(r.totals[b])}</td>`).join("")}<td class="num">${money(r.total)}</td><td></td></tr></tbody></table></div>`;
}

async function receiveDue(customer, done) {
  const list = (await accounts()).filter((a) => isMoney(a) && a.is_active);
  const body = document.createElement("div");
  body.innerHTML = `<p class="muted">Orders of <strong>${esc(customer.name)}</strong> with money still due.</p>
    ${tableHtml([
      { label: "Order", render: (o) => `<span class="mono">${esc(o.number)}</span> <span class="muted small">${dateOnly(o.date)} · ${esc(o.branch)}</span>` },
      { label: "Bill", cls: "num", render: (o) => money(o.total) },
      { label: "Paid", cls: "num", render: (o) => money(o.paid) },
      { label: "Due", cls: "num", render: (o) => `<strong>${money(o.due)}</strong>` },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm btn-primary" data-act="receive">Receive</button>` },
    ], customer.orders, "", { plain: true })}`;
  const dlg = modal({ title: "Receive customer due", body, wide: true });
  onActions(body, customer.orders, {
    receive: (o) => {
      const fields = [
        { name: "amount", label: "Amount", type: "number", step: "0.01", min: "0.01", required: true, value: o.due },
        { name: "account", label: "Received into", type: "select", required: true, options: list.map((a) => ({ value: a.id, label: a.name })) },
        { name: "date", label: "Date", type: "date", required: true, value: today() },
        { name: "reference", label: "Reference", placeholder: "Receipt / transaction no." },
      ];
      formModal({ title: `Receive for order ${o.number}`, fields, submit: "Receive", onSubmit: async (data) => {
        await api("/accounts/due-collections/", { method: "POST", body: { ...data, order: o.id } });
        toast("Payment received", "success");
        dlg.closeModal();
        done();
      } });
    },
  });
}

async function paySupplier(supplier, done) {
  const list = (await accounts()).filter((a) => isMoney(a) && a.is_active);
  const fields = [
    { name: "amount", label: "Amount", type: "number", step: "0.01", min: "0.01", required: true, value: supplier.total },
    { name: "paid_from", label: "Paid from", type: "select", required: true, options: list.map((a) => ({ value: a.id, label: a.name })) },
    { name: "method", label: "Method", type: "select", options: [["bank", "Bank transfer"], ["cash", "Cash"], ["cheque", "Cheque"], ["mobile", "Mobile wallet"], ["other", "Other"]].map(([value, label]) => ({ value, label })) },
    { name: "paid_on", label: "Date", type: "date", required: true, value: today() },
    { name: "reference", label: "Reference", placeholder: "Cheque / transaction no." },
    { name: "note", label: "Note", full: true },
  ];
  formModal({ title: `Pay ${supplier.name}`, intro: `Owed: <strong>${money(supplier.total)}</strong>`, fields, submit: "Pay", onSubmit: async (data) => {
    await api("/accounts/pay-supplier/", { method: "POST", body: { ...data, supplier: supplier.id } });
    toast("Payment recorded", "success");
    done();
  } });
}

// ================================================================ Chart of accounts ==
async function chartPage() {
  const [list, tb, books] = await Promise.all([accounts(true), api("/accounts/reports/trial-balance/", { query: { branch: "all" } }),
    api("/accounts/books/")]);
  const bal = Object.fromEntries(tb.rows.map((r) => [r.id, Number(r.debit) - Number(r.credit)]));
  const lockText = books.locked_until ? `Closed up to <strong>${dateOnly(books.locked_until)}</strong>` : "No period is closed";
  content.innerHTML = `
    <div class="card card-body closing-bar" style="margin-bottom:18px">
      <div><div class="label muted small">PERIOD CLOSING</div><div>${lockText}. Entries on or before the lock date cannot be added, changed or deleted.</div></div>
      <div class="spacer"></div>
      <button class="btn" data-lock>Lock date…</button><button class="btn" data-close>Close a year…</button>
      <button class="btn" data-sync title="Posts sales, purchases, stock changes and expenses that are not in the books yet">Post missing entries</button>
    </div>
    <div class="toolbar"><input data-q placeholder="Search code or name…" style="max-width:240px">
      <select data-type style="max-width:170px"><option value="">All types</option>${Object.entries(TYPES).map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}</select>
      <label class="pill-filter"><input type="checkbox" data-inactive> Show inactive</label>
      <div class="spacer"></div><button class="btn btn-primary" data-add>+ Account</button></div>
    <div class="card" data-list></div>`;
  const reload = () => chartPage().catch(showError);
  const draw = () => {
    const q = content.querySelector("[data-q]").value.toLowerCase();
    const t = content.querySelector("[data-type]").value;
    const inactive = content.querySelector("[data-inactive]").checked;
    const rows = list.filter((a) => (!q || a.code.includes(q) || a.name.toLowerCase().includes(q)) && (!t || a.type === t) && (inactive || a.is_active));
    const box = content.querySelector("[data-list]");
    box.innerHTML = tableHtml([
      { label: "Code", sort: (a) => a.code, render: (a) => `<span class="mono">${esc(a.code)}</span>` },
      { label: "Account", render: (a) => `<strong>${esc(a.name)}</strong>${a.bank_name ? `<div class="muted small">${esc(a.bank_name)} ${esc(a.bank_account_number)}</div>` : ""}${a.description ? `<div class="muted small">${esc(a.description)}</div>` : ""}` },
      { label: "Type", sort: (a) => a.type, render: (a) => esc(TYPES[a.type]) },
      { label: "Group", render: (a) => esc(a.group) },
      { label: "Kind", render: (a) => (a.kind === "general" ? "" : badge("blue", KINDS[a.kind])) },
      { label: "Balance", cls: "num", sort: (a) => bal[a.id] || 0, render: (a) => (bal[a.id] ? `${money(Math.abs(bal[a.id]))} <span class="muted small">${bal[a.id] > 0 ? "Dr" : "Cr"}</span>` : "—") },
      { label: "", render: (a) => `${a.is_system ? badge("", "system") : ""}${a.is_active ? "" : badge("inactive", "inactive")}` },
      { label: "", cls: "actions", render: (a) => `<button class="btn btn-sm" data-act="ledger">Ledger</button><button class="btn btn-sm" data-act="edit">Edit</button>${a.is_system ? "" : `<button class="btn btn-sm btn-ghost" data-act="del">Delete</button>`}` },
    ], rows, "No accounts match.", { search: false, pageLength: 100 });
    onActions(box, rows, {
      ledger: (a) => showLedger(a.id),
      edit: (a) => accountForm({ account: a, onSaved: reload }),
      del: async (a) => {
        if (!(await confirmBox(`Delete account ${a.code} ${a.name}?`, { danger: true, ok: "Delete" }))) return;
        await api(`/accounts/chart/${a.id}/`, { method: "DELETE" });
        toast("Account deleted", "success");
        reload();
      },
    });
  };
  content.querySelectorAll("[data-q],[data-type],[data-inactive]").forEach((el) => { el.oninput = draw; el.onchange = draw; });
  content.querySelector("[data-add]").onclick = () => accountForm({ onSaved: reload });
  content.querySelector("[data-lock]").onclick = () => formModal({
    title: "Lock date and financial year",
    intro: "Lock a period after its books are checked (e.g. after filing VAT). Only the owner can move the lock date back.",
    fields: [
      { name: "locked_until", label: "Closed up to (lock date)", type: "date", value: books.locked_until || "", nullable: true },
      { name: "fiscal_year_start_month", label: "Financial year starts in", type: "select", value: books.fiscal_year_start_month,
        options: Array.from({ length: 12 }, (_, i) => ({ value: i + 1, label: new Date(2000, i, 1).toLocaleString(undefined, { month: "long" }) })) },
    ],
    onSubmit: async (data) => { await api("/accounts/books/", { method: "PATCH", body: data }); toast("Saved", "success"); reload(); },
  });
  content.querySelector("[data-close]").onclick = () => {
    const now = new Date();
    const startMonth = books.fiscal_year_start_month;
    let end = new Date(now.getFullYear(), startMonth - 1, 0);   // day before this year's start month
    if (end >= now) end = new Date(now.getFullYear() - 1, startMonth - 1, 0);
    const iso = `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, "0")}-${String(end.getDate()).padStart(2, "0")}`;
    formModal({
      title: "Close a financial year",
      intro: "Moves the year's income and expenses into retained earnings (one entry per branch) and locks every date up to the year end. Check the trial balance first.",
      fields: [{ name: "year_end", label: "Last day of the year", type: "date", required: true, value: iso }],
      submit: "Close the year",
      onSubmit: async (data) => {
        const entries = await api("/accounts/close-year/", { method: "POST", body: data });
        toast(`Year closed: ${entries.length} closing ${entries.length === 1 ? "entry" : "entries"}`, "success");
        reload();
      },
    });
  };
  content.querySelector("[data-sync]").onclick = async (ev) => {
    ev.target.disabled = true;
    try {
      const r = await api("/accounts/sync/", { method: "POST", body: {} });
      toast(r.created ? `${r.created} entries posted` : "Everything is already in the books", "success");
      reload();
    } catch (e) { showError(e); } finally { ev.target.disabled = false; }
  };
  draw();
}

function accountForm({ account = null, values = {}, onSaved }) {
  const a = account || { type: "expense", kind: "general", cash_flow: "operating", is_active: true, ...values };
  const groups = [...new Set((ACCOUNTS || []).map((x) => x.group).filter(Boolean))];
  const fields = [
    { name: "code", label: "Code", required: true, placeholder: "e.g. 6150" },
    { name: "name", label: "Name", required: true },
    { name: "type", label: "Type", type: "select", options: Object.entries(TYPES).map(([value, label]) => ({ value, label })) },
    { name: "kind", label: "Kind", type: "select", options: Object.entries(KINDS).map(([value, label]) => ({ value, label })),
      help: "Cash, bank and wallet accounts are used to pay and receive money." },
    { name: "group", label: "Report group", placeholder: groups.slice(0, 3).join(", "), help: "Section in the reports, e.g. Operating expenses" },
    { name: "cash_flow", label: "Cash flow section", type: "select", options: [["operating", "Operating"], ["investing", "Investing"], ["financing", "Financing"]].map(([value, label]) => ({ value, label })) },
    { name: "bank_name", label: "Bank name" },
    { name: "bank_account_number", label: "Bank account no." },
    { name: "description", label: "Description", full: true },
    { name: "is_active", label: "Active", type: "checkbox" },
  ];
  const dlg = formModal({
    title: account ? `Edit ${account.code} ${account.name}` : "New account", fields, values: a, wide: true,
    intro: account?.is_system ? "System account: used by automatic postings. You can rename it; its type stays." : "",
    onSubmit: async (data) => {
      await api(account ? `/accounts/chart/${account.id}/` : "/accounts/chart/", { method: account ? "PATCH" : "POST", body: data });
      toast("Account saved", "success");
      onSaved();
    },
  });
  const kind = dlg.querySelector("[name=kind]");
  const toggle = () => ["bank_name", "bank_account_number"].forEach((n) => { dlg.querySelector(`[name=${n}]`).closest(".field").hidden = kind.value !== "bank"; });
  kind.addEventListener("change", toggle);
  toggle();
}

// ================================================================ Expenses ==
async function expensesPage() {
  const list = await accounts();
  const state = { status: KEEPER ? "pending" : "" };
  content.innerHTML = `
    <div class="toolbar">
      <div class="seg" data-status>${[["pending", "To approve"], ["approved", "Approved"], ["rejected", "Rejected"], ["", "All"]].map(([k, l]) =>
        `<button data-s="${k}" class="${k === state.status ? "active" : ""}">${l}</button>`).join("")}</div>
      ${branchSelect({ hq: true })}
      <input type="date" data-from style="max-width:150px"><input type="date" data-to style="max-width:150px">
      <input data-q placeholder="Search…" style="max-width:180px">
      <div class="spacer"></div><button class="btn" data-recurring title="Rent, internet… made automatically each month">Monthly expenses</button>
      <button class="btn btn-primary" data-new>+ New expense</button>
    </div>
    <div class="card" data-list><div class="loading">Loading…</div></div>`;
  const draw = async () => {
    const rows = await apiAll("/expenses/", {
      status: state.status, branch: branchValue(), date__gte: content.querySelector("[data-from]").value,
      date__lte: content.querySelector("[data-to]").value, search: content.querySelector("[data-q]").value.trim(),
    });
    const total = rows.reduce((s, e) => s + Number(e.total), 0);
    const box = content.querySelector("[data-list]");
    box.innerHTML = tableHtml([
      { label: "Date", sort: (e) => e.date, render: (e) => `${dateOnly(e.date)}<div class="muted small mono">${esc(e.number)}</div>` },
      { label: "Expense", render: (e) => `<strong>${esc(e.description)}</strong>${e.payee || e.paid_to === "shop" ? `<div class="muted small">${e.paid_to === "person" ? "👤 " : "🏪 "}${esc(e.payee || tr("Shop"))}${e.reference ? ` · ${esc(e.reference)}` : ""}</div>` : ""}` },
      { label: "Account", render: (e) => esc(e.account_name) },
      { label: "Branch", render: (e) => esc(e.branch_name || "Head office") },
      { label: "Total", cls: "num", sort: (e) => Number(e.total), render: (e) => `${money(e.total)}${Number(e.vat_amount) ? `<div class="muted small">incl. VAT ${money(e.vat_amount)}</div>` : ""}` },
      { label: "Paid", render: (e) => (e.paid_on ? `${esc(e.payment_account_name || "")}<div class="muted small">${dateOnly(e.paid_on)}</div>` : badge("orange", "Owed")) },
      { label: "Status", render: (e) => `${badge(e.status, { pending: "To approve", approved: "Approved", rejected: "Rejected" }[e.status])}
        <div class="muted small">${esc(e.status === "pending" ? `by ${e.created_by_name || ""}` : e.reject_reason || (e.approved_by_name ? `by ${e.approved_by_name}` : ""))}</div>` },
      { label: "", cls: "actions", render: (e) => {
        const mine = KEEPER || e.created_by_name === user.username;
        return [
          e.status === "pending" && KEEPER ? `<button class="btn btn-sm btn-primary" data-act="approve">Approve</button><button class="btn btn-sm" data-act="reject">Reject</button>` : "",
          e.status === "pending" && mine ? `<button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-ghost" data-act="del">Delete</button>` : "",
          e.status === "approved" && e.on_credit && !e.paid_on ? `<button class="btn btn-sm btn-primary" data-act="pay">Pay</button>` : "",
        ].join("");
      } },
    ], rows, state.status === "pending" ? "No expenses waiting for approval." : "No expenses.", { search: false, pageLength: 50 }) +
      (rows.length ? `<div class="lines-foot"><span>${rows.length} ${rows.length === 1 ? "expense" : "expenses"}</span><span class="total">${money(total)}</span></div>` : "");
    onActions(box, rows, {
      approve: async (e) => { await api(`/expenses/${e.id}/approve/`, { method: "POST", body: {} }); toast(`${e.number} approved and posted`, "success"); draw(); },
      reject: (e) => formModal({ title: `Reject ${e.number}`, fields: [{ name: "reason", label: "Reason", required: true, full: true }], submit: "Reject",
        onSubmit: async (d) => { await api(`/expenses/${e.id}/reject/`, { method: "POST", body: d }); toast("Rejected", "success"); draw(); } }),
      edit: (e) => expenseForm(list, e, draw),
      del: async (e) => {
        if (!(await confirmBox(`Delete ${e.number}?`, { danger: true, ok: "Delete" }))) return;
        await api(`/expenses/${e.id}/`, { method: "DELETE" });
        toast("Deleted", "success");
        draw();
      },
      pay: (e) => formModal({
        title: `Pay ${e.number}`, intro: `${esc(e.description)} · <strong>${money(e.total)}</strong>`, submit: "Pay",
        fields: [
          { name: "account", label: "Paid from", type: "select", required: true, options: list.filter((a) => isMoney(a) && a.is_active).map((a) => ({ value: a.id, label: a.name })) },
          { name: "paid_on", label: "Date", type: "date", required: true, value: today() },
        ],
        onSubmit: async (d) => { await api(`/expenses/${e.id}/pay/`, { method: "POST", body: d }); toast("Paid", "success"); draw(); },
      }),
    });
  };
  content.querySelectorAll("[data-s]").forEach((b) => { b.onclick = () => {
    state.status = b.dataset.s;
    content.querySelectorAll("[data-s]").forEach((x) => x.classList.toggle("active", x === b));
    draw().catch(showError);
  }; });
  let t;
  content.querySelector("[data-q]").oninput = () => { clearTimeout(t); t = setTimeout(() => draw().catch(showError), 350); };
  content.querySelectorAll("[data-from],[data-to]").forEach((el) => { el.onchange = () => draw().catch(showError); });
  wireBranch(content, () => draw().catch(showError));
  content.querySelector("[data-new]").onclick = () => expenseForm(list, null, draw);
  content.querySelector("[data-recurring]").onclick = () => recurringExpenses(list).catch(showError);
  await draw();
}

// Monthly (recurring) expenses (TB5): made on their day by the daily job, waiting for approval like any other.
async function recurringExpenses(list) {
  const spend = list.filter((a) => a.is_active && a.type === "expense");
  const body = document.createElement("div");
  const dlg = modal({ title: "Monthly expenses", body, wide: true, actions: [{ label: "Close" }, { label: "+ Add", kind: "primary", onClick: () => { form(null); return false; } }] });
  const draw = async () => {
    const rows = await api("/recurring-expenses/");
    body.innerHTML = `<p class="muted small">Each one is made on its day every month as an expense that is owed (pay it later), waiting for approval.</p>` +
      tableHtml([
        { label: "Expense", render: (r) => `<strong>${esc(r.description)}</strong>${r.payee ? `<div class="muted small">${esc(r.payee)}</div>` : ""}` },
        { label: "Account", render: (r) => esc(r.account_name) },
        { label: "Branch", render: (r) => esc(r.branch_name || "Head office") },
        { label: "Day", cls: "num", render: (r) => (r.day_of_month === 31 ? "Last day" : r.day_of_month) },
        { label: "Amount", cls: "num", render: (r) => money(Number(r.amount) + Number(r.vat_amount)) },
        { label: "Next", render: (r) => (r.is_active ? dateOnly(r.next_date) : badge("inactive", "Paused")) },
        { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-ghost" data-act="del">Delete</button>` },
      ], rows, "No monthly expenses yet.", { search: false });
    onActions(body, rows, {
      edit: (r) => form(r),
      del: async (r) => {
        if (!(await confirmBox(`Stop and delete "${r.description}"? Expenses already made stay.`, { danger: true, ok: "Delete" }))) return;
        await api(`/recurring-expenses/${r.id}/`, { method: "DELETE" });
        draw();
      },
    });
  };
  const form = (r) => formModal({
    title: r ? `Edit ${r.description}` : "New monthly expense",
    fields: [
      { name: "description", label: "Description", required: true, placeholder: "e.g. Shop rent" },
      { name: "account", label: "Spent on", type: "select", required: true, options: spend.map((a) => ({ value: a.id, label: `${a.code} · ${a.name}` })) },
      ...(BRANCH_STAFF ? [] : [{ name: "branch", label: "Branch", type: "select", nullable: true,
        options: [{ value: "", label: "Head office (no branch)" }, ...branches.map((b) => ({ value: b.id, label: b.name }))] }]),
      { name: "payee", label: "Paid to" },
      { name: "amount", label: "Amount (before VAT)", type: "number", step: "0.01", min: "0.01", required: true },
      { name: "vat_amount", label: "VAT", type: "number", step: "0.01", min: "0", value: "0" },
      { name: "day_of_month", label: "Day of the month", type: "select", options: [...Array.from({ length: 28 }, (_, i) => ({ value: i + 1, label: String(i + 1) })), { value: 31, label: "Last day" }] },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
    values: r ? { ...r, branch: r.branch ?? "" } : { day_of_month: 1, is_active: true, account: spend.find((a) => /rent/i.test(a.name))?.id },
    onSubmit: async (d) => {
      d.day_of_month = Number(d.day_of_month);
      if (BRANCH_STAFF) d.branch = user.branch;
      await api(r ? `/recurring-expenses/${r.id}/` : "/recurring-expenses/", { method: r ? "PATCH" : "POST", body: d });
      toast("Saved", "success");
      draw();
    },
  });
  await draw();
  return dlg;
}

async function expenseForm(list, expense, done) {
  const people = await api("/expenses/people/").catch(() => []);
  const spend = list.filter((a) => a.is_active && !isMoney(a) && (a.type === "expense" || a.type === "asset"));
  const pay = list.filter((a) => a.is_active && isMoney(a));
  const petty = pay.find((a) => a.system_key === "petty_cash");
  const fields = [
    { name: "date", label: "Date", type: "date", required: true },
    ...(BRANCH_STAFF ? [] : [{ name: "branch", label: "Branch", type: "select", nullable: true,
      options: [{ value: "", label: "Head office (no branch)" }, ...branches.map((b) => ({ value: b.id, label: b.name }))] }]),
    { name: "account", label: "Spent on", type: "select", required: true,
      options: [{ value: "", label: "Choose…" }, ...spend.map((a) => ({ value: a.id, label: `${a.code} · ${a.name}` }))] },
    { name: "description", label: "Description", required: true, placeholder: "e.g. December electricity bill" },
    { name: "paid_to", label: "Paid to", type: "select", options: [{ value: "shop", label: "Shop" }, { value: "person", label: "Person" }] },
    { name: "paid_person", label: "Person", type: "select", nullable: true,
      options: [{ value: "", label: "Choose who was paid…" }, ...people.map((p) => ({ value: p.id, label: `${p.name} · ${p.role}${p.branch ? ` · ${p.branch}` : ""}` }))] },
    { name: "reference", label: "Bill / receipt no." },
    { name: "amount", label: "Amount (before VAT)", type: "number", step: "0.01", min: "0.01", required: true },
    { name: "vat_amount", label: "VAT", type: "number", step: "0.01", min: "0", value: "0" },
    { name: "paid", label: "Payment", type: "select", options: [{ value: "now", label: "Paid now" }, { value: "later", label: "Not paid yet (we owe it)" }] },
    { name: "payment_account", label: "Paid from", type: "select", nullable: true,
      options: [{ value: "", label: "Choose…" }, ...pay.map((a) => ({ value: a.id, label: a.name }))] },
    ...(KEEPER && !expense ? [{ name: "approve_now", label: "Approve and post now", type: "checkbox", value: true, full: true }] : []),
  ];
  const values = expense ? { ...expense, paid: expense.on_credit ? "later" : "now", branch: expense.branch ?? "", paid_person: expense.paid_person ?? "" }
    : { date: today(), paid: "now", paid_to: "shop", payment_account: petty?.id ?? "", branch: branchValue() && !["all", "hq"].includes(branchValue()) ? branchValue() : "" };
  const dlg = formModal({
    title: expense ? `Edit ${expense.number}` : "New expense", fields, values, wide: true, submit: expense ? "Save" : "Record expense",
    intro: KEEPER ? "" : "The owner or the accountant approves it before it goes into the books.",
    onSubmit: async (data) => {
      const body = { ...data, on_credit: data.paid === "later" };
      delete body.paid;
      if (body.paid_to !== "person") body.paid_person = null;
      if (body.on_credit) body.payment_account = null;
      const saved = await api(expense ? `/expenses/${expense.id}/` : "/expenses/", { method: expense ? "PATCH" : "POST", body });
      toast(`${saved.number} ${saved.status === "approved" ? "recorded and posted" : "sent for approval"}`, "success");
      done();
    },
  });
  const paid = dlg.querySelector("[name=paid]");
  const toggle = () => { dlg.querySelector("[name=payment_account]").closest(".field").hidden = paid.value === "later"; };
  paid.addEventListener("change", toggle);
  toggle();
  // Paid to a shop: nothing more to choose. Paid to a person: choose who.
  const to = dlg.querySelector("[name=paid_to]");
  const person = dlg.querySelector("[name=paid_person]");
  const togglePerson = () => {
    const show = to.value === "person";
    person.closest(".field").hidden = !show;
    person.required = show;
  };
  to.addEventListener("change", togglePerson);
  togglePerson();
}

// ------------------------------------------------------------ start --
// These pages have their own "All branches / one branch" filter, so the top-bar picker is hidden.
document.getElementById("branch-switch").hidden = true;
const PAGES = {
  accounts: overviewPage, "accounts-journal": journalPage, "accounts-bank": bankPage,
  "accounts-reports": reportsPage, "accounts-chart": chartPage, expenses: expensesPage,
};
PAGES[page]().catch(showError);
