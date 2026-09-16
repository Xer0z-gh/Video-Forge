"""`forge` — transcript-first editing of real footage on the kernel.

    forge ingest talk.mp4 -o projects/talk     probe + transcribe + detect
    forge transcript projects/talk             read the words
    forge cut projects/talk --fillers --silences
    forge cut projects/talk --phrase "let me start over"
    forge undo projects/talk                   one changeset back
    forge export projects/talk out.mp4         frame-accurate cuts render

Every command reopens the project from its journal; every cut is one
atomic, undoable changeset."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core import EditSession
from .core.timebase import ticks_to_s
from .core.transcript import (FILLERS, build_transcript, cut_words, find_phrase,
                              remove_fillers, tighten_silences)
from .export import PRESETS, XFADE_KINDS, plan_transitions, render_cuts, write_captions
from .ingest import ingest_media
from .repurpose import cut_clips


def _open(project_dir: str) -> EditSession:
    try:
        return EditSession.open(Path(project_dir) / "kernel")
    except FileNotFoundError:
        sys.exit(f"error: {project_dir} is not a forge project "
                 "(create one with `forge ingest <media> -o <dir>`)")


def _duration_s(session: EditSession) -> float:
    doc = session.doc
    return ticks_to_s(doc.sequences[doc.root_sequence_id].duration())


def cmd_ingest(args) -> None:
    transcriber = None
    if not args.no_stt:
        from .providers.transcribe import FasterWhisperTranscriber
        transcriber = FasterWhisperTranscriber(model_size=args.model,
                                               language=args.language)
    session = ingest_media(args.media, Path(args.out), transcriber=transcriber)
    doc = session.doc
    asset = next(iter(doc.assets.values()))
    print(f"ingested {args.media} -> {args.out}")
    print(f"  timeline: {_duration_s(session):.2f}s | "
          f"words: {len(asset.meta.get('words', []))} | "
          f"silences: {len(asset.meta.get('silences', []))} | "
          f"scene changes: {len(asset.meta.get('scene_changes', []))}")
    print(f"next: forge transcript {args.out}")
    print(f"      forge cut {args.out} --fillers --silences")


def cmd_transcript(args) -> None:
    session = _open(args.project)
    words = build_transcript(session.doc, session.doc.root_sequence_id)
    if not words:
        sys.exit("no transcript on this project (ingested with --no-stt?)")
    if args.text:
        print(" ".join(w.text for w in words))
        return
    line: list[str] = []
    line_start = None
    for w in words:
        if line_start is None:
            line_start = w.start
        line.append(w.text)
        if len(line) >= 12 or w.text.endswith((".", "!", "?")):
            print(f"[{ticks_to_s(line_start):7.2f}s] {' '.join(line)}")
            line, line_start = [], None
    if line:
        print(f"[{ticks_to_s(line_start):7.2f}s] {' '.join(line)}")


def cmd_cut(args) -> None:
    if not (args.fillers or args.silences or args.phrase):
        sys.exit("nothing to do: pass --fillers, --silences, and/or --phrase")
    session = _open(args.project)
    doc = session.doc
    seq_id = doc.root_sequence_id
    before = _duration_s(session)

    if args.phrase:
        hit = find_phrase(build_transcript(doc, seq_id), args.phrase)
        if hit is None:
            sys.exit(f"phrase not found in transcript: {args.phrase!r}")
        session.dispatch(cut_words(doc, seq_id, hit))
        print(f"cut phrase {args.phrase!r} "
              f"({ticks_to_s(hit[-1].end - hit[0].start):.2f}s)")
    if args.fillers:
        fillers = ({w.strip().lower() for w in args.filler_words.split(",")}
                   if args.filler_words else set(FILLERS))
        op, n = remove_fillers(doc, seq_id, fillers)
        if op:
            session.dispatch(op)
        print(f"removed {n} filler word(s)")
    if args.silences:
        op, n = tighten_silences(doc, seq_id, min_gap_s=args.min_gap,
                                 keep_s=args.keep)
        if op:
            session.dispatch(op)
        print(f"tightened {n} pause(s) longer than {args.min_gap}s")

    session.checkpoint()
    print(f"timeline: {before:.2f}s -> {_duration_s(session):.2f}s "
          "(each step above is one undo)")


def cmd_undo(args) -> None:
    session = _open(args.project)
    done = 0
    for _ in range(args.n):
        if not session.undo():
            break
        done += 1
    session.checkpoint()
    print(f"undid {done} changeset(s); timeline {_duration_s(session):.2f}s "
          f"(revision {session.doc.revision})")


def cmd_export(args) -> None:
    session = _open(args.project)
    doc = session.doc
    seq_id = doc.root_sequence_id
    cap = None
    if args.captions != "none":
        portrait = args.preset in ("shorts", "reels", "tiktok")
        transitions = plan_transitions(doc, seq_id)  # caption timing must
        cap = write_captions(doc, seq_id, Path(args.out).parent,  # match the render
                             orientation="portrait" if portrait else "landscape",
                             style=args.captions, transitions=transitions)
        if cap is None:
            print("export: no transcript; rendering without captions")
    stats = render_cuts(doc, Path(args.out), sequence_id=seq_id, crf=args.crf,
                        preset=args.preset, captions=cap, denoise=args.denoise,
                        encoder=args.encoder)
    streams = "+".join(k for k in ("video", "audio") if stats[k])
    extra = f", {stats['encoder']}" if stats.get("encoder") else ""
    print(f"exported {args.out}: {stats['duration_s']:.2f}s "
          f"({stats['segments']} segments, {streams}{extra}, "
          f"expected {stats['expected_s']:.2f}s)")


def cmd_clips(args) -> None:
    session = _open(args.project)
    llm = None
    if args.rank_llm:
        from .config import make_llm
        llm = make_llm({"llm_provider": args.llm_provider, "llm_model": None})
    out_dir = Path(args.out or (Path(args.project) / "clips"))
    manifest = cut_clips(session.doc, out_dir, count=args.count,
                         min_s=args.min, max_s=args.max, preset=args.preset,
                         captions=args.captions, llm=llm)
    print(f"\n{len(manifest)} clip(s) in {out_dir} (manifest.json):")
    for m in manifest:
        print(f"  {m['file']}  {m['duration_s']:.0f}s  score {m['score']}"
              f"  — {m['title']}")


def _make_llm(provider: str):
    """Build an LLM provider, or return None (copilot suggestions still work
    model-free) if the provider can't be constructed."""
    from .config import make_llm
    try:
        return make_llm({"llm_provider": provider, "llm_model": None})
    except Exception as e:
        print(f"note: LLM provider unavailable ({e}); "
              "natural-language copilot disabled, suggestions still work")
        return None


