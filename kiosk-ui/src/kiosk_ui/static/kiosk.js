// Kiosk screen: conversation, voice input, answer audio, map + directions, receptionist hand-off.
"use strict";

const $ = (id) => document.getElementById(id);
const INTENT_LABELS = {
  find_person: "Finding a faculty member", person_availability: "Consultation hours",
  find_by_subject: "Who teaches a subject", find_room: "Finding a room", schedule_query: "Timetable",
  programme_info: "Programme", event_info: "Event", facility_info: "Facility", contact_info: "Contact details", college_info: "From the university website",
  escalate_to_human: "Receptionist", out_of_scope: "Other question",
};

const state = { config: null, map: null, mapView: null, session: null, busy: false, idleTimer: null,
  audio: null, panoramas: [], panoIndex: 0, viewer: null, recorder: null, talked: false, voiceInput: null,
  greeting: null, speaking: null, at: null, atName: null, lastWake: 0, introToken: 0,
  route: null, position: null, exchange: null, panelBy: null };
// The 3D floor's controls once it has been built (view3d.js). Named here because, left unset, `window.map3d`
// would mean the <div id="map3d"> itself.
window.map3d = null;
// A sign's QR code opens this page with ?at=<map place id>: this visitor is standing there, not at the kiosk.
try { state.at = new URLSearchParams(location.search).get("at") || null; } catch { /* old browser: no start point */ }

// End-of-speech detection, the same idea and numbers as voice-memory's own kiosk microphone (audio: in its settings).
const VAD = { silence_rms: 0.012, end_silence_s: 0.8, start_timeout_s: 8, max_utterance_s: 12 };
const NO_VOICE = "Voice input isn't switched on at this kiosk yet. Please type your question.";
const MIC_BLOCKED = "I can't use the microphone: the browser has blocked it. Allow the microphone for this page "
  + "(the icon in the address bar), or type your question.";
const typeOrSpeak = () => Lang.t("placeholder");

function newSessionId() {
  const rand = Math.random().toString(36).slice(2, 8);
  return `${state.config?.kiosk_id || "kiosk"}-${Date.now().toString(36)}-${rand}`;
}

async function api(path, body) {
  const opts = body instanceof FormData ? { method: "POST", body }
    : body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const res = await fetch(path, opts);
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return res.json();
}

const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");

