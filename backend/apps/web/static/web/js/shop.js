// A restaurant's own online order site: /r/<slug>/ (menu, basket, checkout) and /r/<slug>/order/<ref>/ (tracking).
// The restaurant's website runs the same screen inside its own pages (/order/ and /order/<ref>/): that page says
// where it lives with data-slug / data-base / data-track / data-ref on #s-page.
// No sign-in. Takeaway or delivery, cash on delivery or online payment.
import { languageSelect, t } from "./i18n.js";
import { tagIcons } from "./tags.js";

const parts = location.pathname.split("/").filter(Boolean); // r, slug, [order, ref]
const here = document.getElementById("s-page")?.dataset || {};
const slug = here.slug || parts[1];
const onSite = !!here.site;                                        // inside the restaurant's website
const BASE = here.base || `/r/${slug}/`;                          // the menu
const TRACK = here.track || `/r/${slug}/order/`;                  // + ref + "/" follows an order
const trackRef = onSite ? here.ref || null : parts[2] === "order" ? parts[3] : null;
const API = `/api/public/store/${encodeURIComponent(slug)}`;
const KEY = `rms_shop_${slug}`;
const $ = (s, root = document) => root.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const state = { info: null, branch: null, type: "takeaway", zone: null, menu: [], cart: [], ribbons: {}, coupon: "" };
let wantOffer = Number(new URLSearchParams(location.search).get("offer")) || 0;
const parseJson = (text) => { try { return text ? JSON.parse(text) : null; } catch { return null; } };
let reorder = parseJson(here.reorder) || [];                        // a past order of the signed-in guest (website)
const wantCoupon = (new URLSearchParams(location.search).get("coupon") || "").slice(0, 30);
let currency = "";
const money = (v) => `${currency}${Number(v || 0).toFixed(2)}`;

languageSelect($("#lang-select"));  // (the website has none: its language is the website's)

// ---------------------------------------------------------------- API --
function firstError(data) {
  if (typeof data === "string") return data;
  if (!data || typeof data !== "object") return null;
  if (Array.isArray(data)) return firstError(data[0]);
  for (const k of ["detail", "non_field_errors", "items", "payment", "phone", "name", "address", "zone", "order_type", "branch"]) {
    if (data[k] !== undefined) return firstError(data[k]);
  }
  return firstError(Object.values(data)[0]);
}

async function call(path, opts = {}) {
  const res = await fetch(API + path, {
    method: opts.method || "GET",
    headers: opts.body ? { "Content-Type": "application/json" } : {},
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = res.status === 429 ? "Too many tries. Please wait a minute." : firstError(data) || "Something went wrong. Please try again.";
    throw new Error(t(String(msg)));
  }
  return data;
}

function toast(text, kind = "") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = text;
  document.getElementById("toasts").append(el);
  setTimeout(() => el.remove(), 4500);
}

const saved = () => { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { return {}; } };
const save = (patch) => localStorage.setItem(KEY, JSON.stringify({ ...saved(), ...patch }));

// ------------------------------------------------------------- brand --
function brand(info) {
  const r = info.restaurant;
  currency = r.currency === "BDT" ? "৳" : `${r.currency} `;
  const page = $("#s-page");
  // inside the restaurant's website the order screen wears the website's own colours (set by the site's theme)
  const siteColor = here.site ? getComputedStyle(document.documentElement).getPropertyValue("--primary").trim() : "";
  if (siteColor) {
    page.style.setProperty("--primary-50", `color-mix(in srgb, ${siteColor} 10%, white)`);
    page.style.setProperty("--primary-600", `color-mix(in srgb, ${siteColor} 85%, black)`);
  } else if (/^#[0-9a-f]{6}$/i.test(r.brand_color)) {
    page.style.setProperty("--primary", r.brand_color);
    page.style.setProperty("--primary-50", `color-mix(in srgb, ${r.brand_color} 10%, white)`);
    page.style.setProperty("--primary-600", `color-mix(in srgb, ${r.brand_color} 85%, black)`);
    document.querySelector("meta[name=theme-color]")?.setAttribute("content", r.brand_color);
  }
  $("#s-name").textContent = r.name;
  $("#s-tagline").textContent = r.tagline || r.address || "";
  if (r.logo) { $("#s-logo").src = r.logo; $("#s-logo").hidden = false; }
  $("#s-foot").innerHTML = `${r.about ? `<p>${esc(r.about)}</p>` : ""}
    <p>${esc(r.name)}${r.phone ? ` · <a href="tel:${esc(r.phone)}">${esc(r.phone)}</a>` : ""}</p>`;
}

