"""ExtensionRegistry — the validated facade plugins register through.

It writes into the kernel's existing extension points (op registry,
intent vocabulary, export presets, provider tables) rather than
monkey-patching anything, so a plugin is purely additive and core works
standalone with no plugins installed."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..ai.intent import register_intent
from ..config import register_llm_provider, register_tts_provider
from ..core.ops import register_op
from ..export import register_preset


class PluginError(RuntimeError):
    pass


@dataclass
class Command:
    """A declarative command a plugin adds to the shell palette."""
    id: str
    title: str
    kind: str            # "intent" | "edit"
    target: str          # intent/edit name
    params: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "kind": self.kind,
                "target": self.target, "params": self.params}


class ExtensionRegistry:
    def __init__(self):
        self.plugins: list[dict] = []   # metadata of successfully loaded plugins
        self.commands: list[Command] = []
        self._current: str | None = None  # plugin being loaded (for attribution)
        self._contribs: dict[str, list[str]] = {}

    # -- contribution points (called from a plugin's register hook) -----
    def add_op(self, op_cls) -> None:
        register_op(op_cls)
        self._note("op", op_cls.kind)

    def add_intent(self, name: str, description: str, resolver) -> None:
        register_intent(name, description, resolver)
        self._note("intent", name)

    def add_preset(self, name: str, config: dict) -> None:
        register_preset(name, config)
        self._note("preset", name)

    def add_llm_provider(self, name: str, factory) -> None:
        register_llm_provider(name, factory)
        self._note("llm_provider", name)

    def add_tts_provider(self, name: str, factory) -> None:
        register_tts_provider(name, factory)
        self._note("tts_provider", name)

    def add_command(self, id: str, title: str, kind: str, target: str,
                    params: dict | None = None) -> None:
        if kind not in ("intent", "edit"):
            raise PluginError(f"command kind must be 'intent' or 'edit', got {kind!r}")
        self.commands.append(Command(id, title, kind, target, params or {}))
        self._note("command", id)

    # -- internal --------------------------------------------------------
    def _note(self, contrib_type: str, name: str) -> None:
        if self._current is not None:
            self._contribs.setdefault(self._current, []).append(f"{contrib_type}:{name}")

    def _begin(self, plugin_name: str) -> None:
        self._current = plugin_name
        self._contribs.setdefault(plugin_name, [])

    def _end(self, meta: dict) -> None:
        meta = dict(meta)
        meta["contributions"] = self._contribs.get(self._current, [])
        self.plugins.append(meta)
        self._current = None


# One process-wide registry. Built-ins already live in the kernel dicts;
# this only holds extension contributions and their provenance.
REGISTRY = ExtensionRegistry()
