// Menu page: items (sizes, add-ons, branch price / sold out), categories, add-on groups.
import {
  api, apiAll, badge, boot, confirmBox, download, esc, formHtml, icon, modal, money, onActions, readForm, showError,
  t as tr, tableHtml, toast,
} from "./core.js";
import { categoryDefaults, loadCatalog, recipeLinesEditor } from "./stockui.js";
import { TAGS, tagIcons } from "./tags.js";

const { user, content, branch } = await boot({ roles: ["owner", "manager"] });
const isOwner = user.role === "owner";
// recipes and default ingredients need the inventory module (owner and manager may edit them)
const hasInventory = (user.modules || []).includes("inventory");

content.innerHTML = `
  <div class="tabs">
    <button class="tab active" data-tab="items">Items</button>
    <button class="tab" data-tab="categories">Categories</button>
    <button class="tab" data-tab="groups">Add-on groups</button>
    ${isOwner ? `<button class="tab" data-tab="arrange">Arrange</button>` : ""}
  </div>
  <div id="pane"></div>`;
const pane = content.querySelector("#pane");
const TABS = { items, categories, groups, arrange };

content.querySelectorAll(".tab").forEach((t) => {
  t.onclick = () => {
    content.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
    TABS[t.dataset.tab]().catch(showError);
  };
});
items().catch(showError);