// An icon from the sprite at the top of kiosk.html.
function icon(name) {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(NS, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

function labelled(button, name, text, { after = false } = {}) {
  button.replaceChildren(...(after ? [text, icon(name)] : [icon(name), text]));
}

// ---------- the stage: the orb's mood, and one short line under it for what is happening right now ----------
const Stage = {
  get mode() { return document.body.dataset.mode; },
  mood(mode) { document.body.dataset.mode = mode; Orb.mode(mode); },
  status(text = "", kind = "") {
    const el = $("orb-status");
    el.textContent = text;
    el.className = `orb-status${kind ? ` ${kind}` : ""}`;
  },
  flare() { Orb.pulse(); },
};

// Text that follows the voice: every word is on screen from the start (nothing jumps about), the ones already
// spoken are bright. Returns show(fraction 0..1).
function captionInto(el, text) {
  const words = String(text || "").split(/\s+/).filter(Boolean).map((word, i, all) => {
    const span = document.createElement("span");
    span.className = "w";
    span.textContent = i < all.length - 1 ? `${word} ` : word;
    return span;
  });
  el.replaceChildren(...words);
  let shown = 0;
  return (fraction) => {
    const n = fraction >= 1 ? words.length : Math.round(words.length * Math.max(0, fraction));
    for (; shown < n; shown++) words[shown].classList.add("said");
  };
}

// ---------- two views on one stage: the welcome, then the conversation ----------
const onIntro = () => !$("intro").hidden;

function setView(view) {
  document.body.dataset.view = view;
  $("intro").hidden = view !== "intro";
  $("chat").hidden = view !== "chat";
  fitStage();
}

// The welcome. withVoice: speak the greeting now (otherwise it waits for a touch: an attract screen).
function showIntro({ withVoice = true } = {}) {
  state.introToken++;
  setView("intro");
  Stage.mood("idle");
  Stage.status("");
  $("intro-at").hidden = !state.atName;
  if (state.atName) $("intro-at").textContent = `You are at ${state.atName}. Tell me where you want to go and I'll start from here.`;
  greetVisitor(withVoice);
}

async function greetVisitor(withVoice) {
  if (!state.config?.speak) { greet({ withVoice: false }); return; } // no voice at this kiosk: the screen leads on
  if (!withVoice) { greet({ withVoice: false }); showTapToStart(); return; }
  $("tap-start").hidden = true;
  await greet();
}

// From the welcome to the conversation: the first question, spoken or typed, brings it in.
function enterChat() {
  if (!onIntro()) return;
  clearPopUps();
  state.introToken++;
  stopSpeaking();
  $("tap-start").hidden = true;
  setView("chat");
  touch();
}

// ---------- conversation ----------
// One exchange is a question and what came back. The newest fills the stage; earlier ones stay above it and can
// be scrolled back to.
function beginExchange() {
  if (onIntro()) enterChat();
  for (const old of document.querySelectorAll(".exchange.current")) old.classList.remove("current");
  document.body.dataset.fit = "short";
  const box = document.createElement("article");
  box.className = "exchange current";
  $("thread").append(box);
  state.exchange = box;
  Stage.status("");
  state.browsing = false;
  requestAnimationFrame(() => $("thread").scrollTo({ top: box.offsetTop, behavior: REDUCED_MOTION ? "auto" : "smooth" }));
  return box;
}

// The newest exchange stays at the top of the thread while the stage re-arranges round it (the orb making room,
// the map opening beside it), until the visitor scrolls back through the conversation themselves.
function pinExchange() {
  if (state.exchange && !state.browsing) $("thread").scrollTop = state.exchange.offsetTop;
}

// The orb is as big as the screen allows, but the words come first. Once the stage's fixed parts (the status line,
// the facts, the dock, the footnote) and the welcome or the current exchange have their height, the orb gets what is
// left (--orb-room, kiosk.css), down to its minimum. An exchange that still would not fit is set smaller first
// (fit: short, long, xlong), so a visitor never has to scroll to see the rest of an answer or its buttons.
// Runs again whenever any of those change size: the map opening beside the stage, Easy view, a window resized.
const FITS = ["short", "long", "xlong"];
const outerHeight = (el) => {
  if (!el || el.hidden) return 0;
  const cs = getComputedStyle(el);
  return el.offsetHeight + parseFloat(cs.marginTop) + parseFloat(cs.marginBottom);
};

function setFit(fit, reply) {
  document.body.dataset.fit = fit;
  if (!reply) return;
  reply.classList.remove("long", "xlong");
  if (fit !== "short") reply.classList.add(fit);
}

function fitStage() {
  const stage = document.querySelector(".stage"), orb = $("orb");
  const fixed = outerHeight($("orb-status")) + outerHeight($("facts-panel")) + outerHeight(document.querySelector(".dock"))
    + outerHeight(document.querySelector(".footnote"));
  const orbMin = parseFloat(getComputedStyle(orb).minHeight) || 0;
  const spare = stage.clientHeight - fixed;
  let need = 0;
  const ex = state.exchange;
  if (onIntro()) {
    need = outerHeight($("intro"));
  } else if (ex) {
    // the exchange's own height (offsetTop: transforms, the `rise` animation, don't count), not the thread's it fills
    const content = () => {
      const first = ex.firstElementChild, last = ex.lastElementChild;
      if (!first) return 0;
      const cs = getComputedStyle(ex);
      return last.offsetTop + last.offsetHeight - first.offsetTop + parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom);
    };
    const reply = ex.querySelector(".line.reply");
    let i = Math.max(0, FITS.indexOf(ex.dataset.fit || "short"));  // the size its length asks for, then smaller if it must
    setFit(FITS[i], reply);
    need = content();
    while (need > spare - orbMin && i < FITS.length - 1) {
      setFit(FITS[++i], reply);
      need = content();
    }
  }
  const room = Math.max(orbMin, spare - need);
  document.body.style.setProperty("--orb-room", `${Math.floor(room)}px`);
}
const fitWatch = new ResizeObserver(() => fitStage());

function line(cls, text) {
  const el = document.createElement("div");
  el.className = `line ${cls}`;
  if (text) el.textContent = text;
  (state.exchange || beginExchange()).append(el);
  if (cls.includes("reply")) fitWatch.observe(el);  // an answer, its buttons, a notice: the orb makes room as they come
  return el;
}

// Buttons under an earlier answer belong to that question: once the visitor moves on they stop working.
function spendOptions() {
  for (const box of document.querySelectorAll(".line .options:not(.spent)")) {
    box.classList.add("spent");
    for (const b of box.querySelectorAll("button")) b.disabled = true;
  }
}

function setBusy(busy) {
  state.busy = busy;
  for (const b of document.querySelectorAll("#ask button, #mic, .line .options:not(.spent) button, .chip")) b.disabled = busy;
}

async function ask(text, { chosen = false } = {}) {
  text = text.trim();
  if (!text || state.busy) return;
  touch();
  spendOptions();
  beginExchange();
  line("visitor", text);
  const thinking = line("reply thinking", Lang.t("think"));
  stopSpeaking();
  Stage.mood("thinking");
  setBusy(true);
  try {
    showResult(await api("/api/turn", { session_id: state.session, text, chosen_option: chosen, at: state.at,
      language: Lang.current }), thinking);
  } catch (err) {
    console.error("turn failed", err);
    thinking.className = "line reply escalate";
    thinking.textContent = "Sorry, I couldn't reach the help desk service. Please speak to the receptionist at the desk.";
    Stage.mood("sorry");
    setStatus(false);
  } finally {
    setBusy(false);
  }
}

// A long answer is set smaller, so it still fits under the orb.
function lengthClass(text) {
  const n = (text || "").length;
  return n > 380 ? " xlong" : n > 170 ? " long" : "";
}

function showResult(result, node) {
  Lang.adopt(result?.turn?.language);
  const t = result.turn;
  const routes = result.routes || [], offMap = result.off_map_rooms || [];
  state.talked = true;
  node.className = `line reply${t.escalate ? " escalate" : ""}`;
  node.parentElement.dataset.fit = lengthClass(t.answer).trim() || "short";  // the size its length asks for (fitStage)
  node.replaceChildren();
  const body = document.createElement("p");
  body.className = "reply-text";
  const follow = captionInto(body, t.answer);
  node.append(body);
  if (t.transcript && t.question && t.question.toLowerCase() !== t.transcript.toLowerCase()) {
    const u = document.createElement("span");
    u.className = "understood";
    u.textContent = `${Lang.t("understood")} “${t.question}”`;
    node.append(u);
  }
  if (t.options?.length) {
    const box = document.createElement("div");
    box.className = "options";
    for (const opt of t.options) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "option";
      b.textContent = opt;
      b.addEventListener("click", () => ask(opt, { chosen: true }));
      box.append(b);
    }
    node.append(box);
  }
  for (const text of result.notices || []) {  // the office's notes: someone on leave, a closed room
    const n = document.createElement("div");
    n.className = "office-notice";
    n.textContent = text;
    node.append(n);
  }
  if (!routes.length && offMap.length) {
    const n = document.createElement("div");
    n.className = "quiet-note";
    n.textContent = "That room is not on this floor, so there is no route to show. The receptionist can help.";
    node.append(n);
  }
  if (t.ticket) {
    const h = document.createElement("div");
    h.className = "handoff";
    h.append(icon("circle-check"), t.handoff_to === "coordinator" ? (t.answer || "") : Lang.t("told"));
    node.append(h);
  }
  const route = routes[0];
  if (route && (route.step_spans || []).length) {
    const go = document.createElement("button");
    go.type = "button";
    go.className = "btn btn-main show-way";
    labelled(go, "navigation", Lang.t("showWay"));
    go.addEventListener("click", () => {  // an earlier answer's button puts its own route back on the map first
      if (state.route !== route) showDetails({}, [route], []);
      openNav(route);
    });
    node.append(go);
  }
  if (t.outcome === "answered" || (t.escalate && t.outcome !== "error")) node.append(rateBar(t.turn_id));
  setStatus(t.outcome !== "error");
  const after = t.escalate ? "sorry" : "idle";
  if (t.escalate) Stage.status("The receptionist at the desk can help with this.");
  else if (t.outcome === "clarification") Stage.status("Tap a name, or say it.");
  else { Stage.status(""); if (t.outcome === "answered") Stage.flare(); }
  state.lastReply = { body, en: t.answer_en || ((t.language || "en") === "en" ? t.answer : null) };
  playAudio(t.audio_wav_base64, t.speech || t.answer, after, follow);
  showDetails(t, routes, offMap, result.position);
}

// "Was this helpful?" under an answer: one tap, logged for the dashboard (no free text, nothing personal).
function rateBar(turnId) {
  const box = document.createElement("div");
  box.className = "rate";
  const q = document.createElement("span");
  q.textContent = "Was this helpful?";
  box.append(q);
  for (const [helpful, label, sign] of [[true, "Yes, it helped", "thumbs-up"], [false, "No, it didn't help", "thumbs-down"]]) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "icon-btn";
    b.setAttribute("aria-label", label);
    b.append(icon(sign));
    b.addEventListener("click", () => {
      touch();
      api("/api/feedback", { session_id: state.session, turn_id: turnId || null, helpful }).catch(() => {});
      box.textContent = helpful ? "Thank you!" : "Thank you. The receptionist at the desk can help with this too.";
      box.classList.add("done");
    });
    box.append(b);
  }
  return box;
}

// "Easy view": larger text, stronger contrast, slower speech and walkthrough. One visitor's choice: a new
// visitor starts without it.
function setEasy(on) {
  state.easy = on;
  document.body.classList.toggle("easy", on);
  $("a11y").setAttribute("aria-pressed", String(on));
  fitStage();
}

// ---------- the floor: shown when an answer has somewhere to go, or when the visitor asks for the map ----------
// by: "route" (an answer brought it in: the next answer without one takes it away again) or "hand" (the visitor
// opened it: it stays until they close it).
function openWayfinder(by = "route") {
  state.panelBy = by;
  $("wayfinder").hidden = false;
  document.body.dataset.panel = "open";
  $("map-toggle").setAttribute("aria-pressed", "true");
  window.wayfinderShown?.();
}

