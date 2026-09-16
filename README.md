# VideoForge

An AI-first video production platform, built in stages toward a
professional editing suite ([docs/VISION.md](docs/VISION.md)). Two parts
exist today:

**The generation pipeline** — one command turns a brief (topic, goal,
audience, length, writing/voice/visual style) into a rendered, captioned,
loudness-normalized MP4 with thumbnail, title options, description, tags,
and chapters. Upload-ready.

**The document kernel** (`videoforge/core/`) — the suite's foundation:
non-destructive projects where every edit (human or AI) is a typed,
invertible, journaled operation. Undo/redo, version history, crash
recovery, nested compositions, keyframes on every property, and
transcript-based editing (cut a word from the video by cutting it from
the text) are structural guarantees of the model, not bolted-on features.

```
brief -> script -> narration -> visuals -> scene clips -> captions -> assembly -> package
```

Runs at **zero marginal cost** on a machine with Claude Code: scripts go
through the local `claude` CLI (your existing login), narration through
free Microsoft Edge neural voices (with word-level timestamps that drive
exact captions), rendering through ffmpeg.

## Requirements

- Python 3.11+, ffmpeg on PATH (`winget install Gyan.FFmpeg`)
- LLM: Claude Code's `claude` CLI (default) **or** `pip install anthropic`
  + API credentials
- TTS: network for edge-tts (default) **or** nothing — Windows SAPI
  fallback works offline

## Install

```
pip install -e ".[dev]"
```

## Quickstart — generate a video from a brief

```
videoforge new projects/my-video --topic "Why the Sahara was once green" --minutes 5
videoforge build projects/my-video
```

## Quickstart — edit real footage by editing text (`forge`)

```
pip install -e ".[stt]"                        # faster-whisper (local, free)

forge ingest talk.mp4 -o projects/talk         # probe + transcribe + detect
forge transcript projects/talk                 # read it
forge cut projects/talk --fillers --silences   # each step is one undo
forge cut projects/talk --phrase "let me start over"
forge undo projects/talk                       # works across restarts
forge export projects/talk edited.mp4          # frame-accurate cuts render
forge transitions projects/talk --duration 0.5 # crossfades (one undo);
                                               # captions auto-compensate
```

Finish for a platform — vertical, captioned, mastered:

```
forge export projects/talk short.mp4 --preset shorts --captions karaoke --denoise
```

Repurpose long-form into ranked shorts (the Opus-Clip job, local + free):

```
forge clips projects/talk -n 5 --preset shorts --captions karaoke
#   -> clips/clip_01.mp4 ... + manifest.json (titles, scores, timestamps)
#   add --rank-llm to re-rank and title the top candidates with an LLM
```

Presets: `youtube`, `shorts`/`reels`/`tiktok` (vertical blur-pad), `podcast`
(audio-only). NVENC is used automatically when present, with a libx264
fallback.

## The AI copilot

The AI is a peer client of the kernel — it never mutates the timeline
directly. It proposes **changesets** (previewable, atomic, undoable), and
you decide.

```
forge suggest projects/talk          # model-free: fillers, silences, dead air
forge suggest projects/talk --apply  # apply all, each as a journaled changeset
forge ask projects/talk "cut the intro and remove all the ums"
forge ask projects/talk "..." --yes  # apply the compiled changeset
```

`ask` compiles natural language into edits through a **fixed intent
vocabulary** — the model chooses *which* intents (remove fillers, trim
dead air, cut a phrase, keep a range…), and the kernel's deterministic
builders produce the validated operations. A bad model reply can at worst
pick a no-op; it can never author a raw operation or corrupt the project.
In `forge serve`, the same copilot lives in a side panel with an Ask box
and one-click Apply/Dismiss on each proposed changeset.

## The editor (`forge serve`)

```
forge serve projects/talk          # opens the timeline editor at :8760
```

A local, Premiere-style NLE over the same kernel, with two workspaces:

**Editing** — Premiere chrome throughout: tabbed panel headers, a
vertical tool rail, track lanes with mute/lock headers, ruler +
drag-scrubbable blue playhead, audio meters, and a **program monitor**
that plays your source *through the edit* (it jumps the cuts in real
time, with transport controls, HH:MM:SS:FF timecode, frame stepping,
and J/K/L speed control), a **Scopes** panel (luma + RGB histogram
and luma waveform), and **color grading** (exposure / contrast /
saturation / gamma / temperature that render through ffmpeg and preview
live on the monitor). Editing hands: clickable transcript,
drag-to-move clips with **snapping** (N), **edge-drag trimming** (left
edge trims the in-point, right edge the duration, clamped against
neighbors and source length), **A/V-linked clips** (video and its audio
move/trim/split together, with a Linked-Selection toggle to override),
selection + **razor** tools (V/C), split-at-playhead, **in/out points**
(I/O, X clears) with in→out range renders, **per-cut transitions** (12
crossfade kinds, editable from Effect Controls), remove fillers / tighten
silences, journaled undo/redo, a command palette (Ctrl+K), and keyboard
shortcuts. The UI is a pure client — every action
is a kernel operation dispatched over HTTP, so it inherits undo, version
history, and crash recovery from the document model. The stdlib server
has no framework dependency; the same UI is what a native desktop wrapper
would embed later. A **Copilot** panel proposes previewable changesets
(model-free analysis or natural-language requests) with one-click apply.

