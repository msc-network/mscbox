// mscbox UI — vanilla JS, no build step.

const $ = (s) => document.querySelector(s);
let tracks = [];
let preparedSources = new Set();
let libraryRoot = "";

function fmtDur(sec) {
  if (!sec) return "–";
  const m = Math.floor(sec / 60), s = Math.round(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

// ---------- colour theme ------------------------------------------------------

const mqDark = matchMedia("(prefers-color-scheme: dark)");
let themePref = (() => {
  try { return localStorage.getItem("mscbox-theme") || "system"; } catch { return "system"; }
})();

function applyThemePref(pref) {
  const dark = pref === "dark" || (pref === "system" && mqDark.matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  for (const b of document.querySelectorAll("#theme-picker button"))
    b.classList.toggle("active", b.dataset.themeVal === pref);
}
applyThemePref(themePref);
for (const b of document.querySelectorAll("#theme-picker button")) {
  b.addEventListener("click", () => {
    themePref = b.dataset.themeVal;
    try { localStorage.setItem("mscbox-theme", themePref); } catch {}
    applyThemePref(themePref);
  });
}
mqDark.addEventListener("change", () => {
  if (themePref === "system") applyThemePref("system");
});

// ---------- library view -----------------------------------------------------

async function loadLibrary() {
  try {
    const res = await fetch("/api/manifest");
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    const data = await res.json();
    tracks = data.tracks;
    preparedSources = new Set(data.prepared_sources || []);
    libraryRoot = data.library_root || "";
    const nTracks = data.track_count;
    $("#lib-stats").textContent = !libraryRoot
      ? (nTracks ? `${nTracks} tracks` : "empty library — Load folder to start")
      : `${nTracks} track${nTracks === 1 ? "" : "s"} · ${libraryRoot}`;
    renderTracks();
  } catch (e) {
    $("#lib-stats").textContent = e.message;
  }
}

function renderTracks() {
  const filter = $("#filter").value.toLowerCase();
  const onlyUntagged = $("#only-untagged").checked;
  const showRemoved = $("#show-removed").checked;
  const body = $("#track-body");
  body.innerHTML = "";
  let removedCount = 0;

  for (const t of tracks) {
    if (!t.included) removedCount++;
    const haystack = `${t.title ?? ""} ${t.artist ?? ""} ${t.relpath}`.toLowerCase();
    if (filter && !haystack.includes(filter)) continue;
    if (onlyUntagged && t.caption) continue;
    if (!showRemoved && !t.included) continue;

    const tr = document.createElement("tr");
    tr.dataset.relpath = t.relpath;
    if (!t.included) tr.classList.add("excluded");

    // actions cell: auto-caption + preview + remove/restore
    const tdAct = document.createElement("td");
    tdAct.className = "col-act";
    const sparkle = document.createElement("button");
    sparkle.className = "icon-btn";
    sparkle.textContent = "✨";
    sparkle.title = "Suggest a caption automatically (editable afterwards)";
    sparkle.addEventListener("click", () => autoCaptionTrack(t, tr));
    // clear-caption button (red; click handler closes over `inp`, defined below)
    const clr = document.createElement("button");
    clr.className = "icon-btn danger-clear";
    clr.textContent = "⌫";
    clr.title = "Clear this track's caption";
    if (!(t.caption ?? "")) clr.disabled = true;
    clr.addEventListener("click", () => clearCaption(t, inp));
    const play = document.createElement("button");
    play.className = "icon-btn";
    play.dataset.playIndex = t.index;
    play.textContent = isPlaying(t.index) ? "⏸" : "▶";
    play.title = t.included ? "Preview track" : "Preview (removed)";
    play.addEventListener("click", () => togglePreview(t, play));
    // ✂ split this library track into stems (opens the stems player)
    const stemBtn = document.createElement("button");
    stemBtn.className = "icon-btn stem-btn";
    stemBtn.dataset.file = t.path || t.relpath;
    stemBtn.textContent = "✂";
    stemBtn.title = "Split this track into stems & open the stems player (vocals / drums / bass / other)";
    stemBtn.addEventListener("click", () => splitLibraryTrack(t));
    const act = document.createElement("button");
    act.className = "icon-btn danger";
    if (t.included) {
      act.textContent = "✕";
      act.title = "Remove from library (rescan/restore to bring back)";
      act.addEventListener("click", () => patchTrack(t.index, { included: false }, tr));
    } else {
      act.textContent = "↺";
      act.title = "Restore to library";
      act.addEventListener("click", () => patchTrack(t.index, { included: true }, tr));
    }
    tdAct.append(sparkle, clr, play, stemBtn, act);

    // title cell (+ prepared indicator)
    const tdTitle = document.createElement("td");
    tdTitle.className = "title";
    tdTitle.textContent = t.title || t.relpath;
    if (preparedSources.has(t.relpath)) {
      const dot = document.createElement("span");
      dot.className = "prep-dot";
      dot.title = "Has prepared training clips";
      dot.textContent = " ●";
      tdTitle.appendChild(dot);
    }
    if (t.artist) {
      const a = document.createElement("span");
      a.className = "artist";
      a.textContent = `${t.artist} · ${t.relpath}`;
      tdTitle.appendChild(a);
    }

    // duration cell
    const tdDur = document.createElement("td");
    tdDur.className = "col-dur";
    tdDur.textContent = fmtDur(t.duration_s);

    // caption input (save on blur / Enter)
    const tdCap = document.createElement("td");
    tdCap.className = "caption-cell";
    const inp = document.createElement("input");
    inp.type = "text";
    inp.value = t.caption ?? "";
    inp.placeholder = "describe this track's style, instrumentation, mood…";
    const saveCaption = async () => {
      if ((t.caption ?? "") === inp.value.trim()) return;
      await patchTrack(t.index, { caption: inp.value }, tdCap);
    };
    inp.addEventListener("blur", saveCaption);
    inp.addEventListener("keydown", (ev) => { if (ev.key === "Enter") inp.blur(); });
    tdCap.appendChild(inp);
    // mined tags (from captions) shown under the input so extraction is visible
    tdCap.appendChild(buildTagRow(t));

    tr.append(tdAct, tdTitle, tdDur, tdCap);
    body.appendChild(tr);
  }

  $("#removed-count").textContent = String(removedCount);
  refreshStemIcons();   // ✂ vs 🎚 depending on whether stems already exist
}

// split a library track (absolute path) into stems, then open the player.
// Opens the split-settings dialog first (pre-filled with the global defaults)
// so the user can accept or tweak before the job runs.
async function splitLibraryTrack(t) {
  const src = t.path || t.relpath;
  const stemName = src.split(/[\\/]/).pop().replace(/\.wav$/i, "");
  try {
    const entry = (await fetchStemsList()).find((e) => e.name === stemName);
    if (entry) { renderStemsModal(entry); return; }
    await openSepModal(src, `Split “${(t.title || stemName).slice(0, 40)}” into stems`,
      async (source, settings) => {
        jobStatus(`splitting “${(t.title || stemName).slice(0, 40)}” into stems…`);
        try {
          await runStemSplitJob(source, settings, jobStatus);
          const fresh = (await fetchStemsList()).find((e) => e.name === stemName);
          refreshStemIcons();
          if (currentTab === "stems") loadStemsTab();
          if (fresh) {
            jobStatus(`✓ stems saved: ${fresh.stems.map((s) => s.name).join(", ")} — data/stems/${stemName}/`);
            renderStemsModal(fresh);
          } else {
            jobStatus("✓ stems saved — but they didn't appear in the list");
          }
        } catch (e) {
          jobStatus(`stem split failed: ${e.message}`);
        }
      });
  } catch (e) {
    jobStatus(`stem split failed: ${e.message}`);
  }
}

// Tags mined from captions — displayed as small chips under each track's
// caption input; click one to copy it. Hidden when a track has no tags.
function buildTagRow(t) {
  const div = document.createElement("div");
  div.className = "track-tags";
  fillTagRow(div, t);
  return div;
}
function fillTagRow(div, t) {
  div.innerHTML = "";
  const tags = (t.tags || []).map(String).filter(Boolean);
  div.hidden = !tags.length;
  for (const tag of tags) {
    const s = document.createElement("span");
    s.className = "track-tag";
    s.textContent = tag;
    s.title = "Click to copy — feeds the Generate tab's prompt-helper chips";
    s.addEventListener("click", () => {
      navigator.clipboard?.writeText(tag).then(() => {
        s.classList.add("copied");
        setTimeout(() => s.classList.remove("copied"), 700);
      }).catch(() => {});
    });
    div.appendChild(s);
  }
}

// One shared preview player, tracked by track index so re-renders can't
// desync the button state from what's actually playing.
let previewAudio = null;
let previewIndex = null;
function isPlaying(index) {
  return !!previewAudio && !previewAudio.paused && previewIndex === index;
}
// Reset whichever row button currently shows ⏸ so switching tracks can't
// leave the old track stuck on "pause" (which needed a second click to restart).
function resetPlayButtonFor(index) {
  const live = document.querySelector(`.icon-btn[data-play-index="${index}"]`);
  if (live) live.textContent = "▶";
}
function togglePreview(t, btn) {
  if (isPlaying(t.index)) {           // same track playing → stop it
    previewAudio.pause();
    previewIndex = null;
    btn.textContent = "▶";
    return;
  }
  const prev = previewIndex;          // another track was playing — reset its button too
  if (previewAudio) { previewAudio.pause(); }
  if (prev !== null && prev !== t.index) resetPlayButtonFor(prev);
  const audio = new Audio(`/api/preview/${t.index}`);
  previewAudio = audio;
  previewIndex = t.index;
  btn.textContent = "⏸";
  audio.addEventListener("ended", () => {
    if (previewIndex === t.index) { previewIndex = null; resetPlayButtonFor(t.index); }
  });
  audio.play().catch(() => {
    if (previewIndex === t.index) { previewIndex = null; resetPlayButtonFor(t.index); }
  });
}

async function clearCaption(t, inp) {
  inp.value = "";
  await patchTrack(t.index, { caption: "" }, null);
  const clr = inp.closest("tr")?.querySelector(".danger-clear");
  if (clr) clr.disabled = true;
}

async function patchTrack(index, update, rowEl) {
  const res = await fetch(`/api/tracks/${index}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(update),
  });
  if (!res.ok) { flashSaveStatus("save failed ✗"); return; }
  const r = await res.json().catch(() => ({}));
  const t = tracks.find((x) => x.index === index);
  Object.assign(t, update);
  // the server re-mines tags from any saved caption — mirror them into the row
  if (Array.isArray(r.tags)) t.tags = r.tags;
  if ("caption" in update && rowEl) {
    const inp = rowEl.querySelector("input");
    if (inp) { inp.classList.add("saved"); setTimeout(() => inp.classList.remove("saved"), 900); }
    const tagRow = rowEl.querySelector(".track-tags");
    if (tagRow) fillTagRow(tagRow, t);
  }
  flashSaveStatus("saved ✓");
  // Only rebuild the table when include/exclude changes visibility — caption
  // saves must not re-render, or preview buttons and focus get reset.
  if ("included" in update) renderTracks();
}

let saveTimer;
function flashSaveStatus(msg) {
  const el = $("#save-status");
  el.textContent = msg;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => (el.textContent = ""), 2000);
}

// persistent status in the always-visible toolbar — for long-running jobs.
// Mirrored into a floating box so progress stays visible when the page is
// scrolled away from the toolbar.
function jobStatus(msg) {
  clearTimeout(saveTimer);
  $("#save-status").textContent = msg || "";
  const fl = $("#float-status");
  if (fl) {
    fl.textContent = msg || "";
    fl.hidden = !msg;
    fl.classList.toggle("err", /error|failed|✗/i.test(msg || ""));
  }
}

$("#filter").addEventListener("input", renderTracks);
$("#only-untagged").addEventListener("change", renderTracks);
$("#show-removed").addEventListener("change", renderTracks);

// ---------- folder loading -----------------------------------------------------

// "Load folder" opens a native OS dialog via the local service; if that fails,
// fall back to the paste-a-path panel.
$("#btn-load-folder").addEventListener("click", async () => {
  const status = $("#scan-status");
  try {
    const res = await fetch("/api/pick-folder", { method: "POST" });
    if (!res.ok) throw new Error();
    const { job_id } = await res.json();
    jobStatus("📁 waiting for folder selection…");
    $("#scan-panel").hidden = true;
    const pickTimer = setInterval(async () => {
      let j;
      try { j = await (await fetch(`/api/jobs/${job_id}`)).json(); }
      catch { return; }
      if (j.status === "done") {
        clearInterval(pickTimer);
        jobStatus("");
        status.textContent = "";
        const folder = (j.metadata || {}).folder;
        if (!folder) return; // user cancelled
        $("#scan-folder").value = folder;
        startScan();
      } else if (j.status === "error") {
        clearInterval(pickTimer);
        status.textContent = `dialog unavailable (${j.error}) — type the path below`;
        $("#scan-panel").hidden = false;
        if (!$("#scan-folder").value) { $("#scan-folder").value = libraryRoot; }
      }
    }, 800);
  } catch {
    const panel = $("#scan-panel");
    panel.hidden = !panel.hidden;
    if (!panel.hidden && !$("#scan-folder").value) {
      $("#scan-folder").value = libraryRoot;
      $("#scan-folder").focus();
      $("#scan-folder").select();
    }
  }
});

$("#btn-clear-lib").addEventListener("click", async () => {
  const n = tracks.length;
  if (!n) { flashSaveStatus("library is already empty"); return; }
  if (!confirm(`Remove all ${n} track(s) from the library?\nYour audio files stay on disk — load any folder again to bring them back.`)) return;
  try {
    const res = await fetch("/api/clear-library", { method: "POST" });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    $("#scan-folder").value = "";
    flashSaveStatus("library cleared — files untouched");
    await loadLibrary();
  } catch (e) {
    flashSaveStatus(`clear failed: ${e.message}`);
  }
});

// Job watchers are separate from the start functions so a page refresh can
// reattach to jobs that are still running server-side (see reattachJobs).

let scanTimer;
function watchScanJob(jobId, folderLabel) {
  const btn = $("#btn-scan");
  const status = $("#scan-status");
  btn.disabled = true;
  clearInterval(scanTimer);
  const t0 = Date.now();
  jobStatus(`🔍 scanning — probing audio files…`);
  scanTimer = setInterval(async () => {
    let j;
    try { j = await (await fetch(`/api/jobs/${jobId}`)).json(); }
    catch { return; }
    const label = folderLabel || j.folder || "";
    if (j.status === "done") {
      clearInterval(scanTimer);
      jobStatus("");
      const m = j.metadata || {};
      status.textContent =
        `✓ ${m.total} tracks (${m.new_files ?? 0} new, ${m.kept_captions ?? 0} captions kept)`;
      flashSaveStatus(`scan complete — ${m.total} tracks in library`);
      btn.disabled = false;
      await loadLibrary();
    } else if (j.status === "error") {
      clearInterval(scanTimer);
      jobStatus("");
      status.textContent = `error: ${j.error}`;
      flashSaveStatus(`scan failed ✗ — see library tab`);
      btn.disabled = false;
    } else {
      const s = Math.round((Date.now() - t0) / 1000);
      jobStatus(`🔍 scanning${label ? ` ${label}` : ""} — probing audio files… (${s}s)`);
    }
  }, 1500);
}

async function startScan() {
  const btn = $("#btn-scan");
  const status = $("#scan-status");
  const folder = $("#scan-folder").value.trim();
  if (!folder) { status.textContent = "enter a folder path"; return; }
  btn.disabled = true;
  status.textContent = "starting scan…";

  try {
    const res = await fetch("/api/scan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ folder, restore_removed: $("#scan-restore").checked }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    watchScanJob((await res.json()).job_id, folder);
  } catch (e) {
    status.textContent = `error: ${e.message}`;
    btn.disabled = false;
  }
}
$("#btn-scan").addEventListener("click", startScan);

// ---------- auto-captioning -----------------------------------------------------

async function autoCaptionTrack(t, rowEl) {
  jobStatus(`✨ captioning “${t.title || t.relpath}”…`);
  try {
    const res = await fetch(`/api/tracks/${t.index}/auto-caption`, { method: "POST" });
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      throw new Error(d.detail || res.statusText);
    }
    const { job_id } = await res.json();
    // poll the job so one-time model downloads and slow MOSS loads show
    // live progress instead of a silent stall
    clearInterval(capTimer);
    capTimer = setInterval(async () => {
      let j;
      try { j = await (await fetch(`/api/jobs/${job_id}`)).json(); }
      catch { return; }
      if (j.status === "done") {
        clearInterval(capTimer);
        const m = j.metadata || {};
        t.caption = m.caption || null;
        if (m.tags && m.tags.length) t.tags = m.tags;
        // refresh just this row's caption input + mined tags
        const inp = rowEl?.querySelector(".caption-cell input");
        if (inp) { inp.value = t.caption ?? ""; inp.classList.add("saved"); setTimeout(() => inp.classList.remove("saved"), 900); }
        // re-arm the row's clear-caption button — a caption that just landed
        // (e.g. low-confidence CLAP replaced by a MOSS run) must be clearable
        // without a page refresh
        const clr = rowEl?.querySelector(".danger-clear");
        if (clr) clr.disabled = !(t.caption ?? "");
        const tagRow = rowEl?.querySelector(".track-tags");
        if (tagRow) fillTagRow(tagRow, t);
        jobStatus("");
        flashSaveStatus(m.caption ? "caption suggested ✓ (edit as you like)" : "no confident suggestion — try tagging manually");
        // keep Settings' model sizes/install badges in sync without a refresh
        await Promise.all([loadModels(), loadCaptionEngines()]);
      } else if (j.status === "error") {
        clearInterval(capTimer);
        jobStatus("");
        flashSaveStatus(`auto-caption: ${j.error}`);
      } else {
        const last = (j.log || []).pop();
        jobStatus(last ? `✨ ${last}` : "✨ captioning — warming up…");
      }
    }, 1200);
  } catch (e) {
    jobStatus("");
    flashSaveStatus(`auto-caption: ${e.message}`);
  }
}

// Apply a caption that landed mid-job to its row without a full re-render,
// so batch captioning visibly fills the library track by track.
function applyCaptionProgress({ relpath, caption, tags }) {
  const t = tracks.find((x) => x.relpath === relpath);
  if (!t) return;
  if (caption) t.caption = caption;
  if (tags && tags.length) t.tags = tags;
  const row = document.querySelector(`#track-body tr[data-relpath="${CSS.escape(relpath)}"]`);
  if (!row) return;
  const inp = row.querySelector(".caption-cell input");
  if (inp && document.activeElement !== inp) {
    inp.value = t.caption ?? "";
    inp.classList.add("saved");
    setTimeout(() => inp.classList.remove("saved"), 900);
  }
  const clr = row.querySelector(".danger-clear");
  if (clr) clr.disabled = !(t.caption ?? "");
  const tagRow = row.querySelector(".track-tags");
  if (tagRow) fillTagRow(tagRow, t);
}

let capTimer;
function watchCaptionJob(jobId) {
  const btn = $("#btn-autocap");
  btn.disabled = true;
  clearInterval(capTimer);
  capTimer = setInterval(async () => {
    let j;
    try { j = await (await fetch(`/api/jobs/${jobId}`)).json(); }
    catch { return; }
    if (j.status === "done") {
      clearInterval(capTimer);
      const m = j.metadata || {};
      jobStatus("");
      flashSaveStatus(`✨ captioned ${m.captioned}/${m.total} track(s)`);
      btn.disabled = false;
      await Promise.all([loadLibrary(), loadModels(), loadCaptionEngines()]);
    } else if (j.status === "error") {
      clearInterval(capTimer);
      jobStatus("");
      flashSaveStatus(`auto-caption error: ${j.error}`);
      btn.disabled = false;
    } else {
      const p = j.progress;
      if (p) {
        jobStatus(`✨ captioning ${p.done}/${p.total} — filling rows as each finishes…`);
        if (p.last) applyCaptionProgress(p.last);
      } else {
        const last = (j.log || []).pop() ?? "";
        const match = last.match(/^\[(\d+)\/(\d+)\]/);
        if (match) jobStatus(`✨ captioning ${match[1]}/${match[2]} — filling rows as each finishes…`);
        else jobStatus("✨ captioning — warming up (the first track includes a model load)…");
      }
    }
  }, 1500);
}

async function autoCaptionAll() {
  try {
    const res = await fetch("/api/auto-caption-all", { method: "POST" });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    jobStatus("✨ captioning untagged tracks…");
    watchCaptionJob((await res.json()).job_id);
  } catch (e) {
    const attached = await reattachJobs();
    if (!attached) {
      flashSaveStatus(`auto-caption error: ${e.message}`);
      $("#btn-autocap").disabled = false;
    }
  }
}
$("#btn-autocap").addEventListener("click", autoCaptionAll);

$("#btn-clearcaps").addEventListener("click", async () => {
  const withCaps = tracks.filter((t) => t.caption).length;
  if (!withCaps) { flashSaveStatus("no captions to clear"); return; }
  if (!confirm(`Clear the caption of ${withCaps} track(s)? Tags are kept.`)) return;
  try {
    const res = await fetch("/api/clear-captions", { method: "POST" });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    const r = await res.json();
    flashSaveStatus(`cleared ${r.cleared} caption(s)`);
    await loadLibrary();
  } catch (e) {
    flashSaveStatus(`clear failed: ${e.message}`);
  }
});

// ---------- caption export / import -------------------------------------------
// Captions live in the manifest, so a Clear Library (or moving machines) loses
// them. Export writes a portable JSON keyed by content hash; import re-applies
// it to whatever currently matches.

$("#btn-exp-caps").addEventListener("click", async () => {
  const withCaps = tracks.filter((t) => t.caption || (t.tags && t.tags.length)).length;
  if (!withCaps) { flashSaveStatus("nothing to export — no captions yet"); return; }
  try {
    const res = await fetch("/api/captions/export");
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    // prefer the server's timestamped filename from Content-Disposition
    let name = `mscbox-captions-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "")}.json`;
    const cd = res.headers.get("Content-Disposition") || "";
    const m = cd.match(/filename="([^"]+)"/);
    if (m) name = m[1];
    const blob = await res.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    flashSaveStatus(`exported ${withCaps} caption(s)`);
  } catch (e) {
    flashSaveStatus(`export failed: ${e.message}`);
  }
});

$("#btn-imp-caps").addEventListener("click", () => $("#imp-caps-file").click());

$("#imp-caps-file").addEventListener("change", async (ev) => {
  const file = ev.target.files && ev.target.files[0];
  ev.target.value = ""; // allow re-picking the same file
  if (!file) return;
  let payload;
  try {
    payload = JSON.parse(await file.text());
  } catch (e) {
    flashSaveStatus("import failed: not valid JSON");
    return;
  }
  const overwrite = confirm(
    `Import "${file.name}"?\n\nOK — overwrite existing captions where they differ.\nCancel — only fill tracks that have no caption yet.`);
  try {
    const res = await fetch(`/api/captions/import?overwrite=${overwrite ? "true" : "false"}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    const r = await res.json();
    let msg = `imported ${r.applied} caption(s), matched ${r.matched}`;
    if (r.unmatched_count) msg += `, ${r.unmatched_count} unmatched`;
    flashSaveStatus(msg);
    jobStatus("");
    await loadLibrary();
  } catch (e) {
    flashSaveStatus(`import failed: ${e.message}`);
  }
});

// ---------- generation view ---------------------------------------------------

function fmtGenDur(sec) {
  sec = +sec;
  if (sec < 60) return `0:${String(sec).padStart(2, "0")}`;
  const m = Math.floor(sec / 60), s = sec % 60;
  return s ? `${m}:${String(s).padStart(2, "0")}` : `${m}:00`;
}
$("#duration").addEventListener("input", () => {
  $("#dur-label").textContent = fmtGenDur($("#duration").value);
});
$("#temperature").addEventListener("input", () => {
  $("#temp-label").textContent = (+$("#temperature").value).toFixed(2);
});
$("#cfg-coef").addEventListener("input", () => {
  $("#cfg-label").textContent = (+$("#cfg-coef").value).toFixed(1);
});

// Prompt helper chips: frequently used phrases from library captions & tags.
// A shuffle chip re-rolls the suggestions so less common tags surface too;
// BPM tags are capped at two chips (tempo is easy to type — they just show
// the option exists).
const BPM_RE = /^\d{2,3}(\.\d)?\s*bpm$/;
let chipPool = null;           // { phrases: [[text,count]…], words: […] } sorted desc
let chipShuffled = false;

function _sample(arr, n) {
  const a = arr.slice();
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a.slice(0, n);
}

async function buildPromptChips() {
  let data;
  try { data = await (await fetch("/api/manifest")).json(); }
  catch { return; }
  const phrases = new Map();  // multi-word phrases
  const words = new Map();    // single words (fractured additions)
  for (const t of data.tracks || []) {
    const parts = [...(t.caption ? String(t.caption).split(",") : []),
                   ...(t.tags || []).map(String)];
    for (const p of parts) {
      const phrase = p.trim().toLowerCase();
      if (!phrase) continue;
      if (/\s/.test(phrase)) {
        // multi-word caption segment — phrase chip
        if (phrase.length <= 48) phrases.set(phrase, (phrases.get(phrase) || 0) + 1);
      } else if (/^[a-z0-9-]{3,}$/.test(phrase)) {
        words.set(phrase, (words.get(phrase) || 0) + 1);
      } else if (phrase.length >= 3 && phrase.length <= 48) {
        // single word with odd characters — keep it as a plain chip so
        // nothing that used to show up gets dropped
        phrases.set(phrase, (phrases.get(phrase) || 0) + 1);
      }
      // also mine single words out of multi-word captions
      for (const w of phrase.split(/\s+/)) {
        if (/^[a-z0-9-]{3,}$/.test(w)) words.set(w, (words.get(w) || 0) + 1);
      }
    }
  }
  const byCount = (m) => [...m.entries()].sort((a, b) => b[1] - a[1]);
  chipPool = { phrases: byCount(phrases), words: byCount(words) };
  renderPromptChips();
}

function renderPromptChips() {
  const box = $("#prompt-chips");
  box.innerHTML = "";
  if (!chipPool || (!chipPool.phrases.length && !chipPool.words.length)) return;

  const addChip = (text, count, isWord) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = isWord ? "chip word" : "chip";
    chip.textContent = text;
    chip.title = `Used on ${count} track(s) — click to add`;
    chip.addEventListener("click", () => {
      const inp = $("#prompt");
      const cur = inp.value.trim();
      if (cur.toLowerCase().split(",").map((s) => s.trim()).includes(text)) return;
      inp.value = cur ? `${cur.replace(/,\s*$/, "")}, ${text}` : text;
      inp.focus();
    });
    box.appendChild(chip);
  };

  // shuffle chip first — always visible, never added to the prompt
  const shuf = document.createElement("button");
  shuf.type = "button";
  shuf.className = "chip shuffle";
  shuf.textContent = "\u{1F500} shuffle";
  shuf.title = chipShuffled
    ? "Back to the most-used suggestions"
    : "Shuffle the suggestions — surfaces less common tags too";
  shuf.addEventListener("click", () => {
    chipShuffled = !chipShuffled;
    renderPromptChips();
  });
  box.appendChild(shuf);

  const allBpm = chipPool.phrases.filter(([p]) => BPM_RE.test(p));
  const rest = chipPool.phrases.filter(([p]) => !BPM_RE.test(p));
  const showP = chipShuffled ? _sample(rest, 30) : rest.slice(0, 30);
  const shown = new Set(showP.map(([p]) => p));
  const candW = chipPool.words.filter(([w]) => !shown.has(w));
  const showW = chipShuffled ? _sample(candW, 24) : candW.slice(0, 24);
  // at most two BPM chips, so tempo stays discoverable without flooding
  const showBpm = chipShuffled ? _sample(allBpm, 2) : allBpm.slice(0, 2);

  for (const [p, c] of showP) addChip(p, c, false);
  if (showP.length && (showW.length || showBpm.length)) {
    const sep = document.createElement("span");
    sep.className = "chip-sep";
    sep.textContent = "·";
    box.appendChild(sep);
  }
  for (const [p, c] of showBpm) addChip(p, c, false);
  if (showP.length && showW.length) {
    const sep = document.createElement("span");
    sep.className = "chip-sep";
    sep.textContent = "·";
    box.appendChild(sep);
  }
  for (const [w, c] of showW) addChip(w, c, true);
}

// remember the last prompt across sessions
const PROMPT_KEY = "mscbox.lastPrompt";
(function restorePrompt() {
  const saved = localStorage.getItem(PROMPT_KEY);
  if (saved) $("#prompt").value = saved;
})();
$("#prompt").addEventListener("change", () => {
  localStorage.setItem(PROMPT_KEY, $("#prompt").value);
});

let pollTimer;
let activeGenJob = null;
$("#btn-cancel-gen").addEventListener("click", async () => {
  if (!activeGenJob) return;
  $("#btn-cancel-gen").disabled = true;
  $("#gen-status").textContent = "stopping… (takes a moment to unwind the sampler)";
  try { await fetch(`/api/jobs/${activeGenJob}/cancel`, { method: "POST" }); }
  catch { /* job may have just finished */ }
});

// ---- audio-continuation chaining ("extend") ----------------------------------
let extendSource = null; // filename in the output dir to continue from

function setExtend(fileName, clipDur) {
  extendSource = fileName;
  $("#extend-label").innerHTML =
    `⤳ extending <b>${fileName}</b>` +
    (clipDur ? ` (${Math.round(clipDur)}s)` : "") +
    ` — the Duration slider now sets how many EXTRA seconds of new audio to add after it.`;
  $("#extend-banner").hidden = false;
  $("#gen-status").textContent = "";
}
function clearExtend() {
  extendSource = null;
  $("#extend-banner").hidden = true;
}

// fill the form with a history clip's saved settings (shared by ↻ and ⤳)
function applyClipSettings(h) {
  if (h.prompt) { $("#prompt").value = h.prompt; localStorage.setItem(PROMPT_KEY, h.prompt); }
  $("#engine-select").value = h.engine === "ace-step" ? "acestep" : "musicgen";
  applyEngineUI();
  if (h.steps != null && +h.steps >= 1 && +h.steps <= 50) {
    $("#ace-steps").value = Math.round(+h.steps);
    $("#steps-label").textContent = Math.round(+h.steps);
  }
  if (h.bpm != null) $("#ace-bpm").value = h.bpm; else $("#ace-bpm").value = "";
  $("#ace-key").value = h.key || "";
  $("#lyrics").value = h.lyrics || "";
  const sel = $("#adapter-select");
  if ([...sel.options].some((o) => o.value === (h.adapter || ""))) sel.value = h.adapter || "";
  if (h.seed != null) $("#seed").value = h.seed; else $("#seed").value = "";
  if (h.temperature != null) {
    $("#temperature").value = h.temperature;
    $("#temp-label").textContent = (+h.temperature).toFixed(2);
  }
  if (h.cfg_coef != null) {
    $("#cfg-coef").value = h.cfg_coef;
    $("#cfg-label").textContent = (+h.cfg_coef).toFixed(1);
  }
  if (h.duration_s) {
    $("#duration").value = Math.min(600, Math.max(5, Math.round(+h.duration_s / 5) * 5));
    $("#dur-label").textContent = fmtGenDur($("#duration").value);
  }
}
$("#btn-clear-extend").addEventListener("click", () => {
  clearExtend();
  $("#gen-status").textContent = "extend cleared — next generate starts fresh from the prompt";
});

// ---- engine selection (MusicGen vs ACE-Step 1.5) -----------------------------
const ENGINE_KEY = "mscbox-engine";
let adaptersCache = [];  // last /api/adapters payload — filtered per engine
function selectedEngine() {
  return $("#engine-select").value === "acestep" ? "acestep" : "musicgen";
}
function applyEngineUI() {
  const ace = selectedEngine() === "acestep";
  $("#acestep-only").hidden = !ace;
  // the adapter dropdown lists the selected engine's adapters (ACE-Step
  // trains its own LoRA/LoKr adapters on the Train page)
  fillAdapterSelect(adaptersCache);
  $("#temp-row").style.display = ace ? "none" : "";
  $("#lyrics-row").hidden = !ace;   // lyrics are ACE-Step-only (lyric-conditioned gen)
  $("#cfg-name").textContent = ace ? "Guidance (CFG)" : "Prompt adherence (CFG)";
  localStorage.setItem(ENGINE_KEY, selectedEngine());
}
$("#engine-select").addEventListener("change", applyEngineUI);
$("#ace-steps").addEventListener("input", () => {
  $("#steps-label").textContent = $("#ace-steps").value;
});
(function initEngineUI() {
  if (localStorage.getItem(ENGINE_KEY) === "acestep") $("#engine-select").value = "acestep";
  applyEngineUI();
})();

async function generate() {
  const btn = $("#btn-generate");
  const status = $("#gen-status");
  const audio = $("#gen-audio");
  btn.disabled = true;
  audio.hidden = true;
  status.textContent = "starting job…";
  localStorage.setItem(PROMPT_KEY, $("#prompt").value);

  try {
    const ace = selectedEngine() === "acestep";
    const res = await fetch("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt: $("#prompt").value,
        duration_s: ace ? Math.max(10, +$("#duration").value) : +$("#duration").value,
        engine: selectedEngine(),
        adapter: $("#adapter-select").value || null,
        adapter_scale: ace && $("#adapter-select").value && $("#ace-lora-scale").value !== ""
          ? +$("#ace-lora-scale").value : undefined,
        temperature: +$("#temperature").value,
        cfg_coef: +$("#cfg-coef").value,
        seed: $("#seed").value.trim() === "" ? null : +$("#seed").value,
        extend_from: ace ? undefined : (extendSource || undefined),
        steps: ace ? +$("#ace-steps").value : undefined,
        bpm: ace && $("#ace-bpm").value.trim() !== "" ? +$("#ace-bpm").value : undefined,
        key: ace && $("#ace-key").value.trim() !== "" ? $("#ace-key").value.trim() : undefined,
        lyrics: ace && $("#lyrics").value.trim() !== "" ? $("#lyrics").value : undefined,
      }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    const { job_id } = await res.json();
    activeGenJob = job_id;
    // a previous stop left this button disabled — re-arm it for the new job
    $("#btn-cancel-gen").disabled = false;
    $("#btn-cancel-gen").hidden = false;

    clearInterval(pollTimer);
    pollTimer = setInterval(async () => {
      const j = await (await fetch(`/api/jobs/${job_id}`)).json();
      if (j.status === "queued") status.textContent = (j.log || []).pop() || "loading model…";
      else if (j.status === "generating") {
        const prog = (j.log || []).pop();
        const base = j.engine === "acestep" ? "with ACE-Step"
          : j.adapter ? `with adapter “${j.adapter}”` : "base model";
        status.textContent = prog
          ? `generating ${base}… ${prog}`
          : `generating ${base}… this can take a while for long durations`;
      } else if (j.status === "done") {
        clearInterval(pollTimer);
        activeGenJob = null;
        $("#btn-cancel-gen").hidden = true;
        $("#btn-cancel-gen").disabled = false;
        clearExtend();
        status.textContent = `done in ${j.elapsed_s}s → ${j.file_name || j.wav_url}${j.seed != null ? ` · seed ${j.seed} (save it to revisit this clip)` : ""}`;
        audio.src = j.wav_url;
        audio.hidden = false;
        audio.play();
        btn.disabled = false;
        loadHistory();
      } else if (j.status === "cancelled") {
        clearInterval(pollTimer);
        activeGenJob = null;
        $("#btn-cancel-gen").hidden = true;
        $("#btn-cancel-gen").disabled = false;
        clearExtend();
        status.textContent = "stopped — nothing was written to disk";
        btn.disabled = false;
        loadHistory();
      } else {
        clearInterval(pollTimer);
        activeGenJob = null;
        $("#btn-cancel-gen").hidden = true;
        clearExtend();
        status.textContent = `error: ${j.error}`;
        btn.disabled = false;
      }
    }, 1500);
  } catch (e) {
    status.textContent = `error: ${e.message}`;
    btn.disabled = false;
  }
}

// info popovers: click the icon to toggle the explanation bubble
for (const btn of document.querySelectorAll(".info")) {
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const pop = document.getElementById(btn.dataset.pop);
    if (!pop) return;
    const wasHidden = pop.hidden;
    for (const p of document.querySelectorAll(".info-pop")) p.hidden = true;
    pop.hidden = !wasHidden;
  });
}
document.addEventListener("click", () => {
  for (const p of document.querySelectorAll(".info-pop")) p.hidden = true;
});

// save / load generation settings as a JSON file (permanent record)
function currentGenSettings() {
  return {
    prompt: $("#prompt").value,
    engine: selectedEngine(),
    adapter: $("#adapter-select").value || null,
    duration_s: +$("#duration").value,
    temperature: +$("#temperature").value,
    cfg_coef: +$("#cfg-coef").value,
    seed: $("#seed").value.trim() === "" ? null : +$("#seed").value,
    steps: selectedEngine() === "acestep" ? +$("#ace-steps").value : undefined,
    bpm: selectedEngine() === "acestep" && $("#ace-bpm").value.trim() !== "" ? +$("#ace-bpm").value : undefined,
    key: selectedEngine() === "acestep" ? ($("#ace-key").value.trim() || undefined) : undefined,
    lyrics: selectedEngine() === "acestep" ? ($("#lyrics").value.trim() || undefined) : undefined,
  };
}
function applyGenSettings(s) {
  if (typeof s.prompt === "string") { $("#prompt").value = s.prompt; localStorage.setItem(PROMPT_KEY, s.prompt); }
  if (s.engine === "acestep") $("#engine-select").value = "acestep";
  else if (s.engine === "musicgen") $("#engine-select").value = "musicgen";
  applyEngineUI();
  if (s.steps != null) { $("#ace-steps").value = s.steps; $("#steps-label").textContent = s.steps; }
  $("#ace-bpm").value = s.bpm != null ? s.bpm : "";
  $("#ace-key").value = s.key || "";
  $("#lyrics").value = s.lyrics || "";
  const sel = $("#adapter-select");
  if (s.adapter != null && [...sel.options].some((o) => o.value === s.adapter)) sel.value = s.adapter;
  if (s.duration_s) {
    $("#duration").value = Math.min(600, Math.max(5, Math.round(+s.duration_s / 5) * 5));
    $("#dur-label").textContent = fmtGenDur($("#duration").value);
  }
  if (s.temperature != null) { $("#temperature").value = s.temperature; $("#temp-label").textContent = (+s.temperature).toFixed(2); }
  if (s.cfg_coef != null) { $("#cfg-coef").value = s.cfg_coef; $("#cfg-label").textContent = (+s.cfg_coef).toFixed(1); }
  $("#seed").value = s.seed != null ? s.seed : "";
}
$("#btn-save-settings").addEventListener("click", () => {
  const blob = new Blob([JSON.stringify(currentGenSettings(), null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  const slug = $("#prompt").value.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 40).replace(/^-+|-+$/g, "");
  a.href = URL.createObjectURL(blob);
  a.download = `${slug || "gen-settings"}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
});
$("#btn-load-settings").addEventListener("click", () => $("#settings-file").click());
$("#settings-file").addEventListener("change", async (e) => {
  const f = e.target.files && e.target.files[0];
  e.target.value = "";  // allow re-loading the same file
  if (!f) return;
  try {
    applyGenSettings(JSON.parse(await f.text()));
    $("#gen-status").textContent = `loaded settings from ${f.name}`;
  } catch (err) {
    $("#gen-status").textContent = `could not load ${f.name}: ${err.message}`;
  }
});

$("#btn-generate").addEventListener("click", generate);

async function loadHistory() {
  // merge live session jobs with saved sidecar metadata (survives restarts)
  try {
    const [histRes, genRes] = await Promise.allSettled([
      fetch("/api/history"), fetch("/api/generations"),
    ]);
    const hist = histRes.status === "fulfilled"
      ? (await histRes.value.json()).history || [] : [];
    const saved = genRes.status === "fulfilled"
      ? (await genRes.value.json()).generations || [] : [];
    const byFile = new Map();
    for (const g of saved) if (g.file_name) byFile.set(g.file_name, { ...g, finished_at: g.created_at });
    for (const h of hist) {
      const key = h.file_name || h.wav_url;
      // session entries win — they carry live elapsed/job ids
      byFile.set(key, { ...(byFile.get(h.file_name) || {}), ...h, finished_at: h.finished_at });
    }
    const items = [...byFile.values()].sort((a, b) => (b.finished_at || 0) - (a.finished_at || 0));
    // prune tray entries whose clip was deleted from disk
    const onDisk = new Set(items.map((g) => g.file_name));
    const before = combineTray.length;
    combineTray = combineTray.filter((c) => onDisk.has(c.file_name));
    if (combineTray.length !== before) {
      localStorage.setItem(COMBINE_TRAY_KEY, JSON.stringify(combineTray));
      renderCombineTray();
    }
    renderHistory(items);
  } catch { /* leave as-is */ }
}

// ---- stems: split + modal viewer -----------------------------------------
let stemsWs = null;          // wavesurfer instance for the currently loaded stem
let stemsEntry = null;       // stems entry currently shown in the modal
let stemsEntryDir = "";      // on-disk folder of the current entry

async function fetchStemsList() {
  const res = await fetch("/api/stems");
  if (!res.ok) throw new Error("could not load the stems list");
  return (await res.json()).stems || [];
}

function fmtTime(s) {
  s = Math.max(0, Math.round(s || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// ---------- separation settings: global defaults + per-split dialog ----------
// Global defaults live server-side (Settings → Stem separation). The split
// dialog opens pre-filled with them; tweaking there affects only that split.
const SEP_MODEL_INFO = {
  htdemucs: "4 stems — drums, bass, other, vocals",
  htdemucs_6s: "6 stems — adds guitar and piano",
  htdemucs_ft: "4 stems, fine-tuned variant of htdemucs",
  mdx_extra_q: "2 stems — vocals / no vocals",
  "fission-large": "Stem Fission Large — SOTA quality (~7 GB VRAM)",
  "fission-small": "Stem Fission Small — ~40× faster (~4 GB VRAM)",
  "fission-dereverb": "Stem Fission Dereverb — dry vocal + reverb",
};

let sepDefaults = null;   // cached {model, quality, overlap} from /api/settings
async function getSepDefaults() {
  if (sepDefaults) return sepDefaults;
  try {
    const s = await (await fetch("/api/settings")).json();
    sepDefaults = {
      model: s.sep_model || "htdemucs",
      quality: s.sep_quality || "high",
      overlap: typeof s.sep_overlap === "number" ? s.sep_overlap : 0.5,
    };
  } catch {
    sepDefaults = { model: "htdemucs", quality: "high", overlap: 0.5 };
  }
  return sepDefaults;
}

// Stem Fission models take a quality setting and derive their own overlap;
// demucs models take the overlap slider and ignore quality. Show only the
// relevant control for the selected model.
function toggleSepRows(modelSel, qualityRow, overlapRow) {
  const fission = (modelSel.value || "").startsWith("fission-");
  qualityRow.hidden = !fission;
  overlapRow.hidden = fission;
}

let sepCtx = null;   // { source, onDone } while the dialog is open
async function openSepModal(source, label, onDone, title) {
  const d = await getSepDefaults();
  sepCtx = { source, onDone };
  $("#sep-modal-title").textContent = title || "✂ Split into stems";
  $("#sep-modal-sub").textContent = label || "";
  $("#sep-model").value = d.model;
  $("#sep-quality").value = d.quality;
  $("#sep-overlap").value = d.overlap;
  $("#sep-overlap-label").textContent = Number(d.overlap).toFixed(2);
  toggleSepRows($("#sep-model"), $("#sep-quality-row"), $("#sep-overlap-row"));
  $("#sep-msg").textContent = "";
  $("#sep-modal").hidden = false;
}

function closeSepModal() {
  $("#sep-modal").hidden = true;
  sepCtx = null;
}

$("#sep-model").addEventListener("change", () =>
  toggleSepRows($("#sep-model"), $("#sep-quality-row"), $("#sep-overlap-row")));
$("#sep-overlap").addEventListener("input", (e) => {
  $("#sep-overlap-label").textContent = parseFloat(e.target.value).toFixed(2);
});
$("#sep-modal-close").addEventListener("click", closeSepModal);
$("#sep-cancel").addEventListener("click", closeSepModal);
$("#sep-modal").addEventListener("click", (e) => {
  if (e.target.id === "sep-modal") closeSepModal();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#sep-modal").hidden) closeSepModal();
});
$("#sep-go").addEventListener("click", async () => {
  if (!sepCtx) return;
  const { source, onDone } = sepCtx;
  const settings = {
    model: $("#sep-model").value || "htdemucs",
    overlap: parseFloat($("#sep-overlap").value),
    quality: $("#sep-quality").value || "high",
  };
  closeSepModal();
  await onDone(source, settings);
});

function stemsMsg(text) { $("#stems-msg").textContent = text || ""; }

function destroyStemsPlayer() {
  if (stemsWs) { try { stemsWs.destroy(); } catch { /* already gone */ } stemsWs = null; }
  const box = $("#stems-waveform");
  if (box) box.innerHTML = "";
  const p = $("#stems-play");
  if (p) p.textContent = "▶";
  const t = $("#stems-time");
  if (t) t.textContent = "0:00 / 0:00";
  spectroToken++;
  const sc = $("#stems-spectro");
  if (sc) sc.hidden = true;
}

// ---------- spectrogram (canvas, log-frequency) ------------------------------
// A static log-frequency spectrogram of the selected stem, drawn below the
// waveform. Pure canvas + a small radix-2 FFT — no extra dependencies.
let spectroAudioCtx = null;
const spectroCache = new Map();   // stem url -> computed spectrogram
let spectroToken = 0;             // guards against stale async draws

function fftInPlace(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      let t = re[i]; re[i] = re[j]; re[j] = t;
      t = im[i]; im[i] = im[j]; im[j] = t;
    }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = (-2 * Math.PI) / len;
    const wRe = Math.cos(ang), wIm = Math.sin(ang);
    const half = len >> 1;
    for (let i = 0; i < n; i += len) {
      let cRe = 1, cIm = 0;
      for (let j = 0; j < half; j++) {
        const a = i + j, b = a + half;
        const tRe = cRe * re[b] - cIm * im[b];
        const tIm = cRe * im[b] + cIm * re[b];
        re[b] = re[a] - tRe; im[b] = im[a] - tIm;
        re[a] += tRe; im[a] += tIm;
        const nRe = cRe * wRe - cIm * wIm;
        cIm = cRe * wIm + cIm * wRe;
        cRe = nRe;
      }
    }
  }
}

function computeSpectrogram(audio) {
  const N = 2048;
  const ch0 = audio.getChannelData(0);
  const ch1 = audio.numberOfChannels > 1 ? audio.getChannelData(1) : null;
  const len = ch0.length;
  const cols = Math.max(64, Math.min(800, Math.floor(len / 640)));
  const hop = Math.max(256, Math.floor(len / cols));
  const ROWS = 72;
  const fMin = 40;
  const fMax = Math.min(16000, audio.sampleRate / 2);
  const binHz = audio.sampleRate / N;
  const edges = [];
  for (let r = 0; r <= ROWS; r++) edges.push(fMin * Math.pow(fMax / fMin, r / ROWS));
  const data = new Float32Array(cols * ROWS);
  const win = new Float32Array(N);
  for (let i = 0; i < N; i++) win[i] = 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / (N - 1));
  const re = new Float32Array(N), im = new Float32Array(N);
  let gMin = Infinity, gMax = -Infinity;
  for (let c = 0; c < cols; c++) {
    const off = c * hop;
    for (let i = 0; i < N; i++) {
      const idx = off + i;
      const s = idx < len ? (ch1 ? (ch0[idx] + ch1[idx]) * 0.5 : ch0[idx]) : 0;
      re[i] = s * win[i];
      im[i] = 0;
    }
    fftInPlace(re, im);
    for (let r = 0; r < ROWS; r++) {
      const lo = Math.max(1, Math.round(edges[r] / binHz));
      const hi = Math.max(lo + 1, Math.min(N >> 1, Math.round(edges[r + 1] / binHz)));
      let m = 0;
      for (let b = lo; b < hi; b++) {
        const mag = Math.hypot(re[b], im[b]);
        if (mag > m) m = mag;
      }
      const db = 20 * Math.log10(m + 1e-9);
      data[c * ROWS + r] = db;
      if (db < gMin) gMin = db;
      if (db > gMax) gMax = db;
    }
  }
  return { cols, rows: ROWS, data, min: gMin, max: gMax };
}

function spectroColor(v) {
  // dark → teal → pale (the mscbox palette)
  v = Math.max(0, Math.min(1, v));
  let r, g, b;
  if (v < 0.6) {
    const t = v / 0.6;
    r = Math.round(11 + t * (0 - 11));
    g = Math.round(14 + t * (148 - 14));
    b = Math.round(18 + t * (170 - 18));
  } else {
    const t = (v - 0.6) / 0.4;
    r = Math.round(0 + t * 232);
    g = Math.round(148 + t * (244 - 148));
    b = Math.round(170 + t * (246 - 170));
  }
  return `rgb(${r},${g},${b})`;
}

function renderSpectroCanvas(canvas, spec) {
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  ctx.fillStyle = "#0b0e12";
  ctx.fillRect(0, 0, W, H);
  const span = Math.max(1e-6, spec.max - spec.min);
  const colW = W / spec.cols;
  const rowH = H / spec.rows;
  for (let c = 0; c < spec.cols; c++) {
    for (let r = 0; r < spec.rows; r++) {
      const v = (spec.data[c * spec.rows + r] - spec.min) / span;
      ctx.fillStyle = spectroColor(v);
      ctx.fillRect(c * colW, H - (r + 1) * rowH, Math.ceil(colW), Math.ceil(rowH));
    }
  }
}

async function drawSpectrogram(url) {
  const canvas = $("#stems-spectro");
  if (!canvas) return;
  const token = ++spectroToken;
  canvas.hidden = false;
  try {
    if (!spectroAudioCtx) {
      spectroAudioCtx = new (window.AudioContext || window.webkitAudioContext)();
    }
    let spec = spectroCache.get(url);
    if (!spec) {
      const res = await fetch(url);
      const arr = await res.arrayBuffer();
      const audio = await spectroAudioCtx.decodeAudioData(arr);
      spec = computeSpectrogram(audio);
      spectroCache.set(url, spec);
    }
    if (token !== spectroToken) return;   // user moved on to another stem
    renderSpectroCanvas(canvas, spec);
  } catch {
    if (token === spectroToken) canvas.hidden = true;
  }
}

function loadStemIntoPlayer(stem, autoplay) {
  destroyStemsPlayer();
  // canvas can't resolve CSS variables — colours must be literals
  stemsWs = WaveSurfer.create({
    container: $("#stems-waveform"),
    url: stem.url,
    height: 72,
    waveColor: "#5a6b7d",
    progressColor: "#0094aa",
    cursorColor: "#e8eef4",
    cursorWidth: 1,
    barWidth: 2, barGap: 1, barRadius: 2,
    interact: true,            // click/drag the waveform to scrub
  });
  stemsWs.on("ready", (dur) => {
    $("#stems-time").textContent = `0:00 / ${fmtTime(dur)}`;
    if (autoplay) stemsWs.play().catch(() => {});
  });
  stemsWs.on("timeupdate", (t) => {
    $("#stems-time").textContent = `${fmtTime(t)} / ${fmtTime(stemsWs.getDuration())}`;
  });
  stemsWs.on("play", () => { $("#stems-play").textContent = "⏸"; });
  stemsWs.on("pause", () => { $("#stems-play").textContent = "▶"; });
  stemsWs.on("finish", () => { $("#stems-play").textContent = "▶"; });
  drawSpectrogram(stem.url);
}

function renderStemsModal(entry) {
  stemsEntry = entry;
  stemsEntryDir = entry.path || "";
  const base = String(entry.source || entry.name).split(/[\\/]/).pop()
    .replace(/\.wav$/i, "");
  $("#stems-modal-title").textContent = `Stems — ${base.slice(0, 46)}`;
  $("#stems-modal-sub").textContent =
    `separated with ${entry.model} · ${entry.stems.length} stems · data/stems/${entry.name}/`;
  stemsMsg("");
  destroyStemsPlayer();
  const body = $("#stems-modal-body");
  body.innerHTML = "";
  const rows = [];
  for (const s of entry.stems) {
    const row = document.createElement("div");
    row.className = "stem-row";
    const pick = document.createElement("button");
    pick.className = "icon-btn";
    pick.textContent = "▶";
    pick.title = `Load & play ${s.name}`;
    pick.addEventListener("click", (e) => { e.stopPropagation(); selectStem(row); });
    const name = document.createElement("span");
    name.className = "stem-name";
    name.textContent = s.name;
    const dl = document.createElement("a");
    dl.className = "icon-btn stem-dl";
    dl.textContent = "⤓";
    dl.href = s.url;
    dl.download = `${entry.name}_${s.name}.wav`;
    dl.title = "Download this stem";
    row.append(pick, name, dl);
    row.addEventListener("click", (e) => {
      if (e.target.closest(".stem-dl")) return;   // let the download link work
      selectStem(row);
    });
    body.appendChild(row);
    rows.push(row);
  }
  function selectStem(row) {
    for (const r of rows) r.classList.remove("active");
    row.classList.add("active");
    loadStemIntoPlayer(entry.stems[rows.indexOf(row)], true);
  }
  if (rows.length) {
    rows[0].classList.add("active");
    loadStemIntoPlayer(entry.stems[0], false);   // preload the first stem
  }
  $("#stems-modal").hidden = false;
}

function closeStemsModal() {
  destroyStemsPlayer();
  $("#stems-modal").hidden = true;
}

$("#stems-modal-close").addEventListener("click", closeStemsModal);
$("#stems-modal").addEventListener("click", (e) => {
  if (e.target.id === "stems-modal") closeStemsModal();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#stems-modal").hidden) closeStemsModal();
});
$("#stems-modal-open").addEventListener("click", async () => {
  if (!stemsEntryDir) return;
  try {
    const res = await fetch("/api/reveal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: stemsEntryDir }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    stemsMsg("opened in your file manager (on the mscbox host)");
  } catch (e) {
    stemsMsg(`could not open folder: ${e.message} — on remote setups this opens on the mscbox host`);
  }
});
$("#stems-play").addEventListener("click", () => {
  if (stemsWs) stemsWs.playPause();
});
$("#stems-modal-copy").addEventListener("click", () => {
  if (!stemsEntryDir) return;
  navigator.clipboard.writeText(stemsEntryDir)
    .then(() => stemsMsg("folder path copied to clipboard"))
    .catch(() => stemsMsg(`folder: ${stemsEntryDir}`));
});
$("#stems-modal-resplit").addEventListener("click", async () => {
  if (!stemsEntry) return;
  const entry = stemsEntry;
  await openSepModal(entry.source || entry.name + ".wav",
    `Re-split “${entry.name}” — overwrites the existing stems`,
    async (source, settings) => {
      stemsMsg("re-splitting…");
      try {
        await runStemSplitJob(source, settings);
        const fresh = (await fetchStemsList()).find((e) => e.name === entry.name);
        if (fresh) renderStemsModal(fresh);
        refreshStemIcons();
        if (currentTab === "stems") loadStemsTab();
        stemsMsg("✓ re-split done");
      } catch (e) {
        stemsMsg(`re-split failed: ${e.message}`);
      }
    }, "↻ Re-split");
});
$("#stems-modal-delete").addEventListener("click", async () => {
  if (!stemsEntry) return;
  if (!confirm(`Delete the stems for “${stemsEntry.name}”?\nThe wav files in data/stems/${stemsEntry.name}/ will be removed.`)) return;
  try {
    const res = await fetch(`/api/stems/${encodeURIComponent(stemsEntry.name)}`, { method: "DELETE" });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    $("#gen-status").textContent = `deleted stems: ${stemsEntry.name}`;
  } catch (e) {
    stemsMsg(`delete failed: ${e.message}`);
  }
  closeStemsModal();
  refreshStemIcons();
});

// ---------- stems tab: every split on disk, filter by stem type, ----------
// ---------- pick training material for the (future) stem-training flow -----
let stemsTabFilter = "";    // "" = show all splits
let stemsTabData = [];      // last fetchStemsList() result

async function loadStemsTab() {
  const list = $("#stems-tab-list");
  try {
    stemsTabData = await fetchStemsList();
  } catch (e) {
    list.innerHTML = `<p class="muted">could not load the stems list: ${e.message}</p>`;
    return;
  }
  renderStemsTab();
}

function updateStemsStats() {
  const totalStems = stemsTabData.reduce((n, e) => n + e.stems.length, 0);
  const selected = stemsTabData.reduce((n, e) => n + (e.training || []).length, 0);
  $("#stems-tab-stats").textContent =
    `${stemsTabData.length} split${stemsTabData.length === 1 ? "" : "s"} · ` +
    `${totalStems} stem${totalStems === 1 ? "" : "s"} · ${selected} marked for training`;
  $("#stems-select-info").textContent =
    "click a stem chip to mark/unmark it as training material";
}

function renderStemsTab() {
  const list = $("#stems-tab-list");
  list.innerHTML = "";
  updateStemsStats();
  if (!stemsTabData.length) {
    list.innerHTML = `<p class="muted">No stem splits yet — use the ✂ button on a library track or a generation.</p>`;
    return;
  }
  const visible = stemsTabData.filter((e) =>
    !stemsTabFilter || e.stems.some((s) => s.name === stemsTabFilter));
  if (!visible.length) {
    list.innerHTML = `<p class="muted">No splits contain a “${stemsTabFilter}” stem.</p>`;
    return;
  }
  for (const entry of visible) list.appendChild(stemSplitRow(entry));
}

function stemSplitRow(entry) {
  const row = document.createElement("div");
  row.className = "stem-split-row";
  const training = new Set(entry.training || []);

  const info = document.createElement("div");
  info.className = "stem-split-info";
  const title = document.createElement("div");
  title.className = "stem-split-title";
  title.textContent = String(entry.source || entry.name).split(/[\\/]/).pop()
    .replace(/\.wav$/i, "").slice(0, 60);
  title.title = entry.source || entry.name;
  const meta = document.createElement("div");
  meta.className = "muted small";
  const when = entry.created_at
    ? new Date(entry.created_at * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" })
    : "";
  meta.textContent = [entry.model, when, `${entry.stems.length} stems`].filter(Boolean).join(" · ");
  info.append(title, meta);
  row.appendChild(info);

  const chips = document.createElement("div");
  chips.className = "stem-split-chips";
  for (const s of entry.stems) {
    const chip = document.createElement("span");
    chip.className = "chip stem-chip" + (training.has(s.name) ? " selected" : "");
    // clicking a stem chip toggles its training selection directly — no
    // filter-then-tick dance; 🎚 still opens the player
    const lbl = document.createElement("span");
    lbl.textContent = s.name;
    lbl.title = training.has(s.name)
      ? "Click to unmark this stem as training material"
      : `Click to mark this ${s.name} stem as training material`;
    // read entry.training live at click time — the `training` set above is
    // a render-time snapshot, so a second click would otherwise re-send
    // "mark" instead of toggling off
    lbl.addEventListener("click", () =>
      toggleStemTraining(entry, s.name, !(entry.training || []).includes(s.name), chip));
    chip.appendChild(lbl);
    chips.appendChild(chip);
  }
  row.appendChild(chips);

  const acts = document.createElement("div");
  acts.className = "stem-split-acts";
  const mk = (txt, tip, fn, cls) => {
    const b = document.createElement("button");
    b.className = "icon-btn" + (cls ? " " + cls : "");
    b.textContent = txt;
    b.title = tip;
    b.addEventListener("click", fn);
    return b;
  };
  acts.appendChild(mk("🎚", "Open the stems player", () => renderStemsModal(entry)));
  acts.appendChild(mk("↻", "Re-split — opens the split dialog with your defaults", () => resplitStemEntry(entry)));
  acts.appendChild(mk("📂", "Open the stems folder on the machine running mscbox", () => revealStemsPath(entry.path)));
  acts.appendChild(mk("🗑", "Delete these stems from disk (the source audio stays)", () => deleteStemEntry(entry), "danger"));
  row.appendChild(acts);
  return row;
}

async function toggleStemTraining(entry, stem, include, chip) {
  try {
    const res = await fetch(`/api/stems/${encodeURIComponent(entry.name)}/training`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stem, include }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    entry.training = (await res.json()).training || [];
    if (chip) setChipTraining(chip, stem, include);
    updateStemsStats();
  } catch (e) {
    if (chip) setChipTraining(chip, stem, !include);   // revert
    $("#stems-select-info").textContent = `could not update: ${e.message}`;
  }
}

function setChipTraining(chip, stem, selected) {
  chip.classList.toggle("selected", selected);
  const lbl = chip.querySelector("span");
  if (lbl) {
    lbl.title = selected
      ? "Click to unmark this stem as training material"
      : `Click to mark this ${stem} stem as training material`;
  }
}

async function resplitStemEntry(entry) {
  await openSepModal(entry.source || entry.name + ".wav",
    `Re-split “${entry.name}” — overwrites the existing stems`,
    async (source, settings) => {
      $("#stems-tab-stats").textContent = "re-splitting…";
      try {
        await runStemSplitJob(source, settings, (m) => { $("#stems-tab-stats").textContent = m; });
        await loadStemsTab();
        refreshStemIcons();
      } catch (e) {
        $("#stems-tab-stats").textContent = `re-split failed: ${e.message}`;
      }
    }, "↻ Re-split");
}

async function revealStemsPath(p) {
  try {
    const res = await fetch("/api/reveal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: p }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
  } catch (e) {
    $("#stems-tab-stats").textContent =
      `could not open folder: ${e.message} — on remote setups this opens on the mscbox host`;
  }
}

async function deleteStemEntry(entry) {
  if (!confirm(`Delete the stems for “${entry.name}”?\n` +
    `The wav files in data/stems/${entry.name}/ will be removed. The source audio is kept.`)) return;
  try {
    const res = await fetch(`/api/stems/${encodeURIComponent(entry.name)}`, { method: "DELETE" });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    stemsTabData = stemsTabData.filter((e) => e.name !== entry.name);
    renderStemsTab();
    refreshStemIcons();
  } catch (e) {
    $("#stems-tab-stats").textContent = `delete failed: ${e.message}`;
  }
}

// stem-type filter chips
for (const b of document.querySelectorAll("#stem-type-filter button")) {
  b.addEventListener("click", () => {
    for (const x of document.querySelectorAll("#stem-type-filter button")) {
      x.classList.toggle("active", x === b);
    }
    stemsTabFilter = b.dataset.type || "";
    renderStemsTab();
  });
}

$("#btn-stems-select-all").addEventListener("click", async () => {
  if (!stemsTabFilter) {
    $("#stems-select-info").textContent = "pick a stem type first, then select all";
    return;
  }
  const visible = stemsTabData.filter((e) => e.stems.some((s) => s.name === stemsTabFilter));
  for (const entry of visible) {
    try {
      await fetch(`/api/stems/${encodeURIComponent(entry.name)}/training`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ stem: stemsTabFilter, include: true }),
      });
      const tr = entry.training || [];
      if (!tr.includes(stemsTabFilter)) entry.training = [...tr, stemsTabFilter];
    } catch { /* keep going; stats reflect reality below */ }
  }
  renderStemsTab();
});

$("#btn-stems-clear-selection").addEventListener("click", async () => {
  for (const entry of stemsTabData) {
    for (const stem of [...(entry.training || [])]) {
      try {
        await fetch(`/api/stems/${encodeURIComponent(entry.name)}/training`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ stem, include: false }),
        });
      } catch { /* best effort */ }
    }
    entry.training = [];
  }
  renderStemsTab();
});

// update the ✂/🎚 icon on every stem button (history + library rows) based
// on which clips already have stems on disk
async function refreshStemIcons() {
  let names = new Set();
  try { names = new Set((await fetchStemsList()).map((e) => e.name)); }
  catch { return; }
  for (const b of document.querySelectorAll(".stem-btn")) {
    const stemName = (b.dataset.file || "").split(/[\\/]/).pop().replace(/\.wav$/i, "");
    const has = stemName && names.has(stemName);
    b.textContent = has ? "🎚" : "✂";
    b.title = has
      ? "Stems ready — open the stems player"
      : "Split into stems & open the stems player (vocals / drums / bass / other)";
  }
}

// run a stem-split job and poll it; mirrors the last log line through `say`
// (defaults to the generate page's status line)
function runStemSplitJob(source, settings, say) {
  const setMsg = say || ((m) => { $("#gen-status").textContent = m; });
  return fetch("/api/stems", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      source, model: settings.model, overlap: settings.overlap,
      quality: settings.model.startsWith("fission-") ? (settings.quality || "high") : null,
    }),
  }).then(async (res) => {
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    const { job_id } = await res.json();
    return new Promise((resolve, reject) => {
      const timer = setInterval(async () => {
        let j;
        try { j = await (await fetch(`/api/jobs/${job_id}`)).json(); }
        catch { return; }
        if (j.status === "done") { clearInterval(timer); resolve(); }
        else if (j.status === "error") {
          clearInterval(timer); reject(new Error(j.error));
        } else {
          const last = (j.log || []).pop();
          if (last) setMsg(`splitting… ${last}`);
        }
      }, 1500);
    });
  });
}

