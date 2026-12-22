// Inventory pages: stock levels & ledger, items / recipes / units, transfers & stock counts.
import {
  api, apiAll, badge, boot, card, confirmBox, dt, esc, formHtml, formModal, modal, money, onActions, readForm,
  showError, tableHtml, toast,
} from "./core.js";
import {
  branchesForTransfer, categoryDefaults, cost, linesEditor, linesTable, loadCatalog, qty, recipeLinesEditor, unitsFor,
} from "./stockui.js";

const page = document.body.dataset.page;
const INV = ["owner", "manager", "storekeeper"];
const { user, content, branch } = await boot({ roles: INV, needsBranch: true });
const SUPERVISOR = ["owner", "manager"].includes(user.role);

const PAGES = { stock: stockPage, "stock-items": itemsPage, "stock-ops": opsPage };
PAGES[page]().catch(showError);

function tabs(names, onChange) {
  const wrap = document.createElement("div");
  wrap.innerHTML = `<div class="tabs">${names.map(([k, l], i) => `<button class="tab ${i ? "" : "active"}" data-tab="${k}">${esc(l)}</button>`).join("")}</div><div data-pane></div>`;
  const pane = wrap.querySelector("[data-pane]");
  wrap.querySelectorAll(".tab").forEach((t) => {
    t.onclick = () => {
      wrap.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
      onChange(t.dataset.tab, pane).catch(showError);
    };
  });
  onChange(names[0][0], pane).catch(showError);
  return wrap;
}

const statusBadge = (s) => badge(s, { ok: "In stock", low: "Low", out: "Out" }[s] || s);

// ================================================================ Stock ==
async function stockPage() {
  const summary = await api("/inventory/summary/", { query: { days: 7 } });
  const expired = summary.expiring.filter((e) => e.expired).length;
  content.innerHTML = `
    <div class="grid grid-4" style="margin-bottom:18px">
      <div class="card stat"><div class="label">Stock value</div><div class="value">${money(summary.stock_value)}</div><div class="hint">${esc(branch.name)} · average cost</div></div>
      <div class="card stat"><div class="label">Stock items</div><div class="value">${summary.items}</div><div class="hint"><a href="/app/stock/items/">Manage items</a></div></div>
      <div class="card stat"><div class="label">Low or out</div><div class="value" style="color:${summary.low_stock.length ? "var(--warning)" : "inherit"}">${summary.low_stock.length}</div><div class="hint">at or under reorder level</div></div>
      <div class="card stat"><div class="label">Expiring ≤ 7 days</div><div class="value" style="color:${expired ? "var(--danger)" : "inherit"}">${summary.expiring.length}</div><div class="hint">${expired ? `${expired} already expired` : "batches"}</div></div>
    </div>`;
  content.appendChild(tabs([["levels", "Stock levels"], ["ledger", "Movements"], ["alerts", "Alerts"]], async (tab, pane) => {
    if (tab === "levels") return levels(pane);
    if (tab === "ledger") return ledger(pane);
    return alertsTab(pane, summary);
  }));
}

