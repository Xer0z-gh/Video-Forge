# VideoForge — Architecture

VideoForge is an AI video production pipeline: one command turns a brief
(topic, goal, audience, length, styles) into a rendered, captioned,
upload-ready YouTube video plus thumbnail and SEO metadata.

This document describes the architecture as built (v0.1) and where each
piece of the full product vision plugs in later. Scope decisions live in
`ROADMAP.md`.

## Design principles

1. **Golden path first.** The spine of the product is
   `brief → script → narration → visuals → timeline → render → package`.
   Everything else (GUI editor, publishing, analytics, agent swarms) is a
   consumer or producer of the artifacts this spine creates. We build the
   spine end-to-end before widening any single phase.

2. **Artifacts are the state.** A project is a directory. `project.json`
   is the single source of truth; every stage reads it, mutates it, writes
   artifacts next to it, and saves. Benefits:
   - Crash recovery and resume for free (each stage checkpoint-saves).
   - The future timeline UI is *a view over the same file* — no migration.
   - Everything is inspectable and hand-editable between stages
     (edit the script JSON, re-run `build` — downstream stages regenerate).

3. **Providers are pluggable, stages are fixed contracts.** LLM and TTS
   engines sit behind small ABCs selected by config, never imported by
   stages directly. Adding ElevenLabs or a local model touches one file.

4. **Deterministic where possible.** Caption timing, chapter timestamps,
   loudness targets, and quality metrics are computed, not asked of a
   model. LLMs write words; math places them in time.

## Module map

```
videoforge/
  core/             DOCUMENT KERNEL — the suite foundation (see below
                    and docs/VISION.md): model, ops, journal, session,
                    edit builders, transcript surface, caption kit
                    (static/karaoke), pipeline importer
  cli.py            `videoforge` CLI: generation pipeline (new/build/status)
  forge_cli.py      `forge` CLI: transcript-first editing of real footage
  ingest.py         media -> kernel project (probe, STT, silence/scene detect)
  export.py         renderer: cuts + presets + caption burn + mastering + NVENC
  repurpose.py      long-form -> ranked captioned shorts (Opus-Clip-class)
  ai/               AI copilot (S5): previewable op-changesets
    changeset.py    Changeset — proposed edit + computed preview
    intent.py       NL -> fixed intent vocabulary -> validated ops
    suggest.py      model-free detectors -> ranked changesets
    memory.py       StyleMemory — accept/reject log + prompt hint
  plugins/          Extension SDK (S5.5): additive-only registration
    registry.py     ExtensionRegistry — validated facade over the
                    kernel's op/intent/preset/provider extension points
    loader.py       discovery (explicit/env/entry points) + isolation
  previews.py       cached per-asset peak envelopes + thumbnail strips
  shell/            desktop shell (S4): client of the kernel over ops
    service.py      KernelService — editor API (state/dispatch/undo/edits/
                    copilot/render queue/clip repurposing)
    server.py       stdlib HTTP adapter over KernelService (+ peaks/thumbs
                    + range-capable /media streaming outside the lock)
    jobs.py         background render queue (snapshot-isolated, window-aware)
    static/         single-page Premiere×Opus UI: Edit workspace (program
                    monitor w/ cut-following playback, transport + timecode,
                    track M/L, razor, transcript, copilot, renders) and
                    Clips workspace (scored moments -> windowed exports)
  project.py        Brief, Scene, WordTiming, ScriptMeta, Project (+ JSON I/O)
  pipeline.py       ordered stage runner: resume, force, per-stage checkpoint
  config.py         per-project videoforge.json (providers, voice, flags)
  media.py          ffmpeg/ffprobe discovery + run helpers + probe
  providers/
    __init__.py     retry wrapper, ProviderError
    llm.py          LLMProvider ABC; ClaudeCLI, AnthropicAPI, Fixture
    tts.py          TTSProvider ABC; EdgeTTS (word timings), SAPI (offline)
    transcribe.py   Transcriber ABC; FasterWhisper (local STT), Fixture
  stages/
    script.py       brief -> outline/script/SEO meta (LLM, strict JSON)
    voice.py        script -> per-scene audio + word timings
    visuals.py      scenes -> 1920x1080 scene cards; thumbnail renderer
    scenes.py       card+audio -> per-scene clip (Ken Burns, fades) [ffmpeg]
    captions.py     caption sidecars via the kernel caption kit (unified)
    assemble.py     assembly via the kernel renderer (one renderer,
                    two front doors) — crossfades, 2-pass loudnorm, NVENC
    package.py      thumbnail, title/description/tags/chapters, quality report
```

