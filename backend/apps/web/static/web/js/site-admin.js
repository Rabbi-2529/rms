// Root: restaurant websites (theme, colours, letters, own domain) and the theme library.
// A restaurant gets its website when Root turns it on (Restaurants → Manage → Modules & website).
import {
  api, apiAll, boot, confirmBox, esc, formModal, modal, onActions, showError, t as tr, tableHtml, toast,
} from "./core.js";

const page = document.body.dataset.page;
const { content } = await boot({ roles: ["root"] });

const LAYOUTS = [["classic", "Classic: big photo, centred title"], ["modern", "Modern: text beside the photo"],
  ["elegant", "Elegant: fine lines, serif letters"], ["bold", "Bold: strong colour blocks"], ["minimal", "Minimal: lots of white space"],
  ["luxe", "Luxe: dark and gold, full-screen photo"], ["fresh", "Fresh: soft colours, round photo"],
  ["urban", "Urban: black and yellow, loud letters"], ["family", "Family: warm, centred, festive"]];
const FONTS = [["sans", "Clean (sans-serif)"], ["serif", "Classic (serif)"], ["rounded", "Friendly (rounded)"], ["condensed", "Tall (condensed)"]];
const STATUS = { none: ["", "No own domain"], pending: ["warn", "Waiting to connect"], active: ["yes", "Connected"], rejected: ["no", "Not connected"] };
const swatches = (t) => ["primary", "accent", "background", "surface", "text"].map((k) => `<i class="ws-sw" style="background:${t[k]}" title="${k} ${t[k]}"></i>`).join("");

function mini(t, on) {
  return `<button type="button" class="ws-theme ${on ? "active" : ""}" data-theme="${t.id}"
      style="--p:${t.primary};--a:${t.accent};--b:${t.background};--s:${t.surface};--t:${t.text};--r:${Math.min(t.radius, 14)}px">
    <span class="ws-mini">
      <span class="ws-mini-bar"><i></i><i></i><i></i><em></em></span>
      <span class="ws-mini-hero ${t.layout}"><b></b><s></s><u></u></span>
      <span class="ws-mini-cards"><i></i><i></i><i></i></span>
    </span>
    <span class="ws-theme-name" translate="no">${esc(t.name)}</span>
  </button>`;
}

// ------------------------------------------------------------ Websites --
async function websites() {
  const [rows, themes] = await Promise.all([apiAll("/root/websites/"), apiAll("/root/website-themes/")]);
  const active = themes.filter((t) => t.is_active);
  content.innerHTML = `
    <div class="toolbar"><select id="st" style="max-width:220px"><option value="">${esc(tr("All websites"))}</option>
      <option value="pending">${esc(tr("Domains waiting to connect"))}</option><option value="active">${esc(tr("Connected domains"))}</option></select>
      <div class="spacer"></div><a class="btn" href="/app/root/restaurants/">${esc(tr("Turn a website on"))}</a>
      <a class="btn" href="/app/root/website-themes/">${esc(tr("Theme library"))}</a></div>
    <div class="card" id="list"></div>`;
  const draw = () => {
    const st = content.querySelector("#st").value;
    const shown = st ? rows.filter((w) => w.domain_status === st) : rows;
    const list = content.querySelector("#list");
    list.innerHTML = tableHtml([
      { label: "Restaurant", render: (w) => `<strong>${esc(w.restaurant_name)}</strong><div class="small"><a href="${esc(w.urls.domain || w.urls.free || w.urls.path)}" target="_blank" rel="noopener" translate="no">${esc(w.urls.domain || w.urls.free || w.urls.path)}</a></div>` },
      { label: "Website", render: (w) => (!w.website_on ? `<span class="avail no">${esc(tr("Turned off"))}</span>`
        : w.is_published ? `<span class="avail yes">${esc(tr("Live"))}</span>` : `<span class="avail warn">${esc(tr("Not published"))}</span>`) },
      { label: "Theme", render: (w) => `<div class="ws-sws">${swatches(w.look)}</div><span translate="no" class="small">${esc(w.theme_name || "—")}</span>` },
      { label: "Own domain", render: (w) => (w.domain ? `<span translate="no">${esc(w.domain)}</span><div><span class="avail ${STATUS[w.domain_status][0]}">${esc(tr(STATUS[w.domain_status][1]))}</span></div>` : "—") },
      { label: "", cls: "actions", render: (w) => `<button class="btn btn-sm ${w.domain_status === "pending" ? "btn-primary" : ""}" data-act="manage">${esc(tr("Manage"))}</button>` },
    ], shown, tr("No websites yet. Turn one on under Restaurants → Manage → Modules & website."), { search: false });
    onActions(list, shown, { manage: (w) => manage(w, active, themes) });
  };
  content.querySelector("#st").onchange = draw;
  draw();
  const want = Number(new URLSearchParams(location.search).get("restaurant"));
  const w = want && rows.find((x) => x.restaurant === want);
  if (w) manage(w, active, themes);
}

