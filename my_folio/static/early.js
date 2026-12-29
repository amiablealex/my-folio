// Runs before the page is drawn, so hidden amounts never flash up.
try {
  if (localStorage.getItem("hide") === "1") document.documentElement.classList.add("priv");
} catch (e) {}
document.documentElement.classList.add("js");
// iPhones zoom in on any box with small text. This stops that; pinching still works.
if (/iP(hone|od)/.test(navigator.userAgent)) {
  document.querySelector("meta[name=viewport]").content += ", maximum-scale=1";
}