async function levels(pane) {
  const catalog = await loadCatalog();
  const cats = [...new Set(catalog.items.map((i) => i.category).filter(Boolean))].sort();
  pane.innerHTML = `
    <div class="toolbar">
      <input id="q" placeholder="Search item…" style="max-width:240px">
      <select id="cat" style="max-width:180px"><option value="">All categories</option>${cats.map((c) => `<option>${esc(c)}</option>`).join("")}</select>
      <label class="pill-filter"><input type="checkbox" id="lowonly"> Low / out only</label>
      <div class="spacer"></div>
      <button class="btn" id="waste">Record wastage</button>
      <a class="btn btn-primary" href="/app/purchases/">Receive goods</a>
    </div>
    <div class="card" id="list"></div>`;
  const draw = () => {
    const q = pane.querySelector("#q").value.toLowerCase();
    const cat = pane.querySelector("#cat").value;
    const low = pane.querySelector("#lowonly").checked;
    const rows = catalog.items.filter((i) => (!q || i.name.toLowerCase().includes(q) || i.sku.toLowerCase().includes(q))
      && (!cat || i.category === cat) && (!low || i.stock_status !== "ok"));
    const list = pane.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Item", render: (i) => `<strong>${esc(i.name)}</strong>${i.sku ? ` <span class="muted small mono">${esc(i.sku)}</span>` : ""}<div class="muted small">${esc(i.category || "")}</div>` },
      { label: "On hand", cls: "num", sort: (i) => Number(i.quantity), render: (i) => qty(i.quantity, i.unit_symbol) },
      { label: "Reorder at", cls: "num", sort: (i) => Number(i.reorder_level), render: (i) => (Number(i.reorder_level) ? qty(i.reorder_level, i.unit_symbol) : "—") },
      { label: "Avg cost", cls: "num", sort: (i) => Number(i.avg_cost), render: (i) => `${cost(i.avg_cost)}<span class="muted small"> /${esc(i.unit_symbol)}</span>` },
      { label: "Value", cls: "num", sort: (i) => Number(i.stock_value), render: (i) => money(i.stock_value) },
      { label: "Status", sort: (i) => ({ out: 0, low: 1, ok: 2 })[i.stock_status], render: (i) => statusBadge(i.stock_status) },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="adjust">Adjust</button><button class="btn btn-sm" data-act="history">History</button>` },
    ], rows, catalog.items.length ? "Nothing matches." : "No stock items yet. Add them under Items & recipes.", { search: false });
    list.querySelectorAll("tbody tr").forEach((tr) => {
      const s = rows[Number(tr.dataset.i)].stock_status;
      if (s !== "ok") tr.classList.add(`row-${s}`);
    });
    onActions(list, rows, { adjust: (i) => adjustDialog(i, catalog, reload), history: (i) => historyDialog(i) });
  };
  const reload = async () => { Object.assign(catalog, await loadCatalog()); draw(); };
  pane.querySelector("#q").oninput = draw;
  pane.querySelector("#cat").onchange = draw;
  pane.querySelector("#lowonly").onchange = draw;
  pane.querySelector("#waste").onclick = () => adjustDialog(null, catalog, reload, "wastage");
  draw();
}

function adjustDialog(item, catalog, done, type = "adjustment") {
  const body = document.createElement("form");
  const itemOpts = catalog.items.map((i) => ({ value: i.id, label: `${i.name} (${Number(i.quantity).toLocaleString()} ${i.unit_symbol})` }));
  const fields = [
    { name: "item", label: "Item", type: "select", options: itemOpts, full: true },
    { name: "type", label: "What happened", type: "select", options: [
      { value: "adjustment", label: "Adjustment (+ add / − remove)" }, { value: "wastage", label: "Wastage / spoilage" },
      { value: "opening", label: "Opening stock" }] },
    { name: "unit", label: "Unit", type: "select", options: [] },
    { name: "quantity", label: "Quantity", type: "number", step: "0.001", required: true },
    { name: "unit_cost", label: "Cost per unit (stock added)", type: "number", step: "0.0001", min: 0, nullable: true,
      help: "Empty = current average cost" },
    { name: "reason", label: "Reason", required: true, full: true, placeholder: "e.g. dropped, expired, found extra" },
  ];
  body.innerHTML = formHtml(fields, { item: item?.id ?? catalog.items[0]?.id, type });
  const itemSel = body.querySelector("[name=item]");
  const unitSel = body.querySelector("[name=unit]");
  const typeSel = body.querySelector("[name=type]");
  const costField = body.querySelector("[name=unit_cost]").closest(".field");
  const sync = () => {
    const it = catalog.itemById[itemSel.value];
    unitSel.innerHTML = it ? unitsFor(it, catalog).map((u) => `<option value="${u.id}" ${u.id === it.unit ? "selected" : ""}>${esc(u.symbol)}</option>`).join("") : "";
    costField.hidden = typeSel.value === "wastage";
  };
  itemSel.onchange = sync;
  typeSel.onchange = sync;
  if (item) itemSel.disabled = true;
  sync();
  modal({
    title: item ? `Adjust ${item.name}` : "Record wastage", body,
    actions: [{ label: "Cancel" }, { label: "Save", kind: "primary", onClick: async () => {
      const d = readForm(body, fields);
      d.item = Number(item?.id ?? d.item);
      d.unit = Number(d.unit);
      const move = await api("/inventory/adjust/", { method: "POST", body: d });
      toast(`${move.item_name}: ${Number(move.quantity) > 0 ? "+" : ""}${Number(move.quantity).toLocaleString()} ${move.unit}. Now ${Number(move.balance_after).toLocaleString()}.`, "success");
      done();
    } }],
  });
}

async function historyDialog(item) {
  const rows = (await api("/inventory/movements/", { query: { item: item.id } })).results;
  modal({
    title: `${item.name} — last movements`, wide: true,
    body: movementsTable(rows, false),
  });
}

function movementsTable(rows, showItem = true) {
  return tableHtml([
    { label: "When", render: (m) => `<span class="small">${dt(m.created_at)}</span>` },
    ...(showItem ? [{ label: "Item", render: (m) => `<strong>${esc(m.item_name)}</strong>` }] : []),
    { label: "Type", render: (m) => badge(Number(m.quantity) > 0 ? "active" : "", m.type_display) },
    { label: "Quantity", cls: "num", render: (m) => `<span style="color:${Number(m.quantity) < 0 ? "var(--danger)" : "var(--success)"}">${Number(m.quantity) > 0 ? "+" : ""}${qty(m.quantity)}</span> <span class="muted small">${esc(m.unit)}</span>` },
    { label: "Cost", cls: "num", render: (m) => cost(m.unit_cost) },
    { label: "Value", cls: "num", render: (m) => money(m.value) },
    { label: "Balance", cls: "num", render: (m) => qty(m.balance_after) },
    { label: "Reference", render: (m) => `${esc(m.reference)}<div class="muted small">${esc(m.note)}${m.created_by_name ? ` · ${esc(m.created_by_name)}` : ""}</div>` },
  ], rows, "No movements yet.", { search: false, pageLength: 200 });
}

async function ledger(pane) {
  pane.innerHTML = `
    <div class="toolbar">
      <select id="type" style="max-width:200px"><option value="">All types</option>
        ${[["purchase", "Purchase"], ["sale", "Sale"], ["wastage", "Wastage"], ["adjustment", "Adjustment"], ["opening", "Opening"],
          ["transfer_out", "Transfer out"], ["transfer_in", "Transfer in"], ["purchase_return", "Return"], ["count", "Count"]]
          .map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>
      <input type="date" id="from" style="max-width:160px"><span class="muted">to</span><input type="date" id="to" style="max-width:160px">
      <input id="q" placeholder="Item, reference…" style="max-width:220px">
    </div>
    <div class="card" id="list"></div>
    <div class="row" style="margin-top:12px"><button class="btn btn-sm" id="more" hidden>Load more</button></div>`;
  let pageNo = 1;
  let rows = [];
  const load = async (more = false) => {
    pageNo = more ? pageNo + 1 : 1;
    const data = await api("/inventory/movements/", { query: {
      type: pane.querySelector("#type").value, created_at__date__gte: pane.querySelector("#from").value,
      created_at__date__lte: pane.querySelector("#to").value, search: pane.querySelector("#q").value, page: pageNo } });
    rows = more ? rows.concat(data.results) : data.results;
    pane.querySelector("#list").innerHTML = movementsTable(rows);
    pane.querySelector("#more").hidden = !data.next;
  };
  let timer;
  pane.querySelector("#q").oninput = () => { clearTimeout(timer); timer = setTimeout(() => load().catch(showError), 300); };
  ["#type", "#from", "#to"].forEach((s) => { pane.querySelector(s).onchange = () => load().catch(showError); });
  pane.querySelector("#more").onclick = () => load(true).catch(showError);
  await load();
}

async function alertsTab(pane, summary) {
  const fresh = await api("/inventory/summary/", { query: { days: 30 } });
  pane.innerHTML = `<div class="grid grid-2">
    ${card("Low or out of stock", tableHtml([
      { label: "Item", render: (a) => `<strong>${esc(a.name)}</strong>` },
      { label: "On hand", cls: "num", render: (a) => qty(a.quantity, a.unit) },
      { label: "Reorder at", cls: "num", render: (a) => qty(a.reorder_level, a.unit) },
    ], fresh.low_stock, "Nothing is low. 👍"))}
    ${card("Expired or expiring in 30 days", tableHtml([
      { label: "Item", render: (a) => `<strong>${esc(a.name)}</strong><div class="muted small">${esc(a.reference)}</div>` },
      { label: "Left", cls: "num", render: (a) => qty(a.quantity, a.unit) },
      { label: "Expiry", render: (a) => `${esc(a.expiry_date)} ${a.expired ? badge("cancelled", "expired") : ""}` },
    ], fresh.expiring, "No batches expiring soon."))}
  </div>
  <p class="muted small" style="margin-top:12px">Record expired goods with <strong>Record wastage</strong> on the Stock levels tab.</p>`;
  return summary;
}

// =================================================== Items, recipes, units ==
async function itemsPage() {
  content.appendChild(tabs([["items", "Stock items"], ["recipes", "Recipes & food cost"], ["units", "Units"]], async (tab, pane) => {
    if (tab === "items") return itemsTab(pane);
    if (tab === "recipes") return recipesTab(pane);
    return unitsTab(pane);
  }));
}

async function itemsTab(pane) {
  const [items, units] = await Promise.all([apiAll("/inventory/items/"), apiAll("/inventory/units/")]);
  pane.innerHTML = `<div class="toolbar"><input id="q" placeholder="Search…" style="max-width:240px">
    <div class="spacer"></div><button class="btn btn-primary" id="new">+ New stock item</button></div><div class="card" id="list"></div>`;
  const cats = [...new Set(items.map((i) => i.category).filter(Boolean))].sort();
  const edit = (it) => {
    const unitOpts = units.map((u) => ({ value: u.id, label: `${u.symbol} — ${u.name}` }));
    const fields = [
      { name: "name", label: "Name", required: true },
      { name: "category", label: "Category", placeholder: "e.g. Meat, Dairy, Bakery", help: cats.length ? `Used: ${cats.join(", ")}` : "" },
      { name: "unit", label: "Stock unit (counted in)", type: "select", options: unitOpts, required: true,
        help: "Pick the smallest unit you use: g, ml or pcs" },
      { name: "purchase_unit", label: "Usual purchase unit", type: "select", nullable: true,
        options: [{ value: "", label: "Same as stock unit" }, ...unitOpts] },
      { name: "reorder_level", label: "Reorder level", type: "number", step: "0.001", min: 0, help: "In the stock unit" },
      { name: "sku", label: "SKU / code" },
      { name: "track_expiry", label: "Track expiry dates (perishable)", type: "checkbox" },
      { name: "is_active", label: "Active", type: "checkbox" },
    ];
    formModal({
      title: it ? `Edit ${it.name}` : "New stock item", fields,
      values: it || { unit: units.find((u) => u.symbol === "g")?.id, reorder_level: 0, is_active: true },
      onSubmit: async (d) => {
        d.unit = Number(d.unit);
        d.purchase_unit = d.purchase_unit ? Number(d.purchase_unit) : null;
        await api(it ? `/inventory/items/${it.id}/` : "/inventory/items/", { method: it ? "PATCH" : "POST", body: d });
        toast("Stock item saved.", "success");
        itemsTab(pane).catch(showError);
      },
    });
  };
  const draw = () => {
    const q = pane.querySelector("#q").value.toLowerCase();
    const rows = items.filter((i) => !q || `${i.name} ${i.category} ${i.sku}`.toLowerCase().includes(q));
    const list = pane.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Item", render: (i) => `<strong>${esc(i.name)}</strong>${i.sku ? ` <span class="muted small mono">${esc(i.sku)}</span>` : ""}` },
      { label: "Category", render: (i) => esc(i.category || "—") },
      { label: "Unit", render: (i) => `${esc(i.unit_symbol)}${i.purchase_unit_symbol ? ` <span class="muted small">(buy in ${esc(i.purchase_unit_symbol)})</span>` : ""}` },
      { label: "Reorder at", cls: "num", render: (i) => qty(i.reorder_level) },
      { label: "Last price", cls: "num", render: (i) => `${cost(i.last_purchase_price)}<span class="muted small"> /${esc(i.unit_symbol)}</span>` },
      { label: "", render: (i) => `${i.track_expiry ? badge("blue", "expiry") : ""} ${i.is_active ? "" : badge("inactive")}` },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button>` },
    ], rows, "No stock items yet.", { search: false });
    onActions(list, rows, { edit });
  };
  pane.querySelector("#q").oninput = draw;
  pane.querySelector("#new").onclick = () => edit(null);
  draw();
}

