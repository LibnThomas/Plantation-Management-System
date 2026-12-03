/*
 * Modules the master login turned off (App Settings > Modules): every link to them disappears - side menu,
 * bottom bar, user menu, dashboard buttons ... - and a menu heading left with nothing under it goes too.
 * The master login still sees the links, marked "Off". (The pages themselves are refused by the server.)
 */
(function () {
  "use strict";
  let D = null;
  try { D = JSON.parse(document.getElementById("modules-off").textContent); } catch (e) { return; }
  if (!D || !D.off || !D.off.length) return;
  const off = new Set(D.off);
  const keyFor = (path) => { for (const [prefix, key] of D.rules) if (path.startsWith(prefix)) return key; return null; };

  function apply(root) {
    root.querySelectorAll("a[href]").forEach((a) => {
      if (a.dataset.moduleChecked) return;
      a.dataset.moduleChecked = "1";
      let url;
      try { url = new URL(a.getAttribute("href"), window.location.href); } catch (e) { return; }
      if (url.origin !== window.location.origin) return;
      const key = keyFor(url.pathname);
      if (!key || !off.has(key)) return;
      if (D.hide) {
        a.hidden = true;
        const li = a.closest("li"); if (li && li.children.length === 1) li.hidden = true;
      } else {
        a.classList.add("module-off");
        if (a.closest(".sidebar")) a.insertAdjacentHTML("beforeend", ` <span class="badge text-bg-secondary module-off-badge">${D.label}</span>`);
      }
    });
    if (!D.hide) return;
    // menu headings with every link under them hidden
    document.querySelectorAll(".sidebar .nav-section").forEach((h) => {
      let el = h.nextElementSibling, any = false;
      while (el && !el.classList.contains("nav-section")) { if (el.matches("a") && !el.hidden) any = true; el = el.nextElementSibling; }
      h.hidden = !any;
    });
  }
  apply(document);
  document.addEventListener("DOMContentLoaded", () => apply(document));
})();