// ---------- combine tray ----------------------------------------------------
// Clips added here are stitched into one wav, in order, with an equal-power
// crossfade at each seam. The tray persists across refreshes (localStorage).
const COMBINE_TRAY_KEY = "mscbox-combine-tray";
let combineTray = [];
try { combineTray = JSON.parse(localStorage.getItem(COMBINE_TRAY_KEY) || "[]"); }
catch { combineTray = []; }

function saveCombineTray() {
  localStorage.setItem(COMBINE_TRAY_KEY, JSON.stringify(combineTray));
  renderCombineTray();
}

function renderCombineTray() {
  const tray = $("#combine-tray");
  tray.hidden = combineTray.length === 0;
  const box = $("#combine-items");
  box.innerHTML = "";
  combineTray.forEach((c, i) => {
    const chip = document.createElement("span");
    chip.className = "chip tray-chip";
    chip.title = c.file_name;
    const lbl = document.createElement("span");
    lbl.textContent = `${i + 1}. ${c.label}`;
    chip.appendChild(lbl);
    const mk = (txt, title, fn) => {
      const b = document.createElement("button");
      b.className = "icon-btn";
      b.textContent = txt;
      b.title = title;
      b.addEventListener("click", (e) => { e.stopPropagation(); fn(); });
      return b;
    };
    const earlier = mk("◀", "Move earlier", () => moveTrayItem(i, -1));
    if (i === 0) { earlier.disabled = true; earlier.title = "Already first in the tray"; }
    chip.appendChild(earlier);
    const later = mk("▶", "Move later", () => moveTrayItem(i, 1));
    if (i === combineTray.length - 1) { later.disabled = true; later.title = "Already last in the tray"; }
    chip.appendChild(later);
    chip.appendChild(mk("✕", "Remove from tray", () => removeTrayItem(i)));
    box.appendChild(chip);
  });
  markTrayButtons();
}