// ============================================================ TRACKING ==
// line icons (the same drawings as the restaurant website), instead of emoji
const ICONS = {
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  pin: '<path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21Z"/><circle cx="12" cy="9.5" r="2.5"/>',
  phone: '<path d="M5 4h3l2 5-2.5 1.5a11 11 0 0 0 6 6L15 14l5 2v3a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2Z"/>',
  bag: '<path d="M6 8h12l-1 13H7L6 8Z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
  tag: '<path d="M3 12V4h8l10 10-8 8L3 12Z"/><circle cx="7.5" cy="8" r="1.5"/>',
  gift: '<rect x="3" y="8" width="18" height="5" rx="1"/><path d="M5 13v8h14v-8M12 8v13M12 8S10.5 3 8 4s0 4 4 4Zm0 0s1.5-5 4-4 0 4-4 4Z"/>',
  bike: '<circle cx="6" cy="17" r="3"/><circle cx="18" cy="17" r="3"/><path d="M6 17h5l3-7h3M14 10l4 7M9 7h3"/>',
  chef: '<path d="M7 14a4 4 0 1 1 1.5-7.7A4 4 0 0 1 16 6a4 4 0 0 1 1 7.9V20H7v-6Z"/><path d="M7 17h10"/>',
  check: '<circle cx="12" cy="12" r="9"/><path d="m8 12.5 3 3 5-6"/>',
  receipt: '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z"/><path d="M9 8h6M9 12h6"/>',
  megaphone: '<path d="M4 10v4h3l8 4V6L7 10H4Z"/><path d="M18 9a4 4 0 0 1 0 6"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
  plate: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/>',
  cash: '<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/><path d="M6 9v.01M18 15v.01"/>',
  card: '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20M6 15h4"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
};
const ico = (name, size = 18) => `<svg class="g-ico" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`;

const STEPS = [["waiting", "clock", "Order received"], ["preparing", "chef", "Preparing"], ["ready", "bag", "Ready"], ["done", "check", "Done"]];
const DELIVERY_STEPS = [["waiting", "clock", "Order received"], ["preparing", "chef", "Preparing"], ["on_the_way", "bike", "On the way"], ["done", "check", "Delivered"]];
const LINE_STATE = { pending: "Received", new: "Received", received: "Received", cooking: "Cooking", ready: "Ready", served: "Done", cancelled: "Cancelled" };

async function track() {
  $("#g-cats")?.remove();
  let o;
  try {
    const info = await call("/");
    brand(info);
    o = await call(`/orders/${encodeURIComponent(trackRef)}/`);
  } catch (e) {
    $("#g-main").innerHTML = `<div class="g-empty"><div class="g-big">${ico("search", 44)}</div><p>${esc(e.message)}</p></div>`;
    return;
  }
  if (!onSite) document.title = `${o.code} · ${$("#s-name").textContent}`;
  const result = new URLSearchParams(location.search).get("payment");
  const stopped = ["rejected", "cancelled", "payment"].includes(o.step);
  const steps = o.order_type === "delivery" ? DELIVERY_STEPS : STEPS;
  const at = steps.findIndex((s) => s[0] === (o.order_type === "delivery" && o.step === "ready" ? "preparing" : o.step));
  const ready = o.order_type === "delivery" ? "Ready, waiting for the rider" : "Ready for pickup";
  const title = {
    payment: result === "cancel" || result === "fail" ? "Payment not completed" : "Waiting for payment",
    waiting: "Waiting for the restaurant to accept", preparing: "The kitchen is preparing your order",
    ready, on_the_way: "Your order is on the way", done: "Enjoy your meal!", rejected: "Sorry, the restaurant could not take this order",
    cancelled: "Payment not completed",
  }[o.step];
  $("#g-main").innerHTML = `
    <section class="s-track">
      <div class="s-code">${esc(t("Order"))} <strong>${esc(o.code)}</strong></div>
      <h1>${esc(t(title))}</h1>
      ${o.reject_reason ? `<p class="s-warn">${esc(o.reject_reason)}</p>` : ""}
      ${o.step === "rejected" && o.payment_status !== "unpaid" ? `<p class="muted">${esc(t("Your online payment will be refunded."))}</p>` : ""}
      ${o.step === "cancelled" || (o.step === "payment" && result) ? `<p class="muted">${esc(t("No money was taken. You can order again and pay in cash, or try paying again."))}</p>
        <a class="btn btn-primary" href="${esc(BASE)}">${esc(t("Back to the menu"))}</a>` : ""}
      ${!stopped ? `<ol class="s-steps">${steps.map((s, i) => `<li class="${i < at ? "done" : i === at ? "now" : ""}">
          <span>${ico(s[1], 20)}</span><b>${esc(t(s[0] === "ready" ? ready : s[2]))}</b></li>`).join("")}</ol>` : ""}
      ${o.eta && ["preparing", "ready", "on_the_way"].includes(o.step) ? `<p class="s-eta">${esc(t(o.order_type === "delivery" ? "Expected delivery around" : "Expected ready around"))} <strong>${esc(o.eta)}</strong></p>` : ""}
    </section>
    <section class="g-mine">
      <h2>${esc(t(o.order_type === "delivery" ? "Delivery" : "Takeaway"))} · ${esc(o.branch.name)}</h2>
      <ul class="s-lines">${o.lines.map((l) => `<li><span>${l.quantity} × ${esc(l.name)}${l.extras?.length ? ` <small class="muted">+ ${esc(l.extras.join(", "))}</small>` : ""}</span>
        ${l.state && o.step !== "done" ? `<em class="g-state ${esc(l.state)}">${esc(t(LINE_STATE[l.state] || l.state))}</em>` : ""}</li>`).join("")}</ul>
      ${bill(o)}
      <p class="small">${esc(t(o.payment === "online" ? (o.payment_status === "paid" ? "Paid online" : "Online payment") : (o.order_type === "delivery" ? "Pay cash on delivery" : "Pay at pickup")))}</p>
      ${o.delivery_address ? `<p class="small muted">${ico("pin", 15)} ${esc(o.delivery_address)}${o.zone ? ` (${esc(o.zone)})` : ""}</p>` : ""}
      ${o.branch.phone ? `<p class="small">${esc(t("Questions? Call"))} <a href="tel:${esc(o.branch.phone)}">${esc(o.branch.phone)}</a></p>` : ""}
    </section>
    <p class="s-center"><a href="${esc(BASE)}">${esc(t("Order something else"))}</a></p>`;
  if (!["done", "rejected", "cancelled"].includes(o.step)) setTimeout(() => track().catch(() => {}), 15000);
}

