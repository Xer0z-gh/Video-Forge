"""Per-project configuration (videoforge.json) and provider factories."""

from __future__ import annotations

import json
from pathlib import Path

from .providers.llm import AnthropicAPIProvider, ClaudeCLIProvider, FixtureProvider
from .providers.tts import EdgeTTSProvider, SAPIProvider

CONFIG_FILE = "videoforge.json"

DEFAULTS: dict = {
    "llm_provider": "claude-cli",   # claude-cli | anthropic | fixture
    "llm_model": None,              # None = provider default
    "tts_provider": "edge",         # edge | sapi
    "tts_voice": None,              # None = derive from brief.voice
    "tts_rate": "+0%",
    "burn_captions": True,
    "scene_transition": None,       # e.g. {"kind": "fade", "duration_s": 0.4}
    "music_path": None,             # background bed lands in M2 (ducking)
    "pronunciation": {},            # {"GIF": "jiff"} — replaced before TTS
    "ffmpeg_path": None,
    "ffprobe_path": None,
}

VOICE_MAP = {
    "male-narrator": "en-US-AndrewNeural",
    "male-deep": "en-US-GuyNeural",
    "female-narrator": "en-US-AriaNeural",
    "female-warm": "en-US-JennyNeural",
    "british-male": "en-GB-RyanNeural",
    "british-female": "en-GB-SoniaNeural",
}


def load_config(project_dir: Path) -> dict:
    cfg = dict(DEFAULTS)
    path = Path(project_dir) / CONFIG_FILE
    if path.exists():
        cfg.update(json.loads(path.read_text(encoding="utf-8")))
    return cfg


def write_default_config(project_dir: Path) -> None:
    path = Path(project_dir) / CONFIG_FILE
    if not path.exists():
        path.write_text(json.dumps(DEFAULTS, indent=2) + "\n", encoding="utf-8")


def resolve_voice(brief_voice: str | None, config_voice: str | None) -> str:
    v = config_voice or brief_voice or "male-narrator"
    if "Neural" in v:  # raw edge voice id passes straight through
        return v
    return VOICE_MAP.get(v, VOICE_MAP["male-narrator"])


def _fixture_llm(config: dict):
    responses = json.loads(Path(config["fixture_path"]).read_text(encoding="utf-8"))
    return FixtureProvider(responses)


# Provider registries — built-ins plus anything a plugin registers. Each
# factory takes (config) for LLM and (config, brief) for TTS.
LLM_PROVIDERS: dict = {
    "claude-cli": lambda config: ClaudeCLIProvider(model=config.get("llm_model")),
    "anthropic": lambda config: AnthropicAPIProvider(model=config.get("llm_model")),
    "fixture": _fixture_llm,
}
TTS_PROVIDERS: dict = {
    "edge": lambda config, brief: EdgeTTSProvider(
        voice=resolve_voice(brief.voice, config.get("tts_voice")),
        rate=config.get("tts_rate", "+0%")),
    "sapi": lambda config, brief: SAPIProvider(),
}


def register_llm_provider(name: str, factory) -> None:
    LLM_PROVIDERS[name] = factory


def register_tts_provider(name: str, factory) -> None:
    TTS_PROVIDERS[name] = factory


def make_llm(config: dict):
    name = config.get("llm_provider", "claude-cli")
    factory = LLM_PROVIDERS.get(name)
    if factory is None:
        raise ValueError(f"unknown llm_provider {name!r} "
                         f"(known: {sorted(LLM_PROVIDERS)})")
    return factory(config)


def make_tts(config: dict, brief):
    name = config.get("tts_provider", "edge")
    factory = TTS_PROVIDERS.get(name)
    if factory is None:
        raise ValueError(f"unknown tts_provider {name!r} "
                         f"(known: {sorted(TTS_PROVIDERS)})")
    return factory(config, brief)
