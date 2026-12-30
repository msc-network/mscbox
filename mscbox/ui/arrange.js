// mscbox Arrange — a timeline DAW over the media pool.
//
// Project model & full spec: docs/arrange.md. Projects are .boxp JSON
// documents referencing pool media by locator (generated/…, stems/…,
// lib/…). Playback is Web Audio with a lookahead scheduler; mixdown render
// is server-side (numpy), so preview and export match by construction.
// Loaded after app.js — reuses its globals ($, fmtDur) and must not
// redeclare them.
(() => {
"use strict";

// ---------- constants & state -------------------------------------------------

const AR_RULER_H = 30;
const AR_TRACK_H = 72;
const AR_BAR_BEATS = 4;
const AR_MIN_PPS = 6;          // zoom limits, pixels per second
const AR_MAX_PPS = 600;
const AR_LOOKAHEAD = 0.25;     // seconds of audio scheduled ahead
const AR_TICK_MS = 25;

const AR = {
  proj: null,
  dirty: false,
  sel: null,                   // id of the selected clip
  playheadPos: 0,
  view: { pps: 80 },
  snap: "beat",
  pool: { lib: [], gens: [], stems: [] },
  poolFilter: "",
  collapsed: { lib: false, gens: false, stems: false },
  stemsOpen: {},               // split name -> expanded
  peaks: {},                   // locator -> peaks JSON | {error:true}
  buffers: {},                 // locator -> AudioBuffer | null (decode failed)
  inited: false,
  drag: null,                  // pool drag {locator, label, ghost}
  gesture: null,               // canvas gesture {kind, …}
};

const ARTR = {
  ctx: null, master: null, playing: false,
  t0: 0, p0: 0,                // anchor: position p0 at ctx time t0
  schedPos: 0, schedBeatPos: 0,
  timer: null, active: [],
  loopOn: true, metro: false, countIn: false,
};

// ---------- small helpers ----------------------------------------------------

function arrStatus(msg, err = false) {
  $("#arr-status").textContent = msg || "";
  const fl = $("#float-status");
  if (fl) {
    fl.textContent = msg || "";
    fl.hidden = !msg;
    fl.classList.toggle("err", err || /error|failed|✗/i.test(msg || ""));
  }
}

function arrTrackById(id) {
  return (AR.proj?.tracks || []).find((t) => t.id === id) || null;
}

function arrFindClip(id) {
  for (const t of AR.proj?.tracks || [])
    for (const c of t.clips || [])
      if (c.id === id) return { track: t, clip: c };
  return null;
}

function arrAudibleTracks() {
  const ts = AR.proj?.tracks || [];
  const anySolo = ts.some((t) => t.solo);
  return ts.filter((t) => !t.mute && (!anySolo || t.solo));
}

function arrBpm() {
  const v = parseFloat($("#arr-bpm").value);
  return v >= 20 && v <= 300 ? v : 120;
}
function arrBeatSec() { return 60 / arrBpm(); }
function arrBarSec() { return arrBeatSec() * AR_BAR_BEATS; }

function arrSnap(sec) {
  if (AR.snap === "off") return Math.max(0, sec);
  const unit = AR.snap === "bar" ? arrBarSec() : arrBeatSec();
  return Math.max(0, Math.round(sec / unit) * unit);
}

function arrProjectEnd() {
  let end = 30;
  for (const t of AR.proj?.tracks || [])
    for (const c of t.clips || [])
      end = Math.max(end, (+c.start || 0) + (+c.length || 0));
  return end;
}

function arrNewId(prefix) {
  return prefix + Math.random().toString(36).slice(2, 9);
}

function locatorUrl(loc) {
  return "/api/arrange/file?src=" + encodeURIComponent(loc);
}

function locatorBaseName(loc) {
  const parts = String(loc).split("/");
  return parts[parts.length - 1] || loc;
}

function markDirty() {
  AR.dirty = true;
  arrUpdateProjName();
}

function arrUpdateProjName() {
  $("#arr-proj-name").textContent =
    (AR.proj?.name || "no project") + (AR.dirty ? " •" : "");
}

let arrDrawQueued = false;
function scheduleDraw() {
  if (arrDrawQueued) return;
  arrDrawQueued = true;
  requestAnimationFrame(() => { arrDrawQueued = false; draw(); });
}

async function arrSafeDetail(res) {
  try { return (await res.json()).detail || res.statusText; }
  catch { return res.statusText; }
}

// ---------- project lifecycle --------------------------------------------------

function newProj(name) {
  return {
    version: 1, name, bpm: 120,
    loopAB: { a: 0, b: 16 },
    tracks: [],
    master: { gain: 1.0 },
  };
}

function setProject(proj) {
  AR.proj = proj;
  AR.dirty = false;
  AR.sel = null;
  $("#arr-bpm").value = proj.bpm || 120;
  arrUpdateProjName();
  renderHeads();
  scheduleDraw();
  showInspector(null);
}

async function saveProject(silent) {
  if (!AR.proj) return;
  const name = AR.proj.name;
  const res = await fetch(`/api/arrange/projects/${encodeURIComponent(name)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(AR.proj),
  });
  if (!res.ok) { arrStatus("save failed ✗ — " + (await arrSafeDetail(res)), true); return; }
  AR.dirty = false;
  arrUpdateProjName();
  try { localStorage.setItem("mscbox-arrange-last", name); } catch { /* storage off */ }
  if (!silent) arrStatus(`saved ✓ ${name}.boxp`);
}

async function arrFetchProject(name) {
  try {
    const res = await fetch(`/api/arrange/projects/${encodeURIComponent(name)}`);
    if (!res.ok) return null;
    return (await res.json()).project;
  } catch { return null; }
}

async function loadProjectByName(name, force) {
  if (AR.dirty && !force &&
      !confirm("Unsaved changes in the current project — discard them?")) return;
  const proj = await arrFetchProject(name);
  if (!proj) { arrStatus("could not open project: " + name, true); return; }
  setProject(proj);
  try { localStorage.setItem("mscbox-arrange-last", name); } catch { /* storage off */ }
  arrStatus(`opened ✓ ${name}`);
}

async function deleteCurrentProject() {
  if (!AR.proj) return;
  if (!confirm(`Delete project "${AR.proj.name}"? The audio files it references are untouched.`)) return;
  await fetch(`/api/arrange/projects/${encodeURIComponent(AR.proj.name)}`, { method: "DELETE" });
  setProject(newProj("untitled"));
  try { localStorage.removeItem("mscbox-arrange-last"); } catch { /* storage off */ }
  arrStatus("project deleted — start fresh");
}

// ---------- media pool ---------------------------------------------------------

async function loadPool() {
  try {
    const [man, gens, stems] = await Promise.all([
      fetch("/api/manifest").then((r) => (r.ok ? r.json() : { tracks: [] })),
      fetch("/api/generations").then((r) => (r.ok ? r.json() : { generations: [] })),
      fetch("/api/stems").then((r) => (r.ok ? r.json() : { stems: [] })),
    ]);
    AR.pool.lib = (man.tracks || []).map((t) => ({
      locator: "lib/" + String(t.relpath || "").replace(/\\/g, "/"),
      label: t.title
        ? `${t.artist ? t.artist + " — " : ""}${t.title}`
        : (t.relpath || t.path || "?"),
      duration: t.duration_s || null,
    }));
    AR.pool.gens = (gens.generations || []).map((g) => ({
      locator: "generated/" + g.file_name,
      label: g.prompt || g.file_name,
      duration: g.duration_s || null,
    }));
    AR.pool.stems = (stems.stems || []).map((s) => ({
      split: s.name,
      stems: (s.stems || []).map((w) => ({
        locator: `stems/${s.name}/${w.name}.wav`,
        label: w.name,
        duration: null,
      })),
    }));
  } catch { /* server busy — keep whatever pool we have */ }
  renderPool();
}

function arrPoolMatch(label) {
  const q = AR.poolFilter.trim().toLowerCase();
  return !q || String(label).toLowerCase().includes(q);
}

function renderPool() {
  // library
  const libEl = $("#arr-pool-lib");
  libEl.textContent = "";
  $("#arr-n-lib").textContent = `(${AR.pool.lib.length})`;
  if (!AR.collapsed.lib) {
    for (const item of AR.pool.lib) {
      if (!arrPoolMatch(item.label)) continue;
      libEl.appendChild(arrPoolItem(item, "🎵", false));
    }
  }
  // generations
  const genEl = $("#arr-pool-gens");
  genEl.textContent = "";
  $("#arr-n-gens").textContent = `(${AR.pool.gens.length})`;
  if (!AR.collapsed.gens) {
    for (const item of AR.pool.gens) {
      if (!arrPoolMatch(item.label)) continue;
      genEl.appendChild(arrPoolItem(item, "✨", false));
    }
  }
  // stems — split groups, expandable to individual stems
  const stEl = $("#arr-pool-stems");
  stEl.textContent = "";
  $("#arr-n-stems").textContent = `(${AR.pool.stems.length})`;
  if (!AR.collapsed.stems) {
    for (const group of AR.pool.stems) {
      const stemsVisible = group.stems.filter((s) => arrPoolMatch(s.label));
      const groupVisible = stemsVisible.length &&
        (AR.poolFilter.trim() === "" || AR.stemsOpen[group.split] ||
         stemsVisible.length < group.stems.length);
      if (AR.poolFilter.trim() && !AR.stemsOpen[group.split] &&
          !group.split.toLowerCase().includes(AR.poolFilter.trim().toLowerCase()) &&
          !stemsVisible.length) continue;
      const gEl = document.createElement("div");
      gEl.className = "arr-pool-group";
      gEl.textContent = `${AR.stemsOpen[group.split] ? "▾" : "▸"} ${group.split}`;
      gEl.title = "Click to expand/collapse this split's stems";
      gEl.addEventListener("click", () => {
        AR.stemsOpen[group.split] = !AR.stemsOpen[group.split];
        renderPool();
      });
      stEl.appendChild(gEl);
      if (AR.stemsOpen[group.split] || AR.poolFilter.trim()) {
        for (const s of group.stems) {
          if (!arrPoolMatch(s.label)) continue;
          stEl.appendChild(arrPoolItem(s, "🎛", true));
        }
      }
    }
  }
}

function arrPoolItem(item, icon, nested) {
  const el = document.createElement("div");
  el.className = "arr-pool-item" + (nested ? " nested" : "");
  el.title = `${item.locator}${item.duration ? ` · ${fmtDur(item.duration)}` : ""}\nDrag onto the timeline`;
  const ic = document.createElement("span");
  ic.className = "arr-item-icon";
  ic.textContent = icon;
  const lb = document.createElement("span");
  lb.className = "arr-item-label";
  lb.textContent = item.label;
  el.appendChild(ic);
  el.appendChild(lb);
  el.addEventListener("pointerdown", (ev) => arrPoolDragStart(ev, item));
  return el;
}

// ---------- track headers ------------------------------------------------------

function renderHeads() {
  const rows = $("#arr-header-rows");
  rows.textContent = "";
  for (const t of AR.proj?.tracks || []) {
    const head = document.createElement("div");
    head.className = "arr-track-head";
    head.dataset.tid = t.id;
    const name = document.createElement("input");
    name.className = "arr-track-name";
    name.value = t.name || "Track";
    name.addEventListener("change", () => {
      t.name = name.value.trim() || "Track"; markDirty();
    });
    name.addEventListener("keydown", (ev) => {
      ev.stopPropagation();
      if (ev.key === "Enter") name.blur();
    });
    const btns = document.createElement("div");
    btns.className = "arr-track-btns";
    const mk = (label, title, on, fn) => {
      const b = document.createElement("button");
      b.textContent = label; b.title = title;
      if (on) b.classList.add("on");
      b.addEventListener("click", fn);
      return b;
    };
    btns.appendChild(mk("M", "Mute", !!t.mute, () => {
      t.mute = !t.mute; markDirty(); renderHeads(); scheduleDraw();
    }));
    btns.appendChild(mk("S", "Solo", !!t.solo, () => {
      t.solo = !t.solo; markDirty(); renderHeads(); scheduleDraw();
    }));
    btns.appendChild(mk("✕", "Delete track", false, () => delTrack(t.id)));
    head.appendChild(name);
    head.appendChild(btns);
    rows.appendChild(head);
  }
}

function delTrack(tid) {
  const t = arrTrackById(tid);
  if (!t) return;
  if ((t.clips || []).length &&
      !confirm(`Delete track "${t.name}" and its ${t.clips.length} clip(s)?`)) return;
  AR.proj.tracks = (AR.proj.tracks || []).filter((x) => x.id !== tid);
  if (AR.sel && !arrFindClip(AR.sel)) { AR.sel = null; showInspector(null); }
  markDirty(); renderHeads(); scheduleDraw();
}

function addTrack(name) {
  const t = {
    id: arrNewId("t"),
    name: name || `Track ${((AR.proj?.tracks || []).length) + 1}`,
    gain: 1.0, pan: 0.0, mute: false, solo: false, clips: [],
  };
  if (!AR.proj.tracks) AR.proj.tracks = [];
  AR.proj.tracks.push(t);
  markDirty(); renderHeads(); scheduleDraw();
  return t;
}

// ---------- canvas layout & drawing -------------------------------------------

function arrCanvasSize() {
  const scroll = $("#arr-scroll");
  const vw = scroll?.clientWidth || 800;
  const contentW = Math.max(vw, Math.ceil((arrProjectEnd() + 30) * AR.view.pps));
  const nTracks = Math.max(1, (AR.proj?.tracks || []).length);
  const contentH = AR_RULER_H + nTracks * AR_TRACK_H + 24;
  return { vw, contentW, contentH, nTracks };
}

function arrTimeToX(sec) { return sec * AR.view.pps; }
function arrXToTime(x) { return x / AR.view.pps; }

function arrLoopRegion() {
  const la = AR.proj?.loopAB;
  if (!la) return null;
  const a = Math.max(0, +la.a || 0), b = +la.b || 0;
  return b - a > 0.05 ? { a, b } : null;
}

function arrPosNow() {
  return ARTR.ctx ? ARTR.p0 + (ARTR.ctx.currentTime - ARTR.t0) : (AR.playheadPos || 0);
}

function arrUpdatePos() {
  const pos = Math.max(0, ARTR.playing ? arrPosNow() : (AR.playheadPos || 0));
  const bar = arrBarSec(), beat = arrBeatSec();
  const b = Math.floor(pos / bar) + 1;
  const bt = Math.floor((pos - (b - 1) * bar) / beat) + 1;
  $("#arr-pos").textContent = `${b}.${bt} · ${fmtDur(pos)}`;
}

function hexA(hex, alpha) {
  const m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex || "");
  if (!m) return `rgba(0,148,170,${alpha})`;
  return `rgba(${parseInt(m[1], 16)},${parseInt(m[2], 16)},${parseInt(m[3], 16)},${alpha})`;
}

function arrLine(g, x1, y1, x2, y2) {
  g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2); g.stroke();
}

function arrRoundRect(g, x, y, w, h, r) {
  r = Math.max(0, Math.min(r, w / 2, h / 2));
  g.beginPath();
  g.moveTo(x + r, y);
  g.arcTo(x + w, y, x + w, y + h, r);
  g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r);
  g.arcTo(x, y, x + w, y, r);
  g.closePath();
}

function draw() {
  const canvas = $("#arr-canvas");
  if (!canvas || !AR.proj) return;
  const { contentW, contentH } = arrCanvasSize();
  const dpr = window.devicePixelRatio || 1;
  canvas.style.width = contentW + "px";
  canvas.style.height = contentH + "px";
  canvas.width = Math.round(contentW * dpr);
  canvas.height = Math.round(contentH * dpr);
  const g = canvas.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  const css = getComputedStyle(document.documentElement);
  const C = {
    bg: (css.getPropertyValue("--bg") || "#14161a").trim(),
    panel: (css.getPropertyValue("--panel") || "#1d2026").trim(),
    border: (css.getPropertyValue("--border") || "#2c313a").trim(),
    text: (css.getPropertyValue("--text") || "#e8eaed").trim(),
    muted: (css.getPropertyValue("--muted") || "#8b93a1").trim(),
    accent: (css.getPropertyValue("--accent") || "#0094AA").trim(),
  };
  g.fillStyle = C.bg;
  g.fillRect(0, 0, contentW, contentH);
  const loop = arrLoopRegion();
  if (loop) {
    g.fillStyle = hexA(C.accent, 0.07);
    g.fillRect(arrTimeToX(loop.a), AR_RULER_H,
               (loop.b - loop.a) * AR.view.pps, contentH - AR_RULER_H);
  }
  arrDrawRulerGrid(g, C, contentW);
  const tracks = AR.proj.tracks || [];
  tracks.forEach((t, ti) => {
    const y = AR_RULER_H + ti * AR_TRACK_H;
    if (ti % 2 === 1) {
      g.fillStyle = "rgba(127,127,127,0.05)";
      g.fillRect(0, y, contentW, AR_TRACK_H);
    }
    g.strokeStyle = C.border;
    arrLine(g, 0, y + AR_TRACK_H, contentW, y + AR_TRACK_H);
    for (const c of t.clips || []) arrDrawClip(g, C, t, c, y);
  });
  if (!tracks.length) {
    g.fillStyle = C.muted;
    g.font = "13px system-ui";
    g.fillText("Drag music from the pool onto the timeline — or press ＋ Track.",
               16, AR_RULER_H + 40);
  }
  if (loop) arrDrawLoopBrace(g, C, loop);
  const pos = ARTR.playing ? arrPosNow() : (AR.playheadPos || 0);
  arrDrawPlayhead(g, pos, contentH);
}

function arrDrawRulerGrid(g, C, contentW) {
  const pps = AR.view.pps;
  const beat = arrBeatSec(), bar = arrBarSec();
  g.fillStyle = C.panel;
  g.fillRect(0, 0, contentW, AR_RULER_H);
  g.strokeStyle = C.border;
  arrLine(g, 0, AR_RULER_H - 0.5, contentW, AR_RULER_H - 0.5);
  let barStep = 1;
  while (bar * barStep * pps < 46) barStep *= 2;
  const beatPx = beat * pps;
  const showBeats = beatPx >= 7;
  g.font = "10.5px system-ui";
  let barIdx = 0;
  for (let x = 0; x <= contentW + 1; x += bar * pps, barIdx++) {
    g.strokeStyle = C.border;
    g.globalAlpha = 0.5;
    arrLine(g, x, AR_RULER_H, x, g.canvas.height / (window.devicePixelRatio || 1));
    g.globalAlpha = 1;
    if (barIdx % barStep === 0) {
      g.fillStyle = C.muted;
      g.fillText(String(barIdx + 1), x + 4, 13);
    }
    if (showBeats) {
      g.strokeStyle = C.muted;
      g.globalAlpha = 0.75;
      arrLine(g, x, AR_RULER_H - 7, x, AR_RULER_H);
      g.globalAlpha = 1;
      for (let b = 1; b < AR_BAR_BEATS; b++) {
        const bx = x + b * beat * pps;
        if (bx > contentW) break;
        g.strokeStyle = C.border;
        g.globalAlpha = 0.2;
        arrLine(g, bx, AR_RULER_H, bx, g.canvas.height / (window.devicePixelRatio || 1));
        g.globalAlpha = 1;
        g.strokeStyle = C.muted;
        g.globalAlpha = 0.4;
        arrLine(g, bx, AR_RULER_H - 4, bx, AR_RULER_H);
        g.globalAlpha = 1;
      }
    }
  }
}

function arrClipLabel(clip) {
  return locatorBaseName(clip.src);
}

function arrDrawClip(g, C, track, clip, y) {
  const pps = AR.view.pps;
  const x = arrTimeToX(+clip.start || 0);
  const w = Math.max(3, (+clip.length || 0) * pps);
  const h = AR_TRACK_H - 14;
  const cy = y + 7;
  const selected = AR.sel === clip.id;
  const pk = AR.peaks[clip.src];
  const missing = !!(pk && pk.error);
  // body
  g.fillStyle = selected ? hexA(C.accent, 0.32) : hexA(C.accent, 0.16);
  arrRoundRect(g, x, cy, w, h, 4); g.fill();
  g.strokeStyle = selected ? C.accent : (missing ? "#f7768e" : hexA(C.accent, 0.55));
  g.lineWidth = selected ? 2 : 1;
  arrRoundRect(g, x, cy, w, h, 4); g.stroke();
  g.lineWidth = 1;
  // waveform envelope
  if (pk && !pk.error && pk.peaks && pk.peaks.length) {
    g.save();
    arrRoundRect(g, x, cy, w, h, 4); g.clip();
    g.strokeStyle = C.text;
    g.globalAlpha = selected ? 0.75 : 0.45;
    g.beginPath();
    const mid = cy + h / 2, amp = h / 2 - 3;
    const nB = pk.peaks.length;
    const dur = pk.duration || 1;
    const srcOff = +clip.srcOffset || 0;
    const rate = Math.max(0.25, Math.min(4, +clip.rate || 1));
    // per-pixel envelope sampling (linear interpolation between buckets) so
    // waveforms stay smooth at any zoom instead of stepping blockily
    const step = 1;
    for (let px = 0; px < w; px += step) {
      const tSec = srcOff + (px / pps) * rate;
      const fB = (tSec / dur) * nB;
      let bi = Math.floor(fB);
      if (bi < 0) bi = 0;
      if (bi >= nB) bi = nB - 1;
      const bn = Math.min(nB - 1, bi + 1);
      const fr = fB - Math.floor(fB);
      const lo = pk.peaks[bi][0] * (1 - fr) + pk.peaks[bn][0] * fr;
      const hi = pk.peaks[bi][1] * (1 - fr) + pk.peaks[bn][1] * fr;
      const y0 = mid - hi * amp;
      const y1 = Math.max(y0 + 0.8, mid - lo * amp);
      g.moveTo(x + px + 0.5, y0);
      g.lineTo(x + px + 0.5, y1);
    }
    g.stroke();
    g.restore();
  } else if (missing) {
    g.fillStyle = "#f7768e";
    g.font = "11px system-ui";
    g.fillText("⚠ missing media", x + 6, cy + h / 2 + 4);
  }
  // fade ramps
  const fi = +clip.fadeIn || 0, fo = +clip.fadeOut || 0;
  g.strokeStyle = hexA(C.text, 0.55);
  if (fi > 0.01) arrLine(g, x + 1, cy + h - 1, x + fi * pps, cy + 1);
  if (fo > 0.01) arrLine(g, x + w - 1 - fo * pps, cy + 1, x + w - 1, cy + h - 1);
  // label band
  g.save();
  arrRoundRect(g, x, cy, w, 14, 4); g.clip();
  g.fillStyle = selected ? hexA(C.accent, 0.5) : hexA(C.bg, 0.55);
  g.fillRect(x, cy, w, 14);
  g.fillStyle = C.text;
  g.font = "11px system-ui";
  g.fillText(arrClipLabel(clip), x + 5, cy + 11);
  g.restore();
  // trim grips
  if (selected || w > 26) {
    g.fillStyle = selected ? C.accent : hexA(C.accent, 0.5);
    g.fillRect(x, cy, 3, h);
    g.fillRect(x + w - 3, cy, 3, h);
  }
}

function arrDrawLoopBrace(g, C, loop) {
  const pps = AR.view.pps;
  const xa = arrTimeToX(loop.a), xb = arrTimeToX(loop.b);
  const y = 4;
  g.strokeStyle = C.accent;
  g.lineWidth = 2;
  arrLine(g, xa, y + 5, xa, y); arrLine(g, xa, y, xb, y); arrLine(g, xb, y, xb, y + 5);
  g.lineWidth = 1;
  g.fillStyle = C.accent;
  g.font = "9px system-ui";
  if (xa > 8) g.fillText("A", xa - 9, y + 8);
  g.fillText("B", xb + 3, y + 8);
}

function arrDrawPlayhead(g, pos, contentH) {
  const x = arrTimeToX(pos);
  if (x < -10) return;
  g.strokeStyle = "#f7768e";
  g.lineWidth = 1.5;
  arrLine(g, x, 0, x, contentH);
  g.fillStyle = "#f7768e";
  g.beginPath();
  g.moveTo(x - 5, 0); g.lineTo(x + 5, 0); g.lineTo(x, 8);
  g.closePath(); g.fill();
  g.lineWidth = 1;
}

// ---------- peaks (waveform envelopes) ----------------------------------------

function arrGetPeaks(loc) {
  if (AR.peaks[loc] !== undefined) return Promise.resolve(AR.peaks[loc]);
  return fetch("/api/arrange/peaks?src=" + encodeURIComponent(loc))
    .then(async (res) => {
      if (!res.ok) return { error: true };
      return await res.json();
    })
    .catch(() => ({ error: true }))
    .then((data) => {
      AR.peaks[loc] = data;
      if (data.duration && !data.error) {
        // auto-size virgin clips to the real source duration
        for (const t of AR.proj?.tracks || [])
          for (const c of t.clips || [])
            if (c.src === loc && c._autoLen) {
              c.length = Math.round(data.duration * 100) / 100;
              delete c._autoLen;
              markDirty();
            }
      }
      scheduleDraw();
      return data;
    });
}

// ---------- canvas interactions -------------------------------------------------

function arrHitTest(x, y) {
  if (y < AR_RULER_H) return { kind: "ruler" };
  const tracks = AR.proj?.tracks || [];
  const ti = Math.floor((y - AR_RULER_H) / AR_TRACK_H);
  if (ti < 0 || ti >= tracks.length) return { kind: "below", ti };
  const t = tracks[ti];
  const pos = arrXToTime(x);
  const edge = 10 / AR.view.pps;
  for (const c of t.clips || []) {
    const cx = +c.start || 0;
    const cw = +c.length || 0;
    if (pos >= cx - edge && pos <= cx + cw + edge) {
      if (pos >= cx && pos <= cx + cw) {
        if (pos - cx < edge) return { kind: "edgeL", track: t, clip: c };
        if (cx + cw - pos < edge) return { kind: "edgeR", track: t, clip: c };
        return { kind: "clip", track: t, clip: c };
      }
      // in the edge grab-zone just outside the clip
      if (pos < cx && cx - pos < edge) return { kind: "edgeL", track: t, clip: c };
      if (pos > cx + cw && pos - (cx + cw) < edge) return { kind: "edgeR", track: t, clip: c };
    }
  }
  return { kind: "lane", track: t, ti };
}

function arrCanvasDown(ev) {
  if (ev.button !== 0 || !AR.proj) return;
  const rect = $("#arr-canvas").getBoundingClientRect();
  const x = ev.clientX - rect.left;
  const y = ev.clientY - rect.top;
  const hit = arrHitTest(x, y);
  if (!hit) return;
  $("#arr-canvas").setPointerCapture(ev.pointerId);
  if (hit.kind === "ruler") {
    arrSeek(Math.max(0, arrXToTime(x)));
    AR.gesture = { kind: "seek" };
  } else if (hit.kind === "clip" || hit.kind === "edgeL" || hit.kind === "edgeR") {
    AR.sel = hit.clip.id;
    showInspector(hit.clip, hit.track);
    $("#arr-canvas").style.cursor = hit.kind === "clip" ? "grabbing" : "ew-resize";
    AR.gesture = {
      kind: hit.kind === "clip" ? "move" : hit.kind,
      clip: hit.clip, track: hit.track,
      startX: x, startY: y,
      startPos: +hit.clip.start || 0,
      startLen: +hit.clip.length || 0,
      moved: false,
    };
    scheduleDraw();
  } else {
    AR.sel = null;
    showInspector(null);
    scheduleDraw();
  }
  ev.preventDefault();
}

function arrCursorForHit(kind) {
  if (kind === "edgeL" || kind === "edgeR") return "ew-resize";
  if (kind === "clip") return "grab";
  if (kind === "ruler") return "crosshair";
  return "default";
}

function arrCanvasMove(ev) {
  const ges = AR.gesture;
  const rect = $("#arr-canvas").getBoundingClientRect();
  const x = ev.clientX - rect.left;
  const y = ev.clientY - rect.top;
  if (!ges) {
    // hover cursor feedback — show which operation a press here would start
    const cv = $("#arr-canvas");
    cv.style.cursor = AR.proj ? arrCursorForHit(arrHitTest(x, y).kind) : "default";
    return;
  }
  if (ges.kind === "seek") { arrSeek(Math.max(0, arrXToTime(x))); return; }
  if (!ges.clip) return;
  const dt = arrXToTime(x - ges.startX);
  const c = ges.clip;
  // hold Shift/Alt for fine (unsnappped) editing — standard DAW convention
  const fine = !!(ev.shiftKey || ev.altKey);
  const snapOr = (p) => (fine ? p : arrSnap(p));
  if (ges.kind === "move") {
    const newStart = Math.max(0, snapOr(ges.startPos + dt));
    if (newStart !== (+c.start || 0)) { c.start = newStart; ges.moved = true; }
    // vertical: allow moving the clip to another track row
    const tracks = AR.proj.tracks || [];
    const ti = Math.min(tracks.length - 1,
                        Math.max(0, Math.floor((y - AR_RULER_H) / AR_TRACK_H)));
    if (tracks[ti] && tracks[ti] !== ges.track) {
      ges.track.clips = (ges.track.clips || []).filter((q) => q !== c);
      tracks[ti].clips.push(c);
      ges.track = tracks[ti];
      ges.moved = true;
    }
  } else if (ges.kind === "edgeL") {
    const newStart = Math.min(snapOr(ges.startPos + dt), ges.startPos + ges.startLen - 0.05);
    const clamped = Math.max(0, newStart);
    const delta = clamped - ges.startPos;
    c.start = clamped;
    c.srcOffset = Math.max(0, (+c.srcOffset || 0) + delta);
    c.length = Math.max(0.05, ges.startLen - delta);
    ges.moved = true;
  } else if (ges.kind === "edgeR") {
    const newEnd = snapOr(ges.startPos + ges.startLen + dt);
    c.length = Math.max(0.05, newEnd - ges.startPos);
    ges.moved = true;
  }
  if (ges.moved) { markDirty(); scheduleDraw(); }
}

function arrCanvasUp(ev) {
  if (AR.gesture && AR.gesture.clip && AR.gesture.moved) {
    const hit = arrFindClip(AR.gesture.clip.id);
    if (hit) showInspector(hit.clip, hit.track); // refresh numeric fields
  }
  AR.gesture = null;
  const cv = $("#arr-canvas");
  if (cv) {
    const rect = cv.getBoundingClientRect();
    const kind = AR.proj ? arrHitTest(ev.clientX - rect.left, ev.clientY - rect.top).kind : "lane";
    cv.style.cursor = arrCursorForHit(kind);
  }
}

function arrSeek(pos) {
  AR.playheadPos = pos;
  if (ARTR.playing && ARTR.ctx) {
    for (const n of ARTR.active.splice(0)) { try { n.stop(); } catch { /* done */ } }
    ARTR.p0 = pos;
    ARTR.t0 = ARTR.ctx.currentTime;
    ARTR.schedPos = pos;
    ARTR.schedBeatPos = pos - arrBeatSec();
  }
  arrUpdatePos();
  scheduleDraw();
}

// zoom around a viewport x position, keeping the time under it fixed
function arrZoom(newPps, anchorX) {
  const scroll = $("#arr-scroll");
  const pps0 = AR.view.pps;
  newPps = Math.min(AR_MAX_PPS, Math.max(AR_MIN_PPS, newPps));
  if (newPps === pps0) return;
  const ax = anchorX !== undefined ? anchorX : (scroll.clientWidth / 2);
  const t = (scroll.scrollLeft + ax) / pps0;
  AR.view.pps = newPps;
  scheduleDraw();
  requestAnimationFrame(() => {
    scroll.scrollLeft = Math.max(0, t * newPps - ax);
  });
}

function arrFitZoom() {
  const scroll = $("#arr-scroll");
  const end = Math.max(arrProjectEnd(), (arrLoopRegion()?.b || 0) + 2);
  arrZoom((scroll.clientWidth - 20) / (end + 4), 0);
}

// ---------- pool drag & drop ----------------------------------------------------

function arrPoolDragStart(ev, item) {
  if (ev.button !== 0) return;
  ev.preventDefault();
  const ghost = document.createElement("div");
  ghost.id = "arr-ghost";
  ghost.textContent = `${item.label}`;
  document.body.appendChild(ghost);
  AR.drag = { locator: item.locator, label: item.label, duration: item.duration, ghost };
  arrPoolDragMove(ev);
  document.addEventListener("pointermove", arrPoolDragMove);
  document.addEventListener("pointerup", arrPoolDragEnd, { once: true });
}

function arrPoolDragMove(ev) {
  if (!AR.drag) return;
  const g = AR.drag.ghost;
  g.style.left = (ev.clientX + 12) + "px";
  g.style.top = (ev.clientY + 10) + "px";
}

function arrPoolDragEnd(ev) {
  document.removeEventListener("pointermove", arrPoolDragMove);
  const drag = AR.drag;
  AR.drag = null;
  if (!drag) return;
  drag.ghost.remove();
  const canvas = $("#arr-canvas");
  const rect = canvas.getBoundingClientRect();
  const x = ev.clientX - rect.left;
  const y = ev.clientY - rect.top;
  const inCanvas = ev.clientX >= rect.left && ev.clientX <= rect.right &&
                   ev.clientY >= rect.top && ev.clientY <= rect.bottom;
  if (!inCanvas || !AR.proj) return;
  const pos = Math.max(0, arrSnap(arrXToTime(x)));
  const tracks = AR.proj.tracks || [];
  let track;
  const ti = Math.floor((y - AR_RULER_H) / AR_TRACK_H);
  if (y >= AR_RULER_H && ti >= 0 && ti < tracks.length) {
    track = tracks[ti];
  } else if (y >= AR_RULER_H && ti >= tracks.length) {
    track = addTrack(); // dropped below the last track — new track there
  } else {
    track = tracks[0] || addTrack();
  }
  const clip = {
    id: arrNewId("c"),
    src: drag.locator,
    start: pos,
    length: drag.duration || 30,
    srcOffset: 0,
    gain: 1.0,
    fadeIn: 0.02,
    fadeOut: 0.02,
  };
  if (!drag.duration) clip._autoLen = true; // peaks will size it properly
  track.clips = track.clips || [];
  track.clips.push(clip);
  AR.sel = clip.id;
  markDirty();
  renderHeads();
  showInspector(clip, track);
  arrGetPeaks(clip.src);
  scheduleDraw();
}

// ---------- transport & playback (Web Audio, lookahead scheduler) -------------

function arrEnsureCtx() {
  if (!ARTR.ctx) {
    ARTR.ctx = new (window.AudioContext || window.webkitAudioContext)();
  }
  return ARTR.ctx;
}

function arrClamp01(x) { return Math.min(1.5, Math.max(0, +x || 0)); }

async function arrPrefetchBuffers() {
  const need = [];
  for (const t of arrAudibleTracks())
    for (const c of t.clips || [])
      if (AR.buffers[c.src] === undefined) need.push(c.src);
  if (!need.length) return true;
  arrStatus(`decoding ${need.length} clip(s)…`);
  let failed = 0;
  for (const loc of need) {
    try {
      const res = await fetch(locatorUrl(loc));
      if (!res.ok) throw new Error(String(res.status));
      AR.buffers[loc] = await ARTR.ctx.decodeAudioData(await res.arrayBuffer());
    } catch {
      AR.buffers[loc] = null;
      failed++;
    }
  }
  arrStatus(failed ? `decoded — ${failed} clip(s) failed ✗` : "audio ready ✓");
  scheduleDraw();
  return true;
}

function arrUpdatePlayBtn() {
  $("#arr-play").textContent = ARTR.playing ? "■" : "▶";
  $("#arr-play").classList.toggle("playing", ARTR.playing);
}

async function togglePlay() {
  if (ARTR.playing) { arrStop(); return; }
  if (!AR.proj) return;
  arrEnsureCtx();
  if (ARTR.ctx.state === "suspended") await ARTR.ctx.resume();
  if (!arrAudibleTracks().some((t) => (t.clips || []).length)) {
    arrStatus("nothing audible to play — drag music onto the timeline first");
    return;
  }
  await arrPrefetchBuffers();
  const start = AR.playheadPos || 0;
  const transportStart = ARTR.countIn ? start - arrBarSec() : start;
  ARTR.p0 = transportStart;
  ARTR.t0 = ARTR.ctx.currentTime + 0.06;
  ARTR.schedPos = transportStart;
  ARTR.schedBeatPos = transportStart - arrBeatSec();
  ARTR.master = ARTR.ctx.createGain();
  ARTR.master.gain.value = arrClamp01((AR.proj.master || {}).gain ?? 1);
  // soft limiter before the destination — summed clips/gains above 0 dBFS
  // were clipping hard and crackling
  ARTR.limiter = ARTR.ctx.createDynamicsCompressor();
  ARTR.limiter.threshold.value = -1.5;
  ARTR.limiter.knee.value = 2;
  ARTR.limiter.ratio.value = 12;
  ARTR.limiter.attack.value = 0.002;
  ARTR.limiter.release.value = 0.1;
  ARTR.master.connect(ARTR.limiter);
  ARTR.limiter.connect(ARTR.ctx.destination);
  ARTR.playing = true;
  ARTR.timer = setInterval(arrTick, AR_TICK_MS);
  arrUpdatePlayBtn();
  arrStatus(ARTR.countIn ? "count-in…" : "");
  arrTick();
}

function arrStop() {
  if (!ARTR.playing) return;
  AR.playheadPos = Math.max(0, arrPosNow());
  ARTR.playing = false;
  clearInterval(ARTR.timer);
  ARTR.timer = null;
  const ctx = ARTR.ctx, master = ARTR.master;
  const nodes = ARTR.active.splice(0);
  if (master && ctx) {
    master.gain.cancelScheduledValues(ctx.currentTime);
    master.gain.setValueAtTime(master.gain.value, ctx.currentTime);
    master.gain.linearRampToValueAtTime(0.0001, ctx.currentTime + 0.03);
  }
  const lim = ARTR.limiter;
  setTimeout(() => {
    for (const n of nodes) { try { n.stop(); } catch { /* done */ } }
    if (master) { try { master.disconnect(); } catch { /* gone */ } }
    if (lim) { try { lim.disconnect(); } catch { /* gone */ } }
  }, 70);
  ARTR.master = null;
  ARTR.limiter = null;
  arrUpdatePlayBtn();
  arrUpdatePos();
  scheduleDraw();
}

function arrTick() {
  if (!ARTR.playing || !ARTR.ctx || !ARTR.master) return;
  const now = ARTR.ctx.currentTime;
  let pos = ARTR.p0 + (now - ARTR.t0);
  const loop = arrLoopRegion();
  if (ARTR.loopOn && loop && pos >= loop.b) {
    // wrap: hard-stop everything and re-anchor at A + overshoot — straddling
    // clips are re-scheduled from their exact source offset, so audio content
    // stays continuous (≤ one tick of overlap at the seam)
    for (const n of ARTR.active.splice(0)) { try { n.stop(); } catch { /* done */ } }
    const over = pos - loop.b;
    ARTR.p0 = loop.a + over;
    ARTR.t0 = now;
    ARTR.schedPos = loop.a + over;
    ARTR.schedBeatPos = loop.a + over - arrBeatSec();
    pos = ARTR.p0;
  }
  arrScheduleWindow(now);
  arrUpdatePos();
  scheduleDraw();
}

function arrScheduleWindow(now) {
  const ctx = ARTR.ctx;
  const winEnd = ARTR.p0 + (now - ARTR.t0) + AR_LOOKAHEAD;
  for (const t of arrAudibleTracks()) {
    for (const c of t.clips || []) {
      const start = +c.start || 0;
      const len = +c.length || 0;
      if (len <= 0) continue;
      const end = start + len;
      if (end <= ARTR.schedPos || start >= winEnd) continue;
      const buf = AR.buffers[c.src];
      if (!buf) continue; // decode failed — clip stays silent
      const rate = Math.max(0.25, Math.min(4, +c.rate || 1));
      const from = Math.max(start, ARTR.schedPos);
      const to = Math.min(end, winEnd);
      let when = ARTR.t0 + (from - ARTR.p0);
      let srcOff = (+c.srcOffset || 0) + (from - start) * rate;
      let dur = to - from;
      if (when < now) {
        // scheduling fell slightly behind — start now from the correct offset
        // and shorten the segment so it cannot overlap the next window's
        // (overlapping duplicate segments were a crackle source)
        const late = now - when;
        srcOff += late * rate;
        dur -= late;
        when = now;
        if (dur <= 0.005) continue;
      }
      const node = ctx.createBufferSource();
      node.buffer = buf;
      node.playbackRate.value = rate;
      const gain = ctx.createGain();
      const baseGain = arrClamp01((+c.gain ?? 1) * (+t.gain ?? 1));
      gain.gain.value = baseGain;
      const pan = ctx.createStereoPanner();
      pan.pan.value = Math.max(-1, Math.min(1, +t.pan || 0));
      node.connect(gain); gain.connect(pan); pan.connect(ARTR.master);
      // Fades as clip-time gain automation. The envelope is a function of
      // position within the clip, with breakpoints where fade regions begin
      // or end inside this segment — so every lookahead segment continues
      // the same curve. (Restarting the ramp per segment was the remaining
      // glitch: a dip to silence at every 250 ms window boundary.)
      const fi = +c.fadeIn || 0, fo = +c.fadeOut || 0;
      const tIn = from - start, tOut = to - start;
      const envAt = (tc) => {
        let g = 1;
        if (fi > 0.005 && tc < fi) g = Math.max(0.0001, tc / fi);
        if (fo > 0.005 && tc > len - fo) g = Math.min(g, Math.max(0.0001, (len - tc) / fo));
        return g * baseGain;
      };
      const bps = [tIn];
      if (fi > 0.005 && fi > tIn && fi < tOut) bps.push(fi);
      if (fo > 0.005 && len - fo > tIn && len - fo < tOut) bps.push(len - fo);
      bps.push(tOut);
      bps.sort((a, b) => a - b);
      gain.gain.setValueAtTime(envAt(bps[0]), when);
      for (let k = 1; k < bps.length; k++) {
        gain.gain.linearRampToValueAtTime(envAt(bps[k]), when + (bps[k] - bps[0]));
      }
      node.start(when, srcOff, dur * rate);
      node.onended = () => {
        ARTR.active = ARTR.active.filter((n) => n !== node);
      };
      ARTR.active.push(node);
    }
  }
  ARTR.schedPos = winEnd;
  if (ARTR.metro) arrScheduleMetronome(now, winEnd);
}

function arrScheduleMetronome(now, winEndPos) {
  const beat = arrBeatSec();
  let k = Math.floor(ARTR.schedBeatPos / beat) + 1;
  for (; k * beat < winEndPos; k++) {
    const bp = k * beat;
    if (bp <= ARTR.schedBeatPos + 1e-9) continue;
    const when = ARTR.t0 + (bp - ARTR.p0);
    if (when >= now - 0.01) arrClick(when, ((k % AR_BAR_BEATS) + AR_BAR_BEATS) % AR_BAR_BEATS === 0);
    ARTR.schedBeatPos = bp;
  }
}

function arrClick(when, accent) {
  const ctx = ARTR.ctx;
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.frequency.value = accent ? 1800 : 1100;
  osc.type = "square";
  const g = accent ? 0.24 : 0.14;
  gain.gain.setValueAtTime(g, when);
  gain.gain.exponentialRampToValueAtTime(0.0001, when + 0.045);
  osc.connect(gain); gain.connect(ctx.destination);
  osc.start(when);
  osc.stop(when + 0.06);
  ARTR.active.push(osc);
  osc.onended = () => { ARTR.active = ARTR.active.filter((n) => n !== osc); };
}

// A/B loop controls
function arrSetA() {
  if (!AR.proj) return;
  const pos = Math.max(0, ARTR.playing ? arrPosNow() : (AR.playheadPos || 0));
  AR.proj.loopAB = { ...(AR.proj.loopAB || {}), a: Math.round(pos * 1000) / 1000 };
  if (AR.proj.loopAB.b <= AR.proj.loopAB.a) AR.proj.loopAB.b = AR.proj.loopAB.a + arrBarSec();
  markDirty(); scheduleDraw();
  arrStatus(`loop A set at ${pos.toFixed(2)}s`);
}

function arrSetB() {
  if (!AR.proj) return;
  const pos = Math.max(0, ARTR.playing ? arrPosNow() : (AR.playheadPos || 0));
  AR.proj.loopAB = { ...(AR.proj.loopAB || {}), b: Math.round(pos * 1000) / 1000 };
  if (AR.proj.loopAB.b <= AR.proj.loopAB.a) AR.proj.loopAB.a = Math.max(0, AR.proj.loopAB.b - arrBarSec());
  markDirty(); scheduleDraw();
  arrStatus(`loop B set at ${pos.toFixed(2)}s`);
}

// ---------- inspector -----------------------------------------------------------

function round2(x) { return Math.round((+x || 0) * 100) / 100; }

function showInspector(clip, track) {
  const el = $("#arr-inspector");
  if (!clip) { el.hidden = true; return; }
  el.hidden = false;
  $("#arr-insp-title").textContent = track ? `${track.name} · clip` : "Clip";
  $("#arr-insp-src").textContent = clip.src;
  $("#insp-start").value = round2(clip.start);
  $("#insp-length").value = round2(clip.length);
  $("#insp-srcoff").value = round2(clip.srcOffset);
  $("#insp-gain").value = round2(clip.gain ?? 1);
  $("#insp-fadein").value = round2(clip.fadeIn ?? 0);
  $("#insp-fadeout").value = round2(clip.fadeOut ?? 0);
  const rate = +clip.rate || 1;
  const projBpm = arrBpm();
  $("#insp-tempo").value = rate !== 1 && projBpm
    ? round2(projBpm / rate) : "";
  const pk = AR.peaks[clip.src];
  const bits = [];
  if (pk && !pk.error) bits.push(`source ${fmtDur(pk.duration)} · ${pk.sample_rate} Hz · ${pk.channels} ch`);
  if (rate !== 1) bits.push(`tempo ×${round2(rate)}`);
  $("#arr-insp-info").textContent = bits.join(" · ");
  arrGetPeaks(clip.src);
}

function arrDeleteSelectedClip() {
  const hit = AR.sel ? arrFindClip(AR.sel) : null;
  if (!hit) return;
  hit.track.clips = hit.track.clips.filter((c) => c !== hit.clip);
  AR.sel = null;
  showInspector(null);
  markDirty(); scheduleDraw();
}

function arrInspBind() {
  const bind = (sel, apply) => {
    $(sel).addEventListener("change", () => {
      const hit = AR.sel ? arrFindClip(AR.sel) : null;
      if (!hit) return;
      apply(hit.clip, parseFloat($(sel).value));
      markDirty(); scheduleDraw();
    });
  };
  bind("#insp-start", (c, v) => { c.start = Math.max(0, v || 0); });
  bind("#insp-length", (c, v) => { c.length = Math.max(0.05, v || 0.05); });
  bind("#insp-srcoff", (c, v) => { c.srcOffset = Math.max(0, v || 0); });
  bind("#insp-gain", (c, v) => { c.gain = Math.max(0, Math.min(2, v || 0)); });
  bind("#insp-fadein", (c, v) => { c.fadeIn = Math.max(0, v || 0); });
  bind("#insp-fadeout", (c, v) => { c.fadeOut = Math.max(0, v || 0); });
  bind("#insp-tempo", (c, v) => {
    // src BPM → tape-style rate against the project tempo; blank = original
    const projBpm = arrBpm();
    if (v > 0 && projBpm > 0) c.rate = Math.max(0.25, Math.min(4, projBpm / v));
    else delete c.rate;
  });
  $("#insp-del").addEventListener("click", arrDeleteSelectedClip);
  $("#insp-dup").addEventListener("click", () => {
    const hit = AR.sel ? arrFindClip(AR.sel) : null;
    if (!hit) return;
    const copy = { ...hit.clip, id: arrNewId("c"),
                   start: (+hit.clip.start || 0) + (+hit.clip.length || 0) };
    hit.track.clips.push(copy);
    AR.sel = copy.id;
    markDirty(); showInspector(copy, hit.track); scheduleDraw();
  });
  $("#arr-insp-close").addEventListener("click", () => {
    AR.sel = null; showInspector(null); scheduleDraw();
  });
}

// ---------- project open menu ----------------------------------------------------

async function arrOpenMenu() {
  const menu = $("#arr-proj-menu");
  const btn = $("#arr-proj-open");
  const rect = btn.getBoundingClientRect();
  const host = $("#view-arrange").getBoundingClientRect();
  menu.style.left = (rect.left - host.left) + "px";
  menu.style.top = (rect.bottom - host.top + 6) + "px";
  menu.textContent = "";
  const list = await fetch("/api/arrange/projects")
    .then((r) => (r.ok ? r.json() : { projects: [] }))
    .catch(() => ({ projects: [] }));
  const projects = list.projects || [];
  if (!projects.length) {
    const e = document.createElement("div");
    e.className = "arr-pop-empty";
    e.textContent = "No saved projects yet — press 💾 Save first.";
    menu.appendChild(e);
  }
  for (const p of projects) {
    const b = document.createElement("button");
    b.textContent = `${p.name}${p.broken ? " (unreadable)" : ""} — ${p.bpm ?? "?"} BPM · ${p.tracks ?? 0} tracks · ${p.clips ?? 0} clips`;
    b.title = p.modified ? new Date(p.modified * 1000).toLocaleString() : "";
    b.addEventListener("click", () => {
      menu.hidden = true;
      loadProjectByName(p.name);
    });
    menu.appendChild(b);
  }
  menu.hidden = false;
  const close = (ev) => {
    if (!menu.contains(ev.target) && ev.target !== btn) {
      menu.hidden = true;
      document.removeEventListener("pointerdown", close);
    }
  };
  setTimeout(() => document.addEventListener("pointerdown", close), 0);
}

// ---------- mixdown render -------------------------------------------------------

async function arrRenderMixdown() {
  if (!AR.proj) return;
  const hasClips = (AR.proj.tracks || []).some((t) => (t.clips || []).length);
  if (!hasClips) { arrStatus("nothing to render — the arrangement is empty", true); return; }
  if (AR.dirty) await saveProject(true);
  $("#arr-render").disabled = true;
  arrStatus("rendering mixdown…");
  try {
    const res = await fetch("/api/arrange/render", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: AR.proj.name }),
    });
    if (!res.ok) throw new Error(await arrSafeDetail(res));
    const { job_id } = await res.json();
    await new Promise((resolve) => {
      const timer = setInterval(async () => {
        let j;
        try { j = await (await fetch(`/api/jobs/${job_id}`)).json(); }
        catch { return; }
        const last = (j.log || [])[j.log.length - 1];
        if (j.status === "done") {
          clearInterval(timer);
          const meta = j.metadata || {};
          if ((meta.missing_sources || []).length) {
            arrStatus(`rendered ✓ ${meta.file_name} — missing: ${meta.missing_sources.join(", ")}`, true);
          } else {
            arrStatus(`rendered ✓ ${meta.file_name} (${fmtDur(meta.duration_s || 0)}) — see Recent generations`);
          }
          resolve();
        } else if (j.status === "error") {
          clearInterval(timer);
          arrStatus("render failed ✗ — " + (j.error || ""), true);
          resolve();
        } else if (last) {
          arrStatus(last);
        }
      }, 500);
    });
  } catch (e) {
    arrStatus("render failed ✗ — " + (e.message || e), true);
  } finally {
    $("#arr-render").disabled = false;
  }
}

// ---------- keyboard ---------------------------------------------------------------

function arrKeydown(ev) {
  if (typeof currentTab !== "undefined" && currentTab !== "arrange") return;
  const tag = (ev.target.tagName || "").toLowerCase();
  const typing = tag === "input" || tag === "textarea" || tag === "select" ||
                 ev.target.isContentEditable;
  if (ev.key === " " && !typing) { ev.preventDefault(); togglePlay(); }
  else if ((ev.key === "Delete" || ev.key === "Backspace") && !typing && AR.sel) {
    ev.preventDefault(); arrDeleteSelectedClip();
  } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "s") {
    ev.preventDefault(); saveProject();
  }
}

// ---------- pool section headers ---------------------------------------------------

function arrSyncPoolHeads() {
  const names = { lib: "Library", gens: "Generations", stems: "Stems" };
  for (const [sec, label] of Object.entries(names)) {
    const head = document.querySelector(`.arr-pool-head[data-sec="${sec}"]`);
    if (head && head.childNodes[0]) {
      head.childNodes[0].nodeValue = `${AR.collapsed[sec] ? "▸" : "▾"} ${label} `;
    }
  }
}

// ---------- init & event wiring -----------------------------------------------------

function initArrange() {
  if (!AR.inited) {
    AR.inited = true;
    $("#arr-play").addEventListener("click", togglePlay);
    $("#arr-loop").addEventListener("click", () => {
      ARTR.loopOn = !ARTR.loopOn;
      $("#arr-loop").classList.toggle("active", ARTR.loopOn);
    });
    $("#arr-metro").addEventListener("click", () => {
      ARTR.metro = !ARTR.metro;
      $("#arr-metro").classList.toggle("active", ARTR.metro);
    });
    $("#arr-countin").addEventListener("change", (ev) => { ARTR.countIn = ev.target.checked; });
    $("#arr-snap").addEventListener("change", (ev) => { AR.snap = ev.target.value; });
    $("#arr-bpm").addEventListener("change", () => {
      if (AR.proj) { AR.proj.bpm = arrBpm(); markDirty(); scheduleDraw(); }
    });
    $("#arr-zoom-in").addEventListener("click", () => arrZoom(AR.view.pps * 1.4));
    $("#arr-zoom-out").addEventListener("click", () => arrZoom(AR.view.pps / 1.4));
    $("#arr-zoom-fit").addEventListener("click", arrFitZoom);
    $("#arr-set-a").addEventListener("click", arrSetA);
    $("#arr-set-b").addEventListener("click", arrSetB);
    $("#arr-proj-new").addEventListener("click", () => {
      const name = prompt("New project name:", "untitled");
      if (name === null) return;
      if (AR.dirty && !confirm("Unsaved changes in the current project — discard?")) return;
      setProject(newProj(name.trim() || "untitled"));
      arrStatus("new project — drag music from the pool to start");
    });
    $("#arr-proj-open").addEventListener("click", (ev) => { ev.stopPropagation(); arrOpenMenu(); });
    $("#arr-proj-save").addEventListener("click", () => saveProject());
    $("#arr-proj-del").addEventListener("click", deleteCurrentProject);
    $("#arr-render").addEventListener("click", arrRenderMixdown);
    $("#arr-add-track").addEventListener("click", () => addTrack());
    $("#arr-pool-search").addEventListener("input", (ev) => {
      AR.poolFilter = ev.target.value;
      renderPool();
    });
    for (const head of document.querySelectorAll(".arr-pool-head")) {
      head.addEventListener("click", () => {
        AR.collapsed[head.dataset.sec] = !AR.collapsed[head.dataset.sec];
        arrSyncPoolHeads();
        renderPool();
      });
    }
    const canvas = $("#arr-canvas");
    canvas.addEventListener("pointerdown", arrCanvasDown);
    canvas.addEventListener("pointermove", arrCanvasMove);
    canvas.addEventListener("pointerup", arrCanvasUp);
    canvas.addEventListener("pointercancel", arrCanvasUp);
    $("#arr-scroll").addEventListener("scroll", () => {
      $("#arr-header-rows").style.transform =
        `translateY(${-$("#arr-scroll").scrollTop}px)`;
    });
    $("#arr-scroll").addEventListener("wheel", (ev) => {
      if (ev.ctrlKey || ev.metaKey) {
        ev.preventDefault();
        const rect = canvas.getBoundingClientRect();
        arrZoom(AR.view.pps * (ev.deltaY < 0 ? 1.15 : 1 / 1.15),
                ev.clientX - rect.left);
      }
    }, { passive: false });
    window.addEventListener("resize", () => scheduleDraw());
    document.addEventListener("keydown", arrKeydown);
    arrInspBind();
    $("#arr-loop").classList.toggle("active", ARTR.loopOn);
    $("#arr-metro").classList.toggle("active", ARTR.metro);
  }
  if (!AR.proj) {
    (async () => {
      let last = null;
      try { last = localStorage.getItem("mscbox-arrange-last"); } catch { /* storage off */ }
      if (last) {
        const proj = await arrFetchProject(last);
        if (proj) setProject(proj);
      }
      if (!AR.proj) setProject(newProj("untitled"));
      loadPool();
    })();
  } else {
    loadPool();
    renderHeads();
    scheduleDraw();
  }
  arrUpdatePos();
}

// app.js calls initArrange() from showTab — the only symbol crossing the IIFE
window.initArrange = initArrange;
})();