function markTrayButtons() {
  const inTray = new Set(combineTray.map((c) => c.file_name));
  for (const b of document.querySelectorAll("#history-body .tray-add")) {
    b.style.color = inTray.has(b.dataset.file) ? "var(--accent)" : "";
  }
}

function moveTrayItem(i, d) {
  const j = i + d;
  if (j < 0 || j >= combineTray.length) return;
  [combineTray[i], combineTray[j]] = [combineTray[j], combineTray[i]];
  saveCombineTray();
}

function removeTrayItem(i) {
  combineTray.splice(i, 1);
  saveCombineTray();
}

function toggleTrayClip(h) {
  const i = combineTray.findIndex((c) => c.file_name === h.file_name);
  if (i >= 0) { combineTray.splice(i, 1); saveCombineTray(); return; }
  combineTray.push({
    file_name: h.file_name,
    label: (h.prompt || h.file_name || "clip").replace(/\.wav$/i, "").slice(0, 40),
  });
  saveCombineTray();
  $("#gen-status").textContent =
    `added to combine tray (${combineTray.length}) — 🧩 again on a clip removes it`;
}

$("#btn-combine-clear").addEventListener("click", () => {
  combineTray = [];
  saveCombineTray();
});

$("#btn-combine").addEventListener("click", async () => {
  const status = $("#gen-status");
  if (combineTray.length < 2) {
    status.textContent = "add at least two clips to the combine tray first";
    return;
  }
  const xf = Math.max(0, Math.min(1000, parseInt($("#combine-xfade").value, 10) || 0));
  status.textContent = `combining ${combineTray.length} clips…`;
  try {
    const res = await fetch("/api/combine", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        sources: combineTray.map((c) => c.file_name),
        crossfade_ms: xf,
      }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    const { job_id } = await res.json();
    await new Promise((resolve, reject) => {
      const timer = setInterval(async () => {
        let j;
        try { j = await (await fetch(`/api/jobs/${job_id}`)).json(); }
        catch { return; }
        if (j.status === "done") { clearInterval(timer); resolve(j); }
        else if (j.status === "error") {
          clearInterval(timer); reject(new Error(j.error));
        } else {
          const last = (j.log || []).pop();
          if (last) status.textContent = `combining… ${last}`;
        }
      }, 1200);
    });
    status.textContent = "✓ combined — see it in Recent generations";
    combineTray = [];
    saveCombineTray();
    loadHistory();
  } catch (e) {
    status.textContent = `combine failed: ${e.message}`;
  }
});