// ---------------------------------------------------------------- Items --
async function items() {
  const [cats, groupList] = await Promise.all([apiAll("/menu/categories/"), apiAll("/menu/modifier-groups/")]);
  pane.innerHTML = `
    <div class="toolbar">
      <input id="q" placeholder="Search item or code…" style="max-width:240px">
      <select id="cat" style="max-width:200px"><option value="">All categories</option>
        ${cats.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select>
      <div class="avail-counts" id="avail"></div>
      <div class="seg view-seg" id="mview" role="group" aria-label="${esc(tr("Menu view"))}">
        <button type="button" data-view="cards" title="${esc(tr("Menu cards"))}">${icon("grid")}</button><button type="button" data-view="table" title="${esc(tr("Table"))}">${icon("list")}</button>
      </div>
      <div class="spacer"></div>
      ${branch ? `<span class="muted small">Sold-out / branch price apply to <strong>${esc(branch.name)}</strong></span>` : ""}
      <button class="btn" id="export">Export ▾</button>
      ${isOwner ? `<button class="btn" id="import">Import</button><button class="btn" id="photos">Photos</button>
        <button class="btn btn-primary" id="new" ${cats.length ? "" : "disabled title='Create a category first'"}>+ New item</button>` : ""}
    </div>
    ${cats.length ? "" : `<p class="notice">Start by creating a category (e.g. Starters, Mains, Drinks).</p>`}
    <div class="card" id="list"></div>`;
  const q = pane.querySelector("#q");
  const cat = pane.querySelector("#cat");
  let timer;
  q.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 300); };
  cat.onchange = load;
  pane.querySelector("#new")?.addEventListener("click", () => editItem(null, cats, groupList, load).catch(showError));
  pane.querySelector("#export").addEventListener("click", () => exportMenu());
  pane.querySelector("#import")?.addEventListener("click", () => importMenu(() => items().catch(showError)));
  pane.querySelector("#photos")?.addEventListener("click", () => bulkPhotos(load));
  let view = localStorage.getItem("rms_menu_view") === "table" ? "table" : "cards";
  let show = "all";   // all | yes | no
  pane.querySelectorAll("#mview [data-view]").forEach((b) => {
    b.onclick = () => { view = b.dataset.view; localStorage.setItem("rms_menu_view", view); load(); };
  });

  async function load() {
    const [all, overrides] = await Promise.all([
      apiAll("/menu/items/", { search: q.value, category: cat.value }),
      branch ? apiAll("/menu/branch-settings/") : [],
    ]);
    const ov = Object.fromEntries(overrides.filter((o) => o.branch === branch?.id).map((o) => [o.item, o]));
    // available = on the menu and not sold out at this branch
    const why = (i) => (!i.is_active ? tr("Taken off the menu") : ov[i.id]?.is_available === false ? tr("Sold out at this branch") : "");
    const isAvail = (i) => !why(i);
    const nYes = all.filter(isAvail).length;
    const availBox = pane.querySelector("#avail");
    availBox.innerHTML = [["all", tr("All"), all.length], ["yes", tr("Available"), nYes], ["no", tr("Not available"), all.length - nYes]]
      .map(([k, label, n]) => `<button type="button" data-show="${k}" class="${show === k ? "active" : ""}">${esc(label)}<b>${n}</b></button>`).join("");
    availBox.querySelectorAll("[data-show]").forEach((b) => { b.onclick = () => { show = b.dataset.show; load(); }; });
    pane.querySelectorAll("#mview [data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    const rows = show === "all" ? all : all.filter((i) => isAvail(i) === (show === "yes"));
    const availHtml = (i) => isAvail(i) ? `<span class="avail yes">${esc(tr("Available"))}</span>`
      : `<span class="avail no">${esc(tr("Not available"))}</span><div class="muted small">${esc(why(i))}</div>`;
    const priceHtml = (i) => {
      const variants = i.variants.filter((v) => v.is_active);
      if (variants.length) return variants.map((v) => `${esc(v.name)} ${money(v.price)}`).join("<br>");
      const o = ov[i.id];
      return o?.price != null ? `<s class="muted">${money(i.price)}</s> ${money(o.price)}` : money(i.price);
    };
    const buttons = (i) => `
        ${branch && i.is_active ? `<button class="btn btn-sm" data-act="toggle">${ov[i.id]?.is_available === false ? "Back on sale" : "Sold out"}</button>
        <button class="btn btn-sm" data-act="price">Branch price</button>` : ""}
        ${isOwner ? `<button class="btn btn-sm" data-act="onoff">${esc(tr(i.is_active ? "Take off menu" : "Put on menu"))}</button>
        <button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-danger" data-act="del">Delete</button>` : ""}`;
    const list = pane.querySelector("#list");
    if (view === "cards") {
      list.innerHTML = rows.length ? `<div class="menu-cards">${rows.map((i, n) => {
        const variants = i.variants.filter((v) => v.is_active);
        const prices = variants.map((v) => Number(v.price));
        return `<article class="menu-card ${isAvail(i) ? "" : "off"}" data-i="${n}">
          <div class="mc-media">${i.image ? `<img src="${esc(i.image)}" alt="" loading="lazy">` : esc(i.name.slice(0, 2).toUpperCase())}
            <span class="mc-state ${isAvail(i) ? "yes" : "no"}">${esc(tr(isAvail(i) ? "Available" : "Not available"))}</span></div>
          <div class="mc-body">
            <div class="mc-name">${esc(i.name)} ${i.code ? `<span class="muted small mono">${esc(i.code)}</span>` : ""} ${tagIcons(i.tags)}</div>
            <div class="muted small">${esc(i.category_name)}</div>
            ${variants.length ? `<div class="mc-sizes">${variants.map((v) => `${esc(v.name)} <b>${money(v.price)}</b>`).join(" · ")}</div>` : ""}
            ${isAvail(i) ? "" : `<div class="mc-why">${esc(why(i))}</div>`}
            <div class="mc-price">${variants.length ? (Math.min(...prices) === Math.max(...prices) ? money(prices[0]) : `${money(Math.min(...prices))} – ${money(Math.max(...prices))}`)
              : (ov[i.id]?.price != null ? `<s class="muted">${money(i.price)}</s> ${money(ov[i.id].price)}` : money(i.price))}</div>
          </div>
          <div class="mc-actions">${buttons(i)}</div>
        </article>`;
      }).join("")}</div>` : `<div class="empty">${esc(tr("No items."))}</div>`;
    } else list.innerHTML = tableHtml([
      { label: "Item", render: (i) => `<span class="item-thumb">${i.image ? `<img src="${esc(i.image)}" alt="" loading="lazy">` : esc(i.name.slice(0, 1).toUpperCase())}</span><strong>${esc(i.name)}</strong> ${i.code ? `<span class="muted small mono">${esc(i.code)}</span>` : ""} ${tagIcons(i.tags)}
          <div class="muted small">${esc(i.category_name)}</div>` },
      { label: "Price", cls: "num", render: priceHtml },
      { label: "VAT", cls: "num", render: (i) => (i.tax_rate != null ? `${Number(i.tax_rate)}%` : `<span class="muted">default</span>`) },
      { label: "Station", render: (i) => esc(i.kitchen_station) },
      { label: "Add-ons", render: (i) => esc(groupList.filter((g) => i.modifier_groups.includes(g.id)).map((g) => g.name).join(", ") || "—") },
      { label: "Status", render: availHtml, sort: (i) => (isAvail(i) ? 0 : 1) },
      { label: "", cls: "actions", render: buttons },
    ], rows, "No items yet.", { search: false });
    onActions(list, rows, {
      toggle: async (i) => {
        const available = ov[i.id]?.is_available === false;
        await api(`/menu/items/${i.id}/branch-setting/`, { method: "POST", body: { is_available: available } });
        toast(available ? `${i.name} is back on sale.` : `${i.name} marked sold out.`, "success");
        load();
      },
      price: (i) => {
        const fields = [{ name: "price", label: `Price at ${branch.name}`, type: "number", step: "0.01", min: 0, nullable: true, full: true,
          help: `Normal price ${money(i.price)}. Leave empty to use it.` }];
        const body = document.createElement("form");
        body.innerHTML = formHtml(fields, { price: ov[i.id]?.price ?? "" });
        modal({
          title: `${i.name} — branch price`, body,
          actions: [{ label: "Cancel" }, { label: "Save", kind: "primary", onClick: async () => {
            await api(`/menu/items/${i.id}/branch-setting/`, { method: "POST", body: { price: readForm(body, fields).price ?? null } });
            toast("Branch price saved.", "success");
            load();
          } }],
        });
      },
      onoff: async (i) => {
        await api(`/menu/items/${i.id}/`, { method: "PATCH", body: { is_active: !i.is_active } });
        toast(tr(i.is_active ? "{0} is off the menu." : "{0} is back on the menu.", i.name), "success");
        load();
      },
      edit: (i) => editItem(i, cats, groupList, load),
      del: async (i) => {
        if (!(await confirmBox(`Delete ${i.name}? Items already ordered can only be deactivated.`, { danger: true, ok: "Delete" }))) return;
        await api(`/menu/items/${i.id}/`, { method: "DELETE" });
        toast("Item deleted.", "success");
        load();
      },
    });
  }
  await load();
}