function closeWayfinder() {
  state.panelBy = null;
  $("wayfinder").hidden = true;
  delete document.body.dataset.panel;
  $("map-toggle").setAttribute("aria-pressed", "false");
  window.wayfinderHidden?.();
}

function showDetails(turn, routes, offMap, position) {
  const steps = $("steps");
  steps.replaceChildren();
  const route = routes[0] || null;
  state.route = route;
  state.position = route ? null : position || null;
  if (route) {
    const metres = Math.max(1, Math.round(route.length_m));
    $("details-title").textContent = cap(destinationName(route));
    $("wf-meta").textContent = `About ${metres} m from ${route.origin_name || route.start_name || "the kiosk"}`;
    route.steps.forEach((s, i) => {
      const li = document.createElement("li");
      const text = document.createElement("span");
      text.textContent = s;
      li.append(text);
      const photo = (route.step_photos || [])[i];
      const last = i === route.steps.length - 1;
      if (photo) li.append(photoThumb(photo, last ? lookFor(route) : s, last));
      steps.append(li);
    });
    setPanoramas(route.panoramas || [], cap(destinationName(route)));
    $("nav-start").hidden = !(route.step_spans || []).length;
    $("wf-route").hidden = false;
    openWayfinder("route");
    state.mapView.showRoute(route);
    window.map3d?.showRoute(route);
  } else if (position) {
    $("details-title").textContent = position.origin_id ? `You are at ${position.name}` : "You are here, at the kiosk";
    $("wf-meta").textContent = "Central Block, eighth floor";
    setPanoramas([], "");
    $("nav-start").hidden = true;
    $("wf-route").hidden = true;
    openWayfinder("route");
    state.mapView.showPosition(position.point, position.name, !position.origin_id);
    window.map3d?.setHere(position.point);
  } else {
    $("details-title").textContent = "Floor map";
    $("wf-meta").textContent = "Tap a room to see what it is and who sits there.";
    setPanoramas([], "");
    $("nav-start").hidden = true;
    $("wf-route").hidden = true;
    state.mapView.clear();
    window.map3d?.resetView();  // the whole floor again, not the last route's close-up
    if (state.panelBy === "route") closeWayfinder();
  }
  window.updatePhoneQr?.(route);

  const facts = $("facts");
  facts.replaceChildren();
  const add = (k, v) => {
    if (!v) return;
    const pair = document.createElement("div");
    const dt = document.createElement("dt"); dt.textContent = k;
    const dd = document.createElement("dd"); dd.textContent = v;
    pair.append(dt, dd);
    facts.append(pair);
  };
  add("Topic", INTENT_LABELS[turn.intent]);
  const named = (type) => (turn.entities || []).filter((e) => e.type === type && e.canonical_id).map((e) => e.text);
  add("Person", named("faculty").join(", "));
  add("Room", (turn.room_ids || []).map((r) => r.split(":")[1].toUpperCase()).join(", "));
  add("Subject", named("course").join(", "));
  add("Day", named("day").join(", "));
  if (turn.outcome === "answered") add("Source", "Verified department data");
  else if (turn.escalate) add("Status", "Please check with the receptionist");
  $("facts-panel").hidden = !facts.children.length;
  fitStage();
}

// The "Floor map" button: the whole floor to look round, or back to the route already found.
function toggleMap() {
  touch();
  if (!$("wayfinder").hidden) { closeWayfinder(); return; }
  openWayfinder("hand");
}

// "room 874", "the gents washroom": how a route's destination reads mid-sentence.
function destinationName(route) {
  const name = route.destination || `Room ${route.label}`;
  return name.charAt(0).toLowerCase() + name.slice(1);
}

// The caption on the destination's photo.
function lookFor(route) {
  return route.place_id.startsWith("room:") ? `Look for this door: room ${route.label}` : `Look for this: ${destinationName(route)}`;
}

// ---------- walking directions, one step at a time (like a navigation app) ----------
const ARROWS = {  // 24x24 icons
  start: "M12 3l6 7h-4v11h-4V10H6z",
  straight: "M12 3l6 7h-4v11h-4V10H6z",
  left: "M9 5L3 11l6 6v-4h6a2 2 0 0 1 2 2v6h4v-6a6 6 0 0 0-6-6H9z",
  right: "M15 5l6 6-6 6v-4H9a2 2 0 0 0-2 2v6H3v-6a6 6 0 0 1 6-6h6z",
  around: "M6 21v-9a6 6 0 0 1 12 0v3h3l-5 6-5-6h3v-3a2 2 0 0 0-4 0v9z",
  enter: "M4 3h10v4h-2V5H6v14h6v-2h2v4H4zM15 8l5 4-5 4v-3H9v-2h6z",
  arrive: "M12 2a7 7 0 0 0-7 7c0 5.2 7 13 7 13s7-7.8 7-13a7 7 0 0 0-7-7zm0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5z",
};
// view: the flat map (always there as the fallback); ctl: the 3D view, when this screen can show it.
const nav = { route: null, i: 0, playing: false, token: 0, view: null, ctl: null };
const PLAY_LABELS = { play: ["play", "Play"], pause: ["pause", "Pause"], replay: ["rotate-ccw", "Replay"] };
const setPlay = (kind) => labelled($("nav-play"), ...PLAY_LABELS[kind]);

async function openNav(route, { play = true } = {}) {
  touch();
  stopSpeaking();
  const token = ++nav.token;
  nav.route = route;
  $("nav").hidden = false;
  window.wayfinderHidden?.();  // one 3D view drawing at a time
  $("nav-map3d").hidden = false;
  nav.ctl = (await window.navView3d?.()) || null;
  if (token !== nav.token) return;  // closed while the 3D view was loading
  $("nav-map3d").hidden = !nav.ctl;
  $("nav-map").hidden = !!nav.ctl;
  if (nav.ctl) {
    nav.ctl.setRunning(true);
  } else {
    nav.view ||= FloorMapView.render($("nav-map"), state.map);
    nav.view.navReset();
  }
  showNavStep(0, { play });
}

function closeNav() {
  nav.token++;
  nav.playing = false;
  if ($("nav").hidden) return;
  stopSpeaking();
  nav.view?.navReset();
  nav.ctl?.clear();
  nav.ctl?.setRunning(false);
  $("nav").hidden = true;
  if (!$("wayfinder").hidden) window.wayfinderShown?.();
}

function navLabel(i) {
  const r = nav.route, kind = r.step_kinds[i] || "straight";
  return kind.startsWith("arrive") ? "arrive" : kind;
}