function bill(o) {
  const row = (label, v) => (Number(v) ? `<div class="s-row"><span>${esc(t(label))}</span><span>${money(v)}</span></div>` : "");
  const off = (label, v, sub = "") => `<div class="s-row s-off"><span>${ico("gift", 15)} ${esc(label)}${sub ? `<small>${esc(sub)}</small>` : ""}</span><span>−${money(v)}</span></div>`;
  const offers = (o.offers || []).filter((x) => Number(x.amount)).map((x) => off(x.badge || x.name, x.amount, (x.items || []).join(", "))).join("");
  const delivery = (o.offers || []).filter((x) => Number(x.delivery)).map(() => off(t("Free delivery"), o.delivery_discount ?? o.delivery_fee)).join("");
  const coupon = o.coupon && Number(o.coupon.amount) ? off(`${t("Coupon")} ${o.coupon.code}`, o.coupon.amount) : "";
  const saved = Number(o.discount || 0) + Number(o.delivery_discount || 0);
  return `<div class="s-bill">${row("Subtotal", o.subtotal)}${offers}${coupon}${row("VAT", o.tax_amount)}${row("Service charge", o.service_charge_amount)}
    ${row("Delivery fee", o.delivery_fee)}${delivery}<div class="s-row s-total"><span>${esc(t("Total"))}</span><strong>${money(o.total)}</strong></div>
    ${saved > 0 ? `<div class="s-saved">${esc(t("You save {0}", money(saved)))}</div>` : ""}</div>`;
}

// =============================================================== STORE ==
function branchById(id) { return state.info.branches.find((b) => b.id === Number(id)); }