async function recipesTab(pane) {
  const [fc, catalog] = await Promise.all([api("/inventory/food-cost/"), loadCatalog()]);
  pane.innerHTML = `
    <p class="muted" style="margin-top:0">Ingredients are taken out of stock automatically when an order is paid.
      Costs use <strong>${esc(branch.name)}</strong>'s average cost.</p>
    <div class="toolbar"><input id="q" placeholder="Search menu item…" style="max-width:240px">
      <label class="pill-filter"><input type="checkbox" id="missing"> Without recipe only</label>
      <div class="spacer"></div>${SUPERVISOR ? `<button class="btn" id="addons">Add-on recipes</button>` : ""}</div>
    <div class="card" id="list"></div>`;
  const draw = () => {
    const q = pane.querySelector("#q").value.toLowerCase();
    const missing = pane.querySelector("#missing").checked;
    const rows = fc.items.filter((r) => (!q || r.name.toLowerCase().includes(q)) && (!missing || !r.has_recipe));
    const list = pane.querySelector("#list");
    const pct = (r) => {
      if (!r.has_recipe || r.food_cost_percent === null) return `<span class="muted">—</span>`;
      const p = Number(r.food_cost_percent);
      return `<span class="badge ${p > 40 ? "red" : p > 30 ? "orange" : "green"}">${p}%</span>`;
    };
    list.innerHTML = tableHtml([
      { label: "Menu item", render: (r) => `<strong>${esc(r.name)}</strong>${r.variant_name ? ` <span class="muted">(${esc(r.variant_name)})</span>` : ""}<div class="muted small">${esc(r.category)}</div>` },
      { label: "Ingredients", cls: "num", render: (r) => r.ingredients || `<span class="muted">none</span>` },
      { label: "Price", cls: "num", sort: (r) => Number(r.price), render: (r) => money(r.price) },
      { label: "Ingredient cost", cls: "num", sort: (r) => Number(r.cost), render: (r) => (r.has_recipe ? money(r.cost) : "—") },
      { label: "Food cost", cls: "num", sort: (r) => (r.has_recipe ? Number(r.food_cost_percent) : -1), render: pct },
      { label: "Margin", cls: "num", sort: (r) => Number(r.margin), render: (r) => (r.has_recipe ? money(r.margin) : "—") },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">${SUPERVISOR ? "Recipe" : "View"}</button>` },
    ], rows, "No menu items.", { search: false });
    onActions(list, rows, { edit: (r) => recipeEditor({ menu_item: r.menu_item, title: r.name, category_id: r.category_id, category: r.category },
      fc, catalog, () => recipesTab(pane)) });
  };
  pane.querySelector("#q").oninput = draw;
  pane.querySelector("#missing").onchange = draw;
  pane.querySelector("#addons")?.addEventListener("click", async () => {
    try {
      const groups = await apiAll("/menu/modifier-groups/");
      const mods = groups.flatMap((g) => g.modifiers.map((m) => ({ ...m, group: g.name })));
      const dlg = modal({
        title: "Add-on recipes",
        body: mods.length ? `<p class="muted">Ingredients used by an add-on (e.g. Extra cheese → 20 g cheddar).</p><div class="choice-list">${mods.map((m) =>
          `<button class="choice" data-m="${m.id}">${esc(m.name)} <span class="muted small">${esc(m.group)}</span></button>`).join("")}</div>`
          : `<div class="empty">No add-ons on the menu.</div>`,
      });
      dlg.querySelectorAll("[data-m]").forEach((b) => {
        b.onclick = () => {
          const m = mods.find((x) => x.id === Number(b.dataset.m));
          dlg.closeModal();
          recipeEditor({ modifier: m.id, title: `Add-on: ${m.name}` }, fc, catalog, () => {});
        };
      });
    } catch (e) { showError(e); }
  });
  draw();
}