**Clips** — the Opus-style repurposer over the *edited* timeline: type
what you're looking for (or nothing) and one click scores candidate
short-form moments (hooks, pacing, self-containedness, query matches)
into ranked cards — 9:16 thumbnail poster, score ring, bolded hook,
reason tags — and each card exports as its own background render:
vertical shorts/reels/tiktok with karaoke captions, window-accurate
transitions, and loudness normalization, without ever leaving the
editor.

Clips render with real media inside them — waveform envelopes on audio,
thumbnail strips on video (generated once per asset, cached). A
**Renders** tab queues background exports that work from a snapshot, so
you keep editing while ffmpeg runs; muted tracks are skipped on export,
locked tracks reject edits kernel-side; panels and the timeline are
drag-resizable, and the status bar pulses as every change is journaled.

Non-destructive throughout: the source file is never touched, every cut
is an atomic journaled changeset, and the full history replays from the
project's `kernel/` directory.

Output lands in `projects/my-video/out/`:

| file | purpose |
|---|---|
| `final.mp4` | 1080p30, burned captions, -14 LUFS audio |
| `thumbnail.png` | 1280x720 |
| `description.txt` | description + chapter timestamps |
| `metadata.json` | title options, tags, chapters, quality checks |
| `captions.srt` | upload sidecar (also used if `burn_captions: false`) |

`build` resumes where it left off (per-stage checkpoints in
`project.json`). Re-run one stage after a manual edit with
`--stage script` — downstream stages go stale and re-run on the next
`build`. `videoforge status <dir>` shows progress.

## Editing between stages

`project.json` is the whole project state and is meant to be edited:
tweak a scene's `narration` or `title`, then
`videoforge build <dir> --stage voice` (or just `--force` the stages you
care about). The stage runner regenerates everything downstream.

## Configuration (`videoforge.json` per project)

| key | default | notes |
|---|---|---|
| `llm_provider` | `claude-cli` | `anthropic` uses the SDK (default model `claude-opus-4-8`) |
| `llm_model` | `null` | override model for either provider |
| `tts_provider` | `edge` | `sapi` = offline Windows voices, estimated caption timing |
| `tts_voice` | `null` | style key (`male-narrator`, `female-warm`, `british-male`, ...) or raw edge id |
| `tts_rate` | `+0%` | speaking speed |
| `burn_captions` | `true` | `false` = clean video + SRT sidecar only |
| `scene_transition` | `null` | e.g. `{"kind": "fade", "duration_s": 0.4}` — crossfade every scene boundary |
| `pronunciation` | `{}` | text replacements applied before TTS |

## Tests & lint

```
python -m pytest
ruff check videoforge tests examples
```

Unit tests cover all deterministic logic (caption timing/grouping, SRT/ASS
emit, JSON extraction/repair, retry, project persistence, script parsing,
chapters). The live pipeline is exercised end-to-end via a real build —
LLM and TTS calls are behind provider seams, so everything else tests
offline with `FixtureProvider`.

## Extending it (plugins)

VideoForge has an Extension SDK: a plugin is a Python module that
contributes ops, copilot intents, export presets, LLM/TTS providers, and
shell commands — without modifying core. Plugins register through the same
extension points the core uses, so a plugin-added intent is previewable
and undoable exactly like a built-in one.

```bash
VIDEOFORGE_PLUGINS=vf_socialkit forge plugins            # list loaded plugins
VIDEOFORGE_PLUGINS=vf_socialkit forge export in.mp4 --preset square
```

See [examples/plugins/](examples/plugins/) for a working plugin and the
authoring guide.

## Design & plans

- [docs/VISION.md](docs/VISION.md) — the suite destination: layered
  architecture, the operation-log kernel rationale, AI-as-peer-client
  thesis, and a feature-by-feature map (benchmarks: Premiere, After
  Effects, Resolve, Descript, CapCut, Opus Clip, Runway)
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — what is built today:
  pipeline stages, provider seams, and the document kernel
- [docs/ROADMAP.md](docs/ROADMAP.md) — staged route S0→S8 with ship gates
  (transcript editor wedge → finishing → desktop shell → copilot/SDK →
  pro depth → native engine → services)
