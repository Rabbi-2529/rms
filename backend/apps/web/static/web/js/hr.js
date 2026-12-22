// HR & payroll pages: employees, attendance, roster, leave, HR setup, payroll, and "My HR"
// (self-service check-in / leave / payslips for every staff member).
import {
  api, apiAll, badge, boot, card, confirmBox, dateOnly, esc, formHtml, formModal, modal, money, onActions,
  readForm, showError, tableHtml, toast, today,
} from "./core.js";

const page = document.body.dataset.page;
const HR_PAGES = { hr: 1, "hr-attendance": 1, "hr-roster": 1, "hr-leave": 1 };
const roles = page === "me" ? null : page === "payroll" || page === "hr-setup" ? ["owner", "hr"] : ["owner", "manager", "hr"];
const { user, content, branches } = await boot({ roles });
const HR_ADMIN = ["owner", "hr"].includes(user.role);
const BRANCH_STAFF = !!user.branch;

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
  "November", "December"];
const STATUS = { active: "Active", on_leave: "On long leave", left: "Left" };
const TYPES = { full_time: "Full time", part_time: "Part time", contract: "Contract" };
const PAY = { bank: "Bank transfer", cash: "Cash", mobile: "Mobile wallet" };
const SOURCES = { gps: "App · GPS", qr: "App · QR", device: "Device", manual: "HR" };
const STATE = { present: ["green", "Present"], late: ["orange", "Late"], absent: ["red", "Absent"], leave: ["blue", "On leave"],
  off: ["", "Off"], not_yet: ["", "Not in yet"] };

// ------------------------------------------------------------ shared --
const time = (v) => (v ? new Date(v).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "—");
const hm = (min) => (min ? `${Math.floor(min / 60)}h ${String(min % 60).padStart(2, "0")}m` : "—");
const num = (v) => (Number(v) ? String(Number(v)) : "0");
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const addDays = (s, n) => { const d = new Date(s + "T00:00"); d.setDate(d.getDate() + n); return iso(d); };
const monthLabel = (y, m) => `${MONTHS[m - 1]} ${y}`;
const opts = (list, blank, label = (x) => x.name) =>
  [...(blank !== undefined ? [{ value: "", label: blank }] : []), ...list.map((x) => ({ value: x.id, label: label(x) }))];

const BRANCH_KEY = "rms_hr_branch";
function branchValue() { return BRANCH_STAFF ? undefined : (sessionStorage.getItem(BRANCH_KEY) || "all"); }
function branchSelect() {
  if (BRANCH_STAFF) return `<span class="pill-filter">${esc(user.branch.name)}</span>`;
  const v = branchValue();
  return `<select data-branch style="max-width:200px">
    <option value="all" ${v === "all" ? "selected" : ""}>All branches</option>
    <option value="hq" ${v === "hq" ? "selected" : ""}>Head office</option>
    ${branches.map((b) => `<option value="${b.id}" ${String(b.id) === v ? "selected" : ""}>${esc(b.name)}</option>`).join("")}
  </select>`;
}
function wireBranch(root, onChange) {
  const sel = root.querySelector("[data-branch]");
  if (sel) sel.onchange = () => { sessionStorage.setItem(BRANCH_KEY, sel.value); onChange(); };
}

function tabs(names, onChange, initial) {
  const wrap = document.createElement("div");
  const first = initial && names.some(([k]) => k === initial) ? initial : names[0][0];
  wrap.innerHTML = `<div class="tabs">${names.map(([k, l]) => `<button class="tab ${k === first ? "active" : ""}" data-tab="${k}">${esc(l)}</button>`).join("")}</div><div data-pane></div>`;
  const pane = wrap.querySelector("[data-pane]");
  const show = (key) => {
    wrap.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === key));
    history.replaceState(null, "", `#${key}`);
    pane.innerHTML = `<div class="loading">Loading…</div>`;
    onChange(key, pane).catch(showError);
  };
  wrap.querySelectorAll(".tab").forEach((t) => { t.onclick = () => show(t.dataset.tab); });
  show(first);
  wrap.show = show;
  return wrap;
}