const SIZE_PRESETS = [["Small", "Medium", "Large"], ["Half", "Full"], ["Regular", "Large"], ["Single", "Double", "Triple"], ["6 inch", "8 inch", "10 inch", "12 inch"]];

async function editItem(item, cats, groupList, done) {
  const fields = [
    { name: "name", label: "Name", required: true },
    { name: "category", label: "Category", type: "select", required: true, options: cats.map((c) => ({ value: c.id, label: c.name })) },
    { name: "price", label: "Price", type: "number", step: "0.01", min: 0, required: true, help: "Used when the item has no sizes" },
    { name: "code", label: "Code / SKU" },
    { name: "tax_rate", label: "VAT %", type: "number", step: "0.01", min: 0, nullable: true, help: "Empty = restaurant default" },
    { name: "kitchen_station", label: "Kitchen station", help: "Where the ticket prints: kitchen, bar, grill…" },
    { name: "preparation_minutes", label: "Preparation (minutes)", type: "number", min: 0 },
    { name: "sort_order", label: "Sort order", type: "number", min: 0 },
    { name: "description", label: "Description", type: "textarea", rows: 2 },
    { name: "modifier_groups", label: "Add-on groups", type: "checkboxes", numeric: true, options: groupList.map((g) => ({ value: g.id, label: g.name })) },
    { name: "tags", label: "Dietary & allergen tags", type: "checkboxes", options: TAGS.map(([k, icon, label]) => ({ value: k, label: `${icon} ${tr(label)}` })),
      help: "Shown to guests on the QR menu, online shop and kiosk" },
    { name: "is_active", label: "On the menu", type: "checkbox" },
  ];
  const values = item || { kitchen_station: "kitchen", is_active: true, preparation_minutes: 0, sort_order: 0, category: cats[0]?.id };
  const body = document.createElement("form");
  body.innerHTML = `
    <div class="photo-pick">
      <div class="photo-box" id="photo-box"></div>
      <div>
        <strong>${esc(tr("Photo"))}</strong>
        <p class="muted small" style="margin:2px 0 8px">${esc(tr("Shown on the POS, QR menu and online shop. JPG, PNG or WebP, at most 2 MB."))}</p>
        <label class="btn btn-sm" for="photo-file">${esc(tr("Choose photo"))}</label>
        <input type="file" id="photo-file" accept="image/jpeg,image/png,image/webp" hidden>
        <button type="button" class="btn btn-sm btn-danger" id="photo-del">${esc(tr("Remove photo"))}</button>
      </div>
    </div>
    ${formHtml(fields, values)}
    <fieldset><legend>Sizes / variants (optional)</legend>
      <p class="muted small" style="margin:0 0 8px">${esc(tr("Add as many sizes as you need (e.g. Small, Medium, Large, Family). Staff pick one on the POS and its price is used."))}</p>
      <div class="inline-rows" id="variants"></div>
      <div class="size-presets">
        <button type="button" class="btn btn-sm" id="add-variant">+ Add size</button>
        <span class="muted small">${esc(tr("Quick fill:"))}</span>
        ${SIZE_PRESETS.map((p, n) => `<button type="button" class="btn btn-sm btn-ghost" data-preset="${n}">${esc(p.map((x) => tr(x)).join(" / "))}</button>`).join("")}
      </div>
    </fieldset>`;
  // ---- photo: uploaded after the item is saved
  let photoFile = null;
  let photoRemoved = false;
  const pbox = body.querySelector("#photo-box");
  const showPhoto = (src) => {
    pbox.innerHTML = src ? `<img src="${esc(src)}" alt="">` : `<span>${esc(tr("No photo"))}</span>`;
    body.querySelector("#photo-del").hidden = !src;
  };
  showPhoto(item?.image || "");
  body.querySelector("#photo-file").onchange = (e) => {
    const f = e.target.files[0];
    if (!f) return;
    if (f.size > 2 * 1024 * 1024) { toast(tr("The photo is bigger than 2 MB."), "error"); e.target.value = ""; return; }
    photoFile = f;
    photoRemoved = false;
    showPhoto(URL.createObjectURL(f));
  };
  body.querySelector("#photo-del").onclick = () => { photoFile = null; photoRemoved = true; body.querySelector("#photo-file").value = ""; showPhoto(""); };
  aiDescribe(body, item);
  const vbox = body.querySelector("#variants");
  const addRow = (v = {}) => {
    const row = document.createElement("div");
    row.className = "inline-row";
    row.dataset.id = v.id || "";
    row.innerHTML = `<input placeholder="Name, e.g. Large" value="${esc(v.name || "")}" data-k="name">
      <input type="number" step="0.01" min="0" placeholder="Price" value="${esc(v.price || "")}" data-k="price">
      <button type="button" class="btn btn-sm btn-danger" title="Remove">×</button>`;
    row.querySelector("button").onclick = () => row.remove();
    vbox.appendChild(row);
  };
  (item?.variants || []).filter((v) => v.is_active).forEach(addRow);
  body.querySelector("#add-variant").onclick = () => { addRow(); vbox.lastElementChild.querySelector("input").focus(); };
  body.querySelectorAll("[data-preset]").forEach((b) => {
    b.onclick = () => {
      const have = new Set([...vbox.querySelectorAll('[data-k="name"]')].map((x) => x.value.trim().toLowerCase()));
      // drop empty rows, then add the sizes not listed yet
      vbox.querySelectorAll(".inline-row").forEach((r) => { if (!r.querySelector('[data-k="name"]').value.trim()) r.remove(); });
      SIZE_PRESETS[Number(b.dataset.preset)].map((x) => tr(x)).filter((n) => !have.has(n.toLowerCase())).forEach((name) => addRow({ name }));
      vbox.querySelector('[data-k="price"]:placeholder-shown')?.focus();
    };
  });

  // ---- recipe: starts from the category's default ingredients; changes with the category
  let recipe = null;
  if (hasInventory) {
    const catSel = body.querySelector('[name="category"]');
    const catName = () => cats.find((c) => String(c.id) === String(catSel.value))?.name || "Category";
    const [catalog, existing, defaults] = await Promise.all([
      loadCatalog(),
      item ? apiAll("/inventory/recipes/", { menu_item: item.id }) : [],
      categoryDefaults(catSel.value),
    ]);
    const sizes = (item?.variants || []).map((v) => ({ id: v.id, name: v.is_active ? v.name : `${v.name} (removed)` }));
    recipe = recipeLinesEditor({
      catalog, variants: sizes,
      lines: item ? existing : defaults,
      preferred: defaults.length ? { label: `${catName()} ingredients`, ids: defaults.map((d) => d.stock_item) } : null,
    });
    const fs = document.createElement("fieldset");
    fs.innerHTML = `<legend>Recipe — ingredients for one portion</legend>
      <p class="muted small" style="margin:0 0 8px" data-hint></p>`;
    fs.appendChild(recipe.el);
    body.appendChild(fs);
    let current = defaults;
    const hint = fs.querySelector("[data-hint]");
    const setHint = () => {
      hint.innerHTML = catalog.items.length
        ? (current.length
          ? `<strong>${esc(catName())}</strong> has ${current.length} default ingredient(s); they are listed first.${item ? "" : " Fill in the quantities."}`
          : `<strong>${esc(catName())}</strong> has no default ingredients yet (Categories tab → Ingredients). Taken out of stock when this item is sold.`)
          + (sizes.length || item ? "" : " Ingredients for one size only can be added after saving, under Items & recipes.")
        : `No stock items yet: add them under <a href="/app/stock/items/">Items & recipes</a> first, or leave this empty.`;
    };
    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "btn btn-sm";
    addBtn.onclick = () => { const n = recipe.addLines(current); toast(n ? `${n} ingredient(s) added.` : "All of them are already listed."); };
    recipe.extra.appendChild(addBtn);
    const showBtn = () => { addBtn.hidden = !current.length; addBtn.textContent = `+ ${catName()} ingredients`; };
    catSel.onchange = async () => {
      try {
        current = await categoryDefaults(catSel.value);
        recipe.setPreferred(current.length ? { label: `${catName()} ingredients`, ids: current.map((d) => d.stock_item) } : null);
        // a new dish that has not been touched follows the category; otherwise only suggest
        if (!item && (!recipe.isDirty() || recipe.count() === 0)) recipe.replaceLines(current);
        setHint();
        showBtn();
      } catch (e) { showError(e); }
    };
    setHint();
    showBtn();
  }
  let saved = item;
  modal({
    title: item ? `Edit ${item.name}` : "New item", body, wide: true,
    actions: [{ label: "Cancel" }, { label: "Save", kind: "primary", onClick: async () => {
      const d = readForm(body, fields);
      d.category = Number(d.category);
      d.variants = [...vbox.querySelectorAll(".inline-row")]
        .map((r, i) => ({ id: r.dataset.id ? Number(r.dataset.id) : undefined, name: r.querySelector('[data-k="name"]').value.trim(),
          price: r.querySelector('[data-k="price"]').value, sort_order: i, is_active: true }))
        .filter((v) => v.name);
      if (d.variants.some((v) => v.price === "")) throw new Error("Every size needs a price.");
      const lines = recipe ? recipe.read() : null;   // check the recipe before saving anything
      // after a failed recipe save, "saved" keeps the new item so a retry updates it instead of adding another
      saved = await api(saved ? `/menu/items/${saved.id}/` : "/menu/items/", { method: saved ? "PATCH" : "POST", body: d });
      if (photoFile) {
        const fd = new FormData();
        fd.append("image", photoFile);
        saved = await api(`/menu/items/${saved.id}/photo/`, { method: "POST", body: fd });
        photoFile = null;
      } else if (photoRemoved && saved.image) {
        saved = await api(`/menu/items/${saved.id}/photo/`, { method: "DELETE" });
      }
      if (recipe && (!item || recipe.isDirty())) {
        await api("/inventory/recipes/set/", { method: "POST", body: { menu_item: saved.id, lines } });
      }
      toast(lines?.length ? `Item saved with ${lines.length} ingredient(s).` : "Item saved.", "success");
      done();
    } }],
  });
}