// ✂ on a generation: open the stems player if already split, otherwise open
// the split-settings dialog and split (job with live progress) on confirm
async function splitStems(h) {
  const status = $("#gen-status");
  const stemName = (h.file_name || "").replace(/\.wav$/i, "");
  try {
    const entry = (await fetchStemsList()).find((e) => e.name === stemName);
    if (entry) { renderStemsModal(entry); return; }
    await openSepModal(h.file_name, `Split “${(h.prompt || h.file_name || "clip").slice(0, 50)}” into stems`,
      async (source, settings) => {
        status.textContent = `splitting “${(h.prompt || h.file_name || "clip").slice(0, 50)}” into stems…`;
        try {
          await runStemSplitJob(source, settings, status);
          const fresh = (await fetchStemsList()).find((e) => e.name === stemName);
          refreshStemIcons();
          if (currentTab === "stems") loadStemsTab();
          if (fresh) {
            status.textContent =
              `✓ stems saved: ${fresh.stems.map((s) => s.name).join(", ")} — data/stems/${stemName}/`;
            renderStemsModal(fresh);
          } else {
            status.textContent = "✓ stems saved — but they didn't appear in the list";
          }
        } catch (e) {
          status.textContent = `stem split failed: ${e.message}`;
        }
      });
  } catch (e) {
    status.textContent = `stem split failed: ${e.message}`;
  }
}

