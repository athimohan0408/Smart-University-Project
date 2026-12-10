// The faculty dashboard (/faculty): my day and my status, every classroom through a day, and booking a free one.
// A booking shows here for everyone within 15 s (the page polls) and the kiosk stops offering the room as free.
// API: /api/admin (admin_api.py): /me, /my-day, /rooms/day, /room-bookings, /faculty/{id}/status.
"use strict";

const $ = (id) => document.getElementById(id);
const S = { me: null, day: null, bookings: null, timer: null };
const DAY_START = 7 * 60 + 30, DAY_END = 17 * 60;  // the timetable's day, 07:30-17:00
const POLL_MS = 15000;

async function call(path, { method = "GET", body } = {}) {
  const opts = { method, headers: {} };
  if (body !== undefined) { opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
  const res = await fetch(`/api/admin${path}`, opts);
  const data = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (res.status === 401 && S.me) { S.me = null; gate(); }
  if (!res.ok) {
    const detail = Array.isArray(data?.detail) ? data.detail.map((d) => d.msg).join("; ") : data?.detail;
    throw new Error(detail || `Something went wrong (HTTP ${res.status}).`);
  }
  return data;
}

function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") n.className = v;
    else if (k === "style") n.style.cssText = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) n.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined) n.append(kid.nodeType ? kid : String(kid));
  return n;
}

function flash(text, bad = false) {
  const f = $("flash");
  f.textContent = text;
  f.className = `flash${bad ? " bad" : ""}`;
  f.hidden = false;
  clearTimeout(flash.t);
  flash.t = setTimeout(() => { f.hidden = true; }, bad ? 9000 : 4000);
}

async function act(button, fn, done) {
  if (button) button.disabled = true;
  try { const r = await fn(); if (done) flash(done); return r ?? true; }
  catch (e) { flash(e.message, true); return undefined; }
  finally { if (button) button.disabled = false; }
}

function toast(text) {
  const t = el("div", { class: "toast", role: "status" }, text);
  $("toasts").append(t);
  setTimeout(() => { t.classList.add("leaving"); setTimeout(() => t.remove(), 400); }, 8000);
}

const pad = (n) => String(n).padStart(2, "0");
const localDay = (d = new Date()) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const nowHM = (d = new Date()) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
const mins = (hm) => { const [h, m] = hm.split(":").map(Number); return h * 60 + m; };
const hm = (m) => `${pad(Math.floor(m / 60))}:${pad(m % 60)}`;
const dayName = (iso) => (iso === localDay() ? "today" : new Date(`${iso}T00:00`).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }));
const formData = (form) => Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, typeof v === "string" ? v.trim() : v]));

// ---------- signing in ----------
function gate() {
  clearInterval(S.timer);
  $("app").hidden = true;
  $("who").hidden = $("signout").hidden = true;
  $("gate").hidden = false;
  $("signin").querySelector("input").focus();
}

async function signedIn(me) {
  S.me = me;
  $("gate").hidden = true;
  $("app").hidden = false;
  $("who").hidden = $("signout").hidden = false;
  $("who").textContent = `${me.name} · ${me.role === "admin" ? "department office" : "faculty"}`;
  if (!$("tl-day").value) $("tl-day").value = localDay();
  const f = $("bk-form");
  if (!f.elements.day.value) f.elements.day.value = localDay();
  f.elements.day.min = localDay();
  S.bookings = null;
  await refresh();
  clearInterval(S.timer);
  S.timer = setInterval(refresh, POLL_MS);
}

$("signin").addEventListener("submit", async (e) => {
  e.preventDefault();
  const err = $("signin").querySelector(".error");
  err.textContent = "";
  try { await signedIn(await call("/login", { method: "POST", body: formData($("signin")) })); }
  catch (x) { err.textContent = x.message; }
});
$("signout").addEventListener("click", async () => { await call("/logout", { method: "POST" }).catch(() => {}); S.me = null; gate(); });

