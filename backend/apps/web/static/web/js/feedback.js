// The guest's rating page, opened from the link on the receipt. No sign-in.
import "./i18n.js";
const token = location.pathname.split("/").filter(Boolean).pop();
const url = `/api/public/feedback/${encodeURIComponent(token)}/`;
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function thanks(text) {
  $("#fb-body").innerHTML = `<div class="fb-done"><div class="fb-big">🙏</div><h2>Thank you!</h2><p class="muted">${esc(text)}</p></div>`;
}

function starInput(name, label, big = false) {
  return `<div class="field"><label>${esc(label)}</label><div class="star-input${big ? " big" : ""}" data-name="${name}">
    ${[1, 2, 3, 4, 5].map((i) => `<button type="button" data-v="${i}" aria-label="${i} star${i > 1 ? "s" : ""}">★</button>`).join("")}</div></div>`;
}

async function main() {
  const res = await fetch(url);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    $("#fb-sub").textContent = "";
    $("#fb-body").innerHTML = `<p class="form-error">${esc(data.detail || "This link is not valid.")}</p>`;
    return;
  }
  $("#fb-restaurant").textContent = data.restaurant;
  $("#fb-sub").textContent = `${data.branch} · order #${data.order}`;
  document.title = `Rate ${data.restaurant}`;
  if (data.submitted) return thanks("Your rating is already in. We hope to see you again soon.");
  $("#fb-body").innerHTML = `<form id="fb-form">
      <p class="center">How was your meal?</p>
      ${starInput("rating", "Overall", true)}
      <div class="form-grid">${starInput("food_rating", "Food")}${starInput("service_rating", "Service")}</div>
      <div class="field"><label for="comment">Anything to tell us?</label><textarea id="comment" name="comment" rows="3" maxlength="2000"></textarea></div>
      <p class="form-error" id="fb-error" hidden></p>
      <button class="btn btn-primary btn-block" type="submit">Send</button>
    </form>`;
  const values = {};
  document.querySelectorAll(".star-input").forEach((box) => {
    box.querySelectorAll("button").forEach((b) => {
      b.onclick = () => {
        values[box.dataset.name] = Number(b.dataset.v);
        box.querySelectorAll("button").forEach((x) => x.classList.toggle("on", Number(x.dataset.v) <= values[box.dataset.name]));
      };
    });
  });
  $("#fb-form").onsubmit = async (e) => {
    e.preventDefault();
    const err = $("#fb-error");
    if (!values.rating) { err.hidden = false; err.textContent = "Tap the stars to give an overall rating."; return; }
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...values, comment: $("#comment").value.trim() }) });
    if (r.ok) return thanks("Your rating helps us cook and serve better.");
    const d = await r.json().catch(() => ({}));
    err.hidden = false;
    err.textContent = (Array.isArray(d) ? d[0] : d.detail) || "Could not send. Please try again.";
  };
}
main();
