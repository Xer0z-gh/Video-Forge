# VideoForge — Suite Vision & Target Architecture

North star: a professional, AI-first editing suite that combines the
strongest capabilities of Premiere Pro, After Effects, DaVinci Resolve,
Descript, CapCut, Opus Clip, and Runway — where the AI is a creative
partner with full project context, and the human always keeps complete
manual control.

This document defines the destination architecture and maps every target
capability to the layer that owns it. `ROADMAP.md` defines the order.
`ARCHITECTURE.md` documents what is built today.

---

## The load-bearing decision: an operation-log document kernel

Every serious NLE has a project model at its heart; ours is designed so
that the majority of the "professional feature list" falls out of one
mechanism instead of being thirty separate systems.

**A project is a document. Every edit is a typed, invertible operation.
Operations are journaled.** Concretely:

```
Document  = assets + sequences (tracks -> clips -> properties/keyframes/effects)
Operation = {kind, payload}; apply(doc) -> inverse operation
Journal   = append-only log of every operation + periodic snapshots
Session   = dispatch/undo/redo over a document + journal
```

What this one mechanism buys, by construction rather than by feature work:

| Capability | Why it's free (or nearly) |
|---|---|
| Non-destructive editing | Operations only ever describe edits; media files are never touched |
| Undo/redo, everywhere, unlimited | Every op returns its inverse; undo is `apply(inverse)` |
| Version history | The journal *is* the complete history; any revision is reconstructable |
| Project recovery / autosave | Append-only journal + snapshots; a crash loses at most the op in flight |
| Unlimited timelines & sequences | Document schema — sequences are entries in a map |
| Nested compositions | A clip's source may be another sequence (cycle-checked) |
| Keyframes on every property | Properties are `static value \| keyframe track`; uniform for clip, effect, and (later) node params |
| API & scripting | Ops are the API. Scripts, plugins, the UI, and the AI all speak operations |
| Command palette | The op/command registry is the palette's content |
| Team collaboration (later) | Op-based documents are the precondition for CRDT/OT sync — this is how multiplayer editors work |
| Cloud sync (later) | Syncing an append-only journal is a solved problem; syncing mutable binary project files is not |

Two non-negotiable kernel rules:

1. **Deterministic replay.** Operations are pure functions of
   `(document, payload)` — all IDs and values are decided when the op is
   *built*, never inside `apply`. Replaying the journal always
   reconstructs the exact document. Undo/redo are journaled too, so
   history is complete.
2. **Rational time.** All times are integer ticks at 705,600,000/s (the
   "flick"): evenly divisible by 24, 25, 30, 48, 50, 60, 90, 100, 120 fps
   and 44.1/48 kHz audio. Float-seconds drift is how amateur editors
   corrupt sync on feature-length timelines; we never store float time.

## The AI-first thesis: the AI is a peer client of the kernel

Existing tools bolt AI features onto legacy editors (a roto button, a
caption button). Descript's insight — edit video by editing text — is one
hardcoded mapping from a friendly surface to timeline edits. The
generalization, and the workflow the benchmarks don't offer, is:

**An intent compiler.** Natural language, transcript edits, retention
goals, and brand rules all compile down to the same operation stream a
human editor produces with the mouse. Consequences:

- **Every AI action is a changeset** — previewable as an op-diff,
  applicable, and undoable as a unit. "AI tightened 14 pauses and removed
  9 filler words" is a reviewable commit, not a mystery mutation.
- **Proactive but never intrusive.** Suggestions are computed op-bundles
  presented for one-click apply; declining costs nothing; applying is
  atomic; reverting is one undo.
- **Full project context.** The AI reads the same document the UI renders
  — pacing comes from clip statistics, style from the user's accepted vs.
  rejected changesets over time, branding from project/workspace assets.
- **Style learning has a substrate.** Accepted/rejected changesets are
  labeled training data for personal editing style, captured as a side
  effect of normal use.

The transcript layer is the first intent surface (cut a word in text →
ripple-delete its span across tracks). Later surfaces — "make this cut
punchier", "B-roll over every statistic", "grade to match this still" —
compile to ops through the same funnel.

## Layered architecture

```
┌────────────────────────────────────────────────────────────┐
│ Shell        desktop UI: timeline, viewer, node graph,     │
│              panels, command palette, shortcuts, themes    │
├────────────────────────────────────────────────────────────┤
│ Intelligence intent compiler, suggestion engine, agents,   │
│              transcript surface, style memory              │
├────────────────────────────────────────────────────────────┤
│ Media/Render ingest, probe, proxies, thumbnails, waveforms,│
│              preview engine, render graph, export queue    │
├────────────────────────────────────────────────────────────┤
│ Kernel       document model, operations, journal, session, │
│              edit builders (ripple, split, multicam, ...)  │
├────────────────────────────────────────────────────────────┤
│ Services     (revenue-gated) sync server, collab presence, │
│              distributed render workers, asset cloud       │
└────────────────────────────────────────────────────────────┘
```

Rules: layers depend downward only. The kernel has zero media/UI/AI
dependencies — it is data + math, which is what makes it portable,
testable, and eventually embeddable in a native engine.

