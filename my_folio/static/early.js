// Runs before the page is drawn, so hidden amounts never flash up.
try {
  if (localStorage.getItem("hide") === "1") document.documentElement.classList.add("priv");
} catch (e) {}
document.documentElement.classList.add("js");
