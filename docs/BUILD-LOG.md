# VideoForge - Build Log

The stage-by-stage narrative record, preserved verbatim when `ROADMAP.md` was
converted to the Vesper master-plan format on 2026-08-02. The roadmap is the
plan; this is the story of how each stage was actually built, including the
dated shipping notes and the exact gotchas that were only discoverable by
hitting them. Nothing here is superseded - the phase format compresses this
detail away, and it is often the only record of *why* a thing works the way it
does.

---


Destination: the AI-first professional editing suite defined in
`VISION.md`. The route is staged the way every benchmark product was
staged (Resolve: color → suite; Descript: transcript → editor); each
stage ships something usable and independently valuable, and nothing
lands untested. Stage gates are acceptance criteria, not vibes.

## S0 — Generation pipeline ✅ (shipped)

Brief → script → narration → visuals → clips → captions → assembled,
loudness-normalized MP4 + thumbnail/SEO package. Providers (LLM/TTS)
pluggable; zero-marginal-cost defaults; unit-tested; verified end-to-end.

## S1 — Document kernel ✅ (shipped)

The suite's foundation, per VISION.md:

- Document model: assets, sequences, tracks, clips, nested compositions,
  uniform keyframeable properties, effects; integer-tick (flick) time
- Typed invertible operations, deterministic replay, composite ops
- Journal: append-only op log + snapshots → autosave, crash recovery,
  full version history; Session: dispatch/undo/redo
- Edit builders: ripple delete, split; transcript surface v1 — word-cut,
  filler-word removal, silence tightening compile to op bundles
- Importer: S0 pipeline projects → kernel documents (word timings intact)

**Gate:** fuzzed op sequences replay deterministically; undo-all restores
byte-identical documents; a real S0 project imports and can be
transcript-edited. ✅

## S2 — Ingest & the transcript editor (the wedge) ✅ core shipped

The kernel pointed at *external, real footage* — the Descript×Opus
territory the suite beachheads on:

- Ingest: ffprobe stream mapping → kernel project; **faster-whisper**
  transcription (local, free; prompt-biased to keep disfluencies so
  filler removal has targets); ffmpeg silencedetect + scene-change
  detection stored on the asset
- Cuts-only renderer: kernel document → ffmpeg trim/concat, frame-
  accurate (always re-encodes); filter graph via script file so hundreds
  of segments don't hit command-line limits
- `forge` CLI: `ingest`, `transcript`, `cut --fillers/--silences/
  --phrase`, `undo`, `export`, `status`; undo survives process restarts
  (operation inverses ride in the journal)
- Verified end-to-end on real footage: whisper transcript → text cuts →
  export; an *unbiased* re-transcription of the export shows the fillers
  physically removed (45 → 42 words, zero fillers)

**Remaining before the stage fully closes:** thumbnails/waveforms
(feeds the S4 UI), multi-take spans, and the 5-minute wall-time gate
validated on a real 30-minute recording (CPU whisper is the bottleneck —
measure, then pick the default model size).

## S3 — Finishing layer ✅ core shipped

- Export presets: YouTube 1080p, vertical Shorts/Reels/TikTok (blur-pad
  aspect conversion), podcast (audio-only, -16 LUFS). NVENC auto-detected
  with libx264 fallback (and a runtime retry if the GPU encoder errors)
- Animated captions: static and **karaoke word-highlight** ASS burned
  from the *edited* transcript, timed to word boundaries; portrait
  styling for verticals
- Audio finishing: broadband denoise (`afftdn`) + loudnorm mastering to
  the preset target
- **Auto-repurposer** (`forge clips`): long-form → sentence-aligned
  candidate windows → hook heuristics (question/number/direct-address/
  contrast opener, pacing, self-containedness) → optional LLM re-rank →
  ranked, deduplicated, captioned vertical clips + manifest.json.
  Opus-Clip-class output, local and free
- Verified end-to-end: real footage → text cuts → captioned 1080×1920
  short (NVENC), and → ranked shorts with manifest

