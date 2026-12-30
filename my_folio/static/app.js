"use strict";
const $ = (s, from = document) => from.querySelector(s);
const $$ = (s, from = document) => [...from.querySelectorAll(s)];
const root = document.documentElement;
const body = document.body;
const main = $("#main");
const csrf = $('meta[name="csrf-token"]').content;

const leave = () => {
  main.replaceChildren();
  location.replace(body.dataset.signin);
};

// ── Messages ────────────────────────────────────────────────────────────
let clearing;
const settle = () => {
  clearTimeout(clearing);
  const undo = $("#toasts .undo");
  clearing = setTimeout(() => $("#toasts")?.replaceChildren(), undo ? 9000 : 6000);
};
const say = (text) => {
  const t = document.createElement("div");
  t.className = "toast error";
  t.textContent = text;
  $("#toasts").replaceChildren(t);
  settle();
};
if ($("#toasts")) settle();

// ── What a fresh copy of the page needs ─────────────────────────────────
let uncovered = false; // the net worth figure starts covered on every page
const dress = () => {
  $$("[data-cover]").forEach((b) => (b.hidden = uncovered));
  $$("[data-figure]").forEach((b) => (b.hidden = !uncovered));
  const hidden = root.classList.contains("priv");
  $$("[data-hide]").forEach((b) => {
    b.setAttribute("aria-pressed", hidden);
    b.title = hidden ? "Show amounts" : "Hide amounts";
  });
};
addEventListener("pagehide", () => { uncovered = false; dress(); });

// ── Changing the page without reloading it ──────────────────────────────
// Every change goes to the server, which answers with the whole page. After a
// box saves itself only the figures around it are replaced, so typing in the
// next box is never disturbed. Anything bigger replaces the page's content.
const shape = (from) => $$("[data-save]", from).map((i) => i.id).join();

const replaceAll = (next, { focus, added } = {}) => {
  const was = document.activeElement;
  const id = focus || was?.id;
  const link = was?.closest?.("a[data-swap]")?.getAttribute("href");
  const open = Object.fromEntries($$("details[id]", main).map((d) => [d.id, d.open]));
  const across = $$(".scroll", main).map((e) => [e.scrollLeft, e.scrollTop]);
  const down = scrollY;
  main.replaceChildren(...$("#main", next).childNodes);
  $$("details[id]", main).forEach((d) => { if (d.id in open) d.open = open[d.id]; });
  $$(".scroll", main).forEach((e, i) => { if (across[i]) [e.scrollLeft, e.scrollTop] = across[i]; });
  dress();
  const target = $("[data-focus]", main) || (id && document.getElementById(id)) ||
    (link && $$("a[data-swap]", main).find((a) => a.getAttribute("href") === link));
  target?.focus({ preventScroll: true });
  if (target?.matches("[data-focus]")) target.select?.();
  scrollTo(scrollX, down);
  if (added) { // something new to name: go straight to it
    const box = $$(added, main).pop();
    box?.focus();
    box?.select();
  }
};

const choices = (select) => [...select.options].map((o) => o.value + o.text).join("\n");

const replaceParts = (next) => {
  $$("[data-part]", main).forEach((part) => {
    const now = next.getElementById(part.id);
    if (now && now.innerHTML !== part.innerHTML) {
      const open = $("details", part)?.open;
      part.replaceChildren(...now.childNodes);
      if (open) $("details", part).open = true;
    }
  });
  $$("[data-save]", main).forEach((box) => {
    const now = next.getElementById(box.id);
    box.className = now.className;
    if (box.matches("select") && choices(box) !== choices(now)) { // something in it was renamed
      const chosen = box.value;
      box.replaceChildren(...now.cloneNode(true).childNodes);
      box.value = chosen;
    }
    if (box === document.activeElement || box.dataset.typing) return;
    if (box.type === "checkbox") box.checked = now.checked;
    else if (box.value !== now.value) box.value = now.value;
    if ("placeholder" in box) box.placeholder = now.placeholder;
  });
  dress();
};

let queue = Promise.resolve();
const send = (url, data, how = {}) => (queue = queue.then(async () => {
  let r, text;
  try {
    r = await fetch(url, {
      method: data ? "POST" : "GET",
      body: data,
      headers: { "X-CSRFToken": csrf, "X-Requested-With": "fetch" },
    });
    text = await r.text();
  } catch (e) {
    say(data ? "Not saved. Check your connection." : "Can't reach my-folio.");
    return false;
  }
  if (r.status === 401) { leave(); return false; }
  if (!r.ok) { say(r.status === 422 ? text : "Something went wrong."); return false; }
  const next = new DOMParser().parseFromString(text, "text/html");
  if (!$("#main", next)) { location.assign(r.url); return true; }
  $("#toasts").replaceChildren(...$("#toasts", next).childNodes);
  settle();
  $(".nav").replaceChildren(...$(".nav", next).childNodes);
  if (how.box && shape(next) === shape(main) && !("whole" in how.box.dataset)) replaceParts(next);
  else replaceAll(next, how);
  history.replaceState(null, "", r.url);
  return true;
}).catch(() => { location.reload(); }));

