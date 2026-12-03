/*
 * The side menu stays where it was (the same behaviour as the Press Management System).
 * Each menu click loads a new page, which used to send the menu back to the top. The menu's scroll
 * position is remembered for this browser tab and put back on the next page; the highlighted option
 * is kept in view without moving the menu more than needed.
 * Large screens: the menu itself scrolls. Phones: the slide-in menu's body scrolls (put back when it opens).
 */
(function () {
  "use strict";
  const KEY = "pms-nav-scroll";
  const aside = document.getElementById("sidebar");
  if (!aside) return;
  const body = aside.querySelector(".offcanvas-body");
  // whichever of the two can scroll at this screen size
  const scroller = () => {
    const y = getComputedStyle(aside).overflowY;
    return (y === "auto" || y === "scroll") && aside.scrollHeight > aside.clientHeight ? aside : body || aside;
  };
  const read = () => { try { return sessionStorage.getItem(KEY); } catch (e) { return null; } };
  const save = () => {
    try { sessionStorage.setItem(KEY, String(Math.round(scroller().scrollTop))); } catch (e) { /* storage not available */ }
  };
  const active = aside.querySelector(".nav-link.active");

  function place() {
    const el = scroller();
    const saved = read();
    if (saved !== null) el.scrollTop = parseInt(saved, 10) || 0;
    // the highlighted option visible, moving the menu as little as possible
    if (active && el.clientHeight) {
      const a = active.getBoundingClientRect(), n = el.getBoundingClientRect();
      if (a.height && a.top < n.top) el.scrollTop -= (n.top - a.top) + 8;
      else if (a.height && a.bottom > n.bottom) el.scrollTop += (a.bottom - n.bottom) + 8;
    }
  }
  place();
  // some pages finish their layout a moment later: put the menu back once more, unless it was scrolled by hand
  let moved = false;
  ["wheel", "touchmove", "keydown", "mousedown"].forEach((ev) => aside.addEventListener(ev, () => { moved = true; }, { passive: true }));
  const again = () => { if (!moved) place(); };
  if (document.readyState === "complete") setTimeout(again, 0); else window.addEventListener("load", again);
  setTimeout(again, 300);
  // phones: the slide-in menu is put back where it was each time it opens
  aside.addEventListener("shown.bs.offcanvas", place);

  let timer = null;
  const later = () => { clearTimeout(timer); timer = setTimeout(save, 80); };
  aside.addEventListener("scroll", later, { passive: true });
  if (body) body.addEventListener("scroll", later, { passive: true });
  aside.addEventListener("click", (e) => { if (e.target.closest("a")) save(); });
  window.addEventListener("pagehide", save);
})();
