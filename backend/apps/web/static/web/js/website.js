// Website: the restaurant's own public site (owner). Words, pictures, pages, gallery, messages.
// Root turns the website on and sets its theme, colours and domain; the owner sees them here read-only.
import {
  api, apiAll, boot, confirmBox, dt, esc, formHtml, formModal, modal, onActions, readForm, showError, t as tr, tableHtml, toast,
} from "./core.js";

const { content } = await boot({ roles: ["owner"] });

const LAYOUTS = { classic: "Classic", modern: "Modern", elegant: "Elegant", bold: "Bold", minimal: "Minimal",
  luxe: "Luxe", fresh: "Fresh", urban: "Urban", family: "Family" };
const LANG_NAMES = { en: "English", bn: "বাংলা" };
// home page sections: what each one shows
const SECTIONS = {
  hero: ["Big photo or slider", "Title, photos or video, and the order button"],
  offers: ["Today's offers", "Offers shown on the website (Offers page)"],
  popular: ["Popular dishes", "Most ordered dishes, from your sales"],
  featured: ["Favourites", "Dishes you choose below"],
  numbers: ["Numbers", "Years serving, dishes on the menu, happy guests"],
  about: ["About us", "Your story and photo"],
  reviews: ["Guest reviews", "Ratings guests gave through the receipt link"],
  events: ["News & events", "Upcoming events and latest news"],
  team: ["Team / chef", "People from the About & team tab"],
  gallery: ["Gallery", "Photos from the Gallery tab"],
  signup: ["Get offers by SMS", "Guests leave their number and join your Customers"],
  cta: ["Order banner", "“Hungry? Order online” strip"],
  visit: ["Hours & map", "Open now badge, opening hours, address and map"],
};
const FONTS = [["", "Theme's font"], ["sans", "Clean (sans-serif)"], ["serif", "Classic (serif)"], ["rounded", "Friendly (rounded)"], ["condensed", "Tall (condensed)"]];

let site = null;
let platform = {};

content.innerHTML = `
  <div class="ws-top" id="ws-top"></div>
  <div class="tabs">
    <button class="tab active" data-tab="design">${esc(tr("Look & language"))}</button>
    <button class="tab" data-tab="home">${esc(tr("Home page"))}</button>
    <button class="tab" data-tab="about">${esc(tr("About & team"))}</button>
    <button class="tab" data-tab="news">${esc(tr("News & events"))}</button>
    <button class="tab" data-tab="contact">${esc(tr("Contact & marketing"))}</button>
    <button class="tab" data-tab="pages">${esc(tr("Pages"))}</button>
    <button class="tab" data-tab="gallery">${esc(tr("Gallery"))}</button>
    <button class="tab" data-tab="messages">${esc(tr("Messages"))} <b class="nav-count" id="unread" hidden></b></button>
    <button class="tab" data-tab="domain">${esc(tr("Domain"))}</button>
  </div>
  <div id="pane"></div>`;
const pane = content.querySelector("#pane");
const TABS = { design, home, about, news, contact, pages, gallery, messages, domain };
let current = "design";
content.querySelectorAll(".tab").forEach((t) => {
  t.onclick = () => {
    content.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
    current = t.dataset.tab;
    TABS[current]().catch(showError);
  };
});

async function load() {
  [site, platform] = await Promise.all([api("/website/"), api("/platform/").catch(() => ({}))]);
  top();
}

// ------------------------------------------------------------ top bar --
function top() {
  const u = site.urls;
  const live = u.domain || u.free || u.path;
  content.querySelector("#ws-top").innerHTML = `
    <div class="card ws-status ${site.is_published ? "on" : ""}">
      <div class="ws-dot"></div>
      <div class="ws-status-text">
        <strong>${esc(tr(site.is_published ? "Your website is live" : "Your website is not published yet"))}</strong>
        <span class="muted small">${site.is_published
          ? `<a href="${esc(live)}" target="_blank" rel="noopener" translate="no">${esc(live)}</a>`
          : esc(tr("Visitors see “coming soon”. Use Preview to look at it first."))}</span>
      </div>
      <a class="btn" href="${esc(u.preview)}" target="_blank" rel="noopener">👁 ${esc(tr("Preview"))}</a>
      <button class="btn ${site.is_published ? "" : "btn-primary"}" id="publish">${esc(tr(site.is_published ? "Unpublish" : "Publish website"))}</button>
    </div>`;
  content.querySelector("#publish").onclick = async () => {
    if (site.is_published && !(await confirmBox(tr("Take the website offline? Visitors will see “coming soon”."), { ok: tr("Unpublish") }))) return;
    await save({ is_published: !site.is_published }, site.is_published ? "Website unpublished." : "Website published.");
  };
}

async function save(body, msg = "Saved.") {
  site = await api("/website/", { method: "PATCH", body });
  top();
  toast(tr(msg), "success");
  return site;
}

async function picture(field, file) {
  const fd = new FormData();
  fd.append("field", field);
  fd.append("image", file);
  site = await api("/website/picture/", { method: "POST", body: fd });
}

