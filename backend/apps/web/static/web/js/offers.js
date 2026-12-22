// Offers (WB1): buy X get Y, combos, item / category discounts, bill offers and free delivery.
// They apply by themselves on the POS, QR table orders, the kiosk and the online order site.
import { api, apiAll, boot, confirmBox, esc, modal, money, t as tr, toast } from "./core.js";

const { user, content, branches } = await boot({ roles: ["owner", "manager", "cashier"] });
const ADMIN = ["owner", "manager"].includes(user.role);
const jq = window.jQuery;

const KINDS = {
  buy_get: ["Buy X get Y", "Buy 1 get 1 free, buy 2 get 1, or buy a pizza and get a drink free.", "🎁"],
  combo: ["Combo / meal deal", "A set of items for one fixed price, e.g. burger + fries + drink.", "🍱"],
  item: ["Item or category discount", "Percent or amount off chosen items or whole categories.", "🏷️"],
  bill: ["Bill offer", "Amount or percent off the bill, or free delivery, above a minimum bill.", "🧾"],
};
const CHANNELS = [["pos", "POS / waiter"], ["qr", "QR table order"], ["kiosk", "Kiosk"], ["web", "Online order site"]];
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const [items, categories] = await Promise.all([apiAll("/menu/items/"), apiAll("/menu/categories/")]);
const itemName = Object.fromEntries(items.map((i) => [i.id, i.name]));
const catName = Object.fromEntries(categories.map((c) => [c.id, c.name]));

function when(o) {
  const parts = [];
  if (o.weekdays.length) parts.push(o.weekdays.map((d) => tr(WEEKDAYS[d])).join(", "));
  if (o.start_time) parts.push(`${o.start_time.slice(0, 5)}–${o.end_time.slice(0, 5)}`);
  if (o.starts_on || o.ends_on) parts.push(`${o.starts_on || "…"} → ${o.ends_on || "…"}`);
  return parts.join(" · ") || tr("Any time");
}

function state(o) {
  const today = new Date().toISOString().slice(0, 10);
  if (!o.is_active) return ["off", "Off"];
  if (o.ends_on && o.ends_on < today) return ["off", "Ended"];
  if (o.starts_on && o.starts_on > today) return ["soon", "Starts later"];
  if (o.max_uses && o.used_count >= o.max_uses) return ["off", "Used up"];
  const now = new Date();
  if (o.weekdays.length && !o.weekdays.includes((now.getDay() + 6) % 7)) return ["soon", "Not today"];
  if (o.start_time && o.end_time) {
    const hm = now.toTimeString().slice(0, 5);
    const s = o.start_time.slice(0, 5), e = o.end_time.slice(0, 5);
    const inside = s < e ? hm >= s && hm < e : hm >= s || hm < e;
    if (!inside) return ["soon", hm < s ? "Later today" : "Done for today"];
  }
  return ["on", "Running"];
}

function targets(o) {
  const list = (ids, names) => ids.map((i) => names[i]).filter(Boolean);
  if (o.kind === "combo") return o.combo_items.map((x) => `${x.qty} × ${itemName[x.item] || "?"}`).join(" + ");
  if (o.kind === "bill") return "";
  const buy = [...list(o.buy_items, itemName), ...list(o.buy_categories, catName)].join(", ") || tr("Whole menu");
  if (o.kind === "item") return buy;
  const get = [...list(o.get_items, itemName), ...list(o.get_categories, catName)].join(", ");
  return get ? `${buy} → ${get}` : buy;
}

