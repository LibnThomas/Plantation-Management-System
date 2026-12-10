/*
 * Subscription renewal pop-up (the same behaviour as the Press Management System).
 *   - After the expiry date there are a few cool-off days: the pop-up opens once a day (per browser and
 *     login) to warn; nothing is blocked.
 *   - After that the app is locked: saving a form opens the pop-up instead (the server refuses it too).
 *   - "Renew now" (top banner) opens it at any time. An administrator pastes the renewal code right
 *     there; the new expiry date is read from the code.
 * The master login is never locked and never warned.
 */
(function () {
  "use strict";
  const stateEl = document.getElementById("subscription-state");
  if (!stateEl) return;
  let S;
  try { S = JSON.parse(stateEl.textContent); } catch (e) { return; }
  if (!S) return;
  const T = JSON.parse((document.getElementById("renewal-text") || {}).textContent || "{}");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const fill = (text, vals) => String(text || "").replace(/\{(\w+)\}/g, (m, k) => (k in vals ? vals[k] : m));
  const csrf = () => (document.querySelector("[name=csrfmiddlewaretoken]") || {}).value ||
    (document.cookie.match(/(?:^|;\s*)pms_csrftoken=([^;]+)/) || [])[1] || ""; // CSRF_COOKIE_NAME
  let open = null;

  function show(opts) {
    opts = opts || {};
    if (open) return;
    const st = S.status;
    let title, intro, icon, tone;
    if (st === "locked") {
      title = T.needed; intro = fill(T.introLocked, { n: S.grace_days }); icon = "bi-lock-fill"; tone = "danger";
    } else if (st === "grace") {
      title = T.expired; intro = fill(T.introGrace, { date: S.expires_display, lock: S.lock_display });
      icon = "bi-exclamation-triangle-fill"; tone = "warning";
    } else {
      title = T.renew; intro = T.introRenew; icon = "bi-shield-check"; tone = "success";
    }
    let facts = "";
    const row = (k, v, mono) => `<div class="col-6 text-muted">${esc(k)}</div><div class="col-6 fw-semibold${mono ? " font-monospace" : ""}">${esc(v)}</div>`;
    if (S.expires_display) {
      facts += row(st === "active" ? T.validTill : T.expiredOn, S.expires_display);
      if (st === "grace") facts += row(T.daysLeft, S.grace_days_left) + row(T.locksOn, S.lock_display);
      if (st === "locked") facts += row(T.lockedSince, S.lock_display);
    }
    if (S.install_id) facts += row(T.installId, S.install_id, true);
    const body = S.can_renew
      ? `<form data-renew-form novalidate>
          <label class="form-label small fw-semibold" for="renew-code">${esc(T.code)}</label>
          <input id="renew-code" name="code" class="form-control font-monospace" placeholder="XXXXX-XXXXX-XXXXX-..." autocomplete="off" spellcheck="false">
          <div class="small mt-2" data-result aria-live="polite"></div>
          <div class="d-flex justify-content-end gap-2 mt-3">
            <button type="button" class="btn btn-outline-secondary" data-bs-dismiss="modal">${esc(st === "locked" ? T.close : T.later)}</button>
            <button type="submit" class="btn btn-primary"><i class="bi bi-patch-check"></i> ${esc(T.go)}</button>
          </div></form>`
      : `<p class="fw-semibold mb-3">${esc(S.contact)}</p>
         <div class="text-end"><button type="button" class="btn btn-primary" data-bs-dismiss="modal">${esc(T.ok)}</button></div>`;
    const el = document.createElement("div");
    el.className = "modal fade renew-modal";
    el.tabIndex = -1;
    el.innerHTML = `<div class="modal-dialog modal-dialog-centered"><div class="modal-content"><div class="modal-body p-4">
        <div class="d-flex align-items-center gap-3 mb-3"><div class="renew-dot text-bg-${tone}"><i class="bi ${icon}"></i></div>
          <h5 class="mb-0">${esc(title)}</h5></div>
        <p class="small">${esc(intro)}</p>
        ${facts ? `<div class="row g-1 small mb-3 renew-facts">${facts}</div>` : ""}
        ${body}
      </div></div></div>`;
    document.body.appendChild(el);
    const modal = new bootstrap.Modal(el);
    open = modal;
    el.addEventListener("hidden.bs.modal", () => { modal.dispose(); el.remove(); open = null; });
    el.addEventListener("shown.bs.modal", () => { const i = el.querySelector("#renew-code"); if (i) i.focus(); });
    const form = el.querySelector("[data-renew-form]");
    if (form) {
      const input = form.querySelector("#renew-code"), out = form.querySelector("[data-result]"), go = form.querySelector('[type="submit"]');
      input.addEventListener("input", () => { out.className = "small mt-2"; out.textContent = ""; });
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const code = input.value.trim();
        if (!code) { out.className = "small mt-2 text-danger"; out.textContent = T.pasteFirst; input.focus(); return; }
        go.disabled = true;
        try {
          const body = new URLSearchParams({ code });
          const r = await fetch(window.PMS_RENEW_URL || "/settings/subscription/renew/", {
            method: "POST", body, headers: { "X-CSRFToken": csrf(), "X-Requested-With": "fetch" }, credentials: "same-origin",
          });
          const data = await r.json();
          out.className = "small mt-2 " + (data.renewed ? "text-success fw-semibold" : "text-danger");
          out.textContent = data.detail;
          if (data.renewed) { go.innerHTML = `<i class="bi bi-check2"></i> ${esc(T.done)}`; setTimeout(() => window.location.reload(), 1600); return; }
        } catch (err) {
          out.className = "small mt-2 text-danger"; out.textContent = T.failed;
        }
        go.disabled = false;
      });
    }
    modal.show();
  }
  window.PMSRenewal = show;
  document.querySelectorAll("[data-renew]").forEach((b) => b.addEventListener("click", () => show()));
  if (S.is_master) return;

  if (S.status === "locked") {
    // saving is refused by the server; explain it here first instead of sending the form
    const free = ["/login/", "/logout/", "/password/", "/settings/language/", "/settings/text-size/", "/settings/subscription/renew/"];
    document.addEventListener("submit", (e) => {
      const f = e.target;
      if (!f || (f.method || "").toLowerCase() !== "post" || f.hasAttribute("data-renew-form")) return;
      let path = "/";
      try { path = new URL(f.getAttribute("action") || window.location.href, window.location.href).pathname; } catch (err) { return; }
      if (free.indexOf(path) >= 0) return;
      const tab = f.querySelector('[name="tab"]');
      if (path === "/settings/app/" && tab && tab.value === "subscription") return;
      e.preventDefault();
      e.stopPropagation();
      show();
    }, true);
  } else if (S.status === "grace") {
    // once a day (per browser and login) during the cool-off period
    const key = "pms-sub-warned-" + (S.user || "");
    const today = new Date().toISOString().slice(0, 10);
    let shown = null;
    try { shown = localStorage.getItem(key); } catch (e) { /* storage not available */ }
    if (shown !== today) {
      try { localStorage.setItem(key, today); } catch (e) { /* ignore */ }
      setTimeout(() => show(), 500);
    }
  }
})();
