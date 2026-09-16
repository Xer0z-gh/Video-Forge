"use strict";

// VideoForge shell — a client of the kernel. Never mutates state locally;
// every edit is an op dispatched to the server, which returns fresh state.
// Layout: Premiere-style Edit workspace (transcript | program monitor |
// panels over a track timeline) + Opus-style Clips workspace.

const LANE_W = 92;                 // track header column width
const SPEEDS = [1, 1.5, 2];
const XFADES = ["fade", "dissolve", "wipeleft", "wiperight", "slideleft",
  "slideright", "smoothleft", "smoothright", "circleopen", "circleclose",
  "fadeblack", "fadewhite"];       // mirrors export.XFADE_KINDS

// Monochrome SVG icon set (16px grid, stroked in currentColor) — the UI
// never uses emoji or dingbat glyphs as icons.
const ICONS = {
  undo: '<path d="M6.8 3.2 3.5 6.4l3.3 3.2"/><path d="M3.5 6.4h6a3.4 3.4 0 0 1 0 6.8H7"/>',
  redo: '<path d="M9.2 3.2l3.3 3.2-3.3 3.2"/><path d="M12.5 6.4h-6a3.4 3.4 0 0 0 0 6.8H9"/>',
  scissors: '<circle cx="4.3" cy="4.5" r="1.6"/><circle cx="4.3" cy="11.5" r="1.6"/><path d="M5.7 5.4 13 12.6M5.7 10.6 13 3.4"/>',
  gapclose: '<path d="M1.8 8h3.4M14.2 8h-3.4"/><path d="M4 5.8 6.2 8 4 10.2M12 5.8 9.8 8l2.2 2.2"/><path d="M8 3.6v8.8"/>',
  backspace: '<path d="M6.2 3.6h6.2a1 1 0 0 1 1 1v6.8a1 1 0 0 1-1 1H6.2L2.6 8z"/><path d="M8 6.2 11.6 9.8M11.6 6.2 8 9.8"/>',
  search: '<circle cx="7" cy="7" r="4.2"/><path d="m13.4 13.4-3.2-3.2"/>',
  play: '<path d="M5.2 3.4v9.2L13 8z" fill="currentColor" stroke="none"/>',
  pause: '<path d="M4.6 3.6h2.4v8.8H4.6zM9 3.6h2.4v8.8H9z" fill="currentColor" stroke="none"/>',
  tostart: '<path d="M4 3.6v8.8"/><path d="M12.4 3.9v8.2L6.4 8z" fill="currentColor" stroke="none"/>',
  toend: '<path d="M12 3.6v8.8"/><path d="M3.6 3.9v8.2L9.6 8z" fill="currentColor" stroke="none"/>',
  stepback: '<path d="m9.8 4.2-3.8 3.8 3.8 3.8"/>',
  stepfwd: '<path d="m6.2 4.2 3.8 3.8-3.8 3.8"/>',
  markin: '<path d="M10.5 2.8H9a2 2 0 0 0-2 2v1.7A1.5 1.5 0 0 1 5.5 8 1.5 1.5 0 0 1 7 9.5v1.7a2 2 0 0 0 2 2h1.5"/>',
  markout: '<path d="M5.5 2.8H7a2 2 0 0 1 2 2v1.7A1.5 1.5 0 0 0 10.5 8 1.5 1.5 0 0 0 9 9.5v1.7a2 2 0 0 1-2 2H5.5"/>',
  cursor: '<path d="M4.2 2.2 12 9l-3.4.5 1.9 3.6-1.8.9L6.8 10.4 4.2 13z" fill="currentColor" stroke="none"/>',
  razor: '<path d="M3 7h10v2.8a1.2 1.2 0 0 1-1.2 1.2H4.2A1.2 1.2 0 0 1 3 9.8z" fill="currentColor" stroke="none"/><path d="M4.8 7 5.7 4.4h4.6l.9 2.6"/>',
  split: '<path d="M2.8 4.6h10.4v6.8H2.8z"/><path d="M8 2.6v10.8"/>',
  magnet: '<path d="M4.6 2.8v5a3.4 3.4 0 0 0 6.8 0v-5"/><path d="M4.6 5.4h2.2M9.2 5.4h2.2"/>',
  export: '<path d="M8 2.8v7"/><path d="M5.2 7 8 9.8 10.8 7"/><path d="M3 12.6h10"/>',
  sparkle: '<path d="M8 1.8 9.3 6 13.5 7.3 9.3 8.6 8 12.8 6.7 8.6 2.5 7.3 6.7 6z" fill="currentColor" stroke="none"/>',
  xfade: '<path d="M2.8 3.4h10.4v9.2H2.8z"/><path d="M13.2 3.4 2.8 12.6"/>',
  zoomin: '<circle cx="6.8" cy="6.8" r="4.2"/><path d="m13.4 13.4-3.4-3.4M6.8 4.9v3.8M4.9 6.8h3.8"/>',
  zoomout: '<circle cx="6.8" cy="6.8" r="4.2"/><path d="m13.4 13.4-3.4-3.4M4.9 6.8h3.8"/>',
  plugin: '<path d="M6 2.8v2.6M10 2.8v2.6"/><path d="M4.4 5.4h7.2v3a3.6 3.6 0 0 1-7.2 0z"/><path d="M8 12v1.6"/>',
  link: '<path d="M6.6 9.4 9.4 6.6"/><path d="M8.4 4.7 9.7 3.4a2.5 2.5 0 0 1 3.5 3.5l-1.3 1.3"/><path d="M7.6 11.3 6.3 12.6a2.5 2.5 0 0 1-3.5-3.5l1.3-1.3"/>',
  x: '<path d="m4 4 8 8M12 4l-8 8"/>',
};
const ic = (name, size = 15) =>
  `<svg class="i" width="${size}" height="${size}" viewBox="0 0 16 16" fill="none" ` +
  'stroke="currentColor" stroke-width="1.4" stroke-linecap="round" ' +
  `stroke-linejoin="round" aria-hidden="true">${ICONS[name]}</svg>`;
function setIcon(sel, name, label) {
  const b = $(sel);
  b.innerHTML = ic(name) + (label ? `<span>${label}</span>` : "");
}

const state = {
  data: null, scale: 60, playhead: 0, selClip: null,
  selWords: new Set(), changesets: [], clips: [], clipJobs: {},
  tool: "select", ws: "edit", speedIdx: 0,
  snap: localStorage.getItem("vf.snap") !== "0",
  linkedSel: localStorage.getItem("vf.link") !== "0",  // A/V linked selection
  inPoint: null, outPoint: null,          // I/O range (seconds) or null
};
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, cls, txt) => { const e = document.createElement(tag);
  if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; };

async function api(path, body) {
  const res = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function apply(data) { apply_(data); }  // single state-ingest path
function apply_(data) {
  const prevRev = state.data?.revision;
  state.data = data;
  previewOverride = null;               // committed color wins over any drag
  if (state.selClip && !clipById(state.selClip)) state.selClip = null;
  if (data.message) flash(data.message);
  render();
  updateRenderBadge(data.renders);
  if (prevRev !== undefined && data.revision !== prevRev) pulseSaved(data.revision);
}

async function refresh() { apply(await api("/api/state")); }
async function edit(name, params = {}) {
  // A/V-linked ops carry the Linked-Selection state unless a caller set it
  if (["move", "trim", "split"].includes(name) && !("linked" in params))
    params = { ...params, linked: state.linkedSel };
  try { apply(await api(`/api/edit/${name}`, params)); }
  catch (e) { flash(e.message, true); }
}
async function undo() { try { apply(await api("/api/undo", {})); } catch (e) { flash(e.message, true); } }
async function redo() { try { apply(await api("/api/redo", {})); } catch (e) { flash(e.message, true); } }

function clipById(id) {
  for (const t of state.data?.sequence?.tracks || [])
    for (const c of t.clips) if (c.id === id) return { clip: c, track: t };
  return null;
}
function seqDuration() { return state.data?.sequence?.duration_s || 0; }
function seqFps() { return state.data?.sequence?.format?.fps || 30; }

// ---------------------------------------------------------------- format
function fmt(s) {
  s = Math.max(0, s);
  const m = Math.floor(s / 60), sec = s - m * 60;
  return `${m}:${sec.toFixed(2).padStart(5, "0")}`;
}
function tc(t) {  // professional timecode HH:MM:SS:FF
  t = Math.max(0, t);
  const fps = seqFps();
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60),
    s = Math.floor(t % 60),
    f = Math.min(Math.floor((t % 1) * fps + 1e-4), Math.ceil(fps) - 1);
  const p = (n) => String(n).padStart(2, "0");
  return `${p(h)}:${p(m)}:${p(s)}:${p(f)}`;
}