// Show step i: banner, photo, the map following this stretch. play: speak it, walk it, then go on by itself.
async function showNavStep(i, { play = false } = {}) {
  const r = nav.route, last = r.steps.length - 1, token = ++nav.token;
  nav.i = i;
  nav.playing = play;
  stopSpeaking();
  touch();
  const arrived = i === last;
  $("nav-arrow-path").setAttribute("d", ARROWS[navLabel(i)] || ARROWS.straight);
  $("nav").classList.toggle("arrived", arrived);
  $("nav-dist").textContent = arrived ? "You have arrived" : `${Math.max(1, Math.round(r.step_metres[i]))} m`;
  $("nav-instr").textContent = r.steps[i];
  $("nav-then").textContent = arrived ? "" : `Then: ${r.steps[i + 1]}`;
  const photo = r.step_photos[i];
  $("nav-body").classList.toggle("no-photo", !photo);
  if (photo) {
    $("nav-photo").src = `/photos/${encodeURIComponent(photo)}`;
    $("nav-photo-cap").textContent = arrived ? lookFor(r) : "Look for this";
  } else {
    $("nav-photo").removeAttribute("src");
  }
  $("nav-progress").replaceChildren(...r.steps.map((_, k) => {
    const dot = document.createElement("span");
    dot.className = k < i ? "done" : k === i ? "now" : "";
    return dot;
  }));
  const label = document.createElement("em");
  label.textContent = `Step ${i + 1} of ${r.steps.length}`;
  $("nav-progress").append(label);
  $("nav-prev").disabled = i === 0;
  $("nav-next").disabled = arrived;
  setPlay(play ? "pause" : arrived ? "replay" : "play");

  const slow = state.easy ? 1.4 : 1;
  const ms = Math.min(6000, Math.max(1600, r.step_metres[i] * 320)) * slow;
  let walking;
  if (nav.ctl) {
    nav.ctl.step(r, i, ms);
    walking = new Promise((res) => setTimeout(res, ms));
  } else {
    const pts = nav.view.navStep(r, i);
    nav.view.focus(arrived ? r.points.slice(-3) : pts);
    walking = nav.view.walk(pts, ms);
  }
  const speaking = speakStep(r.steps[i]);
  await Promise.all([walking, speaking]);
  if (token !== nav.token || !nav.playing) return;
  if (arrived) { nav.playing = false; setPlay("replay"); return; }
  await new Promise((res) => setTimeout(res, 700));
  if (token === nav.token && nav.playing) showNavStep(i + 1, { play: true });
}

// Speak a step in the kiosk's voice (Piper, from the server), or the browser's voice if the kiosk has none.
async function speakStep(text) {
  if (!state.config?.speak) return;
  try {
    const res = await fetch(`/api/speak?text=${encodeURIComponent(text)}&lang=${Lang.current}`);
    if (res.ok) {
      const url = URL.createObjectURL(await res.blob());
      await speak({ src: url });
      URL.revokeObjectURL(url);
      return;
    }
  } catch { /* fall back to the browser's voice */ }
  await speak({ text });
}

// ---------- phone photos of doors and landmarks ----------
function photoThumb(file, caption, isDoor) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = `step-photo${isDoor ? " door" : ""}`;
  b.setAttribute("aria-label", `Show photo: ${caption}`);
  const img = document.createElement("img");
  img.src = `/photos/${encodeURIComponent(file)}`;
  img.alt = "";
  img.loading = "lazy";
  b.append(img);
  if (isDoor) {
    const tag = document.createElement("span");
    tag.textContent = "Look for this door";
    b.append(tag);
  }
  b.addEventListener("click", () => openPhoto(file, caption));
  return b;
}

function openPhoto(file, caption) {
  touch();
  $("photo-img").src = `/photos/${encodeURIComponent(file)}`;
  $("photo-caption").textContent = caption;
  $("photo-overlay").hidden = false;
}

function closePhoto() {
  $("photo-overlay").hidden = true;
  $("photo-img").removeAttribute("src");
}

// ---------- 360-degree photos ----------
function setPanoramas(list, title) {
  state.panoramas = list;
  state.panoIndex = 0;
  $("pano-btn").hidden = !list.length;
  $("pano-title").textContent = title ? `360° view of ${title.charAt(0).toLowerCase()}${title.slice(1)}` : "360° view";
}

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src; s.onload = resolve; s.onerror = reject;
    document.head.append(s);
  });
}

async function openPanorama() {
  touch();
  $("pano-overlay").hidden = false;
  if (!window.pannellum) {
    // Pannellum: a small open-source 360 viewer, kept on the kiosk (static/vendor/); jsDelivr only if that copy is gone.
    const css = document.createElement("link");
    css.rel = "stylesheet";
    css.href = "/static/vendor/pannellum.css";
    document.head.append(css);
    try { await loadScript("/static/vendor/pannellum.js"); }
    catch {
      css.href = "https://cdn.jsdelivr.net/npm/pannellum@2.5.6/build/pannellum.css";
      await loadScript("https://cdn.jsdelivr.net/npm/pannellum@2.5.6/build/pannellum.js");
    }
  }
  showPanorama();
}

function showPanorama() {
  const file = state.panoramas[state.panoIndex];
  $("pano-count").textContent = `${state.panoIndex + 1} / ${state.panoramas.length}`;
  state.viewer?.destroy();
  state.viewer = window.pannellum.viewer("pano", {
    type: "equirectangular", panorama: `/panoramas/${encodeURIComponent(file)}`, autoLoad: true, showControls: true,
  });
}

function stepPanorama(delta) {
  if (!state.panoramas.length) return;
  state.panoIndex = (state.panoIndex + delta + state.panoramas.length) % state.panoramas.length;
  showPanorama();
}

function closePanorama() {
  $("pano-overlay").hidden = true;
  state.viewer?.destroy();
  state.viewer = null;
}

// ---------- audio out ----------
// One AudioContext for everything the kiosk says; an analyser on it moves the orb with the voice's loudness.
const voiceOut = { ctx: null, analyser: null, stop: null };

function audioCtx() {
  if (!voiceOut.ctx) {
    voiceOut.ctx = new AudioContext();
    voiceOut.analyser = voiceOut.ctx.createAnalyser();
    voiceOut.analyser.fftSize = 1024;
    voiceOut.analyser.connect(voiceOut.ctx.destination);
  }
  return voiceOut.ctx;
}

// Browsers only allow sound after the visitor has touched the page (unless the kiosk browser is started with
// --autoplay-policy=no-user-gesture-required). resume() never settles while blocked, hence the time limit.
async function soundAllowed() {
  const ctx = audioCtx();
  if (ctx.state !== "running") await Promise.race([ctx.resume().catch(() => {}), new Promise((r) => setTimeout(r, 400))]);
  return ctx.state === "running";
}

const rms = (buf) => {
  let sum = 0;
  for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
  return Math.sqrt(sum / buf.length);
};

// Read a voice every frame and hand the orb what it is doing: how loud it is, and how much of it is low (the
// body of the voice, to about 300 Hz), middle (vowels, to 2 kHz) and high (consonants, to 6 kHz).
// gain: a kiosk's own voice arrives louder than a visitor's does through the microphone. Returns stop().
function meter(analyser, gain) {
  const wave = new Float32Array(analyser.fftSize), spectrum = new Uint8Array(analyser.frequencyBinCount);
  const hz = analyser.context.sampleRate / analyser.fftSize;
  const share = (from, to) => {
    const a = Math.max(1, Math.round(from / hz)), b = Math.min(spectrum.length - 1, Math.round(to / hz));
    let sum = 0;
    for (let i = a; i <= b; i++) sum += spectrum[i];
    return sum / ((b - a + 1) * 255);
  };
  let raf = 0;
  const step = () => {
    analyser.getFloatTimeDomainData(wave);
    analyser.getByteFrequencyData(spectrum);
    Orb.level(Math.min(1, rms(wave) * gain));
    Orb.bands(Math.min(1, share(80, 300) * 1.3), Math.min(1, share(300, 2000) * 1.7), Math.min(1, share(2000, 6000) * 2.6));
    raf = requestAnimationFrame(step);
  };
  step();
  return () => cancelAnimationFrame(raf);
}