function renderTop() {
  const { info } = state;
  const r = info.restaurant;
  const b = state.branch;
  const recent = (saved().orders || []).filter((x) => x.at > Date.now() - 24 * 3600e3).slice(-2).reverse();
  const types = b ? [["takeaway", "bag", "Takeaway"], ["delivery", "bike", "Delivery"]].filter(([k]) => b[k]) : [];
  $("#s-top").innerHTML = `
    ${r.cover ? `<div class="s-cover" style="background-image:url('${encodeURI(r.cover)}')"></div>` : ""}
    ${r.notice ? `<div class="s-notice">${ico("megaphone", 16)} ${esc(r.notice)}</div>` : ""}
    ${recent.map((x) => `<a class="s-recent" href="${esc(TRACK)}${esc(x.ref)}/">${ico("receipt", 16)} ${esc(t("Your order"))} ${esc(x.code)} <span>${esc(t("See status"))} →</span></a>`).join("")}
    <section class="s-pick">
      ${!info.accepting ? `<p class="s-warn">${esc(t("Online ordering is closed at the moment."))}</p>` : ""}
      ${info.branches.length > 1 ? `<label class="s-field"><span>${esc(t("Branch"))}</span>
        <select id="s-branch">${info.branches.map((x) => `<option value="${x.id}" ${x.id === b?.id ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>` : ""}
      ${b ? `<div class="s-status ${b.open ? "open" : "closed"}">
          <b>${esc(t(b.open ? "Open now" : "Closed"))}</b>
          ${b.today ? `<span>${esc(t("Today"))} ${esc(b.today)}</span>` : ""}
          ${!b.open && b.reason && b.reason !== "Closed now" ? `<span>${esc(t(b.reason))}</span>` : ""}
          ${!b.open && b.next_open ? `<span>${esc(t("Opens"))} ${esc(b.next_open)}</span>` : ""}
          <button type="button" class="s-link" id="s-hours">${esc(t("Opening hours"))}</button></div>
        ${types.length ? `<div class="seg s-seg" id="s-type">${types.map(([k, ic, label]) => `<button type="button" data-type="${k}" class="${state.type === k ? "active" : ""}">${ico(ic, 17)} ${esc(t(label))}</button>`).join("")}</div>` : ""}
        ${state.type === "delivery" ? `<label class="s-field"><span>${esc(t("Delivery area"))}</span>
          <select id="s-zone"><option value="">${esc(t("Choose your area"))}</option>${b.zones.map((z) => `<option value="${z.id}" ${z.id === state.zone?.id ? "selected" : ""}>${esc(z.name)} · ${money(z.fee)}</option>`).join("")}</select></label>
          ${state.zone ? `<p class="small muted">${esc(t("Delivery fee"))} ${money(state.zone.fee)}${Number(state.zone.min_order) ? ` · ${esc(t("Minimum order"))} ${money(state.zone.min_order)}` : ""} · ~${state.zone.eta_minutes + info.prep_minutes} ${esc(t("min"))}</p>` : ""}` : ""}
        ${Number(info.min_order) ? `<p class="small muted">${esc(t("Minimum order"))} ${money(info.min_order)}</p>` : ""}` : `<p class="muted">${esc(t("No branch is taking online orders right now."))}</p>`}
    </section>`;
  $("#s-branch") && ($("#s-branch").onchange = (e) => pickBranch(Number(e.target.value)));
  $("#s-zone") && ($("#s-zone").onchange = (e) => { state.zone = b.zones.find((z) => String(z.id) === e.target.value) || null; save({ zone: state.zone?.id }); renderTop(); });
  $("#s-type")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-type]");
    if (!btn) return;
    state.type = btn.dataset.type;
    save({ type: state.type });
    renderTop();
  });
  $("#s-hours") && ($("#s-hours").onclick = () => openSheet(`<h2>${esc(t("Opening hours"))}</h2><p class="muted">${esc(b.name)}${b.address ? ` · ${esc(b.address)}` : ""}</p>
    <ul class="s-hours">${b.hours.map((h) => `<li><span>${esc(t(h.day))}</span><b>${h.closed ? esc(t("Closed")) : `${esc(h.open)} – ${esc(h.close)}`}</b></li>`).join("")}</ul>
    ${b.phone ? `<p><a href="tel:${esc(b.phone)}">${ico("phone", 15)} ${esc(b.phone)}</a></p>` : ""}`, () => {}));
}

async function pickBranch(id) {
  const b = branchById(id) || state.info.branches[0] || null;
  if (state.branch && b && state.branch.id !== b.id && state.cart.length) {
    if (!confirm(t("Change branch? Your basket will be emptied."))) return renderTop();
    state.cart = [];
  }
  state.branch = b;
  if (!b) { renderTop(); $("#g-main").innerHTML = ""; return; }
  if (!b[state.type]) state.type = b.takeaway ? "takeaway" : "delivery";
  state.zone = b.zones.find((z) => z.id === saved().zone) || null;
  save({ branch: b.id });
  renderTop();
  $("#g-main").innerHTML = `<div class="loading">${esc(t("Loading…"))}</div>`;
  const m = await call(`/menu/?branch=${b.id}`);
  state.menu = m.menu;
  state.ribbons = m.ribbons || {};
  renderMenu();
  if (wantOffer) {
    const o = (state.info.offers || []).find((x) => x.id === wantOffer);
    wantOffer = 0;
    if (o) addOffer(o);
  }
  if (reorder.length) addAgain();
}

// "Order again" from the guest's account: put the same dishes, sizes and extras back in the basket
function addAgain() {
  const lines = reorder;
  reorder = [];
  let added = 0;
  let missing = 0;
  for (const l of lines) {
    const item = findItem(l.item);
    if (!item || item.available === false) { missing += 1; continue; }
    const variant = l.variant ? item.variants.find((v) => v.id === l.variant) : null;
    if (l.variant && !variant) { missing += 1; continue; }
    if (!l.variant && item.variants.length) { missing += 1; continue; }
    const all = item.modifier_groups.flatMap((g) => g.modifiers);
    const mods = (l.modifiers || []).map((id) => all.find((m) => m.id === id)).filter(Boolean);
    const unit = Number(variant ? variant.price : item.price) + mods.reduce((s, m) => s + Number(m.price), 0);
    state.cart.push({ item, variant, modifiers: mods, quantity: Math.max(1, Math.min(20, l.qty || 1)), notes: "", unit });
    added += 1;
  }
  renderCartBar();
  if (missing) toast(t("Some dishes from that order are not available now."), "");
  if (added) { toast(t("Your order is in the basket."), "success"); if (!sideOn()) cartSheet(); }
}

// ------------------------------------------------------------- offers --
const findItem = (id) => state.menu.flatMap((c) => c.items).find((i) => i.id === Number(id));
const needsChoice = (i) => i.variants.length || i.modifier_groups.some((g) => g.min_select > 0);

function offersStrip() {
  const list = (state.info.offers || []).filter((o) => o.running || o.featured);
  if (!list.length) return "";
  return `<section class="g-offers" aria-label="${esc(t("Offers"))}"><h2>${ico("gift", 20)} ${esc(t("Offers"))}</h2><div class="g-offer-row">${list.map((o) => `
    <article class="g-offer${o.running ? "" : " later"}">
      ${o.image ? `<img src="${esc(o.image)}" alt="" loading="lazy">` : ""}
      <div><em>${esc(o.badge || t("Offer"))}</em><h3>${esc(o.name)}</h3><p>${esc(o.summary)}</p>
        ${!o.running ? `<small>${esc(t("Not running right now"))}</small>` : ""}
        ${o.running && o.add.length && canOrder() ? `<button type="button" class="g-add" data-offer="${o.id}">${esc(t("Add to basket"))}</button>` : ""}</div>
    </article>`).join("")}</div></section>`;
}

function addOffer(o) {
  let added = 0;
  let choose = null;
  for (const want of o.add) {
    const item = findItem(want.item);
    if (!item) continue;
    if (needsChoice(item)) { choose = choose || item; continue; }
    const same = state.cart.find((l) => l.item.id === item.id && !l.notes && !l.modifiers.length);
    if (same) same.quantity = Math.min(20, same.quantity + want.qty);
    else state.cart.push({ item, variant: null, modifiers: [], quantity: want.qty, notes: "", unit: Number(item.price) });
    added += 1;
  }
  renderCartBar();
  if (choose) return itemSheet(choose);
  if (added) { toast(t("Added: {0}", o.name), "success"); if (!sideOn()) cartSheet(); }
  else toast(t("This offer applies by itself when your basket qualifies."), "");
}

const canOrder = () => state.info.accepting && state.branch?.open && (state.branch.takeaway || state.branch.delivery);

function renderMenu() {
  const menu = state.menu;
  if (!menu.length) {
    $("#g-cats").innerHTML = "";
    $("#g-main").innerHTML = `<div class="g-empty"><div class="g-big">${ico("plate", 44)}</div><p>${esc(t("The menu is not available right now."))}</p></div>`;
    return renderCartBar();
  }
  $("#g-cats").innerHTML = menu.map((c) => `<a href="#cat-${c.id}">${esc(c.name)}</a>`).join("");
  $("#g-main").innerHTML = offersStrip() + menu.map((c) => `
    <section class="g-cat" id="cat-${c.id}"><h2>${esc(c.name)}</h2>
      ${c.items.map((i) => `
        <article class="g-item">
          ${state.ribbons[i.id] || state.ribbons["*"] ? `<em class="g-ribbon">${esc(state.ribbons[i.id] || state.ribbons["*"])}</em>` : ""}
          ${i.image ? `<img src="${esc(i.image)}" alt="" loading="lazy">` : ""}
          <div class="g-item-body"><h3>${esc(i.name)} ${tagIcons(i.tags)}</h3>${i.description ? `<p>${esc(i.description)}</p>` : ""}
            <div class="g-item-foot"><strong>${i.variants.length ? `${esc(t("from"))} ${money(Math.min(...i.variants.map((v) => Number(v.price))))}` : money(i.price)}</strong>
              ${canOrder() ? `<button type="button" class="g-add" data-item="${i.id}">${esc(t("Add"))}</button>` : ""}</div></div>
        </article>`).join("")}
    </section>`).join("");
  const chips = [...document.querySelectorAll("#g-cats a")];
  const seen = new IntersectionObserver((entries) => {
    const top = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
    if (!top) return;
    chips.forEach((c) => c.classList.toggle("on", c.getAttribute("href") === `#${top.target.id}`));
    chips.find((c) => c.classList.contains("on"))?.scrollIntoView({ block: "nearest", inline: "center" });
  }, { rootMargin: "-120px 0px -60% 0px" });
  document.querySelectorAll(".g-cat").forEach((sec) => seen.observe(sec));
  renderCartBar();
}

