"""Export path: kernel document -> rendered media via ffmpeg.

Frame-accurate cuts (always re-encodes; stream-copy can only cut on
keyframes) plus the S3 finishing layer:

- platform presets (incl. vertical blur-pad) and caption burn
- transitions: clip-boundary crossfades (xfade/acrossfade) read from
  document data, with caption timing compensated for the overlap
- keyframe compiler v1: animated `volume` becomes a per-frame ffmpeg
  expression; `opacity` edge ramps become fade filters (mid-clip opacity
  animation waits for the compositor)
- audio mastering: two-pass loudnorm to the requested target
- NVENC when the machine has it, with a libx264 fallback

The filter graph goes through -filter_complex_script so hundreds of
segments don't hit command-line limits."""

from __future__ import annotations

import json
import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .core.captions import ass_karaoke, ass_static, group_transcript
from .core.model import Document
from .core.timebase import s_to_ticks, ticks_to_s
from .core.transcript import TranscriptWord, build_transcript
from .media import MediaError, find_tool, probe, run_ffmpeg

LOUDNORM_VIDEO = "I=-14:TP=-1.5:LRA=11"   # YouTube playback target
LOUDNORM_PODCAST = "I=-16:TP=-1.5:LRA=11"

_VERTICAL = {"width": 1080, "height": 1920, "fit": "blurpad",
             "loudnorm": LOUDNORM_VIDEO}
PRESETS: dict[str, dict] = {
    "youtube": {"width": 1920, "height": 1080, "fit": "pad",
                "loudnorm": LOUDNORM_VIDEO},
    "shorts": dict(_VERTICAL),
    "reels": dict(_VERTICAL),
    "tiktok": dict(_VERTICAL),
    "podcast": {"audio_only": True, "loudnorm": LOUDNORM_PODCAST},
}

XFADE_KINDS = {"fade", "dissolve", "wipeleft", "wiperight", "slideleft",
               "slideright", "smoothleft", "smoothright", "circleopen",
               "circleclose", "fadeblack", "fadewhite"}

# Color-grade effect: neutral values (a grade at these = no-op, no filter
# emitted). Rendered via ffmpeg eq (exposure/contrast/saturation/gamma) and
# colorbalance (temperature warm↔cool), so it works on any ffmpeg build.
COLOR_DEFAULTS = {"exposure": 0.0, "contrast": 1.0, "saturation": 1.0,
                  "gamma": 1.0, "temperature": 6500.0}
COLOR_RANGES = {"exposure": (-1.0, 1.0), "contrast": (0.0, 3.0),
                "saturation": (0.0, 3.0), "gamma": (0.1, 3.0),
                "temperature": (3000.0, 10000.0)}

_PRESET_KEYS = {"width", "height", "fit", "loudnorm", "audio_only"}
_TRANSITION_HEADROOM = s_to_ticks(0.05)  # media each side must keep


def register_preset(name: str, config: dict) -> None:
    """Add an export preset (plugin SDK). Config keys: width, height, fit
    ('pad'|'blurpad'), loudnorm (str), audio_only (bool)."""
    unknown = set(config) - _PRESET_KEYS
    if unknown:
        raise MediaError(f"preset {name!r} has unknown keys: {sorted(unknown)}")
    if not config.get("audio_only") and not (config.get("width") and config.get("height")):
        raise MediaError(f"preset {name!r} needs width+height or audio_only")
    PRESETS[name] = dict(config)


@dataclass
class Segment:
    path: str
    start_s: float  # media-relative
    end_s: float
    video_filters: tuple[str, ...] = ()
    audio_filters: tuple[str, ...] = ()

    @property
    def length_s(self) -> float:
        return self.end_s - self.start_s


@dataclass
class Transition:
    after_index: int  # boundary follows segments[after_index]
    at: int           # boundary position (output-local ticks, pre-overlap)
    duration: int     # ticks actually cross-faded (clamped to media)
    kind: str

    @property
    def duration_s(self) -> float:
        return ticks_to_s(self.duration)


# ------------------------------------------------------------- planning