def _memory_path(project: str) -> Path:
    return Path(project) / "kernel" / "style_memory.jsonl"


def cmd_serve(args) -> None:
    from .media import find_tool
    from .previews import ensure_previews
    from .shell import KernelService
    from .shell.jobs import RenderQueue
    from .shell.server import serve
    session = _open(args.project)
    project_dir = Path(args.project)
    llm = None if args.no_ai else _make_llm(args.llm_provider)
    previews = {}
    try:
        previews = ensure_previews(session.doc, project_dir / "kernel" / "previews",
                                   find_tool("ffmpeg"), find_tool("ffprobe"),
                                   base_dir=project_dir)
    except Exception as e:  # previews are cosmetic — never block the editor
        print(f"note: preview generation failed ({e}); timeline shows flat clips")
    service = KernelService(session, llm=llm,
                            memory_path=_memory_path(args.project),
                            project_dir=project_dir, previews=previews,
                            render_queue=RenderQueue())
    serve(service, host=args.host, port=args.port)


def cmd_suggest(args) -> None:
    from .ai import analyze
    session = _open(args.project)
    doc = session.doc
    changes = analyze(doc, doc.root_sequence_id)
    if not changes:
        print("copilot: no suggestions — this timeline looks clean")
        return
    print(f"copilot: {len(changes)} suggestion(s):")
    for i, cs in enumerate(changes, 1):
        print(f"  [{i}] {cs.title}")
        for eff in cs.preview["effects"]:
            print(f"        - {eff}")
    if args.apply:
        from .ai import StyleMemory
        mem = StyleMemory(_memory_path(args.project))
        applied = 0
        for cs in changes:
            try:
                session.dispatch(cs.op)
                mem.record(cs, accepted=True)
                applied += 1
            except Exception as e:
                print(f"  skipped {cs.title!r}: {e}")
        session.checkpoint()
        print(f"applied {applied} suggestion(s) as journaled changesets")