// a picture box: preview + choose + remove
function pictureBox(field, label, hint) {
  const url = site[field];
  return `<div class="ws-pic" data-pic="${field}">
    <div class="ws-pic-img">${url ? `<img src="${esc(url)}" alt="">` : `<span>${esc(tr("No picture"))}</span>`}</div>
    <div><strong>${esc(tr(label))}</strong><p class="muted small">${esc(tr(hint))}</p>
      <label class="btn btn-sm">${esc(tr("Choose picture"))}<input type="file" accept="image/jpeg,image/png,image/webp" hidden></label>
      ${url ? `<button type="button" class="btn btn-sm btn-danger" data-del>${esc(tr("Remove"))}</button>` : ""}</div>
  </div>`;
}
function wirePictures(root, redraw) {
  root.querySelectorAll("[data-pic]").forEach((box) => {
    const field = box.dataset.pic;
    box.querySelector("input[type=file]").onchange = async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      if (f.size > 3 * 1024 * 1024) { toast(tr("Use a picture under 3 MB."), "error"); return; }
      try { await picture(field, f); toast(tr("Picture saved."), "success"); redraw(); } catch (err) { showError(err); }
    };
    box.querySelector("[data-del]")?.addEventListener("click", async () => {
      try { site = await api(`/website/picture/?field=${field}`, { method: "DELETE" }); redraw(); } catch (err) { showError(err); }
    });
  });
}

// ----------------------------------------------------------------- Look --
const FONT_NAMES = Object.fromEntries(FONTS);
function contactLine() {
  const c = [platform.support_phone, platform.support_email].filter(Boolean).join(" · ");
  return c ? ` <span translate="no">${esc(c)}</span>` : "";
}

async function design() {
  const k = site.look;
  pane.innerHTML = `
    <div class="card"><div class="card-head"><h2>${esc(tr("Theme"))}</h2></div>
      <p class="notice">${esc(tr("The platform chooses your website's theme, colours and letters. Ask them if you want a change."))}${contactLine()}</p>
      <div class="ws-look">
        <div class="ws-theme active as-preview" style="--p:${k.primary};--a:${k.accent};--b:${k.background};--s:${k.surface};--t:${k.text};--r:${Math.min(k.radius, 14)}px">
          <span class="ws-mini">
            <span class="ws-mini-bar"><i></i><i></i><i></i><em></em></span>
            <span class="ws-mini-hero ${k.layout}"><b></b><s></s><u></u></span>
            <span class="ws-mini-cards"><i></i><i></i><i></i></span>
          </span>
        </div>
        <dl class="server-list">
          <dt>${esc(tr("Theme"))}</dt><dd translate="no">${esc(site.theme_name || "—")}</dd>
          <dt>${esc(tr("Layout"))}</dt><dd>${esc(tr(LAYOUTS[k.layout] || k.layout))}</dd>
          <dt>${esc(tr("Main colour"))}</dt><dd><span class="ws-sw" style="background:${k.primary}"></span> <code>${esc(k.primary)}</code></dd>
          <dt>${esc(tr("Second colour"))}</dt><dd><span class="ws-sw" style="background:${k.accent}"></span> <code>${esc(k.accent)}</code></dd>
          <dt>${esc(tr("Letters"))}</dt><dd>${esc(tr(FONT_NAMES[k.font] || k.font))}</dd>
        </dl>
      </div>
    </div>
    <div class="card"><div class="card-head"><h2>${esc(tr("Website language"))}</h2></div>
      <form id="look" class="form-grid">
        <div class="field"><label>${esc(tr("Main language"))}</label><select name="language">
          <option value="en" ${site.language === "en" ? "selected" : ""}>English</option><option value="bn" ${site.language === "bn" ? "selected" : ""} translate="no">বাংলা</option></select>
          <span class="help">${esc(tr("For the website's own words: Menu, Contact, Order online…"))}</span></div>
        <div class="field check"><input type="checkbox" id="f_bilingual" name="bilingual" ${site.bilingual ? "checked" : ""}>
          <label for="f_bilingual">${esc(tr("Both languages: visitors can switch between English and Bangla"))}</label></div>
      </form>
      <div id="tr-box"></div>
      <div class="ws-actions"><button class="btn btn-primary" id="save-look">${esc(tr("Save"))}</button></div>
    </div>`;
  const form = pane.querySelector("#look");
  const TEXTS = [["hero_title", "Big title"], ["hero_text", "Short line under it", 2], ["announcement", "Announcement strip"],
    ["about_title", "About us title"], ["about_text", "About us text", 6], ["footer_text", "Footer line"],
    ["seo_title", "Title in search results"], ["seo_description", "Description in search results", 2]];
  const drawTr = () => {
    const on = form.bilingual.checked;
    const other = form.language.value === "en" ? "bn" : "en";
    const box = pane.querySelector("#tr-box");
    box.innerHTML = on ? `<h3 style="margin:18px 0 6px">${esc(tr("Your words in {0}", LANG_NAMES[other]))}</h3>
      <p class="muted small">${esc(tr("Empty = visitors see the main language's words."))}</p>
      <div class="ws-tr">${TEXTS.map(([k, label, rows]) => `<div class="field"><label>${esc(tr(label))}</label>
        ${site[k] ? `<div class="ws-tr-main">${esc(site[k]).slice(0, 220)}</div>` : ""}
        ${rows ? `<textarea name="tr_${k}" rows="${rows}" lang="${other}">${esc(site.i18n?.[k] || "")}</textarea>`
          : `<input name="tr_${k}" lang="${other}" value="${esc(site.i18n?.[k] || "")}">`}</div>`).join("")}</div>` : "";
  };
  form.bilingual.onchange = drawTr;
  form.language.onchange = drawTr;
  drawTr();
  pane.querySelector("#save-look").onclick = async () => {
    try {
      const body = { language: form.language.value, bilingual: form.bilingual.checked };
      if (body.bilingual) body.i18n = Object.fromEntries(TEXTS.map(([k]) => [k, pane.querySelector(`[name="tr_${k}"]`).value.trim()]));
      await save(body);
      design();
    } catch (e) { showError(e); }
  };
}

