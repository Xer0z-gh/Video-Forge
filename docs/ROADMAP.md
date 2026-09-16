# VideoForge — Master Plan

The governing document of the AI-first professional editing suite defined in
`VISION.md`. The route is staged the way every benchmark product was staged
(Resolve: colour → suite; Descript: transcript → editor): each stage ships
something usable and independently valuable, and nothing lands untested. Gates
are acceptance criteria, not vibes. Every stage ends with one question: *would
Adobe, Blackmagic or Descript — with unlimited time — ship this?*

**⚑ The full narrative record lives in `BUILD-LOG.md`.** This document is the
plan and the current state; the build log holds the dated shipping notes, the
exact gotchas, and the reasoning behind each fix. Neither replaces the other.

**⚑ The shell is a pure client.** It mutates state *only* through kernel ops. A
native wrapper (Tauri) would embed this same UI and call the same service; that
packaging decision is deferred until a distributable desktop build matters. The
web shell is the substrate, and it is zero-dependency vanilla JS by choice.

Legend: ✅ shipped · 🔄 in flight · ⏳ planned · 💭 research · ❌ rejected
Complexity: S (<1 day) · M (days) · L (weeks) · XL (a system)

---

## Phase 0 — Vision & identity ✅ (living)
- ✅ **The thesis:** an editing suite where the AI proposes edits as reviewable
  changesets against a deterministic document kernel — "a pull request for your
  timeline".
- ✅ **What it refuses to be:** the LLM never emits operations. It routes to a
  fixed intent vocabulary and the kernel's deterministic builders produce
  validated ops. An AI that can write arbitrary edits into your timeline is an
  AI you cannot trust with a paying client's footage.
- 🔄 Identity audit each stage

## S0 — Generation pipeline ✅
Brief → script → narration → visuals → clips → captions → assembled,
loudness-normalized MP4 plus thumbnail/SEO package. LLM and TTS providers
pluggable; zero-marginal-cost defaults; unit-tested; verified end-to-end.

## S1 — Document kernel ✅ (guarded by tests)
The suite's foundation.

- ✅ Document model: assets, sequences, tracks, clips, nested compositions,
  uniform keyframeable properties, effects; **integer-tick (flick) time**
- ✅ Typed invertible operations, deterministic replay, composite ops
- ✅ Journal — append-only op log plus snapshots → autosave, crash recovery,
  full version history; `Session` for dispatch/undo/redo
- ✅ Edit builders: ripple delete, split; transcript surface v1 (word-cut,
  filler removal, silence tightening) compiling to op bundles
- ✅ Importer: S0 pipeline projects → kernel documents, word timings intact

**Gate ✅.** Fuzzed op sequences replay deterministically; undo-all restores
byte-identical documents; a real S0 project imports and can be
transcript-edited.

## S2 — Ingest & the transcript editor (the wedge) ✅ core · 🔄 closeout
The kernel pointed at *external, real footage* — the Descript×Opus territory the
suite beachheads on.

- ✅ Ingest: ffprobe stream mapping → kernel project; **faster-whisper**
  transcription (local, free, **prompt-biased to keep disfluencies** so filler
  removal has targets); ffmpeg silencedetect plus scene-change detection stored
  on the asset
- ✅ Cuts-only renderer — kernel document → ffmpeg trim/concat, frame-accurate
  (always re-encodes); filter graph passed via **script file** so hundreds of
  segments do not hit command-line limits
- ✅ `forge` CLI: `ingest`, `transcript`, `cut`, `undo`, `export`, `status`.
  **Undo survives process restarts** — operation inverses ride in the journal.
- ✅ **Verified on real footage the only way that counts:** an *unbiased*
  re-transcription of the export shows the fillers physically removed
  (45 → 42 words, zero fillers). Not "the document says they're gone".
- ⏳ [M] Thumbnails/waveforms for ingest (feeds the S4 UI)
- ⏳ [M] Multi-take spans
- ⏳ [M] **The 5-minute wall-time gate validated on a real 30-minute
  recording.** CPU whisper is the bottleneck — measure, then pick the default
  model size. Until this runs, the gate is unproven.

## S3 — Finishing layer ✅
- ✅ Export presets: YouTube 1080p, vertical Shorts/Reels/TikTok (blur-pad
  aspect conversion), podcast (audio-only, −16 LUFS). NVENC auto-detected with
  libx264 fallback **and a runtime retry if the GPU encoder errors**.
- ✅ Animated captions — static and **karaoke word-highlight** ASS burned from
  the *edited* transcript, timed to word boundaries; portrait styling
- ✅ Audio finishing: broadband denoise (`afftdn`) plus loudnorm mastering
- ✅ **Auto-repurposer** (`forge clips`) — long-form → sentence-aligned candidate
  windows → hook heuristics → optional LLM re-rank → ranked, deduplicated,
  captioned vertical clips plus `manifest.json`. Opus-Clip-class output, local
  and free.