// ---------------------------------------------------------------- render
// Premiere-style snapping: pull a candidate time onto nearby clip edges,
// the playhead, in/out marks, or 0 when within ~8px at the current zoom.
function snapT(t, excludeClipId) {
  if (!state.snap) return t;
  const thr = 8 / state.scale;
  let best = t, dist = thr;
  const consider = (target) => {
    const d = Math.abs(target - t);
    if (d < dist) { best = target; dist = d; }
  };
  consider(0);
  consider(state.playhead);
  if (state.inPoint !== null) consider(state.inPoint);
  if (state.outPoint !== null) consider(state.outPoint);
  // when linked, the dragged clip's partners move with it — their stale
  // edges must not act as snap targets (they'd pull the drag back home)
  const ex = excludeClipId && clipById(excludeClipId);
  const exGroup = state.linkedSel && ex ? ex.clip.link_group : null;
  for (const tr of state.data?.sequence?.tracks || [])
    for (const c of tr.clips) {
      if (c.id === excludeClipId) continue;
      if (exGroup && c.link_group === exGroup) continue;
      consider(c.start_s);
      consider(c.start_s + c.duration_s);
    }
  return best;
}
function setSnap(on) {
  state.snap = on;
  localStorage.setItem("vf.snap", on ? "1" : "0");
  $("#snapBtn").classList.toggle("active", on);
}
function setLinked(on, announce = true) {
  state.linkedSel = on;
  localStorage.setItem("vf.link", on ? "1" : "0");
  $("#linkBtn").classList.toggle("active", on);
  if (announce) flash(on ? "linked selection on — A/V edits together"
                         : "linked selection off — tracks edit independently");
}

function render() {
  const d = state.data;
  if (!d) return;
  $("#projName").textContent = d.name;
  $("#progName").textContent = d.sequence?.name || d.name;
  $("#undoBtn").disabled = d.undo_depth === 0;
  $("#redoBtn").disabled = d.redo_depth === 0;
  $("#rev").textContent = `rev ${d.revision}`;
  renderTranscript();
  renderTimeline();
  renderInspector();
  setupMonitor();
  updateTC();
  applyMonitorGrade();
  const seq = d.sequence;
  $("#statDur").textContent = seq ? fmt(seq.duration_s) : "--";
  $("#statFmt").textContent = seq
    ? `${seq.format.width}×${seq.format.height} @ ${seq.format.fps}` : "";
}

function renderTranscript() {
  const box = $("#transcript");
  box.innerHTML = "";
  const words = state.data.transcript || [];
  $("#wordCount").textContent = words.length;
  if (!words.length) {
    box.appendChild(el("div", "empty", "No transcript on this project."));
    return;
  }
  words.forEach((w) => {
    const span = el("span", "word" + (state.selWords.has(w.index) ? " sel" : ""), w.text + " ");
    span.title = `${fmt(w.start_s)} – ${fmt(w.end_s)}`;
    span.onclick = (ev) => {
      if (!ev.shiftKey && !ev.metaKey && !ev.ctrlKey) state.selWords.clear();
      state.selWords.has(w.index) ? state.selWords.delete(w.index) : state.selWords.add(w.index);
      seekOut(w.start_s);
      renderTranscript();
    };
    box.appendChild(span);
  });
}

let phEl = null;  // cached playhead node for smooth rAF updates
function renderTimeline() {
  const d = state.data, seq = d.sequence;
  const inner = $("#tlInner");
  inner.innerHTML = "";
  if (!seq) return;
  const dur = Math.max(seq.duration_s, 1);
  inner.style.width = dur * state.scale + LANE_W + 60 + "px";

  const ruler = el("div", "ruler");
  const step = state.scale > 120 ? 1 : state.scale > 45 ? 2 : state.scale > 20 ? 5 : 10;
  for (let s = 0; s <= dur + step; s += step) {
    const tick = el("div", "tick");
    tick.style.left = LANE_W + s * state.scale + "px";
    tick.appendChild(el("span", null, tc(s).slice(3)));  // MM:SS:FF
    ruler.appendChild(tick);
  }
  // Premiere-style scrub: press and drag anywhere on the ruler
  ruler.addEventListener("mousedown", (ev) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    const toT = (e) => {
      const x = e.clientX - inner.getBoundingClientRect().left - LANE_W;
      return Math.max(x, 0) / state.scale;
    };
    pv().pause(); syncPlayGlyph();
    seekOut(toT(ev));
    const onMove = (e) => seekOut(toT(e));
    const onUp = () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  });
  if (state.inPoint !== null && state.outPoint !== null) {
    const span = el("div", "io-span");
    span.style.left = LANE_W + state.inPoint * state.scale + "px";
    span.style.width = Math.max((state.outPoint - state.inPoint) * state.scale, 2) + "px";
    ruler.appendChild(span);
  }
  inner.appendChild(ruler);

  seq.tracks.forEach((track) => {
    const lane = el("div", "lane" + (track.muted ? " muted-lane" : ""));
    lane.appendChild(trackHead(track));
    track.clips.forEach((c) => lane.appendChild(clipEl(c, track)));
    inner.appendChild(lane);
  });

  phEl = el("div", "playhead");
  phEl.style.top = "24px";
  inner.appendChild(phEl);
  movePlayhead();
}

function trackHead(track) {
  const head = el("div", "track-head");
  head.appendChild(el("div", "tname", track.name || track.kind.toUpperCase()));
  const btns = el("div", "tbtns2");
  const mk = (label, cls, on, title, flag) => {
    const b = el("button", `th-btn ${cls}` + (on ? " on" : ""), label);
    b.title = title;
    b.setAttribute("aria-label", `${title} — ${track.name || track.kind}`);
    b.setAttribute("aria-pressed", on ? "true" : "false");
    b.onclick = (ev) => {
      ev.stopPropagation();
      edit("set_track", { track_id: track.id, flag, value: !on });
    };
    return b;
  };
  btns.appendChild(mk("M", "mute", track.muted, "Mute track (skipped on export)", "muted"));
  btns.appendChild(mk("L", "lock", track.locked, "Lock track (rejects edits)", "locked"));
  head.appendChild(btns);
  return head;
}

function selGroup() {
  const sel = state.selClip && clipById(state.selClip);
  return sel ? sel.clip.link_group : null;
}
function clipEl(c, track) {
  const g = selGroup();
  const linkedSel = state.linkedSel && g && c.link_group === g && c.id !== state.selClip;
  const clip = el("div", `clip ${track.kind}${c.enabled ? "" : " disabled"}` +
    (c.id === state.selClip ? " sel" : "") + (linkedSel ? " linked-sel" : ""));
  clip.style.left = LANE_W + c.start_s * state.scale + "px";
  const clipW = Math.max(c.duration_s * state.scale - 2, 8);
  clip.style.width = clipW + "px";
  const meta = c.source.type === "asset" ? state.data.assets?.[c.source.ref] : null;
  if (meta && track.kind === "video" && meta.thumbs > 0) {
    clip.appendChild(thumbStrip(c, c.source.ref, meta));
    clip.appendChild(el("div", "shade"));
  }
  if (meta && track.kind === "audio" && meta.peaks_count > 0) {
    clip.appendChild(waveCanvas(c, c.source.ref, clipW));
  }
  clip.appendChild(el("div", "label", c.name));
  if (c.transition) {
    const x = el("div", "xfade");
    x.innerHTML = ic("xfade", 11);
    x.title = `${c.transition.kind} · ${c.transition.duration_s}s into next clip`;
    clip.appendChild(x);
  }
  if (c.effects.length) {
    const fx = el("div", "fxchip", "fx");
    fx.title = c.effects.join(", ");
    clip.appendChild(fx);
  }
  if (c.link_group) {
    const lk = el("div", "linkchip");
    lk.innerHTML = ic("link", 10);
    lk.title = "A/V linked — moves, trims and splits with its partner";
    clip.appendChild(lk);
  }
  clip.onclick = (ev) => {
    ev.stopPropagation();
    if (state.tool === "razor") {
      const off = (ev.clientX - clip.getBoundingClientRect().left) / state.scale;
      const at = c.start_s + Math.min(Math.max(off, 0.05), c.duration_s - 0.05);
      if (c.duration_s > 0.12) edit("split", { track_id: track.id, clip_id: c.id, at_s: at });
      return;
    }
    state.selClip = c.id;
    render();
  };
  if (state.tool === "select") {
    clip.appendChild(trimHandle(clip, c, track, "l"));
    clip.appendChild(trimHandle(clip, c, track, "r"));
    dragClip(clip, c, track);
  }
  return clip;
}

