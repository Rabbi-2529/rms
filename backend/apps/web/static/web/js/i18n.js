// RMS web app — Bangla / English.
//
// Pages are written in English. When the chosen language is not English this module loads
// /static/web/i18n/<lang>.json and translates the page as it is drawn: every text node and the
// placeholder / title / aria-label of every element whose English text is in the dictionary.
// A MutationObserver keeps doing this for everything added later (tables, modals, toasts, charts).
//
//   texts:    { "Save": "সংরক্ষণ করুন", ... }              exact text (spaces collapsed)
//   patterns: { "Table {0} has {1} orders": "টেবিল {0}-এ {1}টি অর্ডার" }   {n} = any text, itself translated
//
// Mark an element translate="no" (or class "notranslate") to keep it as it is. Use t() in code for
// text that never reaches the page as its own text node (confirm(), DataTables labels, errors).

const KEY = "rms_lang";
export const LANGS = { en: "English", bn: "বাংলা" };

function pick() {
  const fixed = document.documentElement.dataset.lang;   // a restaurant website has one language
  if (LANGS[fixed]) return fixed;
  const saved = localStorage.getItem(KEY);
  if (LANGS[saved]) return saved;
  try {
    const u = JSON.parse(localStorage.getItem("rms_user") || "null");
    if (LANGS[u?.language]) return u.language;
  } catch { /* ignore */ }
  return (navigator.language || "").toLowerCase().startsWith("bn") ? "bn" : "en";
}

export const lang = pick();
document.documentElement.lang = lang;

let texts = {};
let rawPatterns = {};
let patterns = [];

const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
function compile(map) {
  return Object.entries(map).map(([en, out]) => {
    const parts = en.split(/\{(\d+)\}/);
    let re = "^";
    const order = [];
    let longest = "";
    parts.forEach((p, i) => {
      if (i % 2) { re += "([\\s\\S]+?)"; order.push(Number(p)); } else { re += esc(p); if (p.length > longest.length) longest = p; }
    });
    return { re: new RegExp(re + "$"), order, out, longest, size: en.length };
  }).filter((p) => p.longest.trim().length >= 2)
    .sort((a, b) => b.longest.length - a.longest.length || b.size - a.size);
}

if (lang !== "en") {
  try {
    const res = await fetch(`/static/web/i18n/${lang}.json`, { cache: "no-cache" });
    const data = await res.json();
    texts = data.texts || {};
    rawPatterns = data.patterns || {};
    patterns = compile(rawPatterns);
  } catch (e) {
    console.warn("Translations could not be loaded", e);
  }
}

// ------------------------------------------------------------ dates ----
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const BN_MONTHS = ["জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর"];
const BN_MONTHS_SHORT = ["জানু", "ফেব্রু", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টে", "অক্টো", "নভে", "ডিসে"];
const BN_DAYS = ["রবিবার", "সোমবার", "মঙ্গলবার", "বুধবার", "বৃহস্পতিবার", "শুক্রবার", "শনিবার"];
const BN_DAYS_SHORT = ["রবি", "সোম", "মঙ্গল", "বুধ", "বৃহঃ", "শুক্র", "শনি"];
const DATE_WORDS = {};
MONTHS.forEach((m, i) => { DATE_WORDS[m] = BN_MONTHS[i]; DATE_WORDS[m.slice(0, 3)] = BN_MONTHS_SHORT[i]; });
DATE_WORDS.Sept = BN_MONTHS_SHORT[8];
DAYS.forEach((d, i) => { DATE_WORDS[d] = BN_DAYS[i]; DATE_WORDS[d.slice(0, 3)] = BN_DAYS_SHORT[i]; });
Object.assign(DATE_WORDS, { AM: "AM", PM: "PM", am: "am", pm: "pm" });
const DATE_TEXT = new RegExp(`^[\\d\\s.,:/–\\-·()]*(?:(?:${Object.keys(DATE_WORDS).join("|")})\\.?[\\d\\s.,:/–\\-·()]*)+$`);

/** Flatpickr locale for the chosen language (null for English). */
export const calendarLocale = lang === "bn" ? {
  weekdays: { shorthand: BN_DAYS_SHORT, longhand: BN_DAYS },
  months: { shorthand: BN_MONTHS_SHORT, longhand: BN_MONTHS },
  rangeSeparator: " থেকে ",
  firstDayOfWeek: 0,
} : null;

// ------------------------------------------------------- translation ----
function lookup(s) {
  if (!s) return s;
  const hit = texts[s];
  if (hit !== undefined) return hit;
  // "Name:" / "Name *" / "Loading…" / "Save." — try without the trailing mark
  const m = s.match(/^([\s\S]*?)(\s*[:*…?.!·]+)$/);
  if (m && m[1]) { const r = lookup(m[1]); if (r != null) return r + m[2]; }
  if (/^[\d\s.,:%+\-–—/()#×৳$]*$/.test(s)) return s;            // numbers, money, times
  for (const p of patterns) {
    if (!s.includes(p.longest)) continue;
    const r = p.re.exec(s);
    if (!r) continue;
    let out = p.out;
    p.order.forEach((n, i) => { out = out.replace(`{${n}}`, () => translate(r[i + 1])); });
    return out;
  }
  if (DATE_TEXT.test(s)) return s.replace(/[A-Za-z]+/g, (w) => DATE_WORDS[w] ?? w);
  // "· Sales summary", "Owner · Demo Kitchen", "Rent, Cash in hand": translate the pieces
  const lead = s.match(/^([·•–—+]\s*)([\s\S]+)$/);
  if (lead) { const r = translate(lead[2]); return r === lead[2] ? null : lead[1] + r; }
  for (const sep of [" · ", ", ", " – "]) {
    if (!s.includes(sep)) continue;
    const parts = splitOutside(s, sep);
    if (parts.length < 2) continue;
    const out = parts.map((p) => translate(p));
    if (out.some((x, i) => x !== parts[i])) return out.join(sep);
  }
  return null;
}

// split on sep, but not inside brackets: "Utilities (electricity, gas, water), Bank"
function splitOutside(s, sep) {
  const parts = [];
  let depth = 0, start = 0;
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (c === "(") depth++;
    else if (c === ")") depth = Math.max(0, depth - 1);
    else if (depth === 0 && s.startsWith(sep, i)) { parts.push(s.slice(start, i)); start = i + sep.length; i += sep.length - 1; }
  }
  parts.push(s.slice(start));
  return parts;
}

/** Translate one piece of English text (null/undefined pass through). */
export function translate(s) {
  if (lang === "en" || s == null) return s;
  const str = String(s);
  if (!/[A-Za-z]/.test(str)) return str;
  const m = str.match(/^(\s*)([\s\S]*?)(\s*)$/);
  const core = m[2].replace(/\s+/g, " ");
  const out = lookup(core);
  return out == null || out === core ? str : m[1] + out + m[3];
}

/** t("Text") or t("Delete {0}?", name): translate text written in code. */
export function t(s, ...args) {
  let out = lang === "en" ? s : texts[s] ?? rawPatterns[s] ?? translate(s);
  args.forEach((a, i) => { out = out.replaceAll(`{${i}}`, String(a)); });
  return out;
}

// --------------------------------------------------------- the page ----
const ATTRS = ["placeholder", "title", "aria-label"];
const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "CODE", "PRE", "NOSCRIPT"]);
const done = new WeakMap();   // text node -> the value we put there

