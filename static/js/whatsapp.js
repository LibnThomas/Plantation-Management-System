/*
 * Send by WhatsApp (payslip, harvest, processing batch, Daily Labour Count, attendance, individual work):
 * any element with data-whatsapp="<url>" opens a window with the number (from the app's contacts) and the
 * message, both editable. In a list, rows can be ticked and sent together in one message
 * (data-whatsapp-selected="<url of estate:whatsapp_many>"), and the message can be the usual one or only the
 * columns chosen in the window (remembered for each list in this browser).
 * "Open WhatsApp" opens WhatsApp (app on a phone, WhatsApp Web / Desktop on a computer) with the number and the
 * message filled in; it is sent there. No number: WhatsApp asks whom to send it to.
 */
(function () {
  "use strict";
  const el = document.getElementById("waModal");
  if (!el || !window.bootstrap) return;
  const modal = new bootstrap.Modal(el);
  const q = (k) => el.querySelector(`[data-wa="${k}"]`);
  const phone = document.getElementById("waPhone"), text = document.getElementById("waText");
  const more = document.getElementById("waMore"), list = document.getElementById("waContacts");
  const T = JSON.parse(document.getElementById("wa-text").textContent);
  const fill = (t, v) => String(t).replace(/\{(\w+)\}/g, (m, k) => (k in v ? v[k] : m));
  const LAST = "pms-wa-last", COLS = "pms-wa-cols";
  const read = (key) => { try { return JSON.parse(localStorage.getItem(key) || "{}") || {}; } catch (e) { return {}; } };
  const write = (key, kind, value) => {
    try { const all = read(key); all[kind] = value; localStorage.setItem(key, JSON.stringify(all)); } catch (e) { /* not available */ }
  };
  let data = null, job = null, request = 0, timer = null;

  // the number as WhatsApp wants it: country code + number, digits only (98470 12345 -> 919847012345)
  function digits(raw, cc) {
    const s = String(raw || "").trim();
    if (s.startsWith("+")) return s.replace(/\D/g, "");
    let d = s.replace(/\D/g, "");
    if (d.startsWith("00")) return d.slice(2);
    d = d.replace(/^0+/, "");
    return d && d.length <= 10 && cc ? cc + d : d;
  }
  function who() {
    const n = digits(phone.value, data && data.country_code);
    const c = n && data && (data.contacts || []).find((x) => digits(x.phone, data.country_code) === n);
    q("who").textContent = c ? fill(T.for, { name: c.name }) : "";
    q("error").hidden = true;
  }

  // ---- list: ticked rows
  const sendTicked = document.querySelector("[data-whatsapp-selected]");
  const tickAll = document.querySelector("[data-wa-all]");
  const ticks = () => Array.from(document.querySelectorAll("[data-wa-pick]"));
  const shown = (cb) => !cb.closest("tr").hidden;
  function countTicked() {
    if (!sendTicked) return;
    const on = ticks().filter((cb) => cb.checked);
    sendTicked.hidden = !on.length;
    sendTicked.querySelector("[data-wa-count]").textContent = on.length;
    if (tickAll) {
      const visible = ticks().filter(shown);
      tickAll.checked = visible.length > 0 && visible.every((cb) => cb.checked);
      tickAll.indeterminate = !tickAll.checked && visible.some((cb) => cb.checked);
    }
  }
  document.addEventListener("change", (e) => {
    if (e.target.matches("[data-wa-all]")) ticks().filter(shown).forEach((cb) => { cb.checked = e.target.checked; });
    if (e.target.matches("[data-wa-all], [data-wa-pick]")) countTicked();
  });

  // ---- list: which columns go in the message
  // the columns shown in the list (Columns menu above it) are the first choice
  const shownColumns = () => Array.from(document.querySelectorAll("th[data-col]"))
    .filter((th) => th.offsetParent !== null && !th.hidden).map((th) => th.dataset.col);
  function columnsUrl() {
    if (!job.list || job.cols.mode !== "cols" || !job.cols.names.length) return job.url;
    return job.url + (job.url.includes("?") ? "&" : "?") + "cols=" + job.cols.names.map(encodeURIComponent).join(",");
  }
  function drawColumns() {
    const box = q("colsbox"), chips = q("cols");
    box.hidden = !(job.list && data.columns && data.columns.length);
    if (box.hidden) return;
    el.querySelector(`input[name=waMode][value="${job.cols.mode}"]`).checked = true;
    chips.hidden = job.cols.mode !== "cols";
    // made once per opening (not again after each choice: the button clicked keeps its focus)
    if (chips.job === job) {
      chips.querySelectorAll("input").forEach((x) => { x.checked = job.cols.names.includes(x.value); });
      return;
    }
    chips.job = job;
    chips.innerHTML = "";
    data.columns.forEach((c) => {
      const id = "waCol-" + c.name;
      const wrap = document.createElement("span");
      const box2 = document.createElement("input");
      box2.type = "checkbox"; box2.className = "btn-check"; box2.id = id; box2.value = c.name;
      box2.checked = job.cols.names.includes(c.name);
      const label = document.createElement("label");
      label.className = "btn btn-sm btn-outline-success"; label.htmlFor = id; label.textContent = c.label;
      wrap.append(box2, label);
      chips.appendChild(wrap);
    });
  }
  function saveColumns() { write(COLS, job.kind, job.cols); }
  el.addEventListener("change", (e) => {
    if (!job) return;
    if (e.target.name === "waMode") {
      job.cols.mode = e.target.value;
      if (job.cols.mode === "cols" && !job.cols.names.length) {
        const all = data.columns.map((c) => c.name), seen = shownColumns().filter((n) => all.includes(n));
        job.cols.names = seen.length ? seen : all;
      }
      saveColumns();
      drawColumns();
      load();
    } else if (e.target.closest("[data-wa=cols]")) {
      const names = Array.from(q("cols").querySelectorAll("input:checked")).map((x) => x.value);
      if (!names.length) { e.target.checked = true; return; }  // at least one column
      job.cols.names = data.columns.map((c) => c.name).filter((n) => names.includes(n));  // in the list's order
      saveColumns();
      clearTimeout(timer);
      timer = setTimeout(load, 250);
    }
  });

  // ---- the window
  async function load() {
    const n = ++request, first = !data || data._job !== job;
    q("send").disabled = true;
    if (first) { q("loading").hidden = false; q("form").hidden = true; }
    let got;
    try {
      const r = await fetch(columnsUrl(), { credentials: "same-origin" });
      got = await r.json();
      if (!got.ok) throw new Error("not ok");
    } catch (err) {
      if (n === request) { q("loading").hidden = false; q("loading").textContent = T.failed; }
      return;
    }
    if (n !== request) return;  // a newer choice is on its way
    got._job = job;
    data = got;
    if (first) {
      list.innerHTML = "";
      (data.contacts || []).forEach((c) => {
        const o = document.createElement("option");
        o.value = c.phone; o.label = c.name; o.textContent = c.name;
        list.appendChild(o);
      });
      // the person's own number; for harvest / processing the App Settings number, else the last one used here
      phone.value = data.phone || read(LAST)[job.kind] || "";
      who();
    }
    text.value = data.text;
    more.checked = false;
    q("morebox").hidden = !data.more;
    drawColumns();
    q("loading").hidden = true;
    q("form").hidden = false;
    q("send").disabled = false;
  }

  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-whatsapp], [data-whatsapp-selected]");
    if (!b) return;
    e.preventDefault();
    let url = b.dataset.whatsapp;
    if (b.hasAttribute("data-whatsapp-selected")) {
      const ids = ticks().filter((cb) => cb.checked).map((cb) => cb.value);
      if (!ids.length) return;
      url = b.dataset.whatsappSelected + "?ids=" + ids.join(",");
    }
    const kind = b.dataset.whatsappKind || "";
    const saved = read(COLS)[kind] || {};
    job = {
      url, kind, list: b.hasAttribute("data-whatsapp-list"),
      cols: { mode: saved.mode === "cols" ? "cols" : "usual", names: Array.isArray(saved.names) ? saved.names : [] },
    };
    data = null;
    q("loading").textContent = T.loading;
    q("error").hidden = true;
    q("colsbox").hidden = true;
    modal.show();
    load();
  });
  more.addEventListener("change", () => { text.value = more.checked ? data.more : data.text; });
  phone.addEventListener("input", who);

  // the phone's own contacts, where the browser can open them (Chrome on Android)
  if (navigator.contacts && typeof navigator.contacts.select === "function") {
    q("pick").hidden = false;
    q("pick").addEventListener("click", async () => {
      try {
        const [c] = await navigator.contacts.select(["name", "tel"], { multiple: false });
        if (c && c.tel && c.tel.length) { phone.value = c.tel[0]; who(); }
      } catch (err) { /* closed or not allowed */ }
    });
  }

  q("send").addEventListener("click", () => {
    const raw = phone.value.trim();
    const n = raw ? digits(raw, data.country_code) : "";
    if (raw && (n.length < 8 || n.length > 15)) {
      q("error").textContent = T.bad;
      q("error").hidden = false;
      phone.focus();
      return;
    }
    if (raw) write(LAST, job.kind, raw);
    window.open(`https://wa.me/${n}?text=${encodeURIComponent(text.value)}`, "_blank", "noopener");
    modal.hide();
  });
})();