// ----------------------------------------------------------- Categories --
async function categories() {
  pane.innerHTML = `<div class="toolbar"><div class="spacer"></div>
    ${isOwner ? `<button class="btn btn-primary" id="new">+ New category</button>` : ""}</div><div class="card" id="list"></div>`;
  const fields = [
    { name: "name", label: "Name", required: true },
    { name: "sort_order", label: "Sort order", type: "number", min: 0 },
    { name: "description", label: "Description", type: "textarea", rows: 2 },
    { name: "is_active", label: "Shown on the menu", type: "checkbox" },
  ];
  const edit = (c) => {
    const body = document.createElement("form");
    body.innerHTML = formHtml(fields, c || { is_active: true, sort_order: 0 });
    modal({
      title: c ? `Edit ${c.name}` : "New category", body,
      actions: [{ label: "Cancel" }, { label: "Save", kind: "primary", onClick: async () => {
        await api(c ? `/menu/categories/${c.id}/` : "/menu/categories/", { method: c ? "PATCH" : "POST", body: readForm(body, fields) });
        toast("Category saved.", "success");
        load();
      } }],
    });
  };
  pane.querySelector("#new")?.addEventListener("click", () => edit(null));
  async function load() {
    const [rows, defaults] = await Promise.all([
      apiAll("/menu/categories/"),
      hasInventory ? api("/inventory/category-ingredients/") : [],
    ]);
    const byCat = {};
    defaults.forEach((d) => { (byCat[d.category] ||= []).push(d); });
    const list = pane.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Category", render: (c) => `<strong>${esc(c.name)}</strong><div class="muted small">${esc(c.description)}</div>` },
      { label: "Items", cls: "num", render: (c) => c.item_count },
      ...(hasInventory ? [{ label: "Default ingredients", sort: (c) => (byCat[c.id] || []).length, render: (c) => {
        const list2 = byCat[c.id] || [];
        if (!list2.length) return `<span class="muted">none</span>`;
        const names = list2.map((d) => esc(d.stock_item_name));
        return `${names.slice(0, 4).join(", ")}${names.length > 4 ? ` <span class="muted">+${names.length - 4} more</span>` : ""}`;
      } }] : []),
      { label: "Order", cls: "num", render: (c) => c.sort_order },
      { label: "Status", render: (c) => (c.is_active ? badge("active", "Shown") : badge("inactive", "Hidden")) },
      { label: "", cls: "actions", render: () => `${hasInventory ? `<button class="btn btn-sm" data-act="ingredients">Ingredients</button>` : ""}
        ${isOwner ? `<button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-danger" data-act="del">Delete</button>` : ""}` },
    ], rows, "No categories yet.");
    onActions(list, rows, {
      edit,
      ingredients: (c) => editDefaults(c, byCat[c.id] || [], load),
      del: async (c) => {
        if (!(await confirmBox(`Delete category ${c.name}?`, { danger: true, ok: "Delete" }))) return;
        await api(`/menu/categories/${c.id}/`, { method: "DELETE" });
        load();
      },
    });
  }
  await load();
}

