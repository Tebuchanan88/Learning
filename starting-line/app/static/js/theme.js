// Runs before the page paints, so a chosen theme does not flash. Kept out of the page because inline scripts are blocked.
(function () {
  try {
    var t = localStorage.getItem("sl-theme");
    if (t === "light" || t === "dark") document.documentElement.setAttribute("data-theme", t);
  } catch (e) { /* no storage: follow the device */ }
})();
