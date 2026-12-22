// RMS web app — shared code: API client, session, page shell and small UI helpers.
import { followProfile, lang, languageSelect, t } from "./i18n.js";
import { refreshSelect, setDate, startEnhancer } from "./widgets.js";

export { refreshSelect, setDate, t, lang };

const KEY_TOKENS = "rms_tokens";
const KEY_USER = "rms_user";
const KEY_BRANCH = "rms_branch";

export const store = {
  get tokens() { return JSON.parse(localStorage.getItem(KEY_TOKENS) || "null"); },
  set tokens(v) { localStorage.setItem(KEY_TOKENS, JSON.stringify(v)); },
  get user() { return JSON.parse(localStorage.getItem(KEY_USER) || "null"); },
  set user(v) { localStorage.setItem(KEY_USER, JSON.stringify(v)); },
  get branch() { return localStorage.getItem(KEY_BRANCH); },
  set branch(v) { v ? localStorage.setItem(KEY_BRANCH, String(v)) : localStorage.removeItem(KEY_BRANCH); },
  clear() { [KEY_TOKENS, KEY_USER, KEY_BRANCH].forEach((k) => localStorage.removeItem(k)); },
};

// ---------------------------------------------------------------- API ----
export class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

function errorText(data, status) {
  if (data == null || data === "") return t("Request failed ({0})", status);
  if (typeof data === "string") return data.startsWith("<") ? t("Server error ({0})", status) : t(data);
  if (Array.isArray(data)) return data.map((d) => errorText(d, status)).join(" ");
  if (data.detail) return typeof data.detail === "string" ? data.detail : errorText(data.detail, status);
  return Object.entries(data)
    .filter(([k]) => k !== "code" && k !== "limit" && k !== "used")
    .map(([k, v]) => (k === "non_field_errors" ? "" : `${fieldName(k)}: `) + errorText(v, status))
    .join(" · ");
}

function fieldName(k) {
  const words = k.replaceAll("_", " ");
  const tr = t(words.charAt(0).toUpperCase() + words.slice(1));
  return tr === words.charAt(0).toUpperCase() + words.slice(1) ? words : tr;
}

let refreshing = null;
export async function refreshTokens() {
  const t = store.tokens;
  if (!t?.refresh) return false;
  refreshing ??= fetch("/api/auth/refresh/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh: t.refresh }),
  })
    .then(async (r) => {
      if (!r.ok) return false;
      const d = await r.json();
      store.tokens = { access: d.access, refresh: d.refresh || t.refresh };
      return true;
    })
    .catch(() => false)
    .finally(() => { refreshing = null; });
  return refreshing;
}

export async function api(path, { method = "GET", body, query, auth = true, retry = true } = {}) {
  let url = "/api" + path;
  if (query) {
    const qs = new URLSearchParams();
    Object.entries(query).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") qs.append(k, v); });
    const s = qs.toString();
    if (s) url += (url.includes("?") ? "&" : "?") + s;
  }
  const headers = {};
  const isForm = body instanceof FormData;   // file uploads go as multipart
  if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  const t = store.tokens;
  if (auth && t?.access) headers.Authorization = `Bearer ${t.access}`;
  const user = store.user;
  if (auth && user && !user.branch && !user.is_root && store.branch) headers["X-Branch-ID"] = store.branch;

  const res = await fetch(url, { method, headers, body: body === undefined ? undefined : isForm ? body : JSON.stringify(body) });
  if (res.status === 401 && auth && retry && (await refreshTokens())) {
    return api(path, { method, body, query, auth, retry: false });
  }
  if (res.status === 401 && auth) {
    logout(false);
    throw new ApiError("Your session has ended. Please sign in again.", 401);
  }
  const text = await res.text();
  let data = null;
  if (text) { try { data = JSON.parse(text); } catch { data = text; } }
  if (!res.ok) throw new ApiError(errorText(data, res.status), res.status, data);
  return data;
}