async function recipeEditor(target, fc, catalog, done) {
  const [lines, defaults] = await Promise.all([
    apiAll("/inventory/recipes/", target.menu_item ? { menu_item: target.menu_item } : { modifier: target.modifier }),
    categoryDefaults(target.category_id),
  ]);
  const variants = target.menu_item
    ? fc.items.filter((r) => r.menu_item === target.menu_item && r.variant).map((r) => ({ id: r.variant, name: r.variant_name })) : [];
  const catName = target.category || "Category";
  const startFromDefaults = !lines.length && defaults.length && SUPERVISOR;
  const editor = recipeLinesEditor({
    catalog, variants, editable: SUPERVISOR,
    lines: startFromDefaults ? defaults : lines,
    preferred: defaults.length ? { label: `${catName} ingredients`, ids: defaults.map((d) => d.stock_item) } : null,
  });
  if (SUPERVISOR && defaults.length) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "btn btn-sm";
    b.textContent = `+ ${catName} ingredients`;
    b.title = "Add this category's default ingredients that are not listed yet";
    b.onclick = () => { const n = editor.addLines(defaults); toast(n ? `${n} ingredient(s) added.` : "All of them are already listed."); };
    editor.extra.appendChild(b);
  }
  const body = document.createElement("div");
  body.innerHTML = `<p class="muted" style="margin-top:0">Quantity for <strong>one</strong> portion.${variants.length ? " Lines for “All sizes” always apply; lines for a size are added on top when that size is sold." : ""}
    ${startFromDefaults ? `<br><span class="badge blue">Started from the ${esc(catName)} default ingredients: check the quantities.</span>` : ""}</p>`;
  body.appendChild(editor.el);
  modal({
    title: `Recipe — ${target.title}`, body, wide: true,
    actions: SUPERVISOR ? [{ label: "Cancel" }, { label: "Save recipe", kind: "primary", onClick: async () => {
      const out = editor.read();
      const { menu_item, modifier } = target;
      await api("/inventory/recipes/set/", { method: "POST", body: { menu_item, modifier, lines: out } });
      toast("Recipe saved.", "success");
      done();
    } }] : [{ label: "Close" }],
  });
}

