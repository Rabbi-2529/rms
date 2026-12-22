import { api, formModal, homeFor, store, toast } from "./core.js";
import { lang, languageSelect } from "./i18n.js";

// a language picked here (before signing in) is saved on the profile once signed in
languageSelect(document.getElementById("lang-select"), () => localStorage.setItem("rms_lang_picked", "1"));

if (store.tokens && store.user) location.replace(homeFor(store.user));

let mode = "password";
const form = document.getElementById("login-form");
const errorBox = document.getElementById("login-error");

document.querySelectorAll(".tab").forEach((tab) => {
  tab.onclick = () => {
    mode = tab.dataset.mode;
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === tab));
    document.querySelector('[data-for="password"]').hidden = mode !== "password";
    document.querySelector('[data-for="pin"]').hidden = mode !== "pin";
  };
});

form.onsubmit = async (e) => {
  e.preventDefault();
  errorBox.hidden = true;
  const btn = document.getElementById("login-btn");
  btn.disabled = true;
  btn.textContent = "Signing in…";
  const username = form.username.value.trim();
  try {
    const data = mode === "password"
      ? await api("/auth/login/", { method: "POST", auth: false, body: { username, password: form.password.value } })
      : await api("/auth/pin-login/", { method: "POST", auth: false, body: { username, pin: form.pin.value } });
    store.clear();
    store.tokens = { access: data.access, refresh: data.refresh };
    store.user = data.user;
    if (localStorage.getItem("rms_lang_picked")) {
      localStorage.removeItem("rms_lang_picked");
      if (data.user.language !== lang) {
        try { store.user = await api("/auth/me/", { method: "PATCH", body: { language: lang } }); } catch { /* keep going */ }
      }
    }
    data.user = store.user;
    location.href = homeFor(data.user);
  } catch (err) {
    errorBox.textContent = err.status === 401 && !err.message.includes("suspend") && !err.message.includes("disabled")
      ? (mode === "pin" ? "Wrong username or PIN." : "Wrong username or password.")
      : err.message;
    errorBox.hidden = false;
  } finally {
    btn.disabled = false;
    btn.textContent = "Sign in";
  }
};

// demo accounts (shown only in demo mode): a click fills in the sign-in
function useDemo(row) {
  document.querySelector('.tab[data-mode="password"]').click();
  form.username.value = row.dataset.user;
  form.password.value = row.dataset.pass;
  document.querySelectorAll(".demo-row").forEach((r) => r.classList.toggle("picked", r === row));
  document.getElementById("login-btn").focus();
}
document.querySelectorAll(".demo-row").forEach((row) => { row.onclick = () => useDemo(row); });
const wanted = new URLSearchParams(location.search).get("demo");
const wantedRow = wanted && document.querySelector(`.demo-row[data-demo="${CSS.escape(wanted)}"]`);
if (wantedRow) useDemo(wantedRow);

document.getElementById("forgot").onclick = (e) => {
  e.preventDefault();
  formModal({
    title: "Reset password",
    intro: "Enter your account email. If it exists, a reset link is sent to it.",
    fields: [{ name: "email", label: "Email", type: "email", required: true, full: true }],
    submit: "Send link",
    onSubmit: async (data) => {
      await api("/auth/password-reset/", { method: "POST", auth: false, body: data });
      toast("If the email exists, a reset link has been sent.", "success");
    },
  });
};
