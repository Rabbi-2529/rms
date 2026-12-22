// Public landing page (TB6): prices and self sign-up with a free trial, then the setup wizard.
import { api, esc, homeFor, money, store } from "./core.js";
import { languageSelect, t } from "./i18n.js";

languageSelect(document.getElementById("lang-select"), () => localStorage.setItem("rms_lang_picked", "1"));
if (store.tokens && store.user) {
  const a = document.getElementById("lp-signin");
  a.textContent = t("Open the app");
  a.href = homeFor(store.user);
}

const MODULES = { oms: "POS & orders", inventory: "Stock", accounts: "Accounts", hrm: "Staff & payroll", crm: "Customers", reports: "Reports",
  api: "Online-order integrations", website: "Restaurant website" };
const tick = '<svg class="lp-i" width="16" height="16" aria-hidden="true"><use href="#i-check"/></svg>';

// header: a thin line and shadow once the page scrolls
const nav = document.getElementById("lp-nav");
const onScroll = () => nav?.classList.toggle("scrolled", window.scrollY > 8);
window.addEventListener("scroll", onScroll, { passive: true });
onScroll();
const info = await api("/public/plans/", { auth: false });
let cycle = "monthly";
const box = document.getElementById("lp-plans");
const price = (p) => ({ monthly: p.price_monthly, yearly: p.price_yearly, lifetime: p.price_lifetime }[cycle]);
const per = { monthly: t("/ month"), yearly: t("/ year"), lifetime: t("once") };

function draw() {
  const list = info.plans.filter((p) => price(p) != null);
  box.innerHTML = list.length ? list.map((p) => `<article class="card lp-plan">
      <h3 translate="no">${esc(p.name)}</h3>
      <div class="lp-price">${Number(price(p)) ? `${esc(info.currency)} ${money(price(p))} <small>${esc(per[cycle])}</small>` : esc(t("Free"))}</div>
      ${p.description ? `<p class="muted">${esc(p.description)}</p>` : ""}
      <ul>
        <li>${tick}<span>${p.max_branches ? esc(t("{0} branch(es)", p.max_branches)) : esc(t("Unlimited branches"))}</span></li>
        <li>${tick}<span>${p.max_users ? esc(t("{0} staff accounts", p.max_users)) : esc(t("Unlimited staff"))}</span></li>
        ${(p.modules || []).map((m) => `<li>${tick}<span>${esc(t(MODULES[m] || m))}</span></li>`).join("")}
      </ul>
      <a class="btn btn-primary" href="#signup" data-plan="${esc(p.code)}">${esc(t("Try {0} days free", p.trial_days))}</a>
    </article>`).join("") : `<p class="muted">${esc(t("No plans are sold this way."))}</p>`;
  box.querySelectorAll("[data-plan]").forEach((a) => { a.onclick = () => { document.getElementById("f_plan").value = a.dataset.plan; }; });
}
document.querySelectorAll("#lp-cycle [data-c]").forEach((b) => {
  b.onclick = () => {
    cycle = b.dataset.c;
    document.querySelectorAll("#lp-cycle [data-c]").forEach((x) => x.classList.toggle("active", x === b));
    draw();
  };
});
if (!info.plans.some((p) => p.price_lifetime != null)) document.querySelector('#lp-cycle [data-c="lifetime"]').hidden = true;
draw();

const form = document.getElementById("lp-form");
form.plan.innerHTML = info.plans.map((p) => `<option value="${esc(p.code)}" translate="no">${esc(p.name)} · ${esc(t("{0} days free", p.trial_days))}</option>`).join("");
if (!info.signup_open) { form.hidden = true; document.getElementById("lp-closed").hidden = false; }
const err = document.getElementById("lp-error");
form.onsubmit = async (e) => {
  e.preventDefault();
  err.hidden = true;
  if (!form.reportValidity()) return;
  const btn = document.getElementById("lp-submit");
  btn.disabled = true;
  btn.textContent = t("Creating…");
  const body = Object.fromEntries(new FormData(form).entries());
  body.timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Dhaka";
  try {
    const out = await api("/public/signup/", { method: "POST", auth: false, body });
    store.clear();
    store.tokens = { access: out.access, refresh: out.refresh };
    store.user = out.user;
    location.href = "/app/welcome/";
  } catch (ex) {
    err.textContent = ex.message;
    err.hidden = false;
    btn.disabled = false;
    btn.textContent = t("Create my restaurant");
  }
};
