/*
 * Settings > Notifications: turn PMS push notifications on / off on this device and send a test.
 * The service worker (/sw.js) shows them; the server sends them (core/push.py).
 * pushManager.subscribe() is called straight from the button click (no other waiting first): Safari and
 * Firefox only ask for permission from a click, and subscribe() itself asks for it in every browser.
 */
(function () {
  "use strict";
  const box = document.getElementById("pushBox");
  if (!box) return;
  const T = JSON.parse(document.getElementById("push-text").textContent);
  const q = (k) => box.querySelector(`[data-push="${k}"]`);
  const csrf = box.querySelector("[name=csrfmiddlewaretoken]").value;
  const show = (k, on) => { q(k).hidden = !on; };
  const post = (url, body) => fetch(url, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrf, Accept: "application/json" },
    body: JSON.stringify(body || {}),
  });
  const keyBytes = (b64) => {
    const pad = "=".repeat((4 - (b64.length % 4)) % 4);
    const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
  };
  const say = (text, tone) => { q("note").className = `small mt-2 text-${tone || "muted"}`; q("note").textContent = text; };
  // what went wrong, in words, with the browser's own message for anything else
  function problem(e) {
    const name = (e && e.name) || "", text = (e && e.message) || String(e || "");
    if (name === "NotAllowedError" || (window.Notification && Notification.permission === "denied")) return T.notAllowed;
    const detail = ` (${[name, text].filter(Boolean).join(": ")})`;  // the browser's own words, to find the cause
    if (name === "AbortError" || /push service/i.test(text)) return T.pushService + detail;
    return T.failed + detail;
  }

  let reg = null;  // the service worker, ready before the button can be pressed
  async function refresh() {
    ["on", "off", "test"].forEach((k) => show(k, false));
    q("state").textContent = T.off;
    if (!window.isSecureContext) { show("https", true); return; }
    if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
      show("unsupported", true); return;
    }
    if (!box.dataset.key) return;
    show("denied", Notification.permission === "denied");
    await navigator.serviceWorker.register("/sw.js");
    reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    q("state").textContent = sub ? T.on : T.off;
    q("state").className = "badge " + (sub ? "text-bg-success" : "text-bg-secondary");
    show("on", !sub && Notification.permission !== "denied");
    show("off", !!sub);
    show("test", !!sub);
  }
  q("on").addEventListener("click", () => {
    if (!reg) { say(T.failed, "danger"); return; }
    q("on").disabled = true;
    say(T.asking);
    reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(box.dataset.key) })
      .then(async (sub) => {
        const r = await post(box.dataset.subscribe, { subscription: sub.toJSON() });
        if (!r.ok) throw new Error(`${T.notSaved} (${r.status})`);
        window.location.reload();
      })
      .catch((e) => { console.error("PMS notifications:", e); say(problem(e), "danger"); q("on").disabled = false; });
  });
  q("off").addEventListener("click", async () => {
    try {
      const sub = reg && (await reg.pushManager.getSubscription());
      if (sub) { await post(box.dataset.unsubscribe, { endpoint: sub.endpoint }); await sub.unsubscribe(); }
      window.location.reload();
    } catch (e) { say(problem(e), "danger"); }
  });
  q("test").addEventListener("click", async () => {
    try {
      const r = await post(box.dataset.test);
      const d = await r.json();
      say(d.sent ? T.sent.replace("{n}", d.sent) : T.none, d.sent ? "success" : "danger");
    } catch (e) { say(problem(e), "danger"); }
  });
  refresh().catch((e) => { console.error("PMS notifications:", e); say(problem(e), "danger"); });
})();
