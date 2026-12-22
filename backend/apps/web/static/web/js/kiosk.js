// Self-order kiosk (TB4): a signed-in tablet in full screen. Customers pick items and get a token number;
// they pay at the counter, and paying sends the order to the kitchen.
import { api, boot, esc, money, showError, t, toast } from "./core.js";
import { tagIcons } from "./tags.js";

const { content } = await boot({ roles: ["owner", "manager", "cashier", "waiter"], needsBranch: true });
const IDLE_MS = 90000;
const state = { info: null, eatIn: false, cart: [] };
const $ = (s, root = document) => root.querySelector(s);

const sheetBack = Object.assign(document.createElement("div"), { className: "g-sheet-back", hidden: true });
const sheet = Object.assign(document.createElement("div"), { className: "g-sheet k-sheet", hidden: true });
sheet.setAttribute("role", "dialog");
document.body.append(sheetBack, sheet);

function openSheet(html, wire) {
  sheet.innerHTML = `<button type="button" class="g-close" aria-label="Close">×</button>${html}`;
  sheet.hidden = false;
  sheetBack.hidden = false;
  $(".g-close", sheet).onclick = closeSheet;
  wire(sheet);
}
function closeSheet() { sheet.hidden = true; sheetBack.hidden = true; }
sheetBack.onclick = closeSheet;

// ---------------------------------------------------------------- idle --
let idle;
function poke() {
  clearTimeout(idle);
  idle = setTimeout(() => { closeSheet(); state.cart = []; start(); }, IDLE_MS);
}
["pointerdown", "keydown"].forEach((ev) => document.addEventListener(ev, poke, { passive: true }));

function header() {
  return `<header class="k-head"><strong>${esc(state.info.restaurant)}</strong><span class="muted">${esc(state.info.branch)}</span>
    <div class="spacer"></div>
    <button type="button" class="k-lang" id="k-lang">${document.documentElement.lang === "bn" ? "English" : "বাংলা"}</button>
    <button type="button" class="k-exit" id="k-exit" title="${esc(t("Staff: leave the kiosk"))}">⋯</button></header>`;
}
function wireHeader() {
  $("#k-lang").onclick = async () => {
    const { setLang } = await import("./i18n.js");
    await setLang(document.documentElement.lang === "bn" ? "en" : "bn"); // reloads
  };
  $("#k-exit").onclick = () => {
    openSheet(`<h2>${esc(t("Leave the kiosk?"))}</h2><p class="muted">${esc(t("For staff only."))}</p>
      <div class="g-sheet-foot"><button class="btn" id="k-stay">${esc(t("Stay"))}</button>
      <a class="btn btn-primary g-wide" href="/app/screens/">${esc(t("Leave"))}</a></div>`, (s) => { $("#k-stay", s).onclick = closeSheet; });
  };
}

// --------------------------------------------------------------- start --
function start() {
  document.documentElement.classList.add("kiosk-on");
  content.innerHTML = `<div class="k-page">${header()}
    <div class="k-start">
      <div class="k-hello">${esc(t("Order here"))}</div>
      <p class="muted">${esc(t("Choose your food, then pay at the counter."))}</p>
      <div class="k-choices">
        ${state.info.eat_in ? `<button type="button" class="k-choice" data-eat="1"><span>🍽️</span>${esc(t("Eat here"))}</button>` : ""}
        <button type="button" class="k-choice" data-eat="0"><span>🛍️</span>${esc(t("Take away"))}</button>
      </div>
    </div></div>`;
  wireHeader();
  content.querySelectorAll("[data-eat]").forEach((b) => { b.onclick = () => { state.eatIn = b.dataset.eat === "1"; menu(); }; });
}

