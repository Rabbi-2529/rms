// POS setup (TB5): fixed reasons, cash counters (one drawer each) and kitchen stations (own KOT printer).
import { api, badge, boot, confirmBox, esc, formModal, onActions, showError, t as tr, tableHtml, toast } from "./core.js";

const { content, branch } = await boot({ roles: ["owner", "manager"], needsBranch: true });
const KINDS = [["cancel", "Cancel order"], ["void", "Remove kitchen item"], ["refund", "Refund"], ["discount", "Discount"]];

content.innerHTML = `
  <div class="tabs"><button class="tab active" data-tab="reasons">${esc(tr("Reasons"))}</button>
    <button class="tab" data-tab="counters">${esc(tr("Cash counters"))}</button>
    <button class="tab" data-tab="stations">${esc(tr("Kitchen stations"))}</button></div>
  <div id="pane"></div>`;
const pane = content.querySelector("#pane");
const TABS = { reasons, counters, stations };
content.querySelectorAll(".tab").forEach((b) => {
  b.onclick = () => {
    content.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === b));
    TABS[b.dataset.tab]().catch(showError);
  };
});
reasons().catch(showError);

// ---------------------------------------------------------------- reasons --
async function reasons() {
  let kind = "cancel";
  pane.innerHTML = `<div class="toolbar"><div class="seg" id="kinds">${KINDS.map(([k, l]) =>
    `<button data-k="${k}" class="${k === kind ? "active" : ""}">${esc(tr(l))}</button>`).join("")}</div>
    <div class="spacer"></div><button class="btn btn-primary" id="new">+ ${esc(tr("Reason"))}</button></div>
    <p class="muted small">${esc(tr("Staff pick from these lists when they cancel, remove a kitchen item, refund or give a discount (they can still type another)."))}</p>
    <div class="card" id="list"></div>`;
  const edit = (r) => formModal({
    title: r ? tr("Edit reason") : tr("New reason"),
    fields: [{ name: "text", label: "Reason", required: true, full: true }, { name: "sort_order", label: "Sort order", type: "number", min: 0 },
      { name: "is_active", label: "In the list", type: "checkbox" }],
    values: r || { is_active: true, sort_order: 0 },
    onSubmit: async (d) => {
      await api(r ? `/reasons/${r.id}/` : "/reasons/", { method: r ? "PATCH" : "POST", body: { ...d, kind } });
      toast(tr("Saved"), "success");
      load();
    },
  });
  async function load() {
    const rows = await api(`/reasons/?kind=${kind}`);
    const box = pane.querySelector("#list");
    box.innerHTML = tableHtml([
      { label: "Reason", render: (r) => `<strong>${esc(r.text)}</strong>` },
      { label: "Order", cls: "num", render: (r) => r.sort_order },
      { label: "Status", render: (r) => (r.is_active ? badge("active", "In the list") : badge("inactive", "Hidden")) },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-ghost" data-act="del">Delete</button>` },
    ], rows, "No reasons yet.", { search: false });
    onActions(box, rows, {
      edit,
      del: async (r) => {
        if (!(await confirmBox(tr("Delete \"{0}\"?", r.text), { danger: true, ok: "Delete" }))) return;
        await api(`/reasons/${r.id}/`, { method: "DELETE" });
        load();
      },
    });
  }
  pane.querySelectorAll("[data-k]").forEach((b) => { b.onclick = () => {
    kind = b.dataset.k;
    pane.querySelectorAll("[data-k]").forEach((x) => x.classList.toggle("active", x === b));
    load().catch(showError);
  }; });
  pane.querySelector("#new").onclick = () => edit(null);
  await load();
}