// other-language fields for the editors of pages, posts, slides and team (only for two-language websites)
function otherFields(names) {
  if (!site.bilingual) return [];
  const other = site.language === "en" ? "bn" : "en";
  return [{ type: "heading", label: tr("In {0}", LANG_NAMES[other]) },
    ...names.map(([name, label, type, rows]) => ({ name: `i18n__${name}`, label, type, rows, full: true }))];
}
function withOther(values) {
  return Object.assign({}, values, Object.fromEntries(Object.entries(values?.i18n || {}).map(([k, v]) => [`i18n__${k}`, v])));
}
function splitOther(data) {
  const i18n = {};
  for (const k of Object.keys(data)) {
    if (k.startsWith("i18n__")) { i18n[k.slice(6)] = data[k]; delete data[k]; }
  }
  if (site.bilingual) data.i18n = i18n;
  return data;
}

// ------------------------------------------------------------ Home page --
async function home() {
  const [menu, slides] = await Promise.all([apiAll("/menu/items/", { is_active: true }).catch(() => []), apiAll("/website/slides/")]);
  const featured = new Set(site.featured_items);
  const fields = [
    { name: "hero_title", label: "Big title", placeholder: "e.g. The best kacchi in Dhaka", full: true },
    { name: "hero_text", label: "Short line under it", type: "textarea", rows: 2 },
    { name: "announcement", label: "Announcement strip", help: "Shown on top of every page, e.g. “20% off every Friday”. Empty = none.", full: true },
    { name: "founded_year", label: "Year you opened", type: "number", min: 1800, nullable: true, help: "For “years serving you”. Empty = not shown." },
    { name: "show_prices", label: "Show prices on the website", type: "checkbox" },
  ];
  const secs = site.home_sections;
  pane.innerHTML = `
    <div class="card"><div class="card-head"><h2>${esc(tr("Home page sections"))}</h2></div>
      <p class="muted small">${esc(tr("Turn sections on or off and drag them into the order you like. A section without anything to show stays hidden."))}</p>
      <ol class="ws-sections" id="secs">${secs.map((x) => `<li draggable="true" data-key="${x.key}" class="${x.on ? "" : "off"}">
        <span class="ws-grip" aria-hidden="true">⋮⋮</span>
        <label class="ws-sec-on"><input type="checkbox" ${x.on ? "checked" : ""}> <strong>${esc(tr(SECTIONS[x.key][0]))}</strong></label>
        <span class="muted small">${esc(tr(SECTIONS[x.key][1]))}</span>
        <span class="ws-sec-move"><button type="button" class="btn btn-sm" data-up aria-label="${esc(tr("Move up"))}">↑</button><button type="button" class="btn btn-sm" data-down aria-label="${esc(tr("Move down"))}">↓</button></span>
      </li>`).join("")}</ol>
      <div class="ws-actions"><button class="btn btn-primary" id="save-secs">${esc(tr("Save sections"))}</button></div>
    </div>
    <div class="card"><div class="card-head"><h2>${esc(tr("Top of the home page"))}</h2>
      <label class="btn btn-sm btn-primary">+ ${esc(tr("Add slider photos"))}<input type="file" id="add-slides" accept="image/jpeg,image/png,image/webp" multiple hidden></label></div>
      <p class="muted small">${esc(tr("Two or more photos turn into a slider. Each photo can have its own title. Wide pictures look best (e.g. 1600 × 900), up to 8."))}</p>
      ${slides.length ? `<div class="ws-slides">${slides.map((x, i) => `<figure class="ws-slide" data-i="${i}"><img src="${esc(x.image)}" alt="">
        <figcaption><strong>${esc(x.title || tr("Big title"))}</strong><span class="muted small">${esc(x.text || "")}</span></figcaption>
        <div class="ws-g-act"><button class="btn btn-sm" data-act="up" ${i ? "" : "disabled"}>←</button><button class="btn btn-sm" data-act="down" ${i < slides.length - 1 ? "" : "disabled"}>→</button>
          <button class="btn btn-sm" data-act="edit">${esc(tr("Edit"))}</button><button class="btn btn-sm btn-danger" data-act="del">×</button></div></figure>`).join("")}</div>`
        : `<div class="ws-pics">${pictureBox("hero_image", "Big photo", "Used when there are no slider photos.")}</div>`}
      <div class="ws-pics" style="margin-top:14px">
        <div class="ws-pic"><div class="ws-pic-img">${site.hero_video ? `<video src="${esc(site.hero_video)}" muted loop autoplay playsinline></video>` : `<span>${esc(tr("No video"))}</span>`}</div>
          <div><strong>${esc(tr("Video (optional)"))}</strong><p class="muted small">${esc(tr("A short silent MP4 or WebM, up to 15 MB. It plays behind the title instead of the photos."))}</p>
            <label class="btn btn-sm">${esc(tr("Choose video"))}<input type="file" id="video" accept="video/mp4,video/webm" hidden></label>
            ${site.hero_video ? `<button type="button" class="btn btn-sm btn-danger" id="video-del">${esc(tr("Remove"))}</button>` : ""}</div></div>
        ${pictureBox("logo", "Logo", "Square works best.")}
      </div>
    </div>
    <div class="card"><form id="f">${formHtml(fields, site)}</form>
      <div class="ws-actions"><button class="btn btn-primary" id="save">${esc(tr("Save"))}</button></div></div>
    <div class="card"><div class="card-head"><h2>${esc(tr("Favourites on the home page"))}</h2></div>
      <p class="muted small">${esc(tr("Tick up to 8 dishes. None ticked = dishes with photos are shown."))}</p>
      <div class="ws-feat">${menu.map((i) => `<label class="ws-feat-item ${featured.has(i.id) ? "on" : ""}">
        <input type="checkbox" value="${i.id}" ${featured.has(i.id) ? "checked" : ""}>
        ${i.image ? `<img src="${esc(i.image)}" alt="">` : `<span class="ws-feat-ph">${esc(i.name.slice(0, 1))}</span>`}<span>${esc(i.name)}</span></label>`).join("")
        || `<p class="muted">${esc(tr("Add dishes under Menu first."))}</p>`}</div>
      <div class="ws-actions"><button class="btn btn-primary" id="save-feat">${esc(tr("Save"))}</button></div>
    </div>`;
  wirePictures(pane, home);
  wireSections(pane.querySelector("#secs"));
  pane.querySelector("#save-secs").onclick = async () => {
    const list = [...pane.querySelectorAll("#secs li")].map((li) => ({ key: li.dataset.key, on: li.querySelector("input").checked }));
    try { await save({ sections: list }, "Sections saved."); } catch (e) { showError(e); }
  };
  pane.querySelector("#add-slides").onchange = async (e) => {
    let n = 0;
    for (const f of [...e.target.files]) {
      if (f.size > 3 * 1024 * 1024) { toast(tr("{0} is bigger than 3 MB.", f.name), "error"); continue; }
      const fd = new FormData();
      fd.append("image", f);
      fd.append("sort_order", String(slides.length + n));
      try { await api("/website/slides/", { method: "POST", body: fd }); n += 1; } catch (err) { showError(err); break; }
    }
    if (n) toast(tr("{0} photo(s) added", n), "success");
    home();
  };
  const move = async (i, d) => {
    const order = slides.map((x) => x.id);
    [order[i], order[i + d]] = [order[i + d], order[i]];
    await Promise.all(order.map((id, k) => api(`/website/slides/${id}/`, { method: "PATCH", body: { sort_order: k } })));
    home();
  };
  onActions(pane.querySelector(".ws-slides") || document.createElement("div"), slides, {
    up: (x) => move(slides.indexOf(x), -1),
    down: (x) => move(slides.indexOf(x), 1),
    edit: (x) => formModal({
      title: tr("Slider photo"), values: withOther(x),
      fields: [{ name: "title", label: "Title", full: true, help: "Empty = the home page's big title" },
        { name: "text", label: "Short line", type: "textarea", rows: 2 },
        ...otherFields([["title", "Title"], ["text", "Short line", "textarea", 2]])],
      onSubmit: async (d, dlg) => { await api(`/website/slides/${x.id}/`, { method: "PATCH", body: splitOther(d) }); dlg.closeModal(); home(); },
    }),
    del: async (x) => {
      if (!(await confirmBox(tr("Delete this photo?"), { danger: true, ok: "Delete" }))) return;
      await api(`/website/slides/${x.id}/`, { method: "DELETE" });
      home();
    },
  });
  pane.querySelector("#video").onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    if (f.size > 15 * 1024 * 1024) { toast(tr("Use a video under 15 MB."), "error"); return; }
    try { await picture("hero_video", f); toast(tr("Video saved."), "success"); home(); } catch (err) { showError(err); }
  };
  pane.querySelector("#video-del")?.addEventListener("click", async () => {
    try { site = await api("/website/picture/?field=hero_video", { method: "DELETE" }); home(); } catch (err) { showError(err); }
  });
  pane.querySelectorAll(".ws-feat input").forEach((c) => {
    c.onchange = () => {
      if (pane.querySelectorAll(".ws-feat input:checked").length > 8) { c.checked = false; toast(tr("Up to 8 dishes."), "error"); }
      c.closest("label").classList.toggle("on", c.checked);
    };
  });
  pane.querySelector("#save").onclick = async () => {
    try { await save(readForm(pane.querySelector("#f"), fields)); } catch (e) { showError(e); }
  };
  pane.querySelector("#save-feat").onclick = async () => {
    try { await save({ featured_items: [...pane.querySelectorAll(".ws-feat input:checked")].map((c) => Number(c.value)) }); } catch (e) { showError(e); }
  };
}