def _planned_clips(doc: Document, sequence_id: str | None,
                   window: tuple[int, int] | None):
    """Shared clip iteration/validation for segment and transition planning."""
    seq = doc.sequence(sequence_id or doc.root_sequence_id)
    track = next((t for t in seq.tracks
                  if t.kind == "video" and t.clips and not t.muted), None)
    if track is None:
        track = next((t for t in seq.tracks
                      if t.kind == "audio" and t.clips and not t.muted), None)
    if track is None:
        raise MediaError("nothing to export: no unmuted tracks with clips")
    entries = []
    for clip in track.clips:  # kernel invariant: sorted, non-overlapping
        if not clip.enabled:
            continue
        if clip.source.get("type") != "asset":
            raise MediaError(f"cuts-only export supports asset clips; clip "
                             f"{clip.id!r} uses a {clip.source.get('type')!r} "
                             "source (nested render lands with the compositor)")
        if abs(clip.speed - 1.0) > 1e-9:
            raise MediaError(f"clip {clip.id!r} has speed {clip.speed}; "
                             "speed ramps land with the compositor")
        cs, ce = clip.start, clip.end
        if window is not None:
            w0, w1 = window
            if ce <= w0 or cs >= w1:
                continue
            ov0, ov1 = max(cs, w0), min(ce, w1)
        else:
            ov0, ov1 = cs, ce
        asset = doc.assets[clip.source["ref"]]
        if not asset.path:
            raise MediaError(f"asset {asset.id!r} has no media path")
        entries.append((clip, asset, ov0, ov1))
    if not entries:
        raise MediaError("nothing to export in the selected range")
    return seq, entries


# --------------------------------------------- keyframe -> filter compiler

def _fmt_num(v: float) -> str:
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-") else "0"


def _interp_before(kfs, t: int) -> str:
    last = "linear"
    for k in kfs:
        if k.t <= t:
            last = k.interp
        else:
            break
    return last


def _interval_points(prop, rel0: int, rel1: int):
    """Sample an animated Property over a segment's clip-relative window as
    (t_seconds_segment_local, value, interp) points, or None if the values
    aren't numeric."""
    kfs = prop.keyframes
    if not kfs:
        return None
    try:
        pts = [(0.0, float(prop.value_at(rel0)), _interp_before(kfs, rel0))]
        for k in kfs:
            if rel0 < k.t < rel1:
                pts.append((ticks_to_s(k.t - rel0), float(k.value), k.interp))
        end_t = ticks_to_s(rel1 - rel0)
        if end_t > pts[-1][0] + 1e-9:
            pts.append((end_t, float(prop.value_at(rel1)), "hold"))
    except (TypeError, ValueError):
        return None
    return pts


def piecewise_expr(pts) -> str:
    """Points -> an ffmpeg per-frame expression in t (piecewise linear,
    honoring hold interpolation)."""
    if len(pts) == 1:
        return _fmt_num(pts[0][1])
    expr = _fmt_num(pts[-1][1])
    for (t0, v0, interp), (t1, v1, _n) in reversed(list(zip(pts, pts[1:]))):
        if interp == "hold" or t1 - t0 < 1e-9 or abs(v1 - v0) < 1e-12:
            seg = _fmt_num(v0)
        else:
            seg = (f"({_fmt_num(v0)}+({_fmt_num(v1 - v0)})*"
                   f"(t-{_fmt_num(t0)})/{_fmt_num(t1 - t0)})")
        expr = f"if(lt(t,{_fmt_num(t1)}),{seg},{expr})"
    if pts[0][0] > 1e-9:
        expr = f"if(lt(t,{_fmt_num(pts[0][0])}),{_fmt_num(pts[0][1])},{expr})"
    return expr


def _volume_filters(clip, rel0: int, rel1: int) -> tuple[tuple[str, ...], bool]:
    prop = clip.properties.get("volume")
    if prop is None:
        return (), False
    pts = _interval_points(prop, rel0, rel1)
    if pts is None:  # static (or non-numeric) value
        try:
            v = float(prop.value_at(rel0))
        except (TypeError, ValueError):
            return (), True
        return ((f"volume={_fmt_num(v)}",) if abs(v - 1.0) > 1e-9 else ()), False
    if all(abs(p[1] - pts[0][1]) < 1e-9 for p in pts):
        v = pts[0][1]
        return ((f"volume={_fmt_num(v)}",) if abs(v - 1.0) > 1e-9 else ()), False
    return (f"volume=volume='{piecewise_expr(pts)}':eval=frame",), False