const cartTotal = () => state.cart.reduce((s, l) => s + l.unit * l.quantity, 0);

function renderCartBar() {
  const bar = $("#g-cartbar");
  const n = state.cart.reduce((s, l) => s + l.quantity, 0);
  bar.hidden = !n;
  bar.innerHTML = `<span class="g-count">${n}</span><span>${esc(t("View basket"))}</span><strong>${money(cartTotal())}</strong>`;
  renderSide();
}

// the basket lines, with − / + (used in the basket pop-up and in the basket panel beside the menu)
const linesHtml = () => state.cart.map((l, i) => `
  <li><div><strong>${esc(l.item.name)}${l.variant ? ` (${esc(l.variant.name)})` : ""}</strong>
    ${l.modifiers.length ? `<small>+ ${esc(l.modifiers.map((m) => m.name).join(", "))}</small>` : ""}
    ${l.notes ? `<small>“${esc(l.notes)}”</small>` : ""}</div>
    <div class="g-qty sm"><button type="button" data-i="${i}" data-d="-1" aria-label="${esc(t("Less"))}">−</button><span>${l.quantity}</span><button type="button" data-i="${i}" data-d="1" aria-label="${esc(t("More"))}">+</button></div>
    <b>${money(l.unit * l.quantity)}</b></li>`).join("");