// One dialog for a restaurant's website: theme, colours, letters, own domain.
function manage(w, active, themes) {
  let chosen = w.theme;
  const list = active.some((t) => t.id === w.theme) ? active : [...themes.filter((t) => t.id === w.theme), ...active];
  const dlg = modal({
    title: w.restaurant_name, wide: true,
    body: `
      ${w.website_on ? "" : `<p class="notice danger">${esc(tr("This restaurant's website is turned off. Turn it on under Restaurants → Manage → Modules & website."))}</p>`}
      <h3 class="ws-h">${esc(tr("Theme"))}</h3>
      <div class="ws-themes compact">${list.map((t) => mini(t, t.id === w.theme)).join("")}</div>
      <h3 class="ws-h">${esc(tr("Colours and letters"))}</h3>
      <div class="form-grid">
        <div class="field"><label>${esc(tr("Main colour"))}</label><div class="ws-color"><input type="color" name="primary_color" value="${esc(w.primary_color || w.look.primary)}">
          <label class="small"><input type="checkbox" name="own_primary" ${w.primary_color ? "checked" : ""}> ${esc(tr("Own colour"))}</label></div>
          <span class="help">${esc(tr("Buttons, links and highlights"))}</span></div>
        <div class="field"><label>${esc(tr("Second colour"))}</label><div class="ws-color"><input type="color" name="accent_color" value="${esc(w.accent_color || w.look.accent)}">
          <label class="small"><input type="checkbox" name="own_accent" ${w.accent_color ? "checked" : ""}> ${esc(tr("Own colour"))}</label></div>
          <span class="help">${esc(tr("Announcement strip and small details"))}</span></div>
        <div class="field"><label>${esc(tr("Letters"))}</label><select name="font"><option value="">${esc(tr("Theme's font"))}</option>
          ${FONTS.map(([v, l]) => `<option value="${v}" ${w.font === v ? "selected" : ""}>${esc(tr(l))}</option>`).join("")}</select></div>
      </div>
      <h3 class="ws-h">${esc(tr("Own domain"))}</h3>
      <div class="form-grid">
        <div class="field"><label>${esc(tr("Domain"))}</label><input name="domain" value="${esc(w.domain || "")}" placeholder="www.myrestaurant.com" translate="no">
          <span class="help">${esc(tr("Empty = only the free address"))}${w.urls.free ? ` <span translate="no">(${esc(new URL(w.urls.free).hostname)})</span>` : ""}</span></div>
        <div class="field"><label>${esc(tr("Status"))}</label><select name="domain_status">
          ${["pending", "active", "rejected"].map((st) => `<option value="${st}" ${w.domain_status === st ? "selected" : ""}>${esc(tr(STATUS[st][1]))}</option>`).join("")}</select>
          <span class="help">${esc(tr("Connect it after its DNS points to this server and the https certificate is ready."))}</span></div>
        <div class="field full"><label>${esc(tr("Note to the owner"))}</label><input name="domain_note" value="${esc(w.domain_note || "")}" placeholder="${esc(tr("e.g. The CNAME record is missing."))}"></div>
      </div>`,
    actions: [
      { label: "Cancel" },
      { label: "Save", kind: "primary", onClick: async (d) => {
        const v = (n) => d.querySelector(`[name="${n}"]`);
        const body = {
          theme: chosen,
          primary_color: v("own_primary").checked ? v("primary_color").value : "",
          accent_color: v("own_accent").checked ? v("accent_color").value : "",
          font: v("font").value,
          domain: v("domain").value.trim() || null,
          domain_note: v("domain_note").value.trim(),
        };
        if (body.domain) body.domain_status = v("domain_status").value;
        await api(`/root/websites/${w.id}/`, { method: "PATCH", body });
        toast(tr("Saved."), "success");
        websites().catch(showError);
      } },
    ],
  });
  dlg.querySelectorAll("[data-theme]").forEach((b) => {
    b.onclick = () => {
      chosen = Number(b.dataset.theme);
      dlg.querySelectorAll("[data-theme]").forEach((x) => x.classList.toggle("active", x === b));
    };
  });
  ["primary", "accent"].forEach((k) => {
    dlg.querySelector(`[name="${k}_color"]`).oninput = () => { dlg.querySelector(`[name="own_${k}"]`).checked = true; };
  });
}