// drag (mouse / touch-pen) or ↑ ↓ buttons (keyboard) to order the home sections
function wireSections(list) {
  let dragged = null;
  list.querySelectorAll("li").forEach((li) => {
    li.querySelector("input").onchange = (e) => li.classList.toggle("off", !e.target.checked);
    li.addEventListener("dragstart", () => { dragged = li; li.classList.add("dragging"); });
    li.addEventListener("dragend", () => { li.classList.remove("dragging"); dragged = null; });
    li.addEventListener("dragover", (e) => {
      e.preventDefault();
      if (!dragged || dragged === li) return;
      const r = li.getBoundingClientRect();
      li.parentNode.insertBefore(dragged, e.clientY < r.top + r.height / 2 ? li : li.nextSibling);
    });
    li.querySelector("[data-up]").onclick = () => { if (li.previousElementSibling) li.parentNode.insertBefore(li, li.previousElementSibling); li.querySelector("[data-up]").focus(); };
    li.querySelector("[data-down]").onclick = () => { if (li.nextElementSibling) li.parentNode.insertBefore(li.nextElementSibling, li); li.querySelector("[data-down]").focus(); };
  });
}

// --------------------------------------------------------- About & team --
async function about() {
  const team = await apiAll("/website/team/");
  const fields = [
    { name: "about_title", label: "Title", placeholder: "Our story" },
    { name: "about_text", label: "Text", type: "textarea", rows: 7, help: "An empty line starts a new paragraph. Start a line with “## ” for a heading or “- ” for a list." },
  ];
  pane.innerHTML = `
    <div class="card"><div class="ws-pics">${pictureBox("about_image", "About us photo", "Your team, kitchen or dining room.")}</div>
      <form id="f" style="margin-top:12px">${formHtml(fields, site)}</form>
      <div class="ws-actions"><button class="btn btn-primary" id="save">${esc(tr("Save"))}</button></div></div>
    <div class="card"><div class="card-head"><h2>${esc(tr("Team"))}</h2><button class="btn btn-sm btn-primary" id="add">+ ${esc(tr("Add person"))}</button></div>
      <p class="muted small">${esc(tr("Your chef and team, shown on the home page (turn on “Team / chef” in Home page sections) and the About page."))}</p>
      ${team.length ? `<div class="ws-team">${team.map((m) => `<figure class="ws-member">
        <div class="ws-member-img">${m.photo ? `<img src="${esc(m.photo)}" alt="">` : `<span>${esc(m.name.slice(0, 1))}</span>`}</div>
        <figcaption><strong>${esc(m.name)}</strong><span class="muted small">${esc(m.role || "")}</span></figcaption>
        <div class="ws-g-act"><button class="btn btn-sm" data-act="edit">${esc(tr("Edit"))}</button><button class="btn btn-sm btn-danger" data-act="del">×</button></div></figure>`).join("")}</div>`
        : `<div class="empty">${esc(tr("No one added yet."))}</div>`}
    </div>`;
  wirePictures(pane, about);
  pane.querySelector("#save").onclick = async () => {
    try { await save(readForm(pane.querySelector("#f"), fields)); } catch (e) { showError(e); }
  };
  pane.querySelector("#add").onclick = () => editMember(null);
  onActions(pane.querySelector(".ws-team") || document.createElement("div"), team, {
    edit: (m) => editMember(m),
    del: async (m) => {
      if (!(await confirmBox(tr("Remove {0} from the website?", m.name), { danger: true, ok: "Delete" }))) return;
      await api(`/website/team/${m.id}/`, { method: "DELETE" });
      about();
    },
  });
}