def cmd_ask(args) -> None:
    from .ai import StyleMemory, compile_request
    session = _open(args.project)
    doc = session.doc
    llm = _make_llm(args.llm_provider)
    if llm is None:
        sys.exit("error: natural-language editing needs an LLM provider")
    mem = StyleMemory(_memory_path(args.project))
    print(f"copilot: compiling {args.request!r}...")
    try:
        cs = compile_request(doc, doc.root_sequence_id, args.request, llm,
                             mem.style_hint())
    except Exception as e:
        sys.exit(f"copilot error: {e}")
    if cs is None:
        print("copilot: nothing to change")
        return
    print(f"\nproposed changeset: {cs.title}")
    for eff in cs.preview["effects"]:
        print(f"  - {eff}")
    for skip in cs.source.get("skipped", []):
        print(f"  (skipped {skip})")
    if not args.yes:
        print("\n(preview only; re-run with --yes to apply)")
        return
    session.dispatch(cs.op)
    mem.record(cs, accepted=True)
    session.checkpoint()
    print("applied as one journaled changeset (undo with `forge undo`)")


def cmd_transitions(args) -> None:
    from .core.edits import set_transitions
    session = _open(args.project)
    doc = session.doc
    duration = 0.0 if args.remove else args.duration
    op = set_transitions(doc, doc.root_sequence_id, kind=args.kind,
                         duration_s=duration)
    if op is None:
        print("no clip boundaries to change")
        return
    session.dispatch(op)
    session.checkpoint()
    if args.remove:
        print(f"removed transitions from {len(op)} boundary(ies) (one undo)")
    else:
        print(f"set {args.kind} ({args.duration}s) on {len(op)} boundary(ies) "
              "(one undo); exports now crossfade, captions auto-compensate")


def cmd_plugins(args) -> None:
    from .plugins.registry import REGISTRY
    if not REGISTRY.plugins:
        print("no plugins loaded (set VIDEOFORGE_PLUGINS=<module>[,<module>])")
        return
    print(f"{len(REGISTRY.plugins)} plugin(s) loaded:")
    for p in REGISTRY.plugins:
        print(f"  {p['name']} {p.get('version', '?')} [{p.get('origin', '?')}]")
        for c in p.get("contributions", []):
            print(f"      + {c}")


def cmd_status(args) -> None:
    session = _open(args.project)
    doc = session.doc
    seq = doc.sequences[doc.root_sequence_id]
    words = build_transcript(doc, doc.root_sequence_id)
    print(f"project:  {doc.name}")
    print(f"timeline: {_duration_s(session):.2f}s | "
          f"tracks: {len(seq.tracks)} | "
          f"clips: {sum(len(t.clips) for t in seq.tracks)}")
    print(f"words:    {len(words)} | revision: {doc.revision} | "
          f"undoable changesets: {len(session.undo_stack)}")


