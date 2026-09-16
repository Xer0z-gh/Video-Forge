import json

import pytest

from videoforge.ai import compile_request, resolve_intent
from videoforge.ai.intent import IntentError, compile_intents
from videoforge.core.importer import from_pipeline_project
from videoforge.core.timebase import ticks_to_s
from videoforge.core.transcript import build_transcript
from videoforge.providers.llm import FixtureProvider
from videoforge.project import Brief, Project, Scene, WordTiming


def talk_doc():
    return from_pipeline_project(Project(
        brief=Brief(topic="intent test"),
        scenes=[
            Scene(id=1, title="Intro", narration="Um welcome to the show.",
                  video_path="c1.mp4", duration=2.0,
                  words=[WordTiming("Um", 0.10, 0.30),
                         WordTiming("welcome", 0.35, 0.80),
                         WordTiming("to", 0.85, 1.00),
                         WordTiming("the", 1.05, 1.20),
                         WordTiming("show.", 1.25, 1.70)]),
            Scene(id=2, title="Body", narration="Today we discuss pricing strategy.",
                  video_path="c2.mp4", duration=2.5,
                  words=[WordTiming("Today", 0.05, 0.40),
                         WordTiming("we", 0.45, 0.60),
                         WordTiming("discuss", 0.65, 1.10),
                         WordTiming("pricing", 1.15, 1.60),
                         WordTiming("strategy.", 1.65, 2.20)]),
        ],
    ))


def seq_id(doc):
    return doc.root_sequence_id


def test_resolve_remove_fillers():
    doc = talk_doc()
    r = resolve_intent(doc, seq_id(doc), "remove_fillers", {})
    assert r.op is not None
    assert "1 filler" in r.description


def test_resolve_cut_phrase():
    doc = talk_doc()
    r = resolve_intent(doc, seq_id(doc), "cut_phrase", {"phrase": "pricing strategy"})
    assert r.op is not None


def test_resolve_cut_phrase_missing_raises():
    doc = talk_doc()
    with pytest.raises(IntentError, match="not found"):
        resolve_intent(doc, seq_id(doc), "cut_phrase", {"phrase": "quantum physics"})


def test_resolve_cut_sentences_about():
    doc = talk_doc()
    sid = seq_id(doc)
    dur0 = doc.sequences[sid].duration()
    r = resolve_intent(doc, sid, "cut_sentences_about", {"contains": "pricing"})
    assert r.op is not None
    r.op.apply(doc)
    remaining = " ".join(w.text for w in build_transcript(doc, sid))
    assert "pricing" not in remaining
    assert "welcome" in remaining
    assert doc.sequences[sid].duration() < dur0


def test_resolve_keep_range_validates():
    doc = talk_doc()
    sid = seq_id(doc)
    with pytest.raises(IntentError, match="start_s < end_s"):
        resolve_intent(doc, sid, "keep_range", {"start_s": 3, "end_s": 1})


def test_resolve_trim_start():
    doc = talk_doc()
    sid = seq_id(doc)
    dur0 = doc.sequences[sid].duration()
    r = resolve_intent(doc, sid, "trim_start", {"seconds": 1.0})
    r.op.apply(doc)
    assert ticks_to_s(doc.sequences[sid].duration()) == pytest.approx(
        ticks_to_s(dur0) - 1.0, abs=0.01)


def test_unknown_intent_raises():
    doc = talk_doc()
    with pytest.raises(IntentError, match="unknown intent"):
        resolve_intent(doc, seq_id(doc), "delete_everything", {})


def test_compile_intents_chains_atomically():
    doc = talk_doc()
    sid = seq_id(doc)
    cs = compile_intents(doc, sid, [
        {"intent": "remove_fillers"},
        {"intent": "cut_phrase", "params": {"phrase": "pricing strategy"}},
    ])
    assert cs is not None
    assert "filler" in cs.title and "phrase" in cs.title
    # preview reflects the change, but the doc is untouched until apply
    assert cs.preview["after"]["duration_s"] < cs.preview["before"]["duration_s"]
    assert ticks_to_s(doc.sequences[sid].duration()) == pytest.approx(
        cs.preview["before"]["duration_s"], abs=0.01)
    cs.op.apply(doc)
    remaining = " ".join(w.text for w in build_transcript(doc, sid))
    assert "Um" not in remaining and "pricing" not in remaining


def test_compile_request_llm_routes_to_intents():
    doc = talk_doc()
    sid = seq_id(doc)
    # the "LLM" returns an intent list, not raw ops
    fixture = FixtureProvider([json.dumps({"intents": [
        {"intent": "remove_fillers"},
        {"intent": "trim_end", "params": {"seconds": 0.3}},
    ]})])
    cs = compile_request(doc, sid, "clean it up and trim the end", fixture)
    assert cs is not None
    assert cs.kind == "intent"
    assert cs.preview["after"]["duration_s"] < cs.preview["before"]["duration_s"]


def test_trim_end_auto_detects_dead_air():
    # scene 2 clip runs to 4.0s but the last word ends at 2.2s -> 1.8s trailing
    doc = from_pipeline_project(Project(
        brief=Brief(topic="trailing air"),
        scenes=[Scene(id=1, title="a", narration="Words end early here.",
                      video_path="c.mp4", duration=4.0,
                      words=[WordTiming("Words", 0.10, 0.50),
                             WordTiming("end", 0.55, 0.90),
                             WordTiming("early", 0.95, 1.40),
                             WordTiming("here.", 1.45, 2.20)])]))
    sid = seq_id(doc)
    dur0 = ticks_to_s(doc.sequences[sid].duration())
    r = resolve_intent(doc, sid, "trim_end", {})  # no seconds -> auto
    assert r.op is not None
    assert "dead air" in r.description
    r.op.apply(doc)
    assert ticks_to_s(doc.sequences[sid].duration()) < dur0


def test_trim_start_no_dead_air_raises():
    doc = talk_doc()  # first word at 0.10s, less than the keep pad
    with pytest.raises(IntentError, match="no dead air"):
        resolve_intent(doc, seq_id(doc), "trim_start", {})


def test_compile_intents_skips_unresolvable_but_keeps_the_rest():
    doc = talk_doc()
    sid = seq_id(doc)
    cs = compile_intents(doc, sid, [
        {"intent": "remove_fillers"},
        {"intent": "cut_phrase", "params": {"phrase": "nonexistent phrase here"}},
    ])
    assert cs is not None                       # fillers still applied
    assert "filler" in cs.title
    assert any("cut_phrase" in s for s in cs.source["skipped"])


def test_compile_intents_all_unresolvable_returns_none():
    doc = talk_doc()
    assert compile_intents(doc, seq_id(doc), [
        {"intent": "cut_phrase", "params": {"phrase": "not present"}},
        {"intent": "trim_start", "params": {}},
    ]) is None


def test_compile_request_empty_intents_returns_none():
    doc = talk_doc()
    fixture = FixtureProvider([json.dumps({"intents": []})])
    assert compile_request(doc, seq_id(doc), "do nothing useful", fixture) is None


def test_changeset_preview_does_not_mutate_document():
    doc = talk_doc()
    sid = seq_id(doc)
    before = doc.to_dict()
    compile_intents(doc, sid, [{"intent": "remove_fillers"}])
    assert doc.to_dict() == before  # building a changeset is side-effect free
