// Shared pieces for the inventory and purchasing pages.
import { api, apiAll, esc, money, refreshSelect } from "./core.js";

/** Load stock items and units once per page. */
export async function loadCatalog({ activeOnly = true } = {}) {
  const [items, units] = await Promise.all([
    apiAll("/inventory/items/", activeOnly ? { is_active: true } : {}),
    apiAll("/inventory/units/"),
  ]);
  return { items, units, itemById: Object.fromEntries(items.map((i) => [i.id, i])), unitById: Object.fromEntries(units.map((u) => [u.id, u])) };
}

/** Units an item can be entered in (same kind as its stock unit). */
export function unitsFor(item, catalog) {
  const base = catalog.unitById[item.unit];
  return catalog.units.filter((u) => u.kind === base?.kind);
}

/** Unit cost: small per-gram costs keep up to 4 decimals. */
export function cost(v) {
  const n = Number(v || 0);
  return n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: Math.abs(n) < 1 && n ? 4 : 2 });
}

export function qty(v, unit = "") {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  const s = n.toLocaleString(undefined, { maximumFractionDigits: 3 });
  return unit ? `${s} <span class="muted small">${esc(unit)}</span>` : s;
}

/**
 * Editable list of item lines.
 * opts: { catalog, lines, price, expiry, units (allow unit choice, default true), priceLabel, minRows }
 * Returns { el, read() } — read() validates and returns
 * [{item, quantity, unit, unit_price?, expiry_date?}].
 */
export function linesEditor({ catalog, lines = [], price = false, expiry = false, units = true, priceLabel = "Price / unit", minRows = 1 }) {
  const cols = ["minmax(180px, 2fr)", "100px", units ? "90px" : null, price ? "110px" : null, expiry ? "140px" : null,
    price ? "100px" : null, "34px"].filter(Boolean).join(" ");
  const el = document.createElement("div");
  el.className = "lines-editor";
  el.innerHTML = `
    <div class="line-row head" style="grid-template-columns:${cols}">
      <span>Item</span><span>Quantity</span>${units ? "<span>Unit</span>" : ""}${price ? `<span>${esc(priceLabel)}</span>` : ""}
      ${expiry ? "<span>Expiry</span>" : ""}${price ? `<span class="right">Total</span>` : ""}<span></span>
    </div>
    <div class="rows"></div>
    <div class="lines-foot"><button type="button" class="btn btn-sm" data-add>+ Add item</button>
      ${price ? `<span class="total">Total: <span data-total>0.00</span></span>` : ""}</div>`;
  const rows = el.querySelector(".rows");
  const options = `<option value="">Choose…</option>${catalog.items.map((i) =>
    `<option value="${i.id}">${esc(i.name)}${i.category ? ` · ${esc(i.category)}` : ""}</option>`).join("")}`;

  const recalc = () => {
    if (!price) return;
    let total = 0;
    rows.querySelectorAll(".line-row").forEach((r) => {
      const t = Number(r.querySelector("[data-q]").value || 0) * Number(r.querySelector("[data-p]").value || 0);
      r.querySelector("[data-lt]").textContent = money(t);
      total += t;
    });
    el.querySelector("[data-total]").textContent = money(total);
  };

  const addRow = (line = {}) => {
    const row = document.createElement("div");
    row.className = "line-row";
    row.style.gridTemplateColumns = cols;
    row.innerHTML = `
      <select data-i>${options}</select>
      <input type="number" step="0.001" min="0" data-q placeholder="0" value="${esc(line.quantity ?? "")}">
      ${units ? `<select data-u></select>` : ""}
      ${price ? `<input type="number" step="0.01" min="0" data-p placeholder="0.00" value="${esc(line.unit_price ?? "")}">` : ""}
      ${expiry ? `<input type="date" data-e value="${esc(line.expiry_date ?? "")}">` : ""}
      ${price ? `<span class="line-total" data-lt>0.00</span>` : ""}
      <button type="button" class="btn btn-sm btn-ghost" title="Remove" data-rm>×</button>`;
    const sel = row.querySelector("[data-i]");
    const unitSel = row.querySelector("[data-u]");
    const exp = row.querySelector("[data-e]");
    const fillUnits = (keep) => {
      const item = catalog.itemById[sel.value];
      if (exp) exp.style.visibility = item?.track_expiry ? "visible" : "hidden";
      if (!unitSel) return;
      if (!item) { unitSel.innerHTML = ""; return; }
      const choices = unitsFor(item, catalog);
      const want = keep || item.purchase_unit || item.unit;
      unitSel.innerHTML = choices.map((u) => `<option value="${u.id}" ${u.id === want ? "selected" : ""}>${esc(u.symbol)}</option>`).join("");
    };
    sel.value = line.item ?? "";
    fillUnits(line.unit);
    sel.onchange = () => {
      fillUnits();
      const item = catalog.itemById[sel.value];
      const p = row.querySelector("[data-p]");
      if (p && item && !p.value && Number(item.last_purchase_price)) {
        const u = catalog.unitById[Number(unitSel?.value) || item.unit];
        const base = catalog.unitById[item.unit];
        p.value = (Number(item.last_purchase_price) * Number(u.factor) / Number(base.factor)).toFixed(2);
      }
      recalc();
    };
    row.querySelectorAll("input").forEach((i) => { i.oninput = recalc; });
    row.querySelector("[data-rm]").onclick = () => { row.remove(); recalc(); };
    rows.appendChild(row);
    recalc();
  };

  lines.forEach(addRow);
  for (let i = lines.length; i < minRows; i++) addRow();
  el.querySelector("[data-add]").onclick = () => addRow();

  return {
    el,
    read() {
      const out = [];
      rows.querySelectorAll(".line-row").forEach((r) => {
        const item = Number(r.querySelector("[data-i]").value);
        const q = r.querySelector("[data-q]").value;
        if (!item && !q) return;
        if (!item) throw new Error("Choose the item on every line.");
        if (!(Number(q) > 0)) throw new Error(`Enter a quantity for ${catalog.itemById[item].name}.`);
        const line = { item, quantity: q };
        if (units) line.unit = Number(r.querySelector("[data-u]").value);
        if (price) line.unit_price = r.querySelector("[data-p]").value || "0";
        const e = r.querySelector("[data-e]");
        if (e && catalog.itemById[item].track_expiry) {
          if (!e.value) throw new Error(`${catalog.itemById[item].name} needs an expiry date.`);
          line.expiry_date = e.value;
        }
        out.push(line);
      });
      if (!out.length) throw new Error("Add at least one item.");
      return out;
    },
  };
}