function renderHistory(items) {
  const body = $("#history-body");
  body.innerHTML = "";
  if (!items.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 5; td.className = "muted";
    td.textContent = "No generations found — the list reads from your output folder.";
    tr.appendChild(td); body.appendChild(tr);
    return;
  }
  for (const h of items) {
    const tr = document.createElement("tr");
    const tdPlay = document.createElement("td");
    tdPlay.className = "col-act";
    const play = document.createElement("button");
    play.className = "icon-btn";
    play.textContent = "▶";
    play.title = "Play";
    play.addEventListener("click", () => {
      const audio = $("#gen-audio");
      audio.src = h.wav_url;
      audio.hidden = false;
      audio.play();
      $("#gen-status").textContent = `playing: ${(h.prompt || h.file_name || "clip").slice(0, 60)}`;
    });
    tdPlay.appendChild(play);
    if (h.engine !== "ace-step") {
      const ext = document.createElement("button");
      ext.className = "icon-btn";
      ext.textContent = "⤳";
      ext.title = "Extend — load this clip's settings and continue it with new audio (duration slider adds EXTRA seconds)";
      if (extendSource === h.file_name) ext.style.color = "var(--accent)";
      ext.addEventListener("click", () => {
        applyClipSettings(h);          // pre-fill prompt/adapter/seed/sampling from the clip
        setExtend(h.file_name, h.duration_s);
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
      tdPlay.appendChild(ext);
    }
    if (h.seed != null) {
      const reuse = document.createElement("button");
      reuse.className = "icon-btn";
      reuse.textContent = "↻";
      reuse.title = `Reuse prompt, adapter, duration and seed (${h.seed}) — e.g. to extend this clip`;
      reuse.addEventListener("click", () => {
        applyClipSettings(h);
        $("#gen-status").textContent = `reused settings from “${(h.prompt || h.file_name || "").slice(0, 40)}” — adjust and generate to explore from here`;
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
      tdPlay.appendChild(reuse);
    }
    const stemBtn = document.createElement("button");
    stemBtn.className = "icon-btn stem-btn";
    stemBtn.dataset.file = h.file_name || "";
    stemBtn.textContent = "✂";
    stemBtn.title = "Split into stems & open the stems player (vocals / drums / bass / other)";
    stemBtn.addEventListener("click", () => splitStems(h));
    tdPlay.appendChild(stemBtn);

    // 🧩 add/remove this clip in the combine tray (stitched with crossfades)
    const trayBtn = document.createElement("button");
    trayBtn.className = "icon-btn tray-add";
    trayBtn.dataset.file = h.file_name || "";
    trayBtn.textContent = "🧩";
    trayBtn.title = "Add to the combine tray — stitch clips together into one wav (click again to remove)";
    trayBtn.addEventListener("click", () => toggleTrayClip(h));
    tdPlay.appendChild(trayBtn);

    const tdPrompt = document.createElement("td");
    tdPrompt.className = "title";
    // older renders on disk have no prompt metadata — show the filename instead
    tdPrompt.textContent = h.prompt || (h.file_name ? h.file_name.replace(/\.wav$/i, "") : "(clip)");

    const tdAdapter = document.createElement("td");
    tdAdapter.className = "muted";
    tdAdapter.textContent = h.engine === "ace-step" ? "ACE-Step"
      : h.adapter || "base model";
    if (h.engine === "ace-step" && h.adapter) {
      // surface the LoRA/LoKr adapter used — base-model gens stay clean so
      // the difference is visible at a glance
      const adLine = document.createElement("div");
      adLine.className = "seed-line";
      adLine.textContent = `adapter: ${h.adapter}`;
      tdAdapter.appendChild(adLine);
    }
    if (h.seed != null) {
      const seedLine = document.createElement("div");
      seedLine.className = "seed-line";
      seedLine.textContent = h.extends
        ? `seed ${h.seed} · extends ${h.extends.replace(/\.wav$/i, "")}`
        : `seed ${h.seed}`;
      tdAdapter.appendChild(seedLine);
    }

    const tdDur = document.createElement("td");
    tdDur.className = "col-dur";
    tdDur.textContent = `${h.duration_s ?? "?"}s`;

    const tdDel = document.createElement("td");
    const del = document.createElement("button");
    del.className = "icon-btn danger";
    del.textContent = "✕";
    del.title = "Delete this clip and its metadata from disk";
    del.addEventListener("click", async () => {
      if (!confirm(`Delete “${(h.prompt || h.file_name || "this clip").slice(0, 70)}”?\nThe wav file and its metadata will be removed from disk.\n\nNote: any stems split from this clip are NOT deleted — they stay in data/stems/<name>/ (delete them from the stems player).`)) return;
      try {
        const res = await fetch(`/api/generations/${encodeURIComponent(h.file_name)}`, { method: "DELETE" });
        if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
        $("#gen-status").textContent = `deleted ${h.file_name}`;
      } catch (e) {
        $("#gen-status").textContent = `delete failed: ${e.message}`;
      }
      loadHistory();   // refresh from disk — deleted entries drop out
    });
    tdDel.appendChild(del);

    tr.append(tdPlay, tdPrompt, tdAdapter, tdDur, tdDel);
    body.appendChild(tr);
  }
  refreshStemIcons();   // ✂ vs 🎚 depending on whether stems already exist
  markTrayButtons();    // accent 🧩 on clips already in the combine tray
}

// ---------- training + adapter library ------------------------------------------

async function loadStatus() {
  try {
    const res = await fetch("/api/status");
    const s = await res.json();
    const parts = [`${s.tracks} tracks (${s.included} included, ${s.removed} removed)`];
    if (s.clips) parts.push(`${s.clips.clip_count} clips`);
    else parts.push("no clips prepared yet");
    parts.push(`${s.tokens_cached} tokens cached`);
    const vEl = $("#app-version");
    if (vEl && s.version) vEl.textContent = `v${s.version}`;
    const el = $("#dataset-status");
    el.textContent = parts.join(" · ");
    const cEl = $("#train-ace-count");
    if (cEl) updateAceCountLine(s);
    el.classList.toggle("warn", s.prepare_stale && s.clips !== null || (!s.clips && s.included > 0));
    if (el.classList.contains("warn")) {
      el.textContent += " — dataset is stale, re-run “Prepare & tokenize”";
    }
    return s;
  } catch { return null; }
}

// Stem-training summary on the Train tab: how much marked stem material
// will join the dataset on the next Prepare & tokenize.
async function updateStemTrainStatus() {
  const el = $("#stem-train-status");
  if (!el) return;
  try {
    const [sd, st] = await Promise.all([
      (await fetch("/api/stems")).json(),
      (await fetch("/api/status")).json(),
    ]);
    const splits = (sd.stems || []).filter((s) => (s.training || []).length);
    const marked = splits.reduce((n, s) => n + s.training.length, 0);
    if (marked) {
      const stale = st.stem_dataset_stale || !st.stem_clips;
      el.innerHTML =
        `🎛 <b>${marked}</b> stem${marked === 1 ? "" : "s"} marked across ` +
        `${splits.length} split${splits.length === 1 ? "" : "s"} — train a dedicated ` +
        `stem adapter with <b>Dataset: Marked stems</b>` +
        (stale
          ? ` — <b>run Prepare &amp; tokenize first</b>`
          : ` (${st.stem_clips} clips prepared)`);
    } else {
      el.innerHTML =
        `No stems marked for training — pick some on the <a href="#/stems">Stems tab</a> ` +
        `to train a dedicated stem adapter (optional)`;
    }
  } catch { el.textContent = ""; }
}

let prepTimer;
function watchPrepareJob(jobId) {
  const btn = $("#btn-prepare");
  const logEl = $("#prep-log");
  btn.disabled = true;
  logEl.hidden = false;
  clearInterval(prepTimer);
  prepTimer = setInterval(async () => {
    let j;
    try { j = await (await fetch(`/api/jobs/${jobId}`)).json(); }
    catch { return; }
    logEl.textContent = (j.log || []).join("\n");
    logEl.scrollTop = logEl.scrollHeight;
    if (j.status === "done") {
      clearInterval(prepTimer);
      const m = j.metadata || {};
      $("#dataset-status").textContent =
        `✓ ${m.clip_count} clips prepared${m.stem_clip_count ? ` (incl. ${m.stem_clip_count} stem clips)` : ""} · ${m.tokens_cached ?? m.cached ?? "?"} tokens cached`;
      btn.disabled = false;
      updateStemTrainStatus();
    } else if (j.status === "error") {
      clearInterval(prepTimer);
      $("#dataset-status").textContent = `error: ${j.error}`;
      btn.disabled = false;
    } else {
      const last = (j.log || []).pop() ?? "";
      $("#dataset-status").textContent = `${j.status}… ${last}`;
    }
  }, 2000);
}

async function startPrepare() {
  try {
    const res = await fetch("/api/prepare", { method: "POST" });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    watchPrepareJob((await res.json()).job_id);
  } catch (e) {
    // Most likely a prepare job is already running (e.g. after a refresh) —
    // reattach to it instead of just showing an error.
    const attached = await reattachJobs();
    if (!attached) {
      $("#dataset-status").textContent = `error: ${e.message}`;
      $("#btn-prepare").disabled = false;
    }
  }
}
$("#btn-prepare").addEventListener("click", startPrepare);

// Reattach the UI to any job still running on the server (survives refresh).
async function reattachJobs() {
  let jobs;
  try { jobs = (await (await fetch("/api/active-jobs")).json()).jobs || []; }
  catch { return false; }
  for (const j of jobs) {
    if (j.kind === "prepare") watchPrepareJob(j.job_id);
    else if (j.kind === "caption") watchCaptionJob(j.job_id);
    else if (j.kind === "train" || j.kind === "acestep-train") watchTrainJob(j.job_id);
    else if (j.kind === "scan") watchScanJob(j.job_id, j.folder);
    else if (j.kind === "move") watchMoveJob(j.job_id);
    else if (j.kind === "acestep-install") watchAceStepInstall(j.job_id);
  }
  return jobs.length > 0;
}

async function loadAdapters() {
  try {
    const res = await fetch("/api/adapters");
    const data = await res.json();
    adaptersCache = data.adapters || [];
    renderAdapters(adaptersCache);
    fillAdapterSelect(adaptersCache);
  } catch { /* offline; leave lists as-is */ }
}

function renderAdapters(adapters) {
  const body = $("#adapter-body");
  body.innerHTML = "";
  if (!adapters.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 6; td.className = "muted";
    td.textContent = "No adapters yet — train one above.";
    tr.appendChild(td); body.appendChild(tr);
    return;
  }
  for (const a of adapters) {
    const meta = a.metadata || {};
    const ace = a.engine === "acestep";
    const stemTrained = String(meta.dataset?.clips_index || "").includes("stem_clips");
    const tr = document.createElement("tr");
    const partial = meta.stopped_early && meta.steps_completed != null
      ? ` (${meta.steps_completed}/${meta.steps})` : "";
    const cells = [
      a.name + (a.has_weights ? "" : " (no weights!)"),
      ace ? `ACE-Step${meta.method ? ` (${String(meta.method).toUpperCase()})` : ""}` : "MusicGen",
      ace ? `${meta.epochs ?? "–"} ep${meta.stopped_early && meta.epochs_completed != null ? ` (${meta.epochs_completed} done)` : ""}${partial}`
          : `${meta.steps ?? "–"}${partial}`,
      ace ? (meta.n_tracks != null ? `${meta.n_tracks} tracks` : "–")
          : (meta.dataset?.n_clips != null ? `${meta.dataset.n_clips}${stemTrained ? " 🎛 stems" : ""}` : "–"),
      (meta.created_at || "").replace("T", " ").slice(0, 19),
    ];
    for (const c of cells) {
      const td = document.createElement("td");
      td.textContent = String(c);
      tr.appendChild(td);
    }
    const tdDel = document.createElement("td");
    const del = document.createElement("button");
    del.className = "danger";
    del.textContent = "✕";
    del.title = "Delete adapter";
    del.addEventListener("click", async () => {
      if (!confirm(`Delete adapter “${a.name}”?`)) return;
      await fetch(`/api/adapters/${encodeURIComponent(a.name)}`, { method: "DELETE" });
      loadAdapters();
    });
    tdDel.appendChild(del);
    tr.appendChild(tdDel);
    body.appendChild(tr);
  }
}

// the last adapter you generate with becomes the default for next time —
// remembered per engine, and the dropdown only lists the selected engine's adapters
function adapterKey() { return "mscbox.lastAdapter." + selectedEngine(); }
function fillAdapterSelect(adapters) {
  const sel = $("#adapter-select");
  const engine = selectedEngine();
  const current = sel.value || localStorage.getItem(adapterKey()) || "";
  sel.innerHTML = '<option value="">Base model</option>';
  for (const a of (adapters || adaptersCache).filter((x) => x.has_weights
      && (x.engine || "musicgen") === engine)) {
    const opt = document.createElement("option");
    opt.value = a.name;
    opt.textContent = a.name;
    sel.appendChild(opt);
  }
  if ([...sel.options].some((o) => o.value === current)) sel.value = current;
  updateScaleRow();
}
function updateScaleRow() {
  // the LoRA strength control only matters for ACE-Step with an adapter picked
  const show = selectedEngine() === "acestep" && !!$("#adapter-select").value;
  const row = $("#ace-scale-row");
  if (row) row.hidden = !show;
}
$("#adapter-select").addEventListener("change", (e) => {
  localStorage.setItem(adapterKey(), e.target.value || "");
  updateScaleRow();
});

let trainTimer;
let activeTrainJob = null;
$("#btn-stop-train").addEventListener("click", async () => {
  if (!activeTrainJob) return;
  $("#btn-stop-train").disabled = true;
  $("#train-status").textContent = "stopping after the current step — adapter will be saved with all progress so far…";
  try { await fetch(`/api/jobs/${activeTrainJob}/cancel`, { method: "POST" }); }
  catch { /* job may have just finished */ }
});
function watchTrainJob(jobId) {
  const btn = $("#btn-train");
  const stopBtn = $("#btn-stop-train");
  const status = $("#train-status");
  const logEl = $("#train-log");
  btn.disabled = true;
  activeTrainJob = jobId;
  stopBtn.hidden = false;
  stopBtn.disabled = false;
  logEl.hidden = false;
  clearInterval(trainTimer);
  trainTimer = setInterval(async () => {
    let j;
    try { j = await (await fetch(`/api/jobs/${jobId}`)).json(); }
    catch { return; } // transient poll failure; keep polling
    logEl.textContent = (j.log || []).join("\n");
    logEl.scrollTop = logEl.scrollHeight;
    if (j.status === "queued") status.textContent = (j.log || []).pop() || "loading model…";
    else if (j.status === "training") {
      // prefer the step counter, but fall back to whatever the job last said
      // (e.g. "first use — downloading musicgen-medium…") so nothing looks hung
      const lg = j.log || [];
      const last = lg.filter((l) => l.startsWith("step ")).pop() || lg[lg.length - 1];
      status.textContent = `training… ${last ?? ""}`;
    } else if (j.status === "done") {
      clearInterval(trainTimer);
      activeTrainJob = null;
      stopBtn.hidden = true;
      const m = j.metadata || {};
      if (j.engine === "acestep") {
        const partial = m.stopped_early && m.epochs_completed != null
          ? ` — stopped early at ${m.epochs_completed}/${m.epochs} epochs` : "";
        status.textContent =
          `✓ done — “${j.adapter_name || "adapter"}” saved (${String(m.method || "lora").toUpperCase()}, ${m.epochs_completed ?? m.epochs ?? "?"} epochs, ${m.n_tracks ?? "?"} tracks)${partial}`;
      } else {
        const partial = m.stopped_early
          ? ` — stopped early at ${m.steps_completed}/${m.steps} steps` : "";
        status.textContent =
          `✓ done — “${j.adapter_name || "adapter"}” saved (${m.train_loss_first10 ?? "?"} → ${m.train_loss_last10 ?? "?"} loss)${partial}`;
      }
      btn.disabled = false;
      loadAdapters();
    } else if (j.status === "cancelled") {
      clearInterval(trainTimer);
      activeTrainJob = null;
      stopBtn.hidden = true;
      status.textContent = "stopped before any step completed — nothing was saved";
      btn.disabled = false;
      loadAdapters();
    } else {
      clearInterval(trainTimer);
      activeTrainJob = null;
      stopBtn.hidden = true;
      status.textContent = `error: ${j.error}`;
      btn.disabled = false;
    }
  }, 2000);
}

async function startTrain() {
  const status = $("#train-status");
  const nameEl = $("#train-name");
  const name = nameEl.value.trim();
  if (!name) {
    // mirror the green "saved" flash, but red — and focus the field
    nameEl.classList.add("error-flash");
    setTimeout(() => nameEl.classList.remove("error-flash"), 1200);
    nameEl.focus();
    status.textContent = "give the adapter a name first";
    return;
  }

  $("#btn-train").disabled = true;
  $("#train-log").hidden = false;
  status.textContent = "starting training job…";

  const ace = $("#train-engine").value === "acestep";
  const numOr = (id) => { const v = $(id).value.trim(); return v === "" ? null : +v; };
  const body = ace ? {
    name,
    dataset: $("#train-dataset")?.value === "stems" ? "stems" : "library",
    method: $("#train-ace-method").value,
    epochs: +$("#train-ace-epochs").value,
    lr: numOr("#train-ace-lr"),
    batch_size: +$("#train-ace-batch").value,
    // advanced tuning — null/blank keeps the ACE-Step engine default
    rank: numOr("#adv-rank"),
    alpha: numOr("#adv-alpha"),
    dropout: numOr("#adv-lora-dropout"),
    use_fp8: $("#adv-lora-fp8").checked,
    lokr_factor: numOr("#adv-lokr-factor"),
    lokr_decompose_both: $("#adv-lokr-both").checked,
    lokr_use_tucker: $("#adv-lokr-tucker").checked,
    lokr_use_scalar: $("#adv-lokr-scalar").checked,
    lokr_weight_decompose: $("#adv-lokr-dora").checked,
    gradient_accumulation: numOr("#adv-gacc"),
    seed: numOr("#adv-seed"),
    gradient_checkpointing: $("#adv-gc").checked,
    save_every: numOr("#adv-save"),
  } : {
    name,
    base_model: $("#train-base").value,
    steps: +$("#train-steps").value,
    lr: +$("#train-lr").value,
    rank: +$("#train-rank").value,
    batch_size: +$("#train-batch").value,
    dataset: $("#train-dataset")?.value === "stems" ? "stems" : "library",
  };

  try {
    const res = await fetch(ace ? "/api/acestep/train" : "/api/train", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    watchTrainJob((await res.json()).job_id);
  } catch (e) {
    const attached = await reattachJobs();
    if (!attached) {
      status.textContent = `error: ${e.message}`;
      $("#btn-train").disabled = false;
    }
  }
}

$("#btn-train").addEventListener("click", startTrain);

// LR + Epochs fields carry the method defaults; swap them when the method
// changes, but keep custom values the user typed (anything not a known default)
const ACE_LR_DEFAULTS = { lokr: "0.03", lora: "0.0001" };
const ACE_EPOCH_DEFAULTS = { lokr: "50", lora: "10" };
const ACE_EPOCH_LEGACY = ["500"]; // old shared default — treat as "unset"
function updateAdvMethodUI() {
  const lokr = $("#train-ace-method").value === "lokr";
  $("#adv-lora-group").hidden = lokr;
  $("#adv-lokr-group").hidden = !lokr;
}
$("#train-ace-method").addEventListener("change", () => {
  const method = $("#train-ace-method").value;
  const lrEl = $("#train-ace-lr");
  const lrCur = lrEl.value.trim();
  if (!lrCur || Object.values(ACE_LR_DEFAULTS).includes(lrCur)) {
    lrEl.value = ACE_LR_DEFAULTS[method];
  }
  const epEl = $("#train-ace-epochs");
  const epCur = epEl.value.trim();
  if (!epCur || ACE_EPOCH_LEGACY.includes(epCur)
      || Object.values(ACE_EPOCH_DEFAULTS).includes(epCur)) {
    epEl.value = ACE_EPOCH_DEFAULTS[method];
  }
  updateAdvMethodUI();
});
updateAdvMethodUI();

// train engine toggle: MusicGen (clip LoRA) vs ACE-Step (full-track LoRA/LoKr)
const TRAIN_ENGINE_KEY = "mscbox.trainEngine";
function applyTrainEngineUI() {
  const ace = $("#train-engine").value === "acestep";
  $("#train-mg-block").hidden = ace;
  $("#train-ace-block").hidden = !ace;
  localStorage.setItem(TRAIN_ENGINE_KEY, $("#train-engine").value);
}
$("#train-engine").addEventListener("change", applyTrainEngineUI);
if (localStorage.getItem(TRAIN_ENGINE_KEY) === "acestep") $("#train-engine").value = "acestep";
applyTrainEngineUI();

// ---------- tabs (each tab is its own page via URL hash) ------------------------

const TABS = ["library", "stems", "train", "generate", "arrange", "settings"];
let currentTab = null;

function showTab(name, pushHash = true) {
  if (!TABS.includes(name)) name = "library";
  currentTab = name;
  for (const t of TABS) {
    $(`#tab-${t}`).classList.toggle("active", name === t);
    $(`#view-${t}`).hidden = name !== t;
  }
  if (pushHash && location.hash !== `#/${name}`) {
    history.replaceState(null, "", `#/${name}`);
  }
  document.title = `${name} · mscbox`;
  if (name === "stems") { loadStemsTab(); }
  if (name === "train") { loadAdapters(); loadStatus(); initTrainBase(); updateStemTrainStatus(); }
  if (name === "generate") { loadAdapters(); loadHistory(); buildPromptChips(); }
  if (name === "arrange" && typeof initArrange === "function") { initArrange(); }
  if (name === "settings") { loadSettings(); loadStatus(); }
}

function tabFromHash() {
  const m = /^#\/(library|stems|train|generate|arrange|settings)$/.exec(location.hash);
  return m ? m[1] : null;
}
window.addEventListener("hashchange", () => {
  const t = tabFromHash();
  // in-page anchors inside the settings page (#settings-models etc.) must not
  // bounce back to the library tab
  if (!t && /^#settings-/.test(location.hash) && currentTab === "settings") return;
  showTab(t, false);
});
for (const t of TABS) {
  $(`#tab-${t}`).addEventListener("click", () => showTab(t));
}

// ---------- settings (server-side preferences) ---------------------------------

let appSettings = { base_model: "small", caption_engine: "clap" };
const CAP_ENGINES = {
  clap: "CLAP — scores your audio against a small fixed phrase list. Instant, no download; captions are generic and you refine them by hand.",
  moss: "MOSS-Audio-4B — writes free-form descriptions (genre, mood, instrumentation, tempo feel, production). Much better LoRA training text, but ~10 GB one-time download and slower per track. First auto-caption run shows the download progress in its log.",
  "moss-8b": "MOSS-Audio-8B — the larger MOSS variant: the most descriptive captions of the three, at ~16 GB one-time download. Needs a large GPU (~17 GB VRAM in bf16); on smaller cards it will spill to CPU and crawl.",
};

async function loadCaptionEngines() {
  try {
    const d = await (await fetch("/api/caption-engines")).json();
    for (const e of d.engines || []) {
      const opt = document.querySelector(`#set-capengine option[value="${e.id}"]`);
      if (!opt) continue;
      opt.textContent = e.installed
        ? `${e.name} — installed`
        : `${e.name} (downloads on first use)`;
    }
  } catch { /* offline */ }
}
const BASE_HELP = {
  small: "musicgen-small — fast to train and generate; ~30s context, clips can start losing focus after ~15–20s.",
  medium: "musicgen-medium — noticeably better long-form coherence (your 10–15s drift should improve); slower to train and generate. First use downloads the model (~2.5GB). Consider batch size 2 when training on it.",
  large: "musicgen-large — the biggest MusicGen: best quality and coherence, slowest to train and generate. First use downloads the model (~6.5GB). Use batch size 1–2 on a 24GB GPU.",
  "stereo-large": "musicgen-stereo-large — generates true two-channel stereo audio. Training re-encodes your clips once with 8-codebook stereo tokens (cached afterwards; mono clips are duplicated to both channels). First use downloads the model (~6.7GB); use batch size 1 on a 24GB GPU.",
};

async function loadSettings() {
  try {
    const s = await (await fetch("/api/settings")).json();
    appSettings = { ...appSettings, ...s };
    $("#set-base").value = appSettings.base_model || "small";
    updateBaseHelp();
    initTrainBase();
    const sm = $("#set-sep-model");
    if (sm) {
      sm.value = appSettings.sep_model || "htdemucs";
      $("#set-sep-quality").value = appSettings.sep_quality || "high";
      const ov = typeof appSettings.sep_overlap === "number" ? appSettings.sep_overlap : 0.5;
      $("#set-sep-overlap").value = ov;
      $("#set-sep-overlap-label").textContent = ov.toFixed(2);
      updateSepSettingsUI();
    }
    const md = $("#set-model-dir");
    if (md) md.value = appSettings.model_dir || "";
    const tok = $("#hf-token");
    if (tok && appSettings.hf_token) tok.placeholder = "•••• stored — enter to replace";
    loadModels();
    loadAceStepStatus();
    loadCaptionEngines().then(() => {
      const sel = $("#set-capengine");
      if (sel) {
        sel.value = (appSettings.caption_engine === "moss" || appSettings.caption_engine === "moss-8b")
          ? appSettings.caption_engine : "clap";
        updateCapEngineHelp();
      }
    });
  } catch { /* offline */ }
}

// ---------- settings: stem separation defaults ---------------------------------

function updateSepSettingsUI() {
  const m = $("#set-sep-model").value;
  const fission = m.startsWith("fission-");
  $("#set-sep-quality-row").hidden = !fission;
  $("#set-sep-overlap-row").hidden = fission;
  $("#set-sep-model-help").textContent = SEP_MODEL_INFO[m] || "";
}

$("#set-sep-model").addEventListener("change", updateSepSettingsUI);
$("#set-sep-overlap").addEventListener("input", (e) => {
  $("#set-sep-overlap-label").textContent = parseFloat(e.target.value).toFixed(2);
});
$("#btn-save-sep").addEventListener("click", async () => {
  const st = $("#set-sep-status");
  st.textContent = "saving…";
  try {
    const res = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        sep_model: $("#set-sep-model").value,
        sep_quality: $("#set-sep-quality").value,
        sep_overlap: parseFloat($("#set-sep-overlap").value),
      }),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    appSettings = { ...appSettings, ...(await res.json()) };
    sepDefaults = null;   // refresh the split-dialog cache
    st.textContent = "✓ separation defaults saved — new splits open with these";
  } catch (e) {
    st.textContent = `save failed: ${e.message}`;
  }
});

// ---------- settings: downloaded models & model folder -------------------------

let modelsCache = [];

function settingsStatus(msg) {
  const el = $("#settings-status");
  if (!el) return;
  el.textContent = msg;
  clearTimeout(el._t);
  el._t = setTimeout(() => (el.textContent = ""), 4000);
}

function fmtBytes(n) {
  if (!n) return "–";
  const gb = n / 1e9;
  return gb >= 1 ? `${gb.toFixed(1)} GB` : `${Math.round(n / 1e6)} MB`;
}

async function loadModels() {
  try {
    const d = await (await fetch("/api/models")).json();
    modelsCache = d.models || [];
    const help = $("#set-model-dir-help");
    if (help) help.textContent = `Models are read from and downloaded to: ${d.cache_dir}`;
    renderModels();
  } catch { /* offline */ }
}

function renderModels() {
  const body = $("#models-body");
  if (!body) return;
  body.innerHTML = "";
  for (const m of modelsCache) {
    const tr = document.createElement("tr");
    const tdName = document.createElement("td");
    const nameDiv = document.createElement("div");
    nameDiv.textContent = m.label;
    const descDiv = document.createElement("div");
    descDiv.className = "model-desc";
    descDiv.textContent = m.desc;
    tdName.append(nameDiv, descDiv);
    const tdSize = document.createElement("td");
    tdSize.textContent = m.installed ? fmtBytes(m.size_bytes) : "–";
    const tdStatus = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = m.installed ? "badge badge-ok" : "badge";
    badge.textContent = m.installed ? "installed" : "not downloaded";
    tdStatus.appendChild(badge);
    const tdAct = document.createElement("td");
    tdAct.style.textAlign = "right";
    const btn = document.createElement("button");
    btn.className = "model-del";
    btn.textContent = "Delete";
    btn.disabled = !m.installed;
    btn.addEventListener("click", async () => {
      if (!confirm(`Delete ${m.label} from disk (${fmtBytes(m.size_bytes)})?\nIt downloads again the next time it is used.`)) return;
      btn.disabled = true;
      try {
        const res = await fetch(`/api/models/${m.key}`, { method: "DELETE" });
        if (!res.ok) {
          const e = await res.json().catch(() => ({}));
          settingsStatus(`delete failed: ${e.detail || res.statusText}`);
          return;
        }
        settingsStatus(`${m.label} deleted — ${fmtBytes((await res.json()).freed_bytes || 0)} reclaimed`);
        await Promise.all([loadModels(), loadCaptionEngines()]);
      } catch (e) {
        settingsStatus(`delete failed: ${e.message}`);
      } finally {
        btn.disabled = false;
      }
    });
    tdAct.appendChild(btn);
    tr.append(tdName, tdSize, tdStatus, tdAct);
    body.appendChild(tr);
  }
}

async function saveModelDir(dir) {
  try {
    const s = await (await fetch("/api/settings", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model_dir: dir }) })).json();
    appSettings = { ...appSettings, ...s };
    settingsStatus(dir ? "model folder saved ✓" : "using the default model folder ✓");
    const md = $("#set-model-dir");
    if (md) md.value = appSettings.model_dir || "";
    await loadModels();
  } catch { settingsStatus("save failed ✗"); }
}

$("#btn-save-model-dir")?.addEventListener("click", () => {
  saveModelDir($("#set-model-dir").value.trim());
});
$("#set-model-dir")?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") saveModelDir(e.target.value.trim());
});