async function page() {
  content.innerHTML = `
    <div class="toolbar"><p class="muted" style="margin:0;max-width:760px">Offers apply by themselves when the bill qualifies:
      on the POS, QR table orders, the kiosk and the online order site. The best offer wins for each item.</p>
      <div class="spacer"></div>${ADMIN ? `<button class="btn btn-primary" id="new">+ New offer</button>` : ""}</div>
    <div class="offer-grid" id="list"><div class="loading">Loading…</div></div>`;
  if (ADMIN) content.querySelector("#new").onclick = () => pickKind();
  const [rows, stats] = await Promise.all([apiAll("/offers/"), api("/offers/stats/")]);
  const list = content.querySelector("#list");
  if (!rows.length) {
    list.innerHTML = `<div class="empty offer-empty">${esc(tr("No offers yet."))}<br>
      ${ADMIN ? `<button class="btn btn-primary" id="first">+ ${esc(tr("Create your first offer"))}</button>` : ""}</div>`;
    list.querySelector("#first")?.addEventListener("click", () => pickKind());
    return;
  }
  list.innerHTML = rows.map((o, i) => {
    const [cls, label] = state(o);
    const s = stats[o.id] || { uses: 0, given: 0, sales: 0 };
    return `<article class="offer-card ${cls}" data-i="${i}">
      <div class="offer-pic">${o.image ? `<img src="${esc(o.image)}" alt="">` : `<span>${KINDS[o.kind][2]}</span>`}
        ${o.badge ? `<em class="offer-ribbon">${esc(o.badge)}</em>` : ""}</div>
      <div class="offer-body">
        <div class="offer-top"><h3>${esc(o.name)}</h3><span class="offer-state ${cls}">${esc(tr(label))}</span></div>
        <div class="offer-sum">${esc(tr(o.summary))}</div>
        ${targets(o) ? `<div class="muted small">${esc(targets(o))}</div>` : ""}
        <div class="offer-meta">
          <span title="${esc(tr("When"))}">🕒 ${esc(when(o))}</span>
          <span>📍 ${esc(o.channels.length ? o.channels.map((c) => tr(CHANNELS.find((x) => x[0] === c)[1])).join(", ") : tr("Everywhere"))}</span>
          ${o.min_order > 0 ? `<span>${esc(tr("Bill from {0}", money(o.min_order)))}</span>` : ""}
          ${o.featured ? `<span>⭐ ${esc(tr("On the website banner"))}</span>` : ""}
        </div>
        <div class="offer-stats">
          <div><b>${s.uses}${o.max_uses ? ` / ${o.max_uses}` : ""}</b><span>${esc(tr("Times used"))}</span></div>
          <div><b>${money(s.given || 0)}</b><span>${esc(tr("Given"))}</span></div>
          <div><b>${money(s.sales || 0)}</b><span>${esc(tr("Sales"))}</span></div>
        </div>
      </div>
      ${ADMIN ? `<footer><button class="btn btn-sm" data-act="edit">Edit</button>
        <button class="btn btn-sm btn-ghost" data-act="toggle">${o.is_active ? "Turn off" : "Turn on"}</button>
        <span class="spacer"></span><button class="btn btn-sm btn-ghost danger" data-act="del">Delete</button></footer>` : ""}
    </article>`;
  }).join("");
  list.querySelectorAll("[data-act]").forEach((b) => {
    const o = rows[Number(b.closest("[data-i]").dataset.i)];
    b.onclick = async () => {
      if (b.dataset.act === "edit") return editor(o);
      if (b.dataset.act === "toggle") {
        await api(`/offers/${o.id}/`, { method: "PATCH", body: { is_active: !o.is_active } });
        return page();
      }
      if (await confirmBox(tr("Delete the offer \"{0}\"? If bills used it, it is turned off instead.", o.name), { danger: true, ok: "Delete" })) {
        await api(`/offers/${o.id}/`, { method: "DELETE" });
        toast("Offer removed.", "success");
        page();
      }
    };
  });
}

function pickKind() {
  const body = document.createElement("div");
  body.className = "kind-pick";
  body.innerHTML = Object.entries(KINDS).map(([k, [name, hint, emoji]]) => `<button type="button" data-k="${k}">
    <span>${emoji}</span><strong>${esc(tr(name))}</strong><small>${esc(tr(hint))}</small></button>`).join("");
  const dlg = modal({ title: "What kind of offer?", body, actions: [{ label: "Cancel" }] });
  body.querySelectorAll("[data-k]").forEach((b) => { b.onclick = () => { dlg.closeModal(); editor(null, b.dataset.k); }; });
}

// ------------------------------------------------------------------ editor --
const opts = (list, chosen) => list.map(([v, l]) => `<option value="${v}" ${chosen.includes(v) ? "selected" : ""}>${esc(l)}</option>`).join("");
const ITEM_OPTS = items.filter((i) => i.is_active !== false).map((i) => [i.id, i.name]);
const CAT_OPTS = categories.map((c) => [c.id, c.name]);