function monthPicker(y, m) {
  return `<input type="month" data-month value="${y}-${String(m).padStart(2, "0")}" style="max-width:170px">`;
}
function readMonth(root) {
  const [y, m] = root.querySelector("[data-month]").value.split("-").map(Number);
  return { year: y, month: m };
}
function downloadCsv(name, rows) {
  const text = rows.map((r) => r.map((c) => `"${String(c ?? "").replaceAll('"', '""')}"`).join(",")).join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

let LISTS = null;
async function lists() {
  if (!LISTS) {
    const [departments, designations, shifts, leaveTypes] = await Promise.all([
      api("/hrm/departments/"), api("/hrm/designations/"), api("/hrm/shifts/"), api("/hrm/leave-types/")]);
    LISTS = { departments, designations, shifts, leaveTypes };
  }
  return LISTS;
}
async function employeesList(query = {}) {
  return apiAll("/hrm/employees/", { branch: branchValue(), ...query });
}

// ------------------------------------------------------------ employees --
async function employeesPage() {
  content.innerHTML = `<div class="toolbar">${branchSelect()}
    <select data-status style="max-width:170px"><option value="">Active & on leave</option><option value="all">Everyone</option>
      <option value="left">Left</option></select>
    <div class="spacer"></div>${HR_ADMIN ? `<a class="btn" href="/app/hr/setup/">HR setup</a>` : ""}
    <button class="btn btn-primary" data-new>+ Employee</button></div><div data-body class="loading">Loading…</div>`;
  const status = content.querySelector("[data-status]");
  status.value = sessionStorage.getItem("rms_hr_status") || "";
  const load = async () => {
    sessionStorage.setItem("rms_hr_status", status.value);
    let rows = await employeesList(status.value && status.value !== "all" ? { status: status.value } : {});
    if (!status.value) rows = rows.filter((e) => e.status !== "left");
    const box = content.querySelector("[data-body]");
    box.className = "";
    const counts = { total: rows.length, hq: rows.filter((e) => !e.branch).length, noSalary: rows.filter((e) => !e.has_salary && e.status !== "left").length };
    box.innerHTML = `<div class="mini-stats"><div><span class="muted small">Employees</span><strong>${counts.total}</strong></div>
      <div><span class="muted small">Head office</span><strong>${counts.hq}</strong></div>
      <div><span class="muted small">With a login</span><strong>${rows.filter((e) => e.user).length}</strong></div>
      <div><span class="muted small">No salary set</span><strong style="color:${counts.noSalary && HR_ADMIN ? "var(--warning)" : "inherit"}">${counts.noSalary}</strong></div></div>` +
      card("", tableHtml([
        { label: "ID", render: (e) => `<span class="mono">${esc(e.code)}</span>`, sort: (e) => e.code },
        { label: "Name", render: (e) => `<a href="#" data-act="open"><strong>${esc(e.full_name)}</strong></a>${e.phone ? `<div class="muted small">${esc(e.phone)}</div>` : ""}`, sort: (e) => e.full_name },
        { label: "Designation", render: (e) => `${esc(e.designation_name || "—")}<div class="muted small">${esc(e.department_name || "")}</div>` },
        { label: "Branch", render: (e) => esc(e.branch_name || "Head office") },
        { label: "Shift", render: (e) => `${esc(e.default_shift_name || "—")}<div class="muted small">${e.weekly_off !== null ? "Off " + WEEKDAYS[e.weekly_off] : "No fixed day off"}</div>` },
        { label: "Joined", render: (e) => dateOnly(e.joining_date), sort: (e) => e.joining_date },
        { label: "Login", render: (e) => (e.username ? esc(e.username) : `<span class="muted">—</span>`) },
        { label: "Status", render: (e) => badge(e.status === "active" ? "active" : e.status === "left" ? "inactive" : "pending", STATUS[e.status]) },
        { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button>` },
      ], rows, "No employees yet. Add your team to plan shifts, take attendance and run payroll."));
    onActions(box, rows, { open: (e) => employeeDetail(e, load), edit: (e) => employeeForm(e, load) });
  };
  wireBranch(content, load);
  status.onchange = () => load().catch(showError);
  content.querySelector("[data-new]").onclick = () => employeeForm(null, load).catch(showError);
  await load();
}

let USERS = null;
async function loginUsers() {
  if (USERS === null) {
    try { USERS = await apiAll("/users/"); } catch { USERS = []; }
  }
  return USERS;
}

async function employeeForm(emp, done) {
  const [{ departments, designations, shifts }, users] = await Promise.all([lists(), loginUsers()]);
  const fields = [
    { type: "heading", label: "Personal" },
    { name: "first_name", label: "First name", required: true },
    { name: "last_name", label: "Last name" },
    { name: "phone", label: "Phone" },
    { name: "email", label: "Email", type: "email" },
    { name: "national_id", label: "National ID" },
    { name: "date_of_birth", label: "Date of birth", type: "date", nullable: true },
    { name: "emergency_contact", label: "Emergency contact", placeholder: "Name and phone" },
    { name: "address", label: "Address", type: "textarea", rows: 2 },
    { type: "heading", label: "Job" },
    { name: "code", label: "Employee ID", placeholder: "Automatic", help: "Leave empty for the next number" },
    ...(BRANCH_STAFF ? [] : [{ name: "branch", label: "Branch", type: "select", nullable: true,
      options: [{ value: "", label: "Head office" }, ...branches.map((b) => ({ value: b.id, label: b.name }))] }]),
    { name: "department", label: "Department", type: "select", nullable: true, options: opts(departments, "—") },
    { name: "designation", label: "Designation", type: "select", nullable: true, options: opts(designations, "—") },
    { name: "employment_type", label: "Employment", type: "select", options: Object.entries(TYPES).map(([value, label]) => ({ value, label })) },
    { name: "joining_date", label: "Joining date", type: "date", required: true },
    { name: "leaving_date", label: "Leaving date", type: "date", nullable: true, help: "Setting it marks the employee as left" },
    { name: "status", label: "Status", type: "select", options: Object.entries(STATUS).map(([value, label]) => ({ value, label })) },
    { name: "default_shift", label: "Usual shift", type: "select", nullable: true, options: opts(shifts.filter((s) => s.is_active), "No fixed shift", (s) => `${s.name} ${s.start_time.slice(0, 5)}–${s.end_time.slice(0, 5)}`) },
    { name: "weekly_off", label: "Weekly day off", type: "select", nullable: true, numeric: true,
      options: [{ value: "", label: "None" }, ...WEEKDAYS.map((label, value) => ({ value, label }))] },
    ...(users.length ? [{ name: "user", label: "Login (for the app)", type: "select", nullable: true,
      help: "Lets them check in and see payslips", options: [{ value: "", label: "No login" },
        ...users.filter((u) => u.role !== "owner").map((u) => ({ value: u.id, label: `${u.username} · ${u.role}` }))] }] : []),
    { name: "device_id", label: "Biometric device ID" },
    { type: "heading", label: "Salary payment" },
    { name: "pay_method", label: "Paid by", type: "select", options: Object.entries(PAY).map(([value, label]) => ({ value, label })) },
    { name: "bank_name", label: "Bank" },
    { name: "bank_account_name", label: "Account name" },
    { name: "bank_account_number", label: "Account number" },
    { name: "notes", label: "Notes", type: "textarea", rows: 2 },
  ];
  const values = emp ? { ...emp, branch: emp.branch ?? "", weekly_off: emp.weekly_off ?? "" }
    : { joining_date: today(), status: "active", employment_type: "full_time", pay_method: "cash", weekly_off: 4,
      branch: !BRANCH_STAFF && !["all", "hq"].includes(branchValue()) ? branchValue() : "" };
  formModal({
    title: emp ? `Edit ${emp.full_name}` : "New employee", fields, values, wide: true, submit: emp ? "Save" : "Add employee",
    onSubmit: async (data) => {
      if (data.weekly_off === undefined) data.weekly_off = null;
      const saved = await api(emp ? `/hrm/employees/${emp.id}/` : "/hrm/employees/", { method: emp ? "PATCH" : "POST", body: data });
      toast(`${saved.full_name} saved (${saved.code})`, "success");
      done();
    },
  });
}

async function employeeDetail(e, done) {
  const year = new Date().getFullYear();
  const [docs, bal, salary] = await Promise.all([
    api(`/hrm/employees/${e.id}/documents/`), api(`/hrm/employees/${e.id}/leave_balance/`, { query: { year } }),
    HR_ADMIN ? api("/payroll/salaries/", { query: { employee: e.id, branch: "all" } }) : Promise.resolve([]),
  ]);
  const s = salary[0];
  const kv = (k, v) => `<div><span class="muted small">${esc(k)}</span><strong>${v || "—"}</strong></div>`;
  const body = document.createElement("div");
  const draw = (docList) => {
    body.innerHTML = `
      <div class="kv-grid" style="margin-bottom:16px">${kv("Employee ID", esc(e.code))}${kv("Designation", esc(e.designation_name))}
        ${kv("Department", esc(e.department_name))}${kv("Branch", esc(e.branch_name || "Head office"))}
        ${kv("Joined", dateOnly(e.joining_date))}${kv("Employment", TYPES[e.employment_type])}${kv("Phone", esc(e.phone))}
        ${kv("Paid by", PAY[e.pay_method] + (e.bank_account_number ? ` · ${esc(e.bank_name)} ${esc(e.bank_account_number)}` : ""))}</div>
      ${HR_ADMIN ? `<h3>Salary</h3>${s ? `<div class="kv-grid" style="margin-bottom:16px">${kv("Basic", money(s.basic))}${kv("Allowances", money(s.allowance_total))}
        ${kv("Gross", money(s.gross))}${kv("Fixed deductions", money(s.deduction_total))}</div>`
        : `<p class="notice warn">No salary structure yet. <a href="/app/payroll/#salaries">Set it in Payroll</a>.</p>`}` : ""}
      <h3>Leave ${year}</h3>
      ${tableHtml([
        { label: "Leave type", render: (b) => `${esc(b.name)}${b.is_paid ? "" : ` <span class="muted small">unpaid</span>`}` },
        { label: "Allowed", cls: "num", render: (b) => (Number(b.allowed) ? num(b.allowed) : "No limit") },
        { label: "Used", cls: "num", render: (b) => num(b.used) },
        { label: "Waiting", cls: "num", render: (b) => num(b.pending) },
        { label: "Left", cls: "num", render: (b) => (b.left === null ? "—" : `<strong>${num(b.left)}</strong>`) },
      ], bal, "No leave types yet.", { plain: true })}
      <h3 style="margin-top:16px">Documents</h3>
      ${tableHtml([
        { label: "Document", render: (d) => `<a href="${esc(d.file)}" target="_blank" rel="noopener">${esc(d.title)}</a>` },
        { label: "Expires", render: (d) => (d.expires_on ? `${dateOnly(d.expires_on)}${d.expires_on < today() ? " " + badge("expired") : ""}` : "—") },
        { label: "", cls: "actions", render: () => `<button class="btn btn-sm btn-ghost" data-act="del">Remove</button>` },
      ], docList, "No documents.", { plain: true })}
      <form data-upload class="toolbar" style="margin-top:10px">
        <input name="title" placeholder="Title, e.g. National ID" required style="max-width:220px">
        <input name="file" type="file" required accept=".pdf,.jpg,.jpeg,.png,.webp,.doc,.docx,.xls,.xlsx" style="max-width:240px">
        <input name="expires_on" type="date" title="Expires on (optional)" style="max-width:160px">
        <button class="btn btn-sm">Upload</button></form>`;
    onActions(body, docList, {
      del: async (d) => {
        if (!(await confirmBox(`Remove "${d.title}"?`, { ok: "Remove", danger: true }))) return;
        await api(`/hrm/employees/${e.id}/documents/${d.id}/`, { method: "DELETE" });
        draw(docList.filter((x) => x !== d));
      },
    });
    body.querySelector("[data-upload]").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      if (!fd.get("expires_on")) fd.delete("expires_on");
      try {
        const doc = await api(`/hrm/employees/${e.id}/documents/`, { method: "POST", body: fd });
        toast("Document uploaded", "success");
        draw([...docList, doc]);
      } catch (err) { showError(err); }
    };
  };
  draw(docs);
  modal({ title: e.full_name, body, wide: true, actions: [{ label: "Close" }, { label: "Edit", kind: "primary", onClick: () => { employeeForm(e, done); } }] });
}

// ------------------------------------------------------------ attendance --
async function attendancePage() {
  const names = [["today", "Daily board"], ["month", "Monthly summary"], ["late", "Late & early"]];
  if (HR_ADMIN) names.push(["import", "Device import"]);
  names.push(["places", "Check-in places"]);
  content.innerHTML = "";
  content.appendChild(tabs(names, (key, pane) => ATT[key](pane), location.hash.slice(1)));
}

const ATT = {
  async today(pane) {
    const date = sessionStorage.getItem("rms_hr_day") || today();
    pane.innerHTML = `<div class="toolbar">${branchSelect()}<input type="date" data-date value="${date}" style="max-width:170px">
      <button class="btn btn-sm" data-prev>‹</button><button class="btn btn-sm" data-next>›</button><button class="btn btn-sm" data-today>Today</button>
      <div class="spacer"></div><button class="btn" data-manual>+ Enter attendance</button></div><div data-body class="loading">Loading…</div>`;
    const go = (d) => { sessionStorage.setItem("rms_hr_day", d); ATT.today(pane).catch(showError); };
    wireBranch(pane, () => go(date));
    pane.querySelector("[data-date]").onchange = (ev) => go(ev.target.value);
    pane.querySelector("[data-prev]").onclick = () => go(addDays(date, -1));
    pane.querySelector("[data-next]").onclick = () => go(addDays(date, 1));
    pane.querySelector("[data-today]").onclick = () => go(today());
    const r = await api("/hrm/attendance/day/", { query: { date, branch: branchValue() } });
    pane.querySelector("[data-manual]").onclick = () => manualForm(null, date, r.rows, () => go(date));
    const c = r.counts;
    const box = pane.querySelector("[data-body]");
    box.className = "";
    box.innerHTML = `<div class="mini-stats" style="grid-template-columns:repeat(5,minmax(0,1fr))">
        <div><span class="muted small">Present</span><strong style="color:var(--success)">${c.present}</strong></div>
        <div><span class="muted small">Late</span><strong style="color:var(--warning)">${c.late}</strong></div>
        <div><span class="muted small">${date < today() ? "Absent" : "Not in yet"}</span><strong style="color:var(--danger)">${c.absent + c.not_yet}</strong></div>
        <div><span class="muted small">On leave</span><strong>${c.leave}</strong></div>
        <div><span class="muted small">Day off / holiday</span><strong>${c.off}</strong></div></div>` +
      card("", tableHtml([
        { label: "Employee", render: (x) => `<strong>${esc(x.name)}</strong><div class="muted small">${esc(x.code)} · ${esc(x.designation || x.branch)}</div>`, sort: (x) => x.name },
        { label: "Plan", render: (x) => `${esc(x.plan)}${x.shift_time ? `<div class="muted small">${x.shift_time}</div>` : ""}` },
        { label: "In", render: (x) => time(x.attendance?.check_in) },
        { label: "Out", render: (x) => time(x.attendance?.check_out) },
        { label: "Worked", cls: "num", render: (x) => hm(x.attendance?.worked_minutes) },
        { label: "Late", cls: "num", render: (x) => (x.attendance?.late_minutes ? `<span style="color:var(--warning)">${x.attendance.late_minutes}m</span>` : "—") },
        { label: "Overtime", cls: "num", render: (x) => hm(x.attendance?.overtime_minutes) },
        { label: "Status", render: (x) => badge(STATE[x.state][0], x.state === "leave" ? x.leave : STATE[x.state][1]) +
          (x.attendance ? ` <span class="muted small">${SOURCES[x.attendance.source]}</span>` : "") },
        { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button>` },
      ], r.rows, "No employees for this day.", { pageLength: 50 }));
    onActions(box, r.rows, { edit: (x) => manualForm(x, date, r.rows, () => go(date)) });
  },

  async month(pane) {
    const now = new Date();
    const saved = sessionStorage.getItem("rms_hr_month");
    const [y, m] = saved ? saved.split("-").map(Number) : [now.getFullYear(), now.getMonth() + 1];
    pane.innerHTML = `<div class="toolbar">${branchSelect()}${monthPicker(y, m)}<div class="spacer"></div>
      <button class="btn" data-csv>Download CSV</button></div><div data-body class="loading">Loading…</div>`;
    const reload = () => ATT.month(pane).catch(showError);
    wireBranch(pane, reload);
    pane.querySelector("[data-month]").onchange = (ev) => { sessionStorage.setItem("rms_hr_month", ev.target.value); reload(); };
    const r = await api("/hrm/attendance/month/", { query: { year: y, month: m, branch: branchValue() } });
    const box = pane.querySelector("[data-body]");
    box.className = "";
    box.innerHTML = card(`${monthLabel(y, m)} · basis of payroll`, tableHtml([
      { label: "Employee", render: (x) => `<strong>${esc(x.name)}</strong><div class="muted small">${esc(x.code)} · ${esc(x.branch)}</div>`, sort: (x) => x.name },
      { label: "Working days", cls: "num", render: (x) => x.working_days },
      { label: "Present", cls: "num", render: (x) => num(x.present) + (x.upcoming ? `<div class="muted small">${x.upcoming} to come</div>` : "") },
      { label: "Absent", cls: "num", render: (x) => (Number(x.absent) ? `<span class="neg">${num(x.absent)}</span>` : "0") },
      { label: "Paid leave", cls: "num", render: (x) => num(x.paid_leave) },
      { label: "Unpaid leave", cls: "num", render: (x) => num(x.unpaid_leave) },
      { label: "Off / holiday", cls: "num", render: (x) => `${x.off_days} / ${x.holidays}` },
      { label: "Late days", cls: "num", render: (x) => x.late_days },
      { label: "Overtime", cls: "num", render: (x) => hm(x.overtime_minutes) },
    ], r.rows, "No employees in this month.", { pageLength: 50 }));
    pane.querySelector("[data-csv]").onclick = () => downloadCsv(`attendance-${y}-${String(m).padStart(2, "0")}.csv`, [
      ["ID", "Name", "Branch", "Working days", "Present", "Absent", "Paid leave", "Unpaid leave", "Days off", "Holidays", "Late days", "Overtime minutes"],
      ...r.rows.map((x) => [x.code, x.name, x.branch, x.working_days, x.present, x.absent, x.paid_leave, x.unpaid_leave, x.off_days, x.holidays, x.late_days, x.overtime_minutes])]);
  },

  async late(pane) {
    const from = sessionStorage.getItem("rms_hr_late_from") || today().slice(0, 8) + "01";
    const to = sessionStorage.getItem("rms_hr_late_to") || today();
    pane.innerHTML = `<div class="toolbar">${branchSelect()}<input type="date" data-from value="${from}" style="max-width:160px">
      <span class="muted">to</span><input type="date" data-to value="${to}" style="max-width:160px">
      <select data-kind style="max-width:170px"><option value="late">Late coming</option><option value="early">Early leaving</option></select></div>
      <div data-body class="loading">Loading…</div>`;
    const kind = pane.querySelector("[data-kind]");
    kind.value = sessionStorage.getItem("rms_hr_late_kind") || "late";
    const reload = () => {
      sessionStorage.setItem("rms_hr_late_from", pane.querySelector("[data-from]").value);
      sessionStorage.setItem("rms_hr_late_to", pane.querySelector("[data-to]").value);
      sessionStorage.setItem("rms_hr_late_kind", kind.value);
      ATT.late(pane).catch(showError);
    };
    wireBranch(pane, reload);
    pane.querySelectorAll("[data-from],[data-to],[data-kind]").forEach((el) => { el.onchange = reload; });
    const rows = await apiAll("/hrm/attendance/", { date_from: from, date_to: to, branch: branchValue(), [kind.value]: "true" });
    const field = kind.value === "late" ? "late_minutes" : "early_leave_minutes";
    const per = {};
    rows.forEach((r) => { (per[r.employee] ||= { name: r.employee_name, code: r.employee_code, days: 0, minutes: 0 }); per[r.employee].days++; per[r.employee].minutes += r[field]; });
    const summary = Object.values(per).sort((a, b) => b.days - a.days);
    const box = pane.querySelector("[data-body]");
    box.className = "";
    box.innerHTML = `<div class="grid grid-2" style="align-items:start">${card("By employee", tableHtml([
        { label: "Employee", render: (x) => `${esc(x.name)} <span class="muted small">${esc(x.code)}</span>` },
        { label: "Days", cls: "num", render: (x) => x.days },
        { label: "Total", cls: "num", render: (x) => hm(x.minutes) },
      ], summary, kind.value === "late" ? "Nobody came late. 🎉" : "Nobody left early.", { plain: true }))}
      ${card("Every day", tableHtml([
        { label: "Date", render: (r) => dateOnly(r.date), sort: (r) => r.date },
        { label: "Employee", render: (r) => esc(r.employee_name) },
        { label: "Shift", render: (r) => esc(r.shift_name || "—") },
        { label: kind.value === "late" ? "In" : "Out", render: (r) => time(kind.value === "late" ? r.check_in : r.check_out) },
        { label: "Minutes", cls: "num", render: (r) => r[field] },
      ], rows, "Nothing in this period."))}</div>`;
  },

  async import(pane) {
    pane.innerHTML = card("Import from a biometric device", `
      <p class="muted">Export the punches from the device as CSV with <strong>device ID, date and time</strong> on each line,
        e.g. <code>17, 2025-03-17 09:02</code>. The first punch of a day is the check-in and the last one the check-out.
        Each employee's <em>Biometric device ID</em> must match the device.</p>
      <form data-form class="form-grid"><div class="field full"><label>Device file (.csv / .txt)</label><input type="file" name="file" accept=".csv,.txt"></div>
        <div class="field full"><label>…or paste the lines</label><textarea name="text" rows="6" placeholder="17,2025-03-17 09:02&#10;17,2025-03-17 17:10"></textarea></div>
        <div class="field full"><button class="btn btn-primary">Import</button></div></form><div data-result></div>`);
    pane.querySelector("[data-form]").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      if (!fd.get("file")?.size) fd.delete("file");
      try {
        const r = await api("/hrm/attendance/import/", { method: "POST", body: fd });
        pane.querySelector("[data-result]").innerHTML = `<div class="notice" style="margin-top:12px">${r.days} attendance day(s) saved.
          ${r.unknown_device_ids.length ? `<br>Unknown device IDs (no employee): <strong>${r.unknown_device_ids.map(esc).join(", ")}</strong>` : ""}
          ${r.bad_lines ? `<br>${r.bad_lines} line(s) could not be read.` : ""}</div>`;
        toast("Device file imported", "success");
      } catch (e) { showError(e); }
    };
  },

  async places(pane) {
    const points = await api("/hrm/check-points/");
    pane.innerHTML = `<p class="muted" style="margin-bottom:14px">Staff check in from the RMS app when they are within the radius of
      their branch (GPS), or by scanning the branch's QR code. Print the code and put it near the entrance.</p>
      <div class="grid grid-2">${points.map((p, i) => card(p.branch_name, `
        <div class="kv-grid" style="grid-template-columns:repeat(2,minmax(0,1fr));margin-bottom:12px">
          <div><span class="muted small">Location</span><strong>${p.latitude ? `${Number(p.latitude).toFixed(5)}, ${Number(p.longitude).toFixed(5)}` : "Not set"}</strong></div>
          <div><span class="muted small">Radius</span><strong>${p.radius_m} m</strong></div>
          <div><span class="muted small">GPS check-in</span><strong>${p.allow_gps ? "On" : "Off"}</strong></div>
          <div><span class="muted small">QR check-in</span><strong>${p.allow_qr ? "On" : "Off"}</strong></div></div>
        <div class="qr-code" data-i="${i}"><span class="muted small">Check-in code</span><code>${esc(p.qr_code)}</code></div>`,
        `<button class="btn btn-sm" data-act="edit" data-i="${i}">Edit</button><button class="btn btn-sm" data-act="print" data-i="${i}">Print code</button>`)).join("")}</div>`;
    onActions(pane, points, {
      edit: (p) => formModal({
        title: `Check-in place · ${p.branch_name}`, values: p,
        intro: "Stand at the branch and press <strong>Use my location</strong>, or type the coordinates from a map.",
        fields: [
          { name: "latitude", label: "Latitude", type: "number", step: "0.000001", nullable: true },
          { name: "longitude", label: "Longitude", type: "number", step: "0.000001", nullable: true },
          { name: "radius_m", label: "Radius (metres)", type: "number", min: 20 },
          { name: "allow_gps", label: "Allow GPS check-in", type: "checkbox" },
          { name: "allow_qr", label: "Allow QR check-in", type: "checkbox" },
          { name: "new_qr", label: "Make a new QR code (the old one stops working)", type: "checkbox", full: true },
        ],
        onSubmit: async (data) => {
          await api("/hrm/check-points/", { method: "PUT", body: { ...data, branch: p.branch } });
          toast("Check-in place saved", "success");
          ATT.places(pane).catch(showError);
        },
      }).querySelector(".modal-foot").prepend(Object.assign(document.createElement("button"), {
        type: "button", className: "btn", textContent: "Use my location",
        onclick: (ev) => locate().then((c) => {
          const f = ev.target.closest("dialog");
          f.querySelector("[name=latitude]").value = c.latitude.toFixed(6);
          f.querySelector("[name=longitude]").value = c.longitude.toFixed(6);
        }).catch(showError),
      })),
      print: (p) => {
        const w = window.open("", "_blank", "width=480,height=600");
        if (!w) return toast("Allow pop-ups to print.", "error");
        w.document.write(`<div style="font-family:system-ui;text-align:center;padding:40px">
          <h2>${esc(p.branch_name)} · staff check-in</h2><p>Open the RMS app → My HR → Check in → enter or scan this code:</p>
          <div style="font:700 28px Consolas,monospace;border:3px solid #111;padding:24px;margin:24px auto;display:inline-block;letter-spacing:2px">${esc(p.qr_code)}</div></div>`);
        w.document.close(); w.focus(); w.print();
      },
    });
  },
};

