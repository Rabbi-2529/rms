// Integrations (TB6): webhooks, SMS / WhatsApp, printers and the print agent, data export.
import {
  api, apiAll, badge, boot, confirmBox, download, dt, esc, formModal, modal, onActions, readForm, formHtml, showError,
  t as tr, tableHtml, toast,
} from "./core.js";

const { user, content, branch } = await boot({ roles: ["owner", "manager"] });
const OWNER = user.role === "owner";
const TABS = [...(OWNER ? [["webhooks", "Webhooks"], ["messaging", "SMS & WhatsApp"]] : []), ["printers", "Printers"],
  ...(OWNER ? [["export", "Data export"]] : [])];
content.innerHTML = `<div class="tabs">${TABS.map(([k, l], i) => `<button class="tab ${i ? "" : "active"}" data-tab="${k}">${esc(tr(l))}</button>`).join("")}</div><div id="pane"></div>`;
const pane = content.querySelector("#pane");
const VIEWS = { webhooks, messaging, printers, export: exportPane };
content.querySelectorAll(".tab").forEach((b) => {
  b.onclick = () => {
    content.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === b));
    VIEWS[b.dataset.tab]().catch(showError);
  };
});
const first = (TABS.find(([k]) => k === location.hash.slice(1)) || TABS[0])[0];
content.querySelector(`.tab[data-tab="${first}"]`).click();

function showSecret(title, secret, text) {
  const b = document.createElement("div");
  b.innerHTML = `<p>${esc(text)}</p><p><input class="mono" readonly value="${esc(secret)}" style="width:100%"></p>
    <p class="notice">${esc(tr("Copy it now: it is not shown again."))}</p>`;
  modal({ title, body: b, actions: [{ label: tr("Copy"), onClick: async () => { await navigator.clipboard?.writeText(secret); toast(tr("Copied."), "success"); return false; } }, { label: tr("Done"), kind: "primary" }] });
  b.querySelector("input").select();
}

// --------------------------------------------------------------- webhooks --
async function webhooks() {
  const events = await api("/webhooks/events/");
  pane.innerHTML = `<div class="toolbar"><p class="muted small" style="margin:0">${esc(tr("Your other systems get a signed POST (JSON) when these things happen. Check the X-RMS-Signature header: sha256 HMAC of timestamp + \".\" + body, with the secret."))}</p>
    <div class="spacer"></div><button class="btn btn-primary" id="new">+ ${esc(tr("Webhook"))}</button></div><div class="card" id="list"></div>`;
  const fields = [{ name: "url", label: "Address (https://…)", required: true, full: true, type: "url" },
    { name: "description", label: "Note", full: true },
    { name: "events", label: "Send when", type: "checkboxes", options: events.map((e) => ({ value: e.key, label: e.label })) },
    { name: "is_active", label: "On", type: "checkbox" }];
  const edit = (w) => formModal({
    title: w ? tr("Edit webhook") : tr("New webhook"), fields, values: w || { events: ["order.paid"], is_active: true },
    onSubmit: async (d) => {
      const saved = await api(w ? `/webhooks/${w.id}/` : "/webhooks/", { method: w ? "PATCH" : "POST", body: d });
      if (!w) showSecret(tr("Webhook secret"), saved.secret, tr("Use this secret to check that requests come from RMS."));
      load();
    },
  });
  async function load() {
    const rows = await api("/webhooks/");
    const box = pane.querySelector("#list");
    box.innerHTML = tableHtml([
      { label: "Address", render: (w) => `<span class="mono small">${esc(w.url)}</span><div class="muted small">${esc(w.description)}</div>` },
      { label: "Events", render: (w) => w.events.map((e) => `<span class="badge">${esc(e)}</span>`).join(" ") },
      { label: "Status", render: (w) => `${badge(w.is_active ? "active" : "inactive")}${w.failures ? ` <span class="small" style="color:var(--danger)">${esc(tr("{0} failed", w.failures))}</span>` : ""}` },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="test">${esc(tr("Test"))}</button><button class="btn btn-sm" data-act="log">${esc(tr("Log"))}</button>
        <button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-ghost" data-act="del">Delete</button>` },
    ], rows, "No webhooks yet.", { search: false });
    onActions(box, rows, {
      edit,
      test: async (w) => {
        const d = await api(`/webhooks/${w.id}/test/`, { method: "POST", body: {} });
        d.status === "success" ? toast(tr("Delivered (answer {0}).", d.response_code), "success") : toast(`${tr("Failed")}: ${d.error}`, "error");
        load();
      },
      log: async (w) => {
        const rows2 = await api(`/webhooks/${w.id}/deliveries/`);
        modal({ title: tr("Deliveries"), wide: true, body: tableHtml([
          { label: "When", render: (d) => dt(d.created_at) }, { label: "Event", render: (d) => esc(d.event) },
          { label: "Status", render: (d) => badge(d.status === "success" ? "active" : d.status === "failed" ? "cancelled" : "orange", tr(d.status)) },
          { label: "Tries", cls: "num", render: (d) => d.attempts },
          { label: "Answer", render: (d) => `${d.response_code ?? "—"} <span class="muted small">${esc(d.error || d.response_body).slice(0, 80)}</span>` },
        ], rows2, "Nothing sent yet.", { search: false }) });
      },
      del: async (w) => {
        if (!(await confirmBox(tr("Delete this webhook?"), { danger: true, ok: "Delete" }))) return;
        await api(`/webhooks/${w.id}/`, { method: "DELETE" });
        load();
      },
    });
  }
  pane.querySelector("#new").onclick = () => edit(null);
  await load();
}