function wireLines(root, after) {
  root.querySelectorAll("[data-d]").forEach((b) => {
    b.onclick = () => {
      const l = state.cart[Number(b.dataset.i)];
      l.quantity = Math.min(20, l.quantity + Number(b.dataset.d));
      if (l.quantity < 1) state.cart.splice(Number(b.dataset.i), 1);
      renderCartBar();
      after();
    };
  });
}

// on wide screens inside the website: the basket stays in view beside the menu
const sideOn = () => { const s = $("#g-side"); return !!s && getComputedStyle(s).display !== "none"; };
function renderSide() {
  const side = $("#g-side");
  if (!side) return;
  const n = state.cart.reduce((s, l) => s + l.quantity, 0);
  side.innerHTML = `<div class="g-side-in"><h2>${ico("bag", 20)} ${esc(t("Your basket"))}${n ? ` <span class="g-count">${n}</span>` : ""}</h2>
    ${n ? `<ul class="g-lines">${linesHtml()}</ul>
      <div class="g-sum"><span>${esc(t("Subtotal"))}</span><strong>${money(cartTotal())}</strong></div>
      <p class="g-side-note">${esc(t("Delivery fee, offers and coupons are worked out at checkout."))}</p>
      <button type="button" class="btn btn-primary g-wide" id="g-side-go" ${canOrder() ? "" : "disabled"}>${esc(t("Checkout"))} · ${money(cartTotal())}</button>`
    : `<div class="g-side-empty">${ico("bag", 42)}<p>${esc(t("Your basket is empty"))}</p><small>${esc(t("Add dishes from the menu."))}</small></div>`}</div>`;
  wireLines(side, () => {});
  $("#g-side-go", side)?.addEventListener("click", () => checkout());
}

