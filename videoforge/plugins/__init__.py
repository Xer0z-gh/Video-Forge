"""VideoForge Extension SDK.

A plugin is a Python module that declares metadata and a register hook:

    from videoforge.plugins import ExtensionRegistry
    from videoforge.core.edits import cut_spans   # kernel edit builders
    from videoforge.core.transcript import build_transcript

    VIDEOFORGE_PLUGIN = {"name": "my-plugin", "version": "1.0", "api": 1}

    def register(reg: ExtensionRegistry) -> None:
        reg.add_preset("square", {"width": 1080, "height": 1080, "fit": "pad"})
        reg.add_intent("remove_word", "Cut a word. params: word.", my_resolver)
        reg.add_command("sq", "Export square", "edit", "remove_word")

Plugins contribute through the same extension points the core uses — new
ops, copilot intents, export presets, LLM/TTS providers, and shell
commands — without importing or modifying core modules. The kernel's edit
builders, transcript surface, and op types are the stable public API a
plugin builds on.
"""

from .loader import API_VERSION, load_plugins
from .registry import REGISTRY, Command, ExtensionRegistry, PluginError

__all__ = ["ExtensionRegistry", "REGISTRY", "Command", "PluginError",
           "load_plugins", "API_VERSION"]