// a modal form plus an optional picture
function photoModal({ title, fields, values, url, picLabel, picHint, onSave }) {
  const body = document.createElement("form");
  body.innerHTML = `${formHtml(fields, values)}
    <div class="ws-pic" style="margin-top:12px"><div class="ws-pic-img">${url ? `<img src="${esc(url)}" alt="">` : `<span>${esc(tr("No picture"))}</span>`}</div>
      <div><strong>${esc(tr(picLabel))}</strong><p class="muted small">${esc(tr(picHint))}</p>
      <input type="file" id="pimg" accept="image/jpeg,image/png,image/webp">
      ${url ? `<label class="small"><input type="checkbox" id="pdel"> ${esc(tr("Remove the picture"))}</label>` : ""}</div></div>`;
  modal({
    title, body, wide: true,
    actions: [{ label: "Cancel" }, { label: "Save", kind: "primary", onClick: async () => {
      const f = body.querySelector("#pimg").files[0];
      if (f && f.size > 3 * 1024 * 1024) throw new Error(tr("Use a picture under 3 MB."));
      await onSave(readForm(body, fields), f, body.querySelector("#pdel")?.checked);
    } }],
  });
}
async function savePhoto(path, file, remove) {
  if (file) {
    const fd = new FormData();
    fd.append("image", file);
    await api(`${path}photo/`, { method: "POST", body: fd });
  } else if (remove) {
    await api(`${path}photo/`, { method: "DELETE" });
  }
}

function editMember(m) {
  const fields = [
    { name: "name", label: "Name", required: true }, { name: "role", label: "Role", placeholder: "Head chef" },
    { name: "bio", label: "A line about them", type: "textarea", rows: 2 },
    { name: "sort_order", label: "Order", type: "number", min: 0 },
    ...otherFields([["role", "Role"], ["bio", "A line about them", "textarea", 2]]),
  ];
  photoModal({
    title: m ? tr("Edit person") : tr("Add person"), fields, values: withOther(m || { sort_order: 0 }), url: m?.photo,
    picLabel: "Photo", picHint: "Square works best.",
    onSave: async (d, file, remove) => {
      const saved = await api(m ? `/website/team/${m.id}/` : "/website/team/", { method: m ? "PATCH" : "POST", body: splitOther(d) });
      await savePhoto(`/website/team/${saved.id}/`, file, remove);
      toast(tr("Saved."), "success");
      about();
    },
  });
}

