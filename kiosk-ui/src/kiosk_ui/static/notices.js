// The notice bar on the staff pages (admin, analytics, faculty): the same notices the kiosk shows (announcements and
// faculty on leave), from /api/announcements. The latest stays at the top; a new one pops up first, then settles into
// the bar. Polled every 15 s, so a notice added on one page reaches the others within that time.
"use strict";

(() => {
  const SEEN = "staff.seenNotices";
  const FRESH_MS = 30 * 60 * 1000;  // older notices go straight to the bar, without a pop-up
  const nav = document.querySelector("nav.site-nav");
  if (!nav) return;

  const bar = document.createElement("div");
  bar.className = "staff-notices";
  bar.setAttribute("role", "region");
  bar.setAttribute("aria-label", "Notices");
  bar.hidden = true;
  nav.after(bar);
  const pops = document.createElement("div");
  pops.className = "staff-pops";
  document.body.append(pops);

  const seen = new Set(JSON.parse(localStorage.getItem(SEEN) || "[]"));
  const remember = () => localStorage.setItem(SEEN, JSON.stringify([...seen].slice(-200)));
  const newest = (list) => [...list].sort((a, b) => Date.parse(b.created_at || 0) - Date.parse(a.created_at || 0));
  const label = (n) => (n.kind === "leave" ? "On leave" : n.audience ? `For ${n.audience}` : "Notice");

  function item(n) {
    const li = document.createElement("li");
    li.className = `staff-notice ${n.kind === "leave" ? "leave" : ""}`;
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = label(n);
    li.append(tag, document.createTextNode(n.text));
    return li;
  }

  function render(list) {
    bar.hidden = !list.length;
    if (!list.length) return;
    const ul = document.createElement("ul");
    ul.append(...list.map(item));
    const head = document.createElement("strong");
    head.className = "staff-notices-head";
    head.textContent = list.length === 1 ? "Notice" : `${list.length} notices`;
    bar.replaceChildren(head, ul);
  }

  function pop(n) {
    const card = document.createElement("div");
    card.className = "staff-pop";
    card.setAttribute("role", "status");
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = n.kind === "leave" ? "Faculty on leave" : `New notice${n.audience ? ` · for ${n.audience}` : ""}`;
    const p = document.createElement("p");
    p.textContent = n.text;
    const ok = document.createElement("button");
    ok.type = "button";
    ok.className = "secondary small";
    ok.textContent = "OK";
    card.append(tag, p, ok);
    pops.append(card);
    const close = () => {
      card.classList.add("leaving");
      setTimeout(() => card.remove(), 450);
      bar.classList.remove("ping");
      void bar.offsetWidth;
      bar.classList.add("ping");
    };
    ok.addEventListener("click", close);
    setTimeout(close, 7000);
  }

  async function load() {
    let list;
    try {
      const res = await fetch("/api/announcements", { cache: "no-store" });
      if (!res.ok) return;
      list = newest(await res.json());
    } catch { return; }
    render(list);
    const fresh = list.filter((n) => !seen.has(n.id) && Date.now() - Date.parse(n.created_at || 0) < FRESH_MS);
    for (const n of list) seen.add(n.id);
    remember();
    fresh.slice(0, 3).reverse().forEach((n, i) => setTimeout(() => pop(n), i * 900));
  }

  load();
  setInterval(load, 15000);
})();