function editor(o, kind) {
  const v = o || { kind, buy_items: [], buy_categories: [], get_items: [], get_categories: [], buy_qty: 1, get_qty: 1,
    get_percent: 100, repeat: true, combo_items: [], combo_price: "", discount_type: kind === "bill" ? "flat" : "percent",
    value: "", max_discount: "", free_delivery: false, min_order: 0, weekdays: [], branches: [], channels: [],
    max_uses: 0, max_uses_per_customer: 0, new_customers_only: false, show_on_website: true, featured: false,
    is_active: true, name: "", badge: "", description: "", sort_order: 0 };
  kind = v.kind;
  const body = document.createElement("form");
  body.className = "offer-form";
  const pick = (name, list, chosen, ph) => `<select multiple name="${name}" data-ph="${esc(tr(ph))}">${opts(list, chosen)}</select>`;
  body.innerHTML = `
    <div class="kind-chip">${KINDS[kind][2]} ${esc(tr(KINDS[kind][0]))}</div>
    <div class="form-grid">
      <div class="field"><label>Offer name *</label><input name="name" value="${esc(v.name)}" required placeholder="${esc(tr("e.g. Burger Friday"))}"></div>
      <div class="field"><label>Ribbon text</label><input name="badge" maxlength="30" value="${esc(v.badge)}" placeholder="${esc(tr("e.g. Buy 1 Get 1"))}">
        <span class="help">Shown on the menu, the bill and the website</span></div>
      <div class="field full"><label>Description</label><textarea name="description" rows="2">${esc(v.description)}</textarea></div>
    </div>

    ${kind === "buy_get" ? `<h3>The deal</h3><div class="form-grid">
      <div class="field"><label>Guest buys (how many)</label><input type="number" name="buy_qty" min="1" max="20" value="${v.buy_qty}"></div>
      <div class="field"><label>Guest gets (how many)</label><input type="number" name="get_qty" min="1" max="20" value="${v.get_qty}"></div>
      <div class="field"><label>Of these items</label>${pick("buy_items", ITEM_OPTS, v.buy_items, "Any item")}</div>
      <div class="field"><label>Or categories</label>${pick("buy_categories", CAT_OPTS, v.buy_categories, "Any category")}</div>
      <div class="field"><label>Gets these items</label>${pick("get_items", ITEM_OPTS, v.get_items, "The same items")}</div>
      <div class="field"><label>Or categories</label>${pick("get_categories", CAT_OPTS, v.get_categories, "The same items")}</div>
      <div class="field"><label>Discount on what they get (%)</label><input type="number" name="get_percent" min="1" max="100" step="1" value="${Number(v.get_percent)}">
        <span class="help">100 = free. The cheaper items are the ones given.</span></div>
      <div class="field check"><input type="checkbox" id="rep" name="repeat" ${v.repeat ? "checked" : ""}><label for="rep">Repeat (buy 2 get 2…)</label></div>
    </div>` : ""}

    ${kind === "combo" ? `<h3>The combo</h3>
      <div class="combo-lines" id="combo"></div>
      <button type="button" class="btn btn-sm" id="add-line">+ Add item</button>
      <div class="form-grid" style="margin-top:10px">
        <div class="field"><label>Combo price *</label><input type="number" name="combo_price" min="0" step="0.01" value="${esc(v.combo_price ?? "")}"></div>
        <div class="field"><label>Normal price</label><div class="combo-regular" id="regular">—</div></div>
      </div>` : ""}

    ${kind === "item" || kind === "bill" ? `<h3>The discount</h3><div class="form-grid">
      ${kind === "item" ? `<div class="field"><label>On these items</label>${pick("buy_items", ITEM_OPTS, v.buy_items, "Any item")}</div>
        <div class="field"><label>Or categories</label>${pick("buy_categories", CAT_OPTS, v.buy_categories, "Whole menu")}</div>` : ""}
      <div class="field"><label>Type</label><select name="discount_type" data-plain>
        <option value="percent" ${v.discount_type === "percent" ? "selected" : ""}>${esc(tr("Percent %"))}</option>
        <option value="flat" ${v.discount_type === "flat" ? "selected" : ""}>${esc(tr(kind === "item" ? "Amount off each item" : "Amount off the bill"))}</option></select></div>
      <div class="field"><label>Value</label><input type="number" name="value" min="0" step="0.01" value="${esc(v.value)}"></div>
      <div class="field"><label>Most discount (for %)</label><input type="number" name="max_discount" min="0" step="0.01" value="${esc(v.max_discount ?? "")}"></div>
      ${kind === "bill" ? `<div class="field check"><input type="checkbox" id="fd" name="free_delivery" ${v.free_delivery ? "checked" : ""}><label for="fd">Free delivery</label></div>` : ""}
    </div>` : ""}

    <h3>When and where</h3><div class="form-grid">
      <div class="field"><label>Minimum bill</label><input type="number" name="min_order" min="0" step="0.01" value="${esc(v.min_order)}"></div>
      <div class="field"><label>Where it works</label>${pick("channels", CHANNELS.map(([k, l]) => [k, tr(l)]), v.channels, "Everywhere")}</div>
      <div class="field"><label>From date</label><input type="date" name="starts_on" value="${esc(v.starts_on || "")}"></div>
      <div class="field"><label>Until date</label><input type="date" name="ends_on" value="${esc(v.ends_on || "")}"></div>
      <div class="field"><label>From time (happy hour)</label><input type="time" name="start_time" value="${esc((v.start_time || "").slice(0, 5))}"></div>
      <div class="field"><label>Until time</label><input type="time" name="end_time" value="${esc((v.end_time || "").slice(0, 5))}"></div>
      <div class="field full"><label>Days (none = every day)</label><div class="checks">${WEEKDAYS.map((d, i) =>
        `<label><input type="checkbox" name="weekdays" value="${i}" ${v.weekdays.includes(i) ? "checked" : ""}> ${esc(tr(d))}</label>`).join("")}</div></div>
      ${branches.length > 1 && !user.branch ? `<div class="field full"><label>Branches</label>${pick("branches", branches.map((b) => [b.id, b.name]), v.branches, "Every branch")}</div>` : ""}
    </div>

    <h3>Limits</h3><div class="form-grid">
      <div class="field"><label>Total uses (0 = no limit)</label><input type="number" name="max_uses" min="0" value="${v.max_uses}"></div>
      <div class="field"><label>Uses per customer (0 = no limit)</label><input type="number" name="max_uses_per_customer" min="0" value="${v.max_uses_per_customer}">
        <span class="help">Needs the guest's phone number on the bill</span></div>
      <div class="field check"><input type="checkbox" id="nc" name="new_customers_only" ${v.new_customers_only ? "checked" : ""}><label for="nc">New customers only</label></div>
    </div>

    <h3>Website</h3><div class="form-grid">
      <div class="field check"><input type="checkbox" id="sw" name="show_on_website" ${v.show_on_website ? "checked" : ""}><label for="sw">Show on the website's offers page</label></div>
      <div class="field check"><input type="checkbox" id="ft" name="featured" ${v.featured ? "checked" : ""}><label for="ft">Feature it: home-page banner and pop-up</label></div>
      <div class="field"><label>Picture</label><div class="offer-photo">${v.image ? `<img src="${esc(v.image)}" alt="">` : ""}
        <label class="btn btn-sm">${esc(tr("Choose picture"))}<input type="file" name="photo" accept="image/jpeg,image/png,image/webp" hidden></label>
        ${v.image ? `<button type="button" class="btn btn-sm btn-ghost" id="rm-photo">${esc(tr("Remove"))}</button>` : ""}</div></div>
      <div class="field"><label>Order on the list</label><input type="number" name="sort_order" min="0" value="${v.sort_order}"></div>
      <div class="field check"><input type="checkbox" id="ac" name="is_active" ${v.is_active ? "checked" : ""}><label for="ac">Active</label></div>
    </div>`;

  // combo lines
  let combo = (v.combo_items || []).map((x) => ({ ...x }));
  if (kind === "combo" && !combo.length) combo = [{ item: "", qty: 1 }, { item: "", qty: 1 }];
  const drawCombo = () => {
    const box = body.querySelector("#combo");
    if (!box) return;
    box.innerHTML = combo.map((x, i) => `<div class="combo-line" data-i="${i}">
      <input type="number" min="1" max="20" value="${x.qty}" data-q aria-label="Quantity">
      <select data-it><option value="">${esc(tr("Choose an item"))}</option>${opts(ITEM_OPTS, [Number(x.item)])}</select>
      <button type="button" class="btn btn-sm btn-ghost" data-rm aria-label="Remove">×</button></div>`).join("");
    box.querySelectorAll(".combo-line").forEach((row) => {
      const i = Number(row.dataset.i);
      row.querySelector("[data-q]").oninput = (e) => { combo[i].qty = Number(e.target.value) || 1; regular(); };
      row.querySelector("[data-it]").onchange = (e) => { combo[i].item = Number(e.target.value) || ""; regular(); };
      row.querySelector("[data-rm]").onclick = () => { combo.splice(i, 1); drawCombo(); };
    });
    regular();
  };
  const regular = () => {
    const el = body.querySelector("#regular");
    if (!el) return;
    const sum = combo.reduce((s, x) => s + (Number(items.find((i) => i.id === Number(x.item))?.price || 0) * x.qty), 0);
    const price = Number(body.querySelector("[name=combo_price]").value || 0);
    el.innerHTML = sum ? `${money(sum)}${price && price < sum ? ` <span class="plan-save">${esc(tr("saves {0}", money(sum - price)))}</span>` : ""}` : "—";
  };
  drawCombo();
  body.querySelector("#add-line")?.addEventListener("click", () => { combo.push({ item: "", qty: 1 }); drawCombo(); });
  body.querySelector("[name=combo_price]")?.addEventListener("input", regular);

  let photo = null;
  let dropPhoto = false;
  body.querySelector("[name=photo]").onchange = (e) => {
    photo = e.target.files[0] || null;
    const box = body.querySelector(".offer-photo");
    box.querySelector("img")?.remove();
    if (photo) box.insertAdjacentHTML("afterbegin", `<img src="${URL.createObjectURL(photo)}" alt="">`);
  };
  body.querySelector("#rm-photo")?.addEventListener("click", (e) => { dropPhoto = true; body.querySelector(".offer-photo img")?.remove(); e.target.remove(); });

  const dlg = modal({
    title: o ? tr("Edit offer") : tr("New offer"), body, wide: true,
    actions: [{ label: "Cancel" }, { label: "Save", kind: "primary", onClick: async () => {
      const f = (n) => body.querySelector(`[name=${n}]`);
      const many = (n) => (f(n) ? [...f(n).selectedOptions].map((x) => (n === "channels" ? x.value : Number(x.value))) : []);
      const num = (n, d = 0) => (f(n) && f(n).value !== "" ? f(n).value : d);
      const d = {
        kind, name: f("name").value.trim(), badge: f("badge").value.trim(), description: f("description").value.trim(),
        min_order: num("min_order"), channels: many("channels"), branches: many("branches"),
        starts_on: f("starts_on").value || null, ends_on: f("ends_on").value || null,
        start_time: f("start_time").value || null, end_time: f("end_time").value || null,
        weekdays: [...body.querySelectorAll("[name=weekdays]:checked")].map((x) => Number(x.value)),
        max_uses: num("max_uses"), max_uses_per_customer: num("max_uses_per_customer"),
        new_customers_only: f("new_customers_only").checked, show_on_website: f("show_on_website").checked,
        featured: f("featured").checked, sort_order: num("sort_order"), is_active: f("is_active").checked,
      };
      if (!d.name) throw new Error(tr("Offer name is required."));
      if (kind === "buy_get") Object.assign(d, { buy_qty: num("buy_qty", 1), get_qty: num("get_qty", 1),
        buy_items: many("buy_items"), buy_categories: many("buy_categories"), get_items: many("get_items"),
        get_categories: many("get_categories"), get_percent: num("get_percent", 100), repeat: f("repeat").checked });
      if (kind === "combo") Object.assign(d, { combo_items: combo.filter((x) => x.item).map((x) => ({ item: Number(x.item), qty: x.qty })),
        combo_price: num("combo_price", null) });
      if (kind === "item" || kind === "bill") Object.assign(d, { discount_type: f("discount_type").value,
        value: num("value"), max_discount: num("max_discount", null) });
      if (kind === "item") Object.assign(d, { buy_items: many("buy_items"), buy_categories: many("buy_categories") });
      if (kind === "bill") d.free_delivery = f("free_delivery").checked;
      const saved = await api(o ? `/offers/${o.id}/` : "/offers/", { method: o ? "PATCH" : "POST", body: d });
      if (photo) {
        const fd = new FormData();
        fd.append("image", photo);
        await api(`/offers/${saved.id}/photo/`, { method: "POST", body: fd });
      } else if (dropPhoto) {
        await api(`/offers/${saved.id}/photo/`, { method: "DELETE" });
      }
      toast("Offer saved.", "success");
      page();
    } }],
  });
  if (jq?.fn?.select2) {
    body.querySelectorAll("select[multiple]").forEach((sel) => jq(sel).select2({
      width: "100%", dropdownParent: jq(dlg), placeholder: sel.dataset.ph, closeOnSelect: false,
    }));
  }
}

await page();