def main(argv=None) -> None:
    # transcripts carry unicode (accents, smart quotes); the default Windows
    # console code page would mangle them
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    # discover plugins before building the parser so their presets/intents
    # show up in --preset choices etc. Plugin failures are warnings, not fatal.
    from .plugins import load_plugins
    _, plugin_errors = load_plugins()
    for err in plugin_errors:
        print(f"plugin warning: {err}", file=sys.stderr)

    p = argparse.ArgumentParser(
        prog="forge",
        description="Transcript-first editing of real footage: ingest, cut "
                    "by text, export. Non-destructive; every edit is an "
                    "undoable journaled changeset.")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("ingest",
                       help="import media: probe, transcribe, detect silences/scenes")
    g.add_argument("media")
    g.add_argument("-o", "--out", required=True, help="project directory to create")
    g.add_argument("--model", default="base",
                   help="faster-whisper model (tiny/base/small/medium; default base)")
    g.add_argument("--language", default=None, help="e.g. en; default autodetect")
    g.add_argument("--no-stt", action="store_true", help="skip transcription")
    g.set_defaults(fn=cmd_ingest)

    t = sub.add_parser("transcript", help="print the transcript with timestamps")
    t.add_argument("project")
    t.add_argument("--text", action="store_true", help="plain text, no timestamps")
    t.set_defaults(fn=cmd_transcript)

    c = sub.add_parser("cut", help="edit the video by editing the text")
    c.add_argument("project")
    c.add_argument("--fillers", action="store_true", help="remove um/uh/er/hmm")
    c.add_argument("--filler-words", help="comma-separated override list")
    c.add_argument("--silences", action="store_true", help="tighten long pauses")
    c.add_argument("--min-gap", type=float, default=0.6,
                   help="pause length that counts as silence (s)")
    c.add_argument("--keep", type=float, default=0.25,
                   help="breathing room kept on each side of a cut pause (s)")
    c.add_argument("--phrase", help="cut the first occurrence of this phrase")
    c.set_defaults(fn=cmd_cut)

    u = sub.add_parser("undo", help="undo the last changeset "
                                    "(undoing an undo re-applies it)")
    u.add_argument("project")
    u.add_argument("-n", type=int, default=1, help="number of changesets")
    u.set_defaults(fn=cmd_undo)

    e = sub.add_parser("export", help="render the timeline (frame-accurate cuts)")
    e.add_argument("project")
    e.add_argument("out")
    e.add_argument("--preset", choices=sorted(PRESETS), default=None,
                   help="platform target (youtube/shorts/reels/tiktok/podcast); "
                        "default keeps source framing")
    e.add_argument("--captions", choices=["none", "static", "karaoke"],
                   default="none", help="burn captions from the edited transcript")
    e.add_argument("--denoise", action="store_true", help="broadband noise reduction")
    e.add_argument("--encoder", choices=["auto", "cpu", "gpu"], default="auto",
                   help="auto uses NVENC when present, else libx264")
    e.add_argument("--crf", type=int, default=20)
    e.set_defaults(fn=cmd_export)

    cl = sub.add_parser("clips", help="repurpose long-form into ranked shorts")
    cl.add_argument("project")
    cl.add_argument("-o", "--out", default=None, help="output dir (default <project>/clips)")
    cl.add_argument("-n", "--count", type=int, default=3, help="number of clips")
    cl.add_argument("--min", type=float, default=15, help="min clip length (s)")
    cl.add_argument("--max", type=float, default=60, help="max clip length (s)")
    cl.add_argument("--preset", choices=["shorts", "reels", "tiktok", "youtube"],
                    default="shorts")
    cl.add_argument("--captions", choices=["none", "static", "karaoke"],
                    default="karaoke")
    cl.add_argument("--rank-llm", action="store_true",
                    help="re-rank + title the top candidates with an LLM")
    cl.add_argument("--llm-provider", default="claude-cli")
    cl.set_defaults(fn=cmd_clips)

    sv = sub.add_parser("serve", help="open the timeline editor (local web shell)")
    sv.add_argument("project")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8760)
    sv.add_argument("--llm-provider", default="claude-cli")
    sv.add_argument("--no-ai", action="store_true",
                    help="disable the natural-language copilot (suggestions stay on)")
    sv.set_defaults(fn=cmd_serve)

    sg = sub.add_parser("suggest", help="proactive copilot suggestions (model-free)")
    sg.add_argument("project")
    sg.add_argument("--apply", action="store_true", help="apply all suggestions")
    sg.set_defaults(fn=cmd_suggest)

    ak = sub.add_parser("ask", help="edit with a natural-language request")
    ak.add_argument("project")
    ak.add_argument("request", help='e.g. "cut the intro and remove fillers"')
    ak.add_argument("--yes", action="store_true", help="apply without preview-only")
    ak.add_argument("--llm-provider", default="claude-cli")
    ak.set_defaults(fn=cmd_ask)

    tr = sub.add_parser("transitions",
                        help="set crossfades on every clip boundary (undoable)")
    tr.add_argument("project")
    tr.add_argument("--kind", choices=sorted(XFADE_KINDS), default="fade")
    tr.add_argument("--duration", type=float, default=0.5, help="seconds")
    tr.add_argument("--remove", action="store_true", help="clear transitions")
    tr.set_defaults(fn=cmd_transitions)

    pl = sub.add_parser("plugins", help="list loaded extension plugins")
    pl.set_defaults(fn=cmd_plugins)

    s = sub.add_parser("status", help="timeline, transcript, and history state")
    s.add_argument("project")
    s.set_defaults(fn=cmd_status)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