/** Default ingredients of a category: new dishes in it start their recipe with these. */
async function editDefaults(cat, current, done) {
  const catalog = await loadCatalog();
  if (!catalog.items.length) throw new Error("Add stock items first (Inventory → Items & recipes).");
  const editor = recipeLinesEditor({
    catalog, withCost: false, optionalQty: true,
    lines: current.map((d) => ({ stock_item: d.stock_item, quantity: d.quantity ?? "", unit: d.unit })),
  });
  const body = document.createElement("div");
  body.innerHTML = `<p class="muted" style="margin-top:0">When you create a dish in <strong>${esc(cat.name)}</strong>, its recipe starts with
    these ingredients, and they are listed first when choosing ingredients. A quantity here is only a suggestion
    (per portion); leave it empty to fill it in for each dish.</p>`;
  body.appendChild(editor.el);
  modal({
    title: `${cat.name} — default ingredients`, body, wide: true,
    actions: [{ label: "Cancel" }, { label: "Save", kind: "primary", onClick: async () => {
      const lines = editor.read().map(({ stock_item, quantity, unit }) => ({ stock_item, quantity, unit }));
      await api("/inventory/category-ingredients/set/", { method: "POST", body: { category: cat.id, lines } });
      toast(`${cat.name}: ${lines.length} default ingredient(s) saved.`, "success");
      done();
    } }],
  });
}