def _opacity_filters(clip, rel0: int, rel1: int) -> tuple[tuple[str, ...], bool]:
    """Opacity ramps at segment edges compile to fade filters; anything
    fancier is reported unsupported (compositor territory)."""
    prop = clip.properties.get("opacity")
    if prop is None or not prop.keyframes:
        return (), False
    pts = _interval_points(prop, rel0, rel1)
    if pts is None:
        return (), True
    seg_dur = ticks_to_s(rel1 - rel0)
    vals = [v for _t, v, _i in pts]
    fade_in = fade_out = None
    if vals[0] <= 0.01:
        j = next((i for i, v in enumerate(vals) if v >= 0.99), None)
        if j:
            fade_in = pts[j][0]
    if vals[-1] <= 0.01:
        j = next((i for i in range(len(vals) - 1, -1, -1) if vals[i] >= 0.99), None)
        if j is not None:
            fade_out = seg_dur - pts[j][0]
    unsupported = False
    for t, v, _i in pts:
        in_head = fade_in is not None and t <= fade_in + 1e-6
        in_tail = fade_out is not None and t >= seg_dur - fade_out - 1e-6
        if v < 0.99 and not (in_head or in_tail):
            unsupported = True
    filters = []
    if fade_in:
        filters.append(f"fade=t=in:st=0:d={fade_in:.3f}")
    if fade_out:
        filters.append(f"fade=t=out:st={max(seg_dur - fade_out, 0):.3f}"
                       f":d={fade_out:.3f}")
    return tuple(filters), unsupported


def clip_color_values(clip) -> dict | None:
    """The enabled color-grade effect's values (defaults filled in), or None."""
    eff = next((e for e in clip.effects
                if e.kind == "color" and e.enabled), None)
    if eff is None:
        return None
    out = dict(COLOR_DEFAULTS)
    for k in COLOR_DEFAULTS:
        p = eff.properties.get(k)
        if p is not None and p.value is not None:
            out[k] = float(p.value)
    return out


def _color_filters(clip) -> tuple[str, ...]:
    """Compile a clip's color grade into ffmpeg filters. Only non-neutral
    parameters emit a filter, so an ungraded clip renders byte-identically."""
    vals = clip_color_values(clip)
    if vals is None:
        return ()
    filters: list[str] = []
    eq = []
    if abs(vals["exposure"]) > 1e-3:
        eq.append(f"brightness={vals['exposure']:.4f}")
    if abs(vals["contrast"] - 1) > 1e-3:
        eq.append(f"contrast={vals['contrast']:.4f}")
    if abs(vals["saturation"] - 1) > 1e-3:
        eq.append(f"saturation={vals['saturation']:.4f}")
    if abs(vals["gamma"] - 1) > 1e-3:
        eq.append(f"gamma={vals['gamma']:.4f}")
    if eq:
        filters.append("eq=" + ":".join(eq))
    # temperature: warm (>6500K) pushes red up / blue down; cool the reverse
    warmth = max(-1.0, min(1.0, (vals["temperature"] - 6500.0) / 3000.0))
    if abs(warmth) > 1e-3:
        rm, bm = 0.25 * warmth, -0.25 * warmth
        filters.append(f"colorbalance=rm={rm:.4f}:bm={bm:.4f}"
                       f":rs={rm / 2:.4f}:bs={bm / 2:.4f}")
    return tuple(filters)