async function unitsTab(pane) {
  const units = await apiAll("/inventory/units/");
  const KIND = { mass: "Weight (g)", volume: "Volume (ml)", count: "Count (pcs)" };
  pane.innerHTML = `<div class="toolbar"><span class="muted">Built-in units convert automatically (1 kg = 1000 g). Add your own, e.g. “Sack (25 kg)”.</span>
    <div class="spacer"></div>${SUPERVISOR ? `<button class="btn btn-primary" id="new">+ New unit</button>` : ""}</div><div class="card" id="list"></div>`;
  const list = pane.querySelector("#list");
  list.innerHTML = tableHtml([
    { label: "Symbol", render: (u) => `<strong>${esc(u.symbol)}</strong>` },
    { label: "Name", render: (u) => esc(u.name) },
    { label: "Kind", render: (u) => esc(KIND[u.kind]) },
    { label: "Equals", cls: "num", render: (u) => `${qty(u.factor)} ${{ mass: "g", volume: "ml", count: "pcs" }[u.kind]}` },
    { label: "", render: (u) => (u.is_system ? badge("", "built-in") : "") },
    { label: "", cls: "actions", render: (u) => (!u.is_system && SUPERVISOR ? `<button class="btn btn-sm btn-danger" data-act="del">Delete</button>` : "") },
  ], units);
  onActions(list, units, {
    del: async (u) => {
      if (!(await confirmBox(`Delete unit ${u.symbol}?`, { danger: true, ok: "Delete" }))) return;
      await api(`/inventory/units/${u.id}/`, { method: "DELETE" });
      unitsTab(pane).catch(showError);
    },
  });
  pane.querySelector("#new")?.addEventListener("click", () => formModal({
    title: "New unit",
    fields: [
      { name: "name", label: "Name", required: true, placeholder: "Sack (25 kg)" },
      { name: "symbol", label: "Symbol", required: true, placeholder: "sack" },
      { name: "kind", label: "Kind", type: "select", options: Object.entries(KIND).map(([value, label]) => ({ value, label })) },
      { name: "factor", label: "How many g / ml / pcs in one", type: "number", step: "0.000001", min: 0, required: true },
    ],
    onSubmit: async (d) => { await api("/inventory/units/", { method: "POST", body: d }); toast("Unit added.", "success"); unitsTab(pane).catch(showError); },
  }));
}