// -------------------------------------------------------------- messaging --
async function messaging() {
  const s = await api("/messaging/");
  const fields = [
    { type: "heading", label: "SMS" },
    { name: "sms_provider", label: "SMS provider", type: "select", options: [{ value: "", label: "Not set (messages only logged)" },
      { value: "ssl_wireless", label: "SSL Wireless" }, { value: "bulksmsbd", label: "BulkSMSBD" }] },
    { name: "sms_sender_id", label: "Sender id / SID" },
    { name: "sms_api_key", label: s.has_sms_key ? "API key / token (saved — type to change)" : "API key / token", type: "password", autocomplete: "off" },
    { type: "heading", label: "WhatsApp (Meta Cloud API)" },
    { name: "whatsapp_phone_id", label: "Phone number id" },
    { name: "whatsapp_token", label: s.has_whatsapp_token ? "Access token (saved — type to change)" : "Access token", type: "password", autocomplete: "off" },
    { name: "whatsapp_template", label: "Template name (optional)", help: "Needed to message people who have not written to you in the last 24 hours" },
    { type: "heading", label: "Automatic messages" },
    { name: "channel", label: "Send by", type: "select", options: [{ value: "sms", label: "SMS" }, { value: "whatsapp", label: "WhatsApp" }] },
    { name: "send_receipt", label: "Bill receipt when paid", type: "checkbox" },
    { name: "send_ready", label: "\"Your order is ready\" for takeaway and delivery", type: "checkbox" },
  ];
  pane.innerHTML = `<div class="card card-body"><p class="muted small">${esc(tr("Keys are stored encrypted and never shown again. Booking reminders and campaigns (Customers) use the same account."))}</p>
    <form id="msg">${formHtml(fields, { ...s, sms_api_key: "", whatsapp_token: "" })}</form>
    <div class="row" style="justify-content:flex-end;gap:8px"><button class="btn" id="test">${esc(tr("Send a test"))}</button><button class="btn btn-primary" id="save">Save</button></div></div>`;
  pane.querySelector("#save").onclick = async () => {
    try {
      const d = readForm(pane.querySelector("#msg"), fields);
      if (!d.sms_api_key) delete d.sms_api_key;
      if (!d.whatsapp_token) delete d.whatsapp_token;
      await api("/messaging/", { method: "PATCH", body: d });
      toast(tr("Saved"), "success");
      messaging();
    } catch (e) { showError(e); }
  };
  pane.querySelector("#test").onclick = () => formModal({
    title: tr("Send a test"), fields: [{ name: "to", label: "Mobile number", required: true, placeholder: "01XXXXXXXXX" },
      { name: "channel", label: "By", type: "select", options: [{ value: "sms", label: "SMS" }, { value: "whatsapp", label: "WhatsApp" }] }],
    submit: "Send",
    onSubmit: async (d) => {
      const r = await api("/messaging/", { method: "POST", body: d });
      r.ok ? toast(tr("Sent."), "success") : toast(`${tr("Failed")}: ${r.error}`, "error");
    },
  });
}