// Premiere-style edge trim: drag a clip's edge to trim. Left edge moves
// start+in_point together (media stays put on the timeline); right edge
// changes duration. Clamped against neighbors and the source length —
// the kernel re-validates on dispatch either way.
function trimHandle(node, c, track, side) {
  const h = el("div", `hdl ${side}`);
  h.title = side === "l" ? "Trim in-point (drag)" : "Trim duration (drag)";
  h.addEventListener("mousedown", (ev) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    ev.stopPropagation();          // never start a clip move from a handle
    const startX = ev.clientX;
    const clips = track.clips;
    const i = clips.findIndex((k) => k.id === c.id);
    const prevEnd = i > 0 ? clips[i - 1].start_s + clips[i - 1].duration_s : 0;
    const nextStart = i < clips.length - 1 ? clips[i + 1].start_s : Infinity;
    const meta = c.source.type === "asset" ? state.data.assets?.[c.source.ref] : null;
    const srcMax = meta ? meta.duration_s - c.in_point_s : Infinity;
    let delta = 0, snappedEdge = false;
    node.classList.add("dragging");
    const onMove = (e) => {
      delta = (e.clientX - startX) / state.scale;
      if (side === "r") {
        // snap the moving (right) edge, then clamp
        const raw = c.start_s + c.duration_s + delta;
        const edge = snapT(raw, c.id);
        snappedEdge = edge !== raw;
        delta = edge - c.start_s - c.duration_s;
        delta = Math.min(Math.max(delta, 0.1 - c.duration_s),
          Math.min(nextStart - c.start_s, srcMax) - c.duration_s);
        node.style.width = Math.max((c.duration_s + delta) * state.scale - 2, 8) + "px";
      } else {
        const raw = c.start_s + delta;
        const edge = snapT(raw, c.id);
        snappedEdge = edge !== raw;
        delta = edge - c.start_s;
        delta = Math.min(
          Math.max(delta, Math.max(-c.in_point_s, prevEnd - c.start_s)),
          c.duration_s - 0.1);
        node.style.left = LANE_W + (c.start_s + delta) * state.scale + "px";
        node.style.width = Math.max((c.duration_s - delta) * state.scale - 2, 8) + "px";
      }
    };
    const onUp = () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      node.classList.remove("dragging");
      // a snapped edge is exact — only free drags get grid-rounded
      const d = snappedEdge ? delta : Math.round(delta * 20) / 20;
      if (Math.abs(d) < 0.02) return renderTimeline();
      if (side === "r") {
        edit("trim", { track_id: track.id, clip_id: c.id,
          duration_s: +(c.duration_s + d).toFixed(4) });
      } else {
        edit("trim", { track_id: track.id, clip_id: c.id,
          start_s: +(c.start_s + d).toFixed(4),
          in_point_s: +(c.in_point_s + d).toFixed(4),
          duration_s: +(c.duration_s - d).toFixed(4) });
      }
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  });
  return h;
}

function renderInspector() {
  const box = $("#pane-inspector");
  box.innerHTML = "";
  const sel = state.selClip && clipById(state.selClip);
  if (!sel) {
    box.appendChild(el("div", "empty", "Select a clip to inspect it."));
    return;
  }
  const c = sel.clip;
  const grid = el("dl", "stat-grid");
  const row = (k, v) => { grid.appendChild(el("dt", null, k)); grid.appendChild(el("dd", null, v)); };
  row("Name", c.name);
  row("Track", `${sel.track.name} (${sel.track.kind})`);
  row("Start", tc(c.start_s));
  row("Duration", tc(c.duration_s));
  row("Media in", tc(c.in_point_s));
  row("Source", c.source.type);
  row("Enabled", c.enabled ? "yes" : "no");
  box.appendChild(grid);
  if (c.effects.length) {
    box.appendChild(el("div", "sub", "Effects"));
    c.effects.forEach((e) => box.appendChild(el("span", "pill", e)));
  }
  const idx = sel.track.clips.findIndex((k) => k.id === c.id);
  if (sel.track.kind === "video" && idx >= 0 && idx < sel.track.clips.length - 1) {
    box.appendChild(el("div", "sub", "Transition into next clip"));
    const form = el("div", "tr-form");
    const kindSel = document.createElement("select");
    XFADES.forEach((k) => {
      const o = el("option", null, k); o.value = k; kindSel.appendChild(o);
    });
    kindSel.value = c.transition?.kind || "fade";
    const dur = document.createElement("input");
    dur.type = "number"; dur.step = "0.1"; dur.min = "0.1";
    dur.value = c.transition?.duration_s ?? 0.5;
    form.append(kindSel, dur);
    box.appendChild(form);
    const trActions = el("div", "tr-form");
    const applyBtn = el("button", "btn primary", c.transition ? "Update" : "Add crossfade");
    applyBtn.onclick = () => edit("set_transition", {
      track_id: sel.track.id, clip_id: c.id,
      kind: kindSel.value, duration_s: +dur.value || 0.5 });
    trActions.appendChild(applyBtn);
    if (c.transition) {
      const clr = el("button", "btn", "Clear");
      clr.onclick = () => edit("set_transition", {
        track_id: sel.track.id, clip_id: c.id, duration_s: 0 });
      trActions.appendChild(clr);
    }
    box.appendChild(trActions);
    box.appendChild(el("div", "tr-hint", c.transition
      ? `${c.transition.kind} · ${c.transition.duration_s}s (crossfades shorten the timeline)`
      : "currently a hard cut"));
  }
  colorSection(box, sel);
  box.appendChild(el("div", "sub", "Actions"));
  const splitBtn = el("button", "btn", "Split at playhead");
  splitBtn.onclick = () => splitSelected();
  box.appendChild(splitBtn);
}

// Color grade: sliders that render through ffmpeg on export and preview
// live on the program monitor (CSS-filter approximation). Only video clips.
const COLOR_DEFAULTS = { exposure: 0, contrast: 1, saturation: 1, gamma: 1, temperature: 6500 };
const COLOR_SLIDERS = [
  { k: "exposure", label: "Exposure", min: -1, max: 1, step: 0.02 },
  { k: "contrast", label: "Contrast", min: 0, max: 2, step: 0.02 },
  { k: "saturation", label: "Saturation", min: 0, max: 2, step: 0.02 },
  { k: "gamma", label: "Gamma", min: 0.2, max: 2, step: 0.02 },
  { k: "temperature", label: "Temperature", min: 3500, max: 9500, step: 50 },
];
function colorSection(box, sel) {
  if (sel.track.kind !== "video") return;
  const c = sel.clip;
  const cur = { ...COLOR_DEFAULTS, ...(c.color || {}) };
  box.appendChild(el("div", "sub", "Color"));
  const push = (params) =>
    edit("set_color", { track_id: sel.track.id, clip_id: c.id, ...params });
  COLOR_SLIDERS.forEach(({ k, label, min, max, step }) => {
    const row = el("div", "cg-row");
    row.appendChild(el("span", "cg-k", label));
    const slider = document.createElement("input");
    slider.type = "range"; slider.min = min; slider.max = max;
    slider.step = step; slider.value = cur[k];
    const num = el("span", "cg-v",
      k === "temperature" ? Math.round(cur[k]) + "K" : (+cur[k]).toFixed(2));
    slider.oninput = () => {                    // live preview while dragging
      num.textContent = k === "temperature"
        ? Math.round(slider.value) + "K" : (+slider.value).toFixed(2);
      previewColor(c.id, { ...cur, [k]: +slider.value });
    };
    slider.onchange = () => push({ [k]: +slider.value });  // commit on release
    row.append(slider, num);
    box.appendChild(row);
  });
  const graded = c.color != null;
  const reset = el("button", "btn", graded ? "Reset grade" : "No grade applied");
  reset.disabled = !graded;
  reset.onclick = () => push(COLOR_DEFAULTS);
  box.appendChild(reset);
}
// transient preview override used during a slider drag (before commit)
let previewOverride = null;
function previewColor(clipId, values) {
  previewOverride = { clipId, values };
  applyMonitorGrade();
}

// ------------------------------------------------------- program monitor
let currentMedia;
const pv = () => $("#pv");
function setupMonitor() {
  const id = state.data?.media_asset || null;
  if (id === currentMedia) return;
  currentMedia = id;
  const video = pv();
  if (id) {
    video.src = `/media/${id}`;
    video.style.display = "";
    $("#pvEmpty").style.display = "none";
    $("#pvNote").textContent = "";
  } else {
    video.removeAttribute("src");
    video.style.display = "none";
    $("#pvEmpty").style.display = "flex";
    $("#pvNote").textContent = "(single-source projects preview)";
  }
}