function locate() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) return reject(new Error("This device cannot share its location. Use the QR code."));
    navigator.geolocation.getCurrentPosition((p) => resolve(p.coords),
      () => reject(new Error("Location was not shared. Allow location for this site, or use the branch QR code.")),
      { enableHighAccuracy: true, timeout: 15000 });
  });
}

function manualForm(row, date, rows, done) {
  const a = row?.attendance;
  const hhmm = (v) => (v ? new Date(v).toTimeString().slice(0, 5) : "");
  const fields = [
    ...(row ? [] : [{ name: "employee", label: "Employee", type: "select", required: true, options: opts(rows.map((x) => ({ id: x.employee, name: `${x.name} (${x.code})` })), "Choose…") }]),
    { name: "date", label: "Date", type: "date", required: true },
    { name: "check_in", label: "Check-in", type: "time", nullable: true, help: "Empty = remove the day" },
    { name: "check_out", label: "Check-out", type: "time", nullable: true, help: "Earlier than check-in = next morning" },
    { name: "note", label: "Note", full: true, placeholder: "Why it was entered by hand" },
  ];
  formModal({
    title: row ? `Attendance · ${row.name}` : "Enter attendance", fields, submit: "Save",
    values: { date, check_in: hhmm(a?.check_in) || row?.shift_time?.slice(0, 5) || "", check_out: hhmm(a?.check_out), note: a?.note || "" },
    onSubmit: async (data) => {
      await api("/hrm/attendance/manual/", { method: "POST", body: { ...data, employee: row ? row.employee : data.employee } });
      toast("Attendance saved", "success");
      done();
    },
  });
}

