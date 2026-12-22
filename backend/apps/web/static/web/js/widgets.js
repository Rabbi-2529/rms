// Turns plain form controls and tables into richer widgets, automatically, as pages render them:
//   <select> with many options  -> Select2 (type to search)      opt out: data-plain, force: data-search
//   <input type="date">          -> flatpickr calendar             opt out: data-plain
//   <table class="dt">           -> DataTables (sort, filter, pages); tableHtml() makes these
// Pages keep reading values the usual way (select.value, input.value = "YYYY-MM-DD").
import { calendarLocale, t } from "./i18n.js";

const jq = window.jQuery;
const SELECT_MIN_OPTIONS = 8;

export function enhance(root = document.body) {
  if (!(root instanceof Element)) return;
  const pick = (sel) => [...(root.matches(sel) ? [root] : []), ...root.querySelectorAll(sel)];
  pick("select").forEach(enhanceSelect);
  pick('input[type="date"]').forEach(enhanceDate);
  pick("table.dt").forEach(enhanceTable);
}

let started = false;
/** Watch the page and enhance whatever gets added (pages, dialogs, table redraws). */
export function startEnhancer() {
  if (started) return;
  started = true;
  new MutationObserver((records) => {
    for (const r of records) r.addedNodes.forEach((n) => { if (n.nodeType === 1 && n.isConnected) enhance(n); });
  }).observe(document.body, { childList: true, subtree: true });
  enhance(document.body);
}

/** After changing a select's value or options in code, call this so Select2 shows it. */
export function refreshSelect(sel) {
  if (!sel?.dataset.enhanced || !jq) return;
  // jQuery's trigger would also run the page's own onchange handler; only the display should update
  const handler = sel.onchange;
  sel.onchange = null;
  try { jq(sel).trigger("change.select2"); } finally { sel.onchange = handler; }
}

/** Set a date input's value in code (keeps the calendar in step). */
export function setDate(input, value) {
  if (input?._flatpickr) input._flatpickr.setDate(value || null, false);
  else if (input) input.value = value || "";
}

// ------------------------------------------------------------------ Select2 --
function enhanceSelect(sel) {
  if (!jq?.fn?.select2 || sel.dataset.enhanced || sel.multiple || sel.hasAttribute("data-plain")) return;
  if (!sel.hasAttribute("data-search") && sel.options.length < SELECT_MIN_OPTIONS) return;
  if (sel.closest(".select2-container")) return;
  sel.dataset.enhanced = "1";
  const dialog = sel.closest("dialog");
  const inToolbar = !!sel.closest(".toolbar");
  jq(sel).select2({
    width: inToolbar ? "resolve" : "100%",
    dropdownParent: dialog ? jq(dialog) : jq(document.body),
    dropdownAutoWidth: true,
    language: { noResults: () => "Nothing matches" },
  });
  // keyboard: typing on a focused (closed) select opens the search box
  jq(sel).next(".select2").find(".select2-selection").on("keydown", (e) => {
    if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
      jq(sel).select2("open");
      const box = document.querySelector(".select2-container--open .select2-search__field");
      if (box) { box.value = e.key; box.dispatchEvent(new Event("input", { bubbles: true })); }
      e.preventDefault();
    }
  });
}

// ---------------------------------------------------------------- flatpickr --
function enhanceDate(input) {
  if (!window.flatpickr || input.dataset.enhanced || input.hasAttribute("data-plain")) return;
  input.dataset.enhanced = "1";
  const dialog = input.closest("dialog");
  const min = input.min;
  const max = input.max;
  input.type = "text";
  window.flatpickr(input, {
    ...(calendarLocale ? { locale: calendarLocale } : {}),
    dateFormat: "Y-m-d",
    altInput: true,
    altFormat: "j M Y",
    allowInput: true,
    disableMobile: false,
    monthSelectorType: "static",
    minDate: min || null,
    maxDate: max || null,
    appendTo: dialog || undefined,
    // inside a modal <dialog> the calendar must live in the dialog (top layer) and use fixed position
    position: dialog ? placeFixed : "auto",
    onReady: (_d, _s, fp) => {
      if (fp.altInput) {
        fp.altInput.placeholder = input.placeholder || "Pick a date";
        if (input.style.maxWidth) fp.altInput.style.maxWidth = input.style.maxWidth;
      }
    },
  });
}

function placeFixed(fp) {
  const cal = fp.calendarContainer;
  const r = (fp.altInput || fp.input).getBoundingClientRect();
  cal.style.position = "fixed";
  cal.style.right = "auto";
  const h = cal.offsetHeight || 310;
  const w = cal.offsetWidth || 310;
  const below = r.bottom + 6 + h <= window.innerHeight;
  cal.style.top = `${below ? r.bottom + 6 : Math.max(8, r.top - h - 6)}px`;
  cal.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - w - 8))}px`;
  cal.classList.add("fp-fixed");
}

// --------------------------------------------------------------- DataTables --
function enhanceTable(table) {
  if (!window.DataTable || table.dataset.enhanced) return;
  const body = table.tBodies[0];
  if (!body) return;
  table.dataset.enhanced = "1";
  const n = body.rows.length;
  const pageLength = Number(table.dataset.pageLength) || 25;
  const searchable = table.dataset.search !== "0" && n > 8;
  // eslint-disable-next-line no-new
  new window.DataTable(table, {
    order: [],
    autoWidth: false,
    paging: n > pageLength,
    pageLength,
    lengthChange: false,
    info: n > pageLength,
    searching: searchable,
    columnDefs: [{ targets: "no-sort", orderable: false, searchable: false }],
    language: {
      search: "",
      searchPlaceholder: t("Filter these rows…"),
      zeroRecords: t("Nothing matches."),
      info: t("_START_–_END_ of _TOTAL_"),
      infoFiltered: t("(from _MAX_)"),
      emptyTable: t("Nothing here yet."),
      paginate: { previous: "‹", next: "›", first: "«", last: "»" },
    },
    layout: {
      topStart: null,
      topEnd: searchable ? "search" : null,
      bottomStart: n > pageLength ? "info" : null,
      bottomEnd: n > pageLength ? "paging" : null,
    },
  });
}