// Approximate the ffmpeg grade with CSS filters so the monitor previews it
// live. The rendered export is authoritative; this is a close WYSIWYG.
function cssFilterFor(color) {
  if (!color) return "";
  const p = [];
  if (Math.abs(color.exposure) > 0.001) p.push(`brightness(${(1 + color.exposure).toFixed(3)})`);
  if (Math.abs(color.contrast - 1) > 0.001) p.push(`contrast(${(+color.contrast).toFixed(3)})`);
  if (Math.abs(color.saturation - 1) > 0.001) p.push(`saturate(${(+color.saturation).toFixed(3)})`);
  if (Math.abs(color.gamma - 1) > 0.001)
    // ffmpeg eq gamma>1 brightens midtones; CSS has no gamma primitive, so
    // approximate with brightness in the SAME direction (not 1/gamma, which
    // would invert it) at a gentle magnitude
    p.push(`brightness(${(1 + (color.gamma - 1) * 0.5).toFixed(3)})`);
  const warmth = (color.temperature - 6500) / 3000;
  if (warmth > 0.02) p.push(`sepia(${Math.min(warmth * 0.5, 0.4).toFixed(3)}) saturate(1.05)`);
  else if (warmth < -0.02) p.push(`hue-rotate(${(warmth * 14).toFixed(1)}deg)`);
  return p.join(" ");
}
function clipUnderPlayhead() {
  return outToSrc(state.playhead)?.clip || null;
}
let lastMonitorFilter = "";
function applyMonitorGrade() {
  const clip = clipUnderPlayhead();
  let color = clip ? clip.color : null;
  if (previewOverride && clip && clip.id === previewOverride.clipId)
    color = previewOverride.values;         // show the live drag on its clip
  const f = cssFilterFor(color);
  if (f !== lastMonitorFilter) { pv().style.filter = f; lastMonitorFilter = f; }
}

function primaryTrack() {
  const tracks = state.data?.sequence?.tracks || [];
  return tracks.find((t) => t.kind === "video" && t.clips.length && !t.muted)
    || tracks.find((t) => t.kind === "audio" && t.clips.length) || null;
}
function outToSrc(t) {
  const track = primaryTrack();
  if (!track) return null;
  for (const c of track.clips)
    if (t >= c.start_s && t < c.start_s + c.duration_s)
      return { src: c.in_point_s + (t - c.start_s), clip: c };
  return null;
}
function srcToOut(ct) {
  const track = primaryTrack();
  if (!track) return null;
  for (const c of track.clips) {
    const end = c.in_point_s + c.duration_s;
    if (ct >= c.in_point_s - 0.02 && ct < end - 0.005)
      return c.start_s + Math.max(ct - c.in_point_s, 0);
  }
  return null;
}
function nextClipAfterSrc(ct) {
  const track = primaryTrack();
  if (!track) return null;
  let best = null;
  for (const c of track.clips)
    if (c.in_point_s >= ct - 0.005 && (!best || c.in_point_s < best.in_point_s)) best = c;
  return best;
}

function seekOut(t) {
  t = Math.min(Math.max(t, 0), seqDuration());
  state.playhead = t;
  const m = outToSrc(t);
  if (m && currentMedia) pv().currentTime = m.src;
  movePlayhead();
  updateTC();
  applyMonitorGrade();
}
function movePlayhead() {
  if (phEl) phEl.style.left = LANE_W + state.playhead * state.scale + "px";
}
function updateTC() {
  $("#tcCur").textContent = tc(state.playhead);
  $("#tlTc").textContent = tc(state.playhead);
  $("#tcDur").textContent = tc(seqDuration());
  $("#tcIO").textContent =
    state.inPoint !== null && state.outPoint !== null
      ? `{ ${tc(state.inPoint)} → ${tc(state.outPoint)} }`
      : state.inPoint !== null ? `{ ${tc(state.inPoint)} → …`
      : state.outPoint !== null ? `… → ${tc(state.outPoint)} }` : "";
}

function markIn() {
  state.inPoint = state.playhead;
  if (state.outPoint !== null && state.outPoint <= state.inPoint) state.outPoint = null;
  renderTimeline(); updateTC(); flash(`in ${tc(state.inPoint)}`);
}
function markOut() {
  state.outPoint = state.playhead;
  if (state.inPoint !== null && state.inPoint >= state.outPoint) state.inPoint = null;
  renderTimeline(); updateTC(); flash(`out ${tc(state.outPoint)}`);
}
function clearInOut() {
  if (state.inPoint === null && state.outPoint === null) return;
  state.inPoint = state.outPoint = null;
  renderTimeline(); updateTC(); flash("in/out cleared");
}

let rafId = null;
// The cut-jumping sync runs from BOTH the rAF loop (smooth while the tab is
// visible) and the video's timeupdate event (rAF suspends in hidden tabs;
// without the event path, playback would sail straight through the cuts).
function syncFromVideo(video) {
  const out = srcToOut(video.currentTime);
  if (out === null) {
    const nxt = nextClipAfterSrc(video.currentTime);
    if (nxt) video.currentTime = nxt.in_point_s + 0.01;
    else { video.pause(); seekOut(seqDuration()); syncPlayGlyph(); }
  } else {
    state.playhead = out;
    movePlayhead();
    updateTC();
    applyMonitorGrade();
  }
}
let scopeFrame = 0;
function playbackTick() {
  const video = pv();
  if (video.paused || video.ended) { rafId = null; syncPlayGlyph(); return; }
  syncFromVideo(video);
  updateMeter();
  if ((scopeFrame++ & 3) === 0) updateScopes();  // every 4th frame — cheap
  rafId = requestAnimationFrame(playbackTick);
}
function togglePlay() {
  if (!currentMedia) { flash("no previewable source", true); return; }
  const video = pv();
  if (video.paused) {
    initMeter();                       // user gesture — safe to build audio graph
    if (outToSrc(state.playhead) === null) {
      const track = primaryTrack();
      if (track?.clips.length) seekOut(track.clips[0].start_s);
    } else seekOut(state.playhead);
    video.playbackRate = SPEEDS[state.speedIdx];
    video.play().catch((e) => flash("playback blocked: " + e.message, true));
    if (!rafId) rafId = requestAnimationFrame(playbackTick);
  } else video.pause();
  syncPlayGlyph();
}
function syncPlayGlyph() { $("#tPlay").innerHTML = ic(pv().paused ? "play" : "pause"); }
function cycleSpeed() {
  state.speedIdx = (state.speedIdx + 1) % SPEEDS.length;
  pv().playbackRate = SPEEDS[state.speedIdx];
  $("#tSpeed").textContent = SPEEDS[state.speedIdx] + "×";
}
function stepFrame(dir) {
  pv().pause(); syncPlayGlyph();
  seekOut(state.playhead + dir / seqFps());
}

// -------------------------------------------------------- audio meters
// Premiere's timeline meters: a WebAudio tap on the program video element.
// Built lazily on the first play gesture; failure degrades to idle bars.
let meterAnalysers = null, meterArming = false;
const meterBuf = new Uint8Array(512);
function initMeter() {
  // createMediaElementSource permanently reroutes the element's audio, so
  // never tap the video until the context is confirmed RUNNING — a stuck
  // context would otherwise silence playback entirely. Until then we
  // retry on each play gesture.
  if (meterAnalysers !== null || meterArming || !window.AudioContext) return;
  meterArming = true;
  const ctx = new AudioContext();
  const arm = () => {
    try {
      const src = ctx.createMediaElementSource(pv());
      const split = ctx.createChannelSplitter(2);
      const mk = () => { const a = ctx.createAnalyser(); a.fftSize = 512; return a; };
      meterAnalysers = [mk(), mk()];
      src.connect(split);
      split.connect(meterAnalysers[0], 0);
      split.connect(meterAnalysers[1], 1);
      src.connect(ctx.destination);        // keep the audio path intact
    } catch (e) { meterAnalysers = false; } // tapped and failed — stay idle
  };
  const done = () => { meterArming = false; };
  if (ctx.state === "running") { arm(); done(); }
  else ctx.resume().then(
    () => { if (ctx.state === "running") arm(); else ctx.close(); done(); },
    () => { ctx.close(); done(); });
}
function updateMeter() {
  if (!meterAnalysers) return;
  meterAnalysers.forEach((an, i) => {
    an.getByteTimeDomainData(meterBuf);
    let peak = 0;
    for (let j = 0; j < meterBuf.length; j++)
      peak = Math.max(peak, Math.abs(meterBuf[j] - 128) / 128);
    const db = 20 * Math.log10(peak || 1e-4);            // ~-48..0 dBFS
    const pct = Math.min(Math.max((db + 48) / 48, 0), 1) * 100;
    $(i === 0 ? "#meterL" : "#meterR").style.height = (100 - pct) + "%";
  });
}
function resetMeter() {
  $("#meterL").style.height = "100%";
  $("#meterR").style.height = "100%";
}