// ------------------------------------------------------- Add-on groups --
async function groups() {
  pane.innerHTML = `<div class="toolbar"><span class="muted">Add-ons such as extra cheese or spice level. Link them to items in the item form.</span>
    <div class="spacer"></div>${isOwner ? `<button class="btn btn-primary" id="new">+ New group</button>` : ""}</div><div class="card" id="list"></div>`;
  const fields = [
    { name: "name", label: "Group name", required: true, full: true },
    { name: "min_select", label: "Must choose at least", type: "number", min: 0, help: "0 = optional" },
    { name: "max_select", label: "Can choose at most", type: "number", min: 0, help: "0 = no limit" },
    { name: "is_active", label: "Active", type: "checkbox" },
  ];
  const edit = (g) => {
    const body = document.createElement("form");
    body.innerHTML = `${formHtml(fields, g || { min_select: 0, max_select: 0, is_active: true })}
      <fieldset><legend>Options</legend><div class="inline-rows" id="mods"></div>
      <button type="button" class="btn btn-sm" id="add" style="margin-top:8px">+ Add option</button></fieldset>`;
    const box = body.querySelector("#mods");
    const addRow = (m = {}) => {
      const row = document.createElement("div");
      row.className = "inline-row";
      row.dataset.id = m.id || "";
      row.innerHTML = `<input placeholder="e.g. Extra cheese" value="${esc(m.name || "")}" data-k="name">
        <input type="number" step="0.01" min="0" placeholder="Price" value="${esc(m.price ?? "0")}" data-k="price">
        <button type="button" class="btn btn-sm btn-danger">×</button>`;
      row.querySelector("button").onclick = () => row.remove();
      box.appendChild(row);
    };
    (g?.modifiers || [{}]).forEach(addRow);
    body.querySelector("#add").onclick = () => addRow();
    modal({
      title: g ? `Edit ${g.name}` : "New add-on group", body,
      actions: [{ label: "Cancel" }, { label: "Save", kind: "primary", onClick: async () => {
        const d = readForm(body, fields);
        d.modifiers = [...box.querySelectorAll(".inline-row")]
          .map((r, i) => ({ id: r.dataset.id ? Number(r.dataset.id) : undefined, name: r.querySelector('[data-k="name"]').value.trim(),
            price: r.querySelector('[data-k="price"]').value || "0", sort_order: i, is_active: true }))
          .filter((m) => m.name);
        await api(g ? `/menu/modifier-groups/${g.id}/` : "/menu/modifier-groups/", { method: g ? "PATCH" : "POST", body: d });
        toast("Add-on group saved.", "success");
        load();
      } }],
    });
  };
  pane.querySelector("#new")?.addEventListener("click", () => edit(null));
  async function load() {
    const rows = await apiAll("/menu/modifier-groups/");
    const list = pane.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Group", render: (g) => `<strong>${esc(g.name)}</strong>` },
      { label: "Rule", render: (g) => `${g.min_select ? `at least ${g.min_select}` : "optional"}${g.max_select ? `, up to ${g.max_select}` : ""}` },
      { label: "Options", render: (g) => esc(g.modifiers.map((m) => `${m.name} (+${money(m.price)})`).join(", ")) },
      { label: "Status", render: (g) => (g.is_active ? badge("active") : badge("inactive")) },
      { label: "", cls: "actions", render: () => (isOwner ? `<button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-danger" data-act="del">Delete</button>` : "") },
    ], rows, "No add-on groups yet.");
    onActions(list, rows, {
      edit,
      del: async (g) => {
        if (!(await confirmBox(`Delete ${g.name}?`, { danger: true, ok: "Delete" }))) return;
        await api(`/menu/modifier-groups/${g.id}/`, { method: "DELETE" });
        load();
      },
    });
  }
  await load();
}