// ------------------------------------------------------------ roster --
async function rosterPage() {
  const week = sessionStorage.getItem("rms_hr_week") || today();
  content.innerHTML = `<div class="toolbar">${branchSelect()}<button class="btn btn-sm" data-prev>‹ Week</button>
    <input type="date" data-week value="${week}" style="max-width:160px"><button class="btn btn-sm" data-next>Week ›</button>
    <button class="btn btn-sm" data-this>This week</button><div class="spacer"></div>
    <button class="btn" data-copy>Copy last week</button><button class="btn btn-primary" data-save disabled>Save changes</button></div>
    <div data-body class="loading">Loading…</div>`;
  const go = (d) => { sessionStorage.setItem("rms_hr_week", d); rosterPage().catch(showError); };
  wireBranch(content, () => go(week));
  content.querySelector("[data-week]").onchange = (ev) => go(ev.target.value);
  content.querySelector("[data-prev]").onclick = () => go(addDays(week, -7));
  content.querySelector("[data-next]").onclick = () => go(addDays(week, 7));
  content.querySelector("[data-this]").onclick = () => go(today());
  const r = await api("/hrm/roster/", { query: { week, branch: branchValue() } });
  const shiftById = Object.fromEntries(r.shifts.map((s) => [s.id, s]));
  const changes = new Map();
  const saveBtn = content.querySelector("[data-save]");
  content.querySelector("[data-copy]").onclick = async () => {
    if (!(await confirmBox(`Copy the roster of the week before onto the week of ${dateOnly(r.week_start)}? Days already planned this week are replaced.`, { ok: "Copy" }))) return;
    try {
      const res = await api("/hrm/roster/copy-week/", { method: "POST", body: { from_week: addDays(r.week_start, -7), to_week: r.week_start, branch: ["all", "hq"].includes(branchValue()) ? null : branchValue() } });
      toast(`${res.copied} day(s) copied`, "success");
      go(week);
    } catch (e) { showError(e); }
  };
  const cell = (e, d, di) => {
    const value = d.kind === "off" ? "off" : d.kind === "work" ? (d.shift ? String(d.shift) : "work") : d.kind;
    const fixed = d.kind === "holiday" || d.kind === "not_employed";
    const s = shiftById[d.shift];
    return `<td class="roster-cell ${d.kind}${d.custom ? " custom" : ""}" style="${s && /^#[0-9a-f]{3,8}$/i.test(s.color) ? `--shift:${s.color}` : ""}">
      ${fixed ? `<span class="muted small">${esc(d.label)}</span>` : `<select data-e="${e.id}" data-d="${d.date}" data-di="${di}">
        <option value="default">Usual${e.days[di].custom ? "" : " ✓"}</option>
        ${r.shifts.map((x) => `<option value="${x.id}" ${value === String(x.id) && d.custom ? "selected" : ""}>${esc(x.name)} ${x.start_time.slice(0, 5)}</option>`).join("")}
        <option value="off" ${value === "off" && d.custom ? "selected" : ""}>Day off</option></select>
        <div class="muted small">${d.custom ? "" : esc(d.label)}</div>`}</td>`;
  };
  const box = content.querySelector("[data-body]");
  box.className = "";
  box.innerHTML = r.employees.length ? `<section class="card"><div class="card-head"><h2>Week of ${dateOnly(r.week_start)}</h2>
      <div class="actions muted small">“Usual” = the employee's own shift and weekly day off</div></div>
      <div class="table-wrap"><table class="table roster"><thead><tr><th>Employee</th>${r.days.map((d) => {
        const dd = new Date(d + "T00:00");
        return `<th class="${d === today() ? "today" : ""}">${WEEKDAYS[(dd.getDay() + 6) % 7].slice(0, 3)}<div class="muted small">${dd.getDate()} ${MONTHS[dd.getMonth()].slice(0, 3)}</div></th>`;
      }).join("")}</tr></thead>
      <tbody>${r.employees.map((e) => `<tr><td><strong>${esc(e.name)}</strong><div class="muted small">${esc(e.designation || e.branch)}</div></td>
        ${e.days.map((d, di) => cell(e, d, di)).join("")}</tr>`).join("")}</tbody></table></div></section>
      ${r.shifts.length ? "" : `<p class="notice warn" style="margin-top:12px">No shifts yet. <a href="/app/hr/setup/#shifts">Add shifts in HR setup</a>.</p>`}`
    : `<div class="card card-body empty">No employees here. <a href="/app/hr/">Add employees</a> first.</div>`;
  box.querySelectorAll("select[data-e]").forEach((sel) => {
    const original = sel.value;
    sel.addEventListener("change", () => {
      const key = `${sel.dataset.e}|${sel.dataset.d}`;
      if (sel.value === original) changes.delete(key);
      else changes.set(key, sel.value === "default" ? { employee: +sel.dataset.e, date: sel.dataset.d, clear: true }
        : sel.value === "off" ? { employee: +sel.dataset.e, date: sel.dataset.d, is_off: true }
          : { employee: +sel.dataset.e, date: sel.dataset.d, shift: +sel.value });
      sel.closest("td").classList.toggle("changed", changes.has(key));
      saveBtn.disabled = !changes.size;
      saveBtn.textContent = changes.size ? `Save ${changes.size} change(s)` : "Save changes";
    });
  });
  saveBtn.onclick = async () => {
    saveBtn.disabled = true;
    try {
      await api("/hrm/roster/", { method: "POST", body: { entries: [...changes.values()] } });
      toast("Roster saved", "success");
      go(week);
    } catch (e) { showError(e); saveBtn.disabled = false; }
  };
}