// ------------------------------------------------------- video scopes
// A Lumetri-style read-only scopes panel: sample the program monitor's
// current frame into a small offscreen canvas, then draw a luma+RGB
// histogram and a luma waveform. Same-origin media, so pixels are readable.
const SCOPE_W = 160, SCOPE_H = 90;
let scopeCanvas = null;
function scopesVisible() {
  return state.ws === "edit" && $("#pane-scopes").style.display !== "none";
}
function sampleFrame() {
  const v = pv();
  if (!currentMedia || v.readyState < 2 || v.videoWidth === 0) return null;
  if (!scopeCanvas) {
    scopeCanvas = document.createElement("canvas");
    scopeCanvas.width = SCOPE_W; scopeCanvas.height = SCOPE_H;
  }
  const ctx = scopeCanvas.getContext("2d", { willReadFrequently: true });
  try {
    // sample the GRADED image (the monitor's CSS filter) so the scopes
    // read what the viewer sees, not the raw source — canvas 2D `filter`
    // applies the same filter string to drawImage
    ctx.filter = pv().style.filter || "none";
    ctx.drawImage(v, 0, 0, SCOPE_W, SCOPE_H);
    ctx.filter = "none";
    return ctx.getImageData(0, 0, SCOPE_W, SCOPE_H).data;
  } catch (e) { return null; }  // decode not ready — skip this frame
}
function drawHistogram(px) {
  const cv = $("#scopeHist"), ctx = cv.getContext("2d");
  const W = cv.width, H = cv.height;
  ctx.clearRect(0, 0, W, H);
  const rH = new Float32Array(256), gH = new Float32Array(256),
    bH = new Float32Array(256), lH = new Float32Array(256);
  for (let i = 0; i < px.length; i += 4) {
    const r = px[i], g = px[i + 1], b = px[i + 2];
    rH[r]++; gH[g]++; bH[b]++;
    lH[(0.2126 * r + 0.7152 * g + 0.0722 * b) | 0]++;
  }
  let peak = 1;
  for (let i = 0; i < 256; i++)
    peak = Math.max(peak, rH[i], gH[i], bH[i], lH[i]);
  const plot = (hist, style, comp) => {
    ctx.globalCompositeOperation = comp;
    ctx.fillStyle = style;
    for (let i = 0; i < 256; i++) {
      const h = (hist[i] / peak) * (H - 2);
      if (h > 0) ctx.fillRect((i / 255) * (W - 1), H - h, W / 256 + 0.6, h);
    }
  };
  plot(rH, "rgba(230,70,70,.75)", "lighter");
  plot(gH, "rgba(70,210,110,.75)", "lighter");
  plot(bH, "rgba(80,130,240,.8)", "lighter");
  ctx.globalCompositeOperation = "source-over";
  ctx.strokeStyle = "rgba(230,230,230,.55)";
  ctx.beginPath();
  for (let i = 0; i < 256; i++) {
    const x = (i / 255) * (W - 1), y = H - (lH[i] / peak) * (H - 2);
    i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
  }
  ctx.stroke();
}
function drawWaveform(px) {
  const cv = $("#scopeWave"), ctx = cv.getContext("2d");
  const W = cv.width, H = cv.height;
  ctx.clearRect(0, 0, W, H);
  const img = ctx.createImageData(W, H);
  const colScale = W / SCOPE_W;
  for (let y = 0; y < SCOPE_H; y++) {
    for (let x = 0; x < SCOPE_W; x++) {
      const i = (y * SCOPE_W + x) * 4;
      const luma = 0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2];
      const cx = (x * colScale) | 0;
      const cy = (H - 1) - ((luma / 255) * (H - 1)) | 0;  // bright = top
      const di = (cy * W + cx) * 4;
      img.data[di] = Math.min(255, img.data[di] + 90);
      img.data[di + 1] = Math.min(255, img.data[di + 1] + 220);
      img.data[di + 2] = Math.min(255, img.data[di + 2] + 120);
      img.data[di + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
}
function updateScopes() {
  if (!scopesVisible()) return;
  const px = sampleFrame();
  $("#scopeEmpty").style.display = px ? "none" : "block";
  if (!px) return;
  drawHistogram(px);
  drawWaveform(px);
}

// ---------------------------------------------------------------- actions
function splitSelected() {
  const sel = state.selClip && clipById(state.selClip);
  if (!sel) return flash("select a clip first", true);
  const c = sel.clip;
  if (state.playhead <= c.start_s || state.playhead >= c.start_s + c.duration_s)
    return flash("move the playhead inside the selected clip", true);
  edit("split", { track_id: sel.track.id, clip_id: c.id, at_s: state.playhead });
}
function cutSelectedWords() {
  if (!state.selWords.size) return flash("select transcript words first", true);
  const indices = [...state.selWords];
  state.selWords.clear();
  edit("cut_words", { indices });
}
function dragClip(node, c, track) {
  node.addEventListener("mousedown", (ev) => {
    if (ev.button !== 0 || state.tool !== "select") return;
    ev.preventDefault();
    const startX = ev.clientX, origStart = c.start_s;
    let moved = false;
    node.classList.add("dragging");
    // snap either edge of the moving clip to nearby targets
    const snapStart = (raw) => {
      const s1 = snapT(raw, c.id);                       // leading edge
      if (s1 !== raw) return s1;
      const s2 = snapT(raw + c.duration_s, c.id);        // trailing edge
      return s2 !== raw + c.duration_s ? s2 - c.duration_s : raw;
    };
    const onMove = (e) => {
      moved = true;
      const raw = Math.max(0, origStart + (e.clientX - startX) / state.scale);
      node.style.left = LANE_W + Math.max(0, snapStart(raw)) * state.scale + "px";
    };
    const onUp = (e) => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      node.classList.remove("dragging");
      if (!moved) return;
      const raw = Math.max(0, origStart + (e.clientX - startX) / state.scale);
      const snapped = Math.max(0, snapStart(raw));
      const target = snapped === raw ? Math.round(raw * 10) / 10 : snapped;
      if (Math.abs(target - origStart) < 0.001) return renderTimeline();
      edit("move", { track_id: track.id, clip_id: c.id, start_s: +target.toFixed(4) });
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  });
}
function setZoom(v) { state.scale = Math.max(8, Math.min(240, v)); renderTimeline(); }
function setTool(tool) {
  state.tool = tool;
  $("#toolSelect").classList.toggle("active", tool === "select");
  $("#toolRazor").classList.toggle("active", tool === "razor");
  $("#tlScroll").classList.toggle("razor", tool === "razor");
}

// -------------------------------------------------------- media previews
const peaksCache = {};
function getPeaks(assetId) {
  if (!peaksCache[assetId]) {
    peaksCache[assetId] = fetch(`/api/peaks/${assetId}`)
      .then((r) => (r.ok ? r.json() : null)).catch(() => null);
  }
  return peaksCache[assetId];
}
function waveCanvas(c, assetId, widthPx) {
  const cv = el("canvas", "wave-full");
  cv.width = Math.max(Math.round(widthPx), 8);
  cv.height = 44;
  getPeaks(assetId).then((d) => {
    if (!d || !cv.isConnected) return;
    const ctx = cv.getContext("2d");
    ctx.fillStyle = "rgba(255,255,255,0.85)";
    const start = c.in_point_s * d.per_second;
    const span = c.duration_s * d.per_second;
    for (let x = 0; x < cv.width; x++) {
      const v = (d.peaks[Math.floor(start + (span * x) / cv.width)] || 0) / 100;
      const h = Math.max(v * cv.height * 0.92, 1);
      ctx.fillRect(x, (cv.height - h) / 2, 1, h);
    }
  });
  return cv;
}
function thumbStrip(c, assetId, meta) {
  const strip = el("div", "thumbs");
  const interval = meta.thumb_interval_s || 1;
  const first = Math.max(Math.floor(c.in_point_s / interval) + 1, 1);
  const last = Math.min(Math.ceil((c.in_point_s + c.duration_s) / interval) + 1, meta.thumbs);
  for (let n = first; n <= last && n - first < 120; n++) {
    const img = document.createElement("img");
    img.src = `/thumb/${assetId}/${n}`;
    img.style.left = ((n - 1) * interval - c.in_point_s) * state.scale + "px";
    img.style.width = Math.ceil(interval * state.scale) + "px";
    img.onerror = () => img.remove();
    strip.appendChild(img);
  }
  return strip;
}

// ---------------------------------------------------------------- copilot
function switchTab(name) {
  document.querySelectorAll(".tab").forEach((t) => {
    const on = t.dataset.tab === name;
    t.classList.toggle("active", on);
    t.setAttribute("aria-selected", on ? "true" : "false");
  });
  $("#pane-copilot").style.display = name === "copilot" ? "flex" : "none";
  $("#pane-inspector").style.display = name === "inspector" ? "block" : "none";
  $("#pane-scopes").style.display = name === "scopes" ? "flex" : "none";
  $("#pane-renders").style.display = name === "renders" ? "flex" : "none";
  if (name === "renders") refreshJobs();
  if (name === "scopes") updateScopes();
}
function renderChangesets(list, opts = {}) {
  const box = $("#changesets");
  box.innerHTML = "";
  if (opts.thinking) {
    const t = el("div", "thinking");
    t.appendChild(el("div", "spin"));
    t.appendChild(el("span", null, opts.thinking));
    box.appendChild(t);
    return;
  }
  if (!list || !list.length) {
    box.appendChild(el("div", "empty", opts.empty || "Nothing to change — this timeline looks clean."));
    return;
  }
  list.forEach((cs) => box.appendChild(changesetCard(cs)));
}
function changesetCard(cs) {
  const card = el("div", "cs");
  const title = el("div", "cs-title");
  title.append(cs.title);
  title.appendChild(el("span", `cs-kind ${cs.kind}`, cs.kind));
  card.appendChild(title);
  const ul = el("ul", "cs-effects");
  (cs.preview.effects || []).forEach((e) => ul.appendChild(el("li", null, e)));
  card.appendChild(ul);
  const actions = el("div", "cs-actions");
  const applyBtn = el("button", "btn primary", "Apply");
  applyBtn.onclick = () => applyChangeset(cs.id);
  const dismiss = el("button", "btn", "Dismiss");
  dismiss.onclick = () => rejectChangeset(cs.id);
  actions.append(applyBtn, dismiss);
  card.appendChild(actions);
  return card;
}
async function suggest() {
  switchTab("copilot");
  renderChangesets(null, { thinking: "analyzing the timeline…" });
  try {
    const out = await api("/api/suggest", {});
    apply_(out);
    state.changesets = out.changesets || [];
    renderChangesets(state.changesets, { empty: "No issues found — clean timeline." });
  } catch (e) { flash(e.message, true); renderChangesets([]); }
}
async function ask() {
  const req = $("#askInput").value.trim();
  if (!req) return;
  switchTab("copilot");
  renderChangesets(null, { thinking: "the copilot is planning your edit…" });
  try {
    const out = await api("/api/intent", { request: req });
    apply_(out);
    state.changesets = out.changeset ? [out.changeset] : [];
    renderChangesets(state.changesets, { empty: out.message || "The copilot found nothing to change." });
    $("#askInput").value = "";
  } catch (e) { flash(e.message, true); renderChangesets([]); }
}
async function applyChangeset(id) {
  try { actOnChangeset(id, await api("/api/changeset/apply", { id })); }
  catch (e) { flash(e.message, true); }
}
async function rejectChangeset(id) {
  try { actOnChangeset(id, await api("/api/changeset/reject", { id })); }
  catch (e) { flash(e.message, true); }
}
function actOnChangeset(id, data) {
  apply_(data);
  state.changesets = (state.changesets || []).filter((c) => c.id !== id);
  renderChangesets(state.changesets, { empty: "All suggestions handled. Re-analyze anytime." });
}

// ---------------------------------------------------------- render queue
let jobsTimer = null;
let lastJobs = [];
async function startRender() {
  const body = {
    preset: $("#renderPreset").value || null,
    captions: $("#renderCaptions").value,
  };
  if ($("#renderRange").value === "io") {
    if (state.inPoint === null || state.outPoint === null)
      return flash("set in and out points first (I / O keys)", true);
    body.t0_s = state.inPoint;
    body.t1_s = state.outPoint;
  }
  try {
    const out = await api("/api/render", body);
    apply_(out);
    switchTab("renders");
  } catch (e) { flash(e.message, true); }
}
async function refreshJobs() {
  try {
    const d = await api("/api/jobs");
    lastJobs = d.jobs;
    renderJobs(d.jobs);
    updateRenderBadge(d.renders);
    if (state.ws === "clips") renderClipsGrid();
    clearTimeout(jobsTimer);
    if (d.renders.active > 0) jobsTimer = setTimeout(refreshJobs, 2000);
  } catch (e) { /* polling is best-effort */ }
}
function renderJobs(list) {
  const box = $("#jobs");
  box.innerHTML = "";
  if (!list.length) {
    box.appendChild(el("div", "empty",
      "No renders yet. The editor stays fully usable while renders run — each job works from a snapshot."));
    return;
  }
  list.forEach((j) => {
    const card = el("div", "job");
    const head = el("div", "job-head");
    head.appendChild(el("span", null, j.output.split(/[\\/]/).pop()));
    head.appendChild(el("span", `st ${j.status}`, j.status));
    card.appendChild(head);
    if (j.result) {
      card.appendChild(el("div", "job-out",
        `${j.result.duration_s.toFixed(2)}s · ${j.result.segments} segment(s)` +
        (j.result.transitions ? ` · ${j.result.transitions} crossfade(s)` : "") +
        (j.result.encoder ? ` · ${j.result.encoder}` : "")));
    }
    if (j.error) card.appendChild(el("div", "job-out", `error: ${j.error}`));
    if (j.log.length) card.appendChild(el("div", "job-log", j.log.join("\n")));
    box.appendChild(card);
  });
}
function updateRenderBadge(r) {
  const b = $("#renderBadge");
  b.style.display = r && r.active > 0 ? "" : "none";
  if (r) b.textContent = r.active;
}

// ------------------------------------------------------- clips workspace
function switchWorkspace(ws) {
  state.ws = ws;
  document.querySelectorAll(".ws-tab").forEach((t) => {
    const on = t.dataset.ws === ws;
    t.classList.toggle("active", on);
    t.setAttribute("aria-selected", on ? "true" : "false");
  });
  $("#ws-edit").style.display = ws === "edit" ? "flex" : "none";
  $("#ws-clips").style.display = ws === "clips" ? "flex" : "none";
  if (ws === "clips" && !pv().paused) togglePlay();
}
async function analyzeClips() {
  const grid = $("#clipsGrid");
  grid.innerHTML = "";
  const t = el("div", "thinking");
  t.appendChild(el("div", "spin"));
  t.appendChild(el("span", null, "scoring candidate moments…"));
  grid.appendChild(t);
  try {
    const out = await api("/api/clips/analyze", {
      count: +$("#clipCount").value || 6,
      min_s: +$("#clipMin").value || 15,
      max_s: +$("#clipMax").value || 60,
      query: $("#clipQuery").value.trim(),
    });
    apply_(out);
    state.clips = out.clips || [];
    renderClipsGrid();
  } catch (e) {
    flash(e.message, true);
    grid.innerHTML = "";
    grid.appendChild(el("div", "empty big", e.message));
  }
}
function clipKey(c) { return `${c.t0_s}-${c.t1_s}`; }
function renderClipsGrid() {
  const grid = $("#clipsGrid");
  grid.innerHTML = "";
  if (!state.clips.length) {
    grid.appendChild(el("div", "empty big",
      "Click Find clips to scan the timeline for short-form moments."));
    return;
  }
  state.clips.forEach((c) => grid.appendChild(clipCard(c)));
}
function scoreRing(score) {
  const cls = score >= 70 ? "hi" : score >= 45 ? "mid" : "low";
  const ring = el("div", `ring ${cls}`);
  const R = 20, C = 2 * Math.PI * R;
  ring.innerHTML =
    `<svg width="46" height="46" viewBox="0 0 46 46">
      <circle class="ring-bg" cx="23" cy="23" r="${R}" fill="none" stroke-width="4"/>
      <circle class="ring-val" cx="23" cy="23" r="${R}" fill="none" stroke-width="4"
        stroke-dasharray="${C.toFixed(1)}"
        stroke-dashoffset="${(C * (1 - score / 100)).toFixed(1)}"/>
    </svg>`;
  ring.appendChild(el("div", "ring-num", String(score)));
  return ring;
}
function clipThumb(c) {
  // Opus-style 9:16 poster: the cached thumbnail nearest the clip's start,
  // mapped through the edit (timeline t0 -> source time)
  const aid = state.data?.media_asset;
  const meta = aid && state.data.assets?.[aid];
  if (!meta || !meta.thumbs) return null;
  const src = outToSrc(Math.min(c.t0_s + 0.5, c.t1_s))?.src ?? c.t0_s;
  const n = Math.min(Math.max(Math.floor(src / (meta.thumb_interval_s || 1)) + 1, 1),
    meta.thumbs);
  const box = el("div", "cc-thumb");
  const img = document.createElement("img");
  img.src = `/thumb/${aid}/${n}`;
  img.onerror = () => box.remove();
  box.appendChild(img);
  box.appendChild(el("span", "cc-dur", `${c.duration_s.toFixed(0)}s`));
  return box;
}

// The virality-score breakdown: one labelled meter per driver, so the score
// is explainable ("why did this rank?") instead of a black box.
const FACTOR_LABELS = { hook: "Hook", emotion: "Emotion", pace: "Pace",
  length: "Length", loop: "Loop", topic: "Topic", llm: "AI" };
const FACTOR_ORDER = ["hook", "emotion", "pace", "length", "loop", "topic", "llm"];
function factorBars(factors) {
  const wrap = el("div", "cc-factors");
  FACTOR_ORDER.filter((k) => k in factors).forEach((k) => {
    const v = factors[k];
    const row = el("div", "fbar");
    row.appendChild(el("span", "fbar-k", FACTOR_LABELS[k]));
    const track = el("div", "fbar-track");
    const fill = el("div", "fbar-fill " + (v >= 66 ? "hi" : v >= 40 ? "mid" : "low"));
    fill.style.width = v + "%";
    track.appendChild(fill);
    row.appendChild(track);
    row.appendChild(el("span", "fbar-v", v));
    wrap.appendChild(row);
  });
  return wrap;
}

function clipCard(c) {
  const card = el("div", "clip-card");
  const thumb = clipThumb(c);
  if (thumb) card.appendChild(thumb);
  const main = el("div", "cc-main");
  card.appendChild(main);
  const top = el("div", "cc-top");
  top.appendChild(scoreRing(c.display_score));
  const meta = el("div", "cc-meta");
  meta.appendChild(el("div", "cc-title", c.title || "Untitled moment"));
  meta.appendChild(el("div", "cc-range",
    `${tc(c.t0_s)} → ${tc(c.t1_s)} · ${c.duration_s.toFixed(1)}s`));
  top.appendChild(meta);
  main.appendChild(top);
  const text = el("div", "cc-text");
  const words = (c.text || "").split(" ");
  text.appendChild(el("span", "hook", words.slice(0, 7).join(" ") + " "));
  text.append(words.slice(7).join(" "));
  main.appendChild(text);
  if (c.factors) main.appendChild(factorBars(c.factors));
  if (c.reasons?.length) {
    const tags = el("div", "cc-tags");
    c.reasons.forEach((r) => tags.appendChild(el("span", "tag", r)));
    main.appendChild(tags);
  }
  const actions = el("div", "cc-actions");
  const jobId = state.clipJobs[clipKey(c)];
  const job = jobId && lastJobs.find((j) => j.id === jobId);
  if (job) {
    actions.appendChild(el("span", `st ${job.status}`, job.status));
    if (job.status === "done" && job.result) {
      actions.appendChild(el("span", "cc-status",
        `${job.result.duration_s.toFixed(1)}s · ${job.result.encoder || ""}`));
    }
    if (job.status === "failed") {
      actions.appendChild(el("span", "cc-status", job.error || "failed"));
    }
  }
  if (!job || job.status === "failed") {
    const btn = el("button", "btn opus");
    btn.innerHTML = ic("export") + "<span>Export</span>";
    btn.onclick = () => exportClip(c);
    actions.appendChild(btn);
  }
  const jump = el("button", "btn", "Jump to");
  jump.onclick = () => { switchWorkspace("edit"); seekOut(c.t0_s); };
  actions.appendChild(jump);
  main.appendChild(actions);
  return card;
}
async function exportClip(c) {
  try {
    const out = await api("/api/clips/export", {
      t0_s: c.t0_s, t1_s: c.t1_s,
      preset: $("#clipPreset").value,
      captions: $("#clipCaptions").value,
    });
    state.clipJobs[clipKey(c)] = out.job.id;
    apply_(out);
    refreshJobs();
  } catch (e) { flash(e.message, true); }
}

// ------------------------------------------------------ resizable layout
function initDividers() {
  const left = document.querySelector(".panel.left");
  const savedW = localStorage.getItem("vf.leftw");
  if (savedW) left.style.flex = `0 0 ${savedW}px`;
  $("#panelDivider").onmousedown = (e) => {
    e.preventDefault();
    const move = (ev) => {
      const w = Math.min(Math.max(ev.clientX - left.getBoundingClientRect().left, 240),
        window.innerWidth - 700);
      left.style.flex = `0 0 ${w}px`;
      localStorage.setItem("vf.leftw", Math.round(w));
    };
    const up = () => {
      document.removeEventListener("mousemove", move);
      document.removeEventListener("mouseup", up);
    };
    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
  };
  const tl = document.querySelector(".timeline");
  const savedH = localStorage.getItem("vf.tlh");
  if (savedH) tl.style.height = savedH + "px";
  $("#tlDivider").onmousedown = (e) => {
    e.preventDefault();
    const move = (ev) => {
      const h = Math.min(Math.max(window.innerHeight - ev.clientY - 24, 150),
        Math.round(window.innerHeight * 0.7));
      tl.style.height = h + "px";
      localStorage.setItem("vf.tlh", h);
    };
    const up = () => {
      document.removeEventListener("mousemove", move);
      document.removeEventListener("mouseup", up);
    };
    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
  };
}
let saveTimer;
function pulseSaved(rev) {
  const s = $("#saveState");
  s.textContent = `journaled · rev ${rev}`;
  s.classList.add("pulse");
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => s.classList.remove("pulse"), 900);
}

// ---------------------------------------------------------------- palette
const COMMANDS = [
  { ic: "play", name: "Play / Pause", desc: "Space", run: togglePlay },
  { ic: "sparkle", name: "Find clips", desc: "clips workspace", run: () => { switchWorkspace("clips"); analyzeClips(); } },
  { ic: "scissors", name: "Remove filler words", desc: "um, uh, er…", run: () => edit("remove_fillers") },
  { ic: "gapclose", name: "Tighten silences", desc: "close long pauses", run: () => edit("tighten_silences") },
  { ic: "backspace", name: "Cut selected words", desc: "Del", run: cutSelectedWords },
  { ic: "split", name: "Split clip at playhead", desc: "S", run: splitSelected },
  { ic: "xfade", name: "Add crossfade (selected clip)", desc: "0.5s fade into next", run: () => {
    const sel = state.selClip && clipById(state.selClip);
    if (!sel) return flash("select a clip first", true);
    edit("set_transition", { track_id: sel.track.id, clip_id: sel.clip.id,
      kind: "fade", duration_s: 0.5 });
  } },
  { ic: "razor", name: "Razor tool", desc: "C", run: () => setTool("razor") },
  { ic: "cursor", name: "Selection tool", desc: "V", run: () => setTool("select") },
  { ic: "markin", name: "Mark in at playhead", desc: "I", run: markIn },
  { ic: "markout", name: "Mark out at playhead", desc: "O", run: markOut },
  { ic: "x", name: "Clear in/out", desc: "X", run: clearInOut },
  { ic: "magnet", name: "Toggle snapping", desc: "N", run: () => setSnap(!state.snap) },
  { ic: "link", name: "Toggle linked selection (A/V)", desc: "edit tracks together", run: () => setLinked(!state.linkedSel) },
  { ic: "undo", name: "Undo", desc: "Ctrl+Z", run: undo },
  { ic: "redo", name: "Redo", desc: "Ctrl+Shift+Z", run: redo },
  { ic: "zoomin", name: "Zoom in", desc: "+", run: () => setZoom(state.scale * 1.3) },
  { ic: "zoomout", name: "Zoom out", desc: "-", run: () => setZoom(state.scale / 1.3) },
];
function allCommands() {
  const plugin = (state.data?.plugin_commands || []).map((c) => ({
    ic: "plugin", name: c.title, desc: "plugin", run: () => runPluginCommand(c),
  }));
  return COMMANDS.concat(plugin);
}
async function runPluginCommand(cmd) {
  if (cmd.kind === "edit") return edit(cmd.target, cmd.params || {});
  switchTab("copilot");
  renderChangesets(null, { thinking: `preparing ${cmd.title}…` });
  try {
    const out = await api("/api/intent_direct", { name: cmd.target, params: cmd.params || {} });
    apply_(out);
    state.changesets = out.changeset ? [out.changeset] : [];
    renderChangesets(state.changesets, { empty: out.message || "Nothing to change." });
  } catch (e) { flash(e.message, true); renderChangesets([]); }
}
let palIndex = 0;
function openPalette() {
  $("#overlay").classList.add("open");
  const inp = $("#palInput"); inp.value = ""; inp.focus();
  palIndex = 0; renderPalette("");
}
function closePalette() { $("#overlay").classList.remove("open"); }
function paletteMatches(q) {
  q = q.toLowerCase();
  return allCommands().filter((c) => c.name.toLowerCase().includes(q));
}
function renderPalette(q) {
  const box = $("#palResults"); box.innerHTML = "";
  const items = paletteMatches(q);
  palIndex = Math.min(palIndex, Math.max(0, items.length - 1));
  items.forEach((c, i) => {
    const it = el("div", "item" + (i === palIndex ? " active" : ""));
    const icEl = el("span", "ic");
    if (ICONS[c.ic]) icEl.innerHTML = ic(c.ic, 14);
    else icEl.textContent = c.ic;
    it.appendChild(icEl);
    it.appendChild(el("span", null, c.name));
    it.appendChild(el("span", "desc", c.desc));
    it.onclick = () => { closePalette(); c.run(); };
    box.appendChild(it);
  });
}

// ---------------------------------------------------------------- util
let flashTimer;
function flash(msg, isErr) {
  const m = $("#msg");
  m.textContent = msg;
  m.style.color = isErr ? "var(--danger)" : "var(--accent)";
  m.style.opacity = 1;
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => (m.style.opacity = 0), 2600);
}

