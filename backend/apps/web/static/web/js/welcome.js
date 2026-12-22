// Onboarding wizard (TB6): restaurant -> branch -> menu -> tables -> staff. Every step can be skipped.
import { api, apiAll, boot, esc, store, t as tr, toast } from "./core.js";

const { content } = await boot({ roles: ["owner"] });
const STEPS = [["restaurant", "Restaurant"], ["branch", "Branch"], ["menu", "Menu"], ["tables", "Tables"], ["staff", "Staff"]];
const KEY = "rms_welcome_step";
let step = Math.min(Number(localStorage.getItem(KEY) || 0), STEPS.length);
const [r, branches] = await Promise.all([api("/restaurant/"), apiAll("/branches/")]);
const main = branches.find((b) => b.is_main) || branches[0];
if (main && !store.branch) store.branch = main.id;

const ROLES = [["manager", "Manager"], ["cashier", "Cashier"], ["waiter", "Waiter"], ["chef", "Chef"], ["rider", "Delivery rider"], ["storekeeper", "Storekeeper"], ["accountant", "Accountant"]];

function row(cells) {
  const div = document.createElement("div");
  div.className = "inline-row wz-row";
  div.innerHTML = cells + `<button type="button" class="btn btn-sm btn-ghost" title="${esc(tr("Remove"))}">×</button>`;
  div.querySelector("button").onclick = () => div.remove();
  return div;
}

const PANES = {
  restaurant: () => `
    <p class="muted">${esc(tr("This shows on receipts and your online shop."))}</p>
    <div class="form-grid">
      <div class="field full"><label>${esc(tr("Restaurant name"))} *</label><input name="name" value="${esc(r.name)}" required></div>
      <div class="field"><label>${esc(tr("Phone"))}</label><input name="phone" value="${esc(r.phone || "")}"></div>
      <div class="field"><label>${esc(tr("Currency"))}</label><input name="currency" value="${esc(r.currency || "BDT")}" maxlength="3"></div>
      <div class="field"><label>${esc(tr("VAT / BIN number"))}</label><input name="vat_number" value="${esc(r.vat_number || "")}"></div>
      <div class="field"><label>${esc(tr("Time zone"))}</label><input name="timezone" value="${esc(r.timezone || "Asia/Dhaka")}"></div>
      <div class="field full"><label>${esc(tr("Address"))}</label><textarea name="address" rows="2">${esc(r.address || "")}</textarea></div>
    </div>`,
  branch: () => `
    <p class="muted">${esc(tr("Your first branch. Add more later from Branches (as your plan allows)."))}</p>
    <div class="form-grid">
      <div class="field full"><label>${esc(tr("Branch name"))} *</label><input name="name" value="${esc(main?.name || "")}" required></div>
      <div class="field"><label>${esc(tr("Phone"))}</label><input name="phone" value="${esc(main?.phone || "")}"></div>
      <div class="field full"><label>${esc(tr("Address"))}</label><textarea name="address" rows="2">${esc(main?.address || "")}</textarea></div>
    </div>`,
  menu: () => `
    <p class="muted">${esc(tr("Add a few items now (you can add photos, sizes and recipes later), or import your menu from Excel on the Menu page."))}</p>
    <div id="wz-items"></div>
    <button type="button" class="btn btn-sm" id="wz-add">+ ${esc(tr("Item"))}</button>`,
  tables: () => `
    <p class="muted">${esc(tr("Dine-in tables get their own QR code for ordering. Skip if you only do takeaway or delivery."))}</p>
    <div class="form-grid">
      <div class="field"><label>${esc(tr("How many tables"))}</label><input name="count" type="number" min="0" max="100" value="10"></div>
      <div class="field"><label>${esc(tr("Seats each"))}</label><input name="capacity" type="number" min="1" value="4"></div>
      <div class="field"><label>${esc(tr("Name prefix"))}</label><input name="prefix" value="T" maxlength="10"></div>
    </div>`,
  staff: () => `
    <p class="muted">${esc(tr("Give each person their own sign-in. They can set a POS PIN later."))}</p>
    <div id="wz-staff"></div>
    <button type="button" class="btn btn-sm" id="wz-add">+ ${esc(tr("Person"))}</button>`,
};