### Pipeline order and stage contracts

```
script -> voice -> visuals -> scenes -> captions -> assemble -> package
```

Each stage is `run(project, ctx) -> None`: it mutates the `Project`,
writes artifacts under the project dir, and must be idempotent (re-running
overwrites its own outputs only). The runner records completion in
`project.stages` and saves after every stage, so a crash resumes at the
failed stage. `--force` / `--stage` re-run stages after manual edits.

Why `scenes` before `captions`: caption timestamps are globalized using
the *measured* duration of each rendered scene clip (ffprobe), not the
intended duration — this absorbs encoder frame rounding so captions stay
in sync in long videos.

## Data model (project.json)

```jsonc
{
  "schema_version": 1,
  "brief":       { "topic", "goal", "audience", "target_minutes",
                   "writing_style", "voice", "video_style" },
  "script_meta": { "title_options", "hook", "description", "tags",
                   "thumbnail_text" },
  "scenes": [ {
      "id", "title", "narration", "visual",
      "audio_path", "image_path", "video_path",
      "duration",                    // measured seconds of rendered clip
      "words": [{ "word", "start", "end" }]   // scene-relative seconds
  } ],
  "stages": { "script": "done", ... }          // checkpoint markers
}
```

The scene list **is** the v1 timeline: an ordered track of clips with
audio, visuals, and word-level timing. The future editor adds parallel
tracks (`tracks: []`, schema v2, additive) without breaking v1 projects.

## Provider system

```python
class LLMProvider(ABC):  def complete(prompt, system, max_tokens) -> str
class TTSProvider(ABC):  def synth(text, out_path) -> list[WordTiming] | None
```

Selected in `videoforge.json`:

| key            | options                | default      | notes |
|----------------|------------------------|--------------|-------|
| `llm_provider` | `claude-cli`, `anthropic`, `fixture` | `claude-cli` | CLI uses the local `claude` login — no API key, no extra cost |
| `llm_model`    | any model id / alias   | CLI default / `claude-opus-4-8` | |
| `tts_provider` | `edge`, `sapi`         | `edge`       | edge = free MS neural voices **with word timestamps**; sapi = offline fallback, timings estimated |

All provider calls go through `with_retry` (3 attempts, exponential
backoff) — transient network/API failures don't kill a 20-minute build.
`FixtureProvider` makes every LLM-dependent stage unit-testable offline.

**Adding a provider** = implement the ABC in `providers/`, register it in
the factory in `config.py`. No stage code changes. This is the seam where
ElevenLabs (TTS), image models (a future `ImageProvider`), and music
models plug in.

## Timing model

- Scene clip duration = narration audio + 0.35 s breathing gap; fades
  0.3 s in/out soften cuts without shifting the timeline.
- Word timings come from the TTS engine (edge-tts word boundaries).
  When an engine can't provide them (SAPI), `captions.estimate_timings`
  distributes words proportionally to length across the measured audio.
- Global caption/chapter time = cumulative sum of *measured* clip
  durations. Chapters are emitted from scene starts (YouTube format).

## Rendering

ffmpeg only, resolved via PATH/winget with config override:

- per-scene: 4K-upscale → `zoompan` (alternating in/out Ken Burns) →
  fades → x264 CRF 20 / AAC 44.1 kHz stereo, exact `-t`
- final assembly runs on the **kernel renderer** (`export.render_cuts` —
  the same code behind `forge export`): filter-script graph, optional
  scene crossfades with caption compensation, ASS burn, **two-pass
  loudnorm to -14 LUFS**, NVENC with libx264 fallback
- verification: the renderer checks rendered-vs-expected duration; the
  package stage probes streams and feeds the quality report

## Quality gate (package stage)

