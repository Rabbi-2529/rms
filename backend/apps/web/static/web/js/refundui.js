// Refund dialog (TB5): give money back by the ways the bill was paid, with a reason; optionally put food back in stock.
import { api, esc, modal, money, reasons, t as tr, toast } from "./core.js";

export async function refundDialog(orderId, done = () => {}) {
  const info = await api(`/orders/${orderId}/refund/`);
  if (!info.refundable.length) throw new Error(tr("Nothing left to give back on this bill."));
  const list = await reasons("refund");
  const closed = info.status === "completed";
  const b = document.createElement("div");
  b.innerHTML = `
    <p class="muted small">${esc(tr(closed
      ? "The bill is closed: the refund is booked as a sales return. Cash goes out of your open shift's drawer."
      : "The bill is still open: the money given back is taken off what was paid. Cancel the order after a full refund."))}</p>
    <table class="table rf-lines"><thead><tr><th>${esc(tr("Paid by"))}</th><th class="num">${esc(tr("Can give back"))}</th><th class="num">${esc(tr("Give back"))}</th></tr></thead>
    <tbody>${info.refundable.map((r) => `<tr><td>${esc(r.name)}</td><td class="num">${money(r.amount)}</td>
      <td class="num"><input type="number" step="0.01" min="0" max="${esc(r.amount)}" value="0" data-key="${esc(r.key)}" style="width:110px"></td></tr>`).join("")}
    </tbody><tfoot><tr><th colspan="2">${esc(tr("Total"))}</th><th class="num" id="rf-total">${money(0)}</th></tr></tfoot></table>
    <div class="row" style="gap:8px;margin:8px 0 14px"><button type="button" class="btn btn-sm" id="rf-all">${esc(tr("Give back everything"))}</button></div>
    <div class="form-grid">
      <div class="field full"><label for="rf-reason">${esc(tr("Reason"))} *</label>
        <input id="rf-reason" list="rf-reasons" required placeholder="${esc(tr("Choose or type a reason"))}">
        <datalist id="rf-reasons">${list.map((x) => `<option value="${esc(x)}">`).join("")}</datalist></div>
      <div class="field full"><label for="rf-note">${esc(tr("Note"))}</label><input id="rf-note" maxlength="255"></div>
    </div>
    ${closed && info.restockable.length ? `<h3 style="margin:12px 0 6px">${esc(tr("Put back in stock"))}</h3>
      <p class="muted small">${esc(tr("Only for food that was not made or not served: its ingredients go back to stock."))}</p>
      ${info.restockable.map((r) => `<div class="row" style="justify-content:space-between;margin-bottom:6px"><span>${esc(r.name)} <span class="muted">× ${r.quantity}</span></span>
        <input type="number" min="0" max="${r.quantity}" step="1" value="0" data-restock="${r.id}" style="width:80px"></div>`).join("")}` : ""}
    ${info.refunds.length ? `<h3 style="margin:14px 0 6px">${esc(tr("Earlier refunds"))}</h3>${info.refunds.map((r) =>
      `<div class="small">${esc(r.number)} · ${money(r.amount)} · ${esc(r.reason)} <span class="muted">${esc(r.by)}</span></div>`).join("")}` : ""}`;
  const inputs = [...b.querySelectorAll("[data-key]")];
  const sum = () => { b.querySelector("#rf-total").textContent = money(inputs.reduce((s, i) => s + (Number(i.value) || 0), 0)); };
  inputs.forEach((i) => { i.oninput = sum; });
  b.querySelector("#rf-all").onclick = () => { inputs.forEach((i) => { i.value = i.max; }); sum(); };
  modal({
    title: `${tr("Refund")} #${info.number}`, body: b, wide: true,
    actions: [{ label: tr("Close") }, { label: tr("Give money back"), kind: "danger", onClick: async () => {
      const lines = inputs.map((i) => ({ key: i.dataset.key, amount: i.value })).filter((l) => Number(l.amount) > 0);
      if (!lines.length) throw new Error(tr("Enter how much to give back."));
      const reason = b.querySelector("#rf-reason").value.trim();
      if (!reason) throw new Error(tr("Choose or type a reason for the refund."));
      const restock = [...b.querySelectorAll("[data-restock]")].map((i) => ({ item: Number(i.dataset.restock), quantity: i.value }))
        .filter((x) => Number(x.quantity) > 0);
      const out = await api(`/orders/${orderId}/refund/`, { method: "POST",
        body: { lines, reason, note: b.querySelector("#rf-note").value, restock } });
      const total = lines.reduce((s, l) => s + Number(l.amount), 0);
      toast(tr("Refunded {0}.", money(total)), "success");
      done(out);
    } }],
  });
}
