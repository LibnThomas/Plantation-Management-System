/*
 * An eye button inside every password box: shows / hides what was typed.
 * Used on all pages (also the login page and Admin / Users); boxes added later get one too.
 */
(function () {
  "use strict";
  const EYE = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>';
  const EYE_OFF = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>';
  const lang = (document.documentElement.lang || "en").slice(0, 2);
  const WORDS = {
    en: ["Show password", "Hide password"],
    ml: ["പാസ്‌വേഡ് കാണിക്കുക", "പാസ്‌വേഡ് മറയ്ക്കുക"],
    hi: ["पासवर्ड दिखाएँ", "पासवर्ड छिपाएँ"],
    ta: ["கடவுச்சொல்லைக் காட்டு", "கடவுச்சொல்லை மறை"],
  }[lang] || ["Show password", "Hide password"];

  function add(input) {
    if (input.dataset.eye) return;
    input.dataset.eye = "1";
    const wrap = document.createElement("span");
    wrap.className = "pw-wrap";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "pw-eye";
    btn.innerHTML = EYE;
    btn.tabIndex = 0;
    const label = (shown) => { btn.setAttribute("aria-label", WORDS[shown ? 1 : 0]); btn.title = WORDS[shown ? 1 : 0]; };
    label(false);
    btn.addEventListener("mousedown", (e) => e.preventDefault()); // keep the cursor in the box
    btn.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.innerHTML = show ? EYE_OFF : EYE;
      label(show);
      input.focus({ preventScroll: true });
    });
    wrap.appendChild(btn);
    // a form that is sent goes back to hidden, so the browser never keeps it as plain text
    if (input.form) input.form.addEventListener("submit", () => { input.type = "password"; });
  }

  function scan(root) {
    (root || document).querySelectorAll('input[type="password"]').forEach(add);
  }
  window.PMSPasswordEyes = scan;
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => scan());
  else scan();
  new MutationObserver((list) => {
    list.forEach((m) => m.addedNodes.forEach((n) => {
      if (n.nodeType !== 1) return;
      if (n.matches && n.matches('input[type="password"]')) add(n);
      else if (n.querySelectorAll) scan(n);
    }));
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