`report.json` + console summary: measured duration vs target, words/min
vs 150 target, caption coverage %, output loudness, file size, and
pass/warn checks. Honest metrics only — predicted CTR/retention scoring
is deferred until there's data to calibrate against (see roadmap M5).

## The document kernel (`videoforge/core/`)

The suite's foundation (full rationale in `VISION.md`). A project is a
`Document` (assets, sequences, tracks, clips, nested compositions,
keyframeable `Property` on everything). Every edit is a typed, invertible
`Op` whose `apply(doc)` validates first, mutates second, and returns its
inverse; ops are journaled (append-only JSONL + snapshots) so undo/redo,
version history, crash recovery, and deterministic replay are structural
guarantees, not features. Time is integer ticks at 705,600,000/s (the
flick) — exact for all professional frame rates and audio rates.

- `model.py` — data + lookups + referential integrity (cycle checks for
  nested comps, asset/sequence reference guards)
- `ops.py` — primitive operations + `CompositeOp` (atomic changesets with
  mid-failure rollback); deterministic: ids chosen at build time
- `edits.py` — builders that compose primitives (ripple delete, multi-span
  cuts) by simulating against a document copy
- `journal.py` / `session.py` — persistence, dispatch/undo/redo,
  auto-snapshots, torn-write tolerance
- `transcript.py` — word timings projected through clip geometry; filler
  and silence removal compile to op changesets (the first AI intent
  surface)
- `importer.py` — S0 pipeline projects become kernel documents

The kernel and `EditSession` are deliberately single-threaded (no locks
in the data model); concurrency is a transport concern — the shell's
HTTP server serializes all service access per server, verified by a
parallel-mutation test.

The AI never mutates a project directly: it emits the same ops a human
does, bundled as `CompositeOp` changesets — previewable, atomic,
undoable. That contract is the heart of the suite design, and the S5
copilot (`videoforge/ai/`) is its first realization: the LLM routes a
request to a fixed intent vocabulary, the kernel's builders produce the
validated ops, and a `Changeset` previews the effect before anything is
applied. A malformed or hostile model reply can at worst select a no-op —
it can never author a raw operation or corrupt the timeline.

## Extensibility (`videoforge/plugins/`)

Plugins are additive only. The kernel's op registry, the copilot's intent
vocabulary, the export preset table, and the provider factories are all
module-level dicts — the natural extension points. `ExtensionRegistry`
validates and writes into those dicts; it never monkey-patches, and
nothing in a lower layer imports the plugin layer. So a plugin is a top-
layer module that contributes downward through published APIs, core runs
unchanged with zero plugins, and a plugin-added intent is previewable and
undoable exactly like a built-in one (it produces the same validated ops).
The loader isolates failures per-plugin and gates on an API version. See
`examples/plugins/` for a working out-of-package plugin.

## Where the rest of the product vision lands

| Vision item | Now (v0.1) | Grows into |
|---|---|---|
| Idea generation / ranking | — | M2 `ideate` command: N concepts + LLM-heuristic scores (labeled estimates) |
| Research + citations | folded into script prompt | M2 research stage w/ web search provider, sources.json |
| Voice cloning / emotion | edge voice + rate config | provider seam (ElevenLabs impl) |
| B-roll / image gen | typographic scene cards | `ImageProvider` (stock APIs, gen models) feeding same `image_path` slot |
| Music / SFX | `music_path` config (user-supplied bed, ducked) | music provider + auto-ducking |
| Timeline editor GUI | `project.json` is hand-editable; stages re-run | M4 local web UI editing the same file |
| AI agents | deterministic stage runner | per-stage agents behind the same Stage contract, message bus only when parallel specialization pays for itself |
| Memory system | per-project artifacts + build.log | M5 cross-project store (what worked, styles, analytics) |
| Publishing | upload-ready folder (`final.mp4`, `thumbnail.png`, `metadata.json`, `captions.srt`) | M6 YouTube Data API upload (needs user OAuth setup) |
| Plugins | provider registry | entry-point discovery once third parties exist |

The "agents" note deserves one sentence: a pipeline stage with a clear
contract *is* the unit an agent would own. Running them as cooperating
LLM processes adds cost and failure modes that only pay off when stages
need to negotiate (e.g. fact-checker rejecting script claims). The
architecture keeps that door open without paying for it today.