// ---------------------------------------------------------------- menu --
function menu() {
  const m = state.info.menu;
  content.innerHTML = `<div class="k-page">${header()}
    <div class="k-body">
      <nav class="k-cats">${m.map((c, i) => `<button type="button" data-cat="${c.id}" class="${i === 0 ? "on" : ""}">${esc(c.name)}</button>`).join("")}</nav>
      <main class="k-items" id="k-items"></main>
    </div>
    <footer class="k-foot" id="k-foot"></footer></div>`;
  wireHeader();
  const showCat = (id) => {
    const c = m.find((x) => x.id === id) || m[0];
    content.querySelectorAll("[data-cat]").forEach((b) => b.classList.toggle("on", Number(b.dataset.cat) === c?.id));
    $("#k-items").innerHTML = c ? c.items.map((i) => `<button type="button" class="k-item" data-item="${i.id}">
      ${i.image ? `<img src="${esc(i.image)}" alt="" loading="lazy">` : `<div class="k-noimg">🍽️</div>`}
      <b>${esc(i.name)} ${tagIcons(i.tags)}</b><span>${i.variants.length ? `${esc(t("from"))} ${money(Math.min(...i.variants.map((v) => Number(v.price))))}` : money(i.price)}</span></button>`).join("")
      : `<div class="empty">${esc(t("The menu is not available right now."))}</div>`;
    content.querySelectorAll("[data-item]").forEach((b) => {
      b.onclick = () => itemSheet(c.items.find((i) => String(i.id) === b.dataset.item));
    });
  };
  content.querySelectorAll("[data-cat]").forEach((b) => { b.onclick = () => showCat(Number(b.dataset.cat)); });
  showCat(m[0]?.id);
  foot();
}