// -------------------------------------------------------------- Themes --
async function themesPage() {
  const rows = await apiAll("/root/website-themes/");
  content.innerHTML = `<div class="toolbar"><p class="muted small" style="margin:0">${esc(tr("You choose one of the active themes for each restaurant's website under Restaurant websites."))}</p>
    <div class="spacer"></div><a class="btn" href="/app/root/websites/">${esc(tr("Websites"))}</a><button class="btn btn-primary" id="new">+ ${esc(tr("New theme"))}</button></div>
    <div class="card" id="list"></div>`;
  const list = content.querySelector("#list");
  list.innerHTML = tableHtml([
    { label: "Theme", render: (t) => `<strong translate="no">${esc(t.name)}</strong>${t.is_default ? ` <span class="badge blue">${esc(tr("default"))}</span>` : ""}<div class="muted small">${esc(t.description)}</div>` },
    { label: "Look", render: (t) => `<div class="ws-sws">${swatches(t)}</div><div class="muted small">${esc(tr((LAYOUTS.find((l) => l[0] === t.layout) || [, t.layout])[1]))}</div>` },
    { label: "Used by", cls: "num", render: (t) => t.in_use },
    { label: "Status", render: (t) => (t.is_active ? `<span class="avail yes">${esc(tr("Active"))}</span>` : `<span class="avail no">${esc(tr("Off"))}</span>`) },
    { label: "", cls: "actions", render: (t) => `<button class="btn btn-sm" data-act="edit">Edit</button>${t.in_use ? "" : `<button class="btn btn-sm btn-danger" data-act="del">Delete</button>`}` },
  ], rows, tr("No themes yet."), { search: false });
  content.querySelector("#new").onclick = () => editTheme(null);
  onActions(list, rows, {
    edit: (t) => editTheme(t),
    del: async (t) => {
      if (!(await confirmBox(tr("Delete the theme {0}?", t.name), { danger: true, ok: "Delete" }))) return;
      await api(`/root/website-themes/${t.id}/`, { method: "DELETE" });
      themesPage().catch(showError);
    },
  });
}

function editTheme(t) {
  const fields = [
    { name: "name", label: "Name", required: true }, { name: "sort_order", label: "Order", type: "number", min: 0 },
    { name: "description", label: "Description", full: true },
    { name: "layout", label: "Layout", type: "select", options: LAYOUTS.map(([value, label]) => ({ value, label: tr(label) })) },
    { name: "font", label: "Letters", type: "select", options: FONTS.map(([value, label]) => ({ value, label: tr(label) })) },
    { name: "primary", label: "Main colour", type: "color" }, { name: "accent", label: "Second colour", type: "color" },
    { name: "background", label: "Page background", type: "color" }, { name: "surface", label: "Soft panels", type: "color" },
    { name: "text", label: "Text colour", type: "color" }, { name: "radius", label: "Corner roundness (0-28 px)", type: "number", min: 0 },
    { name: "is_active", label: "Active (can be chosen)", type: "checkbox" }, { name: "is_default", label: "Default for new websites", type: "checkbox" },
  ];
  formModal({
    title: t ? tr("Edit theme") : tr("New theme"), fields, wide: true,
    values: t || { layout: "classic", font: "sans", primary: "#c2410c", accent: "#f59e0b", background: "#ffffff", surface: "#fff7ed", text: "#1f2937", radius: 14, is_active: true, sort_order: 10 },
    onSubmit: async (d, dlg) => {
      await api(t ? `/root/website-themes/${t.id}/` : "/root/website-themes/", { method: t ? "PATCH" : "POST", body: d });
      dlg.closeModal(); toast(tr("Theme saved."), "success"); themesPage().catch(showError);
    },
  });
}

(page === "root-website-themes" ? themesPage : websites)().catch(showError);