/** Read-only table of document lines (PO / GRN / return / transfer). */
export function linesTable(lines, { price = true, received = false, expiry = false } = {}) {
  return `<div class="table-wrap"><table class="table"><thead><tr><th>Item</th><th class="num">Quantity</th>
    ${received ? `<th class="num">Received</th>` : ""}${price ? `<th class="num">Price</th><th class="num">Total</th>` : ""}
    ${expiry ? "<th>Expiry</th>" : ""}</tr></thead><tbody>${lines.map((l) => `<tr>
      <td>${esc(l.item_name)}</td>
      <td class="num">${qty(l.quantity, l.unit_symbol || l.unit)}</td>
      ${received ? `<td class="num">${qty(l.received_quantity)}</td>` : ""}
      ${price ? `<td class="num">${cost(l.unit_price ?? l.unit_cost)}</td><td class="num">${money(l.line_total ?? Number(l.quantity) * Number(l.unit_cost))}</td>` : ""}
      ${expiry ? `<td>${esc(l.expiry_date || "—")}</td>` : ""}
    </tr>`).join("")}</tbody></table></div>`;
}

export async function branchesForTransfer() {
  return (await api("/inventory/branches/")).branches;
}

/** Default ingredients of a menu category, as recipe lines (quantity may be empty). */
export async function categoryDefaults(categoryId) {
  if (!categoryId) return [];
  const rows = await api("/inventory/category-ingredients/", { query: { category: categoryId } });
  return rows.map((r) => ({ stock_item: r.stock_item, quantity: r.quantity ?? "", unit: r.unit }));
}