// --------------------------------------------------------------- sheet --
function openSheet(html, wire, kind = "") {
  const sheet = $("#g-sheet");
  sheet.className = `g-sheet${kind ? ` ${kind}` : ""}`;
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
    const refresh = () => { $("#g-addline", sheet).textContent = `${t("Add to basket")} · ${money(unit() * qty)}`; $("#g-q", sheet).textContent = qty; };
    sheet.querySelectorAll("[name=variant]").forEach((r) => { r.onchange = () => { variant = item.variants.find((v) => String(v.id) === r.value); refresh(); }; });
    sheet.querySelectorAll("[data-group]").forEach((fs) => {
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
    sheet.querySelectorAll("[data-q]").forEach((b) => { b.onclick = () => { qty = Math.min(20, Math.max(1, qty + Number(b.dataset.q))); refresh(); }; });
    $("#g-addline", sheet).onclick = () => {
      for (const g of item.modifier_groups) {
        if (g.modifiers.filter((m) => picked.has(m.id)).length < g.min_select) return toast(t("Choose at least {0} from '{1}'.", g.min_select, g.name), "error");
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

const basketBody = () => ({
  branch: state.branch.id, order_type: state.type, zone: state.zone?.id ?? null, coupon: state.coupon || "",
  phone: (saved().me || {}).phone || "",
  items: state.cart.map((l) => ({ menu_item: l.item.id, variant: l.variant?.id ?? null, modifiers: l.modifiers.map((m) => m.id),
    quantity: l.quantity, notes: l.notes })),
});

function cartSheet() {
  const draw = (sheet) => {
    $("#g-lines", sheet).innerHTML = linesHtml();
    $("#g-total", sheet).textContent = money(cartTotal());
    wireLines(sheet, () => (state.cart.length ? draw(sheet) : closeSheet()));
  };
  openSheet(`<h2>${esc(t("Your basket"))}</h2><ul class="g-lines" id="g-lines"></ul>
    <div class="g-sum"><span>${esc(t("Items"))}</span><strong id="g-total"></strong></div>
    <button type="button" class="btn btn-primary g-wide" id="s-next">${esc(t("Checkout"))}</button>`, (sheet) => {
    draw(sheet);
    $("#s-next", sheet).onclick = () => checkout();
  });
}

async function checkout() {
  if (!canOrder()) return toast(t("Online ordering is closed at the moment."), "error");
  if (state.type === "delivery" && !state.zone) {
    closeSheet();
    $("#s-zone")?.focus();
    return toast(t("Choose your delivery area."), "error");
  }
  let q;
  try {
    q = await call("/quote/", { method: "POST", body: basketBody() });
  } catch (e) {
    if (!state.coupon) return toast(e.message, "error");
    toast(e.message, "error");  // a coupon that no longer works: drop it and show the bill without it
    state.coupon = "";
    return checkout();
  }
  const info = state.info;
  const me = saved().me || {};
  const short = Number(q.min_order) - Number(q.subtotal);
  const pays = [info.pay_on_delivery && ["cod", state.type === "delivery" ? "Cash on delivery" : "Pay at pickup"],
    info.pay_online && ["online", "Pay online"]].filter(Boolean);
  const b = state.branch;
  const delivery = state.type === "delivery";
  const eta = delivery && state.zone ? state.zone.eta_minutes + info.prep_minutes : info.prep_minutes;
  const payIcon = { cod: "cash", online: "card" };
  const paySub = { cod: delivery ? "Pay the rider in cash" : "Pay when you collect", online: "bKash, Nagad, Rocket or card" };
  openSheet(`<div class="s-co">
    <div class="s-co-main">
      <h2>${esc(t("Checkout"))}</h2>
      <p class="s-co-sub">${ico(delivery ? "bike" : "bag", 16)} ${esc(t(delivery ? "Delivery" : "Takeaway"))} · ${esc(b.name)}${state.zone ? ` · ${esc(state.zone.name)}` : ""}</p>
      <form id="s-form" novalidate>
        <section class="s-co-card"><h3><span class="s-num">1</span>${esc(t("Your details"))}</h3>
          <div class="s-grid2">
            <div class="field"><label for="s-n">${esc(t("Your name"))}</label><input id="s-n" name="name" required maxlength="100" autocomplete="name" value="${esc(me.name || "")}"></div>
            <div class="field"><label for="s-p">${esc(t("Mobile number"))}</label><input id="s-p" name="phone" required type="tel" inputmode="tel" maxlength="20" autocomplete="tel" placeholder="01XXXXXXXXX" value="${esc(me.phone || "")}"></div>
          </div>
        </section>
        <section class="s-co-card"><h3><span class="s-num">2</span>${esc(t(delivery ? "Delivery" : "Pickup"))}</h3>
          ${delivery
            ? `<div class="field"><label for="s-a">${esc(t("Delivery address"))}</label><textarea id="s-a" name="address" rows="2" maxlength="500" autocomplete="street-address" placeholder="${esc(t("House, road, area, landmark"))}">${esc(me.address || "")}</textarea></div>`
            : `<p class="s-co-where">${ico("pin", 17)}<span><b>${esc(t("Pick up from {0}", b.name))}</b>${b.address ? `<small>${esc(b.address)}</small>` : ""}</span></p>`}
          ${eta ? `<p class="s-co-where">${ico("clock", 17)}<span>${esc(t(delivery ? "At your door in about {0} min" : "Ready in about {0} min", eta))}</span></p>` : ""}
          <div class="field"><label for="s-o">${esc(t("Note (optional)"))}</label><input id="s-o" name="note" maxlength="200" placeholder="${esc(t(delivery ? "e.g. call when you arrive" : "e.g. extra napkins"))}"></div>
        </section>
        <section class="s-co-card"><h3><span class="s-num">3</span>${esc(t("Payment"))}</h3>
          <div class="s-pay">${pays.map(([k, label], i) => `<label class="s-pay-opt"><input type="radio" name="payment" value="${k}" ${i === 0 ? "checked" : ""}>
            <span class="s-pay-ico">${ico(payIcon[k], 22)}</span><span><b>${esc(t(label))}</b><small>${esc(t(paySub[k]))}</small></span></label>`).join("")}</div>
          ${!pays.length ? `<p class="s-warn">${esc(t("No way to pay is turned on. Please call the restaurant."))}</p>` : ""}
          ${info.pay_online && info.test_mode ? `<small class="muted">${esc(t("Test mode: no real money moves."))}</small>` : ""}
        </section>
      </form>
    </div>
    <aside class="s-co-side">
      <div class="s-co-head"><h3>${esc(t("Your order"))}</h3><button type="button" class="s-link" id="s-edit">${esc(t("Edit basket"))}</button></div>
      <ul class="s-co-lines">${state.cart.map((l) => `<li><span class="s-co-q">${l.quantity}×</span><span>${esc(l.item.name)}${l.variant ? ` (${esc(l.variant.name)})` : ""}
        ${l.modifiers.length ? `<small>+ ${esc(l.modifiers.map((m) => m.name).join(", "))}</small>` : ""}</span><b>${money(l.unit * l.quantity)}</b></li>`).join("")}</ul>
      <div class="s-coupon">${state.coupon && q.coupon
        ? `<span>${ico("tag", 15)} ${esc(q.coupon.code)} · ${esc(q.coupon.name)}</span><button type="button" class="link" id="s-cx">${esc(t("Remove"))}</button>`
        : `<input id="s-code" maxlength="30" placeholder="${esc(t("Coupon code"))}" autocomplete="off" aria-label="${esc(t("Coupon code"))}">
           <button type="button" class="btn" id="s-apply">${esc(t("Apply"))}</button>`}</div>
      ${bill(q)}
      ${short > 0 ? `<p class="s-warn">${esc(t("Add {0} more to reach the minimum order.", money(short)))}</p>` : ""}
      <button form="s-form" class="btn btn-primary g-wide s-place" id="s-place" ${short > 0 || !pays.length ? "disabled" : ""}>${esc(t("Place order"))} · ${money(q.total)}</button>
    </aside>
  </div>`, (sheet) => {
    $("#s-edit", sheet).onclick = () => (sideOn() ? closeSheet() : cartSheet());
    const apply = async () => {
      const code = $("#s-code", sheet).value.trim();
      if (!code) return;
      try {
        await call("/quote/", { method: "POST", body: { ...basketBody(), coupon: code, phone: $("#s-p", sheet).value.trim() } });
      } catch (e) { return toast(e.message, "error"); }
      state.coupon = code;
      save({ me: { ...(saved().me || {}), phone: $("#s-p", sheet).value.trim(), name: $("#s-n", sheet).value.trim() } });
      checkout();
    };
    $("#s-apply", sheet)?.addEventListener("click", apply);
    $("#s-code", sheet)?.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); apply(); } });
    $("#s-cx", sheet)?.addEventListener("click", () => { state.coupon = ""; checkout(); });
    $("#s-form", sheet).onsubmit = async (ev) => {
      ev.preventDefault();
      if (!ev.target.reportValidity()) return;
      const f = new FormData(ev.target);
      const body = { ...basketBody(), name: f.get("name").trim(), phone: f.get("phone").trim(),
        address: (f.get("address") || "").trim(), note: f.get("note").trim(), payment: f.get("payment") };
      const btn = $("#s-place", sheet);
      btn.disabled = true;
      try {
        const out = await call("/orders/", { method: "POST", body: onSite ? { ...body, site: true } : body });
        save({ me: { name: body.name, phone: body.phone, address: body.address || me.address || "" },
          orders: [...(saved().orders || []).slice(-9), { ref: out.ref, code: out.code, at: Date.now() }] });
        state.cart = [];
        location.href = out.redirect_url || `${TRACK}${out.ref}/`;
      } catch (e) {
        toast(e.message, "error");
        btn.disabled = false;
      }
    };
  }, "s-wide");
}

document.addEventListener("click", (ev) => {
  const add = ev.target.closest(".g-add");
  if (!add) return;
  if (add.dataset.offer) {
    const o = (state.info.offers || []).find((x) => x.id === Number(add.dataset.offer));
    return o && addOffer(o);
  }
  const item = state.menu.flatMap((c) => c.items).find((i) => String(i.id) === add.dataset.item);
  if (!item) return;
  if (!item.variants.length && !item.modifier_groups.length) {
    const same = state.cart.find((l) => l.item.id === item.id && !l.notes && !l.modifiers.length);
    if (same) same.quantity = Math.min(20, same.quantity + 1);
    else state.cart.push({ item, variant: null, modifiers: [], quantity: 1, notes: "", unit: Number(item.price) });
    renderCartBar();
    return toast(t("Added: {0}", item.name), "success");
  }
  itemSheet(item);
});
$("#g-cartbar").onclick = cartSheet;

async function store() {
  try {
    state.info = await call("/");
  } catch (e) {
    $("#s-tagline").textContent = "";
    $("#g-main").innerHTML = `<div class="g-empty"><div class="g-big">${ico("search", 44)}</div><p>${esc(e.message)}</p></div>`;
    return;
  }
  brand(state.info);
  if (!onSite) document.title = `${state.info.restaurant.name} · ${t("Order online")}`;
  state.type = saved().type || "takeaway";
  const guest = parseJson(here.me);                                   // signed in on the website: their details
  if (guest) save({ me: { ...(saved().me || {}), name: guest.name || (saved().me || {}).name || "", phone: guest.phone,
    address: guest.address || (saved().me || {}).address || "" } });
  if (wantCoupon) state.coupon = wantCoupon;
  await pickBranch(saved().branch);
}

if (trackRef) track(); else store();