- ✅ **Transitions as document data** — a clip's `transition` property set via
  the undoable `set_transitions` builder, rendered as mixed xfade/acrossfade
  plus concat chains with per-segment normalization, durations clamped to
  available media, and **caption timing compensated for the overlap**
- ✅ **Keyframe → filtergraph compiler v1** — animated `volume` compiles to a
  per-frame ffmpeg expression (piecewise linear, honouring hold); `opacity` edge
  ramps compile to fades. **Mid-clip opacity animation is reported, not silently
  dropped** — it lands with the compositor in S6.
- ✅ **Render unification** — the S0 pipeline's caption and assemble stages are
  now thin clients of the kernel renderer. One renderer, two front doors; the
  pipeline gained two-pass loudnorm, NVENC and scene crossfades, and the
  duplicate caption module is deleted.
- ⏳ [M] DeepFilterNet as a denoise provider upgrade (`afftdn` serves today)

## S4 — Desktop shell ✅ core · 🔄 depth
- ✅ `KernelService` — the editor API (state, dispatch, undo/redo, named edit
  builders), transport-agnostic and unit-tested. **The UI works in seconds and
  the service converts to/from ticks, so JS never touches unsafe-large
  integers.**
- ✅ HTTP op-protocol, **stdlib only, zero framework deps**
- ✅ Timeline UI (`forge serve`): track lanes, ruler and playhead, clickable
  transcript, inspector, drag-to-move, split-at-playhead, filler/silence edits,
  journaled undo/redo, registry-driven command palette, keyboard shortcuts
- ✅ Media previews — per-asset audio peak envelopes and thumbnail strips, both
  windowed by each clip's in-point/duration and zoom-aware
- ✅ **Background render queue** — renders run on a document **snapshot** taken
  under the server lock, so editing never races an in-flight job
- ✅ **Program monitor** — streams the source over a range-capable
  `/media/<asset_id>` endpoint, with **bytes served outside the request lock so
  playback never blocks editing**, and plays it *through the edit* via a
  source↔timeline mapper. Driven by **both** rAF and `timeupdate`: rAF suspends
  in hidden tabs, and without the event path playback sails straight through the
  cuts. Honest boundary — this is a source-following preview, not the S7 engine.
- ✅ Transport and professional timecode (HH:MM:SS:FF), J/K/L, frame stepping
- ✅ Track headers with mute/lock — `SetTrackFlag` op, journaled and invertible;
  **locked tracks reject clip mutations kernel-side**, not just in the UI
- ✅ Razor tool, edge-drag trimming with Premiere semantics (left edge moves
  start and in-point together so the media stays put), per-cut transitions UI
- ✅ **Snapping** that pulls onto clip edges/playhead/marks with **snapped edges
  staying exact** — no grid rounding
- ✅ In/out points with **in→out range renders**
- ✅ **Clips workspace** — scores candidate moments from the *edited* timeline,
  with windowed background renders per card
- ✅ **Linked A/V clips** — a `link_group` id on `Clip`; move shifts every
  partner, trim applies the same edge deltas, split cuts every partner and
  regroups the right halves into a fresh group. All atomic `CompositeOp`s, so
  **one undo restores both tracks.** Per-request opt-out (Alt-drag equivalent).
- ✅ Accessibility pass — `:focus-visible` rings on every control,
  `prefers-reduced-motion`, `role="tablist"`/`tab` with live `aria-selected`,
  `aria-label` on the monitor and track buttons, `--faint` #6e6e6e → #878787
  (3.3:1 → **4.6:1**, AA for small text)
- ⏳ [L] A docking *framework* — panels resize but do not yet rearrange
- ⏳ [—] Scrub preview — gated on the S7 engine
- ❌ **Emoji and dingbat glyphs in the UI — REJECTED** (2026-07-11: glyphs
  read as consumer-app chrome, not as a pro NLE). Replaced with a **monochrome SVG icon system**
  (16px stroked grid, `currentColor`), flat chrome, one interaction blue, and
  plain-case labels. Verified by computed-style audit —
  `backgroundImage: none`, `boxShadow: none` — and by a DOM sweep confirming
  zero pict-glyph leftovers. **This is a project-specific choice for a pro NLE,
  not a blanket style ban.**

## S5 — The AI copilot ✅ core · ⏳ heavy integrations
- ✅ **Changeset** — a proposed edit (`CompositeOp`) plus a computed preview
  (duration/word/clip deltas), built **side-effect-free against a throwaway doc
  copy**
- ✅ **Intent compiler** — natural language → previewable changeset. **The
  safety boundary: the LLM never emits ops**; it routes to a fixed intent
  vocabulary and the kernel's deterministic builders produce validated ops. An
  unresolvable intent is skipped, not fatal.
- ✅ **Suggestion engine** — model-free detectors (fillers, silences, lead/trail
  dead air) → ranked previewable changesets. Works with no model at all.
- ✅ **Style memory** — accept/reject logged to JSONL, summarized into a hint fed
  back to the intent prompt
