// The kiosk's voice, drawn: a ball of clear glass with daylight moving inside it.
//
// The light is a slow current of sky blue, aqua, amber and coral. Sound moves it. Loudness makes the current run
// faster, the heart glow and the ball swell; the low, middle and high parts of the voice each bend the glass in
// their own way (broad swells, ripples, a fine shiver); and every beat of speech sends a ring out from it.
// Warm means the kiosk is speaking. Cool means it is listening: then the rings fall inwards instead, and the
// light turns aqua. Looking something up, the current winds into a slow blue spiral; when it has to hand over
// to the receptionist it greys.
//
// Drawn with a WebGL fragment shader (no library). A screen without WebGL gets rings on a 2D canvas instead.
// kiosk.js drives it: Orb.mode(name), Orb.level(0..1), Orb.bands(low, mid, high), Orb.beat(), Orb.pulse().
"use strict";

const Orb = (() => {
  const MODES = ["idle", "listening", "thinking", "speaking", "sorry"];
  const RING_LIFE = 1.15;  // seconds a ring of sound lasts
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

  const VERTEX = "attribute vec2 p; void main() { gl_Position = vec4(p, 0.0, 1.0); }";
  const FRAGMENT = `
precision highp float;
uniform vec2 u_res;
uniform float u_time, u_flow, u_turn, u_level, u_low, u_mid, u_high, u_listen, u_think, u_speak, u_sorry, u_dim, u_kick;
uniform vec4 u_rings;     // each ring's age 0..1, or -1 when there is none
uniform vec4 u_ringDir;   // 1: leaving the ball (speaking); -1: falling into it (listening)

// the palette in kiosk.css: signal orange, amber, aqua, sky, ink
const vec3 CORAL = vec3(1.0, 0.39, 0.18), AMBER = vec3(1.0, 0.72, 0.26), AQUA = vec3(0.13, 0.76, 0.70),
           SKY = vec3(0.20, 0.55, 1.0), CREAM = vec3(1.0, 0.97, 0.88), INK = vec3(0.06, 0.12, 0.11), WHITE = vec3(1.0);

float hash(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p), u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}
// two soft octaves: silk, not texture
float fbm(vec2 p) { return (noise(p) + 0.5 * noise(p * 2.03 + vec2(17.1, 9.2))) / 1.5; }
// one ring of sound at distance d from the glass (colour already multiplied by its opacity)
vec4 ring(float age, float dir, float d) {
  if (age < 0.0) return vec4(0.0);
  float travel = dir > 0.0 ? age : 1.0 - age;
  float line = exp(-pow((d - 0.02 - travel * 0.33) / (0.006 + 0.012 * travel), 2.0));
  float fade = dir > 0.0 ? (1.0 - age) * (1.0 - age) : sin(age * 3.14159);
  return vec4(dir > 0.0 ? mix(CORAL, AMBER, travel) : AQUA, 1.0) * line * fade * 0.7;
}

void main() {
  vec2 uv = (gl_FragCoord.xy * 2.0 - u_res) / min(u_res.x, u_res.y);
  float r = length(uv), ang = atan(uv.y, uv.x), e = u_level;

  // the glass: it swells with loudness, and each part of the voice presses on it differently. It stays a ball.
  float voiced = 0.3 + u_speak + u_listen;
  // (every multiple of u_time here is a whole number of tenths: the clock wraps every 20*pi seconds, see step())
  float bend = (0.016 * u_low * sin(ang * 2.0 + u_time * 1.6) + 0.011 * u_mid * sin(ang * 5.0 - u_time * 2.4)
              + 0.006 * u_high * sin(ang * 9.0 + u_time * 4.1)) * voiced;
  float R0 = 0.55 + 0.045 * e + 0.03 * u_kick + 0.007 * sin(u_time * 0.9);
  float R = R0 * (1.0 + bend);
  float d = r - R;

  // outside: the colour it throws on the page, the shadow it floats above, and the rings of sound
  float glow = exp(-max(d, 0.0) * (8.5 - 3.0 * e)) * (0.13 + 0.4 * e + 0.25 * u_kick) * (1.0 - 0.6 * u_sorry);
  vec3 glowCol = mix(mix(SKY, AQUA, 0.3 + 0.7 * u_listen), mix(AMBER, CORAL, 0.55), u_speak * (0.5 + 0.5 * e));
  vec4 outside = vec4(glowCol, 1.0) * glow;
  float shade = exp(-(uv.x * uv.x * 2.6 + pow(uv.y + R0 * 1.14, 2.0) * 120.0)) * 0.16;
  outside += vec4(INK, 1.0) * shade;
  float d0 = r - R0;  // rings stay round whatever the glass is doing
  outside += ring(u_rings.x, u_ringDir.x, d0) + ring(u_rings.y, u_ringDir.y, d0)
           + ring(u_rings.z, u_ringDir.z, d0) + ring(u_rings.w, u_ringDir.w, d0);
  outside *= smoothstep(1.0, 0.84, r);  // nothing reaches the edge of the picture

  // inside: one slow current of colour, stirred, seen through the glass (the middle is magnified, as a ball
  // lens does). It runs from sky blue through aqua and cream to amber and coral, so neighbours always blend clean.
  float z = sqrt(max(0.0, 1.0 - (r / R) * (r / R)));
  vec2 p = uv / R * (0.7 + 0.38 * z);
  float turn = u_turn + 2.8 * u_think * (1.0 - length(p));  // thinking winds it into a spiral
  p = mat2(cos(turn), -sin(turn), sin(turn), cos(turn)) * p;
  vec2 drift = vec2(cos(u_flow), sin(u_flow));
  vec2 q = vec2(fbm(p * 0.9 + 1.6 * drift + 3.1), fbm(p * 0.9 - 1.3 * drift.yx + 7.7)) - 0.5;
  vec2 w = p + q * (1.1 + 0.9 * e);
  float field = fbm(w * 0.85 + 1.2 * vec2(cos(u_flow * 2.0 + 1.0), sin(u_flow * 3.0)));
  float s = 0.5 + 1.9 * (field - 0.5) + 0.5 * dot(w, vec2(cos(u_flow * 2.0), sin(u_flow * 2.0)));
  s = clamp(s, 0.0, 1.0);
  s = mix(s, 0.34 + 0.66 * s + 0.16 * e, u_speak);        // speaking: the warm end of the current
  s = mix(s, 0.04 + 0.36 * s, max(u_listen, u_think));    // listening, thinking: the cool end
  s = clamp(s, 0.0, 1.0);
  vec3 c = mix(SKY, AQUA, smoothstep(0.02, 0.3, s));
  c = mix(c, CREAM, smoothstep(0.26, 0.46, s));
  c = mix(c, AMBER, smoothstep(0.42, 0.7, s));
  c = mix(c, CORAL, smoothstep(0.7, 0.98, s));
  float heart = exp(-dot(p, p) * max(1.5, 5.0 - 3.0 * e - 1.0 * u_speak));
  c = mix(c, CREAM, clamp(heart * (0.2 + 0.55 * e + 0.4 * u_kick), 0.0, 0.9));    // the heart glows with the voice
  c = mix(c, WHITE, clamp(heart * heart * (0.08 + 0.5 * e + 0.4 * u_kick), 0.0, 0.9));
  c = mix(c, WHITE, u_listen * e * 0.4 * (0.5 + 0.5 * sin(length(p) * 18.0 + u_time * 9.0)));  // sound falling in

  // the ball itself: lit from the upper left, deeper where the glass turns away, a window reflected in it
  float rim = pow(1.0 - z, 3.0);
  float lit = 0.5 + 0.5 * dot(uv / max(r, 0.0001), normalize(vec2(-0.5, 0.75)));
  c *= 0.9 + 0.1 * z;
  c = mix(c, WHITE, rim * (0.25 + 0.65 * lit));
  c = mix(c, c * 0.66, rim * (1.0 - lit) * 0.8);
  vec2 h1 = (uv / R - vec2(-0.36, 0.46)) * vec2(1.0, 1.6), h2 = uv / R - vec2(0.36, -0.52);
  c = mix(c, WHITE, exp(-dot(h1, h1) * 20.0) * 0.92);
  c = mix(c, WHITE, exp(-dot(h2, h2) * 11.0) * 0.14);
  // light gathers on the far side of a glass ball: a bright crescent low on the right
  float far = max(0.0, dot(uv / max(r, 0.0001), normalize(vec2(0.55, -0.8))));
  float crescent = exp(-pow((length(uv / R - vec2(-0.1, 0.14)) - 0.8) / 0.1, 2.0)) * far * far;
  c = mix(c, mix(c, WHITE, 0.75), crescent * (0.55 + 0.4 * e));
  c = mix(c, vec3(dot(c, vec3(0.3, 0.5, 0.2))) * vec3(0.92, 0.96, 0.98), 0.8 * u_sorry);

  float edge = smoothstep(0.0, -0.012, d);
  gl_FragColor = (vec4(c, 1.0) * edge + outside * (1.0 - edge)) * u_dim;
  gl_FragColor.a = min(gl_FragColor.a, 1.0);
}`;

  let canvas = null, gl = null, ctx2d = null, uniforms = null, size = 0, dpr = 1, raf = 0, last = 0, t = 0;
  let flow = 0, turn = 0;  // how far the current has run and the spiral has wound (radians, kept under a full turn)
  let mode = "idle", dim = 1, dimGoal = 1, kick = 0;
  let level = 0, fed = 0, fedAt = -1e9, peak = 0, lastRing = -1e9;
  const band = [0, 0, 0], bandFed = [0, 0, 0];
  let bandsAt = -1e9;
  const weight = Object.fromEntries(MODES.map((m) => [m, m === "idle" ? 1 : 0]));
  const rings = [];  // { born, dir }

  // ---- WebGL ----
  function setupGl() {
    gl = canvas.getContext("webgl", { premultipliedAlpha: true, alpha: true, antialias: false });
    if (!gl) return false;
    const compile = (type, source) => {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
      return shader;
    };
    try {
      const program = gl.createProgram();
      gl.attachShader(program, compile(gl.VERTEX_SHADER, VERTEX));
      gl.attachShader(program, compile(gl.FRAGMENT_SHADER, FRAGMENT));
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
      gl.useProgram(program);
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
      const at = gl.getAttribLocation(program, "p");
      gl.enableVertexAttribArray(at);
      gl.vertexAttribPointer(at, 2, gl.FLOAT, false, 0, 0);
      uniforms = {};
      for (const name of ["res", "time", "flow", "turn", "level", "low", "mid", "high", "listen", "think", "speak", "sorry", "dim", "kick",
        "rings", "ringDir"]) uniforms[name] = gl.getUniformLocation(program, `u_${name}`);
      return true;
    } catch (err) {
      console.warn("orb: no shader, drawing rings instead", err);
      gl = null;
      return false;
    }
  }

  function drawGl(ts) {
    gl.viewport(0, 0, size, size);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.uniform2f(uniforms.res, size, size);
    gl.uniform1f(uniforms.time, t);
    gl.uniform1f(uniforms.flow, flow);
    gl.uniform1f(uniforms.turn, turn);
    gl.uniform1f(uniforms.level, level);
    gl.uniform1f(uniforms.low, band[0]);
    gl.uniform1f(uniforms.mid, band[1]);
    gl.uniform1f(uniforms.high, band[2]);
    gl.uniform1f(uniforms.listen, weight.listening);
    gl.uniform1f(uniforms.think, weight.thinking);
    gl.uniform1f(uniforms.speak, weight.speaking);
    gl.uniform1f(uniforms.sorry, weight.sorry);
    gl.uniform1f(uniforms.dim, dim);
    gl.uniform1f(uniforms.kick, kick);
    const age = [-1, -1, -1, -1], dir = [1, 1, 1, 1];
    rings.forEach((ring, i) => { age[i] = Math.min(1, (ts - ring.born) / 1000 / RING_LIFE); dir[i] = ring.dir; });
    gl.uniform4fv(uniforms.rings, age);
    gl.uniform4fv(uniforms.ringDir, dir);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  // ---- without WebGL: rings of light on a 2D canvas, moved by the same numbers ----
  function draw2d() {
    const c = size / 2, R = c * 0.9, TAU = Math.PI * 2, g = ctx2d;
    g.clearRect(0, 0, size, size);
    const voiced = weight.speaking + weight.listening, dull = 1 - 0.6 * weight.sorry, cool = weight.listening;
    for (let i = 0; i < 18; i++) {
      const u = i / 17, base = R * (0.32 + 0.66 * u), bendy = Math.sin(Math.PI * Math.min(1, u * 1.15));
      g.beginPath();
      for (let k = 0; k <= 120; k++) {
        const th = (k / 120) * TAU, ph = t * (0.4 + weight.thinking) + i * 0.3;
        const bend = (0.02 + 0.16 * level) * voiced * bendy * Math.sin(5 * th + ph) + 0.03 * weight.thinking * Math.sin(2 * th + ph * 3);
        const rr = base * (1 + bend + 0.01 * Math.sin(t * 0.9));
        if (k) g.lineTo(c + rr * Math.cos(th), c + rr * Math.sin(th)); else g.moveTo(c + rr * Math.cos(th), c + rr * Math.sin(th));
      }
      const w = Math.min(1, u + cool);  // signal orange at the heart, aqua at the rim (all aqua while listening)
      const mix = (a, b) => Math.round(a + (b - a) * w);
      g.strokeStyle = `rgba(${mix(255, 33)},${mix(99, 194)},${mix(46, 179)},${((0.25 + 0.7 * (1 - u) ** 1.2) * dim * dull).toFixed(3)})`;
      g.lineWidth = (1.2 + 1.2 * (1 - u)) * dpr;
      g.stroke();
    }
    const heart = g.createRadialGradient(c, c, 0, c, c, R * 0.3 * (1 + 0.25 * level + 0.12 * kick));
    heart.addColorStop(0, `rgba(255,184,66,${(0.85 * dim * dull).toFixed(3)})`);
    heart.addColorStop(1, "rgba(255,184,66,0)");
    g.fillStyle = heart;
    g.fillRect(0, 0, size, size);
  }

  const draw = (ts) => (gl ? drawGl(ts) : draw2d());

  // ---- the numbers that move it ----
  function emit(dir, ts = performance.now()) {
    if (rings.length >= 4) rings.shift();
    rings.push({ born: ts, dir });
    lastRing = ts;
  }

  function step(ts) {
    const dt = Math.min(0.05, (ts - last) / 1000 || 0.016);
    last = ts;
    // A kiosk runs for weeks and the shader counts in single precision, so nothing it is given may grow without
    // end: the clock wraps where every wave that uses it has come full circle, and the current and the spiral are
    // advanced here (faster when the voice is louder) and kept as angles.
    t = (t + dt) % (20 * Math.PI);
    flow = (flow + dt * (0.05 + 0.3 * level + 0.08 * weight.speaking + 0.04 * weight.listening)) % (2 * Math.PI);
    turn = (turn + dt * 1.3 * weight.thinking) % (2 * Math.PI);
    const ease = 1 - Math.pow(0.002, dt);  // the same settling time whatever the frame rate
    for (const m of MODES) weight[m] += ((m === mode ? 1 : 0) - weight[m]) * ease;
    dim += (dimGoal - dim) * ease;
    kick *= Math.pow(0.02, dt);

    // loudness: what kiosk.js measured. When the browser's own voice speaks there is nothing to measure, so the
    // light keeps a rhythm of its own, pushed along by the word marks kiosk.js passes on (beat()).
    let goal = fed;
    const speaking = mode === "speaking", measured = ts - fedAt < 180;
    if (!measured) {
      fed *= Math.pow(0.001, dt);
      goal = speaking ? 0.24 + 0.3 * (0.5 + 0.5 * Math.sin(t * 9.1) * Math.sin(t * 3.7 + 1)) + fed : fed;
    }
    level += (Math.min(1, goal) - level) * Math.min(1, dt * 16);
    const haveBands = ts - bandsAt < 180;
    const want = haveBands ? bandFed
      : [level, level * (0.6 + 0.4 * Math.sin(t * 5.3)), level * (0.5 + 0.5 * Math.sin(t * 11.7 + 2))];
    for (let i = 0; i < 3; i++) band[i] += (Math.max(0, want[i]) - band[i]) * Math.min(1, dt * 14);

    // a beat of sound: a ring leaves the ball (speaking) or falls into it (listening)
    peak = Math.max(peak * Math.pow(0.25, dt), level);
    const voiced = speaking || mode === "listening";
    if (voiced && level > 0.2 && level >= peak * 0.97 && ts - lastRing > 260) emit(speaking ? 1 : -1, ts);
    while (rings.length && ts - rings[0].born > RING_LIFE * 1000) rings.shift();
  }

  function frame(ts) {
    raf = requestAnimationFrame(frame);
    step(ts);
    draw(ts);
  }

  function still() {  // reduced motion: one settled picture per change, nothing moving
    for (const m of MODES) weight[m] = m === mode ? 1 : 0;
    dim = dimGoal; kick = 0; rings.length = 0;
    level = mode === "speaking" ? 0.35 : 0;
    band[0] = band[1] = band[2] = level;
    if (gl || ctx2d) draw(performance.now());
  }

  function run() {
    cancelAnimationFrame(raf);
    raf = 0;
    if (!(gl || ctx2d) || document.hidden) return;
    if (reduced.matches) { still(); return; }
    last = performance.now();
    raf = requestAnimationFrame(frame);
  }

  function fit() {
    const box = canvas.parentElement.getBoundingClientRect();
    dpr = Math.min(window.devicePixelRatio || 1, gl ? 1.5 : 2);
    const px = Math.max(64, Math.round(Math.min(box.width, box.height) * dpr));
    if (px === size) return;
    size = px;
    canvas.width = canvas.height = px;
    if (!raf) still();
  }

  function makeCanvas(host) {
    canvas = document.createElement("canvas");
    canvas.setAttribute("aria-hidden", "true");
    host.replaceChildren(canvas);
    size = 0;
  }

  // Put the orb inside `host` (the element that sizes it).
  function mount(host) {
    makeCanvas(host);
    if (setupGl()) {
      // a kiosk runs for weeks: if the graphics driver drops the picture, build it again
      canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); cancelAnimationFrame(raf); raf = 0; });
      canvas.addEventListener("webglcontextrestored", () => { if (setupGl()) run(); });
    } else {
      makeCanvas(host);  // a canvas that was asked for WebGL can't give a 2D context
      ctx2d = canvas.getContext("2d");
    }
    new ResizeObserver(fit).observe(host);
    fit();
    document.addEventListener("visibilitychange", run);
    reduced.addEventListener?.("change", run);
    run();
  }

  return {
    mount,
    mode(name) { mode = MODES.includes(name) ? name : "idle"; if (!raf) still(); },
    level(v) { fed = Math.max(0, Math.min(1, v)); fedAt = performance.now(); },   // loudness, measured
    bands(low, mid, high) { bandFed[0] = low; bandFed[1] = mid; bandFed[2] = high; bandsAt = performance.now(); },
    beat() { fed = Math.min(1, fed + 0.45); },    // a word mark from a voice that can't be measured
    pulse() { kick = 1; emit(1); },               // an answer arrived: the heart flares and a ring goes out
    asleep(on) { dimGoal = on ? 0.4 : 1; if (!raf) still(); },
    get current() { return mode; },
    get drawing() { return gl ? "webgl" : ctx2d ? "2d" : "none"; },
  };
})();
