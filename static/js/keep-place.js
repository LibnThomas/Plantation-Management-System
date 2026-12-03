/*
 * Pages marked with data-keep-place (App Settings): pressing a button that sends a form (Save, Make code,
 * Apply code, Back up now ...) reloads the page, which used to jump back to the top. The scroll position is
 * remembered when the form is sent and put back when the same page comes back; the result message that
 * the page shows at the top is then also shown as a pop-up note where you are, so it isn't missed.
 * Switching tabs (a link, not a form) still opens the new tab at the top.
 */
(function () {
  "use strict";
  const KEY = "pms-keep-place";
  const here = () => window.location.pathname + window.location.search.replace(/[?&]restarting=1/, "");
  let saved = null;
  try { saved = JSON.parse(sessionStorage.getItem(KEY) || "null"); sessionStorage.removeItem(KEY); } catch (e) { saved = null; }

  if (document.querySelector("[data-keep-place]")) {
    document.addEventListener("submit", (e) => {
      const form = e.target;
      if (!form || e.defaultPrevented) return;
      // only forms that come back to this same page (not logout, not the top-bar language / text size)
      let target;
      try { target = new URL(form.getAttribute("action") || window.location.href, window.location.href); } catch (err) { return; }
      if (target.pathname !== window.location.pathname) return;
      try { sessionStorage.setItem(KEY, JSON.stringify({ url: here(), y: Math.round(window.scrollY), at: Date.now() })); } catch (err) { /* ignore */ }
    });
  }

  if (!saved || saved.url !== here() || Date.now() - saved.at > 5 * 60 * 1000) return;
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";
  let moved = false;
  ["wheel", "touchmove", "keydown", "mousedown"].forEach((ev) => window.addEventListener(ev, () => { moved = true; }, { passive: true, once: true }));
  const put = () => { if (!moved) window.scrollTo(0, saved.y); };
  put();
  document.addEventListener("DOMContentLoaded", put);
  window.addEventListener("load", () => { put(); setTimeout(put, 120); });

  // the page's messages (shown at the top) as a note where you are
  function notes() {
    const alerts = Array.from(document.querySelectorAll("main.content > .alert"));
    if (!alerts.length || saved.y < 80) return;
    const box = document.createElement("div");
    box.className = "keep-place-notes";
    alerts.forEach((a) => {
      const copy = a.cloneNode(true);
      copy.classList.add("shadow");
      box.appendChild(copy);
      // results that went well fade away by themselves; problems stay until closed
      if (/alert-(success|info)/.test(a.className)) {
        setTimeout(() => { if (copy.isConnected) bootstrap.Alert.getOrCreateInstance(copy).close(); }, 6000);
      }
    });
    document.body.appendChild(box);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", notes); else notes();
})();
