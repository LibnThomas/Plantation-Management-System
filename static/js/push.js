/*
 * Settings > Notifications: turn PMS push notifications on / off on this device and send a test.
 * The service worker (/sw.js) shows them; the server sends them (core/push.py).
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

  async function registration() {
    await navigator.serviceWorker.register("/sw.js");
    return navigator.serviceWorker.ready;
  }
  async function refresh() {
    ["on", "off", "test"].forEach((k) => show(k, false));
    if (!window.isSecureContext) { show("https", true); q("state").textContent = T.off; return; }
    if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
      show("unsupported", true); q("state").textContent = T.off; return;
    }
    if (!box.dataset.key) { q("state").textContent = T.off; return; }
    show("denied", Notification.permission === "denied");
    const reg = await registration();
    const sub = await reg.pushManager.getSubscription();
    q("state").textContent = sub ? T.on : T.off;
    q("state").className = "badge " + (sub ? "text-bg-success" : "text-bg-secondary");
    show("on", !sub && Notification.permission !== "denied");
    show("off", !!sub);
    show("test", !!sub);
  }
  q("on").addEventListener("click", async () => {
    try {
      if ((await Notification.requestPermission()) !== "granted") { await refresh(); return; }
      const reg = await registration();
      let sub = await reg.pushManager.getSubscription();
      if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(box.dataset.key) });
      const r = await post(box.dataset.subscribe, { subscription: sub.toJSON() });
      if (!r.ok) throw new Error("not saved");
      window.location.reload();
    } catch (e) { say(T.failed, "danger"); }
  });
  q("off").addEventListener("click", async () => {
    try {
      const reg = await registration();
      const sub = await reg.pushManager.getSubscription();
      if (sub) { await post(box.dataset.unsubscribe, { endpoint: sub.endpoint }); await sub.unsubscribe(); }
      window.location.reload();
    } catch (e) { say(T.failed, "danger"); }
  });
  q("test").addEventListener("click", async () => {
    try {
      const r = await post(box.dataset.test);
      const d = await r.json();
      say(d.sent ? T.sent.replace("{n}", d.sent) : T.none, d.sent ? "success" : "danger");
    } catch (e) { say(T.failed, "danger"); }
  });
  refresh().catch(() => say(T.failed, "danger"));
})();