async function refresh() {
  try { await Promise.all([loadMyDay(), loadRooms(), loadBookings(), window.Absences.load()]); }
  catch (e) { flash(e.message, true); }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && S.me) refresh(); });

// ---------- my day ----------
const QUICK = [
  ["In the cabin", "in", () => null],
  ["In a meeting (1 hour)", "meeting", () => hm(Math.min(new Date().getHours() * 60 + new Date().getMinutes() + 60, 23 * 60 + 59))],
  ["Out of office today", "out", () => null],
  ["On leave today", "on_leave", () => null],
];

async function loadMyDay() {
  const d = await call("/my-day");
  S.myDay = d;
  const mine = Boolean(d.faculty_id);
  $("md-status").textContent = !mine
    ? "This account isn't linked to a faculty member, so it has no timetable or status. You can still book classrooms."
    : d.status ? `The kiosk says: ${d.status}.` : "No status set: the kiosk tells visitors what your timetable says.";
  $("md-status").classList.toggle("set", Boolean(d.status));
  const quick = $("md-quick");
  if (!mine) { quick.replaceChildren(); }
  else if (!quick.childElementCount) {  // built once; a poll only updates the text above
    const until = el("input", { type: "date", min: localDay(), value: localDay(), "aria-label": "On leave until" });
    quick.append(
      ...QUICK.map(([label, state, time]) => el("button", { class: "secondary small", type: "button",
        onclick: (e) => setStatus(e.target, { state, until_date: localDay(), until_time: time(), note: null }) }, label)),
      el("span", { class: "leave-until" }, "On leave until ", until,
        el("button", { class: "secondary small", type: "button",
          onclick: (e) => setStatus(e.target, { state: "on_leave", until_date: until.value, until_time: null, note: null }) }, "Set")),
      el("button", { class: "ghost small", type: "button", onclick: (e) => clearStatus(e.target) }, "Clear my status"));
  }
  const now = nowHM();
  $("md-classes").replaceChildren(...(!mine ? [] : d.classes.length ? d.classes.map((c) => el("li",
    { class: c.start <= now && now < c.end ? "now" : c.end <= now ? "past" : "" },
    el("strong", {}, `${c.start}–${c.end}`), ` ${c.what}`, c.start <= now && now < c.end ? el("span", { class: "badge ok" }, "now") : null))
    : [el("li", { class: "empty" }, "No classes on your timetable today.")]));
}

async function setStatus(button, body) {
  if (!S.myDay?.faculty_id) return;
  if (await act(button, () => call(`/faculty/${encodeURIComponent(S.myDay.faculty_id)}/status`, { method: "PUT", body }),
    body.state === "on_leave" ? "Saved: the kiosk and every staff page show you are on leave." : "Saved: the kiosk shows it now.")) loadMyDay();
}

async function clearStatus(button) {
  if (!S.myDay?.faculty_id) return;
  if (await act(button, () => call(`/faculty/${encodeURIComponent(S.myDay.faculty_id)}/status`, { method: "DELETE" }), "Cleared.")) loadMyDay();
}

// ---------- the classrooms through the day ----------
const pct = (m) => `${((Math.min(Math.max(m, DAY_START), DAY_END) - DAY_START) / (DAY_END - DAY_START)) * 100}%`;
const span = (a, b) => `left:${pct(a)};width:calc(${pct(b)} - ${pct(a)})`;

function tip(e, text) {
  const t = $("tip");
  if (!text) { t.hidden = true; return; }
  t.textContent = text;
  t.hidden = false;
  t.style.left = `${Math.min(e.clientX + 14, innerWidth - t.offsetWidth - 8)}px`;
  t.style.top = `${e.clientY + 16}px`;
}