function meterVoice(on) {
  voiceOut.stop?.();
  voiceOut.stop = on ? meter(voiceOut.analyser, 4.5) : null;
}

// A language button pressed while the receptionist is speaking: stop at once, and say it again from the beginning
// in the language chosen (the welcome greeting, or the answer on screen translated).
window.addEventListener("languagechange-kiosk", async (e) => {
  if (!e.detail.fromVisitor) return;  // the screen following what the visitor typed is not a request to repeat
  const wasSpeaking = !!state.speaking || !!state.answerRun;
  stopSpeaking();
  if (onIntro() && !state.talked) { greetVisitor(true); return; }
  const r = state.lastReply;
  if (!r?.en || !r.body.isConnected) return;
  let text = r.en;
  if (e.detail.lang !== "en") {
    try { text = (await api("/api/translate", { text: r.en, language: e.detail.lang })).text; } catch { return; }
  }
  if (Lang.current !== e.detail.lang) return;  // they pressed another button meanwhile
  const follow = captionInto(r.body, text);
  if (wasSpeaking) playAudio(null, text, "idle", follow); else follow(1);
});

function stopSpeaking() {
  state.answerRun = null;  // an answer being spoken sentence by sentence stops too
  state.speaking?.cancel();
  state.speaking = null;
}

// Say something: a WAV (voice-memory's Piper voice), measured so the orb moves with it, or the browser's own
// voice. onWord(fraction 0..1) lets a caption follow along. Resolves when finished (or stopped).
function speak({ src, text, onWord, nextPart = false }) {
  if (nextPart) { state.speaking?.cancel(); state.speaking = null; } else stopSpeaking();
  if (!state.config?.speak || (!src && !text)) return Promise.resolve(false);
  return new Promise((resolve) => {
    let done = false, raf = 0, timer = 0;
    const finish = (ok) => {
      if (done) return;
      done = true;
      cancelAnimationFrame(raf);
      clearInterval(timer);
      meterVoice(false);
      if (Stage.mode === "speaking") Stage.mood("idle");
      onWord?.(1);
      resolve(ok);
    };
    if (src) {
      const audio = new Audio(src);
      const ctx = audioCtx();
      ctx.createMediaElementSource(audio).connect(voiceOut.analyser);
      state.speaking = { cancel: () => { audio.pause(); finish(false); } };
      audio.playbackRate = state.easy ? 0.88 : 1;  // Easy view: a little slower
      audio.onended = () => finish(true);
      audio.onerror = () => finish(false);
      Stage.mood("speaking");
      meterVoice(true);
      if (onWord) {
        const follow = () => {
          if (audio.duration) onWord(Math.min(1, audio.currentTime / audio.duration));
          raf = requestAnimationFrame(follow);
        };
        follow();
      }
      audio.play().catch(() => finish(false));
      return;
    }
    if (!window.speechSynthesis) { finish(false); return; }
    const u = new SpeechSynthesisUtterance(text);
    const voices = speechSynthesis.getVoices();
    const want = Lang.bcp47();  // the browser's own voice for the visitor's language, when this computer has one
    u.lang = want;
    u.voice = voices.find((v) => v.lang === want) || voices.find((v) => v.lang.startsWith(want.slice(0, 2)))
      || (Lang.current === "en" ? voices.find((v) => v.lang.startsWith("en")) : null) || null;
    u.rate = state.easy ? 0.8 : 0.95;
    // the caption follows the voice's word marks; a voice that sends none is followed by the clock instead
    let marked = false;
    const began = performance.now();
    u.onboundary = (e) => {
      marked = true;
      Orb.beat();  // this voice can't be measured, but each word it starts can be felt
      onWord?.(Math.min(1, (e.charIndex + (e.charLength || 0)) / text.length));
    };
    if (onWord) timer = setInterval(() => {
      if (!marked) onWord(Math.min(0.97, ((performance.now() - began) / 1000) * 14 * u.rate / Math.max(1, text.length)));
    }, 200);
    u.onend = () => finish(true);
    u.onerror = () => finish(false);
    state.speaking = { cancel: () => { speechSynthesis.cancel(); finish(false); } };
    Stage.mood("speaking");  // nothing to measure here: the orb keeps time from the word marks (orb.js)
    speechSynthesis.speak(u);
  });
}

// An answer from voice-memory: its WAV when it sent one, otherwise the browser reads the text.
function playAudio(b64, text, after = "idle", onWord) {
  if (!state.config?.speak) { onWord?.(1); Stage.mood(after); return; }
  const done = b64 ? speak({ src: `data:audio/wav;base64,${b64}`, text, onWord }) : speakInParts(text, onWord);
  done.then(() => { if (Stage.mode === "idle") Stage.mood(after); });
}

// The answer arrives as text, at once; its voice is made here sentence by sentence (/api/speak), the next one while
// the current one plays, so the voice starts after the first sentence instead of after the whole answer.
function voiceParts(text) {
  const parts = [];
  for (const sentence of String(text || "").split(/(?<=[.!?])\s+/)) {
    let rest = sentence.trim();
    while (rest.length > 280) {  // /api/speak takes 300 characters: a long list is cut at a comma
      const cut = rest.lastIndexOf(", ", 280);
      const at = cut > 80 ? cut + 1 : 280;
      parts.push(rest.slice(0, at).trim());
      rest = rest.slice(at).trim();
    }
    if (!rest) continue;
    if (parts.length && parts[parts.length - 1].length < 40 && parts[parts.length - 1].length + rest.length < 280) {
      parts[parts.length - 1] += " " + rest;  // "Yes." on its own is not worth a trip
    } else parts.push(rest);
  }
  return parts;
}

async function speakInParts(text, onWord) {
  stopSpeaking();
  const parts = voiceParts(text);
  if (!parts.length) { onWord?.(1); return false; }
  const run = {};
  state.answerRun = run;
  const total = parts.reduce((n, p) => n + p.length, 0);
  const fetchVoice = (part) => fetch(`/api/speak?text=${encodeURIComponent(part)}&lang=${Lang.current}`)
    .then((r) => (r.ok ? r.blob() : null)).catch(() => null);
  let next = fetchVoice(parts[0]), said = 0;
  for (let i = 0; i < parts.length; i++) {
    const wav = await next;
    if (state.answerRun !== run) return false;  // stopped, or a new answer began
    next = i + 1 < parts.length ? fetchVoice(parts[i + 1]) : null;
    const share = (len) => (f) => onWord?.(Math.min(1, (said + f * len) / total));
    if (!wav) {  // no kiosk voice: the browser's own voice says the rest
      const rest = parts.slice(i).join(" ");
      return speak({ text: rest, onWord: share(rest.length), nextPart: true });
    }
    const url = URL.createObjectURL(wav);
    const ok = await speak({ src: url, text: parts[i], onWord: share(parts[i].length), nextPart: true });
    URL.revokeObjectURL(url);
    if (!ok || state.answerRun !== run) return false;
    said += parts[i].length;
  }
  onWord?.(1);
  return true;
}

