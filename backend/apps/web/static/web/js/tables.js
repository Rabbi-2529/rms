// Tables page: floor areas and tables of the current branch.
import { api, apiAll, badge, boot, confirmBox, esc, formModal, modal, onActions, showError, tableHtml, toast } from "./core.js";

const { content, branch } = await boot({ roles: ["owner", "manager"], needsBranch: true });

async function load() {
  const [areas, tables] = await Promise.all([apiAll("/floor-areas/"), apiAll("/tables/")]);
  content.innerHTML = `
    <p class="muted" style="margin-top:0">Tables of <strong>${esc(branch.name)}</strong>. Status changes by itself when orders open and close.</p>
    <div class="grid" style="grid-template-columns: 320px minmax(0,1fr)">
      <section class="card">
        <div class="card-head"><h2>Areas</h2><div class="actions"><button class="btn btn-sm btn-primary" id="new-area">+ Area</button></div></div>
        <div id="areas"></div>
      </section>
      <section class="card">
        <div class="card-head"><h2>Tables</h2><div class="actions">
          <button class="btn btn-sm" id="qr-sheet">QR codes to print</button>
          <button class="btn btn-sm" id="bulk">+ Add several</button>
          <button class="btn btn-sm btn-primary" id="new-table">+ Table</button></div></div>
        <div id="tables"></div>
      </section>
    </div>`;
  const areaOptions = [{ value: "", label: "No area" }, ...areas.map((a) => ({ value: a.id, label: a.name }))];

  const areaBox = content.querySelector("#areas");
  areaBox.innerHTML = tableHtml([
    { label: "Area", render: (a) => `<strong>${esc(a.name)}</strong>` },
    { label: "Tables", cls: "num", render: (a) => tables.filter((t) => t.area === a.id).length },
    { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-danger" data-act="del">×</button>` },
  ], areas, "No areas. Optional: Ground floor, Rooftop…");
  const editArea = (a) => formModal({
    title: a ? `Edit ${a.name}` : "New area",
    fields: [{ name: "name", label: "Name", required: true }, { name: "sort_order", label: "Sort order", type: "number", min: 0 },
      { name: "is_active", label: "Active", type: "checkbox" }],
    values: a || { sort_order: 0, is_active: true },
    onSubmit: async (d) => { await api(a ? `/floor-areas/${a.id}/` : "/floor-areas/", { method: a ? "PATCH" : "POST", body: d }); load(); },
  });
  onActions(areaBox, areas, {
    edit: editArea,
    del: async (a) => {
      if (!(await confirmBox(`Delete area ${a.name}? Its tables stay, without an area.`, { danger: true, ok: "Delete" }))) return;
      await api(`/floor-areas/${a.id}/`, { method: "DELETE" });
      load();
    },
  });
  content.querySelector("#new-area").onclick = () => editArea(null);

  const tableFields = [
    { name: "name", label: "Table name / number", required: true },
    { name: "capacity", label: "Seats", type: "number", min: 1 },
    { name: "area", label: "Area", type: "select", options: areaOptions, nullable: true },
    { name: "sort_order", label: "Sort order", type: "number", min: 0 },
    { name: "is_active", label: "In use", type: "checkbox" },
  ];
  const editTable = (t) => formModal({
    title: t ? `Edit table ${t.name}` : "New table", fields: tableFields,
    values: t || { capacity: 4, sort_order: 0, is_active: true },
    onSubmit: async (d) => {
      d.area = d.area ? Number(d.area) : null;
      await api(t ? `/tables/${t.id}/` : "/tables/", { method: t ? "PATCH" : "POST", body: d });
      toast("Table saved.", "success");
      load();
    },
  });
  const tableBox = content.querySelector("#tables");
  tableBox.innerHTML = tableHtml([
    { label: "Table", render: (t) => `<strong>${esc(t.name)}</strong>` },
    { label: "Area", render: (t) => esc(t.area_name || "—") },
    { label: "Seats", cls: "num", render: (t) => t.capacity },
    { label: "Status", render: (t) => `${badge(t.status)} ${t.is_active ? "" : badge("inactive", "not in use")}` },
    { label: "Open orders", render: (t) => t.open_orders.map((o) => `#${esc(o.number)}`).join(", ") || "—" },
    { label: "", cls: "actions", render: (t) => `
      ${t.status !== "occupied" ? `<select data-status class="btn-sm" style="width:auto">
        ${["free", "reserved", "cleaning"].map((s) => `<option ${s === t.status ? "selected" : ""}>${s}</option>`).join("")}</select>` : ""}
      <button class="btn btn-sm" data-act="qr">QR</button>
      <button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-danger" data-act="del">×</button>` },
  ], tables, "No tables yet.");
  onActions(tableBox, tables, {
    qr: (t) => qrDialog(t),
    edit: editTable,
    del: async (t) => {
      if (!(await confirmBox(`Delete table ${t.name}?`, { danger: true, ok: "Delete" }))) return;
      await api(`/tables/${t.id}/`, { method: "DELETE" });
      load();
    },
  });
  tableBox.querySelectorAll("[data-status]").forEach((sel) => {
    sel.onchange = async () => {
      const t = tables[Number(sel.closest("[data-i]").dataset.i)];
      try { await api(`/tables/${t.id}/set-status/`, { method: "POST", body: { status: sel.value } }); toast(`${t.name}: ${sel.value}`, "success"); } catch (e) { showError(e); }
      load();
    };
  });
  content.querySelector("#new-table").onclick = () => editTable(null);
  content.querySelector("#qr-sheet").onclick = () => printQrSheet().catch(showError);
  content.querySelector("#bulk").onclick = () => formModal({
    title: "Add several tables",
    intro: "Creates tables named with a prefix and numbers, e.g. T1 … T10.",
    fields: [{ name: "prefix", label: "Prefix", value: "T" }, { name: "from", label: "From number", type: "number", min: 1, value: 1 },
      { name: "to", label: "To number", type: "number", min: 1, value: 10 }, { name: "capacity", label: "Seats each", type: "number", min: 1, value: 4 },
      { name: "area", label: "Area", type: "select", options: areaOptions }],
    submit: "Create",
    onSubmit: async (d) => {
      const from = Number(d.from), to = Number(d.to);
      if (!(to >= from) || to - from > 100) throw new Error("Choose a range of at most 100 tables.");
      const existing = new Set(tables.map((t) => t.name.toLowerCase()));
      let made = 0;
      for (let n = from; n <= to; n++) {
        const name = `${d.prefix}${n}`;
        if (existing.has(name.toLowerCase())) continue;
        await api("/tables/", { method: "POST", body: { name, capacity: Number(d.capacity), area: d.area ? Number(d.area) : null, sort_order: n } });
        made++;
      }
      toast(`${made} table(s) created.`, "success");
      load();
    },
  });
}
load().catch(showError);


// ------------------------------------------------------------ QR codes --
// Guests scan the code on their table to see the menu, order and call a waiter (Settings → POS: guest ordering).
async function qrDialog(t) {
  const { tables } = await api("/tables/qr-codes/", { query: { search: t.name } });
  const one = tables.find((x) => x.id === t.id);
  if (!one) return toast("This table is not in use.", "error");
  const body = document.createElement("div");
  body.className = "qr-one";
  body.innerHTML = `<div class="qr-img">${one.svg}</div>
    <p class="mono small" style="word-break:break-all">${esc(one.url)}</p>
    <p class="muted small">Guests scan this to see the menu, order and call a waiter. A new link stops the printed code from working (use it if a code was copied).</p>`;
  modal({ title: `Table ${t.name} · QR code`, body, actions: [
    { label: "Open guest page", onClick: () => { window.open(one.url, "_blank", "noopener"); return false; } },
    { label: "New link", kind: "danger", onClick: async () => {
      if (!(await confirmBox(`Make a new QR link for ${t.name}? The printed code stops working.`, { danger: true, ok: "New link" }))) return false;
      await api(`/tables/${t.id}/new-qr/`, { method: "POST" });
      toast("New QR link made. Print the code again.", "success");
      return true;
    } },
    { label: "Close" },
  ] });
}

async function printQrSheet() {
  const { restaurant, tables } = await api("/tables/qr-codes/");
  if (!tables.length) return toast("No tables in use.", "error");
  const w = window.open("", "_blank", "width=900,height=700");
  if (!w) return toast("Allow pop-ups to print.", "error");
  w.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>QR codes · ${esc(restaurant)}</title>
    <style>body{font-family:system-ui,"Noto Sans Bengali","Nirmala UI",sans-serif;margin:0;padding:16px}
    .grid{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
    .card{border:1.5px dashed #94a3b8;border-radius:14px;padding:16px;text-align:center;break-inside:avoid}
    .card h1{font-size:15px;margin:0;color:#334155}.card h2{font-size:30px;margin:4px 0 6px}
    .card svg{width:170px;height:170px}.card p{margin:6px 0 0;font-size:13px;color:#334155}
    .card small{color:#64748b}@media print{body{padding:0}}</style></head><body><div class="grid">
    ${tables.map((t) => `<div class="card"><h1>${esc(restaurant)}</h1><h2>${esc(t.name)}</h2>${t.svg}
      <p><strong>Scan to see the menu and order</strong></p><p>মেনু দেখতে ও অর্ডার করতে স্ক্যান করুন</p>
      <small>${esc(t.branch)}${t.area ? ` · ${esc(t.area)}` : ""}</small></div>`).join("")}
    </div></body></html>`);
  w.document.close();
  w.focus();
  setTimeout(() => w.print(), 300);
}
