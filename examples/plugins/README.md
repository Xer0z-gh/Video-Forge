# VideoForge plugins

A plugin extends VideoForge without modifying core. It's a Python module
that declares metadata and a `register(reg)` hook, and contributes through
the Extension SDK's registration points.

## Anatomy

```python
from videoforge.plugins import ExtensionRegistry

VIDEOFORGE_PLUGIN = {"name": "my-plugin", "version": "1.0", "api": 1}

def register(reg: ExtensionRegistry) -> None:
    reg.add_op(MyOp)                       # a new kernel operation
    reg.add_intent(name, description, fn)  # a copilot intent
    reg.add_preset(name, config)           # an export preset
    reg.add_llm_provider(name, factory)    # an LLM backend
    reg.add_tts_provider(name, factory)    # a TTS backend
    reg.add_command(id, title, kind, target)   # a shell palette command
```

Plugins build on the kernel's stable public API — the edit builders
(`videoforge.core.edits`), the transcript surface
(`videoforge.core.transcript`), and the op base class
(`videoforge.core.ops.Op`). Contributions flow through the same paths the
core uses, so a plugin-added intent is previewable/undoable exactly like a
built-in one.

## Loading

Three additive discovery sources (see `videoforge/plugins/loader.py`):

1. **Env var:** `VIDEOFORGE_PLUGINS=vf_socialkit,other_plugin forge serve …`
2. **Entry points:** a distribution declaring the `videoforge.plugins`
   group (put this in your plugin's `pyproject.toml`):
   ```toml
   [project.entry-points."videoforge.plugins"]
   socialkit = "vf_socialkit"
   ```
3. **Programmatic:** `load_plugins(modules=[my_module])`.

A plugin that fails to import or errors in `register()` is reported and
skipped — one bad plugin never breaks the host. API-version mismatches are
skipped with a warning.

## Example

`vf_socialkit.py` in this directory adds:
- a `set_clip_name` kernel op (invertible),
- a `remove_word` copilot intent (cut every occurrence of a word),
- a `square` 1080×1080 export preset,
- a "Remove a word everywhere" command.

Try it:

```bash
VIDEOFORGE_PLUGINS=vf_socialkit forge plugins projects/talk   # lists it
VIDEOFORGE_PLUGINS=vf_socialkit forge ask projects/talk "remove the word basically"
VIDEOFORGE_PLUGINS=vf_socialkit forge export projects/talk sq.mp4 --preset square
```