// ------------------------------------------------------------ leave --
async function leavePage() {
  const st = sessionStorage.getItem("rms_hr_leave") || "pending";
  content.innerHTML = `<div class="toolbar">${branchSelect()}<select data-status style="max-width:200px">
      <option value="pending">Waiting for approval</option><option value="approved">Approved</option><option value="rejected">Rejected</option>
      <option value="cancelled">Cancelled</option><option value="">All</option></select><div class="spacer"></div>
      <button class="btn btn-primary" data-new>+ Leave for an employee</button></div><div data-body class="loading">Loading…</div>`;
  const sel = content.querySelector("[data-status]");
  sel.value = st;
  const reload = () => leavePage().catch(showError);
  wireBranch(content, reload);
  sel.onchange = () => { sessionStorage.setItem("rms_hr_leave", sel.value); reload(); };
  const [rows, { leaveTypes }] = await Promise.all([apiAll("/hrm/leave/", { status: st, branch: branchValue() }), lists()]);
  content.querySelector("[data-new]").onclick = async () => {
    const emps = (await employeesList()).filter((e) => e.status !== "left");
    leaveForm({ employees: emps, leaveTypes, onSubmit: (data) => api("/hrm/leave/", { method: "POST", body: data }), done: reload });
  };
  const box = content.querySelector("[data-body]");
  box.className = "";
  box.innerHTML = card("", tableHtml([
    { label: "Employee", render: (r) => `<strong>${esc(r.employee_name)}</strong><div class="muted small">${esc(r.branch_name || "Head office")}</div>`, sort: (r) => r.employee_name },
    { label: "Leave", render: (r) => `${esc(r.leave_type_name)}${r.is_paid ? "" : ` <span class="muted small">unpaid</span>`}` },
    { label: "From", render: (r) => dateOnly(r.start_date), sort: (r) => r.start_date },
    { label: "To", render: (r) => dateOnly(r.end_date) },
    { label: "Days", cls: "num", render: (r) => num(r.days) + (r.half_day ? " ½" : "") },
    { label: "Reason", render: (r) => esc(r.reason || "—") + (r.decision_note ? `<div class="muted small">${esc(r.decided_by_name || "")}: ${esc(r.decision_note)}</div>` : "") },
    { label: "Status", render: (r) => badge(r.status, { pending: "Waiting" }[r.status]) },
    { label: "", cls: "actions", render: (r) => r.status === "pending"
      ? `<button class="btn btn-sm btn-primary" data-act="approve">Approve</button><button class="btn btn-sm" data-act="reject">Reject</button>`
      : r.status === "approved" ? `<button class="btn btn-sm btn-ghost" data-act="cancel">Cancel</button>` : "" },
  ], rows, st === "pending" ? "No leave waiting for approval." : "No leave requests."));
  const decide = (r, kind) => formModal({
    title: `${kind === "approve" ? "Approve" : "Reject"} leave · ${r.employee_name}`, submit: kind === "approve" ? "Approve" : "Reject",
    intro: `${esc(r.leave_type_name)}, ${dateOnly(r.start_date)} – ${dateOnly(r.end_date)} (${num(r.days)} day(s))`,
    fields: [{ name: "note", label: "Note", full: true }],
    onSubmit: async (data) => { await api(`/hrm/leave/${r.id}/${kind}/`, { method: "POST", body: data }); toast(`Leave ${kind === "approve" ? "approved" : "rejected"}`, "success"); reload(); },
  });
  onActions(box, rows, {
    approve: (r) => decide(r, "approve"),
    reject: (r) => decide(r, "reject"),
    cancel: async (r) => {
      if (!(await confirmBox(`Cancel ${r.employee_name}'s approved leave? The days count as normal days again.`, { ok: "Cancel leave", danger: true }))) return;
      await api(`/hrm/leave/${r.id}/cancel/`, { method: "POST" });
      reload();
    },
  });
}

function leaveForm({ employees, leaveTypes, onSubmit, done }) {
  const fields = [
    ...(employees ? [{ name: "employee", label: "Employee", type: "select", required: true, options: opts(employees, "Choose…", (e) => `${e.full_name} (${e.code})`) }] : []),
    { name: "leave_type", label: "Leave type", type: "select", required: true, options: opts(leaveTypes.filter((t) => t.is_active), "Choose…", (t) => `${t.name}${t.is_paid ? "" : " (unpaid)"}`) },
    { name: "start_date", label: "From", type: "date", required: true },
    { name: "end_date", label: "To", type: "date", required: true },
    { name: "half_day", label: "Half day (one-day leave only)", type: "checkbox" },
    { name: "reason", label: "Reason", full: true },
  ];
  const dlg = formModal({
    title: "Leave request", fields, values: { start_date: today(), end_date: today() }, submit: "Send",
    intro: "Days off and holidays inside the dates are not counted.",
    onSubmit: async (data) => { const r = await onSubmit(data); toast(`Leave request for ${num(r.days)} day(s) sent`, "success"); done(); },
  });
  const s = dlg.querySelector("[name=start_date]");
  const e = dlg.querySelector("[name=end_date]");
  s.addEventListener("change", () => { if (e.value < s.value) e.value = s.value; });
}

// ------------------------------------------------------------ setup --
async function setupPage() {
  const names = [["shifts", "Shifts"], ["leave", "Leave types"], ["holidays", "Holidays"], ["departments", "Departments"],
    ["designations", "Designations"], ["rules", "Rules"]];
  content.appendChild(tabs(names, (key, pane) => SETUP[key](pane), location.hash.slice(1)));
}

function simpleList({ pane, title, path, columns, fields, values = () => ({}), empty, reload }) {
  return (async () => {
    const rows = await api(path);
    pane.innerHTML = card(title, tableHtml([...columns, { label: "", cls: "actions", render: () =>
      `<button class="btn btn-sm" data-act="edit">Edit</button><button class="btn btn-sm btn-ghost" data-act="del">Delete</button>` }], rows, empty),
    `<button class="btn btn-primary btn-sm" data-new>+ Add</button>`);
    const form = (row) => formModal({
      title: row ? `Edit ${row.name || ""}` : `New · ${title.toLowerCase()}`, fields, values: row || values(),
      onSubmit: async (data) => { await api(row ? `${path}${row.id}/` : path, { method: row ? "PATCH" : "POST", body: data }); LISTS = null; reload(); },
    });
    pane.querySelector("[data-new]").onclick = () => form(null);
    onActions(pane, rows, {
      edit: form,
      del: async (row) => {
        if (!(await confirmBox(`Delete ${row.name}?`, { ok: "Delete", danger: true }))) return;
        await api(`${path}${row.id}/`, { method: "DELETE" });
        LISTS = null;
        reload();
      },
    });
  })();
}

const SETUP = {
  shifts: (pane) => simpleList({
    pane, title: "Shifts", path: "/hrm/shifts/", empty: "No shifts yet, e.g. Morning 08:00–16:00.", reload: () => SETUP.shifts(pane),
    columns: [
      { label: "Shift", render: (s) => `<span class="shift-dot" style="background:${esc(s.color)}"></span> <strong>${esc(s.name)}</strong>${s.is_active ? "" : " " + badge("inactive")}` },
      { label: "Time", render: (s) => `${s.start_time.slice(0, 5)} – ${s.end_time.slice(0, 5)}` },
      { label: "Break", cls: "num", render: (s) => `${s.break_minutes} min` },
      { label: "Paid hours", cls: "num", render: (s) => s.hours },
      { label: "Late after", cls: "num", render: (s) => `${s.grace_minutes} min` },
    ],
    values: () => ({ start_time: "09:00", end_time: "17:00", break_minutes: 60, grace_minutes: 10, color: "#3b82f6", is_active: true }),
    fields: [
      { name: "name", label: "Name", required: true, placeholder: "Morning" },
      { name: "color", label: "Colour", type: "color" },
      { name: "start_time", label: "Starts", type: "time", required: true },
      { name: "end_time", label: "Ends", type: "time", required: true, help: "Earlier than the start = ends next day" },
      { name: "break_minutes", label: "Unpaid break (min)", type: "number", min: 0 },
      { name: "grace_minutes", label: "Not late within (min)", type: "number", min: 0 },
      { name: "is_active", label: "In use", type: "checkbox" },
    ],
  }),
  leave: (pane) => simpleList({
    pane, title: "Leave types", path: "/hrm/leave-types/", empty: "No leave types yet, e.g. Annual, Sick, Casual, Unpaid.", reload: () => SETUP.leave(pane),
    columns: [
      { label: "Leave type", render: (t) => `<strong>${esc(t.name)}</strong>${t.is_active ? "" : " " + badge("inactive")}` },
      { label: "Days a year", cls: "num", render: (t) => (Number(t.days_per_year) ? num(t.days_per_year) : "No limit") },
      { label: "Paid", render: (t) => (t.is_paid ? "Paid" : badge("orange", "Unpaid: cut from salary")) },
    ],
    values: () => ({ days_per_year: 10, is_paid: true, is_active: true }),
    fields: [
      { name: "name", label: "Name", required: true },
      { name: "days_per_year", label: "Days a year", type: "number", step: "0.5", min: 0, help: "0 = no limit" },
      { name: "is_paid", label: "Paid leave", type: "checkbox" },
      { name: "is_active", label: "In use", type: "checkbox" },
    ],
  }),
  holidays: (pane) => simpleList({
    pane, title: "Public holidays (paid)", path: "/hrm/holidays/", empty: "No holidays yet.", reload: () => SETUP.holidays(pane),
    columns: [
      { label: "Date", render: (h) => dateOnly(h.date), sort: (h) => h.date },
      { label: "Holiday", render: (h) => `<strong>${esc(h.name)}</strong>` },
      { label: "Branch", render: (h) => esc(h.branch_name || "All branches") },
    ],
    values: () => ({ date: today(), branch: "" }),
    fields: [
      { name: "date", label: "Date", type: "date", required: true },
      { name: "name", label: "Name", required: true },
      { name: "branch", label: "Branch", type: "select", nullable: true, options: [{ value: "", label: "All branches" }, ...branches.map((b) => ({ value: b.id, label: b.name }))] },
    ],
  }),
  departments: (pane) => simpleList({
    pane, title: "Departments", path: "/hrm/departments/", empty: "No departments yet, e.g. Kitchen, Service, Office.", reload: () => SETUP.departments(pane),
    columns: [{ label: "Department", render: (d) => esc(d.name) }], fields: [{ name: "name", label: "Name", required: true, full: true }],
  }),
  designations: (pane) => simpleList({
    pane, title: "Designations", path: "/hrm/designations/", empty: "No designations yet, e.g. Head chef, Waiter, Cashier.", reload: () => SETUP.designations(pane),
    columns: [{ label: "Designation", render: (d) => esc(d.name) }], fields: [{ name: "name", label: "Name", required: true, full: true }],
  }),
  async rules(pane) {
    const s = await api("/hrm/settings/");
    const fields = [
      { name: "min_overtime_minutes", label: "Overtime counts from (minutes)", type: "number", min: 0, help: "Shorter extra time is ignored" },
      { name: "overtime_multiplier", label: "Overtime rate × hourly basic", type: "number", step: "0.05", min: 1, help: "Used when an employee has no fixed overtime rate" },
      { name: "late_days_per_deduction", label: "Late days per one day's pay cut", type: "number", min: 0, help: "0 = never cut pay for coming late" },
      { name: "half_day_minutes", label: "Half day if worked less than (minutes)", type: "number", min: 0, help: "0 = off" },
    ];
    pane.innerHTML = card("Attendance & payroll rules", `<form data-form>${formHtml(fields, s)}
      <button class="btn btn-primary">Save rules</button></form>
      <p class="muted small" style="margin-top:14px">Hourly basic = monthly basic ÷ days in the month ÷ 8. A day's pay = (basic + allowances) ÷ days in the month.</p>`);
    pane.querySelector("[data-form]").onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        await api("/hrm/settings/", { method: "PATCH", body: readForm(ev.target, fields) });
        toast("Rules saved", "success");
      } catch (e) { showError(e); }
    };
  },
};