async function loadRooms() {
  const day = $("tl-day").value || localDay();
  const d = await call(`/rooms/day?day=${day}`);
  S.rooms = d;
  const rooms = d.rooms;
  fillRooms(rooms);
  const nowM = d.now ? mins(d.now) : null;

  // which rooms are free right now (today only)
  if (nowM !== null) {
    const at = (r, kind) => r.items.some((i) => i.kind === kind && mins(i.start) <= nowM && nowM < mins(i.end));
    const free = rooms.filter((r) => !r.closed && !at(r, "booking") && (!at(r, "class") || at(r, "opened")));
    $("tl-free").replaceChildren(el("strong", {}, free.length ? `Free now (${d.now}): ` : `No classroom is free now (${d.now}).`),
      ...free.map((r) => el("button", { class: "chip", type: "button", onclick: () => prefill(r.number, nowM) }, r.number)));
  } else $("tl-free").replaceChildren(el("span", {}, `${d.weekday} ${dayName(d.day)}`));

  const hours = [];
  for (let h = 8; h <= 17; h++) hours.push(el("span", { class: "tick", style: `left:${pct(h * 60)}` }, `${h}`));
  const axis = el("div", { class: "tl-row tl-axis" }, el("div", { class: "tl-name" }), el("div", { class: "tl-track" }, hours));

  const rows = rooms.map((r) => {
    const track = el("div", { class: `tl-track${r.closed ? " closed" : ""}`, title: r.closed ? `Closed: ${r.closed}` : null });
    for (const i of r.items) {
      const mine = i.kind === "booking" && i.by_user === S.me.username;
      const kind = mine ? "mine" : i.kind;
      const text = i.kind === "class" ? `${i.start}–${i.end} · ${i.label}`
        : i.kind === "booking" ? `${i.start}–${i.end} · ${mine ? "You" : i.by}: ${i.label}`
        : `${i.start}–${i.end} · ${i.label}${i.note ? `: ${i.note}` : ""}`;
      const seg = el("div", { class: `seg k-${kind}`, style: span(mins(i.start), mins(i.end)) },
        i.kind === "booking" ? (mine ? "You" : i.by) : i.kind === "class" ? i.label : "Open");
      seg.addEventListener("mousemove", (e) => tip(e, text));
      seg.addEventListener("mouseleave", (e) => tip(e, null));
      seg.addEventListener("click", (e) => e.stopPropagation());
      track.append(seg);
    }
    if (nowM !== null && nowM >= DAY_START && nowM <= DAY_END) track.append(el("div", { class: "now-line", style: `left:${pct(nowM)}` }));
    if (!r.closed) track.addEventListener("click", (e) => {
      const box = track.getBoundingClientRect();
      const m = DAY_START + ((e.clientX - box.left) / box.width) * (DAY_END - DAY_START);
      prefill(r.number, Math.round(m / 15) * 15);
    });
    return el("div", { class: "tl-row" },
      el("div", { class: "tl-name" }, el("strong", {}, r.number), el("small", {}, r.closed ? "closed" : r.lab ? "lab" : "")), track);
  });
  $("timeline").replaceChildren(axis, ...rows);
}

function fillRooms(rooms) {
  const sel = $("bk-room");
  if (sel.childElementCount === rooms.length) return;
  const keep = sel.value;
  sel.replaceChildren(...rooms.map((r) => el("option", { value: r.number }, `${r.number} · ${r.name}`)));
  if (keep) sel.value = keep;
}

// fill the booking form from a click on the timeline: that room, from the time clicked, for an hour (or less, up to the
// next thing in the room)
function prefill(room, startM) {
  const day = $("tl-day").value || localDay();
  const r = S.rooms.rooms.find((x) => x.number === room);
  let start = Math.max(startM, DAY_START);
  if (day === localDay()) start = Math.max(start, Math.ceil((new Date().getHours() * 60 + new Date().getMinutes()) / 5) * 5);
  const next = r.items.filter((i) => i.kind !== "opened" && mins(i.start) > start).map((i) => mins(i.start));
  const end = Math.min(start + 60, ...next, 23 * 60 + 55);
  const f = $("bk-form");
  f.elements.room.value = room;
  f.elements.day.value = day;
  f.elements.start.value = hm(start);
  f.elements.end.value = hm(end);
  f.scrollIntoView({ behavior: "smooth", block: "center" });
  f.elements.purpose.focus({ preventScroll: true });
}