def plan_segments(doc: Document, sequence_id: str | None = None,
                  window: tuple[int, int] | None = None
                  ) -> tuple[list[Segment], list[str]]:
    """Flatten the primary track into ordered media segments, compiling
    each clip's animated volume/opacity and color grade into per-segment
    filters."""
    _seq, entries = _planned_clips(doc, sequence_id, window)
    segments: list[Segment] = []
    warnings: list[str] = []
    cursor: int | None = None
    for clip, asset, ov0, ov1 in entries:
        if cursor is not None and ov0 != cursor:
            warnings.append(f"timeline gap before clip {clip.id!r} — "
                            "segments are butt-joined")
        cursor = ov1
        # two time domains: trim points are MEDIA-relative (in_point offset);
        # keyframes are CLIP-relative (t=0 at the clip's timeline start)
        rel0 = clip.in_point + (ov0 - clip.start)
        rel1 = rel0 + (ov1 - ov0)
        afilters, a_unsup = _volume_filters(clip, ov0 - clip.start,
                                            ov1 - clip.start)
        vfilters, v_unsup = _opacity_filters(clip, ov0 - clip.start,
                                             ov1 - clip.start)
        if a_unsup:
            warnings.append(f"clip {clip.id!r}: non-numeric volume ignored")
        if v_unsup:
            warnings.append(f"clip {clip.id!r}: mid-clip opacity animation "
                            "beyond edge fades needs the compositor — "
                            "only the fades were compiled")
        # grade first (operates on the picture), then edge fades
        vfilters = _color_filters(clip) + vfilters
        segments.append(Segment(asset.path,
                                round(ticks_to_s(rel0), 6),
                                round(ticks_to_s(rel1), 6),
                                video_filters=vfilters,
                                audio_filters=afilters))
    return segments, warnings


def plan_transitions(doc: Document, sequence_id: str | None = None,
                     window: tuple[int, int] | None = None) -> list[Transition]:
    """Boundary crossfades from document data (a clip's `transition`
    property leads into the next clip), clamped to available media."""
    _seq, entries = _planned_clips(doc, sequence_id, window)
    out: list[Transition] = []
    cum = 0
    for idx, (clip, _asset, ov0, ov1) in enumerate(entries):
        dur = ov1 - ov0
        cum += dur
        if idx + 1 >= len(entries):
            break
        prop = clip.properties.get("transition")
        val = prop.value if prop is not None else None
        if not isinstance(val, dict) or not val.get("kind"):
            continue
        kind = str(val["kind"])
        if kind not in XFADE_KINDS:
            raise MediaError(f"unknown transition kind {kind!r}; "
                             f"choose from {sorted(XFADE_KINDS)}")
        want = s_to_ticks(float(val.get("duration_s", 0.5)))
        _c2, _a2, n0, n1 = entries[idx + 1]
        clamped = min(want, dur - _TRANSITION_HEADROOM,
                      (n1 - n0) - _TRANSITION_HEADROOM)
        if clamped > 0:
            out.append(Transition(idx, cum, clamped, kind))
    return out


def audio_track_muted(seq) -> bool:
    track = next((t for t in seq.tracks if t.kind == "audio" and t.clips), None)
    return bool(track and track.muted)


def video_track_muted(seq) -> bool:
    track = next((t for t in seq.tracks if t.kind == "video" and t.clips), None)
    return bool(track and track.muted)


def shift_ticks(t: int, transitions: list[Transition]) -> int:
    """Map a pre-transition timeline position to the rendered output: each
    crossfade consumes its duration from everything after its boundary."""
    return t - sum(tr.duration for tr in transitions if t >= tr.at)


# ------------------------------------------------------------ filter graph