function addItemRow(c = "", n = "", p = "") {
  content.querySelector("#wz-items").appendChild(row(`<input placeholder="${esc(tr("Category, e.g. Mains"))}" data-k="category" value="${esc(c)}">
    <input placeholder="${esc(tr("Item, e.g. Chicken biryani"))}" data-k="name" value="${esc(n)}">
    <input type="number" step="0.01" min="0" placeholder="${esc(tr("Price"))}" data-k="price" value="${esc(p)}" style="max-width:120px">`));
}
function addStaffRow() {
  content.querySelector("#wz-staff").appendChild(row(`<input placeholder="${esc(tr("Name"))}" data-k="first_name">
    <input placeholder="${esc(tr("Username"))}" data-k="username" autocomplete="off">
    <select data-k="role">${ROLES.map(([k, l]) => `<option value="${k}">${esc(tr(l))}</option>`).join("")}</select>
    <input type="password" placeholder="${esc(tr("Password"))}" data-k="password" autocomplete="new-password">`));
}
const vals = (box) => [...content.querySelectorAll(`${box} .wz-row`)].map((el) =>
  Object.fromEntries([...el.querySelectorAll("[data-k]")].map((i) => [i.dataset.k, i.value.trim()])));
const form = () => Object.fromEntries([...content.querySelectorAll("#wz-body [name]")].map((i) => [i.name, i.value.trim()]));

const SAVE = {
  restaurant: async () => { await api("/restaurant/", { method: "PATCH", body: form() }); },
  branch: async () => { if (main) await api(`/branches/${main.id}/`, { method: "PATCH", body: form() }); },
  menu: async () => {
    const rows = vals("#wz-items").filter((x) => x.name);
    if (!rows.length) return;
    const cats = Object.fromEntries((await apiAll("/menu/categories/")).map((c) => [c.name.toLowerCase(), c.id]));
    for (const x of rows) {
      const cname = x.category || tr("Menu");
      if (!cats[cname.toLowerCase()]) cats[cname.toLowerCase()] = (await api("/menu/categories/", { method: "POST", body: { name: cname, is_active: true } })).id;
      await api("/menu/items/", { method: "POST", body: { name: x.name, category: cats[cname.toLowerCase()], price: x.price || "0", is_active: true } });
    }
    toast(tr("{0} item(s) added.", rows.length), "success");
  },
  tables: async () => {
    const d = form();
    const count = Math.min(Number(d.count) || 0, 100);
    const have = new Set((await apiAll("/tables/")).map((x) => x.name.toLowerCase()));
    let made = 0;
    for (let n = 1; n <= count; n++) {
      const name = `${d.prefix || "T"}${n}`;
      if (have.has(name.toLowerCase())) continue;
      await api("/tables/", { method: "POST", body: { name, capacity: Number(d.capacity) || 4, sort_order: n } });
      made++;
    }
    if (made) toast(tr("{0} table(s) created.", made), "success");
  },
  staff: async () => {
    for (const x of vals("#wz-staff").filter((s) => s.username)) {
      await api("/users/", { method: "POST", body: { ...x, branch: main?.id } });
    }
  },
};

function draw() {
  localStorage.setItem(KEY, String(step));
  if (step >= STEPS.length) {
    content.innerHTML = `<div class="card card-body wz-done"><h2>🎉 ${esc(tr("You are ready"))}</h2>
      <p class="muted">${esc(tr("Open the POS to take your first order, or finish setting up."))}</p>
      <div class="row"><a class="btn btn-primary" href="/app/pos/">${esc(tr("Open the POS"))}</a><a class="btn" href="/app/menu/">${esc(tr("Menu"))}</a>
      <a class="btn" href="/app/settings/">${esc(tr("Settings"))}</a><a class="btn" href="/app/">${esc(tr("Dashboard"))}</a></div></div>`;
    localStorage.removeItem(KEY);
    return;
  }
  const [key, label] = STEPS[step];
  content.innerHTML = `<ol class="wz-steps">${STEPS.map(([k, l], i) => `<li class="${i < step ? "done" : i === step ? "on" : ""}">${esc(tr(l))}</li>`).join("")}</ol>
    <div class="card card-body"><h2>${step + 1}. ${esc(tr(label))}</h2><div id="wz-body">${PANES[key]()}</div>
      <div class="row wz-foot">${step ? `<button class="btn" id="wz-back">${esc(tr("Back"))}</button>` : ""}<span class="spacer"></span>
        <button class="btn btn-ghost" id="wz-skip">${esc(tr("Skip"))}</button><button class="btn btn-primary" id="wz-next">${esc(tr("Save and continue"))}</button></div></div>`;
  if (key === "menu") { addItemRow(tr("Mains")); addItemRow(); addItemRow(tr("Drinks")); content.querySelector("#wz-add").onclick = () => addItemRow(); }
  if (key === "staff") { addStaffRow(); content.querySelector("#wz-add").onclick = addStaffRow; }
  content.querySelector("#wz-back")?.addEventListener("click", () => { step--; draw(); });
  content.querySelector("#wz-skip").onclick = () => { step++; draw(); };
  content.querySelector("#wz-next").onclick = async (e) => {
    e.target.disabled = true;
    try { await SAVE[key](); step++; draw(); } catch (ex) { toast(ex.message, "error"); e.target.disabled = false; }
  };
}
draw();