- ✅ **Virality scoring model** — a transparent weighted 0–100 model over the
  *controllable* drivers: hook 35%, emotion 20%, pace 15%, length 15%, loop 15%,
  with a labelled meter per driver on each card so the score is explainable.
  **Honest framing: it maximizes the known drivers; it cannot guarantee
  virality, and nothing can.**
- ⏳ [XL] Roto / masking / tracking (SAM 2, CoTracker) behind providers
- ⏳ [L] Motion-graphics templates

## S5.5 — Extension SDK ✅
- ✅ `ExtensionRegistry` — a validated facade over the kernel's existing
  extension points. **Plugins are purely additive; core works standalone with
  none installed, and nothing imports upward.**
- ✅ Contribution points: ops, intents, presets, LLM/TTS providers, commands
- ✅ Loader with three discovery sources, **per-plugin failure isolation (one bad
  plugin never breaks the host)**, API-version gating, idempotent loads

**Gate ✅.** An out-of-package plugin loaded via env var, `forge plugins` listed
all four contributions, and its `square` preset rendered a real 1080×1080 video
through ffmpeg **without touching core**.

## S6 — Pro depth 🔄
- ✅ **Scopes (Colour v1, read-only half)** — Lumetri-style luma+RGB histogram
  and luma waveform sampled from the program monitor. Frontend-only, same-origin
  pixels, no kernel change.
- ✅ **Colour grading** — a real renderable grade as a keyframe-ready clip effect
  (`kind:"color"`), compiled into the filtergraph via `eq` and `colorbalance`,
  **universal filters that work on any ffmpeg build**. An ungraded clip emits
  nothing (byte-identical output). The monitor previews via a CSS-filter
  approximation; **the ffmpeg render is authoritative.** Verified by measuring
  the rendered frame: mean RGB 24/38/50 → 76/67/50, cool→warm as designed.
- ⏳ [L] Multicam — waveform sync, angle switching as ops, multicam clips
- ⏳ [XL] Node compositor MVP (document-native node graphs, Property params)
- ⏳ [L] Keyframed grades animating over time, LUT (`lut3d`) import, shot-match
  — deferred to S7 as the realtime-preview-hungry parts

## S7 — Native engine ⏳
- ⏳ [XL] Rust + wgpu preview/render engine consuming **the same document
  format**; frame-accurate scrub, GPU effects, managed colour foundations
- This is the performance stage: feature-length timelines, 4K+ realtime

## S8 — Services 💭 (revenue-gated, explicitly)
- 💭 Op-sync collaboration server (presence, review, roles)
- 💭 Cloud project sync; distributed render workers; team asset cloud

---

## Known open issues
- 🟡 **A very short (~1 s) near-silent clip can fail the AAC encode**
  (`Qavg: nan`, "Conversion failed") — a deeper quiet-audio edge case downstream
  of the two-pass-loudnorm fix. Normal renders with real audio are unaffected.
- 🟡 **Type hints are pervasive but not mypy-strict-verified.** Adopting mypy is
  future hardening; it is not claimed today.
- 🟡 **The shell server must be restarted after `service.py` edits.** The first
  range render silently ignored its window because the running server predated
  the code. Silent-wrong is the failure mode, which is why it is listed here.
- 🟡 **S2's 5-minute wall-time gate has never been run** on a real 30-minute
  recording. It is written as a gate but is currently an aspiration.

## Sequencing constraints (the honest section)
- **S2–S3 are the monetizable wedge** (agency deliverables, repurposing service,
  portfolio) and fund attention on everything after.
- **The dragons — engine, compositor, colour science — come after users exist.**
  Building them first is how solo suite attempts die.
- **Services (S8) cost server money** and only matter with multi-user traction.
  The kernel keeps them cheap to add via op-sync, but they stay revenue-gated.
- **Gen-video B-roll (Runway-class)** stays a paid third-party API behind the
  provider seam until the economics change; stock B-roll is free now.

## Verification (must all pass before any stage is called done)
| Suite | Count | Runs against |
|---|---|---|
| Backend tests | **211** | `pytest` (211 passed, 2026-09-16) |
| Lint | **clean** | `ruff` |
| Kernel invertibility | fuzzed | undo-all restores byte-identical documents |
| Live browser E2E | per stage | the real API, with zero console errors |
| Render verification | per stage | the **output file**, measured — not the document |

## Hardening ledger
Audit passes run between stages; findings land as fixes with regression tests or
as named debt above — **never as silent rot.** The dated ledger entries live in
`BUILD-LOG.md`; the standing rule is that an audit which finds nothing is an
audit that was not performed.

## Review cadence
End of every stage: code / architecture / UX / accessibility / performance /
render-correctness review. Failures get entries under Known open issues, not
apologies.

**Assertions are part of the design.** When a deliberate change breaks a test,
rewrite the test to encode the *rule* rather than the old value — and say so,
because a suite edited to stay green proves nothing.