// native folder dialog for the model folder, reusing /api/pick-folder
$("#btn-pick-model-dir")?.addEventListener("click", async () => {
  let job_id;
  try {
    const res = await fetch("/api/pick-folder?title=" + encodeURIComponent("Choose a models folder"), { method: "POST" });
    if (!res.ok) throw new Error();
    job_id = (await res.json()).job_id;
  } catch {
    settingsStatus("dialog unavailable — type or paste the folder path instead");
    $("#set-model-dir").focus();
    return;
  }
  settingsStatus("waiting for folder selection…");
  const timer = setInterval(async () => {
    let j;
    try { j = await (await fetch(`/api/jobs/${job_id}`)).json(); }
    catch { return; }
    if (j.status === "done") {
      clearInterval(timer);
      const folder = (j.metadata || {}).folder;
      if (!folder) { settingsStatus(""); return; } // cancelled
      $("#set-model-dir").value = folder;
      saveModelDir(folder);
    } else if (j.status === "error") {
      clearInterval(timer);
      settingsStatus("dialog unavailable — type or paste the folder path instead");
    }
  }, 800);
});

// ---------- settings: ACE-Step engine -----------------------------------------

async function loadAceStepStatus() {
  const badge = $("#acestep-status-badge");
  const msg = $("#acestep-engine-msg");
  const installBtn = $("#btn-acestep-install");
  if (!badge) return;
  try {
    const d = await (await fetch("/api/engines/acestep/status")).json();
    const dirEl = $("#set-acestep-dir");
    if (dirEl && document.activeElement !== dirEl) dirEl.value = appSettings.acestep_dir || "";
    const help = $("#acestep-dir-help");
    if (help) help.textContent = `Engine folder in use: ${d.dir}`;
    badge.textContent = d.server_running ? "server running" : (d.installed ? "installed" : "not installed");
    badge.className = d.server_running || d.installed ? "badge badge-ok" : "badge";
    if (installBtn) installBtn.disabled = !!(d.installed && d.server_running);
    if (msg) msg.textContent = d.installed
      ? (d.server_running
        ? "ACE-Step is installed and its API server is running — select it as the Engine on the Generate page."
        : "ACE-Step is installed. Its server starts automatically on the first ACE-Step generation, or press Start server now.")
      : "ACE-Step is not installed yet — press Install ACE-Step to download the engine and its default model checkpoints (~13 GB total).";
  } catch {
    badge.textContent = "offline";
    badge.className = "badge";
  }
}