def build_filter_script(segments: list[Segment], input_index: dict[str, int],
                        use_video: bool, use_audio: bool,
                        transitions: list[Transition] | None = None,
                        normalize: tuple[int, int, str] | None = None) -> str:
    trans = {t.after_index: t for t in (transitions or [])}
    chains: list[str] = []
    for i, seg in enumerate(segments):
        idx = input_index[seg.path]
        if use_video:
            steps = [f"trim=start={seg.start_s}:end={seg.end_s}",
                     "setpts=PTS-STARTPTS", *seg.video_filters]
            if normalize:
                w, h, fps = normalize
                steps += [f"scale={w}:{h}:force_original_aspect_ratio=decrease",
                          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2", "setsar=1",
                          f"fps={fps}", "format=yuv420p"]
            chains.append(f"[{idx}:v]" + ",".join(steps) + f"[v{i}]")
        if use_audio:
            steps = [f"atrim=start={seg.start_s}:end={seg.end_s}",
                     "asetpts=PTS-STARTPTS", *seg.audio_filters]
            if trans:  # crossfades need uniform audio specs
                steps.append("aformat=sample_rates=48000:channel_layouts=stereo")
            chains.append(f"[{idx}:a]" + ",".join(steps) + f"[a{i}]")
    n = len(segments)

    if not trans:
        pads = "".join((f"[v{i}]" if use_video else "")
                       + (f"[a{i}]" if use_audio else "") for i in range(n))
        out_pads = ("[v]" if use_video else "") + ("[a]" if use_audio else "")
        chains.append(pads + f"concat=n={n}:v={int(use_video)}:"
                      f"a={int(use_audio)}{out_pads}")
        return ";\n".join(chains)

    # pairwise chaining: xfade/acrossfade where a transition exists,
    # 2-input concat where one doesn't
    vchain, achain = "[v0]", "[a0]"
    vdur = segments[0].length_s
    for k in range(1, n):
        tr = trans.get(k - 1)
        if use_video:
            out = f"[xv{k}]"
            if tr:
                offset = max(vdur - tr.duration_s, 0.0)
                chains.append(f"{vchain}[v{k}]xfade=transition={tr.kind}:"
                              f"duration={tr.duration_s:.3f}:offset={offset:.3f}{out}")
                vdur += segments[k].length_s - tr.duration_s
            else:
                chains.append(f"{vchain}[v{k}]concat=n=2:v=1:a=0{out}")
                vdur += segments[k].length_s
            vchain = out
        if use_audio:
            aout = f"[xa{k}]"
            if tr:
                chains.append(f"{achain}[a{k}]acrossfade=d={tr.duration_s:.3f}{aout}")
            else:
                chains.append(f"{achain}[a{k}]concat=n=2:v=0:a=1{aout}")
            achain = aout
    if use_video:
        chains.append(f"{vchain}null[v]")
    if use_audio:
        chains.append(f"{achain}anull[a]")
    return ";\n".join(chains)


def fit_chain(width: int, height: int, fit: str) -> str:
    """Post-concat video chain for a preset frame size. `blurpad` is the
    shorts convention: blurred zoomed copy behind the fitted original."""
    if fit == "blurpad":
        return (f"split=2[bgs][fgs];"
                f"[bgs]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},boxblur=20:2,eq=brightness=-0.06[bg];"
                f"[fgs]scale={width}:-2[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2")
    return (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2")


# ----------------------------------------------------------------- encode

def detect_nvenc(ffmpeg: str) -> bool:
    proc = subprocess.run([ffmpeg, "-hide_banner", "-encoders"],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=60)
    return "h264_nvenc" in (proc.stdout or "")


def _video_codec_args(codec: str, crf: int) -> list[str]:
    if codec == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr",
                "-cq", str(crf + 3), "-b:v", "0"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf)]


def _resolve_media(path: str, base_dir: Path | None) -> Path:
    """Anchor a document asset path. Ingested assets store absolute paths;
    pipeline-imported documents store paths relative to their project dir,
    which must NOT silently resolve against the process CWD."""
    p = Path(path)
    if not p.is_absolute() and base_dir is not None:
        p = Path(base_dir) / p
    return p.resolve()


# --------------------------------------------------------------- captions

def write_captions(doc: Document, sequence_id: str, out_dir: Path,
                   orientation: str = "landscape", style: str = "static",
                   window: tuple[int, int] | None = None,
                   transitions: list[Transition] | None = None,
                   filename: str = "captions.ass") -> str | None:
    """Render the (edited) transcript to an ASS file in out_dir; returns the
    filename for render_cuts's `captions` parameter, or None if wordless.
    Pass the render's transitions so caption timing matches the overlap."""
    words = build_transcript(doc, sequence_id)
    if window is not None:
        w0, w1 = window
        words = [TranscriptWord(w.text, max(w.start, w0) - w0,
                                min(w.end, w1) - w0, w.clip_id, w.track_id)
                 for w in words if w.start < w1 and w.end > w0]
    if transitions:
        shifted = []
        for w in words:
            s, e = shift_ticks(w.start, transitions), shift_ticks(w.end, transitions)
            if e > s:
                shifted.append(TranscriptWord(w.text, max(s, 0), e,
                                              w.clip_id, w.track_id))
        words = shifted
    if not words:
        return None
    portrait = orientation == "portrait"
    if portrait:
        groups = group_transcript(words, max_chars=16, max_words=4, max_dur_s=3.0)
    else:
        groups = group_transcript(words)
    text = (ass_karaoke(groups, portrait=portrait) if style == "karaoke"
            else ass_static(groups, portrait=portrait))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / filename).write_text(text, encoding="utf-8")
    return filename