/** Download a file from the API (with the sign-in token) and save it. */
export async function download(path, query = {}, filename = "download") {
  const qs = new URLSearchParams();
  Object.entries(query).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") qs.append(k, v); });
  const url = "/api" + path + (qs.toString() ? (path.includes("?") ? "&" : "?") + qs : "");
  const go = () => {
    const headers = { Authorization: `Bearer ${store.tokens?.access}` };
    if (store.user && !store.user.branch && store.branch) headers["X-Branch-ID"] = store.branch;
    return fetch(url, { headers });
  };
  let res = await go();
  if (res.status === 401 && (await refreshTokens())) res = await go();
  if (!res.ok) {
    let msg = `Download failed (${res.status}).`;
    try { msg = errorText(await res.json(), res.status); } catch { /* not JSON */ }
    throw new ApiError(msg, res.status);
  }
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

/** Fetch every page of a paginated list. */
export async function apiAll(path, query = {}) {
  const out = [];
  for (let page = 1; page < 200; page++) {
    const data = await api(path, { query: { ...query, page } });
    if (!data || !Array.isArray(data.results)) return data || [];
    out.push(...data.results);
    if (!data.next) break;
  }
  return out;
}

// ------------------------------------------------------------ Session ----
export function homeFor(user) {
  if (!user) return "/app/login/";
  if (user.is_root) return "/app/root/";
  const oms = (user.modules || []).includes("oms");
  if (oms && (user.role === "cashier" || user.role === "waiter")) return "/app/pos/";
  if (oms && user.role === "chef") return "/app/kitchen/";
  if (oms && user.role === "rider") return "/app/rider/";
  if (user.role === "storekeeper" && (user.modules || []).includes("inventory")) return "/app/stock/";
  if (user.role === "accountant" && (user.modules || []).includes("accounts")) return "/app/accounts/";
  if (user.role === "hr" && (user.modules || []).includes("hrm")) return "/app/hr/";
  return "/app/";
}

export function logout(callServer = true) {
  const t = store.tokens;
  if (callServer && t?.refresh) {
    fetch("/api/auth/logout/", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${t.access}` },
      body: JSON.stringify({ refresh: t.refresh }),
    }).catch(() => {});
  }
  store.clear();
  location.href = "/app/login/";
}

// --------------------------------------------------------------- Shell ----
// Small line icons (24×24, stroke) for the sidebar.
const ICONS = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M10 21v-6h4v6"/>',
  store: '<path d="M3 9l1.5-5h15L21 9"/><path d="M3 9h18v2a3 3 0 0 1-6 0 3 3 0 0 1-6 0 3 3 0 0 1-6 0z"/><path d="M5 13v8h14v-8"/>',
  layers: '<path d="m12 3 9 5-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>',
  receipt: '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6M9 12h6M9 16h3"/>',
  cart: '<circle cx="9" cy="20" r="1.5"/><circle cx="17" cy="20" r="1.5"/><path d="M3 4h2l2.4 11h11l2-8H6.2"/>',
  flame: '<path d="M12 3s5 4.5 5 10a5 5 0 0 1-10 0c0-2.5 1.5-4 1.5-4S9 12 11 12c0-3 1-6 1-9z"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  book: '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5"/><path d="M9 7h6"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  map: '<path d="M12 21s-7-6-7-11a7 7 0 0 1 14 0c0 5-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7M18 14.5a6 6 0 0 1 3.5 5.5"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
  box: '<path d="m12 3 8.5 4.5v9L12 21l-8.5-4.5v-9z"/><path d="M3.5 7.5 12 12l8.5-4.5M12 12v9"/>',
  truck: '<path d="M3 6h11v10H3z"/><path d="M14 9h4l3 3v4h-7"/><circle cx="7" cy="18" r="1.8"/><circle cx="17" cy="18" r="1.8"/>',
  monitor: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
  clipboard: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V3h6v1"/><path d="M9 10h6M9 14h6M9 18h3"/>',
  code: '<path d="m8 8-4 4 4 4M16 8l4 4-4 4"/>',
  wallet: '<path d="M4 7h15a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h12v3"/><circle cx="16.5" cy="13.5" r="1.3"/>',
  bank: '<path d="M3 10 12 4l9 6"/><path d="M5 10v8M9.5 10v8M14.5 10v8M19 10v8"/><path d="M3 20h18"/>',
  heart: '<path d="M12 20s-7.5-4.6-9-9.5A4.8 4.8 0 0 1 12 6a4.8 4.8 0 0 1 9 4.5C19.5 15.4 12 20 12 20z"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
  tag: '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8.5" r="1.3"/>',
  send: '<path d="M21 3 10 14"/><path d="m21 3-7 18-4-7-7-4z"/>',
  star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3 6.5 20.2l1-6.2L3 9.6l6.2-.9z"/>',
  chart: '<path d="M4 20V4"/><path d="M4 20h16"/><path d="M8 16v-5M12 16V8M16 16v-3"/>',
  // POS buttons
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
  percent: '<path d="M19 5 5 19"/><circle cx="7" cy="7" r="2.5"/><circle cx="17" cy="17" r="2.5"/>',
  dots: '<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>',
  printer: '<path d="M7 9V3h10v6"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M7 14h10v7H7z"/>',
  save: '<path d="M5 3h11l3 3v15H5z"/><path d="M8 3v5h7V3M8 21v-7h8v7"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  check: '<path d="m5 12 5 5 9-10"/>',
  cash: '<rect x="2.5" y="6" width="19" height="12" rx="2"/><circle cx="12" cy="12" r="2.6"/><path d="M6 9.5v5M18 9.5v5"/>',
  bag: '<path d="M5 8h14l-1 13H6z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
  bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
  card: '<rect x="2.5" y="5" width="19" height="14" rx="2"/><path d="M2.5 10h19M6 15h4"/>',
  chair: '<path d="M7 11V4h10v7"/><path d="M5 11h14v3H5zM7 14v6M17 14v6"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
};
export function icon(name) {
  return ICONS[name] ? `<svg viewBox="0 0 24 24" fill="none" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>` : "";
}

// Sidebar: a flat list like a POS app. A module with several pages is a parent that opens and closes;
// a module that is not in the plan shows to the owner as one "Addon" row that leads to the subscription page.
const STAFF_ROLES = ["owner", "manager", "cashier", "waiter", "chef", "rider", "storekeeper", "accountant", "hr"];
const OFFICE = ["owner", "manager", "accountant", "hr"];
const NAV = [
  // Platform (root)
  { href: "/app/root/", label: "Dashboard", icon: "home", roles: ["root"] },
  { href: "/app/root/restaurants/", label: "Restaurants", icon: "store", roles: ["root"] },
  { group: "Subscriptions", icon: "layers", roles: ["root"], items: [
    { href: "/app/root/subscriptions/", label: "All subscriptions", roles: ["root"] },
    { href: "/app/root/plans/", label: "Plans", roles: ["root"] },
    { href: "/app/root/invoices/", label: "Invoices", roles: ["root"] },
    { href: "/app/root/payments/", label: "Payments to check", roles: ["root"] },
  ] },
  { group: "Websites", icon: "globe", roles: ["root"], items: [
    { href: "/app/root/websites/", label: "Restaurant websites", roles: ["root"] },
    { href: "/app/root/website-themes/", label: "Website themes", roles: ["root"] },
  ] },
  { href: "/app/root/storage/", label: "Storage", icon: "box", roles: ["root"] },
  { href: "/app/root/settings/", label: "Platform settings", icon: "gear", roles: ["root"] },
  // Restaurant
  { href: "/app/", label: "Dashboard", icon: "home", roles: OFFICE },
  { href: "/app/menu/", label: "Menu", icon: "book", roles: ["owner", "manager"], module: "oms" },
  { href: "/app/offers/", label: "Offers", icon: "tag", roles: ["owner", "manager", "cashier"], module: "oms" },
  { href: "/app/tables/", label: "Tables", icon: "grid", roles: ["owner", "manager"], module: "oms" },
  { href: "/app/waiter-requests/", label: "Waiter requests", icon: "bell", roles: ["owner", "manager", "cashier", "waiter"], module: "oms", count: "calls" },
  { href: "/app/crm/reservations/", label: "Reservations", icon: "calendar", roles: ["owner", "manager", "cashier"], module: "crm" },
  { href: "/app/pos/", label: "POS", icon: "cart", roles: ["owner", "manager", "cashier", "waiter"], module: "oms" },
  { href: "/app/orders/", label: "Orders", icon: "list", roles: ["owner", "manager", "cashier", "waiter"], module: "oms" },
  { href: "/app/kitchen/", label: "Kitchen display", icon: "flame", roles: ["owner", "manager", "chef", "waiter"], module: "oms" },
  { href: "/app/rider/", label: "My deliveries", icon: "truck", roles: ["rider"], module: "oms" },
  { group: "Customers", icon: "heart", roles: ["owner", "manager", "cashier"], module: "crm", items: [
    { href: "/app/crm/customers/", label: "Customers", roles: ["owner", "manager", "cashier"] },
    { href: "/app/crm/", label: "Overview", roles: ["owner", "manager"] },
    { href: "/app/crm/coupons/", label: "Coupons & offers", roles: ["owner", "manager"] },
    { href: "/app/crm/campaigns/", label: "Campaigns", roles: ["owner", "manager"] },
    { href: "/app/crm/feedback/", label: "Feedback", roles: ["owner", "manager"] },
    { href: "/app/crm/loyalty/", label: "Loyalty setup", roles: ["owner", "manager"] },
  ] },
  { href: "/app/staff/", label: "Staff", icon: "users", roles: ["owner", "manager"] },
  { group: "HR & Payroll", icon: "clipboard", roles: ["owner", "manager", "hr"], module: "hrm", items: [
    { href: "/app/hr/", label: "Employees", roles: ["owner", "manager", "hr"] },
    { href: "/app/hr/attendance/", label: "Attendance", roles: ["owner", "manager", "hr"] },
    { href: "/app/hr/roster/", label: "Shift roster", roles: ["owner", "manager", "hr"] },
    { href: "/app/hr/leave/", label: "Leave", roles: ["owner", "manager", "hr"] },
    { href: "/app/payroll/", label: "Payroll", roles: ["owner", "hr"] },
    { href: "/app/hr/setup/", label: "HR setup", roles: ["owner", "hr"] },
  ] },
  { href: "/app/me/", label: "My HR", icon: "clock", roles: STAFF_ROLES, selfService: true },
  { group: "Delivery", icon: "truck", roles: ["owner", "manager", "cashier"], module: "oms", items: [
    { href: "/app/deliveries/", label: "Deliveries", roles: ["owner", "manager", "cashier"] },
    { href: "/app/online-store/", label: "Online store", roles: ["owner", "manager"] },
  ] },
  { href: "/app/expenses/", label: "Expenses", icon: "receipt", roles: ["owner", "manager", "accountant"], module: "accounts" },
  { group: "Payments", icon: "card", roles: ["owner", "manager", "cashier"], module: "oms", items: [
    { href: "/app/payments/", label: "All payments", roles: ["owner", "manager", "cashier"] },
    { href: "/app/payments/due/", label: "Due payments", roles: ["owner", "manager", "cashier"] },
  ] },
  { group: "Cash register", icon: "cash", roles: ["owner", "manager", "cashier"], module: "oms", items: [
    { href: "/app/shifts/", label: "Shifts", roles: ["owner", "manager", "cashier"] },
    { href: "/app/screens/", label: "Counter screens", roles: ["owner", "manager", "cashier"] },
  ] },
  { group: "Accounts", icon: "wallet", roles: ["owner", "manager", "accountant"], module: "accounts", items: [
    { href: "/app/accounts/", label: "Overview", roles: ["owner", "manager", "accountant"] },
    { href: "/app/accounts/journal/", label: "Journal & vouchers", roles: ["owner", "manager", "accountant"] },
    { href: "/app/accounts/bank/", label: "Cash & bank", roles: ["owner", "accountant"] },
    { href: "/app/accounts/reports/", label: "Financial reports", roles: ["owner", "manager", "accountant"] },
    { href: "/app/accounts/chart/", label: "Chart of accounts", roles: ["owner", "accountant"] },
  ] },
  // Reports: the server lists the ones this user may open (user.reports), each its own page
  { group: "Reports", icon: "chart", roles: OFFICE, module: "reports", items: [
    { href: "/app/reports/", label: "All reports", roles: OFFICE },
    { reports: true, roles: OFFICE },
    { href: "/app/reports/schedules/", label: "Report emails", roles: ["owner", "accountant"], heading: "Delivery" },
  ] },
  { group: "Inventory", icon: "box", roles: ["owner", "manager", "storekeeper"], module: "inventory", items: [
    { href: "/app/stock/", label: "Stock", roles: ["owner", "manager", "storekeeper"] },
    { href: "/app/purchases/", label: "Purchases", roles: ["owner", "manager", "storekeeper"] },
    { href: "/app/suppliers/", label: "Suppliers", roles: ["owner", "manager", "storekeeper"] },
    { href: "/app/stock/items/", label: "Items & recipes", roles: ["owner", "manager", "storekeeper"] },
    { href: "/app/stock/transfers/", label: "Transfers & counts", roles: ["owner", "manager", "storekeeper"] },
  ] },
  { href: "/app/website/", label: "Website", icon: "globe", roles: ["owner"], module: "website" },
  { group: "Settings", icon: "gear", roles: ["owner", "manager"], last: true, items: [
    { href: "/app/settings/", label: "Settings", roles: ["owner", "manager"] },
    { href: "/app/branches/", label: "Branches", roles: ["owner", "manager"] },
    { href: "/app/pos-setup/", label: "POS setup", roles: ["owner", "manager"], module: "oms" },
    { href: "/app/integrations/", label: "Integrations", roles: ["owner", "manager"] },
    { href: "/api/docs/", label: "API docs ↗", roles: ["owner"], external: true },
  ] },
  { href: "/api/docs/", label: "API docs ↗", icon: "code", roles: ["root"], external: true },
];

// one "Addon" row per module the plan does not have
const ADDON = {
  oms: { label: "Orders & POS", icon: "cart" }, crm: { label: "Customers", icon: "heart" },
  hrm: { label: "HR & Payroll", icon: "clipboard" }, accounts: { label: "Accounts", icon: "wallet" },
  reports: { label: "Reports", icon: "chart" }, inventory: { label: "Inventory", icon: "box" },
};  // the website is not offered here: it appears only once Root turns it on
function hasModule(user, m) { return !m || (user.modules || []).includes(m); }
function navAllowed(entry, user) {
  if (!entry.roles.includes(user.role)) return false;
  if (entry.selfService) return !!user.employee_id;   // own HR page: needs an employee profile (and HRM in the plan)
  return hasModule(user, entry.module);
}

export function allowedPaths(user) {
  return NAV.flatMap((n) => (n.group ? (navAllowed(n, user) ? n.items : []) : [n]))
    .filter((n) => n.href && navAllowed(n, user)).map((n) => n.href);
}

const NAV_OPEN_KEY = "rms_nav_open";
function navOpenState() {
  try { return JSON.parse(localStorage.getItem(NAV_OPEN_KEY)) || {}; } catch { return {}; }
}

// What the sidebar shows: [{ link } | { group, items } | { addon }]; modules not in the plan go to the bottom.
function navEntries(user) {
  const shown = [];
  const addons = [];
  let tail = null;
  for (const n of NAV) {
    const roleOk = n.roles.includes(user.role);
    if (roleOk && n.module && !hasModule(user, n.module) && user.role === "owner") {
      if (ADDON[n.module] && !addons.some((a) => a.module === n.module)) addons.push({ addon: true, module: n.module, ...ADDON[n.module] });
      continue;
    }
    if (!navAllowed(n, user)) continue;
    if (!n.group) { shown.push({ link: n }); continue; }
    const items = [];
    for (const it of n.items) {
      if (!navAllowed(it, user)) continue;
      if (it.reports) {
        let last = null;
        for (const r of user.reports || []) {
          items.push({ href: `/app/reports/${r.key}/`, label: r.label, heading: r.group !== last ? r.group : null });
          last = r.group;
        }
      } else items.push(it);
    }
    if (!items.length) continue;
    const entry = items.length === 1 ? { link: { ...items[0], icon: n.icon } } : { group: n, items };
    if (n.last) tail = entry; else shown.push(entry);
  }
  return [...shown, ...addons, ...(tail ? [tail] : [])];
}

const CHEV = '<svg class="nav-chev" viewBox="0 0 24 24" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>';
function navLink(n, here, sub = false) {
  return `${sub && n.heading ? `<div class="nav-heading">${esc(n.heading)}</div>` : ""}<a href="${n.href}"${n.external ? ' target="_blank" rel="noopener"' : ""}
     class="${sub ? "nav-sub" : ""}${here === n.href ? " active" : ""}">${sub ? "" : icon(n.icon)}<span>${esc(n.label)}</span>${n.count ? `<b class="nav-count" data-count="${n.count}" hidden></b>` : ""}</a>`;
}

function renderNav(user) {
  const here = location.pathname;
  const nav = document.getElementById("nav");
  const state = navOpenState();
  nav.innerHTML = navEntries(user).map((e) => {
    if (e.link) return navLink(e.link, here);
    if (e.addon) {
      return `<a href="/app/settings/#billing" class="nav-addon" title="${esc(t("Not in your plan. Add it from Settings › Subscription."))}">${icon(e.icon)}<span>${esc(e.label)}</span><em class="addon-badge">Addon</em></a>`;
    }
    const sec = e.group;
    const active = e.items.some((n) => n.href === here);
    const open = active || state[sec.group] === true;
    return `<div class="nav-section${open ? " open" : ""}${active ? " has-active" : ""}" data-group="${esc(sec.group)}">
      <button type="button" class="nav-parent" aria-expanded="${open}">${icon(sec.icon)}<span>${esc(sec.group)}</span>${CHEV}</button>
      <div class="nav-children">${e.items.map((n) => navLink(n, here, true)).join("")}</div>
    </div>`;
  }).join("");
  nav.querySelectorAll(".nav-parent").forEach((btn) => {
    btn.onclick = () => {
      const sec = btn.parentElement;
      const open = !sec.classList.contains("open");
      sec.classList.toggle("open", open);
      btn.setAttribute("aria-expanded", open);
      const st = navOpenState();
      st[sec.dataset.group] = open;
      localStorage.setItem(NAV_OPEN_KEY, JSON.stringify(st));
    };
  });
}

/**
 * Start a page: checks sign-in and role, draws the sidebar / top bar and the
 * branch switcher (owner). Returns { user, branches, branch, content }.
 */
export async function boot({ roles = null, needsBranch = false } = {}) {
  if (!store.tokens) { location.href = "/app/login/"; return new Promise(() => {}); }
  startEnhancer();
  let user;
  try {
    user = await api("/auth/me/");
    store.user = user;
    // the kiosk's language is the customer's choice on this tablet, not the staff account's
    if (document.body.dataset.page !== "kiosk" && followProfile(user)) return new Promise(() => {});
  } catch (e) {
    if (e.status !== 401) toast(e.message, "error");
    return new Promise(() => {});
  }
  if (roles && !roles.includes(user.role)) { location.href = homeFor(user); return new Promise(() => {}); }

  renderNav(user);
  document.getElementById("user-chip").innerHTML =
    `<strong>${esc(fullName(user))}</strong><small>${esc(user.role_display)}${user.restaurant ? " · " + esc(user.restaurant.name) : ""}</small>`;
  document.getElementById("logout").onclick = () => logout();
  languageSelect(document.getElementById("lang-select"), async (code) => {
    store.user = await api("/auth/me/", { method: "PATCH", body: { language: code } });
  });
  document.getElementById("menu-toggle").onclick = () => document.body.classList.toggle("nav-open");

  let branches = [];
  let branch = null;
  if (!user.is_root) {
    if (user.branch) {
      branch = user.branch;
    } else {
      branches = (await apiAll("/branches/", { is_active: true })) || [];
      if (!branches.some((b) => String(b.id) === store.branch)) {
        store.branch = branches.length ? branches[0].id : null;
      }
      branch = branches.find((b) => String(b.id) === store.branch) || null;
      const sw = document.getElementById("branch-switch");
      const sel = document.getElementById("branch-select");
      sel.innerHTML = branches.map((b) => `<option value="${b.id}">${esc(b.name)}</option>`).join("");
      sel.value = store.branch || "";
      sw.hidden = branches.length === 0;
      sel.onchange = () => { store.branch = sel.value; location.reload(); };
    }
  }
  const content = document.getElementById("content");
  if (needsBranch && !branch) {
    content.innerHTML = `<div class="card card-body notice warn">Create a branch first.</div>`;
    return new Promise(() => {});
  }
  content.innerHTML = "";
  navCounts();
  return { user, branches, branch, content };
}

// Live number next to "Waiter requests": open guest calls in this branch, checked every 30 s.
function navCounts() {
  const el = document.querySelector('#nav [data-count="calls"]');
  if (!el || !(store.user?.branch || store.branch)) return;
  const tick = async () => {
    if (document.hidden) return;
    try {
      const d = await api("/table-calls/", { query: { status: "open", page_size: 1 } });
      const n = d?.count ?? 0;
      el.hidden = !n;
      el.textContent = n > 99 ? "99+" : n;
    } catch { /* not allowed or offline: leave it */ }
  };
  tick();
  setInterval(tick, 30000);
  window.addEventListener("rms:counts", tick);   // a page that changed calls asks for a fresh number
}

// ------------------------------------------------------------ Helpers ----
export function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
export function fullName(u) {
  return [u.first_name, u.last_name].filter(Boolean).join(" ") || u.username;
}
export function money(v) {
  const n = Number(v || 0);
  return n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
export function dt(v) {
  return v ? new Date(v).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—";
}
export function dateOnly(v) {
  return v ? new Date(v).toLocaleDateString(undefined, { dateStyle: "medium" }) : "—";
}
export function today() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
export function limitText(v) { return v === null || v === undefined ? "Unlimited" : v; }

const BADGE_COLORS = {
  active: "green", paid: "green", completed: "green", free: "green", ready: "green", open: "blue",
  trial: "blue", preparing: "orange", partial: "orange", grace: "orange", unpaid: "orange", reserved: "blue",
  occupied: "brand", new: "brand", cleaning: "orange", served: "", closed: "", expired: "red",
  cancelled: "red", void: "red", suspended: "red", inactive: "red", pending: "",
  green: "green", orange: "orange", red: "red", blue: "blue",
  rejected: "red", auto: "", manual: "blue",
  draft: "", approved: "blue", received: "green", sent: "blue", finalized: "green", low: "orange", out: "red", ok: "green",
};
export function badge(status, label) {
  return `<span class="badge ${BADGE_COLORS[status] ?? ""}">${esc(label ?? String(status).replaceAll("_", " "))}</span>`;
}

export function toast(message, type = "") {
  const box = document.getElementById("toasts");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => el.remove(), type === "error" ? 6000 : 3500);
}

/** Show an error from a failed action. Plan-limit errors get an upgrade hint. */
export function showError(e) {
  let msg = e?.message || String(e);
  if (e?.data?.code === "branch_limit_reached" || e?.data?.code === "user_limit_reached") {
    msg += " " + t("Contact the platform admin to upgrade.");
  }
  toast(msg, "error");
}

/**
 * Modal dialog. `body` is an HTML string or element. Each action:
 * { label, kind: "primary" | "danger" | "", onClick(dialog) } — return false to keep it open.
 */
export function modal({ title, body, actions = [], wide = false, onClose }) {
  const dlg = document.createElement("dialog");
  dlg.className = "modal" + (wide ? " wide" : "");
  dlg.innerHTML = `
    <div class="modal-head"><h2>${esc(title)}</h2><button class="close" aria-label="Close">×</button></div>
    <div class="modal-body"></div>
    <div class="modal-foot"></div>`;
  const bodyEl = dlg.querySelector(".modal-body");
  if (typeof body === "string") bodyEl.innerHTML = body; else if (body) bodyEl.appendChild(body);
  const foot = dlg.querySelector(".modal-foot");
  const all = actions.length ? actions : [{ label: "Close" }];
  all.forEach((a) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `btn ${a.kind ? "btn-" + a.kind : ""}`;
    b.textContent = a.label;
    b.onclick = async () => {
      if (!a.onClick) return close();
      b.disabled = true;
      try {
        const keep = await a.onClick(dlg);
        if (keep !== false) close();
      } catch (e) {
        showFormError(dlg, e);
      } finally {
        b.disabled = false;
      }
    };
    foot.appendChild(b);
  });
  if (!all.length) foot.remove();
  const close = () => { dlg.close(); dlg.remove(); onClose?.(); };
  dlg.querySelector(".close").onclick = close;
  dlg.addEventListener("cancel", (ev) => { ev.preventDefault(); close(); });
  document.body.appendChild(dlg);
  dlg.showModal();
  dlg.closeModal = close;
  return dlg;
}

function showFormError(dlg, e) {
  let box = dlg.querySelector(".modal-body > .form-error");
  if (!box) {
    box = document.createElement("p");
    box.className = "form-error";
    dlg.querySelector(".modal-body").prepend(box);
  }
  box.textContent = e?.message || String(e);
  if (e?.data?.code?.endsWith?.("_limit_reached")) box.textContent += " Contact the platform admin to upgrade.";
  dlg.querySelector(".modal-body").scrollTop = 0;
}

export function confirmBox(message, { title = "Please confirm", ok = "Confirm", danger = false } = {}) {
  return new Promise((resolve) => {
    let answered = false;
    modal({
      title,
      body: `<p>${esc(message)}</p>`,
      actions: [
        { label: "Cancel" },
        { label: ok, kind: danger ? "danger" : "primary", onClick: () => { answered = true; resolve(true); } },
      ],
      onClose: () => { if (!answered) resolve(false); },
    });
  });
}

/**
 * Build form fields. Field: { name, label, type, options:[{value,label}], required, help,
 * full, step, min, placeholder, value }. Types: text, number, email, password, select,
 * checkbox, textarea, checkboxes, date.
 */
export function formHtml(fields, values = {}) {
  return `<div class="form-grid">${fields.map((f) => fieldHtml(f, values[f.name] ?? f.value)).join("")}</div>`;
}

function fieldHtml(f, value) {
  const id = `f_${f.name}`;
  const req = f.required ? " required" : "";
  const cls = `field${f.full || f.type === "textarea" || f.type === "checkboxes" ? " full" : ""}`;
  const help = f.help ? `<span class="help">${esc(f.help)}</span>` : "";
  if (f.type === "heading") return `<h3 class="full" style="margin:6px 0 10px">${esc(f.label)}</h3>`;
  if (f.type === "checkbox") {
    return `<div class="${cls} check"><input type="checkbox" id="${id}" name="${f.name}" ${value ? "checked" : ""}>
      <label for="${id}">${esc(f.label)}</label>${help}</div>`;
  }
  if (f.type === "checkboxes") {
    const chosen = new Set((value || []).map(String));
    return `<div class="${cls}"><label>${esc(f.label)}</label><div class="checks">${f.options
      .map((o) => `<label><input type="checkbox" name="${f.name}" value="${esc(o.value)}" ${chosen.has(String(o.value)) ? "checked" : ""}> ${esc(o.label)}</label>`)
      .join("")}</div>${help}</div>`;
  }
  let input;
  if (f.type === "select") {
    input = `<select id="${id}" name="${f.name}"${req}>${f.options
      .map((o) => `<option value="${esc(o.value)}" ${String(o.value) === String(value ?? "") ? "selected" : ""}>${esc(o.label)}</option>`)
      .join("")}</select>`;
  } else if (f.type === "textarea") {
    input = `<textarea id="${id}" name="${f.name}" rows="${f.rows || 3}"${req}>${esc(value ?? "")}</textarea>`;
  } else {
    input = `<input id="${id}" name="${f.name}" type="${f.type || "text"}" value="${esc(value ?? "")}"${req}
      ${f.step ? `step="${f.step}"` : ""} ${f.min !== undefined ? `min="${f.min}"` : ""}
      ${f.placeholder ? `placeholder="${esc(f.placeholder)}"` : ""} ${f.autocomplete ? `autocomplete="${f.autocomplete}"` : ""}
      ${f.suggest?.length ? `list="dl_${f.name}"` : ""}>${f.suggest?.length
        ? `<datalist id="dl_${f.name}">${f.suggest.map((x) => `<option value="${esc(x)}">`).join("")}</datalist>` : ""}`;
  }
  return `<div class="${cls}"><label for="${id}">${esc(f.label)}${f.required ? " *" : ""}</label>${input}${help}</div>`;
}

/** Read the values of fields built by formHtml from a container. */
export function readForm(root, fields) {
  const out = {};
  for (const f of fields) {
    if (!f.name || f.type === "heading") continue;
    if (f.type === "checkbox") {
      out[f.name] = root.querySelector(`[name="${f.name}"]`).checked;
    } else if (f.type === "checkboxes") {
      out[f.name] = [...root.querySelectorAll(`[name="${f.name}"]:checked`)].map((c) => (f.numeric ? Number(c.value) : c.value));
    } else {
      const el = root.querySelector(`[name="${f.name}"]`);
      let v = el.value.trim();
      if (f.required && v === "") throw new Error(`${f.label} is required.`);
      if (f.type === "number" || f.numeric) v = v === "" ? (f.nullable ? null : undefined) : v;
      else if (v === "" && f.nullable) v = null;
      if (v !== undefined) out[f.name] = v;
    }
  }
  return out;
}

/** Modal with a form; onSubmit(data) runs the API call. */
export function formModal({ title, fields, values = {}, submit = "Save", onSubmit, wide = false, intro = "" }) {
  const body = document.createElement("form");
  body.innerHTML = (intro ? `<div class="muted" style="margin-bottom:12px">${intro}</div>` : "") + formHtml(fields, values);
  body.onsubmit = (e) => { e.preventDefault(); dlg.querySelector(".modal-foot .btn-primary")?.click(); };
  const dlg = modal({
    title, body, wide,
    actions: [{ label: "Cancel" }, { label: submit, kind: "primary", onClick: async () => onSubmit(readForm(body, fields), dlg) }],
  });
  setTimeout(() => body.querySelector("input:not([type=checkbox]),select,textarea")?.focus(), 30);
  return dlg;
}

/**
 * Render a table. columns: [{ label, cls, render(row) => html, sort(row) => value used for sorting }]
 * The table becomes sortable / filterable / paged (DataTables). opts: { search: false } hides the
 * filter box (use it when the page has its own search), { plain: true } keeps a bare table.
 */
export function tableHtml(columns, rows, empty = "Nothing here yet.", opts = {}) {
  if (!rows.length) return `<div class="empty">${esc(empty)}</div>`;
  const attrs = opts.plain ? "" : ` data-search="${opts.search === false ? 0 : 1}"${opts.pageLength ? ` data-page-length="${opts.pageLength}"` : ""}`;
  const noSort = (c) => !c.label || (c.cls || "").includes("actions");
  return `<div class="table-wrap"><table class="table${opts.plain ? "" : " dt"}"${attrs}><thead><tr>${columns
    .map((c) => `<th class="${c.cls || ""}${noSort(c) ? " no-sort" : ""}">${esc(c.label)}</th>`)
    .join("")}</tr></thead><tbody>${rows
    .map((r, i) => `<tr data-i="${i}">${columns.map((c) => {
      const order = c.sort ? ` data-order="${esc(c.sort(r) ?? "")}"` : "";
      return `<td class="${c.cls || ""}"${order}>${c.render(r)}</td>`;
    }).join("")}</tr>`)
    .join("")}</tbody></table></div>`;
}

/** Wire buttons rendered with data-act="name" data-i="row index". */
export function onActions(root, rows, handlers) {
  root.querySelectorAll("[data-act]").forEach((btn) => {
    btn.onclick = async (ev) => {
      ev.preventDefault();
      const tr = btn.closest("[data-i]");
      const row = tr ? rows[Number(tr.dataset.i)] : null;
      const fn = handlers[btn.dataset.act];
      if (!fn) return;
      btn.disabled = true;
      try { await fn(row, btn); } catch (e) { showError(e); } finally { btn.disabled = false; }
    };
  });
}

export function card(title, bodyHtml, actionsHtml = "") {
  return `<section class="card">${title ? `<div class="card-head"><h2>${esc(title)}</h2><div class="actions">${actionsHtml}</div></div>` : ""}
    <div class="card-body">${bodyHtml}</div></section>`;
}

export function printText(text) {
  const w = window.open("", "_blank", "width=420,height=640");
  if (!w) { toast("Allow pop-ups to print.", "error"); return; }
  w.document.write(`<pre style="font:12px/1.35 Consolas,monospace;margin:0">${esc(text)}</pre>`);
  w.document.close();
  w.focus();
  w.print();
}

export const ROLE_LABELS = {
  owner: "Owner", manager: "Branch manager", cashier: "Cashier", waiter: "Waiter", chef: "Chef", rider: "Delivery rider",
  storekeeper: "Storekeeper", accountant: "Accountant", hr: "HR officer",
};
export const MODULE_LABELS = {
  oms: "Orders / POS", inventory: "Inventory", accounts: "Accounts", hrm: "HRM", crm: "CRM",
  reports: "Reports", api: "API / online orders", website: "Website",
};

/**
 * Live events of a branch over a websocket (kitchen tickets, orders, tables).
 * Reconnects by itself. onEvent({event, data}); onState(true|false) for the "live" dot.
 */
export function connectLive(branchId, onEvent, onState = () => {}) {
  let ws;
  let wait = 1000;
  let stopped = false;
  const open = () => {
    const token = store.tokens?.access;
    if (!token || stopped) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws/branch/${branchId}/?token=${encodeURIComponent(token)}`);
    ws.onopen = () => { wait = 1000; onState(true); };
    ws.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch { /* ignore */ } };
    ws.onclose = async (ev) => {
      onState(false);
      if (stopped) return;
      if (ev.code === 4403) await refreshTokens();  // token may have expired
      setTimeout(open, wait);
      wait = Math.min(wait * 2, 30000);
    };
  };
  open();
  const ping = setInterval(() => { if (ws?.readyState === 1) ws.send(JSON.stringify({ type: "ping" })); }, 25000);
  return () => { stopped = true; clearInterval(ping); ws?.close(); };
}

// Fixed reason lists (TB5): cancel / void / refund / discount. Cached per page.
const reasonCache = {};
export async function reasons(kind) {
  if (!reasonCache[kind]) {
    reasonCache[kind] = api(`/reasons/?kind=${kind}&is_active=true`).then((r) => r.map((x) => x.text)).catch(() => []);
  }
  return reasonCache[kind];
}

/** A "Reason" text field that suggests the restaurant's fixed reasons of ``kind`` (typing another is allowed). */
export async function reasonField(kind, extra = {}) {
  return { name: "reason", label: "Reason", required: true, full: true, suggest: await reasons(kind),
    placeholder: "Choose or type a reason", ...extra };
}
