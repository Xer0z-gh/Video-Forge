"""Extension SDK: a plugin loads from outside the package and contributes
working ops/intents/presets/providers, with failure isolation."""

import sys
import types
from pathlib import Path

import pytest

# make the out-of-package example plugin importable
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "plugins"))

from videoforge.plugins import ExtensionRegistry, load_plugins


def fresh_registry():
    return ExtensionRegistry()


def test_example_plugin_registers_all_contributions():
    import vf_socialkit
    reg = fresh_registry()
    _, errors = load_plugins(reg, modules=[vf_socialkit],
                             use_env=False, use_entry_points=False)
    assert errors == []
    assert len(reg.plugins) == 1
    meta = reg.plugins[0]
    assert meta["name"] == "vf-socialkit"
    contribs = set(meta["contributions"])
    assert "op:set_clip_name" in contribs
    assert "intent:remove_word" in contribs
    assert "preset:square" in contribs
    assert "command:remove_word" in contribs


def test_plugin_op_is_usable_and_invertible():
    import vf_socialkit  # noqa: F401 (register side effects via loader below)
    load_plugins(fresh_registry(), modules=[vf_socialkit],
                 use_env=False, use_entry_points=False)
    from kernel_helpers import base_doc, sans_rev
    from videoforge.core.ops import op_from_dict
    doc = base_doc()
    before = sans_rev(doc.to_dict())
    op = op_from_dict({"kind": "set_clip_name",
                       "payload": {"sequence_id": "seq1", "track_id": "v1",
                                   "clip_id": "c1", "name": "renamed"}})
    inv = op.apply(doc)
    assert doc.clip("seq1", "v1", "c1").name == "renamed"
    inv.apply(doc)
    assert sans_rev(doc.to_dict()) == before


def test_plugin_intent_flows_through_copilot():
    import vf_socialkit
    load_plugins(fresh_registry(), modules=[vf_socialkit],
                 use_env=False, use_entry_points=False)
    from videoforge.ai.intent import resolve_intent
    from videoforge.core.importer import from_pipeline_project
    from videoforge.core.transcript import build_transcript
    from videoforge.project import Brief, Project, Scene, WordTiming
    doc = from_pipeline_project(Project(
        brief=Brief(topic="p"),
        scenes=[Scene(id=1, title="a", narration="basically hello basically world.",
                      video_path="c.mp4", duration=2.0,
                      words=[WordTiming("basically", 0.10, 0.50),
                             WordTiming("hello", 0.55, 0.90),
                             WordTiming("basically", 0.95, 1.35),
                             WordTiming("world.", 1.40, 1.80)])]))
    sid = doc.root_sequence_id
    r = resolve_intent(doc, sid, "remove_word", {"word": "basically"})
    assert r.op is not None
    assert "2 occurrence" in r.description
    r.op.apply(doc)
    remaining = " ".join(w.text for w in build_transcript(doc, sid))
    assert "basically" not in remaining and "hello" in remaining


def test_plugin_preset_registered():
    import vf_socialkit
    load_plugins(fresh_registry(), modules=[vf_socialkit],
                 use_env=False, use_entry_points=False)
    from videoforge.export import PRESETS
    assert PRESETS["square"]["width"] == 1080
    assert PRESETS["square"]["height"] == 1080


def test_broken_plugin_is_isolated():
    bad = types.ModuleType("bad_plugin")
    bad.VIDEOFORGE_PLUGIN = {"name": "bad", "version": "1", "api": 1}

    def register(reg):
        raise RuntimeError("kaboom")
    bad.register = register

    reg = fresh_registry()
    _, errors = load_plugins(reg, modules=[bad],
                             use_env=False, use_entry_points=False)
    assert any("kaboom" in e for e in errors)
    assert reg.plugins == []  # not registered as loaded


def test_api_version_mismatch_skipped():
    stale = types.ModuleType("stale_plugin")
    stale.VIDEOFORGE_PLUGIN = {"name": "stale", "version": "1", "api": 99}
    stale.register = lambda reg: reg.add_preset("nope", {"width": 1, "height": 1})

    reg = fresh_registry()
    _, errors = load_plugins(reg, modules=[stale],
                             use_env=False, use_entry_points=False)
    assert any("API version" in e for e in errors)
    assert reg.plugins == []


def test_missing_metadata_reported():
    m = types.ModuleType("no_meta")
    m.register = lambda reg: None
    reg = fresh_registry()
    _, errors = load_plugins(reg, modules=[m],
                             use_env=False, use_entry_points=False)
    assert any("metadata" in e for e in errors)


def test_duplicate_op_kind_rejected():
    reg = fresh_registry()
    from videoforge.core.ops import Op, OpError

    class Impostor(Op):  # different class, collides with the built-in kind
        kind = "remove_clip"

    with pytest.raises(OpError, match="already registered"):
        reg.add_op(Impostor)


def test_plugin_command_and_named_intent_reach_the_shell():
    import vf_socialkit
    # load into the process-wide registry the shell reads (as the CLI does)
    load_plugins(modules=[vf_socialkit], use_env=False, use_entry_points=False)
    from videoforge.core import EditSession
    from videoforge.core.importer import from_pipeline_project
    from videoforge.shell import KernelService
    from videoforge.project import Brief, Project, Scene, WordTiming
    doc = from_pipeline_project(Project(
        brief=Brief(topic="p"),
        scenes=[Scene(id=1, title="a", narration="really basically really done.",
                      video_path="c.mp4", duration=2.0,
                      words=[WordTiming("really", 0.10, 0.45),
                             WordTiming("basically", 0.50, 0.95),
                             WordTiming("really", 1.00, 1.35),
                             WordTiming("done.", 1.40, 1.80)])]))
    svc = KernelService(EditSession(doc))
    # the plugin command surfaces in the shell state (for the palette)
    cmds = svc.state()["plugin_commands"]
    assert any(c["target"] == "remove_word" for c in cmds)
    # and its intent produces a previewable, applyable changeset
    out = svc.named_intent("remove_word", {"word": "really"})
    assert out["changeset"] is not None
    assert out["undo_depth"] == 0  # proposed, not applied
    applied = svc.apply_changeset(out["changeset"]["id"])
    assert applied["undo_depth"] == 1


def test_load_is_idempotent():
    import vf_socialkit
    reg = fresh_registry()
    load_plugins(reg, modules=[vf_socialkit], use_env=False, use_entry_points=False)
    # second load of the same plugin name is a no-op, not a double/duplicate error
    _, errors = load_plugins(reg, modules=[vf_socialkit],
                             use_env=False, use_entry_points=False)
    assert errors == []
    assert len(reg.plugins) == 1
