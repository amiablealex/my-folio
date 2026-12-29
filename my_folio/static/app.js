"use strict";
const $ = (s) => document.querySelector(s);
const body = document.body;

// ── Hide amounts ────────────────────────────────────────────────────────
const eye = $("#hide");
if (eye) {
  const root = document.documentElement;
  const show = () => {
    const on = root.classList.contains("priv");
    eye.setAttribute("aria-pressed", on);
    eye.title = on ? "Show amounts" : "Hide amounts";
  };
  eye.addEventListener("click", () => {
    const on = root.classList.toggle("priv");
    try { localStorage.setItem("hide", on ? "1" : "0"); } catch (e) {}
    show();
  });
  show();
}

// ── Net worth figure: covered until clicked, covered again on leaving ────
const cover = $("#nw-show"), figure = $("#nw");
if (cover) {
  const set = (open, focus) => {
    cover.hidden = open;
    figure.hidden = !open;
    if (focus) (open ? figure : cover).focus();
  };
  cover.addEventListener("click", () => set(true, true));
  figure.addEventListener("click", () => set(false, true));
  addEventListener("pagehide", () => set(false));

  // Picking a month or grouping changes the figures in place, so the net worth
  // figure stays open or covered. Without this script they are plain links.
  const parts = ["#nw-month", "#nw", "#nw-change", "#nw-dot", "#accounts", "#sits"];
  let latest = 0;
  document.addEventListener("click", async (e) => {
    const link = e.target.closest("a[data-swap]");
    if (!link || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    const mine = ++latest;
    try {
      const r = await fetch(link.href);
      const next = new DOMParser().parseFromString(await r.text(), "text/html");
      if (mine !== latest) return;
      if (!next.querySelector("#nw")) throw new Error("signed out");
      for (const id of parts) {
        const now = $(id), then = next.querySelector(id);
        now.replaceChildren(...then.childNodes);
        if (id === "#nw-dot") now.style.cssText = then.style.cssText;
      }
      history.replaceState(null, "", link.href);
      const again = [...document.querySelectorAll("a[data-swap]")].find((a) => a.href === link.href);
      if (again && document.activeElement === document.body) again.focus();
    } catch (err) {
      location.assign(link.href);
    }
  });
}

// ── Small helpers ───────────────────────────────────────────────────────
document.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
  const from = document.getElementById(b.dataset.copy);
  try {
    await navigator.clipboard.writeText(from.textContent);
    b.textContent = "Copied";
  } catch (e) {
    getSelection().selectAllChildren(from);
  }
}));

document.querySelectorAll("[data-auto]").forEach((f) =>
  f.addEventListener("change", () => f.requestSubmit()));

// The button asks once more in place: no pop-up box.
document.querySelectorAll("form[data-sure]").forEach((f) => {
  const b = f.querySelector("button");
  const text = b.textContent;
  const reset = () => { b.textContent = text; b.classList.remove("sure"); };
  f.addEventListener("submit", (e) => {
    if (b.classList.contains("sure")) return;
    e.preventDefault();
    b.classList.add("sure");
    b.textContent = f.dataset.sure + "?";
    setTimeout(reset, 5000);
  });
});

document.querySelectorAll(".toast:not(.error)").forEach((t) => setTimeout(() => t.remove(), 6000));

// On a phone the account list starts folded.
const acc = $(".acc");
if (acc && matchMedia("(max-width: 720px)").matches) acc.open = false;

// ── Lock when idle ──────────────────────────────────────────────────────
// The server ends the sign-in by itself. This clears the screen as well, and
// tells the server when someone is reading or typing without loading pages.
if (body.dataset.lock) {
  const limit = body.dataset.lock * 60000;
  const token = $('meta[name="csrf-token"]').content;
  let used = Date.now(), told = Date.now();
  const active = () => {
    if (Date.now() - used > limit) return check();
    used = Date.now();
    if (used - told < 60000) return;
    told = used;
    fetch(body.dataset.ping, {
      method: "POST",
      headers: { "X-CSRFToken": token, "X-Requested-With": "fetch" },
    }).then((r) => { if (r.status !== 204) leave(); }).catch(() => {});
  };
  const leave = () => {
    document.querySelector("main").replaceChildren();
    location.replace(body.dataset.signin);
  };
  const check = () => { if (Date.now() - used > limit) $("#sign-out").requestSubmit(); };
  ["pointerdown", "keydown", "scroll", "input"].forEach((e) =>
    addEventListener(e, active, { passive: true, capture: true }));
  document.addEventListener("visibilitychange", check);
  setInterval(check, 5000);
}