// --------------------------------------------------------------- printers --
async function printers() {
  if (!branch) { pane.innerHTML = `<p class="notice">${esc(tr("Choose a branch at the top first."))}</p>`; return; }
  const [agents, stations, jobs] = await Promise.all([api("/print-agents/"), api("/kitchen-stations/"), api("/print-jobs/").then((r) => r.results || r)]);
  const origin = location.origin;
  pane.innerHTML = `
    <div class="card card-body">
      <h3>${esc(tr("Print agent"))}</h3>
      <p class="muted small">${esc(tr("A small program on a computer in the branch sends kitchen tickets and receipts to the thermal printers. It needs Python 3; copy tools/print_agent.py to that computer and run:"))}</p>
      <pre class="mono small wz-code">python print_agent.py --server ${esc(origin)} --token &lt;TOKEN&gt; [--usb usb1=/dev/usb/lp0]</pre>
      <div id="agents"></div><button class="btn btn-sm" id="add-agent">+ ${esc(tr("Agent"))}</button>
    </div>
    <div class="card card-body" style="margin-top:14px"><div class="row" style="justify-content:space-between"><h3>${esc(tr("Printers"))}</h3>
      <a class="btn btn-sm" href="/app/pos-setup/">${esc(tr("Kitchen stations"))}</a></div>
      <p class="muted small">${esc(tr("Each kitchen station prints its tickets on its printer. Receipts print on the station with code \"receipt\"."))}</p>
      <div id="stations"></div></div>
    <div class="card" style="margin-top:14px"><div class="card-head"><h3>${esc(tr("Print queue"))}</h3></div><div id="jobs"></div></div>`;
  const ab = pane.querySelector("#agents");
  ab.innerHTML = tableHtml([
    { label: "Agent", render: (a) => `<strong>${esc(a.name)}</strong> <span class="muted mono small">${esc(a.token_prefix)}…</span>` },
    { label: "Last seen", render: (a) => (a.last_seen_at ? `${dt(a.last_seen_at)} <span class="muted small">${esc(a.last_ip || "")}</span>` : `<span class="muted">${esc(tr("never"))}</span>`) },
    { label: "Status", render: (a) => badge(a.is_active ? "active" : "inactive") },
    { label: "", cls: "actions", render: (a) => `<button class="btn btn-sm" data-act="toggle">${esc(tr(a.is_active ? "Turn off" : "Turn on"))}</button><button class="btn btn-sm btn-ghost" data-act="del">Delete</button>` },
  ], agents, "No agent yet.", { search: false });
  onActions(ab, agents, {
    toggle: async (a) => { await api(`/print-agents/${a.id}/`, { method: "PATCH", body: { is_active: !a.is_active } }); printers(); },
    del: async (a) => {
      if (!(await confirmBox(tr("Delete {0}? It stops printing at once.", a.name), { danger: true, ok: "Delete" }))) return;
      await api(`/print-agents/${a.id}/`, { method: "DELETE" });
      printers();
    },
  });
  pane.querySelector("#add-agent").onclick = () => formModal({
    title: tr("New print agent"), fields: [{ name: "name", label: "Name", required: true, placeholder: "e.g. Counter PC" }],
    onSubmit: async (d) => {
      const a = await api("/print-agents/", { method: "POST", body: d });
      showSecret(tr("Agent token"), a.token, tr("Give this token to the print agent (--token or RMS_AGENT_TOKEN)."));
      printers();
    },
  });
  const sb = pane.querySelector("#stations");
  sb.innerHTML = tableHtml([
    { label: "Station", render: (s) => `<strong>${esc(s.name)}</strong> <span class="muted mono small">${esc(s.code)}</span>` },
    { label: "Printer", render: (s) => (s.printer_host ? `<span class="mono">${esc(s.printer_host)}:${s.printer_port}</span>` : s.printer_device ? `USB <span class="mono">${esc(s.printer_device)}</span>` : `<span class="muted">${esc(tr("screen only"))}</span>`) },
    { label: "", cls: "actions", render: (s) => (s.printer_host || s.printer_device ? `<button class="btn btn-sm" data-act="test">${esc(tr("Test print"))}</button>` : "") },
  ], stations, "No stations yet.", { search: false });
  onActions(sb, stations, { test: async (s) => { await api("/print-jobs/test/", { method: "POST", body: { station: s.id } }); toast(tr("Test page queued."), "success"); printers(); } });
  const jb = pane.querySelector("#jobs");
  const STATUS = { queued: "orange", sent: "blue", done: "active", failed: "cancelled" };
  jb.innerHTML = tableHtml([
    { label: "When", render: (j) => dt(j.created_at) },
    { label: "Job", render: (j) => `${esc(j.title || j.kind)}<div class="muted small">${esc(j.station_name)}</div>` },
    { label: "Status", render: (j) => `${badge(STATUS[j.status] || j.status, tr(j.status))}${j.error ? `<div class="small" style="color:var(--danger)">${esc(j.error)}</div>` : ""}` },
    { label: "Agent", render: (j) => esc(j.agent_name || "—") },
    { label: "", cls: "actions", render: (j) => (["failed", "done"].includes(j.status) ? `<button class="btn btn-sm" data-act="retry">${esc(tr("Print again"))}</button>` : "") },
  ], jobs.slice(0, 30), "Nothing printed yet.", { search: false });
  onActions(jb, jobs, { retry: async (j) => { await api(`/print-jobs/${j.id}/retry/`, { method: "POST", body: {} }); printers(); } });
}

// ------------------------------------------------------------------ export --
async function exportPane() {
  pane.innerHTML = `<div class="card card-body"><h3>${esc(tr("Download all your data"))}</h3>
    <p class="muted">${esc(tr("A ZIP file with one CSV (Excel-readable) per list: menu, orders, payments, refunds, customers, stock, purchases, expenses, the books and staff. Keep it as your own backup."))}</p>
    <button class="btn btn-primary" id="dl">${esc(tr("Download ZIP"))}</button></div>`;
  pane.querySelector("#dl").onclick = (e) => {
    e.target.disabled = true;
    download("/data-export/", {}, "rms-data.zip").then(() => toast(tr("Downloaded."), "success")).catch(showError).finally(() => { e.target.disabled = false; });
  };
}