// ------------------------------------------------------- Import / export --
function exportMenu() {
  const body = `<div class="choice-list"><button class="choice" data-f="xlsx">Excel (.xlsx)</button><button class="choice" data-f="csv">CSV</button></div>
    <p class="muted small">${esc(tr("The same columns are read back by Import: edit prices in Excel and import the file again."))}</p>`;
  const dlg = modal({ title: "Export menu", body });
  dlg.querySelectorAll("[data-f]").forEach((b) => {
    b.onclick = () => {
      dlg.closeModal();
      const f = b.dataset.f;
      download("/menu/export/", f === "csv" ? { as: "csv" } : {}, `menu.${f}`).catch(showError);
    };
  });
}

function importMenu(done) {
  const b = document.createElement("div");
  b.innerHTML = `
    <p class="muted small">${esc(tr("Columns: Category, Item, Code, Price, Sizes, Description, Kitchen station, VAT %, Tags, Prep minutes, Active. Rows match existing items by Code, or by category and name; new categories are made."))}</p>
    <p class="small"><a href="#" id="tpl">${esc(tr("Download the current menu as a starting file"))}</a></p>
    <div class="field full"><label for="mf">${esc(tr("Menu file (.xlsx or .csv)"))}</label><input type="file" id="mf" accept=".xlsx,.csv"></div>
    <div id="mi-out" style="margin-top:12px"></div>`;
  b.querySelector("#tpl").onclick = (e) => { e.preventDefault(); download("/menu/export/", {}, "menu.xlsx").catch(showError); };
  const send = async (dry) => {
    const f = b.querySelector("#mf").files[0];
    if (!f) throw new Error(tr("Choose the menu file."));
    const fd = new FormData();
    fd.append("file", f);
    fd.append("dry_run", dry ? "true" : "false");
    let r;
    try { r = await api("/menu/import/", { method: "POST", body: fd }); } catch (e) { if (!e.data?.errors) throw e; r = e.data; }
    const out = b.querySelector("#mi-out");
    if (r.errors?.length) {
      out.innerHTML = `<p class="notice" style="color:var(--danger)">${esc(tr("Fix these rows and upload again. Nothing was saved."))}</p>
        <ul class="small">${r.errors.map((x) => `<li>${x.row ? `${esc(tr("Row"))} ${x.row}: ` : ""}${esc(x.message)}</li>`).join("")}</ul>`;
      return false;
    }
    out.innerHTML = `<p><strong>${esc(tr("{0} new, {1} updated", r.created, r.updated))}</strong>${dry ? ` · <span class="muted">${esc(tr("check, then press Import"))}</span>` : ""}</p>
      <div style="max-height:260px;overflow:auto"><table class="table small">${r.rows.map((x) => `<tr><td>${x.row}</td>
        <td>${badge(x.action === "create" ? "blue" : "active", tr(x.action === "create" ? "new" : "update"))}</td>
        <td>${esc(x.category)}</td><td>${esc(x.name)}</td><td class="num">${money(x.price)}${x.sizes ? ` <span class="muted">+${x.sizes}</span>` : ""}</td></tr>`).join("")}</table></div>`;
    if (!dry) { toast(tr("Menu imported."), "success"); done(); return true; }
    return false;
  };
  modal({
    title: "Import menu", body: b, wide: true,
    actions: [{ label: "Close" }, { label: "Check file", onClick: () => send(true) }, { label: "Import", kind: "primary", onClick: () => send(false) }],
  });
}

function bulkPhotos(done) {
  const b = document.createElement("div");
  b.innerHTML = `<p class="muted small">${esc(tr("Name each photo after the item's code or name, e.g. B12.jpg or chicken-biryani.png. Up to 100 photos, 2 MB each."))}</p>
    <div class="field full"><label for="pf">${esc(tr("Photos"))}</label><input type="file" id="pf" accept="image/*" multiple></div><div id="pf-out"></div>`;
  modal({
    title: "Item photos", body: b,
    actions: [{ label: "Close" }, { label: "Upload", kind: "primary", onClick: async () => {
      const files = [...b.querySelector("#pf").files];
      if (!files.length) throw new Error(tr("Choose the photos."));
      const fd = new FormData();
      files.forEach((f) => fd.append("files", f));
      const r = await api("/menu/photos/", { method: "POST", body: fd });
      b.querySelector("#pf-out").innerHTML = `<p><strong>${esc(tr("{0} photo(s) added", r.matched.length))}</strong></p>
        ${r.skipped.length ? `<ul class="small">${r.skipped.map((x) => `<li>${esc(x.file)}: <span class="muted">${esc(tr(x.reason))}</span></li>`).join("")}</ul>` : ""}`;
      done();
      return false;
    } }],
  });
}