function watchAceStepInstall(jobId) {
  const btn = $("#btn-acestep-install");
  const log = $("#acestep-install-log");
  if (btn) { btn.disabled = true; btn.textContent = "Installing…"; }
  if (log) { log.hidden = false; log.textContent = ""; }
  clearInterval(watchAceStepInstall._t);
  const seen = new Set();
  watchAceStepInstall._t = setInterval(async () => {
    let j;
    try { j = await (await fetch(`/api/jobs/${jobId}`)).json(); }
    catch { return; }
    for (const line of (j.log || [])) {
      if (seen.has(line)) continue;
      seen.add(line);
      if (log) { log.textContent += line + "\n"; log.scrollTop = log.scrollHeight; }
    }
    if (j.status === "done") {
      clearInterval(watchAceStepInstall._t);
      if (btn) { btn.disabled = false; btn.textContent = "Install ACE-Step"; }
      settingsStatus("ACE-Step installed ✓");
      loadAceStepStatus();
    } else if (j.status === "error") {
      clearInterval(watchAceStepInstall._t);
      if (btn) { btn.disabled = false; btn.textContent = "Install ACE-Step"; }
      settingsStatus(`install failed: ${j.error || "see the log"}`);
      loadAceStepStatus();
    }
  }, 1500);
}