const shiftDay = (n) => { const d = new Date(`${$("tl-day").value || localDay()}T00:00`); d.setDate(d.getDate() + n); $("tl-day").value = localDay(d); loadRooms().catch((e) => flash(e.message, true)); };
$("tl-prev").addEventListener("click", () => shiftDay(-1));
$("tl-next").addEventListener("click", () => shiftDay(1));
$("tl-today").addEventListener("click", () => { $("tl-day").value = localDay(); loadRooms().catch((e) => flash(e.message, true)); });
$("tl-day").addEventListener("change", () => loadRooms().catch((e) => flash(e.message, true)));

// ---------- bookings ----------
const bookingText = (b) => `Room ${b.room}, ${dayName(b.day)} ${b.start}–${b.end}`;

async function loadBookings() {
  const list = await call("/room-bookings");
  const mineList = list.filter((b) => b.by_user === S.me.username);
  const others = list.filter((b) => b.by_user !== S.me.username);

  // tell this person what others changed since the last poll
  if (S.bookings) {
    const ids = new Set(list.map((b) => b.id));
    for (const b of others) if (!S.bookings.has(b.id)) toast(`${b.by_name} booked ${bookingText(b).replace("Room", "room")}${b.purpose ? ` (${b.purpose})` : ""}.`);
    for (const b of S.bookings.values()) {
      if (!ids.has(b.id) && b.by_user !== S.me.username) toast(`${bookingText(b)} is free again: ${b.by_name} cancelled.`);
    }
  }
  S.bookings = new Map(list.map((b) => [b.id, b]));

  $("bk-mine").replaceChildren(...(mineList.length ? [...mineList].sort((a, b) => `${a.day}${a.start}`.localeCompare(`${b.day}${b.start}`)).map((b) =>
    el("li", {}, el("p", {}, el("strong", {}, bookingText(b))), b.purpose ? el("p", {}, b.purpose) : null,
      el("button", { class: "ghost small", type: "button", onclick: (e) => cancel(b, e.target) }, "Cancel")))
    : [el("li", { class: "empty" }, "You have no bookings.")]));
  $("bk-updates").replaceChildren(...(others.length ? others.slice(0, 12).map((b) =>
    el("li", {}, el("p", {}, el("strong", {}, b.by_name), ` booked ${bookingText(b).replace("Room", "room")}`),
      b.purpose ? el("p", {}, b.purpose) : null,
      el("small", {}, new Date(b.created_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })),
      S.me.role === "admin" ? el("button", { class: "ghost small", type: "button", onclick: (e) => cancel(b, e.target) }, "Cancel") : null))
    : [el("li", { class: "empty" }, "No bookings by others.")]));
}

async function cancel(b, button) {
  if (await act(button, () => call(`/room-bookings/${b.id}`, { method: "DELETE" }), "Cancelled: the room is free again.")) refresh();
}

$("bk-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const d = formData($("bk-form"));
  const body = { room: d.room, day: d.day, start: d.start, end: d.end, purpose: d.purpose || null };
  const b = await act(e.submitter, () => call("/room-bookings", { method: "POST", body }), "Booked: everyone sees it now, and the kiosk no longer offers it as free.");
  if (b) {
    $("bk-form").elements.purpose.value = "";
    S.bookings?.set(b.id, b);  // not "new" on the next poll
    $("tl-day").value = b.day;
    refresh();
  }
});

call("/me").then(signedIn).catch(() => gate());