// ---------- greeting ----------
async function greet({ withVoice = true } = {}) {
  let g = state.greeting;
  if (!g) return false;
  if (Lang.current !== "en") g = { text: Lang.t("greeting"), audio_url: null };  // written out in the language
  const show = captionInto($("intro-line"), g.text);  // the caption brightens as it is spoken
  if (!withVoice) { show(1); return false; }
  Stage.flare();
  if (REDUCED_MOTION) show(1);
  let src = g.audio_url;
  if (!src && Lang.current !== "en" && state.config?.speak) {  // the language's own voice, when the service has one
    try {
      const r = await fetch(`/api/speak?text=${encodeURIComponent(g.text)}&lang=${Lang.current}`);
      if (r.ok) src = URL.createObjectURL(await r.blob());
    } catch { /* the browser's voice reads it */ }
  }
  const ok = await speak({ src, text: g.text, onWord: show });
  show(1);
  return ok;
}

function showTapToStart() {
  const btn = $("tap-start");
  btn.hidden = false;
  const token = state.introToken;
  const go = (e) => {
    document.removeEventListener("pointerdown", go, true);
    btn.hidden = true;
    audioCtx().resume().catch(() => {});
    if (token !== state.introToken || !onIntro()) return;
    // a button of its own (a question, the microphone, the map, the orb) does what it says, not the greeting
    if (e.target.closest(".dock, .starters, .top, #orb, .wayfinder, .overlay, .nav")) return;
    greetVisitor(true);
  };
  document.addEventListener("pointerdown", go, true);
}

// ---------- voice in: record 16-bit PCM WAV for voice-memory's /turn/audio ----------
async function toggleMic() {
  touch();
  if (state.recorder) return stopMic(true);
  if (state.busy) return;
  if (state.voiceInput === false) {
    Stage.status(NO_VOICE, "warn");
    $("question").focus();
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    Stage.status("This browser can't record here (it needs localhost or HTTPS). Please type your question.", "warn");
    return;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
  } catch (err) {
    Stage.status(err?.name === "NotFoundError" ? "I can't find a microphone on this kiosk. Please type your question." : MIC_BLOCKED, "warn");
    return;
  }
  state.introToken++;  // the greeting gives way to the visitor
  $("tap-start").hidden = true;
  stopSpeaking();
  Stage.mood("listening");
  Stage.status("Listening. I'll answer when you stop.");
  const ctx = new AudioContext();
  const source = ctx.createMediaStreamSource(stream);
  const proc = ctx.createScriptProcessor(4096, 1, 1);
  const chunks = [];
  // Hands-free: send by itself once the visitor has spoken and then been quiet for end_silence_s.
  let heard = 0, quiet = 0;
  proc.onaudioprocess = (e) => {
    const data = new Float32Array(e.inputBuffer.getChannelData(0));
    chunks.push(data);
    const secs = data.length / ctx.sampleRate;
    const loud = rms(data);
    if (loud >= VAD.silence_rms) { heard += secs; quiet = 0; } else if (heard) quiet += secs;
    const total = chunks.length * secs;
    if (heard >= 0.2 && quiet >= VAD.end_silence_s) stopMic(true);
    else if (!heard && total >= VAD.start_timeout_s) stopMic(false, "I didn't hear anything. Tap the microphone and speak, or type your question.");
    else if (total >= VAD.max_utterance_s) stopMic(true);
  };
  source.connect(proc);
  proc.connect(ctx.destination);
  const hearing = ctx.createAnalyser();  // the orb moves with the visitor's own voice
  hearing.fftSize = 1024;
  source.connect(hearing);
  state.recorder = { stream, ctx, proc, source, chunks, stopMeter: meter(hearing, 9) };
  $("mic").classList.add("recording");
  $("mic").setAttribute("aria-label", "Stop and send");
  $("question").placeholder = "Listening… just speak, I'll answer when you stop";
}

async function stopMic(send, notice) {
  const r = state.recorder;
  if (!r) return;
  state.recorder = null;
  r.proc.onaudioprocess = null;
  r.stopMeter();
  r.proc.disconnect(); r.source.disconnect();
  r.stream.getTracks().forEach((t) => t.stop());
  const rate = r.ctx.sampleRate;
  await r.ctx.close();
  $("mic").classList.remove("recording");
  $("mic").setAttribute("aria-label", "Speak your question");
  $("question").placeholder = state.voiceInput === false ? "Type your question" : typeOrSpeak();
  Stage.mood("idle");
  Stage.status(notice || "", notice ? "warn" : "");
  if (!send) return;
  const total = r.chunks.reduce((n, c) => n + c.length, 0);
  if (total < rate * 0.3) return; // under 0.3 s: a mis-tap

  spendOptions();
  beginExchange();
  const mine = line("visitor pending", "…");
  const thinking = line("reply thinking", Lang.t("think"));
  Stage.mood("thinking");
  setBusy(true);
  try {
    const form = new FormData();
    if (state.at) form.append("at", state.at);
    if (Lang.current !== "en") form.append("language", Lang.current);
    form.append("session_id", state.session);
    form.append("audio", encodeWav(r.chunks, rate), "speech.wav");
    const result = await api("/api/turn/audio", form);
    mine.classList.remove("pending");
    mine.textContent = result.turn.transcript || "(I didn't catch that)";
    showResult(result, thinking);
  } catch {
    mine.remove();
    thinking.className = "line reply escalate";
    thinking.textContent = "Sorry, I couldn't hear that properly. Please type your question or ask the receptionist.";
    Stage.mood("sorry");
  } finally {
    setBusy(false);
  }
}