// ===================================================== Transfers & counts ==
async function opsPage() {
  content.appendChild(tabs([["transfers", "Transfers"], ["counts", "Stock counts"]], async (tab, pane) => (tab === "transfers" ? transfersTab(pane) : countsTab(pane))));
}

async function transfersTab(pane) {
  const [rows, branches] = await Promise.all([apiAll("/inventory/transfers/"), branchesForTransfer()]);
  const others = branches.filter((b) => b.id !== branch.id);
  pane.innerHTML = `<div class="toolbar"><span class="muted">Stock sent from or to <strong>${esc(branch.name)}</strong>.</span><div class="spacer"></div>
    <button class="btn btn-primary" id="new" ${others.length ? "" : "disabled title='Only one branch'"}>+ New transfer</button></div><div class="card" id="list"></div>`;
  const list = pane.querySelector("#list");
  list.innerHTML = tableHtml([
    { label: "Transfer", render: (t) => `<strong class="mono">${esc(t.number)}</strong><div class="muted small">${dt(t.created_at)}</div>` },
    { label: "From → To", render: (t) => `${esc(t.from_branch_name)} → ${esc(t.to_branch_name)}` },
    { label: "Items", cls: "num", render: (t) => t.lines.length },
    { label: "Value", cls: "num", render: (t) => (Number(t.total_value) ? money(t.total_value) : "—") },
    { label: "Status", render: (t) => badge(t.status) },
    { label: "", cls: "actions", render: (t) => {
      const out = t.from_branch === branch.id;
      return `<button class="btn btn-sm" data-act="view">View</button>
        ${t.status === "draft" && out ? `<button class="btn btn-sm btn-primary" data-act="send">Send</button>` : ""}
        ${t.status === "sent" && !out ? `<button class="btn btn-sm btn-success" data-act="receive">Receive</button>` : ""}
        ${["draft", "sent"].includes(t.status) && out ? `<button class="btn btn-sm btn-danger" data-act="cancel">Cancel</button>` : ""}`;
    } },
  ], rows, "No transfers yet.");
  const act = (verb, msg) => async (t) => {
    await api(`/inventory/transfers/${t.id}/${verb}/`, { method: "POST" });
    toast(msg, "success");
    transfersTab(pane).catch(showError);
  };
  onActions(list, rows, {
    view: (t) => modal({ title: `${t.number}: ${t.from_branch_name} → ${t.to_branch_name}`, wide: true,
      body: `<p>${badge(t.status)} ${t.note ? esc(t.note) : ""}</p>${linesTable(t.lines, { price: t.status !== "draft" })}` }),
    send: act("send", "Sent. Stock left this branch."),
    receive: act("receive", "Received. Stock added to this branch."),
    cancel: async (t) => {
      if (!(await confirmBox(`Cancel ${t.number}?${t.status === "sent" ? " The stock comes back to this branch." : ""}`, { danger: true, ok: "Cancel transfer" }))) return;
      await act("cancel", "Transfer cancelled.")(t);
    },
  });
  pane.querySelector("#new").onclick = async () => {
    const catalog = await loadCatalog();
    const editor = linesEditor({ catalog, units: false });
    const body = document.createElement("div");
    body.innerHTML = formHtml([
      { name: "to_branch", label: "Send to", type: "select", options: others.map((b) => ({ value: b.id, label: b.name })) },
      { name: "note", label: "Note" }], {});
    body.appendChild(editor.el);
    const hint = document.createElement("p");
    hint.className = "muted small";
    hint.textContent = "Quantities are in each item's stock unit. Stock leaves this branch when you press Send.";
    body.appendChild(hint);
    modal({
      title: `New transfer from ${branch.name}`, body, wide: true,
      actions: [{ label: "Cancel" }, { label: "Save draft", onClick: () => save(false) }, { label: "Save & send", kind: "primary", onClick: () => save(true) }],
    });
    async function save(send) {
      const lines = editor.read().map(({ item, quantity }) => ({ item, quantity }));
      const t = await api("/inventory/transfers/", { method: "POST", body: {
        to_branch: Number(body.querySelector("[name=to_branch]").value), note: body.querySelector("[name=note]").value, lines } });
      if (send) await api(`/inventory/transfers/${t.id}/send/`, { method: "POST" });
      toast(send ? `${t.number} sent.` : `${t.number} saved as draft.`, "success");
      transfersTab(pane).catch(showError);
    }
  };
}