# --------------------------------------------------------------- mastering

_LOUDNORM_JSON = re.compile(r'\{[^{}]*"input_i"[^{}]*\}', re.DOTALL)


def _finite(v) -> bool:
    """True only for a finite numeric value — guards against loudnorm's
    -inf/nan on silent audio, which the second measured pass rejects."""
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def _measure_loudness(ffmpeg: str, input_args: list[str], audio_script: str,
                      script_path: Path) -> dict | None:
    script_path.write_text(audio_script, encoding="utf-8")
    try:
        proc = run_ffmpeg(ffmpeg, [*input_args,
                                   "-filter_complex_script", str(script_path),
                                   "-map", "[am]", "-f", "null", "-"])
    except MediaError:
        return None
    finally:
        script_path.unlink(missing_ok=True)
    m = _LOUDNORM_JSON.search(proc.stderr)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


# ------------------------------------------------------------------ render

def render_cuts(doc: Document, out_path: Path, sequence_id: str | None = None,
                window: tuple[int, int] | None = None,
                preset: str | None = None, captions: str | None = None,
                denoise: bool = False, encoder: str = "auto",
                loudnorm: str | None = None, base_dir: Path | None = None,
                ffmpeg: str | None = None, ffprobe: str | None = None,
                crf: int = 20, log=print) -> dict:
    """Render the timeline (or a window of it). `captions` is an .ass
    filename inside out_path's directory (see write_captions); `base_dir`
    anchors relative asset paths; `loudnorm` forces a mastering target
    (presets carry their own)."""
    ffmpeg = ffmpeg or find_tool("ffmpeg")
    ffprobe = ffprobe or find_tool("ffprobe")
    out_path = Path(out_path)
    out_dir = out_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg = None
    if preset is not None:
        cfg = PRESETS.get(preset)
        if cfg is None:
            raise MediaError(f"unknown preset {preset!r}; "
                             f"choose from {sorted(PRESETS)}")

    segments, warnings = plan_segments(doc, sequence_id, window=window)
    for w in warnings:
        log(f"export: warning: {w}")

    paths = list(dict.fromkeys(s.path for s in segments))  # ordered unique
    resolved = {p: _resolve_media(p, base_dir) for p in paths}
    caps = {p: {s["codec_type"] for s in probe(ffprobe, resolved[p])["streams"]}
            for p in paths}
    use_video = all("video" in caps[p] for p in paths)
    use_audio = all("audio" in caps[p] for p in paths)
    if not use_video and any("video" in caps[p] for p in paths):
        raise MediaError("mixed video/audio-only sources are not supported yet")
    if cfg and cfg.get("audio_only"):
        if not use_audio:
            raise MediaError("podcast preset needs audio streams")
        use_video = False
    if not (use_video or use_audio):
        raise MediaError("sources have no usable streams")

    # track mute semantics (Premiere-style): a muted track drops its stream
    seq = doc.sequence(sequence_id or doc.root_sequence_id)
    if use_video and video_track_muted(seq):
        if not use_audio:
            raise MediaError("video track is muted and sources have no audio")
        use_video = False
        log("export: video track muted — rendering audio-only")
    if use_audio and audio_track_muted(seq):
        if cfg and cfg.get("audio_only"):
            raise MediaError("podcast preset needs audio, but the audio track is muted")
        if not use_video:
            raise MediaError("audio track is muted and there is no video to export")
        use_audio = False
        log("export: audio track muted — rendering video-only")

    transitions = plan_transitions(doc, sequence_id, window) if use_video else []
    normalize = None
    if transitions:
        fmt = doc.sequence(sequence_id or doc.root_sequence_id).format
        normalize = (fmt.width, fmt.height, f"{fmt.fps_num}/{fmt.fps_den}")
        if transitions and log:
            log(f"export: {len(transitions)} crossfade(s), timeline shortens "
                f"by {sum(t.duration_s for t in transitions):.2f}s")

    input_index = {p: i for i, p in enumerate(paths)}
    base_script = build_filter_script(segments, input_index, use_video,
                                      use_audio, transitions, normalize)
    input_args: list[str] = []
    for p in paths:
        input_args += ["-i", str(resolved[p])]

    # audio finishing chain (with two-pass loudness when a target is set)
    target_ln = loudnorm or (cfg.get("loudnorm") if cfg else None)
    post_a_parts: list[str] = []
    if use_audio and denoise:
        post_a_parts.append("afftdn=nf=-25")
    if use_audio and target_ln:
        measure_chain = post_a_parts + [f"loudnorm={target_ln}:print_format=json"]
        audio_script = build_filter_script(segments, input_index, False, True,
                                           transitions, None)
        audio_script += ";\n[a]" + ",".join(measure_chain) + "[am]"
        measured = _measure_loudness(
            ffmpeg, input_args, audio_script,
            out_path.with_suffix(out_path.suffix + ".measure"))
        # silent/near-silent audio measures input_i = -inf, which the second
        # pass rejects (out of [-99, 0]); fall back to single-pass there
        keys = ("input_i", "input_tp", "input_lra", "input_thresh",
                "target_offset")
        if measured and all(_finite(measured.get(k)) for k in keys):
            post_a_parts.append(
                f"loudnorm={target_ln}"
                f":measured_I={measured['input_i']}"
                f":measured_TP={measured['input_tp']}"
                f":measured_LRA={measured['input_lra']}"
                f":measured_thresh={measured['input_thresh']}"
                f":offset={measured['target_offset']}:linear=true")
            log(f"export: loudness {measured['input_i']} LUFS -> "
                f"{target_ln.split(':')[0][2:]} (two-pass)")
        else:
            post_a_parts.append(f"loudnorm={target_ln}")
            log("export: loudness un-measurable (silent/quiet) — single-pass")
        post_a_parts.append("aresample=48000")

    post_v_parts: list[str] = []
    if use_video:
        if cfg and cfg.get("width"):
            post_v_parts.append(fit_chain(cfg["width"], cfg["height"], cfg["fit"]))
        if captions:
            # relative name; ffmpeg runs in out_dir (Windows drive-colon safe)
            post_v_parts.append(f"ass={captions}")
        if post_v_parts:
            post_v_parts.append("format=yuv420p")

    script = base_script
    vmap, amap = "[v]", "[a]"
    if post_v_parts:
        script += ";\n[v]" + ",".join(post_v_parts) + "[vout]"
        vmap = "[vout]"
    if post_a_parts:
        script += ";\n[a]" + ",".join(post_a_parts) + "[aout]"
        amap = "[aout]"
    script_path = out_path.with_suffix(out_path.suffix + ".filter")
    script_path.write_text(script, encoding="utf-8")

    vcodec = "libx264"
    if use_video:
        if encoder == "gpu" and not detect_nvenc(ffmpeg):
            raise MediaError("encoder 'gpu' requested but h264_nvenc is unavailable")
        if encoder in ("auto", "gpu") and detect_nvenc(ffmpeg):
            vcodec = "h264_nvenc"

    def _args(codec: str) -> list[str]:
        args = [*input_args, "-filter_complex_script", str(script_path.resolve())]
        if use_video:
            args += ["-map", vmap, *_video_codec_args(codec, crf)]
        if use_audio:
            args += ["-map", amap, "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        args.append(str(out_path.resolve()))
        return args

    try:
        # cwd=out_dir so the ass filter takes a relative path (avoids
        # Windows drive-colon escaping inside the filter graph)
        run_ffmpeg(ffmpeg, _args(vcodec), cwd=out_dir)
    except MediaError:
        if vcodec != "h264_nvenc":
            raise
        log("export: h264_nvenc failed; retrying with libx264")
        vcodec = "libx264"
        run_ffmpeg(ffmpeg, _args(vcodec), cwd=out_dir)
    script_path.unlink(missing_ok=True)

    rendered = float(probe(ffprobe, out_path)["format"]["duration"])
    expected = (sum(s.length_s for s in segments)
                - sum(t.duration_s for t in transitions))
    if abs(rendered - expected) > max(0.25, expected * 0.01):
        log(f"export: WARNING rendered {rendered:.2f}s vs expected {expected:.2f}s")
    return {"duration_s": rendered, "expected_s": expected,
            "segments": len(segments), "transitions": len(transitions),
            "video": use_video, "audio": use_audio,
            "encoder": vcodec if use_video else None}
