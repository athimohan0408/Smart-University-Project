// Students absent: the panel on the faculty page and the admin page (Admin -> Students absent). A teacher sees the
// classes they teach, the office every class. Marking a student absent makes the kiosk answer "where is <student>?"
// with "marked absent today" instead of sending the visitor to the classroom. The reason (note) is for staff only.
// Mount: <div id="absences"></div>, then Absences.load() once signed in. API: /api/admin/students, /api/admin/absences.
"use strict";

window.Absences = (() => {
  const S = { data: null, classId: null };
  let root = null;

  const pad = (n) => String(n).padStart(2, "0");
  const localDay = (d = new Date()) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const nice = (iso) => (iso === localDay() ? "today"
    : new Date(`${iso}T00:00`).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }));

  function h(tag, props = {}, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (k === "class") n.className = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else if (v !== undefined && v !== null && v !== false) n.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) if (kid !== null && kid !== undefined) n.append(kid.nodeType ? kid : String(kid));
    return n;
  }

  async function call(path, opts = {}) {
    const res = await fetch(`/api/admin${path}`, { ...opts, headers: opts.body ? { "Content-Type": "application/json" } : {} });
    const data = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
    if (!res.ok) throw new Error((Array.isArray(data?.detail) ? data.detail.map((d) => d.msg).join("; ") : data?.detail)
      || `Something went wrong (HTTP ${res.status}).`);
    return data;
  }

  function say(text, bad = false) {
    const m = root.querySelector(".ab-msg");
    m.textContent = text;
    m.className = `ab-msg${bad ? " bad" : ""}`;
    clearTimeout(say.t);
    say.t = setTimeout(() => { m.textContent = ""; }, bad ? 8000 : 4000);
  }

  function build() {
    root.replaceChildren(
      h("div", { class: "ab-controls" },
        h("label", {}, "Class ", h("select", { class: "ab-class" })),
        h("label", {}, "Date ", h("input", { class: "ab-day", type: "date", value: localDay() })),
        h("label", {}, "Absent until ", h("input", { class: "ab-until", type: "date", title: "Empty: that day only" })),
        h("input", { class: "ab-search", type: "search", placeholder: "Search a name or register number" })),
      h("p", { class: "ab-summary" }),
      h("p", { class: "ab-msg", role: "status" }),
      h("ul", { class: "ab-list" }));
    root.querySelector(".ab-class").addEventListener("change", (e) => { S.classId = e.target.value; render(); });
    root.querySelector(".ab-day").addEventListener("change", () => load());
    root.querySelector(".ab-search").addEventListener("input", render);
  }

  async function load() {
    if (!root) {
      root = document.getElementById("absences");
      if (!root) return;
      build();
    }
    const day = root.querySelector(".ab-day").value || localDay();
    try { S.data = await call(`/students?day=${day}`); }
    catch (e) { say(e.message, true); return; }
    render();
  }

  function render() {
    const d = S.data;
    const sel = root.querySelector(".ab-class");
    if (!d.classes.length) {
      sel.closest("label").hidden = true;
      root.querySelector(".ab-summary").textContent =
        "You don't teach any class with a class list here yet. The department office can mark any student.";
      root.querySelector(".ab-list").replaceChildren();
      return;
    }
    if (sel.childElementCount !== d.classes.length) {
      sel.replaceChildren(...d.classes.map((c) => h("option", { value: c.id }, c.name)));
    }
    if (!d.classes.some((c) => c.id === S.classId)) S.classId = d.classes[0].id;
    sel.value = S.classId;
    sel.closest("label").hidden = d.classes.length === 1;
    const c = d.classes.find((x) => x.id === S.classId);
    const absent = c.students.filter((s) => s.absent);
    root.querySelector(".ab-summary").replaceChildren(
      h("strong", {}, `${absent.length} of ${c.students.length}`), ` ${c.name} students absent ${nice(d.day)}`,
      absent.length ? `: ${absent.map((s) => s.name).join(", ")}.` : ".");
    const q = root.querySelector(".ab-search").value.trim().toLowerCase();
    const rows = c.students.filter((s) => !q || `${s.name} ${s.reg}`.toLowerCase().includes(q));
    root.querySelector(".ab-list").replaceChildren(...rows.map((s) => {
      const a = s.absent;
      const span = a && a.start !== a.end ? ` (${nice(a.start)} to ${nice(a.end)})` : "";
      return h("li", { class: a ? "absent" : "" },
        h("span", { class: "ab-name" }, h("strong", {}, s.name), h("small", {}, s.reg)),
        a ? h("span", { class: "ab-who" }, `Absent${span} · marked by ${a.by_name}${a.note ? ` · ${a.note}` : ""}`) : h("span"),
        a ? h("button", { class: "ghost small", type: "button", onclick: (e) => present(s, e.target) }, "Present")
          : h("button", { class: "secondary small", type: "button", onclick: (e) => absentNow(s, e.target) }, "Mark absent"));
    }));
  }

  async function absentNow(s, button) {
    const start = root.querySelector(".ab-day").value || localDay();
    const until = root.querySelector(".ab-until").value;
    if (until && until < start) { say("\"Absent until\" is before the date.", true); return; }
    button.disabled = true;
    try {
      await call("/absences", { method: "POST", body: JSON.stringify({ regs: [s.reg], start, end: until || null }) });
      say(`${s.name}: marked absent. The kiosk now says so if someone asks for them.`);
      await load();
    } catch (e) { say(e.message, true); button.disabled = false; }
  }

  async function present(s, button) {
    const day = root.querySelector(".ab-day").value || localDay();
    button.disabled = true;
    try {
      await call(`/absences/${encodeURIComponent(s.reg)}?day=${day}`, { method: "DELETE" });
      say(`${s.name}: present on ${nice(day)}.`);
      await load();
    } catch (e) { say(e.message, true); button.disabled = false; }
  }

  return { load };
})();