async function countsTab(pane) {
  const rows = await apiAll("/inventory/counts/");
  pane.innerHTML = `<div class="toolbar"><span class="muted">Count what is on the shelves; finalising books the difference.</span><div class="spacer"></div>
    <button class="btn btn-primary" id="new">+ Start stock count</button></div><div class="card" id="list"></div>`;
  const list = pane.querySelector("#list");
  list.innerHTML = tableHtml([
    { label: "Count", render: (c) => `<strong class="mono">${esc(c.number)}</strong><div class="muted small">${dt(c.created_at)} · ${esc(c.created_by_name || "")}</div>` },
    { label: "Counted", cls: "num", render: (c) => c.counted },
    { label: "Variance value", cls: "num", render: (c) => {
      const v = c.lines.reduce((s, l) => s + Number(l.variance_value || 0), 0);
      return c.status === "finalized" ? `<span style="color:${v < 0 ? "var(--danger)" : "inherit"}">${money(v)}</span>` : "—";
    } },
    { label: "Status", render: (c) => badge(c.status) },
    { label: "", cls: "actions", render: (c) => `<button class="btn btn-sm ${c.status === "draft" ? "btn-primary" : ""}" data-act="open">${c.status === "draft" ? "Continue" : "View"}</button>` },
  ], rows, "No stock counts yet.");
  onActions(list, rows, { open: (c) => countSheet(c, () => countsTab(pane)) });
  pane.querySelector("#new").onclick = async () => {
    if (!(await confirmBox(`Start a count of every active item at ${branch.name}?`, { ok: "Start count" }))) return;
    try {
      const c = await api("/inventory/counts/", { method: "POST", body: {} });
      countsTab(pane).catch(showError);
      countSheet(c, () => countsTab(pane));
    } catch (e) { showError(e); }
  };
}