// ── Boxes that save themselves ──────────────────────────────────────────
document.addEventListener("input", (e) => {
  const twin = document.getElementById(e.target.dataset.twin);
  if (twin) twin.value = e.target.value; // a slider and its number move together
  if (!e.target.matches("[data-save]")) return;
  e.target.dataset.typing = "1";
  e.target.removeAttribute("aria-invalid");
});
document.addEventListener("change", (e) => {
  const box = e.target;
  if (!box.matches("[data-save]")) return;
  // A date is "changed" by each digit typed, so wait until typing has stopped.
  clearTimeout(box.waiting);
  if (box.type !== "date" || box !== document.activeElement) return keep(box);
  box.waiting = setTimeout(() => keep(box), 1500);
});
document.addEventListener("focusout", (e) => {
  if (!e.target.waiting) return;
  clearTimeout(e.target.waiting);
  if (e.target.dataset.typing) keep(e.target);
});
const keep = async (box) => {
  box.waiting = 0;
  if (!box.isConnected) return;
  delete box.dataset.typing;
  const data = new FormData();
  data.set("value", box.type === "checkbox" ? (box.checked ? "1" : "0") : box.value);
  const saved = await send(box.dataset.save, data, { box });
  if (saved === false && box.isConnected) {
    box.setAttribute("aria-invalid", "true");
    box.dataset.typing = "1"; // keep what was typed so it can be put right
  }
};
document.addEventListener("focusin", (e) => { if (e.target.matches("input.amount")) e.target.select(); });
document.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || !e.target.matches("input[data-save]")) return;
  e.preventDefault();
  const column = e.target.dataset.column;
  const boxes = $$(column ? `input.amount[data-column="${column}"]` : "input.amount", main);
  const next = boxes[boxes.indexOf(e.target) + 1];
  if (e.target.matches(".amount") && next) next.focus();
  else e.target.blur();
});
document.addEventListener("submit", async (e) => {
  const form = e.target.closest("form[data-form]");
  if (!form) return;
  e.preventDefault();
  await send(form.dataset.form, new FormData(form), { focus: $("input", form).id });
});

document.addEventListener("click", (e) => {
  const on = (s) => e.target.closest(s);
  let hit;
  if ((hit = on("[data-post]"))) {
    const data = new FormData();
    new URLSearchParams(hit.dataset.more).forEach((v, k) => data.append(k, v));
    data.set("value", hit.value);
    send(hit.dataset.post, data, { added: hit.dataset.added });
  } else if ((hit = on("a[data-swap]"))) {
    if (e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    send(hit.href);
  } else if ((hit = on("[data-cover], [data-figure]"))) {
    uncovered = hit.matches("[data-cover]");
    const row = hit.parentElement;
    dress();
    $(uncovered ? "[data-figure]" : "[data-cover]", row).focus();
  } else if ((hit = on("[data-menu]"))) {
    hit.setAttribute("aria-expanded", $(".nav").classList.toggle("open"));
  } else if ($(".nav.open") && !on(".nav")) { // a tap elsewhere closes the menu
    $(".nav").classList.remove("open");
    $("[data-menu]").setAttribute("aria-expanded", false);
  } else if (on("[data-hide]")) {
    const hidden = root.classList.toggle("priv");
    try { localStorage.setItem("hide", hidden ? "1" : "0"); } catch (err) {}
    dress();
  }
});

// On a phone the account list, the filters and the lists in Setup start folded.
const phone = matchMedia("(max-width: 720px)").matches;
$$(".acc, .fold").forEach((d) => {
  const wanted = !!location.hash && d.closest("section")?.id === location.hash.slice(1);
  if (phone) d.open = wanted;
  if (wanted) d.scrollIntoView();
});
if (!phone) $$(".fold > summary").forEach((s) => (s.tabIndex = -1));
dress();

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
document.addEventListener("submit", (e) => {
  const form = e.target.closest("form[data-sure]");
  const b = form && (e.submitter || $("button", form));
  if (!b || b.classList.contains("sure")) return;
  e.preventDefault();
  const text = b.textContent;
  b.classList.add("sure");
  b.textContent = (b.dataset.sure || form.dataset.sure) + "?";
  setTimeout(() => { b.textContent = text; b.classList.remove("sure"); }, 5000);
});

// ── Lock when idle ──────────────────────────────────────────────────────
// The server ends the sign-in by itself. This clears the screen as well, and
// tells the server when someone is reading or typing without loading pages.
if (body.dataset.lock) {
  const limit = body.dataset.lock * 60000;
  let used = Date.now(), told = Date.now();
  const active = () => {
    if (Date.now() - used > limit) return check();
    used = Date.now();
    if (used - told < 60000) return;
    told = used;
    fetch(body.dataset.ping, {
      method: "POST",
      headers: { "X-CSRFToken": csrf, "X-Requested-With": "fetch" },
    }).then((r) => { if (r.status !== 204) leave(); }).catch(() => {});
  };
  const check = () => { if (Date.now() - used > limit) $("#sign-out").requestSubmit(); };
  ["pointerdown", "keydown", "scroll", "input"].forEach((e) =>
    addEventListener(e, active, { passive: true, capture: true }));
  document.addEventListener("visibilitychange", check);
  setInterval(check, 5000);
}