// ------------------------------------------------------------ payroll --
async function payrollPage() {
  document.getElementById("branch-switch").hidden = true;
  content.appendChild(tabs([["runs", "Payroll runs"], ["salaries", "Salaries"], ["loans", "Advances & loans"]],
    (key, pane) => PAYROLL[key](pane), location.hash.slice(1)));
}

const PAYROLL = {
  async runs(pane) {
    const runs = await apiAll("/payroll/runs/");
    pane.innerHTML = card("Monthly payroll", tableHtml([
      { label: "Run", render: (r) => `<a href="#" data-act="open"><strong>${esc(r.number)}</strong></a>` },
      { label: "Month", render: (r) => monthLabel(r.year, r.month), sort: (r) => r.year * 100 + r.month },
      { label: "Branch", render: (r) => esc(r.branch_name || "Everyone") },
      { label: "Employees", cls: "num", render: (r) => r.employees },
      { label: "Salary cost", cls: "num", render: (r) => money(r.gross_total) },
      { label: "Deductions", cls: "num", render: (r) => money(r.deduction_total) },
      { label: "Net pay", cls: "num", render: (r) => `<strong>${money(r.net_total)}</strong>` },
      { label: "Status", render: (r) => badge(r.status) + (r.paid_on ? `<div class="muted small">${dateOnly(r.paid_on)}</div>` : "") },
      { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="open">Open</button>` },
    ], runs, "No payroll yet. Start one for last month."), `<button class="btn btn-primary btn-sm" data-new>+ Run payroll</button>`);
    onActions(pane, runs, { open: (r) => openRun(r, pane) });
    pane.querySelector("[data-new]").onclick = () => {
      const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1);
      formModal({
        title: "Run payroll", submit: "Calculate",
        intro: "Payslips are calculated from each employee's salary and the month's attendance, leave, late days and overtime. You can review and adjust them before approving.",
        values: { period: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`, branch: "" },
        fields: [
          { name: "period", label: "Month", type: "month", required: true },
          { name: "branch", label: "For", type: "select", nullable: true, options: [{ value: "", label: "Everyone (all branches and head office)" }, ...branches.map((b) => ({ value: b.id, label: b.name }))] },
          { name: "note", label: "Note" },
        ],
        onSubmit: async (data) => {
          const [year, month] = data.period.split("-").map(Number);
          const run = await api("/payroll/runs/", { method: "POST", body: { year, month, branch: data.branch, note: data.note } });
          toast(`${run.number}: ${run.employees} payslip(s) calculated`, "success");
          openRun(run, pane);
        },
      });
    };
  },

  async salaries(pane) {
    const [rows, emps] = await Promise.all([api("/payroll/salaries/", { query: { branch: "all" } }), apiAll("/hrm/employees/", { branch: "all" })]);
    const missing = emps.filter((e) => e.status !== "left" && !rows.some((s) => s.employee === e.id));
    pane.innerHTML = (missing.length ? `<div class="notice warn" style="margin-bottom:14px">${missing.length} employee(s) have no salary and are left out of payroll:
        ${missing.slice(0, 6).map((e) => `<a href="#" data-missing="${e.id}">${esc(e.full_name)}</a>`).join(", ")}${missing.length > 6 ? "…" : ""}</div>` : "") +
      card("Salary structures", tableHtml([
        { label: "Employee", render: (s) => `<strong>${esc(s.employee_name)}</strong><div class="muted small">${esc(s.employee_code)} · ${esc(s.designation || s.branch_name || "Head office")}</div>`, sort: (s) => s.employee_name },
        { label: "Basic", cls: "num", render: (s) => money(s.basic) },
        { label: "Allowances", cls: "num", render: (s) => money(s.allowance_total) + `<div class="muted small">${s.components.filter((c) => c.kind === "allowance").map((c) => esc(c.name)).join(", ")}</div>` },
        { label: "Gross", cls: "num", render: (s) => `<strong>${money(s.gross)}</strong>` },
        { label: "Fixed deductions", cls: "num", render: (s) => money(s.deduction_total) + `<div class="muted small">${s.components.filter((c) => c.kind === "deduction").map((c) => esc(c.name)).join(", ")}</div>` },
        { label: "Overtime / hour", cls: "num", render: (s) => (s.overtime_rate ? money(s.overtime_rate) : `<span class="muted">by rule</span>`) },
        { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="edit">Edit</button>` },
      ], rows, "No salaries yet."), `<button class="btn btn-primary btn-sm" data-new>+ Salary</button>`);
    const reload = () => PAYROLL.salaries(pane).catch(showError);
    onActions(pane, rows, { edit: (s) => salaryForm(s, emps, reload) });
    pane.querySelector("[data-new]").onclick = () => salaryForm(null, missing, reload);
    pane.querySelectorAll("[data-missing]").forEach((a) => { a.onclick = (ev) => { ev.preventDefault(); salaryForm({ employee: +a.dataset.missing, components: [] }, missing, reload); }; });
  },

  async loans(pane) {
    const [rows, emps, accounts] = await Promise.all([apiAll("/payroll/loans/", { branch: "all" }), apiAll("/hrm/employees/", { branch: "all" }),
      api("/accounts/chart/").catch(() => [])]);
    pane.innerHTML = card("Salary advances & loans", tableHtml([
      { label: "Employee", render: (l) => `<strong>${esc(l.employee_name)}</strong>` },
      { label: "Type", render: (l) => (l.kind === "loan" ? "Loan" : "Advance") },
      { label: "Given", render: (l) => dateOnly(l.given_on) + (l.paid_from_name ? `<div class="muted small">from ${esc(l.paid_from_name)}</div>` : ""), sort: (l) => l.given_on },
      { label: "Amount", cls: "num", render: (l) => money(l.amount) },
      { label: "Per month", cls: "num", render: (l) => money(l.installment) },
      { label: "Repaid", cls: "num", render: (l) => money(l.repaid) },
      { label: "Balance", cls: "num", render: (l) => (Number(l.balance) ? `<strong>${money(l.balance)}</strong>` : badge("paid", "Repaid")) },
      { label: "Reason", render: (l) => esc(l.reason || "—") },
    ], rows, "No advances or loans."), `<button class="btn btn-primary btn-sm" data-new>+ Advance / loan</button>`);
    pane.querySelector("[data-new]").onclick = () => formModal({
      title: "Give an advance or loan", submit: "Save",
      intro: "The installment is taken from each payslip until it is repaid.",
      values: { kind: "advance", given_on: today(), paid_from: accounts.find((a) => a.system_key === "cash")?.id ?? "" },
      fields: [
        { name: "employee", label: "Employee", type: "select", required: true, options: opts(emps.filter((e) => e.status !== "left"), "Choose…", (e) => `${e.full_name} (${e.code})`) },
        { name: "kind", label: "Type", type: "select", options: [{ value: "advance", label: "Salary advance" }, { value: "loan", label: "Loan" }] },
        { name: "amount", label: "Amount", type: "number", step: "0.01", min: 0, required: true },
        { name: "installment", label: "Repay per month", type: "number", step: "0.01", min: 0, required: true },
        { name: "given_on", label: "Date", type: "date", required: true },
        { name: "paid_from", label: "Paid from", type: "select", nullable: true, options: opts(accounts.filter((a) => ["cash", "bank", "wallet"].includes(a.kind) && a.is_active), "Not through the books", (a) => `${a.code} · ${a.name}`) },
        { name: "reason", label: "Reason", full: true },
      ],
      onSubmit: async (data) => { await api("/payroll/loans/", { method: "POST", body: data }); toast("Saved", "success"); PAYROLL.loans(pane).catch(showError); },
    });
  },
};

function salaryForm(s, emps, done) {
  const body = document.createElement("form");
  const comps = (s?.components || []).map((c) => ({ ...c }));
  const draw = () => {
    body.innerHTML = `<div class="form-grid">
      ${s?.id ? `<div class="field full"><label>Employee</label><strong>${esc(s.employee_name)}</strong></div>`
        : `<div class="field full"><label>Employee *</label><select name="employee">${opts(emps, "Choose…", (e) => `${e.full_name} (${e.code})`).map((o) => `<option value="${o.value}" ${String(o.value) === String(s?.employee ?? "") ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select></div>`}
      <div class="field"><label>Monthly basic *</label><input name="basic" type="number" step="0.01" min="0" value="${esc(s?.basic ?? "")}"></div>
      <div class="field"><label>Overtime per hour</label><input name="overtime_rate" type="number" step="0.01" min="0" value="${esc(s?.overtime_rate ?? "")}" placeholder="By the rule"></div></div>
      <h3 style="margin:10px 0 6px">Allowances and fixed deductions</h3>
      <div class="table-wrap"><table class="table"><thead><tr><th>Type</th><th>Name</th><th class="num">Amount / month</th><th></th></tr></thead><tbody>
      ${comps.map((c, i) => `<tr data-i="${i}"><td><select data-k="kind"><option value="allowance" ${c.kind === "allowance" ? "selected" : ""}>Allowance</option>
        <option value="deduction" ${c.kind === "deduction" ? "selected" : ""}>Deduction</option></select></td>
        <td><input data-k="name" value="${esc(c.name)}" placeholder="House rent, Food, Tax…"></td>
        <td class="num"><input data-k="amount" type="number" step="0.01" min="0" value="${esc(c.amount)}" style="max-width:140px"></td>
        <td class="actions"><button type="button" class="btn btn-sm btn-ghost" data-rm>×</button></td></tr>`).join("")}
      </tbody></table></div>
      <div class="toolbar" style="margin-top:8px"><button type="button" class="btn btn-sm" data-add="allowance">+ Allowance</button>
        <button type="button" class="btn btn-sm" data-add="deduction">+ Deduction</button><div class="spacer"></div>
        <span>Gross: <strong data-gross></strong></span></div>`;
    const gross = () => {
      const basic = Number(body.querySelector("[name=basic]").value || 0);
      body.querySelector("[data-gross]").textContent = money(basic + comps.filter((c) => c.kind === "allowance").reduce((t, c) => t + Number(c.amount || 0), 0));
    };
    body.querySelectorAll("tr[data-i] [data-k]").forEach((el) => el.addEventListener("input", () => {
      comps[el.closest("tr").dataset.i][el.dataset.k] = el.value; gross();
    }));
    body.querySelectorAll("[data-rm]").forEach((b) => { b.onclick = () => { comps.splice(+b.closest("tr").dataset.i, 1); keep(); draw(); }; });
    body.querySelectorAll("[data-add]").forEach((b) => { b.onclick = () => { keep(); comps.push({ kind: b.dataset.add, name: "", amount: "" }); draw(); }; });
    body.querySelector("[name=basic]").addEventListener("input", gross);
    gross();
  };
  const top = {};
  const keep = () => ["employee", "basic", "overtime_rate"].forEach((n) => { const el = body.querySelector(`[name=${n}]`); if (el) top[n] = el.value; });
  draw();
  modal({
    title: s?.id ? `Salary · ${s.employee_name}` : "Set salary", body, wide: true,
    actions: [{ label: "Cancel" }, { label: "Save", kind: "primary", onClick: async () => {
      keep();
      const data = { basic: top.basic, overtime_rate: top.overtime_rate || null,
        components: comps.filter((c) => c.name && c.amount !== "").map((c, i) => ({ kind: c.kind, name: c.name, amount: c.amount, sort_order: i })) };
      if (!s?.id) data.employee = top.employee;
      if (!data.basic) throw new Error("Enter the monthly basic.");
      await api(s?.id ? `/payroll/salaries/${s.id}/` : "/payroll/salaries/", { method: s?.id ? "PATCH" : "POST", body: data });
      toast("Salary saved", "success");
      done();
    } }],
  });
}

async function openRun(run, pane) {
  const [r, slips] = await Promise.all([api(`/payroll/runs/${run.id}/`), api(`/payroll/runs/${run.id}/payslips/`)]);
  const draft = r.status === "draft";
  pane.innerHTML = `<div class="toolbar"><button class="btn btn-sm" data-back>‹ All runs</button>
      <h2 class="page-sub">${esc(r.number)} · ${monthLabel(r.year, r.month)} · ${esc(r.branch_name || "Everyone")}</h2>${badge(r.status)}
      <div class="spacer"></div>
      ${draft ? `<button class="btn" data-recalc>Recalculate</button><button class="btn btn-ghost" data-delete>Delete draft</button>
        <button class="btn btn-primary" data-approve>Approve & post</button>` : ""}
      ${r.status === "approved" ? `<button class="btn btn-primary" data-pay>Pay salaries</button>` : ""}
      <button class="btn" data-bank>Bank sheet</button><button class="btn" data-print>Print payslips</button></div>
    <div class="mini-stats"><div><span class="muted small">Employees</span><strong>${slips.length}</strong></div>
      <div><span class="muted small">Salary cost</span><strong>${money(r.gross_total)}</strong></div>
      <div><span class="muted small">Deductions</span><strong>${money(r.deduction_total)}</strong></div>
      <div><span class="muted small">Net pay</span><strong>${money(r.net_total)}</strong></div></div>
    ${draft ? `<p class="notice" style="margin-bottom:14px">Draft: change attendance, leave or salaries and press <strong>Recalculate</strong>; add a bonus or deduction per payslip with <strong>Adjust</strong>. Approving posts the salary cost to the books.</p>`
      : r.status === "approved" ? `<p class="notice" style="margin-bottom:14px">Approved ${r.approved_at ? dateOnly(r.approved_at) : ""}: salaries are owed (Salaries payable). Pay them to post the payment.</p>`
        : `<p class="notice" style="margin-bottom:14px">Paid on ${dateOnly(r.paid_on)} from ${esc(r.paid_from_name || "—")}.</p>`}` +
    card("", tableHtml([
      { label: "Employee", render: (s) => `<a href="#" data-act="slip"><strong>${esc(s.employee_name)}</strong></a><div class="muted small">${esc(s.employee_code)} · ${esc(s.branch_name)}</div>`, sort: (s) => s.employee_name },
      { label: "Present", cls: "num", render: (s) => `${num(s.present_days)}/${s.working_days}` },
      { label: "Absent + unpaid", cls: "num", render: (s) => num(Number(s.absent_days) + Number(s.unpaid_leave_days)) },
      { label: "Late", cls: "num", render: (s) => s.late_days },
      { label: "Gross", cls: "num", render: (s) => money(s.gross) },
      { label: "Overtime + bonus", cls: "num", render: (s) => money(Number(s.overtime_pay) + Number(s.bonus)) },
      { label: "Attendance cuts", cls: "num", render: (s) => money(Number(s.absence_deduction) + Number(s.late_deduction) + Number(s.not_employed_deduction)) },
      { label: "Deductions", cls: "num", render: (s) => money(s.total_deductions) },
      { label: "Net pay", cls: "num", render: (s) => `<strong>${money(s.net_pay)}</strong>` },
      { label: "", cls: "actions", render: () => `${draft ? `<button class="btn btn-sm" data-act="adjust">Adjust</button>` : ""}<button class="btn btn-sm" data-act="slip">Payslip</button>` },
    ], slips, "No payslips.", { pageLength: 50 }));
  const again = () => openRun(r, pane).catch(showError);
  pane.querySelector("[data-back]").onclick = () => PAYROLL.runs(pane).catch(showError);
  onActions(pane, slips, {
    slip: (s) => showPayslips([s]),
    adjust: (s) => formModal({
      title: `Adjust · ${s.employee_name}`, values: s, submit: "Save",
      fields: [
        { name: "bonus", label: "Bonus / incentive", type: "number", step: "0.01", min: 0 },
        { name: "other_deduction", label: "Other deduction", type: "number", step: "0.01", min: 0, help: "e.g. damage, fine" },
        { name: "adjustment_note", label: "Note (shown on the payslip)", full: true },
      ],
      onSubmit: async (data) => { await api(`/payroll/payslips/${s.id}/`, { method: "PATCH", body: data }); again(); },
    }),
  });
  pane.querySelector("[data-recalc]")?.addEventListener("click", async () => {
    try { await api(`/payroll/runs/${r.id}/recalculate/`, { method: "POST" }); toast("Recalculated from the latest attendance", "success"); again(); } catch (e) { showError(e); }
  });
  pane.querySelector("[data-delete]")?.addEventListener("click", async () => {
    if (!(await confirmBox(`Delete draft ${r.number}?`, { ok: "Delete", danger: true }))) return;
    try { await api(`/payroll/runs/${r.id}/`, { method: "DELETE" }); PAYROLL.runs(pane).catch(showError); } catch (e) { showError(e); }
  });
  pane.querySelector("[data-approve]")?.addEventListener("click", async () => {
    if (!(await confirmBox(`Approve ${r.number}? Net pay ${money(r.net_total)}. The salary cost is posted to the books and the payslips are frozen; advance installments are recovered.`, { ok: "Approve & post" }))) return;
    try { await api(`/payroll/runs/${r.id}/approve/`, { method: "POST" }); toast(`${r.number} approved and posted`, "success"); again(); } catch (e) { showError(e); }
  });
  pane.querySelector("[data-pay]")?.addEventListener("click", async () => {
    const accounts = (await api("/accounts/chart/")).filter((a) => ["cash", "bank", "wallet"].includes(a.kind) && a.is_active);
    formModal({
      title: `Pay ${r.number}`, submit: "Record payment", intro: `Net pay ${money(r.net_total)} for ${slips.length} employee(s).`,
      values: { paid_on: today(), account: accounts.find((a) => a.system_key === "bank")?.id ?? "" },
      fields: [
        { name: "account", label: "Paid from", type: "select", required: true, options: opts(accounts, "Choose…", (a) => `${a.code} · ${a.name}`) },
        { name: "paid_on", label: "Date", type: "date", required: true },
      ],
      onSubmit: async (data) => { await api(`/payroll/runs/${r.id}/pay/`, { method: "POST", body: data }); toast("Salaries paid and posted", "success"); again(); },
    });
  });
  pane.querySelector("[data-bank]").onclick = async () => {
    const b = await api(`/payroll/runs/${r.id}/bank-sheet/`);
    if (!b.rows.length) return toast("Nobody in this run is paid by bank transfer.");
    downloadCsv(`bank-sheet-${r.number}.csv`, [["Employee ID", "Account name", "Bank", "Account number", "Amount", "Branch"],
      ...b.rows.map((x) => [x.code, x.name, x.bank, x.account, x.amount, x.branch])]);
  };
  pane.querySelector("[data-print]").onclick = () => showPayslips(slips);
}

function payslipHtml(s) {
  const restaurant = user.restaurant?.name || "";
  const row = (label, v, cls = "") => (Number(v) ? `<tr class="${cls}"><td>${esc(label)}</td><td class="num">${money(v)}</td></tr>` : "");
  const earnings = [row("Basic", s.basic), ...s.allowances.map((a) => row(a.name, a.amount)), row("Overtime (" + hm(s.overtime_minutes) + ")", s.overtime_pay), row("Bonus", s.bonus)];
  const cuts = [row(`Not employed (${s.not_employed_days} days)`, s.not_employed_deduction), row(`Absent & unpaid leave (${num(Number(s.absent_days) + Number(s.unpaid_leave_days))} days)`, s.absence_deduction),
    row(`Late (${s.late_days} days)`, s.late_deduction), ...s.deductions.map((d) => row(d.name, d.amount)), row("Advance / loan installment", s.loan_deduction), row("Other", s.other_deduction)];
  const totalEarn = Number(s.gross) + Number(s.overtime_pay) + Number(s.bonus);
  const totalCut = totalEarn - Number(s.net_pay);
  return `<div class="payslip">
    <div class="payslip-head"><div><h2>${esc(restaurant)}</h2><div class="muted">Payslip · ${monthLabel(s.year, s.month)}</div></div>
      <div style="text-align:right"><strong>${esc(s.run_number)}</strong><div class="muted small">${esc(s.branch_name)}</div></div></div>
    <div class="kv-grid" style="margin:12px 0">
      <div><span class="muted small">Employee</span><strong>${esc(s.employee_name)}</strong></div>
      <div><span class="muted small">ID</span><strong>${esc(s.employee_code)}</strong></div>
      <div><span class="muted small">Designation</span><strong>${esc(s.designation || "—")}</strong></div>
      <div><span class="muted small">Paid by</span><strong>${esc(PAY[s.pay_method] || "—")}${s.bank_account_number ? ` · ${esc(s.bank_account_number)}` : ""}</strong></div></div>
    <div class="payslip-att">Days in month ${s.days_in_month} · working ${s.working_days} · present ${num(s.present_days)} · absent ${num(s.absent_days)} ·
      paid leave ${num(s.paid_leave_days)} · unpaid leave ${num(s.unpaid_leave_days)} · holidays ${s.holidays} · late ${s.late_days}</div>
    <div class="grid grid-2" style="gap:14px;margin-top:10px">
      <table class="table"><thead><tr><th>Earnings</th><th class="num">Amount</th></tr></thead><tbody>${earnings.join("")}
        <tr class="total-row"><td>Total</td><td class="num">${money(totalEarn)}</td></tr></tbody></table>
      <table class="table"><thead><tr><th>Deductions</th><th class="num">Amount</th></tr></thead><tbody>${cuts.join("") || `<tr><td class="muted">None</td><td></td></tr>`}
        <tr class="total-row"><td>Total</td><td class="num">${money(totalCut)}</td></tr></tbody></table></div>
    ${s.adjustment_note ? `<p class="muted small">Note: ${esc(s.adjustment_note)}</p>` : ""}
    <div class="payslip-net"><span>Net pay</span><strong>${money(s.net_pay)}</strong></div>
    <div class="payslip-sign"><span>Employee signature</span><span>Authorised by</span></div></div>`;
}

function showPayslips(slips) {
  const body = document.createElement("div");
  body.className = "payslips";
  body.innerHTML = slips.map(payslipHtml).join("");
  modal({
    title: slips.length === 1 ? `Payslip · ${slips[0].employee_name}` : `${slips.length} payslips`, body, wide: true,
    actions: [{ label: "Close" }, { label: "Print / save as PDF", kind: "primary", onClick: () => {
      body.classList.add("print-area"); window.print(); body.classList.remove("print-area"); return false;
    } }],
  });
}

// ------------------------------------------------------------ my HR --
async function mePage() {
  document.getElementById("branch-switch").hidden = true;
  let me;
  try { me = await api("/hrm/me/"); } catch (e) {
    content.innerHTML = `<div class="card card-body empty">${esc(e.message)}</div>`;
    return;
  }
  const t = me.today;
  const a = t.attendance;
  const now = new Date();
  content.innerHTML = `<div class="grid grid-2" style="margin-bottom:18px;align-items:start">
    ${card(`Today · ${dateOnly(t.date)}`, `
      <div class="checkin">
        <div><div class="muted small">${esc(me.employee.name)} · ${esc(me.employee.designation || me.employee.branch)}</div>
          <div class="checkin-plan">${esc(t.plan)} ${t.shift_time ? `<span class="muted">${t.shift_time}</span>` : ""}</div>
          <div class="muted">In <strong>${time(a?.check_in)}</strong> · Out <strong>${time(a?.check_out)}</strong>
            ${a?.late_minutes ? ` · <span style="color:var(--warning)">${a.late_minutes} min late</span>` : ""}
            ${a?.worked_minutes ? ` · worked ${hm(a.worked_minutes)}` : ""}</div></div>
        <div class="checkin-actions">
          ${t.checked_in ? `<button class="btn btn-primary btn-lg" data-check="out">Check out</button>`
            : a?.check_out ? `<span class="badge green">Done for today</span>` : `<button class="btn btn-primary btn-lg" data-check="in">Check in</button>`}
          ${!a?.check_out ? `<button class="btn btn-sm btn-ghost" data-qr>Use branch code instead</button>` : ""}</div></div>`)}
    ${card("Leave balance", tableHtml([
      { label: "Leave", render: (b) => esc(b.name) },
      { label: "Left", cls: "num", render: (b) => (b.left === null ? "No limit" : `<strong>${num(b.left)}</strong> / ${num(b.allowed)}`) },
      { label: "Waiting", cls: "num", render: (b) => num(b.pending) },
    ], me.balances, "No leave types.", { plain: true }), `<button class="btn btn-sm btn-primary" data-leave>Apply for leave</button>`)}</div>
    <div class="grid grid-2" style="align-items:start">
      <div data-month></div>
      <div>${card("My leave requests", tableHtml([
        { label: "Leave", render: (r) => esc(r.leave_type_name) },
        { label: "Dates", render: (r) => `${dateOnly(r.start_date)}${r.end_date !== r.start_date ? " – " + dateOnly(r.end_date) : ""}` },
        { label: "Days", cls: "num", render: (r) => num(r.days) },
        { label: "Status", render: (r) => badge(r.status, { pending: "Waiting" }[r.status]) },
        { label: "", cls: "actions", render: (r) => (r.status === "pending" ? `<button class="btn btn-sm btn-ghost" data-act="cancel">Cancel</button>` : "") },
      ], me.leave, "No leave requests.", { plain: true }))}
      <div style="margin-top:18px" data-slips>${card("My payslips", tableHtml([
        { label: "Month", render: (p) => monthLabel(p.year, p.month) },
        { label: "Net pay", cls: "num", render: (p) => `<strong>${money(p.net_pay)}</strong>` },
        { label: "Status", render: (p) => badge(p.status) },
        { label: "", cls: "actions", render: () => `<button class="btn btn-sm" data-act="view">View</button>` },
      ], me.payslips, "No payslips yet.", { plain: true }))}</div></div></div>`;
  const check = async (dir, payload) => {
    const r = await api(`/hrm/me/check-${dir}/`, { method: "POST", body: payload });
    toast(dir === "in" ? `Checked in at ${time(r.check_in)}${r.late_minutes ? ` (${r.late_minutes} min late)` : ""}` : `Checked out at ${time(r.check_out)}`, "success");
    mePage().catch(showError);
  };
  content.querySelector("[data-check]")?.addEventListener("click", async (ev) => {
    ev.target.disabled = true;
    ev.target.textContent = "Finding your location…";
    try {
      const c = await locate();
      await check(ev.target.dataset.check, { latitude: c.latitude.toFixed(6), longitude: c.longitude.toFixed(6) });
    } catch (e) { showError(e); mePage().catch(showError); }
  });
  content.querySelector("[data-qr]")?.addEventListener("click", () => formModal({
    title: t.checked_in ? "Check out with the branch code" : "Check in with the branch code", submit: t.checked_in ? "Check out" : "Check in",
    intro: "Type the check-in code shown on the poster at your branch.",
    fields: [{ name: "qr", label: "Branch code", required: true, full: true, autocomplete: "off" }],
    onSubmit: (data) => check(t.checked_in ? "out" : "in", data),
  }));
  content.querySelector("[data-leave]").onclick = () => leaveForm({
    leaveTypes: me.leave_types, onSubmit: (data) => api("/hrm/me/leave/", { method: "POST", body: data }), done: () => mePage().catch(showError),
  });
  onActions(content.querySelector("[data-slips]").previousElementSibling, me.leave, {
    cancel: async (r) => { await api(`/hrm/me/leave/${r.id}/cancel/`, { method: "POST" }); mePage().catch(showError); },
  });
  onActions(content.querySelector("[data-slips]"), me.payslips, { view: async (p) => showPayslips([await api(`/hrm/me/payslips/${p.id}/`)]) });
  const month = await api("/hrm/me/attendance/", { query: { year: now.getFullYear(), month: now.getMonth() + 1 } });
  const sm = month.summary;
  content.querySelector("[data-month]").innerHTML = card(`My attendance · ${monthLabel(month.year, month.month)}`, `
    <div class="mini-stats"><div><span class="muted small">Present</span><strong>${num(Number(sm.present) - sm.upcoming)}</strong></div>
      <div><span class="muted small">Absent</span><strong>${num(sm.absent)}</strong></div>
      <div><span class="muted small">Late days</span><strong>${sm.late_days}</strong></div>
      <div><span class="muted small">Overtime</span><strong>${hm(sm.overtime_minutes)}</strong></div></div>` +
    tableHtml([
      { label: "Date", render: (d) => dateOnly(d.date) },
      { label: "In", render: (d) => time(d.check_in) },
      { label: "Out", render: (d) => time(d.check_out) },
      { label: "Worked", cls: "num", render: (d) => hm(d.worked_minutes) },
      { label: "Late", cls: "num", render: (d) => (d.late_minutes ? `${d.late_minutes}m` : "—") },
    ], month.days.slice().reverse(), "No attendance this month yet.", { plain: true }));
}

// ------------------------------------------------------------ start --
if (HR_PAGES[page] || page === "hr-setup") document.getElementById("branch-switch").hidden = true;
const PAGES = {
  hr: employeesPage, "hr-attendance": attendancePage, "hr-roster": rosterPage, "hr-leave": leavePage,
  "hr-setup": setupPage, payroll: payrollPage, me: mePage,
};
PAGES[page]().catch(showError);
