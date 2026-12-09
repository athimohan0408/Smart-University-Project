// Kiosk: the 3D floor (floor3d.js, Three.js from static/vendor/) on the map panel and in the walkthrough, and the
// "2D map" / "3D view" switch. Nothing 3D is loaded until the map is first shown, and a hidden view stops drawing.
// With no WebGL the button says so and the flat map is used. The choice is remembered on this kiosk.
// kiosk.js calls window.map3d.showRoute / setHere / clear when an answer changes what the map shows.
"use strict";

const view3d = { ctl: null, nav: null, module: null, want: true, failed: false };
try { view3d.want = localStorage.getItem("kiosk-3d") !== "0"; } catch { /* private mode */ }

function label3d() {
  const btn = $("view3d");
  if (view3d.failed) {
    btn.textContent = "3D unavailable";
    btn.disabled = true;
    btn.title = "This screen can't show the 3D view (no WebGL, or Three.js couldn't load).";
    return;
  }
  const on = view3d.want;
  btn.setAttribute("aria-pressed", String(on));
  btn.textContent = on ? "2D map" : "3D view";
}

async function load3d() {
  if (view3d.failed) return null;
  try {
    view3d.module ||= await import("/static/floor3d.js");
    if (!view3d.module.supported()) throw new Error("no WebGL");
    return view3d.module;
  } catch {
    view3d.failed = true;
    label3d();
    return null;
  }
}

// Show the panel's map in 3D (on) or flat, with whatever the last answer put on it.
async function set3d(on) {
  if (on && !(await load3d())) on = false;
  $("map").hidden = on;
  $("map3d").hidden = !on;
  if (on) {
    view3d.ctl ||= view3d.module.create($("map3d"), state.map,
      { theme: "day", onPlace: (p) => window.openPlace?.(p.id) });
    window.map3d = view3d.ctl;
    view3d.ctl.setRunning(!$("wayfinder").hidden && $("nav").hidden);
    if (state.route) view3d.ctl.showRoute(state.route);
    else if (state.position) view3d.ctl.setHere(state.position.point);
    else view3d.ctl.resetView();
  } else {
    view3d.ctl?.setRunning(false);
    window.map3d = null;
  }
  label3d();
}

// The map panel came into view (kiosk.js): build the 3D floor the first time, start drawing again after that.
window.wayfinderShown = () => {
  if (!view3d.want || view3d.failed) return;
  if (view3d.ctl && window.map3d) { view3d.ctl.setRunning(true); return; }
  set3d(true);
};
window.wayfinderHidden = () => view3d.ctl?.setRunning(false);

// The walkthrough's own 3D view, in the same look (kiosk.js's openNav). null: use the flat map there.
window.navView3d = async () => {
  if (!view3d.want) return null;
  const module = await load3d();
  if (!module) return null;
  view3d.nav ||= module.create($("nav-map3d"), state.map, { theme: "day", followScale: 1.6 });  // a whole screen: stand further back
  return view3d.nav;
};

$("view3d").addEventListener("click", () => {
  touch();
  view3d.want = !view3d.want;
  try { localStorage.setItem("kiosk-3d", view3d.want ? "1" : "0"); } catch { /* private mode */ }
  set3d(view3d.want);
});
label3d();