/**
 * Editable ingredient list, used for recipes (menu items, add-ons) and for a category's default ingredients.
 * opts: { catalog, lines: [{stock_item, quantity, unit, variant}], variants: [{id, name}], editable, withCost,
 *         optionalQty (quantity may be left empty), preferred: { label, ids } (listed first in the dropdown) }
 * Returns { el, extra (slot for buttons), read(), setPreferred(p), addLines(lines), replaceLines(lines),
 *           count(), isDirty() }.
 */
export function recipeLinesEditor({ catalog, lines = [], variants = [], editable = true, withCost = true, optionalQty = false, preferred = null }) {
  const sizes = variants.length > 0;
  const cols = ["minmax(170px,2fr)", "110px", "84px", sizes ? "140px" : null, withCost ? "90px" : null, editable ? "34px" : null]
    .filter(Boolean).join(" ");
  const el = document.createElement("div");
  el.className = "lines-editor";
  el.innerHTML = `
    <div class="line-row head" style="grid-template-columns:${cols}"><span>Ingredient</span>
      <span>Quantity${optionalQty ? " (optional)" : ""}</span><span>Unit</span>${sizes ? "<span>Size</span>" : ""}
      ${withCost ? `<span class="right">Cost</span>` : ""}${editable ? "<span></span>" : ""}</div>
    <div class="rows"></div>
    <div class="lines-foot">${editable ? `<button type="button" class="btn btn-sm" data-add>+ Add ingredient</button>` : ""}
      <span data-extra class="row" style="gap:8px"></span>
      ${withCost ? `<span class="total">Cost: <span data-total>0.00</span></span>` : ""}</div>`;
  const rows = el.querySelector(".rows");
  let pref = preferred;
  let dirty = false;
  const touch = () => { dirty = true; };

  const optionHtml = (i) => `<option value="${i.id}">${esc(i.name)}${i.category ? ` · ${esc(i.category)}` : ""}</option>`;
  const itemOptions = () => {
    const first = `<option value="">Choose ingredient…</option>`;
    const ids = new Set((pref?.ids || []).map(Number));
    if (!ids.size) return first + catalog.items.map(optionHtml).join("");
    const top = catalog.items.filter((i) => ids.has(i.id));
    const rest = catalog.items.filter((i) => !ids.has(i.id));
    return `${first}<optgroup label="${esc(pref.label || "Suggested")}">${top.map(optionHtml).join("")}</optgroup>
      <optgroup label="All stock items">${rest.map(optionHtml).join("")}</optgroup>`;
  };

  const costOf = (row) => {
    const it = catalog.itemById[row.querySelector("[data-i]").value];
    const u = catalog.unitById[row.querySelector("[data-u]").value];
    if (!it || !u) return 0;
    const unitCost = Number(it.avg_cost) || Number(it.last_purchase_price) || 0;
    return Number(row.querySelector("[data-q]").value || 0) * Number(u.factor) / Number(catalog.unitById[it.unit].factor) * unitCost;
  };
  const recalc = () => {
    if (!withCost) return;
    let base = 0;
    const per = Object.fromEntries(variants.map((v) => [v.id, 0]));
    rows.querySelectorAll(".line-row").forEach((r) => {
      const c = costOf(r);
      r.querySelector("[data-c]").textContent = money(c);
      const v = r.querySelector("[data-v]")?.value;
      if (v && v in per) per[v] += c; else base += c;
    });
    el.querySelector("[data-total]").textContent = sizes
      ? variants.map((v) => `${v.name} ${money(base + per[v.id])}`).join(" · ") : money(base);
  };

  const addRow = (l = {}) => {
    const row = document.createElement("div");
    row.className = "line-row";
    row.style.gridTemplateColumns = cols;
    row.innerHTML = `<select data-i data-search>${itemOptions()}</select>
      <input type="number" step="0.001" min="0" data-q value="${esc(l.quantity ?? "")}" placeholder="${optionalQty ? "—" : "0"}">
      <select data-u></select>
      ${sizes ? `<select data-v><option value="">All sizes</option>${variants.map((v) => `<option value="${v.id}">${esc(v.name)}</option>`).join("")}</select>` : ""}
      ${withCost ? `<span class="line-total" data-c>0.00</span>` : ""}
      ${editable ? `<button type="button" class="btn btn-sm btn-ghost" title="Remove" data-rm>×</button>` : ""}`;
    const sel = row.querySelector("[data-i]");
    const us = row.querySelector("[data-u]");
    const fill = (keep) => {
      const it = catalog.itemById[sel.value];
      us.innerHTML = it ? unitsFor(it, catalog).map((u) => `<option value="${u.id}" ${u.id === Number(keep || it.unit) ? "selected" : ""}>${esc(u.symbol)}</option>`).join("") : "";
    };
    sel.value = l.stock_item ?? "";
    fill(l.unit);
    if (l.variant && row.querySelector("[data-v]")) row.querySelector("[data-v]").value = l.variant;
    sel.onchange = () => { fill(); recalc(); touch(); };
    us.onchange = () => { recalc(); touch(); };
    if (row.querySelector("[data-v]")) row.querySelector("[data-v]").onchange = () => { recalc(); touch(); };
    row.querySelector("[data-q]").oninput = () => { recalc(); touch(); };
    row.querySelector("[data-rm]")?.addEventListener("click", () => { row.remove(); recalc(); touch(); });
    if (!editable) row.querySelectorAll("select,input").forEach((x) => { x.disabled = true; });
    rows.appendChild(row);
    recalc();
  };

  const usedIds = () => new Set([...rows.querySelectorAll("[data-i]")].map((s) => Number(s.value)).filter(Boolean));
  lines.forEach(addRow);
  if (!lines.length && editable) addRow();
  el.querySelector("[data-add]")?.addEventListener("click", () => { addRow(); touch(); });

  return {
    el,
    extra: el.querySelector("[data-extra]"),
    count: () => usedIds().size,
    isDirty: () => dirty,
    setPreferred(p) {
      pref = p;
      rows.querySelectorAll("[data-i]").forEach((s) => {
        const v = s.value;
        s.innerHTML = itemOptions();
        s.value = v;
        refreshSelect(s);
      });
    },
    /** Add lines for ingredients not listed yet; returns how many were added. */
    addLines(newLines) {
      const have = usedIds();
      const add = newLines.filter((l) => !have.has(Number(l.stock_item)) && catalog.itemById[l.stock_item]);
      // reuse empty rows first
      const empty = [...rows.querySelectorAll(".line-row")].filter((r) => !r.querySelector("[data-i]").value && !r.querySelector("[data-q]").value);
      empty.slice(0, add.length).forEach((r) => r.remove());
      add.forEach(addRow);
      if (add.length) touch();
      return add.length;
    },
    replaceLines(newLines) {
      rows.innerHTML = "";
      newLines.filter((l) => catalog.itemById[l.stock_item]).forEach(addRow);
      if (!rows.children.length && editable) addRow();
      touch();
      recalc();
    },
    read() {
      const out = [];
      const seen = new Set();
      rows.querySelectorAll(".line-row").forEach((r) => {
        const item = Number(r.querySelector("[data-i]").value);
        const q = r.querySelector("[data-q]").value;
        if (!item && !q) return;
        if (!item) throw new Error("Choose the ingredient on every line (or remove the line).");
        const name = catalog.itemById[item]?.name || "an ingredient";
        if (!optionalQty && !(Number(q) > 0)) throw new Error(`Enter the quantity of ${name} for one portion.`);
        const variant = r.querySelector("[data-v]")?.value ? Number(r.querySelector("[data-v]").value) : null;
        const key = `${item}-${variant}`;
        if (optionalQty && seen.has(key)) throw new Error(`${name} is listed twice.`);
        seen.add(key);
        out.push({ stock_item: item, quantity: q === "" ? null : q, unit: Number(r.querySelector("[data-u]").value), variant });
      });
      return out;
    },
  };
}