function encodeWav(chunks, rate) {
  const n = chunks.reduce((s, c) => s + c.length, 0);
  const buf = new ArrayBuffer(44 + n * 2);
  const v = new DataView(buf);
  const str = (o, s) => [...s].forEach((ch, i) => v.setUint8(o + i, ch.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); str(8, "WAVE"); str(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, "data");
  v.setUint32(40, n * 2, true);
  let o = 44;
  for (const c of chunks) for (let i = 0; i < c.length; i++, o += 2) {
    const s = Math.max(-1, Math.min(1, c[i]));
    v.setInt16(o, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buf], { type: "audio/wav" });
}

// ---------- receptionist, new visitor, idle reset ----------
async function callReceptionist() {
  touch();
  spendOptions();
  stopSpeaking();
  beginExchange();
  const node = line("reply escalate", Lang.t("calling"));
  Stage.mood("idle");
  Stage.flare();
  try {
    const t = await api("/api/receptionist", { session_id: state.session, language: Lang.current });
    node.textContent = t.message || "The receptionist has been told and will be with you shortly. You can also walk over to the desk.";
    if (t.route && (t.route.step_spans || []).length) {  // the receptionist is away: the way to who is covering
      const go = document.createElement("button");
      go.type = "button";
      go.className = "btn btn-main show-way";
      labelled(go, "navigation", Lang.t("showWay"));
      go.addEventListener("click", () => { showDetails({}, [t.route], []); openNav(t.route); });
      node.append(document.createElement("br"), go);
    }
  } catch {
    node.textContent = "Please walk over to the receptionist at the desk; they will help you.";
  }
  state.talked = true;
}

function newVisitor({ spoken = false } = {}) {
  const old = state.session;
  if (old && state.talked) api("/api/session/reset", { session_id: old }).catch(() => {});
  state.session = newSessionId();
  state.talked = false;
  setEasy(false);
  stopMic(false);
  closePanorama();
  closePhoto();
  closeNav();
  window.closeExplore?.();
  stopSpeaking();
  $("thread").replaceChildren();
  state.exchange = null;
  $("question").value = "";
  state.panelBy = "route";  // whoever opened the map has gone: it goes too
  showDetails({}, [], []);
  closeWayfinder();
  showIntro({ withVoice: spoken }); // an idle reset greets silently: the visitor has walked away
  replayNotices({ force: true });  // for whoever comes next
}

function touch() {
  if (voiceOut.ctx?.state === "suspended") voiceOut.ctx.resume().catch(() => {}); // every touch may unlock sound
  clearTimeout(state.idleTimer);
  const s = state.config?.idle_reset_s || 90;
  state.idleTimer = setTimeout(() => { if (state.talked) newVisitor(); }, s * 1000);
}

// ---------- the office's announcements (admin dashboard) ----------
// A new one first pops up big on the welcome screen, then flies up into the notice bar, where it stays in the
// rotation. While a visitor is talking it waits for the welcome screen. Announcements already popped up (remembered in
// this browser) don't pop up again after a reload. In a browser that never showed the kiosk, only the ones made in the
// last half hour pop up; older ones just go to the bar.
const SEEN_NOTICES = "kiosk.seenNotices";
const FRESH_MS = 30 * 60 * 1000;
const noticeLabel = (a) => (a.audience ? `${a.audience}: ${a.text}` : a.text);

async function loadNotices() {
  let list = [];
  try { list = await api("/api/announcements"); } catch { /* keep the last ones */ return; }
  list.sort((x, y) => Date.parse(y.created_at || 0) - Date.parse(x.created_at || 0));  // the latest first in the bar
  let seen = null;
  try { seen = JSON.parse(localStorage.getItem(SEEN_NOTICES)); } catch { /* none yet */ }
  const fresh = (a) => Date.now() - Date.parse(a.created_at || 0) < FRESH_MS;
  seen = new Set(Array.isArray(seen) ? seen : list.filter((a) => !fresh(a)).map((a) => a.id));
  state.popQueue = (state.popQueue || []).filter((q) => list.some((a) => a.id === q.id));  // removed meanwhile: drop
  for (const a of list) {
    if (!seen.has(a.id)) { seen.add(a.id); state.popQueue.push(a); }
  }
  try { localStorage.setItem(SEEN_NOTICES, JSON.stringify(list.map((a) => a.id).filter((id) => seen.has(id)))); } catch { /* private mode */ }
  state.noticeList = list;
  // a new one joins the bar after its pop-up; one popping up again for a new visitor stays in the bar meanwhile
  const waiting = new Set([...state.popQueue.filter((a) => !a.replay).map((a) => a.id),
    state.popping && !state.popping.replay ? state.popping.id : null]);
  const shown = list.filter((a) => !waiting.has(a.id)).map(noticeLabel);
  if (state.popping && !state.popping.replay) shown.push(noticeLabel(state.popping));
  if (shown.join("\n") !== (state.notices || []).join("\n")) {
    state.notices = shown;
    state.noticeIndex = 0;
    showNotice();
  }
  popNotice();
  if (!state.noticesShown) { state.noticesShown = true; replayNotices({ force: true }); }  // the kiosk just started
}

// A visitor has arrived (the screen woke up, the welcome came back, the page loaded, or every 2 minutes on an idle
// welcome): every notice in force pops up again, one after another, then settles into the bar. The bar keeps them
// until the office removes them. At most once a minute.
function replayNotices({ force = false } = {}) {
  if (!state.noticeList?.length || state.asleep) return;
  if (!force && Date.now() - (state.lastReplay || 0) < 60000) return;
  state.lastReplay = Date.now();
  const queued = new Set([...(state.popQueue || []).map((a) => a.id), state.popping?.id]);
  state.popQueue = state.popQueue || [];
  for (const a of state.noticeList) if (!queued.has(a.id)) state.popQueue.push({ ...a, replay: true });
  popNotice();
}

// The visitor started using the kiosk: a notice on screen goes to the bar now, the rest of the replay is dropped.
function clearPopUps() {
  state.popQueue = (state.popQueue || []).filter((a) => !a.replay);
  if (state.popCard) flyToBar(state.popCard, state.popping);
}

function popNotice() {
  if (state.popping || !state.popQueue?.length || !onIntro()) return;
  const a = state.popQueue.shift();
  state.popping = a;
  const card = document.createElement("div");
  card.className = "notice-pop";
  card.setAttribute("role", "alert");
  const head = document.createElement("strong");
  head.textContent = a.kind === "leave" ? "Faculty on leave" : a.replay ? "Notice" : "New notice";
  const text = document.createElement("p");
  text.textContent = a.text;
  card.append(head);
  if (a.audience) {
    const who = document.createElement("span");
    who.className = "notice-pop-for";
    who.textContent = `For ${a.audience}`;
    card.append(who);
  }
  card.append(text);
  document.body.append(card);
  requestAnimationFrame(() => requestAnimationFrame(() => card.classList.add("in")));
  state.popCard = card;
  const go = () => flyToBar(card, a);
  card.addEventListener("click", go, { once: true });
  state.popTimer = setTimeout(go, a.replay ? 4500 : 7000);  // a reminder is shorter than a brand-new notice
}

function flyToBar(card, a) {
  clearTimeout(state.popTimer);
  if (card.dataset.flying) return;
  card.dataset.flying = "1";
  state.notices = [...(state.notices || []).filter((t) => t !== noticeLabel(a)), noticeLabel(a)];
  state.noticeIndex = state.notices.length - 1;
  showNotice();  // the bar is visible now, showing this notice: fly the card into it
  const bar = $("notice-bar").getBoundingClientRect(), box = card.getBoundingClientRect();
  const dx = bar.left + bar.width / 2 - (box.left + box.width / 2);
  const dy = bar.top + bar.height / 2 - (box.top + box.height / 2);
  card.classList.add("flying");
  card.style.transform = `translate(${dx}px, ${dy}px) scale(${bar.width / box.width}, ${bar.height / box.height})`;
  let finished = false;
  const finish = () => {
    if (finished) return;
    finished = true;
    card.remove();
    if (state.popCard === card) state.popCard = null;
    const b = $("notice-bar");
    b.classList.remove("flash");
    void b.offsetWidth;  // restart the flash
    b.classList.add("flash");
    state.popping = null;
    setTimeout(popNotice, 600);  // the next new one, if several arrived
  };
  card.addEventListener("transitionend", finish, { once: true });
  setTimeout(finish, 1200);
}

function showNotice() {
  const bar = $("notice-bar");
  bar.hidden = !state.notices?.length;
  if (bar.hidden) return;
  $("notice-text").textContent = state.notices[state.noticeIndex % state.notices.length];
}

// ---------- status + clock ----------
function setVoiceInput(available) {
  state.voiceInput = available;
  $("mic").classList.toggle("off", !available);
  $("mic").title = available ? "Tap to speak" : NO_VOICE;
  if (!state.recorder) $("question").placeholder = available ? typeOrSpeak() : "Type your question";
}

function setStatus(ok) {
  $("status").className = `status ${ok ? "ok" : "bad"}`;
  $("status").title = ok ? "Connected" : "The receptionist service is not reachable";
  $("status").querySelector(".status-text").textContent = ok ? "Online" : "Offline";
}

async function checkHealth() {
  try {
    const h = await api("/api/health");
    const vm = typeof h.voice_memory === "object" && h.voice_memory !== null ? h.voice_memory : null;
    setStatus(!!vm);
    if (vm) setVoiceInput(vm.stt !== "TextSTT"); // voice-memory runs with typed input only
  } catch { setStatus(false); }
}

function tick() {
  const now = new Date();
  const time = document.createElement("strong");
  time.textContent = now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const day = document.createElement("span");
  day.textContent = now.toLocaleDateString([], { weekday: "long", day: "numeric", month: "short" });
  $("clock").replaceChildren(time, day);
}

// ---------- wake on approach ----------
// While nobody is at the kiosk the welcome dims; when someone walks up (seen by the webcam, or just touching the
// screen) it brightens and greets them. Settings: kiosk.wake in config/settings.yaml.
function setAsleep(on) {
  state.asleep = on;
  document.body.classList.toggle("asleep", on);
  Orb.asleep(on);
}

async function wakeUp() {
  setAsleep(false);
  if (!onIntro() || state.talked || state.busy) return; // someone is already using it
  if (Date.now() - state.lastWake < 30000) return; // greeted a moment ago: don't repeat for the same person
  state.lastWake = Date.now();
  const withVoice = !!state.config?.speak && await soundAllowed();
  showIntro({ withVoice }); // the orb flares and the greeting is spoken (or "touch to hear me" if sound is still blocked)
  replayNotices();
}

function startWake() {
  const cfg = state.config?.wake;
  if (!cfg?.enabled || state.at || typeof Wake === "undefined") return; // a phone at a sign is not a kiosk
  for (const ev of ["pointerdown", "pointermove", "keydown"]) {
    document.addEventListener(ev, () => { Wake.poke(); setAsleep(false); }, { passive: true });
  }
  Wake.start(cfg, {
    approach: wakeUp,
    wake: () => { setAsleep(false); if (onIntro() && !state.talked) replayNotices(); },  // someone came up
    sleep: () => { if (onIntro() && !state.talked) setAsleep(true); },
    status: (mode, text) => {
      const badge = $("wake");
      badge.hidden = mode !== "camera";
      badge.title = text;
    },
  }).catch(() => {});
}

// ---------- start ----------
async function start() {
  Orb.mount($("orb"));
  tick(); setInterval(tick, 15000);
  state.config = await api("/api/config");
  Lang.init();  // the buttons first: a visitor may need them at once
  state.map = await api("/api/map");
  state.mapView = FloorMapView.render($("map"), state.map, {
    allPlaces: true,  // tap any place for its card (explore.js); the card shows its photo too
    onPlace: (p) => (window.openPlace ? openPlace(p.id)
      : p.photo && openPhoto(p.photo, p.kind === "room" ? `Room ${p.label}` : p.label)),
  });
  $("map-warning").hidden = state.map.verified;
  $("map-warning").title = "Drawn from the floor-plan board and the staff room layout; distances are approximate.";
  state.session = newSessionId();
  if (state.at) { // opened from a sign's QR code: say where this visitor is, on the map
    try {
      const where = await api(`/api/position?at=${encodeURIComponent(state.at)}`);
      state.atName = where.name;
      state.mapView.showPosition(where.point, where.name, !where.origin_id);
    } catch { state.at = null; } // an unknown place: behave like the kiosk
  }

  $("ask").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = $("question").value;
    $("question").value = "";
    ask(q);
  });
  $("question").addEventListener("input", touch);
  new ResizeObserver(pinExchange).observe($("thread"));
  for (const el of [document.querySelector(".stage"), $("intro"), $("orb-status"), $("facts-panel")]) fitWatch.observe(el);
  for (const ev of ["wheel", "touchmove"]) $("thread").addEventListener(ev, () => { state.browsing = true; touch(); }, { passive: true });
  for (const chip of document.querySelectorAll(".chip")) chip.addEventListener("click", () => ask(chip.textContent));
  $("mic").addEventListener("click", toggleMic);
  $("human").addEventListener("click", callReceptionist);
  $("a11y").addEventListener("click", () => { touch(); setEasy(!state.easy); });
  $("newvisitor").addEventListener("click", () => newVisitor({ spoken: true }));
  $("map-toggle").addEventListener("click", toggleMap);
  $("wf-close").addEventListener("click", () => { touch(); closeWayfinder(); });
  $("orb").addEventListener("click", () => {
    touch();
    if (state.busy || state.recorder) return;
    if (onIntro()) { $("tap-start").hidden = true; state.introToken++; audioCtx().resume().catch(() => {}); greetVisitor(true); return; }
    Stage.flare();
  });
  startWake();
  $("pano-btn").addEventListener("click", openPanorama);
  $("pano-close").addEventListener("click", closePanorama);
  $("pano-prev").addEventListener("click", () => stepPanorama(-1));
  $("pano-next").addEventListener("click", () => stepPanorama(1));
  $("photo-close").addEventListener("click", closePhoto);
  $("nav-start").addEventListener("click", () => state.route && openNav(state.route));
  $("nav-close").addEventListener("click", closeNav);
  $("nav-prev").addEventListener("click", () => showNavStep(Math.max(0, nav.i - 1)));
  $("nav-next").addEventListener("click", () => showNavStep(Math.min(nav.route.steps.length - 1, nav.i + 1)));
  $("nav-play").addEventListener("click", () => {
    if (nav.playing) { nav.playing = false; nav.token++; stopSpeaking(); setPlay("play"); return; }
    const last = nav.route.steps.length - 1;
    showNavStep(nav.i === last ? 0 : nav.i, { play: true });
  });
  $("photo-overlay").addEventListener("click", (e) => { if (e.target === $("photo-overlay")) closePhoto(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closePanorama(); closePhoto(); closeNav(); window.closeExplore?.(); }
  });
  checkHealth(); setInterval(checkHealth, 30000);
  loadNotices(); setInterval(loadNotices, 15000);  // a new announcement pops up within 15 s
  window.showRouteFor = (route) => { showDetails({}, [route], []); openNav(route); };  // from the reception notice
  setInterval(() => { if (state.notices?.length > 1) { state.noticeIndex++; showNotice(); } }, 8000);
  setInterval(() => { if (onIntro() && !state.talked) replayNotices(); }, 120000);  // for someone walking up

  try { state.greeting = await api("/api/greeting"); }
  catch { state.greeting = { text: "Hello, and welcome to the eighth floor of Central Block! I'm your AI receptionist. "
    + "Tap the microphone and ask me where a faculty member sits or how to find a room.", audio_url: null }; }
  showIntro({ withVoice: !!state.config.speak && await soundAllowed() });
}

start().catch(() => setStatus(false));