// ---------------------------------------------------------------- wiring
function inTextInput(e) {
  return ["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName);
}
function wire() {
  // real icons on every control — no emoji/dingbat glyphs anywhere
  setIcon("#undoBtn", "undo");
  setIcon("#redoBtn", "redo");
  setIcon("#fillersBtn", "scissors", "Fillers");
  setIcon("#silencesBtn", "gapclose", "Silences");
  setIcon("#cutBtn", "backspace");
  setIcon("#tMarkIn", "markin");
  setIcon("#tStart", "tostart");
  setIcon("#tBack", "stepback");
  setIcon("#tPlay", "play");
  setIcon("#tFwd", "stepfwd");
  setIcon("#tEnd", "toend");
  setIcon("#tMarkOut", "markout");
  setIcon("#toolSelect", "cursor");
  setIcon("#toolRazor", "razor");
  setIcon("#splitBtn", "split");
  setIcon("#snapBtn", "magnet");
  setIcon("#linkBtn", "link");
  setIcon("#suggestBtn", "sparkle", "Analyze timeline");
  setIcon("#renderBtn", "export", "Export in background");
  setIcon("#clipAnalyzeBtn", "sparkle", "Get clips");
  setIcon("#tabCopilot", "sparkle", "Copilot");
  $("#palBtn").innerHTML = ic("search") + '<span class="kbd">Ctrl K</span>';
  $("#palBtn").onclick = openPalette;

  $("#undoBtn").onclick = undo;
  $("#redoBtn").onclick = redo;
  $("#fillersBtn").onclick = () => edit("remove_fillers");
  $("#silencesBtn").onclick = () => edit("tighten_silences");
  $("#splitBtn").onclick = splitSelected;
  $("#cutBtn").onclick = cutSelectedWords;
  $("#zoomIn").onclick = () => setZoom(state.scale * 1.3);
  $("#zoomOut").onclick = () => setZoom(state.scale / 1.3);
  $("#toolSelect").onclick = () => setTool("select");
  $("#toolRazor").onclick = () => setTool("razor");

  $("#tPlay").onclick = togglePlay;
  $("#tStart").onclick = () => seekOut(0);
  $("#tEnd").onclick = () => seekOut(seqDuration());
  $("#tBack").onclick = () => stepFrame(-1);
  $("#tFwd").onclick = () => stepFrame(1);
  $("#tSpeed").onclick = cycleSpeed;
  $("#tMarkIn").onclick = markIn;
  $("#tMarkOut").onclick = markOut;
  $("#snapBtn").onclick = () => setSnap(!state.snap);
  setSnap(state.snap);
  $("#linkBtn").onclick = () => setLinked(!state.linkedSel);
  setLinked(state.linkedSel, false);
  pv().addEventListener("pause", () => { syncPlayGlyph(); resetMeter(); });
  pv().addEventListener("play", () => {
    syncPlayGlyph();
    if (!rafId) rafId = requestAnimationFrame(playbackTick);
  });
  pv().addEventListener("timeupdate", () => {
    const video = pv();
    if (!video.paused && !video.ended) { syncFromVideo(video); updateMeter(); }
  });
  pv().addEventListener("ended", () => { seekOut(seqDuration()); syncPlayGlyph(); resetMeter(); });
  pv().addEventListener("seeked", updateScopes);  // refresh scopes after a scrub

  $("#suggestBtn").onclick = suggest;
  $("#askBtn").onclick = ask;
  $("#askInput").onkeydown = (e) => { if (e.key === "Enter") ask(); };
  document.querySelectorAll(".tab").forEach((t) => t.onclick = () => switchTab(t.dataset.tab));
  document.querySelectorAll(".ws-tab").forEach((t) => t.onclick = () => switchWorkspace(t.dataset.ws));
  $("#renderBtn").onclick = startRender;
  $("#clipAnalyzeBtn").onclick = analyzeClips;
  initDividers();

  const inp = $("#palInput");
  inp.oninput = () => { palIndex = 0; renderPalette(inp.value); };
  inp.onkeydown = (e) => {
    const items = paletteMatches(inp.value);
    if (e.key === "ArrowDown") { palIndex = Math.min(palIndex + 1, items.length - 1); renderPalette(inp.value); e.preventDefault(); }
    else if (e.key === "ArrowUp") { palIndex = Math.max(palIndex - 1, 0); renderPalette(inp.value); e.preventDefault(); }
    else if (e.key === "Enter") { const c = items[palIndex]; closePalette(); if (c) c.run(); }
    else if (e.key === "Escape") closePalette();
  };
  $("#overlay").onclick = (e) => { if (e.target === $("#overlay")) closePalette(); };

  document.addEventListener("keydown", (e) => {
    if ($("#overlay").classList.contains("open") || inTextInput(e)) return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); }
    else if (mod && e.key.toLowerCase() === "z" && !e.shiftKey) { e.preventDefault(); undo(); }
    else if (mod && (e.key.toLowerCase() === "y" || (e.key.toLowerCase() === "z" && e.shiftKey))) { e.preventDefault(); redo(); }
    else if (e.key === " ") { e.preventDefault(); togglePlay(); }
    else if (e.key.toLowerCase() === "k" && !mod) { pv().pause(); syncPlayGlyph(); }
    else if (e.key.toLowerCase() === "l" && !mod) { pv().paused ? togglePlay() : cycleSpeed(); }
    else if (e.key.toLowerCase() === "j" && !mod) { seekOut(state.playhead - 1); }
    else if (e.key === "Delete" || e.key === "Backspace") { if (state.selWords.size) { e.preventDefault(); cutSelectedWords(); } }
    else if (e.key.toLowerCase() === "s" && !mod) { if (state.selClip) { e.preventDefault(); splitSelected(); } }
    else if (e.key.toLowerCase() === "v" && !mod) setTool("select");
    else if (e.key.toLowerCase() === "c" && !mod) setTool("razor");
    else if (e.key.toLowerCase() === "i" && !mod) markIn();
    else if (e.key.toLowerCase() === "o" && !mod) markOut();
    else if (e.key.toLowerCase() === "x" && !mod) clearInOut();
    else if (e.key.toLowerCase() === "n" && !mod) setSnap(!state.snap);
    else if (e.key === "ArrowLeft" && !mod) stepFrame(-1);
    else if (e.key === "ArrowRight" && !mod) stepFrame(1);
    else if (e.key === "Home") seekOut(0);
    else if (e.key === "End") seekOut(seqDuration());
    else if (e.key === "+" || e.key === "=") setZoom(state.scale * 1.3);
    else if (e.key === "-") setZoom(state.scale / 1.3);
    else if (e.key === "Escape") { state.selClip = null; state.selWords.clear(); render(); }
  });
}

wire();
refresh().catch((e) => flash("failed to load project: " + e.message, true));