// ------------------------------------------------------ News & events --
const local = (iso) => (iso ? iso.slice(0, 16) : "");
async function news() {
  const rows = await apiAll("/website/posts/");
  pane.innerHTML = `<div class="toolbar"><p class="muted small" style="margin:0">${esc(tr("Tell guests what is new: a new dish, live music on Friday, an iftar buffet. They show on the News & events page and on the home page."))}</p>
      <div class="spacer"></div><button class="btn" id="new-event">+ ${esc(tr("New event"))}</button><button class="btn btn-primary" id="new-news">+ ${esc(tr("New news"))}</button></div>
    <div class="card" id="list"></div>`;
  const list = pane.querySelector("#list");
  list.innerHTML = tableHtml([
    { label: "Post", render: (p) => `<strong>${esc(p.title)}</strong><div class="muted small mono">/news/${esc(p.slug)}/</div>` },
    { label: "Kind", render: (p) => (p.kind === "event" ? `🎉 ${esc(tr("Event"))}` : `📰 ${esc(tr("News"))}`) },
    { label: "When", render: (p) => esc(p.kind === "event" && p.starts_at ? dt(p.starts_at) : p.published_on), sort: (p) => p.starts_at || p.published_on },
    { label: "Status", render: (p) => (p.is_published ? `<span class="avail yes">${esc(tr("Shown"))}</span>` : `<span class="avail no">${esc(tr("Hidden"))}</span>`) },
    { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="view">${esc(tr("View"))}</button><button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-danger" data-act="del">Delete</button>` },
  ], rows, tr("Nothing posted yet."), { search: false });
  pane.querySelector("#new-news").onclick = () => editPost(null, "news");
  pane.querySelector("#new-event").onclick = () => editPost(null, "event");
  onActions(list, rows, {
    view: (p) => window.open(`${site.urls.path}news/${p.slug}/?preview=${new URL(site.urls.preview).searchParams.get("preview")}`, "_blank", "noopener"),
    edit: (p) => editPost(p, p.kind),
    del: async (p) => {
      if (!(await confirmBox(tr("Delete {0}?", p.title), { danger: true, ok: "Delete" }))) return;
      await api(`/website/posts/${p.id}/`, { method: "DELETE" });
      news();
    },
  });
}

function editPost(p, kind) {
  const event = kind === "event";
  const fields = [
    { name: "title", label: "Title", required: true, full: true, placeholder: event ? "Live music night" : "Our new summer menu" },
    ...(event ? [
      { name: "starts_at", label: "Starts", type: "datetime-local", required: true },
      { name: "ends_at", label: "Ends (optional)", type: "datetime-local", nullable: true },
      { name: "place", label: "Where", placeholder: "Rooftop, Gulshan branch" },
    ] : [{ name: "published_on", label: "Date", type: "date" }]),
    { name: "summary", label: "Short line", type: "textarea", rows: 2, help: "Shown in lists and when shared on Facebook" },
    { name: "body", label: "Text", type: "textarea", rows: 8, help: "An empty line starts a new paragraph. “## ” starts a heading, “- ” a list line." },
    { name: "slug", label: "Address", help: "Empty = made from the title" },
    { name: "is_published", label: "Shown on the website", type: "checkbox" },
    ...otherFields([["title", "Title"], ["summary", "Short line", "textarea", 2], ["body", "Text", "textarea", 6]]),
  ];
  const values = withOther(p ? { ...p, starts_at: local(p.starts_at), ends_at: local(p.ends_at) } : { is_published: true });
  photoModal({
    title: p ? tr(event ? "Edit event" : "Edit news") : tr(event ? "New event" : "New news"), fields, values, url: p?.image,
    picLabel: "Picture", picHint: "Wide pictures look best. Also used when shared.",
    onSave: async (d, file, remove) => {
      d.kind = kind;
      const saved = await api(p ? `/website/posts/${p.id}/` : "/website/posts/", { method: p ? "PATCH" : "POST", body: splitOther(d) });
      await savePhoto(`/website/posts/${saved.id}/`, file, remove);
      toast(tr("Saved."), "success");
      news();
    },
  });
}

// ------------------------------------------------------------- Contact --
async function contact() {
  const fields = [
    { type: "heading", label: tr("How to reach you") },
    { name: "phone", label: "Phone" }, { name: "email", label: "Email", type: "email" },
    { name: "address", label: "Address", type: "textarea", rows: 2 },
    { name: "map_url", label: "Google Maps link", full: true, placeholder: "https://www.google.com/maps/embed?pb=…",
      help: "Google Maps → your restaurant → Share → Embed a map → copy only the link inside src=\"…\"." },
    { type: "heading", label: tr("Social media") },
    { name: "facebook", label: "Facebook page", type: "url", placeholder: "https://facebook.com/…" },
    { name: "instagram", label: "Instagram", type: "url", placeholder: "https://instagram.com/…" },
    { name: "youtube", label: "YouTube", type: "url" }, { name: "tiktok", label: "TikTok", type: "url" },
    { name: "whatsapp", label: "WhatsApp number", placeholder: "8801700000000", help: "With the country code" },
    { type: "heading", label: tr("Forms") },
    { name: "contact_form", label: "Contact form (messages come to the Messages tab)", type: "checkbox" },
    { name: "bookings", label: "“Book a table” page (bookings go to Customers → Reservations)", type: "checkbox" },
    { type: "heading", label: tr("Bottom of every page") },
    { name: "footer_text", label: "Footer line", full: true, placeholder: "Fresh food, cooked with love since 2015." },
    { name: "floating_buttons", label: "WhatsApp and call buttons on every page", type: "checkbox" },
    { type: "heading", label: tr("Google and Facebook previews") },
    { name: "seo_title", label: "Title in search results", help: "Up to 70 letters" },
    { name: "seo_description", label: "Description in search results", type: "textarea", rows: 2, help: "Up to 160 letters" },
    { type: "heading", label: tr("Marketing") },
    { name: "signup", label: "“Get offers by SMS” sign-up (guests join Customers, ready for campaigns)", type: "checkbox" },
    { name: "accounts", label: "Guest accounts: guests sign in with a code by SMS to see their orders, order again, their points and coupons", type: "checkbox",
      help: site.sms_ready ? "" : "Needs an SMS account: Settings → Messaging." },
    { name: "ga_id", label: "Google Analytics id", placeholder: "G-XXXXXXXXXX", help: "Counts visitors. Works once the website is published." },
    { name: "pixel_id", label: "Facebook Pixel id", placeholder: "123456789012345", help: "For Facebook ads. Works once the website is published." },
  ];
  pane.innerHTML = `<div class="card"><form id="f">${formHtml(fields, site)}</form>
    <p class="muted small">${esc(tr("Search engines also get your menu, offers, opening hours and events in their own format, and every page has a share picture for Facebook and WhatsApp."))}</p>
    <p class="muted small">${esc(tr("Opening hours come from POS setup → Online orders (main branch)."))}</p>
    <div class="ws-actions"><button class="btn btn-primary" id="save">${esc(tr("Save"))}</button></div></div>`;
  pane.querySelector("#save").onclick = async () => {
    try { await save(readForm(pane.querySelector("#f"), fields)); } catch (e) { showError(e); }
  };
}

// --------------------------------------------------------------- Pages --
async function pages() {
  const rows = await apiAll("/website/pages/");
  pane.innerHTML = `<div class="toolbar"><p class="muted small" style="margin:0">${esc(tr("Home, Menu, About us, Gallery, Book a table and Contact are made for you. Add more pages here, e.g. Catering, Events, Careers."))}</p>
      <div class="spacer"></div><button class="btn btn-primary" id="new">+ ${esc(tr("New page"))}</button></div>
    <div class="card" id="list"></div>`;
  const list = pane.querySelector("#list");
  list.innerHTML = tableHtml([
    { label: "Page", render: (p) => `<strong>${esc(p.title)}</strong><div class="muted small mono">/p/${esc(p.slug)}/</div>` },
    { label: "In top menu", render: (p) => (p.in_menu ? "✓" : "—") },
    { label: "Status", render: (p) => (p.is_published ? `<span class="avail yes">${esc(tr("Shown"))}</span>` : `<span class="avail no">${esc(tr("Hidden"))}</span>`) },
    { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="view">${esc(tr("View"))}</button><button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-danger" data-act="del">Delete</button>` },
  ], rows, tr("No extra pages yet."), { search: false });
  pane.querySelector("#new").onclick = () => editPage(null);
  onActions(list, rows, {
    view: (p) => window.open(`${site.urls.path}p/${p.slug}/?preview=${new URL(site.urls.preview).searchParams.get("preview")}`, "_blank", "noopener"),
    edit: (p) => editPage(p),
    del: async (p) => {
      if (!(await confirmBox(tr("Delete the page {0}?", p.title), { danger: true, ok: "Delete" }))) return;
      await api(`/website/pages/${p.id}/`, { method: "DELETE" });
      pages();
    },
  });
}

function editPage(p) {
  const fields = [
    { name: "title", label: "Title", required: true },
    { name: "slug", label: "Address", help: "Empty = made from the title", placeholder: "catering" },
    { name: "body", label: "Text", type: "textarea", rows: 10, help: "An empty line starts a new paragraph. “## ” starts a heading, “- ” a list line." },
    { name: "sort_order", label: "Order in the menu", type: "number", min: 0 },
    { name: "in_menu", label: "Show in the top menu", type: "checkbox" },
    { name: "is_published", label: "Shown on the website", type: "checkbox" },
    ...otherFields([["title", "Title"], ["body", "Text", "textarea", 8]]),
  ];
  const body = document.createElement("form");
  body.innerHTML = `${formHtml(fields, withOther(p || { in_menu: true, is_published: true, sort_order: 0 }))}
    <div class="ws-pic" style="margin-top:12px"><div class="ws-pic-img">${p?.image ? `<img src="${esc(p.image)}" alt="">` : `<span>${esc(tr("No picture"))}</span>`}</div>
      <div><strong>${esc(tr("Picture"))}</strong><p class="muted small">${esc(tr("Optional, shown beside the text."))}</p>
      <input type="file" id="pimg" accept="image/jpeg,image/png,image/webp">
      ${p?.image ? `<label class="small"><input type="checkbox" id="pdel"> ${esc(tr("Remove the picture"))}</label>` : ""}</div></div>`;
  modal({
    title: p ? tr("Edit page") : tr("New page"), body, wide: true,
    actions: [{ label: "Cancel" }, { label: "Save", kind: "primary", onClick: async () => {
      const d = splitOther(readForm(body, fields));
      const saved = await api(p ? `/website/pages/${p.id}/` : "/website/pages/", { method: p ? "PATCH" : "POST", body: d });
      const f = body.querySelector("#pimg").files[0];
      if (f) {
        const fd = new FormData();
        fd.append("image", f);
        await api(`/website/pages/${saved.id}/photo/`, { method: "POST", body: fd });
      } else if (body.querySelector("#pdel")?.checked) {
        await api(`/website/pages/${saved.id}/photo/`, { method: "DELETE" });
      }
      toast(tr("Page saved."), "success");
      pages();
    } }],
  });
}

// ------------------------------------------------------------- Gallery --
async function gallery() {
  const rows = await apiAll("/website/gallery/");
  pane.innerHTML = `<div class="toolbar"><p class="muted small" style="margin:0">${esc(tr("Photos of your food, place and people. JPG, PNG or WebP, up to 3 MB each, at most 60."))}</p>
      <div class="spacer"></div><label class="btn btn-primary">+ ${esc(tr("Add photos"))}<input type="file" id="add" accept="image/jpeg,image/png,image/webp" multiple hidden></label></div>
    ${rows.length ? `<div class="ws-gallery">${rows.map((g, i) => `<figure class="ws-g" data-i="${i}"><img src="${esc(g.image)}" alt="">
      <figcaption>${esc(g.caption || "")}</figcaption>
      <div class="ws-g-act"><button class="btn btn-sm" data-act="caption">${esc(tr("Caption"))}</button><button class="btn btn-sm btn-danger" data-act="del">×</button></div></figure>`).join("")}</div>`
      : `<div class="card"><div class="empty">${esc(tr("No photos yet."))}</div></div>`}`;
  pane.querySelector("#add").onchange = async (e) => {
    const files = [...e.target.files];
    let ok = 0;
    for (const f of files) {
      if (f.size > 3 * 1024 * 1024) { toast(tr("{0} is bigger than 3 MB.", f.name), "error"); continue; }
      const fd = new FormData();
      fd.append("image", f);
      try { await api("/website/gallery/", { method: "POST", body: fd }); ok += 1; } catch (err) { showError(err); break; }
    }
    if (ok) toast(tr("{0} photo(s) added", ok), "success");
    gallery();
  };
  onActions(pane, rows, {
    caption: (g) => formModal({
      title: tr("Caption"), fields: [{ name: "caption", label: "Caption", full: true }], values: g,
      onSubmit: async (d, dlg) => { await api(`/website/gallery/${g.id}/`, { method: "PATCH", body: d }); dlg.closeModal(); gallery(); },
    }),
    del: async (g) => {
      if (!(await confirmBox(tr("Delete this photo?"), { danger: true, ok: "Delete" }))) return;
      await api(`/website/gallery/${g.id}/`, { method: "DELETE" });
      gallery();
    },
  });
}

// ------------------------------------------------------------ Messages --
async function unread() {
  const r = await api("/website/messages/", { is_read: false, page_size: 1 }).catch(() => null);
  const n = r?.count || 0;
  const b = content.querySelector("#unread");
  b.hidden = !n;
  b.textContent = n;
}
async function messages() {
  const rows = await apiAll("/website/messages/");
  pane.innerHTML = `<div class="card" id="list"></div>`;
  const list = pane.querySelector("#list");
  list.innerHTML = tableHtml([
    { label: "When", render: (m) => `${m.is_read ? "" : "🔵 "}${esc(dt(m.created_at))}`, sort: (m) => m.created_at },
    { label: "From", render: (m) => `<strong>${esc(m.name)}</strong><div class="muted small">${m.phone ? `<a href="tel:${esc(m.phone)}">${esc(m.phone)}</a>` : ""} ${m.email ? `<a href="mailto:${esc(m.email)}">${esc(m.email)}</a>` : ""}</div>` },
    { label: "Message", render: (m) => `<div class="ws-msg ${m.is_read ? "" : "new"}">${esc(m.message)}</div>` },
    { label: "", cls: "actions", render: (m) => `${m.is_read ? "" : `<button class="btn btn-sm" data-act="read">${esc(tr("Mark read"))}</button>`}<button class="btn btn-sm btn-danger" data-act="del">Delete</button>` },
  ], rows, tr("No messages yet."), { search: false });
  onActions(list, rows, {
    read: async (m) => { await api(`/website/messages/${m.id}/`, { method: "PATCH", body: { is_read: true } }); messages(); unread(); },
    del: async (m) => {
      if (!(await confirmBox(tr("Delete this message?"), { danger: true, ok: "Delete" }))) return;
      await api(`/website/messages/${m.id}/`, { method: "DELETE" });
      messages();
      unread();
    },
  });
}

// -------------------------------------------------------------- Domain --
async function domain() {
  const u = site.urls;
  const STATUS = { pending: ["warn", "Waiting: the platform will connect it"], active: ["yes", "Connected"], rejected: ["no", "Not connected"] };
  const [cls, label] = STATUS[site.domain_status] || ["", ""];
  pane.innerHTML = `
    <div class="card"><div class="card-head"><h2>${esc(tr("Your website addresses"))}</h2></div>
      <table class="table plain"><tbody>
        ${u.domain ? `<tr><th>${esc(tr("Own domain"))}</th><td><a href="${esc(u.domain)}" target="_blank" rel="noopener" translate="no">${esc(u.domain)}</a></td></tr>` : ""}
        ${u.free ? `<tr><th>${esc(tr("Free address"))}</th><td><a href="${esc(u.free)}" target="_blank" rel="noopener" translate="no">${esc(u.free)}</a></td></tr>` : ""}
        <tr><th>${esc(tr("Platform address"))}</th><td><a href="${esc(u.path)}" target="_blank" rel="noopener" translate="no">${esc(u.path)}</a></td></tr>
      </tbody></table>
    </div>
    <div class="card"><div class="card-head"><h2>${esc(tr("Own domain"))}</h2></div>
      ${site.domain
        ? `<p><code translate="no">${esc(site.domain)}</code> <span class="avail ${cls}">${esc(tr(label))}</span>${site.domain_note ? ` <span class="muted small">— ${esc(site.domain_note)}</span>` : ""}</p>`
        : `<p class="muted">${esc(tr("No own domain"))}</p>`}
      <p class="muted small">${esc(tr("The platform connects your own domain (for example www.myrestaurant.com). Ask them to set it up."))}${contactLine()}</p>
    </div>`;
}

await load().catch(showError);
design().catch(showError);
unread();