**S3 remainder — shipped 2026-07-07:**
- **Transitions**: crossfades are document data (a clip's `transition`
  property, set via the undoable `set_transitions` builder / `forge
  transitions` / the pipeline's `scene_transition` config), rendered as
  mixed xfade/acrossfade + concat chains with per-segment normalization,
  durations clamped to available media, and **caption timing compensated
  for the overlap** — verified frame-visually on a real crossfade
- **Keyframe → filtergraph compiler v1**: animated `volume` compiles to a
  per-frame ffmpeg expression (piecewise linear, honoring hold);
  `opacity` edge ramps compile to fades. Mid-clip opacity animation is
  reported, not silently dropped — it lands with the compositor (S6)
- **Render unification**: the S0 pipeline's captions and assemble stages
  are now thin clients of the kernel renderer — one renderer, two front
  doors. The pipeline gained two-pass loudnorm on the shared path, NVENC,
  and scene crossfades; the duplicate caption module is deleted
- Two-pass loudness moved into `render_cuts` itself (audio-only measure
  pass), so every kernel export masters properly, not just the pipeline

Still open from the original S3 list: DeepFilterNet as a denoise provider
upgrade (afftdn serves today).

## S4 — Desktop shell v1 ✅ core shipped

- `KernelService` — the editor API (state + dispatch + undo/redo + named
  edit builders), transport-agnostic and unit-tested; UI works in
  *seconds*, the service converts to/from ticks so JS never touches
  unsafe-large tick integers
- HTTP op-protocol (stdlib only, zero framework deps): `/api/state`,
  `/api/undo|redo`, `/api/dispatch` (raw op escape hatch), `/api/edit/<name>`
- Timeline UI (`forge serve`): track lanes with clips, ruler + playhead,
  clickable transcript, inspector, drag-to-move, split-at-playhead,
  remove-fillers / tighten-silences, journaled undo/redo, **command
  palette** (registry-driven), keyboard shortcuts, dark NLE aesthetic
- Verified live in-browser: edit round-trips UI→HTTP→service→kernel
  (fillers 45→42 words, 20.87→19.69s, rev 0→1); undo restores exactly
  (rev→2, journaled); palette + shortcuts working; no console/network errors

**Discipline held:** the shell mutates state *only* through kernel ops —
it is a pure client. A native wrapper (Tauri) would embed this same UI
and call the same service; that packaging decision is deferred until a
distributable desktop build matters (the web shell is the substrate).

**S4 remainder — shipped 2026-07-08:**
- **Media previews in clips**: per-asset audio peak envelopes (mono PCM →
  0-100 buckets, cached) drawn on canvases in audio clips; thumbnail
  strips (ffmpeg fps-sampled JPEGs, ≤60/asset, cached) tiled inside video
  clips, both windowed by each clip's in-point/duration and zoom-aware
- **Background render queue**: renders run on a document SNAPSHOT taken
  under the server lock, so editing never races an in-flight job; jobs
  carry live logs, results, and failure containment; Renders tab with
  preset/caption pickers, status polling, and an active-count badge
- **Autosave indicator** (journaled-revision pulse) and **resizable
  layout** (panel + timeline dividers, persisted to localStorage)
- Verified live in-browser: waveform pixels drawn, 24/24 thumbnails
  loaded, a shorts+karaoke render submitted from the UI completed in the
  background (3 crossfades, two-pass loudness, NVENC) with the editor live

**Premiere×Opus workspace — shipped 2026-07-10:**
- **Program monitor** (Premiere): for single-source projects the shell
  streams the source over a range-capable `/media/<asset_id>` endpoint
  (bytes served OUTSIDE the request lock — playback never blocks editing)
  and plays it *through the edit*: a source↔timeline time mapper jumps
  the `<video>` element across cut gaps in real time. Driven by both
  rAF (smooth when visible) and `timeupdate` (rAF suspends in hidden
  tabs — without the event path playback sails through the cuts).
  Honest boundary: this is a source-following preview, not the S7
  engine — multi-source/effects preview stays gated there.
- **Transport + professional timecode**: HH:MM:SS:FF at sequence fps,
  play/pause, frame stepping, speed cycling (1/1.5/2×), Space/J/K/L,
  Home/End, ←/→ frame keys
- **Track headers with M/L**: `SetTrackFlag` op (journaled, undoable,
  invertible); locked tracks reject clip mutations kernel-side
  (`_ensure_unlocked`); muted tracks are skipped by export planning and
  render dimmed in the timeline
- **Razor tool** (V/C tool switching): click a clip to split at that
  exact position; toolbar + palette + shortcuts
- **Clips workspace** (Opus): `/api/clips/analyze` scores candidate
  moments from the *edited* timeline (hooks/pacing/self-containedness →
  0-100), rendered as score-ring cards with reason tags;
  `/api/clips/export` submits a **windowed** background render per card
  (window-aware segment planning, transitions, and caption shifting) —
  verified live: card → job → 1080×1920 shorts file on disk (NVENC)
- Verified live in-browser end-to-end; zero console errors; +10 backend
  tests (183 total)

**Timeline pro interactions — shipped 2026-07-10:**
- **Edge-drag trimming**: hover a clip edge → trim handle; right edge
  changes duration, left edge moves start+in_point together so the media
  stays put under the timeline (Premiere semantics). Clamped live against
  neighbors and the source length; the kernel re-validates on dispatch
- **Per-cut transitions UI** over the S3 xfade backend: `set_transition`
  named edit (validated against the render library's XFADE_KINDS, video
  tracks only, never on the last clip; duration 0 clears), transition
  data exposed in state, ⧓ badges on clips, and an Inspector editor
  (12 kinds × duration, Add/Update/Clear) + a palette command
- Verified live: dissolve applied/undone from the Inspector, both trim
  directions exact to the 0.05 s grid, journal round-trips. 185 tests

**Premiere chrome / Opus AI-surface pass — shipped 2026-07-10**
(Premiere for the general UI/UX, Opus Clip for the AI functions):
- Premiere: panel tab-headers (lit tab + blue underline on every panel),
  vertical tool rail (selection/razor/split), **snapping** (magnet
  toggle, N; clip drags and trims pull onto clip edges/playhead/marks,
  snapped edges stay exact — no grid rounding), **in/out points**
  (I/O/X keys, shaded ruler span, transport `{` `}` buttons) with
  **in→out range renders** (optional t0_s/t1_s on /api/render via a
  shared `_window_ticks` validator), ruler drag-scrub, Premiere-blue
  playhead with pentagon drag head, fx badges on clips, timeline
  timecode mirror, audio meters fed by a WebAudio tap (armed only once
  the AudioContext is confirmed running — a suspended context must
  never tap the element or playback goes silent)
- Opus: Clips workspace hero (violet gradient, ClipAnything-style
  prompt) with **query-steered analysis** (`query_boost` in
  repurpose.py: distinct-term matches add score, "matches ‘…’" reason
  tag — pure text, zero cost), cards rebuilt with 9:16 thumbnail
  posters (edit-mapped nearest cached thumb), duration chips, bolded
  hook line, gradient export buttons; Copilot tab violet-accented
- Verified live: range render produced `render_01_2s_youtube.mp4`
  (5.77s from a 6s window w/ crossfade overlap), query "hourly pricing"
  boosted the matching window 43→60 with its reason tag, snap pulls
  within 8px and releases exact. 187 tests. Gotcha: the shell server
  process must be RESTARTED after service.py edits — the first range
  render silently ignored the window because the server predated it.

**Visual system pass — shipped 2026-07-11** (make it read like the real
tools):
- **Monochrome SVG icon system** (`ICONS`/`ic()` in app.js, 16px stroked
  grid, currentColor) replaces *every* emoji/dingbat glyph — transport,
  tools, tabs, palette, clip badges. A DOM sweep confirms zero pict-glyph
  leftovers; 24 inline SVGs render
- **Flat chrome**: removed all chrome gradients, glows, and drop-shadows;
  one interaction blue (`#3a8ee6`), plain-case panel/tab labels (no more
  uppercase letter-spacing), pill radii dropped to 3px, workspace tabs
  are plain text with a blue underline like Premiere's
- **Flat clip fills** (dusty violet video / seafoam audio, hairline dark
  borders), quiet 1px timecode playhead (no glow), white outline select
- **Opus surface** de-glossed to a single flat indigo (`#6a5ae0`) — hero,
  cards, tags, export buttons; no violet gradient or shadow
- Verified live via computed-style audit: `backgroundImage:none` on
  topbar/buttons/opus, `boxShadow:none` on clips/playhead; 187 tests

**Icon audit + virality scoring — shipped 2026-07-12:**
- Audited all 24 hand-written SVG icons: fixed `split`≈`pause` collision
  (split is now a clip outline + cut line), removed the bars from
  `stepback`/`stepfwd` (they read as `tostart`/`toend`), gave zoom in/out
  distinct ±-magnifiers, dropped the razor's hardcoded-color hole.
  Validated every icon renders in-grid via getBBox (0 overflow, 0 empty)
- **Virality scoring model** (`repurpose.py`): the clip scorer is now a
  transparent, weighted 0-100 model over the *controllable* drivers of
  short-form performance — **hook** (first-3s scroll-stop: questions,
  curiosity gaps, numbers, direct address, contrarian/pattern-interrupt
  words) 35%, **emotion** (high-arousal lexicon, Berger) 20%, **pace**
  15%, **length** (completion sweet spot) 15%, **loop** (self-contained
  resolution) 15%. Expanded all lexicons with evidence-based terms.
  Honest framing: this maximizes the known drivers — it does not and
  cannot *guarantee* virality (nothing can)
- **Factor breakdown on cards**: each clip card shows a labelled meter per
  driver (Hook/Emotion/Pace/Length/Loop, + Topic when query-steered, + AI
  when LLM-reranked) so the score is explainable, not a black box
- Verified live: analyze returns per-factor 0-100 + weighted overall,
  bars render with hi/mid/low colors, query boost adds a Topic factor.
  +4 tests (190 total), ruff clean

**Linked A/V clips — shipped 2026-07-12:**
- Model: a `link_group` id on `Clip` (serialized); the pipeline importer
  gives each scene's video + audio clip a shared group, so recordings
  come in already paired. New `SetClipLink` op (invertible, registered)
- Service pairs the daily edits when linking is on: **move** shifts every
  partner by the same delta, **trim** applies the same edge deltas, and
  **split** cuts every partner at the point then regroups the right halves
  into a fresh group (so the two sides stay independently linked). All
  built as atomic `CompositeOp`s — one undo restores both tracks. A
  per-request `{"linked": false}` opts out (Alt-drag equivalent)
- Shell: a **Linked Selection** toolbar toggle (persisted, like Premiere's),
  link badges on paired clips, partner-highlight on selection, and the
  flag auto-injected into move/trim/split from `edit()`
- Verified live end-to-end via the real API: linked trim shrank both
  tracks 5.98→4.98s ("trim (linked)"), toggle-off diverged one track,
  linked split added a clip to *both* tracks and produced two shared
  groups; test mutations undone clean. +6 backend tests (195 total)

**Still open in S4:** a docking *framework* (panels resize but don't yet
rearrange) and scrub preview, which remains gated on the S7 engine.

## S5 — The AI copilot ✅ core shipped

- **Changeset** abstraction: a proposed edit (CompositeOp) + a computed
  preview (duration/word/clip deltas), built side-effect-free against a
  throwaway doc copy — the "pull request for your timeline" object
- **Intent compiler**: natural language → previewable changeset. Safety
  boundary — the LLM never emits ops; it routes to a FIXED intent
  vocabulary (remove_fillers, tighten_silences, cut_phrase,
  cut_sentences_about, trim_start/end w/ auto-detect, keep_range) and the
  kernel's deterministic builders produce validated ops. Tolerant: an
  unresolvable intent is skipped, not fatal
- **Suggestion engine** (`analyze`): model-free detectors (fillers,
  silences, lead/trail dead air) → ranked previewable changesets
- **Style memory**: every accept/reject logged to JSONL; summarized into
  a hint fed back to the intent prompt (the personalization substrate)
- Wired through `KernelService` (propose→apply/reject lifecycle),
  `/api/suggest|intent|changeset/*`, the shell's Copilot panel, and
  `forge suggest` / `forge ask`
- Verified: `forge ask` via the real claude CLI compiled a 3-part request
  into one changeset (18.70→13.23s), applied and undone as ONE unit;
  browser Copilot panel proposes → applies → undoes previewable changesets

**S5 remainder (the heavier integrations):** roto/masking/tracking
(SAM 2, CoTracker) behind providers; motion-graphics templates; the
extension SDK (plugins contribute providers/ops/panels/presets). These
are the model/library integrations the AI-first spec calls for, staged
after the copilot's op-changeset spine (shipped here) proved out.

## S5.5 — Extension SDK ✅ shipped

- `ExtensionRegistry` — a validated facade that writes into the kernel's
  existing extension points (op registry, intent vocabulary, export
  presets, provider tables). Plugins are purely additive; core works
  standalone with none installed, and nothing imports upward
- Contribution points: `add_op`, `add_intent`, `add_preset`,
  `add_llm_provider`, `add_tts_provider`, `add_command`
- Loader with three discovery sources (explicit / `VIDEOFORGE_PLUGINS`
  env / entry points), per-plugin failure isolation (one bad plugin never
  breaks the host), API-version gating, and idempotent loads
- Example plugin `examples/plugins/vf_socialkit.py` (outside the package):
  a `set_clip_name` op, a `remove_word` intent, a `square` preset, a command
- `forge plugins` lists loaded plugins + contributions; plugin intents and
  commands reach the shell (`/api/intent_direct`, palette)
- **Gate met:** verified live — the out-of-package plugin loaded via env
  var, `forge plugins` listed all 4 contributions, and its `square` preset
  rendered a real 1080×1080 video through ffmpeg without touching core.

## S6 — Pro depth

- Multicam: waveform sync, angle switching as ops, multicam clips
- Node compositor MVP (document-native node graphs, Property params)
- Color v1: CDL/LUT pipeline, scopes, shot-match assist

**Scopes (Color v1, read-only half) — shipped 2026-07-12:** a
Lumetri-style **Scopes** panel (tab in the right dock) samples the program
monitor's current frame into a small offscreen canvas and draws a **luma +
RGB histogram** and a **luma waveform**. Frontend-only, same-origin pixels,
no kernel change; updates on every 4th playback frame and on scrub
(`seeked`). Verified live: histogram signature changed between frames
(reads real pixels, not static); zero console errors.

**Color grading — shipped 2026-07-12:** a real, renderable grade as a
keyframe-ready **clip effect** (`kind:"color"`, added/removed via the
existing AddEffect/RemoveEffect ops; `set_color` service edit merges +
clamps values, and an all-neutral grade removes the effect). The render
path compiles it into the ffmpeg filtergraph — `eq` for
exposure/contrast/saturation/gamma and `colorbalance` for temperature
(warm↔cool), universal filters that work on any build; an ungraded clip
emits nothing (byte-identical). **Effect Controls** gains five sliders,
and the program monitor previews the grade **live** via a CSS-filter
approximation (the ffmpeg render is authoritative). Verified end-to-end:
unit tests assert the filtergraph contents; a full render succeeded with
the grade; and the **rendered frame measured brighter and warmer than the
source** (mean RGB 24/38/50 → 76/67/50 — cool→warm, as designed). Still
deferred to S7: keyframed grades animating over time, LUT (`lut3d`) import,
and shot-match — the realtime-preview-hungry parts.

## S7 — Native engine

- Rust + wgpu preview/render engine consuming the same document format;
  frame-accurate scrub, GPU effects, managed color foundations
- This is the performance stage: feature-length timelines, 4K+ realtime

## S8 — Services (revenue-funded, explicitly)

- Op-sync collaboration server (presence, review, roles)
- Cloud project sync; distributed render workers; team asset cloud

## Hardening ledger

Audit passes between stages; findings land as fixes with regression tests
or as named debt here — never as silent rot.

**2026-07-07 (post-S5.5) — fixed:** kernel invertibility hole
(`AddSequence(set_root=True)` produced an inverse that couldn't restore
the previous root — root restoration is now carried in the op payload);
shell server thread-safety (ThreadingHTTPServer over a non-thread-safe
EditSession — service access is now serialized per server, with a
concurrency hammer test) and per-server handler binding (two servers no
longer share class state); relative asset paths in `render_cuts` anchored
via `base_dir` instead of silently resolving against the process CWD;
wheels now include `shell/static/` (package-data); ruff adopted
(config in pyproject, `dev` extra) and the codebase lints clean;
stale/negative word-index guards in the shell service; assorted dead
code removed. Version aligned at 0.5.0.

**2026-07-12 (during color grading) — fixed:** two-pass loudnorm crashed
on silent/near-silent audio — the first pass measures `input_i = -inf`,
which the second pass rejects (out of `[-99, 0]`). Now guarded by
`_finite()`: non-finite measurements fall back to single-pass loudnorm
(regression test added).

**2026-07-12 (up-to-spec audit) — fixed:** four defects found reviewing
the color/linked-A/V/scopes work. (1) The monitor's gamma preview was
*inverted* — `brightness(1/gamma)` darkened where ffmpeg `eq` gamma>1
brightens; now same-direction. (2) The scopes sampled the *raw* video, so
the histogram didn't match the graded picture on screen — the sample
canvas now applies the monitor's filter (`ctx.filter`). (3) Snapping
fought linked drags: a dragged clip's not-yet-moved audio partner offered
its stale edges as snap targets, sticking the drag at the origin — snap
now skips same-link-group clips while linked. (4) `set_color` accepted
audio clips (a grade that would journal but never render) — now rejected
with a clear error. All verified live; +1 regression test (200 total).

**2026-07-12 (accessibility pass) — added:** the shell removed focus
outlines on inputs with no keyboard-focus replacement (WCAG 2.4.7 fail);
added `:focus-visible` rings on every control, a `prefers-reduced-motion`
block (WCAG 2.3.3), `role="tablist"`/`tab` + live `aria-selected` on the
workspace and panel switchers, `aria-label` on the program monitor and
track mute/lock buttons, and bumped `--faint` #6e6e6e→#878787 (3.3:1 →
4.6:1 on panels, AA for small text). Verified live via the a11y tree.

**Known debt (named, not hidden):** type hints are pervasive but not
mypy-strict-verified — adopting mypy is future hardening, not claimed
today. ~~Caption assembly exists twice~~ — resolved 2026-07-07 by the S3
render unification: the pipeline's caption stage now runs on the kernel
caption kit and the duplicate module is gone. A **very short (~1s)
near-silent clip** can still fail the AAC encode (`Qavg: nan`,
"Conversion failed") — a deeper quiet-audio edge case downstream of the
loudnorm fix; normal renders (real audio) are unaffected.

**2026-09-15 (HTTP trust boundary) — verified and recorded:** the shell
server is unauthenticated, so its trust boundary is "local same-origin
only", enforced in `_trusted_request` on every GET and POST (static files
included): exactly one `Host` header and it must be `localhost:<port>` or
`127.0.0.1:<port>`; at most one `Origin`, and if present it must equal
`http://<Host>`; `Sec-Fetch-Site: cross-site` is rejected outright.
Anything else gets a 403 JSON body before any route runs — this closes
DNS-rebinding reads of `/api/state` and cross-origin POSTs to `/api/edit`
from a hostile page. `make_server` now raises `ValueError` for any bind
other than `127.0.0.1`/`localhost`, so the editor cannot be exposed by
accident. Covered by `tests/test_http_security.py` (cross-origin edit
rejected for four origins, rebound `Host` cannot read state for three
hosts, same-origin and Origin-less local API calls still work,
`Sec-Fetch-Site: cross-site` without Origin rejected, static sibling
cannot escape the root, public bind rejected). Alongside: Pillow bumped
to `>=12.3.0` in pyproject. First recorded run since 2026-07-12:
`python -m pytest -q` → **211 passed** (parametrised cases; the earlier
"200" was pre-hardening).

## Sequencing constraints (the honest section)

- S2–S3 are the **monetizable wedge** (agency deliverables, repurposing
  service, portfolio) and fund attention on everything after.
- The dragons (engine, compositor, color science) come after users exist:
  building them first is how solo suite attempts die.
- Services (S8) cost server money and only matter with multi-user
  traction — the kernel keeps them cheap to add (op-sync) but they stay
  revenue-gated.
- Gen-video B-roll (Runway-class) is a paid third-party API behind the
  provider seam until/unless economics change; stock B-roll is free now.