function countSheet(c, done) {
  const open = c.status === "draft";
  const body = document.createElement("div");
  body.innerHTML = `
    ${open ? `<p class="muted" style="margin-top:0">Enter what is on the shelf. Leave a line empty to skip it. This is a blind count: the system stock and the difference show after you finalise.</p>` : ""}
    <div class="table-wrap"><table class="table"><thead><tr><th>Item</th>${open ? "" : `<th class="num">System</th>`}<th class="num">Counted</th>
      ${open ? "" : `<th class="num">Variance</th><th class="num">Value</th>`}</tr></thead><tbody>
      ${c.lines.map((l) => `<tr><td><strong>${esc(l.item_name)}</strong><div class="muted small">${esc(l.category)}</div></td>
        ${open ? "" : `<td class="num">${qty(l.system_quantity, l.unit)}</td>`}
        <td class="num">${open ? `<input class="qty-input" type="number" min="0" step="0.001" data-line="${l.id}" value="${esc(l.counted_quantity ?? "")}"> <span class="muted small">${esc(l.unit)}</span>` : qty(l.counted_quantity, l.unit)}</td>
        ${open ? "" : `<td class="num" style="color:${Number(l.variance) < 0 ? "var(--danger)" : "inherit"}">${l.variance === null ? "—" : qty(l.variance)}</td><td class="num">${l.variance_value === null ? "—" : money(l.variance_value)}</td>`}
      </tr>`).join("")}</tbody></table></div>`;
  const entries = () => [...body.querySelectorAll("[data-line]")].map((i) => ({ id: Number(i.dataset.line), counted_quantity: i.value === "" ? null : i.value }));
  modal({
    title: `${c.number} · ${c.branch_name}`, body, wide: true,
    actions: open ? [
      { label: "Close" },
      ...(SUPERVISOR ? [{ label: "Cancel count", kind: "danger", onClick: async () => {
        await api(`/inventory/counts/${c.id}/cancel/`, { method: "POST" }); done();
      } }] : []),
      { label: "Save", onClick: async () => { await api(`/inventory/counts/${c.id}/entries/`, { method: "POST", body: { lines: entries() } }); toast("Counts saved.", "success"); done(); } },
      ...(SUPERVISOR ? [{ label: "Finalise", kind: "primary", onClick: async () => {
        await api(`/inventory/counts/${c.id}/entries/`, { method: "POST", body: { lines: entries() } });
        const f = await api(`/inventory/counts/${c.id}/finalize/`, { method: "POST" });
        const v = f.lines.reduce((s, l) => s + Number(l.variance_value || 0), 0);
        toast(`Count finalised. Variance ${money(v)}.`, "success");
        done();
      } }] : []),
    ] : [{ label: "Close" }],
  });
}