function skipped(el) {
  for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
    if (SKIP.has(e.tagName) || e.getAttribute("translate") === "no" || e.classList.contains("notranslate") || e.isContentEditable) return true;
  }
  return false;
}

function doText(node) {
  const v = node.nodeValue;
  if (!v || done.get(node) === v || !/[A-Za-z]/.test(v)) return;
  if (skipped(node.parentElement)) return;
  const out = translate(v);
  done.set(node, out);
  if (out !== v) node.nodeValue = out;
}

function doAttrs(el) {
  for (const a of ATTRS) {
    const v = el.getAttribute(a);
    if (v && /[A-Za-z]/.test(v)) {
      const out = translate(v);
      if (out !== v) el.setAttribute(a, out);
    }
  }
}

function walk(root) {
  if (root.nodeType === 3) { doText(root); return; }
  if (root.nodeType !== 1 && root.nodeType !== 11) return;
  if (root.nodeType === 1) { if (skipped(root)) return; doAttrs(root); }
  const it = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
  for (let n = it.nextNode(); n; n = it.nextNode()) {
    if (n.nodeType === 3) doText(n); else doAttrs(n);
  }
}

function doTitle() {
  const parts = document.title.split(" · ");
  const out = parts.map((p) => translate(p)).join(" · ");
  if (out !== document.title) document.title = out;
}

if (lang !== "en") {
  walk(document.body || document.documentElement);
  doTitle();
  new MutationObserver((list) => {
    for (const m of list) {
      if (m.type === "childList") m.addedNodes.forEach(walk);
      else if (m.type === "characterData") doText(m.target);
      else if (m.type === "attributes") doAttrs(m.target);
      if (m.target.nodeName === "TITLE" || m.target.parentNode?.nodeName === "TITLE") doTitle();
    }
  }).observe(document.documentElement, {
    childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS,
  });
}
document.documentElement.classList.remove("i18n-wait");

// --------------------------------------------------------- switching ----
/** Remember the language on this device; `save` (optional) stores it on the person's profile first. */
export async function setLang(code, save) {
  if (!LANGS[code]) return;
  if (save) await save(code);
  localStorage.setItem(KEY, code);
  location.reload();
}

/** Fill a <select> with the languages and switch on change. */
export function languageSelect(sel, save) {
  if (!sel) return;
  sel.setAttribute("translate", "no");
  sel.innerHTML = Object.entries(LANGS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
  sel.value = lang;
  sel.onchange = () => setLang(sel.value, save).catch((e) => { sel.value = lang; console.error(e); });
}

/** Follow the language saved on the profile (another device may have changed it). True if the page reloads. */
export function followProfile(user) {
  if (!user || !LANGS[user.language] || user.language === lang) return false;
  localStorage.setItem(KEY, user.language);
  location.reload();
  return true;
}
