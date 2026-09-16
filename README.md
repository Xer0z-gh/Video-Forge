# VideoForge

A local, Premiere-style video editor where every edit — a clip you drag,
a cut the AI proposes — is one of 19 typed, invertible operations written
to an append-only journal, so undo survives closing the program. The AI
cannot author an operation at all: natural language routes through a
fixed vocabulary of 7 intents, and the kernel's deterministic builders
produce the validated ops.

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![211 tests passing](https://img.shields.io/badge/tests-211%20passing-brightgreen)
![runtime dependencies: 2](https://img.shields.io/badge/runtime%20deps-2-lightgrey)

![The forge editor: clickable transcript, program monitor, journaled timeline with waveforms and thumbnail strips, copilot panel](docs/images/editor.png)

*`forge serve` on an ingested recording — the transcript on the left is the
edit surface; the timeline below it is what the journal replays.*

An AI-first video production platform, in two parts that share one
document model:

**The editor (`forge`)** — ingest real footage, edit it by editing its
transcript, and finish it: a browser-based NLE with a program monitor,
scopes, color grading, and frame-accurate ffmpeg renders. Non-destructive
throughout — the source file is never touched and the full history
replays from the project's `kernel/` directory.

**The generation pipeline (`videoforge`)** — one command turns a brief
(topic, goal, audience, length, writing/voice/visual style) into a
rendered, captioned, loudness-normalized MP4 with thumbnail, title
options, description, tags, and chapters. Upload-ready.

```
brief -> script -> narration -> visuals -> scene clips -> captions -> assembly -> package
```

No per-render API bill on a machine that already runs Claude Code: scripts
go through the local `claude` CLI under your existing login, narration
through free Microsoft Edge neural voices (word-level timestamps drive the
exact captions), rendering through ffmpeg. Set `llm_provider: anthropic`
instead if you would rather pay per token.

## Measured, not asserted

| | | how to check |
|---|---|---|
| **211 tests, all passing** (last run 2026-09-16) | caption timing/grouping, SRT/ASS emit, JSON extraction/repair, retry, project persistence, script parsing, chapters | `python -m pytest -q` |
| **11 of them** cover the editor's HTTP trust boundary | cross-origin edits rejected, rebound `Host` cannot read state, static sibling cannot escape the root, public bind rejected | `python -m pytest tests/test_http_security.py -q` |
| **Undo survives a process restart** | the reopened session replays its journal to a byte-identical document | `tests/test_forge_surface.py::test_undo_stack_survives_reopen`, `tests/test_kernel_session.py::test_journal_replay_reconstructs_document` |
| **The cuts are in the file, not just the timeline** | an export was re-transcribed by whisper with no knowledge of the edit: 45 words -> 42, zero fillers remaining | `docs/BUILD-LOG.md`, S2 |
| **2 runtime dependencies** — `edge-tts`, `Pillow` | everything else is an optional extra (Anthropic SDK, faster-whisper, dev tools) | `pyproject.toml` |
| **1,482 lines of vanilla JS**, no framework, no build step | served by a Python-stdlib HTTP server — no node_modules, no bundler, no web framework | `videoforge/shell/static/app.js`, `videoforge/shell/server.py` |

The editor server is unauthenticated, so its trust boundary is "local
same-origin only", and it is enforced rather than assumed: every GET and
POST (static files included) must carry exactly one `Host` header equal
to `localhost:<port>` or `127.0.0.1:<port>`, at most one `Origin` and it
must match, and `Sec-Fetch-Site: cross-site` is rejected outright — a 403
before any route runs, which closes DNS-rebinding reads of `/api/state`
and cross-origin POSTs to `/api/edit`. `make_server` raises `ValueError`
on any bind other than loopback, so the editor cannot be exposed by
accident.

LLM and TTS calls sit behind provider seams, so every stage except those
two runs offline in tests against `FixtureProvider`. The live path is
verified by hand-run builds on real footage, recorded with their output in
[docs/BUILD-LOG.md](docs/BUILD-LOG.md).

## The editor (`forge serve`)

```
forge serve projects/talk          # opens the timeline editor at :8760
```

A local, Premiere-style NLE over the document kernel, with two workspaces.

**Editing** — Premiere chrome throughout: tabbed panel headers, a
vertical tool rail, track lanes with mute/lock headers, ruler +
drag-scrubbable blue playhead, audio meters.

- **Program monitor** that plays your source *through the edit* — it
  jumps the cuts in real time, with transport controls, HH:MM:SS:FF
  timecode, frame stepping, and J/K/L speed control
- **Scopes** — luma + RGB histogram and luma waveform
- **Color grading** — exposure / contrast / saturation / gamma /
  temperature, rendered through ffmpeg and previewed live on the monitor
- **Clickable transcript** — cut a word from the video by cutting it
  from the text
- **Edge-drag trimming** — left edge trims the in-point, right edge the
  duration, clamped against neighbors and source length
- **A/V-linked clips** — video and its audio move, trim and split
  together, with a Linked-Selection toggle to override
- **Snapping** (N), selection + **razor** tools (V/C), split-at-playhead,
  **in/out points** (I/O, X clears) with in→out range renders
- **Per-cut transitions** — 12 crossfade kinds, editable from Effect
  Controls; captions auto-compensate
- Remove fillers / tighten silences, journaled undo/redo, command palette
  (Ctrl+K)
- **Copilot** panel — previewable changesets (model-free analysis or
  natural-language requests) with one-click apply

The UI is a pure client: every action is a kernel operation dispatched
over HTTP, so it inherits undo, version history and crash recovery from
the document model. The stdlib server has no framework dependency; the
same UI is what a native desktop wrapper would embed later.

**Clips** — short-form repurposing over the *edited* timeline. Type what
you're looking for, or nothing, and one click scores candidate moments on
hooks, pacing, self-containedness and query match, returning ranked cards:
9:16 poster frame, score, bolded hook, reason tags. Each card exports as
its own background render — vertical shorts/reels/tiktok, karaoke
captions, window-accurate transitions, loudness normalized.

The timeline draws real media: waveform envelopes on audio, thumbnail
strips on video, generated once per asset and cached. The **Renders** tab
queues background exports that work from a snapshot, so editing continues
while ffmpeg runs. Muted tracks are skipped on export; locked tracks
reject edits kernel-side, not just in the UI. Panels and the timeline are
drag-resizable.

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

## The document kernel

`videoforge/core/` is the foundation both halves sit on: non-destructive
projects where every edit (human or AI) is a typed, invertible, journaled
operation. Undo/redo, version history, crash recovery, nested
compositions, keyframes on every property, and transcript-based editing
are structural guarantees of the model, not bolted-on features.

## From the command line (`forge`)

The same kernel, no browser — every command below is one undo:

```
forge ingest talk.mp4 -o projects/talk         # probe + transcribe + detect
forge transcript projects/talk                 # read it
forge cut projects/talk --fillers --silences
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
fallback. Transcription needs `pip install -e ".[stt]"` (faster-whisper,
local, free).

## Generate a video from a brief (`videoforge`)

```
videoforge new projects/my-video --topic "Why the Sahara was once green" --minutes 5
videoforge build projects/my-video
```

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

### Editing between stages

`project.json` is the whole project state and is meant to be edited:
tweak a scene's `narration` or `title`, then
`videoforge build <dir> --stage voice` (or just `--force` the stages you
care about). The stage runner regenerates everything downstream.

## Install

```
pip install -e ".[dev]"
```

Requirements:

- Python 3.11+, ffmpeg on PATH (`winget install Gyan.FFmpeg`)
- LLM: Claude Code's `claude` CLI (default) **or** `pip install anthropic`
  + API credentials
- TTS: network for edge-tts (default) **or** nothing — Windows SAPI
  fallback works offline

Run the checks:

```
python -m pytest
ruff check videoforge tests examples
```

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
- [docs/BUILD-LOG.md](docs/BUILD-LOG.md) — dated record of what shipped
  each session, with the verification for each entry

## Licence

Source-available for review: all rights reserved, no licence granted yet —
ask me if you want one. ffmpeg is invoked as an external binary and is not
distributed with this repository.

## Contact

Built by Tanner. I take fixed-price work on tools like this one — desktop
apps, internal tools, browser extensions, automations.

94666951+Xer0z-gh@users.noreply.github.com