**Language strategy (stated honestly):** the kernel is defined as data +
operations with a JSON wire format, so its semantics are
language-portable. Python hosts the kernel, intelligence, and
orchestration today. The real-time preview/render engine that
professional playback demands (GPU pipeline, frame-accurate scrubbing of
8K media) will be native — Rust + wgpu is the working plan — consuming
the same document format. We do not pretend Python will pump 4K frames at
60 fps; we also do not burn months on a native engine before there's an
editor for it to serve. ffmpeg is the render backend until the engine
stage.

## Feature map — every target capability, its owner, and its path

Build = we write it. Integrate = mature open model/library behind a
provider seam. Gated = needs infrastructure/revenue, architecture keeps
the seam.

| Capability | Layer | Path | Mechanism |
|---|---|---|---|
| Non-destructive editing | Kernel | build ✅ | ops never touch media |
| Unlimited timelines/sequences | Kernel | build ✅ | document schema |
| Nested compositions | Kernel | build ✅ | clip source = sequence, cycle-checked |
| Keyframes on every property | Kernel | build ✅ | uniform Property (static \| keyframes) |
| Version history | Kernel | build ✅ | journal replay to any revision |
| Project recovery | Kernel | build ✅ | snapshots + append-only journal |
| Transcript-based editing | Kernel+Intelligence | build ✅ (core math) | word spans → ripple ops |
| Silence removal | Kernel+Media | build ✅ (timing math); VAD for external media | gap detection → ripple ops |
| Filler-word removal | Kernel+Intelligence | build ✅ (core math) | transcript filter → ripple ops |
| Scene detection | Media | integrate | PySceneDetect / ffmpeg scdet |
| Transcription of external media | Media | integrate | faster-whisper (local, free) |
| Audio cleanup & mastering | Media | build (loudnorm ✅) + integrate | ffmpeg chain; DeepFilterNet denoise |
| AI captions with animations | Media | build (static ✅ → animated) | ASS karaoke/word-highlight from word timings |
| Advanced transitions & effects | Media | build | xfade/filter library compiled from clip properties |
| AI-generated B-roll & cutaways | Intelligence | integrate + gated | stock APIs free; gen-video (Runway-class) is paid API |
| AI roto / object tracking | Intelligence | integrate | SAM 2 + CoTracker behind a MaskProvider |
| AI masking & segmentation | Intelligence | integrate | same seam as roto |
| Multi-camera editing | Kernel+Media | build | audio-waveform sync + multicam clip type + angle-switch ops |
| Automatic pacing/retention suggestions | Intelligence | build | doc statistics + heuristics + LLM → op-bundles |
| Motion graphics | Media/Shell | build (staged) | templated nested comps with exposed keyframed params |
| Node-based effects & compositing | Media/Shell | build — **deep tech** | node graph as document objects; params reuse Property |
| Pro color correction & grading | Media | build — **deep tech** | LUT/CDL first; scopes + managed color later |
| GPU acceleration | Media | build (staged) | NVENC encode first; wgpu pipeline in engine stage |
| Proxy workflows | Media | build | `asset.proxy_path` seam exists ✅; auto-generate + toggle |
| Background rendering | Media | build | render queue service, journal-driven invalidation |
| Large-project optimization | Kernel/Media | build | snapshots ✅, lazy probing, interval trees when N demands |
| Plugin architecture / extension SDK | All | build | plugins = providers + ops + panels; ops make them safe & undoable |
| Workspace customization, shortcuts, palette | Shell | build | palette content = command registry ✅ (kernel side) |
| Professional export presets | Media | build | encode preset table (platform targets, bitrate ladders) |
| API & scripting | Kernel | build ✅ | ops are the API; Python scripting host |
| Team collaboration | Services | gated | op-sync (CRDT) server; kernel is designed for it |
| Cloud synchronization | Services | gated | journal sync |
| Distributed rendering | Services | gated | render-graph segments fanned to workers |
| Asset management | Kernel+Shell | build | asset table ✅ + browser UI, tags, search |

**The three deep-tech dragons** — called out so nobody pretends
otherwise: (1) the real-time GPU preview/render engine, (2) the node
compositor, (3) color science (managed color, scopes, grading surfaces).
Each is a year-plus of specialist work at professional quality. They are
scheduled after the product earns users and revenue, and the document
model reserves their place (node graphs and grades are document objects
with Property-typed params like everything else).

## Competitive framing — what we take from each benchmark

| Benchmark | What we take | What we deliberately don't |
|---|---|---|
| Premiere Pro | track timeline discipline, pro export, keyboardability | 30 years of panel sprawl |
| After Effects | keyframe-everything, nested comps, motion templates | layer-based compositing as the *primary* paradigm |
| DaVinci Resolve | staged-suite strategy, color destination, one-app pipeline | rebuilding Fairlight/Fusion feature-for-feature |
| Descript | transcript as an edit surface | text-only ceiling — ours compiles to full timeline ops |
| Opus Clip | retention-driven auto-repurposing | being only a repurposer |
| CapCut | speed-to-publish, template energy, caption culture | template lock-in |
| Runway | gen-AI as a provider inside the workflow | pretending gen video replaces editing |

The synthesis nobody on that list offers: **one document, one operation
language, human and AI as peer editors, every AI contribution a
reviewable changeset.** That is VideoForge's identity, and it's why the
kernel ships first.
