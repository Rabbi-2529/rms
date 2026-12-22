// Guests at a table: menu, order from the phone, follow the order, call a waiter. No sign-in.
// The link comes from the table's QR code: /app/t/<token>/
import { languageSelect, t } from "./i18n.js";
import { tagIcons } from "./tags.js";

const token = location.pathname.split("/").filter(Boolean).pop();
const API = `/api/public/table/${encodeURIComponent(token)}`;
const KEY = `rms_guest_${token}`;
const $ = (s, root = document) => root.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const state = { info: null, cart: [], mine: { orders: [], open_calls: [] }, cat: null };
let currency = "";
const money = (v) => `${currency}${Number(v || 0).toFixed(2)}`;

languageSelect($("#lang-select"));

// ---------------------------------------------------------------- API --
async function call(path, opts = {}) {
  const res = await fetch(API + path, {
    method: opts.method || "GET",
    headers: opts.body ? { "Content-Type": "application/json" } : {},
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = data.detail || data.non_field_errors?.[0] || (Array.isArray(data) ? data[0] : null)
      || (data.items ? (typeof data.items === "string" ? data.items : Array.isArray(data.items) ? data.items[0] : t("Some items could not be ordered.")) : null)
      || t("Something went wrong. Please ask the staff.");
    throw new Error(t(String(msg)));
  }
  return data;
}

function toast(text, kind = "") {
  const box = document.getElementById("toasts");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = text;
  box.append(el);
  setTimeout(() => el.remove(), 4000);
}

// the refs of orders sent from this phone (kept 12 hours)
function myRefs() {
  try {
    const keep = Date.now() - 12 * 3600e3;
    return (JSON.parse(localStorage.getItem(KEY) || "[]")).filter((x) => x.at > keep);
  } catch { return []; }
}
function addRef(ref) { localStorage.setItem(KEY, JSON.stringify([...myRefs(), { ref, at: Date.now() }])); }

// -------------------------------------------------------------- render --
function allItems() { return (state.info?.menu || []).flatMap((c) => c.items); }

function render() {
  const info = state.info;
  $("#g-restaurant").textContent = info.restaurant.name;
  $("#g-table").textContent = `${t("Table")} ${info.table.name}${info.table.area ? ` · ${info.table.area}` : ""} · ${info.branch.name}`;
  document.title = `${info.restaurant.name} · ${t("Menu")}`;
  const canOrder = info.mode === "order";
  if (info.mode === "off" || !info.menu.length) {
    $("#g-cats").innerHTML = "";
    $("#g-main").innerHTML = `<div class="g-empty"><div class="g-big">🍽️</div><p>${esc(t(info.mode === "off"
      ? "Ordering from the table is not available here. Please ask the staff." : "The menu is not available right now."))}</p></div>`;
  } else {
    $("#g-cats").innerHTML = info.menu.map((c) => `<a href="#cat-${c.id}" data-cat="${c.id}">${esc(c.name)}</a>`).join("");
    $("#g-main").innerHTML = info.menu.map((c) => `
      <section class="g-cat" id="cat-${c.id}"><h2>${esc(c.name)}</h2>
        ${c.items.map((i) => `
          <article class="g-item">
            ${i.image ? `<img src="${esc(i.image)}" alt="" loading="lazy">` : ""}
            <div class="g-item-body">
              <h3>${esc(i.name)} ${tagIcons(i.tags)}</h3>
              ${i.description ? `<p>${esc(i.description)}</p>` : ""}
              <div class="g-item-foot"><strong>${i.variants.length ? `${esc(t("from"))} ${money(Math.min(...i.variants.map((v) => Number(v.price))))}` : money(i.price)}</strong>
                ${canOrder ? `<button type="button" class="g-add" data-item="${i.id}">${esc(t("Add"))}</button>` : ""}</div>
            </div>
          </article>`).join("")}
      </section>`).join("");
  }
  $("#g-actions").hidden = !info.waiter_calls;
  // highlight the category being read
  const chips = [...document.querySelectorAll("#g-cats a")];
  const seen = new IntersectionObserver((entries) => {
    const top = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
    if (!top) return;
    chips.forEach((c) => c.classList.toggle("on", c.getAttribute("href") === `#${top.target.id}`));
    chips.find((c) => c.classList.contains("on"))?.scrollIntoView({ block: "nearest", inline: "center" });
  }, { rootMargin: "-120px 0px -60% 0px" });
  document.querySelectorAll(".g-cat").forEach((sec) => seen.observe(sec));
  renderCartBar();
  renderMine();
}

function cartTotal() { return state.cart.reduce((s, l) => s + l.unit * l.quantity, 0); }

function renderCartBar() {
  const bar = $("#g-cartbar");
  const n = state.cart.reduce((s, l) => s + l.quantity, 0);
  bar.hidden = !n;
  bar.innerHTML = `<span class="g-count">${n}</span><span>${esc(t("View my order"))}</span><strong>${money(cartTotal())}</strong>`;
}

const STATUS = {
  pending: ["⏳", "Waiting for the staff to confirm"],
  accepted: ["👨‍🍳", "Sent to the kitchen"],
  rejected: ["⚠️", "Not accepted"],
};
const LINE_STATE = { received: "Received", cooking: "Cooking", ready: "Ready", served: "Served", cancelled: "Cancelled" };

function renderMine() {
  const box = $("#g-mine");
  const { orders, open_calls: calls } = state.mine;
  box.hidden = !orders.length && !calls.length;
  box.innerHTML = `<h2>${esc(t("My orders"))}</h2>
    ${calls.map((k) => `<div class="g-callnote">${k === "bill" ? "🧾" : "🙋"} ${esc(t(k === "bill" ? "The bill is on its way." : "A waiter is coming."))}</div>`).join("")}
    ${orders.slice().reverse().map((o) => `
      <div class="g-mycard ${o.status}">
        <div class="g-mystatus">${STATUS[o.status][0]} ${esc(t(STATUS[o.status][1]))}${o.reason ? ` — ${esc(o.reason)}` : ""}</div>
        <ul>${o.lines.map((l) => `<li><span>${l.quantity} × ${esc(l.name)}${l.extras.length ? ` <small>+ ${esc(l.extras.join(", "))}</small>` : ""}</span>
          ${l.state ? `<em class="g-state ${l.state}">${esc(t(LINE_STATE[l.state] || l.state))}</em>` : ""}</li>`).join("")}</ul>
      </div>`).join("")}`;
  document.querySelectorAll(".g-call").forEach((b) => { b.classList.toggle("on", calls.includes(b.dataset.call)); });
}

// --------------------------------------------------------------- sheet --
function openSheet(html, wire) {
  const sheet = $("#g-sheet");
  sheet.innerHTML = `<button type="button" class="g-close" aria-label="Close">×</button>${html}`;
  sheet.hidden = false;
  $("#g-back").hidden = false;
  document.body.classList.add("g-locked");
  $(".g-close", sheet).onclick = closeSheet;
  wire(sheet);
}
function closeSheet() {
  $("#g-sheet").hidden = true;
  $("#g-back").hidden = true;
  document.body.classList.remove("g-locked");
}
$("#g-back").onclick = closeSheet;

function itemSheet(item) {
  let variant = item.variants[0] || null;
  let qty = 1;
  const picked = new Set();
  const unit = () => Number(variant ? variant.price : item.price)
    + item.modifier_groups.flatMap((g) => g.modifiers).filter((m) => picked.has(m.id)).reduce((s, m) => s + Number(m.price), 0);
  openSheet(`
    ${item.image ? `<img class="g-hero" src="${esc(item.image)}" alt="">` : ""}
    <h2>${esc(item.name)} ${tagIcons(item.tags)}</h2>${item.description ? `<p class="muted">${esc(item.description)}</p>` : ""}
    ${item.variants.length ? `<fieldset class="g-group"><legend>${esc(t("Size"))}</legend>
      ${item.variants.map((v, i) => `<label class="g-opt"><input type="radio" name="variant" value="${v.id}" ${i === 0 ? "checked" : ""}>
        <span>${esc(v.name)}</span><b>${money(v.price)}</b></label>`).join("")}</fieldset>` : ""}
    ${item.modifier_groups.map((g) => `<fieldset class="g-group" data-group="${g.id}"><legend>${esc(g.name)}
        <small>${g.min_select ? esc(t("Choose at least {0}", g.min_select)) : esc(t("Optional"))}${g.max_select ? ` · ${esc(t("up to {0}", g.max_select))}` : ""}</small></legend>
      ${g.modifiers.map((m) => `<label class="g-opt"><input type="checkbox" value="${m.id}"><span>${esc(m.name)}</span>
        <b>${Number(m.price) ? `+${money(m.price)}` : ""}</b></label>`).join("")}</fieldset>`).join("")}
    <div class="field"><label for="g-notes">${esc(t("Note for the kitchen"))}</label><input id="g-notes" maxlength="200" placeholder="${esc(t("e.g. less spicy, no onion"))}"></div>
    <div class="g-sheet-foot">
      <div class="g-qty"><button type="button" data-q="-1" aria-label="Less">−</button><span id="g-q">1</span><button type="button" data-q="1" aria-label="More">+</button></div>
      <button type="button" class="btn btn-primary g-wide" id="g-addline"></button>
    </div>`, (sheet) => {
    const refresh = () => { $("#g-addline", sheet).textContent = `${t("Add to order")} · ${money(unit() * qty)}`; $("#g-q", sheet).textContent = qty; };
    sheet.querySelectorAll("[name=variant]").forEach((r) => { r.onchange = () => { variant = item.variants.find((v) => String(v.id) === r.value); refresh(); }; });
    sheet.querySelectorAll("[data-group]").forEach((fs) => {
      const g = item.modifier_groups.find((x) => String(x.id) === fs.dataset.group);
      fs.querySelectorAll("input").forEach((c) => {
        c.onchange = () => {
          const id = Number(c.value);
          if (c.checked) {
            const inGroup = g.modifiers.filter((m) => picked.has(m.id)).length;
            if (g.max_select && inGroup >= g.max_select) { c.checked = false; return toast(t("Choose at most {0} from '{1}'.", g.max_select, g.name), "error"); }
            picked.add(id);
          } else picked.delete(id);
          refresh();
        };
      });
    });
    sheet.querySelectorAll("[data-q]").forEach((b) => { b.onclick = () => { qty = Math.min(20, Math.max(1, qty + Number(b.dataset.q))); refresh(); }; });
    $("#g-addline", sheet).onclick = () => {
      for (const g of item.modifier_groups) {
        const n = g.modifiers.filter((m) => picked.has(m.id)).length;
        if (n < g.min_select) return toast(t("Choose at least {0} from '{1}'.", g.min_select, g.name), "error");
      }
      const mods = item.modifier_groups.flatMap((g) => g.modifiers).filter((m) => picked.has(m.id));
      state.cart.push({ item, variant, modifiers: mods, quantity: qty, notes: $("#g-notes", sheet).value.trim(), unit: unit() });
      closeSheet();
      renderCartBar();
      toast(t("Added: {0}", item.name), "success");
    };
    refresh();
  });
}

function cartSheet() {
  const draw = (sheet) => {
    $("#g-lines", sheet).innerHTML = state.cart.map((l, i) => `
      <li><div><strong>${esc(l.item.name)}${l.variant ? ` (${esc(l.variant.name)})` : ""}</strong>
        ${l.modifiers.length ? `<small>+ ${esc(l.modifiers.map((m) => m.name).join(", "))}</small>` : ""}
        ${l.notes ? `<small>“${esc(l.notes)}”</small>` : ""}</div>
        <div class="g-qty sm"><button type="button" data-i="${i}" data-d="-1" aria-label="Less">−</button><span>${l.quantity}</span><button type="button" data-i="${i}" data-d="1" aria-label="More">+</button></div>
        <b>${money(l.unit * l.quantity)}</b></li>`).join("");
    $("#g-total", sheet).textContent = money(cartTotal());
    sheet.querySelectorAll("[data-d]").forEach((b) => {
      b.onclick = () => {
        const l = state.cart[Number(b.dataset.i)];
        l.quantity += Number(b.dataset.d);
        if (l.quantity < 1) state.cart.splice(Number(b.dataset.i), 1);
        l.quantity = Math.min(20, l.quantity);
        renderCartBar();
        if (!state.cart.length) return closeSheet();
        draw(sheet);
      };
    });
  };
  openSheet(`<h2>${esc(t("My order"))}</h2>
    <ul class="g-lines" id="g-lines"></ul>
    <div class="g-sum"><span>${esc(t("Total"))}</span><strong id="g-total"></strong></div>
    <p class="muted small">${esc(t("VAT and service charge are added on the bill."))}</p>
    <div class="field"><label for="g-name">${esc(t("Your name (optional)"))}</label><input id="g-name" maxlength="100" autocomplete="name"></div>
    <div class="field"><label for="g-note">${esc(t("Note for the staff (optional)"))}</label><input id="g-note" maxlength="200"></div>
    <button type="button" class="btn btn-primary g-wide" id="g-send">${esc(t("Send order"))}</button>`, (sheet) => {
    draw(sheet);
    $("#g-send", sheet).onclick = async (ev) => {
      ev.target.disabled = true;
      try {
        const out = await call("/orders/", { method: "POST", body: {
          name: $("#g-name", sheet).value.trim(), note: $("#g-note", sheet).value.trim(),
          items: state.cart.map((l) => ({ menu_item: l.item.id, variant: l.variant?.id ?? null,
            modifiers: l.modifiers.map((m) => m.id), quantity: l.quantity, notes: l.notes })),
        } });
        addRef(out.ref);
        state.cart = [];
        closeSheet();
        renderCartBar();
        toast(t(out.status === "accepted" ? "Order sent to the kitchen." : "Order sent. The staff will confirm it shortly."), "success");
        await refreshMine();
        $("#g-mine").scrollIntoView({ behavior: "smooth" });
      } catch (e) {
        toast(e.message, "error");
        ev.target.disabled = false;
      }
    };
  });
}

// ------------------------------------------------------------- polling --
let timer;
async function refreshMine() {
  const refs = myRefs().map((x) => x.ref);
  state.mine = await call(`/orders/?refs=${encodeURIComponent(refs.join(","))}`);
  renderMine();
  clearTimeout(timer);
  const busy = state.mine.open_calls.length || state.mine.orders.some((o) => o.status === "pending"
    || (o.status === "accepted" && o.lines.some((l) => ["received", "cooking", "ready"].includes(l.state))));
  timer = setTimeout(() => refreshMine().catch(() => {}), busy ? 10000 : 30000);
}

// --------------------------------------------------------------- start --
document.addEventListener("click", (ev) => {
  const add = ev.target.closest(".g-add");
  if (add) {
    const item = allItems().find((i) => String(i.id) === add.dataset.item);
    if (!item) return;
    if (!item.variants.length && !item.modifier_groups.length) {
      state.cart.push({ item, variant: null, modifiers: [], quantity: 1, notes: "", unit: Number(item.price) });
      renderCartBar();
      return toast(t("Added: {0}", item.name), "success");
    }
    return itemSheet(item);
  }
  const callBtn = ev.target.closest(".g-call");
  if (callBtn) {
    callBtn.disabled = true;
    call("/call/", { method: "POST", body: { kind: callBtn.dataset.call } })
      .then((out) => { toast(t(out.kind === "bill" ? "The bill is on its way." : "A waiter is coming."), "success"); return refreshMine(); })
      .catch((e) => toast(e.message, "error"))
      .finally(() => { callBtn.disabled = false; });
  }
});
$("#g-cartbar").onclick = cartSheet;

try {
  state.info = await call("/");
  currency = state.info.restaurant.currency === "BDT" ? "৳" : `${state.info.restaurant.currency} `;
  render();
  await refreshMine();
} catch (e) {
  $("#g-table").textContent = "";
  $("#g-main").innerHTML = `<div class="g-empty"><div class="g-big">🔍</div><p>${esc(e.message)}</p></div>`;
}