// ------------------------------------------------------------- Arrange --
function sortable(ul) {
  let dragged = null;
  ul.querySelectorAll("li").forEach((li) => {
    li.draggable = true;
    li.addEventListener("dragstart", (e) => { dragged = li; li.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
    li.addEventListener("dragend", () => { li.classList.remove("dragging"); dragged = null; });
    li.addEventListener("dragover", (e) => {
      e.preventDefault();
      if (!dragged || dragged === li) return;
      const r = li.getBoundingClientRect();
      ul.insertBefore(dragged, e.clientY > r.top + r.height / 2 ? li.nextSibling : li);
    });
    // keyboard: move with the arrow buttons
    li.querySelector("[data-up]")?.addEventListener("click", () => { if (li.previousElementSibling) ul.insertBefore(li, li.previousElementSibling); });
    li.querySelector("[data-down]")?.addEventListener("click", () => { if (li.nextElementSibling) ul.insertBefore(li.nextElementSibling, li); });
  });
  return () => [...ul.querySelectorAll("li")].map((li) => Number(li.dataset.id));
}

const sortRow = (id, label, extra = "") => `<li data-id="${id}"><span class="drag-handle" aria-hidden="true">⠿</span>
  <span class="sort-name">${label}</span>${extra}<span class="spacer"></span>
  <button type="button" class="btn btn-sm" data-up title="${esc(tr("Move up"))}">↑</button><button type="button" class="btn btn-sm" data-down title="${esc(tr("Move down"))}">↓</button></li>`;

async function arrange() {
  const cats = await apiAll("/menu/categories/");
  pane.innerHTML = `<p class="muted">${esc(tr("Drag rows (or use the arrows) to set the order guests and staff see. Choose a category to arrange its items."))}</p>
    <div class="grid grid-2">
      <div class="card card-body"><div class="row" style="justify-content:space-between"><h3>${esc(tr("Categories"))}</h3>
        <button class="btn btn-sm btn-primary" id="save-cats">${esc(tr("Save order"))}</button></div>
        <ul class="sort-list" id="cats">${cats.map((c) => sortRow(c.id, esc(c.name), ` <a href="#" class="small" data-items="${c.id}">${esc(tr("Items"))} (${c.item_count})</a>`)).join("")}</ul></div>
      <div class="card card-body" id="items-box"><p class="muted">${esc(tr("Choose a category to arrange its items."))}</p></div>
    </div>`;
  const catOrder = sortable(pane.querySelector("#cats"));
  pane.querySelector("#save-cats").onclick = () => api("/menu/reorder/", { method: "POST", body: { categories: catOrder() } })
    .then(() => toast(tr("Order saved."), "success")).catch(showError);
  pane.querySelectorAll("[data-items]").forEach((a) => {
    a.onclick = async (e) => {
      e.preventDefault();
      const cid = Number(a.dataset.items);
      const list = await apiAll("/menu/items/", { category: cid, ordering: "sort_order" }).catch(showError);
      if (!list) return;
      list.sort((x, y) => x.sort_order - y.sort_order || x.name.localeCompare(y.name));
      const box = pane.querySelector("#items-box");
      box.innerHTML = `<div class="row" style="justify-content:space-between"><h3>${esc(cats.find((c) => c.id === cid)?.name || "")}</h3>
        <button class="btn btn-sm btn-primary" id="save-items">${esc(tr("Save order"))}</button></div>
        ${list.length ? `<ul class="sort-list" id="its">${list.map((i) => sortRow(i.id, `${esc(i.name)} ${tagIcons(i.tags)}`,
          ` <span class="muted small">${money(i.price)}</span>`)).join("")}</ul>` : `<p class="muted">${esc(tr("No items yet."))}</p>`}`;
      if (!list.length) return;
      const order = sortable(box.querySelector("#its"));
      box.querySelector("#save-items").onclick = () => api("/menu/reorder/", { method: "POST", body: { category: cid, items: order() } })
        .then(() => toast(tr("Order saved."), "success")).catch(showError);
    };
  });
}

// Optional AI helper (TB6): suggest a description in English or Bangla (the owner edits it before saving).
let aiOn;
async function aiDescribe(form, item) {
  aiOn ??= api("/ai/status/").then((r) => r.enabled).catch(() => false);
  if (!item || !(await aiOn)) return;
  const area = form.querySelector('[name="description"]');
  if (!area) return;
  const bar = document.createElement("div");
  bar.className = "row ai-bar";
  bar.innerHTML = `<button type="button" class="btn btn-sm" data-l="en">✨ ${esc(tr("Write in English"))}</button>
    <button type="button" class="btn btn-sm" data-l="bn">✨ ${esc(tr("Write in Bangla"))}</button>`;
  area.closest(".field").appendChild(bar);
  bar.querySelectorAll("[data-l]").forEach((b) => {
    b.onclick = async () => {
      b.disabled = true;
      try {
        const r = await api("/ai/menu-description/", { method: "POST", body: { item: item.id, language: b.dataset.l, notes: area.value.slice(0, 300) } });
        area.value = r.text;
      } catch (e) { showError(e); } finally { b.disabled = false; }
    };
  });
}