const cartTotal = () => state.cart.reduce((s, l) => s + l.unit * l.quantity, 0);
function foot() {
  const n = state.cart.reduce((s, l) => s + l.quantity, 0);
  $("#k-foot").innerHTML = `<button type="button" class="btn k-back" id="k-restart">${esc(t("Start again"))}</button>
    <span class="k-where">${esc(state.eatIn ? t("Eat here") : t("Take away"))}</span><div class="spacer"></div>
    <button type="button" class="btn btn-primary k-basket" id="k-basket" ${n ? "" : "disabled"}>
      ${esc(t("Basket"))} <span class="g-count">${n}</span> <strong>${money(cartTotal())}</strong></button>`;
  $("#k-restart").onclick = () => { state.cart = []; start(); };
  $("#k-basket").onclick = basket;
}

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
    <div class="g-sheet-foot">
      <div class="g-qty"><button type="button" data-q="-1" aria-label="Less">−</button><span id="g-q">1</span><button type="button" data-q="1" aria-label="More">+</button></div>
      <button type="button" class="btn btn-primary g-wide" id="g-addline"></button>
    </div>`, (s) => {
    const refresh = () => { $("#g-addline", s).textContent = `${t("Add to basket")} · ${money(unit() * qty)}`; $("#g-q", s).textContent = qty; };
    s.querySelectorAll("[name=variant]").forEach((r) => { r.onchange = () => { variant = item.variants.find((v) => String(v.id) === r.value); refresh(); }; });
    s.querySelectorAll("[data-group]").forEach((fs) => {
      const g = item.modifier_groups.find((x) => String(x.id) === fs.dataset.group);
      fs.querySelectorAll("input").forEach((c) => {
        c.onchange = () => {
          const id = Number(c.value);
          if (c.checked) {
            if (g.max_select && g.modifiers.filter((m) => picked.has(m.id)).length >= g.max_select) {
              c.checked = false;
              return toast(t("Choose at most {0} from '{1}'.", g.max_select, g.name), "error");
            }
            picked.add(id);
          } else picked.delete(id);
          refresh();
        };
      });
    });
    s.querySelectorAll("[data-q]").forEach((b) => { b.onclick = () => { qty = Math.min(20, Math.max(1, qty + Number(b.dataset.q))); refresh(); }; });
    $("#g-addline", s).onclick = () => {
      for (const g of item.modifier_groups) {
        if (g.modifiers.filter((m) => picked.has(m.id)).length < g.min_select) return toast(t("Choose at least {0} from '{1}'.", g.min_select, g.name), "error");
      }
      const mods = item.modifier_groups.flatMap((g) => g.modifiers).filter((m) => picked.has(m.id));
      state.cart.push({ item, variant, modifiers: mods, quantity: qty, unit: unit() });
      closeSheet();
      foot();
      toast(t("Added: {0}", item.name), "success");
    };
    refresh();
  });
}

function basket() {
  const draw = (s) => {
    if (!state.cart.length) { closeSheet(); foot(); return; }
    s.innerHTML = `<button type="button" class="g-close" aria-label="Close">×</button><h2>${esc(t("Your order"))}</h2>
      <div class="k-lines">${state.cart.map((l, i) => `<div class="k-line" data-i="${i}">
        <div><b>${esc(l.item.name)}${l.variant ? ` (${esc(l.variant.name)})` : ""}</b>
          ${l.modifiers.length ? `<small>${l.modifiers.map((m) => esc(m.name)).join(", ")}</small>` : ""}</div>
        <div class="g-qty"><button type="button" data-d="-1">−</button><span>${l.quantity}</span><button type="button" data-d="1">+</button></div>
        <strong>${money(l.unit * l.quantity)}</strong></div>`).join("")}</div>
      <div class="k-total"><span>${esc(t("Items"))}</span><strong>${money(cartTotal())}</strong></div>
      <p class="muted small">${esc(t("VAT and service charge, if any, are added on your bill."))}</p>
      <div class="field"><label for="k-name">${esc(t("Your name (optional)"))}</label><input id="k-name" maxlength="30" autocomplete="off"></div>
      <div class="g-sheet-foot"><button type="button" class="btn btn-primary g-wide" id="k-place">${esc(t("Place order"))}</button></div>`;
    $(".g-close", s).onclick = closeSheet;
    s.querySelectorAll("[data-d]").forEach((b) => {
      b.onclick = () => {
        const l = state.cart[Number(b.closest("[data-i]").dataset.i)];
        l.quantity += Number(b.dataset.d);
        if (l.quantity < 1) state.cart.splice(state.cart.indexOf(l), 1);
        l.quantity = Math.min(20, l.quantity);
        draw(s);
        foot();
      };
    });
    $("#k-place", s).onclick = async (e) => {
      e.target.disabled = true;
      try {
        const o = await api("/screens/kiosk/", { method: "POST", body: {
          eat_in: state.eatIn, name: $("#k-name", s).value.trim(),
          items: state.cart.map((l) => ({ menu_item: l.item.id, variant: l.variant?.id ?? null, modifiers: l.modifiers.map((m) => m.id), quantity: l.quantity })),
        } });
        closeSheet();
        state.cart = [];
        done(o);
      } catch (err) { showError(err); e.target.disabled = false; }
    };
  };
  openSheet("", draw);
}

function done(o) {
  const qr = state.info.pay_qr;
  content.innerHTML = `<div class="k-page">${header()}<div class="k-done">
    <div class="muted">${esc(t("Your number"))}</div>
    <div class="k-token">${esc(o.number)}</div>
    <div class="k-pay">${esc(t("Please pay {0} at the counter.", money(o.total)))}</div>
    <p class="muted">${esc(t("We start cooking as soon as you pay. Watch the screen for your number."))}</p>
    ${qr ? `<div class="cd-qr k-qr"><img src="${esc(qr)}" alt=""><div>${esc(state.info.pay_qr_label || t("Scan to pay"))}<br><small>${esc(t("Then show the payment to the cashier."))}</small></div></div>` : ""}
    <button type="button" class="btn btn-primary k-again" id="k-again">${esc(t("New order"))}</button></div></div>`;
  wireHeader();
  $("#k-again").onclick = start;
  clearTimeout(idle);
  idle = setTimeout(start, 30000);
}

try {
  state.info = await api("/screens/kiosk/");
  start();
  poke();
} catch (e) {
  content.innerHTML = `<div class="k-page"><div class="k-start"><div class="k-hello">🙏</div><p>${esc(e.message)}</p>
    <a class="btn" href="/app/screens/">${esc(t("Back"))}</a></div></div>`;
}