// --------------------------------------------------------------- counters --
async function counters() {
  pane.innerHTML = `<div class="toolbar"><span class="muted">${esc(tr("Branch"))}: <strong>${esc(branch?.name || "")}</strong></span>
    <div class="spacer"></div><button class="btn btn-primary" id="new">+ ${esc(tr("Counter"))}</button></div>
    <p class="muted small">${esc(tr("With counters, a cashier opens their shift on a counter and counts that drawer. Only one shift can be open per counter. With no counters, each cashier has their own drawer."))}</p>
    <div class="card" id="list"></div>`;
  const edit = (c) => formModal({
    title: c ? tr("Edit counter") : tr("New counter"),
    fields: [{ name: "name", label: "Name", required: true, placeholder: "e.g. Till 1, Front counter" }, { name: "is_active", label: "Active", type: "checkbox" }],
    values: c || { is_active: true },
    onSubmit: async (d) => { await api(c ? `/counters/${c.id}/` : "/counters/", { method: c ? "PATCH" : "POST", body: d }); toast(tr("Saved"), "success"); load(); },
  });
  async function load() {
    const rows = await api("/counters/");
    const box = pane.querySelector("#list");
    box.innerHTML = tableHtml([
      { label: "Counter", render: (c) => `<strong>${esc(c.name)}</strong>` },
      { label: "Open shift", render: (c) => (c.open_shift ? `<span class="live-dot on"></span> ${esc(c.open_shift)}` : `<span class="muted">${esc(tr("free"))}</span>`) },
      { label: "Status", render: (c) => badge(c.is_active ? "active" : "inactive") },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-ghost" data-act="del">Delete</button>` },
    ], rows, "No counters: each cashier uses their own drawer.", { search: false });
    onActions(box, rows, {
      edit,
      del: async (c) => {
        if (!(await confirmBox(tr("Delete {0}? A counter already used can only be turned off.", c.name), { danger: true, ok: "Delete" }))) return;
        await api(`/counters/${c.id}/`, { method: "DELETE" });
        load();
      },
    });
  }
  pane.querySelector("#new").onclick = () => edit(null);
  await load();
}

// --------------------------------------------------------------- stations --
async function stations() {
  pane.innerHTML = `<div class="toolbar"><span class="muted">${esc(tr("Branch"))}: <strong>${esc(branch?.name || "")}</strong></span>
    <div class="spacer"></div><button class="btn btn-primary" id="new">+ ${esc(tr("Station"))}</button></div>
    <p class="muted small">${esc(tr("A menu item's kitchen station is the station code (kitchen, bar, grill…). Its kitchen tickets print on that station's network printer through the print agent."))}</p>
    <div class="card" id="list"></div>`;
  const edit = (s) => formModal({
    title: s ? tr("Edit station") : tr("New station"),
    fields: [
      { name: "name", label: "Name", required: true, placeholder: "e.g. Bar" },
      { name: "code", label: "Code", required: true, placeholder: "bar", help: "Same as the menu item's kitchen station" },
      { name: "printer_host", label: "Printer IP address", placeholder: "192.168.1.50", help: "Leave empty for no printer" },
      { name: "printer_port", label: "Printer port", type: "number", min: 1 },
      { name: "print_copies", label: "Copies", type: "number", min: 1 },
      { name: "is_active", label: "Active", type: "checkbox" },
    ],
    values: s || { printer_port: 9100, print_copies: 1, is_active: true },
    onSubmit: async (d) => {
      d.code = String(d.code || "").trim().toLowerCase();
      await api(s ? `/kitchen-stations/${s.id}/` : "/kitchen-stations/", { method: s ? "PATCH" : "POST", body: d });
      toast(tr("Saved"), "success");
      load();
    },
  });
  async function load() {
    const rows = await api("/kitchen-stations/");
    const box = pane.querySelector("#list");
    box.innerHTML = tableHtml([
      { label: "Station", render: (s) => `<strong>${esc(s.name)}</strong> <span class="muted mono small">${esc(s.code)}</span>` },
      { label: "Printer", render: (s) => (s.printer_host ? `<span class="mono">${esc(s.printer_host)}:${s.printer_port}</span>${s.print_copies > 1 ? ` × ${s.print_copies}` : ""}` : `<span class="muted">${esc(tr("screen only"))}</span>`) },
      { label: "Status", render: (s) => badge(s.is_active ? "active" : "inactive") },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-ghost" data-act="del">Delete</button>` },
    ], rows, "No stations yet: all tickets go to the main kitchen screen.", { search: false });
    onActions(box, rows, {
      edit,
      del: async (s) => {
        if (!(await confirmBox(tr("Delete {0}?", s.name), { danger: true, ok: "Delete" }))) return;
        await api(`/kitchen-stations/${s.id}/`, { method: "DELETE" });
        load();
      },
    });
  }
  pane.querySelector("#new").onclick = () => edit(null);
  await load();
}