$("#btn-acestep-install")?.addEventListener("click", async () => {
  const btn = $("#btn-acestep-install");
  try {
    const res = await fetch("/api/engines/acestep/install", { method: "POST" });
    if (res.status === 409) { settingsStatus("ACE-Step is already installed"); loadAceStepStatus(); return; }
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    watchAceStepInstall((await res.json()).job_id);
  } catch (e) {
    settingsStatus(`install failed to start: ${e.message}`);
    btn.disabled = false;
  }
});

$("#btn-acestep-start")?.addEventListener("click", async () => {
  const btn = $("#btn-acestep-start");
  btn.disabled = true;
  $("#acestep-engine-msg").textContent = "starting the ACE-Step server (first start can take ~30s)…";
  try {
    const res = await fetch("/api/engines/acestep/server", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "start" }) });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
  } catch (e) {
    settingsStatus(`server start failed: ${e.message}`);
  }
  btn.disabled = false;
  loadAceStepStatus();
});

$("#btn-acestep-stop")?.addEventListener("click", async () => {
  try {
    await fetch("/api/engines/acestep/server", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "stop" }) });
  } catch { /* offline */ }
  loadAceStepStatus();
});

async function saveAceStepDir(dir) {
  try {
    const s = await (await fetch("/api/settings", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ acestep_dir: dir }) })).json();
    appSettings = { ...appSettings, ...s };
    settingsStatus(dir ? "engine folder saved ✓" : "using the default engine folder ✓");
    const el = $("#set-acestep-dir");
    if (el) el.value = appSettings.acestep_dir || "";
    await loadAceStepStatus();
  } catch { settingsStatus("save failed ✗"); }
}
$("#btn-save-acestep-dir")?.addEventListener("click", () => {
  saveAceStepDir($("#set-acestep-dir").value.trim());
});
$("#set-acestep-dir")?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") saveAceStepDir(e.target.value.trim());
});
$("#btn-pick-acestep-dir")?.addEventListener("click", async () => {
  let jobId;
  try {
    const res = await fetch("/api/pick-folder?title=" + encodeURIComponent("Choose the ACE-Step engine folder"), { method: "POST" });
    if (!res.ok) throw new Error();
    jobId = (await res.json()).job_id;
  } catch {
    settingsStatus("dialog unavailable — type or paste the folder path instead");
    $("#set-acestep-dir").focus();
    return;
  }
  settingsStatus("waiting for folder selection…");
  const timer = setInterval(async () => {
    let j;
    try { j = await (await fetch(`/api/jobs/${jobId}`)).json(); }
    catch { return; }
    if (j.status === "done") {
      clearInterval(timer);
      const folder = (j.metadata || {}).folder;
      if (!folder) { settingsStatus(""); return; } // cancelled
      $("#set-acestep-dir").value = folder;
      saveAceStepDir(folder);
    } else if (j.status === "error") {
      clearInterval(timer);
      settingsStatus("dialog unavailable — type or paste the folder path instead");
    }
  }, 800);
});

// Move models… — pick a destination folder, then let the server move everything
$("#btn-move-models")?.addEventListener("click", async () => {
  const btn = $("#btn-move-models");
  btn.disabled = true;
  let pickJob;
  try {
    const res = await fetch("/api/pick-folder?title=" + encodeURIComponent("Choose a destination model folder"), { method: "POST" });
    if (!res.ok) throw new Error();
    pickJob = (await res.json()).job_id;
  } catch {
    settingsStatus("folder dialog unavailable — is the server running?");
    btn.disabled = false;
    return;
  }
  settingsStatus("waiting for folder selection…");
  const pickTimer = setInterval(async () => {
    let j;
    try { j = await (await fetch(`/api/jobs/${pickJob}`)).json(); } catch { return; }
    if (j.status === "done") {
      clearInterval(pickTimer);
      const target = (j.metadata || {}).folder;
      if (!target) { settingsStatus(""); btn.disabled = false; return; } // cancelled
      moveModelsTo(target, btn);
    } else if (j.status === "error") {
      clearInterval(pickTimer);
      settingsStatus("folder dialog unavailable");
      btn.disabled = false;
    }
  }, 800);
});

function watchMoveJob(jobId) {
  const btn = $("#btn-move-models");
  if (btn) btn.disabled = true;
  clearInterval(watchMoveJob._t);
  watchMoveJob._t = setInterval(async () => {
    let j;
    try { j = await (await fetch(`/api/jobs/${jobId}`)).json(); } catch { return; }
    const log = j.log || [];
    if (j.status === "done") {
      clearInterval(watchMoveJob._t);
      const n = (j.metadata || {}).moved || 0;
      settingsStatus(`moved ${n} model${n === 1 ? "" : "s"} ✓`);
      if (btn) btn.disabled = false;
      loadSettings();
    } else if (j.status === "error") {
      clearInterval(watchMoveJob._t);
      settingsStatus(`move failed: ${j.error || "unknown error"}`);
      if (btn) btn.disabled = false;
    } else if (log.length) {
      settingsStatus(log[log.length - 1]);
    }
  }, 1000);
}

async function moveModelsTo(target, btn) {
  settingsStatus(`moving all models to ${target}…`);
  let res;
  try {
    res = await fetch("/api/models/move", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target }) });
  } catch (e) { settingsStatus(`move failed: ${e.message}`); btn.disabled = false; return; }
  if (!res.ok) {
    const e = await res.json().catch(() => ({}));
    settingsStatus(`move failed: ${e.detail || res.statusText}`);
    btn.disabled = false;
    return;
  }
  watchMoveJob((await res.json()).job_id);
}

// ---------- settings: Discover models (Hugging Face search & download) ----------

function hfStatus(msg) {
  const el = $("#hf-status");
  if (!el) return;
  el.textContent = msg;
}

let hfDownloading = null; // { job_id, model_id }

async function hfSearch() {
  const q = ($("#hf-search-q").value || "").trim();
  hfStatus("searching Hugging Face…");
  const table = $("#hf-results");
  const body = $("#hf-results-body");
  try {
    const d = await (await fetch("/api/hf/search?q=" + encodeURIComponent(q) + "&limit=20")).json();
    body.innerHTML = "";
    const models = d.models || [];
    if (!models.length) {
      hfStatus("no text-to-audio models matched " + (q ? `“${q}”` : "the default list"));
      table.hidden = true;
      return;
    }
    for (const m of models) {
      const tr = document.createElement("tr");
      const tdName = document.createElement("td");
      const nameDiv = document.createElement("div");
      nameDiv.textContent = m.id;
      tdName.appendChild(nameDiv);
      if (m.gated) {
        const g = document.createElement("span");
        g.className = "badge";
        g.textContent = "gated";
        g.style.marginLeft = "6px";
        tdName.appendChild(g);
      }
      const tdSize = document.createElement("td");
      tdSize.textContent = m.installed ? fmtBytes(m.size_bytes) : fmtBytes(m.remote_size_bytes || m.size_bytes);
      const tdStats = document.createElement("td");
      tdStats.innerHTML = `<span class="muted small">⬇ ${m.downloads.toLocaleString()} · ♥ ${m.likes}</span>`;
      const tdAct = document.createElement("td");
      tdAct.style.textAlign = "right";
      const btn = document.createElement("button");
      if (m.installed) {
        btn.className = "model-del";
        btn.textContent = "installed";
        btn.disabled = true;
      } else if (hfDownloading && hfDownloading.model_id === m.id) {
        btn.className = "settings-btn";
        btn.textContent = "Cancel";
        btn.addEventListener("click", () => {
          btn.disabled = true;
          hfStatus(`stopping ${m.id}…`);
          fetch(`/api/jobs/${hfDownloading.job_id}/cancel`, { method: "POST" }).catch(() => {});
        });
      } else {
        btn.className = "settings-btn primary";
        btn.textContent = "Download";
        btn.addEventListener("click", () => hfDownload(m, btn));
      }
      tdAct.appendChild(btn);
      tr.append(tdName, tdSize, tdStats, tdAct);
      body.appendChild(tr);
    }
    table.hidden = false;
    hfStatus(`${models.length} models found${q ? ` for “${q}”` : ""}.`);
    if (hfDownloading) pollHfJob();
  } catch (e) {
    hfStatus(`search failed: ${e.message}`);
  }
}

async function hfDownload(m, btn) {
  let jobId;
  try {
    const res = await fetch("/api/hf/download", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model_id: m.id })
    });
    if (!res.ok) {
      const e = await res.json().catch(() => ({}));
      hfStatus(`download failed: ${e.detail || res.statusText}`);
      return;
    }
    jobId = (await res.json()).job_id;
  } catch (e) { hfStatus(`download failed: ${e.message}`); return; }
  hfDownloading = { job_id: jobId, model_id: m.id };
  const nb = btn.cloneNode(false); // fresh node — drop the Download handler
  nb.textContent = "Cancel";
  nb.className = "settings-btn";
  nb.addEventListener("click", () => {
    nb.disabled = true;
    hfStatus(`stopping ${m.id}…`);
    fetch(`/api/jobs/${jobId}/cancel`, { method: "POST" }).catch(() => {});
  });
  btn.replaceWith(nb);
  hfStatus(`downloading ${m.id}…`);
  pollHfJob();
}

function pollHfJob() {
  if (!hfDownloading) return;
  const { job_id } = hfDownloading;
  const timer = setInterval(async () => {
    let j;
    try { j = await (await fetch(`/api/jobs/${job_id}`)).json(); }
    catch { return; }
    const first = (j.log || [])[0] || "";
    if (j.status === "downloading") {
      hfStatus(first || "downloading…");
    } else if (j.status === "done") {
      clearInterval(timer);
      const meta = j.metadata || {};
      hfDownloading = null;
      await Promise.all([loadModels(), hfSearch()]);
      hfStatus(meta.cancelled
        ? `${meta.model_id} — ${meta.note || "download again to resume"}`
        : `${meta.model_id}: downloaded ✓`);
    } else if (j.status === "error") {
      clearInterval(timer);
      hfDownloading = null;
      await hfSearch();
      hfStatus(`download failed: ${first || "see log"}`);
    }
  }, 1000);
}

$("#btn-hf-search")?.addEventListener("click", hfSearch);
$("#hf-search-q")?.addEventListener("keydown", (e) => { if (e.key === "Enter") hfSearch(); });

$("#btn-save-token")?.addEventListener("click", async () => {
  const tok = $("#hf-token").value.trim();
  try {
    const s = await (await fetch("/api/settings", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ hf_token: tok }) })).json();
    appSettings = { ...appSettings, ...s };
    $("#hf-token").value = "";
    if (tok) $("#hf-token").placeholder = "•••• stored — enter to replace";
    hfStatus(tok ? "HF token saved on this machine ✓" : "HF token cleared ✓");
    clearTimeout($("#hf-status")._t);
    $("#hf-status")._t = setTimeout(() => ($("#hf-status").textContent = ""), 4000);
  } catch { hfStatus("token save failed ✗"); }
});

function updateCapEngineHelp() {
  const el = $("#set-capengine-help");
  if (el) el.textContent = CAP_ENGINES[$("#set-capengine")?.value || "clap"] || "";
}

function updateBaseHelp() {
  const which = $((currentTab === "settings") ? "#set-base" : "#train-base").value;
  $("#set-base-help").textContent = BASE_HELP[which] || "";
  const hint = $("#base-model-hint");
  const HINTS = {
    medium: "musicgen-medium selected — trains slower and needs more VRAM; batch size 2 is a safe starting point. Generation is also slower but holds coherence longer.",
    large: "musicgen-large selected — the heaviest MusicGen; batch size 1–2 is a safe starting point on a 24GB GPU. First use downloads ~6.5GB (progress shows in the job log).",
    "stereo-large": "musicgen-stereo-large selected — outputs true stereo. Your clips get re-encoded once with stereo tokens (shown in the job log); batch size 1 is a safe starting point on a 24GB GPU. First use downloads ~6.7GB.",
  };
  if (HINTS[which]) {
    hint.hidden = false;
    hint.textContent = HINTS[which];
  } else hint.hidden = true;
}

async function saveBaseModel(which) {
  appSettings.base_model = which;
  try { await fetch("/api/settings", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ base_model: which }) });
  } catch { /* offline; server default stays */ }
}
$("#set-base").addEventListener("change", (e) => {
  saveBaseModel(e.target.value);
  $("#set-base-help").textContent = BASE_HELP[e.target.value] || "";
});

$("#set-capengine")?.addEventListener("change", async (e) => {
  updateCapEngineHelp();
  try { await fetch("/api/settings", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ caption_engine: e.target.value }) });
  } catch { /* offline; server default stays */ }
});

// the train tab's base-model dropdown defaults to your saved preference
function initTrainBase() {
  const sel = $("#train-base");
  if (sel && !sel.dataset.touched) sel.value = appSettings.base_model || "small";
  updateBaseHelp();
}
$("#train-base").addEventListener("change", () => { updateBaseHelp(); });

// persist the training-dataset choice like the engine selection
const TRAIN_DATASET_KEY = "mscbox-train-dataset";
try {
  const d = localStorage.getItem(TRAIN_DATASET_KEY);
  if (d === "stems" || d === "library") $("#train-dataset").value = d;
} catch {}
$("#train-dataset").addEventListener("change", () => {
  try { localStorage.setItem(TRAIN_DATASET_KEY, $("#train-dataset").value); } catch {}
  loadStatus();   // refresh the ACE dataset-count line
});

// the ACE block's "Training on N …" line follows the Dataset selection
function updateAceCountLine(s) {
  const cEl = $("#train-ace-count");
  const nEl = $("#train-ace-count-note");
  if (!cEl) return;
  const stems = $("#train-dataset")?.value === "stems";
  if (stems) {
    cEl.textContent = `${s.stems_marked ?? 0} marked stem${s.stems_marked === 1 ? "" : "s"}`;
    if (nEl) nEl.textContent =
      "from the Stems tab — staged as-is, no prepare needed; mark more there";
  } else {
    cEl.textContent = s.included;
    if (nEl) nEl.textContent =
      "included tracks — exclude tracks in the Library (✕) to train on a subset";
  }
}
$("#train-base").addEventListener("input", () => {
  $("#train-base").dataset.touched = "1"; // don't clobber a deliberate choice on tab switches
});

loadLibrary();
loadAdapters();
buildPromptChips();
renderCombineTray();   // restore any clips left in the combine tray
reattachJobs(); // pick up any job still running after a refresh
loadSettings().then(() => showTab(tabFromHash() || "library"));